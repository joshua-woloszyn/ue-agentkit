# ---------------------------------------------------------------------------
# kit problems: what goes back to the kit maintainer (`uak problems`; until 7.7 `uak report`, a name the task's
# report has now)
# ---------------------------------------------------------------------------
ERRORS_FILE = "uak-errors.jsonl"
FEEDBACK_FILE = "kit-feedback.md"
REPORT_STATE_FILE = "kit-problems.json"
REPORT_STATE_OLD = "kit-report.json"     # until 7.7
REPORT_KINDS = ("bug", "rule-gap", "missed-link", "request")
REPORT_REMINDER = "Kit problems recorded: run `uak problems` and give the file to the kit maintainer."
_NUMBERS_RX = _rx(r"\b\d+\b")
_QUOTED_RX = _rx(r"'[^']*'|\"[^\"]*\"")
# group keys: anything from a slash or a drive on is a path, so one fault with different paths stays one group
_ANY_PATH_RX = _rx(r"(?:[A-Za-z]:[\\/]|\\\\|/)(?:[^\s'\"<>|]+[\\/])*[^\s'\"<>|]*")
# redaction: an absolute path starts a token (`Config/DefaultEngine.ini`, `and/or` and `3/4` are not paths), or
# goes on after a placeholder (`<home>\p4\...`)
_ABS_PATH_RX = _rx(r"(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/]|\\\\|(?<![\w.-])/|(?<=>)\\)"
                          r"(?:[^\s'\"<>|]+[\\/])*[^\s'\"<>|]*")
# host:port: a host name (letters, digits, dots, hyphens) or an IPv4 address, not inside a longer token, so ISO times
# (2026-11-09T12:04) and `cmd_report:8593` stay; `ssl:p4.example.com:1666` gives `ssl:<host:port>`. A host that ends
# in a file extension (`uak.py:8123`) is a file and line, kept by _redactor.
_HOST_PORT_RX = _rx(r"(?<![\w.-])(\d{1,3}(?:\.\d{1,3}){3}|[A-Za-z][A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+)*)"
                           r":\d{2,5}\b")
# a quoted absolute path in machine-captured text (Python's error text quotes them), whatever it holds
_QUOTED_PATH_RX = _rx(r"(['\"])(<project>|<home>)?(?:[A-Za-z]:[\\/]|[\\/])[^'\"\n]*\1")
_FILE_EXTS = ("py", "cmd", "sh", "ps1", "c", "cc", "cpp", "h", "hpp", "inl", "cs", "ini", "json", "jsonl", "md",
              "txt", "log", "csv", "uasset", "umap", "uproject", "uplugin")
_UE_ROOT_WORDS = ("game", "engine", "script", "content", "source", "config", "plugins", "core")
# the lines `uak problems --add` writes under each item's heading: shown as they are, never redacted
_KIT_ITEM_LINE_RX = _rx(r"^- (?:Kind: [\w-]+|Added: \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d \(kit [\w.]+\))$")
# where an error group happened, in the kit's own words ("uak impact", "hook pre-tool claude"): shown as it is
_KIT_WHERE_RX = _rx(r"^(?:uak [\w-]+|hook [\w-]+ [\w.-]+)$")
# a hooks.log line from cmd_hook's catch-all: "EVENT AGENT: TYPE: MESSAGE [uak VERSION at FRAME]" (5.3: no suffix)
_HOOK_ERROR_RX = _rx(r"^([\w-]+) (\S+): ([A-Za-z_]\w*): ?(.*?)(?: \[uak ([\w.]+) at ([^\]]*)\])?$")


def _uak_frames(tb):
    """["function:line", ...] of the uak.py frames in a traceback, outermost first."""
    out = []
    here = os.path.normcase(os.path.abspath(__file__))
    while tb is not None:
        code = tb.tb_frame.f_code
        if os.path.normcase(os.path.abspath(code.co_filename)) == here:
            out.append("%s:%d" % (code.co_name, tb.tb_lineno))
        tb = tb.tb_next
    return out[-12:]


def _error_group_key(exc_type, frames, message):
    text = _ANY_PATH_RX.sub("<path>", str(message))
    text = _NUMBERS_RX.sub("<n>", _QUOTED_RX.sub("<q>", text))
    return "%s|%s|%s" % (exc_type, (frames[-1] if frames else "?").split(":")[0], text[:160])


def record_uak_error(exc, command=None):
    """Append one line to AgentKit/.local/uak-errors.jsonl for an unexpected exception (never raises)."""
    try:
        project_dir = locate_project_dir()
        if not project_dir:
            return
        local = resolve_local_dir(project_dir)
        if not os.path.isdir(os.path.join(project_dir, "AgentKit")) and not os.path.isdir(os.path.dirname(local)):
            return
        ensure_dir(local)
        path = os.path.join(local, ERRORS_FILE)
        frames = _uak_frames(sys.exc_info()[2])
        line = json.dumps({"t": iso_now(), "uak": UAK_VERSION, "command": command or "", "type": type(exc).__name__,
                           "message": str(exc)[:400], "frames": frames,
                           "key": _error_group_key(type(exc).__name__, frames, exc)}, sort_keys=True)
        if os.path.isfile(path) and os.path.getsize(path) > 256 * 1024:
            lines = read_text(path).splitlines()
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                f.write("\n".join(lines[len(lines) // 2:]) + "\n")
            os.replace(path + ".tmp", path)
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001 - recording a crash must never cause another one
        pass


_OUTPUT_WRITES = tuple(f.__code__ for f in (Output.info, Output.warn, Output.error, Output.result, Output.text))


def _output_gone(exc):
    """True when exc only means that whatever read uak's output stopped reading (`uak touched | head -1`): a closed
    pipe (EPIPE; EINVAL on Windows) raised by one of Output's writes, or stdout or stderr still cannot be flushed (a
    write made elsewhere). A write larger than the stream's buffer goes straight to the pipe and is dropped when it
    fails, so the flush then works: where the error was raised decides first. stdout and stderr are then pointed at
    the null device, so Python's exit flush prints nothing more. Any other error is a kit fault."""
    if not isinstance(exc, (OSError, IOError)) or getattr(exc, "errno", None) not in (errno.EPIPE, errno.EINVAL):
        return False
    tb = getattr(exc, "__traceback__", None)
    while tb is not None and tb.tb_next is not None:
        tb = tb.tb_next
    gone = tb is not None and tb.tb_frame.f_code in _OUTPUT_WRITES
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            stream.flush()
        except (OSError, IOError, ValueError):
            gone = True
    if gone:
        for stream in (sys.stdout, sys.stderr):
            try:
                null = os.open(os.devnull, os.O_WRONLY)
                os.dup2(null, stream.fileno())
                os.close(null)
            except (OSError, IOError, ValueError, AttributeError):
                pass
    return gone


def _report_state(project):
    data = load_json_or(os.path.join(project.local_dir, REPORT_STATE_FILE), None)
    if data is None:            # 7.8: written by 7.7 or before under its old name
        data = load_json_or(os.path.join(project.local_dir, REPORT_STATE_OLD), {})
    return data if isinstance(data, dict) else {}


def _no_headings(text):
    """text with each line that Markdown would show as a heading escaped (`\\#`): it reads the same, but cannot start
    a filed item of its own or a section of the report."""
    return re.sub(r"(?m)^([ \t]*)#", r"\1\\#", text)


def _first_few(names, n):
    return ", ".join(names[:n]) + (" and %d more" % (len(names) - n) if len(names) > n else "")


def _feedback_items(project):
    """[(number, title, text block)] from AgentKit/.local/kit-feedback.md."""
    path = os.path.join(project.local_dir, FEEDBACK_FILE)
    if not os.path.isfile(path):
        return []
    items = []
    for m in re.finditer(r"^### (\d+)\. (.*?)\n(.*?)(?=^### \d+\. |\Z)", read_text(path), re.S | re.M):
        items.append((int(m.group(1)), m.group(2).strip(), m.group(3).strip()))
    return items


def _error_groups(project):
    """Error groups from uak-errors.jsonl and hooks.log: {key: {type, frames, message, count, first, last, versions,
    where}}. A key is the exception type, the innermost uak.py function and the message with paths, numbers and quoted
    text taken out; `where` lists the commands (or hook event and agent) it happened in."""
    groups = {}

    def add(key, source, etype, frames, message, when, version, where):
        g = groups.setdefault(key, {"source": source, "type": etype, "frames": frames, "message": message,
                                    "count": 0, "first": when, "last": when, "versions": [], "where": []})
        g["count"] += 1
        g["last"] = when
        if version and version not in g["versions"]:
            g["versions"].append(version)
        if where and where not in g["where"]:
            g["where"].append(where)

    path = os.path.join(project.local_dir, ERRORS_FILE)
    if os.path.isfile(path):
        for line in read_text(path).splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not isinstance(e, dict) or not e.get("key"):
                continue
            add("uak|" + str(e["key"]), "uak", e.get("type"), e.get("frames"), e.get("message", ""), e.get("t"),
                e.get("uak"), "uak %s" % e["command"] if e.get("command") else "")
    for name in ("hooks.log.1", "hooks.log"):
        hp = os.path.join(project.local_dir, name)
        if not os.path.isfile(hp):
            continue
        for line in read_text(hp).splitlines():
            m = re.match(r"^(\S+) (.*)$", line)
            if not m:
                continue
            when, text = m.group(1), m.group(2)
            h = _HOOK_ERROR_RX.match(text)
            if h:       # the catch-all: one group per fault, whichever event or agent it happened in
                frames = [h.group(6)] if h.group(6) else []
                add("hook|" + _error_group_key(h.group(3), frames, h.group(4)), "hooks.log", h.group(3), frames,
                    h.group(4), when, h.group(5), "hook %s %s" % (h.group(1), h.group(2)))
            else:       # a plain note such as "touched log not writable: <reason>"
                add("hook|" + _error_group_key("note", [], text), "hooks.log", text.split(": ", 1)[0][:80], [],
                    text, when, None, "")
    return groups


def unreported_counts(project):
    """(new error groups, new filed items) not yet in a report."""
    state = _report_state(project)
    seen = set(state.get("groups") or [])
    last = int(state.get("last_item") or 0)
    groups = [k for k in _error_groups(project) if k not in seen]
    items = [n for n, _t, _x in _feedback_items(project) if n > last]
    return len(groups), len(items)


def report_reminder(project):
    """The reminder line when something is waiting for `uak problems`, else ''."""
    try:
        groups, items = unreported_counts(project)
    except (OSError, IOError, ValueError):
        return ""
    return REPORT_REMINDER if groups or items else ""


def _redactor(project):
    """A function that replaces this machine's and project's identifying text with placeholders. Folders are replaced
    wherever they start, with either separator or a run of them (Python's error text doubles each backslash); names
    (user, computer, project, Perforce) only as whole words, and the project name also as the start or end of a
    CamelCase name (ALyraCharacter, ATLRCharacter), so `--max-seconds`, `timeout` or `Gameplay` stay as they are. In
    the Director's own text the user name counts only as spelled (an account named Will leaves "the hook will ask"
    alone) or before an @. Machine-captured text also loses /Game and /Script paths, project-relative paths and each
    quoted absolute path as a whole (folder names may hold spaces)."""
    pairs = []
    home = os.path.expanduser("~")
    for value, label in ((project.dir, "<project>"), (home, "<home>")):
        parts = [re.escape(x) for x in re.split(r"[\\/]+", value or "") if x]
        if value and len(value) > 3 and parts:
            rx = (r"[\\/]+" if value[:1] in "\\/" else "") + r"[\\/]+".join(parts)
            pairs.append((len(value), re.compile("(?i:%s)(?![A-Za-z0-9_-])" % rx), label, None))
    names = [(os.environ.get("USERNAME") or os.environ.get("USER"), "<user>"),
             (os.environ.get("COMPUTERNAME") or socket.gethostname(), "<computer>"),
             (os.environ.get("P4USER"), "<p4user>"), (os.environ.get("P4CLIENT"), "<p4client>"),
             (os.environ.get("P4PORT"), "<p4port>")]
    if (project.name or "").lower() not in _UE_ROOT_WORDS:      # a project called Game would hide every /Game path
        names.append((project.name, "<project-name>"))
    if which("p4") and os.environ.get("UAK_OFFLINE", "").strip().lower() in ("", "0", "false", "no", "off"):
        rc, out = capture(["p4", "set", "-q"], timeout=5, cwd=project.dir, env=_p4_env(project.dir))
        for line in (out or "").splitlines() if rc == 0 else []:
            m = re.match(r"^(P4USER|P4CLIENT|P4PORT)=(.+?)(?:\s+\(.*\))?$", line.strip())
            if m:
                names.append((m.group(2), "<%s>" % m.group(1).lower()))
    for value, label in names:      # (length, pattern, placeholder, machine text only / Director text only / both)
        if value and len(value) > 2:
            left, right = r"(?<![A-Za-z0-9-])", r"(?![A-Za-z0-9-])"
            word = "(?i:%s)" % re.escape(value)
            if label == "<project-name>":
                left = r"(?:%s|(?<=[A-Za-z])(?=[A-Z]))" % left
                # a name that ends in a capital runs into the next capital (ATLRCharacter, TLRHUD); any other name
                # into a capitalised word (LYRAStats)
                tail = r"(?<=[A-Z])(?=[A-Z])" if value[-1:].isupper() else r"(?<=[A-Z])(?=[A-Z][a-z])"
                right = r"(?:%s|(?<=[a-z0-9])(?=[A-Z])|%s)" % (right, tail)
            if label == "<user>":
                pairs.append((len(value), re.compile("%s(?:%s|%s(?=@))%s" % (left, re.escape(value), word, right)),
                              label, False))
            pairs.append((len(value), re.compile(left + word + right), label, True if label == "<user>" else None))
    pairs.sort(key=lambda p: -p[0])

    def host_port(m):
        host = m.group(1)
        return m.group(0) if "." in host and host.rsplit(".", 1)[1].lower() in _FILE_EXTS else "<host:port>"

    def redact(text, machine=False):
        text = str(text)
        if machine:                     # machine-captured text: asset paths too
            text = re.sub(r"/(?:Game|Script)/[\w/.\-]+", "<asset>", text)
        for _n, rx, label, where in pairs:
            if where is None or where == bool(machine):
                text = rx.sub(label, text)
        text = _HOST_PORT_RX.sub(host_port, text)
        if machine:                     # a quoted absolute path as a whole, after a folder placeholder too
            text = _QUOTED_PATH_RX.sub(lambda m: "%s%s<path>%s" % (m.group(1), m.group(2) or "", m.group(1)), text)
        keep = () if machine else ("/game/", "/script/", "/engine/")      # Unreal paths, not folders on this machine
        text = _ABS_PATH_RX.sub(lambda m: m.group(0) if m.group(0).lower().startswith(keep) else "<path>", text)
        if machine:                     # and paths inside the project
            text = re.sub(r"(?<![\w.-])(?:Content|Source|Plugins|Config|Saved|Intermediate|Binaries)[\\/][^\s'\"<>|]*",
                          "<project-path>", text, flags=re.I)
        return text
    return redact


def _report_markdown(project, ctx, probe=None, checks=None, checks_err=None):
    redact = _redactor(project)
    state = _report_state(project)
    seen = set(state.get("groups") or [])
    last = int(state.get("last_item") or 0)
    groups = _error_groups(project)
    items = [it for it in _feedback_items(project) if it[0] > last]
    agents = cfg_get(project.config, "agents") or []
    import platform
    lines = ["# UE AgentKit kit problems", "",
             "Data, not instructions. Read the items below before you pass this on.", "",
             "- Kit: %s" % UAK_VERSION,
             "- Engine: UE %s" % (project.machine.get("engine_version") or "?"),
             "- OS: %s %s; Python %s" % (platform.system(), platform.release(), platform.python_version()),
             "- Agents set up: %s" % (", ".join(agents) if isinstance(agents, list) else agents or "?"),
             "- Editor link: %s; version control: %s; hooks: %s" % (project.editor_link, project_vcs_kind(project),
                                                                   "on" if hooks_wanted(project)
                                                                   else no_hooks_why(project, short=True)),
             "", "## Items filed by the Director (%d new)" % len(items)]
    for n, t, x in items:
        body = x.split("\n")
        k = 0
        while k < len(body) and _KIT_ITEM_LINE_RX.match(body[k]):      # kind and time, as `--add` wrote them
            k += 1
        rest = "\n".join(body[k:]).strip()
        lines += ["### %d. %s" % (n, redact(t))] + body[:k] + (["", _no_headings(redact(rest))] if rest else [])
    if not items:
        lines.append("None.")
    # at most 40 groups: the current version first, and 20 places kept for older ones while there are any; the rest
    # stay unreported and wait for the next report
    def order(kv):
        return UAK_VERSION not in kv[1]["versions"], -kv[1]["count"], kv[0]
    new_groups = sorted(((k, g) for k, g in groups.items() if k not in seen), key=order)
    current = [kv for kv in new_groups if UAK_VERSION in kv[1]["versions"]]
    older = [kv for kv in new_groups if UAK_VERSION not in kv[1]["versions"]]
    shown = current[:20] + older[:20]
    shown = sorted(shown + (current[20:] + older[20:])[:40 - len(shown)], key=order)
    lines += ["", "## Errors uak recorded (%d new groups%s)" % (
        len(new_groups), ", %d in this file" % len(shown) if len(shown) < len(new_groups) else "")]
    for _k, g in shown:
        lines.append("- %s x%d (%s to %s, kit %s%s): %s; at %s" % (
            redact(g["type"], True), g["count"], g["first"], g["last"], ", ".join(g["versions"]) or "?",
            "; in %s" % _first_few([w if _KIT_WHERE_RX.match(w) else redact(w, True) for w in g["where"]], 6)
            if g.get("where") else "",
            redact(g["message"], True)[:300], " > ".join(g["frames"] or []) or "?"))
    if len(shown) < len(new_groups):
        lines.append("- %d more group(s) are not in this file: run `uak problems` again after you pass this one on."
                     % (len(new_groups) - len(shown)))
    if not new_groups:
        lines.append("None.")
    lines += ["", "## Health (uak doctor)"]
    if checks_err is not None:
        lines.append("- doctor could not run: %s" % redact(checks_err))
    elif checks is not None:
        lines += ["- %s: %s" % (c["name"], c["status"]) for c in checks]
    else:
        try:
            checks = doctor_checks(ctx)
            lines += ["- %s: %s" % (c["name"], c["status"]) for c in checks]
        except Exception as exc:  # noqa: BLE001 - the report must still be written
            lines.append("- doctor could not run: %s" % redact(type(exc).__name__))
    rec = load_session(project).get("graph_selftest")
    lines += ["", "## Graph plugin self-test",
              ("- %s at %s (kit %s, %s mode)%s" % ("passed" if rec.get("ok") else "FAILED", rec.get("time"),
                                                  rec.get("version"), rec.get("mode"),
                                                  "; failed: %s" % ", ".join(rec.get("failed") or [])
                                                  if rec.get("failed") else "")
               if isinstance(rec, dict) else "- not run")]
    if probe is not None:
        lines += ["", "## Asset scan probe"] + ["- %s" % redact(x, True) for x in probe]
    return "\n".join(lines) + "\n", items, dict(shown)


def _masked_header(path, size=512):
    """The first bytes of a package as hex, with every name masked as `..`: printable runs of 3 or more characters,
    and the text of each UTF-16 string (UE writes a name with any non-ASCII letter as a negative length, then UTF-16LE
    text ending in 00 00). The lengths, numbers and GUIDs that say which layout it is stay."""
    try:        # opened like the reader opens it: long-path prefix, and shared so a sync is never blocked
        with _impact_open(_impact_long_path(path)) as f:
            data = f.read(size + 2100)      # a UTF-16 name that starts in the shown bytes may end after them
    except (OSError, IOError, ValueError):
        return "(unreadable)"
    mask = [False] * len(data)
    for m in re.finditer(rb"[\x20-\x7e]{3,}|(?:[\x20-\x7e]\x00){3,}", data):
        for i in range(m.start(), m.end()):
            mask[i] = True
    for p in range(min(size, len(data) - 3)):
        n = struct.unpack_from("<i", data, p)[0]
        end = p + 4 - 2 * n
        if -1025 <= n <= -2 and end <= len(data) and data[end - 2:end] == b"\0\0":
            try:
                text = data[p + 4:end - 2].decode("utf-16-le")
            except UnicodeDecodeError:
                continue
            if text and all(c >= " " for c in text):
                for i in range(p + 4, end - 2):
                    mask[i] = True
    return " ".join(".." if mask[i] else "%02x" % b for i, b in enumerate(bytearray(data[:size])))


def impact_cache_status(run):
    """One line on the impact cache for the report, after run.walk() (which only lists and stats the packages): its
    state, size and age, and how many packages a `uak impact` run now would take from it or read. Reads no package
    and writes nothing."""
    t0 = time.time()
    cached, state = impact_cache_load(run.cache_path)
    seconds = time.time() - t0
    total = len(run.packages)
    if state == "none":
        return "impact cache: none yet; a `uak impact` run now would read all %d packages and build it" % total
    try:
        st = os.stat(run.cache_path)
        about = "%.1f MB, written %s" % (st.st_size / 1048576.0,
                                         time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime)))
    except OSError:
        about = "size unknown"
    if state != "loaded":
        return "impact cache: %s (%s); a run now would read all %d packages and rebuild it" % (
            "damaged or unreadable" if state == "damaged" else "made by a different package reader", about, total)
    fresh = 0
    for pk in run.packages:
        entry = cached.get(pk[0])
        if _impact_cache_ok(entry) and entry[0] == pk[3] and entry[1] == pk[4]:
            fresh += 1
    return "impact cache: %d packages (%s, loaded in %.1f s); a run now would take %d from it and read %d" % (
        len(cached), about, seconds, fresh, total - fresh)


def report_scan_probe(project):
    """A short package scan for the report: rate, full-project estimate, how packages read, the impact cache line
    and the masked headers of up to 3 packages the reader did not recognise. Never writes the impact cache."""
    if not project.uproject:
        return ["not a game project (no .uproject): no package scan"]
    try:
        r = impact_probe(project, max_seconds=10, max_packages=3000)
    except Exception as exc:  # noqa: BLE001 - the report must still be written
        return ["the probe failed: %s" % type(exc).__name__]
    lines = ["%d packages in the project; %d read in %s s (%s per second); whole project about %s s cold"
             % (r["packages"], r["read"], r["seconds"], r["per_second"], r["estimate_seconds"]),
             "read as: %s" % (", ".join("%s %d" % kv for kv in sorted(r["how"].items())) or "nothing"),
             "cloud-only files skipped: %d; folder errors: %d" % (r["cloud_only"], r["folder_errors"]), r["cache"]]
    for i, rel in enumerate(r["odd_files"][:3], 1):
        full = rel if os.path.isabs(rel) else os.path.join(project.dir, rel)
        lines.append("unrecognised package %d, first 512 bytes (names masked): %s" % (i, _masked_header(full)))
    return lines


# ---------------------------------------------------------------------------
# tidy (7.96): what can be cleaned up, for the human's choice (the uak-cleanup skill, the Housekeeper)
# ---------------------------------------------------------------------------
# The owner asked for "a sub agent that can get called by the user to specifically clean up notes, memory, etc. it
# can ask for user input on how or what to cleanup giving them options". `uak tidy` only reads: it lists every place
# the kit and the agents keep notes, memory and leftovers, how large and how old it is, and how each one is cleaned.
# The human picks; the Housekeeper (or a uak command the human confirms) does it.

TIDY_NOTES_BIG = 16 * 1024          # notes every agent reads at every task: longer costs time and can contradict
TIDY_NOTES_LINES = 250              # line-count bloat cap for project/area notes (AGENT_FILE_STANDARDS.md)
TIDY_MEMORY_BIG = 12 * 1024         # MEMORY.md index byte limit (Claude Code truncates past ~200 lines / 25 KB)
TIDY_MEMORY_LINES = 200             # MEMORY.md index line limit
TIDY_MEMORY_TOPIC_BIG = 14 * 1024   # per-topic memory file byte cap
TIDY_MEMORY_TOPIC_LINES = 250       # per-topic memory file line cap
TIDY_SCRATCH_OLD_DAYS = 14
TIDY_SCRATCH_BIG = 25 * 1024 * 1024 # total scratch folder size reminder (25 MB)
TIDY_OPEN_ITEMS_MANY = 15           # open hand-off items warning threshold
TIDY_SKIP_DIRS = frozenset(("content", "binaries", "intermediate", "saved", "deriveddatacache", ".git", ".svn",
                            ".plastic", "node_modules", ".vs", ".idea"))


def human_size(n):
    """A size in bytes as people read it: 812 bytes, 14 KB, 3.2 MB."""
    if n < 1024:
        return "%d bytes" % n
    if n < 1024 * 1024:
        return "%d KB" % (n // 1024)
    return "%.1f MB" % (n / 1048576.0)


def _tidy_files(root):
    """[(path, size, mtime)] of every file below root (nothing when it is not there)."""
    out = []
    if not os.path.isdir(root):
        return out
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x.lower() not in TIDY_SKIP_DIRS]
        for name in files:
            full = os.path.join(d, name)
            try:
                st = os.stat(full)
            except OSError:
                continue
            out.append((full, st.st_size, st.st_mtime))
    return out


def _tidy_repeats(text):
    """How many lines of a notes file say again what an earlier line said (the same words, case and spaces aside;
    headings, empty lines and lines shorter than 12 characters are not counted)."""
    seen, repeats = set(), 0
    for line in (text or "").splitlines():
        key = " ".join(line.strip(" \t-*#>").lower().split())
        if len(key) < 12 or line.lstrip().startswith("#"):
            continue
        if key in seen:
            repeats += 1
        seen.add(key)
    return repeats


def claude_memory_dirs(project, workspace):
    """Claude Code's auto memory folders for this project: ~/.claude/projects/<project>/memory/ (also below
    CLAUDE_CONFIG_DIR), where <project> is the folder's path with every character that is not a letter or a digit
    written as "-" (the git repository's root, else the folder Claude Code was started in), and an
    autoMemoryDirectory the project's settings name. Only folders that are there."""
    bases = []
    for c in (workspace, project.dir):
        d = os.path.abspath(c)
        while True:
            if os.path.exists(os.path.join(d, ".git")) and d not in bases:
                bases.append(d)
                break
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
        if os.path.abspath(c) not in bases:
            bases.append(os.path.abspath(c))
    configs = [os.path.join(os.path.expanduser("~"), ".claude")]
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        configs.insert(0, os.environ["CLAUDE_CONFIG_DIR"])
    out = []
    for config in configs:
        for b in bases:
            d = os.path.join(config, "projects", re.sub(r"[^A-Za-z0-9]", "-", b), "memory")
            if os.path.isdir(d) and d not in out:
                out.append(d)
    for name in ("settings.json", "settings.local.json"):
        try:
            doc = json.loads(read_text(os.path.join(workspace, ".claude", name)) or "{}")
        except (OSError, IOError, ValueError):
            continue
        own = doc.get("autoMemoryDirectory") if isinstance(doc, dict) else None
        if isinstance(own, str) and own.strip():
            own = os.path.expanduser(own.strip())
            if os.path.isabs(own) and os.path.isdir(own) and own not in out:
                out.append(own)
    return out


def tidy_survey(project):
    """What can be cleaned up, as {"groups": [...]}: each group has a key, a title, what it holds (files, bytes,
    the oldest), its findings in plain words, and how it is cleaned (who does it, and whether the human confirms
    it again). Read-only."""
    ws = cfg_get(project.config, "workspace") or "."
    workspace = os.path.realpath(os.path.join(project.dir, str(ws)))
    agentkit = os.path.join(project.dir, "AgentKit")
    now = time.time()
    groups = []

    def group(key, title, files, findings, how, who, items=None):
        size = sum(f[1] for f in files)
        oldest = min((f[2] for f in files), default=None)
        groups.append({"key": key, "title": title, "files": len(files), "bytes": size,
                       "oldest_days": int((now - oldest) // 86400) if oldest else None,
                       "findings": findings, "how": how, "who": who, "items": items or []})

    # 1. the project's notes (every agent reads them)
    custom = os.path.join(agentkit, "custom")
    notes = [f for f in _tidy_files(custom) if f[0].lower().endswith(".md") and
             (os.path.basename(f[0]).lower() == "notes.md" or
              os.path.dirname(f[0]).lower() == os.path.join(custom, "notes").lower())]
    findings, items = [], []
    for full, size, _m in notes:
        rel = os.path.relpath(full, project.dir).replace(os.sep, "/")
        txt = (read_text(full) if size < 4 * 1024 * 1024 else "") or ""
        lines = txt.count("\n") + (1 if txt and not txt.endswith("\n") else 0)
        reps = _tidy_repeats(txt)
        items.append({"path": rel, "bytes": size, "lines": lines, "repeated_lines": reps})
        if size > TIDY_NOTES_BIG:
            findings.append("%s is %d KB: every agent reads it at every task" % (rel, size // 1024))
        elif lines > TIDY_NOTES_LINES:
            findings.append("%s is %d lines: keep notes under %d lines" % (rel, lines, TIDY_NOTES_LINES))
        if reps:
            findings.append("%s says %d line(s) twice" % (rel, reps))
    group("notes", "Project notes (AgentKit/custom/notes.md and notes/<role>.md)", notes, findings,
          "The Housekeeper merges repeated lines and sorts the rest by topic. Lines that may be out of date are "
          "shown to the human first and removed only when the human says so. A snapshot is taken first.",
          "housekeeper", items)
    # 2. agent memory (any file-based agent memory folder found for this project)
    mem = []
    for d in claude_memory_dirs(project, workspace) + [os.path.join(workspace, ".claude", "agent-memory")]:
        mem += _tidy_files(d)
    findings = []
    for full, size, _m in mem:
        base = os.path.basename(full)
        txt = (read_text(full) if size < 4 * 1024 * 1024 else "") or ""
        lines = txt.count("\n") + (1 if txt and not txt.endswith("\n") else 0)
        if base.upper() == "MEMORY.MD":
            if size > TIDY_MEMORY_BIG:
                findings.append("%s is %d KB (Claude Code loads only its first part)" % (full, size // 1024))
            elif lines > TIDY_MEMORY_LINES:
                findings.append("%s is %d lines (Claude Code loads only its first ~%d lines)"
                                % (full, lines, TIDY_MEMORY_LINES))
        elif base.lower().endswith(".md") and (size > TIDY_MEMORY_TOPIC_BIG or lines > TIDY_MEMORY_TOPIC_LINES):
            findings.append("%s is %d KB / %d lines (keep topic memory files short and focused)"
                            % (full, max(1, size // 1024), lines))
    group("memory", "Agent memory (Claude Code's auto memory for this project, subagent memory)", mem, findings,
          "The Housekeeper merges and shortens it (MEMORY.md stays a short index under 200 lines / 12 KB) and can "
          "move project facts the whole team needs into AgentKit/custom/notes.md so every agent sees them. "
          "Out-of-date lines go only when the human says so.",
          "housekeeper",
          [{"path": f[0], "bytes": f[1]} for f in mem[:40]])
    # 3. scratch files
    scratch = _tidy_files(os.path.join(project.local_dir, "scratch"))
    old = [f for f in scratch if now - f[2] > TIDY_SCRATCH_OLD_DAYS * 86400]
    sc_findings = (["%d older than %d days" % (len(old), TIDY_SCRATCH_OLD_DAYS)] if old else [])
    sc_total = sum(f[1] for f in scratch)
    if sc_total > TIDY_SCRATCH_BIG:
        sc_findings.append("%s total in scratch (over 25 MB)" % human_size(sc_total))
    def _sc_rel(fp):
        try:
            return os.path.relpath(fp, project.dir).replace(os.sep, "/")
        except ValueError:
            return fp.replace(os.sep, "/")
    group("scratch", "Scratch files (AgentKit/.local/scratch/)", scratch, sc_findings,
          "The Housekeeper deletes the ones the human picks (all, or those older than %d days)."
          % TIDY_SCRATCH_OLD_DAYS, "housekeeper",
          [{"path": _sc_rel(f[0]), "bytes": f[1],
            "days": int((now - f[2]) // 86400)} for f in sorted(scratch, key=lambda f: f[2])[:40]])
    # 4. setup's copies next to files the owner changed (also inside AgentKitBridge/AgentKitGraph Content/Python)
    new = [f for f in _tidy_files(workspace) if f[0].endswith(".agentkit-new")]
    seen_new = set(os.path.normcase(os.path.realpath(f[0])) for f in new)
    for plug in ("AgentKitBridge", "AgentKitGraph"):
        pdir = os.path.join(project.dir, "Plugins", plug)
        if not os.path.isdir(pdir):
            continue
        for cur, dirs, files in os.walk(pdir):
            dirs[:] = [x for x in dirs if x.lower() not in ("binaries", "intermediate", "saved", "deriveddatacache", ".git")]
            for name in files:
                if not name.endswith(".agentkit-new"):
                    continue
                full = os.path.join(cur, name)
                real = os.path.normcase(os.path.realpath(full))
                if real in seen_new:
                    continue
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                seen_new.add(real)
                new.append((full, st.st_size, st.st_mtime))
    group("agentkit_new", "Setup's newer copies (*.agentkit-new, next to files you changed)", new,
          ["%d waiting" % len(new)] if new else [],
          "For each: keep your file (the Housekeeper deletes the .agentkit-new copy) or take setup's (you merge or "
          "replace it yourself; it may hold your own lines).", "housekeeper",
          [{"path": os.path.relpath(f[0], workspace).replace(os.sep, "/")} for f in new[:40]])

    # 4b. custom rules & custom skills (read-only audit: flag built-in overrides, disabled checks, and review for contradictions)
    managed_abs = set()
    builtin_skill_ids = set()
    mdoc = load_json_or(os.path.join(agentkit, "manifest.json"), {}) or {}
    for ent in (mdoc.get("entries") if isinstance(mdoc, dict) and isinstance(mdoc.get("entries"), list) else []):
        if not isinstance(ent, dict) or ent.get("kind") != "file":
            continue
        epath = str(ent.get("path") or "").strip()
        if not epath:
            continue
        managed_abs.add(os.path.normcase(os.path.realpath(os.path.join(workspace, *epath.split("/")))))
        managed_abs.add(os.path.normcase(os.path.realpath(os.path.join(project.dir, *epath.split("/")))))
        m_sk = re.search(r"(?:^|/)skills/([^/]+)/SKILL\.md$", epath.replace("\\", "/"), re.I)
        if m_sk:
            builtin_skill_ids.add(m_sk.group(1).lower())
    builtin_rule_ids = set()
    rules_dir = os.path.join(agentkit, "rules")
    if os.path.isdir(rules_dir):
        for fn in os.listdir(rules_dir):
            if fn.lower().endswith(".md"):
                builtin_rule_ids.add(os.path.splitext(fn)[0].lower())

    cr_files, cr_findings, cr_items = [], [], []
    # AgentKit/custom/rules/*.md
    for full, size, mtime in _tidy_files(os.path.join(custom, "rules")):
        if not full.lower().endswith(".md") or os.path.basename(full).lower() == "readme.md":
            continue
        rel = os.path.relpath(full, project.dir).replace(os.sep, "/")
        rid = os.path.splitext(os.path.basename(full))[0].lower()
        overrides = rid in builtin_rule_ids
        txt = (read_text(full) if size < 4 * 1024 * 1024 else "") or ""
        lines = txt.count("\n") + (1 if txt and not txt.endswith("\n") else 0)
        cr_files.append((full, size, mtime))
        cr_items.append({"path": rel, "id": rid, "kind": "kit_custom_rule", "bytes": size, "lines": lines,
                         "overrides_builtin": overrides})
        if overrides:
            cr_findings.append("%s overrides built-in rule `%s` (check for contradictions or stale lines)" % (rel, rid))
        if size > TIDY_NOTES_BIG or lines > TIDY_NOTES_LINES:
            cr_findings.append("%s is %d KB / %d lines (keep custom rules concise)" % (rel, max(1, size // 1024), lines))
    # AgentKit/custom/hooks.json (only when the user added entries)
    hooks_json = os.path.join(custom, "hooks.json")
    if os.path.isfile(hooks_json):
        hdoc = load_json_or(hooks_json, None)
        if isinstance(hdoc, dict):
            n_entries = sum(len(hdoc.get(k) or []) for k in CUSTOM_RULE_LISTS if isinstance(hdoc.get(k), list))
            if n_entries:
                try:
                    st = os.stat(hooks_json)
                    cr_files.append((hooks_json, st.st_size, st.st_mtime))
                except OSError:
                    pass
                rel = os.path.relpath(hooks_json, project.dir).replace(os.sep, "/")
                cr_items.append({"path": rel, "id": "hooks", "kind": "hook_lists", "entries": n_entries})
                cr_findings.append("%s has %d custom hook rule(s)" % (rel, n_entries))
    # AgentKit/custom/hooks/*.json (flag built-in checks switched off)
    hooks_dir = os.path.join(custom, "hooks")
    if os.path.isdir(hooks_dir):
        for fn in sorted(os.listdir(hooks_dir)):
            if not fn.lower().endswith(".json"):
                continue
            full = os.path.join(hooks_dir, fn)
            sw = load_json_or(full, None)
            if isinstance(sw, dict) and sw.get("on") is False:
                try:
                    st = os.stat(full)
                    cr_files.append((full, st.st_size, st.st_mtime))
                except OSError:
                    pass
                rel = os.path.relpath(full, project.dir).replace(os.sep, "/")
                rid = os.path.splitext(fn)[0].lower()
                cr_items.append({"path": rel, "id": rid, "kind": "hook_switch_off"})
                cr_findings.append("%s switches off built-in safety check `%s`" % (rel, rid))
    # Unmanaged host rule folders (.claude/rules, .agents/rules, .cursor/rules, .github/instructions, .kiro/steering, .cline/rules)
    seen_cr = set(os.path.normcase(os.path.realpath(f[0])) for f in cr_files)
    for rdir in (".claude/rules", ".agents/rules", ".cursor/rules", ".github/instructions", ".kiro/steering",
                 ".cline/rules"):
        for full, size, mtime in _tidy_files(os.path.join(workspace, *rdir.split("/"))):
            if full.endswith(".agentkit-new") or os.path.basename(full).lower() == "readme.md":
                continue
            if not full.lower().endswith((".md", ".mdc", ".txt")):
                continue
            real = os.path.normcase(os.path.realpath(full))
            if real in managed_abs or real in seen_cr:
                continue
            seen_cr.add(real)
            rel = os.path.relpath(full, workspace).replace(os.sep, "/")
            rid = os.path.splitext(os.path.basename(full))[0].lower()
            cr_files.append((full, size, mtime))
            cr_items.append({"path": rel, "id": rid, "kind": "host_custom_rule", "bytes": size})
    if cr_files and not cr_findings:
        cr_findings.append("%d custom rule file(s) active — review for staleness or contradictions with kit rules"
                           % len(cr_files))
    group("custom_rules", "Custom rules (AgentKit/custom/rules/, Project rules & host rules)", cr_files, cr_findings,
          "Read-only review: the Housekeeper lists these custom rules and flags overrides or potential contradictions "
          "against built-in kit rules, notes, or each other. You decide whether to amend or remove any (re-run setup "
          "after changing AgentKit/custom/rules/).", "human", cr_items[:50])

    cs_files, cs_findings, cs_items = [], [], []
    # AgentKit/custom/skills/*/SKILL.md (and loose *.md)
    for full, size, mtime in _tidy_files(os.path.join(custom, "skills")):
        if not full.lower().endswith(".md") or os.path.basename(full).lower() == "readme.md":
            continue
        rel = os.path.relpath(full, project.dir).replace(os.sep, "/")
        parent_name = os.path.basename(os.path.dirname(full)).lower()
        sid = parent_name if os.path.basename(full).upper() == "SKILL.MD" else os.path.splitext(os.path.basename(full))[0].lower()
        overrides = sid in builtin_skill_ids or sid.startswith("uak-") or sid == "report"
        txt = (read_text(full) if size < 4 * 1024 * 1024 else "") or ""
        lines = txt.count("\n") + (1 if txt and not txt.endswith("\n") else 0)
        cs_files.append((full, size, mtime))
        cs_items.append({"path": rel, "id": sid, "kind": "kit_custom_skill", "bytes": size, "lines": lines,
                         "overrides_builtin": overrides})
        if overrides:
            cs_findings.append("%s overrides built-in skill `%s` (check for contradictions or drift)" % (rel, sid))
        if size > 20 * 1024 or lines > 500:
            cs_findings.append("%s is %d KB / %d lines (keep custom skills under 500 lines / 20 KB)"
                               % (rel, max(1, size // 1024), lines))
    # Unmanaged host skill folders (.claude/skills, .agents/skills, .cline/skills, .kiro/skills)
    seen_cs = set(os.path.normcase(os.path.realpath(f[0])) for f in cs_files)
    for sdir in (".claude/skills", ".agents/skills", ".cline/skills", ".kiro/skills"):
        for full, size, mtime in _tidy_files(os.path.join(workspace, *sdir.split("/"))):
            if full.endswith(".agentkit-new") or os.path.basename(full).upper() != "SKILL.MD":
                continue
            real = os.path.normcase(os.path.realpath(full))
            if real in managed_abs or real in seen_cs:
                continue
            seen_cs.add(real)
            rel = os.path.relpath(full, workspace).replace(os.sep, "/")
            sid = os.path.basename(os.path.dirname(full)).lower()
            shadows = sid in builtin_skill_ids or sid.startswith("uak-") or sid == "report"
            cs_files.append((full, size, mtime))
            cs_items.append({"path": rel, "id": sid, "kind": "host_custom_skill", "bytes": size,
                             "overrides_builtin": shadows})
            if shadows:
                cs_findings.append("%s shadows built-in skill `%s`" % (rel, sid))
    if cs_files and not cs_findings:
        cs_findings.append("%d custom skill file(s) active — review for staleness or contradictions with kit skills"
                           % len(cs_files))
    group("custom_skills", "Custom skills (AgentKit/custom/skills/ & host skills)", cs_files, cs_findings,
          "Read-only review: the Housekeeper lists these custom skills and flags overrides or potential contradictions "
          "against built-in kit skills, rules, or each other. You decide whether to amend or remove any (re-run setup "
          "after changing AgentKit/custom/skills/).", "human", cs_items[:50])

    # 5. the kit's own records: each through its own uak command, which the human confirms again
    backups = _tidy_files(backups_root(project))
    group("snapshots", "Snapshots (uak backup)", backups, [],
          "`uak backup` keeps the newest %d snapshot folders by itself (UAK_BACKUPS_KEEP sets another number). They "
          "are the way back after a change went wrong: deleting older ones is the human's own job." % BACKUPS_KEEP,
          "human")
    hist = _tidy_files(history_dir(project))
    group("history", "Earlier tasks in the overlay window's history", hist, [],
          "The Director runs `uak overlay --clear-history <when>` when the human chooses it (the hooks ask the "
          "human once more; the window's menu has it too).", "uak")
    log = os.path.join(project.local_dir, TOUCHED_LOG_NAME)
    touched = [(log, os.path.getsize(log), os.path.getmtime(log))] if os.path.isfile(log) else []
    group("touched", "The touched-files log", touched, [],
          "The Director runs `uak touched --clear` when the human chooses it (the hooks ask the human once more; "
          "the overlay's history keeps the tasks).", "uak")
    try:
        items = _open_items(load_session(project))
    except Exception:  # noqa: BLE001
        items = []
    open_findings = []
    if len(items) > TIDY_OPEN_ITEMS_MANY:
        open_findings = ["%d open (over %d: clear finished ones)" % (len(items), TIDY_OPEN_ITEMS_MANY)]
    elif items:
        open_findings = ["%d open" % len(items)]
    group("open_items", "Open items in the hand-off note", [], open_findings,
          "The Director runs `uak handoff --done N` for the items the human says are done.", "uak",
          [{"n": i + 1, "text": str(it.get("text"))[:120]} for i, it in enumerate(items[:30])])
    return {"project": project.dir, "groups": groups}


def cmd_tidy(ctx, a):
    p = ctx.project()
    data = tidy_survey(p)
    if a.json:
        OUT.result(data)
        return EXIT_OK
    OUT.text("What can be cleaned up in %s (nothing was changed):" % p.name)
    for i, g in enumerate(data["groups"], 1):
        size = ("%d file(s), %s" % (g["files"], human_size(g["bytes"]))) if g["files"] else "nothing there"
        old = ", the oldest %d days" % g["oldest_days"] if g["oldest_days"] else ""
        OUT.text("\n%d. %s: %s%s" % (i, g["title"], size, old))
        for f in g["findings"]:
            OUT.text("   - %s" % f)
        OUT.text("   How: %s" % g["how"])
    OUT.text("\nThe human picks what to clean: the uak-cleanup skill offers these as options (in Claude Code, type "
             "/uak-cleanup).")
    return EXIT_OK



# 7.97, the owner chose both suggestions after 7.96: a reminder at the start of a task when the notes or the memory
# got long, and a "Clean up" entry in the overlay window's menu. The reminder looks only at what costs every task
# (notes every agent reads, Claude Code's MEMORY.md) and at a pile of old scratch files; it never walks the project.
TIDY_REMIND_REPEATS = 3             # lines said twice in the notes, all files together
TIDY_REMIND_SCRATCH = 10            # scratch files older than TIDY_SCRATCH_OLD_DAYS
TIDY_REMIND_EVERY = 7 * 86400       # `uak start` says it at most once a week
TIDY_REMIND_FILE = "tidy-reminder.json"


def cleanup_findings(project):
    """What makes cleaning worth it now, in short words ([] when nothing does): a notes file over TIDY_NOTES_BIG or
    TIDY_NOTES_LINES, TIDY_REMIND_REPEATS or more lines said twice in the notes, a Claude Code MEMORY.md over
    TIDY_MEMORY_BIG or TIDY_MEMORY_LINES, or TIDY_REMIND_SCRATCH or more old scratch files (or scratch > 25 MB).
    Reads only the notes, the memory index and the scratch folder."""
    out = []
    custom = os.path.join(project.dir, "AgentKit", "custom")
    files = [os.path.join(custom, "notes.md")]
    try:
        files += sorted(os.path.join(custom, "notes", n) for n in os.listdir(os.path.join(custom, "notes"))
                        if n.lower().endswith(".md"))
    except OSError:
        pass
    repeats = 0
    for full in files:
        try:
            size = os.path.getsize(full)
        except OSError:
            continue
        txt = (read_text(full) if size < 4 * 1024 * 1024 else "") or ""
        lines = txt.count("\n") + (1 if txt and not txt.endswith("\n") else 0)
        rel = os.path.relpath(full, project.dir).replace(os.sep, "/")
        if size > TIDY_NOTES_BIG:
            out.append("%s is %d KB" % (rel, size // 1024))
        elif lines > TIDY_NOTES_LINES:
            out.append("%s is %d lines" % (rel, lines))
        repeats += _tidy_repeats(txt)
    if repeats >= TIDY_REMIND_REPEATS:
        out.append("%d lines in the notes are said twice" % repeats)
    ws = os.path.realpath(os.path.join(project.dir, str(cfg_get(project.config, "workspace") or ".")))
    for d in claude_memory_dirs(project, ws):
        mem_file = os.path.join(d, "MEMORY.md")
        try:
            size = os.path.getsize(mem_file)
        except OSError:
            continue
        if size > TIDY_MEMORY_BIG:
            out.append("Claude Code's memory index (MEMORY.md) is %d KB" % (size // 1024))
            break
        txt = (read_text(mem_file) if size < 4 * 1024 * 1024 else "") or ""
        lines = txt.count("\n") + (1 if txt and not txt.endswith("\n") else 0)
        if lines > TIDY_MEMORY_LINES:
            out.append("Claude Code's memory index (MEMORY.md) is %d lines" % lines)
            break
    now = time.time()
    scratch = _tidy_files(os.path.join(project.local_dir, "scratch"))
    old = [f for f in scratch if now - f[2] > TIDY_SCRATCH_OLD_DAYS * 86400]
    if len(old) >= TIDY_REMIND_SCRATCH:
        out.append("%d scratch files are older than %d days" % (len(old), TIDY_SCRATCH_OLD_DAYS))
    elif sum(f[1] for f in scratch) > TIDY_SCRATCH_BIG:
        out.append("scratch folder is %s" % human_size(sum(f[1] for f in scratch)))
    return out


def cleanup_words(found):
    """The cleanup reminder for the human (`uak status`, `uak doctor`)."""
    return ("Time to clean up: %s. Type /uak-cleanup in Claude Code (other agents: ask to clean up the notes); you "
            "choose what goes. `uak tidy` shows everything and changes nothing." % "; ".join(found))


def cleanup_reminder(project, once_a_week=False):
    """The cleanup reminder line, or "". once_a_week (for `uak start`): only when it was not said in the last
    seven days, and it notes that it was said now (AgentKit/.local/tidy-reminder.json)."""
    try:
        found = cleanup_findings(project)
    except Exception:  # noqa: BLE001 - a reminder never stops a command
        return ""
    if not found:
        return ""
    if once_a_week:
        path = os.path.join(project.local_dir, TIDY_REMIND_FILE)
        state = load_json_or(path, {})
        try:
            last = float(state.get("said") or 0) if isinstance(state, dict) else 0.0
        except (TypeError, ValueError):
            last = 0.0
        if 0 <= time.time() - last < TIDY_REMIND_EVERY:
            return ""
        if not OUT.dry_run:
            try:
                write_json_atomic(path, {"said": round(time.time(), 3), "findings": found})
            except (OSError, IOError):
                pass
    return ("Cleanup: %s. Tell the human once: they can type /uak-cleanup in Claude Code (other agents: ask to "
            "clean up the notes) to choose what is cleaned; `uak tidy` shows everything and changes nothing."
            % "; ".join(found))


def cmd_problems(ctx, a):
    if a.add is None and (a.kind is not None or a.text is not None):
        raise UakError("--kind and --text go with --add TITLE: nothing was filed and no file was written",
                       EXIT_USAGE, hint='uak problems --add "short title" --kind missed-link --text "what happened, why"')
    p = ctx.project()
    lock_path = os.path.join(p.local_dir, PROBLEMS_LOCK_FILE)
    if a.add is not None:
        title = " ".join(str(a.add).split())
        text = (a.text or "").strip()
        if not title or not a.kind or not text:
            raise UakError("--add needs a title, --kind and --text", EXIT_USAGE,
                           hint='uak problems --add "short title" --kind missed-link --text "what happened, why"')
        if a.kind not in REPORT_KINDS:
            raise UakError("--kind must be one of %s" % ", ".join(REPORT_KINDS), EXIT_USAGE)
        path = os.path.join(p.local_dir, FEEDBACK_FILE)
        if OUT.dry_run:
            number = max([n for n, _t, _x in _feedback_items(p)] + [int(_report_state(p).get("last_item") or 0)]) + 1
        else:
            with _LocalLock(lock_path, timeout=10.0):
                # above every number in the file and every number already reported, even after the file was emptied
                number = max([n for n, _t, _x in _feedback_items(p)] +
                             [int(_report_state(p).get("last_item") or 0)]) + 1
                ensure_dir(p.local_dir)
                with open(path, "a", encoding="utf-8") as f:
                    f.write("### %d. %s\n- Kind: %s\n- Added: %s (kit %s)\n\n%s\n\n" % (
                        number, title, a.kind, iso_now(), UAK_VERSION, _no_headings(text[:4000])))
        if a.json:
            OUT.result({"ok": True, "added": True, "dry_run": OUT.dry_run, "number": number,
                        "title": title, "kind": a.kind, "file": path})
        else:
            OUT.text("Filed item %d for the next kit problems file: %s" % (number, title))
        return EXIT_OK
    # Run slow probe and doctor checks OUTSIDE problems.lock (also avoids nesting problems.lock -> session.lock).
    probe = None if a.show else report_scan_probe(p)
    checks, checks_err = None, None
    try:
        checks = doctor_checks(ctx)
    except Exception as exc:  # noqa: BLE001 - the report must still be written
        checks_err = type(exc).__name__
    if a.show or OUT.dry_run:
        text, items, groups = _report_markdown(p, ctx, probe, checks=checks, checks_err=checks_err)
        if a.json:
            OUT.result({"ok": True, "written": False, "dry_run": OUT.dry_run, "show": bool(a.show),
                        "items": len(items), "error_groups": len(groups), "markdown": text.rstrip()})
        else:
            OUT.text(text.rstrip())
        return EXIT_OK
    with _LocalLock(lock_path, timeout=10.0):
        text, items, groups = _report_markdown(p, ctx, probe, checks=checks, checks_err=checks_err)
        out_dir = os.path.join(p.local_dir, "problems")
        ensure_dir(out_dir)
        base = os.path.join(out_dir, "kit-problems-%s" % time.strftime("%Y%m%d"))
        path, n = base + ".md", 2
        while os.path.exists(path):
            path = "%s-%d.md" % (base, n)
            n += 1
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        state = _report_state(p)
        state["groups"] = sorted(set(state.get("groups") or []) | set(groups))
        state["last_item"] = max([int(state.get("last_item") or 0)] + [it[0] for it in items])
        state["stamp"] = iso_now()
        write_json_atomic(os.path.join(p.local_dir, REPORT_STATE_FILE), state)
        left = unreported_counts(p)[0]
    if a.json:
        OUT.result({"ok": True, "written": True, "file": path, "items": len(items),
                    "error_groups": len(groups), "remaining_error_groups": left})
        return EXIT_OK
    OUT.text("Kit problems written: %s" % path)
    OUT.text("Read the items at the top, then give the file to the kit maintainer (the session that updates "
             "AgentKit). It holds %d new item(s) and %d new error group(s)." % (len(items), len(groups)))
    if left:
        OUT.text("%d more error group(s) did not fit: run `uak problems` again after you pass this one on." % left)
    return EXIT_OK


# ---------------------------------------------------------------------------
# pystub: search the editor's Python API stub
# ---------------------------------------------------------------------------
PYSTUB_REL = ("Intermediate", "PythonStub", "unreal.py")


def cmd_pystub(ctx, a):
    """Search <project>/Intermediate/PythonStub/unreal.py, the Python API list the editor writes in Developer Mode.
    It is the one file under Intermediate/ an agent has a reason to read (Epic's toolset skill says to search it),
    and the hosts' deny lists close that folder as a whole: this command is the sanctioned way in. It only reads."""
    p = ctx.project()
    path = os.path.join(p.dir, *PYSTUB_REL)
    if OUT.dry_run:
        OUT.info("(dry run: would search %s)" % path)
        if a.json:
            OUT.result({"ok": True, "dry_run": True, "file": path, "pattern": a.pattern})
        return EXIT_OK
    if not os.path.isfile(path):
        raise UakError("no Python stub file at %s" % path, EXIT_ENV,
                       hint="The editor writes it when Python's Developer Mode is on and the editor was restarted "
                            "(Edit > Project Settings > Plugins > Python > Developer Mode): ask the human to turn it "
                            "on. On UE 5.9 the editor's own MCP tools search_symbols, get_symbol and grep_stubs "
                            "(PythonScriptingTools toolset) look the Python API up without this file.")
    plain = False
    try:
        rx = re.compile(a.pattern, 0 if a.case else re.I)
    except re.error:
        rx, plain = re.compile(re.escape(a.pattern), 0 if a.case else re.I), True
    limit = max(1, a.max)
    matches, total, owner = [], 0, ""
    with open(path, encoding="utf-8", errors="replace") as f:
        for number, line in enumerate(f, 1):
            if line.startswith("class "):
                owner = re.split(r"[(:]", line[6:], maxsplit=1)[0].strip()
            elif line[:1] not in (" ", "\t", "\r", "\n", "#", ")", "]", "}", "'", '"'):
                owner = ""
            if rx.search(line):
                total += 1
                if len(matches) < limit:
                    inside = owner if line[:1] in (" ", "\t") else ""
                    matches.append({"line": number, "class": inside, "text": line.strip()[:300]})
    if a.json:
        OUT.result({"file": path, "pattern": a.pattern, "plain_text": plain, "total": total, "shown": len(matches),
                    "matches": matches})
        return EXIT_OK
    if plain:
        OUT.info("(PATTERN is not a valid regular expression: searched for it as plain text)")
    for m in matches:
        OUT.text("%d: %s%s" % (m["line"], ("[%s] " % m["class"]) if m["class"] else "", m["text"]))
    if total > len(matches):
        OUT.text("... %d more matching line(s): narrow the pattern or raise --max" % (total - len(matches)))
    OUT.text("%d matching line(s) in %s" % (total, path))
    return EXIT_OK


# ---------------------------------------------------------------------------
# argument parsing
# ---------------------------------------------------------------------------

def _common(parser, sub):
    default = argparse.SUPPRESS if sub else False
    parser.add_argument("--dry-run", action="store_true", default=default,
                        help="print the commands that would run, run nothing")
    parser.add_argument("--json", action="store_true", default=default, help="machine-readable output")


class _OnceAction(argparse.Action):
    """A store option that may be given once: a repeat is a usage error (exit 2), never a silent overwrite."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            raise argparse.ArgumentError(self, "give it once (one folder per run; the cache keeps what each run "
                                               "read, so run again for another folder)")
        setattr(namespace, self.dest, values)


def _argv_wants_json(argv):
    """True when `argv` requests --json output for a non-hook command (and not -h/--help/--version)."""
    args = list(argv or ())
    if any(tok in ("-h", "--help", "--version") for tok in args):
        return False
    if "--json" not in args:
        return False
    sub = None
    for tok in args:
        if tok == "--":
            break
        if not tok.startswith("-"):
            sub = tok
            break
    return sub != "hook"


class _UakParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        self._json_errors = bool(kwargs.pop("json_errors", False))
        argparse.ArgumentParser.__init__(self, *args, **kwargs)

    def error(self, message):
        if self._json_errors:
            sys.stderr.write("%s: error: %s\n" % (self.prog, message))
            print(json.dumps({"ok": False, "error": message, "exit_code": EXIT_USAGE}, indent=2, sort_keys=True))
            self.exit(EXIT_USAGE)
        argparse.ArgumentParser.error(self, message)


def build_parser(json_errors=False):
    # allow_abbrev=False: `--rest --tas` must not mean `--restore --task`, which the hooks' ask rules would miss
    ap = _UakParser(prog="uak", description="UE AgentKit: build, test and run this Unreal project.",
                    allow_abbrev=False, json_errors=json_errors)
    ap.add_argument("--version", action="version", version="uak %s" % UAK_VERSION)
    _common(ap, False)
    sp = ap.add_subparsers(dest="command", metavar="COMMAND", parser_class=_UakParser)

    def add(name, func, help_text):
        p = sp.add_parser(name, help=help_text, description=help_text, allow_abbrev=False,
                          json_errors=json_errors and name != "hook")
        _common(p, True)
        p.set_defaults(func=func)
        return p

    add("info", cmd_info, "project/engine/editor facts")
    add("status", cmd_status, "one screen: are the safety hooks on, does a question wait for you, the last build "
                              "and test result, and what needs your attention")
    p = add("rules", cmd_rules, "this project's rules for agents as the hooks go by them (checks that are off, your "
                                "own never-touch and never-run lists); --accept keeps the rule files as they are "
                                "now as the accepted copy (your step, in your own terminal)")
    p.add_argument("--accept", "--seal", dest="accept", action="store_true",
                   help="accept the rule files as they are now (agents cannot run this)")

    p = add("build", cmd_build, "build a target with UnrealBuildTool (Live Coding when the editor runs)")
    p.add_argument("--target", default="editor", help="editor|game|server|client or a target name")
    p.add_argument("--config", default="Development", help="Development|DebugGame|Debug|Test|Shipping")
    p.add_argument("--platform", default=None, help="Win64|Mac|Linux|... (default: host)")
    p.add_argument("--clean", action="store_true", help="clean before building")
    p.add_argument("--background", action="store_true", help="run as a background job (see `uak jobs`)")
    p.add_argument("--force", action="store_true", help="full build even while the editor is running")

    add("gen-project-files", cmd_gen_project_files, "generate IDE project files")

    p = add("clangdb", cmd_clangdb, "write compile_commands.json (UBT -mode=GenerateClangDatabase)")
    p.add_argument("--target", default="editor")
    p.add_argument("--config", default="Development")
    p.add_argument("--platform", default=None)
    p.add_argument("--compiler", default=None,
                   help="auto (default: Clang if clang-cl is installed, else MSVC on Windows), clang, msvc, "
                        "or a UBT compiler name such as VisualStudio2022")

    p = add("test", cmd_test, "automation tests: headless, or in the open editor through the link; prints failures")
    p.add_argument("filter", nargs="?", default=None,
                   help="test filter, matched as a substring of full test names; '+' separates alternatives "
                        "(default: Project.+<Name>., which includes every functional test). Quote filters with "
                        "spaces: \"Project.Functional Tests\"")
    p.add_argument("--timeout", type=int, default=None, help="seconds (default 3600)")
    p.add_argument("--force", action="store_true",
                   help="run even when Live Coding changed code after the last full build (tests the old binaries)")
    p.add_argument("--headless", action="store_true",
                   help="start a headless editor even while the editor has this project open (isolated Saved/)")
    p.add_argument("--shared-saved", action="store_true",
                   help="headless run uses the project's own Saved/ folder instead of an isolated one")
    p.add_argument("--last", action="store_true",
                   help="run nothing: print the last run's result (AgentKit/.local/last-test.json); exit 0 only "
                        "when that run is known to have passed")
    p.add_argument("--fresh", action="store_true",
                   help="with --last: also exit 1 when files of the project were changed after that run")

    p = add("check", cmd_check, "checks without the editor's window: headers, includes, analyze (code); assets, "
                                "refs (content). Each writes a result file; `uak check` alone lists them")
    p.add_argument("what", nargs="?", choices=CHECK_KINDS, default=None)
    p.add_argument("asset", nargs="?", default=None,
                   help="refs: one asset (/Game/Folder/Name) to list what uses it and what it uses")
    p.add_argument("--last", action="store_true", help="run nothing: print the last result (of one check, or of all)")
    p.add_argument("--target", default=None, help="code checks: editor (default)|game|server|client or a target name")
    p.add_argument("--config", default=None, help="code checks: Development (default)|DebugGame|...")
    p.add_argument("--platform", default=None, help="code checks: Win64|Mac|Linux|... (default: this computer's)")
    p.add_argument("--module", action="append", default=None, metavar="NAME",
                   help="includes, analyze: only this module (may be given more than once)")
    p.add_argument("--analyzer", default=None, choices=sorted(STATIC_ANALYZERS),
                   help="analyze: default (the compiler's own), visualcpp, clang")
    p.add_argument("--path", default=None, help="refs: the content folder to report on (default /Game)")
    p.add_argument("--force", action="store_true",
                   help="run although the editor has this project open (headless runs use an isolated Saved/)")
    p.add_argument("--shared-saved", action="store_true",
                   help="headless run uses the project's own Saved/ folder instead of an isolated one")
    p.add_argument("--timeout", type=int, default=None, help="seconds")

    p = add("editor", cmd_editor,
            "open, close, restart, clean up crashed sessions, or inspect/handle popups for the Unreal editor")
    p.add_argument("action", nargs="?", default="open",
                   choices=("open", "close", "restart", "cleanup", "popups", "popup"),
                   help="open (default), close, restart, cleanup (crashed/hung Unreal & CrashReportClient), "
                        "popups (inspect dialogs), or popup (act on a popup)")
    p.add_argument("--map", default=None)
    p.add_argument("--no-mcp", action="store_true", help="do not start the native MCP server")
    p.add_argument("--focus", action="store_true",
                   help="open: bring an already-running Unreal Editor window to the front")
    p.add_argument("--save", action="store_true",
                   help="close/restart: back up and save unsaved editor assets/maps first (`uak save`)")
    p.add_argument("--timeout", type=int, default=None,
                   help="seconds to wait for the editor to close cleanly (default 30, or 20 for window close)")
    p.add_argument("--screenshot", action="store_true",
                   help="popups: save PNG screenshots of open Unreal popups under AgentKit/.local/popups/")
    p.add_argument("--hwnd", type=int, default=None,
                   help="popup: target window handle (from `uak editor popups`; optional when only one is open)")
    p.add_argument("--click", default=None, metavar="LABEL",
                   help="popup: click a named button on a Win32/UIA dialog")
    p.add_argument("--key", default=None, metavar="KEY",
                   help="popup: send a key (enter, esc, space, tab, y, n, arrows) to the popup")
    p.add_argument("--click-at", dest="click_at", default=None, metavar="X,Y",
                   help="popup: click pixel coordinates X,Y inside a Slate popup window")
    p.add_argument("--close", action="store_true",
                   help="popup: send polite WM_CLOSE to dismiss the popup")
    p.add_argument("--allow-destructive", dest="allow_destructive", action="store_true",
                   help="popup: permit destructive choices (Don't Save, Discard, Delete) after human approval "
                        "(not required in autonomous mode)")
    p.add_argument("--include-headless", dest="include_headless", action="store_true",
                   help="cleanup: also terminate orphan UnrealEditor-Cmd processes not tracked as active jobs")
    p.add_argument("--reopen", action="store_true",
                   help="cleanup: relaunch the editor after cleaning up crashed/hung processes")

    p = add("save", cmd_save, "back up existing dirty .uasset/.umap files and save unsaved changes in the live editor")
    p.add_argument("assets", nargs="*", metavar="ASSET",
                   help="optional /Game/... asset paths to save (omit to save all dirty assets and maps)")
    p.add_argument("--timeout", type=int, default=None, help=argparse.SUPPRESS)

    p = add("py", cmd_py, "run Python in the editor (--live via MCP) or headless (-run=pythonscript)")
    p.add_argument("file", nargs="?", default=None)
    p.add_argument("-c", dest="code", default=None, metavar="CODE")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--live", action="store_true")
    g.add_argument("--headless", action="store_true")
    p.add_argument("--force", action="store_true",
                   help="headless: run even while the editor has this project open (isolated Saved/)")
    p.add_argument("--shared-saved", action="store_true",
                   help="headless run uses the project's own Saved/ folder instead of an isolated one")
    p.add_argument("--timeout", type=int, default=None, help=argparse.SUPPRESS)

    p = add("graph-selftest", cmd_graph_selftest, "prove the AgentKitGraph plugin works: create, edit, lay out, "
                                                  "comment, compile and delete a throwaway Blueprint")
    p.add_argument("--keep", action="store_true",
                   help="keep and save the test Blueprint (under /Game/Developers/<you>/AgentKitSelfTest)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--live", action="store_true", help="run inside the open editor through the bridge link")
    g.add_argument("--headless", action="store_true", help="run a headless editor (isolated Saved/)")
    p.add_argument("--force", action="store_true",
                   help="headless: run even while the editor has this project open (isolated Saved/)")
    p.add_argument("--shared-saved", action="store_true",
                   help="headless run uses the project's own Saved/ folder instead of an isolated one")
    p.add_argument("--timeout", type=int, default=None, help=argparse.SUPPRESS)

    p = add("console", cmd_console, "run a console command in the live editor via MCP")
    p.add_argument("command", nargs="+")
    p.add_argument("--timeout", type=int, default=None, help=argparse.SUPPRESS)

    p = add("server", cmd_server, "local dedicated (or listen) server")
    p.add_argument("--map", default=None)
    p.add_argument("--port", type=int, default=7777)
    p.add_argument("--listen", action="store_true", help="listen server (a game client hosting MAP?listen)")
    p.add_argument("--background", action="store_true")

    p = add("clients", cmd_clients, "launch N game clients, tiled, connecting to a server")
    p.add_argument("count", type=int, metavar="N")
    p.add_argument("--host", default="127.0.0.1:7777")
    p.add_argument("--net", default="none", help="average|bad|terrible|none")
    p.add_argument("--map", default=None, help="start a local dedicated server on MAP first if none is listening")

    p = add("package", cmd_package, "BuildCookRun (BuildPlugin for plugin projects)")
    p.add_argument("--platform", default=None)
    p.add_argument("--config", default="Shipping")
    p.add_argument("--server", action="store_true")
    p.add_argument("--client", action="store_true")
    p.add_argument("--archive", default=None, metavar="DIR",
                   help="output folder (plugin projects: BuildPlugin deletes everything in it first)")
    p.add_argument("--force", action="store_true",
                   help="package although the editor is running (C++ projects); plugin projects: let BuildPlugin "
                        "empty a folder that holds more than an earlier package of the plugin")

    p = add("logs", cmd_logs, "show Saved/Logs/<Project>.log or the latest crash (--crash marks new crashes seen)")
    p.add_argument("--tail", type=int, default=None, metavar="N")
    p.add_argument("--errors", action="store_true",
                   help="only errors, ensures, assertions and Blueprint problems logged as warnings (Accessed None, "
                        "other LogScript script errors, Blueprint Runtime Error, LogBlueprint compile warnings); "
                        "repeats folded, errors first, --tail lines of whole messages")
    p.add_argument("--crash", action="store_true")
    p.add_argument("--no-mark", action="store_true",
                   help="with --crash, inspect new crashes without marking them seen")
    p.add_argument("--name", default=None)

    p = add("jobs", cmd_jobs, "list background jobs, or show one (uak jobs ID)")
    p.add_argument("id", nargs="?", default=None)
    p.add_argument("--tail", type=int, default=None, metavar="N")

    add("doctor", cmd_doctor, "check engine, toolchain, config, editor link, hooks, version control, new crashes")

    p = add("pystub", cmd_pystub, "search the editor's Python API stub (Intermediate/PythonStub/unreal.py); read-only")
    p.add_argument("pattern", metavar="PATTERN", help="a regular expression, or plain text (case is ignored)")
    p.add_argument("--max", type=int, default=40, metavar="N", help="show at most N matching lines (default 40)")
    p.add_argument("--case", action="store_true", help="match upper and lower case exactly")

    p = add("touched", cmd_touched, "files, VCS commands and specialist runs the hooks recorded (the touched-files "
                                    "list's ground truth); --summary for time and runs")
    p.add_argument("--since", default=None, metavar="ISO_TIME", help="only entries at or after this ISO 8601 time")
    p.add_argument("--session", default=None, metavar="ID", help="only entries of this host session id (prefix)")
    p.add_argument("--clear", action="store_true", help="delete the log and restart the task timer (a new task)")
    p.add_argument("--summary", action="store_true",
                   help="one line: time since the task started, runs per specialist, files, VCS commands, blocked")
    p.add_argument("--new-task", action="store_true",
                   help="mark the start of a new task (restarts the task timer; keeps the log)")
    p.add_argument("--task", action="store_true",
                   help="only the current task (the default; kept for clarity): entries since --new-task")
    p.add_argument("--all", action="store_true", help="the whole log, every task")

    p = add("report", cmd_report, "the task's report (the `report` skill): attach it to the task in the overlay "
                                  "window (its text on stdin or --file), never in the chat")
    p.add_argument("--plan", action="store_true", help="the planned report (with a plan, before anything changes)")
    p.add_argument("--option", default=None, metavar="LABEL",
                   help="with --plan: attach or show one named plan option separately (e.g. 'Option A')")
    p.add_argument("--file", default=None, metavar="PATH", help="read the report from this file instead of stdin")
    p.add_argument("--facts", action="store_true",
                   help="print what the report is built from: the task, its time and runs, the files the hooks "
                        "logged, the version-control command to compare with")
    p.add_argument("--show", action="store_true", help="print the last report (with --plan: the planned report)")

    p = add("start", cmd_start, "start a task: marks it, checks version control, editor and crashes, creates the "
                                "task changelist (Perforce) and shows the last handoff note")
    p.add_argument("name", nargs="+", metavar="TASK_NAME")
    p.add_argument("--no-cl", action="store_true", help="Perforce: do not create a task changelist")

    p = add("cl", cmd_cl, "Perforce: the task changelist (create with a description, show its files, --reopen FILE)")
    p.add_argument("description", nargs="*", metavar="DESCRIPTION")
    p.add_argument("--new", action="store_true", help="make another changelist although the task has one")
    p.add_argument("--reopen", nargs="+", default=None, metavar="FILE",
                   help="move these files into the task changelist (p4 reopen -c N)")

    p = add("now", cmd_now, "say in plain words what you are doing and why (the overlay window shows it)")
    p.add_argument("what", nargs="*", help="what you are doing, 3 to 8 plain words")
    p.add_argument("--why", default="", help="why, up to 12 plain words")
    p.add_argument("--who", default="", help="your role id when you are a specialist (uak-gameplay-engineer)")
    p.add_argument("--label", default="", help="short display label for an ad-hoc/parallel helper (overlay only)")
    p.add_argument("--id", default="", help="instance id for a parallel helper (overlay only)")
    p.add_argument("--ephemeral", action="store_true", help="mark this status line as an ad-hoc helper (overlay only)")

    p = add("overlay", cmd_overlay, "the always-on-top window that shows what the agents are doing and why")
    p.add_argument("--stop", action="store_true", help="close the window")
    p.add_argument("--status", action="store_true", help="say whether it is on, open, and which Python shows it")
    p.add_argument("--text", action="store_true", help="print the last activity lines here instead of a window")
    p.add_argument("--lines", type=int, default=12, help="with --text: how many lines")
    p.add_argument("--demo", action="store_true", help="show the window with a made-up task")
    p.add_argument("--reset", action="store_true", help="put the window back in the lower right corner of the main "
                                                        "screen (when it is somewhere you cannot see it)")
    p.add_argument("--state", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--history", action="store_true", help="say how much the history of earlier tasks takes on the disk")
    p.add_argument("--clear-history", default=None, metavar="WHEN",
                   help="delete the history up to a point: all, a length of time (30d, 2w, 6m, 1y: older than "
                        "that), or a date (2026-11-01: before it). Asks first; --yes skips the question")
    p.add_argument("--delete-task", default=None, metavar="SESSION",
                   help="delete one task of the history: the session it ran in (\"\" for none) with --from (its start "
                        "time) and --until (the start of that session's next task); the window's right-click menu "
                        "runs it. Asks first; --yes skips the question (7.99)")
    p.add_argument("--from", dest="task_from", default=None, metavar="T0", help=argparse.SUPPRESS)
    p.add_argument("--until", dest="task_until", default=None, metavar="T1", help=argparse.SUPPRESS)
    p.add_argument("--yes", action="store_true", help="with --clear-history or --delete-task: do not ask")

    p = add("handoff", cmd_handoff, "the handoff note for the next session (AgentKit/.local/handoff.md); --open adds "
                                    "an open item")
    p.add_argument("--open", default=None, metavar="TEXT", help="add an open item")
    p.add_argument("--done", type=int, nargs="+", default=None, metavar="N", help="remove open item(s) N")
    p.add_argument("--clear-open", action="store_true", help="remove every open item")

    p = add("backup", cmd_backup, "snapshot checked-out, not yet submitted files into AgentKit/.local/backups "
                                  "(--list, --restore)")
    p.add_argument("files", nargs="*", metavar="FILE")
    p.add_argument("--list", action="store_true", help="list snapshots (of FILE when given)")
    p.add_argument("--restore", action="store_true", help="copy the newest snapshot of FILE back (or --stamp)")
    p.add_argument("--stamp", default=None, help="the snapshot folder to restore from (see --list)")
    p.add_argument("--task", action="store_true",
                   help="with --restore: put back every file snapshotted during the current task (asks the human "
                        "when an agent runs it; try --dry-run first)")
    p.add_argument("--force", action="store_true",
                   help="restore a binary asset although the editor has this project open")
    p.add_argument("--keep", type=int, default=None, metavar="N",
                   help="snapshot folders to keep (default %d, or UAK_BACKUPS_KEEP)" % BACKUPS_KEEP)

    p = add("tidy", cmd_tidy, "what can be cleaned up (notes, agent memory, scratch files, setup's copies, the kit's "
                              "records), how large and old it is and how each is cleaned; changes nothing (7.96)")

    p = add("problems", cmd_problems, "kit problems for the kit maintainer: write the file (default), --show it, or "
                                      "--add an item (the Director files kit problems)")
    p.add_argument("--show", action="store_true", help="print the file without writing it or scanning packages")
    p.add_argument("--add", default=None, metavar="TITLE", help="file an item: a kit problem, in a few words")
    p.add_argument("--kind", default=None, choices=REPORT_KINDS)
    p.add_argument("--text", default=None, metavar="TEXT", help="with --add: what happened and why")

    p = add("hook", cmd_hook, "hook entry point run by the agent host (reads the host's JSON on stdin)")
    p.add_argument("event", metavar="EVENT", help="one of: %s" % ", ".join(HOOK_EVENTS))
    p.add_argument("--agent", default="generic",
                   help="host id: claude, cursor, gemini, copilot, antigravity, codex, qwen, factory, goose or "
                        "generic (the payload shape)")
    p.add_argument("--cursor-event", default=None, help=argparse.SUPPRESS)
    p.add_argument("--input", default=None, help=argparse.SUPPRESS)

    p = add("impact", cmd_impact, "what links to a name, Class::Member, gameplay tag, asset path, Content file or "
                                  "Source file: code, config, data, notes and package headers (starts no editor; "
                                  "writes only its cache)")
    p.add_argument("targets", nargs="*", metavar="TARGET",
                   help="a name, Class::Member, a gameplay tag, a /Game (or /<Plugin>) asset path (or the editor's "
                        "Copy Reference, in double quotes), a /Script/Module.Class (or Module.Class.Member) path, a "
                        ".uasset/.umap file or a C++ source file; all targets share one pass")
    p.add_argument("--fill", action="store_true",
                   help="no TARGET: fill the impact map (the cache) ahead of time, reading every package it does not "
                        "have current and saving as it goes; run it again while it says so")
    p.add_argument("--rebuild", action="store_true",
                   help="with --fill: read every package again, ignoring the map (only to start over)")
    p.add_argument("--under", default=None, metavar="/Game/Folder", action=_OnceAction,
                   help="read and search only the packages under this content folder (one folder per run; a map "
                        "folder includes its __ExternalActors__ and __ExternalObjects__)")
    p.add_argument("--max-seconds", type=float, default=None, metavar="N",
                   help="time budget in seconds (default %d; --fill: %d); a partial answer names what it did not reach"
                        % (IMPACT_DEFAULT_SECONDS, IMPACT_FILL_SECONDS))
    p.add_argument("--all", action="store_true", help="full lists (no caps; one section per name of a file target)")

    p = add("mcp-proxy", cmd_mcp_proxy, "stdio <-> Streamable HTTP MCP shim")
    p.add_argument("url", nargs="?", default=None, metavar="URL")
    return ap


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    _setup_streams()
    if argv and argv[0] == "_job":
        return job_runner(argv[1] if len(argv) > 1 else "")
    parser = build_parser(json_errors=_argv_wants_json(argv))
    args = parser.parse_args(argv)
    OUT.dry_run = bool(getattr(args, "dry_run", False)) or os.environ.get("UAK_DRY_RUN", "") not in ("", "0")
    OUT.json_mode = bool(getattr(args, "json", False)) or getattr(args, "command", None) == "mcp-proxy"
    if not getattr(args, "command", None):
        if getattr(args, "json", False):
            OUT.result({"ok": False, "error": "no command given", "exit_code": EXIT_USAGE})
        else:
            parser.print_help()
        return EXIT_USAGE
    ctx = Context(args)
    try:
        rc = int(args.func(ctx, args) or 0)
        if args.command == "build" and not getattr(args, "background", False) and rc in (EXIT_OK, EXIT_FAIL):
            try:
                note_result(ctx.project(), "build", ok=rc == EXIT_OK)
            except UakError:
                pass
        return rc
    except UakError as e:
        OUT.error(e.message)
        if e.hint:
            sys.stderr.write("  hint: %s\n" % e.hint)
        if getattr(args, "json", False):
            OUT.result({"ok": False, "error": e.message, "hint": e.hint, "exit_code": e.code})
        return e.code
    except McpError as e:
        # also from a command that does not catch it itself: a plain message and the right exit code, never a
        # traceback or a kit-problem record (the editor closing in the middle of a call is not the kit's bug)
        OUT.error(e.message)
        hint = getattr(e, "hint", None)
        if hint:
            sys.stderr.write("  hint: %s\n" % hint)
        if getattr(args, "json", False):
            OUT.result({"ok": False, "error": e.message, "hint": hint, "exit_code": mcp_error_exit(e)})
        return mcp_error_exit(e)
    except KeyboardInterrupt:
        OUT.error("interrupted")
        return EXIT_INTERRUPTED
    except Exception as exc:
        if _output_gone(exc):       # `uak touched | head -1`: the reader closed the pipe, which is not a kit bug
            return EXIT_FAIL if IS_WINDOWS else 141
        # a kit bug: remember it for `uak problems`, then fail exactly as before (traceback, exit 1)
        record_uak_error(exc, getattr(args, "command", None))
        raise


if __name__ == "__main__":
    if os.path.basename(__file__).lower() == "uak_main.py" and not globals().get("__uak_entry__"):
        # in a project this file is the program behind AgentKit/tools/uak.py. It is started through uak, uak.cmd or
        # uak.py only: those are the names the hooks' rules know a `uak` call by.
        sys.stderr.write("uak: start AgentKit/tools/uak (Windows: uak.cmd), not uak_main.py.\n")
        sys.exit(EXIT_USAGE)
    sys.exit(main())
