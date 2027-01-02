# ---- the overlay (6.3): what the agents are doing, in plain words ---------------------------------------------------
# `uak hook` and `uak now` append one JSON line per piece of news to AgentKit/.local/activity.jsonl; the overlay window
# (AgentKit/tools/overlay.py, started by `uak overlay` and by the session-start hook) only reads that file. A line:
# {"ts": seconds, "kind": ..., "what": plain words, "detail": specifics, "who": role id (none: the Director), ...}.
# kinds: read search edit build test editor vcs shell web plan delegate think (work), wait and blocked (a question
# or a refusal of the hook), say (an agent's own "what and why"), prompt and start (the task), sub-start and sub-stop
# (a specialist runs), result (a build or test finished), after (a call that was asked about has run), stop, idle.
ACTIVITY_LOG_NAME = "activity.jsonl"
# 6.8: nothing of the log is thrown away any more. When it is longer than ACTIVITY_ROTATE_BYTES and a new task begins,
# the whole file moves into AgentKit/.local/history/ (compressed, about a tenth of its size) and a new log starts with
# that task. The overlay window reads the history from there. Only the human deletes it (`uak overlay
# --clear-history`, or the window's menu). An agent that never ends a turn gets its log moved at ACTIVITY_FORCE_BYTES.
ACTIVITY_ROTATE_BYTES = 1000 * 1024
ACTIVITY_FORCE_BYTES = 4000 * 1024
OVERLAY_PYTHON_FILE = "overlay-python.txt"
# the tools Claude Code's blocking pre-tool hook sees itself (adapters.py: its matcher). The background "activity"
# hook leaves them to it, so one call is one line.
_CLAUDE_SYNC_TOOLS = frozenset(("edit", "write", "notebookedit", "bash", "powershell", "monitor",
                                "agent", "task", "sendmessage", "enterworktree", "croncreate",
                                "remotetrigger", "schedulewakeup", "taskstop"))


def _write_small(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def overlay_on(project):
    """True when the owner has the overlay on (project.json "overlay"; setup's --overlay / --no-overlay)."""
    return cfg_get(project.config, "overlay") is True


def activity_path(project):
    return os.path.join(project.local_dir, ACTIVITY_LOG_NAME)


_TASK_LINE_RX = _rx(br'^\{[^\n]*"kind": "(?:prompt|start)"')


# what the overlay window keeps beside the history's files: its notes on what each file holds (overlay.py, Archive)
HISTORY_NOTES = ("index.json.gz", "index.json.gz.tmp")


def history_dir(project):
    return os.path.join(project.local_dir, KIT_HISTORY_DIR)


# the kinds of line that are an agent at work (the overlay window's DOING, and an agent's own words)
_WORK_KINDS = frozenset(("read", "search", "edit", "build", "test", "editor", "vcs", "shell", "web", "plan",
                         "delegate", "think", "wait", "blocked", "say"))
ACTIVITY_TAIL_BYTES = 64 * 1024     # how much of the log's end is read to see whether a request is still open
ACTIVITY_OPEN_SECONDS = 1200.0      # a request without news for this long is not being worked on any more
QUESTION_OPEN_SECONDS = 4 * 3600.0  # a question to the human waits this long (the window's QUIET_AFTER_WAIT)


def _line_session(e):
    sid = e.get("session")
    return str(sid).strip() if isinstance(sid, (str, int)) and not isinstance(sid, bool) else ""


_KIND_FIELD_RX = _rx(br'"kind": "([a-z-]+)"')
_TS_FIELD_RX = _rx(br'"ts": (-?[0-9]+(?:\.[0-9]+)?)')
_SID_FIELD_RX = _rx(br'"session": "((?:[^"\\]|\\.)*)"')
_WHO_FIELD_RX = _rx(br'"who": "((?:[^"\\]|\\.)*)"')


def _line_fields(lines):
    """For each line (bytes): None, or (session, time, kind, helper): helper is True for a specialist's line, which
    belongs to its session's task but begins and ends nothing. A line without a session counts for the session of the
    latest line that has one, as the overlay window puts it with the session in front (a `uak now` or `uak start` run
    where the agent program hands over no session name)."""
    out, front = [], ""
    for line in lines:
        m = _KIND_FIELD_RX.search(line)
        if not m or not line.startswith(b"{"):
            out.append(None)
            continue
        w = _WHO_FIELD_RX.search(line)
        helper = bool(w and w.group(1) not in (b"director", b"main", b"unknown", b""))
        sm = _SID_FIELD_RX.search(line)
        sid = sm.group(1).decode("utf-8", "replace").strip() if sm else ""
        if sid and not helper:
            front = sid
        elif not sid:
            sid = front
        tm = _TS_FIELD_RX.search(line)
        try:
            ts = float(tm.group(1)) if tm else None
        except ValueError:
            ts = None
        out.append((sid, ts, m.group(1).decode("ascii", "replace"), helper))
    return out


def _readable(line):
    try:
        return isinstance(json.loads(line.decode("utf-8", "replace")), dict)
    except ValueError:
        return False


def _task_starts(lines):
    """The indexes of the lines (bytes) that begin a task, the way the overlay window counts tasks (6.9: the same
    rules, so `uak overlay --history` and the window agree, and deleting up to a point never splits a task): a request
    of the human; a slash command once work follows it, when no request is being worked on (or the last news is more
    than a minute old); `uak start` outside a request that is still open (a `uak start` without a session counts as
    inside when any session has a request open); for an agent program that reports no requests, its first action
    after the end of a turn; and a session's first action when no line before it began a task. Lines nobody can read
    begin nothing."""
    out = []
    asked = {}          # session -> True while a request of the human is open (a `uak start` in it is the same task)
    prompts = set()     # sessions whose agent program reports the human's requests
    ended = set()       # sessions without requests whose turn has ended: their next action begins a task
    soft = {}           # session -> the line of a slash command that waits for work to follow
    began = set()       # sessions in which some line began a task
    news = {}           # session -> the time of its latest sign of work
    for i, f in enumerate(_line_fields(lines)):
        if f is None or f[3]:
            continue        # not a line of the kit's, or a specialist's line: it begins and ends nothing
        sid, ts, kind, _helper = f
        line = lines[i]
        if kind in ("prompt", "start", "stop", "idle") and not _readable(line):
            continue
        if kind == "prompt":
            prompts.add(sid)
            if b'"soft": true' in line:
                last = news.get(sid)
                working = asked.get(sid) and (ts is None or last is None or ts - last <= 60)
                if not working:
                    soft[sid] = i
                continue
            soft.pop(sid, None)
            ended.discard(sid)
            asked[sid] = True
            began.add(sid)
            if ts is not None:
                news[sid] = ts
            out.append(i)
        elif kind == "start":
            soft.pop(sid, None)
            ended.discard(sid)
            if not asked.get(sid):
                began.add(sid)
                out.append(i)
        elif kind in ("stop", "idle"):
            asked[sid] = False
            soft.pop(sid, None)
            if sid not in prompts:
                ended.add(sid)
        elif kind in _WORK_KINDS:
            if sid in soft:
                if _readable(lines[soft[sid]]):
                    out.append(soft[sid])
                    asked[sid] = True
                    began.add(sid)
                del soft[sid]
            elif sid in ended:
                ended.discard(sid)
                if _readable(line):
                    began.add(sid)
                    out.append(i)
            elif sid not in began and _readable(line):
                began.add(sid)          # work that no line announced: a task of its own, as the window shows it
                out.append(i)
            if ts is not None:
                news[sid] = ts
        elif kind == "after" and ts is not None:
            news[sid] = ts      # an asked call that ran: the work goes on (the window's "Carrying on")
    return sorted(set(out))


def _cut_index(lines, cutoff, keep_running=False, now=None):
    """Where a log (lines as bytes) may be cut so that the tasks that began before `cutoff` go and the rest stay
    whole (6.9): at the first task that began at the cutoff or later, moved back to the start of any task of another
    session that is still open there (news within ACTIVITY_OPEN_SECONDS before it, no end of its turn), so no task is
    cut in two. keep_running: the log of now, whose open tasks with fresh news also stay (with two sessions at work,
    "delete all" used to delete the other session's running task). Returns an index into lines."""
    starts = _task_starts(lines)
    info = _line_fields(lines)      # per line: (session, time, kind) of the lines that matter, else None
    start_set = set(starts)
    k = len(lines)
    for i in starts:
        if info[i] and info[i][1] is not None and info[i][1] >= cutoff:
            k = i
            break

    def open_at(k):
        """{session: start line} of the tasks begun before line k and not ended there, the time of each session's
        latest line before k, and the sessions whose latest line is a question to the human. 7.1: a specialist's
        line is news of its session too (the Director's own last line can be old while its specialists work)."""
        cur, last, asking = {}, {}, set()
        for i in range(k):
            f = info[i]
            if not f:
                continue
            sid, ts, kind, helper = f
            if ts is not None:
                last[sid] = ts
            if kind == "wait":
                asking.add(sid)         # the Director's question or a specialist's
            elif not helper:
                asking.discard(sid)
            if helper:
                continue
            if i in start_set:
                cur[sid] = i
            elif kind in ("stop", "idle"):
                cur.pop(sid, None)
        return cur, last, asking

    def spanning(k):
        """The start lines of the tasks that began before line k and go on after it (a line of theirs at k or later,
        before their session's next task): a cut at k would split them."""
        cur, _last, _asking = open_at(k)
        out = []
        for sid, first in cur.items():
            for j in range(k, len(lines)):
                f = info[j]
                if not f or f[0] != sid:
                    continue
                if j not in start_set:
                    out.append(first)
                break
        return out
    while k < len(lines):
        found = [s0 for s0 in spanning(k) if s0 < k]
        if not found:
            break
        k = min(found)
    if k == len(lines) and keep_running:
        # the log of now: a task still open at its end with fresh news is running, and stays
        # (7.1: a task that waits for the human's answer stays for as long as the window shows the question)
        cur, last, asking = open_at(k)
        at = now if now is not None else time.time()
        running = [s0 for sid, s0 in cur.items() if last.get(sid) is not None and at - last[sid] <
                   (QUESTION_OPEN_SECONDS if sid in asking else ACTIVITY_OPEN_SECONDS)]
        if running:
            k = min(running)
            while True:
                found = [s0 for s0 in spanning(k) if s0 < k]
                if not found:
                    break
                k = min(found)
    return k


def _log_at_rest(path, entry):
    """True when the end of the log shows no request that is still being worked on, apart from the one that `entry`
    follows in its own session. The log moves into the history only then, so a task is never cut in two: not by a
    `uak start` inside a request, and not by the request of a second session that works in the same project."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - ACTIVITY_TAIL_BYTES))
            tail = f.read().split(b"\n")[1:]
    except (OSError, IOError):
        return True
    mine = _line_session(entry) or os.environ.get(SESSION_ENV, "")
    state, last, asking = {}, {}, set()
    for line in tail:
        try:
            e = json.loads(line.decode("utf-8", "replace"))
            sid, kind = _line_session(e), e.get("kind")
            last[sid] = float(e.get("ts") or 0)
        except (ValueError, TypeError, AttributeError):
            continue
        if kind == "wait":
            asking.add(sid)             # 7.1: a question to the human keeps its task open for longer (below)
        elif not e.get("who"):
            asking.discard(sid)
        if kind == "prompt" and not e.get("soft"):
            state[sid] = "open"
        elif kind in ("stop", "idle") and not e.get("who"):
            state[sid] = "closed"
        else:
            state.setdefault(sid, "unknown")
    now = time.time()
    for sid, what in state.items():
        if now - last.get(sid, 0) > (QUESTION_OPEN_SECONDS if sid in asking else ACTIVITY_OPEN_SECONDS):
            continue                    # no news for long: interrupted, or its program was closed
        if sid == mine and entry.get("kind") == "prompt":
            continue                    # its new request is the next task of that session
        if what == "open" or (what == "unknown" and sid):
            return False                # a request is open (or a turn so long that its request is further up)
    return True


def _task_begins(path, entry):
    """True when `entry` is the first line of a task and the log before it holds whole tasks: the human's request
    or `uak start` while no other request is open; for an agent that reports no requests, its first action after
    the end of a turn."""
    kind = entry.get("kind")
    if kind in ("prompt", "start"):
        return not entry.get("soft") and _log_at_rest(path, entry) and not _group_open(path, entry)
    if entry.get("agent") in (None, "", "claude") or kind in ("stop", "idle", "list", "report", "result", "after", "task",
                                                             "sub-start", "sub-stop", "session", "approved", "carry"):
        return False
    last = _last_log_line(path)
    return isinstance(last, dict) and last.get("kind") in ("stop", "idle")


# 7.6: the agents whose work ends with a report (the touched-files list). 7.7: every agent with hook lines: the report
# skill tells the log when a report is sent (`uak touched --summary --for report`), not only Claude Code's hooks. A log
# without an agent's name (an agent without hook lines) counts once a report was seen in it
REPORTING_AGENTS = ("claude", "cursor", "copilot", "gemini", "antigravity", "codex", "qwen", "factory", "goose")


def _group_open(path, entry):
    """7.6: True when the latest group of entry's session is still open as the overlay groups the history: a plan
    was sent and no report after it, or work was done (a file changed, a build or a test) and no report after it, by
    an agent that sends reports (REPORTING_AGENTS; the others never end their work with one). The human's next
    request (or the `uak start` after it) may then belong to that group (a word on the plan, more of the work), so
    the log does not move into the history before it: a group stays in one file."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            start = max(0, f.tell() - ACTIVITY_TAIL_BYTES)
            f.seek(start)
            tail = f.read().split(b"\n")[1 if start else 0:]     # a cut first line is no line
    except (OSError, IOError):
        return False
    mine = _line_session(entry) or os.environ.get(SESSION_ENV, "")
    planned = worked = reports = False
    for line in tail:
        try:
            e = json.loads(line.decode("utf-8", "replace"))
            sid, kind = _line_session(e), e.get("kind")
        except (ValueError, TypeError, AttributeError):
            continue
        if mine and sid and sid != mine:
            continue
        reports = reports or kind in ("list", "report") or e.get("agent") in REPORTING_AGENTS
        if kind in ("list", "report"):          # 7.8: "report"; "list" until 7.7
            planned, worked = bool(e.get("planned")), False
        elif kind == "result" or any(isinstance(x, dict) and x.get("mode") == "edit" for x in e.get("files") or []):
            worked = True
    return planned or (worked and reports)


def carry_lines(path, begins=True, now=None):
    """7.99 (the owner: "the plan still doesn't seem to show in the overlay sometimes"): what each session's plan is
    at the end of a log that is about to move into the history, as "carry" lines for the top of the new log. Claude
    Code keeps its step list (TaskCreate) from request to request and only sends changes after that, and the window
    starts afresh on the new log: until 7.98 it showed "Step 2" or nothing after the move. Per session: the steps of
    the agent's list (number, words, state), every step's words by number, a list of the plan's own steps that waits
    for its "go ahead", and a planned report not yet followed by the report. begins: the move comes with a new
    request (else the log moved in the middle of a task, and the window shows the list at once). Never raises."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except (OSError, IOError):
        return []
    state = {}
    for raw in data.split(b"\n"):
        if b'"task"' not in raw and b'"todos"' not in raw and b'"report"' not in raw and b'"carry"' not in raw:
            continue
        try:
            e = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            continue
        if not isinstance(e, dict) or str(e.get("who") or "") not in ("", "director", "main", "unknown"):
            continue        # a helper's own list is never the plan
        sid = str(e.get("session") or "")
        st = state.setdefault(sid, {"tasks": [], "names": {}, "plan": [], "planned": None})
        kind = e.get("kind")
        if kind == "carry":             # a carry line of the move before: its state goes on
            for key in ("tasks", "plan"):
                if isinstance(e.get(key), list):
                    st[key] = [dict(x) for x in e[key] if isinstance(x, dict)]
            if isinstance(e.get("names"), dict):
                st["names"].update(e["names"])
            if isinstance(e.get("planned"), dict):
                st["planned"] = dict(e["planned"])
            continue
        if kind == "task":
            ident, text, status = str(e.get("id") or ""), str(e.get("text") or ""), str(e.get("status") or "")
            if ident and text:
                st["names"][ident] = text
            found = next((x for x in st["tasks"] if ident and x["id"] == ident), None)
            if e.get("op") == "add" and text:
                if found:
                    found["text"] = text
                else:
                    st["tasks"].append({"id": ident or "new%d" % len(st["tasks"]), "text": text,
                                        "status": "pending"})
            elif status == "deleted":
                st["tasks"] = [x for x in st["tasks"] if x is not found]
            elif ident:
                if not found:
                    found = {"id": ident, "text": text or st["names"].get(ident) or "Step %s" % ident,
                             "status": "pending"}
                    st["tasks"].append(found)
                if text:
                    found["text"] = text
                if status in ("pending", "in_progress", "completed"):
                    found["status"] = status
            continue
        if isinstance(e.get("todos"), list):
            todos = [{"id": str(t.get("id") if t.get("id") not in (None, "") else i),
                      "text": str(t.get("text") or ""), "status": str(t.get("status") or "pending")}
                     for i, t in enumerate(e["todos"]) if isinstance(t, dict) and str(t.get("text") or "").strip()]
            if e.get("from_plan"):
                st["plan"] = todos
            elif todos:
                st["tasks"] = todos
        if kind in ("report", "list"):
            if e.get("planned"):
                if isinstance(e.get("plan_options"), list) and e["plan_options"]:
                    st["planned"] = dict((k, e[k]) for k in ("ts", "steps", "report", "agent", "plan_options")
                                         if k in e)
                elif isinstance(e.get("option"), str) and e["option"].strip():
                    prev_p = st["planned"] if isinstance(st.get("planned"), dict) else {}
                    opts = [dict(o) for o in (prev_p.get("plan_options") if isinstance(prev_p.get("plan_options"), list)
                                              else []) if isinstance(o, dict)]
                    lbl = e["option"].strip()
                    item = {"label": lbl, "title": str(e.get("option_title") or lbl),
                            "recommended": bool(e.get("recommended")),
                            "steps": list(e["steps"]) if isinstance(e.get("steps"), list) else []}
                    if isinstance(e.get("report"), str) and e["report"].strip():
                        item["report"] = e["report"]
                    idx = next((i for i, o in enumerate(opts) if str(o.get("label") or "").lower() == lbl.lower()),
                               None)
                    if idx is not None:
                        opts[idx] = item
                    elif len(opts) < 8:
                        opts.append(item)
                    st["planned"] = dict((k, e[k]) for k in ("ts", "steps", "report", "agent") if k in e)
                    st["planned"]["plan_options"] = opts
                else:
                    st["planned"] = dict((k, e[k]) for k in ("ts", "steps", "report", "agent") if k in e)
            else:
                st["planned"], st["plan"] = None, []
    out = []
    ts = round(now or time.time(), 2)
    for sid, st in state.items():
        open_tasks = any(x.get("status") != "completed" for x in st["tasks"])
        if not (open_tasks or st["plan"] or st["planned"]):
            continue
        line = {"kind": "carry", "ts": ts, "begins": bool(begins), "session": sid,
                "tasks": st["tasks"][-40:] if open_tasks else [],
                "names": dict(list(st["names"].items())[-200:]), "plan": st["plan"][:40]}
        if st["planned"]:
            line["planned"] = st["planned"]
        out.append(line)
    return out


def rotate_activity(project, path):
    """Move the activity log into the history, whole, under the time of its first line. The move is one step: every
    line is in the one file or the other, and of two hooks that try at once the second finds nothing to move. Then
    the moved file is compressed. Best effort: a log that cannot be moved now (Windows, while another program has it
    open) is moved at the next task."""
    import gzip
    folder = history_dir(project)
    ensure_dir(folder)
    try:
        with open(path, "rb") as f:
            first = json.loads(f.readline(100000).decode("utf-8", "replace"))
        stem = time.strftime("%Y%m%d-%H%M%S", time.localtime(float(first.get("ts"))))
    except (OSError, IOError, ValueError, TypeError, AttributeError, OverflowError):
        stem = time.strftime("%Y%m%d-%H%M%S")        # a first line without a time anyone can read: the time of now
    name = "%s-%05d.jsonl" % (stem, os.getpid() % 100000)
    moved = os.path.join(folder, name)
    os.rename(path, moved)
    for raw in glob_in(folder, "*.jsonl"):           # this one, and any that an interrupted hook left uncompressed
        if raw != moved and time.time() - os.path.getmtime(raw) < 60:
            continue
        try:
            with open(raw, "rb") as f:
                data = f.read()
            when = os.path.getmtime(raw)
            with open(raw + ".gz.tmp", "wb") as f:
                f.write(gzip.compress(data, 6))
            os.utime(raw + ".gz.tmp", (when, when))
            os.replace(raw + ".gz.tmp", raw + ".gz")
            os.remove(raw)
        except (OSError, IOError, ValueError):
            pass


def history_files(project):
    """[(path, bytes, first line's time from the name, last change)] of the history's files, oldest first."""
    out = []
    for path in sorted(glob_in(history_dir(project), "*.jsonl.gz") + glob_in(history_dir(project), "*.jsonl")):
        try:
            st = os.stat(path)
            began = time.mktime(time.strptime(os.path.basename(path)[:15], "%Y%m%d-%H%M%S"))
        except (OSError, IOError, ValueError, OverflowError):
            continue
        out.append((path, st.st_size, began, st.st_mtime))
    return out


def _read_history_file(path):
    """The bytes of one of the history's files. Raises ValueError when it cannot be read (6.9: a damaged compressed
    file raised zlib.error, which stopped `uak overlay --history` and every delete with a Python error listing)."""
    import gzip
    with open(path, "rb") as f:
        data = f.read()
    if not path.endswith(".gz"):
        return data
    try:
        return gzip.decompress(data)
    except Exception as exc:  # noqa: BLE001 - zlib.error, BadGzipFile, EOFError: the file is damaged
        raise ValueError("%s cannot be read (%s)" % (os.path.basename(path), exc))


def history_usage(project, count=False):
    """What the history takes on the disk: {"files", "bytes" (the history's files), "log_bytes" (the log of now),
    "oldest" (a time or None), "tasks" (with count: how many tasks the files and the log hold)}."""
    files = history_files(project)
    try:
        log_bytes = os.path.getsize(activity_path(project))
    except (OSError, IOError):
        log_bytes = 0
    notes = 0           # the overlay window's notes on the files (HISTORY_NOTES): part of what the history takes
    for name in HISTORY_NOTES:
        try:
            notes += os.path.getsize(os.path.join(history_dir(project), name))
        except (OSError, IOError):
            pass
    out = {"files": len(files), "bytes": sum(f[1] for f in files) + notes, "log_bytes": log_bytes,
           "oldest": min(f[2] for f in files) if files else None}
    if count:
        n, bad = 0, []
        for path in [f[0] for f in files] + [activity_path(project)]:
            try:
                data = _read_history_file(path)
            except (OSError, IOError, ValueError, EOFError):
                if os.path.exists(path):
                    bad.append(os.path.basename(path))
                continue
            n += len(_task_starts(data.split(b"\n")))
        out["tasks"] = n
        out["unreadable"] = bad
    return out


def _lines_from(data, cutoff, keep_running=False):
    """The lines of `data` (bytes of a log) from the first task that began at `cutoff` or later, whole tasks only
    (_cut_index); b"" when none did. keep_running: the log of now, whose running tasks always stay."""
    lines = data.split(b"\n")
    k = _cut_index(lines, cutoff, keep_running)
    rest = b"\n".join(lines[k:])
    return rest if rest.strip() else b""


def _without_task(data, session, t0, t1):
    """7.99: the bytes of a log without the lines of one task: the lines of `session` whose time is from t0 (a
    hundredth of a second earlier counts: the window rounds) to before t1, and the lines in that time that name no
    session when no other session wrote in it. Returns (kept bytes, lines taken out)."""
    lines = data.split(b"\n")
    marks, others = [], False
    for raw in lines:
        try:
            e = json.loads(raw.decode("utf-8", "replace")) if raw.strip() else None
            ts = float(e.get("ts")) if isinstance(e, dict) else None
        except (ValueError, TypeError, AttributeError):
            e, ts = None, None
        inside = ts is not None and t0 - 0.01 <= ts < t1
        sid = str(e.get("session") or "") if isinstance(e, dict) else ""
        if inside and sid and sid != session:
            others = True
        marks.append((inside, sid))
    keep, gone = [], 0
    for raw, (inside, sid) in zip(lines, marks):
        if inside and (sid == session or (not sid and not others)):
            gone += 1
            continue
        keep.append(raw)
    return b"\n".join(keep), gone


def delete_task(project, session, t0, t1, dry=False):
    """7.99 (the owner: "add the ability to right click and delete specific tasks from the history viewer"): delete
    one task of the history, the lines of its session from its start t0 to t1 (the start of that session's next
    task, as the window has them), from the history's files and from the log of now. A task that is still running
    stays: refused when the session's latest line is in that task, is no end of a turn and is recent. Returns {"lines": lines taken out, "files": files deleted, "trimmed": files that lost a part, "bytes": bytes
    freed, "unreadable": [...], "running": True when refused}."""
    import gzip
    t0, t1 = float(t0), float(t1)
    out = {"lines": 0, "files": 0, "trimmed": 0, "bytes": 0, "unreadable": [], "running": False}
    log = activity_path(project)
    try:
        with open(log, "rb") as f:
            data = f.read()
    except (OSError, IOError):
        data = b""
    # the task that is running now stays: its session's lines go on to the end of the log, its turn has not ended
    # and it had news lately
    last = None
    for raw in data.split(b"\n")[::-1]:
        try:
            e = json.loads(raw.decode("utf-8", "replace")) if raw.strip() else None
        except ValueError:
            continue
        if isinstance(e, dict) and str(e.get("session") or "") == session and \
                str(e.get("who") or "") in ("", "director", "main", "unknown"):
            last = e
            break
    try:
        last_ts = float(last.get("ts")) if last else 0.0
    except (TypeError, ValueError):
        last_ts = 0.0
    if last and last_ts >= t0 - 0.01 and last_ts < t1 and last.get("kind") not in ("stop", "idle") and \
            time.time() - last_ts < ACTIVITY_OPEN_SECONDS:
        out["running"] = True
        return out
    for path, size, began, changed in history_files(project):
        if changed < t0 - 1 or began > t1:
            continue
        try:
            raw = _read_history_file(path)
        except (OSError, IOError, ValueError, EOFError):
            out["unreadable"].append(os.path.basename(path))
            continue
        keep, gone = _without_task(raw, session, t0, t1)
        if not gone:
            continue
        out["lines"] += gone
        if dry:
            continue
        try:
            if keep.strip():
                packed = gzip.compress(keep, 6) if path.endswith(".gz") else keep
                with open(path + ".tmp", "wb") as f:
                    f.write(packed)
                os.utime(path + ".tmp", (changed, changed))
                os.replace(path + ".tmp", path)
                out["bytes"] += max(0, size - len(packed))
                out["trimmed"] += 1
            else:
                os.remove(path)
                out["bytes"] += size
                out["files"] += 1
        except (OSError, IOError):
            pass
    if data:
        keep, gone = _without_task(data, session, t0, t1)
        out["lines"] += gone
        if gone and not dry:
            if keep.strip() and not keep.endswith(b"\n"):
                keep += b"\n"
            try:
                with open(log + ".tmp", "wb") as f:
                    f.write(keep if keep.strip() else b"")
                os.replace(log + ".tmp", log)
                out["bytes"] += len(data) - len(keep)
            except (OSError, IOError):      # Windows, while another program reads the log: it stays this time
                try:
                    os.remove(log + ".tmp")
                except (OSError, IOError):
                    pass
    if out["lines"] and not dry:
        for name in HISTORY_NOTES:      # the window's notes on the history's files: it makes them anew
            try:
                os.remove(os.path.join(history_dir(project), name))
            except (OSError, IOError):
                pass
    return out


def clear_history(project, cutoff=None, dry=False):
    """Delete the history before `cutoff` (a time; None: all of it). Whole tasks only: a task that began before the
    cutoff goes, one that began at it or later stays. The task that is running now always stays. Returns {"files":
    files deleted, "trimmed": files that lost a part, "bytes": bytes freed}."""
    import gzip
    freed, gone, trimmed, unreadable = 0, 0, 0, []
    limit = float("inf") if cutoff is None else float(cutoff)
    for path, size, began, changed in history_files(project):
        if changed < limit:                 # its last line was written before the cutoff: all of it goes
            keep = b""
        elif began >= limit:
            continue                        # all of it is newer
        else:
            try:
                keep = _lines_from(_read_history_file(path), limit)
            except (OSError, IOError, ValueError, EOFError):
                unreadable.append(os.path.basename(path))       # a damaged file across the point: it stays
                continue
        if dry:
            freed += size if not keep else 0
            gone += 0 if keep else 1
            trimmed += 1 if keep else 0
            continue
        try:
            if keep:
                packed = gzip.compress(keep, 6) if path.endswith(".gz") else keep
                with open(path + ".tmp", "wb") as f:
                    f.write(packed)
                os.utime(path + ".tmp", (changed, changed))
                # the file's name is the time of its first line: the shorter file gets its own
                try:
                    began = float(json.loads(keep.split(b"\n", 1)[0].decode("utf-8", "replace")).get("ts"))
                    stem = time.strftime("%Y%m%d-%H%M%S", time.localtime(began))
                    target = os.path.join(os.path.dirname(path), stem + os.path.basename(path)[15:])
                except (ValueError, TypeError, AttributeError, OverflowError, OSError):
                    target = path
                os.replace(path + ".tmp", target)
                if target != path:
                    os.remove(path)
                freed += max(0, size - len(packed))
                trimmed += 1
            else:
                os.remove(path)
                freed += size
                gone += 1
        except (OSError, IOError):
            pass
    # the log of now: the same rule, and the task that is running stays whatever the cutoff
    log = activity_path(project)
    try:
        with open(log, "rb") as f:
            data = f.read()
    except (OSError, IOError):
        data = b""
    if data:
        keep = _lines_from(data, limit, keep_running=True)
        if keep and not keep.endswith(b"\n"):
            keep += b"\n"
        if len(keep) != len(data):
            if dry:
                freed += len(data) - len(keep)
            else:
                try:
                    with open(log + ".tmp", "wb") as f:
                        f.write(keep)
                    os.replace(log + ".tmp", log)
                    freed += len(data) - len(keep)
                except (OSError, IOError):      # Windows, while another program reads the log: it stays this time
                    try:
                        os.remove(log + ".tmp")
                    except (OSError, IOError):
                        pass
    if not dry:
        for name in HISTORY_NOTES:      # the window's notes on the history's files: it makes them anew
            try:
                size = os.path.getsize(os.path.join(history_dir(project), name))
                os.remove(os.path.join(history_dir(project), name))
                freed += size if cutoff is None else 0
            except (OSError, IOError):
                pass
        try:
            os.rmdir(history_dir(project))          # empty now: no folder left behind
        except (OSError, IOError):
            pass
    return {"files": gone, "trimmed": trimmed, "bytes": freed, "unreadable": unreadable}


def history_when(text):
    """The time a `--clear-history` word means: "all" -> None; "30d", "2w", "6m", "1y" -> that long ago; a date
    "2026-11-01" -> its first minute. Raises ValueError for anything else."""
    word = str(text or "").strip().lower()
    if word in ("all", "everything"):
        return None
    m = re.match(r"^(\d{1,5})\s*(d|day|days|w|week|weeks|m|month|months|y|year|years)$", word)
    if m:
        days = int(m.group(1)) * {"d": 1, "w": 7, "m": 30, "y": 365}[m.group(2)[0]]
        return max(86400.0, time.time() - days * 86400.0)       # never a time before the clock's own start
    return time.mktime(time.strptime(word, "%Y-%m-%d"))


def append_activity(project, entry):
    """Append one line to the activity log (best effort: it never raises, and never holds a hook up). A log that has
    grown past ACTIVITY_ROTATE_BYTES moves into the history when the line starts a task (rotate_activity)."""
    try:
        ensure_dir(project.local_dir)
        path = activity_path(project)
        carry = []
        try:
            size = os.path.getsize(path)
            if size > ACTIVITY_ROTATE_BYTES:
                begins = _task_begins(path, entry)
                if (size > ACTIVITY_FORCE_BYTES and entry.get("kind") not in ("stop", "idle")) or begins:
                    carry = carry_lines(path, begins)       # 7.99: read before the move
                    rotate_activity(project, path)
        except (OSError, IOError, ValueError, TypeError, OverflowError, EOFError):
            carry = []          # the log stays where it is this time; the line is still written
        if carry and not os.path.exists(path):
            try:
                with open(path, "a", encoding="utf-8") as f:
                    for line in carry:
                        f.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")
            except (OSError, IOError, ValueError, TypeError):
                pass
        entry = dict((k, v) for k, v in entry.items() if v not in (None, "", []))
        entry.setdefault("ts", round(time.time(), 2))
        if "session" not in entry:
            # a line a `uak` command writes for the agent that runs it (uak now, uak build, uak start): the session
            # start told Claude Code to hand its session's name via UAK_SESSION (see session_env); for other hooked
            # hosts (Antigravity, Cursor, Codex, etc.) pre-tool records the calling session in shell-sessions.json.
            sid = os.environ.get(SESSION_ENV, "") or _infer_session(project)
            if sid and re.match(r"^[A-Za-z0-9_.:-]{1,100}$", sid):
                entry["session"] = sid
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
    except (OSError, IOError, ValueError, TypeError):
        pass


SESSION_ENV = "UAK_SESSION"
SHELL_SESSIONS_NAME = "shell-sessions.json"


def _norm_actor_id(value):
    """Normalize a subagent conversation/agent ID to a safe short identifier (no slashes, max 64 chars)."""
    s = str(value or "").strip()
    if not s:
        return ""
    if "/" in s:
        s = s.rsplit("/", 1)[-1] or s
    s = re.sub(r"[^A-Za-z0-9_.:-]", "", s)
    return s[:64]


def _short_subagent_label(text, fallback=""):
    """Short 1-3 word display label for an ephemeral or parallel subagent (max 32 chars)."""
    raw = " ".join(str(text or "").replace("_", " ").split()).strip()
    if not raw:
        raw = " ".join(str(fallback or "").replace("_", " ").replace("-", " ").split()).strip()
        if raw.lower().startswith("uak "):
            raw = raw[4:].strip()
    if not raw:
        return ""
    words = raw.split()
    if len(raw) > 32:
        cand = " ".join(words[:3])
        raw = cand if len(cand) <= 32 else _plain(cand, 32)
    return raw[:32]


def _note_shell_session(project, call):
    """10.43: remember which session (and display-only subagent actor) just invoked a `uak` shell command so non-Claude
    hosts attribute `uak now`, `uak report`, `uak start`, `uak build`, and `uak test` lines to the right session and
    subagent instance when multiple agents work in one project. Best effort; never used for policy/security."""
    sid = str(getattr(call, "session", "") or "")
    cmd = str(getattr(call, "command", "") or "")
    if not sid or not cmd or "uak" not in cmd.lower() or not re.match(r"^[A-Za-z0-9_.:-]{1,100}$", sid):
        return
    try:
        path = os.path.join(project.local_dir, SHELL_SESSIONS_NAME)
        now = round(time.time(), 2)
        items = load_json_or(path, [])
        if not isinstance(items, list):
            items = []
        items = [x for x in items if isinstance(x, dict) and now - float(x.get("ts") or 0) <= 45.0]
        rec = {"ts": now, "session": sid, "cmd": cmd[:400]}
        aid = _norm_actor_id(getattr(call, "actor_id", ""))
        if aid:
            rec["id"] = aid
        who = _activity_who(call)
        if who:
            rec["who"] = who
        lbl = str(getattr(call, "actor_label", "") or "").strip()
        if lbl:
            rec["label"] = lbl[:40]
        if getattr(call, "actor_ephemeral", False):
            rec["ephemeral"] = True
        items.append(rec)
        write_json_atomic(path, items[-24:])
    except (OSError, IOError, ValueError, TypeError):
        pass


def _infer_shell_entry(project):
    """Recover the matching shell-sessions.json entry for a `uak` CLI command, or None."""
    if project is None:
        return None
    argv = list(sys.argv[1:])
    sub = next((x for x in argv if x and not x.startswith("-")), "")
    if not sub or sub == "hook":
        return None
    try:
        path = os.path.join(project.local_dir, SHELL_SESSIONS_NAME)
        items = load_json_or(path, [])
        if not isinstance(items, list) or not items:
            return None
        now = time.time()
        sub_rx = re.compile(r"(?:^|[^A-Za-z0-9_-])" + re.escape(sub) + r"(?:$|[^A-Za-z0-9_-])")
        args = [x for x in argv if x != sub and not x.startswith("-") and len(x) >= 2]
        best, best_score = None, (-1, -1.0)
        for item in items:
            if not isinstance(item, dict):
                continue
            ts = float(item.get("ts") or 0)
            if now - ts > 30.0 or ts > now + 5.0:
                continue
            sid = str(item.get("session") or "")
            cmd = str(item.get("cmd") or "")
            if not sid or not sub_rx.search(cmd):
                continue
            hits = sum(1 for a in args if a in cmd)
            score = (hits, ts)
            if score > best_score:
                best, best_score = item, score
        return best
    except (OSError, IOError, ValueError, TypeError):
        return None


def _infer_session(project):
    """Recover the calling agent session for a `uak` CLI command when UAK_SESSION is not in the environment."""
    hit = _infer_shell_entry(project)
    return str(hit.get("session") or "") if isinstance(hit, dict) else ""


def session_env(call):
    """Claude Code gives a session-start hook a file (CLAUDE_ENV_FILE) whose lines it runs before every shell command
    of that session. One line there hands the session's name to the `uak` commands the agent runs, so the lines they
    write (uak now, uak build, uak test) go to the right session when two work in one project. Best effort."""
    path = os.environ.get("CLAUDE_ENV_FILE", "")
    sid = str(call.session or "")
    if not path or call.format != "claude" or not re.match(r"^[A-Za-z0-9_.:-]{1,100}$", sid):
        return
    line = "export %s=%s\n" % (SESSION_ENV, sid)
    try:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                if line in f.read():
                    return
        except (OSError, IOError):
            pass
        with open(path, "a", encoding="utf-8") as f:
            f.write(line)
    except (OSError, IOError, ValueError):
        pass


# What Claude Code hands to the "request" hook is not always the human's words: a background helper reporting back,
# a scheduled task and a message from another session come the same way. Those are the program's own notices and
# start no task. They are told by their shape; anything else is a request, also one that begins with "[" or "<"
# (a pasted log line, a heart).
_NOTICE_TAG_RX = _rx(r"^<([a-z][a-z0-9_-]{1,40})(?:\s[^>]*)?>")
_NOTICE_TAGS = frozenset(("task-notification", "system-reminder", "command-name", "command-message", "command-args",
                          "local-command-stdout", "local-command-stderr", "local-command-caveat", "bash-input",
                          "bash-stdout", "bash-stderr", "user-memory-input", "wake", "webhook-payload",
                          "child-session-event", "teammate-message", "channel", "event"))


def program_notice(prompt):
    """True when a "request" is a notice the agent program wrote itself, not the human."""
    head = str(prompt or "").lstrip()
    if head.startswith("[SYSTEM NOTIFICATION") or head.startswith("[Request interrupted"):
        return True
    m = _NOTICE_TAG_RX.match(head)
    if not m:
        return False
    return m.group(1) in _NOTICE_TAGS or head.rstrip().endswith("</%s>" % m.group(1))


def _plain(text, limit):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _file_name(path):
    return os.path.basename(str(path or "").replace("\\", "/").rstrip("/")) or str(path or "")


def role_plain(who):
    """A role id as people say it: uak-gameplay-engineer -> the Gameplay engineer."""
    w = str(who or "").strip().lower()
    if w.startswith("uak-"):
        w = w[4:]
    names = {"code-reviewer": "the code reviewer", "kit-doctor": "the Kit Doctor", "qa-engineer": "the QA engineer",
             "ui-engineer": "the UI engineer"}
    if w in names:
        return names[w]
    if not w:
        return "a specialist"
    words = w.replace("_", "-").split("-")
    return "the " + " ".join([words[0].capitalize()] + words[1:])


_SHELL_PLAIN = (
    # (program names, {first argument: (kind, what)}, (kind, what) for anything else)
    (("git",), {"status": ("vcs", "Looking at what changed"), "diff": ("vcs", "Looking at what changed"),
                "log": ("vcs", "Reading the change history"), "show": ("vcs", "Reading the change history"),
                "blame": ("vcs", "Reading the change history"), "add": ("vcs", "Getting files ready to commit"),
                "commit": ("vcs", "Saving a commit"), "push": ("vcs", "Sending the change to the team"),
                "pull": ("vcs", "Getting the team's changes"), "fetch": ("vcs", "Getting the team's changes"),
                "checkout": ("vcs", "Switching branch"), "switch": ("vcs", "Switching branch"),
                "merge": ("vcs", "Merging changes"), "rebase": ("vcs", "Merging changes"),
                "stash": ("vcs", "Putting changes aside")}, ("vcs", "Using git")),
    (("p4",), {"edit": ("vcs", "Checking out files"), "add": ("vcs", "Adding files to Perforce"),
               "submit": ("vcs", "Sending the change to the team"), "sync": ("vcs", "Getting the team's changes"),
               "opened": ("vcs", "Looking at what changed"), "status": ("vcs", "Looking at what changed"),
               "diff": ("vcs", "Looking at what changed"), "changes": ("vcs", "Reading the change history"),
               "describe": ("vcs", "Reading the change history"), "revert": ("vcs", "Undoing changes")},
     ("vcs", "Using Perforce")),
    (("cm",), {}, ("vcs", "Using Plastic SCM")),
    (("grep", "egrep", "fgrep", "rg", "ag", "findstr", "select-string", "sls", "find", "fd"), {},
     ("search", "Searching the project")),
    (("ls", "dir", "tree", "get-childitem", "gci", "pwd", "stat", "du", "wc"), {}, ("read", "Looking at the folders")),
    (("rm", "del", "erase", "remove-item", "ri", "rmdir", "rd"), {}, ("edit", "Deleting files")),
    (("mv", "move", "move-item", "cp", "copy", "copy-item", "mkdir", "md", "new-item", "touch"), {},
     ("edit", "Moving files around")),
    (("curl", "wget", "invoke-webrequest", "iwr", "invoke-restmethod"), {}, ("web", "Looking something up online")),
    (("build", "runuat", "unrealbuildtool", "ubt", "msbuild", "dotnet", "make", "cmake", "ninja"), {},
     ("build", "Building")),
    (("unrealeditor", "unrealeditor-cmd", "ue4editor", "ue4editor-cmd"), {}, ("editor", "Starting the Unreal editor")),
)
_SHELL_READERS = frozenset(("cat", "head", "tail", "less", "more", "type", "get-content", "gc", "bat", "sed", "awk",
                            "jq", "nl"))
_UAK_PLAIN = {
    "build": ("build", "Building the project"), "test": ("test", "Running tests"),
    "editor": ("editor", "Starting the Unreal editor"), "save": ("editor", "Saving Unreal assets"),
    "py": ("editor", "Running a script in the Unreal editor"),
    "console": ("editor", "Sending a command to the Unreal editor"),
    "graph-selftest": ("editor", "Checking the Blueprint tools"), "doctor": ("shell", "Checking the setup"),
    "impact": ("search", "Checking what depends on this"), "logs": ("read", "Reading the game's log"),
    "backup": ("shell", "Saving a backup copy"), "package": ("build", "Packaging the game"),
    "server": ("editor", "Starting a game server"), "clients": ("editor", "Starting game clients"),
    "gen-project-files": ("build", "Making the project files"), "clangdb": ("build", "Making the code index"),
    "pystub": ("search", "Looking up the editor's Python commands"),
    "report": ("plan", "Working on the report"),            # 7.8: the report goes to the window this way
    "problems": ("shell", "Writing down kit problems"),
}


def describe_shell(command):
    """(kind, what, detail) for a shell line in plain words, or None for one that is not news (`uak now`, which
    writes its own line, and `uak overlay`)."""
    command = str(command or "")
    try:
        commands = line_commands(command)
    except Exception:  # noqa: BLE001 - a line the reader cannot split is still "a command"
        commands = []
    detail = _plain(command, 70)
    for words in commands[:6]:
        if not words:
            continue
        name = _program_name(words[0].strip("\"'"))
        args = [w.strip("\"'") for w in words[1:]]
        if name in ("cd", "chdir", "pushd", "popd", "set-location", "sl", "export", "set", "echo", "true"):
            continue
        if name in ("python", "python3", "py", "sh", "bash", "cmd", "pwsh", "powershell", "env", "timeout") and args:
            inner = [a for a in args if not a.startswith("-") and not re.match(r"^(?:/[A-Za-z]|\d+)$", a)]
            if inner and _program_name(inner[0]) in _UAK_PROGRAMS:
                name, args = "uak", args[args.index(inner[0]) + 1:]
        if name in _UAK_PROGRAMS:
            sub = next((a for a in args if not a.startswith("-")), "")
            if sub in ("now", "overlay"):
                return None
            if sub == "backup" and "--restore" in args:
                kind = "shell"
                what = "Undoing the task" if "--task" in args else "Restoring a backup copy"
            elif sub == "editor":
                ed_act = next((x.lower() for x in args[args.index(sub) + 1:] if not x.startswith("-")), "open")
                kind = "editor"
                what = {"close": "Closing the Unreal editor",
                        "restart": "Restarting the Unreal editor",
                        "cleanup": "Cleaning up a crashed Unreal session",
                        "popups": "Checking Unreal editor popups",
                        "popup": "Handling an Unreal editor popup"}.get(ed_act, "Starting the Unreal editor")
            else:
                kind, what = _UAK_PLAIN.get(sub, ("shell", "Checking the project's state"))
            rest = [a for a in args[args.index(sub) + 1:] if not a.startswith("-")] if sub in args else []
            return kind, what, _plain(" ".join(rest), 60) if sub in ("test", "impact", "build", "console", "py") else ""
        for names, subs, default in _SHELL_PLAIN:
            if name in names:
                sub = next((a for a in args if not a.startswith("-")), "")
                kind, what = subs.get(sub.lower(), default)
                return kind, what, detail
        if name in _SHELL_READERS:
            target = next((a for a in reversed(args) if not a.startswith("-") and ("." in a or "/" in a)), "")
            return "read", ("Reading %s" % _file_name(target)) if target else "Reading a file", detail
        return "shell", "Running a command", detail
    return "shell", "Running a command", detail


# 7.91, the owner: "It would be cool if there was a way to get a better description of what it was doing instead of
# 'working in the unreal editor' that's too vague". The editor link's call in plain words: what is done (from the
# tool's name: AgentKitBridge's ue_* tools by name, Epic's toolsets by their verb and noun), to what (the asset, actor,
# graph or object its arguments name), and where (the tool) as the line below.
_EDITOR_BRIDGE_WORDS = {
    "ue_status": "Checking the Unreal editor", "ue_run_python": "Running a Python script in the editor",
    "ue_console": "Sending a console command to the editor", "ue_find_assets": "Looking for assets",
    "ue_asset_info": "Looking at an asset", "ue_level_actors": "Listing what is in the level",
    "ue_selected": "Looking at what is selected in the editor",
    "ue_live_coding_compile": "Compiling the C++ in the running editor", "ue_log_tail": "Reading the editor's log",
    "ue_run_tests": "Running tests in the editor", "ue_graph_list": "Listing the graphs of a Blueprint",
    "ue_graph_nodes": "Reading a Blueprint graph", "ue_graph_export": "Reading a Blueprint graph",
    "ue_graph_import": "Adding nodes to a Blueprint graph", "ue_graph_edit": "Changing a Blueprint graph",
    "ue_graph_compile": "Compiling a Blueprint", "ue_graph_screenshot": "Taking a picture of a Blueprint graph",
    "list_toolsets": "Looking at what the editor can do", "describe_toolset": "Looking at what the editor can do",
    "describe_toolsets": "Looking at what the editor can do", "describe_tools": "Looking at what the editor can do",
    "unreal_mcp_status": "Checking the Unreal editor", "execute_python": "Running a Python script in the editor",
    "execute_tool_script": "Running a script of editor tools"}
_EDITOR_VERBS = (
    (("get", "list", "find", "search", "describe", "query", "read", "inspect", "count", "show", "fetch", "lookup",
      "is", "has", "check", "validate", "export", "dump"), "Looking at"),
    (("spawn", "place"), "Placing"),
    (("add", "create", "new", "make", "duplicate", "import", "insert", "clone", "copy"), "Adding"),
    (("delete", "remove", "destroy", "clear", "unlink"), "Removing"),
    (("connect", "link", "wire", "attach"), "Connecting"),
    (("compile", "build", "bake", "rebuild"), "Compiling"),
    (("save",), "Saving"),
    (("open", "load", "focus", "select"), "Opening"),
    (("run", "execute", "play", "simulate", "start", "invoke", "call", "trigger"), "Running"),
    (("capture", "screenshot", "render", "snapshot"), "Taking a picture of"),
    (("set", "update", "modify", "change", "edit", "rename", "move", "rotate", "scale", "apply", "assign", "replace",
      "reparent", "arrange", "align", "configure", "enable", "disable", "toggle", "fix", "bind", "transform"),
     "Changing"))
_EDITOR_NOUNS = {"bp": "Blueprint", "blueprint": "Blueprint", "blueprints": "Blueprints", "umg": "widget",
                 "wbp": "widget", "bt": "behavior tree", "ai": "AI", "pie": "play in editor", "ui": "UI",
                 "vfx": "effect", "niagara": "Niagara", "sm": "static mesh", "sk": "skeletal mesh", "mat": "material",
                 "mi": "material instance", "cvar": "console variable", "uobject": "object"}
_EDITOR_TARGET_KEYS = ("blueprint_path", "blueprint", "blueprint_name", "asset_path", "asset", "asset_name",
                       "object_path", "object", "actor_label", "actor_name", "actor", "level", "level_name", "map",
                       "material", "material_path", "mesh", "mesh_path", "widget", "class_name", "class", "target",
                       "path", "name")


def _editor_name(value):
    """The short name of an asset, actor or object path: /Game/Doors/BP_Door.BP_Door_C -> BP_Door."""
    text = str(value or "").strip().strip("'\"")
    if not text or len(text) > 300:
        return ""
    if ":" in text and not re.match(r"^[A-Za-z]:[\\/]", text):
        # an object inside another (/Game/Maps/Vault.Vault:PersistentLevel.BP_Door_2): the object's own name
        return re.sub(r"_C$", "", text.rsplit(":", 1)[-1].split(".")[-1])[:60]
    last = re.split(r"[\\/]", text.rstrip("/\\"))[-1]
    last = last.split(".")[0] if "." in last and not re.search(r"\.(cpp|h|py|ini)$", last, re.I) else last
    last = re.sub(r"_C$", "", last)
    return last[:60]


def _editor_target(args):
    """The asset, actor or object the call's arguments are about, by its short name."""
    if not isinstance(args, dict):
        return ""
    for key in _EDITOR_TARGET_KEYS:
        value = args.get(key)
        if isinstance(value, list) and value and isinstance(value[0], (str, dict)):
            value = value[0]
        if isinstance(value, dict):
            value = next((value.get(k) for k in ("path", "name", "label", "asset_path") if value.get(k)), "")
        if isinstance(value, str) and value.strip():
            return _editor_name(value)
    return ""


def _article(noun):
    return ("an " if noun[:1].lower() in "aeiou" else "a ") + noun if noun and not noun.endswith("s") else noun


def describe_editor(tool, inp):
    """7.91: one editor-link call in plain words: {"kind": "editor", "what", "detail"}."""
    inp = inp if isinstance(inp, dict) else {}
    toolset = str(inp.get("toolset_name") or inp.get("toolset") or "")
    inner = str(inp.get("tool_name") or "") if tool == "call_tool" else ""
    args = inp.get("arguments") if isinstance(inp.get("arguments"), dict) else \
        inp.get("args") if isinstance(inp.get("args"), dict) else inp
    name = inner or tool
    m = re.match(r"^((?:[A-Za-z0-9]+(?:Tools|Toolsets?)[._])+)(\w+)$", name)
    if m:                                   # <Toolset>.<Tool> or <Toolset>_<Tool> (tool search off)
        toolset, name = toolset or m.group(1).rstrip("._"), m.group(2)
    where = "In the Unreal editor: " + ".".join(x for x in (toolset, name) if x)
    target = _editor_target(args)
    if name in _EDITOR_BRIDGE_WORDS:
        what = _EDITOR_BRIDGE_WORDS[name]
        if name == "ue_console" and isinstance(args.get("command"), str):
            target = _plain(args["command"], 40)
        elif name in ("ue_run_python", "execute_python"):
            code = str(args.get("code") or args.get("script") or "")
            first = next((ln.strip("# ").strip() for ln in code.splitlines() if ln.strip().startswith("#")), "")
            target = _plain(first, 50)
        elif name == "ue_graph_edit" and isinstance(args.get("ops"), list):
            what = "Changing a Blueprint graph (%d change%s)" % (len(args["ops"]), "" if len(args["ops"]) == 1 else "s")
        elif name == "ue_find_assets":
            target = _plain(args.get("name_contains") or args.get("class_name") or args.get("path") or "", 40)
        graph = args.get("graph") if isinstance(args.get("graph"), str) else ""
        if target and graph and name.startswith("ue_graph"):
            target = "%s, %s" % (target, graph)
        return {"kind": "editor", "what": "%s: %s" % (what, target) if target else what, "detail": where}
    words = [w.lower() for w in _TOOL_WORDS_RX.findall(name)]
    verb, rest = "", words
    for i, w in enumerate(words[:2]):
        verb = next((v for keys, v in _EDITOR_VERBS if w in keys), "")
        if verb:
            rest = words[i + 1:]
            break
    noun = " ".join(_EDITOR_NOUNS.get(w, w) for w in rest if w not in ("to", "the", "a", "an", "of", "for", "in"))
    if not noun:
        base = re.sub(r"(?i)toolsets?$|tools$", "", toolset.split(".")[-1])
        noun = " ".join(_EDITOR_NOUNS.get(w.lower(), w.lower()) for w in _TOOL_WORDS_RX.findall(base))
    if not verb:
        what = "Using the editor tool %s" % (name or "of " + (noun or "the editor"))
    elif verb in ("Adding",):
        what = "Adding %s%s" % (_article(noun) if noun else "something", " to " + target if target else "")
        target = ""
    elif verb == "Placing":
        what = "Placing %s in the level" % (_article(noun) if noun else "an actor")
    elif verb in ("Compiling", "Saving", "Opening", "Taking a picture of") and target:
        what, target = "%s %s" % (verb, target), ""
    elif verb == "Removing":
        what = "Removing %s%s" % (_article(noun) if noun else "something", " from " + target if target else "")
        target = ""
    elif verb == "Connecting":
        what = "Connecting %s%s" % (noun or "nodes", " in " + target if target else "")
        target = ""
    elif verb == "Running":
        what = "Running %s in the editor" % (noun or "a tool")
    else:
        what = "%s %s%s" % (verb, noun or "the editor", " of " + target if target else "")
        target = ""
    what = what[:1].upper() + what[1:]
    return {"kind": "editor", "what": _plain("%s: %s" % (what, target) if target else what, 100), "detail": where}


def describe_call(call, project):
    """One tool call in plain words for the overlay: {"kind", "what", "detail", "files", "target"}, or None for a
    call that is not news. Never raises on odd input: every field is read as text."""
    tool = str(call.tool or "")
    low = tool.lower()
    inp = call.input if isinstance(call.input, dict) else {}

    def rel(path):
        path = str(path or "")
        full = path if os.path.isabs(path) else os.path.join(call.cwd or project.dir, path)
        try:
            out = os.path.relpath(full, project.dir)
        except ValueError:
            return _file_name(path)
        return _file_name(path) if out.startswith("..") else out.replace(os.sep, "/")

    def text(*keys):
        for k in keys:
            if isinstance(inp.get(k), str) and inp[k].strip():
                return inp[k].strip()
        return ""

    if low in ("toolsearch", "readnotifications", "tasklist", "taskget", "taskoutput", "listmcpresources",
               "list_resources", "list_skills", "list_triggers", "get_trigger",
               "wait_agent", "collaborationwait_agent", "collaboration_wait_agent"):
        return None
    if low == "manage_subagents":
        action = str(inp.get("Action") or inp.get("action") or "").strip().lower()
        if action in ("", "list"):
            return None
        return {"kind": "delegate",
                "what": "Stopping subagents" if action == "kill_all" else "Stopping a subagent",
                "detail": ""}
    if low in ("close_agent", "collaborationclose_agent", "collaboration_close_agent"):
        return {"kind": "delegate", "what": "Stopping a subagent",
                "detail": _plain(text("id", "agent_id", "target"), 80)}
    if low in ("resume_agent", "collaborationresume_agent", "collaboration_resume_agent"):
        return {"kind": "delegate", "what": "Resuming a subagent",
                "detail": _plain(text("id", "agent_id", "target"), 80)}
    if low == "manage_task" and call.kind != "shell":
        action = str(inp.get("Action") or inp.get("action") or "").strip().lower()
        if action in ("", "list", "status"):
            return None
        return {"kind": "shell", "what": "Stopping a background command", "detail": ""}
    if low in ("invoke_subagent", "start_subagent"):
        subs = inp.get("Subagents") if isinstance(inp.get("Subagents"), list) and inp.get("Subagents") else [inp]
        subs = [s for s in subs if isinstance(s, dict)]
        if len(subs) > 1:
            labels = [_short_subagent_label(s.get("Role") or s.get("role"),
                                            s.get("TypeName") or s.get("type_name") or "") for s in subs]
            labels = [x for x in labels if x]
            return {"kind": "delegate", "what": "Handing work to %d helpers" % len(subs),
                    "detail": _plain(", ".join(labels), 80), "target": ""}
        sub = subs[0] if subs else {}
        target = str(sub.get("TypeName") or sub.get("type_name") or sub.get("subagent_type") or
                     sub.get("name") or "").strip()
        role_lbl = str(sub.get("Role") or sub.get("role") or "").strip()
        if target.lower().startswith("uak-"):
            what = "Handing work to %s" % role_plain(target)
        else:
            lbl = _short_subagent_label(role_lbl, target)
            what = ("Handing work to %s" % lbl) if lbl else "Handing work to a helper"
        return {"kind": "delegate", "what": what,
                "detail": _plain(role_lbl or str(sub.get("Prompt") or sub.get("prompt") or ""), 80),
                "target": target if target.lower().startswith("uak-") else ""}
    if low == "define_subagent":
        name = str(inp.get("name") or inp.get("Name") or "").strip()
        return {"kind": "delegate", "what": "Defining helper %s" % (_short_subagent_label(name, "agent") or "agent"),
                "detail": _plain(text("description", "Description"), 80)}
    if low in ("send_message", "sendmessage",
               "send_input", "collaborationsend_input", "collaboration_send_input"):
        return {"kind": "delegate",
                "what": "Reporting back to the Director" if call.subagent else "Messaging a subagent",
                "detail": _plain(text("Message", "message", "Recipient", "recipient", "target", "id"), 80)}
    if low == "update_focus":
        focus = text("focus", "Focus")
        return {"kind": "think", "what": _plain(focus, 80), "detail": ""} if focus else None
    if low in ("schedule", "create_trigger", "update_trigger", "delete_trigger", "run_workflow",
               "croncreate", "remotetrigger", "schedulewakeup"):
        what = {"run_workflow": "Running a workflow", "update_trigger": "Updating a scheduled task",
                "delete_trigger": "Deleting a scheduled task", "schedulewakeup": "Scheduling a wakeup"}.get(
            low, "Scheduling a task")
        return {"kind": "delegate", "what": what, "detail": _plain(text("prompt", "workflow", "name", "trigger_id"), 70)}
    if low == "enterworktree":
        return {"kind": "vcs", "what": "Creating an isolated worktree", "detail": _plain(text("name", "branch"), 70)}
    if low == "taskstop":
        return {"kind": "shell", "what": "Stopping a background task", "detail": _plain(text("task_id", "taskId", "id"), 70)}
    if low in ("save_skill", "update_skill", "delete_skill"):
        what = {"save_skill": "Saving a skill", "update_skill": "Updating a skill",
                "delete_skill": "Deleting a skill"}[low]
        return {"kind": "plan", "what": what, "detail": _plain(text("name", "Name", "skill_dir"), 70)}
    if low == "generate_image":
        return {"kind": "plan", "what": "Generating an image", "detail": _plain(text("ImageName", "Prompt"), 70)}
    if low == "read_resource":
        return {"kind": "read", "what": "Reading a resource", "detail": _plain(text("uri", "Uri", "name"), 70)}
    if low in ("agent", "task", "spawn_agent", "collaborationspawn_agent", "collaboration_spawn_agent"):
        target = text("agent_type", "subagent_type")
        what = ("Handing work to %s" % role_plain(target)) if target.lower().startswith("uak-") else \
            "Handing work to a helper"
        return {"kind": "delegate", "what": what, "detail": _plain(text("nickname", "description", "message", "prompt"), 80),
                "target": target if target.lower().startswith("uak-") else ""}
    if low in _TODO_TOOLS:
        step = ""
        todos = next((inp[k] for k in ("todos", "todoList", "plan", "steps") if isinstance(inp.get(k), list)), None)
        if low == "manage_todo_list" and str(inp.get("operation") or "write").lower() == "read":
            todos = None                    # Copilot reading its list back changes nothing
        if isinstance(todos, list):
            doing = [t for t in todos if isinstance(t, dict) and _todo_status(t.get("status")) == "in_progress"]
            step = (doing[0].get("activeForm") if isinstance(doing[0].get("activeForm"), str) else "") or \
                _todo_text(doing[0]) if doing else "%d steps" % len(todos)
        out = {"kind": "plan", "what": "Planning the steps" if low != "taskupdate" else "Updating the plan",
               "detail": _plain(step or text("activeForm", "subject"), 80)}
        if isinstance(todos, list):         # 6.5: the agent's whole step list, for the overlay's checklist
            out["todos"] = [dict({"text": _plain(_todo_text(t), 90), "status": _todo_status(t.get("status"))},
                                 **({"id": str(t["id"])} if isinstance(t.get("id"), (str, int)) else {}))
                            for t in todos[:40] if isinstance(t, dict)]
            if inp.get("merge") is True:
                out["merge"] = True         # 7.98: Cursor's todo_write with merge: only the steps it names change
        return out
    if low in ("askuserquestion", "ask_question", "ask_user", "request_user_input"):
        first = ""
        if isinstance(inp.get("questions"), list) and inp["questions"] and isinstance(inp["questions"][0], dict):
            first = str(inp["questions"][0].get("question") or "")
        elif isinstance(inp.get("question"), str):
            first = inp["question"]
        return {"kind": "wait", "what": "Asking you a question", "detail": _plain(first, 90)}
    if low == "notify_user":
        msg = str(inp.get("Message") or inp.get("message") or "")
        if inp.get("BlockedOnUser") is True or inp.get("blocked_on_user") is True:
            out = {"kind": "wait", "what": "Waiting for your answer", "detail": _plain(msg, 90)}
            review = inp.get("PathsToReview") if isinstance(inp.get("PathsToReview"), list) else []
            plan_p = next((p for p in review if isinstance(p, str) and is_agent_plan_file(p)), "")
            if plan_p:
                if _attach_plan_todos(out, plan_text({"path": plan_p}, project=project), project.dir):
                    out["what"] = "Waiting for you to approve the plan"
            return out
        return {"kind": "think", "what": _plain(msg, 80) if msg.strip() else "Updating you", "detail": ""}
    if low == "exitplanmode":
        out = {"kind": "wait", "what": "Waiting for you to approve the plan", "detail": ""}
        _attach_plan_todos(out, plan_text(inp, project=project), project.dir)
        return out
    if low in ("skill", "lookup_skill", "lookup_skills", "get_skill_resources"):
        detail = text("skill", "skill_name", "name")
        if not detail and isinstance(inp.get("skill_names"), list) and inp["skill_names"]:
            detail = ", ".join(str(x) for x in inp["skill_names"][:3] if x)
        return {"kind": "read", "what": "Opening a how-to guide", "detail": _plain(detail, 60)}
    # 10.55 (M31): check editor MCP calls BEFORE generic grep/search/find substring regex so tools like
    # ue_find_assets and search_symbols report as editor actions ("Looking for assets") instead of generic searches.
    if call.kind == "editor" or (call.mcp_server and editor_server_name(call.mcp_server)):
        return describe_editor(call.mcp_tool or "", inp)
    if low in ("webfetch", "websearch", "search_web", "read_url_content") or \
            re.search(r"web_?(?:fetch|search)|search_?web|read_url|browser|google", low):
        where = text("query", "Query", "url", "Url", "prompt")
        if not where and isinstance(inp.get("queries"), list) and inp["queries"]:
            where = str(inp["queries"][0] or "")
        if not where and isinstance(inp.get("urls"), list) and inp["urls"]:
            where = str(inp["urls"][0] or "")
        m = re.match(r"^https?://([^/]+)", where)
        return {"kind": "web", "what": "Looking something up online", "detail": _plain(m.group(1) if m else where, 70)}
    if low in ("grep", "glob") or re.search(r"grep|glob|search|find", low):
        pattern = text("pattern", "Pattern", "query", "glob", "Query")
        return {"kind": "search", "what": ("Searching for “%s”" % _plain(pattern, 32)) if pattern else
                "Searching the project", "detail": _plain(text("path", "glob", "SearchPath", "SearchDirectory"), 60)}
    if call.kind == "edit" and call.paths and all(is_agent_plan_file(x) for x in call.paths):
        # 7.9 / 10.55 (O7): the agent's own plan file (not a project edit); keep Markdown plan scraping out of hot
        # PreToolUse Write/Edit paths (ExitPlanMode / notify_user / Antigravity PostToolUse parse the final plan).
        return {"kind": "plan", "what": "Writing the plan", "detail": _file_name(call.paths[0])}
    if call.format == "antigravity" and call.kind == "edit" and call.paths and \
            all(is_antigravity_brain_file(x) for x in call.paths):
        # Antigravity internal brain artifacts (walkthrough.md, task.md, scratch/) are agent notes, not project edits
        return {"kind": "think", "what": "Writing %s" % _file_name(call.paths[0]), "detail": ""}
    if call.kind == "edit":
        paths = [rel(x) for x in call.paths[:6]]
        name = _file_name(paths[0]) if paths else "a file"
        verb = "Writing" if low in ("write", "create", "create_file", "write_file", "write_to_file") else "Editing"
        return {"kind": "edit", "what": "%s %s" % (verb, name) if len(paths) < 2 else "%s %d files" % (verb, len(paths)),
                "detail": paths[0] if paths else "", "files": [{"path": x, "mode": "edit"} for x in paths]}
    if call.kind == "shell":
        got = describe_shell(call.command)
        if got is None:
            return None
        return {"kind": got[0], "what": got[1], "detail": got[2]}
    if call.mcp_server and _server_key(call.mcp_server) == "visualize":
        # a picture the agent draws in Claude Code's desktop app (7.8: the report is never one: it goes to the window)
        if str(call.mcp_tool or "").lower() != "show_widget":
            return None
        return {"kind": "plan", "what": "Drawing a picture for you", "detail": _plain(text("title"), 60)}
    if call.mcp_server:
        return {"kind": "web", "what": "Using the %s tools" % _plain(call.mcp_server, 30),
                "detail": _plain(call.mcp_tool, 60)}
    if call.kind == "read" or low in ("read", "view", "ls", "notebookread"):
        paths = [rel(x) for x in call.paths[:6]] or [rel(x) for x in (text("file_path", "path", "AbsolutePath"),) if x]
        if low == "ls" or not paths:
            return {"kind": "read", "what": "Looking at the folders", "detail": paths[0] if paths else ""}
        return {"kind": "read", "what": "Reading %s" % _file_name(paths[0]), "detail": paths[0],
                "files": [{"path": x, "mode": "read"} for x in paths]}
    return {"kind": "think", "what": "Working", "detail": _plain(tool, 40)}


_DIRECTOR_NAMES = frozenset(("director", "uak-director", "main", "unknown", ""))


def _activity_who(call):
    who = str(_who(call) or "").strip()
    return "" if who.lower() in _DIRECTOR_NAMES else who


# -- 9.8: what each edit changed, for the overlay --------------------------------------------------------------------
# The owner: "when you hover over files in the overview window, you can click to see exactly what changed in each file
# along with the description of why it was changed". The hook sees an edit before it is made: the tool's own input
# (the text taken out and the text put in, or the whole new file) and the file as it is. One line per edited file
# goes to AgentKit/.local/changes.jsonl: {"ts" (the activity line's), "session", "who", "path", "tool", "lines":
# [[tag, old line number, new line number, text]] (tag " " kept, "-" removed, "+" added, "@" a gap), "cut" (lines
# left out), "note"}. The overlay shows it with the action's what and why. Never the project's files themselves:
# only what an agent's edit tool was about to change. Best effort: an edit is never held up or refused for it.
CHANGES_LOG_NAME = "changes.jsonl"
CHANGES_ROTATE_BYTES = 6 * 1024 * 1024      # then the file becomes changes.1.jsonl (the one before goes)
CHANGE_MAX_LINES = 400                      # lines of one change that are kept
CHANGE_MAX_CHARS = 240                      # of one line
CHANGE_FILE_MAX = 2 * 1024 * 1024           # a larger file is not read for its line numbers
_CHANGE_PAIRS = (("old_string", "new_string"), ("old_str", "new_str"), ("oldString", "newString"),
                 ("before", "after"),               # 9.9: Goose's edit tool
                 ("old_text", "new_text"), ("oldText", "newText"), ("search", "replace"),
                 ("TargetContent", "ReplacementContent"),
                 ("Target", "Replacement"))         # 10.43: Antigravity edit_file
_CHANGE_WHOLE = ("content", "Content", "file_text", "contents", "new_content", "CodeContent", "text")
_CHANGE_NOT_TEXT = (".uasset", ".umap", ".png", ".jpg", ".jpeg", ".wav", ".fbx", ".bin", ".dll", ".exe", ".pak")


def changes_path(project, old=False):
    return os.path.join(project.local_dir, "changes.1.jsonl" if old else CHANGES_LOG_NAME)


def _change_text(path):
    """The file's text as it is now, or None (not there, too large, not text)."""
    try:
        if os.path.getsize(path) > CHANGE_FILE_MAX:
            return None
        with open(path, "rb") as f:
            raw = f.read()
        if b"\x00" in raw[:4096]:
            return None
        return raw.decode("utf-8").replace("\r\n", "\n")
    except (OSError, IOError, UnicodeDecodeError, ValueError):
        return None


def _change_clip(text):
    text = text.rstrip("\r\n").expandtabs(4)
    return text if len(text) <= CHANGE_MAX_CHARS else text[:CHANGE_MAX_CHARS - 1] + "…"


def change_hunk(before, old, new, context=3):
    """One replacement as lines: `old` taken out and `new` put in. With the file's text (`before`) and `old` found
    in it: the real line numbers and `context` lines around it; else the two texts alone, without numbers."""
    old_l, new_l = old.split("\n"), new.split("\n")
    if old == "":
        old_l = []
    if new == "":
        new_l = []
    # what both share at their start and end is not a change (a tool repeats lines to find the place)
    head = 0
    while head < min(len(old_l), len(new_l)) and old_l[head] == new_l[head]:
        head += 1
    tail = 0
    while tail < min(len(old_l), len(new_l)) - head and old_l[-1 - tail] == new_l[-1 - tail]:
        tail += 1
    at = before.find(old) if (before is not None and old) else -1
    out = []
    if at < 0:
        mid_old, mid_new = old_l[head:len(old_l) - tail], new_l[head:len(new_l) - tail]
        return ([[" ", None, None, _change_clip(t)] for t in old_l[:head]] +
                [["-", None, None, _change_clip(t)] for t in mid_old] +
                [["+", None, None, _change_clip(t)] for t in mid_new] +
                [[" ", None, None, _change_clip(t)] for t in old_l[len(old_l) - tail:]])
    lines = before.split("\n")
    if lines and lines[-1] == "":
        lines.pop()                                 # (the file's last line break is no line of its own)
    first = before.count("\n", 0, at)               # 0-based line the old text starts on
    lo = max(0, first + head - context)
    for i in range(lo, first + head):
        out.append([" ", i + 1, i + 1, _change_clip(lines[i])])
    a, b = first + head, first + head
    for t in old_l[head:len(old_l) - tail]:
        out.append(["-", a + 1, None, _change_clip(t)])
        a += 1
    for t in new_l[head:len(new_l) - tail]:
        out.append(["+", None, b + 1, _change_clip(t)])
        b += 1
    end = first + len(old_l) - tail
    for i in range(end, min(len(lines), end + tail + context)):
        out.append([" ", i + 1, b + 1 + (i - end), _change_clip(lines[i])])
    return out


def change_whole(before, after, context=3):
    """A file written whole: every line new (no file before), or what differs from the file as it is."""
    new_l = after.replace("\r\n", "\n").split("\n")
    if new_l and new_l[-1] == "":
        new_l.pop()
    if before is None:
        return [["+", None, i + 1, _change_clip(t)] for i, t in enumerate(new_l)], ""
    old_l = before.split("\n")
    if old_l and old_l[-1] == "":
        old_l.pop()
    if old_l == new_l:
        return [], "written again with the same text"
    if len(old_l) > 4000 or len(new_l) > 4000:
        return [], "the whole file was written (%d lines before, %d now): too long to compare here" % (
            len(old_l), len(new_l))
    import difflib
    out = []
    for group in difflib.SequenceMatcher(None, old_l, new_l, autojunk=False).get_grouped_opcodes(context):
        if out:
            out.append(["@", None, None, ""])
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                out.extend([" ", i1 + k + 1, j1 + k + 1, _change_clip(old_l[i1 + k])] for k in range(i2 - i1))
                continue
            out.extend(["-", i + 1, None, _change_clip(old_l[i])] for i in range(i1, i2))
            out.extend(["+", None, j + 1, _change_clip(new_l[j])] for j in range(j1, j2))
    return out, ""


def change_from_patch(text):
    """9.9: the files and lines of a patch in the "*** Begin Patch" form (Codex's apply_patch, Copilot's): {path:
    [[tag, None, None, text]]}, in the patch's order. The patch names no line numbers ("@@" lines only name a place),
    so the lines have none; a deleted file is one "-" note line."""
    out, path = {}, None        # (a dict keeps its order)
    for line in str(text or "").replace("\r\n", "\n").split("\n"):
        m = re.match(r"^\*\*\* (Add File|Update File|Delete File|Move to):[ \t]*(.+?)[ \t]*$", line)
        if m:
            if m.group(1) == "Move to":
                if path is not None:
                    out[path].append(["@", None, None, ""])
                    out[path].append([" ", None, None, _change_clip("(moved to %s)" % m.group(2))])
                continue
            path = m.group(2)
            out.setdefault(path, [])
            if out[path]:
                out[path].append(["@", None, None, ""])
            if m.group(1) == "Delete File":
                out[path].append(["-", None, None, "(the file is deleted)"])
            continue
        if path is None or line.startswith("*** "):
            continue
        if line.startswith("@@"):
            if out[path]:
                out[path].append(["@", None, None, ""])
            if line[2:].strip():
                out[path].append([" ", None, None, _change_clip(line[2:].strip())])
        elif line[:1] in ("+", "-", " "):
            out[path].append([line[0], None, None, _change_clip(line[1:])])
    return out


def change_records(project, call, ts):
    """The lines for changes.jsonl of one edit call (one per file), from the tool's own input. [] when the call
    names no text (a delete, a move, a tool whose input is not known)."""
    inp = call.input if isinstance(call.input, dict) else {}
    jobs = {}                               # full path -> [("pair", old, new, all) | ("whole", text, append)]
    default = call.paths[0] if getattr(call, "paths", None) else ""

    def full(path):
        path = str(path or default or "")
        if not path:
            return ""
        return path if os.path.isabs(path) else os.path.join(call.cwd or project.dir, path)

    def _low_map(doc):
        return dict((str(k).lower(), v) for k, v in doc.items())

    def pairs_of(doc, path):
        low = _low_map(doc)
        every = bool(low.get("replace_all") or low.get("replaceall") or low.get("allowmultiple"))
        for a, b in _CHANGE_PAIRS:
            va = doc.get(a) if isinstance(doc.get(a), str) else low.get(a.lower())
            vb = doc.get(b) if isinstance(doc.get(b), str) else low.get(b.lower())
            if isinstance(va, str) and isinstance(vb, str):
                jobs.setdefault(full(path), []).append(("pair", va, vb, every))
                return True
        for a, b in (("target_content", "replacement_content"), ("old_content", "new_content"),
                     ("oldcontent", "newcontent")):
            if isinstance(low.get(a), str) and isinstance(low.get(b), str):
                jobs.setdefault(full(path), []).append(("pair", low[a], low[b], every))
                return True
        return False

    found = pairs_of(inp, "")
    inp_low = _low_map(inp)
    for key in ("edits", "changes", "replacementchunks", "replacement_chunks"):
        items = inp_low.get(key)
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                ilow = _low_map(item)
                ipath = (ilow.get("file_path") or ilow.get("filepath") or ilow.get("targetfile") or
                         ilow.get("path") or "")
                found = pairs_of(item, ipath) or found
    if not found and str(call.tool or "").lower() in ("notebookedit", "notebook_edit"):
        nb_mode = str(inp_low.get("edit_mode") or inp_low.get("editmode") or "replace").strip().lower()
        nb_src = inp_low.get("new_source") if isinstance(inp_low.get("new_source"), str) else \
            (inp_low.get("newsource") if isinstance(inp_low.get("newsource"), str) else None)
        nb_cell = inp_low.get("cell_id") or inp_low.get("cell_number") or inp_low.get("cellid") or ""
        if nb_mode == "delete" or isinstance(nb_src, str):
            jobs.setdefault(full(""), []).append(("notebook", nb_mode, nb_src or "", str(nb_cell)))
            found = True
    if not found:
        is_append = bool(inp_low.get("append") is True)
        for key in _CHANGE_WHOLE + ("code_content", "filetext", "newcontent"):
            val = inp.get(key) if isinstance(inp.get(key), str) else inp_low.get(key.lower())
            if isinstance(val, str):
                jobs.setdefault(full(""), []).append(("whole", val, is_append))
                break
    meta = _actor_meta(call)
    out = []
    patch = getattr(call, "patch_text", "") if not jobs else ""
    for name, lines in (change_from_patch(patch) if patch else {}).items():     # 9.9: a patch names its own files
        path = full(name)
        try:
            rel = os.path.relpath(path, project.dir).replace("\\", "/")
        except ValueError:
            rel = path.replace("\\", "/")
        rec = dict({"ts": ts, "session": call.session, "who": _activity_who(call), "path": rel, "tool": call.tool,
                    "lines": lines[:CHANGE_MAX_LINES], "cut": max(0, len(lines) - CHANGE_MAX_LINES), "note": ""},
                   **meta)
        out.append(rec)
    for path, todo in jobs.items():
        if not path:
            continue
        try:
            rel = os.path.relpath(path, project.dir).replace("\\", "/")
        except ValueError:
            rel = path.replace("\\", "/")
        rec = dict({"ts": ts, "session": call.session, "who": _activity_who(call), "path": rel, "tool": call.tool,
                    "lines": [], "cut": 0, "note": ""}, **meta)
        if rel.lower().endswith(_CHANGE_NOT_TEXT):
            rec["note"] = "not a text file: its changes cannot be shown"
            out.append(rec)
            continue
        before = _change_text(path)
        text = before
        lines = []
        for job in todo:
            if job[0] == "notebook":
                _k, nb_mode, nb_src, nb_cell = job
                cell_lbl = ("cell %s" % nb_cell) if nb_cell else "notebook cell"
                if nb_mode == "delete":
                    rec["note"] = "deleted %s" % cell_lbl
                else:
                    rec["note"] = "%s %s" % ("inserted" if nb_mode == "insert" else "updated", cell_lbl)
                    for idx_ln, ln in enumerate(nb_src.replace("\r\n", "\n").splitlines()[:CHANGE_MAX_LINES], 1):
                        lines.append(["+", None, idx_ln, _change_clip(ln)])
                continue
            if job[0] == "whole":
                after = (before + job[1]) if (len(job) > 2 and job[2] and before is not None) else job[1]
                got, note = change_whole(before, after)
                rec["note"] = note
                if before is None and os.path.exists(path):
                    got, rec["note"] = [], "the whole file was written; it was too large or not text to compare"
                lines.extend(got)
                continue
            _kind, old, new, every = job
            if lines:
                lines.append(["@", None, None, ""])
            lines.extend(change_hunk(text, old, new))
            if text is not None and old and old in text:
                text = text.replace(old, new) if every else text.replace(old, new, 1)
                if every and before.count(old) > 1:
                    rec["note"] = "the same change in %d places (the first is shown)" % before.count(old)
        if len(lines) > CHANGE_MAX_LINES:
            rec["cut"] = len(lines) - CHANGE_MAX_LINES
            lines = lines[:CHANGE_MAX_LINES]
        rec["lines"] = lines
        out.append(rec)
    return out


def _actor_meta(call):
    """Display-only subagent identity fields for activity.jsonl / changes.jsonl (empty for the Director)."""
    out = {}
    aid = _norm_actor_id(getattr(call, "actor_id", ""))
    if aid:
        out["id"] = aid
    lbl = str(getattr(call, "actor_label", "") or "").strip()
    if lbl:
        out["label"] = lbl[:40]
    if getattr(call, "actor_ephemeral", False):
        out["ephemeral"] = True
    return out


def note_changes(project, call, ts):
    """Write what an edit call changes to changes.jsonl. Best effort: never raises."""
    try:
        if cfg_get(project.config, "overlay") is False:
            return                          # no window asked for: nothing is kept for it
        recs = change_records(project, call, ts)
        if not recs:
            return
        path = changes_path(project)
        ensure_dir(project.local_dir)
        try:
            if os.path.getsize(path) > CHANGES_ROTATE_BYTES:
                os.replace(path, changes_path(project, old=True))
        except (OSError, IOError):
            pass
        with open(path, "a", encoding="utf-8") as f:
            for rec in recs:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as exc:  # noqa: BLE001 - the window is never worth a failed hook
        hooks_log(project, "changes not written: %s: %s" % (type(exc).__name__, exc))


def clear_changes(project, cutoff, session=None, span=None):
    """With the history: the kept changes older than `cutoff` go (None: all of them); with `span` (t0, t1) only
    those of that time (and of `session`, when named): one task's. Returns the bytes freed."""
    freed = 0
    for path in (changes_path(project, old=True), changes_path(project)):
        try:
            size = os.path.getsize(path)
        except (OSError, IOError):
            continue
        try:
            if cutoff is None and span is None:
                os.remove(path)
                freed += size
                continue
            keep = []
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        doc = json.loads(line)
                        ts = float(doc.get("ts") or 0)
                        if span is not None:
                            gone = span[0] <= ts < span[1] and (not session or doc.get("session") == session)
                        else:
                            gone = ts < cutoff
                        if not gone:
                            keep.append(line if line.endswith("\n") else line + "\n")
                    except (ValueError, TypeError, AttributeError):
                        continue
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(keep)
            os.replace(tmp, path)
            freed += max(0, size - os.path.getsize(path))
        except (OSError, IOError):
            continue
    return freed


def note_activity(project, call, decision="allow", reason="", extra=None):
    """The activity line for one tool call the hook saw: the call in plain words, a question ("wait") when the hook
    asked, a stop ("blocked") when it refused. Best effort."""
    try:
        d = describe_call(call, project)
        if d is None and decision == "ask":
            # 7.91: a question about a call the window has no words for (a `uak now`, a tool it leaves out) is
            # still a question the human must answer
            d = {"kind": "shell", "what": "Using %s" % _plain(call.tool or "a tool", 40), "detail": ""}
        if d is None:
            return
        entry = dict({"agent": call.agent, "who": _activity_who(call), "session": call.session}, **_actor_meta(call))
        if call.tool:
            entry["tool"] = call.tool       # 7.91: the window tells a question's own call from the next one
        if decision == "ask":
            entry.update(kind="wait", what="Waiting for your yes",
                         detail=_plain(d["what"] + (": " + d["detail"] if d.get("detail") else ""), 110))
        elif decision == "deny":
            entry.update(kind="blocked", what="Stopped by a safety rule",
                         detail=_plain(d["what"] + (": " + d["detail"] if d.get("detail") else ""), 110))
        else:
            entry.update(d)
        if isinstance(extra, dict):
            entry.update(extra)
        if d.get("kind") == "edit" and decision != "deny" and not (isinstance(extra, dict) and extra.get("async_wait")):
            # 9.8 / 10.55 (M31): what this edit changes, kept under the same ts; skip async_wait (PermissionRequest)
            # so we do not duplicate the diff already written by PreToolUse.
            entry["ts"] = round(time.time(), 2)
            note_changes(project, call, entry["ts"])
        append_activity(project, entry)
    except Exception as exc:  # noqa: BLE001 - the overlay is never worth a failed hook
        hooks_log(project, "activity not written: %s: %s" % (type(exc).__name__, exc))


def _is_control_slash(prompt):
    """True for bare single-token slash commands (/clear, /model, /exit) that should not auto-open the overlay."""
    s = str(prompt or "").strip()
    return s.startswith("/") and not any(ch.isspace() for ch in s)


def prompt_line(project, call, open_overlay=True):
    """The human's request, as a `prompt` line of the activity log (Claude Code's UserPromptSubmit; 7.7: the "prompt"
    hook of Cursor, Copilot and Gemini CLI). Not a notice of the program itself, not a helper's own prompt.
    Returns True when this user prompt should auto-open the overlay if not open yet."""
    # (9.9: Goose hands the prompt over as "message")
    prompt = str(call.payload.get(call.spec.get("prompt_key") or "prompt") or "").strip()
    if not prompt or call.subagent or _activity_who(call) or program_notice(prompt):
        return False
    line = {"kind": "prompt", "what": _plain(prompt.splitlines()[0], 160), "agent": call.agent,
            "session": call.session}
    if prompt.startswith("/"):
        line["soft"] = True     # a slash command: a task of its own once work follows (/clear, /model: none does)
    append_activity(project, line)
    should_open = not _is_control_slash(prompt)
    if open_overlay and should_open:
        _auto_open_overlay_if_closed(project, call)
    return should_open


def notice_line(project, call):
    """7.91: Claude Code's notice that a question waits for the human (Notification: "permission_prompt", about six
    seconds after the question appeared; "elicitation_dialog": an MCP server asks for input). A "wait" line with the
    notice's own words, unless the window already has this question (a wait line of this session in the last 30
    seconds)."""
    kind = str(call.payload.get("notification_type") or "")
    if kind not in ("permission_prompt", "elicitation_dialog", "elicitation_url_dialog"):
        return
    try:
        my_actor = _norm_actor_id(call.actor_id) or _activity_who(call)
        last = _last_log_line(activity_path(project), session=call.session or None, actor=my_actor)
        if isinstance(last, dict) and last.get("kind") == "wait" and last.get("session") == call.session and \
                time.time() - float(last.get("ts") or 0) < 30:
            return
    except (TypeError, ValueError):
        pass
    words = _plain(str(call.payload.get("message") or ""), 110)
    append_activity(project, dict({"kind": "wait", "agent": call.agent, "who": _activity_who(call),
                                   "session": call.session, "notice": True,
                                   "what": "Waiting for your yes" if kind == "permission_prompt" else
                                   "Waiting for your answer", "detail": words}, **_actor_meta(call)))


def activity_event(project, call):
    """The background "activity" hook (Claude Code, async: it cannot hold the agent up and its answer counts for
    nothing): the human's request, a permission question of Claude Code's own, and every tool call the blocking
    pre-tool hook does not see (reads, searches, hand-offs, the plan)."""
    name = str(call.payload.get("hook_event_name") or "")
    if name == "UserPromptSubmit":
        prompt_line(project, call)
        return
    if name == "PermissionRequest" or (call.format == "codex" and not name):
        try:
            my_actor = _norm_actor_id(call.actor_id) or _activity_who(call)
            last = _last_log_line(activity_path(project), session=call.session or None, actor=my_actor)
            if isinstance(last, dict) and last.get("session") == call.session:
                age = time.time() - float(last.get("ts") or 0)
                if last.get("kind") == "wait" and age < 30:
                    return
                if last.get("kind") in ("stop", "done", "idle", "after") and age < 5:
                    return
        except (TypeError, ValueError):
            pass
        note_activity(project, call, "ask", extra={"async_wait": True})
        return
    if name == "Notification":
        notice_line(project, call)
        return
    low = call.tool.lower()
    if name == "PostToolUse":
        # 6.5, the checklist: a step Claude Code just added to its own list. Its number is in the tool's answer
        # ({"task": {"id": "3", "subject": ...}}, or the text "Task #3 created successfully: ...").
        if low == "taskcreate":
            subject = call.input.get("subject") if isinstance(call.input.get("subject"), str) else ""
            append_activity(project, {"kind": "task", "op": "add", "id": _task_id(call.payload.get("tool_response")),
                                      "text": _plain(subject, 90), "agent": call.agent, "session": call.session,
                                      "who": _activity_who(call)})
        elif low == "exitplanmode" and not call.subagent and not _activity_who(call):
            plan_approved(project, call)
        return
    if name not in ("", "PreToolUse") or not call.tool:
        return
    if low == "exitplanmode" and not call.subagent and not _activity_who(call):
        plan_report(project, call)          # 7.9: before the line that waits for the yes
    if low == "taskupdate":                 # a step of that list changes its state: no headline of its own
        task = call.input.get("taskId")
        if isinstance(task, (str, int)) and str(task).strip():
            append_activity(project, {"kind": "task", "op": "set", "id": str(task).strip(),
                                      "status": str(call.input.get("status") or ""),
                                      "text": _plain(call.input.get("subject") or "", 90) if
                                      isinstance(call.input.get("subject"), str) else "",
                                      "agent": call.agent, "session": call.session, "who": _activity_who(call)})
        return
    sync = call.format == "claude" and (call.tool.lower() in _CLAUDE_SYNC_TOOLS or bool(call.mcp_server))
    if sync and cfg_get(project.config, "hooks") is not False:
        return                  # the blocking hook writes this call's line, with its own answer
    note_activity(project, call)


def _task_id(response):
    """The number Claude Code gave a step of its list, from TaskCreate's answer as the hook gets it, or ""."""
    if isinstance(response, dict):
        task = response.get("task") if isinstance(response.get("task"), dict) else response
        for key in ("id", "taskId", "task_id"):
            if isinstance(task.get(key), (str, int)) and str(task[key]).strip():
                return str(task[key]).strip()
    try:
        text = response if isinstance(response, str) else json.dumps(response)
    except (TypeError, ValueError):
        return ""
    m = re.search(r"[Tt]ask #?(\d+)", text or "")
    return m.group(1) if m else ""


def overlay_state(project):
    """What the overlay's status row shows (6.5): {"editor": "running" | "closed" | "" (a project without an
    editor), "link": "connected" | "not connected" | "off", "crashes": how many new crashes wait to be looked at}.
    Never raises; the link is asked only while the editor runs, with a short time limit."""
    out = {"editor": "", "link": "off" if project.editor_link == "none" else "not connected", "crashes": 0}
    if not project.uproject:
        return out
    try:
        out["editor"] = "running" if editor_state(project).running else "closed"
    except Exception:  # noqa: BLE001
        out["editor"] = ""
    try:
        out["crashes"] = len(shown_crashes(new_crashes(project)))
    except Exception:  # noqa: BLE001
        pass
    if out["link"] != "off" and out["editor"] == "running":
        client = None
        try:
            client = McpClient(project.editor_url, timeout=2)
            client.list_tools()
            out["link"] = "connected"
        except Exception:  # noqa: BLE001 - not reachable, too slow, another program on the port
            pass
        finally:
            try:
                if client is not None:
                    client.close()
            except Exception:  # noqa: BLE001
                pass
    return out


# 7.8: the report (the `report` skill) reaches the owner only in the overlay window: the Director attaches it to the
# task with `uak report` (its text on stdin, or --file), never in the chat. (6.6 to 7.7: the touched-files list, drawn
# in the chat as a visual or as text at the end of the message, which `uak hook` copied for the window.) The last one is
# kept in AgentKit/.local/report.json (the planned report: planned-report.json), and a `report` line of the activity
# log carries it, so each task of the history keeps its own.
REPORT_FILE_NAME = "report.json"
PLANNED_REPORT_FILE_NAME = "planned-report.json"
REPORT_MAX = 200000             # characters; a report is a few thousand
REPORT_INLINE = 60000           # up to this size the activity line carries the report itself
# the report's first line: "Task: ..." (the skill's template). 6.6 to 7.7 wrote it "**Task:** ..." (Markdown)
_REPORT_HEAD_RX = _rx(r"^[ \t>]*(?:\*\*)?Task:(?:\*\*)?[ \t]*\S")


# 7.9, the owner: "there also seems to be something wrong with the plan showing correctly in the overlay, and the report
# for the plan didn't show in the overlay until the job already started". In Claude Code's plan mode the agent runs no
# command before the owner's yes, so `uak report --plan` came after it; and the plan file it writes looked like a
# changed project file. When the agent asks for the yes (ExitPlanMode), Claude Code hands the hooks the plan's text and
# its file ("plan", "planFilePath"; code.claude.com/docs/en/hooks, ExitPlanMode): the planned report is made from it.
_AGENT_PLAN_RX = re.compile(
    r"(?i)[\\/]\.claude[\\/]plans[\\/][^\\/]+$|"
    r"[\\/]\.gemini[\\/]tmp[\\/].+[\\/]plans[\\/][^\\/]+$|"
    r"[\\/]\.gemini[\\/][^\\/]+[\\/]brain[\\/].+[\\/]implementation_plan\.md$")
_AGENT_BRAIN_RX = re.compile(r"(?i)[\\/]\.gemini[\\/][^\\/]+[\\/]brain[\\/]")
_PLAN_TOPS = frozenset(("source", "content", "config", "plugins", "tools", "scripts", "docs", "build", "agentkit",
                        "game", "script", "programs", "platforms"))
_PLAN_EXTS = frozenset(("cpp", "h", "hpp", "c", "cc", "inl", "cs", "ini", "uasset", "umap", "uproject", "uplugin",
                        "py", "json", "md", "txt", "csv", "usf", "ush", "xml", "yaml", "yml", "bat", "cmd", "sh",
                        "ps1", "js", "ts"))
_PLAN_NAME_EXTS = frozenset(("cpp", "h", "hpp", "cs", "ini", "uasset", "umap", "uplugin", "uproject", "py"))
_PLAN_ASIDE_RX = re.compile(r"(?i)not chang|unchang|untouched|won.?t (?:be )?chang|affected|left alone|no change|"
                            r"out of scope|checked only")
# 9.91: a LINE that says a file stays as it is ("Do not touch Camera.cpp", "leave BP_Door alone"): the file it names
# is not one the plan will change, under whatever heading the line stands (a revised plan repeats the owner's limits)
_PLAN_HANDS_OFF_RX = re.compile(r"(?i)\b(?:do not|don.t|never|must not|will not|won.t|without) (?:\w+ ){0,2}?"
                                r"(?:touch|chang|edit|modif|renam|delet|remov|mov|rewrit|refactor)|"
                                r"\bleave\b.{0,80}\b(?:alone|as (?:it )?is|untouched|unchanged)|"
                                r"\b(?:stays?|remains?) (?:\w+ ){0,3}?(?:unchanged|untouched|as (?:it )?is)|"
                                r"\bkeep\b.{0,80}\b(?:unchanged|untouched|as (?:it )?is|alone)|"
                                r"\bno changes? (?:to|in)\b|\bhands off\b")


def is_agent_plan_file(path):
    """7.9: a file in an agent's own plan folder (Claude Code: ~/.claude/plans/, also below CLAUDE_CONFIG_DIR; Gemini
    CLI: ~/.gemini/tmp/<project>/<session>/plans/; Antigravity: ~/.gemini/*/brain/.../implementation_plan.md), not a
    file of the project."""
    path = str(path or "")
    if _AGENT_PLAN_RX.search(path):
        return True
    conf = os.environ.get("CLAUDE_CONFIG_DIR") or ""
    if conf and os.path.isabs(path):
        try:
            return os.path.dirname(os.path.normcase(os.path.realpath(path))) == \
                os.path.normcase(os.path.realpath(os.path.join(conf, "plans")))
        except (OSError, ValueError):
            return False
    return False


def is_antigravity_brain_file(path):
    """True when `path` is inside Antigravity's own ~/.gemini/*/brain/ artifact directory."""
    return bool(_AGENT_BRAIN_RX.search(str(path or "")))


# 7.98: the step-list tools of the agents with hook lines: Claude Code (TodoWrite, TaskCreate, TaskUpdate), Gemini CLI
# (write_todos: todos [{description, status}]), GitHub Copilot (manage_todo_list: operation, todoList [{id, title,
# status "not-started" | "in-progress" | "completed"}]), Cursor (todo_write: merge, todos [{id, content, status}]),
# Antigravity (update_steps: steps [{title, status}]), and Codex's update_plan (plan [{step, status}]).
_TODO_TOOLS = ("todowrite", "taskcreate", "taskupdate", "enterplanmode", "write_todos", "todo_write",
               "manage_todo_list", "update_plan", "update_steps")


def _todo_text(t):
    for key in ("content", "activeForm", "title", "description", "step", "text", "subject"):
        if isinstance(t.get(key), str) and t[key].strip():
            return t[key]
    return ""


def _todo_status(value):
    """A step's state in the window's words: pending, in_progress, completed (cancelled/skipped count as completed)."""
    low = str(value or "pending").strip().lower().replace("-", "_").replace(" ", "_")
    if low in ("completed", "complete", "done", "cancelled", "canceled", "skipped"):
        return "completed"
    return "in_progress" if low in ("in_progress", "inprogress", "active", "doing") else "pending"


_PLAN_TEXT_KEYS = ("plan", "planContent", "plan_content", "content", "Content", "CodeContent", "text", "markdown")
_PLAN_PATH_KEYS = ("planFilePath", "filePath", "plan_file_path", "planPath", "file_path", "path", "Path", "TargetFile")


def plan_text(inp, project=None):
    """7.9: the plan the agent hands over for the owner's yes (ExitPlanMode): its text, else its file, else "".
    7.99: Claude Code writes the plan to a file and puts the plan and the file's path into the hook's input itself
    (code.claude.com/docs/en/hooks: "Claude Code injects the plan content and file path"; the field names are not
    documented), and PostToolUse gets them as tool_response.plan and .filePath: any of those names is read."""
    inp = inp if isinstance(inp, dict) else {}
    for key in _PLAN_TEXT_KEYS:
        if isinstance(inp.get(key), str) and inp[key].strip() and "\n" in inp[key].strip():
            return inp[key][:REPORT_MAX]
    path = next((inp[k] for k in _PLAN_PATH_KEYS if isinstance(inp.get(k), str) and inp[k].strip() and
                 is_agent_plan_file(inp[k])), "")
    if not path and isinstance(inp.get("plan"), str) and inp["plan"].strip():
        return inp["plan"][:REPORT_MAX]     # a plan of one line
    if not path:
        path = _newest_plan_file(project=project)  # 7.98 / 10.55 (M31): scoped to this project
    if path:
        try:
            with open(path, "rb") as f:
                return f.read(REPORT_MAX).decode("utf-8", "replace")
        except OSError:
            return ""
    return ""


def _plan_matches_project(text, project):
    """Score how well a plan file's text belongs to `project`: >0 matches this project, <0 explicitly names another
    project's absolute path with no match here, 0 is neutral (generic/relative plan)."""
    if project is None or not text:
        return 0
    low = text.lower()
    pdir = os.path.realpath(getattr(project, "dir", "") or "").replace("\\", "/").rstrip("/")
    pname = str(getattr(project, "name", "") or "").strip()
    base = os.path.basename(pdir) if pdir else ""
    if pdir and pdir.lower() in low:
        return 3
    if pname and len(pname) >= 3 and re.search(r"\b" + re.escape(pname) + r"\b", text, re.I):
        return 2
    if base and len(base) >= 3 and re.search(r"\b" + re.escape(base) + r"\b", text, re.I):
        return 2
    if pdir:
        for m in re.finditer(r"`?([A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8})`?", text):
            rel = m.group(1).lstrip("/")
            if os.path.exists(os.path.join(pdir, rel)):
                return 2
        # Check if the plan names an absolute path clearly pointing at a DIFFERENT project root
        for m in re.finditer(r"(?:[A-Za-z]:[/\\]|/(?:home|Users|mnt|srv|opt|workspace|projects)/)[^\s`\"'<>()]{4,}", text):
            cand = m.group(0).replace("\\", "/").rstrip("/.,;:")
            if pdir.lower() not in cand.lower():
                return -1
    return 0


def _newest_plan_file(max_age=900, project=None):
    """7.98 / 10.55 (M31): the newest plan file in Claude Code's plan folder (~/.claude/plans/, also below
    CLAUDE_CONFIG_DIR), written in the last `max_age` seconds, scoped to `project` when provided."""
    folders = [os.path.join(os.path.expanduser("~"), ".claude", "plans")]
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        folders.insert(0, os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "plans"))
    cutoff = time.time() - max_age
    cands = []
    for folder in folders:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            if not name.lower().endswith(".md"):
                continue
            full = os.path.join(folder, name)
            try:
                t = os.path.getmtime(full)
            except OSError:
                continue
            if t > cutoff and os.path.isfile(full):
                cands.append((t, full))
    if not cands:
        return ""
    cands.sort(reverse=True)
    if project is None:
        return cands[0][1]
    best_match = None
    best_neutral = None
    for t, full in cands[:12]:
        try:
            with open(full, "rb") as f:
                sample = f.read(16384).decode("utf-8", "replace")
        except OSError:
            continue
        score = _plan_matches_project(sample, project)
        if score > 0 and (best_match is None or (score, t) > best_match[0]):
            best_match = ((score, t), full)
        elif score == 0 and best_neutral is None:
            best_neutral = full
    if best_match is not None:
        return best_match[1]
    return best_neutral or ""


def _plan_clean(line):
    """A line of a plan in plain words: no Markdown marks, no list number, no heading marks, no "Step 3:" and no
    check box (7.98)."""
    line = re.sub(r"^\s*#{1,6}\s*", "", line)
    line = re.sub(r"^\s*(?:[-*+•]|\d+[.)])\s+", "", line)
    line = re.sub(r"^\[[ xX]\]\s+", "", line)
    line = line.replace("**", "").replace("__", "").replace("`", "")
    line = re.sub(r"^\s*(?:\d+[.):]|(?:step|phase|part)\s+\d+\s*[.):\-\u2013\u2014]?)\s*", "", line, flags=re.I)
    return " ".join(line.split()).strip(" -\u2013\u2014")


# 7.98: the owner: "the plan dropdown doesnt always show the plan". A plan whose steps are numbered headings
# ("### 1. DoorActor.cpp: add the key check") gave no steps, or the numbered list of its "Verification" section in
# their place; one in "## Step 1: ..." headings gave its detail bullets. plan_steps reads the plan's sections now.
_PLAN_HEAD_RX = re.compile(r"^\s{0,3}(#{1,6})\s+(.*\S)\s*$")
_PLAN_NUM_HEAD_RX = re.compile(r"^(?:\*\*)?(?:(?:step|phase|part|stage)\s+)?\d+\s*(?:[.):\-\u2013\u2014]|\*\*)",
                               re.I)
_PLAN_NUM_RX = re.compile(r"^\s{0,3}(?:\*\*)?\d+[.)](?:\*\*)?\s+\S")
_PLAN_STEP_LINE_RX = re.compile(r"^\s{0,3}(?:\*\*)?(?:step|phase)\s+\d+\b", re.I)
_PLAN_BOX_RX = re.compile(r"^\s{0,3}[-*+]\s+\[[ xX]\]\s+\S")
_PLAN_BULLET_RX = re.compile(r"^[-*+•]\s+\S")
# sections that are about the plan, not its steps
_PLAN_SKIP_RX = re.compile(r"verif|testing|how to test|test plan|tests to run|context|background|summary|overview|"
                           r"risk|notes?\b|question|out of scope|non-goal|not chang|unchanged|\bfiles?\b|reference|"
                           r"assumption|rollback|^why|goal|problem|current|existing|findings|impact|affected|"
                           r"done when|success|"
                           # 9.91: what a REVISED plan says about itself and about what the owner told the agent
                           # (the owner: "a bunch of random directions got put in the plan"): its list of what
                           # changed since the last plan, the feedback it answers, decisions, limits and rules
                           r"revision|feedback|addressed|changes? (?:from|since|vs\b|versus|compared|in (?:this|the) "
                           r"(?:revision|version|update))|what(?:.s| is| has)? (?:changed|new|different)|"
                           r"change ?log|differences?\b|per your|you (?:asked|said|told|wanted)|"
                           r"(?:your|user(?:.s)?|owner(?:.s)?|human(?:.s)?) (?:request|direction|instruction|comment|"
                           r"answer|feedback|note|decision|input|ask)|decision|clarif|requirement|constraint|"
                           r"guardrail|guideline|instruction|direction|\brules?\b|principle|caveat|warning|"
                           r"important|reminder|prerequisite|dependenc|open (?:item|point|issue)|do not|don.t\b|"
                           r"will not|won.t\b|must not|\bnever\b|avoid", re.I)
_PLAN_PREFER_RX = re.compile(r"step|implement|change|task|todo|to do|approach|plan|work|phase|order|what i will",
                             re.I)


def plan_steps(text, project_dir=""):
    """7.9: the plan's steps in plain words, a path by its file's name. 7.98: read by section: numbered headings
    ("### 1. ...", "## Step 2: ...") are the steps when there are two or more; else the numbered items (also "**1.**"
    and "Step 1:" lines) of the sections about the work, else their check boxes, else their first-level bullets, else
    their sub-headings. Sections about the plan (context, verification, risks, files, not changed) count only when
    nothing else has steps; among the rest, sections named for the steps (Steps, Implementation, Changes) come
    first.
    9.91: the SECTION is chosen before the kind of list. A section named for the steps wins with whatever list it
    has (bullets too) over a numbered list in a section that is about the plan; a section below a heading that is
    about the plan ("## Revision notes" > "### Changes to the approach") is about the plan as well; and the plan's
    own title (its one first-level heading) is no section name ("# Plan: ... (revised)")."""
    lines = str(text or "").splitlines()
    heads = [m for m in (_PLAN_HEAD_RX.match(x) for x in lines) if m]
    # the document's title: its only first-level heading, when it is the first heading
    title = heads[0].group(2).strip() if heads and len(heads[0].group(1)) == 1 and \
        len([m for m in heads if len(m.group(1)) == 1]) == 1 else None
    sections = [[None, 0, [], False]]   # [heading, level, lines, it or a heading above it is about the plan]
    numbered_heads, stack = [], []      # stack: the headings above this line, [(level, title)]
    for line in lines:
        m = _PLAN_HEAD_RX.match(line)
        if m:
            level, head = len(m.group(1)), m.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            is_title = level == 1 and head == title
            above = any(_PLAN_SKIP_RX.search(t) for _l, t in stack)
            sections.append([None if is_title else head, level, [],
                             above or (not is_title and bool(_PLAN_SKIP_RX.search(head)))])
            if _PLAN_NUM_HEAD_RX.match(head.replace("`", "")) and level >= 2:
                # a numbered heading under "## Verification" is a check, not a step
                numbered_heads.append((head, above))
            if not is_title:
                stack.append((level, head))
            continue
        sections[-1][2].append(line)
    titles = [t for t, under_skip in numbered_heads if not under_skip]
    if len(titles) >= 2:
        return [s for s in (_plan_short(x, project_dir) for x in titles) if s][:15]

    def listed(secs):
        """The first kind of list any of these sections has: numbered items, "Step 1:" lines, check boxes, bullets."""
        for rx in (_PLAN_NUM_RX, _PLAN_STEP_LINE_RX, _PLAN_BOX_RX, _PLAN_BULLET_RX):
            items = [x for sec in secs for x in sec[2] if rx.match(x)]
            if items:
                return items
        return []
    work = [sec for sec in sections if not sec[3]]
    named = [sec for sec in work if sec[0] and _PLAN_PREFER_RX.search(sec[0])]
    items = listed(named) or listed(work)
    if not items:
        subs = [sec[0] for sec in work if sec[0] and sec[1] >= 2]
        items = subs if len(subs) >= 2 else [t for t, _u in numbered_heads] if len(numbered_heads) >= 2 else []
    if not items:
        items = listed([sec for sec in sections if sec[3]])     # only sections about the plan have a list
    return [s for s in (_plan_short(x, project_dir) for x in items) if s][:15]


def _plan_short(line, project_dir):
    """A line of a plan in plain words, every path it names by its file's name."""
    clean = _plan_clean(line)
    for path in sorted(plan_paths(line, project_dir or os.getcwd()), key=len, reverse=True):
        clean = clean.replace(path, path.rsplit("/", 1)[-1])
    return clean


def plan_paths(line, project_dir):
    """7.9: the project paths a line of a plan names (`Source/...`, `/Game/...`, a file with a known extension), as
    the project's own paths; a file named without its folder only by its name."""
    found = []
    text = re.sub(r"\w+://\S+", " ", str(line or "").replace("\\", "/"))
    for m in re.finditer(r"(?<![\w.-])(/?[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+)", text):
        path = m.group(1).rstrip(".")
        if os.path.isabs(path) and not re.match(r"(?i)^/(game|script)/", path):
            try:
                inner = os.path.relpath(path, project_dir)
            except ValueError:
                continue
            if inner.startswith(".."):
                continue
            path = inner.replace(os.sep, "/")
        last = path.rsplit("/", 1)[-1]
        ext = last.rsplit(".", 1)[-1].lower() if "." in last else ""
        if path.lstrip("/").split("/")[0].lower() in _PLAN_TOPS or ext in _PLAN_EXTS:
            found.append(path)
    for m in re.finditer(r"(?<![\w./-])([A-Za-z0-9_-]+\.([A-Za-z0-9]{1,8}))(?![\w/-])", text):
        if m.group(2).lower() in _PLAN_NAME_EXTS and not any(p.rsplit("/", 1)[-1] == m.group(1) for p in found):
            found.append(m.group(1))
    return found


def _plan_state(line, path):
    """What the plan will do to `path`, guessed from its line: "will create", "will delete" or "will edit"."""
    low = line.lower()
    name = re.escape(path.rsplit("/", 1)[-1].lower())
    if re.search(name + r"`?\s*\((?:new|new file|created?)\)", low) or \
            re.search(r"\b(create|creates|creating|new file|add(?:s|ing)? (?:a )?new)\b", low):
        return "will create"
    if re.search(r"\b(delete|deletes|deleting|remove the file|removes the file)\b", low):
        return "will delete"
    return "will edit"


def plan_to_report(text, project_dir, task=""):
    """7.9: the planned report, in the `report` skill's plain words, made from a plan's text: its title (or the task's
    name), its steps, and every project path it names, with the line that names it as the why. The lines of a group
    such as "Not changed" go to "Affected (not changed, checked)". "" when the plan names no step and no file."""
    title = next((_plan_clean(x.lstrip("#")) for x in str(text or "").splitlines() if re.match(r"^\s*#{1,3}\s+\S", x)),
                 "") or task or "the plan"
    steps = plan_steps(text, project_dir)
    files, aside, seen, heading = [], [], set(), ""
    for raw in str(text or "").splitlines():
        if re.match(r"^\s*#{1,6}\s+\S", raw):
            heading = raw
            continue
        for path in plan_paths(raw, project_dir):
            if path in seen:
                continue
            seen.add(path)
            why = _plan_short(raw, project_dir)
            why = (why[:117] + "...") if len(why) > 120 else why
            if _PLAN_ASIDE_RX.search(heading) or _PLAN_HANDS_OFF_RX.search(raw):
                aside.append("checked | %s | %s" % (path, why))
            else:
                files.append("%s | %s | %s" % (_plan_state(raw, path), path, why))
    if not steps and not files:
        return ""
    helper = [x for x in files if x.split(" | ")[1].lower().startswith(("agentkit/", ".claude/", ".gemini/"))]
    project = [x for x in files if x not in helper]
    out = ["Task: %s | plan, nothing changed yet | made from the plan you were asked to approve" % _plain(title, 120),
           ""]
    if steps:
        out += ["What I will do and why"] + ["%d. %s" % (i, _plain(s, 200)) for i, s in enumerate(steps, 1)] + [""]
    out += ["Project files"] + (project or ["none named in the plan"]) + [""]
    if helper:
        out += ["Helper files"] + helper + [""]
    if aside:
        out += ["Affected (not changed, checked)"] + aside + [""]
    return "\n".join(out).strip() + "\n"


_PLAN_OPT_HEAD_RX = re.compile(
    r"^(?:\*\*)?(option|plan|approach|proposal|alternative)\s+([A-Za-z]|\d+)"
    r"(?:\s*(?:[:.\-\u2013\u2014]|\*\*)?\s*(.*))?$",
    re.I,
)
_PLAN_OPT_BOLD_RX = re.compile(
    r"^\s{0,3}\*\*(option|plan|approach|proposal|alternative)\s+([A-Za-z]|\d+)(?:\s*[:.\-\u2013\u2014]?\s*([^*]+))?\*\*\s*:?\s*$",
    re.I,
)
PLAN_OPTIONS_MAX = 8


def _opt_label_title(word, ident, rest, raw_head):
    tag = word[:1].upper() + word[1:].lower()
    key = ident.upper() if ident.isalpha() else ident
    label = _plain("%s %s" % (tag, key), 24)
    title = _plain(raw_head.replace("**", "").replace("__", "").replace("`", "").strip(" :-\u2013\u2014"), 120) or label
    rec = bool(re.search(r"\brecommended\b", raw_head, re.I))
    return label, title, rec


def plan_options(text, project_dir="", task=""):
    """Split a multi-option Markdown plan (e.g. `## Option A: ...` / `## Option B: ...`, `## Plan 1: ...` /
    `## Plan 2: ...`, `## Approach A: ...`) into separate option dicts, each with its own label, title, recommended
    flag, steps, and planned report. Returns [] for a normal single-plan document so single plans behave unchanged."""
    lines = str(text or "").splitlines()
    if not lines:
        return []
    # Pass 1: look for Markdown headings (#..####) matching _PLAN_OPT_HEAD_RX outside _PLAN_SKIP_RX sections.
    stack = []
    by_level = {}
    all_heads = []  # (line_idx, level, head_text, under_skip)
    for idx, line in enumerate(lines):
        m = _PLAN_HEAD_RX.match(line)
        if not m:
            continue
        level, head = len(m.group(1)), m.group(2).strip()
        while stack and stack[-1][0] >= level:
            stack.pop()
        above = any(_PLAN_SKIP_RX.search(t) for _l, t in stack)
        all_heads.append((idx, level, head, above))
        if not above:
            om = _PLAN_OPT_HEAD_RX.match(head.replace("`", ""))
            if om:
                by_level.setdefault(level, []).append((idx, om, head))
        stack.append((level, head))
    opt_level = next((lv for lv in sorted(by_level) if len(by_level[lv]) >= 2), None)
    raw_blocks = []
    shared_aside = []
    if opt_level is not None:
        opt_starts = by_level[opt_level]
        opt_idx_set = set(x[0] for x in opt_starts)
        # Collect shared top-level Affected/Not-changed sections outside option blocks.
        top_heads = [(idx, lv, hd) for idx, lv, hd, _ab in all_heads if lv <= opt_level]
        for pos, (h_idx, lv, hd) in enumerate(top_heads):
            end = top_heads[pos + 1][0] if pos + 1 < len(top_heads) else len(lines)
            if h_idx not in opt_idx_set and _PLAN_ASIDE_RX.search(hd):
                shared_aside.append("\n".join(lines[h_idx:end]))
        for pos, (h_idx, om, hd) in enumerate(opt_starts):
            # Stop at the next heading at level <= opt_level (another option or a shared trailing section).
            end = next((x[0] for x in all_heads if x[0] > h_idx and x[1] <= opt_level), len(lines))
            label, title, rec = _opt_label_title(om.group(1), om.group(2), om.group(3) or "", hd)
            raw_blocks.append((label, title, rec, "\n".join(lines[h_idx + 1:end])))
    else:
        # Pass 2 fallback: standalone bold option headers (`**Option A: ...**`) when no Markdown # option headings exist.
        bold_starts = []
        for idx, line in enumerate(lines):
            bm = _PLAN_OPT_BOLD_RX.match(line)
            if bm:
                bold_starts.append((idx, bm, line.strip().strip("*").strip()))
        if len(bold_starts) >= 2:
            for pos, (h_idx, bm, hd) in enumerate(bold_starts):
                end = bold_starts[pos + 1][0] if pos + 1 < len(bold_starts) else len(lines)
                label, title, rec = _opt_label_title(bm.group(1), bm.group(2), bm.group(3) or "", hd)
                raw_blocks.append((label, title, rec, "\n".join(lines[h_idx + 1:end])))
    if len(raw_blocks) < 2:
        return []
    shared_text = ("\n\n" + "\n\n".join(shared_aside)) if shared_aside else ""
    out = []
    seen_labels = set()
    for label, title, rec, body_md in raw_blocks[:PLAN_OPTIONS_MAX]:
        base = label
        n = 2
        while label.lower() in seen_labels:
            label = _plain("%s (%d)" % (base, n), 24)
            n += 1
        seen_labels.add(label.lower())
        steps = plan_steps(body_md, project_dir)
        has_aside = any(_PLAN_ASIDE_RX.search(x) for x in body_md.splitlines() if _PLAN_HEAD_RX.match(x))
        full_md = "# %s\n%s%s" % (title, body_md, "" if has_aside else shared_text)
        report_body = plan_to_report(full_md, project_dir, task=title)
        if not steps and not report_body:
            continue
        out.append({
            "label": label,
            "title": title,
            "recommended": rec,
            "steps": [_plain(s, 90) for s in steps[:40]],
            "report": report_body,
        })
    return out if len(out) >= 2 else []


def _default_option_index(options):
    for i, opt in enumerate(options):
        if opt.get("recommended"):
            return i
    return 0


def _attach_plan_todos(out, raw_plan, project_dir):
    """Attach plan steps (and compact plan_options metadata when 2+ options exist) onto a tool activity event."""
    if not raw_plan:
        return False
    opts = plan_options(raw_plan, project_dir)
    if opts:
        di = _default_option_index(opts)
        out["plan_options"] = [
            {"label": o["label"], "title": o["title"], "recommended": bool(o.get("recommended")),
             "steps": list(o.get("steps") or [])}
            for o in opts
        ]
        if not out.get("detail"):
            out["detail"] = "%d plan options" % len(opts)
        steps = opts[di].get("steps") or []
        if steps:
            out["todos"] = [{"text": _plain(s, 90), "status": "pending"} for s in steps[:40]]
            out["from_plan"] = True
        return True
    steps = plan_steps(raw_plan, project_dir)
    if steps:
        out["todos"] = [{"text": _plain(s, 90), "status": "pending"} for s in steps[:40]]
        out["from_plan"] = True
        return True
    return False


def attach_plan_options(project, options, agent="", session="", dedupe=False):
    """Store multiple plan options separately in planned-report.json and emit one activity line carrying them."""
    if not options:
        return 0.0
    ensure_dir(project.local_dir)
    if not session:
        sid = os.environ.get(SESSION_ENV, "") or _infer_session(project)
        if sid and re.match(r"^[A-Za-z0-9_.:-]{1,100}$", sid):
            session = sid
    norm = []
    for o in options[:PLAN_OPTIONS_MAX]:
        body = str(o.get("report") or o.get("body") or "")
        steps = [_plain(s, 90) for s in (o.get("steps") or report_steps(body))[:40] if str(s).strip()]
        norm.append({
            "label": _plain(o.get("label") or ("Option %d" % (len(norm) + 1)), 24),
            "title": _plain(o.get("title") or o.get("label") or "", 120),
            "recommended": bool(o.get("recommended")),
            "steps": steps,
            "body": body,
        })
    if not norm:
        return 0.0
    path = os.path.join(project.local_dir, PLANNED_REPORT_FILE_NAME)
    with _LocalLock(os.path.join(project.local_dir, "report.lock"), timeout=5.0, best_effort=True):
        if dedupe:
            try:
                doc = read_json(path)
                if isinstance(doc, dict) and doc.get("session") == session and doc.get("options") == norm:
                    return float(doc.get("ts") or 0.0)
            except (OSError, IOError, ValueError, TypeError, AttributeError):
                pass
        ts = round(time.time(), 2)
        di = _default_option_index(norm)
        task_started = load_session(project).get("task_started") or ""
        write_json_atomic(path, {
            "ts": ts, "format": "report", "body": norm[di]["body"], "agent": agent, "session": session,
            "task_started": task_started, "planned": True, "options": norm,
        })
    inline_ok = sum(len(o["body"]) for o in norm) <= REPORT_INLINE * 2
    ev_opts = []
    for o in norm:
        item = {"label": o["label"], "title": o["title"], "recommended": o["recommended"], "steps": o["steps"]}
        if inline_ok and o["body"]:
            item["report"] = o["body"]
        ev_opts.append(item)
    line = {"kind": "report", "ts": ts, "planned": True, "agent": agent, "session": session, "plan_options": ev_opts}
    if norm[di]["steps"]:
        line["steps"] = norm[di]["steps"]
    if inline_ok and norm[di]["body"] and len(norm[di]["body"]) <= REPORT_INLINE:
        line["report"] = norm[di]["body"]
    append_activity(project, line)
    return ts


def plan_approved(project, call):
    """7.99: the human said yes to the plan (ExitPlanMode's PostToolUse; its answer carries the plan: docs, hooks,
    "Read tool_response.plan for the plan content"). An "approved" line with the plan's steps for the PLAN box, and
    the planned report when none was attached for this plan (a PreToolUse input without the plan). A new session
    that begins right after this line (the approval that clears the context starts one) takes the plan over in the
    window. Never raises."""
    try:
        if not overlay_on(project):
            return
        resp = call.payload.get("tool_response")
        resp = resp if isinstance(resp, dict) else {}
        text = plan_text(resp, project=project) or plan_text(call.input, project=project)
        task_name = load_session(project).get("task_name") or ""
        opts = plan_options(text, project.dir, task_name) if text else []
        line = {"kind": "approved", "what": "The plan was approved", "agent": call.agent, "session": call.session}
        if opts:
            di = _default_option_index(opts)
            line["plan_options"] = [
                {"label": o["label"], "title": o["title"], "recommended": bool(o.get("recommended")),
                 "steps": list(o.get("steps") or [])}
                for o in opts
            ]
            if opts[di].get("steps"):
                line["todos"] = [{"text": _plain(x, 90), "status": "pending"} for x in opts[di]["steps"][:40]]
                line["from_plan"] = True
            attach_plan_options(project, opts, agent=call.agent, session=call.session, dedupe=True)
            append_activity(project, line)
            return
        steps = plan_steps(text, project.dir) if text else []
        if steps:
            line["todos"] = [{"text": _plain(x, 90), "status": "pending"} for x in steps[:40]]
            line["from_plan"] = True
        body = plan_to_report(text, project.dir, task_name) if text else ""
        try:
            doc = read_json(os.path.join(project.local_dir, PLANNED_REPORT_FILE_NAME))
            same = isinstance(doc, dict) and doc.get("body") == body and doc.get("session") == call.session and \
                not doc.get("options")
        except (OSError, IOError, ValueError, TypeError, AttributeError):
            same = False
        if body and not same:               # this plan's planned report is not attached yet
            attach_report(project, body, planned=True, agent=call.agent, session=call.session)
        append_activity(project, line)
    except Exception:  # noqa: BLE001 - a hook never fails the agent over the window
        pass


def plan_report(project, call, dedupe=False):
    """7.9: the planned report made from the plan the agent hands over for the owner's yes, attached to the task in
    the window at once (the agent cannot run `uak report --plan` before that yes in plan mode). Only while the overlay
    is on; never raises."""
    try:
        if not overlay_on(project):
            return
        raw = plan_text(call.input, project=project)
        task_name = load_session(project).get("task_name") or ""
        opts = plan_options(raw, project.dir, task_name) if raw else []
        if opts:
            attach_plan_options(project, opts, agent=call.agent, session=call.session, dedupe=dedupe)
            return
        body = plan_to_report(raw, project.dir, task_name)
        if body:
            same = False
            if dedupe:
                try:
                    doc = read_json(os.path.join(project.local_dir, PLANNED_REPORT_FILE_NAME))
                    same = isinstance(doc, dict) and doc.get("body") == body and doc.get("session") == call.session and \
                        not doc.get("options")
                except (OSError, IOError, ValueError, TypeError, AttributeError):
                    same = False
            if not same:
                attach_report(project, body, planned=True, agent=call.agent, session=call.session)
    except Exception:  # noqa: BLE001 - a hook never fails the agent over the window
        pass


def report_steps(body):
    """7.99: the numbered steps of a report (the `report` skill's "1. ..." lines, as the window reads them), in plain
    words, at most 15."""
    out = []
    for raw in str(body or "").splitlines():
        line = re.sub(r"^[-*\u2022]\s+", "", raw.strip().lstrip(">").strip())
        line = line.replace("**", "").replace("__", "").replace("`", "").strip()
        m = re.match(r"^\d+[.)]\s+(.*\S)", line)
        if m and "|" not in line:
            out.append(_plain(m.group(1), 90))
    return out[:15]


def _report_title(body, fallback=""):
    first = str(body or "").split("\n", 1)[0].strip()
    m = re.match(r"(?i)^task:\s*([^|]+)", first)
    return _plain(m.group(1), 120) if m and m.group(1).strip() else _plain(fallback, 120)


def attach_report(project, body, planned=False, agent="", session="", option=None):
    """Keep the report (or the planned report) for the task and tell the overlay: its file, and a `report` line.
    With planned=True and option set, stores/updates that named plan option separately without overwriting others."""
    ensure_dir(project.local_dir)
    ts = round(time.time(), 2)
    if not session:
        sid = os.environ.get(SESSION_ENV, "") or _infer_session(project)
        if sid and re.match(r"^[A-Za-z0-9_.:-]{1,100}$", sid):
            session = sid
    task_started = load_session(project).get("task_started") or ""
    opt_label = _plain(option, 24) if (planned and option) else ""
    if opt_label:
        path = os.path.join(project.local_dir, PLANNED_REPORT_FILE_NAME)
        first_line = body.split("\n", 1)[0]
        title = _report_title(body, opt_label)
        rec = bool(re.search(r"\brecommended\b", first_line + " " + opt_label, re.I))
        steps = report_steps(body)
        entry = {"label": opt_label, "title": title, "recommended": rec, "steps": steps, "body": body}
        with _LocalLock(os.path.join(project.local_dir, "report.lock"), timeout=5.0, best_effort=True):
            prev = load_json_or(path, None)
            fin = load_json_or(os.path.join(project.local_dir, REPORT_FILE_NAME), None)
            fin_ts = float(fin.get("ts") or 0.0) if isinstance(fin, dict) else 0.0
            options = []
            if isinstance(prev, dict) and prev.get("session") == session and \
                    (prev.get("task_started") or "") == task_started and float(prev.get("ts") or 0.0) >= fin_ts and \
                    isinstance(prev.get("options"), list):
                options = [dict(o) for o in prev["options"] if isinstance(o, dict) and o.get("label")]
            idx = next((i for i, o in enumerate(options) if str(o.get("label") or "").lower() == opt_label.lower()), None)
            if idx is not None:
                options[idx] = entry
            elif len(options) < PLAN_OPTIONS_MAX:
                options.append(entry)
            else:
                options[-1] = entry
            write_json_atomic(path, {
                "ts": ts, "format": "report", "body": body, "agent": agent, "session": session,
                "task_started": task_started, "planned": True, "options": options,
            })
        line = {"kind": "report", "ts": ts, "planned": True, "agent": agent, "session": session,
                "option": opt_label, "option_title": title, "recommended": rec}
        if steps:
            line["steps"] = steps
        if len(body) <= REPORT_INLINE:
            line["report"] = body
        append_activity(project, line)
        return ts
    write_json_atomic(os.path.join(project.local_dir, PLANNED_REPORT_FILE_NAME if planned else REPORT_FILE_NAME),
                      {"ts": ts, "format": "report", "body": body, "agent": agent, "session": session,
                       "task_started": task_started, "planned": bool(planned)})
    line = {"kind": "report", "ts": ts, "agent": agent, "session": session}
    if planned:
        line["planned"] = True
        # 7.99: the plan's steps for the window's PLAN box, also when the agent makes no step list of its own (Claude
        # Code's step-list tools are off by default on newer models) and when the report is too long to go inline
        steps = report_steps(body)
        if steps:
            line["steps"] = steps
    if len(body) <= REPORT_INLINE:
        line["report"] = body           # the window's history shows each task's own report
    append_activity(project, line)
    return ts


def _read_report_input(a):
    """The report's text: the file --file names, else stdin (bytes, so a Windows console's code page does not decide
    how it is read). UTF-8, with a BOM or UTF-16 from PowerShell taken as they come."""
    if a.file:
        path = norm_user_path(a.file)
        try:
            with open(path, "rb") as f:
                raw = f.read(REPORT_MAX * 4 + 1)
        except (OSError, IOError) as exc:
            raise UakError("cannot read report file %s: %s" % (a.file, exc), EXIT_USAGE)
    else:
        stream = getattr(sys.stdin, "buffer", None)
        if stream is None or (hasattr(sys.stdin, "isatty") and sys.stdin.isatty()):
            raise UakError("no report given: `uak report` reads the report from stdin or from --file", EXIT_USAGE,
                           hint="see the `report` skill: AgentKit/tools/uak report <<'REPORT' ... REPORT")
        raw = stream.read(REPORT_MAX * 4 + 1)
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16", "replace")
    else:
        text = raw.decode("utf-8-sig", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def report_facts(ctx, project, as_json=False):
    """`uak report --facts`: what the report is built from, in one place: the task (name, start, changelist), its
    time and runs, the files the hooks logged in it, and the version-control command to compare with."""
    session = load_session(project)
    name = session.get("task_name") or ""
    vcs = cfg_get(project.config, "vcs") or ""
    vcs_hint = {
        "perforce": "`p4 opened` (files opened in Perforce)", "plastic": "`cm status` (files checked out in Plastic)",
        "git": "`git status --short` (files modified or staged in git)"}.get(
        vcs, "no version control: compare file timestamps")
    if as_json:
        since = session.get("task_started")
        entries = read_touched(project)
        if since:
            entries = [e for e in entries if str(e.get("t", "")) >= since]
        lost = touched_dropped(entries)
        entries = [e for e in entries if e.get("event") != "trimmed"]
        summary = touched_summary(project, entries, since=since)
        summary["dropped_lines"] = lost
        files = {}
        commands, blocked = [], []
        for e in entries:
            if e.get("event") == "pre-tool":
                blocked.append(e)
            elif str(e.get("event", "")).startswith("subagent"):
                continue
            elif e.get("kind") == "vcs":
                commands.append(e)
            else:
                for rel in e.get("paths") or []:
                    info = files.setdefault(rel, {"path": rel, "count": 0, "who": [], "tools": [],
                                                  "first": e.get("t"), "last": e.get("t")})
                    info["count"] += 1
                    info["last"] = e.get("t")
                    for key, value in (("who", e.get("who")), ("tools", e.get("tool"))):
                        if value and value not in info[key]:
                            info[key].append(value)
        OUT.result({"ok": True, "task_name": name or None, "task_started": since,
                    "task_cl": session.get("task_cl"), "summary": summary,
                    "files": sorted(files.values(), key=lambda x: x["path"]),
                    "vcs_commands": commands, "blocked": blocked, "vcs": vcs or None, "vcs_compare": vcs_hint,
                    "note": "Files written indirectly by scripts (e.g. Python/build scripts) may not appear in the "
                            "hook log; compare with version control status."})
        return EXIT_OK
    OUT.text("Task: %s (started %s)" % (name or "no name: `uak start \"<task name>\"` names it",
                                        session.get("task_started") or "unknown"))
    cl = session.get("task_cl")
    if isinstance(cl, dict) and cl.get("number"):
        desc = (" (%s)" % cl["description"]) if cl.get("description") else ""
        OUT.text("Task changelist: %s%s" % (cl["number"], desc))
    elif cl:
        OUT.text("Task changelist: %s" % cl)
    args = argparse.Namespace(since=None, session=None, clear=False, summary=True, new_task=False, task=True,
                              all=False, json=False)
    cmd_touched(ctx, args)
    OUT.text("")
    OUT.text("Files the hooks logged in this task (agents without hooks and files written indirectly by scripts may not be listed):")
    cmd_touched(ctx, argparse.Namespace(**dict(vars(args), summary=False)))
    OUT.text("")
    OUT.text("Compare with version control: %s" % vcs_hint)
    return EXIT_OK


def _is_wsl():
    """True when running inside Windows Subsystem for Linux (where the Windows desktop app or WSLg can show windows)."""
    if IS_WINDOWS or sys.platform == "darwin":
        return False
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return True
    try:
        return "microsoft" in read_text("/proc/version").lower()
    except (OSError, IOError):
        return False


def _can_show_overlay_window(project):
    """(can_show, reason): whether the human has a way to see the overlay window (or desktop app / phone companion)
    for this project. When False, `uak report` tells the agent it may show the report in chat."""
    if not overlay_on(project):
        return False, "overlay is switched off in this project"
    if overlay_running(project) or app_running():
        return True, "running"
    if not IS_WINDOWS and sys.platform != "darwin" and not _is_wsl() and not has_screen():
        return False, "no display is available in this session"
    if app_command():
        return True, "app available"
    try:
        import importlib.util
        if importlib.util.find_spec("tkinter") is not None:
            return True, "available"
    except (ImportError, ValueError, AttributeError):
        pass
    if overlay_python(project):
        return True, "available"
    return False, "no Python with tkinter is available"


def _autofill_report_header(project, body, planned=False):
    """O10: if a finished report starts with a bare `Task: <title>` (no ` | ` metadata fields), auto-fill the standard
    VCS branch/changelist, `finished`, elapsed time, and specialist runs from project state. Already-formatted headers
    and planned reports stay byte-identical."""
    if planned or not body:
        return body
    lines = body.split("\n", 1)
    first = lines[0]
    if " | " in first:
        return body
    session = load_session(project)
    vcs = project_vcs_kind(project)
    if vcs == "perforce":
        cl = session.get("task_cl") if isinstance(session.get("task_cl"), dict) else None
        vcs_part = ("changelist %s" % cl["number"]) if (cl and cl.get("number")) else "no changelist"
    elif vcs == "git":
        rc, out = capture(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=project.dir, timeout=5)
        br = (out or "").strip().splitlines()[0] if rc == 0 and (out or "").strip() else ""
        vcs_part = ("branch %s" % br) if (br and br != "HEAD") else "no branch"
    elif vcs == "plastic":
        vcs_part = "no branch"
    else:
        vcs_part = "no version control"
    parts = [first.rstrip(), vcs_part, "finished"]
    since = session.get("task_started")
    if since:
        entries = [e for e in read_touched(project) if str(e.get("t", "")) >= since and e.get("event") != "trimmed"]
        summary = touched_summary(project, entries, since=since)
        if summary.get("elapsed"):
            parts.append(summary["elapsed"])
        runs = summary.get("runs") or {}
        if runs:
            parts.append("runs: " + ", ".join("%s %d" % (k, v) for k, v in sorted(runs.items())))
    new_first = " | ".join(parts)
    return new_first + ("\n" + lines[1] if len(lines) > 1 else "")


def cmd_report(ctx, a):
    """7.8 / 10.55 (M15, O10): the report of the task (the `report` skill), attached to the task in the overlay window
    (or allowed in chat when no overlay window can open): `uak report` reads it from stdin or --file (`--plan`: the
    planned report, `--option`: one plan option); `--facts` prints what it is built from; `--show` prints the last."""
    p = ctx.project()
    opt = _plain(getattr(a, "option", None) or "", 24)
    if opt and not a.plan:
        raise UakError("--option is only used with --plan", EXIT_USAGE)
    if a.facts:
        return report_facts(ctx, p, as_json=bool(a.json))
    if a.show:
        doc = load_json_or(os.path.join(p.local_dir, PLANNED_REPORT_FILE_NAME if a.plan else REPORT_FILE_NAME), None)
        opts = [o for o in (doc.get("options") if isinstance(doc, dict) and isinstance(doc.get("options"), list) else [])
                if isinstance(o, dict)]
        has_body = isinstance(doc, dict) and isinstance(doc.get("body"), str)
        if not isinstance(doc, dict) or (not has_body and not opts):
            if a.json:
                OUT.result({"ok": True, "plan": bool(a.plan), "present": False, "body": None,
                            "option": opt or None, "options": []})
            else:
                OUT.text("No %s attached yet." % ("planned report" if a.plan else "report"))
            return EXIT_OK
        doc_time = doc.get("time") if doc.get("time") is not None else doc.get("ts")
        if opt:
            hit = next((o for o in opts if str(o.get("label") or "").lower() == opt.lower()), None)
            if not hit:
                if a.json:
                    OUT.result({"ok": True, "plan": True, "present": False, "option": opt, "body": None,
                                "options": [o.get("label") for o in opts]})
                else:
                    OUT.text("No planned report option named %r." % opt)
                return EXIT_OK
            if a.json:
                OUT.result({"ok": True, "plan": True, "present": True, "option": hit.get("label"),
                            "title": hit.get("title"), "recommended": bool(hit.get("recommended")),
                            "body": hit.get("body"), "steps": hit.get("steps") or [],
                            "time": doc_time, "ts": doc.get("ts"), "session": doc.get("session")})
            else:
                OUT.text(hit.get("body") or "")
            return EXIT_OK
        if a.json:
            OUT.result({"ok": True, "plan": bool(a.plan), "present": True, "body": doc.get("body"),
                        "options": opts, "time": doc_time, "ts": doc.get("ts"), "session": doc.get("session")})
        elif opts:
            parts = []
            for o in opts:
                hdr = "=== %s%s ===" % (o.get("label") or "Option", " (Recommended)" if o.get("recommended") else "")
                parts.append(hdr + "\n" + str(o.get("body") or "").strip())
            OUT.text("\n\n".join(parts))
        else:
            OUT.text(doc.get("body") or "")
        return EXIT_OK
    body = _read_report_input(a)
    what = ("planned report (%s)" % opt) if opt else ("planned report" if a.plan else "report")
    if not body:
        raise UakError("the %s is empty: nothing was attached" % what, EXIT_USAGE)
    if len(body) > REPORT_MAX:
        raise UakError("the %s is %d characters long, more than %d: nothing was attached" % (
            what, len(body), REPORT_MAX), EXIT_USAGE, hint="list each file once and keep each line short")
    if not _REPORT_HEAD_RX.match(body.split("\n", 1)[0]):
        raise UakError("this is not a %s: its first line is the \"Task: ...\" line of the `report` skill's template; "
                       "nothing was attached" % what, EXIT_USAGE)
    body = _autofill_report_header(p, body, planned=bool(a.plan))
    if OUT.dry_run:
        if a.json:
            OUT.result({"ok": True, "dry_run": True, "plan": bool(a.plan), "option": opt or None,
                        "lines": body.count("\n") + 1})
        else:
            OUT.text("would attach the %s (%d lines) to the task in the overlay window" % (what, body.count("\n") + 1))
        return EXIT_OK
    attach_report(p, body, planned=a.plan, session=os.environ.get(SESSION_ENV, ""), option=opt or None)
    win_ok, win_why = _can_show_overlay_window(p)
    if a.json:
        OUT.result({"ok": True, "plan": bool(a.plan), "option": opt or None, "attached": True,
                    "lines": body.count("\n") + 1, "overlay_on": bool(overlay_on(p)),
                    "window_available": win_ok, "show_in_chat": not win_ok, "window_reason": win_why})
        return EXIT_OK
    if win_ok:
        OUT.text("The %s is attached to the task in the overlay window. Do not repeat it in the chat." % what)
    else:
        OUT.text("The %s was saved, but no overlay window can open here (%s). Show the %s in the chat so the human "
                 "can see it." % (what, win_why, what))
        OUT.text("(Run `AgentKit/tools/uak report --show%s` to print it later.)" % (" --plan" if a.plan else ""))
    return EXIT_OK


RESULTS_FILE_NAME = "results.json"


def note_result(project, of, **fields):
    """A build or test that finished, for the overlay's two result lines and (7.1) for `uak status`, which reads the
    last one of each from AgentKit/.local/results.json."""
    if OUT.dry_run:
        return
    try:
        path = os.path.join(project.local_dir, RESULTS_FILE_NAME)
        doc = load_json_or(path, None)
        doc = doc if isinstance(doc, dict) else {}
        doc[of] = dict(fields, t=iso_now(), ts=round(time.time(), 3))
        ensure_dir(project.local_dir)
        write_json_atomic(path, doc)
    except (OSError, IOError, ValueError, TypeError):
        pass                            # a note for a status line never stops a build or a test
    if overlay_on(project):
        append_activity(project, dict(fields, kind="result", of=of))


def _ago(seconds):
    """'12 s', '5 min', '3 h', '2 days' for an age in seconds."""
    seconds = max(0, int(seconds))
    if seconds < 90:
        return "%d s" % seconds
    if seconds < 5400:
        return "%d min" % (seconds // 60)
    if seconds < 2 * 86400:
        return "%d h" % (seconds // 3600)
    return "%d days" % (seconds // 86400)


def waiting_questions(project, now=None):
    """[{"session", "what", "detail", "age"}]: the questions to the human that wait for an answer right now, read
    from the end of the activity log (written while the overlay is on): a session whose latest own line is a question
    not older than QUESTION_OPEN_SECONDS. Also the latest line of all, for "what are the agents doing"."""
    now = time.time() if now is None else now
    last, latest = {}, None
    try:
        with open(activity_path(project), "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - ACTIVITY_TAIL_BYTES))
            tail = f.read().split(b"\n")
    except (OSError, IOError):
        return [], None
    front = ""
    for line in tail:
        try:
            e = json.loads(line.decode("utf-8", "replace"))
            ts = float(e.get("ts") or 0)
        except (ValueError, TypeError, AttributeError):
            continue
        if not isinstance(e, dict) or not e.get("kind"):
            continue
        sid = str(e.get("session") or "") or front
        helper = str(e.get("who") or "") not in ("director", "main", "unknown", "")
        if e.get("session") and not helper:
            front = sid
        if e["kind"] not in ("after", "sub-start", "sub-stop", "task", "list", "report", "result"):
            latest = e
        if e["kind"] in ("result", "sub-start", "task", "list", "report"):
            continue
        who = str(e.get("who") or "") if helper else ""
        if e["kind"] in ("stop", "idle", "prompt") and not helper:
            for key in [k for k in last if k[0] == sid]:
                del last[key]           # the turn ended or a new request came: no question of that session waits
        last[(sid, who)] = (e, ts)
    out = []
    for (sid, _who), (e, ts) in sorted(last.items(), key=lambda kv: kv[1][1]):
        if e.get("kind") == "wait" and 0 <= now - ts < QUESTION_OPEN_SECONDS:
            out.append({"session": sid, "what": _plain(e.get("what") or "", 80),
                        "detail": _plain(e.get("detail") or "", 160), "age": int(now - ts)})
    return out, latest


def status_data(project):
    """Everything `uak status` shows, as a dict; "problems" lists what needs the human, most serious first. Reads
    files only (and asks the system whether the editor runs): it changes nothing and never raises."""
    p = project
    now = time.time()
    data = {"uak_version": UAK_VERSION, "project": p.name, "dir": p.dir, "problems": []}
    problems = data["problems"]
    if p.config_error:
        problems.append("AgentKit/project.json cannot be read (%s): until it is fixed the hooks put every change to "
                        "you. Re-run setup (AgentKit/agentkit) to write it again." % p.config_error)
    # ---- the safety hooks
    hooks = {"wanted": cfg_get(p.config, "hooks") is not False, "agents": []}
    try:
        states = hook_host_states(p)
        agents = _enabled_agents(p)
    except Exception:  # noqa: BLE001
        states, agents = [], []
    seen = {}
    for agent, state, rel, why in states:
        if seen.get(agent) != "on":
            seen[agent] = state
        hooks["agents"].append({"agent": agent, "state": state, "file": rel, "why": why or ""})
    hooks["on"] = sorted(a for a, st in seen.items() if st == "on") if hooks["wanted"] else []
    hooks["not_on"] = sorted(a for a in agents if a not in hooks["on"])
    data["hooks"] = hooks
    if not hooks["wanted"]:
        problems.append("The safety hooks are switched off in AgentKit/project.json: nothing checks what an agent "
                        "does before it happens. To switch them on, run setup again without --no-hooks.")
    else:
        for agent in hooks["not_on"]:
            rows = [r for r in hooks["agents"] if r["agent"] == agent]
            if rows:
                problems.append("The safety hooks are NOT working for %s (%s: %s %s). `uak doctor` says how to fix it."
                                % (agent, rows[0]["state"], rows[0]["file"], rows[0]["why"]))
        if not hooks["on"] and not hooks["agents"] and agents:
            problems.append("None of this project's agent programs (%s) has safety hooks in this kit: the rule text "
                            "is the only wall." % ", ".join(agents))
    # 7.1: a changed copy of the kit's own program or of a role is in use (the human approved it at setup)
    custom = []
    for sub in ("overrides", "roles"):
        root = os.path.join(p.dir, "AgentKit", "custom", sub)
        for folder, _dirs, files in os.walk(root):
            for name in files:
                rel = os.path.relpath(os.path.join(folder, name), p.dir).replace(os.sep, "/")
                if not name.lower().startswith("readme") and len(custom) < 50:
                    custom.append(rel)
    data["custom"] = sorted(custom)
    runtime = [c for c in custom if "/overrides/runtime/" in c.lower()]
    if runtime:
        problems.append("A changed copy of AgentKit's own program is in use (%s). If you did not put it there, "
                        "delete it and run setup again." % ", ".join(runtime[:3]))
    # ---- questions and what the agents do
    data["overlay"] = {"on": overlay_on(p), "window_open": False}
    try:
        data["overlay"]["window_open"] = bool(overlay_running(p))
    except Exception:  # noqa: BLE001
        pass
    questions, latest = waiting_questions(p, now) if overlay_on(p) else ([], None)
    data["questions"] = questions
    data["questions_known"] = overlay_on(p)
    for q in questions:
        problems.insert(0, "A question waits for your answer in the agent program (%s ago): %s"
                        % (_ago(q["age"]), q["detail"] or q["what"]))
    data["latest"] = None
    if isinstance(latest, dict):
        try:
            age = int(now - float(latest.get("ts") or 0))
        except (TypeError, ValueError):
            age = None
        data["latest"] = {"kind": latest.get("kind"), "what": _plain(latest.get("what") or "", 100),
                          "who": str(latest.get("who") or ""), "age": age}
    if not overlay_on(p):
        # without the activity log: the last call the hooks put to the human (whether it was answered is not known)
        try:
            asked = [e for e in read_touched(p)[-400:] if e.get("event") == "pre-tool" and e.get("decision") == "ask"]
        except Exception:  # noqa: BLE001
            asked = []
        if asked:
            e = asked[-1]
            data["last_asked"] = {"t": e.get("t"), "what": _plain(" ".join(e.get("paths") or []) or
                                                                   e.get("command") or e.get("tool") or "", 120)}
    # ---- the task
    session = load_session(p)
    data["task"] = {"name": session.get("task_name") or "", "started": session.get("task_started") or ""}
    if session.get("task_started"):
        try:
            entries = [e for e in read_touched(p) if str(e.get("t", "")) >= session["task_started"]]
            data["task"]["dropped_lines"] = touched_dropped(entries)
            data["task"]["summary"] = touched_summary(p, [e for e in entries if e.get("event") != "trimmed"],
                                                      session)["line"]
        except Exception:  # noqa: BLE001
            pass
    # ---- the last build and the last test run
    doc = load_json_or(os.path.join(p.local_dir, RESULTS_FILE_NAME), None)
    doc = doc if isinstance(doc, dict) else {}
    for of in ("build", "test"):
        r = doc.get(of) if isinstance(doc.get(of), dict) else None
        data[of] = r
        if r and r.get("ok") is False:
            problems.append("The last %s FAILED (%s). Run `uak %s` to see why." % (
                "build" if of == "build" else "test run", r.get("t") or "?", of))
    # ---- the editor
    try:
        data["editor"] = overlay_state(p) if p.uproject else {"editor": "", "link": "off", "crashes": 0}
    except Exception:  # noqa: BLE001
        data["editor"] = {"editor": "", "link": "off", "crashes": 0}
    if data["editor"].get("crashes"):
        problems.append("%d new editor crash(es) not looked at yet: `uak logs --crash`." % data["editor"]["crashes"])
    if data["editor"].get("editor") == "running" and data["editor"].get("link") == "not connected":
        problems.append("The editor is open, but AgentKit cannot reach it (the editor link): `uak doctor` says why.")
    unopened = p.machine.get("unopened") if isinstance(p.machine.get("unopened"), list) else []
    if unopened:
        problems.append("%d file(s) written while Perforce was unreachable are in no changelist yet: run setup "
                        "again when Perforce answers." % len(unopened))
    try:
        if report_reminder(p):
            problems.append("AgentKit noted errors of its own that are in no kit problems file yet: `uak problems` writes one "
                            "for the kit's maintainer.")
    except Exception:  # noqa: BLE001
        pass
    try:
        found = cleanup_findings(p)                     # 7.97
        if found:
            problems.append(cleanup_words(found))
    except Exception:  # noqa: BLE001
        pass
    return data


def cmd_status(ctx, a):
    """7.1: one screen for the human: are the safety hooks on, does a question wait, how did the last build and
    test run end, and what needs attention. It reads only; `uak doctor` is the full check."""
    p = ctx.project()
    data = status_data(p)
    if a.json:
        OUT.result(data)
        return EXIT_OK
    hooks = data["hooks"]
    if not hooks["wanted"]:
        hook_line = "OFF (switched off in AgentKit/project.json)"
    elif hooks["on"] and not hooks["not_on"]:
        hook_line = "ON for %s" % ", ".join(hooks["on"])
    elif hooks["on"]:
        hook_line = "ON for %s   NOT for %s" % (", ".join(hooks["on"]), ", ".join(hooks["not_on"]))
    else:
        hook_line = "NOT WORKING for %s" % (", ".join(hooks["not_on"]) or "any agent program")
    if data["questions"]:
        q = data["questions"][0]
        ask_line = "YES: %s (%s ago)%s" % (q["detail"] or q["what"], _ago(q["age"]),
                                           "; %d more" % (len(data["questions"]) - 1) if len(data["questions"]) > 1 else "")
    elif data["questions_known"]:
        ask_line = "no"
    elif data.get("last_asked"):
        ask_line = ("not known (the overlay is off). The last call the hooks put to you: %s, %s"
                    % (data["last_asked"]["t"], data["last_asked"]["what"]))
    else:
        ask_line = "not known (the overlay is off; setup's --overlay switches it on)"
    latest = data.get("latest")
    if latest and latest.get("age") is not None:
        if latest["kind"] in ("stop", "idle"):
            doing = "finished %s ago" % _ago(latest["age"])
        elif latest["age"] > ACTIVITY_OPEN_SECONDS and latest["kind"] != "wait":
            doing = "nothing for %s (last: %s)" % (_ago(latest["age"]), latest["what"] or latest["kind"])
        else:
            who = role_plain(latest["who"])[4:].capitalize() if latest.get("who") else "Director"
            doing = "%s: %s (%s ago)" % (who, latest["what"] or latest["kind"], _ago(latest["age"]))
    else:
        doing = "nothing recorded" if data["questions_known"] else "not known (the overlay is off)"

    def result_line(r, of):
        if not r:
            return "none yet on this computer"
        parts = ["OK" if r.get("ok") else "FAILED"]
        if of == "test" and (r.get("passed") is not None or r.get("failed") is not None):
            parts.append("%s passed, %s failed" % (r.get("passed", "?"), r.get("failed", "?")))
        if of == "build" and r.get("errors"):
            parts.append("%s error(s)" % r.get("errors"))
        if r.get("names"):
            parts.append("failed: %s" % ", ".join(str(n) for n in r["names"][:3]))
        try:
            parts.append("%s ago" % _ago(time.time() - float(r.get("ts"))))
        except (TypeError, ValueError):
            pass
        return "  ".join(parts)
    task = data["task"]
    ed = data["editor"]
    rows = [
        ("Safety hooks", hook_line),
        ("Question waiting", ask_line),
        ("Agents", doing),
        ("Task", ("%s, started %s" % ("'%s'" % task["name"] if task["name"] else "(no name)", task["started"]))
         if task["started"] else "none started (`uak start` begins one)"),
    ]
    if task.get("summary"):
        rows.append(("", task["summary"]))
    rows += [
        ("Last build", result_line(data["build"], "build")),
        ("Last test run", result_line(data["test"], "test")),
        ("Editor", ("%s, link %s" % (ed.get("editor") or "?", ed.get("link"))) if ed.get("editor")
         else "this project has no editor"),
        ("Overlay window", "open" if data["overlay"]["window_open"] else
         ("not open (`uak overlay` opens it)" if data["overlay"]["on"] else "off for this project")),
    ]
    OUT.text("AgentKit %s  ·  %s  ·  %s" % (UAK_VERSION, p.name, p.dir))
    for k, v in rows:
        OUT.text("  %-17s %s" % (k + (":" if k else ""), v))
    if data["problems"]:
        OUT.text("Needs your attention (%d):" % len(data["problems"]))
        for i, line in enumerate(data["problems"][:12]):
            OUT.text("  %d. %s" % (i + 1, line))
    else:
        OUT.text("Nothing needs your attention.")
    OUT.text("The full check: uak doctor")
    return EXIT_OK


def overlay_script():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "overlay.py")


def _has_tkinter(python):
    try:
        rc, _out = capture([python, "-c", "import tkinter"], timeout=15)
    except Exception:  # noqa: BLE001
        return False
    return rc == 0


def overlay_python(project, fresh=False):
    """A Python that can show the overlay window (one with tkinter), or "". The answer is kept in
    AgentKit/.local/overlay-python.txt ("none" for a day when none was found); fresh=True looks again. Tried: the
    Python uak runs on, then python3, python and the py launcher's on PATH."""
    cache = os.path.join(project.local_dir, OVERLAY_PYTHON_FILE)
    if not fresh:
        try:
            saved = read_text(cache).strip()
            if saved == "none" and time.time() - os.path.getmtime(cache) < 86400:
                return ""
            if saved and saved != "none" and os.path.isfile(saved):
                return saved
        except (OSError, IOError, ValueError):
            pass
    found = ""
    seen = []
    for cand in [sys.executable] + [shutil.which(n) or "" for n in ("python3", "python", "py")]:
        if not cand or cand in seen:
            continue
        seen.append(cand)
        if _has_tkinter(cand):
            found = cand
            break
    if found and IS_WINDOWS:        # pythonw.exe shows no console window
        w = os.path.join(os.path.dirname(found), "pythonw.exe")
        if os.path.isfile(w):
            found = w
    try:
        ensure_dir(project.local_dir)
        _write_small(cache, (found or "none") + "\n")
    except (OSError, IOError):
        pass
    return found


def overlay_running(project):
    """True when this project's overlay window holds its lock file (9.0: or the UE AgentKit app's tab of it)."""
    return _lock_held(os.path.join(project.local_dir, "overlay.lock"))


# -- 9.0: the UE AgentKit app ------------------------------------------------------------------------------------------
# The owner: "if the user happes to have multiple projects open at once it adds another tab to this application rather
# than adding a new window for the agentkit overlay". Where the app is installed (or was started with --app), it wrote
# app.json in its folder: the overlay of a project then opens as a tab of it. `uak` writes a request file the app reads
# (requests/), and starts the app when it is not running. Without the app, the project's own window as before.
APP_NAME = "UE AgentKit"


def app_home():
    """The app's folder, worked out as the app does (agentkit/projects.py app_home): UAK_APP_HOME, else Windows
    %LOCALAPPDATA%\\UE AgentKit, macOS ~/Library/Application Support/UE AgentKit, else ~/.local/share/ue-agentkit."""
    forced = (os.environ.get("UAK_APP_HOME") or "").strip()
    if forced:
        return forced
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(base, APP_NAME)
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", APP_NAME)
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "ue-agentkit")


def app_command():
    """The command that starts the app ([program, arguments]), from app.json, when the app is there: its program
    exists (and, for a Python, the setup file it runs). None without the app, or with UAK_NO_APP set."""
    if os.environ.get("UAK_NO_APP", "").strip() not in ("", "0"):
        return None
    doc = load_json_or(os.path.join(app_home(), "app.json"), None)
    cmd = doc.get("command") if isinstance(doc, dict) else None
    if not isinstance(cmd, list) or not cmd or not all(isinstance(c, str) for c in cmd):
        return None
    if not os.path.isfile(cmd[0]):
        return None
    for part in cmd[1:]:
        if part.lower().endswith(".cmd") and not os.path.isfile(part):
            return None             # the setup file the app ran from was moved or deleted
    return cmd


def app_running():
    return _lock_held(os.path.join(app_home(), "app.lock"))


RULES_DIFF_FILE = "rules-diff.json"


def note_rules_change(project, call, rules):
    """After a tool call: when what the rule files say without the human's accept is not what it was after the
    call before, write it down once (hooks.log, the touched-files log, a line in the overlay)."""
    diff = list(rules.get("diff") or [])
    path = os.path.join(project.local_dir, RULES_DIFF_FILE)
    last = load_json_or(path, None)
    before = last.get("diff") if isinstance(last, dict) and isinstance(last.get("diff"), list) else []
    if diff == before:
        return False
    write_json_atomic(path, {"t": iso_now(), "diff": diff})
    if not diff or set(diff) <= set(before):
        return False                # accepted or undone since: nothing new to say
    new = [d for d in diff if d not in before]
    hooks_log(project, "the rule files changed without the human's accept (after %s %s): %s" % (
        call.agent, call.tool, "; ".join(new)[:600]))
    try:
        append_touched(project, {"t": iso_now(), "event": "rules-changed", "decision": "not accepted",
                                 "agent": call.agent, "who": _who(call), "tool": call.tool, "kind": call.kind,
                                 "command": (call.command or "")[:300], "reason": "; ".join(new)[:300],
                                 "session": call.session})
    except (OSError, IOError, ValueError):
        pass
    if overlay_on(project):
        append_activity(project, {"kind": "blocked", "agent": call.agent, "who": _activity_who(call),
                                  "session": call.session, "what": "The project's rules were changed",
                                  "detail": _plain("Not by you in the app, so the stricter rules hold: "
                                                   + "; ".join(new), 160)})
    return True


def app_auto_open_mode():
    """Return the app's auto-open mode from settings.json: 'on', 'minimized', or 'off'."""
    doc = load_json_or(os.path.join(app_home(), "settings.json"), None)
    val = doc.get("auto_open") if isinstance(doc, dict) else True
    if val is False or (isinstance(val, str) and val.strip().lower() in ("off", "never", "false")):
        return "off"
    if isinstance(val, str) and val.strip().lower() == "minimized":
        return "minimized"
    return "on"


def app_auto_open():
    """10.2: False when the owner switched "Open a project's overlay by itself" off in the app's menu (the app's
    settings.json, "auto_open": false; one switch for every project). Then a session's start opens no window and no
    tab; the owner opens the overlay from the app."""
    return app_auto_open_mode() != "off"


def app_open(project, focus=True, auto=False, session=None, minimized=False):
    """Ask the app for this project's overlay tab (focus: shown, and the window in front). Returns (True, "app")
    when the app has it or was started for it; (False, why) without the app. auto: the request comes from a
    session's start, not from the owner (the app drops it when "open by itself" is off). minimized: ask the app to
    open minimized when launching fresh without force-minimizing an already-open window."""
    cmd = app_command()
    if not cmd:
        return False, "no app"
    if OUT.dry_run:
        return True, "app"
    folder = os.path.join(app_home(), "requests")
    ensure_dir(folder)
    name = "%.6f-%d.json" % (time.time(), os.getpid())
    req = {"open": project.dir, "focus": bool(focus) and not bool(minimized)}
    if auto:
        req["auto"] = True
    if minimized:
        req["minimized"] = True
    sid = str(session or "").strip()
    if sid:
        req["session"] = sid
    _write_small(os.path.join(folder, name + ".tmp"), json.dumps(req))
    os.replace(os.path.join(folder, name + ".tmp"), os.path.join(folder, name))
    if not app_running():
        launch_cmd = cmd + ["--open", project.dir] + (["--minimized"] if minimized else [])
        spawn_detached(launch_cmd, cwd=project.dir, quiet=True,
                       log_path=os.path.join(project.local_dir, "app.log"))
    return True, "app"


def _lock_held(path):
    """True when a process holds the lock file at `path`."""
    if not os.path.isfile(path):
        return False
    try:
        f = open(path, "a+")
    except (OSError, IOError):
        return False
    try:
        if IS_WINDOWS:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        return False
    except (OSError, IOError):
        return True
    finally:
        f.close()


def has_screen():
    return IS_WINDOWS or sys.platform == "darwin" or bool(os.environ.get("DISPLAY") or
                                                          os.environ.get("WAYLAND_DISPLAY"))


def overlay_launch(project, fresh=False, extra=(), auto=False, minimized=False):
    """Start the overlay window for this project, detached. Returns (started, why not). A second window for the
    same project closes itself at once (the lock file), so starting it again is harmless. 9.0: where the UE AgentKit
    app is, it opens the project's tab instead (app_open): (True, "app")."""
    if not extra:
        opened, why = app_open(project, focus=not minimized, auto=auto, minimized=minimized)
        if opened:
            return True, why
    script = overlay_script()
    if not os.path.isfile(script):
        return False, "AgentKit/tools/overlay.py is missing: run setup again"
    if not has_screen():
        return False, "this computer shows no screen to this session (no DISPLAY)"
    python = overlay_python(project, fresh=fresh)
    if not python:
        return False, ("no Python with tkinter (the window toolkit) was found. Install Python from python.org (keep "
                       "\"tcl/tk\" ticked) or, on Linux, the package python3-tk, then run `uak overlay` again")
    # 7.1, Windows: pythonw.exe is a program without a console and is started without one. Any other Python there
    # (python.exe where no pythonw.exe sits next to it, the `py` launcher) is a console program: started without a
    # console, the launcher's own Python and every console program started below it would open a console window.
    # It gets a console that has no window instead, which they all share.
    hidden = IS_WINDOWS and not os.path.basename(python).lower().startswith("pythonw")
    args = list(extra)
    if minimized and "--minimized" not in args:
        args.append("--minimized")
    spawn_detached([python, script, "--project", project.dir] + args, cwd=project.dir, quiet=True,
                   log_path=os.path.join(project.local_dir, "overlay.log"), hidden_console=hidden)
    return True, ""


def _auto_open_overlay_if_closed(project, call):
    """Open the overlay (desktop app tab or standalone window) when a new chat message is sent and no overlay/tab
    is open for this project yet (e.g. after being away, closing the overlay, or restarting the computer). Respects
    both the project's overlay switch and the app's 'auto_open' setting; never steals focus when already open."""
    try:
        if not overlay_on(project) or call.subagent or _activity_who(call):
            return False
        if overlay_running(project):
            return False
        mode = app_auto_open_mode()
        if mode == "off":
            return False
        minimized = (mode == "minimized")
        if app_command():
            return bool(app_open(project, focus=not minimized, auto=True, session=call.session or None,
                                 minimized=minimized)[0])
        return bool(overlay_launch(project, auto=True, minimized=minimized)[0])
    except Exception as exc:  # noqa: BLE001 - never block a chat message over opening the overlay
        hooks_log(project, "overlay not started on prompt: %s: %s" % (type(exc).__name__, exc))
        return False


def activity_text(project, count=12):
    """The last `count` activity lines as plain text (for `uak overlay --text` and a terminal without a window)."""
    try:
        with open(activity_path(project), "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 200000))        # a line can carry a whole touched-files list
            lines = f.read().decode("utf-8", "replace").split("\n")
    except (OSError, IOError):
        return []
    out = []
    for line in lines[-(count * 3):]:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("kind") in ("after", "sub-start", "sub-stop", "sub-stop-all", None):
            continue
        lbl = str(e.get("label") or "").strip()
        who = lbl if lbl else (role_plain(e.get("who"))[4:].capitalize() if e.get("who") else "Director")
        try:
            raw_ts = float(e.get("ts") or 0)
            if not math.isfinite(raw_ts) or raw_ts < 0 or raw_ts > 4102444800.0:
                when = "--:--:--"
            else:
                when = time.strftime("%H:%M:%S", time.localtime(raw_ts))
        except (TypeError, ValueError, OSError, OverflowError):
            when = "--:--:--"
        if e["kind"] == "say":
            text = "%s%s" % (e.get("what", ""), ("  (why: %s)" % e["why"]) if e.get("why") else "")
        elif e["kind"] == "result":
            text = "%s finished: %s" % (e.get("of"), ", ".join("%s=%s" % (k, e[k]) for k in sorted(e)
                                                                 if k in ("ok", "errors", "passed", "failed")))
        elif e["kind"] in ("prompt", "start"):
            text = "Task: %s" % e.get("what", "")
        elif e["kind"] in ("stop", "idle"):
            text = "Finished"
        elif e["kind"] in ("task", "carry"):
            continue                # a step of the agent's own list changed: the window's checklist, no line here
        elif e["kind"] == "session":
            text = "A new session began%s" % (" (after clearing the conversation)" if e.get("source") == "clear"
                                              else "")
        elif e["kind"] in ("list", "report"):       # 7.8: "report" (attached with `uak report`); "list" until 7.7
            if e.get("planned") and isinstance(e.get("plan_options"), list) and len(e["plan_options"]) >= 2:
                text = "Attached %d plan options" % len(e["plan_options"])
            elif e.get("planned") and e.get("option"):
                text = "Attached planned report (%s)" % e["option"]
            else:
                text = ("Sending the planned report" if e.get("planned") else "Sending the report") if e.get("mark") else \
                    ("Attached the planned report" if e.get("planned") else "Attached the report")
        else:
            text = "%s%s" % (e.get("what", e["kind"]), ("  [%s]" % e["detail"]) if e.get("detail") else "")
        out.append("%s  %-12s %s" % (when, who, text))
    return out[-count:]


def cmd_now(ctx, a):
    """The agent's own status line for the overlay: what it is doing and why, in plain words. Display-only: never
    writes to subagents.json or changes hook policy identity."""
    p = ctx.project()
    what = _plain(" ".join(a.what), 120)
    if not what:
        raise UakError('say what you are doing in a few plain words: uak now "Adding a key check to the door" '
                       '--why "the door must stay shut without the red key"', EXIT_USAGE)
    inferred = _infer_shell_entry(p) or {}
    raw_who = str(a.who or os.environ.get("UAK_ROLE") or "").strip()
    explicit_director = bool(raw_who and raw_who.lower() in _DIRECTOR_NAMES)
    ephemeral = False if explicit_director else bool(getattr(a, "ephemeral", False) or inferred.get("ephemeral"))
    if explicit_director:
        who = ""
    elif raw_who:
        who = ("uak-" + raw_who.lower()) if (not ephemeral and not raw_who.lower().startswith("uak-")) else raw_who
    else:
        inf_who = str(inferred.get("who") or "").strip()
        who = "" if inf_who.lower() in _DIRECTOR_NAMES else inf_who
    aid = "" if explicit_director else _norm_actor_id(getattr(a, "id", "") or inferred.get("id") or "")
    label = "" if explicit_director else _plain(getattr(a, "label", "") or inferred.get("label") or "", 40)
    if not OUT.dry_run:
        entry = {"kind": "say", "what": what, "why": _plain(a.why, 160), "who": who}
        if aid:
            entry["id"] = aid
        if label:
            entry["label"] = label
        if ephemeral:
            entry["ephemeral"] = True
        append_activity(p, entry)
    OUT.result({"ok": True, "what": what, "why": _plain(a.why, 160)}) if a.json else OUT.text("noted")
    return EXIT_OK


def cmd_overlay(ctx, a):
    p = ctx.project()
    if a.state:                 # for the window's status row: always JSON, nothing else
        print(json.dumps(overlay_state(p), sort_keys=True))
        return EXIT_OK
    if a.reset:
        # the window is somewhere it cannot be seen or reached (a screen that is gone): back to its first place
        running = overlay_running(p)
        if not OUT.dry_run:
            ensure_dir(p.local_dir)
            if running:
                _write_small(os.path.join(p.local_dir, "overlay.stop"), "reset\n")
            else:
                doc = load_json_or(os.path.join(p.local_dir, "overlay.json"), None)
                if isinstance(doc, dict) and doc.pop("geometry", None) is not None:
                    write_json_atomic(os.path.join(p.local_dir, "overlay.json"), doc)
        OUT.info("The overlay window moves back to the lower right corner of your main screen%s."
                 % ("" if running else " the next time it opens"))
        if a.json:
            OUT.result({"ok": True, "action": "reset", "running": running, "dry_run": OUT.dry_run})
        return EXIT_OK
    if a.delete_task is not None:
        return _overlay_delete_task(p, a)
    if a.history or a.clear_history is not None:
        return _overlay_history(p, a)
    if a.stop:
        running = overlay_running(p)
        if not OUT.dry_run:
            ensure_dir(p.local_dir)
            _write_small(os.path.join(p.local_dir, "overlay.stop"), "stop\n")
        OUT.info("The overlay window closes within a second." if running else
                 "No overlay window of this project is open.")
        if a.json:
            OUT.result({"ok": True, "action": "stop", "was_running": running, "dry_run": OUT.dry_run})
        return EXIT_OK
    if a.text:
        lines = activity_text(p, a.lines)
        if a.json:
            OUT.result({"ok": True, "lines": lines})
        else:
            OUT.text("\n".join(lines) if lines else "No activity recorded yet.")
        return EXIT_OK
    if a.status:
        python = overlay_python(p)
        data = {"ok": True, "on": overlay_on(p), "running": overlay_running(p), "python": python,
                "screen": has_screen(), "activity": activity_path(p)}
        if a.json:
            OUT.result(data)
        else:
            OUT.text("overlay: %s for this project (setup's --overlay / --no-overlay)" % ("on" if data["on"] else "off"))
            OUT.text("window:  %s" % ("open" if data["running"] else "not open"))
            OUT.text("python:  %s" % (python or "none with tkinter found (the window cannot be shown)"))
            cmd = app_command()
            OUT.text("app:     %s" % ("the UE AgentKit app shows it as a tab (%s)" % cmd[0] if cmd else
                                      "no UE AgentKit app: the project's own window"))
            use = history_usage(p)
            OUT.text("history: %s on the disk in %d file%s and the log of now (`uak overlay --history` says more)"
                     % (_size_words(use["bytes"] + use["log_bytes"]), use["files"], "" if use["files"] == 1 else "s"))
        return EXIT_OK
    if overlay_running(p):
        if a.demo:
            OUT.info("The overlay window of this project is open already (close it with `uak overlay --stop`, then "
                     "start the demo).")
            if a.json:
                OUT.result({"ok": True, "action": "already_running", "demo": True, "dry_run": OUT.dry_run})
            return EXIT_OK
        # 7.1: the window may be minimized, or behind other windows: it watches for this file and comes back
        if OUT.dry_run:
            OUT.info("The overlay window of this project is open already. Would ask it to come to the front.")
            if a.json:
                OUT.result({"ok": True, "action": "show", "already_running": True, "dry_run": True})
            return EXIT_OK
        ensure_dir(p.local_dir)
        _write_small(os.path.join(p.local_dir, "overlay.show"), "show\n")
        OUT.info("The overlay window of this project is open already. It comes to the front within a second, also "
                 "when it was minimized.")
        if a.json:
            OUT.result({"ok": True, "action": "show", "already_running": True, "dry_run": False})
        return EXIT_OK
    if OUT.dry_run:
        OUT.info("Would start the overlay window.")
        if a.json:
            OUT.result({"ok": True, "action": "start", "demo": bool(a.demo), "dry_run": True})
        return EXIT_OK
    started, why = overlay_launch(p, fresh=True, extra=["--demo"] if a.demo else [])
    if not started:
        raise UakError("the overlay window cannot be shown: %s." % why, EXIT_ENV,
                       hint="`uak overlay --text` prints the same lines here.")
    if why == "app":
        OUT.info("The UE AgentKit app shows this project's overlay as a tab (it opens if it was not open). "
                 "`uak overlay --stop` closes the tab.")
        if a.json:
            OUT.result({"ok": True, "action": "start", "host": "app", "demo": bool(a.demo)})
        return EXIT_OK
    OUT.info("Overlay window started%s. Drag it anywhere, resize it at its lower right corner, double-click for the "
             "small view, right-click for the menu. The \"-\" button in its top bar minimizes it (`uak overlay` "
             "brings it back). `uak overlay --stop` closes it." % (" (demo)" if a.demo else ""))
    if a.json:
        OUT.result({"ok": True, "action": "start", "host": "standalone", "demo": bool(a.demo)})
    return EXIT_OK


def _size_words(n):
    return "%d bytes" % n if n < 1024 else "%.0f KB" % (n / 1024.0) if n < 1024 * 1024 else "%.1f MB" % (n / 1048576.0)


def _overlay_delete_task(p, a):
    """`uak overlay --delete-task SESSION --from T0 --until T1`: delete one task of the history (the overlay window's
    right-click menu runs it after the owner's yes)."""
    try:
        t0 = float(a.task_from)
        t1 = float(a.task_until) if a.task_until not in (None, "") else float("inf")
    except (TypeError, ValueError):
        raise UakError("--delete-task needs --from with the task's start time (and --until with the next task's)",
                       EXIT_USAGE, hint="uak overlay --delete-task <session> --from 1796000000.5 --until 1796000900")
    what = "the task of %s" % time.strftime("%d %b %Y %H:%M", time.localtime(t0)).lstrip("0")
    would = delete_task(p, a.delete_task or "", t0, t1, dry=True)
    if would["running"]:
        raise UakError("%s is still running: it can be deleted once it has ended." % what, EXIT_USAGE)
    if OUT.dry_run:
        OUT.info("Would delete %s (%d lines)." % (what, would["lines"]))
        if a.json:
            OUT.result(dict(would, ok=True, dry_run=True, deleted=False))
        return EXIT_OK
    if not would["lines"]:
        OUT.info("Nothing to delete: no lines of %s." % what)
        if a.json:
            OUT.result(dict(would, ok=True, deleted=False))
        return EXIT_OK
    if not a.yes:
        if not sys.stdin or not sys.stdin.isatty():
            raise UakError("deleting %s needs a yes: add --yes." % what, EXIT_USAGE)
        prompt_out = sys.stderr if a.json else sys.stdout
        prompt_out.write("Delete %s? It cannot be brought back. Type yes: " % what)
        prompt_out.flush()
        if sys.stdin.readline().strip().lower() not in ("y", "yes"):
            OUT.info("Nothing deleted.")
            if a.json:
                OUT.result({"ok": True, "deleted": False, "cancelled": True})
            return EXIT_OK
    done = delete_task(p, a.delete_task or "", t0, t1)
    clear_changes(p, None, session=a.delete_task or "", span=(t0, t1))      # 9.8: that task's kept changes too
    if a.json:
        OUT.result(dict(done, ok=not done["running"]))
    else:
        OUT.info("Deleted %s: %d lines, %s freed." % (what, done["lines"], _size_words(done["bytes"])))
    if done.get("unreadable"):
        OUT.warn("Not searched because it cannot be read (damaged): %s." % ", ".join(done["unreadable"]))
    return EXIT_OK


def _overlay_history(p, a):
    """`uak overlay --history`: how much the history of earlier tasks takes on the disk. `--clear-history WHEN`:
    delete it up to a point (all, 30d, 2w, 6m, 1y, or a date 2026-11-01), after a yes."""
    use = history_usage(p, count=True)
    total = use["bytes"] + use["log_bytes"]
    since = time.strftime("%d %b %Y", time.localtime(use["oldest"])).lstrip("0") if use["oldest"] else None
    if a.clear_history is None:
        if a.json:
            OUT.result(dict(use, ok=True, total=total, folder=history_dir(p)))
        else:
            OUT.text("history: about %d task%s (the one of now included), %s on the disk%s"
                     % (use["tasks"], "" if use["tasks"] == 1 else "s", _size_words(total),
                        (" (since %s)" % since) if since else ""))
            OUT.text("         %d file%s in %s (%s) and the log of now (%s)"
                     % (use["files"], "" if use["files"] == 1 else "s", history_dir(p), _size_words(use["bytes"]),
                        _size_words(use["log_bytes"])))
            OUT.text("         It is kept until you delete it: `uak overlay --clear-history 30d` (older than 30 days; "
                     "also 2w, 6m, 1y, a date such as 2026-11-01, or all), or the window's menu, History.")
            if use.get("unreadable"):
                OUT.text("         Damaged, not counted: %s (`uak overlay --clear-history all` deletes such a file; "
                         "a date or a length deletes it when all of it is older)." % ", ".join(use["unreadable"]))
        return EXIT_OK
    try:
        cutoff = history_when(a.clear_history)
    except (ValueError, OverflowError):
        raise UakError("`--clear-history %s`: say all, a length of time (30d, 2w, 6m, 1y) or a date (2026-11-01)."
                       % a.clear_history, EXIT_USAGE)
    what = "all of the history" if cutoff is None else \
        "every task that began before %s" % time.strftime("%d %b %Y %H:%M", time.localtime(cutoff)).lstrip("0")
    would = clear_history(p, cutoff, dry=True)
    if OUT.dry_run or not (would["files"] or would["trimmed"] or would["bytes"]):
        note = "Would delete %s: %d file%s, %s." if OUT.dry_run else "Nothing to delete (%s): %d file%s, %s."
        OUT.info(note % (what, would["files"], "" if would["files"] == 1 else "s", _size_words(would["bytes"])))
        if a.json:
            OUT.result(dict(would, ok=True, dry_run=OUT.dry_run, deleted=False))
        return EXIT_OK
    if not a.yes:
        if not sys.stdin or not sys.stdin.isatty():
            raise UakError("deleting %s (%s) needs a yes: add --yes." % (what, _size_words(would["bytes"])), EXIT_USAGE)
        prompt_out = sys.stderr if a.json else sys.stdout
        prompt_out.write("Delete %s (%s)? It cannot be brought back. Type yes: " % (what, _size_words(would["bytes"])))
        prompt_out.flush()
        if sys.stdin.readline().strip().lower() not in ("y", "yes"):
            OUT.info("Nothing deleted.")
            if a.json:
                OUT.result({"ok": True, "deleted": False, "cancelled": True})
            return EXIT_OK
    done = clear_history(p, cutoff)
    done["bytes"] += clear_changes(p, cutoff)       # 9.8: the kept changes of those tasks go with them
    left = history_usage(p)
    if a.json:
        OUT.result(dict(done, ok=True, left=left["bytes"] + left["log_bytes"]))
    else:
        OUT.info("Deleted %s: %s freed, %s left." % (what, _size_words(done["bytes"]),
                                                   _size_words(left["bytes"] + left["log_bytes"])))
    if done.get("unreadable"):
        OUT.warn("Left as it is because it cannot be read (damaged): %s." % ", ".join(done["unreadable"]))
    return EXIT_OK


def _doctor_overlay(checks, p):
    """One line on the overlay window (6.3): on or off, and when it is on whether it can be shown here and whether
    anything has been written for it yet."""
    if not overlay_on(p):
        _check(checks, "overlay", "info", "off (the window that shows what the agents are doing; turn it on with "
                                          "setup's --overlay, or open it once with `uak overlay`)")
        return
    if not os.path.isfile(overlay_script()):
        _check(checks, "overlay", "warn", "on, but AgentKit/tools/overlay.py is missing", "Re-run AgentKit setup.")
        return
    python = overlay_python(p)
    if not python:
        _check(checks, "overlay", "warn", "on, but no Python with tkinter (the window toolkit) was found, so the "
               "window cannot be shown on this computer",
               "Install Python from python.org (keep \"tcl/tk\" ticked) or, on Linux, the package python3-tk, then "
               "run `uak overlay`. Until then `uak overlay --text` prints the same lines.")
        return
    last = _last_log_line(activity_path(p))
    when = ""
    if isinstance(last, dict) and last.get("ts"):
        try:
            when = "; last news %s" % time.strftime("%Y-%m-%d %H:%M", time.localtime(float(last["ts"])))
        except (TypeError, ValueError, OverflowError, OSError):
            when = ""
    _check(checks, "overlay", "ok", "on, window %s (%s)%s" % ("open" if overlay_running(p) else "not open: it opens "
                                                             "with the next session, or with `uak overlay`", python,
                                                             when or "; nothing recorded yet"))


SUBAGENT_NAMES_FILE = "subagent-names.jsonl"
SUBAGENT_NAMES_MAX = 256 * 1024     # the file is cut back to its newest lines past this size
SUBAGENTS_STATE_FILE = "subagents.json"
SUBAGENTS_LOCK_FILE = "subagents.lock"
_SUBAGENT_CONV_RX = _rx(r'\\?"(?:conversationId|conversation_id)\\?"\s*:\s*\\?"([^"\\\r\n]{4,240})\\?"')
_SUBAGENT_PLAIN_CONV_RX = _rx(r'\b(?:conversationId|conversation_id|conversation\s+ID)\s*[:=]\s*["\']?([A-Za-z0-9_./:-]{4,240})["\']?')


class _SubagentsLock(_LocalLock):
    """Cross-platform file lock around AgentKit/.local/subagents.json (best effort; never raises or deadlocks)."""

    def __init__(self, project, timeout=1.5):
        super(_SubagentsLock, self).__init__(os.path.join(project.local_dir, SUBAGENTS_LOCK_FILE),
                                             timeout=timeout, best_effort=True)


def _subagents_empty():
    return {"defined": {}, "children": {}, "turns": {}, "claude_pending": [], "ag_pending": []}


def _read_subagents(project):
    """Read AgentKit/.local/subagents.json with brief Windows retry; returns normalized dict."""
    path = os.path.join(project.local_dir, SUBAGENTS_STATE_FILE)
    for attempt in range(4):
        try:
            doc = load_json_or(path, None)
            if isinstance(doc, dict):
                base = _subagents_empty()
                for k in base:
                    if isinstance(doc.get(k), type(base[k])):
                        base[k] = doc[k]
                return base
            return _subagents_empty()
        except (OSError, IOError):
            if attempt < 3:
                time.sleep(0.02)
    return _subagents_empty()


def _update_subagents(project, fn):
    """Mutate AgentKit/.local/subagents.json under file lock; fn(doc) -> (changed, result)."""
    path = os.path.join(project.local_dir, SUBAGENTS_STATE_FILE)
    with _SubagentsLock(project):
        doc = _read_subagents(project)
        now = time.time()
        cutoff = now - 48 * 3600.0
        # Prune stale records to keep file small and fast
        children = doc["children"]
        if len(children) > 160:
            keep = sorted(children.items(), key=lambda kv: float((kv[1] or {}).get("ts") or 0))[-120:]
            doc["children"] = dict((k, v) for k, v in keep if isinstance(v, dict) and
                                   (v.get("active") or float(v.get("ts") or 0) >= cutoff))
        defined = doc["defined"]
        if len(defined) > 60:
            keep = sorted(defined.items(), key=lambda kv: float((kv[1] or {}).get("ts") or 0))[-40:]
            doc["defined"] = dict(keep)
        turns = doc["turns"]
        if len(turns) > 40:
            keep = sorted(turns.items(), key=lambda kv: float((kv[1] or {}).get("ts") or 0))[-30:]
            doc["turns"] = dict(keep)
        doc["claude_pending"] = [x for x in doc["claude_pending"]
                                 if isinstance(x, dict) and now - float(x.get("ts") or 0) <= 120.0][-40:]
        doc["ag_pending"] = [x for x in doc["ag_pending"]
                             if isinstance(x, dict) and now - float(x.get("ts") or 0) <= 120.0][-40:]
        changed, result = fn(doc)
        if changed:
            ensure_dir(project.local_dir)
            for attempt in range(5):
                try:
                    write_json_atomic(path, doc)
                    break
                except (OSError, IOError):
                    if attempt < 4:
                        time.sleep(0.025)
        return result


def _find_child(doc, cid):
    """Look up a subagent record by raw or normalized conversation/agent id."""
    children = doc.get("children") if isinstance(doc, dict) else None
    if not isinstance(children, dict) or not cid:
        return None
    norm = _norm_actor_id(cid)
    rec = children.get(norm) or children.get(str(cid).strip())
    return rec if isinstance(rec, dict) else None


def _is_installed_role(project, name):
    """True when `name` is an installed AgentKit uak-* specialist for this project."""
    low = str(name or "").strip().lower()
    if not low or not low.startswith(SPECIALIST_PREFIX):
        return False
    installed = HookPolicy._load_specialist_roles(project)
    return (low in installed) if installed else bool(re.match(r"^uak-[a-z0-9][a-z0-9-]*$", low))


def _register_child_in_doc(project, doc, cid, root_id, parent_id, tname, role_lbl, now):
    """Insert/update one subagent entry in doc['children']; returns (rec, promoted_list)."""
    key = _norm_actor_id(cid)
    if not key:
        return None, []
    tname_clean = str(tname or "").strip()
    is_static = _is_installed_role(project, tname_clean)
    who = tname_clean.lower() if is_static else (tname_clean or "subagent")
    short_role = _short_subagent_label(role_lbl, "" if is_static else who)
    children = doc["children"]
    # Check whether another active sibling in the same session already runs this same static specialist
    same_active = [k for k, v in children.items()
                   if k != key and isinstance(v, dict) and v.get("active") and
                   v.get("session") == root_id and v.get("who") == who]
    promoted = []
    if is_static and not same_active:
        ephemeral = False
        label = _short_subagent_label(role_lbl) if role_lbl else ""
    elif is_static and same_active:
        ephemeral = True
        base_lbl = role_plain(who)[4:]
        base_lbl = (base_lbl[:1].upper() + base_lbl[1:]) if base_lbl else ""
        used_labels = set((children[sk].get("label") or "").lower() for sk in same_active if children[sk].get("label"))
        # Promote already-running static sibling(s) to ephemeral badges so parallel instances are distinct
        for sk in same_active:
            sv = children[sk]
            if not sv.get("ephemeral"):
                sv["ephemeral"] = True
                if not sv.get("label"):
                    n = 1
                    while True:
                        cand_p = _short_subagent_label("%s #%d" % (base_lbl, n))
                        if cand_p.lower() not in used_labels:
                            sv["label"] = cand_p
                            used_labels.add(cand_p.lower())
                            break
                        n += 1
                promoted.append(dict(sv, id=sk))
        cand = _short_subagent_label(role_lbl) if role_lbl else ""
        if not cand or cand.lower() in used_labels:
            n = 1
            while True:
                cand = _short_subagent_label("%s #%d" % (base_lbl, n))
                if cand.lower() not in used_labels:
                    break
                n += 1
        label = cand
    else:
        ephemeral = True
        label = short_role or _short_subagent_label(who, "Helper")
    defined = doc["defined"].get(tname_clean.lower()) or doc["defined"].get(tname_clean)
    if not isinstance(defined, dict):
        low_t = tname_clean.lower()
        defined = next((v for k, v in doc["defined"].items()
                        if str(k).lower() == low_t and isinstance(v, dict)), {})
    readonly = False
    defined_write = False
    if tname_clean.lower() == "research":
        readonly = True
    elif isinstance(defined, dict) and defined:
        if defined.get("enable_write_tools") is True:
            defined_write = True
        else:
            readonly = True
    prev = children.get(key) if isinstance(children.get(key), dict) else {}
    if prev.get("readonly") is True and str(prev.get("who") or "").strip().lower() == who.lower():
        readonly = True
        defined_write = False
    rec = {
        "session": root_id,
        "parent": _norm_actor_id(parent_id) or root_id,
        "who": who,
        "label": label,
        "ephemeral": ephemeral,
        "readonly": readonly,
        "defined_write": defined_write,
        "active": True,
        "started_logged": bool(prev.get("started_logged")),
        "ts": now,
    }
    children[key] = rec
    return dict(rec, id=key), promoted


def _norm_prompt(text):
    """Normalized prefix of a subagent prompt/lastUserInput for deterministic Antigravity spawn correlation."""
    return " ".join(str(text or "").split())[:300]


def _extract_subagent_ids(payload, call):
    """Extract newly spawned subagent conversationIds in Subagents[] order from PostToolUse payload (result first,
    bounded 128 KB transcript tail fallback for Antigravity where PostToolUse omits result). Handles JSON objects,
    nested JSON-encoded strings, escaped quotes in JSONL transcripts, snake_case conversation_id, and plain text,
    while excluding the calling parent/root conversationId."""
    exclude = set()
    for pid in (getattr(call, "conversation_id", ""), getattr(call, "root_conversation_id", "")):
        pid = str(pid or "").strip()
        if pid:
            exclude.add(pid)
            norm = _norm_actor_id(pid)
            if norm:
                exclude.add(norm)

    def _keep(cid, seen, out):
        cid = str(cid or "").strip()
        if not cid or cid in seen or cid in exclude:
            return
        norm = _norm_actor_id(cid)
        if not norm or norm in exclude:
            return
        seen.add(cid)
        out.append(cid)

    def scan(text, seen=None, out=None):
        seen = seen if seen is not None else set()
        out = out if out is not None else []
        for rx in (_SUBAGENT_CONV_RX, _SUBAGENT_PLAIN_CONV_RX):
            for m in rx.finditer(text or ""):
                _keep(m.group(1), seen, out)
        return out

    def walk(obj, seen, out, depth=0):
        if depth > 6:
            return
        if isinstance(obj, dict):
            for k in ("conversationIds", "conversation_ids"):
                arr = obj.get(k)
                if isinstance(arr, list):
                    for item in arr:
                        if isinstance(item, str):
                            _keep(item, seen, out)
            for k in ("conversationId", "conversation_id"):
                v = obj.get(k)
                if isinstance(v, str):
                    _keep(v, seen, out)
            for k, v in obj.items():
                if k in ("conversationId", "conversation_id", "rootConversationId", "root_conversation_id"):
                    continue
                if isinstance(v, (dict, list)):
                    walk(v, seen, out, depth + 1)
                elif isinstance(v, str) and ("conversation" in v.lower()):
                    parsed = None
                    s = v.strip()
                    if s.startswith(("{", "[")):
                        try:
                            parsed = json.loads(s)
                        except (TypeError, ValueError):
                            parsed = None
                    if isinstance(parsed, (dict, list)):
                        walk(parsed, seen, out, depth + 1)
                    else:
                        scan(v, seen, out)
        elif isinstance(obj, list):
            for item in obj:
                if isinstance(item, (dict, list)):
                    walk(item, seen, out, depth + 1)
                elif isinstance(item, str) and ("conversation" in item.lower()):
                    scan(item, seen, out)

    for key in ("result", "tool_response", "output"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            try:
                parsed = json.loads(val)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, (dict, list)):
                seen, out = set(), []
                walk(parsed, seen, out)
                if out:
                    return out
            ids = scan(val)
            if ids:
                return ids
        elif isinstance(val, (dict, list)):
            seen, out = set(), []
            walk(val, seen, out)
            if out:
                return out
            try:
                ids = scan(json.dumps(val))
                if ids:
                    return ids
            except (TypeError, ValueError):
                pass
    # Fallback: bounded 128 KB tail scan of transcriptPath (never read unbounded logs inside a hook)
    tpath = str(payload.get("transcriptPath") or "").strip()
    if tpath:
        cands = []
        if os.path.basename(tpath) == "transcript.jsonl":
            full_t = os.path.join(os.path.dirname(tpath), "transcript_full.jsonl")
            if os.path.isfile(full_t):
                cands.append(full_t)
        if os.path.isfile(tpath):
            cands.append(tpath)
        node = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
        tc_id = str(node.get("id") or "").strip()
        for path in cands:
            try:
                with open(path, "rb") as f:
                    f.seek(0, os.SEEK_END)
                    start = max(0, f.tell() - 131072)
                    f.seek(start)
                    lines = f.read().decode("utf-8", "replace").splitlines()[1 if start else 0:]
                for line in reversed(lines):
                    low_line = line.lower()
                    if "conversationid" not in low_line and "conversation_id" not in low_line and \
                            "conversation id" not in low_line:
                        continue
                    if tc_id and tc_id not in line and "invoke_subagent" not in low_line:
                        continue
                    try:
                        obj = json.loads(line)
                    except (TypeError, ValueError):
                        obj = None
                    if isinstance(obj, (dict, list)):
                        seen, out = set(), []
                        walk(obj, seen, out)
                        if out:
                            return out
                    ids = scan(line)
                    if ids:
                        return ids
            except (OSError, IOError):
                continue
    return []


def _record_defined_subagent(project, call):
    """Record a permitted define_subagent call in subagents.json so later invoke_subagent inherits its write flag."""
    if str(call.tool or "").lower() != "define_subagent":
        return
    inp = call.input if isinstance(call.input, dict) else {}
    name = str(inp.get("name") or inp.get("Name") or "").strip()
    if not name or name.lower().startswith(SPECIALIST_PREFIX):
        return
    def _mut(doc):
        low = name.lower()
        for k in [k for k in list(doc["defined"]) if str(k).lower() == low and k != low]:
            doc["defined"].pop(k, None)
        doc["defined"][low] = {
            "enable_write_tools": bool(inp.get("enable_write_tools") is True),
            "enable_mcp_tools": bool(inp.get("enable_mcp_tools") is True),
            "ts": round(time.time(), 2),
        }
        return True, None
    try:
        _update_subagents(project, _mut)
    except Exception as exc:  # noqa: BLE001
        hooks_log(project, "define_subagent state not kept: %s: %s" % (type(exc).__name__, exc))


def _record_antigravity_pending(project, call):
    """Record a permitted Antigravity invoke_subagent call in subagents.json before spawn so a child whose hooks
    race ahead of parent PostToolUse (or when PostToolUse omits result) can bind deterministically via its prompt."""
    if call.format != "antigravity" or call.subagent or \
            str(call.tool or "").lower() not in ("invoke_subagent", "start_subagent"):
        return
    inp = call.input if isinstance(call.input, dict) else {}
    subs = inp.get("Subagents") if isinstance(inp.get("Subagents"), list) and inp.get("Subagents") else [inp]
    subs = [s for s in subs if isinstance(s, dict)]
    if not subs or not call.session:
        return
    now = round(time.time(), 2)
    parent_id = call.conversation_id or call.session
    entries = []
    for sub in subs:
        tname = str(sub.get("TypeName") or sub.get("type_name") or sub.get("subagent_type") or
                    sub.get("name") or "").strip()
        role_lbl = str(sub.get("Role") or sub.get("role") or "").strip()
        prompt_norm = _norm_prompt(sub.get("Prompt") or sub.get("prompt") or "")
        entries.append({
            "session": call.session,
            "parent": parent_id,
            "who": tname,
            "label": role_lbl,
            "prompt": prompt_norm,
            "ts": now,
        })
    def _mut(doc):
        doc["ag_pending"].extend(entries)
        return True, None
    try:
        _update_subagents(project, _mut)
    except Exception as exc:  # noqa: BLE001
        hooks_log(project, "antigravity pending subagent not kept: %s: %s" % (type(exc).__name__, exc))


def _record_claude_pending(project, call):
    """Record a permitted Claude Agent/Task or Codex spawn_agent/resume_agent call so SubagentStart can attach its
    short description label."""
    low = str(call.tool or "").lower()
    if call.format == "claude":
        if low not in ("agent", "task"):
            return
    elif call.format == "codex":
        if low not in ("spawn_agent", "collaborationspawn_agent", "collaboration_spawn_agent",
                       "resume_agent", "collaborationresume_agent", "collaboration_resume_agent"):
            return
    else:
        return
    inp = call.input if isinstance(call.input, dict) else {}
    who = str(inp.get("agent_type") or inp.get("subagent_type") or "").strip()
    desc = str(inp.get("nickname") or inp.get("description") or inp.get("message") or "").strip()
    if low in ("resume_agent", "collaborationresume_agent", "collaboration_resume_agent"):
        resume_id = _norm_actor_id(inp.get("id") or inp.get("agent_id") or inp.get("target") or
                                   inp.get("resume") or "")
    else:
        resume_id = _norm_actor_id(inp.get("resume") or inp.get("agent_id") or "")
    label = _short_subagent_label(desc, "" if _is_installed_role(project, who) else who)
    now = round(time.time(), 2)
    def _mut(doc):
        if resume_id:
            ch = doc["children"].get(resume_id)
            if isinstance(ch, dict):
                ch["active"] = True
                ch["ts"] = now
                explicit_desc = str(inp.get("nickname") or inp.get("description") or "").strip()
                if explicit_desc:
                    ch["label"] = _short_subagent_label(explicit_desc, "")
                return True, None
            if not who and not label:
                return False, None
        entry = {
            "session": call.session,
            "format": call.format,
            "who": who,
            "label": label,
            "ts": now,
        }
        if resume_id:
            entry["resume"] = resume_id
        doc["claude_pending"].append(entry)
        return True, None
    try:
        _update_subagents(project, _mut)
    except Exception as exc:  # noqa: BLE001
        hooks_log(project, "claude pending subagent not kept: %s: %s" % (type(exc).__name__, exc))


def _maybe_antigravity_prompt(project, call, open_overlay=False, force_turn=False):
    """10.46 / 10.47: detect new Antigravity user prompt boundaries from lastUserInput (via PreInvocation
    invocationNum == 0 or PreToolUse/Stop fallback). Returns True when this turn should auto-open the overlay
    if not already open."""
    if call.format != "antigravity" or call.subagent or not overlay_on(project):
        return False
    prompt = str(call.payload.get("lastUserInput") or "").strip()
    if prompt and program_notice(prompt):
        return False
    if not prompt:
        if force_turn:
            if open_overlay:
                _auto_open_overlay_if_closed(project, call)
            return True
        return False
    sid = call.session
    if not sid:
        if force_turn:
            should_open = not _is_control_slash(prompt)
            if open_overlay and should_open:
                _auto_open_overlay_if_closed(project, call)
            return should_open
        return False
    def _mut(doc):
        turn = doc["turns"].get(sid) if isinstance(doc["turns"].get(sid), dict) else {}
        clipped = prompt[:500]
        if clipped != turn.get("last_prompt") or turn.get("idle") or force_turn:
            doc["turns"][sid] = {"last_prompt": clipped, "idle": False, "ts": round(time.time(), 2)}
            return True, True
        return False, False
    try:
        if _update_subagents(project, _mut):
            line = {"kind": "prompt", "what": _plain(prompt.splitlines()[0], 160), "agent": call.agent, "session": sid}
            if prompt.startswith("/"):
                line["soft"] = True
            append_activity(project, line)
            should_open = not _is_control_slash(prompt)
            if open_overlay and should_open:
                _auto_open_overlay_if_closed(project, call)
            return should_open
    except Exception as exc:  # noqa: BLE001
        hooks_log(project, "antigravity prompt not kept: %s: %s" % (type(exc).__name__, exc))
    return False


def _emit_sub_event(project, kind, rec, agent, session):
    """Write a sub-start or sub-stop activity line with base who + optional id/label/ephemeral."""
    if not overlay_on(project) or not isinstance(rec, dict):
        return
    entry = {"kind": kind, "who": rec.get("who") or "subagent", "agent": agent, "session": session}
    aid = _norm_actor_id(rec.get("id") or "")
    if aid:
        entry["id"] = aid
    lbl = str(rec.get("label") or "").strip()
    if lbl:
        entry["label"] = lbl[:40]
    if rec.get("ephemeral"):
        entry["ephemeral"] = True
    append_activity(project, entry)


def _post_tool_subagents(project, call):
    """10.46 / 10.55: correlate Antigravity define_subagent, invoke_subagent, send_message, and manage_subagents
    PostToolUse events."""
    low = str(call.tool or "").lower()
    inp = call.input if isinstance(call.input, dict) else {}
    if low == "define_subagent":
        _record_defined_subagent(project, call)
        return
    if low in ("invoke_subagent", "start_subagent"):
        subs = inp.get("Subagents") if isinstance(inp.get("Subagents"), list) and inp.get("Subagents") else [inp]
        subs = [s for s in subs if isinstance(s, dict)]
        ids = _extract_subagent_ids(call.payload, call)
        if not subs:
            return
        if not ids:
            _record_antigravity_pending(project, call)
            return
        pairs = list(zip(ids, subs))
        parent_id = call.conversation_id or call.session
        root_id = call.session
        now = round(time.time(), 2)
        def _mut(doc):
            created, promoted = [], []
            pend = doc["ag_pending"]
            for cid, sub in pairs:
                tname = str(sub.get("TypeName") or sub.get("type_name") or sub.get("subagent_type") or
                            sub.get("name") or "").strip()
                role_lbl = str(sub.get("Role") or sub.get("role") or "").strip()
                p_norm = _norm_prompt(sub.get("Prompt") or sub.get("prompt") or "")
                for idx, item in enumerate(pend):
                    if item.get("session") == root_id and item.get("who") == tname and (
                            not p_norm or item.get("prompt") == p_norm):
                        pend.pop(idx)
                        break
                rec, prom = _register_child_in_doc(project, doc, cid, root_id, parent_id, tname, role_lbl, now)
                if rec:
                    key = rec["id"]
                    need_log = not doc["children"][key].get("started_logged")
                    doc["children"][key]["started_logged"] = True
                    created.append((rec, need_log))
                promoted.extend(prom)
            return bool(created or promoted), (created, promoted)
        created, promoted = _update_subagents(project, _mut)
        if created:
            def _ensure_clock(s):
                if s.get("task_started"):
                    return False
                _start_task_clock(s)
                return True
            _update_session(project, _ensure_clock, timeout=1.5, best_effort=True)
        for prom in promoted:
            _emit_sub_event(project, "sub-start", prom, call.agent, call.session)
        for rec, need_log in created:
            if need_log:
                if rec.get("who"):
                    append_touched(project, {"t": iso_now(), "event": "subagent-start", "agent": call.agent,
                                             "who": rec["who"], "session": call.session})
                _emit_sub_event(project, "sub-start", rec, call.agent, call.session)
    elif low in ("send_message", "sendmessage") and not call.subagent:
        rec_id = _norm_actor_id(inp.get("Recipient") or inp.get("recipient") or "")
        if not rec_id:
            return
        def _mut(doc):
            ch = doc["children"].get(rec_id)
            if isinstance(ch, dict):
                ch["active"] = True
                ch["ts"] = round(time.time(), 2)
                return True, dict(ch, id=rec_id)
            return False, None
        woken = _update_subagents(project, _mut)
        if woken:
            _emit_sub_event(project, "sub-start", woken, call.agent, call.session)
    elif low == "manage_subagents":
        action = str(inp.get("Action") or inp.get("action") or "").strip().lower()
        if action not in ("kill", "kill_all"):
            return
        target_ids = [_norm_actor_id(x) for x in (inp.get("ConversationIds") or []) if _norm_actor_id(x)] \
            if isinstance(inp.get("ConversationIds"), list) else []
        def _mut(doc):
            children = doc["children"]
            stopped = []
            if action == "kill_all":
                for k, v in children.items():
                    if isinstance(v, dict) and v.get("active") and v.get("session") == call.session:
                        v["active"] = False
                        stopped.append(dict(v, id=k))
            else:
                victims = set(target_ids)
                # Cascade to all descendants via parent link
                growing = True
                while growing:
                    growing = False
                    for k, v in children.items():
                        if k not in victims and isinstance(v, dict) and v.get("parent") in victims:
                            victims.add(k)
                            growing = True
                for k in sorted(victims):
                    v = children.get(k)
                    if isinstance(v, dict) and v.get("active"):
                        v["active"] = False
                        stopped.append(dict(v, id=k))
            return bool(stopped), stopped
        stopped = _update_subagents(project, _mut)
        for rec in stopped:
            _emit_sub_event(project, "sub-stop", rec, call.agent, call.session)
            if rec.get("who"):
                append_touched(project, {"t": iso_now(), "event": "subagent-stop", "agent": call.agent,
                                         "who": rec["who"], "session": call.session})


def _subagent_name(project, run, session):
    """The name a run was started under (the newest line for its id; one of the same session first), or None."""
    try:
        with open(os.path.join(project.local_dir, SUBAGENT_NAMES_FILE), "rb") as f:
            f.seek(0, os.SEEK_END)
            start = max(0, f.tell() - SUBAGENT_NAMES_MAX)
            f.seek(start)
            lines = f.read().decode("utf-8", "replace").splitlines()[1 if start else 0:]
    except (OSError, IOError):
        return None
    any_session = None
    for line in reversed(lines):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict) or rec.get("id") != run or not isinstance(rec.get("name"), str):
            continue
        if not session or rec.get("session") == session:
            return rec["name"]
        any_session = any_session or rec["name"]
    return any_session


def _prompt_matches(child_prompt, pending_prompt):
    """True when a child's normalized lastUserInput matches a pending invoke_subagent Prompt."""
    if not child_prompt or not pending_prompt:
        return False
    if child_prompt == pending_prompt:
        return True
    if len(pending_prompt) >= 12 and len(child_prompt) >= 12 and (
            child_prompt.startswith(pending_prompt[:80]) or pending_prompt.startswith(child_prompt[:80])):
        return True
    return False


def _read_transcript_head(payload):
    """Bounded 32 KB normalized prefix of a child's transcriptPath, for prompt matching when lastUserInput is absent."""
    tpath = str(payload.get("transcriptPath") or "").strip()
    if not tpath or not os.path.isfile(tpath):
        return ""
    try:
        with open(tpath, "rb") as f:
            raw = f.read(32768).decode("utf-8", "replace")
        return " ".join(raw.split())
    except (OSError, IOError):
        return ""


def name_subagent(project, call):
    """Resolve subagent identity across hosts (never raises):
    - Qwen Code (`subagent_names == "start-event"`): tracks agent_id -> agent_type in subagent-names.jsonl.
    - Antigravity (`call.child_id`): resolves child conversationId from subagents.json (populated by
      PostToolUse(invoke_subagent), with deterministic prompt-matched fallback from PreToolUse ag_pending so a child
      never races ahead of parent PostToolUse or fails when PostToolUse omits result), setting role (installed uak-*
      only), label, ephemeral, readonly, parent_id.
    - Claude Code & Codex (`call.agent_id`): tracks per-instance roles, labels, and parallel-same-role promotion in
      subagents.json so resumed turns keep their specialist role even when `agent_type` is omitted."""
    try:
        if call.format == "antigravity" and call.child_id:
            doc = _read_subagents(project)
            rec = _find_child(doc, call.child_id)
            call.actor_id = _norm_actor_id(call.child_id)
            if rec is None and call.session:
                pend = [x for x in doc.get("ag_pending") or []
                        if isinstance(x, dict) and x.get("session") == call.session]
                if pend:
                    now = time.time()
                    # Brief bounded yield when PostToolUse(invoke_subagent) may still be mid-write
                    if call.event in ("pre-tool", "post-tool") and any(
                            now - float(x.get("ts") or 0) < 2.0 for x in pend):
                        for _ in range(2):
                            time.sleep(0.035)
                            doc = _read_subagents(project)
                            rec = _find_child(doc, call.child_id)
                            if rec is not None:
                                break
                if rec is None and pend:
                    child_prompt = _norm_prompt(call.payload.get("lastUserInput") or "")
                    t_head = "" if child_prompt else _read_transcript_head(call.payload)
                    if child_prompt or t_head:
                        claim_now = round(time.time(), 2)
                        def _claim(d):
                            existing = _find_child(d, call.child_id)
                            if existing is not None:
                                return False, (existing, [], False)
                            plist = d["ag_pending"]
                            hits = []
                            for idx, item in enumerate(plist):
                                if not isinstance(item, dict) or item.get("session") != call.session:
                                    continue
                                pp = str(item.get("prompt") or "")
                                if child_prompt and _prompt_matches(child_prompt, pp):
                                    hits.append(idx)
                                elif t_head and len(pp) >= 12 and pp in t_head:
                                    hits.append(idx)
                            if not hits:
                                return False, (None, [], False)
                            # Refuse to guess if two pending spawns with different roles match the same prompt
                            matched_whos = set(str(plist[i].get("who") or "").strip().lower() for i in hits)
                            if len(matched_whos) > 1:
                                return False, (None, [], False)
                            item = plist.pop(hits[0])
                            crec, prom = _register_child_in_doc(
                                project, d, call.child_id, call.session,
                                item.get("parent") or call.root_conversation_id or call.session,
                                item.get("who") or "", item.get("label") or "", claim_now)
                            if crec:
                                key = crec["id"]
                                need_log = not d["children"][key].get("started_logged")
                                d["children"][key]["started_logged"] = True
                                return True, (crec, prom, need_log)
                            return False, (None, [], False)
                        claimed, prom, need_log = _update_subagents(project, _claim)
                        if claimed is not None:
                            rec = claimed
                            if need_log or prom:
                                call._ag_claimed = (claimed, prom, need_log)
            if rec:
                who = str(rec.get("who") or "").strip()
                call.who = who
                if _is_installed_role(project, who):
                    call.role = who.lower()
                call.actor_label = str(rec.get("label") or "").strip()
                call.actor_ephemeral = bool(rec.get("ephemeral"))
                call.subagent_readonly = bool(rec.get("readonly"))
                call.parent_id = str(rec.get("parent") or call.root_conversation_id or "")
                now_ts = time.time()
                if call.event in ("pre-tool", "post-tool") and (
                        not rec.get("active") or now_ts - float(rec.get("ts") or 0) > 60.0):
                    aid = call.actor_id
                    def _touch_ag(d):
                        ch = d["children"].get(aid)
                        if isinstance(ch, dict):
                            ch["active"] = True
                            ch["ts"] = round(now_ts, 2)
                            return True, None
                        return False, None
                    _update_subagents(project, _touch_ag)
            else:
                call.who = ""
                call.actor_ephemeral = True
                call.parent_id = call.root_conversation_id
            return

        if call.format in ("claude", "codex") and call.agent_id:
            aid = _norm_actor_id(call.agent_id)
            call.actor_id = aid
            raw_type = str(call.payload.get(call.spec.get("role_key") or "agent_type") or "").strip()
            if call.event == "subagent-start":
                fallback_who = str(call.who or "").strip()
                now = round(time.time(), 2)
                def _mut(doc):
                    existing = doc["children"].get(aid) if isinstance(doc["children"].get(aid), dict) else None
                    pend = doc["claude_pending"] if call.format in ("claude", "codex") else []
                    matched_label = ""
                    matched_who = ""
                    matched_any = False
                    # Match an explicit resume pending entry first
                    for idx, item in enumerate(pend):
                        if item.get("format", "claude") == call.format and \
                                item.get("session") == call.session and item.get("resume") == aid:
                            matched_label = str(item.get("label") or "")
                            matched_who = str(item.get("who") or "").strip()
                            matched_any = True
                            pend.pop(idx)
                            break
                    if existing and not raw_type:
                        # Resumed subagent whose SubagentStart omitted agent_type (even with a display agent_name):
                        # keep its recorded role without popping an unrelated new spawn's pending entry.
                        existing["active"] = True
                        existing["started_logged"] = True
                        existing["ts"] = now
                        return True, (dict(existing, id=aid), [])
                    who_match = raw_type or fallback_who
                    if not matched_any and not existing:
                        who_low = who_match.strip().lower()
                        who_norm = "" if who_low in ("", "general-purpose") else who_low
                        for idx, item in enumerate(pend):
                            item_who_low = str(item.get("who") or "").strip().lower()
                            item_norm = "" if item_who_low in ("", "general-purpose") else item_who_low
                            if item.get("format", "claude") == call.format and \
                                    item.get("session") == call.session and not item.get("resume") and (
                                    (who_norm and item_norm == who_norm) or (not who_norm and not item_norm)):
                                matched_label = str(item.get("label") or "")
                                matched_any = True
                                pend.pop(idx)
                                break
                        if not matched_any and not who_norm:
                            cands = [idx for idx, item in enumerate(pend)
                                     if item.get("format", "claude") == call.format and
                                     item.get("session") == call.session and not item.get("resume")]
                            if len(cands) == 1:
                                item = pend.pop(cands[0])
                                matched_label = str(item.get("label") or "")
                                matched_who = str(item.get("who") or "").strip()
                                matched_any = True
                    who_use = raw_type or matched_who or fallback_who
                    if not who_use and not matched_any:
                        return False, (None, [])
                    who_use = who_use or "subagent"
                    prev_lbl = existing.get("label", "") if (existing and str(existing.get("who") or "").lower() == who_use.lower()) else ""
                    rec, prom = _register_child_in_doc(project, doc, aid, call.session, call.session,
                                                       who_use, matched_label or prev_lbl, now)
                    if rec:
                        doc["children"][rec["id"]]["started_logged"] = True
                    return bool(rec or prom), (rec, prom)
                rec, prom = _update_subagents(project, _mut)
                if rec:
                    call.who = rec["who"]
                    who_low = call.who.strip().lower()
                    call.role = who_low if re.match(r"^uak-[a-z0-9][a-z0-9-]*$", who_low) else ""
                    call.actor_label = rec["label"]
                    call.actor_ephemeral = bool(rec["ephemeral"])
                    call.subagent_readonly = bool(rec.get("readonly"))
                call._promoted = prom
                return
            doc = _read_subagents(project)
            rec = _find_child(doc, aid)
            if not raw_type and not rec:
                # 10.55 (M31): a resumed specialist whose record was pruned from subagents.json (or raced ahead of
                # SubagentStart): recover its uak-* role from pending resume entries or recent activity.jsonl tail.
                rec_who_fb = ""
                rec_lbl_fb = ""
                for item in reversed(doc.get("claude_pending") or []):
                    if isinstance(item, dict) and item.get("format", "claude") == call.format and \
                            item.get("resume") == aid and item.get("who"):
                        rec_who_fb = str(item.get("who") or "").strip()
                        rec_lbl_fb = str(item.get("label") or "").strip()
                        break
                if not rec_who_fb:
                    apath = activity_path(project)
                    try:
                        if os.path.isfile(apath):
                            with open(apath, "rb") as af:
                                af.seek(0, os.SEEK_END)
                                af.seek(max(0, af.tell() - 65536))
                                tail_lines = af.read().decode("utf-8", "replace").splitlines()
                            for ln in reversed(tail_lines):
                                if aid not in ln:
                                    continue
                                try:
                                    ev = json.loads(ln)
                                except (ValueError, TypeError):
                                    continue
                                if isinstance(ev, dict) and _norm_actor_id(ev.get("id") or "") == aid:
                                    w = str(ev.get("who") or "").strip()
                                    if re.match(r"^uak-[a-z0-9][a-z0-9-]*$", w.lower()):
                                        rec_who_fb = w.lower()
                                        rec_lbl_fb = str(ev.get("label") or "").strip()
                                        break
                    except (OSError, IOError):
                        pass
                if rec_who_fb:
                    now = round(time.time(), 2)
                    def _restore_pruned(d):
                        crec, _p = _register_child_in_doc(project, d, aid, call.session, call.session,
                                                          rec_who_fb, rec_lbl_fb, now)
                        return bool(crec), crec
                    rec = _update_subagents(project, _restore_pruned) or {"who": rec_who_fb, "label": rec_lbl_fb}
            if raw_type:
                # Host explicitly supplied agent_type: trust it and keep subagents.json in sync for future resumed turns
                raw_low = raw_type.lower()
                is_uak_name = bool(re.match(r"^uak-[a-z0-9][a-z0-9-]*$", raw_low))
                call.who = raw_low if is_uak_name else raw_type
                call.role = raw_low if is_uak_name else ""
                same_rec = isinstance(rec, dict) and str(rec.get("who") or "").strip().lower() == raw_low
                if same_rec:
                    call.actor_label = str(rec.get("label") or "")
                    call.actor_ephemeral = bool(rec.get("ephemeral"))
                    call.parent_id = str(rec.get("parent") or call.session or "")
                    if rec.get("readonly"):
                        call.subagent_readonly = True
                if call.event in ("pre-tool", "post-tool") and (
                        not same_rec or not rec.get("active") or time.time() - float(rec.get("ts") or 0) > 60.0):
                    now = round(time.time(), 2)
                    def _sync(d):
                        prev_ch = d["children"].get(aid) if isinstance(d["children"].get(aid), dict) else None
                        if prev_ch and str(prev_ch.get("who") or "").strip().lower() == raw_low:
                            prev_ch["active"] = True
                            prev_ch["ts"] = now
                            return True, dict(prev_ch, id=aid)
                        crec, _prom = _register_child_in_doc(project, d, aid, call.session, call.session,
                                                             raw_type, "", now)
                        return bool(crec), crec
                    synced = _update_subagents(project, _sync)
                    if synced and not same_rec:
                        call.actor_label = str(synced.get("label") or "")
                        call.actor_ephemeral = bool(synced.get("ephemeral"))
                        call.parent_id = str(synced.get("parent") or call.session or "")
                        if synced.get("readonly"):
                            call.subagent_readonly = True
            elif rec:
                # Host omitted agent_type (resumed turn or SubagentStop): restore the recorded role from subagents.json
                rec_who = str(rec.get("who") or "").strip()
                rec_low = rec_who.lower()
                if rec_who:
                    call.who = rec_who
                if rec_who and not call.role and re.match(r"^uak-[a-z0-9][a-z0-9-]*$", rec_low):
                    call.role = rec_low
                if rec.get("readonly"):
                    call.subagent_readonly = True
                call.actor_label = str(rec.get("label") or "")
                call.actor_ephemeral = bool(rec.get("ephemeral"))
                call.parent_id = str(rec.get("parent") or call.session or "")
                now_ts = time.time()
                if call.event in ("pre-tool", "post-tool") and (
                        not rec.get("active") or now_ts - float(rec.get("ts") or 0) > 60.0):
                    def _touch_cl(d):
                        ch = d["children"].get(aid)
                        if isinstance(ch, dict):
                            ch["active"] = True
                            ch["ts"] = round(now_ts, 2)
                            return True, None
                        return False, None
                    _update_subagents(project, _touch_cl)
            if call.event == "subagent-stop" and rec:
                def _stop(d):
                    ch = d["children"].get(aid)
                    if isinstance(ch, dict) and ch.get("active"):
                        ch["active"] = False
                        return True, None
                    return False, None
                _update_subagents(project, _stop)
            return

        if call.spec.get("subagent_names") != "start-event":
            return
        run = call.payload.get("agent_id")
        if not isinstance(run, str) or not run.strip():
            return
        run = run.strip()[:100]
        if call.event == "subagent-start":
            name = call.payload.get(call.spec.get("role_key") or "agent_type")
            if isinstance(name, str) and name.strip():
                path = os.path.join(project.local_dir, SUBAGENT_NAMES_FILE)
                ensure_dir(project.local_dir)
                with _SubagentsLock(project):
                    try:
                        if os.path.getsize(path) > 2 * SUBAGENT_NAMES_MAX:
                            with open(path, "rb") as f:
                                f.seek(-SUBAGENT_NAMES_MAX, os.SEEK_END)
                                keep = f.read().split(b"\n", 1)[-1]
                            tmp = "%s.tmp.%d.%d" % (path, os.getpid(), threading.get_ident())
                            with open(tmp, "wb") as f:
                                f.write(keep)
                            os.replace(tmp, path)
                    except (OSError, IOError):
                        pass
                    with open(path, "a", encoding="utf-8") as f:
                        f.write(json.dumps({"t": iso_now(), "session": call.session, "id": run,
                                            "name": name.strip()[:100]}) + "\n")
            return
        if call.event == "subagent-stop":
            if not call.who:
                name = _subagent_name(project, run, call.session)
                if name:
                    call.who = name.strip()
            return
        if call.event not in ("pre-tool", "post-tool") or call.role:
            return
        name = _subagent_name(project, run, call.session)
        if name is None:
            call.who, call.subagent_unknown = "", True
        elif re.match(r"^uak-[a-z0-9][a-z0-9-]*$", name.strip().lower()):
            call.who = call.role = name.strip().lower()
        else:
            call.who = name.strip()
    except Exception as exc:  # noqa: BLE001 - a name is never worth a failed hook
        hooks_log(project, "subagent name not kept: %s: %s" % (type(exc).__name__, exc))


def _plain_answer(call):
    """7.7: the answer of a hook that decides nothing: Cursor's beforeSubmitPrompt goes on only with continue: true;
    Gemini CLI and Antigravity read stdout as JSON; the others want nothing."""
    if call.agent == "cursor" and call.event == "prompt":
        print('{"continue": true}')
    elif call.format in EMPTY_JSON_FORMATS:
        print("{}")


def _tool_call_failed(call):
    """True when a PostToolUse payload reports that the tool call failed or was interrupted."""
    if call.format == "antigravity" and isinstance(call.payload.get("error"), str) and call.payload["error"].strip():
        return True
    for k in ("exit_code", "exitCode", "returnCode", "returncode"):
        rc = call.payload.get(k)
        if isinstance(rc, int) and not isinstance(rc, bool) and rc != 0:
            return True
        if isinstance(rc, str) and rc.strip().lstrip("-").isdigit() and int(rc.strip()) != 0:
            return True
    for k in ("tool_response", "tool_result", "toolResult"):
        resp = call.payload.get(k)
        if not isinstance(resp, dict):
            continue
        if resp.get("is_error") is True or resp.get("isError") is True or resp.get("interrupted") is True or \
                resp.get("success") is False:
            return True
        if isinstance(resp.get("error"), str) and resp["error"].strip():
            return True
        for ek in ("exit_code", "exitCode", "returnCode", "returncode"):
            rc = resp.get(ek)
            if isinstance(rc, int) and not isinstance(rc, bool) and rc != 0:
                return True
            if isinstance(rc, str) and rc.strip().lstrip("-").isdigit() and int(rc.strip()) != 0:
                return True
    return False


def _shell_touched_paths(policy, call):
    """Project/workspace file paths created, modified, moved, or deleted by a shell command (`M24`).
    Filters out null devices, wildcards/unexpanded variables, out-of-workspace files, and AgentKit/.local/."""
    if not call.command:
        return []
    ps = _is_powershell_call(call)
    raw = []
    for _verb, target in shell_write_targets(call.command, cwd=call.cwd, powershell=ps, include_also=False):
        if target:
            raw.append(target)
    prefix = ""
    for _sep, seg in shell_segments(call.command, ps):
        words, _redirs, _quoted = _shell_words(seg, ps)
        rest = _command_words(words)
        if not rest:
            continue
        v = os.path.basename(rest[0].replace("\\", "/")).lower()
        v = v[:-4] if v.endswith(".exe") else v
        if v in ("cd", "chdir", "set-location", "sl", "pushd", "push-location"):
            ops = [t for t in rest[1:] if not t.startswith("-")]
            if ops and not ops[0].startswith(("$", "%", "~")) and ops[0] != "-":
                prefix = ops[0] if os.path.isabs(ops[0]) else (os.path.join(prefix, ops[0]) if prefix else ops[0])
            continue
        if v == "git":
            i = 1
            git_dir = prefix
            while i < len(rest) and rest[i].startswith("-"):
                if rest[i] in ("-C", "-c", "--git-dir", "--work-tree") and i + 1 < len(rest):
                    if rest[i] == "-C":
                        cdir = rest[i + 1]
                        git_dir = cdir if os.path.isabs(cdir) else (os.path.join(git_dir, cdir) if git_dir else cdir)
                    i += 2
                else:
                    i += 1
            if i < len(rest) and rest[i] in ("rm", "mv"):
                sub = rest[i]
                ops = [t for t in rest[i + 1:] if t and not t.startswith("-") and t != "--"]
                if sub == "mv" and len(ops) >= 2:
                    dest = ops[-1]
                    dest_joined = os.path.join(git_dir, dest) if (
                        git_dir and not os.path.isabs(dest) and not re.match(r"^[A-Za-z]:", dest)) else dest
                    dest_full = policy._abs(_expand_home(dest_joined), call.cwd)
                    if os.path.isdir(dest_full) or dest.endswith(("/", "\\")):
                        for src in ops[:-1]:
                            s_j = os.path.join(git_dir, src) if (
                                git_dir and not os.path.isabs(src) and not re.match(r"^[A-Za-z]:", src)) else src
                            raw.append(s_j)
                            raw.append(dest_joined.rstrip("/\\") + "/" + os.path.basename(src.rstrip("/\\")))
                        ops = []
                for o in ops:
                    if git_dir and not os.path.isabs(o) and not re.match(r"^[A-Za-z]:", o):
                        o = os.path.join(git_dir, o)
                    raw.append(o)
    for pp in (getattr(call, "shell_patch_paths", None) or ()):
        if pp:
            raw.append(pp)
    out = []
    seen = set()
    null_low = {n.lower() for n in _NULL_TARGETS}
    for target in raw:
        t = str(target).strip()
        if not t or t.lower() in null_low or t == "$_":
            continue
        if any(ch in t for ch in ("$", "`", "*", "?", "[")) or (t.startswith("%") and "%" in t[1:]):
            continue
        full = policy._abs(_expand_home(t), call.cwd)
        if not (policy._under(full, policy.project_dir) or policy._under(full, policy.workspace)):
            continue
        rel = policy.rel(full)
        if not rel or rel == ".":
            continue
        low = rel.lower()
        if low == "agentkit/.local" or low.startswith("agentkit/.local/"):
            continue
        key = os.path.normcase(rel)
        if key not in seen:
            seen.add(key)
            out.append(rel)
    return out


def cmd_hook(ctx, a):
    event = a.event
    if event not in HOOK_EVENTS:
        # fail open: a non-zero exit would block (Claude's SubagentStop treats exit 2 as "do not stop") when a
        # newer settings file meets an older uak
        sys.stderr.write("uak hook: unknown event %r ignored (known: %s)\n" % (event, ", ".join(HOOK_EVENTS)))
        if a.agent == "cursor" and event == "prompt":
            print('{"continue": true}')
        elif (HOOK_AGENTS.get(a.agent) or {}).get("format") in EMPTY_JSON_FORMATS:
            print("{}")
        return EXIT_OK
    try:
        p = ctx.project()
    except UakError as err:
        sys.stderr.write("uak hook: %s\n" % err.message)
        if a.agent == "antigravity":
            _hook_failed_answer(a.agent, event, err.message)
        elif a.agent == "cursor" and event == "prompt":
            print('{"continue": true}')
        elif (HOOK_AGENTS.get(a.agent) or {}).get("format") in EMPTY_JSON_FORMATS:
            print("{}")
        return EXIT_OK          # fail open for other hosts when misplaced; Antigravity/Cursor still receive valid JSON
    answered = False
    try:
        payload = _hook_payload(a)
        if payload.get("_unreadable") and event == "pre-tool":
            hooks_log(p, "%s %s: unreadable input: %s" % (event, a.agent, payload["_unreadable"]))
            _hook_failed_answer(a.agent, event, payload["_unreadable"], unreadable=True)
            return EXIT_OK
        if event == "prompt" and a.agent == "antigravity" and payload.get("invocationNum") not in (None, 0, "0"):
            print("{}")
            return EXIT_OK
        call = HookCall(a.agent, event, payload, cursor_event=a.cursor_event)
        name_subagent(p, call)
        if event == "activity":         # 6.3, the overlay: a background hook, never an answer
            if overlay_on(p):
                activity_event(p, call)
            return EXIT_OK
        if event in ("prompt", "reply"):    # 7.7, the overlay: never a decision
            should_open = False
            try:
                if overlay_on(p) and not call.subagent and not _activity_who(call) and event == "prompt":
                    if call.format == "antigravity":
                        inv = call.payload.get("invocationNum")
                        should_open = _maybe_antigravity_prompt(p, call, open_overlay=False,
                                                                force_turn=(inv in (0, "0")))
                    else:
                        should_open = prompt_line(p, call, open_overlay=False)
            except Exception as exc:  # noqa: BLE001 - the overlay is never worth a held-up request
                hooks_log(p, "%s not written: %s: %s" % (event, type(exc).__name__, exc))
            _plain_answer(call)
            answered = True
            sys.stdout.flush()
            if should_open:
                _auto_open_overlay_if_closed(p, call)
            return EXIT_OK
        if event == "session-start":
            if call.subagent:
                # 10.46: child SessionStart (e.g. Antigravity subagent) must never inject Director instructions,
                # open/focus the overlay, clobber session.json, or emit a main "session" restart line.
                if call.format == "antigravity" and call.actor_id:
                    claimed = getattr(call, "_ag_claimed", None)
                    if claimed:
                        crec, cprom, cneed = claimed
                        for prom in cprom:
                            _emit_sub_event(p, "sub-start", prom, call.agent, call.session)
                        if cneed:
                            if crec.get("who"):
                                append_touched(p, {"t": iso_now(), "event": "subagent-start", "agent": call.agent,
                                                   "who": crec["who"], "session": call.session})
                            _emit_sub_event(p, "sub-start", crec, call.agent, call.session)
                    else:
                        def _mark_started(doc):
                            ch = doc["children"].get(call.actor_id)
                            if isinstance(ch, dict) and not ch.get("started_logged"):
                                ch["started_logged"] = True
                                ch["active"] = True
                                return True, dict(ch, id=call.actor_id)
                            return False, None
                        started_rec = _update_subagents(p, _mark_started)
                        if started_rec:
                            if started_rec.get("who"):
                                append_touched(p, {"t": iso_now(), "event": "subagent-start", "agent": call.agent,
                                                   "who": started_rec["who"], "session": call.session})
                            _emit_sub_event(p, "sub-start", started_rec, call.agent, call.session)
                if call.format in EMPTY_JSON_FORMATS:
                    print("{}")
                return EXIT_OK
            session = load_session(p)
            try:
                found = new_crashes(p, session) if p.uproject else []
            except Exception as exc:  # noqa: BLE001 - the base context must always reach the agent
                hooks_log(p, "crash scan failed: %s: %s" % (type(exc).__name__, exc))
                found = []
            if str(call.payload.get("source") or "").lower() == "compact":
                # the conversation was just summarized: the must-follow rules and the task state again, not news
                _session_answer(call, compaction_context(p, session, found))
                answered = True
                sys.stdout.flush()
                if overlay_on(p):
                    session_env(call)
                now = iso_now()

                def _compact_seen(s):
                    seen = s.get("hooks_seen") if isinstance(s.get("hooks_seen"), dict) else {}
                    seen[str(call.agent)] = {"t": now, "cwd": call.cwd or ""}
                    s["hooks_seen"] = seen
                    s["host"] = call.agent
                    return True

                _update_session(p, _compact_seen, timeout=1.5, best_effort=True)
                return EXIT_OK
            _session_answer(call, _session_context(p, session, found, cwd=call.cwd))
            answered = True
            sys.stdout.flush()
            if overlay_on(p):
                session_env(call)
                # 7.99: the window learns of a new session at once, and of one that "clear" began (a /clear, or the
                # plan's approval that clears the context): that one takes over the plan of the session before it
                if call.session and not call.subagent and not _activity_who(call):
                    append_activity(p, {"kind": "session", "source": str(call.payload.get("source") or ""),
                                        "agent": call.agent, "session": call.session})
            # crashes stay new (here, in `uak info` and in `uak doctor`) until `uak logs --crash` shows them
            now = iso_now()

            def _session_start_mut(s):
                s["started"] = now
                s["start_cwd"] = call.cwd or ""       # `uak doctor` shows where the hooks last saw a session start
                seen = s.get("hooks_seen") if isinstance(s.get("hooks_seen"), dict) else {}
                seen[str(call.agent)] = {"t": now, "cwd": call.cwd or ""}     # per agent: the proof its hooks run here
                s["hooks_seen"] = seen
                if not s.get("task_started"):
                    _start_task_clock(s)
                s.setdefault("crash_baseline", time.time() - _CRASH_FRESH_SECONDS)
                s["host"] = call.agent
                return True

            _update_session(p, _session_start_mut, timeout=1.5, best_effort=True)
            if overlay_on(p):           # 6.3: the overlay window comes with every session
                try:
                    m = app_auto_open_mode()
                    if not app_auto_open():
                        pass            # 10.2: manual only
                    elif app_command():
                        if m == "minimized":
                            app_open(p, focus=False, auto=True, session=call.session or None, minimized=True)
                        else:
                            app_open(p, focus=True, auto=True, session=call.session or None)
                    elif not overlay_running(p):
                        overlay_launch(p, auto=True, minimized=True) if m == "minimized" else overlay_launch(p)
                except Exception as exc:  # noqa: BLE001 - never worth a failed session start
                    hooks_log(p, "overlay not started: %s: %s" % (type(exc).__name__, exc))
            return EXIT_OK
        if event in HANDOFF_EVENTS:
            if call.subagent:
                # 10.46: child Stop/SessionEnd marks ONLY this child stopped on Antigravity (which has no SubagentStop
                # event); hosts with SubagentStop handle sub-stop there. Never overwrites handoff.md or emits main stop.
                if event in ("stop", "session-end") and call.format == "antigravity":
                    aid = _norm_actor_id(call.actor_id)
                    stopped_rec = None
                    if aid:
                        def _mark_stopped(doc):
                            ch = doc["children"].get(aid)
                            if isinstance(ch, dict):
                                ch["active"] = False
                                return True, dict(ch, id=aid)
                            return False, None
                        stopped_rec = _update_subagents(p, _mark_stopped)
                    if not stopped_rec:
                        stopped_rec = {"id": aid, "who": _activity_who(call) or "subagent",
                                       "label": call.actor_label, "ephemeral": call.actor_ephemeral}
                    if call.who:
                        append_touched(p, {"t": iso_now(), "event": "subagent-stop", "agent": call.agent,
                                           "who": call.who, "session": call.session})
                    _emit_sub_event(p, "sub-stop", stopped_rec, call.agent, call.session)
                if call.format in EMPTY_JSON_FORMATS:
                    print("{}")
                return EXIT_OK
            if event == "stop" and call.format == "antigravity":
                _maybe_antigravity_prompt(p, call)
                if call.payload.get("fullyIdle") is False:
                    # Background subagents are still running: keep the task active in the overlay
                    print("{}")
                    return EXIT_OK
                if call.session:
                    def _mark_turn_idle(doc):
                        turn = doc["turns"].get(call.session) if isinstance(doc["turns"].get(call.session), dict) else {}
                        turn["idle"] = True
                        turn["ts"] = round(time.time(), 2)
                        doc["turns"][call.session] = turn
                        for v in doc["children"].values():
                            if isinstance(v, dict) and v.get("session") == call.session and v.get("active"):
                                v["active"] = False
                        return True, None
                    _update_subagents(p, _mark_turn_idle)
            if overlay_on(p) and event in ("stop", "interrupt", "stop-failure", "session-end") and not call.subagent and \
                    not _activity_who(call):
                try:
                    append_activity(p, {"kind": "stop" if event in ("stop", "interrupt", "stop-failure") else "idle",
                                        "agent": call.agent, "session": call.session})
                except Exception as exc:  # noqa: BLE001 - never worth a failed hook
                    hooks_log(p, "activity not written: %s: %s" % (type(exc).__name__, exc))
            try:
                write_handoff(p, "%s hook (%s)" % (event, call.agent),
                              fast=(event in ("interrupt", "stop-failure", "session-end")))
            except (OSError, IOError, ValueError) as exc:
                hooks_log(p, "handoff not written: %s" % exc)
            if call.format in EMPTY_JSON_FORMATS:
                print("{}")
            return EXIT_OK      # never a decision: a Stop or SessionEnd answer could keep the agent running
        if event in ("subagent-start", "subagent-stop"):
            if not call.who:            # the host's own helpers (Claude's prompt suggestions, /btw) have no name
                if call.format in EMPTY_JSON_FORMATS:
                    print("{}")
                return EXIT_OK
            def _sub_clock(s):
                if s.get("task_started"):
                    return False
                _start_task_clock(s)
                return True
            _update_session(p, _sub_clock, timeout=1.5, best_effort=True)
            append_touched(p, {"t": iso_now(), "event": event, "agent": call.agent, "who": call.who,
                               "session": call.session})
            if overlay_on(p):
                for prom in getattr(call, "_promoted", ()):
                    _emit_sub_event(p, "sub-start", prom, call.agent, call.session)
                append_activity(p, dict({"kind": "sub-start" if event == "subagent-start" else "sub-stop",
                                         "who": call.who, "agent": call.agent, "session": call.session},
                                        **_actor_meta(call)))
            if call.format in EMPTY_JSON_FORMATS:
                print("{}")
            return EXIT_OK
        if event == "post-tool-failure":
            if overlay_on(p):
                my_actor = _norm_actor_id(call.actor_id) or _activity_who(call)
                last = _last_log_line(activity_path(p), session=call.session or None, actor=my_actor)
                if isinstance(last, dict) and last.get("kind") == "wait":
                    append_activity(p, dict({"kind": "after", "agent": call.agent, "session": call.session},
                                            **({"who": _activity_who(call)} if _activity_who(call) else {}),
                                            **({"id": _norm_actor_id(call.actor_id)} if _norm_actor_id(call.actor_id)
                                               else {})))
            if call.format in EMPTY_JSON_FORMATS:
                print("{}")
            return EXIT_OK
        if event == "pre-tool":
            limit = hook_time_limit()
            clock = {"open": True}

            def late():
                if clock["open"]:
                    clock["open"] = False
                    hooks_log(p, "%s %s: no answer: %s" % (event, a.agent, HOOK_TOO_SLOW % limit))
                    _hook_failed_answer(a.agent, event, HOOK_TOO_SLOW % limit, unreadable=True)
                    os._exit(EXIT_OK)

            stop = hook_deadline(limit, late)
            try:
                policy = HookPolicy(p)
                decision, reason = policy.decide(call)
            finally:
                clock["open"] = False
                stop()
            is_ro = bool(policy.readonly_role(call)) if policy.on("role-limits") else False
            decision, reason, overridden = _resolve_ask(call, decision, reason, readonly=is_ro)
            # the answer goes out before anything that could fail: a logging error must never swallow a decision
            _hook_answer(call, decision, reason, event)
            answered = True
            sys.stdout.flush()
            if decision == "allow":
                _record_defined_subagent(p, call)
                _record_antigravity_pending(p, call)
                _record_claude_pending(p, call)
            claimed = getattr(call, "_ag_claimed", None)
            if claimed:
                crec, cprom, cneed = claimed
                for prom in cprom:
                    _emit_sub_event(p, "sub-start", prom, call.agent, call.session)
                if cneed:
                    if crec.get("who"):
                        append_touched(p, {"t": iso_now(), "event": "subagent-start", "agent": call.agent,
                                           "who": crec["who"], "session": call.session})
                    _emit_sub_event(p, "sub-start", crec, call.agent, call.session)
            if overlay_on(p):
                _maybe_antigravity_prompt(p, call, open_overlay=True)
                if call.kind == "shell" and decision != "deny":
                    _note_shell_session(p, call)
                if call.format == "antigravity" and decision != "deny" and not call.subagent and not _activity_who(call):
                    low_t = str(call.tool or "").lower()
                    if call.kind == "edit" and call.paths and all(is_agent_plan_file(x) for x in call.paths):
                        plan_report(p, call, dedupe=True)
                    elif low_t == "notify_user" and (call.input.get("BlockedOnUser") is True or
                                                     call.input.get("blocked_on_user") is True):
                        review = call.input.get("PathsToReview") if isinstance(call.input.get("PathsToReview"), list) else []
                        plan_p = next((x for x in review if isinstance(x, str) and is_agent_plan_file(x)), "")
                        if plan_p:
                            plan_call = HookCall(call.agent, call.event, call.payload)
                            plan_call.input = {"path": plan_p}
                            plan_call.session = call.session
                            plan_report(p, plan_call, dedupe=True)
                note_activity(p, call, decision, reason)
            if decision != "allow" or overridden:
                try:
                    append_touched(p, {"t": iso_now(), "event": "pre-tool",
                                       "decision": "human-ok override" if overridden else decision,
                                       "agent": call.agent, "who": _who(call), "tool": call.tool, "kind": call.kind,
                                       "paths": [policy.rel(policy._abs(x, call.cwd)) for x in call.paths],
                                       "command": call.command[:300], "reason": reason[:300],
                                       "session": call.session})
                except (OSError, IOError, ValueError) as exc:     # ValueError: a name the log cannot encode
                    hooks_log(p, "touched log not writable: %s" % exc)
            return EXIT_OK
        policy = HookPolicy(p, light=True)
        # 10.3: the rule files changed and the human has not accepted it (a command the hook could not read, a
        # project-wide replace, a branch switch): said once per change, in the log, the touched-files log and the
        # overlay. The change cannot make the rules looser (effective_rules), so this is news, not an alarm
        try:
            note_rules_change(p, call, policy.rules)
        except Exception as exc:  # noqa: BLE001 - never worth a failed hook
            hooks_log(p, "rules change not noted: %s: %s" % (type(exc).__name__, exc))
        # post-tool: the touched-files log. Skip when the tool call failed or was interrupted.
        failed = _tool_call_failed(call)
        if overlay_on(p):
            my_actor = _norm_actor_id(call.actor_id) or _activity_who(call)
            last = _last_log_line(activity_path(p), session=call.session or None, actor=my_actor)
            if isinstance(last, dict) and last.get("kind") == "wait":
                append_activity(p, dict({"kind": "after", "agent": call.agent, "session": call.session},
                                        **({"who": _activity_who(call)} if _activity_who(call) else {}),
                                        **({"id": _norm_actor_id(call.actor_id)} if _norm_actor_id(call.actor_id)
                                           else {})))
        if failed:
            pass
        else:
            if call.format == "antigravity":
                try:
                    _post_tool_subagents(p, call)
                except Exception as exc:  # noqa: BLE001 - never worth a failed hook
                    hooks_log(p, "subagent post-tool not kept: %s: %s" % (type(exc).__name__, exc))
                if overlay_on(p) and not call.subagent and not _activity_who(call) and \
                        call.kind == "edit" and call.paths and all(is_agent_plan_file(x) for x in call.paths):
                    plan_report(p, call, dedupe=True)
            if call.kind == "edit" and call.paths:
                rec_root = os.path.realpath(p.dir)
                rec_wt = os.path.normcase(os.path.realpath(getattr(p, "main_dir", p.dir))) != os.path.normcase(rec_root)
                if not rec_wt and call.paths:
                    raw0 = call.paths[0]
                    if not os.path.isabs(raw0):
                        raw0 = os.path.join(call.cwd if call.cwd and (os.path.isdir(call.cwd) or os.path.isabs(call.cwd)) else p.dir, raw0)
                    wt_r, m_r = _git_worktree_main(raw0)
                    if wt_r and m_r:
                        rec_root = wt_r
                        rec_wt = True
                entry = {"t": iso_now(), "event": "post-tool", "agent": call.agent, "who": _who(call),
                         "tool": call.tool, "kind": "edit",
                         "paths": [policy.rel(policy._abs(x, call.cwd)) for x in call.paths],
                         "session": call.session, "project_root": rec_root}
                if rec_wt:
                    entry["worktree"] = True
                append_touched(p, entry)
            elif call.kind == "shell" and call.command:
                shell_paths = _shell_touched_paths(policy, call)
                if shell_paths:
                    rec_root = os.path.realpath(p.dir)
                    rec_wt = os.path.normcase(os.path.realpath(getattr(p, "main_dir", p.dir))) != os.path.normcase(rec_root)
                    if not rec_wt and call.cwd:
                        wt_r, m_r = _git_worktree_main(call.cwd)
                        if wt_r and m_r:
                            rec_root = wt_r
                            rec_wt = True
                    entry = {"t": iso_now(), "event": "post-tool", "agent": call.agent, "who": _who(call),
                             "tool": call.tool, "kind": "edit", "paths": shell_paths,
                             "command": call.command[:300], "session": call.session, "project_root": rec_root}
                    if rec_wt:
                        entry["worktree"] = True
                    append_touched(p, entry)
                if _VCS_LOG_RX.search(call.command):
                    append_touched(p, {"t": iso_now(), "event": "post-tool", "agent": call.agent, "who": _who(call),
                                       "tool": call.tool, "kind": "vcs", "command": call.command[:300],
                                       "session": call.session})
        if call.format in EMPTY_JSON_FORMATS:
            print("{}")
        return EXIT_OK
    except SystemExit:
        raise
    except HookTimeout as exc:
        # never "nothing checked": a question where the agent can ask, a deny for this one call where it cannot
        hooks_log(p, "%s %s: no answer: %s" % (event, a.agent, exc))
        if not answered:
            _hook_failed_answer(a.agent, event, str(exc), unreadable=True)
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001 - a hook must never take the agent down with it
        frames = _uak_frames(sys.exc_info()[2])
        # the message is cut short so hooks_log's line limit never cuts off the version and frame `uak problems` reads
        hooks_log(p, "%s %s: %s: %s [uak %s at %s]" % (event, a.agent, type(exc).__name__, str(exc)[:400],
                                                     UAK_VERSION, frames[-1] if frames else "?"))
        if answered:
            return EXIT_OK      # the decision is out already: a second answer would make the output unreadable
        try:
            _hook_failed_answer(a.agent, event, "%s: %s" % (type(exc).__name__, str(exc)[:200]))
        except Exception:  # noqa: BLE001 - nothing more to do
            pass
        return EXIT_OK


def cmd_touched(ctx, a):
    p = ctx.project()
    path = touched_log_path(p)
    if a.clear:
        if os.path.isfile(path) and not OUT.dry_run:
            os.remove(path)
        def _reset_task(s):
            _start_task_clock(s)
            s.pop("task_cl", None)
            s.pop("task_name", None)
            return True
        session = _update_session(p, _reset_task)
        OUT.info("touched-files log cleared (%s); task timer restarted at %s" % (path, session["task_started"]))
        if a.json:
            OUT.result({"ok": True, "action": "clear", "log": path, "task_started": session.get("task_started"),
                        "dry_run": OUT.dry_run})
        return EXIT_OK
    if a.new_task:
        def _new_task(s):
            _start_task_clock(s)
            s.pop("task_cl", None)
            s.pop("task_name", None)
            return True
        session = _update_session(p, _new_task)
        OUT.info("new task started at %s (the log is kept; `uak touched` now lists only this task, --all every task)"
                 % session["task_started"])
        if a.json:
            OUT.result({"ok": True, "action": "new_task", "log": path, "task_started": session.get("task_started"),
                        "dry_run": OUT.dry_run})
        return EXIT_OK
    since = a.since
    if not since and not a.all:          # the current task by default (`--new-task` marks where it starts)
        since = load_session(p).get("task_started")
    entries = read_touched(p)
    if since:
        entries = [e for e in entries if str(e.get("t", "")) >= since]
    if a.session:
        entries = [e for e in entries if str(e.get("session", "")).startswith(a.session)]
    lost = touched_dropped(entries)
    entries = [e for e in entries if e.get("event") != "trimmed"]
    summary = touched_summary(p, entries, since=since)
    summary["dropped_lines"] = lost
    lost_note = ("NOT COMPLETE: this task is so long that its %d oldest lines were dropped from the log, so files "
                 "changed early in the task can be missing here. Version control shows every change (`git status`, "
                 "`p4 opened`)." % lost) if lost else ""
    if a.summary:
        if lost_note and not a.json:
            OUT.text(lost_note)
        if a.json:
            OUT.result({"log": path, "entries": len(entries), "summary": summary})
        else:
            OUT.text(summary["line"])
            OUT.text("(task started %s; runs from %s)" % (summary["task_started"] or "unknown", summary["runs_source"]))
        return EXIT_OK
    files = {}
    commands = []
    blocked = []
    for e in entries:
        if e.get("event") == "pre-tool":
            blocked.append(e)
            continue
        if str(e.get("event", "")).startswith("subagent"):
            continue
        if e.get("kind") == "vcs":
            commands.append(e)
            continue
        for rel in e.get("paths") or []:
            info = files.setdefault(rel, {"path": rel, "count": 0, "who": [], "tools": [], "first": e.get("t"),
                                          "last": e.get("t")})
            info["count"] += 1
            info["last"] = e.get("t")
            for key, value in (("who", e.get("who")), ("tools", e.get("tool"))):
                if value and value not in info[key]:
                    info[key].append(value)
    rows = sorted(files.values(), key=lambda x: x["path"])
    if a.json:
        OUT.result({"log": path, "entries": len(entries), "files": rows, "vcs_commands": commands,
                    "blocked": blocked, "summary": summary})
        return EXIT_OK
    gap = no_hooks_note(hook_coverage(p)[1])
    if not entries:
        OUT.text("No touched files recorded%s (log: %s). Hooks write it; `uak doctor` says whether they are installed."
                 % (" since %s" % since if since else "", path))
        if lost_note:
            OUT.text(lost_note)
        if gap:
            OUT.text(gap)
        OUT.text(summary["line"])
        return EXIT_OK
    OUT.text("Touched files (%d entries, log %s)" % (len(entries), path))
    if lost_note:
        OUT.text(lost_note)
    if gap:
        OUT.text(gap)
    for r in rows:
        OUT.text("  %-60s x%-3d %s  by %s  last %s" % (r["path"], r["count"], "/".join(r["tools"]),
                                                      ", ".join(r["who"]) or "?", r["last"]))
    if commands:
        OUT.text("Version-control commands:")
        for c in commands[-40:]:
            OUT.text("  %s  %s  %s" % (c.get("t"), c.get("who") or "?", c.get("command")))
    if blocked:
        OUT.text("Blocked or questioned by hooks:")
        for b in blocked[-20:]:
            OUT.text("  %s  %s  %s %s  %s" % (b.get("t"), b.get("decision"), b.get("tool"),
                                             " ".join(b.get("paths") or []) or b.get("command", "")[:80],
                                             b.get("reason", "")[:100]))
    OUT.text(summary["line"])
    return EXIT_OK


