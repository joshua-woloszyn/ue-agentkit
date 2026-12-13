"""Checks for the 5.4 review fixes in kit fault capture and `uak report` (worktree w4):
- --add numbers past the stamp and escapes heading lines in TEXT (finding 18);
- error groups past the cap stay unreported and keep the reminder (19);
- hook catch-all lines group by type, frame and message, with the event/agent pairs listed (20);
- the masked header bytes hide UTF-16 names too (21);
- setup's reminder uses uak's own rule, through the project's uak.py, and leaves no __pycache__ (22, 30, 35);
- a long hook exception message keeps the [uak VERSION at FRAME] suffix (23);
- redaction: whole names only, ISO times, file:line and relative paths kept, kit lines verbatim (24, 28);
- `uak ... | head` is not recorded as a kit fault (25);
- the report's impact cache line from a stat-only look (29);
- text: touched-files-list Affected group in sections 4 and 7 (31), director's command-in-words line (32).

Usage: python3 -I -B tools/test54_w4.py <src_tree>
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed.
Real packages from UAK_REAL_PACKAGES are read as data only (nothing there is executed); SKIP lines without it.
"""
import contextlib
import errno
import glob
import gzip
import importlib.util
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(HERE)            # testpaths.py sits next to this script (appended: the standard library wins)
import testpaths  # noqa: E402
FIXTURES = testpaths.FIXTURES
SRC = testpaths.src_tree(sys.argv)
UAK = os.path.join(SRC, "content", "runtime", "uak.py")
DL = testpaths.REAL_PACKAGES
TEMPLATE = os.path.join(FIXTURES, "proj_template")
FAILS = []


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


uak = load("uak_under_test_w4", UAK)
mk = load("make_impact_fixtures_w4", os.path.join(HERE, "make_impact_fixtures.py"))
WORK = testpaths.work_dir("test54_w4_")


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else "\n     " + str(detail)[:1500]))
    if not cond:
        FAILS.append(name)


def project(name, overlay=False):
    root = os.path.join(WORK, name)
    testpaths.copy_fixture(TEMPLATE, root)
    if overlay:
        over = os.path.join(WORK, "_overlay")
        if not os.path.isdir(over):
            mk.build(over)
        for dirpath, _, files in os.walk(over):
            for f in files:
                if f == "README.md" and dirpath == over:
                    continue
                src = os.path.join(dirpath, f)
                dst = os.path.join(root, os.path.relpath(src, over))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
    os.makedirs(os.path.join(root, "AgentKit", ".local"), exist_ok=True)
    return root


def local(proj, name):
    return os.path.join(proj, "AgentKit", ".local", name)


def write(path, text, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, encoding="utf-8") as f:
        f.write(text)


@contextlib.contextmanager
def inproc(proj, env=None):
    """uak.main in this process with UAK_PROJECT_DIR=proj; yields (stdout, stderr) buffers."""
    saved = dict(os.environ)
    os.environ["UAK_PROJECT_DIR"] = proj
    os.environ["UAK_OFFLINE"] = "1"
    os.environ.update(env or {})
    uak._UPLUGIN_INDEX.clear()
    out, err = io.StringIO(), io.StringIO()
    old = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = out, err
    try:
        yield out, err
    finally:
        sys.stdout, sys.stderr = old
        os.environ.clear()
        os.environ.update(saved)


def uak_main(proj, *args):
    with inproc(proj) as (out, err):
        rc = uak.main(list(args))
    return rc, out.getvalue(), err.getvalue()


def err_line(key_type, func, msg, t="2026-11-09T10:00:00", ver="5.4", command="impact"):
    frames = ["main:1", "cmd_%s:2" % command, "%s:3" % func]
    return json.dumps({"t": t, "uak": ver, "command": command, "type": key_type, "message": msg, "frames": frames,
                       "key": uak._error_group_key(key_type, frames, msg)}) + "\n"


# ------------------------------------------------------------------------------------------------ 18: --add numbers
def t_numbering():
    proj = project("numbering")
    P = uak.Project(proj)
    uak_main(proj, "problems", "--add", "first", "--kind", "bug", "--text", "one")
    uak_main(proj, "problems", "--add", "second", "--kind", "bug", "--text", "two")
    rc, out, err = uak_main(proj, "problems")
    state = json.load(open(local(proj, "kit-problems.json")))
    check("18 a report stamps the last item number", rc == 0 and state.get("last_item") == 2, (rc, out, err, state))
    open(local(proj, "kit-feedback.md"), "w").close()           # the owner empties the file after sending a report
    rc, out, err = uak_main(proj, "problems", "--add", "new after cleanup", "--kind", "bug", "--text", "three")
    check("18 after the file was emptied, --add numbers past the stamp (item 3)",
          "Filed item 3" in out and uak.unreported_counts(P) == (0, 1), (out, uak.unreported_counts(P)))
    os.remove(local(proj, "kit-feedback.md"))
    rc, out, err = uak_main(proj, "problems", "--add", "after delete", "--kind", "bug", "--text", "four")
    check("18 after the file was deleted, --add still numbers past the stamp",
          "Filed item 3" in out, out)                           # 3 was never reported, so 3 again is fine
    rc, out, err = uak_main(proj, "problems")
    text = ("Quoting the plan:\n### 1. The trigger\nis wrong.\n## Errors uak recorded (0 new groups)\nNone.\n"
            "   # indented heading")
    rc, out, err = uak_main(proj, "problems", "--add", "plan quote", "--kind", "rule-gap", "--text", text)
    rc2, out2, err2 = uak_main(proj, "problems", "--add", "later real bug", "--kind", "bug", "--text", "five")
    items = uak._feedback_items(P)
    check("18 a heading inside TEXT does not split the item or reset the numbering",
          "Filed item 4" in out and "Filed item 5" in out2 and [n for n, _t, _x in items] == [3, 4, 5]
          and "is wrong." in items[1][2], (out, out2, [(n, t) for n, t, _x in items]))
    raw = open(local(proj, "kit-feedback.md"), encoding="utf-8").read()
    check("18 heading lines in TEXT are stored escaped (they read the same in Markdown)",
          "\n\\### 1. The trigger\n" in raw and "\n\\## Errors uak recorded" in raw and "\n   \\# indented" in raw, raw)
    rc, show, err = uak_main(proj, "problems", "--show")
    heads = [l for l in show.splitlines() if l.startswith("## ")]
    check("18 report --show: both items, and item text opens no report section",
          "### 4. plan quote" in show and "### 5. later real bug" in show and "(2 new)" in show
          and heads == ["## Items filed by the Director (2 new)", "## Errors uak recorded (0 new groups)",
                        "## Health (uak doctor)", "## Graph plugin self-test"], (heads, show[:1500]))


# ------------------------------------------------------------------------------------------------ 19: the group cap
def t_cap():
    proj = project("cap")
    P = uak.Project(proj)
    cur = uak.UAK_VERSION                                    # the running kit's groups come first
    major, minor = cur.split(".")
    old = "%s.%d" % (major, int(minor) - 1)
    lines = [err_line("ValueError", "f%d" % i, "bad %s" % chr(65 + i % 26) * (1 + i // 26), ver=cur)
             for i in range(30)]
    lines += [err_line("ValueError", "g%d" % i, "old %s" % chr(65 + i), ver=old) for i in range(15)]
    write(local(proj, "uak-errors.jsonl"), "".join(lines))
    check("19 45 distinct groups are waiting", uak.unreported_counts(P) == (45, 0), uak.unreported_counts(P))
    rc, out, err = uak_main(proj, "problems")
    files = glob.glob(local(proj, os.path.join("problems", "kit-problems-*.md")))
    body = open(files[0], encoding="utf-8").read() if files else ""
    shown = [l for l in body.splitlines() if l.startswith("- ValueError")]
    state = json.load(open(local(proj, "kit-problems.json")))
    check("19 the report shows 40 groups (current first, older ones kept in) and stamps only those 40",
          len(shown) == 40 and sum("kit %s" % cur in l for l in shown) == 25 and sum("kit %s" % old in l for l in shown) == 15
          and all("kit %s" % cur in l for l in shown[:25]) and len(state.get("groups") or []) == 40
          and "(45 new groups, 40 in this file)" in body and "5 more group(s) are not in this file" in body,
          (len(shown), len(state.get("groups") or []), body[:800]))
    check("19 the command's counts match the file and say what is left",
          "40 new error group(s)" in out and "5 more error group(s) did not fit" in out, out)
    check("19 the groups not written stay unreported, so the reminder stays on",
          uak.unreported_counts(P) == (5, 0) and uak.report_reminder(P) == uak.REPORT_REMINDER,
          uak.unreported_counts(P))
    rc, out, err = uak_main(proj, "problems")
    check("19 the next report carries the rest, then nothing is waiting",
          "5 new error group(s)" in out and uak.unreported_counts(P) == (0, 0) and "did not fit" not in out, out)


# ------------------------------------------------------------------------------------------------ 20: grouping keys
def t_groups():
    proj = project("groups")
    P = uak.Project(proj)
    hl = ["2026-11-09T10:00:0%d pre-tool claude: KeyError: 'tool_input' [uak 5.4 at decide:5555]" % 1,
          "2026-11-09T10:00:02 pre-tool cursor: KeyError: 'tool_input' [uak 5.4 at decide:5555]",
          "2026-11-09T10:00:03 post-tool gemini: KeyError: 'paths' [uak 5.4 at decide:5601]",
          "2026-11-09T10:00:04 pre-tool claude: TypeError: 'NoneType' object is not iterable [uak 5.4 at decide:5560]",
          "2026-11-09T10:00:05 pre-tool claude: TypeError: expected str, bytes or os.PathLike object, not NoneType "
          "[uak 5.4 at decide:5590]",
          "2026-11-09T10:00:06 pre-tool claude: KeyError: tool_input",                    # a 5.3 line: no suffix
          "2026-11-09T10:00:07 touched log not writable: [Errno 13] Permission denied: '/a/b/touched.jsonl'",
          "2026-11-09T10:00:08 touched log not writable: [Errno 13] Permission denied: '/c/d/touched.jsonl'"]
    write(local(proj, "hooks.log"), "\n".join(hl) + "\n")
    groups = uak._error_groups(P)
    keyerr = [g for k, g in groups.items() if g["type"] == "KeyError" and g["frames"]]
    check("20 one hook fault in several events and agents is one group, listing where it happened",
          len(keyerr) == 1 and keyerr[0]["count"] == 3 and keyerr[0]["where"] == [
              "hook pre-tool claude", "hook pre-tool cursor", "hook post-tool gemini"] and keyerr[0]["versions"] == ["5.4"],
          [(k, g["count"], g["where"]) for k, g in groups.items()])
    typeerr = [g for g in groups.values() if g["type"] == "TypeError"]
    check("20 two different hook faults of one type in one function are two groups",
          len(typeerr) == 2 and all(g["count"] == 1 for g in typeerr), [(k, g["count"]) for k, g in groups.items()])
    old = [g for g in groups.values() if g["type"] == "KeyError" and not g["frames"]]
    check("20 a 5.3 catch-all line (no version) still parses: type, message, kit ?",
          len(old) == 1 and old[0]["message"] == "tool_input" and old[0]["versions"] == [], old)
    notes = [g for g in groups.values() if g["type"] == "touched log not writable"]
    check("20 a plain hooks.log note with different paths is one group", len(notes) == 1 and notes[0]["count"] == 2,
          [(k, g["type"], g["count"]) for k, g in groups.items()])
    write(local(proj, "uak-errors.jsonl"), err_line("OSError", "read_text", "[Errno 2] gone: '/x/y'", command="impact")
          + err_line("OSError", "read_text", "[Errno 2] gone: '/z'", command="touched"))
    groups = uak._error_groups(P)
    u = [g for k, g in groups.items() if k.startswith("uak|")]
    check("20 uak errors: one helper fault from two commands is one group naming both commands",
          len(u) == 1 and u[0]["count"] == 2 and u[0]["where"] == ["uak impact", "uak touched"], u)
    rc, show, err = uak_main(proj, "problems", "--show")
    line = [l for l in show.splitlines() if l.startswith("- KeyError") and "decide" in l]
    check("20 the report line names the events and agents and the frame",
          len(line) == 1 and "in hook pre-tool claude, hook pre-tool cursor, hook post-tool gemini" in line[0]
          and line[0].endswith("; at decide:5555") and "kit 5.4" in line[0], line or show[:1500])


# ------------------------------------------------------------------------------------------------ 21: masked header
def _tokens(masked):
    return masked.split(" ")


def t_mask():
    tmp = os.path.join(WORK, "mask")
    os.makedirs(tmp)
    head = mk.TAG + struct.pack("<iiii", -8, 864, 522, 1012) + b"\x11\x22\x33\x44" * 40
    path_name = mk.fstring("/Game/Ennemis/BP_Ennemi_\u00c9lite")
    pad = b"\x05\x00\x00\x00" * ((500 - len(head) - len(path_name)) // 4)
    cjk = mk.fstring("/Game/\u654c\u4eba/BP_\u654c\u4eba_\u5141\u8bb8")       # starts before byte 512, ends after
    data = head + path_name + pad + cjk + b"\x01\x00\x00\x00" * 300
    f = os.path.join(tmp, "x.uasset")
    with open(f, "wb") as fh:
        fh.write(data)
    out = uak._masked_header(f)
    tok = _tokens(out)
    p1 = len(head)
    n1 = -struct.unpack_from("<i", data, p1)[0]
    p2 = len(head) + len(path_name) + len(pad)
    check("21 a UTF-16 package path in the shown bytes is masked; its length and terminator stay",
          len(tok) == 512 and all(t == ".." for t in tok[p1 + 4:p1 + 4 + 2 * n1 - 2])
          and tok[p1:p1 + 4] == ["%02x" % b for b in data[p1:p1 + 4]] and tok[p1 + 2 * n1 + 2:p1 + 2 * n1 + 4]
          == ["00", "00"], out[:600])
    check("21 a UTF-16 name that crosses byte 512 is masked up to the cut",
          p2 + 4 < 512 and all(t == ".." for t in tok[p2 + 4:512]), tok[p2:512])
    visible = bytes(int(t, 16) for t in tok if t != "..")
    leaks = [s for s in ("/Game/Ennemis/BP_Ennemi_\u00c9lite", "Ennemi", "\u654c\u4eba", "lite")
             if s.encode("utf-16-le")[:6] in visible]
    check("21 no UTF-16 name bytes remain visible", not leaks, leaks)
    check("21 the tag and version numbers stay readable", tok[:8] == ["c1", "83", "2a", "9e", "f8", "ff", "ff", "ff"],
          tok[:8])
    real = sorted(glob.glob(os.path.join(DL, "**", "*.uasset"), recursive=True)
                  + glob.glob(os.path.join(DL, "**", "*.umap"), recursive=True))
    if not real:
        testpaths.skip("test54_w4 real-package mask check: no real packages (set UAK_REAL_PACKAGES)")
        return
    bad = []
    for path in real:
        with open(path, "rb") as fh:
            raw = fh.read(512)
        tok = _tokens(uak._masked_header(path))
        if len(tok) != len(raw):
            bad.append((path, "length"))
            continue
        vis = bytearray(int(t, 16) if t != ".." else 0 for t in tok)
        if re.search(rb"(?:[\x20-\x7e]\x00){3,}", bytes(vis)) or re.search(rb"[\x20-\x7e]{3,}", bytes(vis)):
            bad.append((path, "text left"))
        if tok[:4] != ["%02x" % b for b in raw[:4]]:
            bad.append((path, "tag masked"))
    check("21 real 4.26-5.7 packages (%d): masked output has the right length, no text left, tag readable"
          % len(real), not bad, bad[:5])


# ------------------------------------------------------------------------------------------------ 22/30/35: setup
def t_setup_reminder():
    sys.path.insert(0, os.path.join(SRC, "src"))
    try:
        from agentkit import cli
    except Exception as exc:  # noqa: BLE001
        check("22 the generator's cli module imports", False, exc)
        return

    class Obj(object):
        pass

    proj = project("setupremind")
    tools = os.path.join(proj, "AgentKit", "tools")
    os.makedirs(tools)
    shutil.copy2(UAK, os.path.join(tools, "uak.py"))
    write(os.path.join(proj, "AgentKit", "project.json"), json.dumps({"project": {"name": "MyGame"}}))
    s = Obj()
    s.state, s.project = Obj(), Obj()
    s.state.dir = os.path.join(proj, "AgentKit")
    s.project.dir = proj
    P = uak.Project(proj)

    def both():
        saved = sys.dont_write_bytecode
        a = cli.Session.kit_report_waiting(s)
        return a, bool(uak.report_reminder(P)), sys.dont_write_bytecode == saved

    check("22 nothing waiting: setup and uak agree (no reminder)", both() == (False, False, True), both())
    write(local(proj, "hooks.log"), "2026-11-09T10:00:00 pre-tool claude: KeyError: 'x' [uak 5.4 at decide:1]\n")
    check("22 an error only in hooks.log: setup reminds, like uak start", both() == (True, True, True), both())
    rc, out, err = uak_main(proj, "problems")
    check("22 after a report: no reminder from either", both() == (False, False, True), (both(), out))
    write(local(proj, "hooks.log"), "2026-11-09T11:00:00 pre-tool cursor: KeyError: 'y' [uak 5.4 at decide:1]\n", "a")
    write(local(proj, "uak-errors.jsonl"), "")
    check("22 a reported fault that happens again: no reminder from either (setup used to remind)",
          both() == (False, False, True), both())
    uak_main(proj, "problems", "--add", "t", "--kind", "bug", "--text", "x")
    check("22 a filed item: setup reminds", both() == (True, True, True), both())
    caches = [d for d, _dirs, _f in os.walk(os.path.join(proj, "AgentKit")) if os.path.basename(d) == "__pycache__"]
    check("22 loading the project's uak.py leaves no __pycache__ in the project", not caches, caches)
    with open(os.path.join(tools, "uak.py"), "w") as f:
        f.write("def report_reminder(:\n")
    check("22 a broken uak.py only skips the reminder", both()[0] is False and both()[2], both())
    with open(os.path.join(tools, "uak.py"), "w") as f:
        f.write("UAK_VERSION = '5.3'\n")                       # an old uak.py without report_reminder
    check("22 an old uak.py without the rule only skips the reminder", both()[0] is False, both())
    os.remove(os.path.join(tools, "uak.py"))
    check("22 no uak.py: no reminder, no error", both()[0] is False, both())


# ------------------------------------------------------------------------------------------------ 23: long hook message
def t_hook_suffix():
    proj = project("hooksuffix")
    old = uak._hook_payload

    def boom(a):
        raise ValueError("x" * 5000)
    uak._hook_payload = boom
    try:
        rc, out, err = uak_main(proj, "hook", "pre-tool", "--agent", "claude")
    finally:
        uak._hook_payload = old
    line = open(local(proj, "hooks.log"), encoding="utf-8").read().splitlines()[-1]
    g = list(uak._error_groups(uak.Project(proj)).values())
    check("23 a 5000-character hook message keeps the [uak VERSION at FRAME] suffix",
          rc == 0 and re.search(r" \[uak %s at cmd_hook:\d+\]$" % re.escape(uak.UAK_VERSION), line) is not None
          and len(g) == 1 and g[0]["versions"] == [uak.UAK_VERSION] and g[0]["frames"][0].startswith("cmd_hook:")
          and len(line) < 600,
          (rc, line[-120:], g))


# ------------------------------------------------------------------------------------------------ 24/28: redaction
def t_redact():
    saved = dict(os.environ)
    try:
        os.environ.update({"USER": "max", "USERNAME": "max", "COMPUTERNAME": "dev", "UAK_OFFLINE": "1",
                           "P4PORT": "ssl:perforce.studio.com:1666", "P4CLIENT": "max_MyGame_ws", "P4USER": "max"})

        class Proj(object):
            dir = os.path.join(os.sep, "srv", "work", "Lyra")
            name = "Lyra"
        r = uak._redactor(Proj())
        keep = ["uak impact stopped at --max-seconds 45; the Maximum was 45 s",
                "- Added: 2026-11-09T12:04:15 (kit 5.4)",
                "see uak.py:8123, Foo.cpp:12 and cmd_report:8593",
                "the uak-impact skill (AgentKit/skills/uak-impact/SKILL.md) and/or Config/DefaultEngine.ini; 3/4",
                "device and devices; timeout; administrator; lyrical",
                "/Game/Maps/L_Main and /Script/Engine.Actor"]
        bad = [(t, r(t)) for t in keep if r(t) != t]
        check("24/28 ordinary words, ISO times, file:line, relative and Unreal paths come through unchanged",
              not bad, bad)
        gone = {"C:\\Users\\max\\p4\\Acme\\x.txt": ["max", "Acme"], "/home/max/p4/Acme/x": ["max", "Acme"],
                "TCP connect to ssl:other.studio.com:1666 failed": ["other.studio"],
                "connect to perforce:1666.": ["perforce:"], "10.0.0.5:1666": ["10.0.0.5"],
                "P4PORT=ssl:perforce.studio.com:1666": ["perforce.studio"], "client max_MyGame_ws": ["MyGame_ws"],
                "user max's files, max@studio.com": ["max'", "max@"], "on dev and DEV-01": [" dev "],
                "ALyraCharacter in /srv/work/Lyra/Source/Lyra": ["Lyra", "/srv"],
                "file=/srv/x 'C:\\\\Users\\\\max\\\\x'": ["/srv", "Users"]}
        leaks = [(t, r(t)) for t, words in gone.items() for w in words if w in r(t)]
        check("24/28 user, computer, project, Perforce values, hosts and absolute paths are still replaced",
              not leaks, leaks)
        m = r("Content/Studio/X.uasset failed at /Game/Studio/X; /Script/Lyra.Foo", True)
        check("24/28 machine text: project-relative paths and asset paths go",
              "Studio" not in m and "Lyra" not in m and "<project-path>" in m and "<asset>" in m, m)
        game = type("G", (), {"dir": "/srv/w/Game", "name": "Game"})()
        rg = uak._redactor(game)
        check("28 a project called Game does not hide /Game paths or Gameplay",
              rg("/Game/Maps and Gameplay tags") == "/Game/Maps and Gameplay tags", rg("/Game/Maps and Gameplay tags"))
    finally:
        os.environ.clear()
        os.environ.update(saved)
    proj = project("redact")
    rc, out, err = uak_main(proj, "problems", "--add", "impact missed a config link", "--kind", "rule-gap",
                            "--text", "The skill (AgentKit/skills/uak-impact/SKILL.md) and/or Config/DefaultEngine.ini;"
                                      " see uak.py:8123 and " + proj + "/Content/X")
    rc, show, err = uak_main(proj, "problems", "--show")
    added = re.search(r"^- Added: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d \(kit [\d.]+\)$", show, re.M)
    check("24/28 report --show: the Kind and Added lines verbatim, the item text intact, the project path replaced",
          added is not None and "- Kind: rule-gap" in show and "(AgentKit/skills/uak-impact/SKILL.md) and/or "
          "Config/DefaultEngine.ini; see uak.py:8123 and <project><path>" in show and proj not in show, show[:1200])


# ------------------------------------------------------------------------------------------------ 25: broken pipe
def t_broken_pipe():
    proj = project("bp")
    rows = [json.dumps({"t": "2026-11-09T10:%02d:%02d" % (i // 60 % 60, i % 60), "event": "post-tool",
                        "agent": "claude", "who": "uak-qa-engineer", "tool": "Edit", "kind": "edit",
                        "paths": ["Source/MyGame/F%04d.cpp" % i], "session": "s1"}) for i in range(3000)]
    write(local(proj, "touched.jsonl"), "\n".join(rows) + "\n")
    env = dict(os.environ, UAK_PROJECT_DIR=proj, UAK_OFFLINE="1")
    codes, errs = [], []
    for _ in range(3):
        p = subprocess.run(["bash", "-c", '"$0" -I -B "$1" touched --all | head -1 > /dev/null; '
                                          'echo "rc=${PIPESTATUS[0]}" >&2', sys.executable, UAK],
                           env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        e = p.stderr.decode("utf-8", "replace")
        errs.append(e)
        codes.append(int(re.search(r"rc=(\d+)", e).group(1)) if re.search(r"rc=(\d+)", e) else None)
    check("25 `uak touched --all | head -1`: no traceback, nothing recorded, exit 141 when the pipe closed",
          141 in codes and set(codes) <= {0, 141} and not any("Traceback" in e or "Exception ignored" in e
                                                                for e in errs)
          and not os.path.exists(local(proj, "uak-errors.jsonl")), (codes, errs))
    out = io.StringIO()
    old = sys.stdout
    sys.stdout = out
    try:
        a = uak._output_gone(OSError(errno.EINVAL, "Invalid argument: 'bad:name'"))
        b = uak._output_gone(OSError(errno.EPIPE, "Broken pipe"))
        c = uak._output_gone(ValueError("x"))
    finally:
        sys.stdout = old
    check("25 an EINVAL/EPIPE error while stdout and stderr still work is a kit fault (recorded)",
          (a, b, c) == (False, False, False), (a, b, c))
    proj2 = project("bp2")
    old_cmd = uak.cmd_touched

    def boom(ctx, args):
        raise OSError(errno.EINVAL, "Invalid argument")
    uak.cmd_touched = boom
    try:
        try:
            uak_main(proj2, "touched")
            raised = False
        except OSError:
            raised = True
    finally:
        uak.cmd_touched = old_cmd
    check("25 a real OSError in a command is still recorded and raised",
          raised and "OSError" in open(local(proj2, "uak-errors.jsonl")).read(), raised)


# ------------------------------------------------------------------------------------------------ 29: cache line
def t_cache_line():
    proj = project("cacheline", overlay=True)
    P = uak.Project(proj)
    cpath = local(proj, "impact-cache.json.gz")

    def line():
        uak._UPLUGIN_INDEX.clear()
        return uak.impact_probe(uak.Project(proj), max_seconds=5, max_packages=2)["cache"]
    l0 = line()
    check("29 no cache yet: the line says so and that a run reads every package",
          l0 == "impact cache: none yet; a `uak impact` run now would read all 10 packages and build it", l0)
    env = dict(os.environ, UAK_PROJECT_DIR=proj, UAK_OFFLINE="1")
    subprocess.run([sys.executable, "-I", "-B", UAK, "impact", "AMyCharacter"], env=env, cwd=proj,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    before = open(cpath, "rb").read()
    l1 = line()
    check("29 a full cache: every package would come from it",
          re.match(r"^impact cache: 10 packages \(\d+\.\d MB, written \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d, loaded in "
                   r"\d+\.\d s\); a run now would take 10 from it and read 0$", l1) is not None, l1)
    hero = os.path.join(proj, "Content", "Blueprints", "BP_Hero.uasset")
    st = os.stat(hero)
    os.utime(hero, ns=(st.st_atime_ns, st.st_mtime_ns + 5 * 10 ** 9))
    l2 = line()
    check("29 a changed package counts as one to read; the probe leaves the cache as it was",
          l2.endswith("take 9 from it and read 1") and open(cpath, "rb").read() == before, l2)
    with open(cpath, "wb") as f:
        f.write(b"not gzip")
    l3 = line()
    check("29 a damaged cache is named", l3.startswith("impact cache: damaged or unreadable (")
          and l3.endswith("read all 10 packages and rebuild it"), l3)
    with inproc(proj) as (out, err):
        lines = uak.report_scan_probe(P)
    check("29 the report's probe section carries the cache line", any(x.startswith("impact cache: ") for x in lines),
          lines)
    os.remove(cpath)
    with inproc(proj) as (out, err):
        rc = uak.main(["problems"])
    body = open(glob.glob(local(proj, os.path.join("problems", "kit-problems-*.md")))[0], encoding="utf-8").read()
    check("29 the written report has the impact cache line under the probe",
          rc == 0 and "\n- impact cache: none yet;" in body, body[-800:])


# ------------------------------------------------------------------------------------------------ 31/32: text
def t_text():
    # 7.8: the report skill (touched-files-list until 7.7), in plain words
    skill = open(os.path.join(SRC, "content", "skills", "report", "SKILL.md"), encoding="utf-8").read()
    s3 = skill.split("## 3. The template", 1)[1].split("## 4. ", 1)[0]
    s5 = skill.split("## 5. Planned report", 1)[1].split("## 6. ", 1)[0]
    check("31 section 3: the template has the Affected group between Helper files and the mistakes, with the "
          "finished statuses",
          s3.index("Helper files") < s3.index("Affected (not changed, checked)") < s3.index("Mistakes")
          and "STATUS in the finished report" in s3 and "in the finished report only when the plan had one" in s3,
          s3[:400])
    check("31 section 5: the planned report always has the Affected group, with the planned statuses",
          "- **Affected:** always" in s5 and "compile at the gate" in s5, s5)
    check("31 the description names the template", "exact template" in skill.split("---")[1])
    director = open(os.path.join(SRC, "content", "roles", "director.md"), encoding="utf-8").read()
    kit = director.split("## Kit problems", 1)[1].split("\n## ", 1)[0]
    check("32 director Kit problems: describe commands in words, not as command lines",
          "describe commands in words (a Perforce revert, a recursive delete), never as command lines or in backticks"
          in kit, kit)
    maint = open(os.path.join(SRC, "content", "kit", "MAINTAINING.md"), encoding="utf-8").read()
    check("29 MAINTAINING step 5 reads the report's impact cache line", "'impact cache' line" in maint)


def main():
    for t in (t_numbering, t_cap, t_groups, t_mask, t_setup_reminder, t_hook_suffix, t_redact, t_broken_pipe,
              t_cache_line, t_text):
        try:
            t()
        except Exception as exc:  # noqa: BLE001
            import traceback
            check("%s ran" % t.__name__, False, traceback.format_exc())
    if FAILS:
        print("work folder kept: %s" % WORK)
    else:
        shutil.rmtree(WORK, ignore_errors=True)
    print("FAILURES: %d" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
