#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""uak - the UE AgentKit runtime command line.

One shared, dependency-free CLI that every coding agent uses to build, test and run
an Unreal project. Python 3.7+ standard library only. This file is copied verbatim to
<Project>/AgentKit/tools/uak.py and finds the project from its own location (two
levels up). Launchers: AgentKit/tools/uak (POSIX sh / Git Bash) and uak.cmd (Windows).

Commands (see `uak --help`):
  info, build, gen-project-files, clangdb, test, editor, py, console, server, clients,
  package, logs, jobs, doctor, touched, backup, start, cl, handoff, impact, report, hook,
  graph-selftest, mcp-proxy
Global flags: --dry-run (print commands, run nothing), --json (machine-readable output).

Exit codes:
  0    success
  1    the operation ran and failed (compile errors, failing tests, tool error)
  2    usage error, or refused (e.g. a full editor build while the editor runs)
  3    environment problem (project/engine/binary not found, editor MCP unreachable)
  124  timed out
  130  interrupted
  141  whatever read the output stopped reading (`uak touched | head -1`; 1 on Windows)

Environment overrides (CI and tests):
  UAK_PROJECT_DIR    project directory (instead of locating it from this file)
  UAK_ENGINE_ROOT    engine root (instead of machine.json / detection)
  UAK_EDITOR_STATE   running|stopped (skip editor process detection)
  UAK_DRY_RUN=1      same as --dry-run
"""

import argparse
import errno
import fnmatch
import glob
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid



class _Later(object):
    """A module that is loaded when it is first used (6.8). Loading urllib takes about a quarter of a whole `uak`
    start, and only the calls that talk to the editor need it; a hook does not."""

    def __init__(self, name):
        self._name, self._module = name, None

    def __getattr__(self, attr):
        if self._module is None:
            import importlib
            self._module = importlib.import_module(self._name)
        return getattr(self._module, attr)


_urlreq = _Later("urllib.request")
_urlerr = _Later("urllib.error")


class _rx(object):
    """A regular expression that is compiled when it is first used (6.8). The program names more than a hundred;
    compiling them all took a quarter of every start, and one `uak` call (a hook, say) uses a handful. It is used
    like a compiled pattern: NAME.search(text), NAME.sub(...), NAME.pattern. Not handed to re.search(NAME, ...)."""
    __slots__ = ("_args", "_made")

    def __init__(self, pattern, flags=0):
        self._args, self._made = (pattern, flags), None

    def __getattr__(self, name):
        made = self._made
        if made is None:
            made = self._made = re.compile(*self._args)
        return getattr(made, name)

    def __repr__(self):
        return "_rx(%r, %r)" % self._args

try:
    from html import unescape as _html_unescape
except ImportError:  # pragma: no cover
    def _html_unescape(s):
        return s

UAK_VERSION = "10.54"
# The newest Unreal Engine this kit was checked against (the same value as CHECKED_ENGINE in setup's
# agentkit/__init__.py). On a newer engine everything still runs, but what the kit says about the editor link (how its
# MCP server starts, tool names, Python) describes this version: `uak doctor` and setup say so.
CHECKED_ENGINE = (5, 8)
# The newest engine whose editor link the kit's text describes from Epic's documentation alone (UE 5.9: the preview
# pages on Unreal MCP; nothing was tried in a 5.9 editor). The same value as DOCS_ENGINE in setup's agentkit/__init__.py.
DOCS_ENGINE = (5, 9)
MCP_PROTOCOL_VERSION = "2025-06-18"

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_ENV = 3
EXIT_TIMEOUT = 124
EXIT_INTERRUPTED = 130

IS_WINDOWS = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
IS_LINUX = not IS_WINDOWS and not IS_MAC

# Windows process creation flags
CREATE_NEW_PROCESS_GROUP = 0x00000200
DETACHED_PROCESS = 0x00000008
CREATE_NO_WINDOW = 0x08000000

TARGET_TYPES = ("editor", "game", "server", "client")
TARGET_SUFFIX = {"editor": "Editor", "game": "", "server": "Server", "client": "Client"}

# Fallback packet-loss/lag presets (command-line Pkt* settings parsed by UNetDriver::InitBase).
# "average" and "bad" mirror [PacketSimulationProfile.*] in Engine/Config/BaseEngine.ini.
NET_PRESETS = {
    "average": (("PktLagMin", 30), ("PktLagMax", 60), ("PktLoss", 1),
                ("PktIncomingLagMin", 30), ("PktIncomingLagMax", 60), ("PktIncomingLoss", 1)),
    "bad": (("PktLagMin", 100), ("PktLagMax", 200), ("PktLoss", 5),
            ("PktIncomingLagMin", 100), ("PktIncomingLagMax", 200), ("PktIncomingLoss", 5)),
    "terrible": (("PktLagMin", 200), ("PktLagMax", 400), ("PktLoss", 10),
                 ("PktIncomingLagMin", 200), ("PktIncomingLagMax", 400), ("PktIncomingLoss", 10),
                 ("PktDup", 2), ("PktOrder", 1)),
}

ERROR_LINE_RX = _rx(
    r": (Error|Fatal)[: ]|Fatal error|Ensure condition failed|Assertion failed|"
    r"\berror [A-Z]+\d+\s*:|Unhandled Exception|=== Critical error: ===|\): error ")
# Blueprint problems Unreal logs as warnings, which `uak logs --errors` shows too: every LogScript warning (the
# Blueprint VM: "Accessed None trying to read property X", "Script Msg: Divide by zero ...", "Script Msg: Attempted to
# access index ...", "Attempted to access X via property Y, but X is pending kill"), Blueprint compile warnings
# (LogBlueprint), and any "Accessed None" or "Blueprint Runtime Error" line whatever its category (PIE, LogScriptCore).
# Ordinary warnings (LogTemp, LogNet, LogStreaming, ...) and Print String output (LogBlueprintUserMessages) are not.
SCRIPT_PROBLEM_RX = _rx(
    r"\bLog(?:Script|ScriptCore|Blueprint): Warning:|\bAccessed None\b|\bBlueprint Runtime Error\b")
# a line that continues the message above it (a script call stack, the Blueprint object and function under an
# Accessed None warning): it starts with white space, not with a "[date][frame]Category:" prefix
_LOG_CONTINUATION_RX = _rx(r"^[ \t]+\S")
ERROR_CONTINUATION_MAX = 8


# the "[2025.05.05-12.00.02:000][101]" time and frame a log line starts with
_LOG_TIME_RX = _rx(r"^\[([^\]]*)\]\[\s*\d+\]")


def error_log_entries(lines):
    """The messages `uak logs --errors` shows, as [(lines, is an error)]: errors, fatal errors, ensures and assertions
    (ERROR_LINE_RX, is an error), the Blueprint problems logged as warnings (SCRIPT_PROBLEM_RX), each with up to
    ERROR_CONTINUATION_MAX indented lines that continue it (the call stack, the Blueprint and function an Accessed
    None names)."""
    out, more = [], 0
    for line in lines:
        error = ERROR_LINE_RX.search(line) is not None
        if error or SCRIPT_PROBLEM_RX.search(line):
            out.append(([line], error))
            more = ERROR_CONTINUATION_MAX
        elif more and _LOG_CONTINUATION_RX.match(line):
            out[-1][0].append(line)
            more -= 1
        else:
            more = 0
    return out


def fold_log_entries(entries):
    """Repeated messages folded into one: the same text after the time and frame, with the same indented lines (an
    Accessed None in Tick logs one every frame). Each kept message stands where it last appeared, and a repeated one
    ends with how often it came and when last."""
    seen = {}                                       # in insertion order (Python 3.7 and later)
    for index, (lines, error) in enumerate(entries):
        m = _LOG_TIME_RX.match(lines[0])
        key = (lines[0][m.end():] if m else lines[0],) + tuple(lines[1:])
        if key in seen:
            seen[key]["count"] += 1
            seen[key].update(index=index, lines=lines, when=m.group(1) if m else "")
        else:
            seen[key] = {"count": 1, "index": index, "lines": lines, "error": error, "when": m.group(1) if m else ""}
    out = []
    for item in sorted(seen.values(), key=lambda x: x["index"]):
        lines = list(item["lines"])
        if item["count"] > 1:
            lines[0] += "   [repeated %d times%s]" % (item["count"], ", last at " + item["when"] if item["when"] else "")
        out.append((lines, item["error"]))
    return out


def limit_log_entries(entries, count):
    """(lines, lines left out) of at most `count` lines of whole messages: the newest errors, ensures and assertions
    first, then the newest Blueprint warnings in the room left, shown in log order. A message is never cut; one message
    longer than `count` is still shown whole."""
    keep, room = set(), count
    for want in (True, False):
        for index in range(len(entries) - 1, -1, -1):
            lines, error = entries[index]
            if error != want:
                continue
            if len(lines) > room and (keep or room < count):
                break
            keep.add(index)
            room -= len(lines)
    shown = [line for index, (lines, _e) in enumerate(entries) if index in keep for line in lines]
    return shown, sum(len(lines) for lines, _e in entries) - len(shown)


def error_log_lines(lines, count=None):
    """The lines `uak logs --errors` shows (error_log_entries, repeats folded), and how many lines `count` left out."""
    entries = fold_log_entries(error_log_entries(lines))
    if count is None:
        return [line for lines_, _e in entries for line in lines_], 0
    return limit_log_entries(entries, count)


# ---------------------------------------------------------------------------
# errors and output
# ---------------------------------------------------------------------------

class UakError(Exception):
    """A user-facing error with an exit code and an optional hint."""

    def __init__(self, message, code=EXIT_ENV, hint=None):
        Exception.__init__(self, message)
        self.message = message
        self.code = code
        self.hint = hint


class Output(object):
    """Progress lines go to stdout, or to stderr when --json keeps stdout machine-readable."""

    def __init__(self):
        self.json_mode = False
        self.dry_run = False

    def _info_stream(self):
        return sys.stderr if self.json_mode else sys.stdout

    def info(self, msg=""):
        stream = self._info_stream()
        stream.write(msg + "\n")
        stream.flush()

    def warn(self, msg):
        sys.stderr.write("uak: warning: %s\n" % msg)
        sys.stderr.flush()

    def error(self, msg):
        sys.stderr.write("uak: error: %s\n" % msg)
        sys.stderr.flush()

    def result(self, obj):
        sys.stdout.write(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def text(self, msg):
        """Command payload (always stdout)."""
        sys.stdout.write(msg + ("" if msg.endswith("\n") else "\n"))
        sys.stdout.flush()


OUT = Output()


def _setup_streams():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass


def quote_cmd(cmd):
    cmd = [str(c) for c in cmd]
    if IS_WINDOWS:
        return subprocess.list2cmdline(cmd)
    import shlex
    return " ".join(shlex.quote(c) for c in cmd)


def announce(cmd, cwd=None):
    """Print what is about to run (every command does this)."""
    OUT.info(("[dry-run] " if OUT.dry_run else ">> ") + quote_cmd(cmd))


def announce_mcp(url, method, detail=""):
    OUT.info(("[dry-run] " if OUT.dry_run else ">> ") + "MCP %s %s%s" % (url, method, (" " + detail) if detail else ""))


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def host_platform():
    if IS_WINDOWS:
        return "Win64"
    if IS_MAC:
        return "Mac"
    return "Linux"


def ensure_dir(path):
    if path and not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)        # another run may make it at the same moment


def read_text(path):
    with open(path, "rb") as f:
        data = f.read()
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.decode("utf-8", "replace")


def read_json(path):
    return json.loads(read_text(path))


def load_json_or(path, default):
    try:
        return read_json(path)
    except (OSError, IOError, ValueError):
        return default


def write_json_atomic(path, obj):
    ensure_dir(os.path.dirname(path))
    tmp = "%s.tmp%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except OSError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def tail_lines(path, count):
    try:
        lines = read_text(path).splitlines()
    except (OSError, IOError):
        return []
    return lines[-count:] if count > 0 else lines


def glob_in(folder, *pattern):
    """glob.glob of `pattern` (path parts, wildcards allowed) inside `folder`, a literal path: a project or engine
    folder named like 'Game [v2]' must not be read as a character class."""
    return glob.glob(os.path.join(glob.escape(folder), *pattern))


def norm_user_path(path):
    """Absolute path from a user argument; accepts Git Bash paths (/c/..., /tmp/...) on Windows.

    The sh launcher turns off MSYS argument rewriting (it would mangle /Game/... map paths),
    so POSIX-style file arguments are translated here instead.
    """
    if IS_WINDOWS and path and path.startswith("/") and not path.startswith("//"):
        m = re.match(r"^/([a-zA-Z])(/.*)?$", path)
        if m:
            path = m.group(1).upper() + ":" + (m.group(2) or "/")
        elif which("cygpath"):
            rc, out = capture([which("cygpath"), "-w", path], timeout=10)
            if rc == 0 and out.strip():
                path = out.strip().splitlines()[0]
    return os.path.abspath(os.path.expanduser(path))


def norm_for_compare(path):
    p = str(path or "").strip().replace("\\", "/")
    if p.startswith("//?/"):
        p = p[4:]
    p = p.rstrip("/")
    return p.lower() if IS_WINDOWS or IS_MAC else p


def timestamp():
    return time.strftime("%Y%m%d-%H%M%S")


def iso_now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _start_task_clock(session):
    """Start the task timer: `task_started` (to the second, as before) and `task_started_ts` (seconds since 1970 to
    the millisecond). 7.0: the task undo tells a snapshot or a change made in the same second as the task's start,
    before it, from one made after it by the precise time (lines from before 7.0 have none: the second decides)."""
    session["task_started"] = iso_now()
    session["task_started_ts"] = round(time.time(), 3)


def which(name):
    return shutil.which(name)


_CONSOLE_WINDOW = []       # [True/False] once asked: does this process have a console window (Windows)


def _has_console_window():
    """Windows: True when this process owns a console window (it was started in a terminal). False when it was
    started by a program without one (the overlay window, an agent program that hides its helpers)."""
    if not _CONSOLE_WINDOW:
        try:
            import ctypes
            _CONSOLE_WINDOW.append(bool(ctypes.windll.kernel32.GetConsoleWindow()))
        except Exception:
            _CONSOLE_WINDOW.append(True)        # cannot tell: change nothing
    return _CONSOLE_WINDOW[0]


def window_flags(flags=0, windows=None, has_window=None):
    """The Windows creation flags for a helper program (tasklist, powershell, wmic, git, p4, the build tools). 7.1:
    when uak itself has no console window, a console program it starts would open a terminal window of its own for a
    moment (the owner saw them flash all the time while the overlay window asked `uak` for the state every few
    seconds): CREATE_NO_WINDOW gives the helper a console that shows nothing. With a terminal, nothing changes: the
    helper uses that terminal. A program started DETACHED keeps that flag (the two cannot be combined)."""
    windows = IS_WINDOWS if windows is None else windows
    if not windows or flags & DETACHED_PROCESS:
        return flags
    has_window = _has_console_window() if has_window is None else has_window
    return flags if has_window else flags | CREATE_NO_WINDOW


def _quiet(kw):
    """kw for subprocess with window_flags applied (only on Windows; elsewhere kw is returned as it is)."""
    if IS_WINDOWS:
        flags = window_flags(kw.get("creationflags", 0))
        if flags:
            kw["creationflags"] = flags
    return kw


def capture(cmd, timeout=20, cwd=None, env=None):
    """Run quietly; return (exit code, decoded stdout) or (None, '') if it could not start."""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL, timeout=timeout, cwd=cwd, env=env, **_quiet({}))
    except (OSError, subprocess.SubprocessError):
        return None, ""
    return p.returncode, p.stdout.decode("utf-8", "replace")


def cfg_get(cfg, dotted, default=None):
    """Read 'a.b' from project.json: flat dotted keys, nested objects, or the answers block."""
    if not isinstance(cfg, dict):
        return default
    containers = [cfg]
    for extra in ("answers", "facts", "profile"):
        if isinstance(cfg.get(extra), dict):
            containers.append(cfg[extra])
    for container in containers:
        if dotted in container and not isinstance(container[dotted], dict):
            return container[dotted]
        cur = container
        found = True
        for part in dotted.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                found = False
                break
        if found and cur is not None and not isinstance(cur, dict):
            return cur
        flat = dotted.replace(".", "_")
        if container is not cfg and flat in container and not isinstance(container[flat], dict):
            return container[flat]
    return default


def exit_code_of(rc):
    """Map a child exit status to a portable 0..255 code (Windows returns e.g. 4294967295 for -1)."""
    if rc is None:
        return EXIT_FAIL
    if 0 <= rc <= 255:
        return rc
    return EXIT_FAIL


# ---------------------------------------------------------------------------
# process helpers
# ---------------------------------------------------------------------------

_CMD_SPECIAL = _rx(r'[\s&|<>^()"]')


def _cmd_quote(arg):
    if arg == "" or _CMD_SPECIAL.search(arg):
        return '"%s"' % arg.replace('"', '""')
    return arg


def _popen(cmd, **kw):
    """Popen that runs Windows .bat/.cmd files through cmd.exe /s /c with robust quoting."""
    cmd = [str(c) for c in cmd]
    if IS_WINDOWS and cmd and cmd[0].lower().endswith((".bat", ".cmd")):
        comspec = os.environ.get("COMSPEC") or "cmd.exe"
        line = '"%s" /d /s /c "%s"' % (comspec, " ".join(_cmd_quote(c) for c in cmd))
        return subprocess.Popen(line, **_quiet(kw))
    return subprocess.Popen(cmd, **_quiet(kw))


def _posix_descendants(root_pid):
    """Best-effort descendant PIDs of `root_pid` via `ps` (POSIX only; never includes our own PID or parent)."""
    rc, out = capture(["ps", "-ax", "-o", "pid=,ppid="], timeout=5)
    if rc != 0 or not out:
        return []
    children = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            children.setdefault(int(parts[1]), []).append(int(parts[0]))
    seen = set()
    order = []
    stack = list(children.get(int(root_pid), ()))
    protected = {os.getpid(), os.getppid(), int(root_pid)}
    while stack:
        pid = stack.pop()
        if pid in seen or pid in protected:
            continue
        seen.add(pid)
        order.append(pid)
        stack.extend(children.get(pid, ()))
    return order


def kill_tree(proc):
    if proc.poll() is not None:
        return
    if IS_WINDOWS:
        subprocess.call(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_quiet({}))
    else:
        try:
            pgid = os.getpgid(proc.pid)
            my_pgid = os.getpgrp()
            if pgid > 0 and pgid != my_pgid:
                os.killpg(pgid, signal.SIGTERM)
                for _ in range(50):
                    if proc.poll() is not None:
                        return
                    time.sleep(0.1)
                os.killpg(pgid, signal.SIGKILL)
                return
        except (OSError, AttributeError):
            pass
        # Child shares our process group (e.g. run_foreground): NEVER killpg our own group.
        desc = _posix_descendants(proc.pid)
        for pid in desc:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        try:
            proc.terminate()
        except OSError:
            pass
        for _ in range(50):
            if proc.poll() is not None:
                break
            time.sleep(0.1)
        for pid in desc + _posix_descendants(proc.pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass


def run_foreground(cmd, cwd=None, env=None):
    """Run with inherited stdio (or stdout routed to stderr in --json mode); returns the child's exit status (0 in dry-run)."""
    announce(cmd)
    if OUT.dry_run:
        return 0
    if not OUT.json_mode:
        try:
            proc = _popen(cmd, cwd=cwd, env=env)
        except OSError as e:
            raise UakError("could not start %s: %s" % (cmd[0], e), EXIT_ENV)
        try:
            return proc.wait()
        except KeyboardInterrupt:
            try:
                proc.wait(timeout=10)
            except Exception:
                kill_tree(proc)
            raise
    import codecs
    import io
    err = sys.stderr
    use_pipe = False
    stdout_target = subprocess.DEVNULL
    if err is not None:
        try:
            err.fileno()
            stdout_target = err
        except (io.UnsupportedOperation, AttributeError, ValueError, OSError):
            if hasattr(err, "write"):
                stdout_target = subprocess.PIPE
                use_pipe = True
    try:
        proc = _popen(cmd, cwd=cwd, env=env, stdout=stdout_target,
                      stderr=subprocess.STDOUT if use_pipe else stdout_target)
    except OSError as e:
        raise UakError("could not start %s: %s" % (cmd[0], e), EXIT_ENV)
    try:
        if use_pipe:
            dec = codecs.getincrementaldecoder("utf-8")("replace")
            while True:
                chunk = proc.stdout.read(4096)
                if not chunk:
                    break
                text = dec.decode(chunk)
                if text:
                    try:
                        err.write(text)
                    except (OSError, IOError, ValueError):
                        pass
            tail = dec.decode(b"", final=True)
            if tail:
                try:
                    err.write(tail)
                except (OSError, IOError, ValueError):
                    pass
        return proc.wait()
    except KeyboardInterrupt:
        kill_tree(proc)
        raise
    finally:
        if use_pipe and proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass


def run_logged(cmd, log_path, cwd=None, echo=None, timeout=None):
    """Run with output captured to log_path; lines for which echo(line) is true are printed.

    Returns (exit status, timed_out). The process tree is killed on timeout or Ctrl+C.
    """
    announce(cmd)
    OUT.info("   log: %s" % log_path)
    if OUT.dry_run:
        return 0, False
    ensure_dir(os.path.dirname(log_path))
    kw = {}
    if IS_WINDOWS:
        kw["creationflags"] = CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    logf = open(log_path, "wb")
    run_marker = None
    try:
        try:
            proc = _popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          stdin=subprocess.DEVNULL, **kw)
        except OSError as e:
            raise UakError("could not start %s: %s" % (cmd[0], e), EXIT_ENV)

        # Record live foreground child PID under AgentKit/.local/active-runs/ so `uak editor cleanup --include-headless`
        # never kills a running foreground `uak test` / `uak py --headless` / `uak check` process.
        try:
            log_dir = os.path.dirname(os.path.abspath(log_path))
            local_parent = os.path.dirname(log_dir)
            if os.path.basename(log_dir) == "logs" and os.path.basename(local_parent) == ".local":
                runs_dir = os.path.join(local_parent, "active-runs")
                ensure_dir(runs_dir)
                run_marker = os.path.join(runs_dir, "%d.json" % proc.pid)
                write_json_atomic(run_marker, {"pid": proc.pid, "runner_pid": os.getpid(), "started": time.time()})
        except OSError:
            run_marker = None

        def pump():
            for raw in iter(proc.stdout.readline, b""):
                logf.write(raw)
                if echo is not None:
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    try:
                        if echo(line):
                            OUT.info(line)
                    except Exception:
                        pass
            logf.flush()

        reader = threading.Thread(target=pump)
        reader.daemon = True
        reader.start()
        timed_out = False
        deadline = (time.time() + timeout) if timeout else None
        try:
            while proc.poll() is None:
                if deadline is not None and time.time() > deadline:
                    timed_out = True
                    kill_tree(proc)
                    break
                time.sleep(0.2)
        except KeyboardInterrupt:
            kill_tree(proc)
            raise
        proc.wait()
        reader.join(10)
        return proc.returncode, timed_out
    finally:
        if run_marker:
            try:
                os.remove(run_marker)
            except OSError:
                pass
        logf.close()


def entry_script():
    """The file to start for another `uak` of this project: AgentKit/tools/uak.py, which starts this program fast
    (6.8, uak_start.py); this file itself where there is none (the kit's source tree, a project of 6.7 or older)."""
    return globals().get("__uak_entry__") or os.path.abspath(__file__)


def spawn_detached(cmd, cwd=None, log_path=None, hidden_console=False, quiet=False):
    """Start a process that outlives uak. Returns its pid (None in dry-run)."""
    if not quiet:
        announce(cmd)
    if OUT.dry_run:
        return None
    kw = {"cwd": cwd, "stdin": subprocess.DEVNULL, "close_fds": True}
    out = None
    if log_path:
        ensure_dir(os.path.dirname(log_path))
        out = open(log_path, "ab")
        kw["stdout"] = out
        kw["stderr"] = subprocess.STDOUT
    else:
        kw["stdout"] = subprocess.DEVNULL
        kw["stderr"] = subprocess.DEVNULL
    if IS_WINDOWS:
        kw["creationflags"] = CREATE_NEW_PROCESS_GROUP | (CREATE_NO_WINDOW if hidden_console else DETACHED_PROCESS)
    else:
        kw["start_new_session"] = True
    try:
        proc = _popen(cmd, **kw)
    except OSError as e:
        raise UakError("could not start %s: %s" % (cmd[0], e), EXIT_ENV)
    finally:
        if out is not None:
            out.close()
    return proc.pid


def pid_alive(pid):
    if isinstance(pid, bool) or pid is None:
        return False
    try:
        n = int(pid)
    except (TypeError, ValueError):
        return False
    if n <= 0:
        return False
    if IS_WINDOWS:
        try:
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
            k32.OpenProcess.restype = ctypes.c_void_p
            k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
            k32.GetExitCodeProcess.restype = ctypes.c_int
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            k32.CloseHandle.restype = ctypes.c_int
            h = k32.OpenProcess(0x1000, 0, n)       # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED => alive
            try:
                code = ctypes.c_uint32(0)
                if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                    return True
                return code.value == 259            # STILL_ACTIVE
            finally:
                k32.CloseHandle(h)
        except Exception:
            return False
    try:
        os.kill(n, 0)
    except OSError as e:
        return e.errno == errno.EPERM
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/%d/stat" % n, "r", encoding="utf-8", errors="replace") as f:
                stat_txt = f.read()
            rp = stat_txt.rfind(")")
            if rp >= 0:
                rest = stat_txt[rp + 1:].lstrip()
                if rest and rest[0] in ("Z", "X"):
                    return False
        except FileNotFoundError:
            if os.path.exists("/proc/self/stat"):
                return False
        except OSError:
            return True
    elif sys.platform == "darwin":
        try:
            p = subprocess.run(["ps", "-o", "stat=", "-p", str(n)], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, timeout=3)
            st = (p.stdout or b"").decode("utf-8", "replace").strip()
            if st and st[0] == "Z":
                return False
        except (OSError, subprocess.SubprocessError):
            return True
    return True


class _LocalLock(object):
    """Cross-platform binary advisory file lock under AgentKit/.local/ (never unlinks unless cleanup=True)."""

    def __init__(self, path, timeout=10.0, best_effort=False, cleanup=False):
        self.path = path
        self.timeout = float(timeout)
        self.best_effort = bool(best_effort)
        self.cleanup = bool(cleanup)
        self.fp = None
        self.locked = False

    def _open_file(self):
        ensure_dir(os.path.dirname(self.path))
        fp = open(self.path, "a+b")
        fp.seek(0, os.SEEK_END)
        if fp.tell() == 0:
            fp.write(b"\0")
            fp.flush()
        return fp

    def _unlock_close(self, fp, unlock=False):
        if fp is None:
            return
        if unlock:
            try:
                if IS_WINDOWS:
                    import msvcrt
                    fp.seek(0)
                    msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
            except (OSError, IOError):
                pass
        try:
            fp.close()
        except (OSError, IOError):
            pass

    def __enter__(self):
        deadline = time.time() + self.timeout
        step = 0
        while True:
            if self.fp is None:
                try:
                    self.fp = self._open_file()
                except (OSError, IOError):
                    self.fp = None
                    if self.best_effort:
                        return self
                    raise
            try:
                if IS_WINDOWS:
                    import msvcrt
                    self.fp.seek(0)
                    msvcrt.locking(self.fp.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    if self.cleanup:
                        # Verify the locked fd is still the directory entry at self.path (prevents unlink races).
                        try:
                            st_fd = os.fstat(self.fp.fileno())
                            st_p = os.stat(self.path)
                            same = (st_fd.st_ino == st_p.st_ino and st_fd.st_dev == st_p.st_dev)
                        except OSError:
                            same = False
                        if not same:
                            self._unlock_close(self.fp, unlock=True)
                            self.fp = None
                            if time.time() >= deadline:
                                if self.best_effort:
                                    return self
                                raise UakError("timed out waiting for lock %s" % self.path, EXIT_ENV)
                            continue
                self.locked = True
                return self
            except (OSError, IOError):
                if time.time() >= deadline:
                    self._unlock_close(self.fp, unlock=False)
                    self.fp = None
                    if self.best_effort:
                        return self
                    raise UakError("timed out waiting for lock %s" % self.path, EXIT_ENV)
                step += 1
                time.sleep(0.01 + ((os.getpid() + step) % 4) * 0.004)

    def __exit__(self, _et, _ev, _tb):
        if self.fp is not None:
            was_locked = self.locked
            if was_locked and self.cleanup and not IS_WINDOWS:
                try:
                    os.remove(self.path)
                except OSError:
                    pass
            self._unlock_close(self.fp, unlock=was_locked)
            self.locked = False
            self.fp = None
            if was_locked and self.cleanup and IS_WINDOWS:
                try:
                    os.remove(self.path)
                except OSError:
                    pass


LOCAL_TEST_REPORTS_KEEP = 20
LOCAL_LOGS_KEEP = 40
LOCAL_JOBS_KEEP = 40
LOCAL_PRUNE_MIN_AGE = 12 * 3600


def _dir_max_mtime(path):
    try:
        best = os.path.getmtime(path)
    except OSError:
        return 0.0
    try:
        for name in os.listdir(path):
            try:
                mt = os.path.getmtime(os.path.join(path, name))
                if mt > best:
                    best = mt
            except OSError:
                pass
    except OSError:
        pass
    return best


def _prune_test_reports(project, keep=LOCAL_TEST_REPORTS_KEEP, min_age=LOCAL_PRUNE_MIN_AGE):
    if OUT.dry_run:
        return
    try:
        root = os.path.join(project.local_dir, "test-reports")
        if not os.path.isdir(root):
            return
        keep_paths = set()
        last = load_json_or(os.path.join(project.local_dir, "last-test.json"), None)
        if isinstance(last, dict) and last.get("report_dir"):
            keep_paths.add(os.path.normcase(os.path.realpath(str(last["report_dir"]))))
        now = time.time()
        dirs = []
        for name in os.listdir(root):
            full = os.path.join(root, name)
            if os.path.isdir(full):
                dirs.append((_dir_max_mtime(full), full))
        dirs.sort(key=lambda kv: (kv[0], kv[1]))
        if len(dirs) <= keep:
            return
        for mt, full in dirs[:-keep]:
            if os.path.normcase(os.path.realpath(full)) in keep_paths:
                continue
            if now - mt < min_age:
                continue
            shutil.rmtree(full, ignore_errors=True)
    except (OSError, IOError):
        pass


def _prune_local_logs(project, keep=LOCAL_LOGS_KEEP, min_age=LOCAL_PRUNE_MIN_AGE):
    if OUT.dry_run:
        return
    try:
        root = os.path.join(project.local_dir, "logs")
        if not os.path.isdir(root):
            return
        now = time.time()
        files = []
        for name in os.listdir(root):
            full = os.path.join(root, name)
            if os.path.isfile(full):
                try:
                    files.append((os.path.getmtime(full), full))
                except OSError:
                    pass
        files.sort(key=lambda kv: (kv[0], kv[1]))
        if len(files) <= keep:
            return
        for mt, full in files[:-keep]:
            if now - mt < min_age:
                continue
            try:
                os.remove(full)
            except OSError:
                pass
    except (OSError, IOError):
        pass


def _prune_local_tmp(project, min_age=LOCAL_PRUNE_MIN_AGE):
    if OUT.dry_run:
        return
    try:
        root = os.path.join(project.local_dir, "tmp")
        if not os.path.isdir(root):
            return
        now = time.time()
        for name in os.listdir(root):
            if not (name.startswith("uak_") and name.endswith(".py")):
                continue
            full = os.path.join(root, name)
            if os.path.isfile(full):
                try:
                    if now - os.path.getmtime(full) >= min_age:
                        os.remove(full)
                except OSError:
                    pass
    except (OSError, IOError):
        pass


def _prune_local_jobs(project, keep=LOCAL_JOBS_KEEP, min_age=LOCAL_PRUNE_MIN_AGE):
    if OUT.dry_run:
        return
    try:
        root = os.path.join(project.local_dir, "jobs")
        if not os.path.isdir(root):
            return
        now = time.time()
        candidates = []
        for path in glob_in(root, "*.json"):
            info = load_json_or(path, None)
            if not isinstance(info, dict):
                continue
            st = info.get("status")
            if st in ("starting", "running", "orphaned"):
                continue
            if pid_alive(info.get("runner_pid")) or pid_alive(info.get("pid")):
                continue
            log_p = path[:-5] + ".log"
            mt = 0.0
            for fp in (path, log_p):
                try:
                    if os.path.exists(fp):
                        mt = max(mt, os.path.getmtime(fp))
                except OSError:
                    pass
            candidates.append((mt, path, log_p))
        candidates.sort(key=lambda t: (t[0], t[1]))
        if len(candidates) <= keep:
            return
        for mt, jp, lp in candidates[:-keep]:
            if now - mt < min_age:
                continue
            for fp in (jp, lp):
                try:
                    if os.path.exists(fp):
                        os.remove(fp)
                except OSError:
                    pass
    except (OSError, IOError):
        pass


def _prune_local_scratch(project):
    if OUT.dry_run:
        return
    _prune_test_reports(project)
    _prune_local_logs(project)
    _prune_local_tmp(project)
    _prune_local_jobs(project)


