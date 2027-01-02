# ---------------------------------------------------------------------------
# hooks: one policy engine, thin per-agent adapters (agent-safety enforcement + the touched-files log)
# ---------------------------------------------------------------------------
# `uak hook <event> --agent <id>` is what an agent's hook configuration runs (AgentKit setup writes it, e.g. into
# .claude/settings.json). It reads the agent's JSON payload on stdin, normalizes it (which tool, which files, which
# shell command), decides allow / ask / deny from the agent-safety rule, writes the touched-files log and answers in
# the agent's own output format. Anything unexpected fails OPEN (exit 0, no decision) and is written to
# AgentKit/.local/hooks.log, so a hook bug can never lock an agent out of its work; it can only stop enforcing.

# ---------------------------------------------------------------------------
# session state (AgentKit/.local/session.json) and the crash watch
# ---------------------------------------------------------------------------
SESSION_FILE_NAME = "session.json"
SESSION_LOCK_FILE = "session.lock"
HANDOFF_LOCK_FILE = "handoff.lock"
PROBLEMS_LOCK_FILE = "problems.lock"
# lines the engine writes when it dies (not ensures, and not a compiler's "fatal error C1083" that Live Coding copies
# into the editor log)
_FATAL_LOG_RX = _rx(r"=== Critical error: ===|\bFatal error: \[File:|Assertion failed: .*\[File:|"
                           r"appError called|Unhandled Exception: |Signal \d+ caught|begin: stack for UAT")
_LOG_PREFIX_RX = _rx(r"^(?:\[[^\]]*\]){1,2}\s*")
_CRASH_LOG_TAIL_BYTES = 256 * 1024
_CRASH_FRESH_SECONDS = 24 * 3600      # before the first crash check on a machine, only crashes this recent count
_CRASH_SEEN_KEEP = 50


def session_path(project):
    return os.path.join(project.local_dir, SESSION_FILE_NAME)


def load_session(project):
    data = load_json_or(session_path(project), {})
    return data if isinstance(data, dict) else {}


def save_session(project, data):
    if OUT.dry_run:
        return
    try:
        ensure_dir(project.local_dir)
        write_json_atomic(session_path(project), data)
    except (OSError, IOError) as exc:
        hooks_log(project, "session.json not writable: %s" % exc)


def _update_session(project, mutator, timeout=10.0, best_effort=False):
    """Atomic locked read-modify-write of AgentKit/.local/session.json (microsecond lock scope only).
    `mutator(session)` mutates session in place and returns truthy to write (or False to skip write).
    Returns the resulting session dict."""
    if OUT.dry_run:
        session = load_session(project)
        mutator(session)
        return session
    lock_path = os.path.join(project.local_dir, SESSION_LOCK_FILE)
    try:
        with _LocalLock(lock_path, timeout=timeout, best_effort=best_effort):
            session = load_session(project)
            changed = mutator(session)
            if changed:
                save_session(project, session)
            return session
    except (OSError, IOError) as exc:
        hooks_log(project, "session.lock not writable: %s" % exc)
        session = load_session(project)
        mutator(session)
        return session


def _parse_iso(text):
    try:
        return time.mktime(time.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, OverflowError, TypeError):
        return None


def format_elapsed(seconds):
    if seconds is None or seconds < 0:
        return "unknown"
    seconds = int(seconds)
    if seconds < 60:
        return "%d s" % seconds
    hours, rest = divmod(seconds, 3600)
    minutes = rest // 60
    if hours:
        return "%d h %02d min" % (hours, minutes)
    return "%d min" % minutes


def crash_dirs(project):
    """Crash report folders, newest first: the project's Saved/Crashes and the isolated headless Saved/Crashes."""
    roots = [os.path.join(project.dir, "Saved", "Crashes"),
             os.path.join(_isolated_userdir(project), "Saved", "Crashes")]
    stamped = []
    for root in roots:
        for d in glob_in(root, "*"):
            try:
                if os.path.isdir(d):
                    stamped.append((os.path.getmtime(d), d))
            except OSError:          # the crash reporter moved or deleted it between the listing and here
                continue
    stamped.sort(reverse=True)
    return [d for _m, d in stamped]


def crash_info(d):
    """(type, first line) of a crash report folder. type is the engine's CrashType (Crash, Assert, Ensure, GPUCrash,
    Hang, AbnormalShutdown), or Ensure / Hang from the older IsEnsure / IsStall tags, else "". The line is the error
    message, else the first fatal line near the end of the folder's log copy (read from its last 256 KB)."""
    kind, line = "", ""
    ctx_file = os.path.join(d, "CrashContext.runtime-xml")
    if os.path.isfile(ctx_file):
        try:
            text = read_text(ctx_file)
        except (OSError, IOError):
            text = ""
        m = re.search(r"<CrashType>(.*?)</CrashType>", text, re.S)
        if m:
            kind = m.group(1).strip()
        elif re.search(r"<IsEnsure>\s*true\s*</IsEnsure>", text, re.I):
            kind = "Ensure"
        elif re.search(r"<IsStall>\s*true\s*</IsStall>", text, re.I):
            kind = "Hang"
        m = re.search(r"<ErrorMessage>(.*?)</ErrorMessage>", text, re.S)
        if m and m.group(1).strip():
            line = " ".join(_html_unescape(m.group(1)).split())[:300]
    if not line:
        for log in glob_in(d, "*.log"):
            try:
                for text_line in _tail_text_lines(log, _CRASH_LOG_TAIL_BYTES):
                    if _FATAL_LOG_RX.search(text_line):
                        line = _LOG_PREFIX_RX.sub("", text_line.strip())[:300]
                        break
            except (OSError, IOError):
                continue
            if line:
                break
    return kind, line


def crash_first_line(d):
    return crash_info(d)[1]


def _tail_text_lines(path, max_bytes):
    """The last lines of a text file, reading at most max_bytes from its end (editor logs grow to hundreds of MB)."""
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - max_bytes))
        data = f.read()
    lines = data.decode("utf-8", "replace").splitlines()
    return lines[1:] if size > max_bytes and lines else lines


def _first_line(path):
    with open(path, "rb") as f:
        return f.readline(400).decode("utf-8", "replace").strip()


def log_fatal_line(project, include_headless=True):
    """(mtime, key, path, line) for the last fatal line in the newest editor log, or None. An editor that died with
    crash reporting off, or was killed while reporting, leaves no crash folder, only this. The key joins the log's
    first line (the engine writes its open time there) with the fatal line, so the same crash is announced once
    and a later crash in a new log with the same message is announced again."""
    try:
        path = _pick_log(project, None, include_headless=include_headless)
        if not path:
            return None
        lines = _tail_text_lines(path, _CRASH_LOG_TAIL_BYTES)
        mtime = os.path.getmtime(path)
        first = _first_line(path)
    except (OSError, IOError):
        return None
    for line in reversed(lines):
        if _FATAL_LOG_RX.search(line):
            line = line.strip()[:300]
            shown = _LOG_PREFIX_RX.sub("", line)       # drop the [time][frame] prefix for the announcement
            return mtime, "%s|%s" % (first[:120], line), path, shown
    return None


def _crash_baseline(session):
    try:
        return float(session["crash_baseline"])
    except (KeyError, TypeError, ValueError):
        return time.time() - _CRASH_FRESH_SECONDS


def ensure_crash_baseline(project, session=None):
    """Store the crash baseline the first time anything checks (a day back), so the window stops sliding on hosts
    without hooks. Returns the session dict."""
    if session is not None and "crash_baseline" in session:
        return session
    if OUT.dry_run:
        return load_session(project) if session is None else session
    def _mut(s):
        if "crash_baseline" in s:
            return False
        s["crash_baseline"] = time.time() - _CRASH_FRESH_SECONDS
        return True
    updated = _update_session(project, _mut)
    if session is not None and "crash_baseline" not in session and "crash_baseline" in updated:
        session["crash_baseline"] = updated["crash_baseline"]
    return updated if session is None else session


def new_crashes(project, session=None):
    """Crash folders and an editor-log fatal line not yet seen, newest first: [{"kind", "path", "key", "time",
    "mtime", "line"}]. A crash folder counts when it is newer than the baseline (the newest crash already seen, or
    a day before the first check on this machine) and not in the short list of folders already announced (the
    crash reporter keeps writing into a folder for a few seconds)."""
    session = load_session(project) if session is None else session
    baseline = _crash_baseline(session)
    seen = set(k for k in (session.get("crashes_seen") or []) if isinstance(k, str))
    out = []
    for d in crash_dirs(project):
        key = os.path.basename(d.rstrip("\\/"))
        try:
            mtime = os.path.getmtime(d)
        except OSError:
            continue
        if mtime <= baseline or key in seen:
            continue
        kind, line = crash_info(d)
        # an ensure report: the editor carried on, so it is remembered with the rest but never announced as a crash
        out.append({"kind": "crash", "path": d, "key": key, "mtime": mtime, "line": line, "type": kind,
                    "duplicate": kind.lower() == "ensure",
                    "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mtime))})
    fatal = log_fatal_line(project)
    if fatal:
        mtime, key, path, line = fatal
        if key != session.get("log_fatal_seen") and mtime > baseline - _CRASH_FRESH_SECONDS:
            # the same crash usually leaves a crash folder too: then the log line is only remembered, not shown
            duplicate = any(abs(c["mtime"] - mtime) < 300 for c in out if not c.get("duplicate"))
            out.append({"kind": "log", "path": path, "key": key, "mtime": mtime, "line": line, "duplicate": duplicate,
                        "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mtime))})
    out.sort(key=lambda c: c["mtime"], reverse=True)
    return out


def shown_crashes(found):
    return [c for c in found or [] if not c.get("duplicate")]


def mark_crashes_seen(project, found, session=None):
    """Remember what was announced: the baseline moves to the newest crash folder seen, the folder names stay in a
    short list, and the log's fatal line is remembered by its key. Each crash is announced once."""
    if OUT.dry_run:
        return
    def _mut(s):
        if "crash_baseline" in s and not found:
            return False
        baseline = _crash_baseline(s)
        seen = [k for k in (s.get("crashes_seen") or []) if isinstance(k, str)]
        for item in found or []:
            if item["kind"] == "crash":
                baseline = max(baseline, float(item.get("mtime") or 0))
                if item["key"] not in seen:
                    seen.append(item["key"])
            else:
                s["log_fatal_seen"] = item["key"]
        s["crash_baseline"] = baseline
        s["crashes_seen"] = seen[-_CRASH_SEEN_KEEP:]
        return True
    updated = _update_session(project, _mut)
    if session is not None:
        for k in ("crash_baseline", "crashes_seen", "log_fatal_seen"):
            if k in updated:
                session[k] = updated[k]


def crash_lines(found):
    """One plain line per new crash (at most three) for `uak info`, `uak doctor` and the session start."""
    found = shown_crashes(found)
    lines = []
    labels = {"hang": "hang report", "abnormalshutdown": "abnormal shutdown report", "gpucrash": "GPU crash report"}
    for item in found[:3]:
        if item["kind"] == "crash":
            what = "%s %s" % (labels.get(str(item.get("type") or "").lower(), "crash report"), item["key"])
        else:
            what = "fatal error in %s (no crash report)" % os.path.basename(item["path"])
        lines.append("%s at %s%s" % (what, item["time"], ": " + item["line"] if item["line"] else ""))
    if len(found) > 3:
        lines.append("and %d more" % (len(found) - 3))
    return lines


def _is_uak_entry(entry):
    """A line uak wrote about its own work (who "uak backup" and the like), not an agent's."""
    who = str(entry.get("who") or "")
    return entry.get("agent") == "uak" or who == "uak" or who.startswith("uak ")


def _pair_cross_host(entries):
    """Drop the second copy of a call that two hosts logged: Copilot and Cursor also run the hooks in Claude's
    .claude/settings.json, so one subagent start (or one blocked call) can arrive once per host, under different
    --agent values, within two seconds, interleaved with other calls. Each entry pairs with at most one earlier
    unpaired entry of another host with the same event, name, kind, paths and command."""
    kept, pending = [], []
    for e in entries:
        if e.get("event") not in ("subagent-start", "subagent-stop", "pre-tool"):
            kept.append(e)
            continue
        key = (e.get("event"), e.get("who") if e.get("event") != "pre-tool" else "", e.get("kind"),
               tuple(e.get("paths") or ()), e.get("command"), e.get("decision"))
        t = _parse_iso(e.get("t"))
        twin = None
        for cand in pending:
            if cand[1] == key and cand[2] != e.get("agent") and t is not None and abs(t - cand[0]) <= 2:
                twin = cand
                break
        if twin is not None:
            pending.remove(twin)
            continue
        pending = [c for c in pending if t is None or abs(t - c[0]) <= 2] + [(t if t is not None else 0, key,
                                                                              e.get("agent"))]
        kept.append(e)
    return kept


def touched_summary(project, entries, session=None, since=None):
    """Time and runs for the touched-files list: elapsed since the task started (`uak touched --new-task` marks
    it), specialist runs from the subagent-start hook events (or the distinct specialists seen editing where the
    host has no such event), files edited, VCS commands and blocked calls."""
    session = load_session(project) if session is None else session
    start = since or session.get("task_started") or (entries[0].get("t") if entries else None)
    now = iso_now()
    t0, t1 = _parse_iso(start), _parse_iso(now)
    elapsed = (t1 - t0) if t0 is not None and t1 is not None else None
    entries = _pair_cross_host(entries)
    runs = {}
    for e in entries:
        if e.get("event") == "subagent-start" and e.get("who"):
            who = str(e.get("who"))
            runs[who] = runs.get(who, 0) + 1
    source = "subagent-start hook events"
    if not runs:
        for e in entries:
            who = str(e.get("who") or "")
            if e.get("event") == "post-tool" and who and who not in ("director", "unknown", "subagent") \
                    and not _is_uak_entry(e):
                runs.setdefault(who, 1)
        source = ("distinct specialists seen editing (this host reports no subagent starts)" if runs
                  else "none recorded")
    files = set()
    for e in entries:
        if e.get("event") == "post-tool" and e.get("kind") == "edit":
            files.update(e.get("paths") or [])
    vcs = sum(1 for e in entries if e.get("kind") == "vcs")
    blocked = sum(1 for e in entries if e.get("event") == "pre-tool" and e.get("decision") in ("deny", "ask"))
    runs_text = ", ".join("%s %d" % (k, v) for k, v in sorted(runs.items())) if runs else "none recorded"
    line = "Time %s · runs: %s · files %d · version-control commands %d · blocked or asked %d" % (
        format_elapsed(elapsed), runs_text, len(files), vcs, blocked)
    return {"task_started": start, "now": now, "elapsed_seconds": elapsed, "elapsed": format_elapsed(elapsed),
            "runs": runs, "runs_source": source, "files": len(files), "vcs_commands": vcs, "blocked": blocked,
            "line": line}


# ---------------------------------------------------------------------------
# hooks
# ---------------------------------------------------------------------------
HOOK_EVENTS = ("pre-tool", "post-tool", "post-tool-failure", "session-start", "stop", "interrupt", "stop-failure",
               "subagent-start", "subagent-stop", "session-end", "pre-compact", "activity", "prompt", "reply")
# 7.7, the overlay in agents other than Claude Code: "prompt" is the human's request (Cursor beforeSubmitPrompt, Copilot
# userPromptSubmitted, Gemini CLI BeforeAgent: each sends it as `prompt`), "reply" the agent's final text of a turn
# (Cursor afterAgentResponse: `text`). Gemini CLI's AfterAgent is a "stop" whose final text is `prompt_response`.
HANDOFF_EVENTS = ("stop", "interrupt", "stop-failure", "session-end", "pre-compact")      # they only (re)write AgentKit/.local/handoff.md
# subagent lifecycle payloads: Claude SubagentStart/Stop {agent_id, agent_type}; Cursor subagentStart/Stop
# {subagent_type, task, ...}; Copilot subagentStart {agentName, agentDisplayName}, subagentStop {agentId, agentType,
# agentName}. Gemini CLI has no subagent hook event.
SUBAGENT_NAME_KEYS = ("agentName", "agent_name", "agent_type", "agentType", "subagent_type", "subagentType", "name")
TOUCHED_LOG_NAME = "touched.jsonl"
TOUCHED_LOG_MAX_LINES = 4000
TOUCHED_TASK_MAX_LINES = 40000      # 7.1: the task of now keeps all of its lines up to this many (about 8 MB)
BINARY_ASSET_EXTS = (".uasset", ".umap", ".ubulk", ".uexp", ".upayload", ".uptnl", ".ushaderbytecode", ".utoc",
                     ".ucas", ".pak")
GENERATED_DIR_NAMES = ("binaries", "intermediate", "deriveddatacache")
PROJECT_DIR_NAMES = ("content", "config", "source", "plugins")
# AgentKit paths setup regenerates (edits there are lost or conflict): changes belong in AgentKit/custom/
KIT_GENERATED_DIRS = ("roles", "rules", "tools", "setup", ".backup", "folders")
KIT_GENERATED_FILES = ("readme.md", "manifest.json", "project.json", "agents.local.md", "agentkit", "agentkit.cmd")
BRIDGE_PLUGIN_NAME = "AgentKitBridge"
KIT_PLUGIN_NAMES = ("agentkitbridge", "agentkitgraph", "agentkitmcp")      # plugins setup generates (lower case)

# Version-control and file-system commands agent-safety says always need the human's yes (ask), with the verb group
# named in the reason. Matched anywhere in a shell command line (chained commands, `bash -c "..."`, a path or .exe
# before the binary, global options with values before the verb such as `p4 -c ws submit` or `git -C dir push`).
# Every pattern here must cost time in step with the length of the line: no part of one may run on to the end of
# the line from every place it starts at (a long line of plain words took minutes that way, and a hook that is not
# done within the agent's time limit checks nothing). So the program name is found by what stands right before it
# (the start, white space, a separator, a quote, or the / or \ that ends its path, which may hold spaces), and
# every "anything up to" has an upper limit. What the limits cut off, vcs_ask_anywhere reads word by word.
_BIN = r"(?:^|(?<=[\s;&|(`\"'/\\]))"
_OPTS = r"[\"']?(?:\s+-\S+(?:\s+[^-\s]\S*)?){0,16}\s+"
_VCS_ASK_RULES = (
    ("Perforce submit/shelve/revert/sync/delete",
     _BIN + r"p4(?:\.exe)?" + _OPTS + r"(?:submit|shelve|unshelve|obliterate|"
     r"(?:revert|sync|delete|move|rename|integrate|merge|resolve|unlock|lock|reconcile)(?!\s+-n\b))\b"),
    ("git push/reset/clean/restore/branch deletion",
     _BIN + r"git(?:\.exe)?" + _OPTS + r"(?:push|reset\s+--hard|clean\b|checkout\s+(?:--\s|\.)|restore\b|"
     r"branch\s+-[dD]\b|rebase|stash\s+(?:drop|clear)|rm\b|filter-branch|filter-repo)"),
    ("Plastic checkin/undo/remove/move",
     _BIN + r"cm(?:\.exe)?" + _OPTS + r"(?:checkin|ci|undo|revert|unco|undocheckout|rm|remove|move|mv|shelve|"
     r"shelveset)\b"),
    # 6.9: more that publishes or throws work away
    ("git checkout or switch that throws away changes",
     _BIN + r"git(?:\.exe)?" + _OPTS + r"(?:checkout\b[^;&|\n]{0,400}?\s(?:-f\b|--force\b|--(?=\s|$))|"
     r"switch\b[^;&|\n]{0,400}?\s(?:--discard-changes|-f|--force)\b)"),
    ("a GitHub pull request, release, issue or repository change (it publishes)",
     _BIN + r"gh(?:\.exe)?\s+(?:pr\s+(?:create|merge|close|reopen|edit|ready|review|comment)|"
     r"release\s+(?:create|delete|edit|upload)|repo\s+(?:create|delete|edit|rename|archive|sync)|"
     r"issue\s+(?:create|close|reopen|delete|edit|comment))\b"),
    ("Perforce clean/undo",
     _BIN + r"p4(?:\.exe)?" + _OPTS + r"(?:clean|undo)\b"),
    ("Plastic partial checkin/undochange/push",
     _BIN + r"cm(?:\.exe)?" + _OPTS + r"(?:partial\s+(?:checkin|ci|undo|undocheckout|unco)|undochange|unc|push)\b"),
    # rm -r / -rf, cmd's rmdir, rd and del /s, and PowerShell's Remove-Item and its aliases (ri, rm, del, erase, rd,
    # rmdir) with -Recurse or any shortening of it (-r, -rec, -Recurse:$true)
    ("recursive delete",
     r"(?:^|(?<=[\s;&|(`\"'{]))(?:rm\s+(?:-\S+\s+){0,16}-\S*[rR]|rmdir\s+/s|rd\s+/s|del\s+/s|"
     r"Remove-Item\b[^\n]{0,400}-Recurse|"
     r"(?:Remove-Item|ri|rm|del|erase|rd|rmdir)\b[^\n;|&]{0,400}?\s-r(?:e(?:c(?:u(?:r(?:s(?:e)?)?)?)?)?)?(?![\w-])|"
     r"(?:rmdir|rd|del|erase)\b[^\n;|&]{0,400}?\s/s\b)"),
)
VCS_ASK_RULES = [(name, _rx(rx, re.I)) for name, rx in _VCS_ASK_RULES]
# Perforce workspaces only: files are read-only until opened, so clearing the bit by hand hides unopened edits
READONLY_BIT_RULE = ("clearing the read-only bit by hand (Perforce workspaces: use p4 edit)", _rx(
    r"(?:^|(?<=[\s;&|(`\"']))(?:attrib\s+-r\b|chmod\s+(?:[ugoa]*\+w|[0-7]*[2367][0-7]{0,2}\b)|"
    r"Set-ItemProperty\b[^\n]{0,400}IsReadOnly)", re.I))
# shell commands worth recording in the touched-files log even when they are allowed
_VCS_LOG_RX = _rx(_BIN + r"(?:p4|git|cm)(?:\.exe)?\s+\S", re.I)
_CLEAR_LOG_RX = _rx(_BIN + r"(?:uak|agentkit)(?:\.cmd|\.py)?[\"']?(?:\s+-\S+){0,16}"
                           r"\s+touched\b[^;&|]{0,1000}?\s--clear\b", re.I)
_CLEAR_HISTORY_RX = _rx(_BIN + r"(?:uak|agentkit)(?:\.cmd|\.py)?[\"']?(?:\s+-\S+){0,16}"
                               r"\s+overlay\b[^;&|]{0,1000}?\s--(?:clear-history|delete-task)\b", re.I)
_RESTORE_TASK_RX = _rx(_BIN + r"(?:uak|agentkit)(?:\.cmd|\.py)?[\"']?(?:\s+-\S+){0,16}\s+backup\b"
                              r"(?=[^;&|]{0,1000}\s--restore\b)(?=[^;&|]{0,1000}\s--task\b)", re.I)
_RESTORE_TASK_DRY_RX = _rx(r"\s--dry-run\b", re.I)
_BACKUP_KEEP_RX = _rx(_BIN + r"(?:uak|agentkit)(?:\.cmd|\.py)?[\"']?(?:\s+-\S+){0,16}\s+backup\b(?=[^;&|]{0,1000}\s[\"']?--keep\b)",
                      re.I)


_RESTORE_RX = _rx(_BIN + r"(?:uak|agentkit)(?:\.cmd|\.py)?[\"']?(?:\s+-\S+){0,16}\s+backup\b(?=[^;&|]{0,1000}\s--restore\b)",
                  re.I)


def restore_targets(command, powershell=False):
    """The files a `uak backup --restore FILE...` in the command line puts back (not --task, --list or --dry-run).
    7.1 / 10.55: uses tokenized shell commands (with variable expansion) so non-executing text mentions (`echo`, `rg`)
    do not trigger while quoted flags (`"--restore"`) and variable args (`F=--restore; uak backup $F FILE`) are caught.
    Windows paths keep their separators, and after a `cd` in the same line each file is given as written and inside
    that folder (the hook judges both)."""
    out, seen = [], set()
    cmd_text = str(command or "")
    for text in [cmd_text] + nested_commands(cmd_text, powershell=powershell):
        folders = []
        assigned = {}
        for _sep, seg in shell_segments(text, powershell):
            words, _targets, _quoted = _shell_words(seg, powershell)
            if not words:
                continue
            plain = words[1:] if words[0].lower() in ("export", "set", "local", "declare", "readonly",
                                                      "typeset", "setx") else words
            for w in plain:
                m = re.match(r"^\$?(?:env:)?([A-Za-z_]\w*)=(.+)$", w, re.I)
                if not m:
                    break
                assigned[m.group(1).lower()] = m.group(2)
            if len(words) >= 3 and words[1] == "=" and re.match(r"^\$(?:env:)?[A-Za-z_]\w*$", words[0], re.I):
                if len(words) == 3:
                    assigned[words[0].lstrip("$").split(":")[-1].lower()] = words[2]
                else:
                    assigned.pop(words[0].lstrip("$").split(":")[-1].lower(), None)
            rest = _command_words(words)
            if rest and rest[0] in (".", "&") and len(rest) > 1:
                rest = rest[1:]
            elif rest and len(rest[0]) > 1 and rest[0][0] == "&":
                rest = [rest[0][1:]] + rest[1:]
            if not rest:
                continue
            verb = _plain_verb(rest[0])
            if verb in ("cd", "chdir", "pushd", "set-location", "sl", "push-location"):
                ops = [t for t in rest[1:] if not t.startswith("-")]
                if ops:
                    folders.append(ops[0].replace("\\", "/"))
                continue
            # Build original and variable-expanded readings of this segment's command
            readings = [rest]
            expanded = []
            for idx, w in enumerate(rest):
                m_ref = _VAR_REF_RX.match(w)
                val = assigned.get((m_ref.group(1) or m_ref.group(2)).lower()) if m_ref else None
                if idx == 0 and val and val[:1] not in "$`":
                    expanded.extend([val] if re.search(r"[/\\]", val) else val.split())
                elif idx > 0 and val is not None:
                    expanded.append(val)
                else:
                    expanded.append(w)
            if expanded != rest:
                readings.append(expanded)
            for cand in readings:
                first = _program_name(cand[0])
                at = 0 if first in _UAK_ALL_PROGRAMS else -1
                if at < 0 and first not in _MENTION_COMMANDS and first not in _TEXT_COMMANDS:
                    at = next((j for j, x in enumerate(cand) if j and not x.startswith("-") and
                               _program_name(x) in _UAK_ALL_PROGRAMS), -1)
                if at < 0:
                    continue
                args = list(cand[at + 1:])
                lead = []
                while args and args[0].startswith("-"):
                    lead.append(args.pop(0).lower())
                if not args or args[0].lower() != "backup":
                    continue
                sub_args = args[1:]
                flags = set(lead) | set(a.lower().split("=", 1)[0] for a in sub_args if a.startswith("-"))
                if "--restore" not in flags or (flags & {"--task", "--list", "--dry-run"}):
                    continue
                skip = False
                for w in sub_args:
                    if skip:
                        skip = False
                    elif w.lower() in ("--stamp", "--keep"):
                        skip = True
                    elif not w.startswith("-"):
                        w_norm = re.sub(r"\\(?![\s\"'\\])", "/", w)
                        cands = [w_norm]
                        if not os.path.isabs(w_norm) and not re.match(r"^[A-Za-z]:", w_norm):
                            cands.extend(f.rstrip("/") + "/" + w_norm for f in folders[-3:])
                        for item in cands:
                            if item not in seen:
                                seen.add(item)
                                out.append(item)
    return out


def _undoes_task(command):
    """True when some segment of the command line (split at ;, &&, ||, |, & and new lines, continued lines joined,
    in every shell's style) runs `uak backup --restore --task` without --dry-run in that same segment."""
    text = re.sub(r"[\\`^][ \t]*\r?\n", " ", command or "")     # bash \, PowerShell `, cmd ^ continuations
    for seg in re.split(r"\|\||&&|[;&|\n]", text):
        if _RESTORE_TASK_RX.search(seg) and not _RESTORE_TASK_DRY_RX.search(seg):
            return True
    return False
_ENV_ASSIGN_RX = _rx(r"^[A-Za-z_][A-Za-z0-9_]*=")
_WRITE_VERBS_LAST = ("cp", "copy", "mv", "move", "install", "xcopy", "robocopy", "ln", "rsync")  # the destination
_WRITE_VERBS_ALL = ("rm", "del", "erase", "rmdir", "rd", "touch", "truncate", "tee", "unlink")
DELETE_VERBS = ("rm", "del", "erase", "rmdir", "rd", "unlink")
SPECIALIST_PREFIX = "uak-"
# null devices: a redirection there writes no file (POSIX, cmd, PowerShell)
_NULL_TARGETS = ("/dev/null", "nul", "NUL", "nul:", "NUL:", "$null", "$Null", "$NULL")
# PowerShell file cmdlets (lower case, with their built-in aliases) -> the POSIX verb shell_write_targets handles
_PS_WRITE_CMDLETS = {"copy-item": "cp", "cpi": "cp", "move-item": "mv", "mi": "mv", "remove-item": "rm", "ri": "rm",
                     "new-item": "touch", "ni": "touch", "rename-item": "ren", "rni": "ren", "ren": "ren",
                     "clear-content": "truncate", "clc": "truncate", "tee-object": "tee"}
# PowerShell cmdlets that write their -Path (-FilePath, -LiteralPath) or first operand: Set-Content (sc is its alias in
# Windows PowerShell 5.1), Add-Content, Out-File, Export-Csv, Export-Clixml
_PS_SET_CMDLETS = ("set-content", "sc", "add-content", "ac", "out-file", "export-csv", "epcsv", "export-clixml")
# their parameters that take a value (all others are switches such as -Recurse or -Force), the common parameters
# included; a value parameter may also be shortened (-Enc utf8), see _ps_args
_PS_VALUE_PARAMS = ("-path", "-literalpath", "-lp", "-pspath", "-destination", "-newname", "-name", "-itemtype",
                    "-type", "-value", "-filepath", "-filter", "-include", "-exclude", "-encoding", "-credential",
                    "-stream", "-variable", "-inputobject", "-width", "-delimiter", "-target", "-outfile",
                    "-destinationpath", "-erroraction", "-ea", "-warningaction", "-wa", "-errorvariable", "-ev",
                    "-outvariable", "-ov", "-outbuffer", "-ob", "-informationaction", "-infa", "-informationvariable",
                    "-iv", "-pipelinevariable", "-pv")
_PS_SWITCHES = ("-force", "-recurse", "-append", "-noclobber", "-nonewline", "-passthru", "-whatif", "-confirm",
                "-verbose", "-debug", "-asbytestream", "-usetransaction", "-container", "-directory", "-file",
                "-hidden", "-readonly", "-system", "-followsymlink", "-notypeinformation")
_PS_PATH_PARAMS = ("-path", "-literalpath", "-lp", "-pspath", "-filepath")
# a word that writes the file named after it, in any command: Invoke-WebRequest/Invoke-RestMethod -OutFile,
# Expand-Archive/Compress-Archive -DestinationPath
_OUT_PARAMS = ("-outfile", "-destinationpath")
# programs that run the command text they are given (bash -c '...', pwsh -Command "...", cmd /c ..., iex "...")
_SHELL_PROGRAMS = ("sh", "bash", "zsh", "dash", "ksh")
_PS_PROGRAMS = ("pwsh", "powershell", "pwsh-preview")
# .NET file calls in PowerShell: [IO.File]::WriteAllText('path', ...), [System.IO.Directory]::Delete('path')
_DOTNET_FILE_RX = _rx(r"\[(?:System\.)?IO\.(File|Directory)\]::(\w+)\s*\(([^)]*)\)", re.I)
_DOTNET_WRITES = {"file": {"writealltext": "w", "writealllines": "w", "writeallbytes": "w", "appendalltext": "w",
                           "appendalllines": "w", "create": "w", "createtext": "w", "appendtext": "w",
                           "openwrite": "w", "delete": "rm", "copy": "cp", "move": "mv", "replace": "cp",
                           "setattributes": "w", "encrypt": "w", "decrypt": "w"},
                  "directory": {"delete": "rm", "move": "mv", "createdirectory": "touch"}}
_HEREDOC_RX = _rx(r"<<(-?)[ \t]*(['\"]?)([A-Za-z_][\w.-]*)\2")
# words a command line starts with that are not the command (shell keywords and prefixes): the command follows them
_LEAD_WORDS = ("sudo", "env", "command", "nice", "time", "nohup", "exec", "builtin", "&", "!", "if", "then", "else",
               "elif", "elseif", "do", "while", "until", "try", "finally")
# programs that run the command that follows them: {name: (their options that take a value, how many plain words
# stand before the command)}. `timeout 60 git push`, `sudo -u build git push`, `nice -n 10 git push`, `env -i -u X
# git push`, `stdbuf -oL git push`: the command is what comes after the wrapper's own options and values. An option
# that is not in the list counts as one word (-n10, -oL, --signal=KILL, --foreground).
_WRAPPERS = {
    "sudo": (("-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-U", "-r", "-t", "--user", "--group", "--host",
              "--prompt", "--close-from", "--chdir", "--chroot", "--command-timeout", "--other-user", "--role",
              "--type"), 0),
    "doas": (("-u", "-C"), 0),
    "env": (("-u", "--unset", "-C", "--chdir"), 0),
    "nice": (("-n", "--adjustment"), 0),
    "ionice": (("-c", "-n", "--class", "--classdata"), 0),
    "timeout": (("-s", "--signal", "-k", "--kill-after"), 1),
    "time": (("-o", "--output", "-f", "--format"), 0),
    "stdbuf": (("-i", "-o", "-e", "--input", "--output", "--error"), 0),
    "chrt": ((), 1), "setsid": ((), 0), "nohup": ((), 0), "command": ((), 0), "builtin": ((), 0),
    "exec": (("-a",), 0), "caffeinate": (("-t", "-w"), 0), "unbuffer": ((), 0),
}


def _join_continued(text):
    """The command text with continued lines joined (bash \\, PowerShell `, cmd ^ at the end of a line)."""
    return re.sub(r"[\\`^][ \t]*\r?\n", " ", text or "")


def _matching_brace(text, i):
    """The index just after the } that closes the { at text[i] (or the end of the text)."""
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return j + 1
    return len(text)


_SHELL_SEG_CACHE = {}
_SHELL_WORDS_CACHE = {}


_ARITH_PAREN_RX = _rx(r"\(\(\s*[A-Za-z0-9_$]+(?:\s*(?:[+\-*/%<>=!&|^~?:,]+)\s*[A-Za-z0-9_$]+)*\s*\)\)")


def shell_segments(command, powershell=False):
    """The commands of a shell command line, as [(separator before it, text)]: split at ;, &&, ||, |, & and new lines,
    and at ( ) { } that group commands (subshells, sub-expressions, PowerShell script blocks), never inside quotes,
    a PowerShell here-string or a bash here-document (whose text is left out). Continued lines are joined first. The
    separator is "" for the first command, "|" after a pipe, "{" inside a block."""
    ps = bool(powershell)
    cache_key = (command, ps)
    cached = _SHELL_SEG_CACHE.get(cache_key)
    if cached is not None:
        return list(cached)
    text = _join_continued(command).replace("\r\n", "\n").replace("\r", "\n")
    out, buf = [], []
    pending = [""]

    def flush(sep):
        seg = "".join(buf).strip()
        del buf[:]
        if seg:
            out.append((pending[0], seg))
            pending[0] = sep
        elif pending[0] != "|":
            pending[0] = sep

    i, n, quote, depth, heredocs = 0, len(text), "", 0, []
    esc_chars = "\\`" if ps else "\\"
    while i < n:
        c = text[i]
        if quote in ("'", '"'):
            buf.append(c)
            if quote == '"' and c in esc_chars and i + 1 < n:
                buf.append(text[i + 1])
                i += 2
                continue
            if c == quote:
                quote = ""
            i += 1
            continue
        if quote:                                   # a PowerShell here-string: it ends with "@ or '@ at a line start
            if c == "\n" and text.startswith(quote, i + 1):
                buf.append(c + quote)
                i += 1 + len(quote)
                quote = ""
                continue
            buf.append(c)
            i += 1
            continue
        if c == "@" and i + 1 < n and text[i + 1] in "'\"":
            m = re.match(r"@(['\"])[ \t]*(?=\n)", text[i:])
            if m:
                quote = m.group(1) + "@"
                buf.append(m.group(0))
                i += m.end()
                continue
        if c in "'\"":
            quote = c
            buf.append(c)
            i += 1
            continue
        if c == "#" and (not buf or buf[-1] in " \t"):         # a comment, to the end of the line
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "\\" and i + 1 < n and text[i + 1] in ";&|(){}":   # bash: an escaped operator is a plain character
            buf.append(text[i:i + 2])
            i += 2
            continue
        if c == "<" and text.startswith("<<", i) and not text.startswith("<<<", i):
            m = _HEREDOC_RX.match(text, i)
            if m:
                heredocs.append((m.group(3), m.group(1) == "-"))
                buf.append(m.group(0))
                i = m.end()
                continue
        if c == "\n":
            flush("\n")
            i += 1
            while heredocs:                         # leave out each here-document's text, up to its end word
                word, tabs = heredocs.pop(0)
                while i < n:
                    j = text.find("\n", i)
                    line = text[i:] if j < 0 else text[i:j]
                    i = n if j < 0 else j + 1
                    if (line.lstrip("\t") if tabs else line) == word:
                        break
            continue
        if text.startswith("&&", i) or text.startswith("||", i):
            flush(text[i:i + 2])
            i += 2
            continue
        if c == "|":
            if buf and buf[-1] == ">":              # bash's >| (write even with noclobber): a redirection
                buf.append(c)
                i += 1
                continue
            flush("|")
            i += 2 if text.startswith("|&", i) else 1
            continue
        if c == "&":
            before = "".join(buf).strip()
            if (buf and buf[-1] == ">") or text.startswith("&>", i) or \
                    (not before and i + 1 < n and text[i + 1] in " \t\"'$({"):
                buf.append(c)                       # a redirection (2>&1, &>), or PowerShell's call operator
                i += 1
                continue
            flush("&")
            i += 1
            continue
        if not ps and c == "(" and text.startswith("((", i) and not "".join(buf).strip():
            am = _ARITH_PAREN_RX.match(text, i)
            if am:
                buf.append(am.group(0))
                i = am.end()
                continue
        if c in ";()":
            flush(c)
            i += 1
            continue
        if c == "{":
            prev = buf[-1] if buf else ""
            if prev in ("$", "@"):                  # ${var}, @{ hashtable }: one word
                j = _matching_brace(text, i)
                buf.append(text[i:j])
                i = j
                continue
            if text.startswith("{}", i):            # find -exec ... {}
                buf.append("{}")
                i += 2
                continue
            if not prev or prev in " \t=":          # a block (a script block, a bash { ...; } group)
                depth += 1
                flush("{")
                i += 1
                continue
        elif c == "}" and depth:
            depth -= 1
            flush("}")
            i += 1
            continue
        buf.append(c)
        i += 1
    flush("")
    if len(_SHELL_SEG_CACHE) >= 64:
        _SHELL_SEG_CACHE.clear()
    _SHELL_SEG_CACHE[cache_key] = tuple(out)
    return out


def _shell_words(segment, powershell=False):
    """(words, redirection targets, [each word was quoted]) of one command: words split at white space outside
    quotes, quotes removed; > and >> (any stream: 2>, &>, PowerShell's *> and 3>, bash's >|) are split off even where
    they touch a word, and their targets returned apart (a duplication such as 2>&1 has none); < input redirections
    and here-document markers are dropped. The quoted flag of a word is False, True (some part of it was in quotes) or
    2 (it began with a quote: in PowerShell that is a text value, not a command name)."""
    ps = bool(powershell)
    cache_key = (segment, ps)
    cached = _SHELL_WORDS_CACHE.get(cache_key)
    if cached is not None:
        return list(cached[0]), list(cached[1]), list(cached[2])
    words, targets, quoted = [], [], []
    cur, state = [], {"active": False, "quoted": False, "next": ""}
    in_cond = False
    in_arith = not ps and bool(_ARITH_PAREN_RX.match((segment or "").lstrip()))

    def push():
        nonlocal in_cond
        if state["active"]:
            word = "".join(cur)
            if state["next"] == "target":
                targets.append(word)
            elif state["next"] != "skip" and word != "":
                if not ps and not words and word == "[[":
                    in_cond = True
                elif in_cond and word == "]]":
                    in_cond = False
                words.append(word)
                quoted.append(state["quoted"])
            state["next"] = ""
        del cur[:]
        state["active"] = state["quoted"] = False

    i, n, quote = 0, len(segment), ""
    while i < n:
        c = segment[i]
        if quote:
            if c == quote:
                quote = ""
            elif quote == '"' and ((c == "\\" and i + 1 < n and segment[i + 1] in '"\\`$') or
                                   (ps and c == "`" and i + 1 < n and segment[i + 1] in '"\\`$')):
                cur.append(segment[i + 1])
                i += 2
                continue
            else:
                cur.append(c)
            i += 1
            continue
        if c in "'\"":
            quote = c
            state["quoted"] = state["quoted"] or (True if state["active"] else 2)
            state["active"] = True
            i += 1
            continue
        if c.isspace():
            push()
            i += 1
            continue
        if c == ">" and not in_cond and not in_arith:
            if state["active"] and not (re.match(r"^(?:\d+|&|\*)$", "".join(cur)) and not state["quoted"]):
                push()                              # word>file: the word ends here
            del cur[:]
            state["active"] = state["quoted"] = False
            m = re.match(r">(?:>|\|)?(&(?:\d+|-))?", segment[i:])
            i += m.end()
            if m.group(1):
                continue                            # 2>&1, >&2, >&-: no file
            if state["next"] == "":
                state["next"] = "target"
            continue
        if c == "<" and not in_cond and not in_arith:
            push()
            m = re.match(r"<+(?:-)?", segment[i:])
            i += m.end()
            state["next"] = "skip"
            continue
        cur.append(c)
        state["active"] = True
        i += 1
    push()
    if len(_SHELL_WORDS_CACHE) >= 64:
        _SHELL_WORDS_CACHE.clear()
    _SHELL_WORDS_CACHE[cache_key] = (tuple(words), tuple(targets), tuple(quoted))
    return words, targets, quoted


def _ps_args(tokens):
    """(named, positional) of a PowerShell cmdlet call (tokens[0] is the cmdlet): named parameters with their values
    (-Path a, -Path:a, a shortened value parameter such as -Enc utf8; comma lists split), and the positional operands.
    Switches (-Force, -Recurse, -r) take no value."""
    named, positional, i = {}, [], 1
    while i < len(tokens):
        t = tokens[i]
        low = t.lower()
        if low.startswith("-") and ":" in low:
            name, value = t.split(":", 1)
            named.setdefault(name.lower(), []).extend(v for v in value.split(",") if v)
        elif low.startswith("-") and len(low) > 1:
            name = low if low in _PS_VALUE_PARAMS else None
            if name is None and len(low) >= 4 and not any(s.startswith(low) for s in _PS_SWITCHES):
                hits = [p for p in _PS_VALUE_PARAMS if p.startswith(low)]
                name = hits[0] if len(hits) == 1 else None
            if name and i + 1 < len(tokens):
                named.setdefault(name, []).extend(v for v in tokens[i + 1].split(",") if v)
                i += 1
        else:
            positional.extend(v for v in t.split(",") if v)
        i += 1
    return named, positional


def _ps_to_posix(verb, tokens):
    """The POSIX form of a PowerShell file cmdlet call (tokens[0] is the cmdlet), for shell_write_targets:
    Copy-Item/Move-Item -> cp/mv SOURCES DEST, Remove-Item -> rm PATHS, New-Item -> touch PATH (with -Name joined),
    Rename-Item -> mv PATH SIBLING, Clear-Content -> truncate PATHS, Tee-Object -> tee FILE. Parameters may be named
    (-Path a -Destination b, -Path:a) or positional."""
    named, positional = _ps_args(tokens)
    paths = named.get("-path", []) + named.get("-literalpath", []) + named.get("-lp", []) + named.get("-pspath", [])
    posix = _PS_WRITE_CMDLETS[verb]
    if posix in ("cp", "mv"):
        dest = (named.get("-destination") or [None])[0]
        sources = paths or positional[:1]
        if dest is None:
            dest = positional[1] if not paths and len(positional) > 1 else (positional[0] if paths and positional
                                                                           else None)
        return [posix] + sources + ([dest] if dest else [])
    if posix == "ren":
        source = (paths or positional[:1] or [None])[0]
        new = (named.get("-newname") or (positional if paths else positional[1:])[:1] or [None])[0]
        if not source or not new:
            return ["mv"] + ([source] if source else [])
        folder = source.replace("\\", "/").rsplit("/", 1)[0] + "/" if "/" in source.replace("\\", "/") else ""
        return ["mv", source, new if ("/" in new or "\\" in new) else folder + new]
    if posix == "tee":
        return ["tee"] + (named.get("-filepath") or named.get("-literalpath") or positional[:1])
    if posix == "touch":
        names = named.get("-name") or []
        base = paths or positional[:1]
        if names:
            folder = (base or ["."])[0].rstrip("/\\")
            return ["touch"] + [folder + "/" + n for n in names]
        return ["touch"] + base
    return [posix] + (paths or positional)


def _first_asset_inside(folder, cap=2000):
    """The relative path of the first binary asset inside `folder` (a bounded walk), or None; None for a file."""
    if not os.path.isdir(folder):
        return None
    seen = 0
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        for name in sorted(files):
            seen += 1
            if os.path.splitext(name)[1].lower() in BINARY_ASSET_EXTS:
                return os.path.relpath(os.path.join(root, name), folder).replace(os.sep, "/")
            if seen >= cap:
                return None
    return None


_CMD_SWITCH_RX = _rx(r"^/(?:[A-Za-z?]{1,3}|[A-Za-z]{2,10}:[^/\\]*|MIR|PURGE|MOVE?|COPY\w*|DCOPY\w*|SEC\w*|NOCOPY|"
                     r"XO|XN|XC|XX|XL|IS|IT|NP|NFL|NDL|NJH|NJS|TEE|ETA|LEV:\d+|MAX\w*|MIN\w*|CREATE|FAT|256)$", re.I)


def _copy_move_parts(tokens):
    """(destination, sources, destination is a folder) of a cp/mv/install/ln-style command (tokens[0] is the verb),
    honouring -t DIR and --target-directory=DIR. A trailing separator, "." or ".." marks a folder."""
    target_dir, operands, i = None, [], 1
    # 7.1: cmd's own copy programs write their switches with a slash, most often last (xcopy A B /Y, robocopy A B /E):
    # a switch is no file, and robocopy's and xcopy's destination is the SECOND name (robocopy SRC DST *.uasset /S)
    windows = _plain_verb(tokens[0]) in ("xcopy", "robocopy", "copy", "move") if tokens else False
    while i < len(tokens):
        t = tokens[i]
        if windows and _CMD_SWITCH_RX.match(t):
            i += 1
            continue
        bundled_t = re.match(r"^-[A-Za-z]*t$", t) is not None          # -t, or bundled like -rt / -avt
        if (bundled_t or t == "--target-directory") and i + 1 < len(tokens):
            target_dir = tokens[i + 1]
            i += 2
            continue
        if t.startswith("--target-directory="):
            target_dir = t.split("=", 1)[1]
        elif not t.startswith("-"):
            operands.append(t)
        i += 1
    if target_dir:
        return target_dir, operands, True
    if not operands:
        return None, [], False
    if windows and _plain_verb(tokens[0]) in ("robocopy", "xcopy") and len(operands) >= 2:
        return operands[1], operands[:1], _plain_verb(tokens[0]) == "robocopy" or \
            operands[1].endswith(("/", "\\")) or operands[1] in (".", "..")
    dest = operands[-1]
    return dest, operands[:-1], dest.endswith(("/", "\\")) or dest in (".", "..")


def _after_wrapper(words):
    """The words behind a wrapper program (words[0], one of _WRAPPERS), its own options and values: the command it
    runs. `env -S TEXT` is returned from -S on (env splits that text into a command itself)."""
    low = os.path.basename(words[0].replace("\\", "/")).lower()
    values, plain = _WRAPPERS[low]
    i = 1
    while i < len(words) and len(words[i]) > 1 and words[i].startswith("-"):
        if words[i] == "--":
            i += 1
            break
        if low == "env" and words[i].startswith(("-S", "--split-string")):
            return words[i:]
        i += 2 if words[i] in values else 1
    for _n in range(plain):
        if i < len(words) and not _ENV_ASSIGN_RX.match(words[i]):
            i += 1
    return words[i:]


def _command_words(words, wrappers=True):
    """The words of one command without what comes before the command itself: VAR=value assignments, a PowerShell
    `$x =` assignment, prefixes such as sudo, env, nohup or PowerShell's & call operator, shell keywords (if, then, do,
    while, ...) and xargs with its options (the command xargs runs). wrappers: a wrapper program goes together with
    its own options and values (_WRAPPERS: `timeout 60`, `sudo -u build`, `nice -n 10`), so the command it runs is
    what is left. The read-only check passes False: there a wrapper with options stays a command that is not on the
    read-only list, so no reading of a wrapper's options can ever make a line pass. `env -S TEXT` hands env a command
    text of its own: it is never skipped."""
    while words:
        first = words[0]
        low = os.path.basename(first.replace("\\", "/")).lower()
        if wrappers and low in _WRAPPERS:
            rest = _after_wrapper(words)
            if rest[:1] and rest[0].startswith(("-S", "--split-string")):
                return rest
            words = rest
        elif _ENV_ASSIGN_RX.match(first) or low in _LEAD_WORDS:
            words = words[1:]
        elif first.startswith("$") and len(words) > 1 and words[1] in ("=", "+=", "-=", "*=", "/=", ".=", "??="):
            words = words[2:]
        elif re.match(r"^\$[\w:]+=", first):
            words = ([first.split("=", 1)[1]] if first.split("=", 1)[1] else []) + words[1:]
        elif low in ("xargs", "xargs.exe"):
            i = 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in ("-I", "-i", "-n", "-P", "-L", "-l", "-d", "-s", "-E", "-e", "-a") else 1
            words = words[i:]
        else:
            break
    return words


def _plain_verb(token):
    """A command word as the read-only check compares it: its file name, lower case, without .exe."""
    verb = os.path.basename(token.replace("\\", "/")).lower()
    return verb[:-4] if verb.endswith(".exe") else verb


# Start-Process: its parameters that take a value and its switches. PowerShell takes any shortening that fits one
# parameter (-File, -Arg, -Wait); a word that fits none is an argument of the program (-C, /c, "-C x push").
_SAPS_VALUE_PARAMS = ("-filepath", "-argumentlist", "-args", "-workingdirectory", "-verb", "-windowstyle",
                      "-redirectstandardoutput", "-rso", "-redirectstandarderror", "-rse", "-redirectstandardinput",
                      "-rsi", "-credential", "-environment")
_SAPS_SWITCHES = ("-wait", "-nonewwindow", "-nnw", "-passthru", "-usenewenvironment", "-loaduserprofile", "-lup",
                  "-whatif", "-confirm", "-verbose", "-debug")


def _start_process_command(words):
    """The command line Start-Process starts (words[0] is Start-Process, saps or start): the program (-FilePath or
    the first plain word) and its arguments (-ArgumentList / -Args, and every other plain word), or None."""
    named, plain, i = {}, [], 1
    while i < len(words):
        t = words[i]
        name, colon, value = t.partition(":")
        low = name.lower()
        param = ""
        if len(low) > 1 and low.startswith("-") and not re.search(r"\s", t):
            if any(sw.startswith(low) for sw in _SAPS_SWITCHES) and low not in _SAPS_VALUE_PARAMS:
                i += 1
                continue                            # a switch (an unclear shortening such as -w counts as one)
            hits = [p for p in _SAPS_VALUE_PARAMS if p.startswith(low)]
            param = "-filepath" if hits and hits[0] == "-filepath" else \
                "-argumentlist" if hits and hits[0] in ("-argumentlist", "-args") else (hits[0] if hits else "")
        if param:
            if colon and value:
                named.setdefault(param, []).append(value)
            elif i + 1 < len(words):
                named.setdefault(param, []).append(words[i + 1])
                i += 1
        else:
            plain.append(t)
        i += 1
    program = (named.get("-filepath") or plain[:1] or [None])[0]
    if not program:
        return None
    rest = [v for x in named.get("-argumentlist", []) + (plain if named.get("-filepath") else plain[1:])
            for v in x.split(",") if v]
    return _joined_readings([program] + rest)


def _joined_readings(words):
    """The command text a program makes of several words it was handed (cmd /c WORDS, Start-Process FILE -ArgumentList
    A, B, C): the words joined with spaces. When a word holds white space ("my repo") there are two readings, and
    which one the program takes depends on the program: the bare join (git -C my repo push) and the join with that
    word kept as one word (git -C 'my repo' push). Both are given, as two lines, and each check judges both: joining
    alone lost the word, and with it the question before `git -C "my repo" push`."""
    plain = " ".join(words)
    if len(words) < 2 or not any(re.search(r"\s", w) and not re.search(r"[\"']", w) for w in words):
        return plain
    return plain + "\n" + " ".join("'%s'" % w if re.search(r"\s", w) and not re.search(r"[\"']", w) else w
                                   for w in words)


def _inner_command(words):
    """The command text a program runs from its arguments (bash -c '...', pwsh -Command ..., cmd /c ...,
    Invoke-Expression "...", Start-Process FILE -ArgumentList ..., eval "...", su -c "..."), or None."""
    if not words:
        return None
    verb = _plain_verb(words[0])
    args = words[1:]
    if verb == "eval":
        return " ".join(args[1:] if args[:1] == ["--"] else args) or None
    if verb == "su":
        for j, a in enumerate(args):
            if a in ("-c", "--command") and j + 1 < len(args):
                return args[j + 1]
            if a.startswith("--command="):
                return a.split("=", 1)[1] or None
        return None
    if verb in _SHELL_PROGRAMS:
        j = 0
        while j < len(args):                        # bash -o pipefail -c TEXT, sh -c -- TEXT, bash --rcfile F -c TEXT
            a = args[j]
            if re.match(r"^-[A-Za-z]*c[A-Za-z]*$", a):
                text = [x for x in args[j + 1:] if x != "--" and not re.match(r"^[-+][A-Za-z]+$", x)]
                return text[0] if text else None
            if not a.startswith(("-", "+")):
                return None
            j += 2 if a in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file") else 1
        return None
    if verb in _PS_PROGRAMS:
        for j, a in enumerate(args):
            low = a.lower()
            if low in ("-c", "-cwa", "-commandwithargs") or (len(low) >= 4 and "-command".startswith(low)):
                return " ".join(args[j + 1:]) or None
        return None
    if verb == "cmd":
        for j, a in enumerate(args):
            if a.lower() in ("/c", "/k", "/r"):
                return _joined_readings(args[j + 1:]) or None
        return None
    if verb in ("invoke-expression", "iex"):
        named, positional = _ps_args(words)
        return " ".join(named.get("-command", []) + positional) or None
    if verb in ("start-process", "saps", "start"):
        return _start_process_command(words)
    return None


_VAR_REF_RX = _rx(r"^(?:\$\{?(?:env:)?([A-Za-z_]\w*)\}?|%([A-Za-z_]\w*)%)$")


def _escaped_space_words(words, quoted):
    """The words of a bash command with `\\ ` read as a space inside a word (git -C my\\ repo push: the folder is
    `my repo`), or None when no word ends that way. Only a word that was not in quotes counts."""
    out, glued, i = [], False, 0
    while i < len(words):
        word, j = words[i], i
        while not quoted[j] and j + 1 < len(words) and re.search(r"(?<!\\)(?:\\\\)*\\$", word):
            word = word[:-1] + " " + words[j + 1]
            glued = True
            j += 1
        out.append(word)
        i = j + 1
    return out if glued else None


def line_commands(command, powershell=False):
    """The commands of a shell line as word lists (quotes removed; what stands before the command itself left out,
    see _command_words): every command of the line, in order. A program that is named through a variable the same
    line sets (G=git; $G push, $p = "C:\\tools\\x.exe"; & $p install, set T=p4 & %T% submit) is put in by its value,
    so the checks see the program; a command with a later word that is such a variable (CODE="..."; uak py -c
    "$CODE") is given a second time with the value put in. A variable set from a command (C=$(which claude)) stays a
    variable: a program the hook cannot name. Text
    run by backquotes is a command too (bash; in PowerShell a backquote only escapes). A bash command with an
    escaped space (git -C my\\ repo push) is given a second time with the space inside the word: the shell is not
    always known (a backslash ends a Windows path), and the checks ask when either reading fits."""
    out, assigned = [], {}
    for _sep, seg in shell_segments(command, powershell):
        if not powershell:
            for inner in _backquoted(seg):
                out.extend(line_commands(inner, powershell))
        words, _targets, quoted = _shell_words(seg, powershell)
        # what the line assigns: NAME=value (also after export, set, local, declare), $name = value, $name=value
        plain = words[1:] if words and words[0].lower() in ("export", "set", "local", "declare", "readonly",
                                                            "typeset", "setx") else words
        for w in plain:
            m = re.match(r"^\$?(?:env:)?([A-Za-z_]\w*)=(.+)$", w, re.I)
            if not m:
                break
            assigned[m.group(1).lower()] = m.group(2)
        if len(words) >= 3 and words[1] == "=" and re.match(r"^\$(?:env:)?[A-Za-z_]\w*$", words[0], re.I):
            if len(words) == 3:
                assigned[words[0].lstrip("$").split(":")[-1].lower()] = words[2]
            else:
                assigned.pop(words[0].lstrip("$").split(":")[-1].lower(), None)
        variants = [words]
        if not powershell:
            glued = _escaped_space_words(words, quoted)
            if glued:
                variants.append(glued)
        for variant in variants:
            rest = _command_words(variant)
            if rest and rest[0] in (".", "&") and len(rest) > 1:
                rest = rest[1:]
            elif rest and len(rest[0]) > 1 and rest[0][0] == "&":
                rest = [rest[0][1:]] + rest[1:]
            if rest:
                m = _VAR_REF_RX.match(rest[0])
                value = assigned.get((m.group(1) or m.group(2)).lower()) if m else None
                if value and value[:1] in "$`":
                    value = None    # set from a command ($(which claude), `which claude`): the name stays unknown
                head = [rest[0]]
                if value:       # a path may hold spaces; a value without a path may be a program with options
                    head = [value] if re.search(r"[/\\\\]", value) else value.split()
                tail = []
                for word in rest[1:]:
                    m = _VAR_REF_RX.match(word)
                    tail.append(assigned.get((m.group(1) or m.group(2)).lower(), word) if m else word)
                out.append(head + rest[1:])
                if tail != rest[1:]:
                    # a second reading with the variables put in: the checks ask when either one fits, so a value
                    # can add a question (X=push; git $X) and never take one away (N=-n; N=; p4 reconcile $N)
                    out.append(head + tail)
    return out


_TARGET_VAR_RX = _rx(r"\$\{(?:env:)?([A-Za-z_]\w*)(?:\[[^\]]*\])?\}|\$(?:env:)?([A-Za-z_]\w*)|"
                            r"%([A-Za-z_]\w*)%", re.I)
_TARGET_UNSEEN_RX = _rx(r"\$\([^)]*\)?|\$\{[^}]*\}?|\$(?:env:)?\w*|`[^`]*`?|%[A-Za-z_]\w*%", re.I)


# options whose value is a pattern that filters what a command finds, not a place its files come from
_PATTERN_OPTIONS = frozenset((
    "--exclude", "--exclude-dir", "--exclude-from", "--include", "-g", "--glob", "--iglob", "-e", "--regexp", "-f",
    "--file", "-t", "-T", "--type", "--type-not", "--ignore", "--ignore-file", "-E", "-x", "-filter", "-include",
    "-exclude", "-name", "-iname", "-path", "-ipath", "-regex", "-newer", "-pattern", "-context", "-A", "-B", "-C",
    "-m", "--max-count", "-d", "--max-depth"))


def _named_paths(words):
    """The words of one command that name where the files it lists or finds come from, for a value the hook cannot
    know (F=$(ls DIR/*.md), for f in $(find DIR ...), ... | while read f): not the program, not an option, not a
    variable, and not a pattern that only filters what was found (the value of --exclude, --include, -g, -path,
    -Filter; a word that starts with !). `find . -not -path './AgentKit/*'` names `.`, not the AgentKit folder.
    For find these are its start folders; when find has a -name or -iname that is not negated, each start folder is
    given as START/**/NAME: the files of that name anywhere below it."""
    rest = _command_words(words)
    if not rest:
        return []
    args = rest[1:]
    if _plain_verb(rest[0]) == "find":
        starts, names, j, negated = [], [], 0, False
        while j < len(args) and args[j][:1] not in ("-", "!", "(", ")", "\\"):
            if args[j][:1] not in ("$", "`"):
                starts.append(args[j])
            j += 1
        while j < len(args):
            if args[j] in ("!", "-not"):
                negated = True
            else:
                if args[j] in ("-name", "-iname") and j + 1 < len(args):
                    if not negated:
                        names.append(args[j + 1])
                    j += 1
                negated = False
            j += 1
        starts = starts or ["."]
        return [s.rstrip("/\\") + "/**/" + n for s in starts for n in names][:32] if names else starts
    out, skip = [], False
    for w in args:
        if skip:
            skip = False
        elif w[:1] == "-":
            skip = "=" not in w and (w in _PATTERN_OPTIONS or w.lower() in _PATTERN_OPTIONS)
        elif w[:1] not in ("$", "`", "!") and re.search(r"[/\\\\.*]", w):
            out.append(w.strip("`"))
    return out


def line_variables(command, powershell=False):
    """({name: [values]}, {names whose values are a guess}) of the variables one shell line sets, lower-case names:
    NAME=value (also after export, set, local, declare), $name = value, a bash array (NAME=(A B C)), the variable of
    a loop (for NAME in A B C, foreach ($name in A, B)). A value may hold another variable ($D/*.md): it is put in
    later. A value that comes from a command (F=$(ls DIR/*.md), for f in $(find DIR), foreach ($f in (gci DIR)),
    read NAME behind a pipe, PowerShell's $_) cannot be known: its values are then a guess, the places that command
    or the line names (_named_paths). Used for the write targets of a line (HookPolicy.target_decisions), never to
    allow anything."""
    out, guessed, named = {}, set(), []
    segs = [(sep, _shell_words(seg, powershell)[0]) for sep, seg in shell_segments(command, powershell)]

    def from_command(value):
        # $(...) is split at its bracket: the word that starts it is a bare $ (F=$(ls DIR) -> "F=$", "ls DIR")
        return value in ("$", "@") or value[:2] in ("$(", "@(") or value[:1] == "`"

    def after(k, words, j):
        """The places behind a command substitution that starts in word j of command k."""
        if words[j].lstrip("$").startswith("`") or "`" in words[j]:
            return _named_paths([w.strip("`") for w in words[j:]])
        return _named_paths(segs[k + 1][1]) if k + 1 < len(segs) else []

    for k, (_sep, words) in enumerate(segs):
        if not words:
            continue
        low0 = words[0].lower()
        plain = words[1:] if low0 in ("export", "set", "local", "declare", "readonly", "typeset", "setx") else words
        for j, w in enumerate(plain):
            m = re.match(r"^\$?(?:env:)?([A-Za-z_]\w*)=(.*)$", w, re.I)
            if not m:
                break
            name, value = m.group(1).lower(), m.group(2)
            if from_command(value):
                out[name] = after(k, plain, j)[:32]
                guessed.add(name)
            elif value:
                out[name] = [value]
                guessed.discard(name)
            elif j == len(plain) - 1 and k + 1 < len(segs) and segs[k + 1][0] == "(":
                out[name] = [v for v in segs[k + 1][1] if not from_command(v)][:32]       # a bash array
                guessed.discard(name)
        if len(words) == 3 and words[1] == "=" and re.match(r"^\$(?:env:)?[A-Za-z_]\w*$", words[0], re.I):
            out[words[0].lstrip("$").split(":")[-1].lower()] = [words[2]]
        loop = None
        if low0 == "for" and len(words) >= 3 and words[2].lower() == "in":
            loop = (words[1], words[3:], 3)
        elif words[0][:1] == "$" and len(words) >= 2 and words[1].lower() == "in":      # foreach ($f in ...)
            loop = (words[0][1:], words[2:], 2)
        if loop and re.match(r"^[A-Za-z_]\w*$", loop[0]):
            name, values = loop[0].lower(), [v for x in loop[1] for v in x.split(",") if v]
            listed = [v for v in values if not from_command(v)]
            if len(listed) != len(values) or (not values and k + 1 < len(segs) and segs[k + 1][0] == "("):
                values = listed + after(k, words, len(words) - 1)
                guessed.add(name)
            if loop[2] == 2:                        # PowerShell: the list is often a command (Get-ChildItem DIR)
                guessed.add(name)
            out[name] = values[:32]
        rest = _command_words(words)
        if rest and _plain_verb(rest[0]) == "read":
            for w in rest[1:]:
                if re.match(r"^[A-Za-z_]\w*$", w):
                    out[w.lower()] = list(named)[:32]
                    guessed.add(w.lower())
        if len(named) < 64:
            named.extend(_named_paths(words))
    for name in ("_", "psitem"):                    # what a pipe hands on in PowerShell
        out.setdefault(name, named[:32])
        guessed.add(name)
    return out, guessed


def _brace_words(text, cap=64):
    """bash brace expansion of one word ({a,b}c -> ac bc), at most `cap` words; ${var} is no brace list. Never more
    than `cap` words are built at a time (a list of 5,000 parts in front of a long tail took a gigabyte)."""
    out = [text]
    for _n in range(6):
        grown, done = [], True
        for word in out:
            m = re.search(r"(?<!\$)\{([^{}]*,[^{}]*)\}", word) if len(grown) < cap else None
            if not m:
                grown.append(word)
                continue
            done = False
            for part in m.group(1).split(",", cap)[:cap]:
                if len(grown) >= cap:
                    break
                grown.append(word[:m.start()] + part + word[m.end():])
        out = grown[:cap]
        if done:
            break
    return out


def _backquoted(segment):
    """The texts between backquotes in one bash command, where bash runs them as commands: outside single quotes,
    and not behind a backslash."""
    out, i, n, single, start = [], 0, len(segment), False, -1
    while i < n:
        c = segment[i]
        if single:
            single = c != "'"
        elif c == "\\":
            i += 1
        elif c == "'" and start < 0:
            single = True
        elif c == "`":
            if start < 0:
                start = i + 1
            else:
                out.append(segment[start:i])
                start = -1
        i += 1
    return [x for x in out if x.strip()]


_PS_RECURSE_RX = _rx(r"^-r(?:e(?:c(?:u(?:r(?:s(?:e)?)?)?)?)?)?(?::.*)?$", re.I)


_VCS_WORD_PROGRAMS = frozenset(("git", "p4", "cm", "gh", "rm", "remove-item", "ri", "del", "erase", "rd", "rmdir"))
def _git_checkout_discards(args, cwd=None):
    """True when `git checkout ARGS` writes files of the working tree back to an older state (7.1): `checkout .`,
    `checkout -- FILE`, `checkout HEAD .`, `checkout HEAD~1 FILE`, `--ours`/`--theirs`, `-f`, `-p`. A plain change of
    branch (`checkout main`, `checkout source/feature-x`, `checkout -b new origin/main`, `checkout --detach v1`) is not."""
    plain, i, new_branch = [], 0, False
    while i < len(args):
        w = args[i]
        if w == "--":
            return i + 1 < len(args)
        if w in ("-b", "-B", "--orphan"):
            new_branch = True
            i += 2
            continue
        if w.startswith("--"):
            if w.split("=")[0] in ("--force", "--ours", "--theirs", "--patch", "--pathspec-from-file", "--overlay",
                                   "--no-overlay"):
                return True
        elif w.startswith("-") and len(w) > 1:
            if re.match(r"^-[A-Za-z]+$", w) and re.search(r"[fp]", w):
                return True
        else:
            plain.append(w)
        i += 1
    if new_branch:
        return False
    if len(plain) >= 2:
        return True
    base = cwd if cwd and os.path.isdir(cwd) else os.getcwd()
    for w in plain:
        if w == "." or w.endswith(("/", "\\")) or re.search(r"[*?\[]", w) or w.startswith(("./", ".\\")):
            return True
        cand = w if os.path.isabs(w) else os.path.join(base, w)
        if ("/" in w or "\\" in w or "." in w) and os.path.lexists(cand):
            return True
        if re.match(r"^(?:source|content|config|plugins)$", w, re.I):
            return True
        if re.match(r"^(?:source|content|config|plugins)[/\\]", w, re.I) and (
                os.path.lexists(cand) or bool(os.path.splitext(os.path.basename(w))[1])):
            return True
    return False


def _git_asks(sub, args, last, j, first, cwd=None):
    """The name of what `git SUB ARGS` does that needs the human's yes, or ""."""
    nxt = args[0].lower() if args else ""
    hit = sub in _GIT_ASK or (sub == "reset" and last.get("--hard", -1) > j) or \
        (sub == "branch" and last.get("delete", -1) > j) or (sub == "stash" and nxt in ("drop", "clear"))
    if hit:
        return _VCS_ASK_RULES[1][0]
    if sub == "checkout" and _git_checkout_discards(args, cwd=cwd):
        return "git checkout that puts files back to an older state (it throws away changes)"
    if sub == "switch" and any(w in ("--discard-changes", "--force") or
                               (re.match(r"^-[A-Za-z]+$", w) and "f" in w) for w in args):
        return "git checkout or switch that throws away changes"
    low = [w.lower() for w in args[:12]]
    if (sub == "svn" and any(w in ("dcommit", "commit-diff") for w in low)) or \
            (sub == "subtree" and "push" in low) or (sub == "lfs" and nxt == "push") or \
            (sub == "p4" and "submit" in low) or (sub == "flow" and any(w in ("publish", "finish") for w in low)):
        return "git %s that publishes (%s)" % (sub, " ".join(w for w in low if not w.startswith("-"))[:40])
    if first and sub not in _GIT_SAFE:
        return _VCS_UNKNOWN % ("git " + sub)
    return ""


def _p4_asks(sub, args, last, j, first):
    preview = last.get("-n", -1) > j and sub not in ("submit", "obliterate", "shelve", "push", "unsubmit")
    if sub in _P4_ASK:
        return "" if preview else _VCS_ASK_RULES[0][0]
    if sub in _P4_SPEC and any(w in ("-d", "-df", "-fd", "-f") for w in args[:6]):
        return "Perforce: deleting or forcing a %s spec" % sub
    if first and sub not in _P4_SAFE and not preview:
        return _VCS_UNKNOWN % ("p4 " + sub)
    return ""


def _cm_asks(sub, args, first):
    nxt = args[0].lower() if args else ""
    if sub in _CM_ASK or (sub == "partial" and nxt in ("checkin", "ci", "undo", "undocheckout", "unco", "rm",
                                                       "remove", "move", "mv", "shelve")):
        return _VCS_ASK_RULES[2][0]
    if sub == "merge" and any(w.split("=")[0] in ("--merge", "--to") for w in args):
        return "Plastic merge that is carried out (it can check in on the server)"
    if sub in _CM_OBJECTS:
        return ("Plastic: %s %s" % (sub, nxt)) if nxt in _CM_OBJECT_ASK else ""
    if first and sub not in _CM_SAFE and sub not in ("merge", "partial"):
        return _VCS_UNKNOWN % ("cm " + sub)
    return ""


def _gh_asks(sub, args, first):
    """GitHub's `gh`: looking is free, everything that creates, changes, merges or deletes is asked about. Only for
    a command that starts with gh (the patterns of VCS_ASK_RULES read the rest)."""
    if not first or sub in _GH_SAFE_GROUPS:
        return ""
    plain = [w.lower() for w in args if not w.startswith("-")]
    verb = plain[0] if plain else ""
    if sub == "api":
        method = ""
        for k, w in enumerate(args):
            if w in ("-X", "--method") and k + 1 < len(args):
                method = args[k + 1].upper()
            elif w.startswith("--method="):
                method = w.split("=", 1)[1].upper()
            elif w.startswith("-X") and len(w) > 2:
                method = w[2:].upper()
        writes = any(w.split("=")[0] in ("-f", "-F", "--field", "--raw-field", "--input") for w in args)
        return "a GitHub API call that changes something" if (method not in ("", "GET") or (writes and not method)) \
            else ""
    if sub == "auth":
        return "" if verb in ("status", "") else "a change of the GitHub login (gh auth %s)" % verb
    if sub in ("config", "alias", "extension"):
        return "" if verb in ("get", "list", "ls", "") else "a change of gh's own settings (gh %s %s)" % (sub, verb)
    if verb in _GH_SAFE_VERBS or not verb:
        return ""
    return "a GitHub change (gh %s %s): it publishes" % (sub, verb)

_RM_RECURSIVE_RX = _rx(r"^-[A-Za-z]*[rR]")
_RM_FLAGS_RX = _rx(r"^-[fiIvdRr]*[rR][fiIvdRr]*$")       # rm's own one-letter options, one of them r or R


def _vcs_last_flags(words):
    """{kind of option: the last place in `words` where one stands}, for the options that turn a command into one
    that is asked about (rm -r, Remove-Item -Recurse, del /s, git reset --hard, git branch -D) or back into a
    harmless one (p4 reconcile -n). Read once per command, so that asking "is there one behind place i" costs
    nothing, however many words the command has."""
    last = {}
    for j, w in enumerate(words):
        if w[:1] == "-":
            low = w.lower()
            if low == "-n":
                last["-n"] = j
            elif low == "--hard":
                last["--hard"] = j
            if low in ("-d", "--delete"):
                last["delete"] = j
            if w == "--recursive" or _RM_RECURSIVE_RX.match(w):
                last["rm-r"] = j
                if w == "--recursive" or _RM_FLAGS_RX.match(w):
                    last["rm-r, rm's own"] = j
            if _PS_RECURSE_RX.match(w):
                last["ps-r"] = j
        elif w in ("/s", "/S"):
            last["/s"] = j
    return last


def _vcs_at(words, i, last, first=False, cwd=None):
    """The VCS_ASK_RULES name of the command that starts at words[i] (its program), or "". first: the program is
    the command's own first word, so a verb that is not known to be harmless is asked about too (7.1)."""
    verb = _plain_verb(words[i])
    if verb.endswith((".cmd", ".bat")):
        verb = verb[:-4]
    if verb not in _VCS_WORD_PROGRAMS:
        return ""
    n = len(words)
    if verb in ("git", "p4", "cm", "gh"):
        values = _GIT_VALUE_OPTS if verb == "git" else _P4_VALUE_OPTS if verb == "p4" else \
            ("-R", "--repo") if verb == "gh" else ()
        known = _GIT_KNOWN if verb == "git" else (_P4_READ | _P4_WRITE) if verb == "p4" else None
        j = i + 1
        while j < n and words[j].startswith("-"):
            if words[j] in values:
                j += 2
                # a value with an escaped space, read as two words (git -C my\ repo log): the rest of the value
                while j < n and j >= 1 and words[j - 1].endswith("\\"):
                    j += 1
                continue
            j += 1
            # an option this list does not know may take the next word as its value (git --super-prefix "a b" push)
            if known is not None and j + 1 < n and not words[j].startswith("-") and words[j].lower() not in known \
                    and words[j + 1].lower() in known:
                j += 1
        if j >= n:
            return ""
        # (a backslash inside the verb, git pu\sh, is taken out by the shell before git sees the word)
        sub = words[j].lower().replace("\\", "")
        if not re.match(r"^[-\w?]+$", sub):
            return ""               # not a verb at all (a path, a pattern): nothing to say about it
        if first and verb != "gh":
            # a verb nobody knows, followed closely by one everybody knows: the words between are an option's value
            # that lost its quotes on the way (cmd /c git -C "my repo" status arrives as: git -C my repo status)
            every = _GIT_KNOWN if verb == "git" else (_P4_READ | _P4_WRITE | _P4_SPEC | _P4_SAFE | _P4_ASK) \
                if verb == "p4" else (_CM_SAFE | _CM_ASK | _CM_OBJECTS | frozenset(("merge", "partial")))
            if sub not in every:
                for k in range(j + 1, min(n, j + 4)):
                    if words[k].lower() in every:
                        j, sub = k, words[k].lower()
                        break
        args = words[j + 1:j + 65]      # a command's own words: no need to carry a very long line along
        if verb == "p4":
            return _p4_asks(sub, args, last, j, first)
        if verb == "git":
            return _git_asks(sub, args, last, j, first, cwd=cwd)
        if verb == "gh":
            return _gh_asks(sub, args, first)
        return _cm_asks(sub, args, first)
    # behind other words (docker rm NAME -force, text that holds the word rm) only rm's own options count
    if verb == "rm" and last.get("rm-r" if i == 0 else "rm-r, rm's own", -1) > i:
        return _VCS_ASK_RULES[7][0]
    if last.get("ps-r", -1) > i:
        return _VCS_ASK_RULES[7][0]
    if verb in ("rmdir", "rd", "del", "erase") and last.get("/s", -1) > i:
        return _VCS_ASK_RULES[7][0]
    return ""


def vcs_ask_words(words, cwd=None):
    """The VCS_ASK_RULES name that fits one command, judged by its words (the program first, quotes removed), or "".
    The patterns read the raw line, so they miss a verb or an option value written in quotes (git "push",
    git -C "my repo" push, p4 "submit") and a program put in from a variable; this reads the same verbs word by
    word."""
    return _vcs_at(words, 0, _vcs_last_flags(words), first=True, cwd=cwd) if words else ""


_PROGRAM_PATH_RX = _rx(r"^(?:[A-Za-z]:)?[/\\]|^\.{1,2}[/\\]|^~")


def vcs_ask_anywhere(words, cwd=None):
    """vcs_ask_words for a program that stands at ANY place of a command's words, not only first. What stands before
    it need not be known: `watch git -C "my repo" push`, busybox, flock, strace, npx, `uv run`, `ssh host`, `docker
    run IMAGE`, `find -exec`, `cmd /c`, a wrapper nobody has listed yet. A careful reader sees the push in all of
    them, and a list of wrappers is always one name short. The program must be written as a bare name or with a
    path that starts at a root, at ./ or at ~: `s/rm -rf a/rm -rf b/` is a sed script, and these words are also
    those of quoted text (a command's own first word with any other path is vcs_ask_words' part)."""
    if not words:
        return ""
    last = _vcs_last_flags(words)
    for i, word in enumerate(words):
        if ("/" in word or "\\" in word) and not _PROGRAM_PATH_RX.match(word):
            continue
        name = _vcs_at(words, i, last, cwd=cwd)
        if name:
            return name
    return ""


_HERE_TEXT_RX = _rx(r"<<<|<<-?[ \t]*(['\"]?)[A-Za-z_][\w.-]*\1")
_QUOTED_HEREDOC_HDR_RX = _rx(r"<<(-?)[ \t]*'([A-Za-z_][\w.-]*)'")
_VCS_SAFE_SEARCH_PROGS = frozenset(("rg", "grep", "egrep", "fgrep", "ag"))
_VCS_SAFE_PRINT_PROGS = frozenset(("echo", "printf"))


def _literal_quoted_has_subst(raw, quote, powershell=False):
    """True if a raw double-quoted string contains shell command substitution ($(...) or bash backticks)."""
    if quote == "'":
        return False
    if "$(" in raw:
        return True
    if not powershell and "`" in raw:
        return True
    return False


def _blank_segment_quoted(seg, mode, flag_set=(), powershell=False):
    """Blank ONLY safe literal quoted arguments inside `seg` (never token 0, never strings with $(...) or bash
    backticks). mode='all' blanks quoted args after token 0; mode='flags' blanks quoted values of `flag_set`."""
    ps = bool(powershell)
    esc_chars = "\\`" if ps else "\\"
    out = []
    i, n = 0, len(seg)
    tok_idx = 0
    expect_flag_val = False
    while i < n:
        c = seg[i]
        if c.isspace():
            out.append(c)
            i += 1
            continue
        # Read one raw token span, tracking quotes
        start = i
        quote = ""
        parts = []      # [(is_quoted, quote_char, raw_slice)]
        cur_start = i
        while i < n:
            ch = seg[i]
            if quote:
                if quote == '"' and ch in esc_chars and i + 1 < n:
                    i += 2
                    continue
                if ch == quote:
                    parts.append((True, quote, seg[cur_start:i + 1]))
                    quote = ""
                    i += 1
                    cur_start = i
                    continue
                i += 1
                continue
            if ch.isspace():
                break
            if ch in ("'", '"'):
                if i > cur_start:
                    parts.append((False, "", seg[cur_start:i]))
                quote = ch
                cur_start = i
                i += 1
                continue
            if not ps and ch == "\\" and i + 1 < n:
                i += 2
                continue
            i += 1
        if quote:
            parts.append((False, "", seg[cur_start:i]))
        elif i > cur_start:
            parts.append((False, "", seg[cur_start:i]))
        raw_tok = seg[start:i]
        unq_tok = "".join(p[2][1:-1] if p[0] else p[2] for p in parts)
        if tok_idx == 0:
            out.append(raw_tok)
            tok_idx += 1
            continue
        blank_this = False
        if mode == "all":
            if parts and all(p[0] and not _literal_quoted_has_subst(p[2], p[1], ps) for p in parts):
                blank_this = True
        elif mode == "flags":
            if expect_flag_val:
                expect_flag_val = False
                if parts and all(p[0] and not _literal_quoted_has_subst(p[2], p[1], ps) for p in parts):
                    blank_this = True
            elif unq_tok in flag_set:
                expect_flag_val = True
            else:
                # Handle --flag="val", --grep="val", -m"val"
                for fl in flag_set:
                    if raw_tok.startswith(fl + "=") or (len(fl) == 2 and fl.startswith("-") and raw_tok.startswith(fl) and len(raw_tok) > 2):
                        pfx_len = len(fl) + (1 if raw_tok.startswith(fl + "=") else 0)
                        rhs = raw_tok[pfx_len:]
                        if len(rhs) >= 2 and rhs[0] in ("'", '"') and rhs[-1] == rhs[0] and \
                                not _literal_quoted_has_subst(rhs, rhs[0], ps):
                            out.append(raw_tok[:pfx_len] + "'_'")
                            blank_this = None
                        break
        if blank_this is True:
            out.append("'_'")
        elif blank_this is False:
            out.append(raw_tok)
        tok_idx += 1
    return "".join(out)


def _is_uak_report_cmd(words):
    if not words:
        return False
    prog = _program_name(words[0])
    args = words[1:]
    if prog in _INTERPRETERS:
        script = next((j for j, x in enumerate(args) if not x.startswith("-") and x.lower() != "utf8"), None)
        if script is None or _program_name(args[script]) not in _UAK_PROGRAMS:
            return False
        prog, args = "uak", args[script + 1:]
    if prog not in _UAK_PROGRAMS:
        return False
    rest = [x for x in args if x not in ("--json", "--dry-run")]
    return bool(rest and rest[0].lower() == "report")


def _strip_safe_heredocs_for_vcs(text, powershell=False):
    """Return (cleaned_text, kept_bodies): blank ONLY single-quoted heredoc bodies fed to `uak report` or unpiped
    `cat`. All other heredocs (bash, sh, ssh, python, unquoted <<EOF, or piped `cat <<'EOF' | sh`) are collected in
    `kept_bodies` so VCS/delete scanning still sees every line inside them even after shell_segments runs."""
    if "<<" not in (text or ""):
        return text or "", []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out, kept_bodies = [], []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        out.append(line)
        i += 1
        # Find all real heredoc markers (not <<<) on this line in order
        markers = [m for m in _HEREDOC_RX.finditer(line) if not line.startswith("<<<", m.start())]
        if not markers:
            continue
        for m in markers:
            tabs, quote_ch, delim = (m.group(1) == "-"), m.group(2), m.group(3)
            is_safe_hd = False
            if quote_ch == "'" and "|" not in line:
                before = line[:m.start()]
                segs = shell_segments(before, powershell)
                if segs:
                    words, _t, _q = _shell_words(segs[-1][1], powershell)
                    cmd = _command_words(words, wrappers=False)
                    if cmd:
                        prog = _program_name(cmd[0])
                        is_safe_hd = (prog == "cat" and len(segs) == 1) or _is_uak_report_cmd(cmd)
            while i < n:
                body_line = lines[i]
                i += 1
                if (body_line.lstrip("\t") if tabs else body_line) == delim:
                    out.append(body_line)
                    break
                if is_safe_hd:
                    out.append("")
                else:
                    out.append(body_line)
                    kept_bodies.append(body_line)
    return "\n".join(out), kept_bodies


def _vcs_scan_text(text, powershell=False):
    """Return a copy of `text` with ONLY the owner-approved non-executing literal text spans blanked (short fixed
    allowlist: rg/grep/egrep/fgrep/ag/git grep patterns, git commit/tag -m, git log --grep, uak report text/<<'EOF',
    unpiped echo/printf literals, unpiped cat <<'EOF'). Everything else (ssh, tmux, docker, watch, eval, bash -c,
    python -c, variable assignments, piped commands, unquoted heredocs, $(...), unknown programs) stays intact."""
    cleaned, kept_bodies = _strip_safe_heredocs_for_vcs(text or "", powershell)
    segs = shell_segments(cleaned, powershell)
    if not segs:
        return cleaned
    rebuilt = []
    for idx, (sep, seg) in enumerate(segs):
        next_sep = segs[idx + 1][0] if idx + 1 < len(segs) else ""
        words, _t, _q = _shell_words(seg, powershell)
        cmd = _command_words(words, wrappers=False)
        new_seg = seg
        if cmd:
            prog = _program_name(cmd[0])
            if prog in _VCS_SAFE_SEARCH_PROGS:
                new_seg = _blank_segment_quoted(seg, "all", powershell=powershell)
            elif prog in _VCS_SAFE_PRINT_PROGS and next_sep != "|":
                new_seg = _blank_segment_quoted(seg, "all", powershell=powershell)
            elif prog == "git":
                j = 1
                while j < len(cmd) and cmd[j].startswith("-"):
                    j += 2 if cmd[j] in _GIT_VALUE_OPTS else 1
                sub = cmd[j].lower() if j < len(cmd) else ""
                if sub == "grep":
                    new_seg = _blank_segment_quoted(seg, "all", powershell=powershell)
                elif sub in ("commit", "tag"):
                    new_seg = _blank_segment_quoted(seg, "flags", ("-m", "--message"), powershell=powershell)
                elif sub == "log":
                    new_seg = _blank_segment_quoted(seg, "flags", ("--grep",), powershell=powershell)
            elif _is_uak_report_cmd(cmd):
                new_seg = _blank_segment_quoted(seg, "all", powershell=powershell)
        if sep:
            rebuilt.append(" " + sep + " " if sep not in ("\n", "(", "{") else sep)
        rebuilt.append(new_seg)
    res = "".join(rebuilt)
    if kept_bodies:
        res = res + "\n" + "\n".join(kept_bodies)
    return res


def command_word_lists(text, depth=0, powershell=False):
    """The word lists of everything in `text` that may be a command, for vcs_ask_anywhere: the words of each command
    of the line (quotes removed), and, for every word that stood in quotes and holds white space, the same for that
    word read as a command line of its own, three levels deep. That is the text behind eval, `sh -c --`, `bash -o
    pipefail -c`, ssh, watch, an alias, a trap, or kept in a variable for later (CMD='...'; eval "$CMD": the NAME=
    in front is left off). Text fed to a shell counts too: a here-document's lines and a here-string. Nothing here
    needs a list of the programs that run text. The cost is in step with the length of the text."""
    out = []
    if depth == 0:
        text = _HERE_TEXT_RX.sub(" ", text or "")
    for _sep, seg in shell_segments(text, powershell):
        words, _targets, quoted = _shell_words(seg, powershell)
        if not words:
            continue
        out.append(words)
        if depth >= 3:
            continue
        for word, was_quoted in zip(words, quoted):
            if was_quoted and re.search(r"\s", word):
                out.extend(command_word_lists(re.sub(r"^\$?[A-Za-z_][\w:]*=", "", word), depth + 1, powershell))
    return out


def nested_commands(command, depth=0, powershell=False):
    """The command texts that programs in this command line run (bash -c, pwsh -Command, cmd /c, Invoke-Expression,
    Start-Process), nested ones included (up to three levels)."""
    if depth >= 3:
        return []
    out = []
    for _sep, seg in shell_segments(command, powershell):
        words, _t, _q = _shell_words(seg, powershell)
        inner = _inner_command(_command_words(words))
        if inner:
            out.append(inner)
            out.extend(nested_commands(inner, depth + 1, powershell))
    return out


def encoded_powershell(command, powershell=False):
    """True when the command line starts PowerShell with an encoded command (-EncodedCommand, -enc, -ec, -e), whose
    text the hook cannot read."""
    for text in [command] + nested_commands(command, powershell=powershell):
        for _sep, seg in shell_segments(text, powershell):
            words = _command_words(_shell_words(seg, powershell)[0])
            if words and _plain_verb(words[0]) in _PS_PROGRAMS:
                for a in words[1:]:
                    low = a.lower().split(":", 1)[0]
                    if low in ("-e", "-ec") or (len(low) >= 3 and "-encodedcommand".startswith(low)):
                        return True
    return False


def _dotnet_targets(text):
    """[(verb, path)] of the .NET file calls in a PowerShell line ([IO.File]::WriteAllText('path', ...)); a path that is
    not written out (a variable) is named "(a path in a variable)"."""
    out = []
    for m in _DOTNET_FILE_RX.finditer(text or ""):
        kind = _DOTNET_WRITES[m.group(1).lower()].get(m.group(2).lower())
        if not kind:
            continue
        args = [a.strip() for a in m.group(3).split(",")]
        paths = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] and a[0] in "'\"" else "(a path in a variable)"
                 for a in args]
        if not paths or not args[0]:
            continue
        if kind == "w":
            out.append(("write", paths[0]))
        elif kind == "touch":
            out.append(("touch", paths[0]))
        elif kind == "rm":
            out.append(("rm", paths[0]))
        elif len(paths) > 1:
            out.append(("cp" if kind == "cp" else "mv", paths[1]))
            if kind == "mv":
                out.append(("mv-from>" + paths[1], paths[0]))
    return out


def bulk_delete(command, powershell=False):
    """A short description when the command deletes files whose names it does not spell out: names that come from a
    pipe (... | Remove-Item, ForEach-Object { Remove-Item $_ }, $_.Delete()), from find (-delete, -exec rm) or from
    xargs; else ""."""
    texts = [command] + nested_commands(command, powershell=powershell)
    for text in texts:
        if re.search(r"\$(?:_|PSItem)\.Delete\s*\(", _join_continued(text), re.I):
            return "it deletes each file a pipe hands it ($_.Delete())"
        for sep, seg in shell_segments(text, powershell):
            words = _shell_words(seg, powershell)[0]
            for _n in range(4):                                 # timeout 60 find . -delete, nice xargs rm
                if not words or os.path.basename(words[0].replace("\\", "/")).lower() not in _WRAPPERS:
                    break
                words = _after_wrapper(words)
            low = [w.lower() for w in words]
            verb = _plain_verb(words[0]) if words else ""
            if verb == "find":
                if "-delete" in low:
                    return "`find -delete` deletes every file it finds"
                for j, w in enumerate(low[:-1]):
                    if w in ("-exec", "-execdir", "-ok", "-okdir") and _plain_verb(words[j + 1]) in \
                            DELETE_VERBS + ("remove-item", "ri"):
                        return "`find -exec %s` deletes every file it finds" % words[j + 1]
                continue
            if verb == "rsync" and any(w.startswith(("--delete", "--remove-source-files")) for w in low[1:]):
                return "`rsync --delete` deletes files it does not name"
            if verb == "robocopy" and any(re.match(r"^/(?:MIR|PURGE|MOVE?)$", w, re.I) for w in words[1:]):
                return "`robocopy` with /MIR, /PURGE or /MOVE deletes files it does not name"
            if verb in ("xargs",) and _command_words(words) and \
                    _plain_verb(_command_words(words)[0]) in DELETE_VERBS + ("remove-item", "ri"):
                return "it deletes every file xargs hands it"
            words = _command_words(words)
            if not words:
                continue
            verb = _plain_verb(words[0])
            if verb in DELETE_VERBS + ("remove-item", "ri") and sep in ("|", "{"):
                named, positional = _ps_args(words)
                paths = [p for k in _PS_PATH_PARAMS for p in named.get(k, [])] + positional
                if all(re.match(r"^\$(?:_|psitem)\b", p, re.I) for p in paths):
                    return "it deletes each file a pipe hands it (%s)" % words[0]
    return ""


_PS_PIPE_WRITERS = {"set-content": "set-content", "sc": "set-content", "add-content": "add-content",
                    "ac": "add-content", "clear-content": "truncate", "clc": "truncate"}


def _ps_slashes(call, targets):
    """7.1: PowerShell takes a backslash as a folder separator on every system, Python's path code only on Windows:
    on Mac and Linux a PowerShell line that wrote AgentKit\\project.json was judged as one odd file name in the
    project folder. The targets of a PowerShell call get forward slashes there."""
    if os.sep == "\\" or not _is_powershell_call(call):
        return targets
    return [(v, t.replace("\\", "/") if isinstance(t, str) else t) for v, t in targets]


def shell_write_targets(command, cwd=None, _depth=0, where=None, powershell=False, include_also=True):
    """[(verb, path)] of the files a shell command line writes or deletes, as far as a tokenizer can tell: the
    target of > and >> redirections (in any shell's form), the destination of cp/mv/install/ln (and, when it is a
    folder, the file each source becomes inside it), the sources of mv/move (they leave their place: a delete), every
    operand of rm/del/touch/truncate/tee, the files of `sed -i`, `dd of=`, `tar -x`, the -Path (or first) operand of
    Set-Content, Add-Content, Out-File and Export-Csv, -OutFile and -DestinationPath, .NET file calls, and the same
    inside commands that run other command text (bash -c, pwsh -Command, cmd /c, Start-Process). Every command of the
    line counts: those after ;, &&, |, a new line or inside a script block too. A `cd` before a command makes its
    relative targets relative to that folder, also when the folder is given through $PWD or a variable the line sets
    (D=DIR; cd $D). A PowerShell cmdlet that writes what a pipe hands it (... | Clear-Content) has the target `$_`.
    cwd resolves whether a destination without a trailing separator is an existing folder. where: a list that gets,
    for each target, the folder `cd` went to before its command ("" = nowhere, None = a folder the hook cannot read):
    a target that starts with a variable is not joined to it here, so target_decisions needs it."""
    out = []
    if _depth == 0:
        out.extend(_dotnet_targets(_join_continued(command)))
        if where is not None:
            where.extend([""] * len(out))
    prefix = ""                 # where `cd` went, relative to cwd ("" = nowhere; None = a folder the hook cannot read)
    assigned = {"pwd": cwd} if cwd else {}
    # 7.1: the folder is not always the one the last `cd` named: a subshell ends `( cd X && ... )`, popd and `cd -`
    # go back, and a cd can fail (`cd X; cmd` runs cmd where it was). `also` holds the other folders the next
    # commands may run in: their relative targets are judged in each (the strongest answer counts).
    also, dirs, before, cd_before = [], [], "", None
    segments = shell_segments(command, powershell)
    grouped = any(sep == "(" for sep, _seg in segments)     # a subshell somewhere: where it ends is not kept

    def other(folder):
        if folder is not None and folder not in also:
            also.append(folder)
            del also[:-3]
    for sep, segment in segments:
        if cd_before is not None:
            if sep != "&&" or grouped:
                # the cd before this command may have failed (cd X; cmd), or it was inside ( ... ), after which
                # the folder is the old one again
                other(cd_before)
            cd_before = None
        words, redirects, _quoted = _shell_words(segment, powershell)
        first = 1 if words and words[0] in ("export", "local", "declare", "readonly", "typeset") else 0
        for w in words[first:]:                     # NAME=value in front of a command, or alone
            m = re.match(r"^([A-Za-z_]\w*)=([^$`]+)$", w)
            if not m:
                break
            assigned[m.group(1).lower()] = m.group(2)
        if len(words) == 3 and words[1] == "=" and re.match(r"^\$[A-Za-z_]\w*$", words[0]) and \
                words[2][:1] not in ("$", "`", "("):
            assigned[words[0][1:].lower()] = words[2]
        found = []
        for target in redirects:
            if target and not target.startswith("&") and target not in _NULL_TARGETS:
                found.append(("redirect", target))
        rest = _command_words(words)
        if rest:
            raw = os.path.basename(rest[0].replace("\\", "/")).lower()
            verb = raw[:-4] if raw.endswith(".exe") else raw
            if verb in ("popd", "pop-location"):
                other(prefix)
                prefix = dirs.pop() if dirs else None
                continue
            if verb in ("cd", "chdir", "set-location", "sl", "pushd", "push-location"):
                operands = [t for t in rest[1:] if not t.startswith("-")]
                if rest[1:2] == ["-"] and verb in ("cd", "chdir"):
                    other(prefix)
                    prefix, before = before, prefix         # cd -: back to the folder before the last cd
                    continue
                if verb in ("pushd", "push-location"):
                    dirs.append(prefix)
                if operands:
                    cd_before, before = prefix, prefix
                    to = _TARGET_VAR_RX.sub(lambda m: assigned.get((m.group(1) or m.group(2) or m.group(3)).lower(),
                                                                   m.group(0)), operands[0])
                    if to in ("-", "~") or to.startswith(("$", "%", "~")):
                        prefix = None
                    elif os.path.isabs(to):
                        prefix = to
                    elif prefix is not None:
                        prefix = os.path.join(prefix, to)
                continue
            here = cwd
            if prefix and cwd:
                here = prefix if os.path.isabs(prefix) else os.path.join(cwd, prefix)
            own = _command_targets(rest, verb, raw, here, _depth, powershell)
            if sep == "|" and not own and verb in _PS_PIPE_WRITERS:
                own = [(_PS_PIPE_WRITERS[verb], "$_")]
            found.extend(own)
        for verb0, target0 in found:
            places = [prefix] + ([a for a in also if a != prefix] if include_also else [])
            for place in places:
                verb, target = verb0, target0
                if place and not os.path.isabs(target) and not target.startswith(("$", "(")) and \
                        not re.match(r"^[A-Za-z]:", target):
                    target = os.path.join(place, target).replace("\\", "/")
                    if verb.startswith("mv-from>"):
                        dest = verb[len("mv-from>"):]
                        verb = "mv-from>" + (dest if os.path.isabs(dest) else os.path.join(place, dest))
                elif place != prefix and (os.path.isabs(target0) or target0.startswith(("$", "("))):
                    continue        # the same file wherever the command runs
                if (verb, target) not in out[-8:]:
                    out.append((verb, target))
                    if where is not None:
                        where.append(place)
    return out


def _command_targets(rest, verb, raw, cwd, depth, powershell=False):
    """shell_write_targets for one command (rest: its words, verb: the command's name)."""
    out = []
    for j, t in enumerate(rest[1:], 1):                         # -OutFile x, -DestinationPath:x (any command)
        low = t.lower()
        name, _c, value = low.partition(":")
        if name in _OUT_PARAMS:
            value = t.split(":", 1)[1] if _c else (rest[j + 1] if j + 1 < len(rest) else "")
            if value:
                out.append(("write", value))
    if verb in ("curl", "wget"):
        for j, t in enumerate(rest[1:], 1):
            if (t in ("-o", "--output") and verb == "curl") or (t in ("-O", "--output-document") and verb == "wget"):
                if j + 1 < len(rest):
                    out.append(("write", rest[j + 1]))
            elif t.startswith(("--output=", "--output-document=")):
                out.append(("write", t.split("=", 1)[1]))
    inner = _inner_command(rest)
    if inner and depth < 3:
        inner_ps = True if verb in _PS_PROGRAMS or verb in ("invoke-expression", "iex") else (
            False if verb in _SHELL_PROGRAMS else powershell)
        out.extend(shell_write_targets(inner, cwd, depth + 1, powershell=inner_ps))
        out.extend(_dotnet_targets(inner))
        return out
    if verb in _PS_WRITE_CMDLETS:
        rest = _ps_to_posix(verb, rest)
        verb = rest[0]
    operands = [t for t in rest[1:] if not t.startswith("-")]
    if verb in _WRITE_VERBS_LAST and operands:
        dest, sources, into = _copy_move_parts(rest)
        if dest:
            if not into and cwd and sources:
                full = dest if os.path.isabs(dest) else os.path.join(cwd, dest)
                into = os.path.isdir(full)
            if not into:
                out.append((verb, dest))
            else:
                # a wildcard in a source names files in the SOURCE folder (cp /tmp/new/*.md DIR/): the verb carries
                # the source ("cp*>SOURCE"), and target_decisions looks there for the names, not in DIR
                out.extend((verb + "*>" + s if re.search(r"[*?\[]", os.path.basename(s.rstrip("/\\"))) else verb,
                            dest.rstrip("/\\") + "/" + os.path.basename(s.rstrip("/\\"))) for s in sources)
            if cwd and verb not in ("ln",):
                for s in sources:
                    inner_asset = _first_asset_inside(s if os.path.isabs(s) else os.path.join(cwd, s))
                    if inner_asset:
                        base = (dest.rstrip("/\\") + "/" + os.path.basename(s.rstrip("/\\"))) if into else dest
                        out.append((verb, base.rstrip("/\\") + "/" + inner_asset))
            if verb in ("mv", "move"):
                # each source with where it ends up, so the policy can tell a rename from a move away
                for s in sources:
                    target = (dest.rstrip("/\\") + "/" + os.path.basename(s.rstrip("/\\"))) if into else dest
                    out.append(("mv-from>" + target, s))
    elif verb in _WRITE_VERBS_ALL:
        out.extend((verb, o) for o in operands)
    elif verb == "sed":
        in_place, _scripts, files, _script_file = _sed_parts(rest[1:])
        if in_place:
            out.extend(("sed", o) for o in files if "/" in o or "\\" in o or "." in o or o[:1] in "$%" or
                       re.search(r"[*?\[]", o))
    elif verb == "dd":
        for t in rest[1:]:
            if t.startswith("of=") and len(t) > 3 and t[3:] not in _NULL_TARGETS:
                out.append(("dd", t[3:]))
    elif verb in ("tar", "bsdtar"):
        first_opt = next((w for w in rest[1:] if not w.startswith("--")), "")
        extracts = bool(re.match(r"^-?[A-Za-z]*x", first_opt)) or any(w in ("--extract", "--get") for w in rest[1:])
        if extracts:
            dest_dir = "."
            j = 1
            while j < len(rest):
                t = rest[j]
                if t in ("-C", "--directory") and j + 1 < len(rest):
                    dest_dir = rest[j + 1]
                    j += 2
                    continue
                if t.startswith("--directory="):
                    dest_dir = t.split("=", 1)[1] or "."
                elif t.startswith("-C") and len(t) > 2:
                    dest_dir = t[2:]
                j += 1
            out.append(("tar", dest_dir))
    elif verb in _PS_SET_CMDLETS and raw != "sc.exe":
        named, positional = _ps_args(rest)
        target = next((named[k][0] for k in _PS_PATH_PARAMS if named.get(k)), None) or \
            (positional[0] if positional else None)
        if target:
            out.append((verb, target))
    return out


# Per-agent payload shapes. "tools" maps the agent's tool names to a kind; "path_keys" and "command_key" say where the
# file path or shell command lives in the tool input; "subagent_keys" are payload keys that are present only when the
# call comes from a subagent (used for strict delegation; empty = the host does not tell, so that check is skipped).
HOOK_AGENTS = {
    # Claude Code (code.claude.com/docs/en/hooks): snake_case payload; agent_id is present only inside a subagent
    # (agent_type may also name a main session started with --agent, so it is not the subagent test). agent_type is
    # the subagent's frontmatter name (uak-code-reviewer), which says the role ("role_key"). The PowerShell tool
    # (Windows; tools-reference#powershell-tool) sends its command in tool_input.command like Bash, and so does the
    # Monitor tool (a command run in the background; a WebSocket watch has no command).
    "claude": {
        "tools": {"Edit": "edit", "Write": "edit", "NotebookEdit": "edit", "Bash": "shell",
                  "PowerShell": "shell", "Monitor": "shell", "Read": "read", "Glob": "read", "Grep": "read"},
        "tool_key": "tool_name", "input_key": "tool_input", "response_key": "tool_response",
        "path_keys": ("file_path", "notebook_path", "path"), "command_key": "command",
        "subagent_keys": ("agent_id",), "who_keys": ("agent_type", "agent_id"), "role_key": "agent_type",
        "session_key": "session_id", "cwd_key": "cwd", "format": "claude", "native_ask": True,
        "ask_unknown_path": True, "attribution": True,
    },
    # Cursor (cursor.com/docs/agent/hooks): preToolUse {tool_name, tool_input, cwd}, afterFileEdit {file_path, edits},
    # afterShellExecution {command, output}; the event name comes on the command line (--cursor-event).
    "cursor": {
        "tools": {}, "tool_key": "tool_name", "input_key": "tool_input", "response_key": None,
        "path_keys": ("file_path", "path", "target_file"), "command_key": "command",
        "subagent_keys": (), "who_keys": (), "session_key": "conversation_id", "cwd_key": "cwd",
        "format": "cursor", "native_ask": False,
    },
    # Gemini CLI (docs/hooks): BeforeTool/AfterTool {tool_name, tool_input}; tools write_file, replace,
    # run_shell_command; output {"decision": "deny", "reason": ...}; no ask decision. run_shell_command may name the
    # folder its command runs in (docs/reference/tools.md: command, description, dir_path, is_background; older
    # versions called it directory).
    "gemini": {
        "tools": {"write_file": "edit", "replace": "edit", "run_shell_command": "shell", "read_file": "read",
                  "glob": "read", "grep_search": "read", "list_directory": "read"},
        "tool_key": "tool_name", "input_key": "tool_input", "response_key": "tool_response",
        "path_keys": ("file_path", "path"), "command_key": "command", "command_cwd_key": ("dir_path", "directory"),
        "subagent_keys": (), "who_keys": (), "session_key": "session_id", "cwd_key": "cwd",
        "format": "gemini", "native_ask": False,
    },
    # GitHub Copilot CLI / cloud agent (docs.github.com hooks reference): camelCase payload {toolName, toolArgs}
    # where toolArgs may be a JSON string; output {"permissionDecision": ..., "permissionDecisionReason": ...}.
    "copilot": {
        "tools": {"bash": "shell", "powershell": "shell", "create": "edit", "edit": "edit",
                  "str_replace_editor": "edit", "apply_patch": "edit", "view": "read", "glob": "read",
                  "grep": "read", "rg": "read"},
        "tool_key": "toolName", "input_key": "toolArgs", "response_key": "toolResult",
        "path_keys": ("path", "file_path", "filePath", "file", "filename"), "command_key": "command",
        "subagent_keys": ("agentId",), "who_keys": ("agentType", "agentId"), "role_key": "agentType",
        "session_key": "sessionId", "cwd_key": "cwd", "format": "copilot", "native_ask": True,
        "ask_unknown_path": True, "attribution": True,
    },
    # Google Antigravity: the App, the IDE and the agy CLI (antigravity.google/docs/hooks). camelCase payload; the
    # tool is in toolCall.name and its arguments in toolCall.args ("call_key"), with argument names that start with a
    # capital letter. Two sets of file tools are named in Google's own texts (write_to_file / replace_file_content /
    # multi_replace_file_content with TargetFile on the hooks page; edit_file / write_file in the plugin docs' hook
    # example), so both are mapped and the hook line's matcher is "" (every tool). The shell tool is run_command
    # (CommandLine, with its own folder in Cwd). An MCP tool comes as call_mcp_tool (ServerName, ToolName,
    # Arguments) or, when the server's entry marks it eager, as mcp_<server>_<tool> (antigravity.google/docs/mcp).
    # The project folder is in cwd (agy 1.5.4 and newer) or workspacePaths. Nothing in the input says which
    # subagent made the call, so there is no role check and no attribution. The answer is always one JSON object
    # with exit code 0: {"decision": "allow" | "deny" | "force_ask", "reason"} before a tool, {} otherwise; any
    # other exit code makes Antigravity ignore the hook and run the tool (it fails open).
    "antigravity": {
        "tools": {"write_to_file": "edit", "replace_file_content": "edit", "multi_replace_file_content": "edit",
                  "edit_file": "edit", "write_file": "edit", "create_file": "edit", "delete_file": "edit",
                  "move_file": "edit", "run_command": "shell", "send_command_input": "shell", "view_file": "read",
                  "read_file": "read", "list_dir": "read", "find_by_name": "read", "grep_search": "read",
                  "search_web": "read", "read_url_content": "read"},
        "call_key": "toolCall", "tool_key": "name", "input_key": "args", "response_key": None,
        "path_keys": ("TargetFile", "Path", "AbsolutePath", "FilePath", "path", "file_path", "Destination", "Source"),
        "command_key": "CommandLine", "command_cwd_key": "Cwd",
        "subagent_keys": (), "who_keys": (), "session_key": "conversationId", "cwd_key": "cwd",
        "cwd_list_key": "workspacePaths", "format": "antigravity", "native_ask": True,
        "prompt_key": "lastUserInput", "attribution": True,
    },
    # 9.9, the owner chose "Safety hooks for more agents": four hosts whose hooks hand over Claude Code's payload
    # (tool_name, tool_input on stdin). "answer" is the shape of the answer where it is not the host's own format.
    # OpenAI Codex CLI (openai/codex: codex-rs/hooks/schema/generated/*.json, core/src/tools/hook_names.rs,
    # hooks/src/events/pre_tool_use.rs). tool_name is "Bash" for a shell command (tool_input.command) and
    # "apply_patch" for every file edit (the patch text in tool_input.command; its files are read from the patch's
    # own "*** Update File:" lines); an MCP tool is mcp__<server>__<tool>. agent_id and agent_type come only inside a
    # spawned sub-agent. The answer is Claude's hookSpecificOutput, but only "deny" counts: Codex reads
    # permissionDecision "ask" and "allow" as unsupported and lets the call go on, so there is no native ask.
    "codex": {
        "tools": {"Bash": "shell", "exec_command": "shell", "code_mode_exec": "shell", "apply_patch": "edit"},
        "tool_key": "tool_name", "input_key": "tool_input", "response_key": "tool_response",
        "path_keys": ("file_path", "path"), "command_key": "command",
        "subagent_keys": ("agent_id",), "who_keys": ("agent_type", "agent_id"), "role_key": "agent_type",
        "session_key": "session_id", "cwd_key": "cwd", "format": "codex", "answer": "claude", "native_ask": False,
        "ask_unknown_path": True,
        "attribution": True,
    },
    # Qwen Code (QwenLM/qwen-code docs/users/features/hooks.md): Claude's payload and answer, with "ask" (in an ACP
    # session Qwen reads "ask" as "deny"). Tool ids as Gemini CLI's (write_file, edit, run_shell_command, read_file);
    # an MCP tool is mcp__<server>__<tool>. agent_id is present only inside a subagent.
    "qwen": {
        "tools": {"write_file": "edit", "edit": "edit", "replace": "edit", "notebook_edit": "edit",
                  "run_shell_command": "shell",
                  "read_file": "read", "read_many_files": "read", "glob": "read", "grep_search": "read",
                  "list_directory": "read"},
        "tool_key": "tool_name", "input_key": "tool_input", "response_key": "tool_response",
        "path_keys": ("file_path", "path", "notebook_path", "absolute_path"), "command_key": "command",
        "command_cwd_key": ("dir_path", "directory"),
        "subagent_keys": ("agent_id",), "who_keys": ("agent_type", "agent_id"), "role_key": "agent_type",
        "session_key": "session_id", "cwd_key": "cwd", "format": "qwen", "answer": "claude", "native_ask": True, "ask_unknown_path": True,
        "attribution": True,
        # a tool call inside a subagent carries agent_id only; agent_type comes with SubagentStart (hooks.md, "Hook
        # Input Structure"). `uak hook` keeps each run's name from that event and looks it up (name_subagent); a
        # run whose name it does not know is not held to strict delegation (it cannot tell a specialist from a
        # helper there: the rule text covers it)
        "subagent_names": "start-event",
    },
    # Factory Droid (Factory-AI/factory docs/reference/hooks-reference.mdx): Claude's payload and answer, with
    # "ask". Tools: Execute (command), Create and Edit (file_path), ApplyPatch, Read, Grep, Glob; an MCP tool is
    # mcp__<server>__<tool>. Nothing in the input says which sub-droid made the call: no role check.
    "factory": {
        "tools": {"Execute": "shell", "Create": "edit", "Edit": "edit", "MultiEdit": "edit", "ApplyPatch": "edit",
                  "Read": "read", "Grep": "read", "Glob": "read", "LS": "read"},
        "tool_key": "tool_name", "input_key": "tool_input", "response_key": "tool_response",
        "path_keys": ("file_path", "path"), "command_key": "command",
        "subagent_keys": (), "who_keys": (), "session_key": "session_id", "cwd_key": "cwd",
        "format": "factory", "answer": "claude", "native_ask": True, "ask_unknown_path": True,
    },
    # Goose (block/goose documentation/docs/guides/context-engineering/hooks.md, the Open Plugins hooks form):
    # {event, session_id, tool_name, tool_input, working_dir}; the prompt is in "message". Tools: shell (command),
    # write (path, content), edit (path, before, after). A PreToolUse hook denies with {"decision": "block",
    # "reason"} on stdout; an allow is NO output (any other text, "{}" too, counts as a failed hook). No ask, and a
    # SessionStart hook cannot add to the session's context.
    "goose": {
        "tools": {"shell": "shell", "write": "edit", "edit": "edit", "tree": "read", "read_image": "read"},
        "tool_key": "tool_name", "input_key": "tool_input", "response_key": None,
        "path_keys": ("path", "file_path"), "command_key": "command",
        "subagent_keys": (), "who_keys": (), "session_key": "session_id", "cwd_key": "working_dir",
        "format": "goose", "answer": "goose", "native_ask": False, "prompt_key": "message",
        "ask_unknown_path": True,
    },
    "generic": {
        "tools": {}, "tool_key": "tool_name", "input_key": "tool_input", "response_key": "tool_response",
        "path_keys": ("file_path", "notebook_path", "path", "filePath", "filename", "file"),
        "command_key": "command", "subagent_keys": (), "who_keys": (), "session_key": "session_id",
        "cwd_key": "cwd", "format": "generic", "native_ask": False,
    },
}
# A host without a native "ask" decision gets a deny whose reason tells the agent to get the human's yes in chat;
# a shell command the human agreed to is then re-run with this marker in front, which the hook logs as an override.
HUMAN_OK_MARKER = "UAK_HUMAN_OK=1"
# hosts whose hooks must print one JSON object every time: "{}" when uak has nothing to say (Gemini CLI reads stdout
# as JSON; Antigravity counts anything else as a failed hook)
EMPTY_JSON_FORMATS = ("gemini", "antigravity")
# The editor link's MCP server as setup names it. A call to one of its tools is of kind "editor", with the tool's own
# name in HookCall.editor_tool. The walls do not depend on that one name (6.0): Epic's optional proxy renames the
# server to unreal-mcp-proxy, Epic's docs name further editors unreal-mcp-5-8 and the like, and a host may be handed
# the server under any name. So a server counts as the editor's when its name says so (editor_server_name) or when
# the project's MCP client files say so (HookPolicy.editor_servers: an entry that points at the editor's port, or
# Epic's proxy entry); any other MCP server is unknown to AgentKit (kind "mcp" unless its tool name says more).
EDITOR_SERVER = "unreal-mcp"
EDITOR_PROXY_SERVER = "unreal-mcp-proxy"
EDITOR_PROXY_MARK = "_upstreamEntry"           # Epic's proxy installer keeps the entry it replaced under this key
EDITOR_PROXY_PROGRAM = "unreal_mcp_proxy"      # Engine/Plugins/Experimental/ModelContextProtocol/Extras/Proxy
# Antigravity's own tool that calls an MCP tool (antigravity.google/docs/mcp: call_mcp_tool with ServerName, ToolName
# and Arguments); mcp_tool is the name its step type would give (the guide inside the Antigravity App derives hook
# tool names from step types), accepted too
ANTIGRAVITY_MCP_TOOLS = ("call_mcp_tool", "mcp_tool")


def _server_key(name):
    """An MCP server name as hosts spell it inside tool names (Claude turns characters such as "." and spaces into
    "_"), lower case, for comparing names."""
    return re.sub(r"[^a-z0-9_-]", "_", str(name or "").strip().lower())


def editor_server_name(name):
    """True when an MCP server's name alone says it is the Unreal editor's: unreal-mcp, Epic's unreal-mcp-proxy, the
    names Epic's docs give further editors (unreal-mcp-5-8), and the same inside a longer name (a server a Claude
    plugin brings is named plugin_<plugin>_<server>)."""
    key = _server_key(name).replace("_", "-")
    return "unreal-mcp" in key


def mcp_tool_parts(agent, tool, payload, tool_input=None):
    """(server, tool) of an MCP tool call, or ("", "") for any other tool. Claude Code (and the hosts that spell MCP
    tools the same way) name them mcp__<server>__<tool>, and from 2.1.274 also send mcp_server.name; Gemini CLI names
    them mcp_<server>_<tool> and sends mcp_context.server_name; Copilot's agent files name them <server>/<tool>.
    Antigravity calls an MCP tool through its own tool call_mcp_tool, with ServerName and ToolName in the arguments
    (tool_input), or, for a tool its MCP config marks eager, by the name mcp_<server>_<tool>."""
    tool = str(tool or "")
    payload = payload if isinstance(payload, dict) else {}
    named = ""
    if agent == "antigravity" and isinstance(tool_input, dict):
        server, name = tool_input.get("ServerName"), tool_input.get("ToolName")
        if isinstance(server, str) and server.strip() and (tool in ANTIGRAVITY_MCP_TOOLS or isinstance(name, str)):
            return server.strip(), name.strip() if isinstance(name, str) else ""
    for key, sub in (("mcp_server", "name"), ("mcp_context", "server_name")):
        node = payload.get(key)
        if isinstance(node, dict) and isinstance(node.get(sub), str) and node[sub].strip():
            named = node[sub].strip()
            break
    if tool.startswith("mcp__"):
        rest = tool[len("mcp__"):]
        if named:
            for spelled in (named, re.sub(r"[^A-Za-z0-9_-]", "_", named)):
                if rest.lower().startswith(spelled.lower() + "__"):
                    return named, rest[len(spelled) + 2:]
        server, sep, name = rest.partition("__")
        if sep and server and name:
            return named or server, name
        return named or rest, ""
    if agent in ("gemini", "antigravity") and tool.startswith("mcp_") and tool not in ANTIGRAVITY_MCP_TOOLS:
        rest = tool[len("mcp_"):]
        candidates = ([named] if named else []) + [EDITOR_PROXY_SERVER, EDITOR_SERVER,
                                                   EDITOR_PROXY_SERVER.replace("-", "_"),
                                                   EDITOR_SERVER.replace("-", "_")]
        for spelled in candidates:
            if rest.lower().startswith(spelled.lower() + "_"):
                return spelled, rest[len(spelled) + 1:]
        m_ed = re.match(r"^([A-Za-z0-9_.-]*unreal[_-]mcp(?:[_-][A-Za-z0-9.-]+)*?)_(ue_[A-Za-z0-9_]+|call_tool|describe_toolsets?|list_toolsets|.+)$", rest, re.I)
        if m_ed:
            return named or m_ed.group(1), m_ed.group(2)
        m_ue = re.match(r"^([A-Za-z0-9_.-]+)_(ue_[A-Za-z0-9_]+|call_tool|describe_toolsets?|list_toolsets)$", rest, re.I)
        if m_ue:
            return named or m_ue.group(1), m_ue.group(2)
        server, sep, name = rest.partition("_")
        if sep and server and name:
            return named or server, name
        return named or rest, ""
    if named:
        return named, tool
    if agent == "goose" and "__" in tool and tool not in HOOK_AGENTS["goose"]["tools"]:
        # 9.9 (review): goose names an extension's tool <extension>__<tool> (an MCP server is an extension there)
        server, _sep, name = tool.partition("__")
        if server and name:
            return server, name
    m = re.match(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$", tool)
    if m and editor_server_name(m.group(1)):
        return m.group(1), m.group(2)
    return "", ""


class HookCall(object):
    """One normalized hook payload."""

    def __init__(self, agent, event, payload, cursor_event=None):
        spec = HOOK_AGENTS.get(agent) or HOOK_AGENTS["generic"]
        self.spec = spec
        self.agent = agent
        self.event = event
        self.payload = payload if isinstance(payload, dict) else {}
        # where the tool call sits: the payload itself, or one object inside it (Antigravity's toolCall)
        node = self.payload.get(spec["call_key"]) if spec.get("call_key") else self.payload
        node = node if isinstance(node, dict) else {}
        # PascalCase Copilot payloads and Claude-style imports use snake_case keys: accept both spellings
        tool = node.get(spec["tool_key"])
        if tool is None:
            tool = (node.get("toolName") or node.get("tool_name") or
                    (self.payload.get("tool_name") if spec["tool_key"] != "tool_name" else self.payload.get("toolName"))
                    or self.payload.get("toolName") or self.payload.get("tool_name"))
        self.tool = str(tool or cursor_event or "")
        tool_input = node.get(spec["input_key"])
        if tool_input is None:
            tool_input = (node.get("arguments") if "arguments" in node else None)
        if tool_input is None:
            tool_input = (self.payload.get("tool_input") if spec["input_key"] != "tool_input" else None)
        if tool_input is None and spec.get("call_key"):
            tool_input = self.payload.get("toolInput") if "toolInput" in self.payload else self.payload.get("toolArgs")
        raw_args = tool_input if isinstance(tool_input, str) else ""
        if isinstance(tool_input, str):            # Copilot: toolArgs is a JSON string
            try:
                tool_input = json.loads(tool_input)
            except ValueError:
                tool_input = {}
        if not isinstance(tool_input, dict):
            tool_input = self.payload if agent == "cursor" else {}
        self.input = tool_input
        self.kind = spec["tools"].get(self.tool)
        # 6.9: Copilot's str_replace_editor also reads files (command "view"): that is a read, not an edit
        if self.kind == "edit" and str(self.input.get("command") or "").lower() == "view":
            self.kind = "read"
        # an MCP tool: its server and its own name; a server whose name says it is the editor's makes the call of
        # kind "editor" at once (HookPolicy.is_editor_call also asks the project's MCP client files)
        self.mcp_server, self.mcp_tool = ("", "") if self.kind else mcp_tool_parts(agent, self.tool, self.payload,
                                                                                  tool_input)
        if self.mcp_server and self.tool in ANTIGRAVITY_MCP_TOOLS:
            # Antigravity: the MCP tool's own arguments are one level down (an object, or JSON text)
            inner = tool_input.get("Arguments")
            if isinstance(inner, str):
                try:
                    inner = json.loads(inner)
                except ValueError:
                    inner = None
            self.input = inner if isinstance(inner, dict) else {}
        self.editor_tool = self.mcp_tool if editor_server_name(self.mcp_server) else ""
        if self.kind is None and self.editor_tool:
            self.kind = "editor"
        if self.kind is None:
            fixed = {"beforeShellExecution": "shell", "afterShellExecution": "shell", "afterFileEdit": "edit",
                     "beforeReadFile": "read", "beforeMCPExecution": "mcp"}
            if agent == "cursor" and cursor_event in fixed:
                self.kind = fixed[cursor_event]
            else:   # preToolUse / postToolUse and every other host: judge by the tool name and its input
                # (an MCP tool that Antigravity calls through call_mcp_tool: by the MCP tool's own name)
                # 7.1: every MCP tool by its own name, not by its server's (a server named "text-editor" made each
                # of its tools an edit)
                inner = self.mcp_tool if self.mcp_server else ""
                self.kind = _guess_tool_kind(inner or self.tool, self.input, spec)
                if self.mcp_server and not self.editor_tool and self.kind == "edit" and \
                        not _mcp_looks_local_fs(inner or self.tool):
                    self.kind = "mcp"
                if self.kind == "other" and self.mcp_server:
                    self.kind = "mcp"
        self.command = ""
        if self.kind == "shell":
            def _cmd_text(raw):
                if isinstance(raw, list):
                    return " ".join(str(x) for x in raw if x is not None)
                return str(raw) if raw is not None else ""
            raw_cmd = self.input.get(spec["command_key"])
            if raw_cmd in (None, "", []):
                raw_cmd = self.payload.get(spec["command_key"])
            self.command = _cmd_text(raw_cmd)
            if not self.command and agent == "codex":
                for key in ("cmd", "code", "script", "source"):
                    alt = self.input.get(key)
                    if alt in (None, "", []):
                        alt = self.payload.get(key)
                    txt = _cmd_text(alt)
                    if txt:
                        self.command = txt
                        break
        # Antigravity: text typed into a running task (manage_task with Action send_input, or legacy
        # send_command_input) is read like a command
        if agent == "antigravity" and self.tool == "send_command_input":
            inp_cmd = self.input.get("Input") if isinstance(self.input.get("Input"), str) else \
                self.input.get("input") if isinstance(self.input.get("input"), str) else ""
            if inp_cmd.strip():
                self.command = inp_cmd
        if agent == "antigravity" and self.tool == "manage_task" and isinstance(self.input.get("Input"), str) and \
                str(self.input.get("Action") or "").lower() == "send_input" and self.input["Input"].strip():
            self.kind, self.command = "shell", self.input["Input"]
        self.paths = []
        if not self.mcp_server or self.editor_tool or self.kind == "edit":
            for key in spec["path_keys"]:
                value = self.input.get(key)
                if isinstance(value, str) and value.strip():
                    self.paths.append(value.strip())
        # 6.9: a patch (Copilot's apply_patch, and any tool that hands over one): the files it adds, changes, deletes
        # or moves, from its own "*** Update File: <path>" lines.
        # 7.1: per file, what the call does to it when that is not a plain write: "rm" (it deletes the file) or
        # "mv-from>DEST" (it moves the file away), judged as that delete or move in a shell is
        self.path_verbs = {}
        if self.kind == "edit" and re.search(r"patch", self.tool, re.I):
            # (9.9: Codex hands its patch over as tool_input.command)
            # (9.9, review: ... or under any other name: every text argument is looked at)
            named = [self.input.get("input"), self.input.get("patch"), self.input.get("command"), raw_args]
            texts = [v for v in named + [v for _k, v in sorted(self.input.items())] if isinstance(v, str)]
            text = next((v for v in texts if "*** " in v), "") or next((v for v in texts if looks_like_patch(v)), "")
            self.patch_text = text
            # 10.1: also a patch written as a diff ("--- a/File", "+++ b/File", "diff --git")
            for path, verb in patch_targets(text):
                if path not in self.paths:
                    self.paths.append(path)
                if verb:
                    self.path_verbs[path] = verb
        # 6.9 / 7.1 / 10.55 (M13): a file/code-edit tool of another MCP server (Serena, JetBrains, a filesystem server)
        # names its file in its own words (relative_path, pathInProject, destination, from/to, src/dst, uri).
        # Do NOT flip generic `path`/`target`/`source`/`to`/`from`/`uri` on non-editor, non-filesystem MCP servers
        # (e.g. GitHub PRs, Slack, Jira, Browser, URLs) into local "edit" calls unless the tool name looks like a local
        # filesystem/code writer or the value is a file:// URI.
        own = self.mcp_tool or self.tool
        may_change = bool(self.mcp_server) and not self.editor_tool and (
            self.kind == "edit" or (self.kind == "mcp" and not readonly_mcp_reads(own, self.mcp_server)))
        if may_change:
            is_fs_tool = (self.kind == "edit") or _mcp_looks_local_fs(own)
            moving = bool(re.search(r"move|rename", own, re.I))
            copying = bool(re.search(r"copy|duplicate", own, re.I)) and not moving
            found, dest = [], ""
            for key, value in sorted(self.input.items()):
                kstr = str(key)
                if not (isinstance(value, str) and value.strip() and "\n" not in value and len(value) < 1024 and
                        re.search(r"file|path|dest|target|source|uri$|^(?:from|to|src|dst)$", kstr, re.I)):
                    continue
                val_s = value.strip()
                # Skip non-file URLs (https://, http://, ws://, mailto:, etc.)
                if re.match(r"^[a-z][a-z0-9+.-]{1,15}:(?://|[^/\\])", val_s, re.I) and \
                        not re.match(r"^file://", val_s, re.I) and not re.match(r"^[A-Za-z]:[/\\]", val_s):
                    continue
                is_file_uri = bool(re.match(r"^file://", val_s, re.I))
                if not is_fs_tool and not is_file_uri:
                    continue
                val_s = re.sub(r"^file://(?:localhost)?(?=/)", "", val_s, flags=re.I)
                is_dest = bool(re.search(r"dest|target|^to$|^dst$|new", kstr, re.I))
                if copying and not is_dest and re.search(r"source|^src|^from", kstr, re.I):
                    continue        # a copy only reads its source
                found.append((val_s, is_dest))
                if is_dest and not dest:
                    dest = val_s
            for value, is_dest in found:
                if value not in self.paths:
                    self.paths.append(value)
                if moving and not is_dest:
                    # the file that is moved away; where it goes is a plain write (onto an asset: refused)
                    self.path_verbs[value] = ("mv-from>" + dest) if dest else "mv-from"
            if self.kind == "mcp" and self.paths:
                self.kind = "edit"
        # Native host move/rename file tool (e.g. Antigravity move_file): Source leaves its place (mv-from>Destination)
        if self.kind == "edit" and not self.mcp_server and re.search(r"move|rename", own, re.I):
            src = next((self.input.get(k) for k in ("Source", "source", "from", "src", "old_path", "oldPath")
                        if isinstance(self.input.get(k), str) and self.input.get(k).strip()), "")
            dst = next((self.input.get(k) for k in ("Destination", "destination", "to", "dst", "new_path", "newPath")
                        if isinstance(self.input.get(k), str) and self.input.get(k).strip()), "")
            if src:
                src = src.strip()
                if src not in self.paths:
                    self.paths.append(src)
                self.path_verbs[src] = ("mv-from>" + dst.strip()) if dst else "mv-from"
        # ... and a tool that deletes its files (an MCP server's delete_file, another program's own Delete tool)
        self.path_verb = None
        if self.kind == "edit" and self.tool not in ("Edit", "Write", "MultiEdit", "NotebookEdit") and \
                re.search(r"delete|remove|unlink|trash", own, re.I):
            self.path_verb = "rm"
        if self.kind == "edit" and not self.paths and isinstance(self.input.get("edits"), list):
            for edit in self.input["edits"]:
                if isinstance(edit, dict) and isinstance(edit.get("file_path"), str):
                    self.paths.append(edit["file_path"])
        # one of the host's own file tools whose file comes under a name this table does not hold (or an unlisted
        # Antigravity file/move/delete tool): every text argument whose name holds "file", "path", "dest", "target",
        # or "source"; path_unknown says that none was found
        self.path_unknown = False
        if self.kind == "edit" and not self.paths and (self.tool in spec["tools"] or agent == "antigravity"):
            for key, value in sorted(self.input.items()):
                if isinstance(value, str) and value.strip() and \
                        re.search(r"file|path|dest|target|source", str(key), re.I) and \
                        "\n" not in value and len(value) < 1024:
                    self.paths.append(value.strip())
            self.path_unknown = not self.paths
        # 9.9 (review): a patch tool whose patch names no file the hook can read (another patch format, an argument
        # of another kind) changes files the hook cannot see
        if self.kind == "edit" and not self.paths and re.search(r"patch", self.tool, re.I):
            self.path_unknown = True
        # ... and a shell line that runs apply_patch (Codex: `apply_patch < fix.patch`): the files of a patch
        # written in the line are judged as an edit's; None: the line runs no apply_patch
        # (10.1: the files of such a line's patch are read further down, once the folder it runs in is known)
        self.shell_patch_paths = None
        self.shell_patch_verbs = {}
        # the AgentKit role making the call, where the host names it (Claude: agent_type "uak-code-reviewer")
        role = self.payload.get(spec.get("role_key") or "")
        role_low = role.strip().lower() if isinstance(role, str) else ""
        self.role = role_low if re.match(r"^uak-[a-z0-9][a-z0-9-]*$", role_low) else ""
        self.subagent = any(self.payload.get(k) for k in spec["subagent_keys"])
        self.knows_subagent = bool(spec["subagent_keys"])
        self.conversation_id = str(self.payload.get("conversationId") or "").strip()
        self.root_conversation_id = str(self.payload.get("rootConversationId") or "").strip()
        self.agent_id = str(self.payload.get("agent_id") or self.payload.get("agentId") or "").strip()
        self.child_id = ""
        if agent == "antigravity" and self.root_conversation_id:
            # 10.46: Antigravity App 2.38+ / CLI 1.5.22+ send both conversationId and rootConversationId on every
            # hook call (equal in the Director, distinct in every subagent).
            self.knows_subagent = True
            if self.conversation_id and self.conversation_id != self.root_conversation_id:
                self.subagent = True
                self.child_id = self.conversation_id
        self.actor_id = self.child_id or self.agent_id
        self.actor_label = ""
        self.actor_ephemeral = False
        self.subagent_readonly = False
        self.who = ""
        for key in spec["who_keys"]:
            if isinstance(self.payload.get(key), str) and self.payload[key]:
                val_w = self.payload[key].strip()
                # 10.55 (M31): `claude --agent <custom>` sets agent_type on the main session without agent_id.
                # Only treat a non-uak-* agent_type as a subagent actor when subagent_keys confirm it is a subagent.
                if spec["subagent_keys"] and not self.subagent and key == spec.get("role_key") and not self.role:
                    continue
                self.who = val_w
                break
        if event.startswith("subagent"):        # hosts name the subagent in different fields
            self.who = ""                       # never the run id: the host's unnamed helpers stay unnamed
            for key in SUBAGENT_NAME_KEYS:
                if isinstance(self.payload.get(key), str) and self.payload[key].strip():
                    self.who = self.payload[key].strip()[:80]
                    break
        self.native_ask = bool(spec.get("native_ask"))
        self.answer = spec.get("answer") or spec["format"]      # 9.9: the shape of the answer (Claude's, Goose's ...)
        raw_session = (self.root_conversation_id if agent == "antigravity" else None) or \
            self.payload.get(spec["session_key"])
        raw_s = str(raw_session or "").strip()
        if "/" in raw_s:
            raw_s = raw_s.rsplit("/", 1)[-1] or raw_s
        self.session = re.sub(r"[\r\n\t]", "", raw_s)[:128]
        cwd = self.payload.get(spec["cwd_key"])
        if not cwd and spec.get("cwd_list_key"):        # Antigravity before agy 1.5.4: only workspacePaths
            cwd = self.payload.get(spec["cwd_list_key"])
        if isinstance(cwd, list):
            cwd = cwd[0] if cwd else ""
        self.cwd = str(cwd or "")
        # a shell tool that names the folder its command runs in (Antigravity's run_command: Cwd)
        keys = spec.get("command_cwd_key") or ()
        own = next((self.input[k] for k in ((keys,) if isinstance(keys, str) else keys)
                    if isinstance(self.input.get(k), str) and self.input[k].strip()), None) \
            if self.kind == "shell" else None
        if isinstance(own, str) and own.strip():
            self.cwd = own.strip() if os.path.isabs(own.strip()) or not self.cwd else \
                os.path.join(self.cwd, own.strip())
        # 10.55 (M17): on hosts without native "ask" (Codex, Gemini, Goose, Cursor), parse & strip POSIX,
        # PowerShell ($env:UAK_HUMAN_OK=1; ...), and cmd.exe (set UAK_HUMAN_OK=1 && ...) prefixes BEFORE patch and
        # segment checks so Windows overrides work cleanly and never bypass "deny" or read-only checks.
        self.human_ok = False
        self.human_ok_ps = False
        if self.kind == "shell" and isinstance(self.command, str) and not self.native_ask:
            ok_pfx, stripped_cmd, is_ps_pfx = _strip_human_ok_prefix(self.command)
            if ok_pfx:
                self.human_ok = True
                self.human_ok_ps = is_ps_pfx
                self.command = stripped_cmd
        # 10.1: a shell line that applies a patch (apply_patch, `git apply`, `git am`, `patch`): the patch may be in
        # the line (a here-document) or in a file the line names (`git apply fix.patch`, `patch -p1 < fix.patch`),
        # which is opened and read; its files are judged as an edit's. [] : the patch cannot be read
        if self.kind == "shell" and isinstance(self.command, str):
            is_ps = _is_powershell_call(self)
            if shell_runs_patch(self.command, powershell=is_ps):
                self.shell_patch_paths = []
                for path, verb in shell_patch_targets(self.command, self.cwd, powershell=is_ps):
                    if path not in self.shell_patch_paths:
                        self.shell_patch_paths.append(path)
                    if verb:
                        self.shell_patch_verbs[path] = verb
        self.format = spec["format"]


_HUMAN_OK_POSIX_RX = _rx(r"^\s*UAK_HUMAN_OK=1(?:\s+|;\s*|&&\s*)")
_HUMAN_OK_PS_RX = _rx(r"^\s*\$[Ee][Nn][Vv]:UAK_HUMAN_OK\s*=\s*(?:1|\"1\"|'1')\s*(?:;|&&)\s*")
_HUMAN_OK_CMD_RX = _rx(r"^\s*[Ss][Ee][Tt]\s+(?:UAK_HUMAN_OK=1|\"UAK_HUMAN_OK=1\")\s*(?:&&|&)\s*")


def _strip_human_ok_prefix(command):
    """Return (matched, stripped_command, is_powershell_prefix) for POSIX, PowerShell, or cmd.exe HUMAN_OK prefix."""
    text = str(command or "")
    for rx, is_ps in ((_HUMAN_OK_POSIX_RX, False), (_HUMAN_OK_PS_RX, True), (_HUMAN_OK_CMD_RX, False)):
        m = rx.match(text)
        if m and text[m.end():].strip():
            return True, text[m.end():], is_ps
    return False, text, False


# 9.9 (review): the hosts read these lines with spaces in front too, so the hook does
_PATCH_OP_RX = _rx(r"^[ \t]*\*\*\* (Add File|Update File|Delete File|Move to):[ \t]*(.+?)[ \t]*$", re.M)
# 10.1, the owner: "is there a way to audit it before asking if its a patch whose target files the hook cannot read?"
# A program that applies a patch, at the start of a command: apply_patch, patch, `git apply`, `git am` (not `git
# stash apply`, not `git format-patch`, not a file or an option named "patch")
_SHELL_PATCH_RX = _rx(r"(?:^|[;|&(`\n]|&&|\|\||\b(?:sudo|env|command|time|xargs|nohup)\s)\s*"
                      r"(?P<prog>apply_patch(?:\.exe)?|patch(?:\.exe)?|"
                      r"git(?:\.exe)?(?:\s+-[cC]\s+\S+|\s+--[\w-]+(?:=\S+)?)*\s+(?P<git>apply|am))"
                      r"(?=$|[\s<;|&)])(?P<rest>[^;|&\n]*)")
_PATCH_ONLY_LOOKS_OPTS = frozenset((
    "--check", "--stat", "--numstat", "--summary", "--dry-run", "--show-current-patch",
    "--help", "--version", "--abort", "--skip", "--quit"))
_DIFF_FILE_RX = _rx(r"^(?:(?P<old>---)|(?P<new>\+\+\+)) (?P<path>[^\t\r\n]+)", re.M)
_DIFF_GIT_RX = _rx(r"^diff --git (?:\"?a/(?P<a>.+?)\"?) (?:\"?b/(?P<b>.+?)\"?)[ \t]*$", re.M)
_DIFF_MOVE_RX = _rx(r"^(?P<what>rename from|rename to|copy to|Index:) (?P<path>[^\r\n]+?)[ \t]*$", re.M)
PATCH_FILE_MAX = 4 * 1024 * 1024    # a patch file larger than this is not opened: its targets count as not readable
PATCH_BOUNCE_FILE = "patch-bounces.json"
PATCH_BOUNCES = 2               # times a patch that cannot be read is sent back to the agent before the human is asked
PATCH_BOUNCE_WINDOW = 900.0     # ... counted in this many seconds, per session


def looks_like_patch(text):
    """True for text that holds a patch in a form patch_targets reads."""
    text = str(text or "")
    return bool(_PATCH_OP_RX.search(text) or _DIFF_GIT_RX.search(text) or
                (re.search(r"^--- \S", text, re.M) and re.search(r"^\+\+\+ \S", text, re.M)))


def _diff_name(path):
    """A file name of a diff header as a path: no time stamp, no quotes, no a/ or b/ in front; "" for /dev/null."""
    path = path.split("\t")[0].strip().strip('"')
    if path == "/dev/null":
        return ""
    return path[2:] if path[:2] in ("a/", "b/") else path


def patch_targets(text, strip=None):
    """[(path, verb)] of the files a patch changes, in the forms the hook reads: Codex's and Copilot's envelope
    ("*** Update File: A", "*** Add File:", "*** Delete File:", "*** Move to:") and a diff ("--- a/A" / "+++ b/A",
    "diff --git a/A b/A", "rename from" / "rename to", "Index: A"). verb: "rm" for a file the patch deletes,
    "mv-from>NEW" for one it moves away, else None. strip: how many folders `patch -pN` takes off each name (None:
    the name as written, a/ and b/ taken off)."""
    text = str(text or "")
    out, seen = [], {}

    def add(path, verb=None):
        path = path.strip()
        if strip:
            parts = path.replace("\\", "/").split("/")
            path = "/".join(parts[strip:]) if len(parts) > strip else parts[-1]
        if not path:
            return
        if path in seen:
            if verb and not out[seen[path]][1]:
                out[seen[path]] = (path, verb)
            return
        seen[path] = len(out)
        out.append((path, verb))
    cur_update = None
    for m in _PATCH_OP_RX.finditer(text):
        op, p_arg = m.group(1), m.group(2)
        if op == "Update File":
            cur_update = p_arg
            add(p_arg)
        elif op == "Move to":
            if cur_update:
                add(cur_update, "mv-from>" + p_arg.strip())
            add(p_arg)
            cur_update = None
        else:
            cur_update = None
            add(p_arg, "rm" if op == "Delete File" else None)
    raw = (lambda x: x.split("\t")[0].strip().strip('"')) if strip else _diff_name
    for m in _DIFF_GIT_RX.finditer(text):
        add(("a/" + m.group("a")) if strip else m.group("a"))
        add(("b/" + m.group("b")) if strip else m.group("b"))
    old = None
    for m in _DIFF_FILE_RX.finditer(text):
        name = raw(m.group("path"))
        gone = m.group("path").split("\t")[0].strip() == "/dev/null"
        if m.group("old"):
            old = None if gone else name
            continue
        if gone:                    # "+++ /dev/null": the file before it is deleted
            if old:
                add(old, "rm")
        else:
            if old:
                add(old)
            add(name)
        old = None
    moved = None
    for m in _DIFF_MOVE_RX.finditer(text):
        what, name = m.group("what"), m.group("path").strip().strip('"')
        if what == "rename from":
            moved = name
        elif what == "rename to":
            if moved:
                add(moved, "mv-from>" + name)
            add(name)
            moved = None
        else:
            add(name)
    return out


def _patch_cmd_info(words):
    """If parsed command `words` (program first) applies a patch (`apply_patch`, `patch`, `git apply`, `git am`)
    and does not only inspect/dry-run it, return (kind, git_dir_opt, rest_words); else None."""
    if not words:
        return None
    verb = _plain_verb(words[0])
    if verb in ("apply_patch", "patch"):
        rest = words[1:]
        if any(w.split("=", 1)[0] in _PATCH_ONLY_LOOKS_OPTS or w == "-v" for w in rest):
            return None
        return verb, "", rest
    if verb == "git":
        git_dir = ""
        j = 1
        while j < len(words) and words[j].startswith("-"):
            if words[j] == "-C" and j + 1 < len(words):
                step = words[j + 1]
                git_dir = step if os.path.isabs(step) else os.path.join(git_dir, step)
                j += 2
                continue
            j += 2 if words[j] in _GIT_VALUE_OPTS else 1
        if j < len(words) and words[j].lower() in ("apply", "am"):
            rest = words[j + 1:]
            if any(w.split("=", 1)[0] in _PATCH_ONLY_LOOKS_OPTS for w in rest):
                return None
            return "git-" + words[j].lower(), git_dir, rest
    return None


def shell_runs_patch(command, powershell=False):
    """True when a shell line applies a patch (apply_patch, patch, git apply, git am) and does not only look at
    one (--check, --stat, --dry-run ...). Parsed via shell segments/words so multiline quoted commit messages and
    heredoc bodies whose lines happen to start with `patch` do not trigger false positives."""
    cmd = str(command or "")
    for text in [cmd] + nested_commands(cmd, powershell=powershell):
        for words in line_commands(text, powershell):
            if _patch_cmd_info(words):
                return True
    return False


def shell_patch_targets(command, cwd=None, powershell=False):
    """[(path, verb)] of the files the patch of a shell line changes: from the patch in the line itself (a
    here-document, a quoted text) and from every patch FILE the line names (`git apply fix.patch`, `patch -p1 <
    fix.patch`, `cat fix.patch | apply_patch`), which is opened and read. [] when no patch can be read: it comes
    from another program (`curl ... | git apply`), or its file is not there, too large or no patch. Resolves `cd`,
    `git -C`, `patch -d`, and `--directory=` BEFORE opening patch files on disk."""
    command = str(command or "")
    texts = [command] + nested_commands(command, powershell=powershell)
    cd_prefix = ""
    dir_prefix = ""
    git_c_prefix = ""
    strip = None
    patch_kind = ""
    # First pass: locate the patch command segment, any prior `cd`, and `-p`/`-d`/`--directory`/`-C` options
    for text in texts:
        cur_cd = ""
        found_in_text = False
        for _sep, seg in shell_segments(text, powershell):
            words, _targets, _quoted = _shell_words(seg, powershell)
            rest = _command_words(words)
            if not rest:
                continue
            verb = _plain_verb(rest[0])
            if verb in ("cd", "chdir", "pushd", "set-location", "sl", "push-location"):
                ops = [t for t in rest[1:] if not t.startswith("-")]
                if ops:
                    step = ops[0]
                    cur_cd = step if os.path.isabs(step) else os.path.join(cur_cd, step)
                continue
            info = _patch_cmd_info(rest)
            if info:
                patch_kind, git_c_prefix, p_rest = info
                cd_prefix = cur_cd
                j = 0
                while j < len(p_rest):
                    tok = p_rest[j]
                    if patch_kind == "patch":
                        if tok in ("-p", "--strip") and j + 1 < len(p_rest) and p_rest[j + 1].isdigit():
                            strip = int(p_rest[j + 1])
                            j += 2
                            continue
                        m_p = re.match(r"^(?:-p|--strip=)(\d+)$", tok)
                        if m_p:
                            strip = int(m_p.group(1))
                    if tok in ("-d", "--directory") and j + 1 < len(p_rest):
                        step = p_rest[j + 1]
                        dir_prefix = step if os.path.isabs(step) else os.path.join(dir_prefix, step)
                        j += 2
                        continue
                    if tok.startswith("--directory="):
                        step = tok.split("=", 1)[1]
                        dir_prefix = step if os.path.isabs(step) else os.path.join(dir_prefix, step)
                    elif patch_kind == "patch" and tok.startswith("-d") and len(tok) > 2:
                        step = tok[2:]
                        dir_prefix = step if os.path.isabs(step) else os.path.join(dir_prefix, step)
                    j += 1
                found_in_text = True
                break
        if found_in_text:
            break
    # Combine target directory prefix: cd_prefix -> git_c_prefix -> dir_prefix
    prefix = cd_prefix
    for step in (git_c_prefix, dir_prefix):
        if step:
            prefix = step if os.path.isabs(step) else os.path.join(prefix, step)
    if prefix and re.search(r"[$`%*?]", prefix):
        return []                   # a folder the hook cannot name: the patch counts as one it cannot read
    found = list(patch_targets(command, strip))
    base = cwd if cwd and os.path.isdir(cwd) else os.getcwd()
    # Search patch files in cd_base first, then git -C/prefix base, then original cwd
    search_bases = []
    for pfx in (cd_prefix, os.path.join(cd_prefix, git_c_prefix) if git_c_prefix and not os.path.isabs(git_c_prefix) else git_c_prefix, prefix, ""):
        cand_base = base if not pfx else (pfx if os.path.isabs(pfx) else os.path.join(base, pfx))
        if cand_base not in search_bases and os.path.isdir(cand_base):
            search_bases.append(cand_base)
    if not search_bases:
        search_bases = [base]
    seen_files = set()
    for text in texts:
        try:
            words = shlex.split(text, posix=False)
        except ValueError:
            words = text.split()
        for word in words:
            word = word.strip("\"'").lstrip("<").strip("\"'")
            if not word or word.startswith("-") or len(word) > 1024 or "\n" in word:
                continue
            for sb in search_bases:
                full = word if os.path.isabs(word) else os.path.join(sb, word)
                norm = os.path.normcase(os.path.normpath(full))
                if norm in seen_files:
                    break
                try:
                    if not os.path.isfile(full) or os.path.getsize(full) > PATCH_FILE_MAX:
                        continue
                    seen_files.add(norm)
                    with open(full, "rb") as f:
                        body = f.read(PATCH_FILE_MAX).decode("utf-8", "replace")
                except (OSError, IOError, ValueError):
                    continue
                if looks_like_patch(body):
                    found += patch_targets(body, strip)
                break
    out, seen = [], set()
    for path, verb in found:
        if prefix and not os.path.isabs(path):
            path = os.path.join(prefix, path).replace(os.sep, "/")
            if verb and verb.startswith("mv-from>") and not os.path.isabs(verb[8:]):
                verb = "mv-from>" + os.path.join(prefix, verb[8:]).replace(os.sep, "/")
        if path not in seen:
            seen.add(path)
            out.append((path, verb))
    return out


_ORCHESTRATION_TOOLS = frozenset((
    "define_subagent", "invoke_subagent", "start_subagent", "send_message", "manage_subagents",
    "swarm", "schedule", "run_workflow", "create_trigger", "update_trigger", "delete_trigger",
    "list_triggers", "get_trigger", "save_skill", "update_skill", "delete_skill",
    "list_skills", "lookup_skill", "lookup_skills", "get_skill_resources",
    "agent", "task", "sendmessage", "generate_image", "manage_task", "update_steps", "update_focus",
    "ask_question", "notify_user",
    "spawn_agent", "collaborationspawn_agent", "collaboration_spawn_agent",
    "send_input", "collaborationsend_input", "collaboration_send_input",
    "close_agent", "collaborationclose_agent", "collaboration_close_agent",
    "resume_agent", "collaborationresume_agent", "collaboration_resume_agent",
    "wait_agent", "collaborationwait_agent", "collaboration_wait_agent",
    "update_plan", "request_user_input",
))


def _guess_tool_kind(tool, tool_input, spec):
    name = (tool or "").lower()
    if name in _ORCHESTRATION_TOOLS:
        return "other"
    if any(k in tool_input for k in (spec["command_key"],)) and re.search(r"shell|bash|command|exec|terminal", name):
        return "shell"
    if re.search(r"edit|write|create|patch|replace|notebook", name):
        return "edit"
    # 6.9: moving, renaming, copying and deleting a file change files too (an MCP server's move_file, delete_file),
    # unless the tool's own name begins with looking (list_deleted, get_moves)
    base = re.split(r"__|/|\.", name)[-1]
    if re.search(r"move|rename|copy|delete|remove|unlink|trash", name) and \
            not re.match(r"(?:list|get|read|view|search|find|show|describe|count|query|stat)", base):
        return "edit"
    if re.search(r"read|glob|grep|search|list|view", name):
        return "read"
    if spec["command_key"] in tool_input and not any(k in tool_input for k in spec["path_keys"]):
        return "shell"
    return "other"


def _mcp_looks_write(tool):
    """True when an MCP tool's own name looks like a create/edit/write/delete/move mutator (local or remote)."""
    name = (tool or "").lower()
    if re.search(r"edit|write|create|patch|replace|notebook", name):
        return True
    base = re.split(r"__|/|\.", name)[-1]
    return bool(re.search(r"move|rename|copy|delete|remove|unlink|trash", name) and
                not re.match(r"(?:list|get|read|view|search|find|show|describe|count|query|stat)", base))


def _mcp_looks_local_fs(tool):
    """True when a non-editor MCP tool's name looks like a local filesystem or code writer (not a remote SaaS
    entity mutator like create_issue, update_pr, move_ticket, delete_comment)."""
    own = tool or ""
    fs_verb = bool(re.search(
        r"(?:write|edit|patch|diff|insert|replace|delete|remove|unlink|trash|move|rename|copy|duplicate|"
        r"reformat|format|create_text|create_file|create_dir|update_file|save|touch|mkdir|chmod|chown|symlink|apply_patch)",
        own, re.I))
    fs_noun = bool(re.search(r"(?:file|dir|folder|path|buffer|code|symbol|line|content|text|document)", own, re.I))
    remote_entity = bool(re.search(
        r"(?:pull_request|merge_request|\bpr\b|issue|comment|message|channel|email|mail|thread|ticket|card|"
        r"board|page|event|meeting|calendar|user|member|team|repo|branch|release|workflow|deployment|tab|"
        r"cookie|url|bookmark|note|task|reminder|alert|webhook|navigate|click|tweet)",
        own, re.I))
    return fs_verb and not (remote_entity and not fs_noun)


# ---- read-only roles (code-reviewer, kit-doctor and any role setup made read-only) -----------------------------------
# Where the host names the calling role (Claude Code's agent_type), a read-only role's edit calls, editor-link writers
# and shell commands that change files are denied. This is a seatbelt, not a lock: the shell check reads the command
# text, so a command it cannot see through (a script, a program that writes) is not caught; the host's tool lists
# (disallowedTools) and the role text are the other layers.
READONLY_ROLE_IDS = ("code-reviewer", "kit-doctor")
# 7.96: the Housekeeper (the owner: "a sub agent that can get called by the user to specifically clean up notes,
# memory, etc."): it writes, but only in its own area (PolicyEngine.in_housekeeping), whatever its agent file says
HOUSEKEEPER_ROLE_ID = "housekeeper"
_HOUSEKEEPER_UAK_RX = _rx(_BIN + r"(?:uak|agentkit)(?:\.cmd|\.py)?[\"']?\s+handoff\b.*?(?:--done|--clear-open)\b", re.I)
# the editor link's read-only tools (the bridge's readOnlyHint tools); every other unreal-mcp tool can change the
# editor or the project (ue_run_python, ue_console, ue_graph_import, Epic's call_tool, ...)
READONLY_EDITOR_TOOLS = ("ue_status", "ue_find_assets", "ue_asset_info", "ue_level_actors", "ue_selected",
                         "ue_log_tail", "ue_graph_list", "ue_graph_nodes", "ue_graph_export")
# What an editor-link tool does, for strict delegation (the Director changes nothing in the project, by file or
# through the editor): the tools the Director's own checks use stay open (reading, compiling, tests, logs,
# screenshots), a writer is a project change, and a tool that runs code or a console command is judged by its text.
EDITOR_GATE_TOOLS = ("ue_live_coding_compile", "ue_run_tests", "ue_graph_compile", "ue_graph_screenshot")
EDITOR_CODE_TOOLS = ("ue_run_python", "ue_console")
EDITOR_WRITE_TOOLS = ("ue_graph_import", "ue_graph_edit")
# Epic's MCP: the tools that list and describe (5.8: describe_toolset; 5.9: describe_toolsets, describe_tools), and
# the status tool Epic's proxy adds
EDITOR_META_READ_TOOLS = ("list_toolsets", "describe_toolset", "describe_toolsets", "describe_tools",
                          "unreal_mcp_status")
_TOOL_WORDS_RX = _rx(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
_TOOL_READ_WORDS = frozenset(("get", "list", "find", "search", "describe", "is", "has", "can", "query", "read",
                              "count", "check", "discover", "status", "show", "inspect", "enumerate", "resolve",
                              "does", "are", "validate", "diff", "compare", "info", "exists", "lookup", "grep"))
_TOOL_GATE_WORDS = frozenset(("compile", "recompile", "screenshot", "capture"))
_TOOL_CODE_RX = _rx(r"python|script|console|command|exec", re.I)
# words that say a Python script, a tool script or a console command changes the project, the editor or files
_CODE_WRITE_RX = _rx(
    r"\b(?:set_\w+|save(?!d[/\\])\w*|delete\w*|remove\w*|rename\w*|duplicate\w*|create\w*|spawn\w*|destroy\w*|"
    r"import\w*_(?:asset|assets|task|tasks|file|files)\w*|reimport\w*|add_\w+|new_\w+|modify\w*|"
    r"mark_package_dirty|check_?out\w*|make_\w+|move\w*|replace_\w+|consolidate\w*|fixup\w*|attach\w*|detach\w*|"
    r"paste\w*|apply_\w+|unlink|rmtree|rmdir|mkdir|makedirs|write\w*|system|popen|subprocess|quit|exit|"
    r"request_exit\w*|savepackage|setproperty|setres)\b|\bopen\s*\([^)]*,\s*[\"'][wax+]", re.I)
# ---- what a tool name and a script say they do (strict delegation on the editor link) ---------------------------------
# A tool name is read word by word (CamelCase and snake_case). A name that begins with one of these changes things:
_TOOL_FIRST_WRITE_WORDS = frozenset((
    "set", "add", "new", "make", "apply", "replace", "undo", "redo", "build", "generate", "convert", "update", "edit",
    "toggle", "enable", "disable", "reset", "clear", "insert", "assign", "connect", "disconnect", "wire", "bind",
    "unbind", "register", "unregister", "exit", "quit"))
# version-control verbs, anywhere in a name (the words _CODE_WRITE_RX knows count anywhere too)
_TOOL_VCS_WRITE_WORDS = frozenset(("submit", "revert", "checkout", "checkin"))
# the verbs a name that begins with a read word must not also hold (GetAndDelete, FindAndReplaceReferences,
# GetDeleteCandidates); forms such as "deleted", "created" or "selected" are no verbs (list_deleted_assets is a read)
_TOOL_STRONG_WRITE_WORDS = frozenset((
    "set", "save", "delete", "remove", "rename", "duplicate", "create", "spawn", "destroy", "import", "reimport",
    "add", "modify", "move", "replace", "consolidate", "fixup", "attach", "detach", "paste", "apply", "write",
    "submit", "revert", "checkout", "checkin", "exit", "quit"))
_TOOL_JOIN_WORDS = ("and", "or", "then")
_EFFECT_RANK = {"read": 0, "gate": 1, "unknown": 2, "code": 3, "write": 4}


def tool_name_effect(name, toolset=""):
    """What an editor tool does, read from its name: "read", "gate" (compile, tests, screenshots), "write", "code"
    (it runs a script or a console command: its text decides) or "unknown". A name that joins two actions
    (GetAndDelete, CompileAndSave, GetOrCreateAsset) is as strong as its strongest part; a name that begins with a
    read word but also holds a verb that changes things (CheckOutFile, GetDeleteCandidates) is not a read."""
    last = str(name or "").split(".")[-1]
    words = [w.lower() for w in _TOOL_WORDS_RX.findall(last.replace("_", " ").replace("-", " "))]
    merged, i = [], 0
    while i < len(words):                           # check + out / in: one verb
        if words[i] == "check" and i + 1 < len(words) and words[i + 1] in ("out", "in"):
            merged.append("check" + words[i + 1])
            i += 2
        else:
            merged.append(words[i])
            i += 1
    words = merged
    if not words:
        return "unknown"
    if _TOOL_CODE_RX.search(last):
        return "code"
    if "automationtest" in str(toolset or "").lower().replace("_", "").replace(".", ""):
        return "gate"
    if ("screenshot" in words or "capture" in words) and not any(
            w in _TOOL_STRONG_WRITE_WORDS and w not in ("save", "write", "create") for w in words):
        return "gate"                               # a picture, also when the name says it is saved to a file
    parts, cur = [], []
    for w in words:
        if w in _TOOL_JOIN_WORDS and cur:
            parts.append(cur)
            cur = []
        else:
            cur.append(w)
    if cur:
        parts.append(cur)
    worst = "read"
    for part in parts:
        if part[0] in _TOOL_READ_WORDS:
            effect = "unknown" if any(w in _TOOL_STRONG_WRITE_WORDS for w in part[1:]) else \
                ("gate" if any(w in _TOOL_GATE_WORDS for w in part) else "read")
        elif part[0] in _TOOL_FIRST_WRITE_WORDS or any(w in _TOOL_VCS_WRITE_WORDS for w in part) or \
                _CODE_WRITE_RX.search(" ".join("_".join(part[j:]) for j in range(len(part)))):
            effect = "write"
        elif any(w in _TOOL_GATE_WORDS for w in part):
            effect = "gate"
        else:
            effect = "unknown"
        if _EFFECT_RANK[effect] > _EFFECT_RANK[worst]:
            worst = effect
    return worst


# Python text: a name that changes things counts where it is called (delete_asset(...), also behind a dot) or handed
# on without a call (d = lib.delete_asset), not where it is part of another name or of a text value
# (get_editor_property("movement_mode"), 'Deleted', created_by)
_PY_WRITE_NAMES = (r"set_\w+|save\w*|delete\w*|remove\w*|rename\w*|duplicate\w*|create\w*|spawn\w*|destroy\w*|"
                   r"import\w*_(?:asset|assets|task|tasks|file|files)\w*|reimport\w*|add_\w+|new_\w+|modify\w*|"
                   r"mark_package_dirty|check_?out\w*|check_?in\w*|make_\w+|move\w*|replace_\w+|consolidate\w*|"
                   r"fixup\w*|attach\w*|detach\w*|paste\w*|apply_\w+|unlink|rmtree|rmdir|mkdir|makedirs|write\w*|"
                   r"system|popen|quit\w*|exit|request_exit\w*|copy_\w+|copyfile\w*|copytree|copy2|revert\w*|"
                   r"submit\w*|sync_\w+|load_level\w*|open_level\w*|new_level\w*|load_map\w*|open_map\w*|"
                   r"execute_console_command\w*|execute_python\w*|exec|eval|setattr|delattr|__import__|"
                   r"import_module|startfile|kill\w*|call_method\w*|call_function\w*|"
                   # the first words tool_name_effect counts as writers, where a called name begins with them
                   r"update_\w+|connect_\w+|disconnect_\w+|clear_\w+|build_\w+|generate_\w+|regenerate\w*|"
                   r"enable_\w+|disable_\w+|reset_\w+|insert_\w+|assign_\w+|bind_\w+|unbind_\w+|"
                   r"register_\w+|unregister_\w+|toggle_\w+|reparent\w*|merge_\w+|fill_\w+|mark_\w+|"
                   r"reload_\w+|post_edit_change\w*|convert_(?:actor|mesh|brush)\w*")
_PY_WRITE_CALL_RX = _rx(r"(?<![\w])(?:%s)\s*\(" % _PY_WRITE_NAMES, re.I)
_PY_WRITE_REF_RX = _rx(
    r"\.(?:set|save|delete|remove|rename|duplicate|create|spawn|destroy|import|reimport|add|modify|move|replace|"
    r"consolidate|fixup|attach|detach|paste|apply|check_?out|check_?in|revert|submit|write|unlink|rmtree|rmdir|"
    r"mkdir|makedirs|system|popen|copyfile|copytree|copy2|kill)(?:_[a-z0-9_]+)?\b(?![ \t]*\()")
_PY_WRITE_MODULE_RX = _rx(
    r"(?<![\w.])(?:shutil|subprocess|ctypes|importlib)\b|"
    r"(?<![\w.])os\.(?:replace|rename|renames|remove|removedirs|unlink|rmdir|mkdir|makedirs|system|popen|chmod|"
    r"chown|truncate|symlink|link|startfile|kill|exec\w*|spawn\w*|putenv)\b|"
    r"\bopen\s*\([^)]*,\s*[\"'][wax+]|\bopen\s*\([^)]*\bmode\s*=\s*[\"'][wax+]|\.open\s*\(\s*[\"'][wax+]")
# a writing name given as text where Python looks a member up by its name: x.__dict__["delete_asset"],
# vars(x)["delete_asset"], operator.attrgetter("delete_asset"), methodcaller("save_asset", ...),
# x.__getattribute__("delete_asset")
_PY_WRITE_TEXT_RX = _rx(
    r"(?:__dict__\s*\[|vars\s*\([^()]*\)\s*\[|attrgetter\s*\(|methodcaller\s*\(|__getattribute__\s*\(|"
    r"__getattr__\s*\()\s*([\"'])(?:[\w.]*\.)?(?:%s)\1" % _PY_WRITE_NAMES, re.I)
_PY_GETATTR_RX = _rx(r"(?<![\w])getattr\s*\(")
_PY_GETATTR_NAME_RX = _rx(r"\s*[^,()]+(?:\([^()]*\))?\s*,\s*([\"'])(\w*)\1\s*[,)]")
_PY_NAME_VALUE_RX = _rx(r"([\"'])([A-Za-z_][\w.]*)\1")


def script_changes(code):
    """True when the text of an editor Python script (or a tool script) names a change to the project, the editor or
    files, or runs text the hook cannot see: a call of a writing name, a writing name handed on, file modules
    (shutil, subprocess, os.remove ...), open() for writing, exec / eval / __import__, getattr with a name that is
    not written out or is a writing one, a writing name looked up as text (__dict__["delete_asset"], attrgetter,
    methodcaller), and, in a tool script, a tool name that is a writer
    (call_tool('ObjectTools.set_properties'))."""
    code = str(code or "")
    if _PY_WRITE_CALL_RX.search(code) or _PY_WRITE_REF_RX.search(code) or _PY_WRITE_MODULE_RX.search(code) or \
            _PY_WRITE_TEXT_RX.search(code):
        return True
    for m in _PY_GETATTR_RX.finditer(code):
        named = _PY_GETATTR_NAME_RX.match(code, m.end())
        if not named or re.match(r"^(?:%s)$" % _PY_WRITE_NAMES, named.group(2), re.I):
            return True
    if re.search(r"(?<![\w])call_tool\s*\(|\btool_name\b|\btoolset_name\b", code):
        for m in _PY_NAME_VALUE_RX.finditer(code):
            if tool_name_effect(m.group(2)) in ("write", "code"):
                return True
    return False


def console_changes(command):
    """True when the text of an editor console command names a change (obj savepackage, quit, a set or delete)."""
    return bool(_CODE_WRITE_RX.search(str(command or "")))


def text_values(value, depth=0):
    """Every text inside a tool input (objects and lists walked, six levels deep), as a list."""
    if isinstance(value, str):
        return [value]
    if depth >= 6:
        return []
    if isinstance(value, dict):
        return [t for v in value.values() for t in text_values(v, depth + 1)]
    if isinstance(value, (list, tuple)):
        return [t for v in value for t in text_values(v, depth + 1)]
    return []


def uak_editor_code(words):
    """("py", CODE), ("console", COMMAND), ("proxy", ""), or ("save", DESC) when one command (its words, the program
    first) hands uak editor Python, a console command, mcp-proxy, or an editor save/keep command (`uak save`,
    `uak editor close|restart --save`, `uak graph-selftest --keep`) on the command line, also behind interpreters or
    wrappers; else None."""
    if not words:
        return None
    # the launcher may be the program itself or stand behind others: an interpreter (python3 -X utf8 .../uak.py), a
    # wrapper (timeout 60, nice -n 10, stdbuf -oL, sudo -u me, xvfb-run ...). A command whose words are text or a
    # search pattern (grep, echo, git commit -m ...) is no call of it.
    first = _program_name(words[0])
    at = 0 if first in _UAK_ALL_PROGRAMS else -1
    if at < 0 and first not in _MENTION_COMMANDS and first not in _TEXT_COMMANDS:
        at = next((j for j, x in enumerate(words) if j and not x.startswith("-") and
                   _program_name(x) in _UAK_ALL_PROGRAMS), -1)
    if at < 0:
        return None
    args = list(words[at + 1:])
    lead_opts = []
    while args and args[0].startswith("-"):         # uak's own options before the command (--json, --dry-run)
        lead_opts.append(args.pop(0).lower())
    if not args:
        return None
    sub, rest = args[0].lower(), args[1:]
    rest_low = [x.lower() for x in rest]
    has_dry = "--dry-run" in lead_opts or "--dry-run" in rest_low
    if sub == "console":
        return "console", " ".join(rest)
    if sub == "mcp-proxy":
        return "proxy", ""
    if not has_dry:
        if sub == "save":
            return "save", "uak save"
        if sub == "editor" and rest_low[:1] in (["close"], ["restart"]) and "--save" in rest_low:
            return "save", "uak editor %s --save" % rest_low[0]
        if sub == "graph-selftest" and "--keep" in rest_low:
            return "save", "uak graph-selftest --keep"
    if sub == "py":
        for j, x in enumerate(rest):
            if x == "-c" and j + 1 < len(rest):
                return "py", rest[j + 1]
            if x.startswith("-c") and len(x) > 2 and not x.startswith("--"):
                return "py", x[2:]
    return None


def uak_guarded_commands(words):
    """Frozenset of guarded `uak` action tags invoked by tokenized command `words`:
    'rules-accept', 'restore-task', 'backup-keep', 'clear-log', 'clear-history', 'handoff-clear'.
    Non-executing mention/text commands (`echo`, `rg`, `git commit -m`) return an empty frozenset."""
    if not words:
        return frozenset()
    first = _program_name(words[0])
    at = 0 if first in _UAK_ALL_PROGRAMS else -1
    if at < 0 and first not in _MENTION_COMMANDS and first not in _TEXT_COMMANDS:
        at = next((j for j, x in enumerate(words) if j and not x.startswith("-") and
                   _program_name(x) in _UAK_ALL_PROGRAMS), -1)
    if at < 0:
        return frozenset()
    args = list(words[at + 1:])
    lead = []
    while args and args[0].startswith("-"):
        lead.append(args.pop(0).lower())
    if not args:
        return frozenset()
    sub = args[0].lower()
    sub_args = [a.lower() for a in args[1:]]
    flags = set(lead) | set(a.split("=", 1)[0] for a in sub_args if a.startswith("-"))
    tags = set()
    if sub == "rules" and ("--accept" in flags or "--seal" in flags):
        tags.add("rules-accept")
    if sub == "backup":
        if "--restore" in flags and "--task" in flags and "--dry-run" not in flags:
            tags.add("restore-task")
        if "--keep" in flags:
            tags.add("backup-keep")
    if sub == "touched" and "--clear" in flags:
        tags.add("clear-log")
    if sub == "overlay" and ("--clear-history" in flags or "--delete-task" in flags):
        tags.add("clear-history")
    if sub == "handoff" and ("--done" in flags or "--clear-open" in flags):
        tags.add("handoff-clear")
    return frozenset(tags)


# The same call read from the raw text of one command, as the first build of 6.0 read it: the launcher's name, then
# `py ... -c` or `console`. Kept as a second test beside the word reader (the check asks when either one fits), for
# a spelling the words do not show: the code held in a variable that a here-document fills, a wrapper nobody listed.
_UAK_EDITOR_TEXT_RX = _rx(r"(?:^|(?<=[\s;&|(/\\\"'`]))uak(?:\.cmd|\.py)?[\"']?\s+(?:-\S+\s+){0,16}"
                                 r"(py\s+(?:\S+\s+){0,40}?-c\b|console\b)", re.I)
_LOOPBACK_HOST_RX = _rx(r"(?<![\w.])(?:127\.\d{1,3}\.\d{1,3}\.\d{1,3}|localhost|::1|0\.0\.0\.0)(?![\w.])", re.I)
_LOOPBACK_PORT_RX = _rx(r"(?:127\.\d{1,3}\.\d{1,3}\.\d{1,3}|localhost|\[::1\]|0\.0\.0\.0):(\d{1,5})(?!\d)", re.I)
# commands that change which MCP servers an agent can call: Epic's proxy installer, and the agents' own `mcp add`.
# They are judged word by word, command by command (line_commands): the program may come with a path, in quotes, with
# .exe or .cmd, behind npx or a variable the line sets, with options before `mcp`; and a line that only mentions the
# words (grep "claude mcp add", git log --grep=..., echo, a commit message, a here-document) is not that command.
MCP_PROXY_INSTALL = "Epic's MCP proxy install or uninstall (it rewrites the agent's MCP config)"
MCP_SERVERS_CHANGE = "a change to the agent's MCP servers"
_AGENT_CLIS = frozenset(("claude", "claude-code", "codex", "gemini", "gemini-cli", "cursor-agent", "copilot",
                         "opencode", "amp", "agy", "antigravity", "droid", "kiro-cli", "kiro", "auggie", "goose",
                         "cline", "qwen"))
_PACKAGE_RUNNERS = frozenset(("npx", "bunx", "pnpx", "pnpm", "yarn", "npm", "bun", "uvx", "pipx"))
_MCP_CHANGE_RX = _rx(r"^(?:add\S*|remove|rm|import\S*|enable|disable)$", re.I)
# commands whose words are text, a search pattern or a message, never a program to run
_TEXT_COMMANDS = frozenset(("git", "p4", "cm", "man", "help", "get-help", "type", "write-error", "write-warning",
                            "write-verbose", "set-content", "add-content", "out-file", "tee", "tee-object"))


def _program_name(word):
    """A program word as the checks compare it: its file name, lower case, without .exe, .cmd, .bat, .ps1, .sh or
    .js, and for an npm package its last part without the version (@anthropic-ai/claude-code@latest -> claude-code)."""
    name = _plain_verb(word.strip("`"))
    if name.startswith("@") or "@" in name[1:]:
        name = name.split("@")[0] if not name.startswith("@") else name
    for ext in (".cmd", ".bat", ".ps1", ".sh", ".js", ".mjs", ".cjs"):
        if name.endswith(ext):
            name = name[:-len(ext)]
    return name


def mcp_config_words(words):
    """What one command (its words, the program first) does to the agents' MCP servers: MCP_PROXY_INSTALL,
    MCP_SERVERS_CHANGE or ""."""
    if not words:
        return ""
    low = [w.lower() for w in words]
    if words[0].startswith("`"):                    # `which claude` mcp add ...: the program is what a command prints
        end = next((k for k, w in enumerate(words) if w.endswith("`") and (k or len(w) > 1)), None)
        after = words[end + 1:] if end is not None else []
        if len(after) > 1 and after[0].lower() == "mcp" and _MCP_CHANGE_RX.match(after[1]):
            return MCP_SERVERS_CHANGE
    first = _program_name(words[0])
    if first in _READONLY_VERBS or first in _TEXT_COMMANDS:
        return ""                                   # grep "unreal_mcp_proxy install", echo run: claude mcp add ...
    for i, w in enumerate(words):
        name = _program_name(w)
        # Epic's proxy: the program itself, or behind a wrapper (python, wine, timeout, ...)
        if name == EDITOR_PROXY_PROGRAM and any(x in ("install", "uninstall") for x in low[i + 1:]):
            return MCP_PROXY_INSTALL
        # an agent's own command line: claude [options] mcp add|remove|import ..., also as an npm package behind npx
        if name in _AGENT_CLIS or (i > 0 and first in _PACKAGE_RUNNERS and
                                   any(name == a or name.endswith(("/" + a, "-" + a)) or name.startswith(a + "-")
                                       for a in _AGENT_CLIS)):
            j = i + 1
            while j < len(words) and low[j] != "mcp" and (words[j].startswith("-") or words[j - 1].startswith("-")):
                j += 1
            if j < len(words) and low[j] == "mcp":
                j += 1
                while j < len(words) and words[j].startswith("-"):
                    j += 1
                if j < len(words) and _MCP_CHANGE_RX.match(words[j]):
                    return MCP_SERVERS_CHANGE
    # a program the hook cannot name ($TOOL mcp add ..., or $(which claude) mcp add ..., which leaves `mcp add ...`
    # as a command of its own): the words say enough
    if (_VAR_REF_RX.match(words[0]) or words[0].startswith("$(")) and len(words) > 2 and low[1] == "mcp" and \
            _MCP_CHANGE_RX.match(words[2]):
        return MCP_SERVERS_CHANGE               # "$(which claude)" mcp add ...: one quoted word, the same program
    if low[0] == "mcp" and len(words) > 1 and _MCP_CHANGE_RX.match(words[1]):
        return MCP_SERVERS_CHANGE
    # node /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js mcp add ...
    if first in ("node", "bun", "deno") and len(words) > 3:
        script = next((j for j, w in enumerate(words[1:], 1) if not w.startswith("-")), None)
        if script is not None and re.search(r"[\\/](?:%s)[\\/]" % "|".join(sorted(_AGENT_CLIS)), words[script],
                                            re.I) and low[script + 1:script + 2] == ["mcp"] and \
                any(_MCP_CHANGE_RX.match(w) for w in words[script + 2:script + 3]):
            return MCP_SERVERS_CHANGE
    return ""


def mcp_config_command(texts, powershell=False):
    """What a shell line does to the agents' MCP servers (mcp_config_words of the first command that changes them;
    `texts`: the line and the commands nested in it), or ""."""
    for text in texts:
        for words in line_commands(text, powershell):
            name = mcp_config_words(words)
            if name:
                return name
    return ""
# commands that only read (lower case, without .exe); some have options that write, checked in _readonly_segment
_READONLY_VERBS = frozenset((
    "cat", "type", "head", "tail", "less", "more", "grep", "egrep", "fgrep", "rg", "findstr", "select-string", "sls",
    "get-content", "gc", "ls", "dir", "get-childitem", "gci", "wc", "uniq", "diff", "cmp", "fc", "file", "stat", "pwd",
    "cd", "chdir", "set-location", "sl", "pushd", "popd", "push-location", "pop-location", "get-location", "gl",
    "echo", "printf", "write-output", "write-host", "which", "where", "get-command", "gcm", "test-path",
    "resolve-path", "rvpa", "get-item", "gi", "get-itemproperty", "gp", "measure-object", "measure", "select-object",
    "select", "format-list", "fl", "format-table", "ft", "format-wide", "fw", "out-string", "out-host", "out-null",
    "sort-object", "sort", "group-object", "group", "where-object", "?", "convertfrom-json", "convertto-json", "jq",
    "basename", "dirname", "realpath", "readlink", "du", "df", "date", "get-date", "true", "false", "test", "[",
    "tree", "hexdump", "xxd", "od", "strings", "md5sum", "sha1sum", "sha256sum", "cksum", "get-filehash", "column",
    "cut", "tr", "nl", "rev", "tac", "paste", "comm", "join", "sed", "find", "whoami", "hostname", "uname",
    "printenv", "ps", "get-process", "tasklist"))
_GIT_READ = frozenset(("status", "diff", "log", "show", "blame", "annotate", "ls-files", "ls-tree", "rev-parse",
                       "rev-list", "describe", "grep", "shortlog", "cat-file", "check-ignore", "check-attr",
                       "merge-base", "name-rev", "show-ref", "for-each-ref", "whatchanged", "count-objects", "help",
                       "version", "diff-tree", "diff-files", "diff-index", "var", "cherry", "range-diff",
                       "--version", "--help"))
_GIT_WRITE = frozenset(("add", "commit", "checkout", "switch", "merge", "rebase", "reset", "push", "pull", "fetch",
                        "cherry-pick", "revert", "apply", "am", "clean", "rm", "mv", "restore", "init", "clone", "gc",
                        "prune", "filter-branch", "filter-repo", "update-index", "update-ref", "symbolic-ref",
                        "replace", "stash", "tag", "branch", "notes", "config", "remote", "worktree", "submodule",
                        "reflog", "sparse-checkout", "bisect", "lfs", "commit-tree", "write-tree", "read-tree"))
_GIT_VALUE_OPTS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix",
                   "--attr-source", "--config-env")
# every word git takes as a command (its own, and the usual add-ons): what stands there is no option's value
_GIT_KNOWN = _GIT_READ | _GIT_WRITE | frozenset((
    "ls-remote", "archive", "bundle", "fsck", "format-patch", "difftool", "mergetool", "maintenance", "repack",
    "pack-refs", "svn", "flow", "gui", "citool", "send-email", "request-pull", "subtree", "stage", "credential",
    "instaweb", "daemon", "verify-commit", "verify-tag", "mktag", "hash-object", "ls-tree", "unpack-objects",
    "index-pack", "fast-import", "fast-export", "p4", "cvsimport", "town", "absorb", "extras", "crypt", "annex"))
_P4_READ = frozenset(("opened", "diff", "diff2", "describe", "fstat", "files", "changes", "changelists", "info",
                      "where", "have", "filelog", "print", "annotate", "dirs", "clients", "workspaces", "users",
                      "help", "status", "interchanges", "labels", "streams", "counters", "depots", "groups", "jobs",
                      "fixes", "sizes", "tickets", "cstat", "-V"))
_P4_SPEC = frozenset(("change", "changelist", "client", "workspace", "user", "stream", "label", "branch", "job",
                      "spec", "group", "depot"))           # read with -o only
_P4_WRITE = frozenset(("edit", "add", "delete", "submit", "revert", "shelve", "unshelve", "sync", "integrate",
                       "integ", "merge", "resolve", "lock", "unlock", "move", "rename", "copy", "reopen", "obliterate",
                       "reconcile", "login", "logout", "passwd", "tag", "labelsync", "flush", "clean", "undo",
                       "populate", "switch", "attribute", "retype", "set", "unload", "reload", "archive", "restore",
                       "fix", "trust", "prune", "update")) | _P4_SPEC
_P4_VALUE_OPTS = ("-c", "-p", "-u", "-C", "-H", "-P", "-d", "-L", "-r", "-v", "-x", "-z", "-Q")
# 7.1: a version control command that stands first in a command is asked about unless it is known to be harmless
# (the bug check of 7.0 kept finding verbs nobody had listed: p4 populate, cm merge, git svn dcommit). The lists
# below are the harmless ones; behind other words (quoted text, a wrapper) only the listed dangerous verbs count,
# because there the word may be anything ("fix cm crash" in a commit message).
_VCS_UNKNOWN = "a version control command AgentKit does not know to be harmless (`%s`)"
_GIT_SAFE = _GIT_READ | frozenset((
    "add", "commit", "checkout", "switch", "merge", "reset", "pull", "fetch", "cherry-pick", "revert", "apply", "am",
    "mv", "init", "clone", "gc", "update-index", "stash", "tag", "branch", "notes", "config", "remote", "worktree",
    "submodule", "reflog", "sparse-checkout", "bisect", "lfs", "ls-remote", "archive", "bundle", "fsck",
    "format-patch", "difftool", "mergetool", "maintenance", "stage", "verify-commit", "verify-tag", "hash-object",
    "svn", "subtree", "flow", "p4", "checkout-index"))
_GIT_ASK = frozenset(("push", "clean", "restore", "rebase", "rm", "filter-branch", "filter-repo"))
_P4_SAFE = _P4_READ | frozenset(("edit", "add", "change", "changelist", "reopen", "login", "logout", "set", "client",
                                 "workspace", "user", "label", "branch", "stream", "job", "fix", "tag", "passwd",
                                 "aliases", "ignores", "-h", "-?"))
_P4_ASK = frozenset(("submit", "shelve", "unshelve", "revert", "sync", "delete", "obliterate", "move", "rename",
                     "integrate", "integ", "merge", "resolve", "unlock", "lock", "populate", "push", "unsubmit",
                     "resubmit", "clean", "undo", "copy", "flush", "update", "reconcile", "rec"))
_CM_SAFE = frozenset((
    "status", "diff", "log", "history", "hist", "find", "ls", "dir", "cat", "getfile", "wi", "whoami", "version",
    "help", "add", "checkout", "co", "update", "upd", "switch", "stb", "switchtobranch", "annotate", "blame",
    "fileinfo", "gwp", "getworkspacefrompath", "li", "location", "cc", "checkconnection", "ss", "showselector",
    "showfindobjects", "lrep", "mkbranch", "mkbr", "mklabel", "mklb", "listlocks", "pull", "--version", "--help"))
_CM_ASK = frozenset(("checkin", "ci", "undo", "revert", "unco", "undocheckout", "rm", "remove", "move", "mv", "shelve",
                     "shelveset", "undochange", "unc", "push", "replicate", "sync", "cherrypick"))
_CM_OBJECTS = frozenset(("branch", "br", "changeset", "cs", "repository", "repo", "label", "lb", "workspace", "wk",
                         "attribute", "att", "trigger", "tr", "lock"))
_CM_OBJECT_ASK = frozenset(("delete", "rm", "remove", "rename", "move", "mv", "edit", "editcomment", "apply", "unlock"))
_GH_SAFE_VERBS = frozenset(("view", "list", "ls", "status", "diff", "checks", "checkout", "clone", "search", "browse",
                            "watch", "download", "get", "help", "--help", "-h"))
_GH_SAFE_GROUPS = frozenset(("search", "status", "browse", "help", "version", "--version", "--help", "completion"))
_CM_READ = frozenset(("status", "diff", "log", "history", "find", "ls", "checkconnection", "whoami",
                      "workspaceinfo", "wi", "version", "help", "annotate", "blame", "cat", "getstatus",
                      "showselector", "lrep", "listrepositories", "lwk", "listworkspaces", "showcommands",
                      "getconfig", "fileinfo"))
_CM_WRITE = frozenset(("checkin", "ci", "checkout", "co", "undo", "revert", "unco", "undocheckout", "add", "rm",
                       "remove", "move", "mv", "update", "upd", "switch", "merge", "shelve", "shelveset", "label",
                       "mkbranch", "mklabel", "partial", "apply", "lock", "unlock", "setselector"))
_UAK_READ = frozenset(("doctor", "info", "status", "logs", "impact", "build", "test", "check", "jobs", "pystub", "tidy", "help",
                       "--version", "--help", "-h", "now"))
_UAK_NAMES = ("uak", "uak.cmd", "uak.py")
_UAK_PROGRAMS = ("uak", "uak.py")           # the same as _program_name gives them (it drops .cmd, not .py)
_UAK_ALL_PROGRAMS = frozenset(("uak", "uak.py", "uak_main", "uak_main.py", "uak_start", "uak_start.py", "agentkit"))
# commands whose words are text to show or to search for, never a program to run (find, sed and xargs are not among
# them: find -exec and xargs run their words)
_MENTION_COMMANDS = frozenset(("echo", "printf", "grep", "egrep", "fgrep", "rg", "findstr", "select-string", "sls",
                               "write-output", "write-host", "cat", "head", "tail", "less", "more", "ls", "dir"))
_INTERPRETERS = ("sh", "bash", "python", "python3", "py", "pythonw")


def _readonly_git(args):
    i = 0
    while i < len(args) and args[i].startswith("-") and args[i] not in ("--version", "--help"):
        if args[i] == "-c" or args[i].startswith("--exec-path") or args[i].startswith("--config-env"):
            return "ask", "`git %s` sets configuration that can run a program (a pager, a hook, fsmonitor)" % args[i]
        i += 2 if args[i] in _GIT_VALUE_OPTS else 1
    if i >= len(args):
        return None
    sub, rest = args[i].lower(), args[i + 1:]
    flags = set(rest)
    positional = [x for x in rest if not x.startswith("-")]
    if any(x == "--output" or x.startswith("--output=") for x in rest):
        return "deny", "`git %s --output` writes a file" % sub
    if sub == "grep" and any(x == "-O" or x.startswith(("-O", "--open-files-in-pager")) for x in rest):
        return "deny", "`git grep -O` runs a program on the files it finds"
    if sub in _GIT_READ:
        return None
    read_variant = (
        (sub == "branch" and not positional and not flags & {"-d", "-D", "--delete", "-m", "-M", "--move", "-c", "-C",
                                                               "--copy", "-f", "--force", "-u", "--set-upstream-to",
                                                               "--unset-upstream", "--edit-description"}) or
        (sub == "tag" and (not positional or flags & {"-l", "--list"}) and
         not flags & {"-d", "--delete", "-a", "-s", "-f", "-m", "-F", "-u"}) or
        (sub == "stash" and rest[:1] in (["list"], ["show"])) or
        (sub == "remote" and (not rest or rest[0] in ("-v", "show", "get-url"))) or
        (sub == "config" and bool(flags & {"--get", "--get-all", "--get-regexp", "--list", "-l"})) or
        (sub == "reflog" and (not positional or positional[0] == "show")) or
        (sub == "worktree" and rest[:1] == ["list"]) or
        (sub == "notes" and rest[:1] in (["list"], ["show"])) or
        (sub == "submodule" and rest[:1] == ["status"]))
    if read_variant:
        return None
    if sub in _GIT_WRITE:
        return "deny", "`git %s` changes the repository or the working tree" % sub
    return "ask", "`git %s` is not on the read-only list" % sub


def _readonly_p4(args):
    i = 0
    while i < len(args) and args[i].startswith("-") and args[i] != "-V":
        i += 2 if args[i] in _P4_VALUE_OPTS else 1
    if i >= len(args):
        return None
    sub, rest = args[i].lower() if args[i] != "-V" else "-V", args[i + 1:]
    if sub == "print" and "-o" in rest:
        return "deny", "`p4 print -o` writes a file"
    if sub in _P4_READ:
        return None
    if (sub in _P4_SPEC and "-o" in rest) or (sub == "login" and "-s" in rest) or \
            (sub == "reconcile" and "-n" in rest) or (sub == "set" and not any("=" in x for x in rest)):
        return None
    if sub in _P4_WRITE:
        return "deny", "`p4 %s` changes the depot, the workspace or a changelist" % sub
    return "ask", "`p4 %s` is not on the read-only list" % sub


def _readonly_cm(args):
    positional = [x for x in args if not x.startswith("-")]
    if not positional:
        return None
    sub = positional[0].lower()
    if sub in _CM_READ:
        return None
    if sub in _CM_WRITE:
        return "deny", "`cm %s` changes the repository or the workspace" % sub
    return "ask", "`cm %s` is not on the read-only list" % sub


def _readonly_uak(args):
    rest = [x for x in args if x not in ("--json", "--dry-run")]
    if not rest:
        return None
    sub, more = rest[0].lower(), rest[1:]
    flags = set(more)
    if sub in _UAK_READ:
        return None
    if sub == "touched" and not flags & {"--clear", "--new-task"}:
        return None
    if sub == "backup" and "--list" in flags and "--restore" not in flags:
        return None
    if sub == "problems" and "--show" in flags and not any(x.startswith("--add") for x in more):
        return None
    if sub == "report" and flags & {"--show", "--facts"}:
        return None             # 7.8: the task's report, only read
    if sub == "rules" and not flags & {"--accept", "--seal"}:
        return None             # 10.3: the project's rules, only read
    if sub == "cl" and not [x for x in more if not x.startswith("-")] and not flags & {"--new", "--reopen"}:
        return None
    if sub == "editor" and more[:1] == ["popups"] and "--screenshot" not in flags:
        return None
    return "deny", "`uak %s` changes the project, the editor or AgentKit's state" % sub


def editor_popup_destructive_words(words):
    """Describe a destructive `uak editor popup` shell command (`--allow-destructive` or a destructive `--click`
    button label), or "" when safe or not a popup command."""
    if not words:
        return ""
    w = [x.strip("\"'") for x in words if x.strip("\"'")]
    if not w:
        return ""
    prog = _program_name(w[0])
    args = w[1:]
    if prog in _INTERPRETERS + ("cmd", "pwsh", "powershell", "env", "timeout"):
        inner = next((i for i, a in enumerate(args) if not a.startswith("-") and a.lower() != "utf8"
                      and _program_name(a) in _UAK_PROGRAMS), None)
        if inner is None:
            return ""
        prog, args = "uak", args[inner + 1:]
    if prog not in _UAK_PROGRAMS:
        return ""
    pos = [a for a in args if a not in ("--json", "--dry-run")]
    if len(pos) < 2 or pos[0].lower() != "editor" or pos[1].lower() != "popup":
        return ""
    rest = pos[2:]
    for i, tok in enumerate(rest):
        low = tok.lower()
        if low == "--allow-destructive":
            return "--allow-destructive"
        if low == "--click" and i + 1 < len(rest):
            lbl = rest[i + 1]
            if _DESTRUCTIVE_POPUP_BUTTON_RX.search(lbl):
                return "--click '%s'" % lbl
        elif low.startswith("--click="):
            lbl = tok.split("=", 1)[1]
            if _DESTRUCTIVE_POPUP_BUTTON_RX.search(lbl):
                return "--click '%s'" % lbl
    return ""


def _sed_writes(script):
    """True when a sed script has a command that writes a file or runs one: w, W or e, or an s command with the w or e
    flag. A script this small parser cannot follow counts as writing."""
    i, n = 0, len(script)
    try:
        while i < n:
            while i < n and script[i] in " \t\n;":
                i += 1
            if i >= n:
                return False
            for _part in range(2):                          # up to two addresses: 1, $, /re/, \cREc, first~step
                if script[i] == "/" or script[i] == "\\":
                    delim = script[i + 1] if script[i] == "\\" else "/"
                    i += 2 if script[i] == "\\" else 1
                    while script[i] != delim:
                        i += 2 if script[i] == "\\" else 1
                    i += 1
                    while i < n and script[i] in "IM":
                        i += 1
                else:
                    while i < n and (script[i].isdigit() or script[i] in "$~+"):
                        i += 1
                while i < n and script[i] in " \t":
                    i += 1
                if i < n and script[i] == ",":
                    i += 1
                    while i < n and script[i] in " \t":
                        i += 1
                    continue
                break
            while i < n and script[i] in " \t!":
                i += 1
            if i >= n:
                return False
            c = script[i]
            i += 1
            if c in "wWe":
                return True
            if c in "{}":
                continue
            if c == "s" or c == "y":
                delim = script[i]
                i += 1
                for _part in range(2):
                    while script[i] != delim:
                        i += 2 if script[i] == "\\" else 1
                    i += 1
                if c == "s":
                    start = i
                    while i < n and script[i] not in ";\n}":
                        i += 1
                    flags = script[start:i]
                    if re.search(r"[we]", flags.split(" ", 1)[0] if flags.strip() else ""):
                        return True
                    if re.match(r"^[0-9gpiImM]*\s*[we]", flags):
                        return True
                continue
            # every other command runs to the end of the command (a, i, c, b, t, r, q, labels and the one-letter ones)
            while i < n and script[i] not in ";\n}":
                i += 1
        return False
    except IndexError:
        return True


def _sed_parts(args):
    """(edits in place, scripts, files, has a script file) of the arguments of one sed call. sed takes its one-letter
    options bundled in one word, so `-i` may stand behind others (-Ei, -ri, -ni, -zi, -si, -Ei.bak: what follows the
    i is the backup suffix) and -e, -f and -l take the rest of their word or the next word as their value (in
    `-ne s/i/x/` the i belongs to the script). Long options may be shortened (--in-place, --in-pl, --expr=...).
    BSD sed's -I counts as in place too. Without -e or -f the first plain word is the script."""
    in_place, scripts, files, script_file = False, [], [], False
    i, options = 0, True
    while i < len(args):
        a = args[i]
        i += 1
        if options and a == "--":
            options = False
        elif options and a.startswith("--"):
            name, eq, value = a.partition("=")
            if len(name) >= 4 and "--in-place".startswith(name):
                in_place = True
            elif len(name) >= 3 and "--expression".startswith(name):
                if not eq and i < len(args):
                    value = args[i]
                    i += 1
                scripts.append(value)
            elif len(name) >= 4 and "--file".startswith(name):
                script_file = True
                i += 0 if eq else 1
            elif len(name) >= 3 and "--line-length".startswith(name) and not eq:
                i += 1
        elif options and len(a) > 1 and a[0] == "-":
            for j in range(1, len(a)):
                if a[j] in "iI":
                    in_place = True
                    break
                if a[j] in "efl":
                    value = a[j + 1:]
                    if not value and i < len(args):
                        value = args[i]
                        i += 1
                    if a[j] == "e":
                        scripts.append(value)
                    script_file = script_file or a[j] == "f"
                    break
        else:
            files.append(a)
    if not scripts and not script_file and files:
        scripts, files = files[:1], files[1:]
    return in_place, scripts, files, script_file


def _readonly_sed(args):
    in_place, scripts, _files, script_file = _sed_parts(args)
    if in_place:
        return "deny", "`sed -i` edits files in place"
    if script_file:
        return "ask", "`sed -f` runs a script file the hook cannot read"
    if any(_sed_writes(s) for s in scripts):
        return "deny", "this sed script writes a file or runs a command (its w, W or e command)"
    return None


def _readonly_find(args, powershell):
    low = [x.lower() for x in args]
    if any(x in ("-delete", "-fprint", "-fprint0", "-fprintf", "-fls") for x in low):
        return "deny", "this `find` deletes files or writes a file"
    worst, i = None, 0
    while i < len(args):
        if low[i] in ("-exec", "-execdir", "-ok", "-okdir"):
            j = i + 1
            while j < len(args) and args[j] not in (";", "\\;", "+"):
                j += 1
            verdict = _readonly_segment(args[i + 1:j], powershell=powershell) if j > i + 1 else None
            if verdict and (worst is None or verdict[0] == "deny"):
                worst = (verdict[0], "`find %s` runs a command: %s" % (args[i], verdict[1]))
            i = j
        i += 1
    return worst


def _readonly_awk(args):
    if any(x in ("-f", "--file") or x.startswith("--file=") or x.startswith("-f") and len(x) > 2 for x in args):
        return "ask", "this awk runs a program file the hook cannot read"
    if "inplace" in " ".join(args):
        return "deny", "`awk -i inplace` edits files in place"
    program, j = "", 0
    while j < len(args):
        if args[j] in ("-F", "-v", "--field-separator", "--assign"):
            j += 2
            continue
        if not args[j].startswith("-"):
            program = args[j]
            break
        j += 1
    if _awk_writes(program):
        return "ask", "this awk program may write files or run commands (> | system getline)"
    return None


def _awk_writes(program):
    """7.94: True when an awk program may write a file or run a command: system(), a single | (print | "cmd",
    "cmd" | getline), or a print or printf whose output goes to a file (a > outside parentheses in that
    statement). A > elsewhere is a comparison (NR > 1, $3 > 10), || is "or", and getline < "file" only reads; until
    7.93 every > was taken for a file write (a session report: `NR>1` was asked about)."""
    text = re.sub(r'"(?:[^"\\]|\\.)*"', '""', program or "")       # what is inside quotes is text
    if re.search(r"\bsystem\s*\(", text) or re.search(r"(?<!\|)\|(?!\|)", text):
        return True
    for m in re.finditer(r"\bprintf?\b([^;{}\n]*)", text):
        depth = 0
        for ch in m.group(1):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            elif ch == ">" and depth == 0:
                return True
    return False


# static .NET calls a read-only role may make in PowerShell ([IO.Path]::GetFileName($p), [Math]::Max(1, 2), ...)
_PS_READ_TYPES = ("io.path", "system.io.path", "math", "system.math", "string", "system.string", "regex",
                  "system.text.regularexpressions.regex", "datetime", "system.datetime", "timespan", "convert",
                  "system.convert", "char", "int", "double", "guid", "bitconverter", "text.encoding",
                  "system.text.encoding", "uri", "version")
# PowerShell .NET methods that change files ($f.Delete(), (Get-Item x).MoveTo(...), $xml.Save(...))
_PS_WRITE_METHOD_RX = _rx(r"\.(?:Delete|MoveTo|CopyTo|Create|CreateText|AppendText|OpenWrite|"
                                 r"CreateSubdirectory|Encrypt|Decrypt|Save|SetAccessControl)\s*\(", re.I)


# an expression that runs text or a script block: $ExecutionContext.InvokeCommand.InvokeScript("..."), $sb.Invoke(),
# $ps.AddScript("..."), InvokeCommand.NewScriptBlock("...")
_PS_RUNS_TEXT_RX = _rx(r"\.(?:InvokeCommand|InvokeScript|Invoke(?:ReturnAsIs|WithContext)?|DynamicInvoke|"
                              r"AddScript|AddCommand|NewScriptBlock)\b", re.I)


# ---- 7.1 / 10.55: Python run by a read-only role (strict fail-closed allowlist) --------------------------------------
# Python that only reads passes the hook neutrally (no forced auto-approval); anything outside the strict read-only
# allowlist, any env/module hijack (PYTHONPATH, planted ./<mod>.py), or any code the hook cannot trace is asked about.
_PY_ALLOWED_IMPORTS = frozenset((
    "ast", "base64", "bisect", "calendar", "cmath", "codecs", "collections", "collections.abc", "configparser", "copy",
    "csv", "dataclasses", "datetime", "decimal", "difflib", "enum", "errno", "fnmatch", "fractions", "functools",
    "glob", "gzip", "hashlib", "heapq", "hmac", "html", "html.parser", "inspect", "io", "ipaddress", "itertools",
    "json", "keyword", "linecache", "math", "ntpath", "numbers", "operator", "os", "os.path", "pathlib", "platform",
    "posixpath", "pprint", "re", "reprlib", "shlex", "shutil", "stat", "statistics", "string", "struct", "subprocess",
    "sys", "sysconfig", "textwrap", "time", "tokenize", "types", "typing", "unicodedata", "urllib.parse", "uuid",
    "warnings", "xml.etree.ElementTree", "zlib"))
_PY_OS_READS = frozenset((
    "listdir", "walk", "scandir", "stat", "lstat", "getcwd", "fspath", "fsdecode", "fsencode", "access", "readlink",
    "cpu_count", "getpid", "sep", "altsep", "extsep", "pathsep", "linesep", "curdir", "pardir", "name", "path"))
_PY_SHUTIL_READS = frozenset(("which", "disk_usage", "get_terminal_size", "get_archive_formats",
                              "get_unpack_formats"))
_PY_IO_READS = frozenset(("open", "StringIO", "BytesIO", "TextIOWrapper", "BufferedReader", "DEFAULT_BUFFER_SIZE"))
_PY_CODECS_READS = frozenset(("open", "decode", "encode", "lookup", "BOM_UTF8", "BOM_UTF16", "BOM_UTF16_LE",
                              "BOM_UTF16_BE"))
_PY_GZIP_READS = frozenset(("open", "decompress"))
_PY_SYS_READS = frozenset(("argv", "version", "version_info", "platform", "executable", "maxsize", "byteorder",
                           "stdin", "stdout", "stderr", "exit", "getsizeof", "implementation", "prefix", "base_prefix"))
_PY_SUBPROCESS_RUNS = frozenset(("run", "check_output", "call", "check_call", "Popen"))
_PY_FORBIDDEN_NAMES = frozenset((
    "eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr", "vars", "globals", "locals", "builtins",
    "__builtins__", "breakpoint", "input", "memoryview", "__loader__", "__spec__"))
_PY_SAFE_BUILTINS = frozenset((
    "print", "len", "range", "enumerate", "zip", "sorted", "reversed", "min", "max", "sum", "any", "all", "abs",
    "round", "divmod", "pow", "bool", "int", "float", "str", "bytes", "bytearray", "list", "tuple", "dict", "set",
    "frozenset", "ord", "chr", "hex", "oct", "bin", "repr", "ascii", "format", "hash", "id", "isinstance",
    "issubclass", "iter", "next", "slice", "map", "filter", "callable", "dir", "object", "super", "staticmethod",
    "classmethod", "property", "complex", "Exception", "ValueError", "TypeError", "KeyError", "IndexError",
    "OSError", "IOError", "RuntimeError", "StopIteration", "AttributeError", "FileNotFoundError", "UnicodeError",
    "UnicodeDecodeError", "ZeroDivisionError", "LookupError", "SyntaxError", "AssertionError"))
_PY_SENSITIVE_FUNCS = frozenset((
    "open", "io.open", "codecs.open", "gzip.open", "subprocess.run", "subprocess.Popen", "subprocess.call",
    "subprocess.check_call", "subprocess.check_output", "os.system", "os.popen"))
_PY_SAFE_METHODS = frozenset((
    # Path / file readers
    "read", "readline", "readlines", "close", "seek", "tell", "readable", "seekable", "getvalue",
    "read_text", "read_bytes", "exists", "is_file", "is_dir", "is_symlink", "is_absolute", "glob", "rglob", "iterdir",
    "stat", "lstat", "resolve", "relative_to", "with_name", "with_suffix", "with_stem", "joinpath", "match",
    "as_posix", "as_uri", "samefile", "expanduser", "home", "cwd", "open",
    # str / bytes
    "strip", "lstrip", "rstrip", "split", "rsplit", "splitlines", "partition", "rpartition", "join", "replace",
    "lower", "upper", "title", "capitalize", "casefold", "swapcase", "startswith", "endswith", "find", "rfind",
    "index", "rindex", "count", "encode", "decode", "format", "format_map", "zfill", "center", "ljust", "rjust",
    "expandtabs", "isalnum", "isalpha", "isascii", "isdecimal", "isdigit", "isidentifier", "islower", "isnumeric",
    "isprintable", "isspace", "istitle", "isupper", "removeprefix", "removesuffix", "maketrans", "translate",
    # containers / collections
    "append", "extend", "insert", "pop", "clear", "copy", "sort", "reverse", "get", "keys", "values", "items",
    "setdefault", "update", "popitem", "add", "discard", "union", "intersection", "difference",
    "symmetric_difference", "issubset", "issuperset", "isdisjoint", "most_common", "elements", "subtract",
    "appendleft", "popleft", "extendleft", "rotate", "bit_length", "to_bytes", "from_bytes", "hex", "fromhex",
    # re / match
    "search", "fullmatch", "findall", "finditer", "sub", "subn", "compile", "escape", "group", "groups", "groupdict",
    "start", "end", "span", "expand",
    # json / csv / configparser / xml / hashlib / datetime / difflib / ast / etc.
    "loads", "load", "dumps", "reader", "DictReader", "read_string", "sections", "options", "has_section",
    "has_option", "fromstring", "parse", "getroot", "iter", "findtext", "hexdigest", "digest", "now", "utcnow",
    "fromtimestamp", "strftime", "strptime", "isoformat", "fromisoformat", "total_seconds", "date", "time",
    "unified_diff", "ndiff", "context_diff", "get_close_matches", "ratio", "walk", "dump", "literal_eval", "unparse",
    "generate_tokens", "quote", "b64decode", "b64encode", "decompress", "compress", "unpack", "calcsize", "fnmatch",
    "fnmatchcase", "filter", "iglob", "chain", "groupby", "islice", "product", "combinations", "permutations",
    "accumulate", "reduce", "partial", "lru_cache", "dedent", "indent", "fill", "wrap", "shorten", "pformat",
    "urlparse", "urlsplit", "parse_qs", "parse_qsl", "unquote", "unquote_plus", "sqrt", "ceil", "floor", "log",
    "log2", "log10", "mean", "median", "stdev", "fabs", "isnan", "isinf", "isfinite", "gcd", "isclose",
    "sha256", "sha1", "md5", "blake2b", "new", "abspath", "realpath", "normpath", "normcase", "relpath", "dirname",
    "basename", "splitext", "splitdrive", "commonpath", "commonprefix", "isfile", "isdir", "islink", "isabs",
    "lexists", "getsize", "getmtime", "getctime", "getatime", "expandvars", "sameopenfile", "is_mount",
    "S_ISREG", "S_ISDIR", "S_ISLNK", "S_IMODE", "filemode", "getsource", "signature", "getmembers", "isfunction",
    "isclass", "ismethod", "defaultdict", "Counter", "OrderedDict", "deque", "namedtuple", "Path", "PurePath",
    "PurePosixPath", "PureWindowsPath", "ConfigParser", "HTMLParser", "SequenceMatcher", "StringIO", "BytesIO",
    "Decimal", "Fraction", "timedelta", "timezone", "UUID", "ip_address", "ip_network", "Enum", "IntEnum",
    "dataclass", "asdict", "astuple", "fields", "escape", "unescape", "perf_counter", "monotonic", "gmtime",
    "localtime", "mktime", "getline", "getlines", "python_version", "system", "machine", "node", "release"))
_PY_SAFE_MODULES = frozenset(("json.tool", "ast", "tokenize", "platform", "sysconfig", "site", "pydoc", "calendar",
                              "this"))
_PY_HEREDOC_RX = _rx(r"<<-?[ \t]*(['\"]?)([A-Za-z_][\w.-]*)\1[^\n]*\n(.*?)\n[ \t]*\2[ \t]*(?=\n|$)", re.S)
_ENV_INJECT_VARS = frozenset((
    "PYTHONPATH", "PYTHONSTARTUP", "PYTHONHOME", "PYTHONINSPECT", "PYTHONUSERBASE", "PYTHONEXECUTABLE",
    "LD_PRELOAD", "LD_LIBRARY_PATH", "DYLD_INSERT_LIBRARIES", "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH",
    "GIT_EXTERNAL_DIFF", "GIT_SSH_COMMAND", "GIT_EDITOR", "GIT_EXEC_PATH", "PAGER", "EDITOR", "VISUAL",
    "BASH_ENV", "ENV", "CDPATH", "PATH", "IFS", "PERL5OPT", "PERL5LIB", "RUBYOPT", "NODE_OPTIONS"))


def _python_imported_tops(code):
    """Top-level module names imported by `code`, or None if unparseable."""
    import ast
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    tops = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                top = (a.name or "").split(".")[0]
                if top and top not in tops:
                    tops.append(top)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            top = (node.module or "").split(".")[0]
            if top and top not in tops:
                tops.append(top)
    return tops


def _python_shadowed_module(code, search_dirs):
    """First imported top-level module name shadowed by a .py file or package folder in `search_dirs`, else ''."""
    tops = _python_imported_tops(code)
    if not tops:
        return ""
    for folder in search_dirs:
        if not folder or not os.path.isdir(folder):
            continue
        for top in tops:
            if os.path.isfile(os.path.join(folder, top + ".py")) or os.path.isdir(os.path.join(folder, top)):
                return top
    return ""


def python_code_effect(code, judge=None, depth=0):
    """"" when Python source is proven strictly read-only by an AST allowlist, else plain words explaining why it is
    not proven read-only. Fail-closed: any unknown import, reflection, aliased file opener, dynamic open mode, star
    import, dunder access, or unallowlisted call returns a reason."""
    import ast
    import shlex as _shlex
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return "its Python code cannot be read by the hook"
    names = {}          # local binding name -> dotted module/symbol name
    user_defs = set()
    user_methods = set()
    has_pathlib = False
    imported_modules = set()

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            user_defs.add(node.name)
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        user_methods.add(item.name)
        elif isinstance(node, ast.Import):
            for a in node.names:
                mod = a.name or ""
                if mod not in _PY_ALLOWED_IMPORTS:
                    return "its Python code imports `%s`, which is not on the read-only allowlist" % mod
                imported_modules.add(mod)
                if mod == "pathlib":
                    has_pathlib = True
                if a.asname:
                    names[a.asname] = mod
                else:
                    top = mod.split(".")[0]
                    names[top] = top
                    if "." in mod:
                        names[mod] = mod
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level:
                return "its Python code imports the project's own code, which the hook did not read"
            if mod not in _PY_ALLOWED_IMPORTS:
                return "its Python code imports from `%s`, which is not on the read-only allowlist" % mod
            imported_modules.add(mod)
            if mod == "pathlib":
                has_pathlib = True
            for a in node.names:
                if a.name == "*":
                    return "its Python code uses a wildcard import (`from %s import *`), which the hook cannot trace" % mod
                full_sym = "%s.%s" % (mod, a.name)
                if mod == "os" and a.name not in _PY_OS_READS:
                    return "its Python code imports `%s`, which is not on the read-only allowlist" % full_sym
                if mod == "shutil" and a.name not in _PY_SHUTIL_READS:
                    return "its Python code imports `%s`, which is not on the read-only allowlist" % full_sym
                if mod == "io" and a.name not in _PY_IO_READS:
                    return "its Python code imports `%s`, which is not on the read-only allowlist" % full_sym
                if mod == "codecs" and a.name not in _PY_CODECS_READS:
                    return "its Python code imports `%s`, which is not on the read-only allowlist" % full_sym
                if mod == "gzip" and a.name not in _PY_GZIP_READS:
                    return "its Python code imports `%s`, which is not on the read-only allowlist" % full_sym
                if mod == "sys" and a.name not in _PY_SYS_READS:
                    return "its Python code imports `%s`, which is not on the read-only allowlist" % full_sym
                if mod == "subprocess" and a.name not in _PY_SUBPROCESS_RUNS and a.name not in ("PIPE", "STDOUT",
                                                                                                 "DEVNULL",
                                                                                                 "CompletedProcess",
                                                                                                 "TimeoutExpired",
                                                                                                 "CalledProcessError"):
                    return "its Python code imports `%s`, which is not on the read-only allowlist" % full_sym
                names[a.asname or a.name] = full_sym

    def dotted(expr):
        parts = []
        cur = expr
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(names.get(cur.id, cur.id))
            return ".".join(reversed(parts))
        return "." + ".".join(reversed(parts)) if parts else ""

    def text_of(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if node.__class__.__name__ == "Str":
            return node.s
        return None

    def writes_mode(call, attribute):
        """True when an open(...) call may write or has non-literal/starred mode arguments."""
        if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
            return True
        mode = next((k.value for k in call.keywords if k.arg == "mode"), None)
        if mode is None:
            idx = 0 if attribute else 1
            if len(call.args) <= idx:
                return False
            mode = call.args[idx]
        fixed = text_of(mode)
        return fixed is None or not bool(re.match(r"^[rbtU]+$", fixed))

    call_funcs = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            call_funcs.add(id(node.func))

    # Block reflection, dunder attributes, restricted module attrs, and aliasing of file-opening/exec functions.
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if node.id in _PY_FORBIDDEN_NAMES:
                return "its Python code uses `%s`, which the hook cannot verify as read-only" % node.id
            resolved = names.get(node.id, node.id)
            if id(node) not in call_funcs and resolved in _PY_SENSITIVE_FUNCS:
                return "its Python code aliases or passes `%s`, which the hook cannot trace" % resolved
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr.endswith("__"):
                return "its Python code accesses special attribute `.%s`, which the hook cannot verify" % node.attr
            full_attr = dotted(node)
            root = full_attr.split(".")[0]
            if id(node) not in call_funcs and full_attr in _PY_SENSITIVE_FUNCS:
                return "its Python code aliases or passes `%s`, which the hook cannot trace" % full_attr
            if root == "os" and full_attr.count(".") == 1 and node.attr not in _PY_OS_READS:
                return "its Python code accesses `%s`, which is not on the read-only allowlist" % full_attr
            if root == "sys" and full_attr.count(".") == 1 and node.attr not in _PY_SYS_READS:
                return "its Python code accesses `%s`, which is not on the read-only allowlist" % full_attr
            if root == "io" and full_attr.count(".") == 1 and node.attr not in _PY_IO_READS:
                return "its Python code accesses `%s`, which is not on the read-only allowlist" % full_attr
            if root == "shutil" and full_attr.count(".") == 1 and node.attr not in _PY_SHUTIL_READS:
                return "its Python code accesses `%s`, which is not on the read-only allowlist" % full_attr
            if root == "codecs" and full_attr.count(".") == 1 and node.attr not in _PY_CODECS_READS:
                return "its Python code accesses `%s`, which is not on the read-only allowlist" % full_attr
            if root == "gzip" and full_attr.count(".") == 1 and node.attr not in _PY_GZIP_READS:
                return "its Python code accesses `%s`, which is not on the read-only allowlist" % full_attr

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, (ast.Name, ast.Attribute)):
            return "its Python code makes a dynamic call the hook cannot verify as read-only"
        name = dotted(node.func)
        last = name.rsplit(".", 1)[-1]
        root = name.split(".")[0]
        if name in ("open", "io.open", "codecs.open", "gzip.open"):
            if writes_mode(node, False):
                return "its Python code opens a file for writing or with a non-literal mode"
            continue
        if name == "type" and len(node.args) != 1:
            return "its Python code creates a type dynamically (`type(...)`), which the hook cannot verify"
        if root == "os":
            if name.count(".") == 1 and last not in _PY_OS_READS:
                return "its Python code calls `%s`" % name
            if name.startswith("os.path.") and last not in _PY_SAFE_METHODS:
                return "its Python code calls `%s`" % name
            continue
        if root == "shutil":
            if last not in _PY_SHUTIL_READS:
                return "its Python code calls `%s`" % name
            continue
        if root == "io":
            if last not in _PY_IO_READS:
                return "its Python code calls `%s`" % name
            continue
        if root == "codecs":
            if last not in _PY_CODECS_READS:
                return "its Python code calls `%s`" % name
            continue
        if root == "gzip":
            if last not in _PY_GZIP_READS:
                return "its Python code calls `%s`" % name
            continue
        if root == "sys":
            if name in ("sys.stdout.write", "sys.stderr.write", "sys.stdout.flush", "sys.stderr.flush", "sys.exit",
                        "sys.getsizeof"):
                continue
            return "its Python code calls `%s`" % name
        if root == "subprocess":
            if last not in _PY_SUBPROCESS_RUNS:
                return "its Python code calls `%s`" % name
            if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
                return "its Python code passes dynamic arguments to `%s`" % name
            first = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "args"), None)
            words = None
            if isinstance(first, (ast.List, ast.Tuple)) and all(text_of(e) is not None for e in first.elts):
                words = " ".join(_shlex.quote(text_of(e)) for e in first.elts)
            elif text_of(first) is not None:
                words = text_of(first)
            if words is None or judge is None or depth >= 2:
                return "its Python code runs another program the hook cannot see (`%s`)" % name
            verdict, why = judge(words)
            if verdict:
                return "its Python code runs `%s`, and %s" % (words[:80], why)
            continue
        if isinstance(node.func, ast.Name):
            raw_id = node.func.id
            if raw_id in _PY_SAFE_BUILTINS or raw_id in user_defs or raw_id == "type":
                continue
            if raw_id in names:
                sym = names[raw_id]
                sym_mod = sym.rsplit(".", 1)[0] if "." in sym else sym
                sym_attr = sym.rsplit(".", 1)[-1]
                if sym_mod in _PY_ALLOWED_IMPORTS and sym_attr in _PY_SAFE_METHODS:
                    continue
            return "its Python code calls `%s`, which is not on the read-only allowlist" % raw_id
        # ast.Attribute call
        if last == "open":
            if writes_mode(node, True):
                return "its Python code opens a file for writing or with a non-literal mode"
            continue
        if last == "replace":
            # Path.replace(target) takes 1 arg and overwrites a file; str.replace(old, new[, count]) takes 2-3 args.
            if has_pathlib and (len(node.args) < 2 or "path" in name.lower()):
                return "its Python code calls `.replace(...)` with pathlib in scope, which can overwrite files"
            continue
        if last == "system" and root != "platform":
            return "its Python code calls `.system(...)`, which may run another program"
        if last == "dump" and root != "ast":
            return "its Python code calls `.dump(...)`, which may write a file"
        if last in _PY_SAFE_METHODS or last in user_methods:
            continue
        return "its Python code calls `.%s(...)`, which is not on the read-only allowlist" % last
    return ""


def _readonly_python(args, context):
    """The read-only verdict for `python ARGS` (None = it only reads; else ("ask", why)). context: {"heredocs": the
    here-documents of the line still unused, "segment": this command's text, "cwd": the folder it runs in, "python":
    set to True when Python code was read and found to only read}."""
    context = context if context is not None else {}
    cwd = context.get("cwd") or os.getcwd()
    isolated = False
    i, n = 0, len(args)
    while i < n and re.match(r"^-\d", args[i]):       # the py launcher's -3, -3.12
        i += 1

    def judge(command):
        return readonly_shell_verdict(command, cwd=cwd, _depth=context.get("depth", 0) + 1)

    def read(code, what, extra_dirs=()):
        if len(code) > 400000:
            return "ask", "%s is too long for the hook to read" % what
        if not isolated:
            shadow = _python_shadowed_module(code, list(extra_dirs) + [cwd])
            if shadow:
                return "ask", ("%s imports `%s`, which is shadowed by a local file or folder in this directory"
                               % (what, shadow))
        why = python_code_effect(code, judge if context.get("depth", 0) < 2 else None, context.get("depth", 0))
        if why:
            return "ask", why
        context["python"] = True
        return None
    while i < n:
        a = args[i]
        if a in ("-V", "--version", "-h", "--help", "-VV", "-?"):
            return None
        if a in ("-I", "-P") or (a.startswith("-") and not a.startswith("--") and not a.startswith("-c") and
                                 ("I" in a[1:] or "P" in a[1:])):
            isolated = True
            i += 1
            continue
        if a == "-c":
            return read(args[i + 1], "its Python code") if i + 1 < n else None
        if a.startswith("-c") and len(a) > 2 and not a.startswith("--"):
            return read(a[2:], "its Python code")
        if a == "-m":
            mod = args[i + 1] if i + 1 < n else ""
            if mod in _PY_SAFE_MODULES:
                top = mod.split(".")[0]
                if not isolated and (os.path.isfile(os.path.join(cwd, top + ".py")) or
                                     os.path.isdir(os.path.join(cwd, top))):
                    return "ask", "`python -m %s` could load a local module `%s` in this directory" % (mod, top)
                if mod == "json.tool" and len(args) > i + 3:
                    return "ask", "`python -m json.tool` with an output file writes a file"
                return None
            return "ask", "`python -m %s` is not on the read-only list" % mod
        if a in ("-X", "-W"):
            i += 2
            continue
        if a == "-" or not a.startswith("-"):
            break
        i += 1
    script = args[i] if i < n else "-"
    if script == "-":
        bodies = context.get("heredocs") or []
        if "<<" in (context.get("segment") or "") and bodies:
            return read(bodies.pop(0), "its Python code")
        return "ask", "it runs Python code that comes from a pipe or the keyboard, which the hook cannot read"
    path = script if os.path.isabs(script) else os.path.join(cwd, script)
    try:
        if os.path.getsize(path) > 400000:
            return "ask", "the Python file %s is too long for the hook to read" % script
        code = read_text(path)
    except (OSError, IOError, UnicodeError):
        return "ask", "it runs the Python file %s, which the hook cannot read" % script
    folder = os.path.dirname(path)
    return read(code, "the Python file %s" % script, extra_dirs=(folder,))


def _readonly_segment(tokens, quoted=None, powershell=False, context=None):
    """None when this one command (words, quotes removed; quoted: which words were quoted) only reads, else
    ("deny"|"ask", why). powershell: the command runs in PowerShell, where a line may also be an expression
    ($_.Length -gt 10, 'text', [Math]::Max(1, 2))."""
    if len(tokens) > 1 and _plain_verb(tokens[0]) == "command" and tokens[1] in ("-v", "-V"):
        return None                                 # `command -v git`: which program a name runs
    stripped = _command_words(tokens, wrappers=False)
    offset = len(tokens) - len(stripped)
    for tok in tokens[:offset]:
        if "=" in tok and not tok.startswith("-"):
            vname = tok.split("=", 1)[0].strip().upper()
            if vname in _ENV_INJECT_VARS:
                return "ask", "it sets `%s`, which can load or run other code" % vname
    flags = (list(quoted or []) + [False] * len(tokens))[offset:len(tokens)]
    # PowerShell's call operator & and its dot-source operator . run what comes after them, whatever it is: a quoted
    # path (& "C:\Program Files\Git\bin\git.exe" push), a variable (& $tool), a script (. .\setup.ps1)
    called = powershell and "&" in tokens[:offset]
    tokens = stripped
    if powershell and tokens:
        if tokens[0] in (".", "&") and not flags[0]:
            called, tokens, flags = True, tokens[1:], flags[1:]
        elif len(tokens[0]) > 1 and tokens[0][0] == "&" and flags[0] != 2:        # &"C:\tools\x.exe", &$tool
            called, tokens = True, [tokens[0][1:]] + tokens[1:]
    if not tokens:
        return None                                 # nothing, or a script block that is judged command by command
    first = tokens[0]
    if not called and first.lower() in ("for", "foreach", "case", "esac", "done", "fi", "switch", "catch",
                                        "function", "in", "{", "}"):
        return None                                 # the loop's list, a case label, a closing word: no command
    if not powershell and first == "[[" and tokens[-1] == "]]":
        return None                                 # bash conditional expression (owner-approved)
    if called and first[:1] in ("$", "(", "[", "@", "{"):
        return "ask", "it runs the command named by `%s`, which the hook cannot see" % first
    if first.startswith("$") and not powershell:
        return "ask", "it runs the command named by `%s`, which the hook cannot see" % first
    if powershell and not called:
        # a line may be an expression instead of a command: $_.Length -gt 10, 'text', -join $a, [int]$x, 1..10.
        # A text value that is followed by a plain word ("git" push) is no expression: PowerShell refuses that
        # line, and it is judged here like the command it looks like. A word that starts with a dot is a program
        # given by its path when it holds a path separator (.\tools\x.ps1, .venv/bin/python); without one it is
        # what follows a value in parentheses ((Get-Content x).Length).
        text_value = flags[0] == 2 and (len(tokens) == 1 or first.endswith(",") or
                                        tokens[1][:1] in "-+*/%,.[=!?:<>|)")
        member = first[:1] == "." and not re.search(r"[\\/]", first)
        if first.startswith("$") or text_value or member or first[:1] in ("-", "[") or \
                re.match(r"^[\d.,]+$", first):
            runs = _PS_RUNS_TEXT_RX.search(" ".join(tokens))
            if runs:
                return "ask", ("it runs PowerShell text or a script block the hook cannot check (`%s`)"
                               % runs.group(0).strip(" (."))
            m = re.match(r"^\[([\w.]+)\]::(\w+)", first)
            if m:
                kind, method = m.group(1).lower(), m.group(2).lower()
                if kind in _PS_READ_TYPES or (kind in ("io.file", "system.io.file", "io.directory",
                                                       "system.io.directory", "environment",
                                                       "system.environment") and
                                              method.startswith(("get", "read", "exists", "enumerate", "expand"))):
                    return None
                return "ask", "`%s` is not on the read-only list" % first
            return None                             # an expression: $_.Length -gt 10, 'text', [int]$x
    verb, args = _plain_verb(first), tokens[1:]
    if verb == "sleep":
        if len(args) == 1 and re.match(r"^\d+(?:\.\d+)?[smhd]?$", args[0]):
            return None
        return "ask", "`sleep %s` is not on the read-only list" % " ".join(args)
    if verb == "timeout":
        # 7.94 (a session report: five questions for `timeout 60 git diff ...`): GNU timeout only runs the command
        # after its time limit with a deadline, so that command is what is judged. Windows' timeout.exe (timeout /t
        # 5, also in PowerShell) only waits.
        if powershell or (args and args[0].startswith("/")):
            if all(a.lower() in ("/t", "/nobreak", "-t", "-nobreak") or a.isdigit() for a in args):
                return None
            return "ask", "`timeout %s` is not on the read-only list" % " ".join(args)
        j = 0
        while j < len(args) and args[j].startswith("-") and args[j] != "--":
            j += 2 if args[j] in ("-s", "--signal", "-k", "--kill-after") else 1
        if j < len(args) and args[j] == "--":
            j += 1
        if j < len(args) and re.match(r"^\d+(?:\.\d+)?[smhd]?$", args[j]):
            if j + 1 >= len(args):
                return None
            return _readonly_segment(args[j + 1:], flags[2 + j:], powershell, context)
        return "ask", "`timeout` without a time limit and a command is not on the read-only list"
    if verb in _INTERPRETERS:          # sh AgentKit/tools/uak doctor, python3 -X utf8 AgentKit/tools/uak.py info
        script = next((j for j, x in enumerate(args) if not x.startswith("-") and x.lower() != "utf8"), None)
        if script is not None and _plain_verb(args[script]) in _UAK_NAMES:
            verb, args = "uak", args[script + 1:]
        elif verb.startswith("py"):
            return _readonly_python(args, context)       # 7.1: Python that only reads is not asked about
    if verb in _UAK_NAMES:
        return _readonly_uak(args)
    if verb == "git":
        return _readonly_git(args)
    if verb == "p4":
        return _readonly_p4(args)
    if verb == "cm":
        return _readonly_cm(args)
    if verb in ("awk", "gawk", "mawk", "nawk"):
        return _readonly_awk(args)
    if verb in _READONLY_VERBS:
        low = [x.lower() for x in args]
        operands = [x for x in args if not x.startswith("-")]
        if verb == "sed":
            return _readonly_sed(args)
        if verb == "find":
            return _readonly_find(args, powershell)
        if verb == "sort" and any(x == "-o" or x.startswith(("--output", "--compress-program")) for x in low):
            return "deny", "`sort -o` writes a file"
        if verb == "uniq" and len(operands) > 1:
            return "deny", "`uniq IN OUT` writes its second file"
        if verb == "xxd":
            values = ("-c", "-cols", "-g", "-groupsize", "-l", "-len", "-o", "-offset", "-s", "-seek", "-n", "-name")
            plain, j = [], 0
            while j < len(args):
                if args[j] in values:
                    j += 2
                    continue
                if not args[j].startswith("-"):
                    plain.append(args[j])
                j += 1
            if len(plain) > 1:
                return "deny", "`xxd IN OUT` writes its second file"
        if verb == "tree" and any(x == "-o" or x.startswith("--output") for x in args):
            return "deny", "`tree -o` writes a file"
        if verb == "rg" and any(x == "--pre" or x.startswith("--pre=") for x in args):
            return "deny", "`rg --pre` runs a program on every file"
        if verb == "less" and any(x in ("-o", "-O") or x.startswith(("-o", "-O", "--log-file", "--LOG-FILE"))
                                  for x in args):
            return "deny", "`less -o` writes a file"
        return None
    return "ask", "`%s` is not on the read-only list" % first


def _has_substitution(text, powershell=False):
    """True when the command line runs a command inside another one that the hook cannot split off: $( ) (also inside
    double quotes), backquotes (bash; in PowerShell a backquote only escapes), <( ) and >( ), and PowerShell's @( ).
    Inside single quotes nothing counts."""
    quote, i, n = "", 0, len(text)
    while i < n:
        c = text[i]
        if quote == "'":
            if c == "'":
                quote = ""
        elif c == "\\" and not powershell:
            i += 2
            continue
        elif c == "$" and text.startswith("$(", i):
            return True
        elif c == "`":
            if not powershell:
                return True
            i += 2
            continue
        elif quote == '"':
            if c == '"':
                quote = ""
        elif c in "'\"":
            quote = c
        elif c in "<>" and text.startswith("(", i + 1):
            return True
        elif c == "@" and powershell and text.startswith("@(", i):
            return True
        i += 1
    return False


def _split_substitutions(text, powershell=False):
    """7.94: (the line with each $( ), backquote and <( ) part as the plain word UAKSUBST, [the commands inside
    them]), or None when the line has one the hook still does not split off: >( ) (its command gets what is
    written), PowerShell's @( ), one that is not closed. Inside single quotes nothing counts; a $( ) inside double
    quotes counts, as in the shell."""
    out, inner = [], []
    quote, i, n = "", 0, len(text)
    while i < n:
        c = text[i]
        if quote == "'":
            if c == "'":
                quote = ""
            out.append(c)
            i += 1
            continue
        if c == "\\" and not powershell:
            out.append(text[i:i + 2])
            i += 2
            continue
        if (c == "$" and text.startswith("$(", i)) or (c == "<" and not quote and text.startswith("<(", i)):
            end = _closing_paren(text, i + 1)
            if end is None:
                return None
            inner.append(text[i + 2:end])
            out.append("UAKSUBST")
            i = end + 1
            continue
        if c == "`":
            if powershell:
                out.append(text[i:i + 2])
                i += 2
                continue
            end = text.find("`", i + 1)
            if end < 0:
                return None
            inner.append(text[i + 1:end])
            out.append("UAKSUBST")
            i = end + 1
            continue
        if c in "@>" and text.startswith("(", i + 1) and not quote and (c == ">" or powershell):
            return None
        if quote == '"':
            if c == '"':
                quote = ""
        elif c in "'\"":
            quote = c
        out.append(c)
        i += 1
    return "".join(out), inner


def _closing_paren(text, i):
    """The index of the ) that closes the ( at text[i], skipping quoted text and nested ( ); None when unclosed."""
    depth, quote, j = 0, "", i
    while j < len(text):
        c = text[j]
        if quote:
            if c == "\\" and quote == '"':
                j += 2
                continue
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
        elif c == "\\":
            j += 2
            continue
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return None


def _unquoted(text, powershell=False):
    """The command text with what is inside quotes blanked, for the checks that must not match a search pattern."""
    rx = r"\"(?:[^\"\\`]|[\\`].)*\"|'[^']*'" if powershell else r"\"(?:[^\"\\]|\\.)*\"|'[^']*'"
    return re.sub(rx, '""', text or "")


def readonly_shell_verdict(command, powershell=False, cwd=None, context=None, _depth=0):
    """(None, "") when every command in the line only reads (the read-only list, git/p4/cm status and diff commands,
    the uak commands that change nothing), else ("deny", why) for a command that writes, or ("ask", why) for one the
    list does not know. The line is split like the shell splits it (quotes, here-strings, script blocks), so a | or ;
    inside a quoted search pattern is part of the pattern. Command substitution ($(...), backquotes) is asked about:
    the hook cannot see inside it. powershell: the line runs in PowerShell."""
    text = _join_continued(command)
    if _has_substitution(text, powershell):
        # 7.94: the commands inside $( ), backquotes and <( ) are judged like any other (a session report: `echo
        # "$(git rev-parse HEAD)"` was asked about); what they give stands as one plain word in the line around them
        split = _split_substitutions(text, powershell) if _depth < 4 else None
        if split is None:
            return "ask", "it uses command substitution, which the hook cannot check"
        text, inner = split
        for part in inner:
            v = readonly_shell_verdict(part, powershell, cwd, None, _depth + 1)
            if v[0]:
                return v[0], v[1] + " (inside a command substitution)"
    if powershell and _PS_WRITE_METHOD_RX.search(_unquoted(text, True)):
        return "deny", "it calls a .NET method that changes files (Delete, MoveTo, CopyTo, Create, Save, ...)"
    verdicts = []
    context = context if context is not None else {}
    context.update(cwd=cwd, depth=_depth, heredocs=[m.group(3) for m in _PY_HEREDOC_RX.finditer(text)])
    uak_vars = {}
    for _sep, seg in shell_segments(text, powershell):
        words, _targets, quoted = _shell_words(seg, powershell)
        if not powershell:
            plain = words[1:] if words and words[0].lower() in ("export", "local", "declare", "readonly",
                                                                "typeset") else words
            for w in plain:
                m = re.match(r"^([A-Za-z_]\w*)=(.*)$", w)
                if not m:
                    break
                vname, vval = m.group(1), m.group(2)
                if vval and not re.search(r"[$`(]|UAKSUBST", vval) and _program_name(vval) in _UAK_ALL_PROGRAMS:
                    uak_vars[vname] = vval
                else:
                    uak_vars.pop(vname, None)
        eff_words, eff_quoted = words, quoted
        if not powershell and uak_vars and words:
            stripped = _command_words(words, wrappers=False)
            off = len(words) - len(stripped)
            if stripped:
                m_ref = re.match(r"^\$\{?([A-Za-z_]\w*)\}?$", stripped[0])
                if m_ref and m_ref.group(1) in uak_vars:
                    val = uak_vars[m_ref.group(1)]
                    eff_words = list(words[:off]) + [val] + list(stripped[1:])
                    eff_quoted = list(quoted[:off]) + [False] + list(quoted[off + 1:])
        context["segment"] = seg
        v = _readonly_segment(eff_words, eff_quoted, powershell, context)
        if v:
            verdicts.append(v)
    for want in ("deny", "ask"):
        for v in verdicts:
            if v[0] == want:
                return v
    return None, ""


HOOK_CONFIG_FILES = (".claude/settings.json", ".claude/settings.local.json", ".cursor/hooks.json",
                     ".gemini/settings.json", ".github/hooks/uak-agentkit.json", ".agents/hooks.json",
                     # 9.9: the files the four newer agents read their hooks (and the switches for them) from
                     ".codex/hooks.json", ".codex/config.toml", ".qwen/settings.json", ".factory/hooks.json",
                     ".factory/settings.json",
                     ".config/goose/settings.json", ".agents/plugins/ue-agentkit/hooks/hooks.json",
                     ".agents/plugins/ue-agentkit/plugin.json")

