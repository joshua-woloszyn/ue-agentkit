"""A stateful fake p4 for test56_local.py (put on PATH through a `p4` wrapper that runs this file).

State lives in $P4_FAKE_DIR/depot.json:
  files:   {local path: {"rev": N, "action": "add|edit|delete"}}   the depot's head revision of each file
  have:    {local path: N}                                         what this client synced
  opened:  {local path: {"action": "add|edit|delete", "change": "default"|N}}
  changes: {N: "pending"|"submitted"}, next: the next changelist number
  content: {local path: text}                                     the head revision's text (stored at submit)
Every call is appended to $P4_FAKE_LOG. P4_FAKE_MODE=offline fails like an unreachable server. P4_FAKE_SET_P4IGNORE:
the registry value of P4IGNORE (`p4 set` shows it with "(set)"). `p4 set` also shows the P4CONFIG file's values (the
file P4CONFIG in the environment names, searched from PWD or the current folder upwards) with "(config '<file>')" and
the environment's P4* values with "(enviro)", in p4's order (config file, environment, registry); -q drops the notes.
P4_FAKE_ENCODING: the encoding p4 reads -x lists and stdin in and prints paths in (default UTF-8), as p4 on Windows
uses the ANSI code page. P4_FAKE_SET_<NAME>: a registry value for any other setting (P4_FAKE_SET_P4CONFIG=p4.cfg).
P4_FAKE_CASE=insensitive: a case-insensitive server (fstat matches paths whatever their case and prints the depot's
spelling; `-ztag info` says caseHandling insensitive). P4_FAKE_INTERRUPT_ADD=N: the Nth `add` interrupts the
calling process (SIGINT to the parent), like Ctrl+C in the console. P4_FAKE_CLIENT / P4_FAKE_ROOT: what `-ztag info`
prints as clientName / clientRoot.

Commands: global -ztag, -d DIR and -x FILE|- (arguments one per line); fstat (local paths, `dir/...` wildcards; every
field whatever -T asks), add, edit, delete [-k], revert [-k], reopen -c N, submit [-c N], change -o / -i / -d,
sync [-f|-k] (refuses a writable file it does not have or has at an older revision, as p4 does: "can't clobber";
brings a read-only older revision to the head), print -q, opened -c, set [-q],
login -s, info. A file synced or submitted here is made read-only, as p4 does; edit makes it writable. submit refuses
a changelist with a file opened for edit or delete at an older revision than the head ("must sync/resolve").
"""
import json
import os
import signal
import stat
import sys

DIR = os.environ.get("P4_FAKE_DIR") or sys.exit("fakep4_state: set P4_FAKE_DIR to the folder for the fake depot")
LOG = os.environ.get("P4_FAKE_LOG") or os.path.join(DIR, "p4_fake_state.log")
STATE = os.path.join(DIR, "depot.json")
ENC = os.environ.get("P4_FAKE_ENCODING") or "utf-8"


def out(text=""):
    sys.stdout.buffer.write((text + "\n").encode(ENC, "replace"))


def err(text):
    sys.stderr.buffer.write(text.encode(ENC, "replace"))


def load():
    try:
        with open(STATE) as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    for k in ("files", "have", "opened", "changes", "content"):
        data.setdefault(k, {})
    data.setdefault("next", 100)
    return data


def save(data):
    with open(STATE, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)


def readonly(path, ro=True):
    try:
        mode = os.stat(path).st_mode
        os.chmod(path, (mode & ~0o222) if ro else (mode | stat.S_IWUSR))
    except OSError:
        pass


def live(data, path):
    f = data["files"].get(path)
    return bool(f) and f["action"] != "delete"


def expand(data, args):
    """Local paths for the arguments: a `dir/...` wildcard matches every known file below dir. A case-insensitive
    server (P4_FAKE_CASE=insensitive) matches whatever the case and answers with the depot's spelling."""
    found = []
    known = set(data["files"]) | set(data["opened"])
    fold = (lambda x: x.casefold()) if os.environ.get("P4_FAKE_CASE") == "insensitive" else (lambda x: x)
    for a in args:
        a = os.path.normpath(a) if not a.endswith("...") else a
        if a.endswith(os.sep + "...") or a.endswith("/..."):
            base = fold(os.path.normpath(a[:-4]))
            hits = sorted(p for p in known if fold(p).startswith(base + os.sep))
            found.append((a, hits))
        else:
            p = os.path.normpath(a)
            found.append((a, [next((k for k in sorted(known) if fold(k) == fold(p)), p)]))
    return found


def main(argv):
    with open(LOG, "a") as f:
        f.write(" ".join(argv) + "\n")
    if os.environ.get("P4_FAKE_MODE", "online") == "offline":
        sys.stderr.write("Perforce client error:\n\tConnect to server failed; check $P4PORT.\n"
                         "\tTCP connect to perforce:1666 failed.\n")
        return 1
    args = list(argv)
    ztag = False
    xfile = None
    while args and args[0].startswith("-"):
        opt = args.pop(0)
        if opt == "-ztag":
            ztag = True
        elif opt == "-x":
            xfile = args.pop(0)
        elif opt in ("-c", "-p", "-u", "-d"):
            args.pop(0)
    if not args:
        return 0
    cmd, rest = args[0], args[1:]
    if xfile is not None:
        raw = sys.stdin.buffer.read() if xfile == "-" else open(xfile, "rb").read()
        text = raw.decode(ENC, "replace")
        rest += [line.strip() for line in text.splitlines() if line.strip()]
    data = load()
    flags = []
    files = []
    change = "default"
    change_given = False
    i = 0
    while i < len(rest):
        a = rest[i]
        if (a in ("-c", "-t", "-T", "-F") or (a == "-d" and cmd != "change")) and i + 1 < len(rest):
            if a == "-c":
                change = rest[i + 1]
                change_given = True
            i += 2
            continue
        if a.startswith("-") and a != "-":
            flags.append(a)
        else:
            files.append(a)
        i += 1
    rc = 0
    if cmd == "login":
        print("User tester ticket expires in 11 hours 59 minutes.")
    elif cmd == "info":
        if ztag:
            out("... clientName %s" % os.environ.get("P4_FAKE_CLIENT", "ws"))
            if os.environ.get("P4_FAKE_ROOT"):
                out("... clientRoot %s" % os.environ["P4_FAKE_ROOT"])
            out("... caseHandling %s" % ("insensitive" if os.environ.get("P4_FAKE_CASE") == "insensitive"
                                         else "sensitive"))
        return 0
    elif cmd == "set":
        shown = {}
        for k, v in os.environ.items():
            if k.startswith("P4_FAKE_SET_"):
                shown[k[len("P4_FAKE_SET_"):]] = (v, "set")
        for k, v in os.environ.items():
            if k.startswith("P4") and not k.startswith("P4_"):
                shown[k] = (v, "enviro")
        name = os.environ.get("P4CONFIG") or os.environ.get("P4_FAKE_SET_P4CONFIG")
        d = os.environ.get("PWD") or os.getcwd()
        while name:
            cfg = os.path.join(d, name)
            if os.path.isfile(cfg):
                for line in open(cfg, encoding="utf-8", errors="replace").read().splitlines():
                    if "=" in line and line.strip().startswith("P4"):
                        k, v = line.strip().split("=", 1)
                        shown[k.strip()] = (v.strip(), "config '%s'" % cfg)
                break
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
        for k in sorted(shown):
            if files and k not in files:
                continue
            v, note = shown[k]
            out("%s=%s%s" % (k, v, "" if "-q" in flags else " (%s)" % note))
    elif cmd == "fstat":
        printed = False
        for arg, hits in expand(data, files):
            found = False
            for p in hits:
                f = data["files"].get(p)
                o = data["opened"].get(p)
                if not f and not o:
                    continue
                found = printed = True
                out("... depotFile //depot/%s" % p.lstrip("/").replace(os.sep, "/"))
                out("... clientFile %s" % p)
                if f:
                    out("... headAction %s" % f["action"])
                    out("... headRev %d" % f["rev"])
                if data["have"].get(p):
                    out("... haveRev %d" % data["have"][p])
                if o:
                    out("... action %s" % o["action"])
                    out("... change %s" % o["change"])
                out("")
            if not found:
                err("%s - no such file(s).\n" % arg)
        rc = 0 if printed else 1
    elif cmd == "add":
        limit = os.environ.get("P4_FAKE_INTERRUPT_ADD")
        if limit:
            counter = os.path.join(DIR, "add_count")
            try:
                n = int(open(counter).read() or 0) + 1
            except (OSError, ValueError):
                n = 1
            with open(counter, "w") as fh:
                fh.write(str(n))
            if n == int(limit):
                os.kill(os.getppid(), signal.SIGINT)
                return 1
        for p in [os.path.normpath(x) for x in files]:
            if p in data["opened"]:
                print("%s - currently opened for %s" % (p, data["opened"][p]["action"]))
            elif live(data, p):
                print("%s - can't add existing file" % p)
            else:
                data["opened"][p] = {"action": "add", "change": change}
                print("%s - opened for add" % p)
    elif cmd == "edit":
        for p in [os.path.normpath(x) for x in files]:
            if not live(data, p) or not data["have"].get(p):
                sys.stderr.write("%s - file(s) not on client.\n" % p)
                rc = 1
            elif p not in data["opened"]:
                data["opened"][p] = {"action": "edit", "change": change}
                readonly(p, False)
                print("%s - opened for edit" % p)
    elif cmd == "delete":
        for arg, hits in expand(data, files):
            for p in hits:
                if p in data["opened"]:
                    sys.stderr.write("%s - can't delete (already opened for %s)\n" % (p, data["opened"][p]["action"]))
                    rc = 1
                elif not live(data, p) or not data["have"].get(p):
                    sys.stderr.write("%s - file(s) not on client.\n" % p)
                    rc = 1
                else:
                    data["opened"][p] = {"action": "delete", "change": change}
                    if "-k" not in flags and os.path.exists(p):
                        readonly(p, False)
                        os.remove(p)
                    print("%s - opened for delete" % p)
    elif cmd == "revert":
        for arg, hits in expand(data, files):
            for p in hits:
                o = data["opened"].pop(p, None)
                if o is None:
                    sys.stderr.write("%s - file(s) not opened on this client.\n" % p)
                    rc = 1
                    continue
                if "-k" not in flags and o["action"] == "edit":
                    readonly(p, True)
                print("%s - was %s, %s" % (p, o["action"], "reverted" if "-k" not in flags else "cleared"))
    elif cmd == "submit":
        todo = [p for p, o in data["opened"].items() if str(o["change"]) == str(change)]
        if not todo:
            sys.stderr.write("No files to submit.\n")
            return 1
        stale = [p for p in todo if data["opened"][p]["action"] in ("edit", "delete") and p in data["files"] and
                 data["have"].get(p, 0) < data["files"][p]["rev"]]
        if stale:
            for p in stale:
                sys.stderr.write("%s - must sync/resolve #%d before submitting\n" % (p, data["files"][p]["rev"]))
            sys.stderr.write("Out of date files must be resolved or reverted.\nSubmit failed -- fix problems above "
                             "then use 'p4 submit -c %s'.\n" % change)
            save(data)
            return 1
        for p in todo:
            o = data["opened"].pop(p)
            f = data["files"].get(p) or {"rev": 0, "action": "add"}
            f = {"rev": f["rev"] + 1, "action": o["action"]}
            data["files"][p] = f
            if o["action"] == "delete":
                data["have"].pop(p, None)
            else:
                data["have"][p] = f["rev"]
                try:
                    data["content"][p] = open(p, encoding="utf-8", errors="replace").read()
                except OSError:
                    pass
                readonly(p, True)
        if change != "default":
            data["changes"][str(change)] = "submitted"
        print("Change %s submitted." % change)
    elif cmd == "change":
        if "-o" in flags and ztag and files:
            status = data["changes"].get(files[0])
            if status is None:
                sys.stderr.write("Change %s unknown.\n" % files[0])
                return 1
            print("... Change %s\n... Status %s" % (files[0], status))
        elif "-o" in flags:
            print("# A Perforce Change Specification.\nChange:\tnew\n\nClient:\tws\n\nUser:\ttester\n\nStatus:\tnew\n\n"
                  "Description:\n\t<enter description here>\n")
        elif "-i" in flags:
            sys.stdin.read()
            n = data["next"]
            data["next"] = n + 1
            data["changes"][str(n)] = "pending"
            print("Change %d created." % n)
        elif "-d" in flags or files:
            if files:
                data["changes"].pop(str(files[0]), None)
            print("Change %s deleted." % (files[0] if files else ""))
    elif cmd == "sync":
        for arg, hits in expand(data, files):
            for p in hits:
                if not live(data, p):
                    continue
                if "-k" in flags:
                    data["have"][p] = data["files"][p]["rev"]
                    continue
                behind = bool(data["have"].get(p)) and data["have"][p] < data["files"][p]["rev"]
                if (os.path.exists(p) and (not data["have"].get(p) or behind) and "-f" not in flags and
                        p not in data["opened"] and os.stat(p).st_mode & 0o200):
                    err("Can't clobber writable file %s\n" % p)
                    rc = 1
                    continue
                if not os.path.exists(p) or "-f" in flags or behind:
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    if os.path.exists(p):
                        readonly(p, False)
                    with open(p, "w", encoding="utf-8") as fh:
                        fh.write(data["content"].get(p, ""))
                data["have"][p] = data["files"][p]["rev"]
                readonly(p, True)
    elif cmd == "print":
        for arg, hits in expand(data, files):
            for p in hits:
                if live(data, p) and p in data["content"]:
                    sys.stdout.buffer.write(data["content"][p].encode("utf-8"))
                else:
                    err("%s - no such file(s).\n" % arg)
                    rc = 1
    elif cmd == "reopen":
        for p in [os.path.normpath(x) for x in files]:
            if p in data["opened"]:
                data["opened"][p]["change"] = change
                out("%s - reopened; change %s" % (p, change))
    elif cmd == "opened":
        for p, o in sorted(data["opened"].items()):
            if not change_given or str(o["change"]) == str(change):
                print("... depotFile //depot/%s" % p.lstrip("/").replace(os.sep, "/"))
                print("... clientFile %s" % p)
                print("... action %s" % o["action"])
                print("")
    save(data)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
