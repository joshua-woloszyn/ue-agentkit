# ---------------------------------------------------------------------------
# the task: one changelist per task (Perforce), one start command, a handoff note between sessions
# ---------------------------------------------------------------------------
HANDOFF_FILE_NAME = "handoff.md"
HANDOFF_FILES_SHOWN = 40


def _p4(project, args, stdin=None, timeout=30):
    """(exit code, stdout, stderr) of `p4 ARGS` in the project folder; UakError (exit 3) when p4 cannot run."""
    if os.environ.get("UAK_OFFLINE", "").strip().lower() not in ("", "0", "false", "no", "off"):
        raise UakError("UAK_OFFLINE is set: uak does not call p4", EXIT_ENV)
    if not which("p4"):
        raise UakError("p4 is not on PATH", EXIT_ENV, hint="Install the Perforce command line client (p4).")
    try:
        proc = subprocess.run(["p4"] + list(args), input=(stdin.encode("utf-8") if stdin is not None else None),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, cwd=project.dir,
                              env=_p4_env(project.dir), **_quiet({}))
    except (OSError, subprocess.SubprocessError) as exc:
        raise UakError("p4 %s did not run: %s" % (" ".join(args[:2]), exc), EXIT_ENV)
    return (proc.returncode, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace"))


def _p4_workspace_context(project, template=""):
    """Short suffix naming the Perforce workspace (P4CLIENT) and config tried, for changelist error messages."""
    client, config = "", ""
    try:
        rc, out, _err = _p4(project, ["set"], timeout=5)
        if rc == 0:
            for line in out.splitlines():
                line = line.strip()
                if line.upper().startswith("P4CLIENT=") and not client:
                    client = line.split("=", 1)[1].strip()
                elif line.upper().startswith("P4CONFIG=") and not config:
                    config = line.split("=", 1)[1].strip()
    except UakError:
        pass
    if not client and template:
        m = re.search(r"^Client:\s*(\S+)", template, re.M)
        if m:
            client = m.group(1)
    if not client:
        client = os.environ.get("P4CLIENT") or ""
    parts = []
    if client:
        parts.append("workspace: %s" % client)
    if config and "config '" not in client:
        parts.append("P4CONFIG: %s" % config)
    return (" (%s)" % "; ".join(parts)) if parts else ""


def _require_p4_login(project):
    vcs = project_vcs_kind(project)
    if vcs != "perforce":
        raise UakError("the task changelist is a Perforce feature; this project's version control is %s" % vcs,
                       EXIT_ENV, hint="Nothing to do: on git, Plastic or without version control there is no "
                                      "changelist step.")
    state, text = p4_login_state(project.dir)
    if state == "expired":
        raise UakError("Perforce login is not valid (%s)" % text, EXIT_ENV,
                       hint="Ask the human to run `p4 login`; agents cannot log in.")
    if state != "ok":
        raise UakError("Perforce is not reachable (%s)" % text, EXIT_ENV)


def _changelist_spec(template, description):
    """The `p4 change -o` form with our description and without its Files and Jobs sections: those list the
    default changelist's files (the human's too), which `p4 change -i` would otherwise move into the new one."""
    out, skipping = [], False
    for line in template.splitlines():
        if re.match(r"^[A-Za-z]+:", line):
            field = line.split(":", 1)[0]
            skipping = field in ("Description", "Files", "Jobs")
            if field == "Description":
                out.append("Description:")
                lines = description.splitlines() if description.strip() else ["Pending changes"]
                for text_line in lines:
                    out.append("\t" + text_line)
                continue
        if not skipping and not line.startswith("#"):
            out.append(line)
    return "\n".join(out).strip() + "\n"


def create_task_changelist(project, description):
    """Create a pending changelist for the current task and remember it. Returns its number (a string)."""
    _require_p4_login(project)
    rc, template, err = _p4(project, ["change", "-o"])
    if rc != 0 or "Change:" not in template:
        raise UakError("p4 change -o failed: %s%s"
                       % ((err.strip() or template.strip())[:300], _p4_workspace_context(project)), EXIT_ENV)
    text = description.strip() or "Pending changes"
    rc, out, err = _p4(project, ["change", "-i"], stdin=_changelist_spec(template, text))
    m = re.search(r"Change (\d+) created", out + err)
    if rc != 0 or not m:
        raise UakError("p4 change -i failed: %s%s"
                       % ((err.strip() or out.strip())[:300], _p4_workspace_context(project, template)), EXIT_ENV)
    cl_rec = {"number": m.group(1), "description": description.strip(), "created": iso_now()}
    _update_session(project, lambda s: (s.__setitem__("task_cl", cl_rec), True)[1])
    return m.group(1)


def _task_files(project, session):
    """Files the touched-files log shows edited in the current task, in order: project-relative paths, or absolute
    ones outside the project folder (a workspace above it); never AgentKit's machine-local files."""
    since = session.get("task_started") or ""
    out = []
    ws = _workspace_dir(project)
    for e in read_touched(project):
        if str(e.get("t", "")) >= since and e.get("event") == "post-tool" and e.get("kind") == "edit" \
                and e.get("tool") != "backup --restore --task":
            for rel in e.get("paths") or []:
                if rel in out or rel.lower().startswith("agentkit/.local/"):
                    continue
                if os.path.isabs(rel):
                    full = os.path.normcase(os.path.realpath(rel))
                    if not (full == ws or full.startswith(ws.rstrip(os.sep) + os.sep)):
                        continue        # a scratch file outside the workspace (temp folders, plans)
                out.append(rel)
    return out


def _workspace_dir(project):
    ws = cfg_get(project.config, "workspace") or "."
    return os.path.normcase(os.path.realpath(os.path.join(project.dir, str(ws))))


def _local_path(project, rel):
    return rel if os.path.isabs(rel) else os.path.join(project.dir, *rel.split("/"))


def _shell_quote(path):
    return '"%s"' % path if re.search(r"[\s&|<>^()']", path) else path


def _task_changelist_status(project, number):
    """"pending", "submitted", "unknown" (deleted or never existed) or "" when p4 could not tell."""
    rc, out, err = _p4(project, ["-ztag", "change", "-o", str(number)])
    m = re.search(r"^\.\.\.\s+Status\s+(\w+)", out, re.M)
    if m:
        return m.group(1).lower()
    if re.search(r"unknown|no such|doesn't exist", out + err, re.I):
        return "unknown"
    return ""


def _p4_escape_path(path):
    """Escape Perforce wildcard/revision characters in a local filesystem path (% first, then @, #, *)."""
    return (str(path)
            .replace("%", "%25")
            .replace("@", "%40")
            .replace("#", "%23")
            .replace("*", "%2A"))


def _p4_open_state(project, rels):
    """{rel: "default" | changelist number | "" (not opened) | None (not in Perforce)} from `p4 -ztag fstat`, and
    the depot paths of the task's files. A p4 failure that answers for no file at all is an error, not "not in
    Perforce"."""
    states, depot = {}, set()
    for i in range(0, len(rels), 100):
        chunk = rels[i:i + 100]
        rc, out, err = _p4(project, ["-ztag", "fstat", "-T", "clientFile,depotFile,change,action"] +
                           [_p4_escape_path(_local_path(project, r)) for r in chunk])
        if rc != 0 and "... " not in out and not re.search(r"no such file|not on client|not under client", err, re.I):
            raise UakError("p4 fstat failed: %s" % (err.strip() or out.strip())[:300], EXIT_ENV)
        current = {}
        blocks = []
        for line in out.splitlines() + [""]:
            if not line.strip():
                if current:
                    blocks.append(current)
                current = {}
                continue
            m = re.match(r"^\.\.\.\s+(\w+)\s?(.*)$", line)
            if m:
                current[m.group(1)] = m.group(2).strip()
        by_path = {}
        for b in blocks:
            if b.get("clientFile"):
                by_path[os.path.normcase(os.path.normpath(b["clientFile"]))] = b
            if b.get("depotFile"):
                depot.add(b["depotFile"])
        for r in chunk:
            b = by_path.get(os.path.normcase(os.path.normpath(_local_path(project, r))))
            states[r] = None if b is None else (b.get("change", "") if b.get("action") else "")
    return states, depot


def _default_changelist_files(project):
    """Depot paths of every file this client has open in the default changelist."""
    rc, out, err = _p4(project, ["-ztag", "opened", "-c", "default"])
    if rc != 0 and "... " not in out:
        return []
    return [m.group(1).strip() for m in re.finditer(r"^\.\.\.\s+depotFile\s+(.+)$", out, re.M)]


def _drop_empty_task_changelist(project, number):
    """Delete an earlier task changelist that is pending and has no files (AgentKit made it). Returns (a line saying
    what happened or '', whether p4 gave a definite answer). `p4 change -d` itself refuses a changelist with
    shelved files."""
    try:
        status = _task_changelist_status(project, number)
        if status in ("submitted", "unknown"):
            return "", True
        if status != "pending":
            return "", False
        rc, opened, _err = _p4(project, ["-ztag", "opened", "-c", str(number)])
        if rc != 0:
            return "", False
        if "depotFile" not in opened:
            rc, _o, _e = _p4(project, ["change", "-d", str(number)])
            if rc == 0:
                return "Removed the previous task's empty changelist %s." % number, True
            return "The previous task's changelist %s was not removed (shelved files?); it stays." % number, True
        return "The previous task's changelist %s still has files; it stays as it is." % number, True
    except UakError:
        return "", False


def cmd_cl(ctx, a):
    p = ctx.project()
    session = load_session(p)
    current = session.get("task_cl") if isinstance(session.get("task_cl"), dict) else None
    description = " ".join(a.description).strip()
    _require_p4_login(p)            # every form: Perforce, online and logged in, or exit 3 and change nothing
    if current and not OUT.dry_run:
        status = _task_changelist_status(p, current["number"])
        if status in ("submitted", "unknown"):
            OUT.warn("the task changelist %s is %s; it is no longer used" % (
                current["number"], "submitted" if status == "submitted" else "gone (deleted or never existed)"))
            def _drop_cl(s, num=current["number"]):
                if isinstance(s.get("task_cl"), dict) and s["task_cl"].get("number") == num:
                    s.pop("task_cl", None)
                    return True
                return False
            _update_session(p, _drop_cl)
            current = None
    local = project_vcs_files(p) == "local"
    if a.reopen:
        if not current:
            raise UakError("this task has no (pending) changelist", EXIT_USAGE, hint='Create it: uak cl "task name".')
        kit = [f for f in a.reopen if local and not f.startswith("//") and is_kit_file(p, norm_user_path(f))]
        if kit:
            raise UakError("%s: AgentKit's files are local to this computer (setup choice vcs_files: local), so they "
                           "never go in a changelist" % ", ".join(kit), EXIT_USAGE,
                           hint="Name only the task's project files.")
        # depot paths (//depot/...) pass through as they are; local paths are made absolute and wildcard-escaped
        files = [f if f.startswith("//") else _p4_escape_path(norm_user_path(f)) for f in a.reopen]
        cmd = ["reopen", "-c", current["number"]] + files
        announce(["p4"] + cmd)
        if OUT.dry_run:
            if a.json:
                OUT.result({"ok": True, "dry_run": True, "changelist": current["number"], "files": files})
            return EXIT_OK
        rc, out, err = _p4(p, cmd)
        if a.json:
            OUT.result({"ok": rc == 0, "changelist": current["number"], "output": (out + err).strip().splitlines()})
        else:
            OUT.text((out + err).strip())
        return EXIT_OK if rc == 0 else EXIT_FAIL
    if description and (a.new or not current):
        if OUT.dry_run:
            announce(["p4", "change", "-i", "(description: %s)" % description])
            if a.json:
                OUT.result({"ok": True, "dry_run": True, "description": description, "created": False})
            return EXIT_OK
        number = create_task_changelist(p, description)
        if a.json:
            OUT.result({"ok": True, "changelist": number, "description": description, "created": True})
        else:
            OUT.text("Task changelist %s created: %s" % (number, description))
            OUT.text("Check files out into it: p4 edit -c %s FILE (new files: p4 add -c %s FILE). Submitting it "
                     "stays the human's call." % (number, number))
        return EXIT_OK
    if not current:
        if a.json:
            OUT.result({"ok": True, "changelist": None})
        else:
            OUT.text('This task has no changelist yet. Create one: uak cl "task name" (uak start does it for you).')
        return EXIT_OK
    note = ("This task already has changelist %s (%s); --new makes another." % (current["number"],
                                                                                 current.get("description"))
            if description else "")
    if note and not a.json:
        OUT.text(note)
    files = _task_files(p, session)
    kit_local = [f for f in files if local and is_kit_file(p, _local_path(p, f))]
    files = [f for f in files if f not in kit_local]
    states, task_depot = _p4_open_state(p, files) if files else ({}, set())
    extra_default = [d for d in _default_changelist_files(p) if d not in task_depot]
    groups = {"task": [], "default": [], "other": [], "not opened": [], "not in Perforce": []}
    for rel in files:
        s = states.get(rel)
        if s is None:
            groups["not in Perforce"].append(rel)
        elif s == "":
            groups["not opened"].append(rel)
        elif s == current["number"]:
            groups["task"].append(rel)
        elif s == "default":
            groups["default"].append(rel)
        else:
            groups["other"].append("%s (changelist %s)" % (rel, s))
    if kit_local:
        groups["local only"] = kit_local
    if a.json:
        OUT.result({"ok": True, "changelist": current["number"], "description": current.get("description"),
                    "files": groups, "default_changelist_other": extra_default, "note": note or None})
        return EXIT_OK
    OUT.text("Task changelist %s: %s" % (current["number"], current.get("description")))
    labels = (("task", "in the task changelist"), ("default", "in the DEFAULT changelist (editor saves land there)"),
              ("other", "in another changelist"), ("not opened", "edited but not opened"),
              ("not in Perforce", "not in Perforce (new files: p4 add -c %s)" % current["number"]),
              ("local only", "AgentKit's files, local to this computer (never in a changelist; nothing to do)"))
    for key, label in labels:
        if groups.get(key):
            OUT.text("%s:" % label)
            for item in groups[key]:
                OUT.text("  %s" % item)
    if groups["default"]:
        OUT.text("Move the task's files: uak cl --reopen %s" % " ".join(_shell_quote(f) for f in groups["default"]))
    if not files:
        OUT.text("No files edited in this task yet (the hooks' touched-files log)." if hooks_wanted(p)
                 else "No touched-files log (%s): this list cannot show the task's files; see the default "
                      "changelist below and `p4 opened -c %s`." % (no_hooks_why(p), current["number"]))
    if extra_default:
        OUT.text("Also in the DEFAULT changelist, not in the touched-files log (editor-link or uak py saves of this "
                 "task, or the human's own work: reopen only what this task changed, e.g. uak cl --reopen "
                 "//depot/...):")
        for d in extra_default[:60]:
            OUT.text("  %s" % d)
        if len(extra_default) > 60:
            OUT.text("  and %d more (p4 opened -c default)" % (len(extra_default) - 60))
    OUT.text("Saves through the editor link or `uak py` never reach the touched-files log: check the default "
             "changelist list above for this task's assets.")
    return EXIT_OK


def _open_items(session):
    items = session.get("open_items")
    return [i for i in items if isinstance(i, dict) and i.get("text")] if isinstance(items, list) else []


def handoff_path(project):
    return os.path.join(project.local_dir, HANDOFF_FILE_NAME)


def handoff_data(project, session=None, fast=False):
    session = load_session(project) if session is None else session
    since = session.get("task_started") or ""
    entries = [e for e in read_touched(project) if str(e.get("t", "")) >= since]
    summary = touched_summary(project, entries, session)
    files = _task_files(project, session)
    coverage = hook_coverage(project)
    vcs = [e.get("command") for e in entries if e.get("kind") == "vcs" and e.get("command")][-8:]
    blocked = ["%s %s %s" % (e.get("decision"), e.get("tool"), " ".join(e.get("paths") or []) or
                             str(e.get("command") or "")[:100])
               for e in entries if e.get("event") == "pre-tool" and e.get("decision") in ("deny", "ask")][-5:]
    crashes = []
    if not fast:
        try:
            crashes = crash_lines(new_crashes(project, session)) if project.uproject else []
        except (OSError, IOError, ValueError):
            crashes = []
    cl = session.get("task_cl") if isinstance(session.get("task_cl"), dict) else None
    return {"written": iso_now(), "task": session.get("task_name") or "", "task_started": since or None,
            "elapsed": summary["elapsed"], "runs": summary["runs"], "changelist": cl.get("number") if cl else None,
            "files": files, "vcs_commands": vcs, "blocked": blocked, "crashes": crashes,
            "open_items": _open_items(session), "hooks_log": coverage[0], "no_hooks": coverage[1],
            "no_hooks_why": "" if coverage[0] else no_hooks_why(project)}


def _handoff_markdown(d, source):
    lines = ["# Handoff note", "",
             "Written %s by %s. Machine-local; agents change it only through `uak handoff`." % (d["written"], source),
             "", "Task: %s" % (d["task"] or "(no name; started with uak touched --new-task or a session start)")]
    if d["task_started"]:
        lines.append("Started %s; time so far %s." % (d["task_started"], d["elapsed"]))
    if d["changelist"]:
        lines.append("Task changelist: %s (`uak cl` shows its files)." % d["changelist"])
    if d["runs"]:
        lines.append("Specialist runs: %s." % ", ".join("%s %d" % kv for kv in sorted(d["runs"].items())))
    lines += ["", "## Open items"]
    lines += ["%d. %s (added %s)" % (i, it["text"], it.get("t", "?")) for i, it in enumerate(d["open_items"], 1)] \
        or ["None recorded (`uak handoff --open \"...\"` adds one)."]
    lines += ["", "## Files touched in this task (%d)" % len(d["files"])]
    lines += ["- %s" % f for f in d["files"][:HANDOFF_FILES_SHOWN]] or [
        "None recorded." if d.get("hooks_log") else "Not recorded: no touched-files log (%s), so check version "
                                                     "control or file times for what changed."
                                                     % (d.get("no_hooks_why") or "no hooks")]
    if d.get("no_hooks"):
        lines.append(no_hooks_note(d["no_hooks"]))
    if len(d["files"]) > HANDOFF_FILES_SHOWN:
        lines.append("- and %d more (`uak touched`)" % (len(d["files"]) - HANDOFF_FILES_SHOWN))
    if d["vcs_commands"]:
        lines += ["", "## Last version-control commands"] + ["- `%s`" % c for c in d["vcs_commands"]]
    if d["blocked"]:
        lines += ["", "## Last calls the hooks blocked or asked about"] + ["- %s" % b for b in d["blocked"]]
    if d["crashes"]:
        lines += ["", "## Crashes nobody has looked at yet"] + ["- %s" % c for c in d["crashes"]] + \
            ["Run `uak logs --crash` first."]
    lines += ["", "## Next session",
              "- Continuing this task: read this note and the open items, then carry on (do not run `uak start`, "
              "which would restart the timer).",
              "- A new task: `uak start \"<task name>\"`."]
    return "\n".join(lines) + "\n"


def write_handoff(project, source, fast=False):
    """(Re)write AgentKit/.local/handoff.md from the session state and the touched-files log. Returns the data."""
    if OUT.dry_run:
        return handoff_data(project, fast=fast)
    ensure_dir(project.local_dir)
    path = handoff_path(project)
    lock_path = os.path.join(project.local_dir, HANDOFF_LOCK_FILE)
    with _LocalLock(lock_path, timeout=(0.3 if fast else 2.0), best_effort=True):
        d = handoff_data(project, fast=fast)
        tmp = "%s.tmp%d.%s" % (path, os.getpid(), uuid.uuid4().hex[:8])
        retries = 4 if fast else 20
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(_handoff_markdown(d, source))
            for attempt in range(retries):      # Windows: another process may hold the note open for a moment
                try:
                    os.replace(tmp, path)
                    break
                except OSError:
                    if attempt == retries - 1:
                        raise
                    time.sleep(0.05)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
    return d


def handoff_line(project, session):
    """One line for the session start: the last handoff's time, task and open items, or ''."""
    path = handoff_path(project)
    if not os.path.isfile(path):
        return ""
    items = _open_items(session)
    when = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(os.path.getmtime(path)))
    text = "Last handoff note (%s, task: %s)" % (when, session.get("task_name") or "unnamed")
    if items:
        text += ", open items: %s" % "; ".join("%d) %s" % (i, it["text"][:120]) for i, it in enumerate(items, 1))
    return text + ". Continuing that work: read `uak handoff` first; a new task: `uak start \"<task name>\"`."


def cmd_handoff(ctx, a):
    p = ctx.project()
    open_text = None
    if a.open:
        open_text = " ".join(a.open.split())
        if not open_text:
            raise UakError("--open needs the text of the item", EXIT_USAGE)
    mutating = bool(a.clear_open or a.done or a.open)
    if mutating:
        result_items = []

        def _mut_open(s):
            cur = _open_items(s)
            if a.clear_open:
                cur = []
            for n in a.done or []:
                if n < 1 or n > len(cur):
                    raise UakError("there is no open item %d (there are %d)" % (n, len(cur)), EXIT_USAGE)
            if a.done:
                cur = [it for i, it in enumerate(cur, 1) if i not in set(a.done)]
            if open_text is not None:
                cur.append({"t": iso_now(), "text": open_text[:500]})
            s["open_items"] = cur
            result_items[:] = cur
            return True

        _update_session(p, _mut_open)
        items = result_items
    else:
        items = _open_items(load_session(p))
    try:
        d = write_handoff(p, "uak handoff")
    except (OSError, IOError) as exc:
        OUT.warn("the handoff note could not be written (%s); showing it without saving" % exc)
        d = handoff_data(p)
    if a.json:
        d["path"] = handoff_path(p)
        OUT.result(d)
    elif a.open or a.done or a.clear_open:
        OUT.text("Open items now: %s" % ("; ".join("%d) %s" % (i, it["text"]) for i, it in enumerate(items, 1))
                                        or "none"))
        OUT.info("(handoff note: %s)" % handoff_path(p))
    else:
        OUT.text(_handoff_markdown(d, "uak handoff").rstrip())
    return EXIT_OK


def cmd_start(ctx, a):
    p = ctx.project()
    name = " ".join(a.name).strip()
    if not name:
        raise UakError('give the task a short name: uak start "fix weapon damage"', EXIT_USAGE)
    previous_holder = [""]
    prev_cls_holder = [[]]

    def _start_mut(s):
        previous_holder[0] = handoff_line(p, s)
        earlier = s.get("previous_task_cls") if isinstance(s.get("previous_task_cls"), list) else []
        prev_cls = []
        for c in [s.get("task_cl"), s.get("previous_task_cl")] + earlier:
            if isinstance(c, dict) and c.get("number") and c["number"] not in [x["number"] for x in prev_cls]:
                prev_cls.append(c)
        prev_cls_holder[0] = prev_cls
        if OUT.dry_run:
            return False
        _start_task_clock(s)
        s["task_name"] = name
        s.pop("task_cl", None)
        # kept until a start that reaches Perforce has looked at it (an expired login or --no-cl must not leak it)
        s.pop("previous_task_cl", None)
        if prev_cls:
            s["previous_task_cls"] = prev_cls[:20]
        return True

    session = _update_session(p, _start_mut)
    previous = previous_holder[0]
    previous_cls = prev_cls_holder[0]
    if not OUT.dry_run:
        if overlay_on(p):
            append_activity(p, {"kind": "start", "what": _plain(name, 160)})
        _prune_local_scratch(p)
    data = {"task": name, "started": session.get("task_started") if not OUT.dry_run else None,
            "vcs": project_vcs_kind(p)}
    out = ["Task: %s (%s)" % (name, "not started: dry run" if OUT.dry_run else "started %s" % session["task_started"])]
    vcs = data["vcs"]
    if vcs == "perforce":
        state, text = p4_login_state(p.dir)
        data["p4_login"] = state
        if state == "expired":
            out.append("Perforce login NOT valid (%s): ask the human to run `p4 login`. No task changelist." % text)
        elif state != "ok":
            out.append("Perforce not reachable (%s): no task changelist." % text)
        elif OUT.dry_run:
            out.append("Perforce login valid; would create the task changelist%s." % (" (not: --no-cl)" if a.no_cl
                                                                                      else ""))
        else:
            unresolved = []
            for cl in previous_cls:
                line, known = _drop_empty_task_changelist(p, cl["number"])
                if line:
                    out.append(line)
                if not known:
                    unresolved.append(cl)       # p4 could not tell: look again at the next start
            def _save_prev_cls(s):
                s.pop("previous_task_cl", None)
                if unresolved:
                    s["previous_task_cls"] = unresolved
                else:
                    s.pop("previous_task_cls", None)
                return True
            _update_session(p, _save_prev_cls)
        if state == "ok" and a.no_cl and not OUT.dry_run:
            out.append("Perforce login valid; no task changelist (--no-cl).")
        elif state == "ok" and not OUT.dry_run:
            try:
                number = create_task_changelist(p, name)
                data["changelist"] = number
                out.append("Task changelist %s created: check files out with `p4 edit -c %s FILE`." % (number, number))
            except UakError as err:
                out.append("Task changelist not created: %s" % err.message)
    elif vcs == "git":
        rc, branch = capture(["git", "-C", p.dir, "rev-parse", "--abbrev-ref", "HEAD"])
        data["branch"] = branch.strip() if rc == 0 else None
        out.append("git, branch %s (`git status --short` before you change anything)." % (data["branch"] or "?"))
    elif vcs == "plastic":
        out.append("Plastic SCM (`cm status` before you change anything).")
    else:
        out.append("No version control detected: snapshot files with `uak backup FILE` before you change them.")
    if p.uproject:
        st = editor_state(p)
        data["editor_running"] = st.running
        out.append("Editor: %s." % ("open (pid %s)" % ", ".join(str(x) for x in st.pids) if st.running and st.pids
                                    else "open" if st.running else "not open"))
        found = shown_crashes(new_crashes(p, ensure_crash_baseline(p)))
        data["crashes"] = crash_lines(found)
        if found:
            out.append("Crashes nobody has looked at yet: %s. Run `uak logs --crash` first and tell the human."
                       % "; ".join(crash_lines(found)))
    if previous:
        data["previous_handoff"] = previous
        out.append(previous.replace(" Continuing that work: read `uak handoff` first; a new task: `uak start "
                                    "\"<task name>\"`.", ""))
    if cfg_get(p.config, "graph_plugin") and p.uproject:
        built = graph_plugin_binaries(p)
        modules = [b for b in built if os.path.splitext(b)[1].lower() in (".dll", ".so", ".dylib")] or built
        newest_mod = max(modules, key=os.path.getmtime) if modules else None
        stale = graph_plugin_stale(p, newest_mod) if newest_mod else []
        newer = graph_plugin_source_newer(p, newest_mod) if newest_mod and not stale else None
        if not built:
            out.append("AgentKitGraph plugin: not compiled. " + GRAPH_REBUILD_HINT)
        elif stale or newer:
            out.append("AgentKitGraph plugin: compiled from older sources. " + GRAPH_REBUILD_HINT)
    reminder = report_reminder(p)
    if reminder:
        out.append(reminder)
        data["kit_report_waiting"] = True
    tidy = cleanup_reminder(p, once_a_week=True)        # 7.97
    if tidy:
        out.append(tidy)
        data["cleanup"] = tidy
    if a.json:
        data["lines"] = out
        OUT.result(data)
    else:
        OUT.text("\n".join(out))
    return EXIT_OK


# ---------------------------------------------------------------------------
# impact (what links to a name, file or asset: code, config, data, notes and package headers)
# ---------------------------------------------------------------------------
# Imported here, next to the only code that uses them.
import bisect
import gzip
import struct

IMPACT_CACHE_NAME = "impact-cache.json.gz"
IMPACT_CACHE_FORMAT = 1          # layout of the cache file
IMPACT_READER_VERSION = 2        # bump when the package reader records something different: old caches are rebuilt
IMPACT_CACHE_LEVEL = 5           # gzip level: about 330 bytes a package, and quick to write when something changed
IMPACT_DEFAULT_SECONDS = 45
# `uak impact --fill`: under a host's 10-minute command limit with room for the last save; it saves what it read every
# IMPACT_FILL_SAVE_SECONDS (or 10 times as long as a save took), so a run the host kills keeps nearly all of it
IMPACT_FILL_SECONDS = 480
IMPACT_FILL_SAVE_SECONDS = 60
# shares of the time budget: package reads may use the first READ_BEFORE_TEXT of it, then the text search (never cached)
# and the rest of the reads run until READ, which leaves the rest to check the targets against what was read
IMPACT_READ_BEFORE_TEXT_SHARE = 0.4
IMPACT_READ_SHARE = 0.8
IMPACT_PROGRESS_SECONDS = 10
IMPACT_THREADS = 4 if IS_WINDOWS else 1      # reader threads (open and read release the GIL; Windows opens are slow)
IMPACT_FIRST_READ = 64 * 1024
IMPACT_FALLBACK_READ = 1024 * 1024           # layout not recognised, or the package failed its self-test
IMPACT_NAMES_CAP = 16 * 1024 * 1024
IMPACT_TAIL_READ = 32 * 1024                 # end of a Blueprint's header: its native parent class is there
IMPACT_TAIL_MAX = 256 * 1024
IMPACT_TEXT_MAX = 8 * 1024 * 1024
IMPACT_SHOW_LINKED = 200
IMPACT_SHOW_NAME_ONLY = 10
IMPACT_SHOW_CODE = 10            # lines per label and target (--all shows every line)
IMPACT_JSON_CAP = 200            # --json: entries per list and target (--all lists every one)
IMPACT_CODE_KEEP = 1000          # code lines kept per target and file (not ini); the rest are counted (--all keeps all)
IMPACT_TAG = b"\xc1\x83\x2a\x9e"
IMPACT_PACKAGE_EXTS = (".uasset", ".umap")
IMPACT_SOURCE_EXTS = (".h", ".hpp", ".cpp", ".inl", ".cc")
IMPACT_TEXT_EXTS = IMPACT_SOURCE_EXTS + (".cs", ".ini", ".csv", ".json", ".py", ".uproject", ".uplugin")
IMPACT_SKIP_DIRS = frozenset(("binaries", "intermediate", "saved", "deriveddatacache"))   # outside Content only
IMPACT_SKIP_ANYWHERE = frozenset(("node_modules", "__pycache__"))
IMPACT_EXTERNAL_DIRS = ("__externalactors__", "__externalobjects__")
_IMPACT_CLOUD_ATTRS = 0x1000 | 0x40000 | 0x400000     # OFFLINE | RECALL_ON_OPEN | RECALL_ON_DATA_ACCESS
_IMPACT_I32 = struct.Struct("<i")
_IMPACT_NUMBERED_RX = _rx(r"^(.+)_(0|[1-9][0-9]{0,9})$")
_IMPACT_TAG_RX = _rx(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+$")
_IMPACT_SCRIPT_BEFORE_RX = _rx(r"/script/[a-z0-9_]+\.$", re.I)     # text right before a reflected name
_IMPACT_NATIVE_RX = _rx(rb"NativeParentClass\x00.{4}[^'\x00]{0,96}'(/Script/[A-Za-z0-9_]+\.[A-Za-z0-9_]+)'", re.S)
_IMPACT_ANSI_RUN_RX = _rx(rb"[\x20-\x7e]{2,1024}\x00")
_IMPACT_MACRO_RX = _rx(r"\b(UCLASS|USTRUCT|UINTERFACE|UENUM|UPROPERTY|UFUNCTION)\s*\(")
_IMPACT_MEMBER_END_RX = _rx(r"(\w+)\s*(?:\[[^\]]*\]\s*)?(?::\s*\d+\s*)?$")
_IMPACT_TYPE_PREFIXES = {"class": "AU", "struct": "F", "interface": "UI"}
_IMPACT_WIN = []                 # CreateFileW, CloseHandle, open_osfhandle, get_last_error, invalid handle (lazy)
_IMPACT_WIN_LOCK = threading.Lock()

# Labels of code and config lines, in the order the answer lists them. Only a plain 'redirect line' is a redirect
# from the target that UE reads and applies to it; the labels in brackets say why a line that looks like one is not.
# A child tag's own line, in the parent tag's answer, is checked by the child-tag warning (IMPACT_REDIRECT_CHILD_TAG).
IMPACT_REDIRECT_WRONG_SECTION = "redirect line (wrong section: UE does not read it)"
IMPACT_REDIRECT_WRONG_FILE = "redirect line (wrong file: UE does not read it)"
IMPACT_REDIRECT_CHILD_TAG = "redirect line (child tag: the child-tag warning checks it)"
IMPACT_REDIRECT_CPP_PREFIX = "redirect line (C++ prefix: UE does not match it)"
IMPACT_REDIRECT_OTHER_MODULE = "redirect line (other module: UE does not match it)"
IMPACT_REDIRECT_SUBCLASS = "redirect line (subclass only: UE does not apply it to the class itself)"
IMPACT_REDIRECT_WRONG_KIND = "redirect line (wrong kind: UE does not match it)"
IMPACT_REDIRECT_NOT_FROM = "redirect line (not from it)"
IMPACT_CODE_LABELS = ("redirect line", IMPACT_REDIRECT_WRONG_SECTION, IMPACT_REDIRECT_WRONG_FILE,
                      IMPACT_REDIRECT_CHILD_TAG, IMPACT_REDIRECT_CPP_PREFIX, IMPACT_REDIRECT_OTHER_MODULE,
                      IMPACT_REDIRECT_SUBCLASS, IMPACT_REDIRECT_WRONG_KIND,
                      IMPACT_REDIRECT_NOT_FROM, "tag definition", "declaration", "DOREPLIFETIME",
                      "ini section", "ini key", "ini value", "test", "note", "other use")
_IMPACT_REDIRECT_RX = _rx(r"^\s*[+\-!.]?\s*(\w*Redirects)\s*=", re.I)
# where UE reads redirects: the CoreRedirects keys only in [CoreRedirects]; GameplayTagRedirects in the tag settings
# section (or its old place, [/Script/Engine.Engine]). Other keys (TaggedPropertyRedirects, Active*Redirects) are
# older forms with places of their own: not checked.
_IMPACT_CORE_REDIRECT_KEYS = frozenset(("objectredirects", "classredirects", "structredirects", "enumredirects",
                                        "functionredirects", "propertyredirects", "packageredirects",
                                        "assetredirects"))
_IMPACT_TAG_REDIRECT_SECTIONS = frozenset(("/script/gameplaytags.gameplaytagssettings", "/script/engine.engine"))
# the project's own config files (Config/Default<X>.ini, Config/<Platform>/<Platform><X>.ini) that UE surely reads no
# redirects from: CoreRedirects keys are read from the Engine files (and a plugin's own ini), GameplayTagRedirects from
# the GameplayTags files and Config/Tags/ (tag settings section) and the Engine files ([/Script/Engine.Engine]). Files
# of other names (one may be a plugin's) are not checked.
_IMPACT_NO_REDIRECT_INIS = frozenset(("game", "input", "editor", "editorperprojectusersettings", "editorsettings",
                                      "editorkeybindings", "editorlayout", "gameusersettings", "scalability",
                                      "deviceprofiles", "hardware", "lightmass", "crypto", "runtimeoptions",
                                      "gameplaytags"))
_IMPACT_INI_SECTION_RX = _rx(r"^[ \t]*\[([^\]\r\n]*)\]", re.M)
# the old side of a redirect line: OldName=, OldTagName=, OldClassName=... values, the first value of each
# ValueChanges pair (("Old","New")), and the ClassName= of a TaggedPropertyRedirects line
_IMPACT_REDIRECT_OLD_RX = _rx(r"(?<![A-Za-z0-9_])(Old\w*)\s*=\s*\"?([^\",)]*)", re.I)
_IMPACT_REDIRECT_PAIR_RX = _rx(r"\(\s*\"([^\"]*)\"\s*,\s*\"[^\"]*\"\s*\)")
_IMPACT_REDIRECT_CLASS_RX = _rx(r"(?<![A-Za-z0-9_])ClassName\s*=\s*\"?([^\",)]*)", re.I)
_IMPACT_REDIRECT_NEW_RX = _rx(r"(?<![A-Za-z0-9_])NewName\s*=\s*\"?([^\",)]*)", re.I)
_IMPACT_SCRIPT_NAME_RX = _rx(r"^/script/([a-z0-9_]+)\.([a-z0-9_]+)$")     # /script/<module>.<name>, lowered
# the redirect keys that apply to each kind of target (ObjectRedirects and the older keys are not checked)
_IMPACT_KIND_KEYS = {"property": ("propertyredirects",), "function": ("functionredirects",),
                     "enum value": ("enumredirects",), "enum": ("enumredirects",),
                     "class": ("classredirects", "structredirects"), "struct": ("classredirects", "structredirects"),
                     "interface": ("classredirects", "structredirects"),
                     "type": ("classredirects", "structredirects", "enumredirects")}
_IMPACT_TAGDEF_RX = _rx(r"\bUE_DEFINE_GAMEPLAY_TAG\w*\s*\(|\bFNativeGameplayTag\b|^\s*[+\-!.]?\s*GameplayTagList\s*=")
_IMPACT_REPL_RX = _rx(r"\bDOREPLIFETIME\w*\s*\(")
_IMPACT_INI_KEY_RX = _rx(r"^\s*[+\-!.]?\s*([^=\s;#\[][^=]*?)\s*=")
_IMPACT_TEST_FILE_RX = _rx(r"(^|/)(tests?|automation|functionaltests?)/|(tests?|spec)\.(cpp|h)$|(^|/)test_[^/]*\.py$",
                                  re.I)
_IMPACT_TEST_TEXT_RX = _rx(r"\bIMPLEMENT_(?:SIMPLE|COMPLEX|CUSTOM_SIMPLE|CUSTOM_COMPLEX)_AUTOMATION_TEST\b|"
                                  r"\bBEGIN_DEFINE_SPEC\b|\bDEFINE_SPEC\b|\bFAutomationTestBase\b")
IMPACT_CANNOT_SEE = ("impact cannot see: names built at runtime; string values past the bytes it read; save games; "
                     "Saved/Config user overrides; unsaved editor changes; tags and row names typed into Blueprint "
                     "pins (found by name, not verified). 'none found by name' means no link was found by name, "
                     "not that none exists.")


def _impact_count(n, word, plural=None):
    return "%d %s" % (n, word if n == 1 else (plural or word + "s"))


def _impact_i32(b, p):
    return _IMPACT_I32.unpack_from(b, p)[0]


def _impact_long_path(path):
    """Windows: the long-path prefix for paths near MAX_PATH, so deep Content folders still open."""
    if IS_WINDOWS and len(path) >= 240 and not path.startswith("\\\\?\\"):
        path = os.path.abspath(path)
        return "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path
    return path


def _impact_cloud_only(st):
    """True for a OneDrive (or other cloud) placeholder: opening it would start a download."""
    return bool(getattr(st, "st_file_attributes", 0) & _IMPACT_CLOUD_ATTRS)


def _impact_win_api():
    """The Windows calls, set up once. Importing ctypes lets other threads run, so the setup holds a lock and puts
    all five values in place in one step: reader threads that ask at the same time all get the same five."""
    if not _IMPACT_WIN:
        with _IMPACT_WIN_LOCK:
            if not _IMPACT_WIN:
                import ctypes
                import msvcrt
                from ctypes import wintypes
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                create = k32.CreateFileW
                create.restype = wintypes.HANDLE
                create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                   wintypes.DWORD, wintypes.HANDLE)
                close = k32.CloseHandle
                close.argtypes = (wintypes.HANDLE,)
                _IMPACT_WIN[:] = [create, close, msvcrt.open_osfhandle, ctypes.get_last_error,
                                  ctypes.c_void_p(-1).value]
    return _IMPACT_WIN


def _impact_open_shared(path):
    """Open for reading while sharing read, write and delete (CreateFileW), so a read never blocks an editor save
    or a p4 sync that replaces the file. A failed open raises OSError (the package counts as busy)."""
    create, close, osfhandle, last_error, invalid = _impact_win_api()
    # GENERIC_READ; FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE; OPEN_EXISTING;
    # FILE_ATTRIBUTE_NORMAL | FILE_FLAG_SEQUENTIAL_SCAN
    handle = create(path, 0x80000000, 0x7, None, 3, 0x08000080, None)
    if handle is None or handle == invalid or handle == 0:
        raise OSError(last_error(), "could not open (busy?)", path)
    try:
        fd = osfhandle(handle, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except Exception:
        close(handle)
        raise
    return os.fdopen(fd, "rb")


def _impact_open(path):
    return _impact_open_shared(path) if IS_WINDOWS else open(path, "rb")


def _impact_fstring_end(b, p, allow_empty=False):
    """End offset of the FString at p (int32 length, then ANSI or UTF-16 text and its terminator), or None."""
    if p < 0 or p + 4 > len(b):
        return None
    n = _impact_i32(b, p)
    if n == 0:
        return p + 4 if allow_empty else None
    if 0 < n <= 1025:
        end = p + 4 + n
        return end if end <= len(b) and b[end - 1] == 0 else None
    if -1025 <= n < 0:
        end = p + 4 - 2 * n
        return end if end <= len(b) and b[end - 2:end] == b"\0\0" else None
    return None


def _impact_summary(b):
    """(name table offset, name count, has hashes, total header size) from a package summary, or None when no known
    layout fits. Two layouts are known: custom versions then TotalHeaderSize (4.26 to 5.5), and a saved hash and
    TotalHeaderSize before the custom versions (5.6 and later). Unversioned packages try both. The name table walk
    then checks every entry, and the per-package self-test checks the result."""
    if len(b) < 64 or b[:4] != IMPACT_TAG:
        return None
    try:
        legacy = _impact_i32(b, 4)
        if not -12 <= legacy <= -6:          # 4.26 and 4.27 write -7, UE5 -8 and -9; newer values get the checks
            return None
        p = 12                               # tag, legacy version, LegacyUE3Version
        ue4 = _impact_i32(b, p)
        p += 4
        ue5 = 0
        if legacy <= -8:
            ue5 = _impact_i32(b, p)
            p += 4
        p += 4                               # licensee version
        for hashed in ((True, False) if ue5 >= 1016 else (False, True)):
            q, header = p, 0
            if hashed:
                header = _impact_i32(b, q + 20)
                q += 24
            count = _impact_i32(b, q)
            q += 4
            if not 0 <= count <= 4096:
                continue
            q += 20 * count                  # custom versions: guid and int32
            if not hashed:
                header = _impact_i32(b, q)
                q += 4
            q = _impact_fstring_end(b, q, True)       # package (folder) name
            if q is None or q + 12 > len(b):
                continue
            names, offset = struct.unpack_from("<ii", b, q + 4)
            if not (0 < names <= 4000000 and q + 12 <= offset < header):
                continue
            if offset + 4 <= len(b):
                first = _impact_i32(b, offset)
                if not (0 < first <= 1025 or -1025 <= first < 0):
                    continue
                end = offset + 4 + (first if first > 0 else -2 * first)
                if end <= len(b) and _impact_fstring_end(b, offset) is None:
                    continue
            return offset, names, ue4 >= 504 or ue4 == 0, header
    except struct.error:
        return None
    return None


def _impact_walk_names(b, offset, count, hashes):
    """The name table's entries joined by '\\n', and the offset after the table. Raises IndexError when b ends
    first, ValueError when an entry is not valid."""
    unpack = _IMPACT_I32.unpack_from
    size = len(b)
    extra = 4 if hashes else 0               # two uint16 hashes after each entry (4.12 and later)
    parts = []
    add = parts.append
    wide = False
    p = offset
    try:
        for _ in range(count):
            n = unpack(b, p)[0]
            p += 4
            if 0 < n <= 1025:
                end = p + n
                if end > size:
                    raise IndexError(end)
                if b[end - 1]:
                    raise ValueError(p)
                add(b[p:end - 1])
            elif -1025 <= n < 0:
                end = p - 2 * n
                if end > size:
                    raise IndexError(end)
                if b[end - 2:end] != b"\0\0":
                    raise ValueError(p)
                add(b[p:end - 2].decode("utf-16-le", "replace"))
                wide = True
            else:
                raise ValueError(p)
            p = end + extra
    except struct.error:
        raise IndexError(p)
    if p > size:
        raise IndexError(p)
    if wide:
        parts = [x if isinstance(x, str) else x.decode("latin-1") for x in parts]
        text = "\n".join(parts)
    else:
        text = b"\n".join(parts).decode("latin-1")
    if text.count("\n") != max(0, count - 1):         # a name holding a line break (never valid): keep it whole
        text = "\n".join((x if isinstance(x, str) else x.decode("latin-1")).replace("\n", " ") for x in parts)
    return text, p


def _impact_scan_strings(b):
    """Length-prefixed ANSI strings anywhere in b: the names of a package whose layout is not recognised."""
    out, seen = [], set()
    for m in _IMPACT_ANSI_RUN_RX.finditer(b):
        s, e = m.span()
        if s >= 4 and _impact_i32(b, s - 4) == e - s:
            text = b[s:e - 1].decode("latin-1")
            if text not in seen:
                seen.add(text)
                out.append(text)
    return out


def _impact_bytes(text):
    """A search term as the bytes a package stores (ASCII, or UTF-16 for other names), lowered as bytes."""
    try:
        return text.encode("ascii").lower(), 1
    except UnicodeEncodeError:
        return text.encode("utf-16-le").lower(), 2


def _impact_has_entry(b, low, span, text):
    """True if the name table (span of b; low is b lowered) holds text as a whole entry: the int32 length before it
    matches and the terminator follows."""
    data, width = _impact_bytes(text)
    needle = data + b"\0" * width
    want = len(needle) if width == 1 else -(len(needle) // 2)
    i = low.find(needle, span[0], span[1])
    while i != -1:
        if i >= span[0] + 4 and _impact_i32(b, i - 4) == want:
            return True
        i = low.find(needle, i + 1, span[1])
    return False


def _impact_numbered_base(text):
    """The stored base of a name or path ending in _N (N without a leading zero, or exactly 0), else None. The
    engine keeps such names as base + number, so M_Cube_1 is stored as M_Cube."""
    m = _IMPACT_NUMBERED_RX.match(text)
    if m and int(m.group(2)) < 2147483647 and not m.group(1).endswith("/"):
        return m.group(1)
    return None


def _impact_native_parent(f, b, header, wide_from=None):
    """The native parent class path ('/Script/Module.Class') a Blueprint's header records near its end, or ''.
    wide_from (a Blueprint asset: the end of its name table): when the end of the header does not hold it, search
    from there to the end of the header in one read. 4.26 records it only once, before the Find-in-Blueprints data,
    which grows with the graph and can push it far from the end."""
    wide = wide_from is not None and header > IMPACT_TAIL_MAX and wide_from < header
    if 0 < header <= len(b):
        m = _IMPACT_NATIVE_RX.search(b, max(0, header - IMPACT_TAIL_MAX), header)
        if not m and wide:
            m = _IMPACT_NATIVE_RX.search(b, wide_from, header)
        return m.group(1).decode("ascii") if m else ""
    for size in (IMPACT_TAIL_READ, IMPACT_TAIL_MAX):
        start = max(0, header - size)
        f.seek(start)
        m = _IMPACT_NATIVE_RX.search(f.read(header - start))
        if m:
            return m.group(1).decode("ascii")
        if start == 0:
            break
    if wide:
        f.seek(wide_from)
        m = _IMPACT_NATIVE_RX.search(f.read(min(header - wide_from, IMPACT_NAMES_CAP)))
        if m:
            return m.group(1).decode("ascii")
    return ""


def _impact_parse(f, own_path, is_map=False):
    b = f.read(IMPACT_FIRST_READ)
    if b[:4] != IMPACT_TAG:
        return "notpkg", "", "", b"", (0, 0)
    info = _impact_summary(b)
    names, span = None, (0, 0)
    while info and names is None:
        try:
            names, end = _impact_walk_names(b, info[0], info[1], info[2])
            span = (info[0], end)
        except ValueError:
            break
        except IndexError:
            more = f.read(min(len(b), IMPACT_NAMES_CAP - len(b))) if len(b) < IMPACT_NAMES_CAP else b""
            if not more:
                break
            b += more
    if names is None:
        if len(b) < IMPACT_FALLBACK_READ:
            b += f.read(IMPACT_FALLBACK_READ - len(b))
        # a Blueprint's native parent: the tag is found by its own name, so it needs no parsed layout
        m = _IMPACT_NATIVE_RX.search(b) if not is_map and b.find(b"BlueprintGeneratedClass\x00") != -1 else None
        native = m.group(1).decode("ascii") if m else ""
        return "unparsed", "\n".join(_impact_scan_strings(b)), native, b.lower(), (0, 0)
    low = b.lower()
    how = "names"
    base = _impact_numbered_base(own_path)
    if not any(_impact_has_entry(b, low, span, t) for t in ([own_path, base] if base else [own_path])):
        how = "suspect"
        if len(b) < IMPACT_FALLBACK_READ:
            b += f.read(IMPACT_FALLBACK_READ - len(b))
            low = b.lower()
        have = set(names.split("\n"))
        extra = [x for x in _impact_scan_strings(b) if x not in have]
        if extra:
            names = "\n".join([names] + extra) if names else "\n".join(extra)
    native = ""
    if b.find(b"BlueprintGeneratedClass\x00", span[0], span[1]) != -1:
        # a Blueprint asset defines <name>_C (a map defines one for its level Blueprint, which records no parent)
        own_class = not is_map and _impact_has_entry(b, low, span, own_path.rsplit("/", 1)[-1] + "_C")
        native = _impact_native_parent(f, b, info[3], span[1] if own_class else None)
    return how, names, native, low, span


def _impact_read_package(path, own_path):
    """Read one package header. Returns (how, names joined by '\\n', native parent, bytes read lowered, name table
    span); how is names, unparsed (layout not recognised), suspect (failed the self-test), notpkg or busy."""
    try:
        f = _impact_open(_impact_long_path(path))
    except (OSError, IOError, ValueError):
        return "busy", "", "", b"", (0, 0)
    try:
        with f:
            return _impact_parse(f, own_path, path.lower().endswith(".umap"))
    except (OSError, IOError, MemoryError):
        return "busy", "", "", b"", (0, 0)


def _impact_read_many(jobs, deadline):
    """Yield (job, result) in order for jobs of (index, path, own path); no new read starts after the deadline.
    Windows uses IMPACT_THREADS reader threads; elsewhere one."""
    if IMPACT_THREADS <= 1:
        for job in jobs:
            if time.time() > deadline:
                return
            yield job, _impact_read_package(job[1], job[2])
        return
    from concurrent.futures import ThreadPoolExecutor
    if IS_WINDOWS:
        try:
            _impact_win_api()        # set up here, before the threads start
        except Exception:
            pass                     # the same error then comes back from each open
    pending, it, more = [], iter(jobs), True
    with ThreadPoolExecutor(IMPACT_THREADS) as pool:
        while True:
            while more and len(pending) < IMPACT_THREADS * 8:
                job = next(it, None)
                if job is None or time.time() > deadline:
                    more = False
                    break
                pending.append((job, pool.submit(_impact_read_package, job[1], job[2])))
            if not pending:
                return
            job, future = pending.pop(0)
            yield job, future.result()


def _impact_unparsed_blueprint(pk, entry):
    """True for a package read as unparsed that is a Blueprint asset (a .uasset naming BlueprintGeneratedClass and
    its own <name>_C) with no native parent found: whether it (and so its placed instances) derives from a class
    target cannot be confirmed. Its own Blueprint children record their native parent themselves."""
    if entry is None or entry[2] != "unparsed" or entry[4] or pk[5] or "blueprintgeneratedclass" not in entry[3]:
        return False
    return ("\n%s_c\n" % pk[2].rsplit("/", 1)[-1].lower()) in "\n%s\n" % entry[3]


def _impact_stat(path):
    """(size, modified time in ns) of a file, or None when it is missing or cannot be read."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


def _impact_cache_ok(entry):
    return (isinstance(entry, list) and len(entry) == 6 and isinstance(entry[0], int) and isinstance(entry[1], int)
            and isinstance(entry[2], str) and isinstance(entry[3], str) and isinstance(entry[4], str))


def impact_cache_load(path):
    """(packages, state): state is 'none' (no cache yet), 'loaded', 'damaged' or 'other reader'. A cache that cannot
    be used is ignored; the run rebuilds it."""
    if not os.path.isfile(path):
        return {}, "none"
    try:
        with _impact_open(path) as f:      # closed before the slow part: an open file blocks another run's save
            raw = f.read()
        text = gzip.decompress(raw).decode("utf-8")
        raw = None
        obj = json.loads(text)
    except Exception:            # truncated, not gzip, not JSON, unreadable: all mean "rebuild"
        return {}, "damaged"
    if not isinstance(obj, dict) or not isinstance(obj.get("packages"), dict):
        return {}, "damaged"
    if obj.get("format") != IMPACT_CACHE_FORMAT or obj.get("reader") != IMPACT_READER_VERSION:
        return {}, "other reader"
    return obj["packages"], "loaded"


def _impact_lock(path, wait=10.0, stale=60.0):
    """Take a lock file (created exclusively) for one cache save; wait up to `wait` s, and take over a lock older than
    `stale` s (a run that died). Kept for backwards compatibility; impact_cache_save uses _LocalLock."""
    try:
        ensure_dir(os.path.dirname(path))
    except OSError:
        pass
    end = time.time() + wait
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except OSError as e:
            if e.errno not in (errno.EEXIST, errno.EACCES):
                return False
        try:
            if time.time() - os.path.getmtime(path) > stale:
                os.remove(path)
                continue
        except OSError:
            pass
        if time.time() > end:
            return False
        time.sleep(0.05)


def _impact_drop_stale_temps(path, age=600):
    """Remove temporary cache files left by runs killed during a save (another run's live save rewrites its own about
    every MB, so one untouched for `age` seconds is dead). A file still open on Windows cannot be removed: left as is."""
    folder, base = os.path.split(path)
    mine = "%s.tmp%d" % (base, os.getpid())
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if name.startswith(base + ".tmp") and name != mine:
            full = os.path.join(folder, name)
            try:
                if time.time() - os.path.getmtime(full) > age:
                    os.remove(full)
            except OSError:
                pass


def impact_cache_save(path, packages, progress=None):
    """Write the cache in one step: a temporary file, then a rename (retried while Windows holds the old file).
    The JSON is ASCII (other characters escaped): one wide character in any name would otherwise make the whole text
    two or four bytes a character here and when it is loaded. progress(done, total) is called per MB written."""
    data = json.dumps({"format": IMPACT_CACHE_FORMAT, "reader": IMPACT_READER_VERSION, "uak": UAK_VERSION,
                       "packages": packages}, separators=(",", ":"))
    ensure_dir(os.path.dirname(path))
    tmp = "%s.tmp%d" % (path, os.getpid())
    try:
        with open(tmp, "wb") as raw:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=IMPACT_CACHE_LEVEL, mtime=0) as gz:
                for at in range(0, len(data), 1 << 20):
                    if progress:
                        progress(at >> 20, (len(data) >> 20) + 1)
                    gz.write(data[at:at + (1 << 20)].encode("ascii"))
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                return
            except OSError:
                if attempt == 19:
                    raise
                time.sleep(0.05)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _impact_balanced_end(text, i):
    """Index after the parenthesis that closes the one at text[i], or -1."""
    depth = 0
    for j in range(i, min(len(text), i + 4000)):
        c = text[j]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
    return -1


def _impact_skip_cpp_trivia(text, pos, allow_api=False):
    """Advance `pos` past whitespace, comments, C++ [[...]] attributes, UE_DEPRECATED(...), alignas(...),
    PRAGMA_*_DEPRECATION_WARNINGS, and (when allow_api=True) *_API export macros."""
    n = len(text)
    while pos < n:
        c = text[pos]
        if c in " \t\r\n":
            pos += 1
            continue
        if text.startswith("//", pos):
            nl = text.find("\n", pos + 2)
            pos = n if nl < 0 else nl + 1
            continue
        if text.startswith("/*", pos):
            end_c = text.find("*/", pos + 2)
            pos = n if end_c < 0 else end_c + 2
            continue
        if text.startswith("[[", pos):
            end_a = text.find("]]", pos + 2)
            if end_a >= 0:
                pos = end_a + 2
                continue
        m_attr = re.match(r"(?:UE_DEPRECATED|DEPRECATED|alignas|__declspec)\s*\(", text[pos:])
        if m_attr:
            end_p = _impact_balanced_end(text, pos + m_attr.end() - 1)
            if end_p > pos:
                pos = end_p
                continue
        m_pragma = re.match(r"PRAGMA_(?:DISABLE|ENABLE)_DEPRECATION_WARNINGS\b", text[pos:])
        if m_pragma:
            pos += m_pragma.end()
            continue
        if allow_api:
            m_api = re.match(r"[A-Z0-9_]+_API\b", text[pos:])
            if m_api:
                pos += m_api.end()
                continue
        break
    return pos


def _impact_parse_type_head(text, pos):
    """Parse a UCLASS/USTRUCT/UINTERFACE/UENUM header starting at `pos` (after the macro's ')').
    Handles template<...>, *_API, UE_DEPRECATED(...), [[deprecated(...)]] before or after class/struct/enum.
    Returns (cpp_name, base_name, end_pos) or None."""
    pos = _impact_skip_cpp_trivia(text, pos, allow_api=False)
    m_tpl = re.match(r"template\s*<[^>]*>", text[pos:])
    if m_tpl:
        pos = _impact_skip_cpp_trivia(text, pos + m_tpl.end(), allow_api=False)
    m_kw = re.match(r"(class|struct|enum)(?:\s+(?:class|struct))?\b", text[pos:])
    if not m_kw:
        return None
    pos = _impact_skip_cpp_trivia(text, pos + m_kw.end(), allow_api=True)
    m_name = re.match(r"(\w+)(?:\s+final\b)?", text[pos:])
    if not m_name:
        return None
    cpp = m_name.group(1)
    pos = _impact_skip_cpp_trivia(text, pos + m_name.end(), allow_api=False)
    base = ""
    if pos < len(text) and text[pos] == ":":
        m_base = re.match(r":\s*(?:public\s+|protected\s+|private\s+)?(?:\w+\s*::\s*)*(\w+)", text[pos:])
        if m_base:
            base = m_base.group(1)
            pos += m_base.end()
    return cpp, base, pos


def _impact_body_span(text, pos):
    """Find the (open_brace, close_brace) span of a class/struct body starting after its header at `pos`.
    Returns None for forward declarations (';' before '{'); returns (open, len(text)) if unclosed."""
    n = len(text)
    i = pos
    open_at = -1
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n:
            if text[i + 1] == "/":
                nl = text.find("\n", i + 2)
                i = n if nl < 0 else nl + 1
                continue
            if text[i + 1] == "*":
                ec = text.find("*/", i + 2)
                i = n if ec < 0 else ec + 2
                continue
        if c in ("'", '"'):
            q = c
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == q:
                    i += 1
                    break
                i += 1
            continue
        if c == ";":
            return None
        if c == "{":
            open_at = i
            break
        i += 1
    if open_at < 0:
        return None
    depth = 0
    i = open_at
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n:
            if text[i + 1] == "/":
                nl = text.find("\n", i + 2)
                i = n if nl < 0 else nl + 1
                continue
            if text[i + 1] == "*":
                ec = text.find("*/", i + 2)
                i = n if ec < 0 else ec + 2
                continue
        if c in ("'", '"'):
            q = c
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == q:
                    i += 1
                    break
                i += 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return open_at, i
        i += 1
    return open_at, n


def _impact_module_of(rel, build_dirs=None):
    """The module a Source file belongs to: the nearest folder above it with a <Module>.Build.cs (build_dirs maps
    lowered folders to module names), else the folder right under Source."""
    parts = rel.split("/")
    if build_dirs:
        for i in range(len(parts) - 1, 0, -1):
            module = build_dirs.get("/".join(parts[:i]).lower())
            if module:
                return module
    for i, part in enumerate(parts[:-2]):
        if part.lower() == "source":
            return parts[i + 1]
    return ""


def impact_declarations(rel, text, build_dirs=None):
    """Reflected declarations in one C++ file: UCLASS/USTRUCT/UINTERFACE/UENUM types and UPROPERTY/UFUNCTION
    members, each with its reflected name (the A/U/F/I prefix removed the way UHT does), owner, base and line."""
    out, types, scopes = [], [], []
    module = _impact_module_of(rel, build_dirs)
    line, at = 1, 0
    for m in _IMPACT_MACRO_RX.finditer(text):
        start = text.rfind("\n", 0, m.start()) + 1
        if "//" in text[start:m.start()]:
            continue
        end = _impact_balanced_end(text, m.end() - 1)
        if end < 0:
            continue
        macro = m.group(1)
        line += text.count("\n", at, m.start())
        at = m.start()
        if macro in ("UCLASS", "USTRUCT", "UINTERFACE", "UENUM"):
            parsed = _impact_parse_type_head(text, end)
            if not parsed:
                continue
            cpp, base, head_end = parsed
            kind = {"UCLASS": "class", "USTRUCT": "struct", "UINTERFACE": "interface", "UENUM": "enum"}[macro]
            prefixes = _IMPACT_TYPE_PREFIXES.get(kind, "")
            name = cpp[1:] if len(cpp) > 2 and cpp[0] in prefixes and cpp[1].isupper() else cpp
            decl = {"kind": kind, "cpp": cpp, "name": name, "owner": "", "base": base,
                    "file": rel, "line": line, "module": module, "pos": m.start()}
            types.append(decl)
            if kind != "enum":
                span = _impact_body_span(text, head_end)
                if span is not None:
                    scopes.append((span[0], span[1], decl))
            out.append(decl)
            continue
        stop = text.find("(" if macro == "UFUNCTION" else ";", end)
        if stop < 0 or stop - end > 400:
            continue
        seg = re.sub(r"//[^\n]*", "", text[end:stop])
        if macro == "UFUNCTION":
            words = re.findall(r"\w+", seg)
            name = words[-1] if words else ""
        else:
            seg = re.split(r"[={]", seg, maxsplit=1)[0]
            mm = _IMPACT_MEMBER_END_RX.search(seg.strip())
            name = mm.group(1) if mm else ""
        if not name or name[0].isdigit():
            continue
        enclosing = [s for s in scopes if s[0] < m.start() < s[1]]
        if enclosing:
            owner = max(enclosing, key=lambda s: s[0])[2]
        else:
            non_enum = [d for d in types if d["pos"] < m.start() and d["kind"] != "enum"]
            owner = non_enum[-1] if non_enum else None
        out.append({"kind": "function" if macro == "UFUNCTION" else "property", "cpp": name, "name": name,
                    "owner": owner["name"] if owner else "", "owner_cpp": owner["cpp"] if owner else "",
                    "owner_kind": owner["kind"] if owner else "", "base": "", "file": rel, "line": line,
                    "module": module, "pos": m.start()})
    return out


def _impact_classify(entry, needle, role):
    if entry == needle:
        return "exact"
    if role == "path":
        # a path ends the entry or is followed by . : ' or a double quote ('path.Object', 'path:Sub', quoted
        # class paths), and starts the entry or follows a quote
        j = entry.find(needle)
        while j != -1:
            after = entry[j + len(needle):j + len(needle) + 1]
            if (j == 0 or entry[j - 1] in "'\"") and after in ("", ".", ":", "'", '"'):
                return "exact"
            j = entry.find(needle, j + 1)
    elif role == "tag" and entry.startswith(needle + "."):
        return "child"
    return "contains"


_IMPACT_CLASS_RANK = {"exact": 0, "child": 1, "contains": 2}


def impact_scan(chunks, needles, progress=None):
    """Search the name entries of every package for each needle. chunks: (list of each package's lowered entries
    joined by '\\n', index of its first package), from impact_chunks. needles: {needle: role} with role exact (whole
    entry only), name, tag (also child tags) or path (also 'path.' 'path:' and quoted). Returns {needle: {package
    index: 'exact' | 'child' | 'contains'}}. All exact needles share one pass over the entries, however many there are
    (a class with thousands of Blueprint children); each other needle is one search. progress(done, total) is called
    per chunk of the exact pass."""
    found = dict((needle, {}) for needle in needles)
    exact = set(needle for needle, role in needles.items() if role == "exact" and needle)
    if exact:
        for done, (names, first) in enumerate(chunks):
            if progress:
                progress(done, len(chunks))
            for k, text in enumerate(names):
                for entry in exact.intersection(text.split("\n")):
                    found[entry][first + k] = "exact"
    for needle, role in needles.items():
        if role == "exact" or not needle:
            continue
        hits = found[needle]
        for names, first in chunks:
            for k, text in enumerate(names):
                if needle not in text:
                    continue
                best, i = None, text.find(needle)
                while i != -1:
                    end = text.find("\n", i)
                    cls = _impact_classify(text[text.rfind("\n", 0, i) + 1:end if end != -1 else len(text)], needle,
                                           role)
                    if best is None or _IMPACT_CLASS_RANK[cls] < _IMPACT_CLASS_RANK[best]:
                        best = cls
                    if cls == "exact":           # nothing beats it: go to the next package
                        break
                    i = text.find(needle, i + 1)
                hits[first + k] = best
    return found


def impact_chunks(names_by_package, size=4 * 1024 * 1024):
    """Group packages for impact_scan (about size characters of names each; the progress steps of a long scan):
    (names_by_package[a:b], a). names_by_package: lowered '\\n'-joined strings, not copied."""
    chunks, first, used = [], 0, 0
    for index, names in enumerate(names_by_package):
        used += len(names) + 1
        if used >= size:
            chunks.append((names_by_package[first:index + 1], first))
            first, used = index + 1, 0
    if first < len(names_by_package):
        chunks.append((names_by_package[first:], first))
    return chunks


def _impact_asset_path(text):
    """'/Game/A/B.B', "Blueprint'/Game/A/B.B_C'" or '/Game/A/B' -> '/Game/A/B' (the package path)."""
    m = re.match(r"^[^'\"]*['\"](/[^'\"]*)['\"]$", text.strip())
    path = (m.group(1) if m else text.strip()).rstrip("/")
    head, _, last = path.rpartition("/")
    last = re.split(r"[.:]", last, maxsplit=1)[0]
    return head + "/" + last if head else "/" + last


def _impact_redirect_olds(line):
    """The old side of a redirect line, lowered: (key, value) for each Old...= value, and ('valuechanges', value) for
    the first value of each ValueChanges pair."""
    low = line.lower()
    olds = [(key, v.strip()) for key, v in _IMPACT_REDIRECT_OLD_RX.findall(low)]
    at = low.find("valuechanges")
    if at != -1:
        olds.extend(("valuechanges", v.strip()) for v in _IMPACT_REDIRECT_PAIR_RX.findall(low, at))
    return [(key, v) for key, v in olds if v]


def _impact_script_module(value):
    """The <module> of a lowered value that starts with /script/<module>. or /script/<module>:, else ''."""
    m = re.match(r"^/script/([a-z0-9_]+)[.:]", value)
    return m.group(1) if m else ""


def _impact_redirect_scopes(line, term):
    """For a redirect line from term (lowered): (module, class) for each old value that is term or ends with it after
    a '.', '/' or ':'. class: the one named just before the member ('mycharacter' for
    OldName="/Script/MyGame.MyCharacter.Health", or the ClassName= of a TaggedPropertyRedirects line), '' when there
    is none; module: the value's /Script/<module> ('mygame'), '' when it names none (for an enum value, the module of
    the line's OldName). [] when term is not on the old side. A tag must be the whole OldTagName
    (Cooldown.Ability.Fire is not Ability.Fire); a path may be followed by its object name ('path.Object')."""
    scopes = []
    olds = _impact_redirect_olds(line)
    for key, v in olds:
        if term.startswith("/"):
            if v == term or (v.startswith(term) and v[len(term):len(term) + 1] in (".", ":")):
                scopes.append(("", ""))
            continue
        if v != term and (key == "oldtagname" or not (v.endswith(term) and v[-len(term) - 1] in "./:")):
            continue
        segments = [x for x in re.split(r"[./:]", v) if x] if key != "oldtagname" else []
        if key == "valuechanges":                            # an enum value: its enum is the line's OldName
            enum = [x for k, x in olds if k == "oldname"]
            module = _impact_script_module(enum[0]) if enum else ""
            if len(segments) < 2:
                scopes.append((module, ([x for x in re.split(r"[./:]", enum[0]) if x] or [""])[-1] if enum else ""))
                continue
            scopes.append((module, segments[-2]))
            continue
        m = _IMPACT_REDIRECT_CLASS_RX.search(line) if v == term else None
        scopes.append((_impact_script_module(v), m.group(1).strip().lower().split(".")[-1] if m else
                       segments[-2] if len(segments) > 1 else ""))
    return scopes


def _impact_redirect_owner(line, term):
    """For a redirect line from term (lowered): the class of each old value that names it (_impact_redirect_scopes),
    '' when there is none. [] when term is not on the old side."""
    return [owner for _module, owner in _impact_redirect_scopes(line, term)]


def _impact_redirect_read(line, section):
    """False for a redirect line in a section UE does not read it from (section: the [section] it is under, '' for
    none): a CoreRedirects key outside [CoreRedirects], or GameplayTagRedirects outside the tag settings."""
    m = _IMPACT_REDIRECT_RX.search(line)
    key, section = (m.group(1).lower() if m else ""), section.strip().lower()
    if key in _IMPACT_CORE_REDIRECT_KEYS:
        return section == "coreredirects"
    if key == "gameplaytagredirects":
        return section in _IMPACT_TAG_REDIRECT_SECTIONS
    return True


def _impact_redirect_file_read(line, rel, section=None):
    """False for a redirect line in a project config file UE surely does not read that kind from: a CoreRedirects
    key outside the Engine files, GameplayTagRedirects outside the GameplayTags and Engine files and Config/Tags/.
    rel: the file, project-relative; plugin files (and every file of a plugin project, given as '') are not checked.
    section: the line's [section] (None: not paired): UE reads the tag settings section only from the GameplayTags
    files and Config/Tags/, and [/Script/Engine.Engine] only from the Engine files."""
    parts = rel.lower().split("/")
    if len(parts) < 2 or parts[0] != "config" or not parts[-1].endswith(".ini"):
        return True
    m = _IMPACT_REDIRECT_RX.search(line)
    key = m.group(1).lower() if m else ""
    if key not in _IMPACT_CORE_REDIRECT_KEYS and key != "gameplaytagredirects":
        return True
    section = section.strip().lower() if section is not None else None
    if len(parts) > 2 and parts[1] == "tags":
        return key == "gameplaytagredirects" and section != "/script/engine.engine"
    name = parts[-1][:-4]
    for prefix in ("default", "base") + ((parts[-2],) if len(parts) > 2 else ()):
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    if key == "gameplaytagredirects" and section is not None:
        if (name, section) in (("engine", "/script/gameplaytags.gameplaytagssettings"),
                               ("gameplaytags", "/script/engine.engine")):
            return False
    return name not in _IMPACT_NO_REDIRECT_INIS or (key == "gameplaytagredirects" and name == "gameplaytags")


def _impact_first_reason(labels):
    """Of the reasons the old values of one redirect line do not apply (None: one applies), the one to show."""
    for label in (IMPACT_REDIRECT_SUBCLASS, IMPACT_REDIRECT_OTHER_MODULE, IMPACT_REDIRECT_CPP_PREFIX):
        if label in labels:
            return label
    return IMPACT_REDIRECT_NOT_FROM


def _impact_ini_heads(text):
    """The [section] lines of ini text: [(offset, section name)]."""
    return [(m.start(), m.group(1).strip()) for m in _IMPACT_INI_SECTION_RX.finditer(text)]


def _impact_code_label(rel, line, prev, term, ext, kinds, section=None, config=None):
    """Label of one code, config or note line that names term (lowered). A redirect line is a 'redirect line' only
    when term is its old side; one that names term otherwise (as the new name, inside a longer path, as part of
    another tag) is a 'redirect line (not from it)', except a child tag's own line in a tag's answer
    (IMPACT_REDIRECT_CHILD_TAG). section: the ini [section] of the line (None: not checked); a redirect in a section
    UE does not read redirects from is IMPACT_REDIRECT_WRONG_SECTION. config: the file for the file check (None: not
    checked); in a file UE does not read it from (with that section), IMPACT_REDIRECT_WRONG_FILE."""
    if kinds.get("note"):
        return "note"
    if ext == ".ini" and _IMPACT_REDIRECT_RX.search(line):
        child = False
        if not _impact_redirect_owner(line, term):
            child = "." in term and not term.startswith("/") and any(
                key == "oldtagname" and v.startswith(term + ".") for key, v in _impact_redirect_olds(line))
            if not child:
                return IMPACT_REDIRECT_NOT_FROM
        if section is not None and not _impact_redirect_read(line, section):
            return IMPACT_REDIRECT_WRONG_SECTION
        if config is not None and not _impact_redirect_file_read(line, config, section):
            return IMPACT_REDIRECT_WRONG_FILE
        return IMPACT_REDIRECT_CHILD_TAG if child else "redirect line"
    if _IMPACT_TAGDEF_RX.search(line) or (kinds.get("tag_table") and "." in term):
        return "tag definition"
    if ext in (".h", ".hpp", ".inl", ".cpp", ".cc", ".cs"):
        if _IMPACT_REPL_RX.search(line):
            return "DOREPLIFETIME"
        if kinds.get("test"):
            return "test"
        s = line.strip()
        if (re.search(r"\b(?:class|struct|enum|union|interface|namespace)\s+(?:class\s+)?(?:[A-Z0-9_]+_API\s+)?"
                      + re.escape(term) + r"\b", s, re.I) and not s.endswith(";")) \
                or re.search(r"\b(?:UPROPERTY|UFUNCTION)\s*\(|\bUMETA\s*\(", s) \
                or (ext in (".h", ".hpp", ".inl") and re.match(r"\s*(?:UPROPERTY|UFUNCTION)\s*\(", prev)):
            return "declaration"
        return "other use"
    if ext == ".ini":
        s = line.strip()
        if s.startswith("["):
            return "ini section"
        m = _IMPACT_INI_KEY_RX.match(line)
        if m and term in m.group(1).lower():
            return "ini key"
        return "ini value"
    if kinds.get("test"):
        return "test"
    return "other use"


class ImpactRun(object):
    """One `uak impact` run: walk, read (or reuse) package headers, search text, confirm links, answer."""

    def __init__(self, project, args):
        self.p = project
        self.a = args
        self.t0 = time.time()
        self.max_seconds = float(args.max_seconds if args.max_seconds is not None else
                                 IMPACT_FILL_SECONDS if getattr(args, "fill", False) else IMPACT_DEFAULT_SECONDS)
        self.deadline = self.t0 + self.max_seconds        # no target starts its check after it (but the first)
        self.read_deadline = self.t0 + self.max_seconds * IMPACT_READ_SHARE
        self.next_progress = self.t0 + IMPACT_PROGRESS_SECONDS
        self.cache_path = os.path.join(project.local_dir, IMPACT_CACHE_NAME)
        # how: packages by how they were read (from the cache or now): names, unparsed, suspect, notpkg
        self.n = {"folder_errors": 0, "thirdparty": 0, "text_read": 0, "text_budget": 0,
                  "from_cache": 0, "read_now": 0, "busy": 0, "busy_walk": 0, "budget": 0, "plugin_roots": 0,
                  "cloud": 0, "engine_skipped": 0, "unchecked": 0, "checkable": 0}
        self.how = {"names": 0, "unparsed": 0, "suspect": 0, "notpkg": 0}
        self.folder_error_examples = []
        self.skipped = []                 # (mount path, reason) found by the walk: cloud-only or not readable
        self.visited = set()
        self.redirect_at = {}             # (file, line number): (the whole redirect line, its ini [section])
        self.read_first_s = 0.0           # seconds the package reads before the text search took
        self.cache_written = False
        self.cache_error = None

    # ----------------------------------------------------------------- where things are
    def roots(self):
        p = self.p
        self.mounts = []              # (Content folder, mount)
        kit = set()
        if p.kind == "plugin":
            name = os.path.splitext(os.path.basename(p.descriptor_path or p.dir))[0]
            self.mounts.append((os.path.join(p.dir, "Content"), "/" + name))
        else:
            self.mounts.append((os.path.join(p.dir, "Content"), "/Game"))
        for key, (name, path) in sorted(find_uplugins(os.path.join(p.dir, "Plugins")).items()):
            root = os.path.dirname(path)
            if key in KIT_PLUGIN_NAMES:
                kit.add(os.path.normcase(os.path.abspath(root)))
                continue
            self.n["plugin_roots"] += 1
            self.mounts.append((os.path.join(root, "Content"), "/" + name))
        self.kit_roots = kit
        self.mount_names = dict((m[1:].lower(), m) for _, m in self.mounts)

    def walk(self):
        """One pass over the project folder: packages (with size and modified time) and the text files to search."""
        content = dict((os.path.normcase(os.path.abspath(d)), m) for d, m in self.mounts)
        self.packages, self.texts = [], []
        self.walk_failures = []
        stack = [(self.p.dir, "", None, "", False)]
        while stack:
            self.progress("files listed", len(self.packages) + len(self.texts))
            folder, rel, mount, mrel, notes = stack.pop()
            try:
                with os.scandir(_impact_long_path(folder)) as it:
                    entries = list(it)
            except OSError as e:
                self.n["folder_errors"] += 1
                if len(self.folder_error_examples) < 3:
                    self.folder_error_examples.append("%s (%s)" % (rel or ".", e.strerror or e))
                self.walk_failures.append((os.path.normcase(os.path.abspath(folder)), mount, mrel, rel))
                continue
            subdirs = []
            for e in entries:
                name, low = e.name, e.name.lower()
                child_rel = rel + "/" + name if rel else name
                ext = os.path.splitext(low)[1]
                try:
                    is_dir = ext not in IMPACT_PACKAGE_EXTS and e.is_dir()
                except OSError:
                    is_dir = False
                if is_dir:
                    # generated and ThirdParty folders of the project and its plugins; inside Content a folder of
                    # that name holds ordinary packages
                    if low.startswith(".") or low in IMPACT_SKIP_ANYWHERE \
                            or (mount is None and low in IMPACT_SKIP_DIRS):
                        continue
                    if low == "thirdparty" and mount is None:
                        self.n["thirdparty"] += 1
                        continue
                    path = os.path.join(folder, name)
                    if not rel and low == "engine" and os.path.isfile(os.path.join(path, "Build", "Build.version")):
                        self.n["engine_skipped"] = 1             # an engine tree inside the project folder
                        continue
                    if not rel and low == "agentkit":
                        custom = os.path.join(path, "custom")
                        if os.path.isdir(custom):
                            subdirs.append((custom, name + "/custom", None, "", True))
                        continue
                    key = os.path.normcase(os.path.abspath(path))
                    if key in self.kit_roots:
                        continue
                    if e.is_symlink():
                        real = os.path.normcase(os.path.realpath(path))
                        if real in self.visited:
                            continue
                        self.visited.add(real)
                    if key in content:
                        subdirs.append((path, child_rel, content[key], "", notes))
                    else:
                        subdirs.append((path, child_rel, mount, (mrel + "/" + name if mrel else name)
                                        if mount else "", notes))
                    continue
                if notes:
                    if ext in IMPACT_TEXT_EXTS or ext == ".md":
                        self.texts.append((child_rel, os.path.join(folder, name), True))
                    continue
                if ext in IMPACT_PACKAGE_EXTS:
                    if mount is None:
                        continue
                    stem = os.path.splitext(name)[0]
                    mpath = mount + "/" + (mrel + "/" if mrel else "") + stem
                    try:
                        st = e.stat()
                    except OSError:
                        self.skipped.append((mpath, "busy"))
                        continue
                    if _impact_cloud_only(st):
                        self.skipped.append((mpath, "cloud"))
                        continue
                    self.packages.append((child_rel, os.path.join(folder, name), mpath, st.st_size,
                                          st.st_mtime_ns, ext == ".umap"))
                elif ext in IMPACT_TEXT_EXTS:
                    self.texts.append((child_rel, os.path.join(folder, name), False))
            stack.extend(sorted(subdirs, key=lambda d: d[0], reverse=True))
        # Blueprints, data and maps first; external actor and object folders last (the time budget may cut them)
        self.packages.sort(key=lambda pk: (self.external(pk[2]), pk[0].lower()))
        self.texts.sort()
        self.stems = {}
        for i, pk in enumerate(self.packages):
            self.stems.setdefault(pk[2].rsplit("/", 1)[-1].lower(), []).append(i)

    @staticmethod
    def external(mpath):
        low = mpath.lower()
        return any("/" + d + "/" in low for d in IMPACT_EXTERNAL_DIRS)

    def mount_path_of(self, path, folder=False):
        """The mount path (/Game/...) of a file (or folder) under a Content folder, or None."""
        path = os.path.abspath(path)
        for root, mount in self.mounts:
            try:
                rel = os.path.relpath(path, root)
            except ValueError:
                continue
            if rel == "." and folder:
                return mount
            if rel == "." or rel.startswith("..") or os.path.isabs(rel):
                continue
            return mount + "/" + (rel if folder else os.path.splitext(rel)[0]).replace("\\", "/")
        return None

    def scope(self):
        """Apply --under: only packages under that folder are read and searched this run. A map folder (or a map)
        includes its World Partition actors and objects: /Game/Maps also covers /Game/__ExternalActors__/Maps."""
        self.under = None
        self.under_empty = False
        under = self.a.under
        parts = []
        if under is not None:
            if not under.startswith("/") or under.startswith("//") or os.path.isdir(under):
                under = self.mount_path_of(self.user_file(under), folder=True) or ""
            parts = [x for x in under.strip().split("/") if x]
            if len(parts) > 1 and parts[-1].split(".", 1)[0]:
                # a map or asset file (Arena.umap) or object path (Arena.Arena) means that package: package and
                # folder names cannot hold a dot
                parts[-1] = parts[-1].split(".", 1)[0]
            if not parts or parts[0].lower() not in self.mount_names:
                raise UakError("--under %s is not a content folder of this project" % self.a.under, EXIT_USAGE,
                               hint="Give a folder such as /Game/Characters; content roots here: %s"
                                    % ", ".join(sorted(self.mount_names.values())))
            self.under = "/".join([self.mount_names[parts[0].lower()]] + parts[1:])
        low = (self.under or "").lower()
        mount, _, rest = low[1:].partition("/")
        roots = [low] + (["/%s/%s/%s" % (mount, d, rest) for d in IMPACT_EXTERNAL_DIRS] if rest else [])

        def inside(mpath):
            mpath = mpath.lower()
            return not low or any(mpath == x or mpath.startswith(x + "/") for x in roots)
        self.scoped = [i for i, pk in enumerate(self.packages) if inside(pk[2])]
        skipped_here = False
        for mpath, reason in self.skipped:
            if inside(mpath):
                skipped_here = True
                self.n[reason] += 1
                if reason == "busy":
                    self.n["busy_walk"] += 1
        if self.under and not self.scoped and not skipped_here:
            # no package there: a folder or map that does not exist is a usage error (a typo would otherwise give
            # a clean 'none found by name'); an existing folder without packages gets a note on every target
            roots = [root for root, m in self.mounts if m.lower() == "/" + parts[0].lower()]
            if not any(os.path.isdir(os.path.join(root, *parts[1:]))
                       or any(os.path.isfile(os.path.join(root, *parts[1:]) + e) for e in IMPACT_PACKAGE_EXTS)
                       for root in roots):
                import difflib
                near, shown = [], self.under.split("/")[1:]
                for root in roots:                     # close names in the deepest folder that exists
                    folder, k = root, 1
                    while k < len(parts) and os.path.isdir(os.path.join(folder, parts[k])):
                        folder, k = os.path.join(folder, parts[k]), k + 1
                    if k >= len(parts):
                        continue
                    try:
                        names = [e.name for e in os.scandir(folder) if e.is_dir()]
                    except OSError:
                        names = []
                    near += ["/" + "/".join(shown[:k] + [x]) for x in difflib.get_close_matches(parts[k], names, 2)]
                raise UakError("--under %s: no such folder or map in this project" % self.a.under, EXIT_USAGE,
                               hint="%sContent roots here: %s" % (("Did you mean %s? " % " or ".join(near[:2]))
                                                                  if near else "",
                                                                  ", ".join(sorted(self.mount_names.values()))))
            self.under_empty = True

    # ----------------------------------------------------------------- source declarations
    def declarations(self):
        self.text_cache = {}
        self.decls = []
        # module folders: <Module>.Build.cs names the module of every file below it (Source/Runtime/Combat -> Combat)
        self.build_dirs = dict((rel.rsplit("/", 1)[0].lower() if "/" in rel else "", rel.rsplit("/", 1)[-1][:-9])
                               for rel, _, notes in self.texts if not notes and rel.lower().endswith(".build.cs"))
        for done, (rel, path, notes) in enumerate(self.texts):
            if notes or os.path.splitext(rel)[1].lower() not in (".h", ".hpp", ".inl"):
                continue
            self.progress("source files read for declarations", done, len(self.texts))
            text = self.read_text_file(rel, path)
            if text is not None:
                self.text_cache[rel] = text
                if "U" in text and ("UCLASS" in text or "UPROPERTY" in text or "UFUNCTION" in text
                                    or "USTRUCT" in text or "UENUM" in text or "UINTERFACE" in text):
                    self.decls.extend(impact_declarations(rel, text, self.build_dirs))
        self.types = {}
        self.members = {}
        for d in self.decls:
            if d["kind"] in ("property", "function"):
                self.members.setdefault(d["name"].lower(), []).append(d)
                continue
            for alias in (d["cpp"], d["name"]) + (("I" + d["name"],) if d["kind"] == "interface" else ()):
                bucket = self.types.setdefault(alias.lower(), [])
                if d not in bucket:
                    bucket.append(d)

    def read_text_file(self, rel, path):
        """The whole text of a file, or None when it cannot be read or is over IMPACT_TEXT_MAX (search_text reads
        those in blocks)."""
        try:
            path = _impact_long_path(path)
            if os.path.getsize(path) > IMPACT_TEXT_MAX:
                return None
            return read_text(path)
        except (OSError, IOError):
            return None

    def text_blocks(self, rel, path):
        """The text of one file as (text, number of its first line, the line before it): one block, or for a file
        over IMPACT_TEXT_MAX several blocks of whole lines, so a big data file is searched without holding it all."""
        text = self.text_cache.get(rel)
        if text is None:
            text = self.read_text_file(rel, path)
        if text is not None:
            yield text, 1, ""
            return
        import io
        try:
            f = open(_impact_long_path(path), "rb")
            head = f.read(2)
            f.seek(0)
        except (OSError, IOError):
            return
        reader = io.TextIOWrapper(f, encoding="utf-16" if head in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig",
                                  errors="replace", newline="\n")
        with reader:
            first, prev, rest = 1, "", ""
            while True:
                try:
                    more = reader.read(IMPACT_TEXT_MAX // 4)
                except (OSError, IOError, ValueError):
                    more = ""
                text = rest + more
                if not text:
                    return
                cut = text.rfind("\n") + 1 if more else len(text)
                if not cut:
                    if len(text) < IMPACT_TEXT_MAX:
                        rest = text              # one long line so far: read on
                        continue
                    cut = len(text)
                block, rest = text[:cut], text[cut:]
                yield block, first, prev
                first += block.count("\n")
                prev = block[:-1].rsplit("\n", 1)[-1].rstrip("\r") if block.endswith("\n") else prev

    def family(self, root_names, module=""):
        """C++ classes in the family of a class: itself and its subclasses at any depth, from the UCLASS
        declarations in Source (an engine class the project does not declare still gets its project subclasses).
        Returns ({lowered reflected names}, [C++ names], {(lowered reflected name, lowered module)})."""
        cpp = set()
        for name in root_names:
            for d in self.types.get(name.lower(), []):
                if d["kind"] == "class":
                    cpp.add(d["cpp"].lower())
        reflected, shown, pairs = set(), [], set()
        if not cpp:                              # an engine class, or one this project does not declare
            cpp = set(n.lower() for n in root_names)
            reflected.update(cpp)
            cpp.update([p + n for n in list(cpp) for p in "au"])    # subclasses name the base ACharacter
            shown.append(root_names[0])
            if module:
                pairs.add((root_names[-1].lower(), module.lower()))
        classes = [d for d in self.decls if d["kind"] == "class"]
        grew = True
        while grew:
            grew = False
            for d in classes:
                if d["base"].lower() in cpp and d["cpp"].lower() not in cpp:
                    cpp.add(d["cpp"].lower())
                    grew = True
        for d in classes:
            if d["cpp"].lower() in cpp and d["name"].lower() not in reflected:
                reflected.add(d["name"].lower())
                shown.append(d["cpp"])
                if d["module"]:
                    pairs.add((d["name"].lower(), d["module"].lower()))
        return reflected, shown, pairs

    # ----------------------------------------------------------------- targets
    def new_target(self, raw, kind, display):
        return {"input": raw, "kind": kind, "display": display, "terms": [], "text": [], "bytes": [],
                "family": None, "member": None, "path": None, "self": set(), "reflected": False,
                "tag_or_row": False, "decls": [], "parent": None, "subs": [], "notes": [], "uses": [],
                "code": [], "shown": {}, "saved": set(), "linked": {}, "name_only": {}, "contains": 0,
                "redirectors": [], "warnings": [], "module": "", "member_kind": ""}

    def add_name(self, t, name, numbered=True):
        low = name.lower()
        t["terms"].append((low, "name", "name"))
        if name not in t["text"]:
            t["text"].append(name)
        t["bytes"].append(_impact_bytes(name)[0])
        base = _impact_numbered_base(name) if numbered else None
        if base:
            t["terms"].append((base.lower(), "exact", "numbered"))
            t["shown"][base.lower()] = base
            t["notes"].append("%s is stored as %s + a number, so packages naming %s may use it or a numbered "
                              "sibling" % (name, base, base))

    def add_path(self, t, path):
        t["path"] = path
        t["terms"].append((path.lower(), "path", "path"))
        t["text"].append(path)
        t["bytes"].append(_impact_bytes(path)[0])
        base = _impact_numbered_base(path)
        if base:
            t["terms"].append((base.lower(), "path", "path-numbered"))
            t["shown"][base.lower()] = base
            t["notes"].append("%s is stored as %s + a number: a package naming %s uses it or a numbered sibling"
                              % (path, base, base))
        for i in self.stems.get(path.rsplit("/", 1)[-1].lower(), []):
            if self.packages[i][2].lower() == path.lower():
                t["self"].add(i)

    def set_class(self, t, names, member=None, module=""):
        reflected, shown, pairs = self.family(names, module)
        t["family"] = reflected
        t["family_classes"] = shown or list(names[:1])
        t["family_pairs"] = pairs              # (class, module): a package naming both uses that class
        t["family_root"] = names[0]
        t["member"] = member

    def decl_target(self, raw, d):
        """A target for one reflected declaration (from a Source file or a bare name)."""
        kind = d["kind"]
        if kind in ("property", "function"):
            title = "%s (%s of %s)" % (d["name"], kind, d["owner"] or "?")
            t = self.new_target(raw, kind, title)
            t["member_kind"] = kind
            self.add_name(t, d["name"])
            if d.get("owner_kind") == "class" and d["owner"]:
                self.set_class(t, [d["owner_cpp"], d["owner"]], member=d["name"].lower())
        else:
            title = "%s (%s%s)" % (d["name"], kind, (", C++ " + d["cpp"]) if d["cpp"] != d["name"] else "")
            t = self.new_target(raw, kind, title)
            self.add_name(t, d["name"])
            # C++ spellings (AMyCharacter; for an interface also its I-class, which C++ code uses): searched as
            # text, but never a redirect UE reads (redirects name the reflected name)
            cpp = [d["cpp"]] if d["cpp"] != d["name"] else []
            if kind == "interface":
                cpp.append("I" + d["name"])
            for name in cpp:
                if name not in t["text"]:
                    t["text"].append(name)
            t["cpp_terms"] = set(n.lower() for n in cpp)
            if kind == "class":
                self.set_class(t, [d["cpp"], d["name"]])
        t["decls"].append(d)
        t["reflected"] = True
        t["module"] = d["module"]
        return t

    def name_target(self, raw, guess=True):
        low = raw.lower()
        types = self.types.get(low, [])
        members = self.members.get(low, [])
        owners = set(d["owner"].lower() for d in members)
        if types and (not members or any(d["cpp"].lower() == low for d in types)):
            return self.decl_target(raw, types[0])
        if members and len(owners) == 1:
            t = self.decl_target(raw, members[0])
            t["decls"] = list(members)
            if types:
                t["notes"].append("%s is also the reflected name of %s %s: give %s for it" % (
                    raw, types[0]["kind"], types[0]["cpp"], types[0]["cpp"]))
            return t
        t = self.new_target(raw, "name", raw)
        self.add_name(t, raw)
        if guess and not members and len(raw) > 2 and raw[0] in "AUFI" and raw[1].isupper() \
                and re.match(r"^\w+$", raw):
            # maybe an engine type, or one this change renamed. Packages are searched for the name as given (AIMoveTo
            # stays whole); redirect lines and /Script paths use the reflected name raw[1:], so the text search
            # looks for raw[1:] in those shapes only (no 'Actor' hits for AActor elsewhere).
            t["text"].append(raw[1:])
            t.setdefault("script_terms", set()).add(raw[1:].lower())
            if raw[2:3].islower():          # AMyCharacter is only the C++ spelling (AIController may be either)
                t["cpp_terms"] = set([low])
                # if this project renamed it: its data assets, placed instances and DataTables name raw[1:] and a
                # project module. An engine type gives the same hits, so they are only name matches (match() drops
                # the guess when a Blueprint derives from an engine class of that name)
                t["guess_pairs"] = [(raw[1:].lower(), m) for m in sorted(self.project_modules())]
            if raw[0] in "AU":
                self.set_class(t, [raw, raw[1:]])
                parent = raw[1:] if raw[2:3].islower() else "%s or %s" % (raw[1:], raw)   # AIController: either
                t["notes"].append("%s is not declared in this project's Source. If it is an engine class or was "
                                  "renamed: Blueprints whose native parent class is %s are its children, and redirect "
                                  "lines and /Script paths name it %s" % (raw, parent, parent))
            else:
                t["notes"].append("%s is not declared in this project's Source. If it is an engine type or was "
                                  "renamed: redirect lines and /Script paths name it %s" % (raw, raw[1:]))
        if members:
            t["decls"] = list(members)
            t["reflected"] = True
            t["display"] = "%s (declared in %d classes)" % (raw, len(owners))
        for i in self.stems.get(low, []):
            pk = self.packages[i]
            t["terms"].append((pk[2].lower(), "path", "path"))
            t["shown"][pk[2].lower()] = pk[2]
            t["text"].append(pk[2])
            t["self"].add(i)
            t["path"] = t["path"] or pk[2]
            t["notes"].append("%s is also a package: %s (its path and %s_C are searched too)" % (raw, pk[2], raw))
        if t["self"]:
            t["terms"].append((low + "_c", "exact", "name"))
        return t

    def source_targets(self, raw, path):
        rel = os.path.relpath(path, self.p.dir).replace("\\", "/")
        if rel.startswith(".."):
            rel = path.replace("\\", "/")
        decls = [d for d in self.decls if d["file"] == rel]
        if not decls:
            text = self.read_text_file(rel, path) or ""
            decls = impact_declarations(rel, text, self.build_dirs)
        holder = self.new_target(raw, "source", rel)
        if not decls and os.path.splitext(rel)[1].lower() in (".cpp", ".cc", ".inl"):
            stem = os.path.splitext(os.path.basename(rel))[0].lower()
            headers = sorted(set(d["file"] for d in self.decls
                                 if os.path.splitext(os.path.basename(d["file"]))[0].lower() == stem))
            if headers:
                decls = [d for d in self.decls if d["file"] == headers[0]]
                holder["notes"].append("no reflected names in %s; using its header %s" % (rel, headers[0]))
        subs = [self.decl_target(raw, d) for d in decls]
        if not subs:
            stem = os.path.splitext(os.path.basename(rel))[0]
            holder["notes"].append("no UCLASS, USTRUCT, UENUM, UINTERFACE, UFUNCTION or UPROPERTY names in %s; "
                                   "searched its file name %s instead" % (rel, stem))
            subs = [self.name_target(stem)]
        return holder, subs

    def user_file(self, raw):
        """A file argument: as given (relative to the current folder), else relative to the project folder."""
        path = norm_user_path(raw)
        if not os.path.exists(path) and not os.path.isabs(raw):
            alt = os.path.join(self.p.dir, raw)
            if os.path.exists(alt):
                return os.path.abspath(alt)
        return path

    def no_package_note(self, t, path):
        """A path target that matches no package in the walk: say so, unless the walk skipped it."""
        low = path.lower()
        if any(m.lower() == low for m, _ in self.skipped):
            return                                     # cloud-only or busy: the coverage line counts it
        if any(pk[2].lower().startswith(low + "/") for pk in self.packages):
            t["notes"].append("%s is a folder, not a package: give one asset path or Content file" % path)
        else:
            t["notes"].append("no package at %s in this project now (deleted, moved or a typo?): the hits below "
                              "are references to that path" % path)

    def undeclared_member(self, t, cls, member, d):
        """Class::Member where the type (declared in Source) declares no such UPROPERTY or UFUNCTION: the member of
        a parent type declared in Source, else a note (the labels assume the member exists, which may be a typo)."""
        chain, seen = [], set()
        while d and d["base"] and d["base"].lower() not in seen:
            seen.add(d["base"].lower())
            up = [x for x in self.types.get(d["base"].lower(), []) if x["kind"] == d["kind"]]
            d = up[0] if up else None
            if d:
                chain.append(d)
        known = self.members.get(member.lower(), [])
        for parent in chain:
            got = [x for x in known if x["owner"].lower() == parent["name"].lower()]
            if got:
                t["decls"] = got
                t["notes"].append("%s is declared in %s, a parent of %s" % (got[0]["name"], parent["cpp"], cls))
                return
        note = "%s declares no UPROPERTY or UFUNCTION %s in this project's Source (renamed, removed, from an " \
               "engine class, not reflected, or a typo?)" % (cls, member)
        others = sorted(set(x["owner_cpp"] or x["owner"] for x in known if x["owner"]))
        if others:
            note += "; %s declares one: give %s::%s for that one" % (" and ".join(others[:2]), others[0], member)
        else:
            import difflib
            mine = set(x.lower() for x in t.get("owner_names", ())) | set(p["name"].lower() for p in chain)
            names = dict((k, ds[0]["name"]) for k, ds in self.members.items()
                         if any(x["owner"].lower() in mine for x in ds))
            close = difflib.get_close_matches(member.lower(), list(names), 1, 0.75)
            if close:
                note += "; did you mean %s?" % names[close[0]]
        t["notes"].append(note + " The labels below assume %s has it." % cls)

    def numbered_siblings(self, path):
        """Indices of the packages path_N (N without a leading zero): the engine stores their own path as path."""
        if getattr(self, "sibling_index", None) is None:
            index = {}
            for i, pk in enumerate(self.packages):
                base = _impact_numbered_base(pk[2])
                if base:
                    index.setdefault(base.lower(), []).append(i)
            self.sibling_index = index
        return self.sibling_index.get(path.lower(), [])

    def resolve_targets(self):
        self.targets = []
        for raw in self.a.targets:
            raw = raw.strip()
            if not raw:
                raise UakError("empty target", EXIT_USAGE)
            low = raw.lower()
            ext = os.path.splitext(low)[1]
            # the editor's Copy Reference: Class'/Game/A/B.B' (UE4) or /Script/Engine.Class'/Game/A/B.B' (UE5)
            quoted = re.match(r"^[^'\"]*['\"](/[^'\"]+)['\"]?$", raw)
            inner = quoted.group(1) if quoted else raw
            given, member_path = raw, None
            # the UE5 form with its quotes removed by the shell: /Script/Engine.Blueprint/Game/A/B.B
            stripped = None if quoted else re.match(r"^/script/\w+\.\w+(/\w+/.+)$", raw, re.I)
            if stripped:
                quoted, inner = stripped, stripped.group(1)
            else:
                # /Script/Module.Class.Member (a property redirect's OldName): Class::Member
                member_path = re.match(r"^/script/(\w+)\.(\w+)[.:](\w+)$", inner, re.I)
                if member_path:
                    raw = "%s::%s" % (member_path.group(2), member_path.group(3))
                    low, ext, inner, quoted = raw.lower(), "", raw, None
            if ext in IMPACT_PACKAGE_EXTS:
                path = self.user_file(raw)
                mpath = self.mount_path_of(path) or self.mount_path_of(os.path.join(self.p.dir, raw))
                if not mpath:
                    raise UakError("%s is not inside a Content folder of this project" % raw, EXIT_USAGE)
                if not os.path.isfile(path):
                    raise UakError("Content file not found: %s" % raw, EXIT_USAGE,
                                   hint="For an asset that was deleted or moved, give its path (%s): impact then "
                                        "lists what still refers to it." % mpath)
                t = self.new_target(raw, "content", mpath)
                self.add_path(t, mpath)
                t["file"] = path
                self.targets.append(t)
            elif ext in IMPACT_SOURCE_EXTS:
                path = self.user_file(raw)
                if not os.path.isfile(path):
                    raise UakError("source file not found: %s" % raw, EXIT_USAGE)
                holder, subs = self.source_targets(raw, path)
                self.targets.append(holder)
                index = len(self.targets) - 1
                for s in subs:
                    s["parent"] = index
                    holder["subs"].append(len(self.targets))
                    self.targets.append(s)
            elif inner.lower().startswith("/script/") and "." in inner and not re.search(r"['\"]", inner):
                m = re.match(r"^/script/(\w+)\.(\w+)$", inner, re.I)
                if not m:
                    raise UakError("%s: give /Script/Module.Class for a class, Class::Member for a property or "
                                   "function, or the asset path for an asset" % raw, EXIT_USAGE,
                                   hint="Give the editor's Copy Reference text in double quotes, so the shell keeps "
                                        "its quotes.")
                module, cls = m.group(1), m.group(2)
                t = self.name_target(cls, guess=False)         # cls is already the reflected name
                t["script_given"] = module                     # the exact old path: a redirect must name this module
                if not t["decls"]:                             # an engine class: its module confirms uses
                    self.set_class(t, [cls], module=module)
                    t["display"] = "%s (class /Script/%s.%s)" % (cls, module, cls)
                    t["script_module"] = module
                    t["script_name"] = cls
                self.targets.append(t)
            elif quoted or raw.startswith("/") and not raw.startswith("//") or re.match(r"^\w+'/", raw):
                path = _impact_asset_path(inner)
                t = self.new_target(raw, "path", path)
                self.add_path(t, path)
                if not t["self"]:
                    self.no_package_note(t, path)
                self.targets.append(t)
            elif "::" in raw:
                cls, member = raw.split("::", 1)
                cls, member = cls.strip(), member.strip()
                if not cls or not member:
                    raise UakError("give Class::Member, not %s" % raw, EXIT_USAGE)
                t = self.new_target(raw, "member", "%s (member of %s)" % (member, cls))
                if member_path:
                    t["notes"].append("%s read as %s" % (given, raw))
                types = self.types.get(cls.lower(), [])
                owner_kind = t["owner_kind"] = types[0]["kind"] if types else ""
                self.add_name(t, member, numbered=owner_kind != "enum")    # an enum value is stored as Enum::Value
                t["terms"].append((low, "exact", "enum"))
                t["bytes"].append(_impact_bytes(raw)[0])
                base = _impact_numbered_base(raw) if owner_kind in ("", "enum") else None
                if base:
                    t["terms"].append((base.lower(), "exact", "enum-numbered"))
                    t["shown"][base.lower()] = base
                    t["notes"].append("%s is stored as %s + a number, so packages naming %s may use it or a "
                                      "numbered sibling" % (raw, base, base))
                names = [cls]
                # the owner's reflected name: a redirect for this member names it (MyCharacter, never AMyCharacter)
                owners = [cls]
                if types:
                    names = [types[0]["cpp"], types[0]["name"]]
                    owners = [types[0]["name"]]
                    t["module"] = types[0]["module"]
                    t["reflected"] = True
                elif not member_path and len(cls) > 2 and cls[0] in "AUF" and cls[1].isupper():
                    if cls[0] in "AU":
                        names = [cls, cls[1:]]
                    owners = [cls[1:]] if cls[2].islower() else [cls, cls[1:]]     # AIController: either
                    if cls[2].islower():
                        t["cpp_owners"] = set([cls.lower()])
                t["owner_names"] = set(n.lower() for n in owners)
                if not types or types[0]["kind"] == "class":
                    self.set_class(t, names, member=member.lower(),
                                   module=member_path.group(1) if member_path and not types else "")
                t["decls"] = [d for d in self.members.get(member.lower(), [])
                              if d["owner"].lower() in [n.lower() for n in names]]
                if not t["decls"] and types and owner_kind != "enum":
                    self.undeclared_member(t, cls, member, types[0])
                if t["decls"]:
                    t["reflected"] = True
                    t["member_kind"] = t["decls"][0]["kind"]
                self.targets.append(t)
            elif _IMPACT_TAG_RX.match(raw) and ext not in IMPACT_TEXT_EXTS:
                t = self.new_target(raw, "tag", "%s (gameplay tag, and its child tags)" % raw)
                t["terms"].append((low, "tag", "tag"))
                t["text"].append(raw)
                t["bytes"].append(_impact_bytes(raw)[0])
                t["tag_or_row"] = True
                base = _impact_numbered_base(raw)
                if base:
                    t["terms"].append((base.lower(), "exact", "tag-numbered"))
                    t["shown"][base.lower()] = base
                    t["notes"].append("%s is stored as %s + a number, so packages naming %s may use it or a "
                                      "numbered sibling" % (raw, base, base))
                self.targets.append(t)
            elif os.path.isfile(raw) or "/" in raw or "\\" in raw:
                raise UakError("%s: give a name, Class::Member, a gameplay tag, an asset path, a .uasset/.umap file "
                               "or a C++ source file" % raw, EXIT_USAGE)
            else:
                self.targets.append(self.name_target(raw))
        if self.under_empty:
            for t in self.targets:
                if t["parent"] is None:
                    t["notes"].append("no packages under %s: the asset results cover none (code, config, data and "
                                      "notes are searched in full)" % self.under)

    # ----------------------------------------------------------------- code, config, data and notes
    def progress(self, what, done, total=None):
        """A line on stderr at most every IMPACT_PROGRESS_SECONDS, from every phase that can take long."""
        now = time.time()
        if now >= self.next_progress:
            sys.stderr.write("uak impact: %s %d%s (%.0f s)\n" % (what, done, " of %d" % total if total is not None
                                                                 else "", now - self.t0))
            sys.stderr.flush()
            self.next_progress = now + IMPACT_PROGRESS_SECONDS

    @staticmethod
    def count_line(t, rel, n, counted_at, i):
        """Line n of rel names target t (index i) after IMPACT_CODE_KEEP kept lines of that file: count it once."""
        if (t["code"] and t["code"][-1][1:3] == (rel, n)) or counted_at.get(i) == n:
            return
        counted_at[i] = n
        more = t.setdefault("code_more", {})
        more[rel] = more.get(rel, 0) + 1

    def config_rel(self, rel):
        """A text file for the redirect file check: its path, or '' (not checked) in a plugin project, whose Config/
        is the plugin's own."""
        return "" if self.p.kind == "plugin" else rel

    def project_modules(self):
        """This project's C++ modules, {lowered name: name}: the <Module>.Build.cs folders and the modules of the
        declarations."""
        if getattr(self, "modules", None) is None:
            self.modules = {}
            for m in list(self.build_dirs.values()) + [d["module"] for d in self.decls if d["module"]]:
                self.modules.setdefault(m.lower(), m)
        return self.modules

    def search_text(self):
        owners, strict = {}, {}
        for i, t in enumerate(self.targets):
            for term in t["text"]:
                owners.setdefault(term.lower(), set()).add(i)
            for term in t.get("script_terms", ()):      # a reflected name: only as /Script/Module.Name or redirects
                strict.setdefault(term, set()).add(i)
        if not owners:
            return
        rx_cache = {}
        for done, (rel, path, notes) in enumerate(self.texts):
            self.progress("text files", done, len(self.texts))
            if time.time() > self.read_deadline:
                self.n["text_budget"] = len(self.texts) - done
                break
            ext = os.path.splitext(rel)[1].lower()
            config = self.config_rel(rel)
            kinds, cut = None, False
            section, heads, prev_ini = "", None, None   # ini: the [section] a block starts in; its sections
            # lines kept per target in this file: past IMPACT_CODE_KEEP (not in ini files, where redirect lines
            # are) a line is only counted, so a big data file naming the target on every row stays cheap
            kept, counted_at = {}, {}
            cap = None if ext == ".ini" or self.a.all else IMPACT_CODE_KEEP
            for text, first, before in self.text_blocks(rel, path):
                if first > 1 and time.time() > self.read_deadline:
                    cut = True                       # a big file cut short: counted as not searched
                    break
                if prev_ini is not None:             # a big ini file read in blocks: the last section goes on
                    heads = heads if heads is not None else _impact_ini_heads(prev_ini)
                    section = heads[-1][1] if heads else section
                prev_ini, heads = (text if ext == ".ini" else None), None
                low = text.lower()
                if kinds is None:
                    kinds = {"note": notes and ext == ".md",
                             "test": bool(_IMPACT_TEST_FILE_RX.search(rel) or _IMPACT_TEST_TEXT_RX.search(text)),
                             "tag_table": ext in (".csv", ".json") and "tag" in low[:400]}
                # every term on its own, so a term inside a longer one (Ability.Fire in Ability.Fire.Primary)
                # still gets the line, whatever else was asked in the same run
                hits = []
                for term in owners:
                    if term in low:
                        # a term only reflected-name targets take: outside ini files (where redirect lines live)
                        # only its /Script/Module.Name shape can count, so search just that
                        script_only = ext != ".ini" and strict.get(term, set()) >= owners[term]
                        rx = rx_cache.get((term, script_only))
                        if rx is None:
                            rx = rx_cache[(term, script_only)] = re.compile(
                                (r"/script/[A-Za-z0-9_]+\.(%s)(?![A-Za-z0-9_])" if script_only else
                                 r"(?<![A-Za-z0-9_])(%s)(?![A-Za-z0-9_])") % re.escape(term), re.I)
                        hits.extend((m.start(1), term) for m in rx.finditer(text))
                if not hits:
                    continue
                hits.sort()
                seen = set()
                k, counted = 0, 0                    # line k (from 0 in this block) holds position counted
                for at, term in hits:
                    k += text.count("\n", counted, at)
                    counted = at
                    only = strict.get(term)
                    shaped = not only or _IMPACT_SCRIPT_BEFORE_RX.search(text, max(0, at - 80), at) is not None
                    if (k, term, shaped) in seen:    # the same term again on this line: same label, same line
                        continue
                    seen.add((k, term, shaped))
                    start = text.rfind("\n", 0, at) + 1
                    end = text.find("\n", at)
                    line = text[start:end if end != -1 else len(text)].rstrip("\r")
                    if not shaped and only >= owners[term] and not _IMPACT_REDIRECT_RX.search(line):
                        continue                     # cheap skip: no target takes this hit
                    if not only and cap is not None and all(kept.get(i, 0) >= cap for i in owners[term]):
                        for i in owners[term]:       # every target has its fill of lines from this file: count
                            self.count_line(self.targets[i], rel, first + k, counted_at, i)
                            if ext == ".csv" and line.lower().lstrip('"').startswith(term):
                                self.targets[i]["tag_or_row"] = True
                        continue
                    where = None                     # a redirect line's [section]: UE reads each kind in one only
                    if ext == ".ini" and _IMPACT_REDIRECT_RX.search(line):
                        if heads is None:
                            heads = _impact_ini_heads(text)
                        j = bisect.bisect_right(heads, (start,)) - 1
                        where = heads[j][1] if j >= 0 else section
                        self.redirect_at[(rel, first + k)] = (line, where)    # a file over 8 MB is not read again
                    prev = text[text.rfind("\n", 0, start - 1) + 1:start - 1] if k else before
                    label = _impact_code_label(rel, line, prev, term, ext, kinds, where, config)
                    shown = " ".join(line.split())
                    hit = (label, rel, first + k, shown[:157] + "..." if len(shown) > 160 else shown)
                    for i in owners[term]:
                        t = self.targets[i]
                        if not shaped and i in only and label not in ("redirect line", IMPACT_REDIRECT_WRONG_SECTION,
                                                                      IMPACT_REDIRECT_WRONG_FILE):
                            continue                 # a reflected name counts only as /Script/Module.Name
                        h = hit
                        if label == "redirect line" and term in t.get("cpp_terms", ()):
                            h = (IMPACT_REDIRECT_CPP_PREFIX,) + hit[1:]    # OldName=.../AMyCharacter
                        code = t["code"]
                        if code and code[-1][1:3] == h[1:3]:
                            if h[0] == "redirect line" != code[-1][0]:
                                code[-1] = h         # another of its names is the old side of this line
                        elif cap is None or kept.get(i, 0) < cap:
                            code.append(h)
                            kept[i] = kept.get(i, 0) + 1
                        else:
                            self.count_line(t, rel, first + k, counted_at, i)
                        if ext == ".csv" and line.lower().lstrip('"').startswith(term):
                            t["tag_or_row"] = True
            if cut:
                self.n["text_budget"] = len(self.texts) - done
                break
            if kinds is not None:
                self.n["text_read"] += 1

    # ----------------------------------------------------------------- packages
    def load_cache(self, rebuild=False):
        """Take every package whose cached record is current (same size and time) from the cache; the rest are to be
        read (read_packages). rebuild (`--fill --rebuild`): none is taken, and their old records are dropped."""
        self.cache_stat = _impact_stat(self.cache_path)
        old, state = impact_cache_load(self.cache_path)
        self.cache_state = state
        self.records = [None] * len(self.packages)
        new_cache = {}
        live = set(pk[0] for pk in self.packages)
        for rel, entry in old.items():            # outside --under: kept as they are, unchecked
            if rel in live and _impact_cache_ok(entry):
                new_cache[rel] = entry
        changed = state != "loaded" or len(new_cache) != len(old)
        todo = []
        for i in self.scoped:
            pk = self.packages[i]
            entry = new_cache.get(pk[0])
            if entry is not None and entry[0] == pk[3] and entry[1] == pk[4] and not rebuild:
                self.records[i] = entry
                self.n["from_cache"] += 1
                if entry[2] in self.how:
                    self.how[entry[2]] += 1
            else:
                if entry is not None:
                    del new_cache[pk[0]]
                    changed = True
                todo.append((i, pk[1], pk[2]))
        self.new_cache, self.todo, self.cache_changed = new_cache, todo, changed
        self.read_now, self.reached = set(), set()

    def merge_saved(self, new_cache, skip=()):
        """Another run saved the cache since this one loaded it: keep what it read (entries still current for this
        run's walk) unless this run has its own, so the run that saves last does not drop the other's reads. skip:
        files whose entries are not taken (`--fill --rebuild`: the ones it has not read again yet)."""
        other, state = impact_cache_load(self.cache_path)
        if state != "loaded":
            return
        walk = dict((pk[0], (pk[3], pk[4])) for pk in self.packages)
        for rel, entry in other.items():
            now = walk.get(rel)
            if now is None or not _impact_cache_ok(entry) or (entry[0], entry[1]) != now or rel in skip:
                continue
            mine = new_cache.get(rel)
            if mine is None or (mine[0], mine[1]) != now:
                new_cache[rel] = entry

    def read_packages(self, deadline, tick=None):
        """Read the packages the cache did not have current, until the deadline. Called twice: before the text
        search, until IMPACT_READ_BEFORE_TEXT_SHARE of the budget, and after it for the rest, so neither starves the
        other (text is never cached: a huge data file could otherwise take every run's budget). tick(what, done,
        total) is called before each read instead of the progress line (`--fill`: its progress and saves)."""
        new_cache, reached = self.new_cache, self.reached
        todo = [job for job in self.todo if job[0] not in reached]
        needles = []
        for ti, t in enumerate(self.targets):
            for nb in t["bytes"]:
                needles.append((nb, ti))
        for job, result in _impact_read_many(todo, deadline):
            (tick or self.progress)("packages read", len(reached), len(self.todo))
            i = job[0]
            reached.add(i)
            how, names, native, low, span = result
            if how == "busy":
                self.n["busy"] += 1
                continue
            self.how[how] += 1
            self.n["read_now"] += 1
            self.read_now.add(i)
            redirector = 1 if "\nObjectRedirector\n" in "\n" + names + "\n" else 0
            pk = self.packages[i]
            entry = [pk[3], pk[4], how, names.lower(), native, redirector]
            self.records[i] = entry
            new_cache[pk[0]] = entry
            self.cache_changed = True
            for nb, ti in needles:                 # 'in saved values': outside the name table, in bytes read now
                if low.find(nb, 0, span[0]) != -1 or low.find(nb, span[1]) != -1:
                    self.targets[ti]["saved"].add(i)

    def fill_folder_failures(self):
        """Folders --fill could not list that may hold packages in its scope: inside a Content folder (within --under),
        or above a Content folder or under Plugins/ (a plugin's Content may be below). Others (Source, a vendor SDK)
        do not keep the map from being complete."""
        roots = [os.path.normcase(os.path.abspath(d)) for d, _m in self.mounts]
        low = (self.under or "").lower()
        out = []
        for folder, mount, mrel, rel in getattr(self, "walk_failures", []):
            if mount is not None:
                mpath = (mount + "/" + mrel).rstrip("/").lower()
                if low and not (mpath == low or mpath.startswith(low + "/") or low.startswith(mpath + "/")):
                    continue
            elif not (any(r == folder or r.startswith(folder + os.sep) for r in roots)
                      or rel.replace("\\", "/").lower().split("/")[0] == "plugins"):
                continue
            out.append(rel)
        return out

    def write_cache(self, skip=()):
        """Save the cache now, under the lock: two runs at once, one merges, writes and renames (skip: merge_saved)."""
        with _LocalLock(self.cache_path + ".lock", timeout=10.0, best_effort=True, cleanup=True):
            try:
                _impact_drop_stale_temps(self.cache_path)
                if _impact_stat(self.cache_path) != self.cache_stat:
                    self.merge_saved(self.new_cache, skip)
                impact_cache_save(self.cache_path, self.new_cache,
                                  lambda done, total: self.progress("cache MB written", done, total))
                self.cache_stat = _impact_stat(self.cache_path)     # this run's own save: nothing to merge next time
                self.cache_written, self.cache_changed, self.cache_error = True, False, None
            except (OSError, IOError) as e:
                self.cache_error = str(e)

    def save_cache(self, skip=()):
        """Count what was not read, save the cache when it changed, and take the current records outside --under."""
        new_cache = self.new_cache
        self.not_read = [j[0] for j in self.todo if j[0] not in self.reached]
        self.n["budget"] = len(self.not_read)
        # only a class target uses native parents (to find its Blueprint children): other targets miss nothing
        self.n["unparsed_bp"] = 0 if not any(t["family"] for t in self.targets) else sum(
            1 for i in self.scoped if _impact_unparsed_blueprint(self.packages[i], self.records[i]))
        if self.cache_changed and not OUT.dry_run:
            self.write_cache(skip)
        self.cache_size = len(new_cache)
        # outside --under: a package whose cached record is still current (same size and time) helps find Blueprint
        # children, so map instances inside the folder are confirmed; it is not listed
        inside = set(self.scoped)
        self.context = [i for i, pk in enumerate(self.packages) if i not in inside and pk[0] in new_cache
                        and new_cache[pk[0]][0] == pk[3] and new_cache[pk[0]][1] == pk[4]]
        for i in self.context:
            self.records[i] = new_cache[self.packages[i][0]]
        # outside --under, a package with no current record may be a Blueprint child (a map or an external actor
        # cannot be one): instances of it inside the folder are then not confirmed, so the answer says so
        known = inside | set(self.context)
        self.outside_unknown = 0 if not self.under or not any(t["family"] for t in self.targets) else sum(
            1 for i, pk in enumerate(self.packages) if i not in known and not pk[5] and not self.external(pk[2]))

    # ----------------------------------------------------------------- matching and confirmation
    def match(self):
        order = [i for i in self.scoped if self.records[i] is not None]
        self.order = order
        self.index_of = dict((i, k) for k, i in enumerate(order))
        self.chunks = impact_chunks([self.records[i][3] for i in order])
        self.maps = set(self.packages[i][2].lower() for i in order if self.packages[i][5])
        needles = {}
        precedence = {"exact": 0, "name": 1, "tag": 2, "path": 2}

        def want(t, needle, role):
            t["needles"].add(needle)
            if precedence[role] > precedence.get(needles.get(needle), -1):
                needles[needle] = role
        # Blueprints that record a native parent class (with those outside --under the cache holds)
        natives = [(i, self.records[i][4].rsplit(".", 1)[-1].lower()) for i in order + self.context
                   if self.records[i][4]]
        engine = set()                 # classes Blueprints derive from in modules that are not this project's
        if any(t.get("guess_pairs") for t in self.targets):
            for i in order + self.context:
                module, _, cls = (self.records[i][4] or "")[len("/script/"):].partition(".")
                if cls and module.lower() not in self.project_modules():
                    engine.add(cls.lower())
        for t in self.targets:
            t["needles"] = set()
            for needle, role, _ in t["terms"]:
                want(t, needle, role)
            if t["module"] and t["kind"] in ("struct", "enum", "interface"):
                want(t, "/script/" + t["module"].lower(), "exact")
            if t.get("guess_pairs") and t["guess_pairs"][0][0] in engine:
                t["guess_pairs"] = []      # an engine class: its name and a project module say nothing
            for name, module in t.get("guess_pairs", ()):
                want(t, name, "exact")
                want(t, "/script/" + module, "exact")
            if not t["family"]:
                continue
            # Blueprint children at any depth: the native parent each Blueprint header records is in the family
            children = [i for i, cls in natives if cls in t["family"] and i not in t["self"]]
            t["children"] = [i for i in children if i in self.index_of]
            t["children_all"] = children           # with those outside --under the cache holds
            t["instance_terms"] = {}
            for i in children:
                stem = self.packages[i][2].rsplit("/", 1)[-1]
                t["instance_terms"][stem.lower() + "_c"] = stem
                want(t, stem.lower() + "_c", "exact")
            for name, module in t["family_pairs"]:     # a C++ class is confirmed by its name and its module
                want(t, name, "exact")
                want(t, "/script/" + module, "exact")
        # every exact needle in one pass; each target's other needles just before its check
        self.found = impact_scan(self.chunks, dict((n, r) for n, r in needles.items() if r == "exact"),
                                 lambda done, total: self.progress("package chunks matched", done, total))
        self.found_old, self.family_index, self.labels = {}, {}, {}
        todo = [t for t in self.targets if t["kind"] != "source"]
        self.n["checkable"] = len(todo)
        users = {}                                 # other needles' hits are dropped after their last target
        for t in todo:
            for n in t["needles"]:
                users[n] = users.get(n, 0) + 1
        for done, t in enumerate(todo):
            self.progress("targets checked", done, len(todo))
            if done and time.time() > self.deadline:
                t["unchecked"] = True              # the time budget is spent: the answer says so
                t["saved"] = set()
                self.n["unchecked"] += 1
                self.check_redirects(t)            # code only: a redirect for another class must not pass as its own
                continue
            rest = dict((n, needles[n]) for n in t["needles"] if n not in self.found)
            if rest:
                self.found.update(impact_scan(self.chunks, rest))
            # redirectors: ObjectRedirector packages that name the target path; their old paths are searched again
            if t["path"]:
                siblings = set(self.numbered_siblings(t["path"]))
                for k, cls in self.found.get(t["path"].lower(), {}).items():
                    i = order[k]
                    if cls == "exact" and self.records[i][5] and i not in t["self"] and i not in siblings:
                        t["redirectors"].append(i)
                olds = set(self.packages[i][2].lower() for i in t["redirectors"]) - set(self.found_old)
                if olds:
                    self.found_old.update(impact_scan(self.chunks, dict((x, "path") for x in olds)))
            self.confirm(t)
            for n in t["needles"]:
                users[n] -= 1
                if not users[n] and needles[n] != "exact":
                    del self.found[n]              # a common name's hits can be most packages: free them

    def hit(self, needle, k):
        hits = self.found.get(needle)
        return hits.get(k) if hits else None

    def confirm(self, t):
        order = self.order
        linked, name_only, contains = {}, {}, set()
        t["level"] = {}
        t["named"] = set()          # packages that name the target itself (a rename without a redirect hurts them)
        child_tags = set()          # packages that name a child tag: only that tag's own redirect covers them
        for needle, role, kind in t["terms"]:
            shown = t["shown"].get(needle) or (t["path"] if (t["path"] or "").lower() == needle else needle)
            # a path P with numbered siblings P_1, P_2: the engine stores their own paths, and references to them,
            # as P, so a hit on P may mean any of them
            siblings = self.numbered_siblings(needle) if kind in ("path", "path-numbered") else []
            stems = ", ".join(sorted(self.packages[j][2].rsplit("/", 1)[-1] for j in siblings)[:3]) + (
                ", ..." if len(siblings) > 3 else "")
            for k, cls in self.found.get(needle, {}).items():
                i = order[k]
                if i in t["self"]:
                    continue
                if cls == "contains":
                    if kind in ("name", "path", "tag"):
                        contains.add(i)
                    continue
                if kind == "tag":
                    child_tags.add(i)                 # it may name child tags too, beside the tag itself
                if not (kind == "tag" and cls == "child"):
                    t["named"].add(i)
                if kind in ("path", "path-numbered") and i in siblings:
                    name_only.setdefault(i, "numbered sibling (its own path is stored as %s; it may also reference "
                                            "it)%s" % (shown, "; a redirector" if self.records[i][5] else ""))
                elif kind == "path-numbered" and self.packages[i][2].lower() == needle:
                    name_only.setdefault(i, "its own path is %s (it may also reference it)" % shown)
                elif kind == "path" and siblings:          # more exact than a hit on the bare name: replaces it
                    name_only[i] = ("names %s (it or a numbered sibling: %s)" % (shown, stems)) \
                        if t["kind"] == "name" else "references it or a numbered sibling (%s)" % stems
                elif kind == "path":
                    linked.setdefault(i, "names %s" % shown if t["kind"] == "name" else "references it")
                elif kind == "path-numbered":
                    name_only.setdefault(i, "names %s (it or a numbered sibling)" % shown)
                elif kind == "tag":
                    linked.setdefault(i, "names the tag" if cls == "exact" else "names a child tag")
                elif kind == "enum":
                    linked.setdefault(i, "names the enum value %s" % t["input"])
                elif kind == "enum-numbered":
                    name_only.setdefault(i, "names the enum value %s (it or a numbered sibling)" % shown)
                elif kind == "tag-numbered":
                    name_only.setdefault(i, "names the tag %s (it or a numbered sibling)" % shown)
                elif kind == "numbered":
                    name_only.setdefault(i, "names %s (it or a numbered sibling)" % shown)
                else:
                    name_only.setdefault(i, "names %s" % (t["text"][0] if t["text"] else needle))
        # a struct, enum or interface: packages that name it and its module use it
        if t["module"] and t["kind"] in ("struct", "enum", "interface"):
            script = "/script/" + t["module"].lower()
            for i in list(name_only):
                if self.hit(script, self.index_of[i]) == "exact":
                    linked[i] = "uses it (names it and /Script/%s)" % t["module"]
                    del name_only[i]
        # a C++ name Source does not declare: packages that name its reflected name and a project module may use it
        guessed = 0
        for name, module in t.get("guess_pairs", ()):
            script = self.found.get("/script/" + module, {})
            label = "names %s and /Script/%s (uses it, if it was this project's type)" % (
                t["input"][1:], self.project_modules()[module])
            for k, cls in self.found.get(name, {}).items():
                if cls == "exact" and script.get(k) == "exact" and order[k] not in t["self"]:
                    name_only.setdefault(order[k], label)
                    guessed += 1
        if guessed:
            mods = ["/Script/" + self.project_modules()[m] for _, m in t["guess_pairs"]]
            t["notes"].append("if %s was this project's type, its data assets, placed instances and DataTables are "
                              "found only as name matches: packages that name %s and %s" % (
                                  t["input"], t["input"][1:], " or ".join(mods[:3]) + (" or ..." if len(mods) > 3
                                                                                        else "")))
        if t["family"]:
            self.confirm_family(t, linked, name_only)
        # redirectors to the target, and the packages that still name their old path
        for i in t["redirectors"]:
            linked[i] = "redirector to it (old path %s): fix up redirectors first" % self.packages[i][2]
            name_only.pop(i, None)
            for k, cls in self.found_old.get(self.packages[i][2].lower(), {}).items():
                j = order[k]
                if cls == "exact" and j != i and j not in t["self"]:
                    linked[j] = "via redirector at %s: fix up redirectors first" % self.packages[i][2]
                    name_only.pop(j, None)
        for i in t["self"]:
            if self.records[i] is not None and self.records[i][5]:
                t["notes"].append("%s is itself a redirector (left by a move or rename): fix up redirectors first"
                                  % self.packages[i][2])
        for i in linked:
            name_only.pop(i, None)
        contains -= set(linked) | set(name_only)
        # one string per distinct label (most repeat for thousands of packages, and a header has many targets)
        labels = self.labels
        t["linked"] = linked = dict((i, labels.setdefault(x, x)) for i, x in linked.items())
        t["name_only"] = name_only = dict((i, labels.setdefault(x, x)) for i, x in name_only.items())
        t["contains"] = len(contains)
        t["saved"] = set(i for i in t["saved"] if i not in linked and i not in name_only and i not in t["self"])
        # a row name: a name that a DataTable package holds
        if t["kind"] == "name" and not t["tag_or_row"]:
            for i in list(name_only) + list(linked):
                names = "\n" + self.records[i][3] + "\n"
                if "\ndatatable\n" in names or "\ncompositedatatable\n" in names:
                    t["tag_or_row"] = True
                    break
        # a reflected name (or a tag) that packages name, and no redirect line from it: one warning
        self.check_redirects(t)
        if t["named"] and not any(c[0] == "redirect line" for c in t["code"]) \
                and (t["reflected"] or t["kind"] in ("member", "tag")):
            t["warnings"].append("packages name %s and no redirect line has it as the old name: a rename or removal "
                                 "without a %s line drops saved values silently." % (
                                     t["input"] if t["parent"] is None else t["display"].split(" ", 1)[0],
                                     "GameplayTagRedirects" if t["kind"] == "tag" else "[CoreRedirects]"))
        if child_tags:
            self.child_tag_warning(t, child_tags)
        if t["kind"] == "name" and t.get("script_terms") and t["family"] and not t["decls"]:
            self.renamed_class_warning(t)
        module = t.get("script_module")
        if module and t["linked"] and module.lower() in self.project_modules() \
                and not any(c[0] == "redirect line" for c in t["code"]):
            t["warnings"].append("packages use %s (module %s), which this project's Source does not declare, and no "
                                 "redirect line has it as the old name: a rename or removal without a [CoreRedirects] "
                                 "line breaks them." % (t["input"].split(".")[-1], module))
        if t["kind"] == "content" and os.path.isfile(t["file"]):
            _, names, native, _, _ = _impact_read_package(t["file"], t["path"])
            own = t["path"].lower()
            # a numbered package (M_Cube_1) stores its own path as the base (/Game/Meshes/M_Cube)
            base = (_impact_numbered_base(t["path"]) or "").lower()
            base_exists = bool(base) and any(self.packages[i][2].lower() == base
                                             for i in self.stems.get(base.rsplit("/", 1)[-1], []))
            uses = set()
            for name in names.split("\n"):
                head = name.split("/")[1].lower() if name.startswith("/") and name.count("/") >= 2 else ""
                if name.lower() == base:
                    if base_exists:
                        uses.add(name + " (or its own path, stored as this)")
                elif name.lower() != own and (head in ("script", "engine") or head in self.mount_names):
                    uses.add(name)
            t["uses"] = sorted(uses, key=str.lower)
            if native:
                t["notes"].append("native parent class: %s" % native)

    def full_line(self, rel, n):
        """Line n (from 1) of a text file in full: the answer keeps only 160 characters of a line."""
        if (rel, n) in self.redirect_at:
            return self.redirect_at[(rel, n)][0]
        if getattr(self, "full_lines", None) is None:
            self.full_lines, self.text_paths = {}, dict((r, p) for r, p, _ in self.texts)
        lines = self.full_lines.get(rel)
        if lines is None:
            text = self.read_text_file(rel, self.text_paths.get(rel, os.path.join(self.p.dir, rel)))
            lines = self.full_lines[rel] = (text or "").split("\n")
        return lines[n - 1] if 0 < n <= len(lines) else ""

    def section_at(self, rel, n):
        """The ini [section] that line n (from 1) of a file is under, '' before any."""
        if (rel, n) in self.redirect_at:
            return self.redirect_at[(rel, n)][1] or ""
        self.full_line(rel, n)
        for line in reversed(self.full_lines[rel][:n - 1]):
            m = _IMPACT_INI_SECTION_RX.match(line)
            if m:
                return m.group(1).strip()
        return ""

    def check_redirects(self, t):
        """Redirect lines that name the target as their old side but that UE does not apply to it get a label in
        brackets that says why (so they do not count). A member (property, function, enum value): its old value names
        another type ('not from it'), the type's C++ name (C++ prefix), another /Script module than the type's, or
        only a subclass of the type (UE walks a property redirect up the class chain, never down; the type is the
        declaring one or the Class of Class::Member, with its parents declared in Source), or the key is of another
        kind (FunctionRedirects for a property). A type (class, struct, enum, interface; a /Script/Module.Name or
        A/U/F name Source does not declare): its OldName is not the bare reflected name or exactly
        /Script/<module>.<Name>, names another module, or the key is not ClassRedirects/StructRedirects
        (EnumRedirects for an enum). A part whose facts are not known (the type's module, the member's kind) is not
        checked."""
        check = ("redirect line", IMPACT_REDIRECT_WRONG_SECTION, IMPACT_REDIRECT_WRONG_FILE)
        if not any(c[0] in check for c in t["code"]):
            return
        if t["kind"] in ("member", "property", "function") or (t["kind"] == "name" and t["decls"]):
            rule = self.member_redirect_rule(t)
        else:
            rule = self.type_redirect_rule(t)
        if rule is None:
            return
        for k, c in enumerate(t["code"]):
            if c[0] in check:
                label = rule(self.full_line(c[1], c[2]))
                if label:
                    t["code"][k] = (label,) + tuple(c[1:])

    def type_ancestors(self, name):
        """Lowered reflected names of the parents of a class or struct Source declares (name: its lowered reflected
        name), up to and with the first parent Source does not declare (ACharacter: 'character')."""
        out, seen = [], set([name])
        d = ([x for x in self.types.get(name, []) if x["name"].lower() == name and x["kind"] in ("class", "struct")]
             or [None])[0]
        while d and d["base"]:
            up = [x for x in self.types.get(d["base"].lower(), []) if x["kind"] == d["kind"]]
            if not up:
                base, prefixes = d["base"], _IMPACT_TYPE_PREFIXES.get(d["kind"], "")
                out.append((base[1:] if len(base) > 2 and base[0] in prefixes and base[1].isupper() else base).lower())
                break
            d = up[0]
            if d["name"].lower() in seen:
                break
            seen.add(d["name"].lower())
            out.append(d["name"].lower())
        return out

    def type_descendants(self, name):
        """Lowered reflected names of a class and its subclasses Source declares, at any depth (cached)."""
        if getattr(self, "descendants", None) is None:
            self.descendants = {}
        if name not in self.descendants:
            self.descendants[name] = self.family([name])[0]
        return self.descendants[name]

    def type_modules(self, t, name):
        """The lowered /Script modules a type (lowered reflected name) is known to live in: its declarations in
        Source, the module a /Script target gives, the native parent paths of Blueprint children. Empty: unknown."""
        mods = set(d["module"].lower() for d in self.types.get(name, []) if d["name"].lower() == name
                   and d["kind"] in ("class", "struct", "enum", "interface") and d["module"])
        mods.update(m for n, m in t.get("family_pairs", ()) if n == name)
        for i in ([] if mods else t.get("children_all", ())):     # a type Source does not declare (renamed)
            module, _, cls = (self.records[i][4] or "")[len("/script/"):].partition(".")
            if cls.lower() == name and module:
                mods.add(module.lower())
        return mods

    def member_redirect_rule(self, t):
        """check_redirects for a member target: line -> the label in brackets, or None (the label stays)."""
        own = set(t.get("owner_names", ())) | set(d["owner"].lower() for d in t["decls"] if d["owner"])
        if not own:
            return None
        owners, subs = set(own), set()
        for name in own:
            owners.update(self.type_ancestors(name))
        for name in own:
            subs.update(self.type_descendants(name))
        subs -= owners | t.get("cpp_owners", set())
        kinds = set(d["kind"] for d in t["decls"])
        kind = t["member_kind"] or (kinds.pop() if len(kinds) == 1 else "") \
            or ("enum value" if t.get("owner_kind") == "enum" else "")
        terms = [x.lower() for x in t["text"] if not x.startswith("/")]
        paths = [x.lower() for x in t["text"] if x.startswith("/")]
        modules = {}

        def module_ok(module, owner):
            if not module:
                return True
            if owner not in modules:
                modules[owner] = self.type_modules(t, owner)
            return not modules[owner] or module in modules[owner]

        def kind_of(line):
            """The member's kind: known from its declaration, else from the declaration of the line's NewName."""
            if kind:
                return kind
            m = _IMPACT_REDIRECT_NEW_RX.search(line)
            segs = [x for x in re.split(r"[./:]", m.group(1).strip().lower()) if x] if m else []
            if not segs:
                return ""
            found = set(d["kind"] for d in self.members.get(segs[-1], [])
                        if (d["owner"].lower() == segs[-2] if len(segs) > 1 else d["owner"].lower() in owners | subs))
            return found.pop() if len(found) == 1 else ""

        def rule(line):
            if any(_impact_redirect_scopes(line, term) for term in paths):
                return None                          # a redirect from its package path (a name that is also one)
            verdicts = []
            for term in terms:
                for module, owner in _impact_redirect_scopes(line, term):
                    if owner and owner not in owners and owner not in subs:
                        verdicts.append(IMPACT_REDIRECT_CPP_PREFIX if owner[:1] in "aufi"
                                        and (owner[1:] in owners or owner[1:] in subs) else IMPACT_REDIRECT_NOT_FROM)
                    elif owner and not module_ok(module, owner):
                        verdicts.append(IMPACT_REDIRECT_OTHER_MODULE)
                    elif owner in subs:
                        verdicts.append(IMPACT_REDIRECT_SUBCLASS)
                    else:
                        verdicts.append(None)
            if None not in verdicts:
                return _impact_first_reason(verdicts)
            m = _IMPACT_REDIRECT_RX.search(line)
            key = m.group(1).lower() if m else ""
            want = _IMPACT_KIND_KEYS.get(kind_of(line))
            if want and key in _IMPACT_CORE_REDIRECT_KEYS and key != "objectredirects" and key not in want:
                return IMPACT_REDIRECT_WRONG_KIND
            return None
        return rule

    def type_redirect_rule(self, t):
        """check_redirects for a type target: line -> the label in brackets, or None (the label stays)."""
        if t["kind"] in ("class", "struct", "enum", "interface"):
            names = set(d["name"].lower() for d in t["decls"])
            declared = set(d["module"].lower() for d in t["decls"] if d["module"])
            # /Script/<Module>.<Name> given: that exact old path (a type moved to another module keeps its old one);
            # otherwise the declared module, or another one when the line moves the type into it (NewName)
            modules = set([t["script_given"].lower()]) if t.get("script_given") else declared
            want = _IMPACT_KIND_KEYS[t["kind"]]
        elif t["kind"] == "name" and not t["decls"] and t.get("script_module"):
            names = set([t.get("script_name", t["input"].split(".")[-1]).lower()])
            modules = set([t["script_module"].lower()])
            declared = set()
            # a class, struct or enum: not known which, unless Blueprints derive from it (then a class)
            want = _IMPACT_KIND_KEYS["class" if t.get("children_all") else "type"]
        elif t["kind"] == "name" and not t["decls"] and t.get("script_terms"):
            names = set(t["script_terms"]) | (set() if t.get("cpp_terms") else set([t["input"].lower()]))
            modules = set()
            for name in names:
                modules.update(self.type_modules(t, name))
            declared = set()
            want = _IMPACT_KIND_KEYS["class"]        # AName/UName/FName: a class or a struct
        else:
            return None
        cpp = set(t.get("cpp_terms", ()))
        paths = [x.lower() for x in t["text"] if x.startswith("/")]

        def rule(line):
            m = _IMPACT_REDIRECT_RX.search(line)
            key = m.group(1).lower() if m else ""
            if key not in _IMPACT_CORE_REDIRECT_KEYS or any(_impact_redirect_scopes(line, term) for term in paths):
                return None                          # an older key, or a redirect from its package path
            verdicts = []
            for k, v in _impact_redirect_olds(line):
                if k != "oldname":
                    continue
                s = _IMPACT_SCRIPT_NAME_RX.match(v)
                name, module = (s.group(2), s.group(1)) if s else (v, "")
                if name in names:
                    moved_in = False
                    if module and modules and module not in modules and declared and not t.get("script_given"):
                        n = re.search(r'\bNewName\s*=\s*"([^"]*)"', line, re.I)
                        new = n.group(1).lower() if n else ""
                        ns = _IMPACT_SCRIPT_NAME_RX.match(new)
                        moved_in = (ns.group(2) in names and ns.group(1) in declared) if ns else new in names
                    verdicts.append(IMPACT_REDIRECT_OTHER_MODULE if module and modules and module not in modules
                                    and not moved_in else None)
                else:
                    verdicts.append(IMPACT_REDIRECT_CPP_PREFIX if name in cpp else IMPACT_REDIRECT_NOT_FROM)
            if None not in verdicts:
                return _impact_first_reason(verdicts)
            if key != "objectredirects" and key not in want:
                return IMPACT_REDIRECT_WRONG_KIND
            return None
        return rule

    def child_tag_warning(self, t, packages):
        """A tag target whose packages name child tags: a GameplayTagRedirects line maps one exact tag, so each
        child tag needs a redirect line of its own (one under the tag settings section)."""
        prefix = t["input"].lower() + "."
        named = set()
        for i in packages:
            names = self.records[i][3]
            if prefix in names:
                named.update(x for x in names.split("\n") if x.startswith(prefix))
        if not named:
            return
        covered = set()
        for c in t["code"]:
            if c[0].startswith("redirect line"):     # the parent's text search has every child tag's lines
                line, section = self.full_line(c[1], c[2]), self.section_at(c[1], c[2])
                if _impact_redirect_read(line, section) \
                        and _impact_redirect_file_read(line, self.config_rel(c[1]), section):
                    covered.update(v for key, v in _impact_redirect_olds(line) if key == "oldtagname")
        missing = sorted(named - covered)
        if not missing:
            return
        spelled = {}                                 # the spelling used in code and config, when there is one
        for c in t["code"]:
            for m in re.finditer(r"(?<![\w.])%s[\w.]*" % re.escape(prefix), c[3], re.I):
                spelled.setdefault(m.group(0).rstrip(".").lower(), m.group(0).rstrip("."))
        t["warnings"].append("packages name child tags of %s (%s) and no redirect line has them as the old name: a "
                             "GameplayTagRedirects line maps one exact tag, so if they are renamed too, each needs "
                             "its own line, or their saved values are dropped silently." % (
                                 t["input"], ", ".join(spelled.get(x, x) for x in missing[:3])
                                 + (", ..." if len(missing) > 3 else "")))

    def renamed_class_warning(self, t):
        """AOldName that Source no longer declares (renamed or removed), with Blueprint children whose native parent
        is that class in a project module: they break without a redirect line from it."""
        olds = set(t["script_terms"]) | (set() if t.get("cpp_terms") else set([t["input"].lower()]))
        derived = set()
        for i in t.get("children_all", ()):
            module, _, cls = self.records[i][4][len("/script/"):].partition(".")
            if cls.lower() in olds and module.lower() in self.project_modules():
                derived.add("%s (module %s)" % (cls, module))
        if derived and not any(c[0] == "redirect line" for c in t["code"]):
            t["warnings"].append("Blueprints derive from %s, which this project's Source no longer declares, and no "
                                 "redirect line has it as the old name: a class rename or removal without a "
                                 "[CoreRedirects] line breaks them and their placed instances." % (
                                     " and ".join(sorted(derived))))

    def confirm_family(self, t, linked, name_only):
        """Blueprint children of a C++ class at any depth, instances of them (and of the family's C++ classes) in
        maps and external actors, and packages that name the class and its module."""
        member = t["member"]
        shown = [n for n in t["text"] if n.lower() == member] if member else []
        member_name = shown[0] if shown else member
        # Ammo_2 is stored as Ammo + a number: a package naming Ammo may set it (or a numbered sibling)
        mbase = _impact_numbered_base(member_name) if member else None

        def names_member(k):
            if self.hit(member, k) == "exact":
                return "exact"
            if mbase and self.hit(mbase.lower(), k) == "exact":
                return "numbered"
            return None
        family = ", ".join(sorted(t["family_classes"]))
        if len(family) > 80:
            family = family[:77] + "..."
        children = set(t["children"])

        def has_name(i, needle):           # from this run's scan, or for a package outside --under its cached names
            k = self.index_of.get(i)
            if k is not None:
                return self.hit(needle, k) == "exact"
            names = self.records[i][3]
            return names == needle or names.startswith(needle + "\n") or names.endswith("\n" + needle) \
                or ("\n%s\n" % needle) in names
        # family Blueprints that name the member (outside --under too, when the cache holds them): a child derived
        # from one of them, or an instance of one, gets its value, not the C++ one
        setters, bp_of, parents_of = {}, {}, {}
        if member and t["member_kind"] != "function":
            for i in t.get("children_all", t["children"]):
                stem = self.packages[i][2].rsplit("/", 1)[-1]
                bp_of[stem.lower() + "_c"] = i
                if has_name(i, member) or (mbase and has_name(i, mbase.lower())):
                    setters[stem.lower() + "_c"] = stem
        setter_names = sorted(setters)
        setter_at = {}                     # scan index -> the setters that package names, in sorted order
        for n in setter_names:
            for k, cls in self.found.get(n, {}).items():
                if cls == "exact":
                    setter_at.setdefault(k, []).append(n)
        for i in children:
            k = self.index_of[i]
            native = self.records[i][4].rsplit(".", 1)[-1]
            named = names_member(k) if member else None
            if not member:
                linked[i] = "Blueprint child (native parent %s)" % native
            elif named == "exact":
                linked[i] = "names %s (sets or uses it); Blueprint child (native parent %s)" % (member_name, native)
            elif named:
                linked[i] = "names %s (it or a numbered sibling; may set or use it); Blueprint child (native " \
                            "parent %s)" % (mbase, native)
            elif t["member_kind"] == "function":
                linked[i] = "inherits it (does not name it); Blueprint child (native parent %s)" % native
            else:
                own = self.packages[i][2].rsplit("/", 1)[-1].lower() + "_c"
                parents = [setters[n] for n in setter_at.get(k, ()) if n != own]
                if len(parents) == 1:
                    linked[i] = "inherits it (if its parent is %s, which names %s, it gets %s's value, not the C++ " \
                                "default); Blueprint child (native parent %s)" % (parents[0], member_name, parents[0],
                                                                                  native)
                elif parents:
                    linked[i] = "inherits it (if its parent is %s, which name %s, it gets that parent's value, not " \
                                "the C++ default); Blueprint child (native parent %s)" % (
                                    " or ".join(parents[:3]) + (" or ..." if len(parents) > 3 else ""), member_name,
                                    native)
                else:
                    linked[i] = "inherits it (a change to the C++ default reaches it unless a parent class sets " \
                                "it); Blueprint child (native parent %s)" % native
            name_only.pop(i, None)
        inst, uses, candidates = self.family_matches(t)
        for k in candidates:
            i = self.order[k]
            if i in children or i in t["self"]:
                continue
            pk = self.packages[i]
            level = pk[5] or self.external(pk[2])
            via_key = inst.get(k) if level else None
            via = t["instance_terms"][via_key] if via_key else None
            uses_class = k in uses
            if via is None and level and uses_class:
                via = family
            named = names_member(k) if member else None
            if via:
                text = "instance of %s" % via
                if named == "exact":
                    text += "; names %s (sets it)" % member_name
                elif named:
                    text += "; names %s (it or a numbered sibling; may set it)" % mbase
                elif member and via_key in setters:
                    text += " (inherits it; %s names %s, so if %s sets it, the instance gets that value, not the " \
                            "C++ default)" % (via, member_name, via)
                elif member:
                    if via_key in bp_of and via_key not in parents_of:
                        j = bp_of[via_key]         # the placed Blueprint: the setters it names may be its parent
                        if j in self.index_of:
                            parents_of[via_key] = [setters[n] for n in setter_at.get(self.index_of[j], ())
                                                   if n != via_key]
                        else:
                            names = set(self.records[j][3].split("\n"))
                            parents_of[via_key] = [setters[n] for n in setter_names if n != via_key and n in names]
                    parents = parents_of.get(via_key)
                    if parents:
                        text += " (inherits it; if %s's parent is %s, which names %s, the instance gets that value, " \
                                "not the C++ default)" % (via, " or ".join(parents[:3]) + (
                                    " or ..." if len(parents) > 3 else ""), member_name)
                    else:
                        text += " (inherits it)"
                linked[i] = text
                name_only.pop(i, None)
                if self.external(pk[2]):
                    level = self.level_of(pk[2])
                    t["level"][i] = self.labels.setdefault(level, level)
            elif uses_class and (named or not member):
                linked[i] = ("names %s and its class" % member_name if named == "exact" else
                             "names %s (it or a numbered sibling) and its class" % mbase) if member else \
                    "uses the class (names it and its module)"
                name_only.pop(i, None)

    def family_matches(self, t):
        """What the packages of this run name of t's class family, from the scan hits (work in the number of hits,
        once for all targets with the same family: every member of one header): {scan index: the first instance
        term in sorted order it names (a placed Blueprint child)}, {scan indices naming a family class and its
        module}, and the sorted scan indices naming an instance term or a family class."""
        key = (frozenset(t["instance_terms"]), frozenset(t["family_pairs"]))
        got = self.family_index.get(key)
        if got is not None:
            return got
        hits = {}

        def exact(needle):
            if needle not in hits:
                hits[needle] = set(k for k, cls in self.found.get(needle, {}).items() if cls == "exact")
            return hits[needle]
        inst = {}
        for needle in t["instance_terms"]:
            for k in exact(needle):
                if k not in inst or needle < inst[k]:
                    inst[k] = needle
        named, uses = set(), set()
        for name, module in t["family_pairs"]:
            named |= exact(name)
            uses |= exact(name) & exact("/script/" + module)
        got = self.family_index[key] = (inst, uses, sorted(set(inst) | named))
        return got

    def level_of(self, mpath):
        """The map an external actor or object package belongs to."""
        parts = mpath.split("/")
        low = [x.lower() for x in parts]
        for d in IMPACT_EXTERNAL_DIRS:
            if d in low:
                k = low.index(d)
                rest = parts[:k] + parts[k + 1:]
                for cut in range(len(rest) - 1, k, -1):
                    if "/".join(rest[:cut]).lower() in self.maps:
                        return "/".join(rest[:cut])
                return "/".join(rest[:max(k + 1, len(rest) - 3)])
        return mpath

    # ----------------------------------------------------------------- answer
    def not_read_counts(self):
        n = self.n
        return [(n["busy"], "busy"), (n["cloud"], "cloud-only"),
                (self.how["notpkg"], "not a package (LFS pointer or empty)"), (n["budget"], "time budget")]

    def incomplete_text(self):
        """The 'incomplete: ...' sentences, '' when nothing was skipped. The text answer starts with them (a cut
        tail cannot hide them), the coverage line repeats them, and JSON 'incomplete' is true when there are any."""
        n = self.n
        reasons = [(count, label) for count, label in self.not_read_counts() if count]
        out = ""
        if reasons:
            out = "incomplete: %d not read (%s). " % (sum(c for c, _ in reasons),
                                                      ", ".join("%d %s" % r for r in reasons))
        if n["folder_errors"]:
            out += "incomplete: %d folders could not be listed (%s). " % (
                n["folder_errors"], "; ".join(self.folder_error_examples))
        if n["text_budget"]:
            out += "incomplete: %d text files not searched (time budget). " % n["text_budget"]
        if n["unchecked"]:
            out += ("incomplete: %d of %s not checked against the packages (time budget): give them in a separate "
                    "call, or raise --max-seconds. " % (n["unchecked"], _impact_count(n["checkable"], "target")))
        if n.get("unparsed_bp"):
            roots = []
            for t in self.targets:
                if t["family"] and t.get("family_root") not in roots:
                    roots.append(t.get("family_root"))
            out += "incomplete: %s with no native parent found: %s not listed. " % (
                _impact_count(n["unparsed_bp"], "unparsed Blueprint"),
                ("if it derives from %s, it and its placed instances are" if n["unparsed_bp"] == 1 else
                 "those that derive from %s, and their placed instances, are") % " or ".join(roots[:3]))
        if self.outside_unknown:
            out += ("incomplete: %s outside %s %s not in the cache or changed since, so Blueprint children among "
                    "them, and their instances here, may be missing: run once without --under. " % (
                        _impact_count(self.outside_unknown, "package"), self.under,
                        "is" if self.outside_unknown == 1 else "are"))
        return out

    def package_total(self):
        return len(self.scoped) + self.n["cloud"] + self.n["busy_walk"]

    def coverage(self):
        n, how = self.n, self.how
        out = self.incomplete_text()
        read = ", ".join("%d %s" % (how[k], label) for k, label in (
            ("names", "by name table"), ("unparsed", "unparsed (layout not recognised, first 1 MB)"),
            ("suspect", "suspect (failed the self-test, first 1 MB)")) if how[k])
        total = self.package_total()
        out += ("coverage: %s%s (%d from the cache, %d read now)%s; %d not a package; %d busy; %d cloud-only; "
                "%s; %s; %s searched (%s skipped%s); %.1f s. Hits in saved values only cover the %s read now." % (
                    _impact_count(total, "package"), (" under " + self.under) if self.under else "", n["from_cache"],
                    n["read_now"], (": " + read) if read else "", how["notpkg"], n["busy"], n["cloud"],
                    _impact_count(n["folder_errors"], "folder error"), _impact_count(n["plugin_roots"], "plugin root"),
                    _impact_count(n["text_read"], "text file"), _impact_count(n["thirdparty"], "ThirdParty folder"),
                    ", the engine folder" if n["engine_skipped"] else "",
                    time.time() - self.t0, _impact_count(n["read_now"], "package")))
        return out

    def not_reached(self):
        return self.folder_counts(self.not_read)

    def cache_line(self):
        state = {"none": "built now", "loaded": "updated" if self.cache_written else "unchanged",
                 "damaged": "rebuilt: the old cache file was damaged or unreadable",
                 "other reader": "rebuilt: the old cache was made by a different package reader"}[self.cache_state]
        if self.cache_error:
            state = "not saved (%s)" % self.cache_error
        elif OUT.dry_run and self.cache_changed:
            state = "not saved (--dry-run)"
        try:
            cache_disp = os.path.relpath(self.cache_path, self.p.dir).replace("\\", "/")
        except ValueError:
            cache_disp = self.cache_path.replace("\\", "/")
        return "cache: %s, %d packages (%s)" % (cache_disp, self.cache_size, state)

    def folder_counts(self, indices):
        """Packages per top folder (/Game/Characters), most first."""
        groups = {}
        for i in indices:
            parts = self.packages[i][2].split("/")
            folder = "/".join(parts[:3]) if len(parts) > 3 else "/".join(parts[:2])
            groups[folder] = groups.get(folder, 0) + 1
        return sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))

    def linked_lines(self, t):
        """Linked packages, external actors grouped under their map."""
        rows, grouped = [], {}
        for i, label in t["linked"].items():
            if i in t["level"]:
                grouped.setdefault((t["level"][i], label), []).append(i)
            else:
                rows.append((self.packages[i][2], "%s: %s" % (self.packages[i][2], label)))
        for (level, label), items in grouped.items():
            rows.append((level, "%s (%d external actor package%s): %s" % (level, len(items),
                                                                         "" if len(items) == 1 else "s", label)))
        return [text for _, text in sorted(rows, key=lambda r: (r[0].lower(), r[1]))]

    def capped(self, rows, cap, show, what=""):
        """Lines for the first cap rows (every row with --all), then '... N more' for the rest."""
        cap = len(rows) if self.a.all else cap
        out = ["    " + show(r) for r in rows[:cap]]
        if len(rows) > cap:
            out.append("    ... %d more%s (--all shows them)" % (len(rows) - cap, what))
        return out

    def family_text(self, t):
        """A class family for the linked-assets heading: in full when short (or with --all), else the class it was
        given for, the count and the first few others (a project base class can have hundreds)."""
        names = sorted(t["family_classes"])
        text = ", ".join(names)
        root = t["family_root"] if t["family_root"] in names else names[0]
        others = [x for x in names if x != root]
        if self.a.all or len(text) <= 80 or not others:
            return text
        return "%s and %d C++ subclasses (%s, ...; --all lists them)" % (root, len(others), ", ".join(others[:3]))

    def target_lines(self, t):
        out = []
        for d in t["decls"][:5]:
            out.append("  declared: %s:%d (%s%s)" % (d["file"], d["line"], d["kind"],
                                                     (" in module " + d["module"]) if d["module"] else ""))
        for note in t["notes"]:
            out.append("  note: " + note)
        if t["code"]:
            more = t.get("code_more", {})
            out.append("  code, config, data and notes: %s" % _impact_count(len(t["code"]) + sum(more.values()),
                                                                            "line"))
            for label in IMPACT_CODE_LABELS:
                lines = [c for c in t["code"] if c[0] == label]
                out.extend(self.capped(lines, IMPACT_SHOW_CODE, lambda c: "%s: %s:%d: %s" % c, " %s lines" % label))
            for rel in sorted(more):
                out.append("    ... and %d more lines in %s (counted after its first %d; --all keeps them all)"
                           % (more[rel], rel, IMPACT_CODE_KEEP))
        else:
            out.append("  code, config, data and notes: none found by name")
        if t.get("unchecked"):
            out.append("  assets: not checked (time budget)")
        elif t["linked"]:
            rows = self.linked_lines(t)
            out.append("  linked assets (confirmed): %s%s" % (
                _impact_count(len(t["linked"]), "package"), (" (class family: %s)" % self.family_text(t))
                if t["family"] else ""))
            out.extend(self.capped(rows, IMPACT_SHOW_LINKED, str))
        else:
            out.append("  linked assets (confirmed): none found by name")
        if t["name_only"]:
            items = sorted(t["name_only"].items(), key=lambda kv: self.packages[kv[0]][2].lower())
            folders = self.folder_counts(t["name_only"])
            out.append("  name matches, not confirmed: %s (%s%s)" % (
                _impact_count(len(items), "package"), ", ".join("%s: %d" % kv for kv in folders[:8]), ", ..." if len(folders) > 8 else ""))
            out.extend(self.capped(items, IMPACT_SHOW_NAME_ONLY,
                                   lambda kv: "%s: %s" % (self.packages[kv[0]][2], kv[1])))
        if t["contains"]:
            out.append("  inside a longer name: %s (count only)" % _impact_count(t["contains"], "package"))
        if t["saved"]:
            items = sorted(t["saved"], key=lambda i: self.packages[i][2].lower())
            out.append("  in saved values (outside the name table, packages read now): %s"
                       % _impact_count(len(items), "package"))
            out.extend(self.capped(items, IMPACT_SHOW_NAME_ONLY, lambda i: self.packages[i][2]))
        if t["uses"]:
            out.append("  it uses (from its own name table): %d" % len(t["uses"]))
            out.extend(self.capped(t["uses"], 40, str))
        for w in t["warnings"]:
            out.append("  warning: " + w)
        if t["tag_or_row"]:
            out.append("  check: values typed into Blueprint pins are not verified, so confirm with the editor's "
                       "Find in Blueprints.")
        return out

    def summary_line(self, t):
        bits = [_impact_count(len(t["code"]) + sum(t.get("code_more", {}).values()), "code line")]
        if t.get("unchecked"):
            bits.append("assets not checked (time budget)")
        else:
            bits += [_impact_count(len(t["linked"]), "linked asset"),
                     _impact_count(len(t["name_only"]), "name match", "name matches")]
        if t["saved"]:
            bits.append("%s in saved values" % _impact_count(len(t["saved"]), "package"))
        if t["warnings"]:
            bits.append("warning: no redirect line")
        return "  %s: %s" % (t["display"], ", ".join(bits))

    def report_text(self):
        out = []
        head = self.incomplete_text()
        if head:
            out.append(head + "Partial answer: the lines below cover only what was read.")
        for t in self.targets:
            if t["parent"] is not None and not self.a.all:
                continue
            if t["kind"] == "source":
                out.append("Target %s (%d names)" % (t["display"], len(t["subs"])))
                out.extend("  note: " + note for note in t["notes"])
                if not self.a.all:
                    out.extend(self.summary_line(self.targets[si]) for si in t["subs"])
                    out.append("  (one line per name: give one name as the target, or add --all, for full lists)")
                continue
            if t["parent"] is None:
                out.append("Target %s" % t["display"])
            else:
                out.append("Target %s (from %s)" % (t["display"], self.targets[t["parent"]]["display"]))
            out.extend(self.target_lines(t))
        out.append(self.coverage())
        if self.n["budget"]:
            out.append("not reached in %.0f s: %s. Run again (the cache keeps what this run read), narrow with "
                       "--under /Game/Folder, or raise --max-seconds." % (
                           self.max_seconds, ", ".join("%s (%d)" % kv for kv in self.not_reached()[:8])))
        elif self.n["text_budget"] and self.read_first_s >= 0.1 * self.max_seconds:
            # a re-run helps only when the package reads before the text search took a real share of the time
            out.append("not searched in %.0f s: %d text files. Run again (the packages read now are cached, so the text "
                       "search gets more of the time), or raise --max-seconds (--under narrows the packages, not the "
                       "text)." % (self.max_seconds, self.n["text_budget"]))
        elif self.n["text_budget"]:
            out.append("not searched in %.0f s: %d text files. Text files are searched afresh on every run, so only a "
                       "larger --max-seconds helps (--under narrows the packages, not the text)."
                       % (self.max_seconds, self.n["text_budget"]))
        out.append(self.cache_line())
        out.append(IMPACT_CANNOT_SEE)
        return "\n".join(out)

    def report_json(self):
        """The answer as one object: the incomplete flag, coverage and cache first, the targets last, so a host that
        keeps only the head of long output still shows whether the answer is partial. Without --all each list stops
        at IMPACT_JSON_CAP entries (code lines in the text answer's label order, so redirect lines come first); a target
        with a cut list has 'not_listed' (entries left out, per list) and the object has 'truncated': true."""
        cap = None if self.a.all else IMPACT_JSON_CAP
        rank = dict((label, k) for k, label in enumerate(IMPACT_CODE_LABELS))

        def first(rows, key, cut, extra=0):
            if cap is not None and len(rows) > cap:
                extra += len(rows) - cap
                rows = rows[:cap]
            if extra:
                cut[key] = extra
            return rows

        def pkgs(items, key, cut, t=None):
            out = []
            for i, label in first(sorted(items, key=lambda kv: self.packages[kv[0]][2].lower()), key, cut):
                item = {"path": self.packages[i][2], "file": self.packages[i][0]}
                if label:
                    item["label"] = label
                if t is not None and i in t["level"]:
                    item["map"] = t["level"][i]
                out.append(item)
            return out
        targets, truncated = [], False
        for t in self.targets:
            item = {"target": t["input"], "kind": t["kind"], "display": t["display"], "notes": t["notes"]}
            if t["parent"] is not None:
                item["from"] = self.targets[t["parent"]]["display"]
            if t["kind"] == "source":
                item["names"] = [self.targets[si]["display"] for si in t["subs"]]
                targets.append(item)
                continue
            if t.get("unchecked"):
                item["notes"] = t["notes"] + ["assets not checked (time budget)"]
            cut = {}
            item.update({
                "declared": [{"file": d["file"], "line": d["line"], "kind": d["kind"], "module": d["module"]}
                             for d in t["decls"]],
                "code": [{"label": c[0], "file": c[1], "line": c[2], "text": c[3]}
                         for c in first(sorted(t["code"], key=lambda c: rank.get(c[0], len(rank))), "code", cut,
                                        sum(t.get("code_more", {}).values()))],
                "linked": pkgs(t["linked"].items(), "linked", cut, t),
                "name_only": pkgs(t["name_only"].items(), "name_only", cut),
                "contains": t["contains"],
                "saved_values": pkgs(((i, None) for i in t["saved"]), "saved_values", cut),
                "uses": first(t["uses"], "uses", cut), "warnings": t["warnings"], "check_in_editor": t["tag_or_row"],
                "family": sorted(t["family_classes"]) if t["family"] else []})
            if cut:
                item["not_listed"] = cut
                truncated = True
            targets.append(item)
        n, how = self.n, self.how
        out = {"ok": True, "incomplete": bool(self.incomplete_text())}
        if truncated:
            out["truncated"] = True
        out.update({"coverage": {"packages": self.package_total(), "under": self.under,
                                 "from_cache": n["from_cache"], "read_now": n["read_now"], "names": how["names"],
                                 "unparsed": how["unparsed"], "suspect": how["suspect"],
                                 "not_a_package": how["notpkg"], "busy": n["busy"], "cloud_only": n["cloud"],
                                 "time_budget": n["budget"], "folder_errors": n["folder_errors"],
                                 "plugin_roots": n["plugin_roots"], "text_files": n["text_read"],
                                 "text_not_searched": n["text_budget"], "thirdparty_skipped": n["thirdparty"],
                                 "outside_not_cached": self.outside_unknown,
                                 "seconds": round(time.time() - self.t0, 3), "line": self.coverage()},
                    "not_reached": [{"folder": k, "packages": v} for k, v in self.not_reached()],
                    "cache": {"path": os.path.relpath(self.cache_path, self.p.dir).replace("\\", "/"),
                              "state": self.cache_state, "written": self.cache_written, "error": self.cache_error,
                              "packages": self.cache_size, "line": self.cache_line()},
                    "cannot_see": IMPACT_CANNOT_SEE, "targets": targets})
        return out

    def run(self):
        self.roots()
        self.walk()
        self.scope()
        self.declarations()
        self.resolve_targets()
        self.load_cache()
        r0 = time.time()
        self.read_packages(self.t0 + self.max_seconds * IMPACT_READ_BEFORE_TEXT_SHARE)
        self.read_first_s = time.time() - r0
        self.search_text()
        self.read_packages(self.read_deadline)
        self.save_cache()
        self.match()
        if OUT.json_mode:
            OUT.result(self.report_json())
        else:
            OUT.text(self.report_text())
        return EXIT_OK

    # ----------------------------------------------------------------- `uak impact --fill`
    def fill(self):
        """Fill the impact map ahead of time: read every package the cache does not have current (every one with
        --rebuild), saving the cache as it goes. No text search, no targets; it writes only the cache."""
        self.roots()
        self.walk()
        self.scope()
        self.targets = []
        self.load_cache(self.a.rebuild)
        sys.stderr.write("uak impact --fill: %s%s, %d current, %d to read (time budget %.0f s)\n" % (
            _impact_count(self.package_total(), "package"), (" under " + self.under) if self.under else "",
            self.n["from_cache"], len(self.todo), self.max_seconds))
        sys.stderr.flush()
        self.next_save = time.time() + IMPACT_FILL_SAVE_SECONDS
        if not OUT.dry_run:
            self.read_packages(self.deadline, tick=self.fill_tick)
        self.save_cache(self.not_reread())
        head, notes, facts = self.fill_answer()
        if OUT.json_mode:
            OUT.result(facts)
        else:
            OUT.text("\n".join([head] + notes))
        return EXIT_FAIL if self.cache_error else EXIT_OK

    def not_reread(self):
        """--rebuild: the files it has not read again yet; another run's entries for them are not merged back."""
        if not self.a.rebuild:
            return ()
        return set(self.packages[j[0]][0] for j in self.todo if j[0] not in self.read_now)

    def fill_tick(self, what, done, total):
        """Before each read of --fill: a progress line every IMPACT_PROGRESS_SECONDS, and a save of what it read
        every IMPACT_FILL_SAVE_SECONDS (or 10 times as long as the last save took, so saves stay a small share)."""
        now = time.time()
        if now >= self.next_progress:
            sys.stderr.write("uak impact --fill: %d of %d packages read (%.0f s)\n" % (done, total, now - self.t0))
            sys.stderr.flush()
            self.next_progress = now + IMPACT_PROGRESS_SECONDS
        if now >= self.next_save and self.cache_changed:
            self.write_cache(self.not_reread())
            self.next_save = time.time() + max(IMPACT_FILL_SAVE_SECONDS, 10 * (time.time() - now))

    def fill_answer(self):
        """(first line, further lines, the same facts for --json) of a --fill run."""
        n, rebuild = self.n, bool(self.a.rebuild)
        total, left, busy, cloud, notpkg = self.package_total(), n["budget"], n["busy"], n["cloud"], self.how["notpkg"]
        current = n["from_cache"] + n["read_now"]
        where = (" under " + self.under) if self.under else ""
        cache_rel = os.path.relpath(self.cache_path, self.p.dir).replace("\\", "/")
        try:
            size = os.path.getsize(self.cache_path)
        except OSError:
            size = 0
        lost = self.fill_folder_failures()
        complete = not (left or busy or cloud or lost or self.cache_error)
        if self.cache_error:
            head = ("impact map: the cache could not be saved (%s). Check that %s can be written, then run the same "
                    "command again (it keeps what earlier saves hold)." % (self.cache_error, cache_rel))
        elif complete:
            head = "impact map complete: %s%s (%d read now, %d from the cache). Cache: %s, %s." % (
                _impact_count(total, "package"), where, n["read_now"], n["from_cache"], cache_rel,
                "%.1f MB" % (size / 1048576.0) if size >= 104858 else "%d KB" % ((size + 1023) // 1024))
        else:
            head = "impact map: %d of %d packages%s current" % (current, total, where)
            if left and OUT.dry_run:
                head += "; %d to read (--dry-run: nothing read or saved)." % left
            elif left and not self.reached:
                head += ("; %d left: the whole time budget (%.0f s) went to listing the files and loading the map. "
                         "Raise --max-seconds and run it in the background." % (left, self.max_seconds))
            elif left:
                head += "; %d left (time budget). %s" % (left, "Run the same command without --rebuild to continue "
                                                         "(with --rebuild it starts over)." if rebuild else
                                                         "Run the same command again to continue.")
            else:
                head += "; the rest cannot be read now (below)."
        notes = []
        if busy:
            notes.append("%d busy (another program had them locked): a later --fill or lookup tries them again." % busy)
        if cloud:
            notes.append("%d cloud-only (online-only files of a synced folder, not on this disk): not read; make "
                         "them available on this device to include them." % cloud)
        if notpkg:
            notes.append("%d not a package (LFS pointer or empty file): nothing in them to read; if they should be "
                         "assets, get the real files from version control." % notpkg)
        if lost:
            notes.append("%d folders that may hold packages could not be listed (%s): any packages in them are not in "
                         "the map; check that this account can open them." % (
                             len(lost), "; ".join("%s" % (r or ".") for r in lost[:3])))
        facts = {"ok": not self.cache_error, "complete": complete, "rebuild": rebuild, "under": self.under,
                 "packages": total, "current": current, "read_now": n["read_now"], "from_cache": n["from_cache"],
                 "left": left, "busy": busy, "cloud_only": cloud, "not_a_package": notpkg,
                 "folder_errors": len(lost), "folder_error_examples": [r or "." for r in lost[:3]],
                 "seconds": round(time.time() - self.t0, 3),
                 "cache": {"path": cache_rel, "packages": self.cache_size, "bytes": size,
                           "written": self.cache_written, "error": self.cache_error},
                 "line": head, "notes": notes}
        return head, notes, facts


def impact_probe(project, max_seconds=10.0, max_packages=3000):
    """A short timing and format probe for `uak problems`: reads up to max_packages package headers fresh (the cache is
    not used for them, and never written) within max_seconds. Returns counts by how each was read, the rate, an
    estimate for the whole project, up to 3 suspect or unparsed package paths and the impact cache line."""
    a = argparse.Namespace(targets=[], under=None, max_seconds=max_seconds, all=False)
    run = ImpactRun(project, a)
    run.roots()
    run.walk()
    hows, odd = {}, []
    t0 = time.time()
    jobs = [(i, pk[1], pk[2]) for i, pk in enumerate(run.packages[:max_packages])]
    done = 0
    for job, result in _impact_read_many(jobs, t0 + max_seconds):
        done += 1
        hows[result[0]] = hows.get(result[0], 0) + 1
        if result[0] in ("suspect", "unparsed") and len(odd) < 3:
            odd.append(job[1])
    seconds = max(time.time() - t0, 1e-6)
    rate = done / seconds
    total = len(run.packages)
    return {"packages": total, "read": done, "seconds": round(seconds, 2), "per_second": round(rate, 1),
            "estimate_seconds": round(total / rate, 1) if rate else None, "how": hows, "odd_files": odd,
            "cloud_only": sum(1 for _, r in run.skipped if r == "cloud"), "folder_errors": run.n["folder_errors"],
            "cache": impact_cache_status(run)}


def cmd_impact(ctx, a):
    if a.max_seconds is not None and not a.max_seconds > 0:
        raise UakError("--max-seconds must be more than 0", EXIT_USAGE)
    if a.fill and a.targets:
        raise UakError("--fill takes no TARGET: it fills the impact map for every target", EXIT_USAGE,
                       hint="Fill the map with `uak impact --fill`; look targets up in a separate call, "
                            "`uak impact TARGET...`.")
    if a.rebuild and not a.fill:
        raise UakError("--rebuild goes with --fill (`uak impact --fill --rebuild`)", EXIT_USAGE)
    if not a.fill and not a.targets:
        raise UakError("give at least one TARGET (or --fill to fill the impact map)", EXIT_USAGE,
                       hint="uak impact AMyCharacter::Health, uak impact /Game/Blueprints/BP_Hero; see uak impact -h")
    run = ImpactRun(ctx.project(), a)
    return run.fill() if a.fill else run.run()


