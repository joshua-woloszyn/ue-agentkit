#!/usr/bin/env python3
"""UE AgentKit overlay: a small always-on-top window that shows, in plain words, what the agents are doing right now
and why, with a small moving picture per kind of work, the team (who is working), the files touched, and the last
build and test results.

It is started by `uak overlay` (and by the session-start hook when the overlay is on). It only READS
AgentKit/.local/activity.jsonl, which `uak hook` and `uak now` write; it never changes the project. Its own state
(window place and size, view, opacity) is AgentKit/.local/overlay.json.

Standard library only (tkinter). Run by hand: python overlay.py --project <project folder> [--demo]
Drag it anywhere, resize it at the lower right corner (in the bar view: at its right end; pulled all the way up, the
window becomes the bar), right-click for the menu (its "Fit the text" makes long text smaller instead of cutting it).
In the top bar: the arrows go to the next view (full, small, bar, full again; a double-click on the window does the
same), "–" minimizes the window, "x" closes it.
"""
import argparse
import base64
import copy
import json
import math
import os
import re
import subprocess
import sys
from html.parser import HTMLParser
import threading
import time
import uuid
import zlib

ACTIVITY = "activity.jsonl"
STATE = "overlay.json"
LOCK = "overlay.lock"
STOP = "overlay.stop"
# 7.1: `uak overlay` writes this file when the window is open already: the window comes back from the taskbar or
# dock and to the front
SHOW = "overlay.show"

# 7.2: the colours of the new look (the owner's picture: a graphite design tool with vivid accents). BG is the
# window, PANEL the top bar, CARD the boxes in the body, CARD_HI a row under the pointer, LINE the thin rules.
# 7.3: a slate blue, and each of the window, the top bar and the boxes runs softly from a lighter top to a darker
# bottom (the owner: "make the rest of the color in the ui slightly gradient"); BG, PANEL and CARD are their middles,
# for everything mixed with them and for a window that cannot show pictures.
BG_TOP, BG_BOTTOM = "#1f2431", "#13151c"
PANEL_TOP, PANEL_BOTTOM = "#2c3242", "#222633"
CARD_TOP, CARD_BOTTOM = "#2b3040", "#222633"
BG = "#191c26"
PANEL = "#272c3a"
CARD = "#262b39"
CARD_HI = "#343a4c"
LINE = "#383e4f"
TEXT = "#f2f4f8"
DIM = "#a7adbb"
FAINT = "#6c7385"
ACCENT = "#ff4fd8"          # the one colour that is about the window itself (a picked row, a focus)
KIND_COLORS = {
    "read": "#5b8cff", "search": "#a17dff", "edit": "#ffb547", "build": "#ff8a3d", "test": "#2fd17c",
    "editor": "#23c6bf", "vcs": "#ff5fcf", "shell": "#c6cad3", "web": "#3fb6ff", "plan": "#c6cad3",
    "delegate": "#b57bff", "wait": "#ffc53d", "blocked": "#ff4f64", "idle": "#666b75", "done": "#2fd17c",
    "think": "#c6cad3", "say": "#c6cad3", "quiet": "#666b75",
}
KIND_WORDS = {
    "read": "Reading", "search": "Searching", "edit": "Editing", "build": "Building", "test": "Testing",
    "editor": "In the Unreal editor", "vcs": "Version control", "shell": "Running a command", "web": "Looking it up",
    "plan": "Planning", "delegate": "Handing off", "wait": "Waiting for you", "blocked": "Stopped by a safety rule",
    "idle": "Idle", "done": "Done", "think": "Thinking", "say": "Says", "quiet": "No news",
}
ROLE_COLORS = ("#5b8cff", "#ffb547", "#2fd17c", "#ff5fcf", "#23c6bf", "#b57bff", "#ff8a3d", "#a17dff", "#8ee05f",
               "#3fb6ff", "#f08cff", "#ffc38a")
DIRECTOR = "director"
DIRECTOR_ALIASES = frozenset((DIRECTOR, "uak-director", "main", "unknown", ""))


def is_director(who):
    return str(who or "").strip().lower() in DIRECTOR_ALIASES
DOING = ("read", "search", "edit", "build", "test", "editor", "vcs", "shell", "web", "plan", "delegate", "wait",
         "blocked", "think")
FADE_ALPHA = 0.13           # how much of the body is left under the cursor when "fade" is on
SCALES = (75, 100, 125, 150, 200)       # the sizes the menu offers, in percent
# the parts of the window the menu can switch off (the top bar and the headline always stay)
SECTIONS = (("timers", "Timers"), ("status", "Editor status"), ("plan", "Plan"), ("steps", "Actions"),
            ("team", "Team"), ("files", "Files"), ("results", "Build and tests"))
ONE_TASK = "one task"               # 7.99: Overlay.clearing while one task is being deleted (delete_task)
BORROWED = ("plan", "report")      # 7.99: the PLAN box's steps that are not the agent's own list (Feed._borrowed)
FOLDS = ("plan", "steps", "team", "files")      # 7.5: the boxes a click on their heading folds to the heading
# 10.43: dockable body sections (Actions, Team, Files) in a binary-split tree with moveable borders and saved layouts.
LAYOUT_PANELS = ("steps", "team", "files")
LAYOUT_NAMES = {"steps": "Actions", "team": "Team", "files": "Files"}
DEFAULT_LAYOUT = {"split": "v", "ratio": None, "a": "steps",
                  "b": {"split": "h", "ratio": 0.57, "a": "team", "b": "files"}}


def layout_copy(node):
    if isinstance(node, dict):
        return {"split": node.get("split"), "ratio": node.get("ratio"),
                "a": layout_copy(node.get("a")), "b": layout_copy(node.get("b"))}
    return node


def layout_leaves(node):
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return layout_leaves(node.get("a")) + layout_leaves(node.get("b"))
    return []


def layout_normalize(node):
    """Validate a layout tree so every leaf of LAYOUT_PANELS appears exactly once and ratios stay in [0.15, 0.85]."""
    def clean(n):
        if isinstance(n, str):
            return n if n in LAYOUT_PANELS else None
        if isinstance(n, dict) and n.get("split") in ("h", "v"):
            a, b = clean(n.get("a")), clean(n.get("b"))
            if a is None or b is None:
                return None
            r = n.get("ratio")
            if r is not None:
                try:
                    r = round(max(0.15, min(0.85, float(r))), 4)
                except (TypeError, ValueError):
                    r = 0.5
            return {"split": n["split"], "ratio": r, "a": a, "b": b}
        return None
    got = clean(node)
    if got is None:
        return layout_copy(DEFAULT_LAYOUT)
    leaves = layout_leaves(got)
    if len(leaves) != len(LAYOUT_PANELS) or set(leaves) != set(LAYOUT_PANELS):
        return layout_copy(DEFAULT_LAYOUT)
    return got


def layout_equal(a, b):
    """True when two layout trees have the same structure and ratios (within 0.005)."""
    a, b = layout_normalize(a), layout_normalize(b)

    def eq(x, y):
        if isinstance(x, str) or isinstance(y, str):
            return x == y
        if x.get("split") != y.get("split"):
            return False
        rx, ry = x.get("ratio"), y.get("ratio")
        if (rx is None) != (ry is None):
            return False
        if rx is not None and abs(float(rx) - float(ry)) > 0.005:
            return False
        return eq(x.get("a"), y.get("a")) and eq(x.get("b"), y.get("b"))
    return eq(a, b)


def layout_prune(node, visible):
    """Drop hidden/folded panels from the tree so visible panels automatically expand to fill the freed space."""
    if isinstance(node, str):
        return node if node in visible else None
    if isinstance(node, dict):
        a = layout_prune(node.get("a"), visible)
        b = layout_prune(node.get("b"), visible)
        if a is None:
            return b
        if b is None:
            return a
        return {"split": node["split"], "ratio": node.get("ratio"), "a": a, "b": b}
    return None


def layout_solve(node, x, y, w, h, gap, default_v_ratio=0.65, path=""):
    """Resolve a pruned layout tree inside (x, y, w, h). Returns (boxes, splitters) where boxes maps panel ->
    (x0, y0, x1, y1) and splitters lists live borders between visible subtrees."""
    boxes, splitters = {}, []
    if node is None or w <= 0 or h <= 0:
        return boxes, splitters

    def walk(n, x0, y0, x1, y1, p):
        if isinstance(n, str):
            boxes[n] = (x0, y0, x1, y1)
            return
        orient = n["split"]
        raw_r = n.get("ratio")
        r = default_v_ratio if (raw_r is None and orient == "v") else (0.5 if raw_r is None else float(raw_r))
        r = max(0.15, min(0.85, r))
        if orient == "h":
            span = max(1.0, (x1 - x0) - gap)
            cut = x0 + span * r
            splitters.append({"path": p, "orient": "h", "x0": cut, "y0": y0, "x1": cut + gap, "y1": y1,
                              "origin": x0, "span": span})
            walk(n["a"], x0, y0, cut, y1, p + "a")
            walk(n["b"], cut + gap, y0, x1, y1, p + "b")
        else:
            span = max(1.0, (y1 - y0) - gap)
            cut = y0 + span * r
            splitters.append({"path": p, "orient": "v", "x0": x0, "y0": cut, "x1": x1, "y1": cut + gap,
                              "origin": y0, "span": span})
            walk(n["a"], x0, y0, x1, cut, p + "a")
            walk(n["b"], x0, cut + gap, x1, y1, p + "b")

    walk(node, x, y, x + w, y + h, path)
    return boxes, splitters


def layout_set_ratio(tree, path, ratio):
    """Return a copy of `tree` with the split ratio at `path` updated (clamped to [0.15, 0.85])."""
    out = layout_copy(layout_normalize(tree))
    cur = out
    for ch in str(path or ""):
        if not isinstance(cur, dict) or ch not in ("a", "b"):
            return out
        cur = cur[ch]
    if isinstance(cur, dict) and cur.get("split") in ("h", "v"):
        cur["ratio"] = round(max(0.15, min(0.85, float(ratio))), 4)
    return out


def layout_dock(tree, src, dst, side):
    """Move panel `src` relative to panel `dst`: side in ('left','right','top','bottom','center')."""
    if src == dst or src not in LAYOUT_PANELS or dst not in LAYOUT_PANELS or \
            side not in ("left", "right", "top", "bottom", "center"):
        return layout_normalize(tree)
    base = layout_normalize(tree)
    if side == "center":
        def swap(n):
            if isinstance(n, str):
                return dst if n == src else (src if n == dst else n)
            return {"split": n["split"], "ratio": n["ratio"], "a": swap(n["a"]), "b": swap(n["b"])}
        return layout_normalize(swap(base))

    def remove(n):
        if isinstance(n, str):
            return None if n == src else n
        a, b = remove(n["a"]), remove(n["b"])
        if a is None:
            return b
        if b is None:
            return a
        return {"split": n["split"], "ratio": n["ratio"], "a": a, "b": b}

    pruned = remove(base)

    def insert(n):
        if isinstance(n, str):
            if n != dst:
                return n
            orient = "h" if side in ("left", "right") else "v"
            a, b = (src, dst) if side in ("left", "top") else (dst, src)
            return {"split": orient, "ratio": 0.5, "a": a, "b": b}
        return {"split": n["split"], "ratio": n["ratio"], "a": insert(n["a"]), "b": insert(n["b"])}

    return layout_normalize(insert(pruned))


def layout_drop_target(boxes, src, px, py):
    """Return (dst, side, preview_rect) when dragging `src` over another panel box, or None."""
    for dst, (x0, y0, x1, y1) in (boxes or {}).items():
        if dst == src or not (x0 <= px <= x1 and y0 <= py <= y1):
            continue
        w, h = max(1.0, x1 - x0), max(1.0, y1 - y0)
        rx, ry = (px - x0) / w, (py - y0) / h
        edges = [("left", rx), ("right", 1.0 - rx), ("top", ry), ("bottom", 1.0 - ry)]
        best_side, best_d = min(edges, key=lambda kv: kv[1])
        if best_d <= 0.28:
            side = best_side
        else:
            side = "center"
        if side == "left":
            rect = (x0, y0, x0 + w * 0.5, y1)
        elif side == "right":
            rect = (x0 + w * 0.5, y0, x1, y1)
        elif side == "top":
            rect = (x0, y0, x1, y0 + h * 0.5)
        elif side == "bottom":
            rect = (x0, y0 + h * 0.5, x1, y1)
        else:
            rect = (x0, y0, x1, y1)
        return (dst, side, rect)
    return None


def _shared_settings_path():
    """Path to the shared UE AgentKit app settings.json (respects UAK_APP_HOME for isolated tests)."""
    env = os.environ.get("UAK_APP_HOME", "").strip()
    if env:
        home = os.path.abspath(env)
    elif os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        home = os.path.join(base, "UE AgentKit")
    elif sys.platform == "darwin":
        home = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "UE AgentKit")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
        home = os.path.join(base, "ue-agentkit")
    return os.path.join(home, "settings.json")


def _load_shared_settings():
    try:
        with open(_shared_settings_path(), encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _save_shared_settings(doc):
    try:
        path = _shared_settings_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp.%d" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=1)
        os.replace(tmp, path)
    except (OSError, ValueError, TypeError):
        pass


WAIT_SETTLE_AFTER = 30.0
_LIVE_OVERLAY_IDS = set()


def _safe_ts(raw, fallback=None):
    """Sanitize a timestamp from activity/report JSON against NaN, Inf, negative, or overflow values."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        v = 0.0
    if not math.isfinite(v) or v <= 0.0 or v > 4102444800.0:
        return time.time() if fallback is None else float(fallback)
    return v


def _overlay_pid_alive(pid):
    """Zero-subprocess PID liveness check for pruning stale standalone overlay registry entries."""
    if isinstance(pid, bool):
        return False
    try:
        n = int(pid)
    except (TypeError, ValueError):
        return False
    if n <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
            k32.OpenProcess.restype = ctypes.c_void_p
            k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
            k32.GetExitCodeProcess.restype = ctypes.c_int
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            k32.CloseHandle.restype = ctypes.c_int
            h = k32.OpenProcess(0x1000, 0, n)
            if not h:
                return ctypes.get_last_error() == 5
            try:
                code = ctypes.c_uint32(0)
                if k32.GetExitCodeProcess(h, ctypes.byref(code)):
                    return code.value == 259
                return True
            finally:
                k32.CloseHandle(h)
        except Exception:  # noqa: BLE001
            return False
    try:
        os.kill(n, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    if sys.platform.startswith("linux") and os.path.exists("/proc/self/stat"):
        try:
            with open("/proc/%d/stat" % n, encoding="utf-8", errors="replace") as f:
                stat_txt = f.read()
            rp = stat_txt.rfind(")")
            if rp >= 0:
                fields = stat_txt[rp + 1:].split()
                if fields and fields[0] in ("Z", "X", "x"):
                    return False
        except FileNotFoundError:
            return False
        except OSError:
            pass
    return True


class _OverlayFileLock(object):
    """Self-contained binary file lock for overlay-windows.json (never unlinks lockfile)."""

    def __init__(self, path, timeout=2.0):
        self.path, self.timeout = path, float(timeout)
        self.f = None
        self.locked = False

    def __enter__(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self.f = open(self.path, "a+b")
            self.f.seek(0, os.SEEK_END)
            if self.f.tell() == 0:
                self.f.write(b"0")
                self.f.flush()
        except OSError:
            self.f = None
            return self
        deadline = time.time() + self.timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.f.seek(0)
                    msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.locked = True
                return self
            except OSError:
                if time.time() >= deadline:
                    return self
                time.sleep(0.02)

    def __exit__(self, *_a):
        if self.f is not None:
            if self.locked:
                try:
                    if os.name == "nt":
                        import msvcrt
                        self.f.seek(0)
                        msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(self.f.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
                self.locked = False
            try:
                self.f.close()
            except OSError:
                pass
            self.f = None


def _overlay_windows_path():
    return os.path.join(os.path.dirname(_shared_settings_path()), "overlay-windows.json")


def _overlay_registry_update(fn):
    """Under file lock, load & prune live standalone windows, invoke fn(windows), and atomically replace."""
    path = _overlay_windows_path()
    try:
        with _OverlayFileLock(path + ".lock"):
            doc = {}
            try:
                with open(path, encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict) and isinstance(raw.get("windows"), dict):
                    doc = raw["windows"]
            except (OSError, ValueError, TypeError):
                doc = {}
            me = os.getpid()
            live = {}
            for iid, rec in doc.items():
                if not isinstance(rec, dict):
                    continue
                pid = rec.get("pid")
                if pid == me:
                    if iid not in _LIVE_OVERLAY_IDS:
                        continue
                elif not _overlay_pid_alive(pid):
                    continue
                try:
                    live[str(iid)] = {
                        "pid": int(pid), "local": str(rec.get("local") or ""),
                        "x": int(rec["x"]), "y": int(rec["y"]),
                        "w": int(rec.get("w") or 0), "h": int(rec.get("h") or 0),
                    }
                except (KeyError, TypeError, ValueError):
                    continue
            result = fn(live)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = "%s.tmp.%d.%s" % (path, me, uuid.uuid4().hex[:6])
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"windows": live}, f, indent=1)
            os.replace(tmp, path)
            return result
    except (OSError, ValueError, TypeError):
        return None
SAME_WHY = u"\u25b2"          # 10.46: in place of a why that is the same as the one of the row above it
YOU = "you"                 # 7.6: who the human's own words are by, as a row of a group that goes on
WORK_GAP = 3 * 3600.0       # 7.6: words this long after the last news of unfinished work begin a group of their own
# 7.6: the agents that end their work with a report (the touched-files list). 7.7: every agent with hook lines (the
# report skill tells the window when a report is sent: `uak touched --summary --for report`), not only Claude Code.
# A log without an agent's name (an agent without hook lines) counts once a report was seen in it
REPORTING_AGENTS = ("claude", "cursor", "copilot", "gemini", "antigravity", "codex", "qwen", "factory", "goose")
INDEX_VERSION = 3           # 7.6: 2, 7.7: 3: notes made by an older window grouped the history otherwise
STUCK_AFTER = 300.0         # seconds one step may take before its timer turns amber
# how many earlier tasks the window keeps to look at: a guard only (6.9; it was 200, and the list of tasks showed
# no more than the newest 200 of the log and of each history file, although every task is kept)
HISTORY_MAX = 20000
HIST_COLOR = "#a58cff"      # the colour of everything that is about earlier tasks
STEPS_MAX = 4000            # how many actions of one task it keeps
# 7.8: the report the Director attached to a task (`uak report`; 6.6 to 7.7 `uak hook` copied it from the chat as
# touched-list.json): the last one is kept in this file, for a report too long to ride in its activity line
LIST_FILE = "report.json"
# and the planned report (7.5: the plan's preview of what will change) in this one
PLANNED_FILE = "planned-report.json"
# what happened to a file, as the list's template marks it: its word in the legend and its colour
LIST_STATE = {"c": ("created", "#2fd17c"), "e": ("edited", "#ffb547"), "x": ("deleted", "#ff4f64"),
              "t": ("touched, not changed", "#5b8cff")}
LIST_DOT = "#f5c400"        # the dot of a file that is checked out right now
IDLE_AFTER = 150.0          # seconds without news before the picture goes to "thinking"
# How long an agent may be silent before the window says "no news" and the timers stand still (6.8). No agent
# program tells the kit when its human interrupts it, and not every one says when a turn ends: silence is all there
# is. A build, a test run, a command or an editor call can take long by itself, so those get more time.
QUIET_AFTER = 300.0
QUIET_AFTER_LONG = 1200.0
# Codex / GPT-6.3 Astra Persistent Mode can reason silently for tens of minutes between tool calls, and Codex
# wires Stop, Interrupt, and SessionEnd hooks so silence does not mean the human cancelled the turn.
QUIET_AFTER_PERSISTENT = 2 * 3600.0
INTERRUPT_AGENTS = ("codex",)
LONG_KINDS = ("build", "test", "shell", "editor", "web", "delegate")
# a question to the human may wait as long as the human is away, but not for ever (6.9): after this long it reads as
# no news too, so a session that was closed while it asked does not stay "waiting" in the window
QUIET_AFTER_WAIT = 4 * 3600.0
# 7.91, the owner: "sometimes it doesn't catch a approval needed stop". The question's line and the line of the very
# call it asks about are written by hooks that run in the background, in no set order: a line of that call this soon
# after the question is the same call, not the agent going on
WAIT_GRACE = 3.0
SAY_FRESH = 240.0           # how long an agent's own "what and why" line stays the headline
TIP_DELAY = 0.45            # 7.1: seconds the pointer rests on something before its tooltip shows
NO_WINDOW = 0x08000000      # Windows, CREATE_NO_WINDOW: a console program gets a console that has no window
WAIT_STRIP = "#3a2f14"
SEE_THROUGH = (0, 5, 15, 30, 50)    # 7.91: the menu's choices, how see-through the window is in percent
REPLAY_COLOR = "#a78bfa"     # 7.91: the replay's strip and buttons
# 7.91, the owner: "add a new user mode that's on by default that tells you what anything you're hovering your mouse
# over does/displays and why it's there". What each part of the window shows and why it is there, in the tooltip
# (after the part's own tooltip, when it has one). The menu's "New user help" switches it off.
HELP = {
    "name": "The project's name and how long this task has run. Why: you see at a glance where the agents work, "
            "and for how long.",
    "chip": "What the agents are doing right now, in one word, in the colour of that kind of work. Why: you can "
            "tell from across the room whether they work, wait for you or are done.",
    "list": "Why it is there: the report is the agent's own account of what it changed and why. It is kept here, "
            "with the task, instead of in the chat.",
    "tasks": "Why it is there: every task is kept, so you can look back at what was done, or replay it step by "
             "step.",
    "ue": "Why it is there: opens this project in Unreal Editor (or brings the open editor window to the front), "
          "with the editor link ready for agents.",
    "view": "Why it is there: three sizes for three moments: everything, only the headline, or one line that "
            "stays out of the way. A click goes to the next one.",
    "min": "Why it is there: the window waits in the taskbar or dock and comes back when you click it there.",
    "close": "Why it is there: to put the window away. It opens again with the next session.",
    "picture": "A moving picture for the kind of work: reading, searching, editing, building, testing, working in "
               "the editor, waiting for you. Why: you can see the kind of work without reading.",
    "role": "Who is doing it. The Director plans the task, hands out the work and checks it; a specialist "
            "(Gameplay, Blueprint, QA ...) does one kind of work.",
    "what": "What they are doing, in their own words (the agents say each step and its reason), or their last "
            "action.",
    "sub": "The single action right now: the file, the command, or the editor tool in use.",
    "why": "Why they are doing it: the reason the agent gave. \"for:\" means the reason is your request itself.",
    "since": "How long ago this step began. It turns amber when a step takes much longer than usual.",
    "status": "Whether the Unreal editor is open and whether the agents can reach it (the editor link). Why: some "
              "work, like changing a Blueprint, needs the editor running.",
    "plan": "The agent's step list for this task: a tick is done, a ring is the step at work. Why: you see how far "
            "along the task is. \"Files planned\" opens the planned report: which files the plan will change, "
            "before anything changes.",
    "actions": "Every action of this task, newest at the top: who did it, what, and why (\u25b2: the same why as "
               "the row above; hover to read it). Scroll with the mouse wheel. Why: a full trail of what happened, in plain words.",
    "team": "The Director on top and the specialists below. A lit badge is working now; a moving line shows work "
            "handed over. Why: you see who is busy.",
    "files": "The files of this task, by folder: a filled square is a changed file, an outline a file that was only "
             "read; a glowing one changed a moment ago. Point at a square for its name; click a changed one to see "
             "what changed in it and why. Below: the last build and "
             "test run. Why: you see what the work touches and whether it still builds and passes its tests.",
    "earlier": "You are looking at an earlier task, not at what happens now. Click to go back to now; the replay "
               "icon in the top bar (a play sign in a ring) goes through it step by step.",
    "rptop": "Replay: goes through the task on view one action at a time, as it was then (a second click closes it). "
             "Why it is there: to see afterwards what each agent did, in which order and why.",
    "waits": "Another session of an agent waits for your answer. Click to see that session.",
    "replay": "A replay: the task one action at a time, as it was then. The window below shows that moment; the "
              "strip names the step's files and why. Use the buttons to play, pause, step or jump.",
    "page": "Every earlier task, newest first, with when it ran and what it changed. Click one to look at it; "
            "right-click one to delete it.",
    "bar": "Who is working, what they do and why, in one line. Why: the smallest view that still tells you what "
           "is going on.",
    "dot": "The coloured dot: the kind of work going on (it pulses while the agents work).",
    "fold": "Why it is there: fold the boxes you do not need, and the others get the room.",
    # 9.2: a project's tab in the app (its two views, and its timer: the tabs take the name's place)
    "view_tab": "Why it is there: two sizes for two moments: everything, or only the headline (who is working, what "
                "and why) in a small window that stays out of the way. A click goes to the other one.",
    "timer": "How long this task has run. Why: you see at a glance whether the agents have only just started or have "
             "been at it for a while.",
}      # 7.1: behind the line that says another session waits for the human's yes
FPS_MOVING = 30             # 7.2: how often the moving parts are drawn while something moves (the rest: twice a second)


def role_label(who):
    """A role id as people read it: uak-gameplay-engineer -> Gameplay, uak-code-reviewer -> Reviewer."""
    if is_director(who):
        return "Director"
    w = (who or "").strip().lower()
    if w == "subagent":
        return "Specialist"
    if w.startswith("uak-"):
        w = w[4:]
    for tail in ("-engineer", "-agent"):
        if w.endswith(tail):
            w = w[:-len(tail)]
    special = {"code-reviewer": "Reviewer", "kit-doctor": "Kit Doctor", "ui": "UI", "qa": "QA",
               "build-tools": "Build tools"}
    if w in special:
        return special[w]
    return " ".join(p.capitalize() for p in w.replace("_", "-").split("-") if p) or "Specialist"


def role_short(who):
    """The label under a dot in the team picture: one short word."""
    label = role_label(who)
    return {"Reviewer": "Review", "Build tools": "Build", "Kit Doctor": "Doctor"}.get(label, label.split(" ")[0])


def short(text, limit):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:max(1, limit - 1)].rstrip() + "…"


def clock(seconds):
    """A length of time as a clock: 0:07, 12:05, 1:02:30."""
    if not isinstance(seconds, (int, float)) or not math.isfinite(seconds):
        return "0:00"
    seconds = max(0, int(seconds))
    if seconds < 3600:
        return "%d:%02d" % (seconds // 60, seconds % 60)
    return "%d:%02d:%02d" % (seconds // 3600, (seconds % 3600) // 60, seconds % 60)


def stamp(ts, now=None):
    """A moment as a clock time, with the day when it was not today and the year when it was not this year (7.1: a
    task of last November read like one of this November): 14:02, 18 Nov 14:02, 18 Nov 2025 14:02."""
    try:
        when = time.localtime(ts)
        today = time.localtime(now or time.time())
    except (OverflowError, OSError, ValueError, TypeError):
        return ""               # a time no clock can show (a broken line)
    if (when.tm_year, when.tm_yday) == (today.tm_year, today.tm_yday):
        return time.strftime("%H:%M", when)
    return time.strftime("%d %b %H:%M" if when.tm_year == today.tm_year else "%d %b %Y %H:%M", when).lstrip("0")


def fit_size(w, h, max_w, max_h):
    """7.1: a window's size made to fit a screen of max_w x max_h. One that is too large gets smaller in the same
    shape (so its text and pictures, which follow the width, still fit its height); any other stays as it is."""
    k = min(1.0, max_w / float(max(1, w)), max_h / float(max(1, h)))
    return (int(w * k), int(h * k)) if k < 1.0 else (int(w), int(h))


def fit_place(x, y, w, h, box):
    """7.1: where a window of w x h goes so that all of it is inside the screen `box` (left, top, right, bottom):
    (x, y) when it is, else the nearest place that is."""
    left, top, right, bottom = box
    return int(max(left, min(x, right - w))), int(max(top, min(y, bottom - h)))


def screen_scale(root=None, wsys=""):
    """7.93, the owner: "The window size comes in 1/2 as big as it should by default". The window asks Windows for
    sharp text (SetProcessDpiAwareness), and Windows then hands it the screen's real pixels: on a screen set to 200
    percent in Windows' display settings everything drawn at 96 dpi's sizes is half as large as other windows. This
    is that setting as a factor (1.0 at 100 percent, 2.0 at 200; in quarters, 1 to 3), which the window's sizes are
    multiplied by. Elsewhere 1.0: a Mac draws in points already and X11 has no such setting. UAK_SCREEN_SCALE (1 to
    3) stands in for it, for the tests and for a screen that reports a wrong value."""
    forced = os.environ.get("UAK_SCREEN_SCALE", "").strip()
    if forced:
        try:
            return min(3.0, max(1.0, round(float(forced) * 4) / 4.0))
        except ValueError:
            pass
    if wsys != "win32":
        return 1.0
    dpi = 0.0
    try:
        import ctypes
        dpi = float(ctypes.windll.user32.GetDpiForSystem())     # Windows 10 1607 and newer
    except Exception:  # noqa: BLE001
        dpi = 0.0
    if dpi <= 0 and root is not None:
        try:
            dpi = float(root.winfo_fpixels("1i"))
        except Exception:  # noqa: BLE001
            dpi = 96.0
    return min(3.0, max(1.0, round((dpi or 96.0) / 96.0 * 4) / 4.0))


# 9.1, the owner: "remove the corner snapping feature all together" (7.93, the owner: "could it also have snapping
# options for each corner?"; 8.3 took its gap away). What follows is its history; only the first place's gap is left.
# 7.93: the window sat in the corner it was snapped to: SNAP_GAP pixels (at 100 percent) from the
# screen's edges, inside the work area (on Windows the screen without the taskbar). It stays in that corner when its
# view or size changes. Let go within SNAP_PULL pixels of a corner, it snaps there; let go anywhere else, it stays
# where it was put. 8.3, the owner: "the snap to the corners leaves a gap between the edge of the window and the edge
# of the screen, fix that": SNAP_GAP is 0 (until 8.3 8 pixels): a snapped window touches the screen's two edges (on
# Windows the taskbar's edge where the taskbar is). A new window's first place (`corner`, not snapped) keeps its
# FIRST_GAP.
FIRST_GAP = 16


def corner_xy(corner, w, h, box, gap):
    """7.93: where a window of w x h goes in `corner` ("tl", "tr", "bl", "br") of the screen `box` (left, top,
    right, bottom), `gap` pixels from its edges (never off the screen)."""
    left, top, right, bottom = box
    x = left + gap if corner[1] == "l" else right - gap - w
    y = top + gap if corner[0] == "t" else bottom - gap - h
    return fit_place(x, y, w, h, box)


def status_state(v, waiting_else=False):
    """The state for the headline block `v` (the taskbar button's badge and bar): "wait" (an agent waits for the
    human, here or in another session), "blocked", "done", "idle" (nothing at work, also no news for a while) or
    "work". 7.93's tray_state (the icon by the clock, gone in 8.2)."""
    kind = v.get("kind") or ""
    if kind == "wait" or waiting_else:
        return "wait"
    if kind in ("blocked", "done"):
        return kind
    if kind in ("idle", "quiet"):
        return "idle"
    return "work"


STATE_COLORS = {"work": (90, 169, 255), "wait": (255, 197, 61), "blocked": (255, 79, 100), "done": (47, 209, 124),
                "idle": (128, 134, 148)}         # the badge's colour per state (7.93's TRAY_COLORS)


def dot_pixels(n, rgb):
    """The badge on the taskbar button, n x n pixels as 0xAARRGGBB numbers, row by row from the top: a round dot in
    the state's colour with a white rim (seen on a dark and on a light taskbar), its edge smoothed. 7.93's
    tray_pixels: the picture of the icon by the clock, which 8.0 asked the dot to match ("so both always match")."""
    out = []
    c = (n - 1) / 2.0
    r_out = n / 2.0 - 0.5
    rim = max(1.0, n / 14.0)
    for yy in range(n):
        for xx in range(n):
            d = math.hypot(xx - c, yy - c)
            a = min(1.0, max(0.0, r_out + 0.5 - d))
            if a <= 0:
                out.append(0)
                continue
            inner = min(1.0, max(0.0, (r_out - rim) + 0.5 - d))         # 1 inside the rim, 0 on it
            light = 1.0 - min(1.0, math.hypot(xx - c * 0.7, yy - c * 0.6) / (n * 0.75)) * 0.35
            col = [int(round(255 * (1 - inner) + ch * light * inner)) for ch in rgb]
            out.append((int(a * 255) << 24) | (min(255, col[0]) << 16) | (min(255, col[1]) << 8) | min(255, col[2]))
    return out


# -- the taskbar button (8.1) -------------------------------------------------------------------------------------
# 7.991 laid a window of its own on the taskbar (the "taskbar strip", an icon and two lines like Windows' Widgets item);
# the owner on 8.0: "it looks like the taskbar strip was done in a jank way, i want it done in the official way so it
# integrates seamlessly". Windows lets no program write text into the taskbar: Widgets "feed announcements" are the
# one way, a preview for the European Economic Area only, for packaged (MSIX) programs, shown when Windows decides.
# The documented way for a program to show its state on the taskbar is its own taskbar button (ITaskbarList3: "Overlay
# icons show change of status on the program's taskbar button icon", "Progress bars show progress"), and the owner
# chose it: the window has a taskbar button, Windows draws everything on it. 8.2, the owner: "completely remove the
# previous earlier taskbar icon dot by the clock ... make it so that the overlay always has the new taskbar icon present
# (make it so that that's its taskbar icon itself if possible rather than the current python icon) ... Remove the
# options to show or hide either of these since that will be its dock icon by default". So: the button is always
# there, with the window's own icon (the process is a program of its own on the taskbar from its start, main), a click
# on it minimizes and brings back the window as any program's does, and 7.93's icon by the clock is gone (with it its
# notifications: the button flashes when an agent waits for the human's yes).

def status_lines(name, v, waiting_else=False):
    """The two lines and the state for the headline block `v`: (line 1, line 2, state), as short as the small view
    says it: who and what, then why; a question for the human, a safety stop or the end of a task first. 7.991: the
    taskbar strip's words; 8.1: the taskbar button's (its window name and its hover text)."""
    kind = v.get("kind") or ""
    state = status_state(v, waiting_else)
    what = " ".join(str(v.get("what") or "").split())
    sub = " ".join(str(v.get("sub") or "").split())
    why = " ".join(str(v.get("why") or "").split())
    for lead in ("for: ", "why: ", "For: ", "Why: "):
        if why.startswith(lead):
            why = why[len(lead):]
    if kind == "wait" or (waiting_else and kind not in ("blocked",)):
        return ("Waiting for your yes", (sub or what) if kind == "wait" else "Another session asks", state)
    if kind == "blocked":
        return ("Stopped by a safety rule", what or sub, state)
    if kind == "done":
        return ("%s: finished" % name, sub or what, state)
    if kind == "idle":
        return (name, "No agent is working", state)
    if kind == "quiet":
        return (name, "No news for a while", state)
    who = role_label(v.get("who")) if v.get("who") else "Director"
    return ("%s: %s" % (who, what or "at work"), why or name, state)


BUTTON_NONE, BUTTON_MOVING, BUTTON_NORMAL, BUTTON_ERROR, BUTTON_PAUSED = 0, 1, 2, 4, 8     # TBPF_* of shobjidl_core.h
APP_ID = "UEAgentKit.Overlay"     # 8.1: the window's own program on the taskbar (ButtonWin32.app_id)


def button_progress(state, plan=None):
    """8.1: the coloured bar under the taskbar button for a state (status_state): (TBPF flag, done, total). At work a
    green bar: how many of the plan's steps are done, or a moving one when no step is done yet (or there is no
    plan); waiting for the human's yes a full yellow bar ("paused"); stopped by a safety rule a full red one
    ("error"); finished or idle no bar."""
    if state == "wait":
        return (BUTTON_PAUSED, 1, 1)
    if state == "blocked":
        return (BUTTON_ERROR, 1, 1)
    if state != "work":
        return (BUTTON_NONE, 0, 0)
    steps = [p for p in (plan or []) if isinstance(p, dict)]
    done = sum(1 for p in steps if p.get("status") == "completed")
    if steps and done:
        return (BUTTON_NORMAL, done, len(steps))
    return (BUTTON_MOVING, 0, 0)


def button_title(name, lines, limit=160):
    """8.1: the window's name while it has a taskbar button: the two lines (status_lines) in one. Windows shows it
    above the button's preview, in Alt+Tab, and on the button itself where the taskbar shows labels (Settings,
    Taskbar behaviours, "Combine taskbar buttons and hide labels": Never)."""
    one, two = lines[0], lines[1]
    title = ("UE AgentKit: %s - %s" % (name, two)) if one == name else ("%s - %s" % (one, two) if two else one)
    return title if len(title) <= limit else title[:limit - 1] + "\u2026"


# 9.2, the owner: "if theres any way to add in the "what and why" when hovering over the icon in the task bar, add that".
# When the pointer rests on a program's taskbar button, Windows shows a small preview of its window there: a window's
# picture shrunk to a few words' width, too small to read. A program may hand Windows a picture of its own for that
# preview instead (DWM's "iconic thumbnail": ButtonWin32.preview_start). The picture: the project, who is working and
# what, and why, in letters big enough to read, with the colour of the work along its top (the badge's colour).
def preview_words(name, lines):
    """9.2: what the taskbar preview says for the two lines (status_lines): (the project, what, why, the state). The
    project is said once (the first line of a finished or idle one names it); "Why: " leads the reason while agents
    work (the second line is a question or the end of a task otherwise)."""
    one, two, state = lines[0], lines[1], lines[2]
    what, why = one, two
    if one == name:                         # idle, quiet: the second line says it
        what, why = two, ""
    elif one.startswith(name + ": "):
        what = one[len(name) + 2:]
        what = what[:1].upper() + what[1:]
    if why == name:
        why = ""
    if state == "work" and why:
        why = "Why: " + why
    return (name, what, why, state)


def wrap_words(text, fits, lines):
    """9.2: `text` in at most `lines` lines cut at spaces, each one that fits (fits(line) -> bool); the last line takes
    what is left (it ends with "..." where it does not fit: DT_END_ELLIPSIS), as does a word too long for a line."""
    words = str(text or "").split()
    if not words:
        return []
    if lines <= 1:
        return [" ".join(words)]
    out, cur = [], ""
    for i, word in enumerate(words):
        trial = (cur + " " + word) if cur else word
        if not cur or fits(trial):
            cur = trial
            continue
        out.append(cur)
        if len(out) == lines - 1:
            out.append(" ".join(words[i:]))
            return out
        cur = word
    out.append(cur)
    return out


def preview_layout(w, h):
    """9.2: the taskbar preview's measures for a picture of w x h pixels: its margin, the band of colour at its top,
    the dot (centre x, centre y, radius), the left of the project's name, the font sizes in pixels (the project, the
    rest) and the height of a line."""
    m = max(5, int(round(min(w, h) * 0.075)))
    band = max(2, int(round(h * 0.03)))
    big = max(10, int(round(h * 0.14)))
    px = max(9, int(round(h * 0.118)))
    r = max(3, int(round(big * 0.3)))
    top = band + m
    return {"m": m, "band": band, "dot": (m + r, top + big * 0.62, r), "name_x": m + 2 * r + max(4, r),
            "top": top, "big": big, "px": px, "line": int(round(px * 1.28))}


def preview_rows(w, h, words, measure):
    """9.2: the taskbar preview's lines: [(text, x, y, right edge, size in pixels, bold, (r, g, b))], the project on
    top, then what (up to two lines), then why (as many lines as are left, up to three). measure(text, size, bold) ->
    its width in pixels."""
    title, what, why, _state = words
    L = preview_layout(w, h)
    m, px, line = L["m"], L["px"], L["line"]
    right = w - m
    rows = [(title, L["name_x"], L["top"], right, L["big"], True, hex_to_rgb(TEXT))]
    y = L["top"] + int(round(L["big"] * 1.38))
    room = right - m
    for text, color, most in ((what, TEXT, 2), (why, DIM, 3)):
        free = (h - m - y) // line
        if not text or free < 1:
            continue
        for part in wrap_words(text, lambda t: measure(t, px, False) <= room, min(most, free)):
            rows.append((part, m, y, right, px, False, hex_to_rgb(color)))
            y += line
        y += max(1, line // 5)
    return rows


def preview_pixels(w, h, state):
    """9.2: the taskbar preview's ground, w x h 0xAARRGGBB numbers row by row from the top: the panel's gradient, a
    hairline round it, the band of the state's colour along its top and the dot (smoothed) before the project's
    name; the words go on it (ButtonWin32.preview_bitmap)."""
    L = preview_layout(w, h)
    top, bottom, line = hex_to_rgb(PANEL_TOP), hex_to_rgb(PANEL_BOTTOM), hex_to_rgb(LINE)
    col = STATE_COLORS.get(state, STATE_COLORS["idle"])
    cx, cy, r = L["dot"]
    out = []
    for y in range(h):
        t = y / float(max(1, h - 1))
        ground = tuple(int(round(top[i] + (bottom[i] - top[i]) * t)) for i in range(3))
        for x in range(w):
            if y < L["band"]:
                c = col
            elif x == 0 or y == h - 1 or x == w - 1:
                c = line
            else:
                c = ground
                d = math.hypot(x + 0.5 - cx, y + 0.5 - cy)
                if d < r + 1:
                    a = max(0.0, min(1.0, r + 0.5 - d))
                    c = tuple(int(round(c[i] + (col[i] - c[i]) * a)) for i in range(3))
            out.append(0xFF000000 | (c[0] << 16) | (c[1] << 8) | c[2])
    return out


def hex_to_rgb(h):
    return tuple(int(h[k:k + 2], 16) for k in (1, 3, 5))


def app_icon_pixels(n):
    """8.1: the window's own icon (its taskbar button, a minimized window, Alt+Tab), n x n pixels as 0xAARRGGBB
    numbers, row by row from the top: a dark rounded tile in the window's colours with a thin lighter rim (seen on a
    dark taskbar too), and on it a dot in the colour of work and two lines of text: the small view in short. Its
    edges smoothed at every size. Until 8.1 the window had Tk's own icon."""
    def rgb(h):
        return tuple(int(h[k:k + 2], 16) for k in (1, 3, 5))
    top, bottom, rim_c, one, two, dot = rgb(BG_TOP), rgb(BG_BOTTOM), rgb(LINE), rgb(TEXT), rgb(DIM), STATE_COLORS["work"]
    m = max(1.0, n / 16.0)
    half, c = (n - 2 * m) / 2.0, n / 2.0
    corner, rim = half * 0.42, max(1.0, min(3.0, n / 32.0))

    def box(x, y, cx, cy, hx, hy, r):
        qx, qy = abs(x - cx) - (hx - r), abs(y - cy) - (hy - r)
        return math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - r

    def cover(d):
        return min(1.0, max(0.0, 0.5 - d))
    out = []
    for yy in range(n):
        for xx in range(n):
            x, y = xx + 0.5, yy + 0.5
            d = box(x, y, c, c, half, half, corner)
            a = cover(d)
            if a <= 0:
                out.append(0)
                continue
            inner = cover(d + rim)
            t = min(1.0, max(0.0, (y - m) / max(1.0, n - 2 * m)))
            col = [((tc + (bc - tc) * t) * inner + rc * (a - inner)) / a for tc, bc, rc in zip(top, bottom, rim_c)]
            for sd, sc in ((math.hypot(x - n * 0.32, y - c) - n * 0.15, dot),
                           (box(x, y, n * 0.66, n * 0.40, n * 0.15, n * 0.055, n * 0.055), one),
                           (box(x, y, n * 0.62, n * 0.61, n * 0.11, n * 0.05, n * 0.05), two)):
                k = cover(sd)
                if k > 0:
                    col = [cc + (s_ - cc) * k for cc, s_ in zip(col, sc)]
            v = [max(0, min(255, int(round(ch)))) for ch in col]
            out.append((int(round(a * 255)) << 24) | (v[0] << 16) | (v[1] << 8) | v[2])
    return out


def png_argb(n, pixels):
    """8.1: an n x n PNG (with its see-through parts) of 0xAARRGGBB pixels, row by row from the top, for Tk."""
    import struct
    raw = bytearray()
    for r in range(n):
        raw += b"\x00"
        for p in pixels[r * n:(r + 1) * n]:
            raw += bytes(((p >> 16) & 0xFF, (p >> 8) & 0xFF, p & 0xFF, (p >> 24) & 0xFF))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def make_hicon(ct, wt, u32, g32, n, pixels):
    """A Windows icon (HICON) of n x n 0xAARRGGBB pixels, row by row from the top: a 32-bit picture with its own
    transparency (CreateIconIndirect): the taskbar button's badge and the window's own icon (7.93 made the icon by
    the clock with it). None when Windows cannot make it."""
    class BITMAPINFOHEADER(ct.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", ct.c_long), ("biHeight", ct.c_long),
                    ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ct.c_long), ("biYPelsPerMeter", ct.c_long),
                    ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

    class ICONINFO(ct.Structure):
        _fields_ = [("fIcon", wt.BOOL), ("xHotspot", wt.DWORD), ("yHotspot", wt.DWORD),
                    ("hbmMask", wt.HBITMAP), ("hbmColor", wt.HBITMAP)]
    g32.CreateDIBSection.argtypes = [wt.HDC, wt.LPVOID, wt.UINT, ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD]
    g32.CreateDIBSection.restype = wt.HBITMAP
    g32.CreateBitmap.argtypes = [ct.c_int, ct.c_int, wt.UINT, wt.UINT, wt.LPVOID]
    g32.CreateBitmap.restype = wt.HBITMAP
    g32.DeleteObject.argtypes = [wt.HGDIOBJ]
    u32.CreateIconIndirect.argtypes = [ct.POINTER(ICONINFO)]
    u32.CreateIconIndirect.restype = wt.HICON
    head = BITMAPINFOHEADER()
    head.biSize, head.biWidth, head.biHeight = ct.sizeof(BITMAPINFOHEADER), n, n       # rows from the bottom
    head.biPlanes, head.biBitCount = 1, 32
    bits = ct.c_void_p()
    color = g32.CreateDIBSection(None, ct.byref(head), 0, ct.byref(bits), None, 0)
    mask = g32.CreateBitmap(n, n, 1, 1, None)
    icon = None
    try:
        if not color or not bits.value or not mask:
            return None
        rows = [pixels[r * n:(r + 1) * n] for r in range(n - 1, -1, -1)]      # a bitmap's first row is its lowest
        ct.memmove(bits.value, (ct.c_uint32 * (n * n))(*[p for row in rows for p in row]), n * n * 4)
        info = ICONINFO()
        info.fIcon, info.hbmMask, info.hbmColor = True, mask, color
        icon = u32.CreateIconIndirect(ct.byref(info))
    finally:
        for obj in (color, mask):
            if obj:
                g32.DeleteObject(obj)
    return icon or None


class ButtonWin32(object):
    """8.1: what the taskbar button asks Windows (ctypes, no package to install): ITaskbarList3, Windows' documented
    interface for a program's own taskbar button (the badge: SetOverlayIcon; the coloured bar: SetProgressValue and
    SetProgressState; the hover text: SetThumbnailTooltip; a button for a window: AddTab and DeleteTab), the window's
    extended style ("To ensure that the window button is placed on the taskbar, create an unowned window with the
    WS_EX_APPWINDOW extended style"), the window's own program id (its property store), FlashWindowEx, and
    Explorer's taskbar window (a new one: Explorer started again). 8.2: the window's own icon (WM_SETICON), its
    minimize box (a click on the button of a window without one does nothing), and minimizing it to its button
    (ShowWindow). A test hands TaskbarButton an object with the same methods.

    8.3, the owner: "minimizing it causes it to close". A Windows call that shows, hides, moves or sizes the window
    (ShowWindow, SetWindowPos) makes Windows run Tk's window procedure at once, inside the call; Tk then runs the
    window's <Map>, <Unmap> or <Configure> binding, a Python function, while ctypes has let go of Python for the
    call, and Python stops the program on the spot ("Fatal Python error: PyEval_RestoreThread", nothing on the
    screen with pythonw). 8.2's minimize did that (ShowWindow SW_MINIMIZE ran the <Unmap> binding). So this class
    never calls those: the window is minimized by a posted message (PostMessageW), which Tk's own loop handles a
    moment later, as a click on the button; a window is hidden and shown only through Tk (Overlay.reshow)."""
    CLSID = "{56FDF344-FD6D-11d0-958A-006097C9A090}"        # CLSID_TaskbarList
    IID = "{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"          # IID_ITaskbarList3
    # the methods' places in ITaskbarList3's table (shobjidl_core.h): IUnknown 0-2, ITaskbarList 3-7 (HrInit, AddTab,
    # DeleteTab, ActivateTab, SetActiveAlt), ITaskbarList2 8, ITaskbarList3 9-20 (SetProgressValue, SetProgressState,
    # ... SetOverlayIcon 18, SetThumbnailTooltip 19)
    RELEASE, HR_INIT, ADD_TAB, DELETE_TAB, SET_VALUE, SET_STATE, SET_OVERLAY, SET_TOOLTIP = 2, 3, 4, 5, 9, 10, 18, 19
    EXSTYLE, APPWINDOW, TOOLWINDOW = -20, 0x00040000, 0x00000080       # GWL_EXSTYLE, WS_EX_APPWINDOW, WS_EX_TOOLWINDOW
    STYLE, MINIMIZEBOX = -16, 0x00020000                                # GWL_STYLE, WS_MINIMIZEBOX
    IID_STORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"   # IID_IPropertyStore: SetValue 6, Commit 7, Release 2
    APP_KEYS = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"    # PKEY_AppUserModel_*: ID 5, PreventPinning 9 (propkey.h)

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ct, self.wt = ctypes, wintypes
        self.u32, self.g32, ole = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.ole32
        self.icons, self.styles, self.obj = {}, {}, None
        self.size = max(16, int(self.u32.GetSystemMetrics(49) or 16))    # SM_CXSMICON: the badge size the docs ask

        class GUID(ctypes.Structure):           # 16 bytes, as Windows has it, on every system (the tests)
            _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort),
                        ("d", ctypes.c_ubyte * 8)]

        class FLASHWINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                        ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]

        class PROPERTYKEY(ctypes.Structure):
            _fields_ = [("fmtid", GUID), ("pid", ctypes.c_uint32)]

        class PROPVARIANT(ctypes.Structure):        # the type, three reserved words, then the value (a pointer's room)
            _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                        ("r3", ctypes.c_ushort), ("data", ctypes.c_void_p), ("more", ctypes.c_void_p)]
        self.FLASHWINFO, self.PROPERTYKEY, self.PROPVARIANT = FLASHWINFO, PROPERTYKEY, PROPVARIANT
        self.s32 = ctypes.windll.shell32
        self.s32.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, ctypes.POINTER(GUID),
                                                         ctypes.POINTER(ctypes.c_void_p)]
        self.s32.SHGetPropertyStoreForWindow.restype = ctypes.c_long
        ole.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        ole.CLSIDFromString.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(GUID)]
        ole.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(GUID),
                                         ctypes.POINTER(ctypes.c_void_p)]
        ole.CoCreateInstance.restype = ctypes.c_long
        self.u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        self.u32.GetWindowLongW.restype = ctypes.c_long
        self.u32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        self.u32.SetWindowLongW.restype = ctypes.c_long
        self.u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        self.u32.IsWindowVisible.argtypes = [wintypes.HWND]
        self.u32.IsIconic.argtypes = [wintypes.HWND]
        self.u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self.u32.SendMessageW.restype = wintypes.LPARAM
        self.u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self.u32.PostMessageW.restype = wintypes.BOOL
        self.u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        self.u32.FindWindowW.restype = wintypes.HWND
        self.u32.FlashWindowEx.argtypes = [ctypes.POINTER(FLASHWINFO)]
        self.u32.DestroyIcon.argtypes = [wintypes.HICON]
        ole.CoInitializeEx(None, 0x2)       # COINIT_APARTMENTTHREADED; "already" (Tk did it) is fine too
        clsid, iid, ptr = GUID(), GUID(), ctypes.c_void_p()
        self.iid_store, self.app_keys = GUID(), GUID()
        for text, guid in ((self.CLSID, clsid), (self.IID, iid), (self.IID_STORE, self.iid_store),
                           (self.APP_KEYS, self.app_keys)):
            ole.CLSIDFromString(text, ctypes.byref(guid))
        hr = ole.CoCreateInstance(ctypes.byref(clsid), None, 0x1, ctypes.byref(iid), ctypes.byref(ptr))  # INPROC
        if hr != 0 or not ptr.value:
            raise OSError("Windows has no taskbar list here (0x%08x)" % (hr & 0xFFFFFFFF))
        self.obj = ptr.value
        hr = self._call(self.HR_INIT, ())
        if hr != 0:
            self.close()
            raise OSError("the taskbar list did not start (0x%08x)" % (hr & 0xFFFFFFFF))

    def _call(self, index, args, types=(), obj=None):
        """Method number `index` of the ITaskbarList3 object (or of the COM object `obj`), with `args` of ctypes
        `types`: its HRESULT (0: done)."""
        ct = self.ct
        obj = self.obj if obj is None else obj
        table = ct.cast(obj, ct.POINTER(ct.c_void_p))[0]
        fn = ct.WINFUNCTYPE(ct.c_long, ct.c_void_p, *types)(ct.cast(table, ct.POINTER(ct.c_void_p))[index])
        return fn(obj, *args)

    def app_id(self, hwnd, aumid, pinnable=False):
        """The window is a program of its own on the taskbar: its own group and its own icon, not one more Python
        window (the window's PKEY_AppUserModel_ID, the documented way for one window; 8.2: the whole process says
        the same from its start, main), and no "Pin to taskbar"
        (PKEY_AppUserModel_PreventPinning, set first as the docs ask: a pinned Python would start nothing). aumid
        None: both taken away again. Its HRESULT (0: done). 9.0: pinnable (the installed app, whose Start menu
        shortcut carries the same id: agentkit/app.py stamp_shortcuts): the id alone, so "Pin to taskbar" pins that
        shortcut."""
        ct = self.ct
        store = ct.c_void_p()
        hr = self.s32.SHGetPropertyStoreForWindow(hwnd, ct.byref(self.iid_store), ct.byref(store))
        if hr != 0 or not store.value:
            return hr or -1
        keep = []
        try:
            steps = (((5, aumid),) if pinnable else ((9, True), (5, aumid))) if aumid else ((5, None), (9, None))
            for pid, value in steps:
                key, pv = self.PROPERTYKEY(), self.PROPVARIANT()
                key.fmtid, key.pid = self.app_keys, pid
                if value is True:
                    pv.vt, pv.data = 11, 0xFFFF                 # VT_BOOL, VARIANT_TRUE
                elif value:
                    text = ct.create_unicode_buffer(value)
                    keep.append(text)
                    pv.vt, pv.data = 31, ct.addressof(text)     # VT_LPWSTR
                hr = self._call(6, (ct.byref(key), ct.byref(pv)), (ct.c_void_p, ct.c_void_p), store.value)  # SetValue
                if hr != 0:
                    return hr
            return self._call(7, (), (), store.value)                                                   # Commit
        finally:
            self._call(2, (), (), store.value)                                                          # Release

    def shell(self):
        """Explorer's taskbar window: another one means Explorer started again (every button is made anew)."""
        return int(self.u32.FindWindowW("Shell_TrayWnd", None) or 0)

    def visible(self, hwnd):
        return bool(self.u32.IsWindowVisible(hwnd))

    def has_button(self, hwnd):
        """The window's style gives it a taskbar button (WS_EX_APPWINDOW on, WS_EX_TOOLWINDOW off)."""
        ex = self.u32.GetWindowLongW(hwnd, self.EXSTYLE)
        return bool(ex & self.APPWINDOW) and not ex & self.TOOLWINDOW

    def ensure(self, hwnd):
        """The window has its own taskbar button: WS_EX_APPWINDOW on, WS_EX_TOOLWINDOW off (Tk gives a window
        without a frame the second), and the button added at once (AddTab); where Windows does not take AddTab, the
        window is hidden and shown again, the documented way for a new style to reach the taskbar. 8.2: and
        WS_MINIMIZEBOX, so a click on the button minimizes the window as any program's (Windows does that only for a
        window that has a minimize box; the window shows none, having no frame). True when the window was changed
        now; "reshow" when Windows did not take AddTab: the window must then be hidden and shown again, through Tk
        (8.3: never by ShowWindow here, see the class)."""
        ex, style = self.u32.GetWindowLongW(hwnd, self.EXSTYLE), self.u32.GetWindowLongW(hwnd, self.STYLE)
        if not style & self.MINIMIZEBOX:
            self.styles.setdefault(("style", hwnd), style)
            self.u32.SetWindowLongW(hwnd, self.STYLE, style | self.MINIMIZEBOX)
        if ex & self.APPWINDOW and not ex & self.TOOLWINDOW:
            return False
        self.styles.setdefault(hwnd, ex)
        self.u32.SetWindowLongW(hwnd, self.EXSTYLE, (ex | self.APPWINDOW) & ~self.TOOLWINDOW)
        if self._call(self.ADD_TAB, (hwnd,), (self.wt.HWND,)) != 0:
            return "reshow"
        return True

    def window_icon(self, hwnd):
        """8.2: the window's own icon (app_icon_pixels) on the window itself (WM_SETICON, big and small, at the sizes
        Windows uses here): the picture on its taskbar button and in Alt+Tab, never Python's. Tk's iconphoto says
        the same; this makes sure of it for each new window, before its button is made."""
        for which, metric in ((1, 11), (0, 49)):            # ICON_BIG: SM_CXICON, ICON_SMALL: SM_CXSMICON
            n = max(16, int(self.u32.GetSystemMetrics(metric) or (32 if which else 16)))
            key = ("app", n)
            if key not in self.icons:
                self.icons[key] = make_hicon(self.ct, self.wt, self.u32, self.g32, n, app_icon_pixels(n))
            if self.icons[key]:
                self.u32.SendMessageW(hwnd, 0x0080, which, self.icons[key])      # WM_SETICON

    def minimize(self, hwnd):
        """8.2: the window to its taskbar button, as Windows minimizes any program: it keeps no frame and stays the
        same window, so its button stays where it is. Only a window that has its button (has_button): a window
        minimized without one could not be brought back. 8.3: asked by a posted message (WM_SYSCOMMAND, SC_MINIMIZE:
        what a click on the button does), done by Tk's loop a moment later; 8.2 called ShowWindow, whose <Unmap>
        stopped Python (see the class). True when the message was posted."""
        if not self.has_button(hwnd):
            return False
        return bool(self.u32.PostMessageW(hwnd, 0x0112, 0xF020, 0))     # WM_SYSCOMMAND, SC_MINIMIZE

    def iconic(self, hwnd):
        """8.3: the window is minimized now (IsIconic; asks nothing of the window)."""
        return bool(self.u32.IsIconic(hwnd))

    def restore(self, hwnd):
        """Bring a Win32-minimized frameless window back from the taskbar (WM_SYSCOMMAND, SC_RESTORE)."""
        if not self.iconic(hwnd):
            return False
        return bool(self.u32.PostMessageW(hwnd, 0x0112, 0xF120, 0))     # WM_SYSCOMMAND, SC_RESTORE

    def badge(self, hwnd, state, text):
        """The small picture on the button: the status dot for the state (dot_pixels; None: no badge); `text` is what
        a screen reader says."""
        icon = self._icon(state) if state else None
        return self._call(self.SET_OVERLAY, (hwnd, icon, text or None),
                          (self.wt.HWND, self.wt.HICON, self.wt.LPCWSTR))

    def progress(self, hwnd, flag, done, total):
        """The coloured bar under the button (button_progress). A value first: setting one makes the bar green."""
        if flag in (BUTTON_NORMAL, BUTTON_ERROR, BUTTON_PAUSED) and total > 0:
            self._call(self.SET_VALUE, (hwnd, int(done), int(total)),
                       (self.wt.HWND, self.ct.c_ulonglong, self.ct.c_ulonglong))
        return self._call(self.SET_STATE, (hwnd, int(flag)), (self.wt.HWND, self.ct.c_int))

    def tooltip(self, hwnd, text):
        """The text over the button's preview (None: the window's name)."""
        return self._call(self.SET_TOOLTIP, (hwnd, text or None), (self.wt.HWND, self.wt.LPCWSTR))

    def flash(self, hwnd, on):
        """The button flashes until the window comes to the front (FLASHW_TRAY | FLASHW_TIMERNOFG), or stops."""
        info = self.FLASHWINFO()
        info.cbSize, info.hwnd, info.dwFlags = self.ct.sizeof(self.FLASHWINFO), hwnd, (0x2 | 0xC) if on else 0
        self.u32.FlashWindowEx(self.ct.byref(info))

    # -- 9.2: the preview over the taskbar button: who works, what and why, in a picture of its own ----------------
    # The window says it has a picture of its own for its preview (DwmSetWindowAttribute: DWMWA_FORCE_ICONIC_
    # REPRESENTATION 7, DWMWA_HAS_ICONIC_BITMAP 10; and DWMWA_DISALLOW_PEEK 11: resting on the preview does not show a
    # picture in the window's place), and when Windows asks for it (WM_DWMSENDICONICTHUMBNAIL, with the largest size it
    # takes) hands it one (DwmSetIconicThumbnail). Windows asks the window itself, so the window's procedure is
    # wrapped (SetWindowLongPtrW, GWLP_WNDPROC): that one message is answered here, every other goes on to Tk's own.
    # 8.3's rule holds: nothing of Tk is called there (the picture is drawn with GDI from words kept beforehand, and
    # Python's cycle collector waits, so no Tk object is freed there either); a changed picture is asked for anew
    # with DwmInvalidateIconicBitmaps. Each wrapper stays alive for good (Windows may call one late), and the
    # window's own procedure goes back when the button is released, when the window goes (WM_NCDESTROY) and when
    # Python ends.
    _KEEP = []
    GC_OFF = False      # 9.4: the cycle collector is off in this process (preview_start); TaskbarButton.round runs it
    _HOOKED = {}        # 9.4: every window hooked in this process (a guard: a window is never hooked twice)

    def _pv(self):
        """Windows' libraries for the preview, of its own (their argument types never touch the other calls')."""
        if getattr(self, "pv_libs", None) is None:
            ct, wt = self.ct, self.wt
            u, g, d = ct.WinDLL("user32"), ct.WinDLL("gdi32"), ct.WinDLL("dwmapi")
            for name in ("GetWindowLongPtrW", "SetWindowLongPtrW"):
                if not hasattr(u, name):            # a 32-bit Windows: the plain ones are the pointer-sized ones
                    setattr(u, name, getattr(u, name.replace("Ptr", "")))
            u.GetWindowLongPtrW.argtypes = [wt.HWND, ct.c_int]
            u.GetWindowLongPtrW.restype = ct.c_void_p
            u.SetWindowLongPtrW.argtypes = [wt.HWND, ct.c_int, ct.c_void_p]
            u.SetWindowLongPtrW.restype = ct.c_void_p
            u.CallWindowProcW.argtypes = [ct.c_void_p, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
            u.CallWindowProcW.restype = wt.LPARAM
            u.DrawTextW.argtypes = [wt.HDC, wt.LPCWSTR, ct.c_int, ct.POINTER(wt.RECT), wt.UINT]
            d.DwmSetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD]
            d.DwmSetWindowAttribute.restype = ct.c_long
            d.DwmSetIconicThumbnail.argtypes = [wt.HWND, ct.c_void_p, wt.DWORD]
            d.DwmSetIconicThumbnail.restype = ct.c_long
            d.DwmInvalidateIconicBitmaps.argtypes = [wt.HWND]
            d.DwmInvalidateIconicBitmaps.restype = ct.c_long
            g.CreateDIBSection.argtypes = [wt.HDC, ct.c_void_p, wt.UINT, ct.POINTER(ct.c_void_p), wt.HANDLE,
                                           wt.DWORD]
            g.CreateDIBSection.restype = ct.c_void_p
            g.CreateCompatibleDC.argtypes = [wt.HDC]
            g.CreateCompatibleDC.restype = ct.c_void_p
            g.SelectObject.argtypes = [ct.c_void_p, ct.c_void_p]
            g.SelectObject.restype = ct.c_void_p
            g.DeleteObject.argtypes = [ct.c_void_p]
            g.DeleteDC.argtypes = [ct.c_void_p]
            g.SetBkMode.argtypes = [ct.c_void_p, ct.c_int]
            g.SetTextColor.argtypes = [ct.c_void_p, wt.DWORD]
            g.CreateFontW.argtypes = [ct.c_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]
            g.CreateFontW.restype = ct.c_void_p
            g.GetTextExtentPoint32W.argtypes = [ct.c_void_p, wt.LPCWSTR, ct.c_int, ct.POINTER(wt.SIZE)]
            self.WNDPROC = ct.WINFUNCTYPE(wt.LPARAM, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
            self.pv_libs = (u, g, d)
            import atexit
            atexit.register(self._preview_restore_all)
        return self.pv_libs

    def _preview_flags(self, hwnd, on):
        _u, _g, d = self._pv()
        value = self.ct.c_int(1 if on else 0)
        hr = 0
        for attr in (7, 10, 11):
            got = d.DwmSetWindowAttribute(hwnd, attr, self.ct.byref(value), self.ct.sizeof(value))
            if attr != 11 and got != 0:
                hr = got
        return hr

    def preview_start(self, hwnd, paint):
        """The window's taskbar preview is a picture of its own: paint(width, height) -> a bitmap (HBITMAP) or None,
        called when Windows asks (in the window's procedure: nothing of Tk). True when done."""
        previews = self.__dict__.setdefault("previews", {})
        if hwnd in previews:
            return True
        if hwnd in ButtonWin32._HOOKED:         # 9.4: hooked already (by another manager): never a second hook
            return False
        u, g, d = self._pv()
        hr = self._preview_flags(hwnd, True)
        if hr != 0:
            self._preview_flags(hwnd, False)
            raise OSError("Windows refused a preview picture of its own (0x%08x)" % (hr & 0xFFFFFFFF))
        old = u.GetWindowLongPtrW(hwnd, -4)             # GWLP_WNDPROC
        if not old:
            self._preview_flags(hwnd, False)
            raise OSError("the window's procedure is not known")
        import gc

        def proc(h, msg, wp, lp):
            if msg == 0x0323:                           # WM_DWMSENDICONICTHUMBNAIL: (largest width, largest height)
                collecting = gc.isenabled()
                gc.disable()
                try:
                    bitmap = paint((lp >> 16) & 0xFFFF, lp & 0xFFFF)
                    if bitmap:
                        d.DwmSetIconicThumbnail(h, bitmap, 0)
                        g.DeleteObject(bitmap)
                    return 0
                except Exception:  # noqa: BLE001 - no picture: Windows shows the icon
                    return 0
                finally:
                    if collecting:
                        gc.enable()
            if msg == 0x0082:                           # WM_NCDESTROY: the window goes, its own procedure back
                try:
                    u.SetWindowLongPtrW(h, -4, old)
                    previews.pop(h, None)
                    ButtonWin32._HOOKED.pop(h, None)
                except Exception:  # noqa: BLE001
                    pass
            return u.CallWindowProcW(old, h, msg, wp, lp)

        # 9.4: Python's cycle collector is switched off for good in a process that has a hooked window, and run in
        # the window's rounds instead (TaskbarButton.round). It runs when Python code is entered, so it could run
        # inside `proc`, for any message; what it frees there may call Tk (a font or picture of a closed tab), and a
        # Tk call inside the window's procedure stops Python (8.3's rule: "Fatal Python error: PyEval_RestoreThread")
        gc.disable()
        ButtonWin32.GC_OFF = True
        fn = self.WNDPROC(proc)
        ButtonWin32._KEEP.append(fn)
        u.SetWindowLongPtrW(hwnd, -4, self.ct.cast(fn, self.ct.c_void_p))
        previews[hwnd] = (old, fn)
        ButtonWin32._HOOKED[hwnd] = id(self)
        d.DwmInvalidateIconicBitmaps(hwnd)
        return True

    def preview_changed(self, hwnd):
        """The words changed: Windows asks for the picture again (at once, when the preview is on the screen)."""
        if hwnd in self.__dict__.get("previews", {}):
            self._pv()[2].DwmInvalidateIconicBitmaps(hwnd)

    def preview_stop(self, hwnd):
        """The window's own procedure and preview back."""
        item = self.__dict__.get("previews", {}).pop(hwnd, None)
        if item is None:
            return
        if ButtonWin32._HOOKED.get(hwnd) == id(self):
            ButtonWin32._HOOKED.pop(hwnd, None)
        u = self._pv()[0]
        if u.GetWindowLongPtrW(hwnd, -4) == self.ct.cast(item[1], self.ct.c_void_p).value:
            u.SetWindowLongPtrW(hwnd, -4, item[0])
        self._preview_flags(hwnd, False)

    def _preview_restore_all(self):
        for hwnd in list(self.__dict__.get("previews", {})):
            try:
                self.preview_stop(hwnd)
            except Exception:  # noqa: BLE001
                pass

    def preview_bitmap(self, w, h, words):
        """The preview's picture (preview_pixels, preview_rows) as a bitmap of w x h pixels, drawn with GDI; None when
        Windows cannot make it. The caller deletes it."""
        ct, wt = self.ct, self.wt
        u, g, _d = self._pv()
        w, h = max(40, min(int(w), 1000)), max(30, min(int(h), 800))

        class HEAD(ct.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", ct.c_long), ("biHeight", ct.c_long),
                        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ct.c_long), ("biYPelsPerMeter", ct.c_long),
                        ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]
        head = HEAD()
        head.biSize, head.biWidth, head.biHeight = ct.sizeof(HEAD), w, -h        # rows from the top
        head.biPlanes, head.biBitCount = 1, 32
        bits = ct.c_void_p()
        bitmap = g.CreateDIBSection(None, ct.byref(head), 0, ct.byref(bits), None, 0)
        if not bitmap or not bits.value:
            return None
        n, done, fonts, before, old_font = w * h, False, {}, None, None
        dc = g.CreateCompatibleDC(None)
        try:
            if not dc:
                return None
            ct.memmove(bits.value, (ct.c_uint32 * n)(*preview_pixels(w, h, words[3])), n * 4)
            before = g.SelectObject(dc, bitmap)
            g.SetBkMode(dc, 1)                          # TRANSPARENT
            size = wt.SIZE()

            def font(px, bold):
                nonlocal old_font
                if (px, bold) not in fonts:             # Segoe UI, smoothed without ClearType's colours
                    fonts[(px, bold)] = g.CreateFontW(-int(px), 0, 0, 0, 700 if bold else 400, 0, 0, 0, 1, 0, 0, 4,
                                                      0, "Segoe UI")
                hfont = fonts[(px, bold)]
                if hfont:
                    prev = g.SelectObject(dc, hfont)
                    if old_font is None and prev:
                        old_font = prev

            def measure(text, px, bold):
                font(px, bold)
                g.GetTextExtentPoint32W(dc, text, len(text.encode("utf-16-le")) // 2, ct.byref(size))
                return size.cx

            for text, x, y, right, px, bold, rgb in preview_rows(w, h, words, measure):
                font(px, bold)
                g.SetTextColor(dc, rgb[0] | (rgb[1] << 8) | (rgb[2] << 16))
                box = wt.RECT(int(x), int(y), int(right), int(y + px * 1.5))
                u.DrawTextW(dc, text, -1, ct.byref(box), 0x20 | 0x800 | 0x8000)   # one line, no &, "..." at its end
            ct.windll.gdi32.GdiFlush()
            if old_font:
                g.SelectObject(dc, old_font)
                old_font = None
            if before:
                g.SelectObject(dc, before)
                before = None
            # GDI leaves the pixels it wrote text on see-through (their alpha 0): every pixel solid
            data = bytearray((ct.c_ubyte * (n * 4)).from_address(bits.value))
            data[3::4] = b"\xff" * n
            ct.memmove(bits.value, bytes(data), n * 4)
            done = True
            return bitmap
        finally:
            if dc:
                if old_font:
                    g.SelectObject(dc, old_font)
                if before:
                    g.SelectObject(dc, before)
                g.DeleteDC(dc)
            for f in fonts.values():
                if f:
                    g.DeleteObject(f)
            if not done:
                g.DeleteObject(bitmap)

    def release(self, hwnd):
        """The window as it was: no badge, bar, hover text or flashing, its own styles back, no button, no program
        id of its own (the window closes; 8.2: the button cannot be switched off). 9.2: its own preview back."""
        for step in (lambda: self.preview_stop(hwnd),
                     lambda: self.progress(hwnd, BUTTON_NONE, 0, 0), lambda: self.badge(hwnd, None, ""),
                     lambda: self.tooltip(hwnd, None), lambda: self.flash(hwnd, False),
                     lambda: self._call(self.DELETE_TAB, (hwnd,), (self.wt.HWND,)),
                     lambda: self.app_id(hwnd, None),
                     lambda: self.styles.get(hwnd) is not None and self.u32.SetWindowLongW(
                         hwnd, self.EXSTYLE, self.styles.pop(hwnd)),
                     lambda: self.styles.get(("style", hwnd)) is not None and self.u32.SetWindowLongW(
                         hwnd, self.STYLE, self.styles.pop(("style", hwnd)))):
            try:
                step()
            except Exception:  # noqa: BLE001 - the window may be gone already
                pass

    def _icon(self, state):
        if state not in self.icons:
            n = self.size
            self.icons[state] = make_hicon(self.ct, self.wt, self.u32, self.g32, n,
                                           dot_pixels(n, STATE_COLORS.get(state, STATE_COLORS["idle"])))
        return self.icons[state]

    def close(self):
        for icon in self.icons.values():
            if icon:
                self.u32.DestroyIcon(icon)
        self.icons = {}
        if self.obj:
            try:
                self._call(self.RELEASE, ())
            except Exception:  # noqa: BLE001
                pass
            self.obj = None


class TaskbarButton(object):
    """8.1: the window's own taskbar button and what Windows shows on it (ButtonWin32): the status dot as a badge, a coloured bar (green at work, with the plan's steps done; yellow waiting for the human's yes; red
    stopped by a safety rule), a flash when an agent starts waiting for the human's yes, and the two lines in the
    window's name and over the preview; the window is a program of its own there (its own group and icon). 8.2:
    always there (no switch), and the window minimizes to it (`minimize`). Windows makes a button anew when the
    window is made anew (Tk does that when the window loses or gets back its frame), when it is shown after being
    hidden, and when Explorer starts again; everything is told again then, twice, a
    moment later (Windows ignores what it is told before the button is there). Every Windows call goes through
    `win`; a failed one is tried again later, never at the window's cost."""
    LOOK_EVERY = 1.0            # seconds: the window's button, its place and Explorer looked at again
    AGAIN = (0.6, 2.5)          # seconds after a new button: everything told again
    REST = 5.0                  # seconds without a try after Windows refused
    COLLECT_EVERY = 5.0         # 9.4: seconds between runs of Python's cycle collector (ButtonWin32.GC_OFF)

    def __init__(self, overlay, win=None):
        self.ov = overlay
        self.win = win if win is not None else ButtonWin32()
        self.hwnd, self.key, self.told, self.again = 0, None, None, []
        self.looked_at, self.rest_until, self.flashing, self.why_hidden = 0.0, 0.0, False, ""
        # 9.2: the preview over the button (ButtonWin32.preview_*): its words, the windows that have it, why not
        self.preview_words, self.previewing, self.preview_why = None, set(), ""

    def round(self, name, v, waiting_else, plan=None, now=None):
        """One round of the window: the button there (now and then) and what it shows, told only when it changed."""
        now = time.time() if now is None else now
        if ButtonWin32.GC_OFF and now - getattr(self, "collected_at", 0.0) >= self.COLLECT_EVERY:
            self.collected_at = now         # 9.4: here, in a round of the window, never in its procedure
            try:
                import gc
                gc.collect()
            except Exception:  # noqa: BLE001
                pass
        if now < self.rest_until:
            return
        try:
            hwnd = self.ov.button_hwnd()
            if not hwnd:
                return
            if hwnd != self.hwnd or now - self.looked_at >= self.LOOK_EVERY:
                self.looked_at = now
                key = (hwnd, self.win.shell(), self.win.visible(hwnd))
                fresh = key != self.key
                if hwnd != self.hwnd:
                    # each new window: its own program, before its button (9.0: the installed app's can be pinned)
                    if getattr(self.ov, "pinnable", False):
                        self.win.app_id(hwnd, APP_ID, pinnable=True)
                    else:
                        self.win.app_id(hwnd, APP_ID)
                    self.win.window_icon(hwnd)          # 8.2: and its own icon, never Python's
                    self._preview_start(hwnd)           # 9.2: and its preview: who works, what and why
                changed = False if self.ov.minimized else self.win.ensure(hwnd)
                if changed == "reshow":
                    self.ov.reshow()    # 8.3: through Tk, never ShowWindow from here (ButtonWin32)
                if changed:
                    fresh = True        # a minimized window has its frame and its button (minimize)
                if fresh:
                    self.hwnd, self.key, self.told, self.flashing = hwnd, key, None, False
                    self.again = [now + t for t in self.AGAIN]
            if self.again and now >= self.again[0]:
                self.again.pop(0)
                self.told, self.flashing = None, False
            lines = status_lines(name, v, waiting_else)
            state = lines[2]
            words = preview_words(name, lines)
            if words != self.preview_words:
                had, self.preview_words = self.preview_words is not None, words
                if had and hwnd in self.previewing:     # (a new preview asks for its first picture itself)
                    self.win.preview_changed(hwnd)
            want = (lines, button_progress(state, plan))
            if want != self.told:
                self.win.badge(hwnd, None if state == "idle" else state, "%s. %s" % (lines[0], lines[1]))
                self.win.progress(hwnd, *want[1])
                self.win.tooltip(hwnd, "%s\n%s" % (lines[0], lines[1]))
                self.told = want
            if state == "wait" and not self.flashing:
                self.win.flash(hwnd, True)
                self.flashing = True
            elif state != "wait" and self.flashing:
                self.win.flash(hwnd, False)
                self.flashing = False
            self.why_hidden = ""
        except Exception as exc:  # noqa: BLE001 - the button is never worth the window
            self.why_hidden = "Windows refused: %s" % exc
            self.told, self.rest_until = None, now + self.REST

    def _preview_start(self, hwnd):
        """9.2: the window's preview over its button is the picture of who works, what and why (a test's `win`
        without preview_start: none)."""
        start = getattr(self.win, "preview_start", None)
        if start is None or hwnd in self.previewing:
            return
        try:
            if start(hwnd, self._paint):
                self.previewing.add(hwnd)
                self.preview_why = ""
        except Exception as exc:  # noqa: BLE001 - Windows' own preview then
            self.preview_why = "Windows refused: %s" % exc

    def _paint(self, w, h):
        """The preview's picture when Windows asks (in the window's procedure: nothing of Tk here)."""
        words = self.preview_words
        return self.win.preview_bitmap(w, h, words) if words else None

    def minimize(self):
        """8.2: the window to its taskbar button as Windows minimizes any program (ButtonWin32.minimize): the window
        stays the same frameless window, so its button stays. False when that cannot be done now (no button yet,
        Windows refused): the window then goes the 7.1 way (Overlay.minimize). 8.3: True means asked (a posted
        message); Overlay.minimize looks a moment later whether it happened (`iconic`)."""
        hwnd = self.ov.button_hwnd()
        if not hwnd or hwnd != self.hwnd or self.key is None:
            return False
        try:
            return bool(self.win.minimize(hwnd))
        except Exception as exc:  # noqa: BLE001
            self.why_hidden = "Windows refused: %s" % exc
            return False

    def iconic(self):
        """8.3: the window is minimized now (None: cannot tell)."""
        try:
            return bool(self.win.iconic(self.hwnd)) if self.hwnd else None
        except Exception:  # noqa: BLE001
            return None

    def restore(self):
        """Bring a Win32-minimized frameless window back from the taskbar."""
        try:
            return bool(self.win.restore(self.hwnd)) if self.hwnd else False
        except Exception:  # noqa: BLE001
            return False

    def forget_window(self):
        """9.4: the window is about to be made anew (Tk does that when it gets or loses its frame: minimizing and
        bringing back a window without one): the preview's hook comes off now, while the window is the one that was
        hooked (not on the way out of a window being destroyed), and the next round takes the new window as new
        (its program id, icon, button and preview)."""
        hwnd = self.hwnd
        if hwnd:
            stop = getattr(self.win, "preview_stop", None)
            try:
                if stop is not None:
                    stop(hwnd)
            except Exception:  # noqa: BLE001 - the window procedure goes back when the window goes (WM_NCDESTROY)
                pass
            self.previewing.discard(hwnd)
        self.hwnd, self.key, self.told, self.again, self.flashing = 0, None, None, [], False

    def destroy(self):
        """The window without its button again (the window closes)."""
        try:
            if self.hwnd:
                self.win.release(self.hwnd)
        finally:
            try:
                self.win.close()
            except Exception:  # noqa: BLE001
                pass


def console_python(exe=None, windows=None, exists=os.path.isfile):
    """7.1: the Python the window runs `uak` with. On Windows the window runs on pythonw.exe, a program without a
    console. A `uak` started with pythonw.exe has no console either (CREATE_NO_WINDOW does nothing for a program
    that is not a console program), and then every console program `uak` starts (tasklist, powershell, wmic, git,
    p4) opens a console window of its own: the windows that kept popping up. The python.exe next to pythonw.exe is
    a console program: started with CREATE_NO_WINDOW it gets a console that has no window, and everything it
    starts shares that console. Elsewhere, and where no python.exe sits next to it: the Python the window runs on.
    `exe`, `windows` and `exists` are for the tests (made-up paths)."""
    exe = (sys.executable or "") if exe is None else exe
    if not ((os.name == "nt") if windows is None else windows) or not exe:
        return exe
    cut = max(exe.rfind("\\"), exe.rfind("/")) + 1
    folder, name = exe[:cut], exe[cut:]
    if not name.lower().startswith("pythonw"):
        return exe
    for cand in (name[:6] + name[7:], "python.exe"):    # pythonw.exe -> python.exe, pythonw3.12.exe -> python3.12.exe
        if exists(folder + cand):
            return folder + cand
    return exe


def uak_command(args, exe=None, windows=None, exists=os.path.isfile, here=None):
    """7.1: how the window runs this project's `uak` (the editor's state, deleting history): (the command line, the
    options for subprocess). One place, so that no call forgets the console Python and the flag that keeps console
    windows away on Windows."""
    windows = (os.name == "nt") if windows is None else windows
    uak = os.path.join(here or os.path.dirname(os.path.abspath(__file__)), "uak.py")
    kw = {"stdin": subprocess.DEVNULL}
    if windows:
        kw["creationflags"] = NO_WINDOW
    return [console_python(exe, windows, exists), "-X", "utf8", uak] + list(args), kw


def file_tip(path, f):
    """7.1: what the tooltip of a file's square says: the file's path inside the project, and in words what the
    square shows (changed or only read, and who touched it last). 9.8: a changed file's says that a click shows
    its changes."""
    n = int(f.get("edit") or 0)
    how = ("changed %d times" % n if n > 1 else "changed") if n else "read, not changed"
    who = f.get("label") or role_label(f.get("who"))
    return "%s\n%s, last by %s%s" % (path, how, who,
                                    "\nClick to see what changed and why." if n else "")


# 9.8, the owner: "when you hover over files in the overview window, you can click to see exactly what changed in each
# file along with the description of why it was changed (the same what and why)". `uak hook` keeps what each edit
# changes in AgentKit/.local/changes.jsonl (uak.py, note_changes: one line per edited file, under its action's time);
# a click on a file's square opens them for the task on view (Overlay.open_changes), each with its action's who, what
# and why, the lines taken out red and the lines put in green.
CHANGES = ("changes.1.jsonl", "changes.jsonl")      # the one before first: oldest first
DIFF_DEL, DIFF_ADD = ("#3a1d25", "#ffb4be"), ("#17321f", "#a8ebba")     # (the line's ground, its text)


def read_changes(local, path, t0, t1, session=""):
    """The kept changes of the file `path` (as the files box names it) between the times t0 and t1, oldest first.
    When `session` is given, keeps records for that session (or untagged legacy records). Never raises: a line that
    cannot be read is left out."""
    want = str(path or "").replace("\\", "/")
    want_low = want.lower()
    want_base = want.rsplit("/", 1)[-1].lower()
    want_sess = str(session or "")
    out = []
    for name in CHANGES:
        try:
            with open(os.path.join(local, name), encoding="utf-8", errors="replace") as f:
                for line in f:
                    if want_base and want_base not in line.lower():
                        continue
                    try:
                        doc = json.loads(line)
                        ts = float(doc.get("ts") or 0)
                    except (ValueError, TypeError, AttributeError):
                        continue
                    if not isinstance(doc, dict) or not (t0 <= ts <= t1) or not isinstance(doc.get("lines"), list):
                        continue
                    doc_path = str(doc.get("path") or "").replace("\\", "/")
                    doc_low = doc_path.lower()
                    same_path = (doc_path == want) or (doc_low == want_low) or (
                        "/" not in want and doc_low.rsplit("/", 1)[-1] == want_base)
                    if not same_path:
                        continue
                    doc_sess = str(doc.get("session") or "")
                    if want_sess and doc_sess and doc_sess != want_sess:
                        continue
                    out.append(doc)
        except (OSError, IOError):
            continue
    out.sort(key=lambda d: d.get("ts") or 0)
    return out


def change_blocks(recs, steps):
    """Each kept change with its action's words: [{"ts", "who", "what", "why", "lines", "cut", "note", "added",
    "removed"}]. The action is the task's edit step of the same moment (`uak hook` gives both the same time); a
    change without one (the row fell out of the task's list) says "Editing <file>" and no why."""
    edits = [st for st in steps or [] if len(st) >= 5 and st[2] == "edit"]
    out = []
    for rec in recs:
        ts = float(rec.get("ts") or 0)
        near = [st for st in edits if abs(st[0] - ts) <= 0.06]
        if not near:
            # its own row is not in the list (the same action twice in a row is one row): the why that was current
            # then, from the last row before it
            prior = [st for st in steps or [] if len(st) >= 5 and st[0] <= ts + 0.06]
            if prior:
                name = str(rec.get("path") or "").rsplit("/", 1)[-1]
                near = [(ts, rec.get("who") or prior[-1][1], "edit", "Editing %s" % name, prior[-1][4])]
        who = near[0][1] if near else (rec.get("who") or DIRECTOR)
        name = str(rec.get("path") or "").rsplit("/", 1)[-1]
        lines = [ln for ln in rec.get("lines") or [] if isinstance(ln, list) and len(ln) == 4]
        out.append({"ts": ts, "who": who, "label": str(rec.get("label") or ""),
                    "what": near[0][3] if near else "Editing %s" % name,
                    "why": (near[0][4] if near else "") or "", "lines": lines, "cut": int(rec.get("cut") or 0),
                    "note": str(rec.get("note") or ""),
                    "added": sum(1 for ln in lines if ln[0] == "+"), "removed": sum(1 for ln in lines if ln[0] == "-")})
    return out


def change_line(line):
    """One line of a change as text: (the two line numbers, the sign, the text)."""
    tag, a, b, text = line
    if tag == "@":
        return ("", "", "\u22ef")
    return ("%5s %5s " % (a if a else "", b if b else ""), "+ " if tag == "+" else "- " if tag == "-" else "  ",
            str(text))


class _DarkScroll(object):
    """10.43: thin dark canvas scrollbar (vertical or horizontal) for popup windows so Windows never draws white
    native scrollbars beside dark text."""

    def __init__(self, tk, parent, command, orient="vertical", bg=BG, k=1.0):
        self.tk, self.command, self.orient, self.k = tk, command, orient, k
        self.first, self.last, self.hot, self.drag = 0.0, 1.0, False, None
        thick = max(8, int(round(10 * k)))
        kw = {"width": thick} if orient == "vertical" else {"height": thick}
        self.canvas = tk.Canvas(parent, bg=bg, highlightthickness=0, bd=0, **kw)
        c = self.canvas
        c.bind("<Configure>", lambda e: self.draw())
        c.bind("<Enter>", lambda e: self._lit(True))
        c.bind("<Leave>", lambda e: self._lit(False))
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._move)
        c.bind("<ButtonRelease-1>", lambda e: setattr(self, "drag", None))
        if orient == "vertical":
            c.bind("<MouseWheel>", lambda e: self.command("scroll", -1 if e.delta > 0 else 1, "units"))
            c.bind("<Button-4>", lambda e: self.command("scroll", -1, "units"))
            c.bind("<Button-5>", lambda e: self.command("scroll", 1, "units"))

    def pack(self, **kw):
        self.canvas.pack(**kw)

    def set(self, first, last):
        self.first, self.last = float(first), float(last)
        self.draw()

    def needed(self):
        return self.first > 0.0005 or self.last < 0.9995

    def _box(self):
        c = self.canvas
        span = max(1, c.winfo_height() if self.orient == "vertical" else c.winfo_width())
        pad = 3 * self.k
        room = max(1.0, span - 2 * pad)
        a0, a1 = pad + room * self.first, pad + room * self.last
        if a1 - a0 < 24 * self.k:
            mid = (a0 + a1) / 2.0
            a0, a1 = max(pad, mid - 12 * self.k), min(span - pad, mid + 12 * self.k)
        return a0, a1, room, pad

    def draw(self):
        c = self.canvas
        try:
            c.delete("all")
            cross = max(1, c.winfo_width() if self.orient == "vertical" else c.winfo_height())
        except self.tk.TclError:
            return
        if not self.needed():
            return
        a0, a1, _room, _pad = self._box()
        lw = max(3, int(round((6 if self.hot else 4) * self.k)))
        mid = cross / 2.0
        col = DIM if (self.hot or self.drag is not None) else LINE
        if self.orient == "vertical":
            c.create_line(mid, a0 + lw / 2.0, mid, a1 - lw / 2.0, width=lw, capstyle="round", fill=col)
        else:
            c.create_line(a0 + lw / 2.0, mid, a1 - lw / 2.0, mid, width=lw, capstyle="round", fill=col)

    def _lit(self, on):
        self.hot = on
        self.draw()

    def _press(self, e):
        if not self.needed():
            return
        pos = e.y if self.orient == "vertical" else e.x
        a0, a1, room, pad = self._box()
        if a0 <= pos <= a1:
            self.drag = (pos, self.first)
        else:
            frac = max(0.0, min(1.0, (pos - pad) / room - (self.last - self.first) / 2.0))
            self.command("moveto", frac)
            self.drag = (pos, frac)
        self.draw()

    def _move(self, e):
        if self.drag is None:
            return
        pos = e.y if self.orient == "vertical" else e.x
        _a0, _a1, room, _pad = self._box()
        frac = max(0.0, min(1.0, self.drag[1] + (pos - self.drag[0]) / room))
        self.command("moveto", frac)



TIDY_TITLES = (("notes", "Project notes"), ("memory", "Agent memory"), ("scratch", "Scratch files"),
               ("agentkit_new", "Setup's newer copies (.agentkit-new)"),
               ("custom_rules", "Custom rules"), ("custom_skills", "Custom skills"),
               ("history", "Earlier tasks in this window's history"), ("touched", "The touched-files log"),
               ("open_items", "Open items in the hand-off note"))
CLEANUP_HOW = ("To clean: type /uak-cleanup in Claude Code (in other agents, ask: \"Clean up the notes and "
               "memory\"). You choose what goes, and a copy is kept to undo it. Nothing is cleaned from this window.")


def tidy_summary(doc):
    """7.97: the "Clean up notes and memory..." box: `uak tidy --json` in a few lines (what there is, what was
    found), and how to start the cleanup. Snapshots are left out: `uak backup` keeps the newest by itself."""
    groups = {g.get("key"): g for g in (doc or {}).get("groups") or [] if isinstance(g, dict)}
    lines = []
    for key, title in TIDY_TITLES:
        g = groups.get(key) or {}
        n, found = int(g.get("files") or 0), [str(f) for f in g.get("findings") or []]
        if not n and not found:
            continue
        size = int(g.get("bytes") or 0)
        room = "%d bytes" % size if size < 1024 else "%d KB" % (size // 1024) if size < 1048576 else \
            "%.1f MB" % (size / 1048576.0)
        head = ("%d file%s, %s" % (n, "" if n == 1 else "s", room)) if n else ""
        # the findings without folders and without their reason (the box is small)
        said = [re.sub(r"(?:[A-Za-z]:)?[^\s:]*[\\/]([^\s\\/]+)", r"\1", f.split(": ")[0]).strip() for f in found]
        lines.append("\u2022 %s: %s" % (title, "; ".join([x for x in [head] + said if x])))
    if not lines:
        return "There is nothing to clean up right now.\n\nThe notes, the agents' memory and the scratch folder are fine."
    return "What could be cleaned up (nothing was changed):\n\n%s\n\n%s" % ("\n".join(lines), CLEANUP_HOW)

OLD_HEIGHTS = (348, 424)    # the full view's first height for a width of 440: 6.3 and 6.4, then 6.5 and 6.6
NEW_HEIGHT = 460            # ... and since 6.7, with the box of actions


def taller(w, h):
    """The height for a window an older version saved. One that still had that version's own height for its width
    (never pulled taller or flatter by hand) gets the height today's fuller window needs; any other keeps the
    height its owner gave it."""
    if any(abs(h - w * old / 440.0) <= 3 for old in OLD_HEIGHTS):
        return int(round(w * NEW_HEIGHT / 440.0))
    return h


def ago(seconds):
    if not isinstance(seconds, (int, float)) or not math.isfinite(seconds):
        return ""
    seconds = max(0, int(seconds))
    if seconds < 5:
        return "now"
    if seconds < 60:
        return "%ds" % seconds
    if seconds < 3600:
        return "%dm" % (seconds // 60)
    if seconds < 48 * 3600:
        return "%dh" % (seconds // 3600)
    return "%dd" % (seconds // 86400)


# ------------------------------------------------------------------------------------------------ the report
# The report of a task (and the plan's planned report). 7.8: the Director attaches it to the task with `uak report`
# (the `report` skill), in plain words: "Task: ...", headings, "STATE | PATH | WHY" lines (parse_report_text); never in
# the chat. 6.6 to 7.7 it was drawn in the chat as a visual from an HTML template or written as Markdown text with
# coloured circles (the code keeps "list" in its names from then); the history still shows those. All three are read
# into the same blocks here, in their order: {"t": "meta" | "h" | "step" | "none" | "text", "text"}, {"t": "file", "name", "state" (a key of
# LIST_STATE, or ""), "dot", "path", "desc"}, {"t": "legend"}, {"t": "mistake", "head", "text"}.
class _ListHTML(HTMLParser):
    VOID = ("br", "hr", "img", "input", "meta", "link", "wbr")

    def __init__(self):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.blocks = []
        self.stack = []         # (tag, what it is for, its text so far)
        self.entry = None       # the file or mistake entry being read
        self.loose = []         # text that belongs to no part of the template

    @staticmethod
    def _role(tag, cls):
        if tag in ("style", "script", "title") or "sr-only" in cls:
            return "skip"
        if tag == "div":
            return "legend" if "lg" in cls else "file" if "f" in cls else "mistake" if "m" in cls else ""
        if tag == "p":
            return "meta" if "meta" in cls else "none" if "none" in cls else "mtext" if "md" in cls else \
                "desc" if "d" in cls else ""
        if tag == "span":
            return "mhead" if "mh" in cls else "name" if "nm" in cls else "dot" if "dot" in cls else \
                "path" if "p" in cls else ""
        return "h" if tag in ("h1", "h2", "h3", "h4") else "step" if tag == "li" else ""

    def _flush(self):
        text = " ".join("".join(self.loose).split())
        self.loose = []
        if text:
            self.blocks.append({"t": "text", "text": text})

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            return
        cls = str(dict(attrs).get("class") or "").split()
        role = self._role(tag, cls)
        inside = [r for _t, r, _b in self.stack]
        quiet = "skip" in inside or "legend" in inside
        if role in ("file", "mistake") and not quiet:
            self._flush()
            self.entry = {"t": "file", "name": "", "state": "", "dot": False, "path": "", "desc": ""} \
                if role == "file" else {"t": "mistake", "head": "", "text": ""}
        if self.entry and self.entry["t"] == "file" and not quiet:
            if role == "name":
                self.entry["state"] = next((c for c in cls if c in LIST_STATE), "")
            elif role == "dot":
                self.entry["dot"] = True
        self.stack.append((tag, role, []))

    def handle_data(self, data):
        roles = [r for _t, r, _b in self.stack]
        if "skip" in roles or "legend" in roles:
            return
        for _tag, role, buf in reversed(self.stack):
            if role and role not in ("file", "mistake"):
                buf.append(data)
                return
        if self.entry is None:
            self.loose.append(data)
        elif self.entry["t"] == "file":
            self.entry["desc"] += data
        else:
            self.entry["text"] += data

    def handle_endtag(self, tag):
        if tag in self.VOID or not any(t == tag for t, _r, _b in self.stack):
            return
        while self.stack:
            t, role, buf = self.stack.pop()
            self._close(role, " ".join("".join(buf).split()))
            if t == tag:
                break

    def _close(self, role, text):
        e = self.entry
        if role in ("meta", "h", "none", "step"):
            if text:
                self._flush()
                self.blocks.append({"t": role, "text": text})
        elif role == "legend":
            self._flush()
            self.blocks.append({"t": "legend"})
        elif role in ("name", "path", "desc") and e and e["t"] == "file":
            e[role] = (e[role] + " " + text).strip() if role == "desc" else text
        elif role in ("mhead", "mtext") and e and e["t"] == "mistake":
            e["head" if role == "mhead" else "text"] = text
        elif role in ("file", "mistake"):
            if e is not None and e["t"] == role:
                for key in ("desc", "text"):
                    if key in e:
                        e[key] = " ".join(e[key].split())
                if any(e.get(k) for k in ("name", "path", "desc", "head", "text")):
                    self.blocks.append(e)
                self.entry = None
        elif text and role not in ("skip", "dot"):
            self.loose.append(text + " ")

    def finish(self):
        while self.stack:
            _t, role, buf = self.stack.pop()
            self._close(role, " ".join("".join(buf).split()))
        self._flush()
        return self.blocks


def parse_list_html(code):
    """The blocks of a touched-files visual (the skill's HTML template). Never raises: [] for what it cannot read."""
    reader = _ListHTML()
    try:
        reader.feed(str(code or ""))
        reader.close()
        return reader.finish()
    except Exception:  # noqa: BLE001 - HTML an agent wrote
        return []


_LIST_MARKS = {u"\U0001F7E2": "c", u"\U0001F7E1": "e", u"\U0001F534": "x", u"\U0001F535": "t"}


def _unmark(text):
    return " ".join(re.sub(r"\*\*|`", "", str(text or "")).split())


def parse_list_text(text):
    """The blocks of the touched-files list in its text form (the skill's fallback): coloured circles for what
    happened to a file, the yellow circle with a dot for "checked out", names in bold, paths in backticks."""
    blocks = []
    for raw in str(text or "").replace(u"\ufe0f", "").splitlines():
        line = raw.strip().lstrip(">").strip()
        if not line or set(line) <= set("-_*= "):
            continue
        m = re.match(r"^\*\*Task:\*\*\s*(.*)$", line)
        if m:
            blocks.append({"t": "meta", "text": "Task: " + _unmark(m.group(1))})
            continue
        m = re.match(r"^\*\*([^*]+)\*\*:?$", line) or re.match(r"^#{1,4}\s+(.+)$", line)
        if m:
            blocks.append({"t": "h", "text": m.group(1).strip()})
            continue
        m = re.match(r"^\d+[.)]\s+(.*)$", line)
        if m:
            blocks.append({"t": "step", "text": _unmark(m.group(1))})
            continue
        if "created" in line and "edited" in line and "deleted" in line and "**" not in line:
            blocks.append({"t": "legend"})
            continue
        state, rest = "", re.sub(r"^[-*]\s+", "", line)
        for mark, key in _LIST_MARKS.items():
            if rest.startswith(mark):
                state, rest = key, rest[len(mark):].strip()
                break
        m = re.match(r"^\*\*(.+?)\*\*\s*(.*)$", rest)
        if m:
            name, tail = m.group(1).strip(), m.group(2).strip()
            if name.lower().startswith("mistake"):
                blocks.append({"t": "mistake", "head": name, "text": _unmark(tail.lstrip(":"))})
                continue
            dot = re.match(u"^\U0001F7E1\\s*\u25CF\\s*(.*)$", tail)
            if dot:
                tail = dot.group(1).strip()
            path = re.match(r"^`([^`]*)`\s*(.*)$", tail)
            if path:
                tail = path.group(2).strip()
            blocks.append({"t": "file", "name": name, "state": state, "dot": bool(dot),
                           "path": path.group(1).strip() if path else "", "desc": _unmark(tail.lstrip(":"))})
            continue
        blocks.append({"t": "none" if re.match(r"(?i)^(none\b|impact (run|not run|partial))", line) else "text",
                       "text": _unmark(line)})
    return blocks


# 7.8: the report's plain words for what happened to a file (the planned report: "will create", ...)
_REPORT_STATES = (("creat", "c"), ("edit", "e"), ("delet", "x"), ("remov", "x"), ("touch", "t"))
_REPORT_HEADINGS = ("what i did and why", "what i will do and why", "project files", "helper files",
                    "affected (not changed, checked)", "affected")


def _report_name(path):
    """The name a report shows for a path: the asset's name, or the file's name."""
    base = re.split(r"[\\/]", path.rstrip("/\\"))[-1]
    return base or path


def parse_report_text(text):
    """7.8: the blocks of a report in the `report` skill's plain words: a "Task: ..." line, the headings on lines of
    their own, numbered steps, "STATE | PATH | WHAT AND WHY" lines (STATE: created, edited, deleted or touched, with
    ", checked out"; in the Affected group a status instead), "level N | ..." under Mistakes, and "none" or an impact
    note for an empty group. Markdown an agent added anyway (bold, list marks, backticks) is ignored."""
    blocks, group, files = [], "", False
    for raw in str(text or "").replace(u"\ufe0f", "").splitlines():
        line = _unmark(raw.strip().lstrip(">").strip())
        line = re.sub(r"^[-*\u2022]\s+", "", line).strip()
        if not line or set(line) <= set("-_*= |"):
            continue
        m = re.match(r"(?i)^task:\s*(.*)$", line)
        if m and not blocks:
            blocks.append({"t": "meta", "text": "Task: " + " \u00b7 ".join(
                x.strip() for x in m.group(1).split("|") if x.strip())})
            continue
        low = line.lower().rstrip(":").strip()
        if low.lstrip("#").strip() in _REPORT_HEADINGS:
            heading = line.lstrip("#").strip().rstrip(":").strip()
            group = heading.lower()
            blocks.append({"t": "h", "text": heading})
            continue
        if low in ("mistakes", "mistake"):
            group = "mistakes"
            continue
        m = re.match(r"^\d+[.)]\s+(.*)$", line)
        if m and "|" not in line:
            blocks.append({"t": "step", "text": m.group(1).strip()})
            continue
        if re.match(r"(?i)^(none\b|impact (run|not run|partial))", line):
            blocks.append({"t": "none", "text": line})
            continue
        parts = [x.strip() for x in line.split("|")]
        m = re.match(r"(?i)^(?:mistake\s*[\u00b7:-]?\s*)?level\s*([1-5])\b\s*[:\u00b7-]?\s*(.*)$", parts[0])
        if group == "mistakes" or m:
            level = m.group(1) if m else ""
            rest = " | ".join(([m.group(2)] if m and m.group(2) else []) + parts[1:]).strip(" |")
            blocks.append({"t": "mistake", "head": "Mistake \u00b7 level %s" % level if level else "Mistake",
                           "text": rest or line})
            continue
        if len(parts) >= 2:
            state_words, path, desc = parts[0], parts[1], " | ".join(parts[2:])
            low_state = state_words.lower()
            state = next((key for stem, key in _REPORT_STATES if stem in low_state), "")
            dot = "checked out" in low_state or "check out" in low_state
            if group.startswith("affected"):
                state, dot = "", False
                desc = state_words + (": " + desc if desc else "")
            blocks.append({"t": "file", "name": _report_name(path), "state": state, "dot": dot, "path": path,
                           "desc": desc})
            files = True
            continue
        blocks.append({"t": "text", "text": line})
    if files:
        # the colours' key, after the last group of files (before the mistakes), as the template of 7.7 had it
        at = next((i for i, b in enumerate(blocks) if b["t"] == "mistake"), len(blocks))
        blocks.insert(at, {"t": "legend"})
    return blocks


def parse_list(doc):
    """A report ({"ts", "format": "report" | "html" | "text", "body", "title"}) as {"ts", "title", "blocks"}; None
    when there is nothing to show. 7.8: "report" is the `report` skill's plain words; "html" and "text" are the
    visual and the Markdown of 6.6 to 7.7, in the history."""
    if not isinstance(doc, dict) or not isinstance(doc.get("body"), str):
        return None
    form = doc.get("format")
    if form == "text" and "**" not in doc["body"]:
        form = "report"             # plain words that came as text
    blocks = parse_list_html(doc["body"]) if form == "html" else \
        parse_report_text(doc["body"]) if form == "report" else parse_list_text(doc["body"])
    if not any(b["t"] in ("file", "step", "none", "mistake") for b in blocks):
        return None
    try:
        ts = float(doc.get("ts") or 0)
    except (TypeError, ValueError):
        ts = 0.0
    return {"ts": ts, "title": str(doc.get("title") or ""), "blocks": blocks}


# ------------------------------------------------------------------------------------------------ what is going on
class Feed(object):
    """Everything the window shows, built from the activity lines (dicts) as they come in."""

    def __init__(self, roles=()):
        self.roles = [r for r in roles if r and not is_director(r)]
        self.reset()

    def reset(self):
        self.current = None         # the latest "doing" line
        self.say = None             # the latest "what and why" an agent wrote itself
        self.task = ""              # what the human asked for, or the task's name
        # (ts, who, kind, what, why), newest last. 7.1: `why` is the why of the status line (`uak now ... --why`)
        # that was current for that agent when the action came ("" when there was none): the tooltip of the row
        self.steps = []
        self.step_keys = []         # 10.46: parallel actor key per step (keeps steps 5-tuple & UUID-free)
        self.whys = {}              # 7.1: actor key (None: a line without a name) -> (ts, why) of latest status line
        self.active = {}            # actor key -> ts of the specialists/helpers that are running
        self.worked = set()         # actor keys that did something in this task
        self.ephemeral = {}         # 10.46: actor key -> {"who", "label", "started", "stopped"} (capped at 24)
        self.actor_meta = {}        # 10.46: actor key -> {"who", "label"} for display/color lookup (capped at 64)
        self.static_note = {}       # 10.46: static uak-* role -> custom Role note for hover tooltip
        self.files = {}             # relative path -> {"edit": n, "read": n, "ts": t, "who": who, "label": ...}
        self.build = None           # {"ok": bool, "errors": n, "ts": t}
        self.tests = None           # {"passed": n, "failed": n, "ts": t, "names": the tests that failed}
        self.finished = 0.0         # when the last turn ended
        self.last = 0.0
        self.plan = []              # the agent's own step list: [{"id", "text", "status"}], in its order
        self.plan_options = []      # multiple plan options: [{"label", "title", "recommended", "steps", "report"}]
        self.plan_opt_sel = 0       # index of the currently selected plan option in plan_options
        self.now_by = {}            # actor key -> the latest work line of each specialist/helper running right now
        self.task_started = 0.0     # when the task began (the timer)
        self.list_ts = 0.0          # when an agent sent this task's touched-files list
        self.list_body = None       # (format, body) when the line carries the list itself
        self.list_planned = False   # 7.5: that list is the planned version (the plan's preview of what will change)
        self.list_passed = False    # 7.5: ... handed on from the request before (the plan's, before "go ahead")
        # 7.6: the groups of the history. A task's planning (from its start, with every word on the plan and every
        # new plan) is one group; its work (until the report) another; what is asked after the report a third.
        self.own_start = False      # a `uak start` began a task in this group (the Director starts each task so)
        self.provisional = False    # it began at a request after a group with no work and no report: if it turns
        #                             out to be a word on the plan (a new plan, or no work), it joins that group
        self.cont = 0.0             # when the human's latest words went on with the work of this group
        # (and for the whole session) this agent sends reports: only then does unfinished work wait for its report
        # (an agent whose reports never reach the window would make one group of every request after its first work)
        self.reports_seen = getattr(self, "reports_seen", False)
        self.hint = ""              # the task's first own words, its title when nobody named it
        self.history = []           # the tasks before this one, oldest first: each a Feed that stands still (6.7)
        self.prompts_seen = False   # this agent tells the window when the human asks for something
        self.asked = False          # the task on hand began with the human's request (not with `uak start`)
        self.frozen, self.closed = False, False
        self.session = getattr(self, "session", "")     # the session of the agent program this feed is of (Board)
        self.agent = getattr(self, "agent", "")         # the host agent id (kept across tasks in a session)
        self._last_after = 0.0
        self._last_after_tool = ""
        self.pending = None         # (time, words) of a slash command: a task of its own once work follows
        self.plan_names = {}        # the agent's steps by their number, also the ones no longer shown
        self.plan_prev = []         # 7.98: the unfinished list of the request before (_new_task, _plan_step)
        self.approved_at = 0.0      # 7.99: when the human last said yes to a plan (Board._adopt)
        self.requests = 0           # how many tasks began (the window puts the history away when one does)
        self.waiting = None         # 7.91: the question to the human that is open (_keep_waiting)

    # what belongs to one task; everything else (the roles, the history) goes on from task to task
    PER_TASK = ("current", "say", "task", "steps", "step_keys", "worked", "ephemeral", "actor_meta", "static_note",
                "files", "build", "tests", "finished", "last", "plan", "plan_options", "plan_opt_sel", "task_started",
                "list_ts", "list_body", "list_planned", "list_passed", "hint", "session", "own_start", "provisional",
                "asked")

    def base_role(self, key):
        """Base role id for an actor key (resolves ephemeral instance IDs to their underlying role, never a UUID)."""
        if not key:
            return DIRECTOR
        meta = self.ephemeral.get(key) or self.actor_meta.get(key)
        if isinstance(meta, dict) and meta.get("who"):
            return str(meta["who"])
        return str(key)

    def actor_label(self, key):
        """Human-readable display name for an actor key (prefers short custom label, else role_label of base role)."""
        if not key:
            return "Director"
        meta = self.ephemeral.get(key) or self.actor_meta.get(key)
        if isinstance(meta, dict) and meta.get("label"):
            return str(meta["label"])
        return role_label(self.base_role(key))

    def actor_short(self, key):
        """Compact label for a TEAM badge (1-3 words for ephemeral helpers, role_short for static roles)."""
        if not key:
            return "Director"
        meta = self.ephemeral.get(key) or self.actor_meta.get(key)
        if isinstance(meta, dict) and meta.get("label"):
            return str(meta["label"])
        return role_short(self.base_role(key))

    def _note_actor(self, key, who, label, ephemeral, ts, running=None):
        """Track actor metadata and upsert ephemeral badge state (bounded to prevent unbounded growth)."""
        if key != who or label:
            prev_m = self.actor_meta.get(key) if isinstance(self.actor_meta.get(key), dict) else {}
            self.actor_meta[key] = {"who": who, "label": label or prev_m.get("label") or ""}
            if len(self.actor_meta) > 64:
                drop = next((k for k in self.actor_meta if k not in self.active and k not in self.ephemeral), None)
                if drop is not None:
                    self.actor_meta.pop(drop, None)
        if ephemeral:
            prev = self.ephemeral.get(key) if isinstance(self.ephemeral.get(key), dict) else None
            lbl = label or (prev.get("label") if prev else "") or role_label(who)
            started = prev["started"] if prev else ts
            stopped = 0.0 if running is True else (ts if running is False else (prev["stopped"] if prev else 0.0))
            self.ephemeral[key] = {"who": who, "label": lbl, "started": started, "stopped": stopped}
            while len(self.ephemeral) > 24:
                stopped_keys = [k for k, v in self.ephemeral.items() if k != key and k not in self.active]
                victim = min(stopped_keys, key=lambda k: self.ephemeral[k].get("stopped") or self.ephemeral[k].get("started", 0)) \
                    if stopped_keys else next((k for k in self.ephemeral if k != key), None)
                if victim is None:
                    break
                self.ephemeral.pop(victim, None)

    def _prune_stopped_ephemeral(self):
        """Drop finished ephemeral helpers at the start of a new user turn while keeping still-running ones."""
        for k in [k for k in self.ephemeral if k not in self.active]:
            self.ephemeral.pop(k, None)
            self.worked.discard(k)

    def step_key_list(self):
        """Return step_keys aligned to len(self.steps) (defensive against legacy snapshots)."""
        n = len(self.steps)
        keys = list(getattr(self, "step_keys", ()))
        if len(keys) < n:
            keys.extend(st[1] for st in self.steps[len(keys):])
        elif len(keys) > n:
            keys = keys[-n:]
        return keys

    def snapshot(self):
        """This task as it stands, as a Feed of its own that nothing is added to any more."""
        past = Feed(self.roles)
        for key in self.PER_TASK:
            value = getattr(self, key)
            if key in ("files", "ephemeral", "actor_meta"):
                value = dict((k, dict(v)) for k, v in value.items())
            elif key == "plan":
                value = [dict(x) for x in value]
            elif key == "plan_options":
                value = [dict(x, steps=[dict(s) for s in x.get("steps", ())]) for x in value]
            elif isinstance(value, (list, set, dict)):
                value = type(value)(value)
            setattr(past, key, value)
        past.frozen, past.closed = True, bool(self.finished)
        past.finished = self.finished or self.last
        past.task_started = self.task_started or (self.steps[0][0] if self.steps else past.finished)
        return past

    def has_work(self):
        """7.6: a file was changed, or a build or a test ran, in this group."""
        return bool(self.build or self.tests or any(f["edit"] for f in self.files.values()))

    def reported(self):
        """7.6: this group's report (the finished touched-files list) was sent."""
        return bool(self.list_ts and not self.list_planned)

    def planning(self):
        """7.6: this group sent its own planned report and did no work yet."""
        return bool(self.list_ts and self.list_planned and not self.list_passed) and not self.has_work()

    def phase(self):
        """7.6: "plan" for a group that made a plan and did no work, "work" for one that worked, else ""."""
        return "work" if self.has_work() else "plan" if self.planning() else ""

    def _open_before(self):
        """7.6: the group before this one while it is still open (no work, no report), else None."""
        prev = self.history[-1] if self.history else None
        if prev is None or prev.has_work() or prev.reported() or prev.session != self.session:
            return None
        return prev

    def _join_back(self):
        """7.6: this group was a word on the plan (or before it): it joins the group before as more of its rows. That
        group keeps its request (its name) and its start; the newer plan, report and step list are this one's."""
        prev = self.history.pop()
        rows = [(self.task_started, YOU, "say", self.task, "")] if self.task and self.asked else []
        prev_keys = prev.step_key_list()
        cur_keys = self.step_key_list()
        self.steps = (prev.steps + rows + self.steps)[-STEPS_MAX:]
        self.step_keys = (prev_keys + ([YOU] if rows else []) + cur_keys)[-STEPS_MAX:]
        files = dict((k, dict(v)) for k, v in prev.files.items())
        for path, f in self.files.items():
            g = files.get(path)
            if g is None:
                files[path] = dict(f)
            else:
                g["edit"], g["read"] = g["edit"] + f["edit"], g["read"] + f["read"]
                if f["ts"] >= g["ts"]:
                    g["ts"], g["who"] = f["ts"], f["who"]
                    if f.get("label"):
                        g["label"] = f["label"]
        self.files = files
        self.worked = set(prev.worked) | self.worked
        merged_eph = dict((k, dict(v)) for k, v in getattr(prev, "ephemeral", {}).items())
        merged_eph.update(self.ephemeral)
        self.ephemeral = merged_eph
        merged_meta = dict((k, dict(v)) for k, v in getattr(prev, "actor_meta", {}).items())
        merged_meta.update(self.actor_meta)
        self.actor_meta = merged_meta
        merged_notes = dict(getattr(prev, "static_note", {}))
        merged_notes.update(self.static_note)
        self.static_note = merged_notes
        self.build, self.tests = self.build or prev.build, self.tests or prev.tests
        self.plan = self.plan or [dict(x) for x in prev.plan]
        if not self.plan_options and getattr(prev, "plan_options", None):
            self.plan_options = [dict(x, steps=[dict(s) for s in x.get("steps", ())]) for x in prev.plan_options]
            self.plan_opt_sel = getattr(prev, "plan_opt_sel", 0)
        if not self.list_ts or self.list_passed:
            self.list_ts, self.list_body = prev.list_ts, prev.list_body
            self.list_planned, self.list_passed = prev.list_planned, prev.list_passed
        self.task, self.task_started, self.asked = prev.task, prev.task_started, prev.asked
        self.hint = prev.hint or self.hint
        self.own_start, self.provisional = prev.own_start, prev.provisional

    def _work_begins(self):
        """7.6: the first work of a group that began right after a planning group (or a task the agent began with
        `uak start` and asked about): the work goes by that task's name (the human's words that started it, often
        only "go ahead", become its first row)."""
        prev = self._open_before() if self.provisional else None
        if prev is not None and (prev.planning() or prev.own_start) and self.task:
            self.steps.insert(0, (self.task_started, YOU, "say", self.task, ""))
            self.step_keys = [YOU] + self.step_key_list()[:-1] if len(self.steps) > len(self.step_keys) else \
                [YOU] + list(self.step_keys)
            self.task = prev.title()
        self.provisional = False

    def _work_starts(self, ts):
        """7.7: work comes in (a file changed, a build or a test): the first work of a group that began right after a
        plan becomes the work (_work_begins); in a group that made a plan and did no work yet the plan is done, and
        the work is a group of its own from here (_plan_done)."""
        if self.provisional:
            self._work_begins()
        if self.planning():                 # 7.8: also a request's own plan right after an open question
            self._plan_done(ts)

    def _plan_done(self, ts):
        """7.7: work in the group of a plan, with no request between (the agent went on at once, or an agent that does
        not tell the window about requests: Antigravity, the agents without hook lines). The planning group ends after
        its newest plan; the work goes on as a group by the plan's name, with its planned report and its step list.
        Rows that came after the plan go with the work."""
        cut = self.list_ts
        for st in sorted(self.steps):
            # 7.9: the questions right after the plan (Claude Code's plan mode: "Waiting for you to approve the
            # plan") stay with the plan
            if st[0] > cut and st[2] == "wait" and st[1] == DIRECTOR:
                cut = st[0]
            elif st[0] > cut:
                break
        pairs = list(zip(self.steps, self.step_key_list()))
        moved_pairs = [(st, k) for st, k in pairs if st[0] > cut]
        kept_pairs = [(st, k) for st, k in pairs if st[0] <= cut]
        moved = [st for st, _k in moved_pairs]
        moved_keys = [k for _st, k in moved_pairs]
        files = dict((k, dict(v)) for k, v in self.files.items() if v["ts"] > cut)
        self.steps = [st for st, _k in kept_pairs]
        self.step_keys = [k for _st, k in kept_pairs]
        self.files = dict((k, v) for k, v in self.files.items() if v["ts"] <= cut)
        if not self.finished:
            self.finished = max([cut] + [st[0] for st in self.steps])
        title, plan, say, whys, current = self.title(), [dict(x) for x in self.plan], self.say, self.whys, self.current
        eph_keep = dict((k, dict(v)) for k, v in self.ephemeral.items() if k in moved_keys or k in self.active)
        meta_keep = dict((k, dict(v)) for k, v in self.actor_meta.items() if k in moved_keys or k in self.active)
        self._new_task()                # the plan's group goes to the history; its planned report goes on
        self.task, self.task_started = title, moved[0][0] if moved else ts
        self.steps, self.step_keys, self.files, self.plan, self.say, self.whys = \
            moved, moved_keys, files, plan, say, dict(whys)
        self.worked = set(k for st, k in moved_pairs if st[1] != YOU) | set(self.active)
        self.ephemeral.update(eph_keep)
        self.actor_meta.update(meta_keep)
        self.current, self.finished = current, 0.0

    def _goes_on(self, ts):
        """7.7: for an agent that does not tell the window about requests, the end of a turn is all there is. The next
        turn is more of the same group while that group waits for a word (it made a plan and did no work, or the
        agent began it with `uak start` and did nothing yet) or its work has no report yet (an agent that sends
        reports); else it begins the next group. Not after a long pause (WORK_GAP)."""
        if ts - self.finished >= WORK_GAP or self.reported():
            return False
        if self.planning() or (self.own_start and not self.has_work()):
            return True
        return self.reports_seen and self.has_work()

    def _split_at(self, ts0):
        """7.6: the human's words at ts0 went on with the work, but the agent began a new task with them (`uak
        start`): the group ends before them, and they begin the next group with what came after."""
        pairs = list(zip(self.steps, self.step_key_list()))
        moved_pairs = [(st, k) for st, k in pairs if st[0] >= ts0]
        kept_pairs = [(st, k) for st, k in pairs if st[0] < ts0]
        words = moved_pairs[0][0][3] if moved_pairs and moved_pairs[0][0][1] == YOU else ""
        if words:
            moved_pairs = moved_pairs[1:]
        files = dict((k, dict(v)) for k, v in self.files.items() if v["ts"] >= ts0)
        self.steps = [st for st, _k in kept_pairs]
        self.step_keys = [k for _st, k in kept_pairs]
        current = self.current
        self._new_task()
        self.task, self.task_started, self.asked, self.current = words, ts0, True, current
        self.steps = [st for st, _k in moved_pairs]
        self.step_keys = [k for _st, k in moved_pairs]
        self.files = files
        self.finished = 0.0

    def title(self):
        """What the task is called: the request, else the agent's first own words, else its first action."""
        return self.task or self.hint or (self.steps[0][3] if self.steps else "")

    def key(self):
        """What tells this task from every other: its session and the moment it began."""
        return (self.session, self.task_started)

    def facts(self):
        """The task in a few numbers and words, for the page of tasks and for the history's index."""
        return {"s": self.session, "t0": self.task_started or (self.steps[0][0] if self.steps else self.last),
                "t1": self.finished or self.last, "closed": bool(self.finished) if not self.frozen else self.closed,
                "title": self.title(), "n": len(self.steps),
                "ch": sum(1 for x in self.files.values() if x["edit"]),
                "tests": bool(self.tests.get("ok")) if self.tests else None,
                "list": bool(self.list_ts and (self.list_body or self.plan_options)), "ph": self.phase()}

    def news(self):
        """When the task last gave a sign of life."""
        return max(self.current["ts"] if self.current else 0.0, self.say["ts"] if self.say else 0.0)

    def running_limit(self):
        return QUIET_AFTER_PERSISTENT if getattr(self, "agent", "") in INTERRUPT_AGENTS else QUIET_AFTER_LONG

    def quiet_limit(self):
        cur = self.current
        if cur and cur["kind"] == "wait":
            return QUIET_AFTER_WAIT    # a question to the human can wait while the human is away
        if getattr(self, "agent", "") in INTERRUPT_AGENTS:
            return QUIET_AFTER_PERSISTENT
        if (cur and cur["kind"] in LONG_KINDS) or self.active:
            return QUIET_AFTER_LONG
        return QUIET_AFTER

    def quiet(self, now):
        """True when the agent has been silent for longer than its kind of work explains, and no end of a turn was
        seen: it was interrupted, it stopped with an error, or its program does not say when it is done."""
        cur = self.current
        if self.frozen or self.finished or not (cur or self.say):
            return False
        return now - self.news() > self.quiet_limit()

    def until(self, now):
        """Where the task's timer stands: at the end of the turn, at the last news when the agent went quiet, else
        at now."""
        cur = self.current
        if self.finished and (not cur or self.finished >= cur["ts"]):
            return self.finished
        return self.news() if self.quiet(now) else now

    def working(self, now):
        """True while the task is being worked on, as far as the window can tell."""
        return bool(self.task or self.steps or self.current or self.active) and not self.finished and not self.quiet(now)

    def elsewhere(self):
        return []                   # one feed is one session (Board has more)

    def asks(self, now):
        """7.1: the question this session waits with for the human's yes, in words; "" when it does not wait (it
        was answered, the turn ended, or it has been silent for so long that it reads as no news)."""
        cur = self.current
        if self.frozen or not cur or cur["kind"] != "wait" or not self.working(now):
            return ""
        return cur.get("detail") or cur["what"]

    def waiting(self, now=None):
        return []                   # one feed is one session (Board has more)

    def why_for(self, who, ts, key=None):
        """7.1: the why an action of `who` at `ts` belongs to: the why of that agent's own latest status line in
        this task. A line without a name is the Director's, and a specialist's when it came no more than 30
        seconds before the action (the headline reads it the same way, see view). "" when there is none."""
        own = (self.whys.get(key) if key else None) or self.whys.get(who)
        anon = self.whys.get(None)
        if anon and (who == DIRECTOR or ts - anon[0] <= 30) and (not own or anon[0] >= own[0]):
            own = anon
        return own[1] if own else ""

    def add(self, e):
        if not isinstance(e, dict):
            return
        kind = str(e.get("kind") or "")
        ts = _safe_ts(e.get("ts"))
        who = str(e.get("who") or DIRECTOR).strip()
        if is_director(who):
            who = DIRECTOR
        aid = str(e.get("id") or "").strip()[:64]
        label = str(e.get("label") or "").strip()[:40]
        explicit_eph = bool(e.get("ephemeral"))
        is_static = who != DIRECTOR and (who in self.roles or who.lower().startswith("uak-"))
        ephemeral = bool(who != DIRECTOR and (explicit_eph or (aid and aid in self.ephemeral) or not is_static))
        actor_key = (aid or who) if ephemeral else who
        self.last = max(self.last, ts)
        if isinstance(e.get("agent"), str) and e["agent"].strip():
            self.agent = e["agent"].strip().lower()
        if e.get("agent") in REPORTING_AGENTS:
            self.reports_seen = True        # 7.6: its work ends with a report, also before the first one is seen
        if kind == "session":
            self._prune_stopped_ephemeral()
            return
        if kind in ("prompt", "start"):
            text = str(e.get("what") or "").strip()
            self.prompts_seen = self.prompts_seen or kind == "prompt"
            if kind == "start" and not self.finished and (self.asked or self.cont):
                # `uak start` inside the request the human just made: the same task, in the human's words. 7.6: when
                # those words went on with unfinished work, the agent began a new task with them: a group of its own
                # (7.7: also in a work group that began after a plan without a request between)
                if self.cont and self.cont > self.task_started and self.has_work():
                    self._split_at(self.cont)
                self.own_start = True
                return
            if kind == "prompt" and e.get("soft"):
                # a slash command. It is a task of its own once work follows; many do none (/clear, /model). While
                # a task is being worked on it is a word to that task.
                self.pending = (ts, text) if (self.finished or not self.current or ts - self.news() > 60) else None
                return
            self.pending = None
            if kind == "prompt":
                self.waiting = None     # 7.91: the human typed: no question waits any more
            # 7.6: the groups of the history (not every request is a group of its own any more): words on a plan join
            # the planning (_join_back), words during the work join the work until its report; what comes after the
            # report, and a new task, begin a group
            if kind == "prompt" and (self.task or self.steps):
                if self.provisional and not self.own_start and not self.has_work() and not self.reported():
                    prev = self._open_before()
                    if prev is not None and (prev.planning() or prev.own_start):
                        self._join_back()   # the request before was a word on the plan, or on the task before it
                if self.reports_seen and self.has_work() and not self.reported() and \
                        ts - max(self.news(), self.finished) < WORK_GAP:
                    self._prune_stopped_ephemeral()
                    self.steps.append((ts, YOU, "say", text, ""))
                    self.step_keys.append(YOU)
                    del self.steps[:-STEPS_MAX]
                    del self.step_keys[:-STEPS_MAX]
                    self.cont, self.finished = ts, 0.0
                    self.current = {"ts": ts, "who": DIRECTOR, "key": DIRECTOR, "kind": "think",
                                    "what": "Reading your request", "detail": "", "first": True}
                    return
            leaving_open = bool(self.task or self.steps) and not self.has_work() and not self.reported()
            self._new_task()
            self.provisional = leaving_open and kind == "prompt"
            self.own_start = kind == "start"
            self.task, self.task_started, self.asked = text, ts, kind == "prompt"
            self.finished = 0.0
            self.current = {"ts": ts, "who": DIRECTOR, "key": DIRECTOR, "kind": "think",
                            "what": "Reading your request", "detail": "", "first": True}
            return
        if kind == "say":
            self._next_turn(ts)
            if ephemeral:
                self._note_actor(actor_key, who, label, True, ts, running=True)
                self.active[actor_key] = ts
            elif is_static and label:
                self.static_note[who] = label
            has_who = who != DIRECTOR
            self.say = {"ts": ts, "who": who if has_who else None,
                        "key": actor_key if (has_who or aid) else None,
                        "what": str(e.get("what") or ""), "why": str(e.get("why") or "")}
            self.hint = self.hint or self.say["what"]
            self.finished = 0.0
            self.task_started = self.task_started or ts
            self.worked.add(actor_key)
            if is_static and not ephemeral and who not in self.roles:
                self.roles.append(who)
            # 7.1: every action of this agent from here to its next status line belongs to this line's why
            self.whys[actor_key if (has_who or aid) else None] = (ts, self.say["why"])
            # the agent's own words are a row of the task's history too (6.8): in an agent without hook lines they
            # are all there is
            last_k = self.step_keys[-1] if self.step_keys else (self.steps[-1][1] if self.steps else "")
            if self.say["what"] and (not self.steps or self.steps[-1][1:4] != (who, "say", self.say["what"]) or
                                     last_k != actor_key):
                self.steps.append((ts, who, "say", self.say["what"], self.say["why"]))
                self.step_keys.append(actor_key)
                del self.steps[:-STEPS_MAX]
                del self.step_keys[:-STEPS_MAX]
            elif self.say["what"] and self.say["why"]:
                self.steps[-1] = self.steps[-1][:4] + (self.say["why"],)       # the same words again, with a why
            return
        if kind == "sub-start":
            self.finished = 0.0
            # Parallel same-role promotion: move single-instance static slot into per-instance ephemeral entry
            if ephemeral and aid and who in self.active and who != actor_key:
                prev_ts = self.active.pop(who)
                prev_now = self.now_by.pop(who, None)
                if prev_now is not None:
                    self.now_by[actor_key] = prev_now
                self._note_actor(actor_key, who, label, True, prev_ts, running=True)
            else:
                self._note_actor(actor_key, who, label, ephemeral, ts, running=True)
            self.active[actor_key] = ts
            self.worked.add(actor_key)
            if is_static and not ephemeral:
                if who not in self.roles:
                    self.roles.append(who)
                if label:
                    self.static_note[who] = label
            return
        if kind == "sub-stop":
            stop_key = aid if (aid and (aid in self.ephemeral or aid in self.active)) else actor_key
            self.active.pop(stop_key, None)
            self.now_by.pop(stop_key, None)
            if stop_key in self.ephemeral:
                self.ephemeral[stop_key]["stopped"] = ts
            elif ephemeral and stop_key != DIRECTOR:
                self._note_actor(stop_key, who, label, True, ts, running=False)
            return
        if kind == "sub-stop-all":
            for k in list(self.active):
                if k in self.ephemeral:
                    self.ephemeral[k]["stopped"] = ts
            self.active.clear()
            self.now_by.clear()
            return
        if kind in ("list", "report"):  # the report of this task (7.5: or the planned report). 7.8: "report",
            # attached with `uak report`; "list" until 7.7, copied from the chat
            self.reports_seen = True
            if e.get("mark") and self.list_body and bool(e.get("planned")) == self.list_planned and \
                    not self.list_passed:
                return              # 7.7: `uak touched --for ...` after the report itself: the report is here
            self.list_ts = ts
            self.list_planned, self.list_passed = bool(e.get("planned")), False
            self.list_body = None       # a line without the report itself: the window reads the newest from LIST_FILE
            for form in ("report", "html", "text"):
                if isinstance(e.get(form), str) and e[form].strip():
                    self.list_body = (form, e[form])
                    break
            if self.list_planned:
                if isinstance(e.get("plan_options"), list) and e["plan_options"]:
                    self._set_plan_options(e["plan_options"], who)
                    sel_opt = self.active_plan_option()
                    if sel_opt and sel_opt.get("report"):
                        self.list_body = ("report", sel_opt["report"])
                elif isinstance(e.get("option"), str) and e["option"].strip():
                    self._merge_plan_option(
                        e["option"].strip(), str(e.get("option_title") or e["option"]).strip(),
                        bool(e.get("recommended")), e.get("steps"),
                        e.get("report") if isinstance(e.get("report"), str) else "", who)
                    sel_opt = self.active_plan_option()
                    if sel_opt and sel_opt.get("report"):
                        self.list_body = ("report", sel_opt["report"])
                else:
                    self.plan_options, self.plan_opt_sel = [], 0
                    self._report_steps(e.get("steps"), who)     # 7.99
            else:
                self.plan_options, self.plan_opt_sel = [], 0
            # 7.6: a new plan made at a word on the plan: it joins the planning group (the newest plan is its plan)
            prev = self._open_before() if self.list_planned and self.provisional else None
            if prev is not None and not self.own_start and not self.has_work() and (prev.planning() or prev.own_start):
                self._join_back()
            return
        if kind == "carry":         # 7.99: the plan as it was at the end of the log before (Feed._carry)
            self._carry(e, ts)
            return
        if kind == "approved":      # 7.99: the human said yes to the plan; the line carries its steps
            self.approved_at = ts
            if isinstance(e.get("plan_options"), list) and e["plan_options"]:
                self._set_plan_options(e["plan_options"], who)
            elif isinstance(e.get("todos"), list):
                self.plan_options, self.plan_opt_sel = [], 0
                self._todos(e, who)
            return
        if kind == "task":          # one step of the agent's own list was added or changed its state
            self._plan_step(str(e.get("id") or ""), str(e.get("op") or ""), str(e.get("text") or ""),
                            str(e.get("status") or ""), who)
            return
        if kind == "result":
            def num(key):
                try:
                    return int(e.get(key) or 0)
                except (TypeError, ValueError):
                    return 0
            self._work_starts(ts)
            if e.get("of") == "build":
                self.build = {"ok": bool(e.get("ok")), "errors": num("errors"), "ts": ts}
            elif e.get("of") == "test":
                failed = num("failed")
                names = e.get("names") if isinstance(e.get("names"), list) else []
                self.tests = {"passed": num("passed"), "failed": failed, "ts": ts,
                              "ok": bool(e.get("ok", not failed)) and not failed,
                              "names": [str(n) for n in names if isinstance(n, str) and n.strip()][:6]}
            return
        if kind == "after":         # the call that was asked about has run: the question is answered
            w = getattr(self, "waiting", None)
            if w and (aid or e.get("who")):
                if (w.get("key") or w.get("who")) != actor_key:
                    return          # another subagent finished a tool; keep this wait open
            self._last_after = max(getattr(self, "_last_after", 0.0), ts)
            self._last_after_tool = str(e.get("tool") or "")
            self.waiting = None
            if self.current and self.current["kind"] == "wait":
                self.current = dict(self.current, kind="think", what="Carrying on", detail="", ts=ts)
            return
        if kind in ("stop", "done"):
            self.waiting = None
            self.finished = ts
            self.pending = None
            for k in list(self.ephemeral):
                if not self.ephemeral[k].get("stopped"):
                    self.ephemeral[k]["stopped"] = ts
            self.active.clear()
            self.now_by.clear()
            return
        if kind == "idle":
            self.waiting = None
            self.finished = self.finished or ts
            self.pending = None
            return
        if kind not in DOING:
            return
        if kind == "wait" and e.get("async_wait"):
            if self.finished:
                return
            last_after = getattr(self, "_last_after", 0.0)
            after_tool = getattr(self, "_last_after_tool", "")
            ev_tool = str(e.get("tool") or "")
            if last_after and ts <= last_after + WAIT_GRACE and (not ev_tool or not after_tool or ev_tool == after_tool):
                return
        self._next_turn(ts)
        if _edits_in(e, kind):
            self._work_starts(ts)       # 7.7: before the row: the plan's group may end here
        self.finished = 0.0
        self.task_started = self.task_started or ts     # 6.9: a task no line announced began with its first action
        if ephemeral:
            # Also re-activates a previously stopped subagent if woken directly by the user
            self._note_actor(actor_key, who, label, True, ts, running=True)
            self.active[actor_key] = ts
        elif is_static and label:
            self.static_note[who] = label
        what = str(e.get("what") or KIND_WORDS.get(kind, kind))
        self.current = {"ts": ts, "who": who, "key": actor_key, "kind": kind, "what": what,
                        "detail": str(e.get("detail") or ""), "target": str(e.get("target") or "")}
        self._keep_waiting(e, kind, who, ts, actor_key)
        self.worked.add(actor_key)
        why = self.why_for(who, ts, key=actor_key)
        if actor_key != DIRECTOR:
            self.now_by[actor_key] = {"ts": ts, "who": who, "kind": kind, "what": what, "why": why}
        if isinstance(e.get("plan_options"), list) and e["plan_options"]:
            self._set_plan_options(e["plan_options"], who)
        elif isinstance(e.get("todos"), list):        # the whole list at once (TodoWrite)
            self._todos(e, who)
        if is_static and not ephemeral and who not in self.roles:
            self.roles.append(who)
        if kind == "delegate" and e.get("target"):
            target = str(e["target"])
            if target not in self.roles and not is_director(target) and target.lower().startswith("uak-"):
                self.roles.append(target)
        last_k = self.step_keys[-1] if self.step_keys else (self.steps[-1][1] if self.steps else "")
        if not self.steps or self.steps[-1][1:4] != (who, kind, what) or last_k != actor_key:
            self.steps.append((ts, who, kind, what, why))
            self.step_keys.append(actor_key)
            del self.steps[:-STEPS_MAX]
            del self.step_keys[:-STEPS_MAX]
        files = e.get("files")
        for item in files if isinstance(files, (list, tuple)) else []:
            if isinstance(item, str):
                item = {"path": item}
            if not isinstance(item, dict):
                continue            # a broken line: no file to show
            path = str(item.get("path") or "").replace("\\", "/")
            if not path:
                continue
            mode = "edit" if (item.get("mode") or ("edit" if kind == "edit" else "read")) == "edit" else "read"
            f = self.files.setdefault(path, {"edit": 0, "read": 0, "ts": ts, "who": who})
            f[mode] += 1
            f["ts"], f["who"] = ts, who
            if label:
                f["label"] = label
            elif ephemeral:
                f["label"] = self.actor_label(actor_key)
            else:
                f.pop("label", None)

    def _keep_waiting(self, e, kind, who, ts, actor_key=None):
        """7.91: a question to the human stays the headline until it is over: the agent that asked does something
        else (another tool, or the same one later than WAIT_GRACE), the call it asked about has run ("after"), the
        turn ends or a new request comes. The work of other agents meanwhile goes into the actions, not over it."""
        key = actor_key or who
        tool = str(e.get("tool") or "")
        if kind == "wait":
            self.waiting = {"ts": ts, "who": who, "key": key, "tool": tool, "what": self.current["what"],
                            "detail": self.current["detail"]}
            return
        w = getattr(self, "waiting", None)
        if not w:
            return
        if key == (w.get("key") or w["who"]) and ((tool and w["tool"] and tool != w["tool"]) or ts - w["ts"] > WAIT_GRACE):
            self.waiting = None
            return
        self.current = {"ts": w["ts"], "who": w["who"], "key": w.get("key") or w["who"], "kind": "wait",
                        "what": w["what"], "detail": w["detail"], "target": ""}

    def _next_turn(self, ts):
        """Work after a turn has ended. An agent that tells the window about each request (Claude Code) starts its
        tasks there, and this is the same task going on. For the others the end of a turn is all there is: what
        comes after it is the next task."""
        if self.pending:            # the slash command the human typed is at work: its task begins here
            when, words = self.pending
            self._new_task()
            self.task, self.task_started, self.asked, self.current = words, when, True, None
            self.finished = 0.0
            return
        if self.finished and not self.prompts_seen and (self.steps or self.task) and ts >= self.finished:
            if self._goes_on(ts):
                self.finished = 0.0     # 7.7: the plan waits for its word, or the work for its report
                return
            self._new_task()
            self.task, self.task_started, self.current = "", ts, None
            self.finished = 0.0

    def _new_task(self):
        # 7.5: a plan's preview (the planned list) goes on to the next request, once: the human's "go ahead" is a
        # request of its own, and the work it starts is what the preview is about. Its own list replaces it. 7.6:
        # not from a group that did the work already: the plan was that group's
        keep = self.list_planned and self.list_ts and not self.list_passed and not self.has_work()
        if self.steps or self.task:         # the task that ends here goes to the history, whole (with its ephemeral team)
            self.history.append(self.snapshot())
            del self.history[:-HISTORY_MAX]
        self.steps, self.step_keys, self.files, self.build, self.tests, self.say = [], [], {}, None, None, None
        # 10.46: keep only still-running background subagents across the new prompt boundary
        self.ephemeral = dict((k, dict(v)) for k, v in self.ephemeral.items() if k in self.active)
        self.actor_meta = dict((k, dict(v)) for k, v in self.actor_meta.items() if k in self.active)
        self.static_note = dict((k, v) for k, v in self.static_note.items() if k in self.active)
        self.worked = set(self.active)
        self.now_by = dict((k, v) for k, v in self.now_by.items() if k in self.active)
        self.whys = {}                      # 7.1: a status line's why counts for its own task only
        if keep:
            self.list_passed = True
        else:
            self.list_ts, self.list_body, self.list_planned, self.list_passed = 0.0, None, False, False
        self.hint, self.asked, self.pending = "", False, None
        self.waiting = None
        self.own_start, self.provisional, self.cont = False, False, 0.0
        self.requests += 1
        # 6.8: the plan belongs to the request it was made in (the owner's rule): the next request starts without
        # it. 7.98 (the owner: "the plan dropdown doesnt always show the plan"): an unfinished list is kept aside
        # (plan_prev), and when the agent goes on with one of its steps the whole list comes back (_plan_step).
        # Claude Code keeps its list (TaskCreate) from message to message and sends only the changes after that,
        # so until 7.97 the box showed the one step the agent touched. The plan's own steps go on with its planned
        # report to the request that answers it ("go ahead": the same task, 7.6), until the agent makes its list.
        carry = keep or (self._borrowed() and not self.has_work())
        unfinished = [dict(p) for p in self.plan] if any(p.get("status") != "completed" for p in self.plan) else []
        # 7.99: a list put aside before stays aside while no newer list came (a carry line, a request without a list)
        self.plan_prev = [] if carry else (unfinished or ([] if self.plan else self.plan_prev))
        self.plan = [dict(p) for p in self.plan if p.get("src") in BORROWED] if carry else []
        if carry:
            self.plan_options = [dict(o, steps=[dict(s) for s in o.get("steps", ())]) for o in self.plan_options]
        else:
            self.plan_options, self.plan_opt_sel = [], 0

    def _borrowed(self):
        """7.99: the PLAN box holds steps the agent did not make itself: the plan's (ExitPlanMode) or the planned
        report's. The agent's own list takes their place; a helper's never does."""
        return bool(self.plan) and all(p.get("src") in BORROWED for p in self.plan)

    def _norm_plan_options(self, raw_opts):
        out = []
        for idx, o in enumerate(raw_opts[:8]):
            if not isinstance(o, dict):
                continue
            label = str(o.get("label") or ("Option %d" % (idx + 1))).strip()[:24]
            title = str(o.get("title") or label).strip()[:120]
            raw_steps = o.get("steps") if isinstance(o.get("steps"), list) else []
            steps = []
            for si, st in enumerate(raw_steps[:40]):
                if isinstance(st, dict):
                    txt = str(st.get("text") or "").strip()
                    status = str(st.get("status") or "pending")
                else:
                    txt = str(st or "").strip()
                    status = "pending"
                if txt:
                    steps.append({"id": "opt%d_%d" % (idx, si), "text": txt, "status": status, "src": "plan"})
            rep = o.get("report") if isinstance(o.get("report"), str) and o["report"].strip() else (
                o.get("body") if isinstance(o.get("body"), str) and o["body"].strip() else "")
            if steps or rep:
                out.append({"label": label, "title": title, "recommended": bool(o.get("recommended")),
                            "steps": steps, "report": rep})
        return out

    def _sync_plan_from_option(self, who=DIRECTOR):
        if who != DIRECTOR or not self.plan_options:
            return
        if self.plan and not self._borrowed():
            return
        sel = max(0, min(len(self.plan_options) - 1, int(self.plan_opt_sel)))
        self.plan_opt_sel = sel
        steps = self.plan_options[sel].get("steps") or []
        if steps:
            self.plan = [dict(s) for s in steps]

    def _set_plan_options(self, raw_opts, who=DIRECTOR):
        if who != DIRECTOR:
            return
        prev_label = ""
        if self.plan_options and 0 <= self.plan_opt_sel < len(self.plan_options):
            prev_label = str(self.plan_options[self.plan_opt_sel].get("label") or "").lower()
        prev_reports = dict((str(o.get("label") or "").lower(), o.get("report") or "") for o in self.plan_options)
        norm = self._norm_plan_options(raw_opts)
        if not norm:
            return
        # Keep existing option report bodies when a lightweight tool event updates only option steps/titles.
        for o in norm:
            if not o["report"] and prev_reports.get(o["label"].lower()):
                o["report"] = prev_reports[o["label"].lower()]
        self.plan_options = norm
        keep_i = next((i for i, o in enumerate(norm) if o["label"].lower() == prev_label), None)
        if keep_i is not None:
            self.plan_opt_sel = keep_i
        else:
            rec_i = next((i for i, o in enumerate(norm) if o.get("recommended")), 0)
            self.plan_opt_sel = rec_i
        self._sync_plan_from_option(who)

    def _merge_plan_option(self, label, title, recommended, raw_steps, report, who=DIRECTOR):
        if who != DIRECTOR or not label:
            return
        item_list = self._norm_plan_options([{"label": label, "title": title or label, "recommended": recommended,
                                              "steps": raw_steps or [], "report": report or ""}])
        if not item_list:
            return
        entry = item_list[0]
        opts = [dict(o, steps=[dict(s) for s in o.get("steps", ())]) for o in self.plan_options]
        idx = next((i for i, o in enumerate(opts) if o["label"].lower() == entry["label"].lower()), None)
        if idx is not None:
            if not entry["report"] and opts[idx].get("report"):
                entry["report"] = opts[idx]["report"]
            opts[idx] = entry
        elif len(opts) < 8:
            opts.append(entry)
        else:
            opts[-1] = entry
        self.plan_options = opts
        if len(opts) == 1:
            self.plan_opt_sel = 0
        elif entry.get("recommended") and not any(o.get("recommended") for i, o in enumerate(opts)
                                                  if i != (idx if idx is not None else len(opts) - 1)):
            self.plan_opt_sel = idx if idx is not None else len(opts) - 1
        self.plan_opt_sel = max(0, min(len(opts) - 1, self.plan_opt_sel))
        self._sync_plan_from_option(who)

    def active_plan_options(self):
        """Return multiple plan options for the PLAN box only while the plan is still draft/borrowed (2+ options)."""
        opts = getattr(self, "plan_options", None) or []
        if len(opts) < 2:
            return []
        if self.plan and not self._borrowed():
            return []
        return opts

    def active_plan_option(self):
        opts = getattr(self, "plan_options", None) or []
        if not opts:
            return None
        sel = max(0, min(len(opts) - 1, int(getattr(self, "plan_opt_sel", 0))))
        return opts[sel]

    def select_plan_option(self, index):
        opts = getattr(self, "plan_options", None) or []
        if not opts:
            return
        sel = max(0, min(len(opts) - 1, int(index)))
        self.plan_opt_sel = sel
        opt = opts[sel]
        if opt.get("report"):
            self.list_body = ("report", opt["report"])
        if not self.plan or self._borrowed():
            steps = opt.get("steps") or []
            self.plan = [dict(s) for s in steps]

    def _report_steps(self, steps, who):
        """7.99: the planned report's steps in the PLAN box when it is empty or holds borrowed steps (an agent
        that makes no step list: Claude Code's step tools are off by default on newer models)."""
        steps = [str(x).strip() for x in (steps if isinstance(steps, list) else []) if str(x).strip()]
        if steps and who == DIRECTOR and (not self.plan or self._borrowed()):
            self.plan = [{"id": "r%d" % i, "text": x, "status": "pending", "src": "report"}
                         for i, x in enumerate(steps[:40])]

    def _carry(self, e, ts):
        """7.99: a "carry" line (`uak` wrote it at the top of a new log when the old one moved into the history): the
        session's plan as it was. Before a new request (begins) the agent's unfinished list waits aside (plan_prev:
        the 6.8 rule, the next request starts without it) and a plan that waits for its "go ahead" stays with its
        planned report; in the middle of a task the list shows at once."""
        def rows(key):
            return [dict(id=str(x.get("id") or ""), text=str(x.get("text") or ""),
                         status=str(x.get("status") or "pending"))
                    for x in (e.get(key) if isinstance(e.get(key), list) else []) if isinstance(x, dict) and
                    str(x.get("text") or "").strip()]
        if isinstance(e.get("names"), dict):
            self.plan_names.update((str(k), str(v)) for k, v in e["names"].items())
        tasks, plan = rows("tasks"), rows("plan")
        for p in plan:
            p["src"] = "plan"
        unfinished = tasks if any(p["status"] != "completed" for p in tasks) else []
        planned = e.get("planned") if isinstance(e.get("planned"), dict) else None
        if planned:
            try:
                self.list_ts = float(planned.get("ts") or ts)
            except (TypeError, ValueError):
                self.list_ts = ts
            self.list_planned, self.list_passed = True, False
            body = planned.get("report")
            self.list_body = ("report", body) if isinstance(body, str) and body.strip() else None
            if isinstance(planned.get("plan_options"), list) and planned["plan_options"]:
                self._set_plan_options(planned["plan_options"], DIRECTOR)
                sel_opt = self.active_plan_option()
                if sel_opt and sel_opt.get("report"):
                    self.list_body = ("report", sel_opt["report"])
        if e.get("begins"):
            self.plan_prev = unfinished
            if plan:
                self.plan = plan
            elif planned and not unfinished and not self.plan:
                self._report_steps(planned.get("steps"), DIRECTOR)
        else:
            self.plan = unfinished or plan or self.plan
            if not self.plan and planned:
                self._report_steps(planned.get("steps"), DIRECTOR)

    def _todos(self, e, who):
        """The agent's whole step list at once (TodoWrite and the other agents' list tools; the plan's steps).
        7.98: a specialist's own list does not take the place of the Director's list or of the plan's steps (it
        made the plan vanish while a helper worked); Cursor's merge changes only the steps it names."""
        new = [{"id": str(t.get("id") if t.get("id") not in (None, "") else i), "text": str(t.get("text") or ""),
                "status": str(t.get("status") or "pending"), "by": who}
               for i, t in enumerate(e["todos"]) if isinstance(t, dict) and str(t.get("text") or "").strip()]
        if not new:
            return
        if who != DIRECTOR and any(p.get("by", DIRECTOR) != who for p in self.plan):
            return
        if e.get("from_plan") and self.plan and not self._borrowed():
            return                  # 7.99: the plan's steps never replace the agent's own list (an approval's line)
        if e.get("merge") and self.plan:
            for t in new:
                found = next((p for p in self.plan if p["id"] == t["id"] or p["text"] == t["text"]), None)
                if found:
                    found.update(status=t["status"], text=t["text"] or found["text"])
                else:
                    self.plan.append(t)
            return
        self.plan = new
        if e.get("from_plan"):
            # 7.9: the steps of the plan the agent asks the owner to approve (Claude Code's plan mode): shown
            # until the agent makes its own list, which then takes their place (_plan_step)
            for p in self.plan:
                p["src"] = "plan"

    def _plan_step(self, ident, op, text, status, who=DIRECTOR):
        """A step of the agent's own list: added (with the number the agent's program gave it), or its state set."""
        if who == DIRECTOR and self._borrowed():
            self.plan = []          # 7.9: the agent's own list takes the place of the plan's steps
        elif who != DIRECTOR and self._borrowed() and op == "add":
            return                  # 7.98: a helper's own step does not replace the plan's steps
        prev = getattr(self, "plan_prev", None) or []
        if ident and op != "add" and prev and not any(p["id"] == ident for p in self.plan) and \
                any(p["id"] == ident for p in prev):
            # 7.98: the agent goes on with the list of the request before: the whole list comes back, not only
            # this step (Claude Code sends one step's change; the rest of its list is still there)
            ids = set(p["id"] for p in prev)
            self.plan = [dict(p) for p in prev] + [p for p in self.plan if p["id"] not in ids]
            self.plan_prev = []
        found = next((p for p in self.plan if ident and p["id"] == ident), None)
        if ident and text:
            self.plan_names[ident] = text
            if len(self.plan_names) > 500:
                self.plan_names.pop(next(iter(self.plan_names)))
        if op == "add":
            if found:
                found["text"] = text or found["text"]
            elif text:
                self.plan.append({"id": ident or "new%d" % len(self.plan), "text": text, "status": "pending"})
            return
        if status == "deleted":
            self.plan = [p for p in self.plan if p is not found]
            return
        if not found:
            if not ident:
                return
            # a number the window never saw added. If steps wait without a number (the answer that carries it
            # did not arrive), it is the first of them: an agent works its list from the top. Else a new line.
            found = next((p for p in self.plan if p["id"].startswith("new")), None)
            if found:
                found["id"] = ident
            else:
                found = {"id": ident, "text": text or self.plan_names.get(ident) or "Step %s" % ident,
                         "status": "pending"}
                self.plan.append(found)
        if text:
            found["text"] = text
        if status in ("pending", "in_progress", "completed"):
            found["status"] = status

    def plan_done(self):
        return sum(1 for p in self.plan if p["status"] == "completed")

    def others_at_work(self, headline_who):
        """The specialists/helpers that run now beside the one in the headline: [(actor_key, its latest line)], oldest first."""
        return sorted(((w, line) for w, line in self.now_by.items() if w in self.active and w != headline_who),
                      key=lambda item: self.active.get(item[0], 0))

    # -- what to show ---------------------------------------------------------------------------------------------
    def view(self, now=None):
        """The headline block: {"kind", "who", "key", "what", "sub", "why"} for this moment."""
        now = now or time.time()
        cur = self.current
        if self.frozen:             # a task of the history: how it ended
            took = max(0, self.finished - self.task_started)
            return {"kind": "done", "who": DIRECTOR, "key": DIRECTOR, "what": self.title() or "A task without a name",
                    "sub": "%s %s, after %s" % ("Finished" if self.closed else "Ended", stamp(self.finished, now),
                                                clock(took)),
                    "why": "", "since": self.finished}
        if self.finished and (not cur or self.finished >= cur["ts"]):
            return {"kind": "done" if now - self.finished < 30 else "idle", "who": DIRECTOR, "key": DIRECTOR,
                    "what": "Finished" if now - self.finished < 30 else "Waiting for your next request",
                    "sub": short(self.task, 90) if self.task else "", "why": "", "since": self.finished}
        say = self.say
        if self.quiet(now):
            # silence for longer than the work explains: say so, and say what the last sign of life was
            last = cur["what"] if (cur and (not say or cur["ts"] >= say["ts"])) else (say["what"] if say else "")
            cwho = cur["who"] if cur else DIRECTOR
            ckey = (cur.get("key") or cwho) if cur else DIRECTOR
            return {"kind": "quiet", "who": cwho, "key": ckey,
                    "what": "No news since %s" % stamp(self.news(), now), "sub": ("Last: " + last) if last else "",
                    "why": ("for: " + self.task) if self.task else "", "since": self.news()}
        if not cur:
            if say and say["what"]:
                # only the agent's own words so far (an agent without hook lines, or the very start of a task)
                swho = say["who"] or DIRECTOR
                skey = say.get("key") or swho
                return {"kind": "think", "who": swho, "key": skey, "what": say["what"], "sub": "",
                        "why": say["why"] or (("for: " + self.task) if self.task else ""), "since": say["ts"]}
            return {"kind": "idle", "who": DIRECTOR, "key": DIRECTOR, "what": "No agent is working", "sub": "",
                    "why": "", "since": now}
        kind = cur["kind"]
        if now - self.news() > IDLE_AFTER and kind != "wait":
            kind = "think"
        what, sub, why = cur["what"], cur["detail"], ""
        cur_key = cur.get("key") or cur["who"]
        say_key = say.get("key") if say else None
        # an agent's own line counts for its own work only, and never hides a question, a stop or a hand-off
        if say and say_key and cur_key and say_key != cur_key and say["who"] is not None:
            mine = False
        else:
            mine = bool(say) and (say["who"] in (None, cur["who"]) or (say_key and say_key == cur_key)) and \
                (say["who"] is not None or cur["who"] == DIRECTOR or say["ts"] >= cur["ts"] - 30)
        if mine and say["what"] and now - say["ts"] < SAY_FRESH and kind not in ("wait", "blocked", "delegate"):
            sub = cur["what"] if cur["what"] != say["what"] else cur["detail"]
            if cur.get("first"):
                sub = ""            # "Reading your request" stood for the agent until it spoke
            what = say["what"]
        if mine and say["why"] and now - say["ts"] < SAY_FRESH and kind not in ("wait", "blocked", "delegate"):
            why = say["why"]
        elif self.task:
            why = "for: " + self.task
        return {"kind": kind, "who": cur["who"], "key": cur_key, "what": what, "sub": sub, "why": why,
                "since": cur["ts"]}


class Board(object):
    """Every session that works in this project, each with its own tasks (6.8). One Feed is one session of an agent
    program. Until 6.7 all lines went into one Feed, so two sessions open at once had their actions mixed.

    A hook's line carries its session. A line without one (an old log, a `uak` command outside Claude Code) goes
    to the session in front. A specialist's line never opens a session: where its session is not known, it goes to
    the session that started that specialist.

    The session in front is the one the window shows as "now": of the sessions at work the one whose task began
    last (the human's latest request); when none works, the one that had news last. Everything a Feed has can be
    read from the Board and means the session in front."""

    def __init__(self, roles=()):
        self.roles = [r for r in roles if r and not is_director(r)]
        self.reset()

    def reset(self):
        self.feeds = {}             # session -> Feed, in the order they came
        self.last = 0.0
        self._front = None
        self._merged = None         # (how many lines were read, the list): the other tasks, by their start
        self._placeholder = None    # temporary empty Feed when pinned before any log lines exist
        if not hasattr(self, "pinned_session"):
            self.pinned_session = None

    def pin_session(self, sid):
        """10.43: lock this Board to one agent session (None: follow the latest active session)."""
        self.pinned_session = str(sid).strip() if sid else None
        self._placeholder = None
        self._merged = None

    def _is_running(self, feed, now):
        """10.45: True when `feed` is actively working right now (not waiting on a question and not quiet)."""
        lim = feed.running_limit() if hasattr(feed, "running_limit") else QUIET_AFTER_LONG
        return bool(feed.working(now) and not feed.asks(now) and now - feed.news() <= lim)

    def _best_feed(self, now=None):
        """10.45 / 10.50: choose the front session: fresh running beats waiting-for-input, which beats long-silent
        persistent running sessions (> QUIET_AFTER_LONG), which beat finished/idle."""
        if not self.feeds:
            return None
        now = self.last if now is None else now
        fresh = [f for f in self.feeds.values() if self._is_running(f, now) and now - f.news() <= QUIET_AFTER_LONG]
        if fresh:
            return max(fresh, key=lambda f: (f.task_started, f.last))
        waiting = [f for f in self.feeds.values() if f.asks(now) and now - f.news() <= QUIET_AFTER_LONG]
        if waiting:
            return max(waiting, key=lambda f: (f.task_started, f.last))
        running = [f for f in self.feeds.values() if self._is_running(f, now)]
        if running:
            return max(running, key=lambda f: (f.task_started, f.last))
        return max(self.feeds.values(), key=lambda f: (f.last, f.task_started))

    def active_sessions(self, now=None):
        """Real sessions (non-empty id) currently working or waiting: actively running first (newest first),
        then waiting for input (newest first)."""
        now = self.last if now is None else now
        out = []
        for sid, f in self.feeds.items():
            if not sid:
                continue
            running = self._is_running(f, now)
            if running or f.asks(now):
                out.append((sid, f, running))
        out.sort(key=lambda item: (0 if item[2] else 1, -(item[1].last or 0.0), -(item[1].task_started or 0.0),
                                   item[0]))
        return [(sid, f) for sid, f, _r in out]

    def _new(self, sid):
        feed = Feed(())
        feed.roles = self.roles                 # one team for all sessions
        feed.session = sid
        self.feeds[sid] = feed
        return feed

    def _feed_of(self, e):
        sid = e.get("session")
        sid = str(sid).strip() if isinstance(sid, (str, int)) and not isinstance(sid, bool) else ""
        who = str(e.get("who") or "").strip()
        aid = str(e.get("id") or "").strip()[:64]
        helper = (not is_director(who)) or bool(aid)
        if sid in self.feeds and sid:
            return self.feeds[sid]
        if sid and not helper:
            if list(self.feeds) == [""]:            # the lines so far had no session: they were this one's
                feed = self.feeds.pop("")
                feed.session = sid
                for past in feed.history:
                    past.session = sid
                self.feeds[sid] = feed
                return feed
            feed = self._new(sid)
            self._adopt(feed, e)
            return feed
        if helper:
            for feed in self.feeds.values():
                if (aid and aid in feed.active) or (who and who in feed.active) or \
                        (who and any(feed.base_role(k) == who for k in feed.active)):
                    return feed
        return self._front or (self.feeds[""] if "" in self.feeds else self._new(""))

    def _adopt(self, feed, e):
        """7.99: a new session takes over the plan of the one before when it is that plan's work: it began with
        "clear" (the session-start line) while a plan waited for its yes or had just got it, or its first line came
        within five minutes of a plan's approval after which the old session did nothing more (the approval that
        clears the context starts a new session; Claude Code's docs do not say which lines come then). Until 7.98
        the plan stayed behind with the old session. The PLAN box, the step words and the planned report go over."""
        ts = _safe_ts(e.get("ts"))
        donors = [f for f in self.feeds.values() if f is not feed]
        if not donors:
            return

        def planning(f):
            return f._borrowed() or (f.list_planned and not f.list_passed and not f.has_work()) or \
                bool(f.approved_at)
        donor = None
        if e.get("kind") == "session" and str(e.get("source") or "").lower() == "clear":
            front = self._front if self._front in donors else max(donors, key=lambda f: f.last)
            if planning(front) and ts - front.last <= 1800:
                donor = front
        if donor is None:
            fresh = [f for f in donors if f.approved_at and 0 <= ts - f.approved_at <= 300 and
                     f.last - f.approved_at <= 30]
            donor = max(fresh, key=lambda f: f.approved_at) if fresh else None
        if donor is None:
            return
        if any(p.get("status") != "completed" for p in donor.plan):
            feed.plan = [dict(p) for p in donor.plan]
        if getattr(donor, "plan_options", None):
            feed.plan_options = [dict(o, steps=[dict(s) for s in o.get("steps", ())]) for o in donor.plan_options]
            feed.plan_opt_sel = getattr(donor, "plan_opt_sel", 0)
        feed.plan_names.update(donor.plan_names)
        feed.plan_prev = [dict(p) for p in donor.plan_prev]
        if donor.list_planned and donor.list_ts:
            feed.list_ts, feed.list_body = donor.list_ts, donor.list_body
            feed.list_planned, feed.list_passed = True, False
        donor.approved_at = 0.0             # one plan goes over once

    def add(self, e):
        if not isinstance(e, dict):
            return
        feed = self._feed_of(e)
        feed.add(e)
        self.last = max(self.last, feed.last)
        self._merged = None
        # 6.9 / 10.45: actively running sessions take precedence over waiting-for-input sessions; a question left
        # unanswered past QUIET_AFTER_LONG no longer hijacks the window when another session finishes.
        self._front = self._best_feed(self.last)

    def front(self):
        pinned = getattr(self, "pinned_session", None)
        if pinned:
            if pinned in self.feeds:
                return self.feeds[pinned]
            # 10.45: if the pinned session is no longer in this activity log (e.g. log rotated or cleared),
            # fall back to the active/latest session instead of showing an empty blank tab.
            if self.feeds:
                return self._front if self._front is not None else self._best_feed(self.last)
            ph = getattr(self, "_placeholder", None)
            if ph is None or ph.session != pinned:
                ph = Feed(())
                ph.roles = self.roles
                ph.session = pinned
                self._placeholder = ph
            return ph
        if self._front is None:
            self._front = self._new("")
        return self._front

    def __getattr__(self, name):
        if name.startswith("_") or name in ("feeds", "roles", "last", "pinned_session"):
            raise AttributeError(name)
        return getattr(self.front(), name)

    @property
    def history(self):
        """Every task but the one in front, oldest first: what each session kept, and the task on hand of every
        session that is not in front (it may still be running)."""
        if self._merged is None:
            front = self.front()
            out = []
            for feed in self.feeds.values():
                out.extend(feed.history)
                if feed is not front and (feed.steps or feed.task):
                    out.append(feed)
            out.sort(key=lambda task: task.task_started)
            self._merged = out[-HISTORY_MAX:]
        return self._merged

    @property
    def requests(self):
        return sum(f.requests for f in self.feeds.values())

    def elsewhere(self):
        """The other sessions that are at work right now."""
        front = self.front()
        return [f for f in self.feeds.values() if f is not front and f.working(self.last)]

    def waiting(self, now=None):
        """7.1: the other sessions that wait for the human's yes right now, the one that has waited longest first.
        The window shows the session in front; a question of another one must not go unseen behind it."""
        front = self.front()
        now = now or time.time()
        out = [f for f in self.feeds.values() if f is not front and f.asks(now)]
        out.sort(key=lambda f: f.current["ts"])
        return out


class Archive(object):
    """The history on the disk (6.8): AgentKit/.local/history/. `uak hook` moves the activity log there, whole and
    compressed, each time it has grown long and a new task begins; nothing is thrown away. A file holds whole tasks.

    The window keeps a note of what each file holds (index.json.gz, beside the files) so that the page of tasks can
    list years of work at once, and reads a file again only when one of its tasks is looked at. The notes are made
    in the background; a file is read once."""
    INDEX = "index.json.gz"

    def __init__(self, local):
        self.dir = os.path.join(local, "history") if local else ""
        self.log = os.path.join(local, "activity.jsonl") if local else ""
        self.notes = {}             # file name -> {"size": bytes, "tasks": [facts]}
        self.rows = []              # every task of the history's files, newest first: (facts, file name)
        self.version = 0            # goes up when the rows changed
        self.bytes = 0              # what the history takes on the disk, the log of now included
        self.reading = False        # a file is being read for its notes
        self.checked = 0.0
        self._lock = threading.Lock()
        self._known = None
        self._open = []             # [(file name, its tasks)] of the files read last
        self._index_read = False
        self._stale = False         # the notes on the disk say more than there is (files were deleted)

    @staticmethod
    def lines_of(path):
        """The lines (dicts) of one of the history's files, compressed or not."""
        with open(path, "rb") as f:
            data = f.read()
        if path.endswith(".gz"):
            import gzip
            data = gzip.decompress(data)
        out = []
        for line in data.split(b"\n"):
            if line.strip():
                try:
                    out.append(json.loads(line.decode("utf-8", "replace")))
                except ValueError:
                    continue
        return out

    @staticmethod
    def tasks_of(lines):
        """The tasks in those lines, each a Feed that stands still, oldest first."""
        board = Board(())
        for e in lines:
            try:
                board.add(e)
            except Exception:  # noqa: BLE001 - a line nobody can read is one line less
                continue
        out = []
        for feed in board.feeds.values():
            out.extend(feed.history)
            if feed.steps or feed.task:
                out.append(feed.snapshot())
        out.sort(key=lambda task: task.task_started)
        return out

    def scan(self, force=False):
        """Look at the folder (cheap; every few seconds at most). New files are read for their notes in the
        background; files that are gone lose theirs."""
        if not self.dir:
            return
        now = time.time()
        if not force and now - self.checked < 4.0:
            return
        self.checked = now
        sizes = {}
        try:
            for name in os.listdir(self.dir):
                if name.endswith(".jsonl.gz") or name.endswith(".jsonl"):
                    try:
                        sizes[name] = os.path.getsize(os.path.join(self.dir, name))
                    except OSError:
                        pass
        except OSError:
            pass
        try:
            log = os.path.getsize(self.log)
        except OSError:
            log = 0
        try:
            notes = os.path.getsize(os.path.join(self.dir, self.INDEX))
        except OSError:
            notes = 0
        self.bytes = sum(sizes.values()) + log + notes
        if not self._index_read:
            self._index_read = True
            self._read_index()
        with self._lock:
            changed = self._known != sizes
            self._known = sizes
            for name in list(self.notes):
                if sizes.get(name) != self.notes[name].get("size"):
                    del self.notes[name]
                    changed = self._stale = True
            todo = sorted((n for n in sizes if n not in self.notes), reverse=True)
        if changed:
            self._rebuild()
            self._open = [(n, t) for n, t in self._open if n in sizes]
        if todo and not self.reading:
            self.reading = True
            threading.Thread(target=self._read_all, args=(todo, dict(sizes)), daemon=True).start()
        elif self._stale and not self.reading:
            self._stale = False
            self._write_index()

    def _read_index(self):
        try:
            import gzip
            with gzip.open(os.path.join(self.dir, self.INDEX), "rt", encoding="utf-8") as f:
                doc = json.load(f)
            # 7.6: notes made by an older window (v1) grouped every request on its own: the files are read again
            files = doc.get("files") if isinstance(doc, dict) and doc.get("v") == INDEX_VERSION else None
            if isinstance(files, dict):
                with self._lock:
                    self.notes = dict((n, v) for n, v in files.items()
                                      if isinstance(v, dict) and isinstance(v.get("tasks"), list))
        except (OSError, ValueError, TypeError, EOFError):
            pass                    # no notes, or notes nobody can read: the files are read again

    def _read_all(self, todo, sizes):
        try:
            for name in todo:
                try:
                    tasks = self.tasks_of(self.lines_of(os.path.join(self.dir, name)))
                    note = {"size": sizes.get(name), "tasks": [t.facts() for t in tasks]}
                except Exception:  # noqa: BLE001 - a file that cannot be read holds no tasks for the page
                    note = {"size": sizes.get(name), "tasks": []}
                with self._lock:
                    self.notes[name] = note
                self._rebuild()
            self._stale = False
            self._write_index()
        finally:
            self.reading = False

    def _write_index(self):
        try:
            if not os.path.isdir(self.dir):
                return              # no history yet: nothing to note
            with self._lock:
                doc = {"v": INDEX_VERSION, "files": dict(self.notes)}
            import gzip
            tmp = os.path.join(self.dir, self.INDEX + ".tmp")
            with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as f:
                json.dump(doc, f, separators=(",", ":"))
            os.replace(tmp, os.path.join(self.dir, self.INDEX))
        except (OSError, ValueError, TypeError):
            pass

    def _rebuild(self):
        with self._lock:
            known = self._known or {}
            rows = [(facts, name) for name, note in self.notes.items() if name in known and name + ".gz" not in known
                    for facts in note.get("tasks") or [] if isinstance(facts, dict)]
        try:
            rows.sort(key=lambda row: float(row[0].get("t0") or 0), reverse=True)
        except (TypeError, ValueError):
            pass
        self.rows = rows
        self.version += 1

    def task(self, facts, name):
        """One task of a file, to look at: a Feed that stands still, or None when the file is gone."""
        tasks = next((t for n, t in self._open if n == name), None)
        if tasks is None:
            try:
                tasks = self.tasks_of(self.lines_of(os.path.join(self.dir, name)))
            except Exception:  # noqa: BLE001
                return None
            self._open = ([(name, tasks)] + self._open)[:3]
        want = (str(facts.get("s") or ""), facts.get("t0"))
        return next((t for t in tasks if (t.session, t.task_started) == want), None) or \
            next((t for t in tasks if t.task_started == want[1]), None)


class Tail(object):
    """Reads the new whole lines of a file each time it is asked."""

    def __init__(self, path):
        self.path, self.pos, self.rest, self.cut = path, 0, b"", False

    def read(self):
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return []
        if size < self.pos:          # the file was cut or replaced: read it again from its start
            self.pos, self.rest, self.cut = 0, b"", True
        if size == self.pos:
            return []
        try:
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                data = f.read(1 << 20)
                self.pos = f.tell()
        except OSError:
            return []
        lines = (self.rest + data).split(b"\n")
        self.rest = lines.pop()
        out = []
        for line in lines:
            try:
                out.append(json.loads(line.decode("utf-8", "replace")))
            except ValueError:
                continue
        return out


def project_roles(agentkit):
    """The specialists of this project, from AgentKit/roles/*.md (the Director's own file is left out)."""
    out = []
    try:
        names = sorted(os.listdir(os.path.join(agentkit, "roles")))
    except OSError:
        names = []
    for n in names:
        base = n[:-3] if n.endswith(".md") else ""
        if base and base not in ("director", "README") and not base.startswith("_"):
            out.append(base if base.startswith("uak-") else "uak-" + base)
    return out


def project_name(agentkit):
    try:
        with open(os.path.join(agentkit, "project.json"), encoding="utf-8") as f:
            doc = json.load(f)
        name = (doc.get("project") or {}).get("name") if isinstance(doc.get("project"), dict) else doc.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    except (OSError, ValueError, AttributeError):
        pass
    return os.path.basename(os.path.dirname(os.path.abspath(agentkit))) or "project"


# ------------------------------------------------------------------------------------------------ the demo
def demo_events():
    """A made-up task, as (seconds after the start, activity line) pairs, for `--demo` and for the pictures."""
    g, b, q, r = "uak-gameplay-engineer", "uak-blueprint-engineer", "uak-qa-engineer", "uak-code-reviewer"

    def plan(first):
        texts = ("Find how doors work today", "Add the key check to the door code",
                 "Wire it into the door Blueprint", "Test the door with and without the key", "Review the change")
        return [{"text": x, "status": first if i == 0 else "pending"} for i, x in enumerate(texts)]
    u = "uak-ui-engineer"
    day, hour = -26 * 3600.0, -40 * 60.0        # two earlier tasks, for the history: yesterday, and 40 minutes ago
    return [
        (day, {"kind": "prompt", "what": "Fix the typo in the main menu title"}),
        (day + 4, {"kind": "search", "what": "Searching the project for \"Optoins\"", "detail": "Optoins"}),
        (day + 9, {"kind": "delegate", "what": "Handing the menu text to the UI engineer", "target": u,
                   "detail": "Fix the title's spelling"}),
        (day + 10, {"kind": "sub-start", "who": u}),
        (day + 14, {"kind": "say", "who": u, "what": "Fixing the title's spelling", "why": "it reads \"Optoins\""}),
        (day + 20, {"kind": "editor", "who": u, "what": "Adding a button to WBP_MainMenu",
                    "detail": "In the Unreal editor: WidgetTools.add_widget",
                    "files": [{"path": "Content/UI/WBP_MainMenu.uasset", "mode": "edit"}]}),
        (day + 48, {"kind": "sub-stop", "who": u}),
        (day + 52, {"kind": "vcs", "what": "Looking at what changed", "detail": "git status"}),
        (day + 60, {"kind": "list", "html": DEMO_LIST_OLD}),
        (day + 61, {"kind": "stop"}),
        (hour, {"kind": "prompt", "what": "Why does the vault door open by itself?"}),
        (hour + 5, {"kind": "search", "what": "Searching the code for \"OpenDoor\"", "detail": "OpenDoor"}),
        (hour + 12, {"kind": "read", "what": "Reading DoorActor.cpp", "detail": "Source/MyGame/Private/DoorActor.cpp",
                     "files": ["Source/MyGame/Private/DoorActor.cpp"]}),
        (hour + 25, {"kind": "read", "what": "Reading the game log", "detail": "Saved/Logs/MyGame.log"}),
        (hour + 41, {"kind": "read", "what": "Reading BP_VaultDoor", "detail": "Content/Blueprints/BP_VaultDoor"}),
        (hour + 70, {"kind": "stop"}),
        (0.0, {"kind": "prompt", "what": "Make the vault door open only with the red key"}),
        (1.5, {"kind": "plan", "what": "Planning the steps", "detail": "5 steps", "todos": plan("in_progress")}),
        (2.0, {"kind": "report", "planned": True, "report": DEMO_PLANNED_REPORT}),     # 7.5: the plan's preview
        (3.0, {"kind": "say", "what": "Finding how doors work today", "why": "so the change fits the code that is there"}),
        (3.5, {"kind": "search", "what": "Searching the code for “Door”", "detail": "Source/"}),
        (5.5, {"kind": "read", "what": "Reading DoorActor.h", "detail": "Source/MyGame/Public/DoorActor.h",
               "files": ["Source/MyGame/Public/DoorActor.h"]}),
        (7.0, {"kind": "read", "what": "Reading DoorActor.cpp", "detail": "Source/MyGame/Private/DoorActor.cpp",
               "files": ["Source/MyGame/Private/DoorActor.cpp"]}),
        (8.5, {"kind": "read", "what": "Reading KeyItem.h", "detail": "Source/MyGame/Public/KeyItem.h",
               "files": ["Source/MyGame/Public/KeyItem.h"]}),
        (9.5, {"kind": "task", "op": "set", "id": "0", "status": "completed"}),
        (9.6, {"kind": "task", "op": "set", "id": "1", "status": "in_progress"}),
        (10.0, {"kind": "delegate", "what": "Handing the door code to the Gameplay engineer", "target": g,
                "detail": "Add a key check to the door"}),
        (10.5, {"kind": "sub-start", "who": g}),
        (11.5, {"kind": "say", "who": g, "what": "Adding a key check to the door",
                "why": "the door must stay shut without the red key"}),
        (12.0, {"kind": "edit", "who": g, "what": "Editing DoorActor.h", "detail": "Source/MyGame/Public/DoorActor.h",
                "files": [{"path": "Source/MyGame/Public/DoorActor.h", "mode": "edit"}]}),
        (14.5, {"kind": "edit", "who": g, "what": "Editing DoorActor.cpp", "detail": "Source/MyGame/Private/DoorActor.cpp",
                "files": [{"path": "Source/MyGame/Private/DoorActor.cpp", "mode": "edit"}]}),
        (17.0, {"kind": "say", "who": g, "what": "Building the game code", "why": "to make sure the change compiles"}),
        (17.5, {"kind": "build", "who": g, "what": "Building the project", "detail": "MyGameEditor"}),
        (21.0, {"kind": "result", "of": "build", "ok": False, "errors": 2}),
        (21.5, {"kind": "edit", "who": g, "what": "Fixing 2 build errors", "detail": "Source/MyGame/Private/DoorActor.cpp",
                "files": [{"path": "Source/MyGame/Private/DoorActor.cpp", "mode": "edit"}]}),
        (24.0, {"kind": "build", "who": g, "what": "Building the project again", "detail": "MyGameEditor"}),
        (27.0, {"kind": "result", "of": "build", "ok": True, "errors": 0}),
        (27.5, {"kind": "sub-stop", "who": g}),
        (27.6, {"kind": "task", "op": "set", "id": "1", "status": "completed"}),
        (27.7, {"kind": "task", "op": "set", "id": "2", "status": "in_progress"}),
        (27.8, {"kind": "task", "op": "set", "id": "3", "status": "in_progress"}),
        (28.0, {"kind": "delegate", "what": "Handing the door Blueprint to the Blueprint engineer", "target": b,
                "detail": "Hook the key check up in BP_VaultDoor"}),
        (28.5, {"kind": "sub-start", "who": b}),
        (28.8, {"kind": "delegate", "what": "Asking the QA engineer to test the door", "target": q,
                "detail": "Run the door tests"}),
        (29.0, {"kind": "sub-start", "who": q}),
        (29.5, {"kind": "say", "who": b, "what": "Wiring the key check into the door Blueprint",
                "why": "the vault door in the level uses this Blueprint"}),
        (30.0, {"kind": "editor", "who": b, "what": "Adding nodes to a Blueprint graph: BP_VaultDoor, EventGraph",
                "detail": "In the Unreal editor: ue_graph_import",
                "files": [{"path": "Content/Blueprints/BP_VaultDoor.uasset", "mode": "edit"}]}),
        (30.5, {"kind": "test", "who": q, "what": "Running the door tests", "detail": "MyGame.Door"}),
        (32.5, {"kind": "result", "of": "test", "passed": 10, "failed": 2, "ok": False,
                "names": ["MyGame.Door.OpensWithRedKey", "MyGame.Door.StaysShutWithoutKey"]}),
        (33.0, {"kind": "read", "who": q, "what": "Reading the test log", "detail": "Saved/Logs/MyGame.log"}),
        (34.0, {"kind": "editor", "who": b, "what": "Compiling BP_VaultDoor",
                "detail": "In the Unreal editor: BlueprintTools.compile_blueprint"}),
        (35.0, {"kind": "sub-stop", "who": b}),
        (35.2, {"kind": "task", "op": "set", "id": "2", "status": "completed"}),
        (35.5, {"kind": "say", "who": q, "what": "Running the door tests", "why": "to prove the door works with and without the key"}),
        (36.0, {"kind": "test", "who": q, "what": "Running tests", "detail": "MyGame.Door"}),
        (40.0, {"kind": "result", "of": "test", "passed": 12, "failed": 0}),
        (40.5, {"kind": "sub-stop", "who": q}),
        (40.6, {"kind": "task", "op": "set", "id": "3", "status": "completed"}),
        (40.7, {"kind": "task", "op": "set", "id": "4", "status": "in_progress"}),
        (41.0, {"kind": "sub-start", "who": r}),
        (41.5, {"kind": "say", "who": r, "what": "Reviewing the change", "why": "a second pair of eyes before you see it"}),
        (42.0, {"kind": "read", "who": r, "what": "Reading the changed files", "detail": "3 files",
                "files": ["Source/MyGame/Private/DoorActor.cpp", "Source/MyGame/Public/DoorActor.h",
                          "Config/DefaultGame.ini"]}),
        (45.0, {"kind": "sub-stop", "who": r}),
        (45.2, {"kind": "task", "op": "set", "id": "4", "status": "completed"}),
        (45.5, {"kind": "vcs", "what": "Looking at what changed", "detail": "git status"}),
        (47.0, {"kind": "wait", "what": "Waiting for your yes", "detail": "git push (send the change to the team)"}),
        (50.0, {"kind": "after"}),
        (50.5, {"kind": "plan", "what": "Working on the report", "detail": "uak report"}),
        (51.0, {"kind": "report", "report": DEMO_REPORT}),
        (52.0, {"kind": "stop"}),
    ]


# the list of the made-up task of the day before (the history has one task with a list and one without)
DEMO_LIST_OLD = """<div class="rl">
<p class="meta">Task: fix the typo in the main menu title \u00b7 branch main \u00b7 finished \u00b7 1 min \u00b7 runs: ui-engineer 1</p>
<h3>What I did and why</h3>
<ol>
<li>Director: searched the project for the misspelled word, to find every place it is used.</li>
<li>ui-engineer: fixed the spelling in the main menu widget, so the title reads "Options".</li>
</ol>
<h3>Project files</h3>
<div class="f"><span class="nm e">WBP_MainMenu</span><span class="dot"></span><span class="p">/Game/UI/WBP_MainMenu</span>
<p class="d">The title text reads "Options" now.</p></div>
<h3>Helper files</h3>
<p class="none">None touched.</p>
<div class="lg"><span class="c">created</span><span class="e">edited</span><span class="x">deleted</span><span><span class="dot"></span>checked out</span><span class="t">touched, not changed</span></div>
</div>"""

# the touched-files list the made-up task ends with, in the template of the `touched-files-list` skill
DEMO_LIST = """<div class="rl">
<h2 class="sr-only">Report for the vault door: five steps, four project files and one helper file.</h2>
<p class="meta">Task: make the vault door open only with the red key \u00b7 branch feature/vault-door \u00b7 finished \u00b7 52 min \u00b7 runs: gameplay-engineer 1, blueprint-engineer 1, qa-engineer 1, code-reviewer 1</p>
<h3>What I did and why</h3>
<ol>
<li>Director: read how doors work today, so the change fits the code that is there.</li>
<li>gameplay-engineer: added a key check to the door code, so the door asks for the red key.</li>
<li>blueprint-engineer: wired the key check into the vault door Blueprint, so the door in the level uses it.</li>
<li>qa-engineer: ran the door tests with and without the key, to prove both cases.</li>
<li>code-reviewer: read the change, as a second pair of eyes before you see it.</li>
</ol>
<h3>Project files</h3>
<div class="f"><span class="nm e">DoorActor.cpp</span><span class="dot"></span><span class="p">Source/MyGame/Private/DoorActor.cpp</span>
<p class="d">The door opens only when the player holds the key it asks for.</p></div>
<div class="f"><span class="nm e">DoorActor.h</span><span class="dot"></span><span class="p">Source/MyGame/Public/DoorActor.h</span>
<p class="d">New setting: which key the door needs.</p></div>
<div class="f"><span class="nm e">BP_VaultDoor</span><span class="dot"></span><span class="p">/Game/Blueprints/BP_VaultDoor</span>
<p class="d">The vault door now needs the red key.</p></div>
<div class="f"><span class="nm c">DoorKeyTest.cpp</span><span class="dot"></span><span class="p">Source/MyGame/Private/Tests/DoorKeyTest.cpp</span>
<p class="d">Two tests: the door opens with the red key and stays shut without it.</p></div>
<h3>Helper files</h3>
<div class="f"><span class="nm e">notes.md</span><span class="p">docs/notes.md</span>
<p class="d">Recorded where a door's key is set.</p></div>
<h3>Affected (not changed, checked)</h3>
<div class="f"><span class="nm">BP_CellDoor</span><span class="p">/Game/Blueprints/BP_CellDoor</span>
<p class="d">Inherits from the door class; compiled clean.</p></div>
<div class="lg"><span class="c">created</span><span class="e">edited</span><span class="x">deleted</span><span><span class="dot"></span>checked out</span><span class="t">touched, not changed</span></div>
<div class="m"><span class="mh">Mistake \u00b7 level 1</span>
<p class="md">The first test run failed because the Blueprint was not saved yet. It was saved and the tests were run again.</p></div>
</div>"""
# 7.8: the made-up task's report and planned report as the `report` skill makes them (plain words, `uak report`).
# DEMO_LIST and DEMO_PLANNED above and below are the same in the HTML of 6.6 to 7.7, as the history may hold it.
DEMO_REPORT = """Task: make the vault door open only with the red key | branch feature/vault-door | finished | 52 min | runs: gameplay-engineer 1, blueprint-engineer 1, qa-engineer 1, code-reviewer 1

What I did and why
1. Director: read how doors work today, so the change fits the code that is there.
2. gameplay-engineer: added a key check to the door code, so the door asks for the red key.
3. blueprint-engineer: wired the key check into the vault door Blueprint, so the door in the level uses it.
4. qa-engineer: ran the door tests with and without the key, to prove both cases.
5. code-reviewer: read the change, as a second pair of eyes before you see it.

Project files
edited, checked out | Source/MyGame/Private/DoorActor.cpp | the door opens only when the player holds the key it asks for
edited, checked out | Source/MyGame/Public/DoorActor.h | a new setting: which key the door needs
edited, checked out | /Game/Blueprints/BP_VaultDoor | the vault door now needs the red key
created, checked out | Source/MyGame/Private/Tests/DoorKeyTest.cpp | two tests: the door opens with the red key and stays shut without it

Helper files
edited | docs/notes.md | recorded where a door's key is set

Affected (not changed, checked)
compiled clean | /Game/Blueprints/BP_CellDoor | inherits from the door class

Mistakes
level 1 | the first test run failed because the Blueprint was not saved yet; it was saved and the tests were run again"""
DEMO_PLANNED_REPORT = """Task: make the vault door open only with the red key | planned branch "feature/vault-door" | plan, nothing changed yet

What I will do and why
1. gameplay-engineer: will add a key check to the door code, so the door asks for the red key.
2. blueprint-engineer: will wire the key check into the vault door Blueprint, so the door in the level uses it.
3. qa-engineer: will test the door with and without the key, to prove both cases.

Project files
will edit, will check out | Source/MyGame/Private/DoorActor.cpp | the door will open only when the player holds the key it asks for
will edit, will check out | Source/MyGame/Public/DoorActor.h | a new setting: which key the door needs
will edit, will check out | /Game/Blueprints/BP_VaultDoor | the vault door will need the red key
will create, will check out | Source/MyGame/Private/Tests/DoorKeyTest.cpp | two tests: the door opens with the red key and stays shut without it

Helper files
will edit | docs/notes.md | will record where a door's key is set

Affected (not changed, checked)
compile at the gate | /Game/Blueprints/BP_CellDoor | inherits from the door class"""
# 7.5: the plan's preview the made-up task starts with (the skill's planned version)
DEMO_PLANNED = """<div class="rl">
<h2 class="sr-only">Planned report for the vault door: five steps, four project files and one helper file.</h2>
<p class="meta">Task: make the vault door open only with the red key \u00b7 planned branch "feature/vault-door" \u00b7 plan, nothing changed yet</p>
<h3>What I will do and why</h3>
<ol>
<li>gameplay-engineer: will add a key check to the door code, so the door asks for the red key.</li>
<li>blueprint-engineer: will wire the key check into the vault door Blueprint, so the door in the level uses it.</li>
<li>qa-engineer: will test the door with and without the key, to prove both cases.</li>
</ol>
<h3>Project files</h3>
<div class="f"><span class="nm e">DoorActor.cpp</span><span class="dot"></span><span class="p">Source/MyGame/Private/DoorActor.cpp</span>
<p class="d">The door will open only when the player holds the key it asks for.</p></div>
<div class="f"><span class="nm e">DoorActor.h</span><span class="dot"></span><span class="p">Source/MyGame/Public/DoorActor.h</span>
<p class="d">A new setting: which key the door needs.</p></div>
<div class="f"><span class="nm e">BP_VaultDoor</span><span class="dot"></span><span class="p">/Game/Blueprints/BP_VaultDoor</span>
<p class="d">The vault door will need the red key.</p></div>
<div class="f"><span class="nm c">DoorKeyTest.cpp</span><span class="dot"></span><span class="p">Source/MyGame/Private/Tests/DoorKeyTest.cpp</span>
<p class="d">Two tests: the door opens with the red key and stays shut without it.</p></div>
<h3>Helper files</h3>
<div class="f"><span class="nm e">notes.md</span><span class="p">docs/notes.md</span>
<p class="d">Will record where a door's key is set.</p></div>
<h3>Affected (not changed, checked)</h3>
<div class="f"><span class="nm">BP_CellDoor</span><span class="p">/Game/Blueprints/BP_CellDoor</span>
<p class="d">Inherits from the door class; compile at the gate.</p></div>
<div class="lg"><span class="c">created</span><span class="e">edited</span><span class="x">deleted</span><span><span class="dot"></span>checked out</span><span class="t">touched, not changed</span></div>
</div>"""


# ------------------------------------------------------------------------------------------------ the pictures
# 7.2: the owner asked for a new look ("top notch", after a dark design-system picture): every picture keeps its idea
# (a page that is read, a magnifier, a pencil, two meshing gears, a checklist, a cube in a viewport, a branch, a
# terminal, a globe, a stepper, a hand-off, a question, a shield, a thought, a check, a bubble, a pause) and is drawn
# anew: soft tinted fills under crisp strokes, rounded ends, and motion that eases in and out. Tk's canvas has no
# transparency, so every "glow" is a colour mixed towards the background (mix).
def _rot(points, cx, cy, angle):
    ca, sa = math.cos(angle), math.sin(angle)
    return [(cx + (x - cx) * ca - (y - cy) * sa, cy + (x - cx) * sa + (y - cy) * ca) for x, y in points]


def _flat(points):
    return [v for p in points for v in p]


def _rgb(color):
    color = str(color or "#000000")
    if not (len(color) == 7 and color.startswith("#")):
        return (0, 0, 0)
    try:
        return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
    except ValueError:
        return (0, 0, 0)


def mix(a, b, k):
    """Colour a moved towards colour b by k (0: a, 1: b): how the window shows a tint, a glow or a fade."""
    k = max(0.0, min(1.0, float(k)))
    ra, rb = _rgb(a), _rgb(b)
    return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * k)) for x, y in zip(ra, rb))


def ease(u):
    """0 to 1 with a soft start and a soft end."""
    u = max(0.0, min(1.0, u))
    return 0.5 - 0.5 * math.cos(math.pi * u)


def wave(t, speed=1.0, phase=0.0):
    """0 to 1 and back, smoothly."""
    return 0.5 + 0.5 * math.sin(t * speed + phase)


def rrect_points(x0, y0, x1, y1, r):
    """The outline of a rectangle with round corners, for create_polygon(..., smooth=True)."""
    r = max(0.0, min(r, (x1 - x0) / 2.0, (y1 - y0) / 2.0))
    return [x0 + r, y0, x0 + r, y0, x1 - r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y0 + r, x1, y1 - r, x1, y1 - r,
            x1, y1, x1 - r, y1, x1 - r, y1, x0 + r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y1 - r, x0, y0 + r,
            x0, y0 + r, x0, y0]


def rrect(c, x0, y0, x1, y1, r, fill="", outline="", width=1, **kw):
    """A rectangle with round corners (Tk's canvas has none of its own)."""
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None
    if not kw and _smooth_box(c, x0, y0, x1, y1, r, fill, outline, width):
        return None                         # 7.4: drawn smooth, as a picture
    return c.create_polygon(rrect_points(x0, y0, x1, y1, r), smooth=True, fill=fill, outline=outline,
                            width=width, **kw)


def pill(c, x0, y0, x1, y1, fill="", outline="", width=1, **kw):
    """A rectangle with fully round ends: chips, badges, bars."""
    return rrect(c, x0, y0, x1, y1, (y1 - y0) / 2.0, fill=fill, outline=outline, width=width, **kw)


def _soft(color, k=0.78):
    """The tinted fill under a picture's strokes."""
    return mix(color, BG, k)


def _lit(color, k=0.38):
    """A highlight of a colour."""
    return mix(color, "#ffffff", k)


def _sheet(c, x, y, s, color, lines=5, fold=True, line_col=None):
    """A sheet of paper with text lines (the pictures of reading, searching and editing); returns its box and the
    y of each line."""
    w, h = s * 0.58, s * 0.78
    x0, y0 = x + (s - w) / 2, y + (s - h) / 2
    k = w * 0.28 if fold else 0
    lw = max(1, s / 30)
    pts = [(x0, y0), (x0 + w - k, y0), (x0 + w, y0 + k), (x0 + w, y0 + h), (x0, y0 + h)]
    _poly(c, _flat(pts), fill=_soft(color, 0.82), outline=color, width=lw, joinstyle="round")
    if fold:
        _poly(c, x0 + w - k, y0, x0 + w - k, y0 + k, x0 + w, y0 + k, fill=_soft(color, 0.5), outline=color,
                         width=lw, joinstyle="round")
    ys = []
    for i in range(lines):
        ly = y0 + h * (0.3 + 0.62 * i / max(1, lines - 1)) if lines > 1 else y0 + h * 0.5
        ys.append(ly)
        if line_col:
            _line(c, x0 + w * 0.17, ly, x0 + w * (0.83 if i % 3 != 2 else 0.58), ly, fill=line_col,
                          width=max(1.5, s / 24), capstyle="round")
    return x0, y0, w, h, ys


def icon_read(c, x, y, s, t, color):
    """A page that is being read: a soft band moves down it, and the lines it passed light up."""
    faint = mix(color, BG, 0.62)
    x0, y0, w, h, ys = _sheet(c, x, y, s, color, lines=5, line_col=None)
    n = len(ys)
    u = (t * 0.55) % 1.0
    pos = ease(u) * (n - 0.001)
    i = int(pos)
    frac = pos - i
    band_y = ys[i]
    _rect(c, x0 + w * 0.08, band_y - h * 0.06, x0 + w * 0.92, band_y + h * 0.06,
          fill=mix(color, BG, 0.7), outline="")
    lwid = max(1.5, s / 24)
    for j, ly in enumerate(ys):
        x_end = x0 + w * (0.83 if j % 3 != 2 else 0.58)
        _line(c, x0 + w * 0.17, ly, x_end, ly, fill=faint, width=lwid, capstyle="round")
        if j < i:
            _line(c, x0 + w * 0.17, ly, x_end, ly, fill=color, width=lwid, capstyle="round")
        elif j == i:
            _line(c, x0 + w * 0.17, ly, x0 + w * 0.17 + (x_end - x0 - w * 0.17) * frac, ly, fill=_lit(color),
                          width=lwid * 1.25, capstyle="round")


def icon_search(c, x, y, s, t, color):
    """A magnifier glides over a page; the line under its glass shows bright."""
    faint = mix(color, BG, 0.66)
    x0, y0, w, h, ys = _sheet(c, x - s * 0.08, y, s, faint, lines=5, line_col=mix(color, BG, 0.72))
    a = t * 1.25
    cx = x + s * (0.5 + 0.13 * math.cos(a))
    cy = y + s * (0.46 + 0.11 * math.sin(2 * a))
    r = s * 0.18
    _oval(c, cx - r, cy - r, cx + r, cy + r, fill=_soft(color, 0.86), outline="")
    near = min(ys, key=lambda ly: abs(ly - cy))
    if abs(near - cy) < r * 0.75:
        half = math.sqrt(max(0.0, r * r * 0.7 - (near - cy) ** 2))
        _line(c, cx - half, near, cx + half, near, fill=color, width=max(2, s / 18), capstyle="round")
    lw = max(2, s / 15)
    _oval(c, cx - r, cy - r, cx + r, cy + r, outline=color, width=lw)
    _arc(c, cx - r * 0.66, cy - r * 0.66, cx + r * 0.66, cy + r * 0.66, start=105, extent=60, style="arc",
                 outline=_lit(color, 0.6), width=max(1, s / 30))
    hx, hy = cx + r * 0.72, cy + r * 0.72
    _line(c, hx, hy, hx + s * 0.17, hy + s * 0.17, fill=color, width=max(3, s / 9), capstyle="round")


def _pencil(c, px, py, s, color, angle=-0.72):
    """A pencil whose tip is at (px, py), lying at `angle`."""
    L, W = s * 0.42, s * 0.085
    body = [(px + s * 0.06, py - W / 2), (px + L, py - W / 2), (px + L, py + W / 2), (px + s * 0.06, py + W / 2)]
    band = [(px + L - s * 0.07, py - W / 2), (px + L, py - W / 2), (px + L, py + W / 2),
            (px + L - s * 0.07, py + W / 2)]
    tip = [(px, py), (px + s * 0.06, py - W / 2), (px + s * 0.06, py + W / 2)]
    lead = [(px, py), (px + s * 0.022, py - W * 0.18), (px + s * 0.022, py + W * 0.18)]
    _poly(c, _flat(_rot(body, px, py, angle)), fill=color, outline=mix(color, BG, 0.3), width=1,
                     joinstyle="round")
    _poly(c, _flat(_rot(band, px, py, angle)), fill=_lit(color, 0.55), outline="")
    _poly(c, _flat(_rot(tip, px, py, angle)), fill=mix(color, "#f3dcc0", 0.6), outline="")
    _poly(c, _flat(_rot(lead, px, py, angle)), fill=BG, outline="")


def icon_edit(c, x, y, s, t, color):
    """Lines are written onto a page by a pencil that follows its own stroke."""
    n = 4
    phase = (t * 0.55) % 1.0
    x0, y0, w, h, ys = _sheet(c, x - s * 0.06, y, s, color, lines=n, line_col=None)
    shown = phase * n
    i = min(n - 1, int(shown))
    frac = ease(shown - int(shown)) if shown < n else 1.0
    lw = max(1.5, s / 22)
    for j, ly in enumerate(ys):
        x_end = x0 + w * (0.83 if j % 3 != 2 else 0.58)
        if j < i:
            _line(c, x0 + w * 0.17, ly, x_end, ly, fill=color, width=lw, capstyle="round")
        else:
            _line(c, x0 + w * 0.17, ly, x_end, ly, fill=mix(color, BG, 0.72), width=lw, capstyle="round")
    x_end = x0 + w * (0.83 if i % 3 != 2 else 0.58)
    px = x0 + w * 0.17 + (x_end - x0 - w * 0.17) * frac
    py = ys[i] + math.sin(t * 16) * s * 0.008
    _line(c, x0 + w * 0.17, ys[i], px, ys[i], fill=_lit(color, 0.25), width=lw * 1.15, capstyle="round")
    _pencil(c, px, py, s, color)


# The two gears of the "building" picture really mesh. Two gears fit when their teeth are the same size (the same
# module: pitch radius / teeth), their centres are the two pitch radii apart, they turn at speeds that pass the same
# number of teeth per second in opposite directions, and a tooth of one meets a gap of the other on the line between
# the centres. The look is the owner's choice: 8 and 6 broad, low teeth (a quarter of a tooth step wide at the top,
# three quarters at the foot), as the picture had them from the start; only the small gear's size, the distance
# and the timing were set right. Measured: over a whole tooth step the two outlines never overlap
# (tools/test_60.py checks it).
GEAR_TEETH = (8, 6)
GEAR_SHAPE = {"add": 0.5, "ded": 0.65, "tip": 0.25, "root": 0.75}


def gear_points(cx, cy, pitch_r, teeth, angle, add=0.5, ded=0.65, tip=0.25, root=0.75):
    """The outline of a gear with a tooth centred at `angle`. pitch_r: the radius two meshing gears touch at. With
    m = 2 * pitch_r / teeth, a tooth stands add * m above that circle and reaches ded * m below it; it is `tip` of a
    tooth step wide at its top and `root` at its foot."""
    m = 2.0 * pitch_r / teeth
    ro, rr = pitch_r + add * m, pitch_r - ded * m
    step = 2 * math.pi / teeth
    pts = []
    for i in range(teeth):
        a = angle + i * step
        for r, da in ((rr, -root / 2), (ro, -tip / 2), (ro, tip / 2), (rr, root / 2), (rr, 0.5)):
            pts.append((cx + r * math.cos(a + da * step), cy + r * math.sin(a + da * step)))
    return pts


def gear_pair(x, y, s, turn):
    """The two meshing gears of the picture in a box of size s at (x, y), the big one turned by `turn` radians:
    [(centre x, centre y, pitch radius, teeth, angle), ...] for gear_points."""
    n1, n2 = GEAR_TEETH
    p1 = s * 0.24
    p2 = p1 * n2 / float(n1)
    phi = math.radians(37.4)                    # where the small gear sits, seen from the big one
    x1, y1 = x + s * 0.36, y + s * 0.40
    x2, y2 = x1 + (p1 + p2) * math.cos(phi), y1 + (p1 + p2) * math.sin(phi)
    # a tooth of the big gear points at the small one when turn is 0; the small gear then shows it a gap, and turns
    # the other way by the same number of teeth
    return [(x1, y1, p1, n1, phi + turn),
            (x2, y2, p2, n2, phi + math.pi + math.pi / n2 - turn * n1 / float(n2))]


def _gear(c, cx, cy, pitch_r, teeth, angle, color, width, fill):
    _poly(c, _flat(gear_points(cx, cy, pitch_r, teeth, angle, **GEAR_SHAPE)), fill=fill, outline=color,
                     width=width, joinstyle="round")
    hub = pitch_r * 0.42
    _oval(c, cx - hub, cy - hub, cx + hub, cy + hub, outline=color, width=width, fill=mix(color, BG, 0.55))
    hole = pitch_r * 0.17
    _oval(c, cx - hole, cy - hole, cx + hole, cy + hole, outline="", fill=BG)


def icon_build(c, x, y, s, t, color):
    """Two meshing gears turn; a bar below sweeps while it builds."""
    w = max(1, s / 30)
    (a, b) = gear_pair(x, y - s * 0.03, s, t * 1.25)
    _gear(c, *(a + (color, w, _soft(color, 0.62))))
    _gear(c, *(b + (color, w, _soft(color, 0.78))))
    bx0, bx1, by = x + s * 0.12, x + s * 0.88, y + s * 0.93
    bw = max(3, s / 13)
    _line(c, bx0, by, bx1, by, fill=mix(color, BG, 0.78), width=bw, capstyle="round")
    u = (t * 0.45) % 1.0
    head = bx0 + (bx1 - bx0) * ease(min(1.0, u * 1.25))
    tail = bx0 + (bx1 - bx0) * ease(max(0.0, u * 1.25 - 0.25))
    if head - tail > 1:
        _line(c, tail, by, head, by, fill=color, width=bw, capstyle="round")


def _tick(c, x0, cy, b, color, width, k=1.0):
    """A check mark in a box of size b at (x0, cy), grown to k (0..1) of its stroke."""
    p1, p2, p3 = (x0 + b * 0.22, cy + b * 0.02), (x0 + b * 0.42, cy + b * 0.24), (x0 + b * 0.8, cy - b * 0.24)
    if k <= 0.5:
        u = k / 0.5
        _line(c, p1[0], p1[1], p1[0] + (p2[0] - p1[0]) * u, p1[1] + (p2[1] - p1[1]) * u, fill=color,
                      width=width, capstyle="round")
    else:
        u = (k - 0.5) / 0.5
        _line(c, p1[0], p1[1], p2[0], p2[1], p2[0] + (p3[0] - p2[0]) * u, p2[1] + (p3[1] - p2[1]) * u,
                      fill=color, width=width, capstyle="round", joinstyle="round")


def icon_test(c, x, y, s, t, color):
    """A checklist: each box spins while its test runs, then fills with a check that draws itself."""
    n = 3
    cycle = (t * 0.7) % (n + 1)
    done = int(cycle)
    within = cycle - done
    b = s * 0.2
    for i in range(n):
        cy = y + s * (0.22 + 0.28 * i)
        bx = x + s * 0.1
        line_col = mix(color, BG, 0.7)
        _line(c, bx + b * 1.5, cy, x + s * (0.9 if i % 2 == 0 else 0.74), cy, fill=line_col,
                      width=max(2, s / 18), capstyle="round")
        if i < done or (i == done and within > 0.55):
            k = 1.0 if i < done else ease((within - 0.55) / 0.45)
            rrect(c, bx, cy - b / 2, bx + b, cy + b / 2, b * 0.28, fill=color, outline=color, width=1)
            _tick(c, bx, cy, b, BG, max(2, s / 18), k)
            if i < done:
                _line(c, bx + b * 1.5, cy, x + s * (0.9 if i % 2 == 0 else 0.74), cy, fill=color,
                              width=max(2, s / 18), capstyle="round")
        elif i == done:
            rrect(c, bx, cy - b / 2, bx + b, cy + b / 2, b * 0.28, fill=_soft(color, 0.82), outline=color,
                  width=max(1, s / 34))
            a = (t * 360 * 1.1) % 360
            _arc(c, bx + b * 0.2, cy - b * 0.3, bx + b * 0.8, cy + b * 0.3, start=a, extent=260, style="arc",
                         outline=color, width=max(1.5, s / 26))
        else:
            rrect(c, bx, cy - b / 2, bx + b, cy + b / 2, b * 0.28, fill="", outline=mix(color, BG, 0.55),
                  width=max(1, s / 34))


def icon_editor(c, x, y, s, t, color):
    """A solid, shaded cube turns in a viewport with a floor grid (the Unreal editor)."""
    lw = max(1, s / 36)
    frame = mix(color, BG, 0.55)
    rrect(c, x + s * 0.04, y + s * 0.1, x + s * 0.96, y + s * 0.9, s * 0.08, fill=mix(color, BG, 0.9),
          outline=frame, width=lw)
    for i, k in enumerate((0.45, 0.6, 0.75)):
        r = s * 0.025
        cx0 = x + s * (0.12 + 0.07 * i)
        _oval(c, cx0 - r, y + s * 0.18 - r, cx0 + r, y + s * 0.18 + r, fill=mix(color, BG, k), outline="")
    # the floor: lines that meet far away
    fy = y + s * 0.78
    for k in (-0.3, -0.15, 0.0, 0.15, 0.3):
        _line(c, x + s * (0.5 + k * 0.5), y + s * 0.6, x + s * (0.5 + k * 1.3), fy + s * 0.06,
                      fill=mix(color, BG, 0.82), width=lw)
    _line(c, x + s * 0.12, fy, x + s * 0.88, fy, fill=mix(color, BG, 0.82), width=lw)
    a, tilt = t * 0.8, 0.52
    verts = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
    proj, depth = [], []
    for vx, vy, vz in verts:
        x1, z1 = vx * math.cos(a) - vz * math.sin(a), vx * math.sin(a) + vz * math.cos(a)
        y1, z2 = vy * math.cos(tilt) - z1 * math.sin(tilt), vy * math.sin(tilt) + z1 * math.cos(tilt)
        k = 3.4 / (3.4 + z2)
        proj.append((x + s * 0.5 + x1 * k * s * 0.17, y + s * 0.5 + y1 * k * s * 0.17))
        depth.append(z2)
    faces = [((0, 1, 2, 3), (0, 0, -1)), ((4, 5, 6, 7), (0, 0, 1)), ((0, 1, 5, 4), (0, -1, 0)),
             ((3, 2, 6, 7), (0, 1, 0)), ((1, 2, 6, 5), (1, 0, 0)), ((0, 3, 7, 4), (-1, 0, 0))]
    shown = []
    for idx, (nx, ny, nz) in faces:
        x1, z1 = nx * math.cos(a) - nz * math.sin(a), nx * math.sin(a) + nz * math.cos(a)
        y1, z2 = ny * math.cos(tilt) - z1 * math.sin(tilt), ny * math.sin(tilt) + z1 * math.cos(tilt)
        if z2 < 0:                                  # it faces the viewer
            light = max(0.0, -(x1 * -0.45 + y1 * -0.75 + z2 * 0.5))
            shown.append((sum(depth[i] for i in idx), idx, light))
    for _d, idx, light in sorted(shown, reverse=True):
        fill = mix(mix(color, BG, 0.62), _lit(color, 0.15), min(1.0, light))
        _poly(c, _flat([proj[i] for i in idx]), fill=fill, outline=color, width=max(1, s / 40),
                         joinstyle="round")


def icon_vcs(c, x, y, s, t, color):
    """A branch leaves the main line and comes back; a commit travels along it to the newest commit."""
    w = max(2, s / 17)
    x1, x2 = x + s * 0.32, x + s * 0.68
    yb, ym, yt = y + s * 0.8, y + s * 0.5, y + s * 0.2
    faint = mix(color, BG, 0.58)
    _line(c, x1, y + s * 0.92, x1, y + s * 0.08, fill=faint, width=w, capstyle="round")
    branch = [(x1, yb), (x1, yb - s * 0.1), (x2, ym + s * 0.12), (x2, ym), (x2, ym - s * 0.12), (x1, yt + s * 0.1),
              (x1, yt)]
    _line(c, *_flat(branch), fill=color, width=w, smooth=True, capstyle="round")
    r = s * 0.068
    for cx, cy, col, filled in ((x1, yb, faint, False), (x1, ym, faint, False), (x2, ym, color, False),
                                (x1, yt, color, True)):
        _oval(c, cx - r, cy - r, cx + r, cy + r, fill=col if filled else BG, outline=col, width=w)
    u = ease((t * 0.45) % 1.0)
    # the point on the soft line: the same quadratic pieces Tk draws (midpoints of the segments as anchors)
    pts = branch
    mids = [((pts[i][0] + pts[i + 1][0]) / 2.0, (pts[i][1] + pts[i + 1][1]) / 2.0) for i in range(len(pts) - 1)]
    pieces = [(pts[0], pts[0], mids[0])] + [(mids[i], pts[i + 1], mids[i + 1]) for i in range(len(mids) - 1)] + \
        [(mids[-1], pts[-1], pts[-1])]
    k = u * len(pieces)
    i = min(len(pieces) - 1, int(k))
    f = k - i
    a0, a1, a2 = pieces[i]
    q = 1 - f
    px = q * q * a0[0] + 2 * q * f * a1[0] + f * f * a2[0]
    py = q * q * a0[1] + 2 * q * f * a1[1] + f * f * a2[1]
    _oval(c, px - r * 1.7, py - r * 1.7, px + r * 1.7, py + r * 1.7, fill=mix(color, BG, 0.72), outline="")
    _oval(c, px - r * 0.9, py - r * 0.9, px + r * 0.9, py + r * 0.9, fill=_lit(color, 0.35), outline="")


def icon_shell(c, x, y, s, t, color):
    """A terminal: a prompt, words being typed, a cursor that breathes."""
    lw = max(1, s / 32)
    rrect(c, x + s * 0.05, y + s * 0.13, x + s * 0.95, y + s * 0.87, s * 0.09, fill=mix(color, BG, 0.92),
          outline=mix(color, BG, 0.35), width=lw)
    _line(c, x + s * 0.05, y + s * 0.29, x + s * 0.95, y + s * 0.29, fill=mix(color, BG, 0.6), width=lw)
    for i, col in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        r = s * 0.028
        cx0 = x + s * (0.14 + 0.075 * i)
        _oval(c, cx0 - r, y + s * 0.21 - r, cx0 + r, y + s * 0.21 + r, fill=mix(col, BG, 0.25), outline="")
    w = max(2, s / 15)
    _line(c, x + s * 0.17, y + s * 0.43, x + s * 0.28, y + s * 0.52, x + s * 0.17, y + s * 0.61, fill=color,
                  width=w, capstyle="round", joinstyle="round")
    u = (t * 0.4) % 1.0
    typed = ease(min(1.0, u * 1.4))
    x_start, x_full = x + s * 0.36, x + s * 0.8
    x_now = x_start + (x_full - x_start) * typed
    if x_now - x_start > 1:
        _line(c, x_start, y + s * 0.52, x_now, y + s * 0.52, fill=mix(color, BG, 0.25), width=w,
                      capstyle="round")
    _line(c, x + s * 0.17, y + s * 0.73, x + s * 0.5, y + s * 0.73, fill=mix(color, BG, 0.75), width=w,
                  capstyle="round")
    blink = wave(t, 6.0)
    cx = x_now + s * 0.04
    _rect(c, cx, y + s * 0.45, cx + s * 0.06, y + s * 0.59, fill=mix(BG, color, blink), outline="")


def icon_web(c, x, y, s, t, color):
    """A globe turns; a small satellite circles it."""
    cx, cy, r = x + s * 0.5, y + s * 0.5, s * 0.34
    lw = max(1, s / 30)
    _oval(c, cx - r, cy - r, cx + r, cy + r, fill=_soft(color, 0.84), outline="")
    for k in (-0.55, 0.0, 0.55):
        hw = r * math.sqrt(1 - k * k)
        _line(c, cx - hw, cy + r * k, cx + hw, cy + r * k, fill=mix(color, BG, 0.55), width=lw)
    for i in range(4):
        ph = (t * 0.35 + i / 4.0) % 1.0
        rx = r * abs(math.cos(ph * math.pi))
        front = ph < 0.5
        if rx > 0.5:
            _oval(c, cx - rx, cy - r, cx + rx, cy + r, outline=color if front else mix(color, BG, 0.6),
                          width=lw)
    _oval(c, cx - r, cy - r, cx + r, cy + r, outline=color, width=max(2, s / 18))
    a = t * 1.3
    ox, oy = r * 1.32, r * 0.42
    orbit = [(cx + ox * math.cos(q), cy + oy * math.sin(q) - r * 0.12 * math.cos(q))
             for q in [i * math.pi / 12 for i in range(25)]]
    _line(c, *_flat(orbit), fill=mix(color, BG, 0.55), width=lw, smooth=True)
    sx, sy = cx + ox * math.cos(a), cy + oy * math.sin(a) - r * 0.12 * math.cos(a)
    q = s * 0.045
    _oval(c, sx - q, sy - q, sx + q, sy + q, fill=_lit(color, 0.35) if math.sin(a) > -0.2 else
                  mix(color, BG, 0.4), outline="")


def icon_plan(c, x, y, s, t, color):
    """A stepper: the line fills from step to step; the step in work breathes."""
    n = 4
    pos = (t * 0.55) % (n + 0.6)
    step = int(min(n, pos))
    nx = x + s * 0.2
    ys = [y + s * (0.14 + 0.72 * i / (n - 1)) for i in range(n)]
    lw = max(2, s / 18)
    _line(c, nx, ys[0], nx, ys[-1], fill=mix(color, BG, 0.7), width=lw, capstyle="round")
    fill_to = ys[0] + (ys[-1] - ys[0]) * (ease(min(1.0, pos / float(n - 1))) if pos < n else 1.0)
    _line(c, nx, ys[0], nx, fill_to, fill=color, width=lw, capstyle="round")
    r = s * 0.095
    for i, cy in enumerate(ys):
        if i < step:
            _oval(c, nx - r, cy - r, nx + r, cy + r, fill=color, outline="")
            _line(c, nx - r * 0.45, cy, nx - r * 0.1, cy + r * 0.35, nx + r * 0.5, cy - r * 0.35, fill=BG,
                          width=max(2, s / 26), capstyle="round", joinstyle="round")
        elif i == step:
            g = r * (1.35 + 0.45 * wave(t, 5))
            _oval(c, nx - g, cy - g, nx + g, cy + g, outline=mix(color, BG, 0.4 + 0.45 * wave(t, 5)),
                          width=max(1, s / 40))
            _oval(c, nx - r, cy - r, nx + r, cy + r, fill=color, outline="")
        else:
            _oval(c, nx - r, cy - r, nx + r, cy + r, fill=BG, outline=mix(color, BG, 0.5), width=lw)
        _line(c, x + s * 0.4, cy, x + s * (0.9 if i % 2 == 0 else 0.72), cy,
                      fill=_lit(color, 0.3) if i == step else mix(color, BG, 0.68 if i > step else 0.35),
                      width=max(2, s / 16), capstyle="round")


def _person(c, cx, cy, r, color, fill):
    """A person: a head and shoulders in a round frame."""
    _oval(c, cx - r, cy - r, cx + r, cy + r, fill=fill, outline=color, width=max(1.5, r / 6))
    hr = r * 0.32
    _oval(c, cx - hr, cy - r * 0.48 - hr, cx + hr, cy - r * 0.48 + hr, fill=color, outline="")
    _arc(c, cx - r * 0.62, cy + r * 0.02, cx + r * 0.62, cy + r * 1.1, start=0, extent=180, style="chord",
                 fill=color, outline="")


def icon_delegate(c, x, y, s, t, color):
    """The Director hands a sheet to a specialist along an arc."""
    r = s * 0.17
    ax, ay, bx, by = x + s * 0.2, y + s * 0.66, x + s * 0.8, y + s * 0.66
    lift = s * 0.4
    path = [(ax + (bx - ax) * u, ay - r * 0.9 - math.sin(math.pi * u) * lift) for u in [i / 16.0 for i in range(17)]]
    _line(c, *_flat(path), fill=mix(color, BG, 0.55), width=max(1, s / 32), dash=(2, 3), smooth=True)
    _person(c, ax, ay, r, mix(TEXT, BG, 0.2), _soft(TEXT, 0.86))
    _person(c, bx, by, r, color, _soft(color, 0.78))
    u = ease((t * 0.55) % 1.0)
    px, py = ax + (bx - ax) * u, ay - r * 0.9 - math.sin(math.pi * u) * lift
    q = s * (0.075 + 0.02 * math.sin(math.pi * u))
    rrect(c, px - q, py - q * 1.3, px + q, py + q * 1.3, q * 0.3, fill=_lit(color, 0.2), outline=BG, width=1)
    for k in (-0.45, 0.0, 0.45):
        _line(c, px - q * 0.5, py + q * k, px + q * 0.5, py + q * k, fill=mix(color, BG, 0.35),
                      width=max(1, s / 60))


def icon_wait(c, x, y, s, t, color):
    """A question: rings ripple out from it."""
    cx, cy = x + s * 0.5, y + s * 0.5
    for i in range(2):
        u = ((t * 0.55) + i * 0.5) % 1.0
        rr = s * (0.22 + 0.24 * u)
        _oval(c, cx - rr, cy - rr, cx + rr, cy + rr, outline=mix(color, BG, 0.25 + 0.75 * u),
                      width=max(1.5, s / 26))
    r = s * 0.25
    _oval(c, cx - r, cy - r, cx + r, cy + r, fill=_soft(color, 0.72), outline=color, width=max(2, s / 18))
    c.create_text(cx, cy + s * 0.01, text="?", fill=color, font=("TkDefaultFont", -int(s * 0.32), "bold"))


def icon_blocked(c, x, y, s, t, color):
    """A shield with a cross; its edge glows."""
    cx, cy, r = x + s * 0.5, y + s * 0.5, s * 0.36
    pts = [(cx, cy - r), (cx + r * 0.88, cy - r * 0.62), (cx + r * 0.8, cy + r * 0.25), (cx, cy + r),
           (cx - r * 0.8, cy + r * 0.25), (cx - r * 0.88, cy - r * 0.62)]
    glow = wave(t, 3.5)
    _poly(c, _flat(_rot([(cx + (px - cx) * 1.12, cy + (py - cy) * 1.12) for px, py in pts], cx, cy, 0)),
                     outline=mix(color, BG, 0.5 + 0.4 * (1 - glow)), fill="", width=max(1, s / 30), smooth=True)
    _poly(c, _flat(pts), outline=color, fill=_soft(color, 0.72), width=max(2, s / 18), smooth=True)
    q = r * 0.3
    w = max(2.5, s / 13)
    _line(c, cx - q, cy - q, cx + q, cy + q, fill=color, width=w, capstyle="round")
    _line(c, cx - q, cy + q, cx + q, cy - q, fill=color, width=w, capstyle="round")


def icon_think(c, x, y, s, t, color):
    """A thought: a cloud with three dots in a wave, and two small bubbles below it."""
    cx, cy = x + s * 0.52, y + s * 0.42
    fill, edge = _soft(color, 0.8), mix(color, BG, 0.35)
    lobes = ((-0.2, 0.04, 0.16), (-0.06, -0.08, 0.19), (0.12, -0.06, 0.17), (0.22, 0.06, 0.14), (0.0, 0.1, 0.18))
    for dx, dy, rr in lobes:                    # the outline first, then the fill over it: one soft shape
        g = s * rr + max(1.5, s / 40)
        _oval(c, cx + s * dx - g, cy + s * dy - g, cx + s * dx + g, cy + s * dy + g, fill=edge, outline="")
    for dx, dy, rr in lobes:
        _oval(c, cx + s * dx - s * rr, cy + s * dy - s * rr, cx + s * dx + s * rr, cy + s * dy + s * rr,
                      fill=fill, outline="")
    for k, (dx, dy, rr) in enumerate(((-0.26, 0.34, 0.055), (-0.36, 0.45, 0.035))):
        g = s * rr
        _oval(c, cx + s * dx - g, cy + s * dy - g, cx + s * dx + g, cy + s * dy + g, fill=fill, outline=edge,
                      width=max(1, s / 50))
    for i in range(3):
        k = wave(t, 5, -i * 0.9)
        r = s * (0.042 + 0.016 * k)
        px = cx + s * (-0.14 + 0.14 * i)
        py = cy + s * 0.02 - s * 0.05 * k
        _oval(c, px - r, py - r, px + r, py + r, fill=mix(color, _lit(color, 0.5), k), outline="")


def icon_idle(c, x, y, s, t, color):
    """Nothing to do: a ring with a core that breathes."""
    cx, cy = x + s * 0.5, y + s * 0.5
    k = wave(t, 1.2)
    _oval(c, cx - s * 0.32, cy - s * 0.32, cx + s * 0.32, cy + s * 0.32, outline=mix(color, BG, 0.4),
                  width=max(1, s / 30))
    r = s * (0.11 + 0.04 * k)
    _oval(c, cx - r * 1.7, cy - r * 1.7, cx + r * 1.7, cy + r * 1.7, fill=mix(color, BG, 0.75), outline="")
    _oval(c, cx - r, cy - r, cx + r, cy + r, fill=color, outline="")


def icon_done(c, x, y, s, t, color):
    """Done: a filled disc with a check."""
    cx, cy, r = x + s * 0.5, y + s * 0.5, s * 0.34
    _oval(c, cx - r * 1.18, cy - r * 1.18, cx + r * 1.18, cy + r * 1.18, outline=mix(color, BG, 0.7),
                  width=max(1, s / 30))
    _oval(c, cx - r, cy - r, cx + r, cy + r, fill=_soft(color, 0.7), outline=color, width=max(2, s / 18))
    _line(c, cx - r * 0.45, cy + r * 0.02, cx - r * 0.1, cy + r * 0.38, cx + r * 0.5, cy - r * 0.34,
                  fill=color, width=max(2.5, s / 11), capstyle="round", joinstyle="round")


def icon_say(c, x, y, s, t, color):
    """The agent's own words: a speech bubble with dots that type."""
    x0, y0, x1, y1 = x + s * 0.12, y + s * 0.18, x + s * 0.88, y + s * 0.68
    lw = max(1.5, s / 24)
    pts = rrect_points(x0, y0, x1, y1, s * 0.14)
    _poly(c, pts, smooth=True, fill=_soft(color, 0.84), outline=color, width=lw)
    _poly(c, x + s * 0.26, y1 - lw, x + s * 0.42, y1 - lw, x + s * 0.24, y + s * 0.86, fill=_soft(color, 0.84),
                     outline="")
    _line(c, x + s * 0.26, y1, x + s * 0.24, y + s * 0.86, x + s * 0.42, y1, fill=color, width=lw,
                  capstyle="round", joinstyle="round")
    for i in range(3):
        k = wave(t, 5.5, -i * 0.8)
        r = s * (0.036 + 0.014 * k)
        cx = x + s * (0.36 + 0.14 * i)
        cy = y + s * 0.43 - s * 0.025 * k
        _oval(c, cx - r, cy - r, cx + r, cy + r, fill=mix(color, BG, 0.3 * (1 - k)), outline="")


def icon_quiet(c, x, y, s, t, color):
    """No news from the agent: a ring with a pause mark, standing still."""
    cx, cy = x + s * 0.5, y + s * 0.5
    _oval(c, cx - s * 0.32, cy - s * 0.32, cx + s * 0.32, cy + s * 0.32, fill=_soft(color, 0.85),
                  outline=color, width=max(1, s / 24))
    for dx in (-0.085, 0.085):
        _line(c, cx + s * dx, cy - s * 0.12, cx + s * dx, cy + s * 0.12, fill=color, width=max(2.5, s / 11),
                      capstyle="round")


ICONS = {"read": icon_read, "search": icon_search, "edit": icon_edit, "build": icon_build, "test": icon_test,
         "editor": icon_editor, "vcs": icon_vcs, "shell": icon_shell, "web": icon_web, "plan": icon_plan,
         "delegate": icon_delegate, "wait": icon_wait, "blocked": icon_blocked, "think": icon_think,
         "idle": icon_idle, "done": icon_done, "say": icon_say, "quiet": icon_quiet}


def glyph(c, kind, cx, cy, r, color):
    """7.2: the small, still sign of a kind of work (rows, chips): the same ideas as the pictures, in a few strokes
    that read at 12 pixels."""
    w = max(1.2, r / 4.2)
    k = kind if kind in ICONS else "think"
    if k in ("read", "edit", "search"):
        x0, y0, x1, y1 = cx - r * 0.62, cy - r * 0.85, cx + r * 0.62, cy + r * 0.85
        fold = r * 0.4
        _line(c, x1 - fold, y0, x0, y0, x0, y1, x1, y1, x1, y0 + fold, x1 - fold, y0, x1 - fold, y0 + fold,
                      x1, y0 + fold, fill=color, width=w, joinstyle="round", capstyle="round")
        if k == "read":
            for dy in (-0.15, 0.25):
                _line(c, x0 + r * 0.32, cy + r * dy, x1 - r * 0.32, cy + r * dy, fill=color, width=w,
                              capstyle="round")
        elif k == "edit":
            _line(c, cx - r * 0.2, cy + r * 0.45, cx + r * 0.75, cy - r * 0.5, fill=color, width=w * 1.5,
                          capstyle="round")
        else:
            q = r * 0.36
            _oval(c, cx - q - r * 0.1, cy - q, cx + q - r * 0.1, cy + q, outline=color, width=w)
            _line(c, cx + q * 0.55, cy + q * 0.7, cx + r * 0.65, cy + r * 0.65, fill=color, width=w * 1.3,
                          capstyle="round")
    elif k == "build":
        _poly(c, _flat(gear_points(cx, cy, r * 0.62, 8, 0.0, **GEAR_SHAPE)), fill="", outline=color, width=w,
                         joinstyle="round")
        q = r * 0.25
        _oval(c, cx - q, cy - q, cx + q, cy + q, outline=color, width=w)
    elif k in ("test", "done"):
        if k == "test":
            rrect(c, cx - r * 0.75, cy - r * 0.75, cx + r * 0.75, cy + r * 0.75, r * 0.3, outline=color, width=w)
        else:
            _oval(c, cx - r * 0.8, cy - r * 0.8, cx + r * 0.8, cy + r * 0.8, outline=color, width=w)
        _line(c, cx - r * 0.38, cy + r * 0.02, cx - r * 0.08, cy + r * 0.32, cx + r * 0.42, cy - r * 0.3,
                      fill=color, width=w * 1.3, capstyle="round", joinstyle="round")
    elif k == "editor":
        top = [(cx, cy - r * 0.85), (cx + r * 0.78, cy - r * 0.42), (cx, cy), (cx - r * 0.78, cy - r * 0.42)]
        _poly(c, _flat(top), fill=mix(color, BG, 0.6), outline="")
        _line(c, cx, cy - r * 0.85, cx + r * 0.78, cy - r * 0.42, cx + r * 0.78, cy + r * 0.42, cx, cy + r * 0.85,
                      cx - r * 0.78, cy + r * 0.42, cx - r * 0.78, cy - r * 0.42, cx, cy - r * 0.85, fill=color,
                      width=w, joinstyle="round")
        _line(c, cx - r * 0.78, cy - r * 0.42, cx, cy, cx + r * 0.78, cy - r * 0.42, fill=color, width=w)
        _line(c, cx, cy, cx, cy + r * 0.85, fill=color, width=w)
    elif k == "vcs":
        q = r * 0.24
        for px, py in ((cx - r * 0.4, cy - r * 0.6), (cx - r * 0.4, cy + r * 0.6), (cx + r * 0.45, cy - r * 0.15)):
            _oval(c, px - q, py - q, px + q, py + q, outline=color, width=w)
        _line(c, cx - r * 0.4, cy - r * 0.36, cx - r * 0.4, cy + r * 0.36, fill=color, width=w)
        _line(c, cx + r * 0.45, cy + r * 0.09, cx + r * 0.45, cy + r * 0.25, cx - r * 0.16, cy + r * 0.45,
                      fill=color, width=w, smooth=True)
    elif k == "shell":
        rrect(c, cx - r * 0.9, cy - r * 0.72, cx + r * 0.9, cy + r * 0.72, r * 0.22, outline=color, width=w)
        _line(c, cx - r * 0.5, cy - r * 0.25, cx - r * 0.18, cy, cx - r * 0.5, cy + r * 0.25, fill=color,
                      width=w, capstyle="round", joinstyle="round")
        _line(c, cx + r * 0.02, cy + r * 0.28, cx + r * 0.5, cy + r * 0.28, fill=color, width=w,
                      capstyle="round")
    elif k == "web":
        _oval(c, cx - r * 0.8, cy - r * 0.8, cx + r * 0.8, cy + r * 0.8, outline=color, width=w)
        _oval(c, cx - r * 0.35, cy - r * 0.8, cx + r * 0.35, cy + r * 0.8, outline=color, width=w)
        _line(c, cx - r * 0.8, cy, cx + r * 0.8, cy, fill=color, width=w)
    elif k == "plan":
        for i, dy in enumerate((-0.55, 0.0, 0.55)):
            q = r * 0.14
            _oval(c, cx - r * 0.7 - q, cy + r * dy - q, cx - r * 0.7 + q, cy + r * dy + q, fill=color,
                          outline="")
            _line(c, cx - r * 0.3, cy + r * dy, cx + r * (0.8 if i != 1 else 0.5), cy + r * dy, fill=color,
                          width=w, capstyle="round")
    elif k == "delegate":
        q = r * 0.26
        _oval(c, cx - r * 0.8 - q, cy + r * 0.3 - q, cx - r * 0.8 + q, cy + r * 0.3 + q, outline=color, width=w)
        _oval(c, cx + r * 0.8 - q, cy + r * 0.3 - q, cx + r * 0.8 + q, cy + r * 0.3 + q, fill=color,
                      outline=color, width=w)
        _line(c, cx - r * 0.55, cy, cx, cy - r * 0.55, cx + r * 0.55, cy, fill=color, width=w, smooth=True,
                      arrow="last", arrowshape=(r * 0.35, r * 0.4, r * 0.18))
    elif k == "wait":
        _oval(c, cx - r * 0.8, cy - r * 0.8, cx + r * 0.8, cy + r * 0.8, outline=color, width=w)
        c.create_text(cx, cy, text="?", fill=color, font=("TkDefaultFont", -max(7, int(r * 1.2)), "bold"))
    elif k == "blocked":
        pts = [(cx, cy - r * 0.85), (cx + r * 0.75, cy - r * 0.5), (cx + r * 0.68, cy + r * 0.25), (cx, cy + r * 0.85),
               (cx - r * 0.68, cy + r * 0.25), (cx - r * 0.75, cy - r * 0.5)]
        _poly(c, _flat(pts), outline=color, fill="", width=w, smooth=True)
        q = r * 0.25
        _line(c, cx - q, cy - q, cx + q, cy + q, fill=color, width=w, capstyle="round")
        _line(c, cx - q, cy + q, cx + q, cy - q, fill=color, width=w, capstyle="round")
    elif k == "say":
        rrect(c, cx - r * 0.85, cy - r * 0.7, cx + r * 0.85, cy + r * 0.45, r * 0.3, outline=color, width=w)
        _line(c, cx - r * 0.45, cy + r * 0.45, cx - r * 0.55, cy + r * 0.85, cx - r * 0.1, cy + r * 0.45,
                      fill=color, width=w, joinstyle="round")
    elif k in ("quiet", "idle"):
        _oval(c, cx - r * 0.8, cy - r * 0.8, cx + r * 0.8, cy + r * 0.8, outline=color, width=w)
        if k == "quiet":
            for dx in (-0.22, 0.22):
                _line(c, cx + r * dx, cy - r * 0.32, cx + r * dx, cy + r * 0.32, fill=color, width=w * 1.3,
                              capstyle="round")
        else:
            q = r * 0.25
            _oval(c, cx - q, cy - q, cx + q, cy + q, fill=color, outline="")
    else:                                           # think
        for i in range(3):
            q = r * 0.17
            px = cx + r * (-0.55 + 0.55 * i)
            _oval(c, px - q, cy - q, px + q, cy + q, fill=color, outline="")


def mini_icon(c, kind, x, y, s, color):
    """The small still mark of a kind of work, for the list of steps (7.2: a tinted tile with the kind's sign)."""
    rrect(c, x, y + s * 0.06, x + s * 0.88, y + s * 0.94, s * 0.24, fill=mix(color, CARD, 0.8), outline="")
    glyph(c, kind, x + s * 0.44, y + s * 0.5, s * 0.3, color)


# ------------------------------------------------------------------------------------------------ 7.3: pictures
# The window's pictures are made once, by tools/art/build_art.py with a real drawing library, and shipped as text
# beside this file: overlay_art_64.txt, overlay_art_96.txt and overlay_art_128.txt hold every kind's animation as one
# strip of its frames side by side, laid on BG_TOP (the window is that colour behind its headline: GROUND_FLAT) and
# stored as zlib-compressed PPM, which Tk reads fast; overlay_art_small.txt holds the small signs of the list rows
# (PNG, with see-through edges). The window only shows them: Tk reads a strip once, and a frame is copied out of it
# into the one picture on the canvas, ART_FPS times a second. Where the files are missing or Tk cannot read them,
# the window draws the 7.2 pictures instead.
ART_SIZES = (64, 96, 128)               # tile sizes of the animations (tools/art/build_art.py SIZES)
ART_SMALL = (10, 12, 14, 16, 19, 22, 26, 30)    # tile sizes of the small signs (build_art.py SMALL)
ART_FPS = 30                            # frames a second the animations were made at
ART_KEEP = 4                            # kinds whose frames stay ready: switching back to one of them costs nothing
ART_MARGIN = 0.12                       # the glow around a tile, as a share of the tile (tools/art/style.py MARGIN)
ART_FILE = "overlay_art_%d.txt"
GROUND_FLAT = 200                       # the window is BG_TOP this far down (times the scale), under the headline's
GROUND_BANDS = 24                       # picture; below, its gradient in this many bands (a step is one shade at most)
ART_SMALL_FILE = "overlay_art_small.txt"


def art_size(box):
    """The animation size for a tile box of `box` pixels: the nearest of ART_SIZES that is at most a tenth bigger
    than the box (a bigger one would cover the text beside it), or None when the box is smaller than all of them."""
    fit = [z for z in ART_SIZES if z <= box * 1.1]
    return min(fit, key=lambda z: abs(z - box)) if fit else None


def small_size(box):
    """The small sign's tile size for a box of `box` pixels: the biggest of ART_SMALL that fits (else the smallest)."""
    fit = [z for z in ART_SMALL if z <= box + 0.5]
    return max(fit) if fit else ART_SMALL[0]


class Art(object):
    """7.3: the pictures of tools/art/build_art.py. A kind's strip is read when it is first shown (about a tenth of
    a second) and the last ART_KEEP are kept; a small sign is read once. Any way of failing (no file, a damaged
    one, a Tk without PNG) gives None, and the caller draws the 7.2 picture."""

    def __init__(self, folder):
        self.folders = [folder, os.path.join(folder, "art")]     # installed: beside overlay.py; in the kit's tree:
        self.index = {}             # file -> {picture name: (where its base64 line starts, frames, picture size)}
        self.strips = []            # [((kind, size), entry)], the newest last; entry = [strip, frames, size, display]
        self.smalls = {}            # (kind, tile) -> picture
        self.failed = set()         # pictures that could not be made: not tried again
        self.loads = []             # milliseconds each strip took to read

    def _path(self, name):
        for folder in self.folders:
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                return path
        return None

    def _index(self, name):
        if name not in self.index:
            found = {}
            path = self._path(name)
            if path:
                with open(path, "rb") as f:
                    while True:
                        line = f.readline()
                        if not line:
                            break
                        if line.startswith(b"@"):
                            parts = line[1:].split()
                            if len(parts) == 3:
                                found[parts[0].decode("ascii", "replace")] = (f.tell(), int(parts[1]), int(parts[2]))
            self.index[name] = found
        return self.index[name]

    def _data(self, name, picture):
        """The base64 text of a picture, with its frame count and size; ("", 0, 0) when there is none."""
        try:
            where = self._index(name).get(picture)
            if not where:
                return "", 0, 0
            with open(self._path(name), "rb") as f:
                f.seek(where[0])
                return f.readline().strip().decode("ascii"), where[1], where[2]
        except (OSError, ValueError):
            return "", 0, 0

    def frames(self, tk, master, kind, size):
        """The animation of `kind` at tile `size`: [strip, frames, picture size, display picture], or None."""
        key = (kind, size)
        for i, (k, entry) in enumerate(self.strips):
            if k == key:
                self.strips.append(self.strips.pop(i))
                return entry
        if key in self.failed:
            return None
        t0 = time.time()
        try:
            data, n, px = self._data(ART_FILE % size, kind)
            if not data or n < 1:
                raise ValueError("no picture")
            ppm = zlib.decompress(base64.b64decode(data))
            if not ppm.startswith(b"P6") or len(ppm) < n * px * px * 3:
                raise ValueError("a damaged picture")
            # put, not data=: Tk keeps an image's -data, which would hold the whole strip a second time
            strip = tk.PhotoImage(master=master, width=n * px, height=px)
            strip.tk.call(str(strip), "put", ppm, "-format", "ppm")
            entry = [strip, n, px, tk.PhotoImage(master=master, width=px, height=px)]
        except Exception:  # noqa: BLE001 - no file, a damaged one, a Tk without PNG: the 7.2 picture is drawn
            self.failed.add(key)
            return None
        self.strips.append((key, entry))
        del self.strips[:-ART_KEEP]
        self.loads.append((time.time() - t0) * 1000.0)
        return entry

    @staticmethod
    def show(entry, i):
        """Put frame i (counted round the loop) into the entry's display picture."""
        strip, n, px, disp = entry
        i = int(i) % n
        disp.tk.call(str(disp), "copy", str(strip), "-from", i * px, 0, (i + 1) * px, px, "-compositingrule", "set")

    def small(self, tk, master, kind, tile):
        """The small still sign of `kind` at `tile` (one of ART_SMALL), or None."""
        key = (kind, tile)
        if key not in self.smalls:
            if key in self.failed:
                return None
            try:
                data = self._data(ART_SMALL_FILE, "%s_%d" % key)[0]
                if not data:
                    raise ValueError("no picture")
                self.smalls[key] = tk.PhotoImage(master=master, data=data, format="png")
            except Exception:  # noqa: BLE001
                self.failed.add(key)
                return None
        return self.smalls[key]


def gradient_image(tk, master, w, h, colors):
    """A w x h picture whose rows have the given colours (top first): one column, widened by Tk itself."""
    col = tk.PhotoImage(master=master, width=1, height=h)
    col.put(" ".join("{%s}" % c for c in colors))
    img = tk.PhotoImage(master=master, width=w, height=h)
    img.tk.call(str(img), "copy", str(col), "-zoom", w, 1)
    return img


def box_image(tk, master, w, h, r, top, bottom, under):
    """7.3: a box with round corners whose colour runs from `top` to `bottom`, its top edge a little lit. The
    corners are painted with under(row), the colour of the ground under that row, and their edge pixels mixed
    with it, so the box sits on that ground with smooth corners (Tk's put cannot write see-through pixels)."""
    rows = [mix(top, bottom, y / float(max(1, h - 1))) for y in range(h)]
    rows[0] = mix(rows[0], "#ffffff", 0.07)
    if h > 2:
        rows[1] = mix(rows[1], "#ffffff", 0.03)
    img = gradient_image(tk, master, w, h, rows)
    r = max(0.0, min(float(r), w / 2.0, h / 2.0))
    for j in range(int(math.ceil(r))):
        dy = r - (j + 0.5)
        inset = r - math.sqrt(max(0.0, r * r - dy * dy))
        full = int(inset)
        cover = 1.0 - (inset - full)
        for y in (j, h - 1 - j):
            ground = under(y)
            if full > 0:
                img.put(ground, to=(0, y, full, y + 1))
                img.put(ground, to=(w - full, y, w, y + 1))
            edge = mix(ground, rows[y], cover)
            img.put(edge, to=(full, y, full + 1, y + 1))
            img.put(edge, to=(w - 1 - full, y, w - full, y + 1))
    return img


# ------------------------------------------------------------------------------------------------ 7.4: smooth shapes
# Tk's canvas draws its own shapes (circles, lines, polygons, arcs) with stepped edges: a pixel is either the shape's
# colour or not, so a curve or a slanted line shows stairs next to the pictures. Where the window can show pictures,
# each such shape is drawn here instead, into a small picture whose edge pixels are partly see-through (how much of
# the pixel the shape covers), and Tk lays that picture on whatever is under it: the shape's edge blends in, as the
# pictures' edges do (a drawing's still part goes into one picture per canvas, a frame's moving parts into solid
# pictures on it: see Smooth). Python's standard library only: the covered share of each pixel is worked
# out exactly for filled shapes (the area under each edge, row by row) and from the distance to the line for strokes;
# the picture is a PNG (zlib + struct) that Tk reads. A shape is made once and kept: the next drawings, and the
# frames of a moving part, show the kept picture (positions are kept to SMOOTH_STEP of a pixel, so a shape that moves
# by less, or comes back to a place, reuses its picture). Where pictures cannot be shown (the tests' stand-in Tk, a
# Tk that fails to read one), the canvas's own shapes are drawn, as before.
SMOOTH_STEP = 4             # positions are kept to a quarter of a pixel
SMOOTH_STEP_MOVING = 2      # a moving part's to half a pixel, and its colour to SMOOTH_SHADE: its frames repeat
SMOOTH_SHADE = 8            # (a dot that runs along a line comes back to the same few pictures)
SMOOTH_KEEP = 700           # still shapes' pictures kept between drawings
SMOOTH_KEEP_MOVING = 2000   # moving parts' pictures kept between frames (most are a few pixels: about 4 MB)
SMOOTH_MASKS = 4000         # shapes' covered shares kept (a shape in another colour needs no new working out)
_SMOOTH = {}                # id(canvas) -> the Smooth that draws that canvas's shapes


def _ellipse_points(cx, cy, rx, ry, back=False):
    """An ellipse as a polygon fine enough that no chord strays from the curve by a twentieth of a pixel."""
    n = max(12, int(math.ceil(math.pi * (rx + ry) / 1.3)))
    pts = [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]
    return pts[::-1] if back else pts


def _box_points(x0, y0, x1, y1, r, back=False):
    """A rectangle with round corners of radius r as a polygon (the corners as fine as the ellipse's)."""
    r = max(0.0, min(r, (x1 - x0) / 2.0, (y1 - y0) / 2.0))
    if r < 0.05:
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    else:
        n = max(3, int(math.ceil(r * 0.9)) + 1)
        pts = []
        for cx, cy, a0 in ((x1 - r, y0 + r, -90.0), (x1 - r, y1 - r, 0.0), (x0 + r, y1 - r, 90.0),
                           (x0 + r, y0 + r, 180.0)):
            for i in range(n + 1):
                a = math.radians(a0 + 90.0 * i / n)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts[::-1] if back else pts


def _tk_curve(pts, closed):
    """The points of Tk's own smoothing (smooth=True): a parabola around each inner point, from the middle of the
    line before it to the middle of the line after it (an open curve starts and ends at its end points)."""
    if closed and len(pts) > 2 and pts[0] == pts[-1]:
        pts = pts[:-1]
    n = len(pts)
    if n < 3:
        return list(pts) + ([pts[0]] if closed and pts else [])
    mid = lambda a, b: ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)   # noqa: E731
    out = []
    spans = range(n) if closed else range(1, n - 1)
    for j in spans:
        p, prev, nxt = pts[j], pts[j - 1], pts[(j + 1) % n]
        a = mid(prev, p) if closed or j > 1 else prev
        b = mid(p, nxt) if closed or j < n - 2 else nxt
        size = math.hypot(p[0] - a[0], p[1] - a[1]) + math.hypot(b[0] - p[0], b[1] - p[1])
        steps = max(2, min(24, int(size / 1.5) + 1))
        for i in range(0 if not out else 1, steps + 1):
            u = i / float(steps)
            v = 1.0 - u
            out.append((v * v * a[0] + 2 * u * v * p[0] + u * u * b[0], v * v * a[1] + 2 * u * v * p[1] + u * u * b[1]))
    if closed:
        out.append(out[0])
    return out


def _arc_points(x0, y0, x1, y1, start, extent):
    """The points of Tk's arc: degrees counter-clockwise from three o'clock, on the ellipse of the box."""
    cx, cy, rx, ry = (x0 + x1) / 2.0, (y0 + y1) / 2.0, abs(x1 - x0) / 2.0, abs(y1 - y0) / 2.0
    n = max(4, int(math.ceil(abs(extent) / 360.0 * math.pi * (rx + ry) / 1.3)))
    return [(cx + rx * math.cos(math.radians(start + extent * i / n)), cy - ry * math.sin(math.radians(start + extent * i / n)))
            for i in range(n + 1)]


def _cover_fill(w, h, polygons):
    """How much of each pixel of a w x h picture the polygons cover (0..255 a pixel, row by row): the signed area
    under every edge, summed along the row (a polygon inside another and wound the other way cuts a hole)."""
    stride = w + 3
    acc = [0.0] * (stride * h)
    floor, ceil = math.floor, math.ceil
    for pts in polygons:
        n = len(pts)
        for i in range(n):
            xa, ya = pts[i]
            xb, yb = pts[(i + 1) % n]
            if abs(ya - yb) < 1e-9:
                continue
            if ya < yb:
                sign = 1.0
            else:
                sign = -1.0
                xa, ya, xb, yb = xb, yb, xa, ya
            dxdy = (xb - xa) / (yb - ya)
            x = xa
            if ya < 0:
                x -= ya * dxdy
            for y in range(max(0, int(ya)), min(h, int(ceil(yb)))):
                line = y * stride
                dy = min(y + 1.0, yb) - max(float(y), ya)
                xn = x + dxdy * dy
                d = dy * sign
                lo, hi = (x, xn) if x < xn else (xn, x)
                lo = max(0.0, lo)
                hi = max(lo, min(w + 1.0, hi))
                lf = floor(lo)
                li = int(lf)
                hc = ceil(hi)
                hi_i = int(hc)
                if hi_i <= li + 1:
                    xm = 0.5 * (lo + hi) - lf
                    acc[line + li] += d - d * xm
                    acc[line + li + 1] += d * xm
                else:
                    s = 1.0 / (hi - lo)
                    f0 = lo - lf
                    a0 = 0.5 * s * (1.0 - f0) * (1.0 - f0)
                    f1 = hi - hc + 1.0
                    am = 0.5 * s * f1 * f1
                    acc[line + li] += d * a0
                    if hi_i == li + 2:
                        acc[line + li + 1] += d * (1.0 - a0 - am)
                    else:
                        a1 = s * (1.5 - f0)
                        acc[line + li + 1] += d * (a1 - a0)
                        ds = d * s
                        for xi in range(line + li + 2, line + hi_i - 1):
                            acc[xi] += ds
                        a2 = a1 + (hi_i - li - 3) * s
                        acc[line + hi_i - 1] += d * (1.0 - a2 - am)
                    acc[line + hi_i] += d * am
                x = xn
    out = bytearray(w * h)
    from itertools import accumulate
    for y in range(h):
        row = accumulate(acc[y * stride:y * stride + w])
        out[y * w:(y + 1) * w] = bytes([v if v < 255 else 255 for v in (int(abs(a) * 255.0 + 0.5) for a in row)])
    return out


def _cover_stroke(w, h, pts, lw, round_ends=True, closed=False):
    """How much of each pixel a line of width lw through pts covers (0..255): from each pixel's distance to the
    nearest piece of the line, so the joins are round and nothing is counted twice."""
    cov = [0.0] * (w * h)
    hw = lw / 2.0
    reach = hw + 1.0
    most = min(1.0, lw)                     # a line thinner than a pixel never covers one fully
    segs = list(zip(pts, pts[1:] + (pts[:1] if closed else [])))
    if not segs and pts:
        segs = [(pts[0], pts[0])]
    last = len(segs) - 1
    sqrt, floor, ceil = math.sqrt, math.floor, math.ceil
    for k, ((ax, ay), (bx, by)) in enumerate(segs):
        flat_a = not closed and not round_ends and k == 0
        flat_b = not closed and not round_ends and k == last
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        if l2 < 1e-9:
            if flat_a or flat_b:
                continue                    # a flat-ended line of no length covers nothing
            dx, l2 = 1e-4, 1e-8             # a dot: a round-ended line of (almost) no length
        ln = sqrt(l2)
        x_lo, x_hi = min(ax, bx) - reach, max(ax, bx) + reach
        for yi in range(max(0, int(floor(min(ay, by) - reach))), min(h, int(ceil(max(ay, by) + reach)) + 1)):
            py = yi + 0.5
            vy = py - ay
            lo, hi = x_lo, x_hi
            if abs(dy) > 1e-6:
                xc = ax + vy * dx / dy
                e = reach * ln / abs(dy)
                lo, hi = max(lo, xc - e), min(hi, xc + e)
            row = yi * w
            for xi in range(max(0, int(floor(lo - 0.5))), min(w, int(ceil(hi - 0.5)) + 1)):
                vx = xi + 0.5 - ax
                t = (vx * dx + vy * dy) / l2
                if t < 0.0:
                    if flat_a:
                        c = min(hw + 0.5 - abs(vx * dy - vy * dx) / ln, most) * max(0.0, min(1.0, 0.5 + t * ln))
                    else:
                        c = min(hw + 0.5 - sqrt(vx * vx + vy * vy), most)
                elif t > 1.0:
                    if flat_b:
                        c = min(hw + 0.5 - abs(vx * dy - vy * dx) / ln, most) * max(0.0, min(1.0, 0.5 - (t - 1.0) * ln))
                    else:
                        ex, ey = vx - dx, vy - dy
                        c = min(hw + 0.5 - sqrt(ex * ex + ey * ey), most)
                else:
                    c = min(hw + 0.5 - abs(vx * dy - vy * dx) / ln, most)
                if c > cov[row + xi]:
                    cov[row + xi] = c
    return bytearray([v if v < 255 else 255 for v in (int(a * 255.0 + 0.5) for a in cov)])


def _png(w, h, rgb, alpha):
    """A w x h PNG of one colour whose pixels are as see-through as `alpha` says (0..255 each, row by row)."""
    import struct
    row = bytearray(w * 4)
    for i, v in enumerate(rgb):
        row[i::4] = bytes([v]) * w
    raw = bytearray()
    for y in range(h):
        row[3::4] = alpha[y * w:(y + 1) * w]
        raw += b"\x00"
        raw += row

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 1)) + chunk(b"IEND", b""))


def _cover(kind, w, h, p, prm):
    """The share of each pixel the shape covers. p: its points, x and y in turn, in the picture's pixels; prm: the
    rest (radii, the line's width...)."""
    if kind == "ell":                       # the ellipse in the box (p0, p1)-(p2, p3); lw > 0 for its outline
        lw = prm[0]
        cx, cy, rx, ry = (p[0] + p[2]) / 2.0, (p[1] + p[3]) / 2.0, (p[2] - p[0]) / 2.0, (p[3] - p[1]) / 2.0
        if lw <= 0:
            return _cover_fill(w, h, [_ellipse_points(cx, cy, rx, ry)])
        polys = [_ellipse_points(cx, cy, rx + lw / 2.0, ry + lw / 2.0)]
        if rx > lw / 2.0 and ry > lw / 2.0:
            polys.append(_ellipse_points(cx, cy, rx - lw / 2.0, ry - lw / 2.0, back=True))
        return _cover_fill(w, h, polys)
    if kind == "box":                       # a rectangle with round corners from (p0, p1) to (p2, p3)
        r, lw = prm
        x0, y0, x1, y1 = p
        if lw <= 0:
            return _cover_fill(w, h, [_box_points(x0, y0, x1, y1, r)])
        o = lw / 2.0
        polys = [_box_points(x0 - o, y0 - o, x1 + o, y1 + o, r + o)]
        if x1 - x0 > lw and y1 - y0 > lw:
            polys.append(_box_points(x0 + o, y0 + o, x1 - o, y1 - o, max(0.0, r - o), back=True))
        return _cover_fill(w, h, polys)
    pts = [(p[i], p[i + 1]) for i in range(0, len(p) - 1, 2)]
    if kind == "poly":
        return _cover_fill(w, h, [pts])
    lw, round_ends, closed = prm            # "line"
    return _cover_stroke(w, h, pts, lw, round_ends, closed)


class Smooth(object):
    """7.4: draws a canvas's shapes as small pictures with soft edges (see the note above). One for the window;
    the shape functions (_oval, _line, _poly, _arc, rrect) find it in _SMOOTH by their canvas."""

    def __init__(self, tk, master):
        self.tk, self.master = tk, master
        self.still, self.moving = {}, {}    # key -> picture (dicts keep their order: the oldest use comes first)
        self.masks = {}                     # shape -> how much of each of its pixels it covers
        self.asked = {}                     # a still shape as asked -> its picture and place (no working out again)
        self.flat, self.layers = {}, {}     # id(canvas) -> its still picture (kept); those of the drawing under way
        self.flat_trouble, self.dot, self.solid = None, None, None
        self.frame, self.pool, self.busy = None, {}, []     # a frame's moving parts; spare solid pictures
        self.made = 0                       # pictures made so far (the tests and the measuring read it)
        self.failed = None                  # the trouble that stopped it; the canvas's own shapes from then on

    def tidy(self, moving_only=False):
        """Forget the pictures used longest ago beyond what is kept. Only called while none is on a canvas (just
        after the canvas was cleared), so no shown shape loses its picture."""
        for cache, keep in ((self.moving, SMOOTH_KEEP_MOVING), (self.masks, SMOOTH_MASKS)) + (
                () if moving_only else ((self.still, SMOOTH_KEEP), (self.asked, SMOOTH_KEEP))):
            extra = len(cache) - keep
            if extra > 0:
                for key in list(cache)[:extra + keep // 5]:
                    del cache[key]

    # -- the still part of a drawing as one picture ----------------------------------------------------------------
    # Tk draws a picture with see-through pixels by reading back what is under it and mixing, each time that part of
    # the canvas is drawn again, and a moving part makes Tk draw again everything around it, many times a second.
    # So during a full drawing the still shapes, boxes and the window's colour are not put on the canvas one by one:
    # Tk lays them, in drawing order, into one picture per canvas (its own copy, in C), and the canvas shows that
    # one picture, with no see-through pixel (as cheap to show as any). The words and the moving parts stay
    # canvas items, on top. Tk checks a whole picture for see-through pixels after each change unless its first
    # pixel is one: the picture's first row is a hidden row whose first pixel is half see-through while the
    # drawing goes on, and is made solid at its end (finish).

    def begin(self, canvases):
        """A full drawing starts: [(canvas, width, height)] in the window's own coordinates from (0, 0). What goes
        into each picture is noted first (ops) and laid in at the end (finish), and only when it differs from what
        the picture already holds: most drawings of a busy window (two a second) change only words."""
        self.layers = {}
        if self.failed is not None or self.flat_trouble is not None:
            return
        for key in [k for k in self.flat if k not in set(id(cv) for cv, _w, _h in canvases)]:
            del self.flat[key]              # a canvas the window no longer draws on
        try:
            if self.dot is None:
                self.dot = self.tk.PhotoImage(master=self.master, data=_png(1, 1, (0, 0, 0), bytearray([128])),
                                              format="png")
                self.solid = self.tk.PhotoImage(master=self.master, format="png",
                                                data=_png(2, 1, _rgb(BG_TOP), bytearray([255, 255])))
            for cv, w, h in canvases:
                w, h = max(1, int(math.ceil(w))), max(1, int(math.ceil(h)))
                layer = self.flat.get(id(cv))
                if layer is None or (layer["w"], layer["h"]) != (w, h):
                    layer = self.flat[id(cv)] = {"img": self.tk.PhotoImage(master=self.master, width=w, height=h + 1),
                                                 "w": w, "h": h, "held": None}
                layer["ops"] = []
                layer["item"] = cv.create_image(0, -1, anchor="nw", image=layer["img"])
                self.layers[id(cv)] = layer
        except Exception as exc:  # noqa: BLE001 - the still shapes go on the canvas one by one instead
            self.flat_failed(exc)

    def finish(self):
        """The full drawing is done: lay its noted ops into each picture that does not hold them yet. While that
        goes on the picture's hidden first pixel is half see-through; at the end the hidden row is made solid and
        Tk made to look the picture over once (a copy from a picture with see-through information does; a plain
        colour does not), so it knows the picture has no see-through pixel left and shows it as cheaply as any."""
        layers, self.layers = self.layers, {}
        for layer in layers.values():
            ops = layer.pop("ops", None)
            if ops is None or ops == layer["held"]:
                continue
            img = layer["img"]
            name, call = str(img), img.tk.call
            # 7.6: when only a part changed (a turn of the wheel moves the rows of one box), only that part is laid
            # in again, from the bottom: every op that reaches into it, in order, cut to it
            box = _changed_box(layer["held"], ops, layer["w"], layer["h"])
            try:
                layer["held"] = None
                call(name, "copy", str(self.dot), "-to", 0, 0, "-compositingrule", "set")
                for op in ops:
                    if box is not None:
                        op = _cut_op(op, box)
                        if op is None:
                            continue
                    if op[0] == "fill":
                        call(name, "put", op[1], "-to", op[2], op[3], op[4], op[5])
                    else:
                        call(name, "copy", str(op[1]), "-from", op[2], op[3], op[4], op[5], "-to", op[6], op[7],
                             "-compositingrule", "overlay")
                call(name, "put", BG_TOP, "-to", 0, 0, layer["w"], 1)
                call(name, "copy", str(self.solid), "-to", 0, 0, "-compositingrule", "set")
                layer["held"] = ops
            except Exception as exc:  # noqa: BLE001
                self.flat_failed(exc)

    def flat_failed(self, exc):
        self.layers, self.flat_trouble = {}, exc

    # -- a frame's moving parts as solid pictures ------------------------------------------------------------------
    # A moving part with see-through pixels costs Tk a read-back of the screen each time it is shown, 30 times a
    # second. So the moving parts of a frame are noted (frame_start ... frame_end), grouped where they touch, and each
    # group laid by Tk on a copy of the still picture under it: a solid picture, put just above the still picture
    # (under the words, which stay sharp on top).

    def frame_start(self):
        """A frame of the moving parts starts (the last frame's parts are already off the canvases)."""
        for img in self.busy:
            self.pool.setdefault((int(img.width()), int(img.height())), []).append(img)
        self.busy = []
        if sum(len(v) for v in self.pool.values()) > 96:
            self.pool = {}
        self.frame = {} if self.flat and self.flat_trouble is None and self.failed is None else None

    def frame_op(self, c, op):
        """Note a moving part's picture or rectangle (window coordinates) for the frame's solid pictures."""
        entry = self.frame.get(id(c._canvas))
        if entry is None:
            entry = self.frame[id(c._canvas)] = (c, [])
        entry[1].append(op)

    def frame_end(self):
        """Lay the frame's noted moving parts into solid pictures on their canvases."""
        frame, self.frame = self.frame, None
        for key, (c, ops) in (frame or {}).items():
            layer = self.flat.get(key)
            try:
                if layer is None or layer.get("held") is None or layer.get("item") is None:
                    raise ValueError("no still picture under them")
                src, item = str(layer["img"]), layer["item"]
                for (x0, y0, x1, y1), group in _groups(ops, layer["w"], layer["h"]):
                    img = self.take(x1 - x0, y1 - y0)
                    name, call = str(img), img.tk.call
                    call(name, "copy", src, "-from", x0, y0 + 1, x1, y1 + 1, "-to", 0, 0, "-compositingrule", "set")
                    gw, gh = x1 - x0, y1 - y0
                    for op in group:
                        # the part's box in the picture, cut to it (a part may reach past the window's edge)
                        a0, b0, a1, b1 = op[2] - x0, op[3] - y0, op[4] - x0, op[5] - y0
                        c0, d0, c1, d1 = max(0, a0), max(0, b0), min(gw, a1), min(gh, b1)
                        if c1 <= c0 or d1 <= d0:
                            continue
                        if op[0] == "fill":
                            call(name, "put", op[1], "-to", c0, d0, c1, d1)
                        else:
                            call(name, "copy", str(op[1]), "-from", c0 - a0, d0 - b0, c1 - a0, d1 - b0, "-to", c0, d0,
                                 "-compositingrule", "overlay")
                    c.tag_raise(c.create_image(x0, y0, anchor="nw", image=img), item)
            except Exception:  # noqa: BLE001 - shown one by one, with their see-through edges, as before
                for op in ops:
                    if op[0] == "fill":
                        c.create_rectangle(op[2], op[3], op[4], op[5], fill=op[1], outline="")
                    else:
                        c.create_image(op[2], op[3], anchor="nw", image=op[1])

    def take(self, w, h):
        """A spare solid picture of w x h (made when none is spare)."""
        spare = self.pool.get((w, h))
        img = spare.pop() if spare else self.tk.PhotoImage(master=self.master, width=w, height=h)
        self.busy.append(img)
        return img

    def flat_of(self, c):
        """The picture the still shapes of canvas c go into while a full drawing goes on, or None."""
        return self.layers.get(id(c)) if self.layers else None

    def paste(self, layer, src, x, y, w, h):
        """Note: lay the picture src (w x h) at (x, y) into the layer, mixed by its see-through pixels."""
        X, Y = int(x), int(y) + 1
        fx, fy = max(0, -X), max(0, 1 - Y)
        fw, fh = min(w, layer["w"] - X), min(h, layer["h"] + 1 - Y)
        if fw > fx and fh > fy:
            layer["ops"].append(("copy", src, fx, fy, fw, fh, X + fx, Y + fy))

    def fill(self, layer, color, x0, y0, x1, y1):
        """Note: paint a rectangle of the layer (whole pixels, as the canvas's rectangle)."""
        X0, Y0 = max(0, int(round(x0))), max(1, int(round(y0)) + 1)
        X1, Y1 = min(layer["w"], int(round(x1))), min(layer["h"] + 1, int(round(y1)) + 1)
        if X1 > X0 and Y1 > Y0:
            layer["ops"].append(("fill", color, X0, Y0, X1, Y1))

    def put(self, c, moving, kind, color, p, prm, pad):
        """The shape as a picture on c: made (or found) for its place to SMOOTH_STEP of a pixel. True when shown."""
        asked = None if moving else (kind, color, tuple(p), prm, pad)
        if asked is not None:
            known = self.asked.pop(asked, None)
            if known is not None:
                self.asked[asked] = known      # used again: kept longest
                self.show(c, moving, *known)
                return True
        q = SMOOTH_STEP_MOVING if moving else SMOOTH_STEP
        p = [round(v * q) / q for v in p]
        xs, ys = p[0::2], p[1::2]
        ox, oy = int(math.floor(min(xs) - pad)), int(math.floor(min(ys) - pad))
        w, h = int(math.ceil(max(xs) + pad)) - ox, int(math.ceil(max(ys) + pad)) - oy
        if w <= 0 or h <= 0 or w * h > 400000:
            return False
        rel = tuple(v - (ox if i % 2 == 0 else oy) for i, v in enumerate(p))
        prm = tuple(round(v * 64) / 64.0 if isinstance(v, float) else v for v in prm)
        rgb = _rgb(color)
        if moving:
            rgb = tuple(min(255, (v + SMOOTH_SHADE // 2) // SMOOTH_SHADE * SMOOTH_SHADE) for v in rgb)
        shape = (kind, w, h, rel, prm)
        key = (shape, rgb)
        cache = self.moving if moving else self.still
        img = cache.pop(key, None)
        if img is None:
            alpha = self.masks.pop(shape, None)
            if alpha is None:
                alpha = _cover(kind, w, h, rel, prm)
            self.masks[shape] = alpha
            # a shape that lands on no pixel is kept as "" (nothing to show)
            img = self.tk.PhotoImage(master=self.master, data=_png(w, h, rgb, alpha), format="png") \
                if any(alpha) else ""
            self.made += 1
        cache[key] = img
        if asked is not None:
            self.asked[asked] = (img, ox, oy, w, h)
        self.show(c, moving, img, ox, oy, w, h)
        return True

    def show(self, c, moving, img, ox, oy, w, h):
        if img:
            layer = None if moving else self.flat_of(c)
            if layer is not None:
                self.paste(layer, img, ox, oy, w, h)
            elif moving and self.frame is not None:
                self.frame_op(c, ("copy", img, ox, oy, ox + w, oy + h))
            else:
                c.create_image(ox, oy, anchor="nw", image=img)


def _op_box(op):
    """Where a still-picture op paints, in the picture's pixels: (x0, y0, x1, y1)."""
    if op[0] == "fill":
        return op[2], op[3], op[4], op[5]
    return op[6], op[7], op[6] + op[4] - op[2], op[7] + op[5] - op[3]


def _changed_box(held, ops, w, h):
    """7.6: the box that holds every difference between what the picture holds and the new ops, or None to lay
    everything in again: nothing held, the ops that stay changed their order (where two of them overlap the result
    would differ), or the change covers most of the picture anyway."""
    if not held:
        return None
    from collections import Counter
    old, new = Counter(held), Counter(ops)
    gone, came = old - new, new - old
    both = old & new
    left, right = dict(both), dict(both)
    keep_old = [op for op in held if left.get(op, 0) > 0 and not left.__setitem__(op, left[op] - 1)]
    keep_new = [op for op in ops if right.get(op, 0) > 0 and not right.__setitem__(op, right[op] - 1)]
    if keep_old != keep_new:
        return None
    boxes = [_op_box(op) for op in list(gone.elements()) + list(came.elements())]
    if not boxes:
        return None
    x0, y0 = max(0, min(b[0] for b in boxes)), max(1, min(b[1] for b in boxes))
    x1, y1 = min(w, max(b[2] for b in boxes)), min(h + 1, max(b[3] for b in boxes))
    if x1 <= x0 or y1 <= y0 or (x1 - x0) * (y1 - y0) > 0.6 * w * h:
        return None
    return x0, y0, x1, y1


def _cut_op(op, box):
    """The part of a still-picture op inside box, or None when it paints nothing there."""
    bx0, by0, bx1, by1 = box
    x0, y0, x1, y1 = _op_box(op)
    cx0, cy0, cx1, cy1 = max(x0, bx0), max(y0, by0), min(x1, bx1), min(y1, by1)
    if cx1 <= cx0 or cy1 <= cy0:
        return None
    if op[0] == "fill":
        return ("fill", op[1], cx0, cy0, cx1, cy1)
    fx, fy = op[2] + (cx0 - x0), op[3] + (cy0 - y0)
    return ("copy", op[1], fx, fy, fx + (cx1 - cx0), fy + (cy1 - cy0), cx0, cy0)


def _groups(ops, w, h):
    """The frame's moving parts in groups whose boxes touch (each part in one group, in drawing order): [(box,
    [op...])], each box on a grid of 8 pixels (so spare pictures fit the next frame) within (0, 0, w, h)."""
    boxes = []
    for i, op in enumerate(ops):
        x0, y0, x1, y1 = op[-4:] if op[0] == "fill" else op[2:6]
        x0, y0 = max(0, x0 // 8 * 8), max(0, y0 // 8 * 8)
        x1, y1 = min(w, -(-x1 // 8) * 8), min(h, -(-y1 // 8) * 8)
        if x1 > x0 and y1 > y0:
            boxes.append([x0, y0, x1, y1, [(i, op)]])
    joined = True
    while joined:
        joined, out = False, []
        for b in boxes:
            for o in out:
                if b[0] < o[2] and o[0] < b[2] and b[1] < o[3] and o[1] < b[3]:
                    o[0], o[1], o[2], o[3] = min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3])
                    o[4] += b[4]
                    joined = True
                    break
            else:
                out.append(b)
        boxes = out
    return [((b[0], b[1], b[2], b[3]), [op for _i, op in sorted(b[4], key=lambda e: e[0])]) for b in boxes]


def _edits_in(e, kind):
    """7.7: True when the activity line changes a file (one of its files is edited)."""
    files = e.get("files")
    for item in files if isinstance(files, (list, tuple)) else []:
        if isinstance(item, str):
            item = {"path": item}
        if isinstance(item, dict) and str(item.get("path") or "") and \
                (item.get("mode") or ("edit" if kind == "edit" else "read")) == "edit":
            return True
    return False


def _hex(*colors):
    """True when every colour is "" or #rrggbb (all the window's colours are): the others go to the canvas."""
    for col in colors:
        if col and not (isinstance(col, str) and len(col) == 7 and col[0] == "#" and
                        all(ch in "0123456789abcdefABCDEF" for ch in col[1:])):
            return False
    return True


def _smooth_of(c):
    """The Smooth that draws c's shapes (c may be a _Moving: the canvas it stands for) and whether c is a _Moving;
    (None, False) where the canvas draws its own."""
    if not _SMOOTH:
        return None, False
    moving = isinstance(c, _Moving)
    sm = _SMOOTH.get(id(c._canvas if moving else c))
    if sm is None or sm.failed is not None:
        return None, False
    return sm, moving


def _try(sm, fn):
    """Run fn (it draws with sm); on trouble, sm stops for good and False says: draw with the canvas instead."""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - this Tk cannot take the pictures: its own shapes from now on
        sm.failed = exc
        return False


def _width(kw, default=1.0):
    try:
        return max(0.0, float(kw.get("width", default)))
    except (TypeError, ValueError):
        return default


def _odd_shift(lw):
    """Where Tk puts a line: a line of odd width is centred in its pixel row, so the picture moves half a pixel."""
    return 0.5 if int(round(lw)) % 2 == 1 else 0.0


_SIMPLE = frozenset(("fill", "outline", "width", "joinstyle", "capstyle", "smooth", "tags"))


def _oval(c, x0, y0, x1, y1, **kw):
    """create_oval, smooth where it can be: the outline lies inside the box (as wide as the canvas's), the fill
    under it."""
    sm, mv = _smooth_of(c)
    if sm is not None and not (set(kw) - _SIMPLE) and _hex(kw.get("fill"), kw.get("outline", "black")):
        fill, outline = kw.get("fill", ""), kw.get("outline", "black")
        lw = _width(kw) if outline else 0.0
        x0, x1 = min(x0, x1), max(x0, x1)
        y0, y1 = min(y0, y1), max(y0, y1)
        cx, cy, rx, ry = (x0 + x1) / 2.0, (y0 + y1) / 2.0, (x1 - x0) / 2.0, (y1 - y0) / 2.0
        if mv:                              # a moving one: its middle and its size each to half a pixel
            cx, cy, rx, ry = (round(v * SMOOTH_STEP_MOVING) / SMOOTH_STEP_MOVING for v in (cx, cy, rx, ry))

        def go():
            o = lw / 2.0
            ax, ay = max(0.3, rx - o), max(0.3, ry - o)
            if fill:
                sm.put(c, mv, "ell", fill, (cx - ax, cy - ay, cx + ax, cy + ay), (0.0,), 2)
            if outline and lw > 0:
                sm.put(c, mv, "ell", outline, (cx - ax, cy - ay, cx + ax, cy + ay), (lw,), 2 + lw)
            return True
        if _try(sm, go):
            return None
    return c.create_oval(x0, y0, x1, y1, **kw)


def _line(c, *coords, **kw):
    """create_line, smooth where it can be (also smooth=True curves and an arrow at the end)."""
    sm, mv = _smooth_of(c)
    pts = coords[0] if len(coords) == 1 and isinstance(coords[0], (list, tuple)) else coords
    extra = set(kw) - _SIMPLE - {"arrow", "arrowshape"}
    if sm is not None and not extra and kw.get("fill", "black") and len(pts) >= 4 and kw.get("arrow", "last") in (
            "last", "none") and _hex(kw.get("fill", "black")):
        lw = _width(kw)
        sh = _odd_shift(lw)
        pp = [(pts[i] + sh, pts[i + 1] + sh) for i in range(0, len(pts) - 1, 2)]
        if kw.get("smooth"):
            pp = _tk_curve(pp, False)
        head = None
        if kw.get("arrow") == "last" and len(pp) >= 2:
            (px, py), (tx, ty) = pp[-2], pp[-1]
            a, b, cc = kw.get("arrowshape", (8, 10, 3))
            ln = math.hypot(tx - px, ty - py) or 1.0
            ux, uy = (tx - px) / ln, (ty - py) / ln
            wing = cc + lw / 2.0
            head = [tx, ty, tx - b * ux - wing * uy, ty - b * uy + wing * ux, tx - a * ux, ty - a * uy,
                    tx - b * ux + wing * uy, ty - b * uy - wing * ux]
            back = (lw / 2.0) / wing * b + a * (1 - (lw / 2.0) / wing) / 2.0
            pp[-1] = (tx - back * ux, ty - back * uy)

        def go():
            col = kw.get("fill", "black")
            if not head and len(pp) == 2 and (pp[0][0] == pp[1][0] or pp[0][1] == pp[1][1]):
                # straight across or down: a rectangle on whole pixels (as sharp as the canvas's own) and, for round
                # ends, a smooth dot at each end; no picture to make for each length (a bar that grows makes none)
                wd = max(1, int(round(lw)))
                across = pp[0][1] == pp[1][1]
                a0, a1 = sorted((pp[0][0], pp[1][0]) if across else (pp[0][1], pp[1][1]))
                side = int(math.floor((pp[0][1] if across else pp[0][0]) - wd / 2.0 + 0.5))
                if across:
                    _rect(c, a0, side, a1, side + wd, fill=col, outline="")
                else:
                    _rect(c, side, a0, side + wd, a1, fill=col, outline="")
                if kw.get("capstyle", "butt") != "butt":
                    for a in (a0, a1):
                        box = (a - wd / 2.0, side, a + wd / 2.0, side + wd) if across else \
                            (side, a - wd / 2.0, side + wd, a + wd / 2.0)
                        sm.put(c, mv, "ell", col, box, (0.0,), 2)
                return True
            sm.put(c, mv, "line", col, [v for q in pp for v in q],
                   (lw, kw.get("capstyle", "butt") != "butt", False), lw / 2.0 + 2)
            if head:
                sm.put(c, mv, "poly", kw.get("fill", "black"), head, (), 2)
            return True
        if lw > 0 and _try(sm, go):
            return None
    return c.create_line(*coords, **kw)


def _poly(c, *coords, **kw):
    """create_polygon, smooth where it can be (also smooth=True)."""
    sm, mv = _smooth_of(c)
    pts = coords[0] if len(coords) == 1 and isinstance(coords[0], (list, tuple)) else coords
    if sm is not None and not (set(kw) - _SIMPLE) and len(pts) >= 6 and _hex(kw.get("fill", "black"),
                                                                              kw.get("outline")):
        fill, outline = kw.get("fill", "black"), kw.get("outline", "")
        lw = _width(kw) if outline else 0.0
        pp = [(pts[i], pts[i + 1]) for i in range(0, len(pts) - 1, 2)]
        if pp[0] != pp[-1]:
            pp.append(pp[0])
        if kw.get("smooth"):
            pp = _tk_curve(pp, True)

        def go():
            if fill:
                sm.put(c, mv, "poly", fill, [v for q in pp[:-1] for v in q], (), 2)
            if outline and lw > 0:
                sh = _odd_shift(lw)
                sm.put(c, mv, "line", outline, [v + sh for q in pp[:-1] for v in q], (lw, True, True), lw / 2.0 + 2)
            return True
        if _try(sm, go):
            return None
    return c.create_polygon(*coords, **kw)


def _arc(c, x0, y0, x1, y1, **kw):
    """create_arc, smooth where it can be (style "arc" and "chord")."""
    sm, mv = _smooth_of(c)
    style = kw.get("style", "pieslice")
    if sm is not None and style in ("arc", "chord") and not (set(kw) - _SIMPLE - {"start", "extent", "style"}) and \
            _hex(kw.get("fill"), kw.get("outline", "black")):
        pts = _arc_points(x0, y0, x1, y1, float(kw.get("start", 0.0)), float(kw.get("extent", 90.0)))
        outline, fill = kw.get("outline", "black"), kw.get("fill", "") if style == "chord" else ""
        lw = _width(kw) if outline else 0.0

        def go():
            if fill:
                sm.put(c, mv, "poly", fill, [v for q in pts for v in q], (), 2)
            if outline and lw > 0:
                sh = _odd_shift(lw)
                sm.put(c, mv, "line", outline, [v + sh for q in pts for v in q], (lw, False, style == "chord"),
                       lw / 2.0 + 2)
            return True
        if _try(sm, go):
            return None
    return c.create_arc(x0, y0, x1, y1, **kw)


def _rect(c, x0, y0, x1, y1, fill="", outline="black", width=1):
    """create_rectangle; while a full drawing's still part is one picture (Smooth.begin), painted into it."""
    sm, mv = _smooth_of(c)
    if mv and sm.frame is not None and fill and not outline:
        X0, Y0, X1, Y1 = int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1))
        if X1 > X0 and Y1 > Y0:
            sm.frame_op(c, ("fill", fill, X0, Y0, X1, Y1))
        return None
    layer = sm.flat_of(c) if sm is not None and not mv else None
    if layer is not None and _hex(fill, outline):
        try:
            if fill:
                sm.fill(layer, fill, x0, y0, x1, y1)
            if outline and width:
                wd = max(1, int(round(width)))
                X0, Y0, X1, Y1 = int(round(x0)), int(round(y0)), int(round(x1)) + 1, int(round(y1)) + 1
                for box in ((X0, Y0, X1, Y0 + wd), (X0, Y1 - wd, X1, Y1), (X0, Y0, X0 + wd, Y1),
                            (X1 - wd, Y0, X1, Y1)):
                    sm.fill(layer, outline, *box)
            return None
        except Exception as exc:  # noqa: BLE001 - from now on on the canvas
            sm.flat_failed(exc)
    return c.create_rectangle(x0, y0, x1, y1, fill=fill, outline=outline, width=width)


def _image(c, x, y, img):
    """create_image(x, y, anchor="nw") of a still picture; while a full drawing's still part is one picture, laid
    into it."""
    sm, mv = _smooth_of(c)
    layer = sm.flat_of(c) if sm is not None and not mv else None
    if layer is not None:
        try:
            sm.paste(layer, img, x, y, img.width(), img.height())
            return None
        except Exception as exc:  # noqa: BLE001
            sm.flat_failed(exc)
    return c.create_image(x, y, anchor="nw", image=img)


def _smooth_box(c, x0, y0, x1, y1, r, fill, outline, width):
    """rrect where shapes are smooth: True when drawn. A still box sits on whole pixels (its straight edges stay
    sharp); the outline lies inside the box, the fill under it."""
    sm, mv = _smooth_of(c)
    if sm is None or not _hex(fill, outline):
        return False
    if not mv:
        x0, y0, x1, y1 = round(x0), round(y0), round(x1), round(y1)
    lw = float(width or 0) if outline else 0.0
    o = lw / 2.0

    def go():
        if fill:
            sm.put(c, mv, "box", fill, (x0 + o, y0 + o, x1 - o, y1 - o), (max(0.0, r - o), 0.0), 2)
        if outline and lw > 0:
            sm.put(c, mv, "box", outline, (x0 + o, y0 + o, x1 - o, y1 - o), (max(0.0, r - o), lw), 2 + lw)
        return True
    return _try(sm, go)


# ------------------------------------------------------------------------------------------------ the window
class _Widths(object):
    """7.6: a font that keeps the widths it measured. A drawing measures a few hundred words (a long line is cut to
    fit by trying lengths), each a call into Tk that takes a tenth of a millisecond; the same words come back in the
    next drawing (a turn of the wheel draws the window again). Everything else is the font's own."""

    def __init__(self, font):
        self._font, self._widths = font, {}

    def measure(self, text, *more, **opts):
        if more or opts:
            return self._font.measure(text, *more, **opts)
        key = text if isinstance(text, str) else str(text)
        width = self._widths.get(key)
        if width is None:
            if len(self._widths) > 8000:
                self._widths.clear()
            width = self._widths[key] = self._font.measure(key)
        return width

    def __getattr__(self, name):
        return getattr(self._font, name)

    def __str__(self):
        return str(self._font)


class _Moving(object):
    """7.2: a canvas whose every new shape carries the tag "moving": the moving parts are drawn again on their own,
    many times a second, while the rest of the window stands."""

    def __init__(self, canvas):
        self._canvas = canvas

    def __getattr__(self, name):
        attr = getattr(self._canvas, name)
        if not name.startswith("create_"):
            return attr

        def make(*a, **k):
            k["tags"] = "moving"
            return attr(*a, **k)
        return make


class PassThrough(object):
    """Lets mouse clicks go through a window to whatever is behind it, where the system has a way: Windows (the
    window style WS_EX_TRANSPARENT) and X11 (an empty input shape, libXfixes). Elsewhere `ok` is False and set()
    does nothing. The window still gets no mouse news of its own then, so the overlay asks where the pointer is."""

    def __init__(self, enabled=True):
        self.ok, self.kind, self.on, self.failed, self.tries = False, "", {}, False, 0
        self.x11, self.dpy = None, None
        if not enabled:
            return
        try:
            import ctypes
            import ctypes.util
            if os.name == "nt":
                u32 = ctypes.windll.user32
                u32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
                u32.GetAncestor.restype = ctypes.c_void_p
                u32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
                u32.GetWindowLongW.restype = ctypes.c_long
                u32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
                u32.SetWindowLongW.restype = ctypes.c_long
                u32.SetLayeredWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint8,
                                                           ctypes.c_uint32]
                u32.SetLayeredWindowAttributes.restype = ctypes.c_int
                self.user32 = u32
                self.kind, self.ok = "win", True
            elif sys.platform != "darwin" and os.environ.get("DISPLAY"):
                x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
                xf = ctypes.CDLL(ctypes.util.find_library("Xfixes") or "libXfixes.so.3")
                x11.XOpenDisplay.restype = ctypes.c_void_p
                x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
                x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
                x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
                x11.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                           ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p),
                                           ctypes.POINTER(ctypes.c_uint)]
                x11.XFree.argtypes = [ctypes.c_void_p]
                self.ctypes = ctypes
                # Xlib ends the whole program on an error unless someone else answers for it: a window id that is
                # not there (yet) must only mean "not this time"
                handler_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

                def on_error(_display, _event):
                    self.failed = True
                    return 0
                self._handler = handler_type(on_error)          # kept: the library calls it later
                x11.XSetErrorHandler.argtypes = [handler_type]
                x11.XSetErrorHandler.restype = ctypes.c_void_p
                xf.XFixesQueryVersion.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
                                                  ctypes.POINTER(ctypes.c_int)]
                xf.XFixesCreateRegion.restype = ctypes.c_ulong
                xf.XFixesCreateRegion.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
                xf.XFixesSetWindowShapeRegion.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                                          ctypes.c_int, ctypes.c_ulong]
                xf.XFixesDestroyRegion.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
                dpy = x11.XOpenDisplay(None)
                major, minor = ctypes.c_int(0), ctypes.c_int(0)
                if dpy and xf.XFixesQueryVersion(dpy, ctypes.byref(major), ctypes.byref(minor)) and major.value >= 2:
                    x11.XSetErrorHandler(self._handler)
                    self.x11, self.xf, self.dpy = x11, xf, dpy
                    self.kind, self.ok = "x11", True
                elif dpy:
                    x11.XCloseDisplay(dpy)
        except Exception:  # noqa: BLE001 - no such library, no such call: clicks simply do not pass through
            self.ok = False

    def close(self):
        if self.kind == "x11" and self.dpy is not None and self.x11 is not None:
            try:
                self.x11.XCloseDisplay(self.dpy)
            except Exception:  # noqa: BLE001
                pass
            self.dpy = None
            self.ok = False

    def _ids(self, win):
        """The system's windows that stand for `win`, outermost first. Tk puts every window of its own inside an
        outer one that no Tk call names: the click-through setting belongs on that one (on the inner window alone
        the clicks stop at the outer one)."""
        try:
            inner = int(win.winfo_id())
        except Exception:  # noqa: BLE001
            return []
        out = [inner]
        try:
            if self.kind == "win":
                top = self.user32.GetAncestor(inner, 2)             # 2: GA_ROOT, the top-level window
                if top and top != inner:
                    out.insert(0, top)
            elif self.kind == "x11":
                ct = self.ctypes
                cur = inner
                for _ in range(8):                                  # up to the child of the screen's root window
                    root, parent, kids, n = ct.c_ulong(0), ct.c_ulong(0), ct.c_void_p(0), ct.c_uint(0)
                    self.failed = False
                    ok = self.x11.XQueryTree(self.dpy, cur, ct.byref(root), ct.byref(parent), ct.byref(kids),
                                             ct.byref(n))
                    if kids.value:
                        self.x11.XFree(kids)
                    if not ok or self.failed or not parent.value or parent.value == root.value:
                        break
                    cur = parent.value
                    out.insert(0, cur)
        except Exception:  # noqa: BLE001
            pass
        return out

    def set(self, win, on):
        """Clicks pass through `win` (on) or reach it again (off). Returns True when the system took it. A window
        that is not on the screen yet is left for the next call."""
        key = str(win)
        if not self.ok or self.on.get(key) == bool(on):
            return self.ok
        try:
            if not win.winfo_viewable():
                return self.ok
            win.update_idletasks()
            ids = self._ids(win)
            if self.kind == "win":
                gwl_exstyle, layered, transparent = -20, 0x80000, 0x20
                hwnd = ids[0] if ids else 0
                if not hwnd:
                    return self.ok
                style = self.user32.GetWindowLongW(hwnd, gwl_exstyle)
                was_layered = bool(style & layered)
                new = (style | layered | transparent) if on else (style & ~transparent)
                if new != style:
                    self.user32.SetWindowLongW(hwnd, gwl_exstyle, new)
                    if on and not was_layered:
                        self.user32.SetLayeredWindowAttributes(hwnd, 0, 255, 2)
                self.on[key] = bool(on)
            else:
                done = 0
                for xid in ids:
                    self.failed = False
                    if on:
                        region = self.xf.XFixesCreateRegion(self.dpy, None, 0)
                        self.xf.XFixesSetWindowShapeRegion(self.dpy, xid, 2, 0, 0, region)      # 2: ShapeInput
                        self.xf.XFixesDestroyRegion(self.dpy, region)
                    else:
                        self.xf.XFixesSetWindowShapeRegion(self.dpy, xid, 2, 0, 0, 0)
                    self.x11.XSync(self.dpy, 0)         # an error for this id arrives now, not some time later
                    done += 0 if self.failed else 1
                if done:
                    self.on[key] = bool(on)
                    self.tries = 0
                else:
                    self.tries += 1
                    if self.tries > 40:         # the system never took it: stop asking
                        self.ok = False
        except Exception:  # noqa: BLE001
            self.ok = False
        return self.ok


def parse_geometry(text):
    """(width, height, x, y) of a Tk geometry text such as 440x348+1200+600, or None."""
    m = re.match(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$", str(text or ""))
    return tuple(int(g) for g in m.groups()) if m else None


class Overlay(object):
    BASE_W, BASE_H, SMALL_H = 440, NEW_HEIGHT, 112
    MIN_W, MIN_H = 250, 74
    # 7.9: the top bar's height at 100 percent. In the bar view the height is the size (of the text, the buttons)
    # and the width only the length, so pulling its end makes it longer, taller or both
    BAR_H = 26
    # 7.9, the owner: the arrows "cycle through" the views: each click goes to the next one
    NEXT_VIEW = {"full": "small", "small": "bar", "bar": "full"}
    # 7.9, the owner: "the option to make the text size so it fits all the text instead of cutting it off": with
    # "Fit the text" on, the text of what is done and why gets smaller, down to this share of its size (and never
    # under 7 pixels), before it is cut with "…"
    FIT_LEAST = 0.55
    # 9.0: a window of its own unless the UE AgentKit app made it a tab (host); kept here too, for a window made
    # without __init__ (the tests)
    host, embedded, uak_here, tab_closed = None, False, None, False

    def __init__(self, root, tk, tkfont, feed, name, local_dir, demo=None, frozen=None, framed=False, fade=None,
                 host=None, tools_dir=None):
        self.root, self.tk, self.tkfont, self.feed, self.name, self.local = root, tk, tkfont, feed, name, local_dir
        # 9.0: a tab of the UE AgentKit app (host: the app's tab, see agentkit/app.py) instead of a window of its own.
        # The window is then the app's: this draws in host.frame, one canvas (as --framed), and what a window does
        # (move, size, minimize, close, stay on top, see-through, snap, its name, its taskbar button) goes to the
        # host. tools_dir: the project's AgentKit/tools, where its `uak` is (beside this file when None)
        self.host, self.embedded, self.uak_here = host, host is not None, tools_dir
        if self.embedded:
            framed = True
        self.demo, self.frozen, self.framed = demo, frozen, framed
        self.t0 = time.time()
        self.demo_at, self.demo_i = self.t0, 0
        self.tail = Tail(os.path.join(local_dir, ACTIVITY)) if local_dir and not demo else None
        self.state = self._load_state()
        try:
            wsys = str(root.tk.call("tk", "windowingsystem"))
        except Exception:  # noqa: BLE001
            wsys = ""
        # 7.93: the screen's own scaling (Windows' display setting), which every size of the window is multiplied by
        self.dpi = screen_scale(root, wsys)
        self.view = self.state.get("view") if self.state.get("view") in ("small", "full", "bar") else "full"
        # 7.8: the bar view (the owner: "literally just the bar"): the top bar alone, with who is at work, what and
        # why; never see-through under the cursor. 7.9: its length at 100 percent, as the owner last pulled it (none:
        # as wide as the view it comes from)
        # 7.91, the owner: "when it minimizes to the bar and you expand it again the width of the window changes
        # when I have it longer for the bar only view, it should stay consistent". The size of the text (zoom, 62 to
        # 240 percent) is its own setting now: the three views share one width. Until 7.9 the full and the small
        # view drew everything as large as their width gave (width / BASE_W), so a long bar could not open a full
        # view of its width. None: worked out from the saved geometry below (a window saved by 7.9 or before)
        try:
            self.zoom = float(self.state.get("zoom") or 0) or None
        except (TypeError, ValueError):
            self.zoom = None
        # 7.93: the zoom saved with the screen scaling it was saved at follows a new scaling; one saved by 7.92 or
        # before at its first value (1.0: never changed) was half size on a 200 percent screen and gets the
        # scaling now, the window's saved size with it (`grow`); one the owner chose stays as large as it was
        self.grow = 1.0
        saved_dpi = self.state.get("dpi")
        if self.zoom is not None:
            if isinstance(saved_dpi, (int, float)) and not isinstance(saved_dpi, bool) and saved_dpi > 0:
                self.grow = self.dpi / float(saved_dpi)
            elif abs(self.zoom - 1.0) < 0.01:
                self.grow = self.dpi
            self.zoom = self._zc(self.zoom * self.grow)
        # 7.95: the full view's own height (at 100 percent): it comes back after the small view and the bar
        try:
            self.full_h = float(self.state.get("full_h") or 0) or None
        except (TypeError, ValueError):
            self.full_h = None
        self.fit_all = self.state.get("fit_text") is True       # 7.9: "Fit the text" in the menu (off at first)
        self.help_on = self.state.get("help") is not False      # 7.91: "New user help" in the menu (on at first)
        self.alpha = min(1.0, max(0.3, float(self.state.get("alpha") or 0.95)))     # 7.91: 5% see-through
        self.on_top = self.state.get("on_top", True) is not False
        # fade: under the cursor the body goes nearly see-through and lets clicks through; the top bar stays, and a
        # click on it brings the body back until the cursor leaves the window
        self.fade = bool(self.state.get("fade")) if fade is None else bool(fade)
        if self.embedded:
            self.fade = False           # 9.0: a tab never fades (the app window has "See-through" of its own)
        self.pinned = False
        self.body_alpha = self.alpha
        # the parts the owner switched off in the menu (SECTIONS)
        self.hidden = set(x for x in (self.state.get("hide") or []) if isinstance(x, str))
        # 7.5: the boxes the owner folded to their heading (a click on it)
        self.folded = set(x for x in (self.state.get("fold") or []) if isinstance(x, str))
        # 10.43: dockable section layout (shared across projects when hosted or via app settings)
        self.layout = self._load_initial_layout()
        self.panel_boxes, self.splitters = {}, {}
        self.dock_drag, self.dock_target, self.dock_pos = None, None, None
        self.drag_split, self.save_layout_win = None, None
        # the editor's state for the status row, asked from `uak overlay --state` now and then, off the screen's
        # own thread so the window never waits for it
        self.status = {"editor": "running", "link": "connected", "crashes": 0} if demo else None
        self.status_at, self.polling = 0.0, False
        # the last touched-files list an agent sent (6.6): its blocks, the icon's place in the top bar, its window
        self.list_doc, self.list_key, self.list_checked, self.list_file = None, None, 0.0, None
        self.list_compare = False
        self.list_tab_bar, self.list_tab_sep, self.list_body_host = None, None, None
        self.list_single_frame, self.list_cmp_frame, self.list_cmp_rules, self.list_cmp_bars = None, None, [], []
        self.list_new, self.list_zone, self.list_win, self.list_text = 0.0, None, None, None
        self.list_clicked, self.list_rules, self.list_note = 0.0, [], None
        # the history (6.7): the task on view (None: the task of now; else an earlier task's start time), the page
        # that lists the tasks, how far each box is scrolled, and what a click or a drag in the body is for
        # self.sel: None for the task of now, else the key (session, start) of the task that was picked;
        # self.sel_feed holds it when it came from the history's files
        self.sel, self.sel_feed, self.page, self.df, self.hist_mark = None, None, False, feed, 0.0
        self.live_requests = None
        self.scroll, self.bars, self.zones, self.hist_zone = {}, {}, [], None
        self.ue_zone = None
        self.targets, self.click_zone, self.oops = {}, "", []
        self.archive = Archive(local_dir if not demo else "")
        self.clearing = ""          # what is being deleted from the history right now, in words
        self.cleared_at = 0.0       # when the last deleting was done
        self.clear_note = None      # what to tell the human about the last deleting (shown by tick, on the screen's thread)
        self.tidy_note = None       # 7.97: the "Clean up" box's text, once `uak tidy` answered (shown by tick)
        self.tidying = False
        self.editor_note = None     # error note if quick-opening Unreal Editor fails (shown by tick)
        self.opening_editor = False
        self.started = time.time()
        self.through = PassThrough(enabled=not self.embedded)
        self.drag = None
        # 7.1: the window is in the taskbar or dock (the "–" button); never kept in overlay.json, so the next
        # start shows the window
        self.minimized, self.titled = False, None
        # 7.1, tooltips: what the last drawing offers one for ((x0, y0, x1, y1, key, text) in the window's own
        # coordinates), where the pointer rests ((x, y, x on the screen, y on the screen), None: not on the
        # window), the tooltip that is wanted there ((key, text)), its window and its timer
        self.tips, self.mouse, self.tip_want = [], None, None
        self.helps = []             # 7.91: what each part shows and why ((x0, y0, x1, y1, key)), for "New user help"
        self.tip_win, self.tip_label, self.tip_job = None, None, None
        self.tip_off = None         # the key of the thing whose tooltip a click put away
        try:
            self.wsys = str(root.tk.call("tk", "windowingsystem"))      # "win32", "aqua" or "x11"
        except Exception:  # noqa: BLE001
            self.wsys = ""
        self.colors = {}
        self.fam = self._family()
        self.fonts = {}
        self.drawn = 0.0
        # two windows glued together, the top bar and the body, so that one can fade without the other (a Tk window
        # is see-through as a whole or not at all). With the system's own frame (macOS) it is one window.
        self.split = not framed
        if not self.embedded:
            root.title("UE AgentKit: %s" % name)
            root.configure(bg=BG)
        self.body = None
        if self.split:
            try:
                root.overrideredirect(True)
                self.body = tk.Toplevel(root)
                self.body.overrideredirect(True)
                self.body.configure(bg=BG)
            except tk.TclError:
                self.split, self.body = False, None
        saved = parse_geometry(self.state.get("geometry")) if not (frozen or self.embedded) else None
        if saved and not self.on_screen(saved[2], saved[3], saved[0]):
            saved = None        # where it was is not on any screen now (a monitor that is gone): start over
        self._win_id = None
        self._local_seen = bool(self.local and os.path.isdir(self.local))
        self._local_missing = 0
        self._last_anim = 0.0
        self._wait_settled = False
        self._resting_draw = False
        self._past_draw = False
        if saved:
            w, h, x, y = saved
            if abs(self.grow - 1.0) > 0.01:
                # 7.93: larger (or smaller) by the new screen scaling, its lower right corner where it was
                nw, nh = int(round(w * self.grow)), int(round(h * self.grow))
                x, y, w, h = x + w - nw, y + h - nh, nw, nh
            if self.state.get("base") != self.BASE_H and self.view == "full" and taller(w, h) != h:
                # saved by an older version at its own height: grow upwards once, the lower edge stays where it is
                y, h = max(0, y - (taller(w, h) - h)), taller(w, h)
            # 7.1: a size that was saved on a larger screen (or by a version that let 200% grow past the screen)
            # is made to fit the screen the window is on
            box = self.screen_box(x, y, w, h)
            if self.zoom is None:               # 7.91: saved by 7.9 or before: the size its geometry gave
                self.zoom = self._zc(h / float(self.BAR_H) if self.view == "bar" else w / float(self.BASE_W))
            if self.view == "bar":              # 7.9: a bar keeps its height; only its length must fit
                h = self._bar_h(h)
                w = max(self._bar_min_w(h), min(w, box[2] - box[0]))
                x, y = fit_place(x, y, w, h, box)
            else:
                fitted = fit_size(w, h, box[2] - box[0], box[3] - box[1])
                if fitted != (w, h):
                    w, h = max(self.MIN_W, fitted[0]), max(self.MIN_H, fitted[1])
                    x, y = fit_place(x, y, w, h, box)
        else:
            self.zoom = self.zoom or self.dpi       # 7.93: as large as the screen's scaling (it was always 1.0)
            w, h = self.BASE_W, (self.BASE_H if self.view == "full" else self.BAR_H if self.view == "bar" else
                                 self.SMALL_H)
            w, h = int(round(w * self.zoom)), int(round(h * self.zoom))
            box = self.screen_box(0, 0, 10, 10) if not (frozen or self.embedded) else None
            if box:
                w, h = fit_size(w, h, box[2] - box[0], box[3] - box[1])
            x, y = (40, 40) if frozen else (0, 0) if self.embedded else self.corner(w, h)
        gw, gh = max(self.MIN_W, w), (self._bar_h(h) if self.view == "bar" else max(self.MIN_H, h))
        if not self.embedded and not demo and frozen is None:
            if not saved:
                x, y = self._offset_standalone(x, y, gw, gh, box or self.screen_box(x, y, gw, gh))
            else:
                self._register_window(x, y, gw, gh)
        self.geo = [x, y, gw, gh]
        self.c = tk.Canvas(host.frame if self.embedded else root, bg=BG, highlightthickness=0, bd=0)
        self.c.pack(fill="both", expand=True)
        if self.split:
            self.bc = tk.Canvas(self.body, bg=BG, highlightthickness=0, bd=0)
            self.bc.pack(fill="both", expand=True)
        elif self.embedded:
            self.bc = self.c
            self.c.bind("<Configure>", self._embed_resized)     # 9.0: the tab's size is the window's
        else:
            self.bc = self.c
            root.bind("<Configure>", self._framed_moved)
        for canvas, part in ((self.c, "head"), (self.bc, "body")):
            if part == "body" and canvas is self.c:
                break
            canvas.bind("<ButtonPress-1>", lambda e, k=part: self._press(e, k))
            canvas.bind("<B1-Motion>", self._move)
            canvas.bind("<ButtonRelease-1>", self._release)
            canvas.bind("<Double-Button-1>", lambda e, k=part: self._double(e, k))
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                canvas.bind(seq, self._wheel)
            for seq in ("<Button-3>", "<Button-2>", "<Control-Button-1>"):
                canvas.bind(seq, self._menu)
            # 7.1: where the pointer rests, for the tooltips; a click or the wheel puts a tooltip away until the
            # pointer rests somewhere else
            canvas.bind("<Motion>", lambda e, k=part: self._pointer(e, k))
            canvas.bind("<Leave>", self._pointer_gone)
            for seq in ("<ButtonPress-1>", "<Button-2>", "<Button-3>", "<Control-Button-1>", "<MouseWheel>",
                        "<Button-4>", "<Button-5>"):
                canvas.bind(seq, lambda e: self._tip_hide(keep=True), add="+")
        if self.embedded:
            # 9.0: the app's window: its taskbar button, its icon, its frame and closing it are the app's
            self.button = None
            self.tick()
            return
        try:
            # 7.1: back from the taskbar or dock; and closing the minimized window there keeps its settings
            root.bind("<Map>", self._mapped, add="+")
            root.bind("<Unmap>", self._unmapped, add="+")      # 8.2: minimized by a click on its taskbar button
            root.bind("<Destroy>", lambda e: self._unregister_window() if getattr(e, "widget", None) is self.root
                      else None, add="+")
            root.protocol("WM_DELETE_WINDOW", self.close)
        except tk.TclError:
            pass
        self.place()
        self._apply_window()
        if self.view == "bar":
            self._show_body(False)
        # 8.2: the window's own taskbar button (Windows), always: it is the window's taskbar icon, with the status
        # on it (the owner: "that will be its dock icon by default"). 7.93's icon by the clock and the menu's
        # switches for both are gone; overlay.json's "tray", "notify", "tray_only", "button" and "strip" are dropped.
        self.button = None
        if self.wsys == "win32" and not demo and frozen is None:
            self._button_start()
        self._set_icon()
        self.tick()

    # -- settings ---------------------------------------------------------------------------------------------------
    def _family(self):
        try:
            have = set(self.tkfont.families())
        except Exception:  # noqa: BLE001
            have = set()
        for fam in ("Segoe UI", "SF Pro Text", "Helvetica Neue", "Inter", "Noto Sans", "DejaVu Sans", "Arial"):
            if fam in have:
                return fam
        return "TkDefaultFont"

    def font(self, px, bold=False):
        key = (int(px), bold)
        if key not in self.fonts:
            self.fonts[key] = _Widths(self.tkfont.Font(family=self.fam, size=-max(7, int(px)),
                                                       weight="bold" if bold else "normal"))
        return self.fonts[key]

    def _load_state(self):
        try:
            with open(os.path.join(self.local, STATE), encoding="utf-8") as f:
                doc = json.load(f)
            return doc if isinstance(doc, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    def _save_state(self):
        if not self.local or self.frozen or self.demo:
            return
        if getattr(self, "embedded", False):
            # 9.0: a tab saves what it shows (the parts, the folded boxes, the text); the window's place, size,
            # view and see-through stay as the project's own window left them (the app keeps its own)
            self.state.update(fit_text=bool(getattr(self, "fit_all", False)), help=bool(getattr(self, "help_on", True)),
                              hide=sorted(self.hidden), fold=sorted(getattr(self, "folded", ())))
            self._write_state()
            return
        x, y, w, h = self.geo
        self._sync_zoom()
        self.state.pop("bar_back", None)        # 7.8's; 7.9's arrows go to the next view
        self.state.pop("bar_len", None)         # 7.9's; 7.91: the views share one width
        self.state.update(view=self.view, zoom=round(self.scale(), 3), alpha=self.alpha, on_top=self.on_top,
                          fade=self.fade, fit_text=bool(getattr(self, "fit_all", False)),
                          help=bool(getattr(self, "help_on", True)),
                          hide=sorted(self.hidden), fold=sorted(getattr(self, "folded", ())),
                          geometry="%dx%d+%d+%d" % (w, h, x, y), base=self.BASE_H,
                          dpi=getattr(self, "dpi", 1.0),
                          full_h=round(getattr(self, "full_h", None) or 0, 1) or None)
        for gone in ("tray", "notify", "tray_only", "button", "strip", "snap"):     # 8.2, 9.1: switches no more
            self.state.pop(gone, None)
        self._write_state()

    def _write_state(self):
        try:
            tmp = os.path.join(self.local, STATE + ".tmp.%d" % os.getpid())
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f, indent=1)
            os.replace(tmp, os.path.join(self.local, STATE))
        except OSError:
            pass

    def _load_initial_layout(self):
        if getattr(self, "embedded", False) and hasattr(self.host, "get_layout"):
            return layout_normalize(self.host.get_layout())
        shared = _load_shared_settings().get("layout") if not (self.frozen or self.demo) else None
        if shared is not None:
            return layout_normalize(shared)
        if isinstance(self.state.get("layout"), dict):
            return layout_normalize(self.state.get("layout"))
        return layout_copy(DEFAULT_LAYOUT)

    def get_layout(self):
        cur = getattr(self, "layout", None)
        return layout_normalize(cur) if cur is not None else layout_copy(DEFAULT_LAYOUT)

    def get_saved_layouts(self):
        if getattr(self, "embedded", False) and hasattr(self.host, "get_layouts"):
            raw = self.host.get_layouts()
        else:
            raw = _load_shared_settings().get("layouts")
        if not isinstance(raw, dict):
            return {}
        return dict((str(k), layout_normalize(v)) for k, v in raw.items() if isinstance(k, str) and k.strip())

    def apply_layout(self, tree, save=True):
        self.layout = layout_normalize(tree)
        if save and not getattr(self, "frozen", None) and not getattr(self, "demo", None):
            if getattr(self, "embedded", False) and hasattr(self.host, "set_layout"):
                self.host.set_layout(self.layout)
            else:
                doc = _load_shared_settings()
                doc["layout"] = layout_copy(self.layout)
                _save_shared_settings(doc)
                if self.local:
                    self.state["layout"] = layout_copy(self.layout)
                    self._write_state()
        self.redraw()

    def save_named_layout(self, name):
        clean = " ".join(str(name or "").split())[:40]
        if not clean:
            return False
        cur = self.get_layout()
        if getattr(self, "embedded", False) and hasattr(self.host, "save_named_layout"):
            self.host.save_named_layout(clean, cur)
        else:
            doc = _load_shared_settings()
            saved = doc.get("layouts") if isinstance(doc.get("layouts"), dict) else {}
            saved[clean] = layout_copy(cur)
            doc["layouts"] = saved
            doc["layout"] = layout_copy(cur)
            _save_shared_settings(doc)
        return True

    def delete_named_layout(self, name):
        if getattr(self, "embedded", False) and hasattr(self.host, "delete_named_layout"):
            self.host.delete_named_layout(name)
        else:
            doc = _load_shared_settings()
            saved = doc.get("layouts") if isinstance(doc.get("layouts"), dict) else {}
            if name in saved:
                saved.pop(name, None)
                doc["layouts"] = saved
                _save_shared_settings(doc)

    def reset_layout(self):
        self.apply_layout(layout_copy(DEFAULT_LAYOUT), save=True)

    def close_save_layout(self):
        win, self.save_layout_win = getattr(self, "save_layout_win", None), None
        if win is not None:
            try:
                win.destroy()
            except self.tk.TclError:
                pass

    def prompt_save_layout(self):
        """Dark frameless popup asking for a custom name to save the current section layout."""
        tk = self.tk
        self.close_save_layout()
        k = max(1.0, min(1.5, self.scale()))
        w, h = int(320 * k), int(146 * k)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x = max(10, min(sw - w - 10, self.geo[0] + (self.geo[2] - w) // 2))
        y = max(10, min(sh - h - 40, self.geo[1] + (self.geo[3] - h) // 2))
        win, box = self._make_popup("Save layout as...", w, h, x, y, int(260 * k), int(130 * k),
                                    self.close_save_layout, k=k)
        if hasattr(win, "_popup_grip"):
            try:
                win._popup_grip.place_forget()
            except tk.TclError:
                pass
        pad = int(14 * k)
        tk.Label(box, text="Name for this layout (shared across projects):", bg=BG, fg=DIM, anchor="w",
                 font=self.font(11 * k)).pack(fill="x", padx=pad, pady=(int(10 * k), int(6 * k)))
        var = tk.StringVar(value="")
        entry = tk.Entry(box, textvariable=var, bg=PANEL, fg=TEXT, insertbackground=TEXT, relief="flat", bd=0,
                         highlightthickness=1, highlightbackground=LINE, highlightcolor=ACCENT,
                         font=self.font(12 * k))
        entry.pack(fill="x", padx=pad, ipady=int(5 * k))
        btns = tk.Frame(box, bg=BG, bd=0, highlightthickness=0)
        btns.pack(fill="x", padx=pad, pady=(int(12 * k), int(10 * k)))

        def do_save(_e=None):
            if self.save_named_layout(var.get()):
                self.close_save_layout()

        save_btn = tk.Button(btns, text="Save", command=do_save, bg=ACCENT, fg=TEXT, activebackground=ACCENT,
                             activeforeground=TEXT, relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                             padx=int(14 * k), pady=int(4 * k), font=self.font(11 * k, True))
        save_btn.pack(side="right", padx=(int(8 * k), 0))
        cancel_btn = tk.Button(btns, text="Cancel", command=self.close_save_layout, bg=CARD, fg=DIM,
                               activebackground=CARD_HI, activeforeground=TEXT, relief="flat", bd=0,
                               highlightthickness=0, cursor="hand2", padx=int(12 * k), pady=int(4 * k),
                               font=self.font(11 * k))
        cancel_btn.pack(side="right")
        entry.bind("<Return>", do_save)
        win.bind("<Escape>", lambda e: self.close_save_layout())
        win.protocol("WM_DELETE_WINDOW", self.close_save_layout)
        self.save_layout_win = win
        try:
            win.lift()
            win.focus_force()
            entry.focus_set()
        except tk.TclError:
            pass

    def windows(self):
        return [w for w in (self.root, self.body) if w is not None]

    def _apply_window(self):
        if getattr(self, "embedded", False):
            return                  # 9.0: stay on top and see-through are the app window's
        for win in self.windows():
            for name, value in (("-topmost", bool(self.on_top)),
                                ("-alpha", self.body_alpha if win is self.body else self.alpha)):
                try:
                    win.attributes(name, value)
                except self.tk.TclError:
                    pass

    # -- place and size ---------------------------------------------------------------------------------------------
    def _zc(self, z):
        """The size of the text kept within 62 to 240 percent of the screen's own scaling (7.93: of 96 dpi
        before)."""
        d = getattr(self, "dpi", 1.0) or 1.0
        return min(2.4 * d, max(0.62 * d, z))

    def scale(self):
        """How large everything is drawn. 7.9: in the bar view by its height (its width is its length). 7.91: in
        the full and the small view by the window's size of text (zoom), not by its width (until 7.9, and still in
        a window that has no zoom yet: width / BASE_W)."""
        if getattr(self, "view", "") == "bar":
            return self._zc(self.geo[3] / float(self.BAR_H))
        zoom = getattr(self, "zoom", None)
        if zoom:
            return self._zc(zoom)
        return self._zc(self.geo[2] / float(self.BASE_W))

    def _sync_zoom(self):
        """7.91: in the bar view its height is the size of the text, for the other views too."""
        if getattr(self, "view", "") == "bar":
            self.zoom = self._zc(self.geo[3] / float(self.BAR_H))

    def _full_min_w(self):
        """7.91: the narrowest the full and the small view may be at this size of text (their boxes need about
        400 pixels at 100 percent; until 7.9 a width under 440 made the text smaller instead)."""
        return max(self.MIN_W, int(400 * self.scale()))

    def head_h(self):
        """The height of the top bar, in whole pixels (the body window starts right below it)."""
        return int(round(self.BAR_H * self.scale()))

    def _bar_h(self, h):
        """7.9: a height the bar view can have (62 to 240 percent of the top bar)."""
        d = getattr(self, "dpi", 1.0) or 1.0
        return int(min(round(self.BAR_H * 2.4 * d), max(math.ceil(self.BAR_H * 0.62 * d), round(h))))

    def _bar_min_w(self, h):
        """7.9: the shortest a bar of height h may be: room for the dot, the agent's name and the three buttons."""
        return max(self.MIN_W, int(200 * h / float(self.BAR_H)))

    def place(self):
        """Put the window (both of its parts) where self.geo says. 9.0: a tab is where the app puts it."""
        if getattr(self, "embedded", False):
            return
        x, y, w, h = self.geo
        try:
            if self.split:
                hh = self.head_h()
                self.root.geometry("%dx%d+%d+%d" % (w, hh, x, y))
                if self.view != "bar":          # 7.8: the bar view has no body
                    self.body.geometry("%dx%d+%d+%d" % (w, max(1, h - hh), x, y + hh))
            else:
                self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        except self.tk.TclError:
            pass

    def _body_aside(self):
        """7.9: while a pull on the corner makes the window the bar, the body's window stays on the screen, as one
        pixel under the bar's grip: the mouse button went down on it, and taking it away would end the drag. It goes
        when the button is let go (`_release`)."""
        if self.split and self.body is not None:
            x, y, w, h = self.geo
            try:
                self.body.geometry("1x1+%d+%d" % (x + w - 2, y + h - 2))
            except self.tk.TclError:
                pass

    def _show_body(self, on):
        """7.8: the body's window on the screen (on) or away (the bar view)."""
        if self.body is None:
            return
        try:
            if on:
                self.body.deiconify()
            else:
                self.body.withdraw()
        except self.tk.TclError:
            pass

    def corner(self, w, h):
        """The window's first place: the lower right corner of the main screen (7.93: on Windows of its work area,
        the screen without the taskbar)."""
        d = getattr(self, "dpi", 1.0) or 1.0
        if getattr(self, "wsys", "") == "win32":
            box = self.screen_box(0, 0, 10, 10)
            return corner_xy("br", w, h, box, int(round(FIRST_GAP * d)))
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        return max(0, sw - w - int(28 * d)), max(0, sh - h - int(90 * d))

    def on_screen(self, x, y, w):
        """True when the window's top bar at (x, y) is on a screen that is there, so it can be seen and grabbed."""
        if os.name == "nt":
            try:
                import ctypes

                class Rect(ctypes.Structure):
                    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long),
                                ("bottom", ctypes.c_long)]
                user32 = ctypes.windll.user32
                user32.MonitorFromRect.restype = ctypes.c_void_p
                box = Rect(int(x) + 40, int(y), int(x + w) - 40, int(y) + 20)
                return bool(user32.MonitorFromRect(ctypes.byref(box), 0))       # 0: no screen there -> NULL
            except Exception:  # noqa: BLE001
                pass
        try:
            # the whole desktop: on a Mac it can start left of or above the main screen (a second screen there)
            r = self.root
            left, top = min(0, r.winfo_vrootx()), min(0, r.winfo_vrooty())
            right = max(r.winfo_screenwidth(), r.winfo_vrootx() + r.winfo_vrootwidth())
            bottom = max(r.winfo_screenheight(), r.winfo_vrooty() + r.winfo_vrootheight())
        except self.tk.TclError:
            return True
        return x + w > left + 80 and x < right - 80 and top - 4 <= y < bottom - 30

    def screen_box(self, x, y, w, h):
        """7.1: the screen that the rectangle (x, y, w, h) is on, as (left, top, right, bottom). On Windows: the
        work area of that monitor (the screen without the taskbar). Elsewhere: the whole desktop as Tk knows it
        (on X11 that is all monitors together; on a Mac it can start left of or above the main screen)."""
        if os.name == "nt":
            try:
                import ctypes

                class Rect(ctypes.Structure):
                    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long),
                                ("bottom", ctypes.c_long)]

                class Info(ctypes.Structure):       # MONITORINFO
                    _fields_ = [("size", ctypes.c_ulong), ("monitor", Rect), ("work", Rect),
                                ("flags", ctypes.c_ulong)]
                user32 = ctypes.windll.user32
                user32.MonitorFromRect.restype = ctypes.c_void_p
                rect = Rect(int(x), int(y), int(x + w), int(y + h))
                monitor = user32.MonitorFromRect(ctypes.byref(rect), 2)        # 2: the nearest screen
                info = Info()
                info.size = ctypes.sizeof(Info)
                if monitor and user32.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):
                    box = (int(info.work.left), int(info.work.top), int(info.work.right), int(info.work.bottom))
                    if box[2] - box[0] >= 200 and box[3] - box[1] >= 150:
                        return box
            except Exception:  # noqa: BLE001 - no such call: the screen as Tk knows it
                pass
        r = self.root
        try:
            left, top = min(0, r.winfo_vrootx()), min(0, r.winfo_vrooty())
            return (left, top, max(r.winfo_screenwidth(), r.winfo_vrootx() + r.winfo_vrootwidth()),
                    max(r.winfo_screenheight(), r.winfo_vrooty() + r.winfo_vrootheight()))
        except Exception:  # noqa: BLE001
            return (0, 0, r.winfo_screenwidth(), r.winfo_screenheight())

    def _ensure_win_id(self):
        if not getattr(self, "_win_id", None):
            self._win_id = "%d-%s" % (os.getpid(), uuid.uuid4().hex[:10])
        _LIVE_OVERLAY_IDS.add(self._win_id)
        return self._win_id

    def _offset_standalone(self, x, y, w, h, box):
        """Cascade a new standalone overlay up-left when another live project overlay already occupies (x, y)."""
        iid = self._ensure_win_id()
        d = getattr(self, "dpi", 1.0) or 1.0
        step = max(20, int(round(36 * d)))
        tol = max(12, step // 2)
        norm_local = os.path.normcase(os.path.abspath(self.local)) if self.local else ""

        def pick(live):
            cx, cy = int(x), int(y)
            others = [rec for k, rec in live.items() if k != iid]
            for _ in range(12):
                if not any(abs(o["x"] - cx) < tol and abs(o["y"] - cy) < tol for o in others):
                    break
                nx, ny = fit_place(cx - step, cy - step, w, h, box)
                if (nx, ny) == (cx, cy):
                    break
                cx, cy = nx, ny
            live[iid] = {"pid": os.getpid(), "local": norm_local, "x": cx, "y": cy, "w": int(w), "h": int(h)}
            return cx, cy

        res = _overlay_registry_update(pick)
        return res if res is not None else (int(x), int(y))

    def _register_window(self, x, y, w, h):
        iid = self._ensure_win_id()
        norm_local = os.path.normcase(os.path.abspath(self.local)) if self.local else ""

        def put(live):
            live[iid] = {"pid": os.getpid(), "local": norm_local, "x": int(x), "y": int(y), "w": int(w), "h": int(h)}

        _overlay_registry_update(put)

    def _update_window_pos(self):
        if getattr(self, "embedded", False) or getattr(self, "demo", False) or getattr(self, "frozen", None) is not None:
            return
        if not getattr(self, "_win_id", None):
            return
        x, y, w, h = self.geo
        self._register_window(x, y, w, h)

    def _unregister_window(self):
        iid = getattr(self, "_win_id", None)
        if not iid:
            return
        self._win_id = None
        _LIVE_OVERLAY_IDS.discard(iid)
        _overlay_registry_update(lambda live: live.pop(iid, None))

    def to_corner(self):
        """Back to the first place (the menu, and `uak overlay --reset` for a window nobody can see)."""
        w, h = self.geo[2], self.geo[3]
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        w, h = min(w, sw - 40), min(h, sh - 100)
        x, y = self.corner(w, h)
        self.geo = [x, y, max(self.MIN_W, w), max(self.MIN_H, h)]
        self.place()
        self._save_state()
        self._update_window_pos()

    def shown(self, section):
        return section not in self.hidden

    def toggle_section(self, section):
        if section in self.hidden:
            self.hidden.discard(section)
        else:
            self.hidden.add(section)
        self._save_state()
        self.redraw()

    def toggle_fold(self, section):
        """7.5: a click on a box's heading folds the box to its heading, the next one opens it again."""
        folded = self.__dict__.setdefault("folded", set())
        if section in folded:
            folded.discard(section)
        else:
            folded.add(section)
        self._save_state()
        self.redraw()

    def _framed_moved(self, e):
        if e.widget is self.root and not self.split and not self.minimized:    # 7.1: a minimized window has no place
            h = self.root.winfo_height()
            self.geo = [self.root.winfo_x(), self.root.winfo_y(), max(self.MIN_W, self.root.winfo_width()),
                        self._bar_h(h) if self.view == "bar" else max(self.MIN_H, h)]
            self._sync_zoom()

    def set_scale(self, factor):
        """The menu's Size: the window at 75 to 200 percent. 7.91: it sets the size of the text (zoom) and the
        window grows or shrinks with it, as long and as wide for that size as it is now; only what does not fit the
        screen is made smaller."""
        x, y, w, h = self.geo
        old = self.scale()
        self.zoom = self._zc(factor * (getattr(self, "dpi", 1.0) or 1.0))      # 7.93: 100% is the screen's own
        self.narrow_bar = None
        if getattr(self, "embedded", False):
            # 9.0: in a tab only the text gets larger or smaller; the window is the app's (the bar view's size is
            # its height: the app makes it that tall)
            self.host.zoom_changed(self, self.zoom)
            self._save_state()
            self.redraw()
            return
        box = self.screen_box(x, y, w, h)
        if self.view == "bar":
            nh = self._bar_h(self.BAR_H * self.zoom)
            nw = max(self._bar_min_w(nh), min(int(round(w * self.zoom / old)), box[2] - box[0]))
        else:
            nw = int(round(w * self.zoom / old))
            nh = int((self.BASE_H if self.view == "full" else self.SMALL_H) * self.zoom)
            # 7.1: the size is made to fit the screen too, not only the place (200% on a screen of 1100x800 was
            # 880x920, taller than the screen). A size that does not fit gets as large as the screen lets it, in
            # the same shape. The screen is the one the window is on (it was always the main screen).
            fw, fh = fit_size(nw, nh, box[2] - box[0], box[3] - box[1])
            if fw < nw:                 # the screen is too small for that size: the text as large as fits
                self.zoom = self._zc(self.zoom * fw / float(nw))
            nw, nh = max(self._full_min_w(), fw), max(self.MIN_H, fh)
        # the lower right corner stays where it is, when it fits
        nx, ny = fit_place(x + w - nw, y + h - nh, nw, nh, box)
        self.geo = [nx, ny, nw, nh]
        self.place()
        self._save_state()
        self.redraw()

    # -- mouse ------------------------------------------------------------------------------------------------------
    def _zone(self, x, y):
        """What a point of the window (its own coordinates, the top bar included) is for."""
        w, h = self.geo[2], self.geo[3]
        s = self.scale()
        hh = self.head_h()
        tab = getattr(self, "embedded", False)
        if self.view == "bar" and x > w - 8 * s and not tab:
            return "size"           # 7.9: the bar's right end, right of "x": its grip (9.0: not in a tab)
        if x > w - 22 * s and y > h - 22 * s and self.view != "bar" and not tab:
            return "size"
        if y < hh:
            # 7.1: "–" minimizes the window; the view has a button of its own (9.1: _top_buttons, from the right)
            for key, x0 in reversed(self._top_buttons(w, s)):
                if x > x0:
                    return key
        if y < hh and self.list_zone and self.list_zone[0] <= x <= self.list_zone[1]:
            return "list"
        if y < hh and getattr(self, "replay_zone", None) and self.replay_zone[0] <= x <= self.replay_zone[1]:
            return "rptop"          # 7.98: the replay's icon
        if y < hh and self.hist_zone and self.hist_zone[0] <= x <= self.hist_zone[1]:
            return "tasks"
        if y < hh and getattr(self, "ue_zone", None) and self.ue_zone[0] <= x <= self.ue_zone[1]:
            return "ue"
        if y >= hh:
            for x0, y0, x1, y1, what in self.zones:      # what the body drew as something to click or drag
                if x0 <= x <= x1 and y0 <= y <= y1:
                    return what
        return "bar" if y < hh else ("" if tab else "move")     # 9.0: a tab is not moved by a drag

    def _press(self, e, part="head"):
        y = e.y + (self.head_h() if (part == "body" and self.split) else 0)
        zone = self._zone(e.x, y)
        if self.fade and y < self.head_h():
            self.pinned = True          # a click on the top bar: the body is back until the cursor leaves
        self.drag = (zone, e.x_root, e.y_root) + tuple(self.geo) + (False,)
        self.drag_view = getattr(self, "view", "")     # 7.9: a pull on the corner may make the window the bar
        self.click_zone = zone
        self.click_x = e.x                  # 7.91: where on the replay's bar
        self.drag_x = e.x - e.x_root
        self.drag_y = y - e.y_root      # the pointer's place on the screen to its place in the window
        self.drag_split = None
        self.dock_drag, self.dock_target, self.dock_pos = None, None, None
        if zone.startswith("bar:"):
            self._drag_bar(zone[4:], y)
        elif zone == "rp:seek":             # 8.1: the replay's bar: the press goes there, a drag scrubs
            self._scrub_start(e.x)
        elif zone.startswith("split:"):
            sp = getattr(self, "splitters", {}).get(zone[6:])
            if sp:
                self.drag_split = (zone[6:], dict(sp))
        # 9.3: in a tab of an app without the system's frame, the top bar (and the collapsed bar) moves the window
        if getattr(self, "embedded", False) and y < self.head_h():
            self.host.pin()             # 9.4: a click on the top bar: the page is back until the pointer leaves
        start = getattr(self.host, "move_start", None) if getattr(self, "embedded", False) else None
        self.host_moving = bool(zone == "bar" and start is not None and start(e.x_root, e.y_root))

    def _double(self, e, part="head"):
        y = e.y + (self.head_h() if (part == "body" and self.split) else 0)
        # a double click on an icon, a row or "Back to now" is not one on the window: both clicks must have been on
        # the window itself (the first one may have changed what is under the pointer)
        zone = self._zone(e.x, y)
        if self.click_zone in ("bar", "move") and zone in ("bar", "move"):
            if getattr(self, "embedded", False) and getattr(self.host, "frameless", False):
                self.host.toggle_max()      # 9.3: as on any window's title bar: it fills the screen, or not
            else:
                self.toggle_view()
        elif zone.startswith("bar:"):
            self._press(e, part)        # the bar of a box: a second grab is a grab

    def _wheel(self, e):
        """The mouse wheel turns the box of actions, or the list of tasks while that page is open."""
        up = getattr(e, "num", 0) == 4 or (getattr(e, "num", 0) != 5 and getattr(e, "delta", 0) > 0)
        self.scroll_by("tasks" if self.page else "steps", -3 if up else 3)

    def redraw(self):
        """Draw now. A click or a turn of the wheel shows at once, also while no agent works and the window
        otherwise draws four times a second."""
        try:
            self.draw()
            self.drawn = time.time()
        except Exception:  # noqa: BLE001 - the next tick draws again
            self.drawn = 0.0

    def scroll_by(self, key, rows):
        st = self.scroll.get(key)
        if st:
            st["off"] = max(0, min(st["off"] + rows, max(0, st["total"] - st.get("rows", 1))))
            self.redraw_soon()

    def redraw_soon(self):
        """7.6: draw once, as soon as the turns of the wheel (or the moves of a bar) that came in together are
        counted: they come many a second, and each drew the whole window on its own, so a quick turn lagged."""
        if getattr(self, "_redraw_due", None) is None:
            try:
                self._redraw_due = self.root.after_idle(self._redraw_now)
                return
            except Exception:  # noqa: BLE001 - no Tk to wait on: at once
                pass
            self.redraw()

    def _redraw_now(self):
        self._redraw_due = None
        self.redraw()

    def scrolled(self, key, owner, total, rows):
        """How many rows the box `key` is turned away from its newest row. It stays where the mouse put it: rows
        that come in on top push it on, so the same rows stay in view. Another task in the box starts at its top."""
        st = self.scroll.setdefault(key, {"off": 0, "of": owner, "total": total})
        if st["of"] != owner:
            st.update(off=0, of=owner)
        elif st["off"] > 0 and total > st["total"]:
            st["off"] += total - st["total"]
        st["total"], st["rows"] = total, rows
        st["off"] = max(0, min(st["off"], max(0, total - rows)))
        return st["off"]

    def _bar(self, key, x, y0, y1, total, rows, off, s):
        """The thin bar at the right of a box that holds more rows than it shows; it can be dragged."""
        self.bars.pop(key, None)
        if total <= rows or y1 - y0 < 20 * s:
            return
        c = self.bc
        length = max(14 * s, (y1 - y0) * rows / float(total))
        at = y0 + (y1 - y0 - length) * off / float(total - rows)
        _line(c, x, y0, x, y1, fill=mix(LINE, BG, 0.3), width=max(2, 3 * s), capstyle="round")
        _line(c, x, at, x, at + length, fill=mix(DIM, BG, 0.25), width=max(2, 3 * s), capstyle="round")
        self.bars[key] = (y0, y1, length, total, rows)
        self.zones.append((x - 8 * s, y0, x + 6 * s, y1, "bar:" + key))

    def _drag_bar(self, key, y):
        """The bar of the box `key` follows the pointer (y in the whole window's coordinates)."""
        got, st = self.bars.get(key), self.scroll.get(key)
        if not got or not st:
            return
        y0, y1, length, total, rows = got
        share = (y - y0 - length / 2.0) / max(1.0, (y1 - y0 - length))
        st["off"] = int(round(max(0.0, min(1.0, share)) * (total - rows)))
        self.redraw_soon()

    # -- the history --------------------------------------------------------------------------------------------------
    def viewed(self):
        """The task on view: the task of now, or the task that was picked (another session's, an earlier one of
        the log, or one of the history's files) while the window still has it. 7.91: in a replay, the task as it
        was at the replay's step."""
        rp = getattr(self, "rp", None)
        if rp:
            board = rp["board"]
            return board.feeds.get(rp["session"]) or board
        if self.sel is not None:
            for task in self.feed.history:
                if task.key() == self.sel:
                    return task
            if self.sel_feed is not None and self.sel_feed.key() == self.sel:
                return self.sel_feed
            self.sel, self.sel_feed = None, None
        return self.feed

    def pick(self, target):
        """Show a task and leave the page of tasks. target: None for the task of now, a Feed of the log, or
        (facts, file name) for a task of the history's files."""
        self.page = False
        self.hist_mark = self.feed.last
        if target is None:
            self.sel, self.sel_feed = None, None
        elif isinstance(target, tuple):
            task = self.archive.task(target[0], target[1])
            if task is not None:
                self.sel, self.sel_feed = task.key(), task
                self.sel_src = target[1]        # 7.91: the replay reads that file
        else:
            self.sel, self.sel_feed = target.key(), None
        self.sync_list()
        self.redraw()

    def toggle_page(self):
        self.page = not self.page
        self.hist_mark = self.feed.last
        if self.page:
            self.archive.scan(force=True)
        self.redraw()

    def task_count(self):
        """How many tasks there are besides the task of now: the log's and the history's."""
        return len(self.feed.history) + len(self.archive.rows)

    def nth_earlier(self, n):
        """The n-th task counted back from now (1: the one before this), as pick() takes it, or None."""
        hist = self.feed.history
        if 0 < n <= len(hist):
            return hist[-n]
        rows = self.archive.rows
        return rows[n - len(hist) - 1] if len(hist) < n <= len(hist) + len(rows) else None

    # -- the replay (7.91) -------------------------------------------------------------------------------------------
    # The owner: "can we add a replay mode that takes the user through a summary of what all the agent did every step
    # and why while showing the agent visual and what files were touched when they were touched and why as well?"
    # The task's own lines (the log's, or the history file's it came from) are read again, one action at a time,
    # into a Board of their own: at each step the window shows the task exactly as it stood then (the headline with
    # the agent's picture, what and why; the plan; the actions so far; the team; the files, the step's own lit) and a
    # strip with the step, its files and the buttons. It plays by itself (RP_STEP seconds a step) or step by step.
    RP_STEP = 2.6
    RP_SPEEDS = (1, 2, 5, 10, 20)       # 7.98, the owner: "add up to a 20x speed" (until 7.97: 1, 2, 4)

    def replay_lines(self, task):
        """Every line of the task's session up to its end, from where the task is kept: the made-up task's lines
        (--demo), the history's file it was picked from, the log of now."""
        if self.demo is not None:
            return list(getattr(self, "demo_seen", None) or [])
        paths = []
        src = getattr(self, "sel_src", None)
        if src and task is self.sel_feed and self.archive.dir:
            paths.append(os.path.join(self.archive.dir, src))
        if self.archive.log:
            paths.append(self.archive.log)
        lines = []
        for path in paths:
            try:
                lines.extend(Archive.lines_of(path))
            except (OSError, IOError, ValueError, EOFError):
                continue
        return lines

    def replay_start(self, task=None):
        """Begin the replay of the task on view (or `task`), at its first step, playing."""
        task = task if task is not None else self.viewed()
        if getattr(self, "rp", None):
            self.replay_close()
            task = self.viewed()
        session = str(getattr(task, "session", "") or "")
        t0 = float(task.task_started or (task.steps[0][0] if task.steps else 0.0) or 0.0)
        t1 = float(task.finished or 0.0) if getattr(task, "frozen", False) else 0.0
        t1 = t1 or float("inf")

        def ts(e):
            try:
                return float(e.get("ts") or 0.0)
            except (TypeError, ValueError):
                return 0.0
        lines = [e for e in self.replay_lines(task) if isinstance(e, dict) and ts(e) and
                 (not e.get("session") or str(e.get("session")) == session or not session)]
        lines.sort(key=ts)
        body = [e for e in lines if t0 - 0.01 <= ts(e) <= t1 + 0.01]
        stops = [i for i, e in enumerate(body) if e.get("kind") in DOING]
        if not stops:
            self._tell("Replay", "This task has no steps to replay (its lines are no longer in the log).")
            return
        base = Board(list(getattr(self.feed, "roles", None) or ()))
        for e in lines:
            if ts(e) >= t0 - 0.01:
                break
            try:
                base.add(dict(e))
            except Exception:  # noqa: BLE001 - a line nobody can read is one line less
                continue
        for feed in base.feeds.values():
            feed.history = []           # the earlier tasks are not shown in a replay: copies stay small
        self.rp = {"body": body, "stops": stops, "i": -1, "base": base, "board": None, "k": 0, "session": session,
                   "playing": True, "speed": 1, "next": 0.0, "t0": t0, "ts": t0, "view": self.view, "seek": None,
                   "title": task.title()}
        self.page = False
        if self.view != "full":
            self.set_view("full")
        self._replay_goto(0)

    def _replay_goto(self, i):
        """Show the replay at step i (0 is the first): its lines read up to that step, and the lines after it that
        are no step of their own (an answer, a result, the report) up to the next."""
        rp = getattr(self, "rp", None)
        if not rp:
            return
        stops, body = rp["stops"], rp["body"]
        i = max(0, min(i, len(stops) - 1))
        if rp["board"] is None or i < rp["i"]:
            rp["board"], rp["k"] = copy.deepcopy(rp["base"]), 0
        end = stops[i + 1] if i + 1 < len(stops) else len(body)
        while rp["k"] < end:
            try:
                rp["board"].add(dict(body[rp["k"]]))
            except Exception:  # noqa: BLE001
                pass
            rp["k"] += 1
        rp["i"] = i
        try:
            rp["ts"] = float(body[stops[i]].get("ts") or rp["t0"])
        except (TypeError, ValueError):
            pass
        rp["next"] = time.time() + self.RP_STEP / rp["speed"]
        self.redraw()

    def _replay_now(self):
        """The moment a replay shows: just after its step (the step's files are lit as fresh)."""
        rp = getattr(self, "rp", None)
        return (rp["ts"] + 0.5) if rp else self.now()

    def _replay_tick(self):
        """Each round of the window: a playing replay goes to its next step when that step's time is up, and stops
        at its last."""
        rp = getattr(self, "rp", None)
        scrub = rp.get("scrub") if rp else None
        if scrub and scrub.get("want") is not None and scrub["want"] != rp["i"]:
            scrub["at"] = time.time()           # 8.1: the last place of a quick scrub
            self._replay_goto(scrub["want"])
            return
        if not rp or not rp["playing"] or time.time() < rp["next"]:
            return
        if rp["i"] + 1 < len(rp["stops"]):
            self._replay_goto(rp["i"] + 1)
        else:
            rp["playing"] = False
            self.redraw()

    def replay_button(self, what):
        """One of the replay strip's buttons: first, back, play or pause, next, last, speed, seek, close."""
        rp = getattr(self, "rp", None)
        if not rp:
            return
        n = len(rp["stops"])
        if what == "close":
            self.replay_close()
            return
        if what == "play":
            if not rp["playing"] and rp["i"] + 1 >= n:
                self._replay_goto(0)            # at the end: play from the start
            rp["playing"] = not rp["playing"]
            rp["next"] = time.time() + self.RP_STEP / rp["speed"]
        elif what == "speed" or what.startswith("speed="):
            speeds = self.RP_SPEEDS
            if what.startswith("speed="):       # 7.98: a speed picked in the menu
                try:
                    rp["speed"] = int(what[6:]) if int(what[6:]) in speeds else rp["speed"]
                except ValueError:
                    pass
            else:
                rp["speed"] = speeds[(speeds.index(rp["speed"]) + 1) % len(speeds)] if rp["speed"] in speeds else 1
            rp["next"] = time.time() + self.RP_STEP / rp["speed"]
        elif what in ("first", "prev", "next", "last"):
            rp["playing"] = False if what in ("prev", "first") else rp["playing"]
            self._replay_goto({"first": 0, "prev": rp["i"] - 1, "next": rp["i"] + 1, "last": n - 1}[what])
            return
        elif what == "seek" and rp.get("seek"):
            x0, x1 = rp["seek"]
            frac = (getattr(self, "click_x", x0) - x0) / float(max(1.0, x1 - x0))
            self._replay_goto(int(round(max(0.0, min(1.0, frac)) * (n - 1))))
            return
        self.redraw()

    # 8.1, the owner: "scrubbing in the replay doesnt work, right now it just drags the window". A press on the
    # replay's bar goes to that step at once; moving with the button held goes through the steps (the replay holds
    # still meanwhile); letting go stays there, and a replay that was playing plays on from there.
    SCRUB_EVERY = 0.04      # seconds between two steps shown while scrubbing (going back reads the task again)

    def _scrub_start(self, x):
        rp = getattr(self, "rp", None)
        if not rp or not rp.get("seek"):
            return
        rp["scrub"] = {"playing": rp["playing"], "at": 0.0, "want": None}
        rp["playing"] = False
        self._scrub(x)

    def _scrub(self, x, final=False):
        """Show the step under x (window coordinates) on the replay's bar; while scrubbing at most every
        SCRUB_EVERY seconds, the last place always (final: the button was let go)."""
        rp = getattr(self, "rp", None)
        if not rp or not rp.get("seek"):
            return
        scrub = rp.get("scrub") or {"playing": rp["playing"], "at": 0.0, "want": None}
        rp["scrub"] = scrub
        x0, x1 = rp["seek"]
        n = len(rp["stops"])
        frac = (x - x0) / float(max(1.0, x1 - x0))
        scrub["want"] = int(round(max(0.0, min(1.0, frac)) * (n - 1)))
        now = time.time()
        if scrub["want"] != rp["i"] and (final or now - scrub["at"] >= self.SCRUB_EVERY):
            scrub["at"] = now
            self._replay_goto(scrub["want"])
        if final:
            rp["playing"] = bool(scrub["playing"]) and rp["i"] + 1 < n
            rp["next"] = time.time() + self.RP_STEP / rp["speed"]
            rp.pop("scrub", None)
            self.redraw()

    def replay_close(self):
        """End the replay: the window shows what it showed before, in the view it had."""
        rp, self.rp = getattr(self, "rp", None), None
        if rp and rp.get("view") and rp["view"] != self.view:
            self.set_view(rp["view"])
        self.redraw()

    def _rp_icon(self, c, key, cx, cy, s, lit):
        """A replay button's sign, drawn as lines (no font has all of them): first, back, play, pause, next, last,
        close."""
        col = TEXT if lit else DIM
        q, lw = 4.2 * s, max(1.2, 1.5 * s)
        if self.lit("rp:" + key):
            rrect(c, cx - 10 * s, cy - 9 * s, cx + 10 * s, cy + 9 * s, 5 * s, fill=CARD_HI, outline="")
        if key in ("play",):
            _poly(c, cx - q * 0.7, cy - q, cx - q * 0.7, cy + q, cx + q, cy, fill=col, outline="")
        elif key == "pause":
            for dx in (-2.4 * s, 2.4 * s):
                _line(c, cx + dx, cy - q, cx + dx, cy + q, fill=col, width=max(2, 2.2 * s))
        elif key in ("prev", "first"):
            _poly(c, cx + q * 0.6, cy - q, cx + q * 0.6, cy + q, cx - q * 0.8, cy, fill=col, outline="")
            if key == "first":
                _line(c, cx - q, cy - q, cx - q, cy + q, fill=col, width=lw)
        elif key in ("next", "last"):
            _poly(c, cx - q * 0.6, cy - q, cx - q * 0.6, cy + q, cx + q * 0.8, cy, fill=col, outline="")
            if key == "last":
                _line(c, cx + q, cy - q, cx + q, cy + q, fill=col, width=lw)
        elif key == "close":
            _line(c, cx - q * 0.8, cy - q * 0.8, cx + q * 0.8, cy + q * 0.8, fill=col, width=lw, capstyle="round")
            _line(c, cx - q * 0.8, cy + q * 0.8, cx + q * 0.8, cy - q * 0.8, fill=col, width=lw, capstyle="round")

    def _replay_strip(self, W, s, y, now):
        """The replay's strip under the top bar: REPLAY, the step and how far into the task it is, the buttons; a
        bar for the whole task (each step a mark: a change orange, the step on view white; a click goes there); the
        files of the step, what happened to each, and why. Returns its height."""
        rp, c = self.rp, self.bc
        n, i = len(rp["stops"]), rp["i"]
        line = rp["body"][rp["stops"][i]]
        x0, x1 = 10 * s, W - 10 * s
        h1, h2, h3 = 24 * s, 14 * s, 18 * s
        h = h1 + h2 + h3 + 6 * s
        rrect(c, x0, y, x1, y + h, 6 * s, fill=mix(REPLAY_COLOR, BG, 0.86), outline=mix(REPLAY_COLOR, BG, 0.6),
              width=1)
        rrect(c, x0, y, x0 + 4 * s, y + h, 2 * s, fill=REPLAY_COLOR, outline="")
        f_b, f, f_s = self.font(10 * s, True), self.font(10 * s), self.font(9 * s)
        tx = x0 + 12 * s
        c.create_text(tx, y + h1 / 2, anchor="w", text="REPLAY", fill=REPLAY_COLOR, font=f_b)
        tx += f_b.measure("REPLAY") + 8 * s
        # the buttons, from the right: close, speed, last, next, play or pause, back, first
        bx = x1 - 14 * s
        keys = [("close", "Close the replay"),
                ("speed", "Speed: %dx (click for %s; right-click the window for every speed)" % (
                    rp["speed"], "faster" if rp["speed"] < self.RP_SPEEDS[-1] else "back to 1x")),
                ("last", "The last step"), ("next", "Next step"),
                ("pause" if rp["playing"] else "play", "Pause" if rp["playing"] else "Play"),
                ("prev", "Step back"), ("first", "The first step")]
        for key, tip in keys:
            zone = "rp:" + ("play" if key == "pause" else key)
            if key == "speed":
                label = "%dx" % rp["speed"]
                wdt = f_s.measure(label) + 10 * s
                if self.lit(zone):
                    rrect(c, bx - wdt / 2, y + h1 / 2 - 9 * s, bx + wdt / 2, y + h1 / 2 + 9 * s, 5 * s,
                          fill=CARD_HI, outline="")
                c.create_text(bx, y + h1 / 2, text=label, fill=TEXT if self.lit(zone) else DIM, font=f_s)
                half = max(11 * s, wdt / 2)
            else:
                self._rp_icon(c, key, bx, y + h1 / 2, s, key in ("play", "pause"))
                half = 11 * s
            self.zones.append((bx - half, y, bx + half, y + h1, zone))
            self.hover_rects.append((bx - half, y, bx + half, y + h1, zone))
            self.tips.append((bx - half, y, bx + half, y + h1, zone, tip))
            bx -= half * 2 + 2 * s
        into = clock(max(0.0, rp["ts"] - rp["t0"]))
        words = "Step %d of %d · %s" % (i + 1, n, "the end of the task" if i + 1 >= n and not rp["playing"]
                                             else into + " into the task")
        c.create_text(tx, y + h1 / 2, anchor="w", text=self.fit(words, f, bx - tx), fill=TEXT, font=f)
        # the bar of the whole task
        sx0, sx1, sy = x0 + 12 * s, x1 - 12 * s, y + h1 + h2 / 2 - 1 * s
        rp["seek"] = (sx0, sx1)
        _line(c, sx0, sy, sx1, sy, fill=mix(REPLAY_COLOR, BG, 0.6), width=max(2, 3 * s), capstyle="round")
        frac = i / float(max(1, n - 1))
        _line(c, sx0, sy, sx0 + (sx1 - sx0) * frac, sy, fill=REPLAY_COLOR, width=max(2, 3 * s), capstyle="round")
        for j, k in enumerate(rp["stops"]):
            if rp["body"][k].get("kind") == "edit" or rp["body"][k].get("files") and \
                    any(isinstance(x, dict) and x.get("mode") == "edit" for x in rp["body"][k]["files"]):
                mx = sx0 + (sx1 - sx0) * j / float(max(1, n - 1))
                _line(c, mx, sy - 3.5 * s, mx, sy + 3.5 * s, fill=KIND_COLORS.get("edit", DIM), width=max(1, s))
        dx = sx0 + (sx1 - sx0) * frac
        _oval(c, dx - 4.5 * s, sy - 4.5 * s, dx + 4.5 * s, sy + 4.5 * s, fill=TEXT, outline=REPLAY_COLOR,
              width=max(1, s))
        self.zones.append((sx0 - 6 * s, y + h1, sx1 + 6 * s, y + h1 + h2, "rp:seek"))
        self.tips.append((sx0 - 6 * s, y + h1, sx1 + 6 * s, y + h1 + h2, "rp:seek",
                          "The whole task: a mark for each change. Click or drag to go there."))
        # the step's files: what happened to each, and why
        files = [x for x in (line.get("files") or []) if isinstance(x, (dict, str))]
        try:
            why = str(self.df.view(now).get("why") or "")     # the headline's why, the same words
        except Exception:  # noqa: BLE001
            why = ""
        why = why[5:] if why.startswith("for: ") else why   # the request itself: "why: <request>"
        if files:
            parts = []
            for x in files[:4]:
                path = x if isinstance(x, str) else str(x.get("path") or "")
                mode = "read" if isinstance(x, dict) and x.get("mode") == "read" else \
                    ("changed" if line.get("kind") == "edit" or (isinstance(x, dict) and x.get("mode") == "edit")
                     else "used")
                parts.append("%s %s" % (mode, re.split(r"[\\/]", path.rstrip("/\\"))[-1]))
            text = "Files: " + ", ".join(parts) + (" (+%d)" % (len(files) - 4) if len(files) > 4 else "")
            if why:
                text += " — why: " + why
        else:
            text = "No file at this step" + (" — why: " + why if why else "")
        c.create_text(x0 + 12 * s, y + h1 + h2 + h3 / 2 + 1 * s, anchor="w", text=self.fit(text, f_s, x1 - x0 - 24 * s),
                      fill=DIM, font=f_s)
        self.tips.append((x0, y + h1 + h2, x1, y + h, "rp:files", "\n".join(
            [("%s (%s)" % (x if isinstance(x, str) else x.get("path"), "read" if isinstance(x, dict) and
                                                                         x.get("mode") == "read" else "changed"))
             for x in files[:12]] + (["why: " + why] if why else [])) or "No file at this step"))
        return h

    # -- the history on the disk ------------------------------------------------------------------------------------
    HISTORY_CUTS = (("7d", "older than a week"), ("30d", "older than a month"), ("90d", "older than 3 months"),
                    ("180d", "older than 6 months"), ("365d", "older than a year"), ("all", "all of it"))

    def history_words(self):
        """What the history is, in a few words: how many tasks and how much room on the disk."""
        n = self.task_count()
        size = self.archive.bytes
        room = "%d bytes" % size if size < 1024 else "%.0f KB" % (size / 1024.0) if size < 1048576 else \
            "%.1f MB" % (size / 1048576.0)
        if self.demo is not None or not self.local:
            return "%d earlier task%s" % (n, "" if n == 1 else "s")        # the made-up task keeps nothing
        return "%d earlier task%s \u00b7 %s on the disk" % (n, "" if n == 1 else "s", room)

    def clear_history(self, word, label):
        """Delete the history up to a point, after the owner's yes. The deleting is `uak overlay --clear-history`
        (one place knows how), run beside the window so that it never waits."""
        if self.demo is not None or not self.local or self.clearing:
            return
        cutoff = None if word == "all" else time.time() - int(word[:-1]) * 86400.0
        self.archive.scan(force=True)

        def old(t0):
            try:
                return cutoff is None or float(t0 or 0) < cutoff
            except (TypeError, ValueError):
                return False
        count = sum(1 for t in self.feed.history if t.frozen and old(t.task_started)) + \
            sum(1 for facts, _n in self.archive.rows if old(facts.get("t0")))
        sure = not self.archive.reading         # while the files are still being read the number is not known
        what = "all of the history" if word == "all" else "the tasks " + label
        if sure and not count:
            self._tell("History", "There is nothing to delete: no task is %s." % label if word != "all" else
                       "There is nothing to delete: the history is empty.")
            return
        gone = ("%d task%s will be gone from the history for good." % (count, "" if count == 1 else "s")) if sure \
            else "They will be gone from the history for good."
        if not self._ask("Delete history", "Delete %s?\n\n%s The task that is running now stays." % (what, gone)):
            return
        project = os.path.dirname(os.path.dirname(os.path.abspath(self.local)))
        self.clearing = label

        def work():
            try:
                # 7.1: with the console Python and no console window (uak_command)
                cmd, kw = uak_command(["overlay", "--clear-history", word, "--yes"], here=getattr(self, "uak_here", None))
                done = subprocess.run(cmd, cwd=project, timeout=120, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      **kw)
                said = (done.stdout + done.stderr).decode("utf-8", "replace")
                if done.returncode != 0:
                    # 6.9: a delete that failed used to say nothing
                    last = [x.strip() for x in said.splitlines() if x.strip()]
                    self.clear_note = "Nothing was deleted: %s" % (last[-1] if last else "the command failed")
                elif "cannot be read" in said:
                    self.clear_note = ("Deleted. One or more files of the history are damaged and were left: `uak "
                                       "overlay --history` names them.")
            except Exception as exc:  # noqa: BLE001
                self.clear_note = "Nothing was deleted: %s" % exc
            finally:
                self.clearing = ""
                self.cleared_at = time.time()
                self.archive.checked = 0.0          # look at the folder again at the next tick

        threading.Thread(target=work, daemon=True).start()

    def task_under(self, e):
        """7.99: the task a right-click is on, for "Delete this task...": a row of the page of tasks, else the
        earlier task on view; None for the task of now and a task that is still running."""
        target = None
        try:
            y = e.y + (self.head_h() if (self.split and getattr(e, "widget", None) is self.bc) else 0)
            zone = self._zone(e.x, y)
        except Exception:  # noqa: BLE001 - a right-click with no point: the menu without the entry
            zone = ""
        if self.page and str(zone).startswith("task:"):
            target = self.targets.get(zone)
        elif not self.page and self.sel is not None and not getattr(self, "rp", None):
            target = self.viewed()
        if target is None or target is self.feed:
            return None
        if not isinstance(target, tuple) and not getattr(target, "frozen", False):
            return None                     # another session's task that is still on hand
        return target

    def task_bounds(self, target):
        """7.99: (session, start, end, title) of a task of the history, for `uak overlay --delete-task`: from its
        start to the start of its session's next task (the lines between belong to it), else a second after its
        end."""
        if isinstance(target, tuple):
            facts = target[0]
            sid = str(facts.get("s") or "")
            try:
                t0, t1 = float(facts.get("t0") or 0), float(facts.get("t1") or 0)
            except (TypeError, ValueError):
                t0 = t1 = 0.0
            title = str(facts.get("title") or "")
        else:
            sid = str(getattr(target, "session", "") or "")
            t0 = float(target.task_started or (target.steps[0][0] if target.steps else target.last) or 0.0)
            t1 = float(target.finished or target.last or t0)
            title = target.title()
        starts = [float(t.task_started or 0) for t in self.feed.history if str(t.session or "") == sid]
        feeds = getattr(self.feed, "feeds", None)
        starts += [float(f.task_started or 0) for f in (feeds.values() if isinstance(feeds, dict) else [self.feed])
                   if str(getattr(f, "session", "") or "") == sid]
        for facts, _name in getattr(self.archive, "rows", None) or []:
            if str(facts.get("s") or "") == sid:
                try:
                    starts.append(float(facts.get("t0") or 0))
                except (TypeError, ValueError):
                    pass
        later = [x for x in starts if x > t0 + 0.005]
        return sid, t0, (min(later) if later else max(t1, t0) + 1.0), title or "A task without a name"

    def delete_task(self, target):
        """7.99: delete one task of the history after the owner's yes: `uak overlay --delete-task` (one place knows
        how), run beside the window so that it never waits. The task on view goes back to now first."""
        if self.demo is not None or not self.local or self.clearing:
            return
        sid, t0, until, title = self.task_bounds(target)
        if not t0:
            return
        if not self._ask("Delete task", "Delete \u201c%s\u201d from the history?\n\nIt is gone for good: its "
                                        "actions, its files and its report." % short(title, 80)):
            return
        key = (sid, t0)
        if self.sel is not None and (self.sel == key or (self.sel_feed is not None and
                                                         self.sel_feed.key() == key)):
            self.sel, self.sel_feed = None, None
        project = os.path.dirname(os.path.dirname(os.path.abspath(self.local)))
        self.clearing = ONE_TASK

        def work():
            try:
                cmd, kw = uak_command(["overlay", "--delete-task", sid, "--from", repr(t0), "--until", repr(until),
                                       "--yes"], here=getattr(self, "uak_here", None))
                done = subprocess.run(cmd, cwd=project, timeout=120, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      **kw)
                if done.returncode != 0:
                    said = (done.stdout + done.stderr).decode("utf-8", "replace")
                    last = [x.strip() for x in said.splitlines() if x.strip()]
                    self.clear_note = "Nothing was deleted: %s" % (last[-1] if last else "the command failed")
            except Exception as exc:  # noqa: BLE001
                self.clear_note = "Nothing was deleted: %s" % exc
            finally:
                self.clearing = ""
                self.cleared_at = time.time()
                self.archive.checked = 0.0          # look at the folder again at the next tick

        threading.Thread(target=work, daemon=True).start()
        self.redraw()

    def _ask(self, title, text):
        try:
            from tkinter import messagebox
            return bool(messagebox.askyesno(title, text, parent=self.root, icon="warning", default="no"))
        except Exception:  # noqa: BLE001 - no way to ask: nothing is deleted
            return False

    def show_cleanup(self):
        """7.97: run `uak tidy --json` beside the window (it only reads) and show what could be cleaned up and how
        to start /uak-cleanup. The window never cleans anything itself: the human chooses in the agent."""
        if self.demo is not None or not self.local or getattr(self, "tidying", False):
            return
        cmd, kw = uak_command(["tidy", "--json"], here=getattr(self, "uak_here", None))
        project = os.path.dirname(os.path.dirname(os.path.abspath(self.local)))
        self.tidying = True

        def work():
            try:
                done = subprocess.run(cmd, cwd=project, timeout=60, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, **kw)
                text = done.stdout.decode("utf-8", "replace")
                try:
                    self.tidy_note = tidy_summary(json.loads(text[text.index("{"):]))
                except ValueError:
                    last = [x.strip() for x in (text + done.stderr.decode("utf-8", "replace")).splitlines()
                            if x.strip()]
                    self.tidy_note = "The list could not be made: %s" % (last[-1] if last else "no answer")
            except Exception as exc:  # noqa: BLE001
                self.tidy_note = "The list could not be made: %s" % exc
            finally:
                self.tidying = False

        threading.Thread(target=work, daemon=True).start()

    def open_editor(self):
        """Quick-open this project in Unreal Editor (or bring an open editor window to the front) via
        `uak editor --focus --json`, run beside the window so the UI never waits and no console flashes on Windows."""
        if self.demo is not None or not self.local or getattr(self, "opening_editor", False):
            return
        cmd, kw = uak_command(["editor", "--focus", "--json"], here=getattr(self, "uak_here", None))
        project = os.path.dirname(os.path.dirname(os.path.abspath(self.local)))
        self.opening_editor = True

        def work():
            try:
                done = subprocess.run(cmd, cwd=project, timeout=30, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, **kw)
                text = done.stdout.decode("utf-8", "replace")
                doc = None
                try:
                    doc = json.loads(text[text.index("{"):])
                except (ValueError, TypeError):
                    doc = None
                if done.returncode != 0 or (isinstance(doc, dict) and doc.get("ok") is False):
                    err = (doc.get("error") if isinstance(doc, dict) else "") or ""
                    if not err:
                        last = [x.strip() for x in (text + done.stderr.decode("utf-8", "replace")).splitlines()
                                if x.strip()]
                        err = last[-1] if last else "could not start Unreal Editor"
                    self.editor_note = "Could not open Unreal Editor: %s" % err
                else:
                    self.status_at = 0.0        # refresh editor state promptly
            except Exception as exc:  # noqa: BLE001
                self.editor_note = "Could not open Unreal Editor: %s" % exc
            finally:
                self.opening_editor = False

        threading.Thread(target=work, daemon=True).start()
        self.redraw()

    def _tell(self, title, text):
        try:
            from tkinter import messagebox
            messagebox.showinfo(title, text, parent=self.root)
        except Exception:  # noqa: BLE001
            pass

    def _move(self, e):
        if not self.drag:
            return
        zone, x0, y0, wx, wy, ww, wh, _moved = self.drag
        if zone.startswith("bar:"):             # the bar of a box: it scrolls, the window stays
            self._drag_bar(zone[4:], e.y_root + self.drag_y)
            return
        if zone == "rp:seek":                   # 8.1: scrubbing the replay; the window stays where it is
            self._scrub(e.x_root - wx)
            return
        if zone.startswith("split:"):
            ds = getattr(self, "drag_split", None)
            if ds:
                path, sp = ds
                px = e.x_root + getattr(self, "drag_x", -wx)
                py = e.y_root + getattr(self, "drag_y", -wy)
                pos = px if sp["orient"] == "h" else py
                ratio = (pos - sp["origin"]) / max(1.0, sp["span"])
                self.drag = self.drag[:7] + (True,)
                self.layout = layout_set_ratio(self.get_layout(), path, ratio)
                self.redraw_soon()
            return
        panel_src = None
        if zone.startswith("dock:") and zone[5:] in LAYOUT_PANELS:
            panel_src = zone[5:]
        elif zone.startswith("fold:") and zone[5:] in LAYOUT_PANELS and \
                zone[5:] not in getattr(self, "folded", set()):
            panel_src = zone[5:]
        if panel_src is not None:
            dx, dy = e.x_root - x0, e.y_root - y0
            if abs(dx) + abs(dy) < 6 and not getattr(self, "dock_drag", None):
                return
            self.drag = self.drag[:7] + (True,)
            px = e.x_root + getattr(self, "drag_x", -wx)
            py = e.y_root + getattr(self, "drag_y", -wy)
            self.dock_drag = panel_src
            self.dock_pos = (px, py)
            self.dock_target = layout_drop_target(getattr(self, "panel_boxes", {}), panel_src, px, py)
            self.redraw_soon()
            return
        if getattr(self, "host_moving", False):     # 9.3: the app's window follows the pointer
            if abs(e.x_root - x0) + abs(e.y_root - y0) >= 3:
                self.drag = self.drag[:7] + (True,)
            self.host.move_to(e.x_root, e.y_root)
            return
        dx, dy = e.x_root - x0, e.y_root - y0
        if abs(dx) + abs(dy) < 3:
            return
        self.drag = self.drag[:7] + (True,)
        if zone == "size" and getattr(self, "drag_view", self.view) == "bar":
            # 7.9: sideways the bar's length, up and down its size (the text and the buttons grow with it)
            nh = self._bar_h(wh + dy)
            self.geo = [wx, wy, max(self._bar_min_w(nh), ww + dx), nh]
            self.place()
            self.redraw()
            return
        if zone == "size":
            # 7.9, the owner: "grab the resize corner and drag it all the way up to make it be the bar only view":
            # pulled higher than the top bar and one more top bar, the window is the bar (7.91: at the window's
            # size of text); pulled down again in the same drag, it is the small view again
            s = getattr(self, "zoom", None) or self._zc(ww / float(self.BASE_W))
            nw = max(self.MIN_W, ww + dx)
            if wh + dy < 2 * self.BAR_H * s:
                nh = self._bar_h(self.BAR_H * s)
                if self.view != "bar":
                    if self.view == "full" and getattr(self, "drag_view", "") == "full":
                        self.full_h = wh / float(s)     # 7.95: the full view's height, for its way back
                    self.view = "bar"
                    self._tip_hide()
                    self.pinned = False
                self.geo = [wx, wy, max(self._bar_min_w(nh), nw), nh]
                self.place()
                self._body_aside()
                self.redraw()
                return
            if self.view == "bar":
                self.view = "small"
                self.geo = [wx, wy, max(self._full_min_w(), ww + dx), max(self.MIN_H, wh + dy)]
                self.place()
                self.redraw()
                return
        if zone == "size":
            # 7.91: the corner makes the window larger or smaller, the text keeps its size (the menu's Size, or the
            # bar's height, sets that)
            self.geo = [wx, wy, max(self._full_min_w(), ww + dx), max(self.MIN_H, wh + dy)]
            self.narrow_bar = None
            self.redraw()
        else:
            self.geo = [wx + dx, wy + dy, ww, wh]
        self.place()

    def _release(self, e):
        if not self.drag:
            return
        zone, moved = self.drag[0], self.drag[7]
        self.drag = None
        if getattr(self, "host_moving", False):
            self.host_moving = False
            self.host.move_end()
        if zone.startswith("split:"):
            self.drag_split = None
            if moved:
                self.apply_layout(self.get_layout(), save=True)
            self._cursor_check()
            return
        if getattr(self, "dock_drag", None):
            src = self.dock_drag
            target = getattr(self, "dock_target", None)
            self.dock_drag, self.dock_target, self.dock_pos = None, None, None
            if target:
                dst, side, _rect = target
                self.apply_layout(layout_dock(self.get_layout(), src, dst, side), save=True)
            else:
                self.redraw()
            self._cursor_check()
            return
        if zone.startswith("dock:"):
            return
        if not moved and zone == "close":
            self.close()
            return
        if not moved and zone == "min":
            self.minimize()
            return
        if not moved and zone == "view":
            self.toggle_view()
            return
        if not moved and zone.startswith("file:"):         # 9.8: a changed file's square
            self.open_changes(zone[5:])
            return
        if not moved and zone == "list":
            self.toggle_list()
            return
        if not moved and zone == "tasks":
            self.toggle_page()
            return
        if not moved and zone == "ue":
            self.open_editor()
            return
        if zone == "rp:seek":                              # 8.1: the end of a press or a scrub on the bar
            self._scrub(e.x_root - self.geo[0], final=True)
            return
        if not moved and zone.startswith("rp:"):           # 7.91: the replay's buttons
            self.replay_button(zone[3:])
            return
        if not moved and zone == "replay":
            self.replay_start()
            return
        if not moved and zone == "rptop":                  # 7.98: the top bar's replay icon: start or close
            if getattr(self, "rp", None):
                self.replay_close()
            else:
                self.replay_start()
            return
        if not moved and zone == "now":
            self.pick(None)
            return
        if not moved and zone.startswith("fold:"):         # 7.5: a box's heading
            self.toggle_fold(zone[5:])
            return
        if not moved and zone == "plist":                  # 7.5: the plan's preview, from the PLAN heading
            self.toggle_list()
            return
        if not moved and zone.startswith("planopt:"):      # multi-option plan tabs and Compare chip in PLAN box
            arg = zone.split(":", 1)[1]
            if arg == "cmp":
                self.open_list_compare()
            else:
                try:
                    self.select_plan_option(int(arg))
                except ValueError:
                    pass
            return
        if not moved and zone.startswith("task:"):
            if zone in self.targets:
                target = self.targets[zone]
                if zone == "task:waits" and getattr(self, "embedded", False) and \
                        hasattr(self.host, "focus_session") and getattr(target, "session", ""):
                    self.host.focus_session(target.session)
                else:
                    self.pick(target)
            return
        if zone.startswith("bar:"):
            return
        if moved:
            if zone == "size" and self.view != "bar":
                self.view = "full" if self.geo[3] >= 190 * self.scale() else "small"
            elif zone == "size" and getattr(self, "drag_view", "bar") != "bar":
                self._show_body(False)          # 7.9: the corner was pulled all the way up: the bar stays
            self._sync_zoom()
            self._save_state()
            self._update_window_pos()

    def toggle_view(self):
        """The next view: the arrows in the top bar and a double click on the window. 7.9, the owner: they "cycle
        through" the views, full, small (the headline only), bar (just the top bar), full again. (Until 7.0 the
        "–" button switched the view; it minimizes the window now. In 7.8 the arrows switched between full and
        small, and the bar's led back to the view it came from.)"""
        self.set_view(self.next_view())

    def next_view(self):
        """The view the arrows go to. 9.4, the owner: "remove bar only view and make it only be full window view and
        small window view, collapsed window view of just the bar can be removed since the taskbar app displays that
        information": in a tab of the app the full view and the small one (9.1 to 9.3: full and the bar)."""
        if self.embedded:
            return "small" if self.view == "full" else "full"
        return self.NEXT_VIEW.get(self.view, "full")

    def _embed_resized(self, e=None):
        """9.0: the tab got a new size (the app window was resized, or another view was chosen): draw for it. Its
        place on the screen is kept in geo too: the pointer's place in the window is worked out from it."""
        try:
            w, h = max(1, int(self.c.winfo_width())), max(1, int(self.c.winfo_height()))
            x, y = int(self.c.winfo_rootx()), int(self.c.winfo_rooty())
        except self.tk.TclError:
            return
        if [x, y, w, h] != self.geo:
            self.geo = [x, y, w, h]
            self.redraw()

    def set_view(self, view):
        """7.8: one of the three views: "full", "small" (the headline only) or "bar" (the top bar alone, with who is
        at work, what and why). The top edge stays where it is; 7.9: the right edge too, so the arrows stay under
        the pointer for the next click. 7.91: the width stays too (the owner: "it should stay consistent"), and so
        does the size of the text; only a full or small view narrower than its boxes need gets wider."""
        if view == self.view or view not in self.NEXT_VIEW:
            return
        if getattr(self, "embedded", False):
            # 9.0: the app sets the view of all its tabs and makes its window that tall (host.view_changed)
            self._sync_zoom()
            self.zoom = self.scale()
            self.view = view
            self._tip_hide()
            self.host.view_changed(self, view)
            self.redraw()
            return
        x, y, w, h = self.geo
        old = self.view
        self._sync_zoom()
        s = self.scale()
        self.zoom = s
        if old == "full":
            # 7.95: the full view's height as the owner left it (a full view made taller for the team's names came
            # back at its first height after the small view or the bar, and the names did not fit again)
            self.full_h = h / float(s)
        self.view = view
        narrow = getattr(self, "narrow_bar", None)
        self.narrow_bar = None
        if view == "bar":
            nh = self._bar_h(self.BAR_H * s)
            # a bar shorter than the full view's boxes need comes back as short as it was (the full and the small
            # view had to be wider, nothing else changed the width since)
            nw = max(self._bar_min_w(nh), narrow[0] if narrow and narrow[1] == w else w)
            self._tip_hide()
            self.pinned = False
        else:
            nw = max(self._full_min_w(), w)
            if old == "bar" and nw > w:
                self.narrow_bar = (w, nw)
            elif narrow and narrow[1] == w:
                self.narrow_bar = narrow     # from full to small: the bar's own length is still kept
            full_h = getattr(self, "full_h", None)
            nh = int((full_h if (view == "full" and full_h) else
                      self.BASE_H if view == "full" else self.SMALL_H) * s)
        nx, ny = x + w - nw, y
        box = self.screen_box(nx, ny, nw, nh)
        nw, nh = min(nw, box[2] - box[0]), min(nh, box[3] - box[1])
        if "bar" in (old, view) or nh != h:     # all of it on the screen
            nx, ny = fit_place(nx, ny, nw, nh, box)
        self.geo = [nx, ny, nw, nh]
        self.place()
        self._show_body(view != "bar")
        self._mouse_follow()
        self._save_state()
        self.redraw()
        self._hover_check()

    def _mouse_follow(self):
        """7.9: the window moved or changed size under a pointer that did not move: where the pointer is now in the
        window (else, until the next move, the button lit and its tooltip were the one that had been there: after
        a click on the arrows, "Minimize")."""
        if getattr(self, "mouse", None):
            xr, yr = self.mouse[2], self.mouse[3]
            self.mouse = (xr - self.geo[0], yr - self.geo[1], xr, yr)

    def _menu(self, e):
        tk = self.tk
        if self.fade:
            self.pinned = True
        if getattr(self, "embedded", False):
            self.host.pin()             # 9.4: the app's fade: the page stays while its menu is used
        m = tk.Menu(self.root, tearoff=0)
        self._tip_hide()
        # 7.99, the owner: "add the ability to right click and delete specific tasks from the history viewer": the
        # task under the pointer on the page of tasks, or the earlier task on view
        doomed = self.task_under(e)
        if doomed is not None:
            m.add_command(label="Delete this task...", command=lambda d=doomed: self.delete_task(d),
                          state="normal" if (self.demo is None and self.local and not self.clearing) else "disabled")
            m.add_separator()
        views = ((("full", "Full view: everything"), ("small", "Small view: only the headline"))
                 if self.embedded else (("full", "Full view"), ("small", "Small view"), ("bar", "Bar view: just the bar")))
        for view, label in views:
            if view != self.view:           # 7.8: three views (9.1: two in a tab of the app)
                m.add_command(label=label, command=lambda v=view: self.set_view(v))
        if not self.embedded:               # 9.1: the app's window has its own minimize button
            m.add_command(label="Minimize", command=self.minimize)          # 7.1
        if getattr(self, "rp", None):
            m.add_command(label="Close the replay", command=self.replay_close)
            speed = tk.Menu(m, tearoff=0)        # 7.98: every speed at once
            for k in self.RP_SPEEDS:
                speed.add_command(label=("\u2713 " if self.rp.get("speed") == k else "     ") + "%dx" % k,
                                  command=lambda k=k: self.replay_button("speed=%d" % k))
            m.add_cascade(label="Replay speed", menu=speed)
        else:
            m.add_command(label="Replay this task, step by step", command=self.replay_start,
                          state="normal" if self.viewed().steps else "disabled")
        size = tk.Menu(m, tearoff=0)
        for pct in SCALES:
            size.add_command(label="%d%%" % pct, command=lambda p=pct: self.set_scale(p / 100.0))
        m.add_cascade(label="Size", menu=size)
        m.add_command(label="Fit the text (smaller instead of cut off): %s" % ("on" if getattr(self, "fit_all", False)
                                                                              else "off"), command=self.toggle_fit)
        sub = tk.Menu(m, tearoff=0)
        # 7.91, the owner: "make the see through options make more sense": how see-through the window is, from 0%
        # (solid) to 50% (half see-through); until 7.9 the items said how solid it was (100% ... 50%)
        shown_alpha = self.host.alpha if getattr(self, "embedded", False) else self.alpha    # 9.4: a tab: the app's
        near = min(SEE_THROUGH, key=lambda p: abs((1.0 - p / 100.0) - shown_alpha))
        for pct, words in ((0, " (solid)"), (5, ""), (15, ""), (30, ""), (50, " (half see-through)")):
            sub.add_command(label=("\u2713 " if pct == near else "     ") + "%d%%%s" % (pct, words),
                            command=lambda p=pct: self.set_alpha(1.0 - p / 100.0))
        m.add_cascade(label="See-through", menu=sub)
        m.add_command(label="New user help (explains what you point at): %s" % (
            "on" if getattr(self, "help_on", True) else "off"), command=self.toggle_help)
        parts = tk.Menu(m, tearoff=0)
        for key, label in SECTIONS:
            parts.add_command(label=("\u2713 " if self.shown(key) else "     ") + label,
                              command=lambda k=key: self.toggle_section(k))
        m.add_cascade(label="Show", menu=parts)
        lay = tk.Menu(m, tearoff=0)
        lay.add_command(label="Save layout as...", command=self.prompt_save_layout)
        saved_layouts = self.get_saved_layouts()
        cur_layout = self.get_layout()
        if saved_layouts:
            lay.add_separator()
            for lname in sorted(saved_layouts, key=lambda s: s.lower()):
                ltree = saved_layouts[lname]
                mark = "\u2713 " if layout_equal(cur_layout, ltree) else "     "
                lay.add_command(label=mark + lname, command=lambda tr=ltree: self.apply_layout(tr, save=True))
            rem = tk.Menu(lay, tearoff=0)
            for lname in sorted(saved_layouts, key=lambda s: s.lower()):
                rem.add_command(label=lname, command=lambda n=lname: self.delete_named_layout(n))
            lay.add_cascade(label="Delete saved layout", menu=rem)
        lay.add_separator()
        lay.add_command(label="Reset to default", command=self.reset_layout)
        m.add_cascade(label="Layout", menu=lay)
        if getattr(self, "embedded", False) and hasattr(self.host, "open_another_tab"):
            m.add_command(label="New tab for this project", command=self.host.open_another_tab)
        if hasattr(self.feed, "pin_session"):
            smenu = tk.Menu(m, tearoff=0)
            pinned = getattr(self.feed, "pinned_session", None)
            smenu.add_command(label=("\u2713 " if not pinned else "     ") + "Auto (follow latest)",
                              command=lambda: self.pin_session(None, manual=True))
            feeds = getattr(self.feed, "feeds", None) or {}
            now_s = self.now()
            real_sids = [sid for sid in feeds if sid]
            if real_sids:
                smenu.add_separator()

                def _sk(k):
                    f = feeds[k]
                    lim = f.running_limit() if hasattr(f, "running_limit") else QUIET_AFTER_LONG
                    if f.working(now_s) and not f.asks(now_s) and now_s - f.news() <= lim:
                        g = 0
                    elif f.asks(now_s):
                        g = 1
                    else:
                        g = 2
                    return (g, -(f.last or 0.0), k)

                for sid in sorted(real_sids, key=_sk):
                    f = feeds[sid]
                    lim = f.running_limit() if hasattr(f, "running_limit") else QUIET_AFTER_LONG
                    st = "waiting" if f.asks(now_s) else (
                        "running" if f.working(now_s) and now_s - f.news() <= lim else
                        ("stopped" if f.finished else "idle"))
                    title = short(f.task or (f.current or {}).get("what") or sid, 36)
                    smenu.add_command(label=("\u2713 " if pinned == sid else "     ") + "%s (%s)" % (title, st),
                                      command=lambda s_id=sid: self.pin_session(s_id, manual=True))
            m.add_cascade(label="Agent session", menu=smenu)
        m.add_command(label=self.list_words() + " of this task", command=self.open_list,
                      state="normal" if self.list_doc else "disabled")
        m.add_command(label="Close the list of tasks" if self.page else "Earlier tasks", command=self.toggle_page,
                      state="normal" if (self.task_count() or self.page) else "disabled")
        if self.sel is not None:
            m.add_command(label="Back to now", command=lambda: self.pick(None))
        # the history on the disk: how much it is, and deleting it up to a point (only the owner does)
        hist = tk.Menu(m, tearoff=0)
        hist.add_command(label=self.history_words(), state="disabled")
        hist.add_separator()
        can = self.demo is None and bool(self.local) and not self.clearing
        for word, label in self.HISTORY_CUTS:
            hist.add_command(label="Delete " + ("tasks " + label if word != "all" else label) + "...",
                             command=lambda w=word, lb=label: self.clear_history(w, lb),
                             state="normal" if can else "disabled")
        m.add_cascade(label="History", menu=hist)
        # 7.97: what could be cleaned up (`uak tidy`), and how to start the cleanup in the agent
        m.add_command(label="Clean up notes and memory...", command=self.show_cleanup,
                      state="normal" if (self.demo is None and self.local and not getattr(self, "tidying", False))
                      else "disabled")
        how = "" if (self.through.ok and self.split) else " (clicks do not pass through on this system)"
        tab = getattr(self, "embedded", False)
        if not tab:
            m.add_command(label="Fade under the cursor: %s%s" % ("on" if self.fade else "off",
                                                                how if self.fade else ""), command=self.toggle_fade)
        else:                           # 9.4: the app's own fade (the page under the top row goes while the pointer
            m.add_command(label="Fade when the mouse is near: %s" % ("on" if self.host.fade else "off"),   # is near)
                          command=self.host.toggle_fade)
        on_top = self.host.on_top if tab else self.on_top
        m.add_command(label=("Keep on top: %s" if tab else "Stay on top: %s") % ("on" if on_top else "off"),
                      command=self.toggle_top)
        # 8.2: the taskbar button is always there (no switch); only when Windows refused it the menu says why
        if getattr(self, "wsys", "") == "win32" and not self.demo and getattr(self, "frozen", None) is None and \
                not tab:
            button = getattr(self, "button", None)
            why = getattr(button, "why_hidden", "") if button is not None else (
                getattr(self, "button_why", "") or "Windows did not allow it")
            if why:
                m.add_command(label="No status on the taskbar button: %s" % why, state="disabled")
        m.add_separator()
        m.add_command(label="Close this tab (it comes back with the next session)" if tab else
                      "Close (it comes back with the next session)", command=self.close)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def pin_session(self, sid, manual=False):
        """10.43: lock this overlay to one agent session (None: follow the latest active session)."""
        if hasattr(self.feed, "pin_session"):
            self.feed.pin_session(sid)
        self.manual_pin = bool(manual and sid)
        self.sel, self.sel_feed, self.page = None, None, False
        self.list_key = None
        self.sync_list()
        if getattr(self, "embedded", False) and hasattr(self.host, "session_changed"):
            self.host.session_changed(self, sid)
        self.redraw()

    def set_alpha(self, value):
        if getattr(self, "embedded", False):
            self.host.set_alpha(value)      # 9.0: the app window's see-through
            return
        self.alpha = value
        self.body_alpha = value
        self._apply_window()
        self._save_state()

    def toggle_fit(self):
        """7.9: "Fit the text" in the menu, on or off. 9.1: in a tab of the app, for all its tabs."""
        if self.embedded:
            self.host.set_fit(not getattr(self, "fit_all", False))
            return
        self.fit_all = not getattr(self, "fit_all", False)
        self._save_state()
        self.redraw()

    def toggle_top(self):
        if getattr(self, "embedded", False):
            self.host.toggle_top()          # 9.0: the app window's "Keep on top"
            return
        self.on_top = not self.on_top
        self._apply_window()
        self._save_state()

    def toggle_fade(self):
        self.fade = not self.fade
        self.pinned = self.fade         # switched on from the menu: the body stays until the cursor leaves
        self._save_state()

    # -- minimizing (7.1) -------------------------------------------------------------------------------------------
    def minimize(self):
        """The "–" button and the menu's Minimize: the window leaves the screen and waits in the taskbar or dock.
        A window without a frame has no button there and cannot be minimized, so the top bar gets its frame back
        for the time it is away (the usual way: overrideredirect off, then iconify) and loses it again when it is
        shown (`_mapped`, `restore`). The body is a window of its own: it is taken off the screen and put back.
        With the system's own frame (a Mac, --framed) it is a plain iconify. Not kept in overlay.json: the next
        start shows the window. 8.2: on Windows the window has its own taskbar button, and Windows minimizes it to
        the button as it is, as any program (TaskbarButton.minimize): no frame put on and taken off, the same button
        all along; the 7.1 way only where that cannot be done. 8.3: that is asked by a posted message (8.2's direct
        call stopped Python: ButtonWin32), and looked at a moment later (`_minimize_check`): not minimized by then,
        the window goes the 7.1 way."""
        if getattr(self, "embedded", False):
            self._tip_hide()
            self.mouse, self.drag = None, None
            self.host.minimize_app()       # 9.0: the app's window goes to the taskbar, all its tabs with it
            return
        if self.minimized:
            return
        self._tip_hide()
        self.mouse, self.pinned, self.drag = None, False, None
        self.minimized = True
        try:
            if self.split:
                if self.body is not None:
                    self.body.withdraw()
                button = getattr(self, "button", None)
                if button is not None and button.minimize():
                    self.min_asked = time.time()
                    self.root.after(int(self.MIN_WAIT * 1000), self._minimize_check)
                    return
            self._minimize_71()
        except Exception as exc:  # noqa: BLE001 - it cannot be minimized here: it stays on the screen
            self._trouble(exc)
            self.restore()

    MIN_WAIT = 0.8      # 8.3: seconds a posted minimize may take before the window goes the 7.1 way

    def _minimize_71(self):
        """7.1's way to the taskbar or dock (Tk's own commands only): the top bar gets its frame back and is
        iconified (X11: taken off the screen first)."""
        if self.split:
            self._forget_button_window()        # 9.4: the window is made anew with its frame
            self.framed_for_min = True
            if self.wsys == "x11":
                # X11: a window manager takes a frameless window in only when it is shown anew
                self.root.withdraw()
            self.root.overrideredirect(False)
            self.root.update_idletasks()
        self.root.iconify()

    def _forget_button_window(self):
        """9.4: before the window gets or loses its frame (Tk makes it anew): the taskbar button lets go of it first
        (TaskbarButton.forget_window)."""
        button = getattr(self, "button", None)
        forget = getattr(button, "forget_window", None)
        if forget is not None:
            try:
                forget()
            except Exception as exc:  # noqa: BLE001
                self._trouble(exc)

    def _minimize_check(self):
        """8.3: a moment after a posted minimize: the window is minimized (it waits at its button), or it goes the
        7.1 way now. Nothing when it was brought back or minimized another way meanwhile."""
        asked, self.min_asked = getattr(self, "min_asked", None), None
        if not asked or not self.minimized:
            return
        try:
            state = str(self.root.state())
        except self.tk.TclError:
            return
        button = getattr(self, "button", None)
        if state == "iconic" or (button is not None and button.iconic()):
            return
        try:
            self._minimize_71()
        except Exception as exc:  # noqa: BLE001
            self._trouble(exc)
            self.restore()

    def reshow(self):
        """8.3: the top bar hidden and shown again through Tk, for a taskbar button Windows did not take by AddTab
        (ButtonWin32.ensure: "reshow"). Through Tk, so its <Map> and <Unmap> bindings run safely."""
        if self.minimized:
            return
        try:
            self.root.withdraw()
            self.root.deiconify()
        except self.tk.TclError:
            pass

    def _mapped(self, e):
        """The system showed the top bar's window. While minimized that is the human bringing it back from the
        taskbar or dock (looked at a moment later: taking the frame off and on shows the window too)."""
        if e.widget is self.root and self.minimized:
            try:
                self.root.after(40, self._back_if_shown)
            except self.tk.TclError:
                pass

    def _unmapped(self, e):
        """8.2: the system took the top bar's window off the screen. Not minimized by the window itself, that is
        Windows minimizing it: a click on its taskbar button, Windows+M (looked at a moment later)."""
        if e.widget is not self.root:
            return
        if self.minimized:
            self.min_asked = None       # 8.3: a posted minimize happened (`_minimize_check` has nothing to do)
            return
        try:
            self.root.after(40, self._away_if_minimized)
        except self.tk.TclError:
            pass

    def _away_if_minimized(self):
        """8.2: the top bar was minimized by the system, not by the window (its taskbar button was clicked while
        it was in front): the body goes too and the window counts as minimized, so the next click on the button
        brings both back (`_mapped`, `restore`). Asked by `_unmapped` and by every round of `tick`."""
        if self.minimized:
            return
        try:
            state = str(self.root.state())
        except self.tk.TclError:
            return
        if state != "iconic":
            return
        self._tip_hide()
        self.mouse, self.pinned, self.drag = None, False, None
        self.minimized = True
        if self.split and self.body is not None:
            try:
                self.body.withdraw()
            except self.tk.TclError:
                pass

    def _back_if_shown(self):
        """The minimized window is on the screen again (the taskbar, the dock, or a system that cannot minimize):
        make it the frameless window it was. Asked by `_mapped` and by every round of `tick`, so a system that
        does not say when it shows a window still gets its window back."""
        if not self.minimized:
            return
        try:
            state = str(self.root.state())
        except self.tk.TclError:
            return
        asked = getattr(self, "min_asked", None)
        if asked and time.time() - asked < self.MIN_WAIT:
            return              # 8.3: a posted minimize is on its way (`_minimize_check`)
        if state not in ("iconic", "withdrawn", "icon"):
            self.restore()

    def restore(self):
        """Back on the screen as it was before `minimize`: without a frame, both parts in their place. On Windows
        the window is shown first and then loses its frame: the same course as a click on its taskbar button, the
        usual and tried way. On X11 it is taken off the screen, loses its frame and is shown anew (a window
        manager lets go of a window only that way)."""
        self.minimized = False
        button = getattr(self, "button", None)
        iconic = getattr(button, "iconic", None)
        restore = getattr(button, "restore", None)
        if iconic is not None and restore is not None and iconic():
            restore()
        tk = self.tk
        for step in (("hide", "frame", "show", "body") if self.wsys == "x11" else ("show", "frame", "body")):
            try:
                if step == "hide" and self.split:
                    self.root.withdraw()
                elif step == "frame" and self.split:
                    if getattr(self, "framed_for_min", False):
                        self.framed_for_min = False
                        self._forget_button_window()    # 9.4: made anew without its frame
                    self.root.overrideredirect(True)
                elif step == "show":
                    self.root.deiconify()
                elif step == "body" and self.body is not None and self.view != "bar":
                    self.body.deiconify()
            except tk.TclError as exc:
                self._trouble(exc)
        self.place()
        self.through.on.clear()         # the click-through setting is made anew for the windows as they are now
        self._apply_window()
        for win in self.windows():
            try:
                win.lift()
            except tk.TclError:
                pass
        self.redraw()

    def show(self):
        """`uak overlay` was run while the window is open: back from the taskbar or dock, and in front of the
        other windows. 9.0: a tab: the app shows it (its window comes back and to the front)."""
        if getattr(self, "embedded", False):
            if hasattr(self.host, "focus_best_tab"):
                self.host.focus_best_tab()
            else:
                self.host.focus_tab(self)
            return
        try:
            state = str(self.root.state())
        except self.tk.TclError:
            state = ""
        btn = getattr(self, "button", None)
        btn_iconic = getattr(btn, "iconic", None)
        if self.minimized or state == "iconic" or (btn_iconic is not None and btn_iconic()):
            self.restore()
            if self.view != "full":
                self.set_view("full")
            return
        if self.view != "full":
            self.set_view("full")
        for win in self.windows():
            try:
                win.lift()
            except self.tk.TclError:
                pass
        self._apply_window()

    def others_waiting(self, now):
        """7.1: the other sessions that wait for the human's yes right now (Board.waiting). 10.45: in the app,
        exclude sessions that already have their own open tab (that tab's amber dot shows them). [] when that cannot
        be told: it is never worth a round of the window or a drawing."""
        try:
            found = list(self.feed.waiting(now))
            if found and getattr(self, "embedded", False) and hasattr(self.host, "open_sessions"):
                opened = set(self.host.open_sessions(exclude_self=True) or ())
                if opened:
                    found = [f for f in found if getattr(f, "session", "") not in opened]
            return found
        except Exception as exc:  # noqa: BLE001
            self._trouble(exc)
            return []

    def _name_window(self, asks):
        """7.1: the window's name, which the taskbar or dock shows for a minimized window, says when an agent
        waits for the human's yes. 7.93: a minimized window's name also says what is being done (the owner wanted
        updates without the window on the screen; on a Mac or Linux this is that way)."""
        title = ("Waiting for your yes - " if asks else "") + "UE AgentKit: %s" % self.name
        if getattr(self, "button", None) is not None:
            # 8.1: with its own taskbar button the window's name is the two lines, always (shown over the button's
            # preview, in Alt+Tab, and on the button where the taskbar shows labels)
            try:
                v = self.feed.view(self.now())
            except Exception:  # noqa: BLE001
                v = {}
            title = button_title(self.name, status_lines(self.name, v, bool(asks)))
        elif self.minimized and not asks:
            try:
                v = self.feed.view(self.now())
            except Exception:  # noqa: BLE001
                v = {}
            what = " ".join(str(v.get("what") or "").split())
            if v.get("kind") == "done":
                what = "Finished"
            if what and v.get("kind") not in ("idle", "quiet"):
                title = "%s - %s" % (what if len(what) <= 80 else what[:79] + "\u2026", title)
        if title != self.titled:
            self.titled = title
            if getattr(self, "embedded", False):
                self.host.title_changed(self)       # 9.0: the app names its window and the tab
            else:
                self.root.title(title)

    def _button_start(self):
        """8.1: the window's own taskbar button (TaskbarButton), when Windows lets it be made; else none, and the
        menu says why (8.2: `button_why`)."""
        try:
            self.button, self.button_why = TaskbarButton(self), ""
        except Exception as exc:  # noqa: BLE001
            self.button, self.button_why = None, "Windows refused: %s" % exc
            self._trouble(exc)

    def button_hwnd(self):
        """8.1: the window that has the taskbar button: the top bar's own Windows window (Tk's "frame" of it; Tk
        makes it anew when the window is minimized and shown again). 0 when there is none."""
        try:
            return int(str(self.root.wm_frame()), 16)
        except Exception:  # noqa: BLE001
            return 0

    def _button_round(self, now, asks_else):
        button = getattr(self, "button", None)
        if button is None:
            return
        try:
            v = self.feed.view(now)
        except Exception:  # noqa: BLE001
            v = {}
        button.round(self.name, v, asks_else, getattr(self.feed, "plan", None) or [], now)

    def _set_icon(self):
        """8.1: the window's own icon (app_icon_pixels) at the sizes Windows, a Mac and Linux ask for: on the taskbar
        button, a minimized window and Alt+Tab. Until 8.1 Tk's own feather."""
        try:
            self.icon_pictures = [self.tk.PhotoImage(master=self.root, format="png",
                                                     data=base64.b64encode(png_argb(n, app_icon_pixels(n))))
                                  for n in (16, 24, 32, 48, 64, 256)]
            self.root.iconphoto(True, *self.icon_pictures)
        except Exception:  # noqa: BLE001 - a Tk without PNG, or no icons here: Tk's own icon stays
            pass

    # -- tooltips (7.1) -----------------------------------------------------------------------------------------------
    def tips_allowed(self):
        """A tooltip shows only on a window that is fully shown. With "fade under the cursor" on, the window fades
        and lets clicks through while the pointer is over it: no tooltip then, and none while it fades out or
        comes back. It is fully shown under the pointer only after a click on the top bar (`pinned`)."""
        if self.minimized or self.drag:
            return False
        if abs(self.body_alpha - self.alpha) > 0.004:
            return False            # faded, or on its way there or back
        return not self.fade or bool(self.pinned) or self.view == "bar"

    def tip_at(self, x, y):
        """The tooltip for a point of the window (its own coordinates, the top bar included): (key, text), or None.
        What was drawn last lies on top. 7.91: with "New user help" on, what that part shows and why it is there
        follows (or stands alone where the part has no tooltip of its own)."""
        found = None
        for x0, y0, x1, y1, key, text in reversed(self.tips):
            if x0 <= x <= x1 and y0 <= y <= y1 and text:
                found = (key, text)
                break
        if getattr(self, "help_on", False):
            for x0, y0, x1, y1, key in reversed(getattr(self, "helps", None) or []):
                if x0 <= x <= x1 and y0 <= y <= y1 and HELP.get(key):
                    if found:
                        return ("help", found[0]), found[1] + "\n\n" + HELP[key]
                    return ("help", key), HELP[key]
        return found

    def _help(self, x0, y0, x1, y1, key):
        """7.91: a part of the window that "New user help" explains (HELP[key])."""
        if getattr(self, "help_on", False):
            self.__dict__.setdefault("helps", []).append((x0, y0, x1, y1, key))

    def toggle_help(self):
        """7.91: "New user help" in the menu, on or off. 9.2: in a tab of the app, the app's (every tab's)."""
        if getattr(self, "embedded", False):
            self.host.set_help(not getattr(self, "help_on", True))
            return
        self.help_on = not getattr(self, "help_on", True)
        self._tip_hide()
        self._save_state()
        self.redraw()

    def _pointer(self, e, part="head"):
        y = e.y + (self.head_h() if (part == "body" and self.split) else 0)
        self.mouse = (e.x, y, e.x_root, e.y_root)
        self._hover_check()
        self._tip_update()
        self._cursor_check()

    def _pointer_gone(self, e=None):
        self.mouse = None
        self._hover_check()
        self._tip_update()
        self._cursor_check()

    def _cursor_check(self):
        """7.9: the resize arrow over a grip, split arrows over moveable section borders, move cursor over draggable
        section headers, and the usual pointer elsewhere; kept as it is while the mouse button is down."""
        if getattr(self, "drag", None):
            return
        zone = self._zone(self.mouse[0], self.mouse[1]) if self.mouse else ""
        if zone == "size":
            name = "size_nw_se" if os.name == "nt" else "bottom_right_corner"
        elif zone.startswith("split:"):
            sp = getattr(self, "splitters", {}).get(zone[6:])
            if sp and sp.get("orient") == "h":
                name = "sb_h_double_arrow"
            elif sp and sp.get("orient") == "v":
                name = "sb_v_double_arrow"
            else:
                name = ""
        elif zone.startswith("dock:"):
            name = "fleur"
        else:
            name = ""
        if name == getattr(self, "_cursor_name", ""):
            return
        self._cursor_name = name
        self.sizing_cursor = (zone == "size")
        for cv in set((self.c, self.bc)):
            try:
                cv.configure(cursor=name)
            except Exception:  # noqa: BLE001 - a Tk without that cursor: the usual one
                pass

    def _hover_check(self):
        """7.2: what the pointer rests on (a button, a row) is drawn lit: draw again when that changed. Only on a
        window that is fully shown (the same rule as the tooltips)."""
        try:
            key = None
            if self.mouse and self.tips_allowed():
                x, y = self.mouse[0], self.mouse[1]
                for x0, y0, x1, y1, k in reversed(getattr(self, "hover_rects", None) or []):
                    if x0 <= x <= x1 and y0 <= y <= y1:
                        key = k
                        break
            if key != getattr(self, "hot", None):
                self.hot = key
                self.redraw()
        except Exception as exc:  # noqa: BLE001
            self._trouble(exc)

    def _tip_update(self):
        """Show, change or take away the tooltip, for where the pointer rests and what is drawn there now. Called
        when the pointer moves and in every round of `tick` (the rows move, the window fades). Never raises."""
        try:
            found = None
            if self.mouse and self.tips_allowed():
                if self.tip_win is not None or self.tip_job is not None:
                    # the pointer left without a word (a window that lets clicks through gets no mouse news)
                    px, py = self.root.winfo_pointerxy()
                    if abs(px - self.mouse[2]) > 3 or abs(py - self.mouse[3]) > 3:
                        self.mouse = None
                if self.mouse:
                    found = self.tip_at(self.mouse[0], self.mouse[1])
            if found and found[0] == self.tip_off:
                found = None                # a click put this one away: not again while the pointer stays on it
            else:
                self.tip_off = None
            want = self.tip_want
            if found == want:
                return
            if found and want and found[0] == want[0] and self.tip_win is not None:
                self.tip_want = found       # the same thing with new words: the tooltip stays and says them
                self.tip_label.configure(text=found[1])
                return
            self._tip_hide()
            self.tip_want = found
            if found:
                self.tip_job = self.root.after(int(TIP_DELAY * 1000), self._tip_show)
        except Exception as exc:  # noqa: BLE001 - a tooltip is never worth a round of the window
            self._tip_hide()
            self._trouble(exc)

    def _tip_show(self):
        """The pointer has rested: put the tooltip on the screen, a small window of its own beside the pointer."""
        self.tip_job = None
        try:
            want = self.tip_want
            if not want or not self.mouse or not self.tips_allowed() or self.tip_win is not None:
                return
            tk = self.tk
            px, py = self.root.winfo_pointerxy()
            if abs(px - self.mouse[2]) > 3 or abs(py - self.mouse[3]) > 3:
                self.mouse, self.tip_want = None, None
                return
            k = max(0.9, min(1.6, self.scale()))
            win = tk.Toplevel(self.root)
            win.withdraw()                  # not on the screen before it has its words and its place
            win.overrideredirect(True)
            if self.wsys == "aqua":
                try:                        # a Mac: a help window, which never takes the keyboard
                    win.tk.call("::tk::unsupported::MacWindowStyle", "style", win._w, "help", "noActivates")
                except tk.TclError:
                    pass
            win.configure(bg=LINE)
            label = tk.Label(win, text=want[1], justify="left", anchor="w", bg=CARD_HI, fg=TEXT, bd=0,
                             font=self.font(11 * k), padx=int(9 * k), pady=int(5 * k), wraplength=int(400 * k))
            label.pack(padx=1, pady=1)
            w, h = label.winfo_reqwidth() + 2, label.winfo_reqheight() + 2
            left, top, right, bottom = self.screen_box(px, py, 1, 1)
            # below the pointer and to its right, never under it; at the screen's edge moved in, or above it
            x, y = max(left, min(px + 14, right - w - 2)), py + 18
            if y + h > bottom - 2:
                y = max(top, py - h - 10)
            win.geometry("+%d+%d" % (x, y))
            try:
                win.attributes("-topmost", True)
            except tk.TclError:
                pass
            win.deiconify()
            win.lift()
            self.tip_win, self.tip_label = win, label
        except Exception as exc:  # noqa: BLE001
            self._tip_hide()
            self._trouble(exc)

    def _tip_hide(self, keep=False):
        """Take the tooltip away. keep: it does not come back while the pointer stays on the same thing (after a
        click, which may have changed that thing's words)."""
        job, self.tip_job = self.tip_job, None
        win, self.tip_win, self.tip_label = self.tip_win, None, None
        self.tip_want = None
        try:
            if job is not None:
                self.root.after_cancel(job)
            if win is not None:
                win.destroy()
            if keep:
                found = self.tip_at(self.mouse[0], self.mouse[1]) if self.mouse else None
                self.tip_off = found[0] if found else None
        except Exception:  # noqa: BLE001
            pass

    def close(self):
        self.close_save_layout()
        self._save_state()
        if getattr(self, "embedded", False):
            self._tip_hide()
            self.host.close_tab(self)       # 9.0: the tab closes, the app stays
            return
        self._unregister_window()
        if getattr(self, "button", None) is not None:   # 8.1: the taskbar button's badge, bar and style
            self.button.destroy()
            self.button = None
        if getattr(self, "through", None) is not None:
            self.through.close()
        self.root.destroy()

    def _wait_state(self, now, lv=None, others=None):
        """(wait_pulse, wait_settled) for waiting/blocked overlays with no non-waiting work.
        First WAIT_SETTLE_AFTER (30s): wait_pulse=True (throttled pulse). After 30s: wait_settled=True (static)."""
        v = self.feed.view(now) if lv is None else lv
        kind = v["kind"]
        others_w = self.others_waiting(now) if others is None else others
        if kind not in ("wait", "blocked", "idle", "done", "quiet"):
            return False, False
        if kind in ("wait", "blocked"):
            head_key = v.get("key") or v.get("who")
            if hasattr(self.feed, "others_at_work"):
                for _ok, oline in self.feed.others_at_work(head_key):
                    if oline.get("kind") not in ("wait", "blocked"):
                        return False, False
            since = float(v.get("since") or 0.0)
            age = (now - since) if since > 0 else 0.0
            if age >= WAIT_SETTLE_AFTER:
                if any(now - float(f.view(now).get("since") or 0.0) < WAIT_SETTLE_AFTER for f in others_w):
                    return True, False
                return False, True
            return True, False
        if others_w:
            if any(now - float(f.view(now).get("since") or 0.0) < WAIT_SETTLE_AFTER for f in others_w):
                return True, False
            return False, True
        return False, False

    def ask_status(self, busy):
        """Start one `uak overlay --state` in the background when the last answer is old enough (every 12 seconds
        while agents work, every 45 when nothing happens). Its answer lands in self.status."""
        if self.demo or not self.local or not self.shown("status") or self.polling:
            return
        if time.time() - self.status_at < (12 if busy else 45):
            return
        # 7.1: run with the console Python and no console window (uak_command). Until 7.0 this ran on
        # pythonw.exe, and every console program that `uak` started opened a console window: every few seconds
        cmd, kw = uak_command(["overlay", "--state"], here=getattr(self, "uak_here", None))
        if not os.path.isfile(cmd[1]):
            self.status_at = time.time() + 600
            return
        self.polling, self.status_at = True, time.time()
        project = os.path.dirname(os.path.dirname(os.path.abspath(self.local)))

        def work():
            try:
                out = subprocess.run(cmd, cwd=project, timeout=25, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, **kw)
                doc = json.loads(out.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
                if isinstance(doc, dict):
                    self.status = doc
            except Exception:  # noqa: BLE001 - no answer this time: the row keeps what it had
                pass
            finally:
                self.polling = False

        threading.Thread(target=work, daemon=True).start()

    def hover(self):
        """Fade: where the pointer is decides how see-through the body is and whether clicks pass through it.
        The pointer is asked for, not waited for: a window that lets clicks through gets no mouse news."""
        if getattr(self, "embedded", False):
            return False            # 9.0: a tab never fades; the app window's see-through is the app's
        target, through = self.alpha, False
        if self.fade and self.frozen is None and self.view != "bar":     # 7.8: the bar view never fades
            try:
                px, py = self.root.winfo_pointerxy()
            except self.tk.TclError:
                px, py = -1, -1
            x, y, w, h = self.geo
            over = x - 3 <= px <= x + w + 3 and y - 3 <= py <= y + h + 3
            if self.pinned and not over and not self.drag:
                self.pinned = False
            if over and not self.pinned:
                target = min(self.alpha, FADE_ALPHA)
            through = not self.pinned
        win = self.body if self.split else self.root
        if self.split:
            self.through.set(win, through)
        if abs(target - self.body_alpha) > 0.004:
            step = (target - self.body_alpha) * 0.5
            self.body_alpha = target if abs(step) < 0.02 else self.body_alpha + step
            try:
                win.attributes("-alpha", self.body_alpha)
            except self.tk.TclError:
                pass
            return True         # still moving: look again soon
        return False

    # -- time -------------------------------------------------------------------------------------------------------
    def now(self):
        if self.demo:
            return self.demo_at + (time.time() - self.t0 if self.frozen is None else self.frozen)
        return time.time()

    def tick(self):
        """One round: read the news, look where the pointer is, draw. Whatever goes wrong in a round, the next one
        comes (6.8: one line nobody could read used to stop the window for good)."""
        if getattr(self, "tab_closed", False):
            return                  # 9.0: a tab of the app that was closed: no more rounds
        fading, busy, away, moving, wait_pulse = False, False, False, False, False
        try:
            if not getattr(self, "embedded", False) and not getattr(self, "demo", None) and \
                    getattr(self, "frozen", None) is None and getattr(self, "local", None):
                if os.path.isdir(self.local):
                    self._local_seen = True
                    self._local_missing = 0
                elif getattr(self, "_local_seen", False):
                    self._local_missing = getattr(self, "_local_missing", 0) + 1
                    if self._local_missing >= 3:
                        self.close()
                        return
            self._feed()
            self._replay_tick()
            if self.embedded:
                # 9.0: a tab that is not the one shown, or an app window in the taskbar: news read, nothing drawn
                away = not self.host.tab_shown(self)
                if not away:
                    self._embed_resized()       # the app window may have moved: the pointer's place follows
            else:
                self._away_if_minimized()       # 8.2: Windows minimized it (a click on its taskbar button)
                away = self.minimized
            now = self.now()
            others_w = self.others_waiting(now)
            asks_else = bool(others_w)      # 7.1: another session waits for the human's yes
            if away:
                # 7.1: in the taskbar or dock there is nothing to draw: the news is read, the taskbar's name kept
                # right, and the window looked for (the human may have brought it back)
                if not self.embedded:
                    self._back_if_shown()
            else:
                fading = self.hover()
                lv = self.feed.view(now)
                wait_pulse, wait_settled = self._wait_state(now, lv=lv, others=others_w)
                busy = lv["kind"] not in ("idle", "done", "quiet") and not wait_settled
                # 6.9: an idle window draws once a second (its timers), not four times: drawing is most of what it
                # costs, and that grew with a long history. A click, the wheel and news still draw at once (redraw).
                blinking = bool(self.list_new and time.time() - self.list_new < 12) or bool(self.clearing) or \
                    bool(getattr(self, "opening_editor", False)) or self.archive.reading or self.page or \
                    (asks_else and not wait_settled)
                # 7.2: while an agent works the whole window is drawn twice a second (its timers and rows) and
                # only the parts that move in between (animate), smoothly; the idle window as before
                # an idle window whose last news is more than two minutes old shows nothing that changes by the
                # second (its times count in minutes): it draws every 10 seconds, and at once on news, a new size or a
                # new editor state
                quiet_for = now - (getattr(self.feed, "last", 0.0) or 0.0)
                every = 0.24 if blinking else (0.5 if busy else (1.0 if quiet_for < 120 or self.sel is not None
                                                                 else 10.0))
                changed = (self.geo[2], self.geo[3]) != getattr(self, "_drawn_size", None) or \
                    self.status != getattr(self, "_drawn_status", None) or \
                    wait_settled != getattr(self, "_wait_settled", False)
                if time.time() - self.drawn >= every or changed or self._news_since_draw():
                    self.draw()
                    self.drawn = time.time()
                    self._last_anim = self.drawn
                elif getattr(self, "anims", None) and self.frozen is None:
                    if not wait_pulse or time.time() - getattr(self, "_last_anim", 0.0) >= 0.35:
                        self.animate()
                        self._last_anim = time.time()
                moving = bool(getattr(self, "anims", None)) and self.frozen is None
                self._tip_update()
            self._name_window(asks_else or bool(self.feed.asks(now)))
            self._button_round(now, asks_else)      # 8.1
            if not self._alive():
                return
            if self._stop_asked():
                return
            if self._show_asked():
                self.show()
            if not self.minimized:
                self.ask_status(busy)
            if self.clear_note:
                note, self.clear_note = self.clear_note, None
                self._tell("History", note)
            if getattr(self, "tidy_note", None):
                note, self.tidy_note = self.tidy_note, None
                self._tell("Clean up notes and memory", note)
            if getattr(self, "editor_note", None):
                note, self.editor_note = self.editor_note, None
                self._tell("Unreal Editor", note)
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, self.tk.TclError) and not self._alive():
                return              # the window is gone
            self._trouble(exc)
        try:
            # the pointer is looked at often enough for the fade to feel direct; an idle window draws 4 times a second
            # (7.1: a minimized window looks for news 4 times a second, whatever the agents do)
            # 7.98: up to 20 steps a second; 8.1: and while scrubbing
            playing = bool(getattr(self, "rp", None) and (self.rp.get("playing") or self.rp.get("scrub")))
            delay = (250 if away else
                     (33 if (fading or playing) else
                      ((90 if self.fade else 350) if (wait_pulse and moving) else
                       (int(1000 / FPS_MOVING) if moving else
                        (66 if busy else (90 if self.fade else 250))))))
            self.root.after(delay, self.tick)
        except self.tk.TclError:
            pass

    def _news_since_draw(self):
        """True when a line came in since the last drawing (the window shows news at once, also when idle)."""
        last = getattr(self.feed, "last", 0.0)
        seen, self._last_seen = getattr(self, "_last_seen", None), last
        return seen is not None and last != seen

    def _alive(self):
        try:
            return bool(self.root.winfo_exists())
        except Exception:  # noqa: BLE001
            return False

    def _trouble(self, exc):
        """Note what went wrong, once per kind, for whoever reads the window's error output."""
        word = "%s: %s" % (type(exc).__name__, exc)
        if word not in self.oops and len(self.oops) < 20:
            self.oops.append(word)
            try:
                sys.stderr.write("overlay: %s\n" % word)
            except Exception:  # noqa: BLE001
                pass

    def _stop_asked(self):
        """True when `uak overlay --stop` asked the window to close (it has closed then); `--reset` moves it."""
        if not (self.local and os.path.exists(os.path.join(self.local, STOP))):
            return False
        try:
            with open(os.path.join(self.local, STOP), encoding="utf-8") as f:
                word = f.read(20).strip()
        except (OSError, ValueError):
            word = ""
        try:
            os.remove(os.path.join(self.local, STOP))
        except OSError:
            pass
        if word != "reset":
            if getattr(self, "embedded", False) and hasattr(self.host, "stop_project"):
                self.host.stop_project()
            else:
                self.close()
            return True
        if self.minimized:
            self.restore()          # 7.1: a window that is asked back to the corner is wanted on the screen
        self.to_corner()
        return False

    def _show_asked(self):
        """7.1: True when `uak overlay` was run while this window is open (it wrote SHOW): the window is wanted on
        the screen, also when it is minimized."""
        if not self.local:
            return False
        path = os.path.join(self.local, SHOW)
        if not os.path.exists(path):
            return False
        try:
            os.remove(path)
        except OSError:
            pass
        return True

    def _feed(self):
        if self.demo:
            elapsed = self.now() - self.demo_at
            total = self.demo[-1][0] + 6
            if self.frozen is None and elapsed > total:      # play it again
                self.feed.reset()
                self.demo_seen = []
                self.t0, self.demo_i = time.time(), 0
                self.demo_at = self.t0
                elapsed = 0
            while self.demo_i < len(self.demo) and self.demo[self.demo_i][0] <= elapsed:
                at, e = self.demo[self.demo_i]
                self.feed.add(dict(e, ts=self.demo_at + at))
                self.__dict__.setdefault("demo_seen", []).append(dict(e, ts=self.demo_at + at))    # 7.91: replay
                self.demo_i += 1
        elif self.tail:
            lines = self.tail.read()
            if self.tail.cut:
                # the log started anew: `uak hook` moved the old one into the history
                self.tail.cut = False
                self.feed.reset()
                self.archive.checked = 0.0
                if self.clearing or time.time() - self.cleared_at < 5:
                    self.live_requests = None       # the human's own deleting: the page of tasks stays open
            for e in lines:
                try:
                    self.feed.add(e)
                except Exception as exc:  # noqa: BLE001 - a line nobody can read is one line less, not the end
                    self._trouble(exc)
            self.archive.scan()
        if getattr(self.feed, "pinned_session", None) and hasattr(self.feed, "front"):
            asked = getattr(self.feed.front(), "requests", 0)
        else:
            asked = getattr(self.feed, "requests", 0)
        if self.sel is not None or self.page:
            # the history is put away when a question for the human comes in while it is open, and when a new
            # request starts
            cur = self.feed.current
            asks = bool(cur) and cur["kind"] == "wait" and cur["ts"] > self.hist_mark and not self.feed.finished
            if asks or (self.live_requests is not None and asked != self.live_requests):
                self.sel, self.sel_feed, self.page = None, None, False
        self.live_requests = asked
        self.sync_list()

    # -- the touched-files list --------------------------------------------------------------------------------------
    @staticmethod
    def _blocks_file_count(blocks):
        count, counting = 0, True
        for b in blocks or ():
            if b["t"] == "h":
                counting = not b["text"].lower().startswith("affected")
            elif b["t"] == "file" and counting:
                count += 1
        return count

    def _parse_option_blocks(self, opt, ts):
        rep = opt.get("report") or opt.get("body") or ""
        if isinstance(rep, str) and rep.strip():
            parsed = parse_list({"ts": ts, "format": "report", "body": rep})
            if parsed and parsed.get("blocks"):
                return parsed["blocks"]
        blocks = []
        title = str(opt.get("title") or opt.get("label") or "").strip()
        if title:
            blocks.append({"t": "meta", "text": "Task: %s \u00b7 plan, nothing changed yet" % title})
        steps = opt.get("steps") or []
        if steps:
            blocks.append({"t": "h", "text": "What I will do and why"})
            for st in steps:
                txt = st.get("text") if isinstance(st, dict) else str(st)
                if txt and str(txt).strip():
                    blocks.append({"t": "step", "text": str(txt).strip()})
        return blocks

    def sync_list(self):
        """Take in the touched-files list of the task on view. A task's list is in its own `list` line of the log.
        A line without the list itself (one too large for a line, or a log written by 6.6) means the newest list, the
        one `uak hook` keeps in LIST_FILE: it counts when it carries that line's time."""
        df = self.viewed()
        key = doc = None
        dsess = getattr(df, "session", "") or ""
        df_opts = getattr(df, "plan_options", None) or []
        sel_i = max(0, min(len(df_opts) - 1, int(getattr(df, "plan_opt_sel", 0)))) if df_opts else 0
        file_doc = None
        need_file = (not df.list_body or (df.list_planned and df_opts and any(not o.get("report") for o in df_opts)))
        if df.list_ts and need_file and df is self.feed and self.demo is None and self.local:
            now = time.time()
            if self.list_file is None or self.list_file[0] != df.list_ts or now - self.list_checked > 2.0:
                self.list_checked = now
                got = None
                try:
                    with open(os.path.join(self.local, PLANNED_FILE if df.list_planned else LIST_FILE),
                              encoding="utf-8") as fh:
                        got = json.load(fh)
                except (OSError, ValueError, TypeError):
                    pass
                self.list_file = (df.list_ts, got if isinstance(got, dict) else None)
            got = self.list_file[1]
            try:
                same = got is not None and abs(float(got.get("ts") or 0) - df.list_ts) < 0.02
            except (TypeError, ValueError):
                same = False
            if same:
                file_doc = got
        raw_opts = []
        if df.list_planned:
            if len(df_opts) >= 2:
                fmap = {}
                if isinstance(file_doc, dict) and isinstance(file_doc.get("options"), list):
                    for fo in file_doc["options"]:
                        if isinstance(fo, dict) and fo.get("label"):
                            fmap[str(fo["label"]).lower()] = fo
                for o in df_opts:
                    fo = fmap.get(str(o.get("label") or "").lower())
                    rep = o.get("report") or (fo.get("body") if fo else "") or ""
                    raw_opts.append({"label": o["label"], "title": o.get("title") or o["label"],
                                     "recommended": bool(o.get("recommended")), "steps": o.get("steps") or [],
                                     "report": rep})
            elif isinstance(file_doc, dict) and isinstance(file_doc.get("options"), list) and \
                    len(file_doc["options"]) >= 2:
                raw_opts = [o for o in file_doc["options"] if isinstance(o, dict)]
        elif len(df_opts) >= 2 and getattr(df, "active_plan_options", lambda: [])():
            # Lightweight plan-mode options (before planned-report arrives) still populate the popup/tabs.
            raw_opts = list(df_opts)
        if len(raw_opts) >= 2:
            sel_i = max(0, min(len(raw_opts) - 1, sel_i))
            opt_sig = tuple((
                str(o.get("label") or ""),
                str(o.get("title") or ""),
                bool(o.get("recommended")),
                tuple((s.get("text") if isinstance(s, dict) else str(s),
                       s.get("status") if isinstance(s, dict) else "") for s in (o.get("steps") or ())),
                o.get("report") or o.get("body") or "",
            ) for o in raw_opts)
            key = ("opts", dsess, df.task_started, df.list_ts, sel_i, opt_sig)
        elif df.list_ts and df.list_body:
            key = ("line", dsess, df.task_started, df.list_ts)
            doc = {"ts": df.list_ts, "format": df.list_body[0], "body": df.list_body[1]}
        elif file_doc is not None:
            key, doc = ("file", dsess, df.task_started, df.list_ts), file_doc
        if key == self.list_key:
            return
        self.list_key = key
        if len(raw_opts) >= 2:
            ts_val = df.list_ts or getattr(df, "last", 0.0) or getattr(df, "task_started", 0.0) or time.time()
            parsed_opts = []
            for o in raw_opts:
                blocks = self._parse_option_blocks(o, ts_val)
                parsed_opts.append({
                    "label": str(o.get("label") or "Option"),
                    "title": str(o.get("title") or o.get("label") or "Option"),
                    "recommended": bool(o.get("recommended")),
                    "steps": list(o.get("steps") or []),
                    "blocks": blocks,
                    "files_count": self._blocks_file_count(blocks),
                    "ts": ts_val,
                })
            sel_i = max(0, min(len(parsed_opts) - 1, sel_i))
            self.list_doc = {"ts": ts_val, "planned": True, "blocks": parsed_opts[sel_i]["blocks"],
                             "options": parsed_opts, "selected": sel_i}
        else:
            self.list_doc = parse_list(doc) if doc else None
            if self.list_doc:
                self.list_doc["planned"] = bool(df.list_planned)   # 7.5: the plan's preview of what will change
        if self.list_doc:
            # news gets a blinking frame for a moment; a list that was there when the window opened does not
            fresh = df is self.feed and time.time() - self.started > 3 and self.now() - self.list_doc["ts"] < 20
            self.list_new = time.time() if fresh else 0.0
            if self.list_win is not None:
                self._list_title()
                self.fill_list()
        elif self.list_win is not None:
            self.close_list()               # the task on view has no list: no window for another task's

    def select_plan_option(self, index):
        """Switch the active plan option on the viewed task, updating PLAN box, file count, and open popup."""
        df = self.viewed()
        if hasattr(df, "select_plan_option"):
            df.select_plan_option(index)
        was_cmp = bool(self.list_compare)
        self.list_compare = False
        prev_key = self.list_key
        self.sync_list()
        if (was_cmp or self.list_key == prev_key) and self.list_win is not None and self.list_doc:
            self._list_title()
            self.fill_list()
        self.redraw()

    def _set_list_compare(self, on):
        self.list_compare = bool(on)
        if self.list_win is not None and self.list_doc:
            self._list_title()
            self.fill_list()

    def open_list_compare(self):
        """Open (or switch) the planned report popup directly to the side-by-side Compare view."""
        self.sync_list()
        if not self.list_doc:
            return
        opts = self.list_doc.get("options") or []
        self.list_compare = len(opts) >= 2
        if self.list_win is not None:
            self._list_title()
            self.fill_list()
            try:
                self.list_win.lift()
            except self.tk.TclError:
                pass
        else:
            self.open_list()

    def _list_title(self):
        df = self.viewed()
        title = "%s - %s%s" % (self.list_words(), self.name, "" if df is self.feed else
                               " - task from " + stamp(df.task_started))
        try:
            self.list_win.title(title)
            setter = getattr(self.list_win, "_set_title", None)
            if setter is not None:
                setter(title)
        except self.tk.TclError:
            pass

    def list_shown(self, kind):
        """The icon is there when the task on view has a list of its own: for the task of now once the work has
        ended, for an earlier task always. Never another task's list. 7.5: the planned list (the plan's preview of
        what will change) at once, also while the work it plans goes on."""
        return bool(self.list_doc) and (self.list_doc.get("planned") or self.df is not self.feed or
                                        kind in ("done", "idle"))

    def list_words(self):
        """What the list on view is, in the window's words (7.6: the owner calls the touched-files list "the
        report"; the plan's is "the planned report")."""
        doc = self.list_doc
        if doc and doc.get("planned"):
            opts = doc.get("options") or []
            if len(opts) >= 2:
                if getattr(self, "list_compare", False):
                    return "Compare plan options (%d)" % len(opts)
                sel = max(0, min(len(opts) - 1, int(doc.get("selected", 0))))
                return "Planned report - %s" % opts[sel]["label"]
            return "Planned report"
        return "Report"

    def planned_count(self):
        """7.5: how many files the plan's preview lists (its project and helper files; the "Affected" group, which
        the plan does not change, not counted); None when the list on view is no plan's preview."""
        doc = self.list_doc
        if not doc or not doc.get("planned"):
            return None
        return self._blocks_file_count(doc["blocks"])

    def toggle_list(self):
        now = time.time()
        if now - self.list_clicked < 0.45:       # the second half of a double click
            return
        self.list_clicked = now
        if self.list_win is not None:
            self.close_list()
        else:
            self.open_list()

    def close_list(self):
        win = self.list_win
        self.list_win, self.list_text, self.list_rules, self.list_note = None, None, [], None
        self.list_tab_bar, self.list_tab_sep, self.list_body_host = None, None, None
        self.list_single_frame, self.list_cmp_frame, self.list_cmp_rules, self.list_cmp_bars = None, None, [], []
        self.list_compare = False
        if win is not None:
            try:
                win.destroy()
            except self.tk.TclError:
                pass

    # -- 10.43: frameless dark popup window matching the main overlay ------------------------------------------------
    def _make_popup(self, title, w, h, x, y, min_w, min_h, on_close, k=1.0):
        """Build a themed popup window with the same frameless 1px LINE border, dark PANEL title bar, drag-to-move,
        and edge/corner resize as the main overlay (so Windows never draws white title bars or borders)."""
        tk = self.tk
        win = tk.Toplevel(self.root)
        win.configure(bg=BG)
        win.title(title)
        win.geometry("%dx%d+%d+%d" % (w, h, x, y))
        win.minsize(min_w, min_h)
        frameless = getattr(self, "wsys", "") != "aqua"
        if frameless:
            try:
                win.overrideredirect(True)
            except tk.TclError:
                frameless = False
        if getattr(self, "embedded", False):
            try:
                win.transient(self.root)
                if self.host.on_top:
                    win.attributes("-topmost", True)
            except tk.TclError:
                pass
        elif getattr(self, "on_top", False):
            try:
                win.attributes("-topmost", True)
            except tk.TclError:
                pass
        outer = tk.Frame(win, bg=LINE, bd=0, highlightthickness=0)
        outer.pack(fill="both", expand=True)
        inner = tk.Frame(outer, bg=BG, bd=0, highlightthickness=0)
        inner.pack(fill="both", expand=True, padx=1, pady=1)

        title_lbl = None
        if frameless:
            bar = tk.Frame(inner, bg=PANEL, bd=0, highlightthickness=0, height=int(30 * k))
            bar.pack(side="top", fill="x")
            bar.pack_propagate(False)
            title_lbl = tk.Label(bar, text=title, bg=PANEL, fg=TEXT, anchor="w", padx=int(12 * k),
                                 font=self.font(12 * k, True))
            title_lbl.pack(side="left", fill="both", expand=True)
            close_btn = tk.Label(bar, text="\u00d7", bg=PANEL, fg=DIM, width=3, cursor="hand2",
                                 font=self.font(15 * k, True))
            close_btn.pack(side="right", fill="y")
            close_btn.bind("<Enter>", lambda e: close_btn.configure(bg=CARD_HI, fg="#ff4f64"))
            close_btn.bind("<Leave>", lambda e: close_btn.configure(bg=PANEL, fg=DIM))
            close_btn.bind("<Button-1>", lambda e: on_close())
            tk.Frame(inner, bg=LINE, height=1, bd=0, highlightthickness=0).pack(side="top", fill="x")

            drag = {"x": 0, "y": 0, "wx": x, "wy": y}

            def move_start(e):
                drag["x"], drag["y"] = e.x_root, e.y_root
                drag["wx"], drag["wy"] = win.winfo_x(), win.winfo_y()

            def move_to(e):
                nx = drag["wx"] + (e.x_root - drag["x"])
                ny = drag["wy"] + (e.y_root - drag["y"])
                win.geometry("+%d+%d" % (nx, ny))

            for wgt in (bar, title_lbl):
                wgt.bind("<ButtonPress-1>", move_start)
                wgt.bind("<B1-Motion>", move_to)

        content = tk.Frame(inner, bg=BG, bd=0, highlightthickness=0)
        content.pack(side="top", fill="both", expand=True)

        if frameless:
            # Bottom-right resize grip + outer border drag matching the main overlay
            g_sz = max(12, int(14 * k))
            grip = tk.Canvas(inner, width=g_sz, height=g_sz, bg=BG, highlightthickness=0, bd=0,
                             cursor="size_nw_se" if getattr(self, "wsys", "") == "win32" else "bottom_right_corner")
            for off in (4, 8, 12):
                p = int(off * k)
                grip.create_line(g_sz - p, g_sz - 1, g_sz - 1, g_sz - p, fill=FAINT, width=1)
            grip.place(relx=1.0, rely=1.0, anchor="se")
            rz = {"x": 0, "y": 0, "w": w, "h": h}

            def rz_start(e):
                rz["x"], rz["y"] = e.x_root, e.y_root
                rz["w"], rz["h"] = win.winfo_width(), win.winfo_height()

            def rz_to(e):
                nw = max(min_w, rz["w"] + (e.x_root - rz["x"]))
                nh = max(min_h, rz["h"] + (e.y_root - rz["y"]))
                win.geometry("%dx%d+%d+%d" % (nw, nh, win.winfo_x(), win.winfo_y()))

            grip.bind("<ButtonPress-1>", rz_start)
            grip.bind("<B1-Motion>", rz_to)
            win._popup_grip = grip

        def set_title(t):
            win.title(t)
            if title_lbl is not None:
                title_lbl.configure(text=t)

        win._set_title = set_title
        win._popup_frameless = frameless
        win._popup_outer = outer
        return win, content

    # -- 9.8: what changed in a file, and why -----------------------------------------------------------------------
    def close_changes(self):
        win, self.chg_win = getattr(self, "chg_win", None), None
        if win is not None:
            try:
                win.destroy()
            except self.tk.TclError:
                pass

    def changes_of(self, path):
        """The changes of `path` in the task on view, each with its action's who, what and why (change_blocks)."""
        df = getattr(self, "df", None) or self.feed
        now = self.now()
        t0 = (df.task_started or 0) - 1.0
        t1 = (df.until(now) if df is not self.feed else now) + 5.0
        local = getattr(self, "local", "") or ""
        sess = getattr(df, "session", "") or ""
        recs = read_changes(local, path, t0, t1, session=sess) if local else []
        return change_blocks(recs, df.steps)

    def open_changes(self, path):
        """A click on a changed file's square: a window with every change of that file in the task on view, oldest
        first: who did it and when, what and why (the action's own words), then the lines: taken out red, put in
        green, the file's line numbers before them. Themed like the main overlay (moved, resized, scrolled, closed
        with its button or Esc); another file's click shows that file in it."""
        tk = self.tk
        self.close_changes()
        blocks = self.changes_of(path)
        k = max(1.0, min(1.6, self.scale()))
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        w, h = min(int(760 * k), sw - 40), min(int(620 * k), sh - 120)
        left, right = self.geo[0] - 14, sw - (self.geo[0] + self.geo[2] + 14)
        x = left - w if left >= w else (sw - right if right >= w else max(0, (sw - w) // 2))
        y = max(0, min(self.geo[1], sh - h - 70))
        title = "Changes: %s - %s" % (path, self.name)
        win, box = self._make_popup(title, w, h, x, y, int(320 * k), int(200 * k), self.close_changes, k=k)
        text_box = tk.Frame(box, bg=BG, bd=0, highlightthickness=0)
        text_box.pack(side="top", fill="both", expand=True)
        text = tk.Text(text_box, wrap="none", bg=BG, fg=TEXT, bd=0, highlightthickness=0, padx=int(14 * k),
                       pady=int(12 * k), cursor="arrow", insertwidth=0, selectbackground="#2f4a6b",
                       selectforeground=TEXT, inactiveselectbackground="#2f4a6b", font=self.font(13 * k),
                       exportselection=False)
        bar = _DarkScroll(tk, text_box, text.yview, orient="vertical", bg=BG, k=k)
        xbar = _DarkScroll(tk, box, text.xview, orient="horizontal", bg=BG, k=k)
        text.configure(yscrollcommand=bar.set, xscrollcommand=xbar.set)
        bar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        xbar.pack(side="bottom", fill="x")
        if hasattr(win, "_popup_grip"):
            try:
                win.tk.call("raise", str(win._popup_grip))
            except tk.TclError:
                pass
        mono = self.tkfont.Font(family=self._mono(), size=-max(7, int(12 * k)))
        self._chg_mono = mono
        self._chg_bars = (bar, xbar)
        for tag, opts in (
                ("path", dict(font=mono, foreground=DIM, spacing3=int(2 * k))),
                ("sum", dict(font=self.font(12 * k), foreground=DIM, spacing3=int(8 * k))),
                ("who", dict(font=self.font(13 * k, True), foreground=TEXT, spacing1=int(14 * k))),
                ("when", dict(font=self.font(11 * k), foreground=FAINT)),
                ("what", dict(font=self.font(13 * k), foreground=TEXT, spacing1=int(2 * k))),
                ("why", dict(font=self.ifont(12 * k), foreground=KIND_COLORS["wait"], spacing3=int(6 * k))),
                ("note", dict(font=self.font(12 * k), foreground=FAINT, spacing3=int(4 * k))),
                ("num", dict(font=mono, foreground=FAINT)),
                ("ctx", dict(font=mono, foreground=DIM)),
                ("gap", dict(font=mono, foreground=FAINT)),
                ("del", dict(font=mono, foreground=DIFF_DEL[1], background=DIFF_DEL[0])),
                ("add", dict(font=mono, foreground=DIFF_ADD[1], background=DIFF_ADD[0]))):
            text.tag_configure(tag, **opts)
        added, removed = sum(b["added"] for b in blocks), sum(b["removed"] for b in blocks)
        text.insert("end", path + "\n", ("path",))
        if not blocks:
            text.insert("end", "No kept changes for this file in this task. Changes are kept from AgentKit 9.8 on, "
                               "for edits an agent makes with its edit tools while the hooks are active (not for "
                               "files changed by a command or in the editor).\n", ("sum",))
        else:
            text.insert("end", "%d change%s in this task: %d line%s added, %d removed. Oldest first.\n" % (
                len(blocks), "" if len(blocks) == 1 else "s", added, "" if added == 1 else "s", removed), ("sum",))
        for b in blocks:
            text.insert("end", b.get("label") or role_label(b["who"]), ("who",))
            try:
                bts = _safe_ts(b.get("ts"), 0.0)
                bt = time.strftime("%H:%M:%S", time.localtime(bts)) if bts > 0 else "--:--:--"
            except (OSError, OverflowError, ValueError, TypeError):
                bt = "--:--:--"
            text.insert("end", "   " + bt + "\n", ("when",))
            text.insert("end", "What: %s\n" % b["what"], ("what",))
            why = " ".join(str(b["why"]).split())
            if why:
                low = why.lower()
                text.insert("end", (why[:1].upper() + why[1:] if low.startswith(("why:", "for:")) else "Why: " + why)
                            + "\n", ("why",))
            else:
                text.insert("end", "Why: the agent gave no reason for this step\n", ("note",))
            if b["note"]:
                text.insert("end", b["note"][:1].upper() + b["note"][1:] + "\n", ("note",))
            for line in b["lines"]:
                nums, sign, body = change_line(line)
                tag = {"+": "add", "-": "del", "@": "gap"}.get(line[0], "ctx")
                text.insert("end", nums, ("num",))
                text.insert("end", sign + body + "\n", (tag,))
            if b["cut"]:
                text.insert("end", "... and %d more lines of this change (not kept)\n" % b["cut"], ("note",))
        text.configure(state="disabled")
        win.bind("<Escape>", lambda e: self.close_changes())
        win.protocol("WM_DELETE_WINDOW", self.close_changes)
        self.chg_win, self.chg_text, self.chg_path = win, text, path
        try:
            win.lift()
        except tk.TclError:
            pass

    def _configure_list_tags(self, text, k, mono):
        for tag, opts in (
                ("sent", dict(font=self.font(11 * k), foreground=FAINT, spacing3=int(4 * k))),
                ("meta", dict(font=self.font(12 * k), foreground=DIM, spacing3=int(2 * k))),
                ("h", dict(font=self.font(14 * k, True), foreground=TEXT, spacing1=int(14 * k), spacing3=int(4 * k))),
                ("step", dict(font=self.font(13 * k), foreground=TEXT, lmargin1=int(4 * k), lmargin2=int(24 * k),
                              spacing1=int(2 * k))),
                ("rule", dict(font=self.font(7), spacing1=0, spacing3=0)),
                ("name", dict(font=self.font(13 * k, True), foreground=TEXT)),
                ("dot", dict(font=self.font(12 * k), foreground=LIST_DOT)),
                ("path", dict(font=mono, foreground=DIM)),
                ("desc", dict(font=self.font(12 * k), foreground=DIM, spacing3=int(3 * k))),
                ("none", dict(font=self.font(12 * k), foreground=FAINT, spacing3=int(3 * k))),
                ("plain", dict(font=self.font(12 * k), foreground=DIM)),
                ("legend", dict(font=self.font(11 * k), foreground=DIM, spacing1=int(12 * k))),
                ("mhead", dict(font=self.font(12 * k, True), foreground=LIST_STATE["x"][1])),
                ("mtext", dict(font=self.font(12 * k), foreground=DIM, spacing3=int(3 * k)))):
            text.tag_configure(tag, **opts)
        for key, (_word, color) in LIST_STATE.items():
            text.tag_configure("st_" + key, foreground=color)
        text.tag_raise("dot")           # the dot keeps its yellow inside the legend's line too
        text.tag_bind("path", "<Button-1>", lambda e, w=text: self._list_path(e, w))
        text.tag_bind("path", "<Enter>", lambda e, w=text: w.configure(cursor="hand2"))
        text.tag_bind("path", "<Leave>", lambda e, w=text: w.configure(cursor="arrow"))
        text.bind("<Button-1>", lambda e, w=text: w.focus_set(), add="+")

    def open_list(self):
        """The list in a window of its own beside the overlay: themed like the main overlay, it can be moved,
        resized, scrolled and closed (its close button, Esc, or a second click on the icon)."""
        tk = self.tk
        if not self.list_doc:
            return
        if self.list_win is not None:
            try:
                self.list_win.lift()
                return
            except tk.TclError:
                self.list_win = None
        k = max(1.0, min(1.6, self.scale()))
        opts = self.list_doc.get("options") or []
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        want_w = int(max(780, 340 * min(len(opts), 3)) * k) if (self.list_compare and len(opts) >= 2) else int(560 * k)
        w, h = min(want_w, sw - 40), min(int(600 * k), sh - 120)
        # beside the overlay: left of it, else right of it; where neither side has the room, narrower on the wider
        # side, and only then in the middle of the screen
        left, right = self.geo[0] - 14, sw - (self.geo[0] + self.geo[2] + 14)
        if left >= w:
            x = left - w
        elif right >= w:
            x = sw - right
        elif max(left, right) >= 340 * k:
            w = int(max(left, right))
            x = left - w if left >= right else sw - right
        else:
            x = max(0, (sw - w) // 2)
        y = max(0, min(self.geo[1], sh - h - 70))
        win, box = self._make_popup(self.list_words(), w, h, x, y, int(300 * k), int(200 * k), self.close_list, k=k)
        tab_bar = tk.Frame(box, bg=PANEL, bd=0, highlightthickness=0)
        tab_sep = tk.Frame(box, bg=LINE, height=1, bd=0, highlightthickness=0)
        note = tk.Label(box, bg=PANEL, fg=DIM, anchor="w", padx=int(14 * k), pady=int(5 * k),
                        font=self.font(11 * k), text="")
        note.pack(side="bottom", fill="x")
        body_host = tk.Frame(box, bg=BG, bd=0, highlightthickness=0)
        body_host.pack(side="top", fill="both", expand=True)
        single_frame = tk.Frame(body_host, bg=BG, bd=0, highlightthickness=0)
        single_frame.pack(fill="both", expand=True)
        text = tk.Text(single_frame, wrap="word", bg=BG, fg=TEXT, bd=0, highlightthickness=0, padx=int(16 * k),
                       pady=int(12 * k), cursor="arrow", insertwidth=0, selectbackground="#2f4a6b",
                       selectforeground=TEXT, inactiveselectbackground="#2f4a6b", font=self.font(13 * k),
                       exportselection=False)
        bar = _DarkScroll(tk, single_frame, text.yview, orient="vertical", bg=BG, k=k)
        text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        if hasattr(win, "_popup_grip"):
            try:
                win.tk.call("raise", str(win._popup_grip))
            except tk.TclError:
                pass
        mono = self.tkfont.Font(family=self._mono(), size=-max(7, int(12 * k)))
        self._list_mono = mono
        self._list_bar = bar
        self._list_k = k
        self._configure_list_tags(text, k, mono)
        text.bind("<Configure>", self._list_resized)
        win.bind("<Escape>", lambda e: self.close_list())
        win.protocol("WM_DELETE_WINDOW", self.close_list)
        self.list_win, self.list_text, self.list_note = win, text, note
        self.list_tab_bar, self.list_tab_sep, self.list_body_host = tab_bar, tab_sep, body_host
        self.list_single_frame, self.list_cmp_frame = single_frame, None
        self.list_cmp_rules, self.list_cmp_bars = [], []
        self._list_title()
        self.fill_list()
        try:                        # the click on the icon asked for it: in front, and Esc goes to it
            win.lift()
            win.focus_force()
            text.focus_set()
        except tk.TclError:
            pass

    def _mono(self):
        try:
            have = set(self.tkfont.families())
        except Exception:  # noqa: BLE001
            have = set()
        for fam in ("Cascadia Mono", "Consolas", "SF Mono", "Menlo", "DejaVu Sans Mono", "Liberation Mono",
                    "Courier New"):
            if fam in have:
                return fam
        return "TkFixedFont"

    def _list_resized(self, e=None):
        text = self.list_text
        if text is not None:
            width = max(40, text.winfo_width() - 2 * int(text.cget("padx")) - 4)
            for rule in self.list_rules:
                try:
                    rule.configure(width=width)
                except self.tk.TclError:
                    pass
        for w_txt, rules in getattr(self, "list_cmp_rules", ()):
            try:
                cw = max(40, w_txt.winfo_width() - 2 * int(w_txt.cget("padx")) - 4)
                for rule in rules:
                    rule.configure(width=cw)
            except self.tk.TclError:
                pass

    def _list_path(self, e, text=None):
        """A click on a path selects all of it and copies it, ready to paste into the editor."""
        text = text or self.list_text
        if text is None:
            return
        got = text.tag_prevrange("path", "@%d,%d +1c" % (e.x, e.y))
        if not got:
            return
        value = text.get(got[0], got[1]).strip()

        def mark():                 # after the widget's own handling of the click, which drops any selection
            try:
                text.tag_remove("sel", "1.0", "end")
                text.tag_add("sel", got[0], got[1])
            except self.tk.TclError:
                pass
        text.after_idle(mark)
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(value)
            if self.list_note is not None:
                self.list_note.configure(text="Copied: " + short(value, 70), fg=LIST_STATE["c"][1])
        except self.tk.TclError:
            pass

    def _render_report_blocks(self, text, blocks, rules_out, ts=0.0, planned=True, show_sent=True):
        tk = self.tk
        text.configure(state="normal")
        text.delete("1.0", "end")

        def rule():
            line = tk.Frame(text, height=1, bg=LINE, width=40)
            rules_out.append(line)
            text.window_create("end", window=line, align="center")
            text.insert("end", "\n", ("rule",))

        if show_sent:
            try:
                dts = _safe_ts(ts, 0.0)
                when = time.localtime(dts) if dts > 0 else None
            except (OSError, OverflowError, ValueError, TypeError):
                when = None
            if when:
                day = "today" if time.strftime("%Y%m%d", when) == time.strftime("%Y%m%d") else \
                    time.strftime("%d %b" if when.tm_year == time.localtime().tm_year else "%d %b %Y", when)
                text.insert("end", "%s %s at %s\n" % ("Planned report, sent" if planned else "Report, sent", day,
                                                      time.strftime("%H:%M", when)), ("sent",))
        step = 0
        for b in blocks:
            kind = b["t"]
            if kind != "step":
                step = 0
            if kind == "meta":
                text.insert("end", b["text"] + "\n", ("meta",))
            elif kind == "h":
                text.insert("end", b["text"] + "\n", ("h",))
            elif kind == "step":
                step += 1
                text.insert("end", "%d.  %s\n" % (step, b["text"]), ("step",))
            elif kind == "file":
                rule()
                state = ("st_" + b["state"],) if b.get("state") in LIST_STATE else ()
                text.insert("end", b["name"] or b["path"], ("name",) + state)
                if b.get("dot"):
                    text.insert("end", "  \u25cf", ("dot",))
                if b.get("path") and b.get("name"):
                    text.insert("end", "   ", ("plain",))
                    text.insert("end", b["path"], ("path",))
                text.insert("end", "\n", ("plain",))
                if b.get("desc"):
                    text.insert("end", b["desc"] + "\n", ("desc",))
            elif kind == "none":
                rule()
                text.insert("end", b["text"] + "\n", ("none",))
            elif kind == "legend":
                for i, key in enumerate(("c", "e", "x")):
                    text.insert("end", ("" if i == 0 else "     ") + LIST_STATE[key][0], ("legend", "st_" + key))
                text.insert("end", "     ", ("legend",))
                text.insert("end", "\u25cf", ("legend", "dot"))
                text.insert("end", " checked out     ", ("legend",))
                text.insert("end", LIST_STATE["t"][0] + "\n", ("legend", "st_t"))
            elif kind == "mistake":
                rule()
                text.insert("end", (b["head"] or "Mistake") + "\n", ("mhead",))
                if b.get("text"):
                    text.insert("end", b["text"] + "\n", ("mtext",))
            elif b.get("text"):
                text.insert("end", b["text"] + "\n", ("plain",))
        text.configure(state="disabled")

    def _list_build_tabs(self, opts, sel):
        tk = self.tk
        tab_bar, tab_sep, host = self.list_tab_bar, self.list_tab_sep, self.list_body_host
        if tab_bar is None or host is None:
            return
        for child in list(tab_bar.winfo_children()):
            try:
                child.destroy()
            except tk.TclError:
                pass
        if len(opts) < 2:
            tab_bar.pack_forget()
            if tab_sep is not None:
                tab_sep.pack_forget()
            return
        k = getattr(self, "_list_k", 1.0)
        f_tab = self.font(11 * k, True)
        f_norm = self.font(11 * k)
        comparing = bool(getattr(self, "list_compare", False))
        # Compare all toggle pinned on the right so it stays reachable even with many options.
        cmp_btn = tk.Label(tab_bar, text="Compare all", padx=int(10 * k), pady=int(6 * k), cursor="hand2",
                           font=f_tab if comparing else f_norm,
                           bg=mix(ACCENT, PANEL, 0.72) if comparing else CARD,
                           fg=TEXT if comparing else DIM,
                           highlightthickness=1, highlightbackground=ACCENT if comparing else LINE)
        cmp_btn.pack(side="right", padx=(int(6 * k), int(10 * k)), pady=int(6 * k))
        cmp_btn.bind("<Button-1>", lambda e: self._set_list_compare(not self.list_compare))
        if not comparing:
            cmp_btn.bind("<Enter>", lambda e, w=cmp_btn: w.configure(bg=CARD_HI, fg=TEXT))
            cmp_btn.bind("<Leave>", lambda e, w=cmp_btn: w.configure(bg=CARD, fg=DIM))
        left_wrap = tk.Frame(tab_bar, bg=PANEL, bd=0, highlightthickness=0)
        left_wrap.pack(side="left", fill="x", expand=True, padx=(int(10 * k), 0), pady=int(6 * k))
        for i, opt in enumerate(opts):
            active = (not comparing) and i == sel
            txt = opt["label"] + (" \u2605" if opt.get("recommended") else "")
            btn = tk.Label(left_wrap, text=txt, padx=int(10 * k), pady=int(6 * k), cursor="hand2",
                           font=f_tab if active else f_norm,
                           bg=mix(ACCENT, PANEL, 0.72) if active else CARD,
                           fg=TEXT if active else DIM,
                           highlightthickness=1, highlightbackground=ACCENT if active else LINE)
            btn.pack(side="left", padx=(0, int(6 * k)))
            btn.bind("<Button-1>", lambda e, idx=i: self.select_plan_option(idx))
            if not active:
                btn.bind("<Enter>", lambda e, w=btn: w.configure(bg=CARD_HI, fg=TEXT))
                btn.bind("<Leave>", lambda e, w=btn: w.configure(bg=CARD, fg=DIM))
        if not tab_bar.winfo_manager():
            tab_bar.pack(side="top", fill="x", before=host)
            if tab_sep is not None:
                tab_sep.pack(side="top", fill="x", before=host)

    def _list_show_compare(self, opts, ts):
        tk = self.tk
        host = self.list_body_host
        if host is None:
            return
        k = getattr(self, "_list_k", 1.0)
        mono = getattr(self, "_list_mono", None) or self.tkfont.Font(family=self._mono(), size=-max(7, int(12 * k)))
        if self.list_single_frame is not None:
            self.list_single_frame.pack_forget()
        if self.list_cmp_frame is not None:
            try:
                self.list_cmp_frame.destroy()
            except tk.TclError:
                pass
        # Widen popup comfortably for side-by-side compare if currently narrow.
        try:
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            cur_w = self.list_win.winfo_width()
            cols_n = min(len(opts), 3) if len(opts) <= 3 else 2
            want_w = min(int(max(760, 340 * cols_n) * k), sw - 40)
            if cur_w > 1 and cur_w < want_w:
                cur_h = max(self.list_win.winfo_height(), int(560 * k))
                cur_x = max(10, min(self.list_win.winfo_x(), sw - want_w - 10))
                cur_y = max(10, min(self.list_win.winfo_y(), sh - cur_h - 40))
                self.list_win.geometry("%dx%d+%d+%d" % (want_w, cur_h, cur_x, cur_y))
        except tk.TclError:
            pass
        cmp_frame = tk.Frame(host, bg=BG, bd=0, highlightthickness=0)
        cmp_frame.pack(fill="both", expand=True, padx=int(8 * k), pady=int(8 * k))
        self.list_cmp_frame = cmp_frame
        self.list_cmp_rules = []
        self.list_cmp_bars = []
        cols = len(opts) if len(opts) <= 3 else 2
        rows = (len(opts) + cols - 1) // cols
        for ci in range(cols):
            cmp_frame.grid_columnconfigure(ci, weight=1, uniform="cmp_col")
        for ri in range(rows):
            cmp_frame.grid_rowconfigure(ri, weight=1, uniform="cmp_row")
        pad = int(4 * k)
        for i, opt in enumerate(opts):
            r, c_idx = divmod(i, cols)
            card = tk.Frame(cmp_frame, bg=BG, highlightthickness=1,
                            highlightbackground=ACCENT if opt.get("recommended") else LINE)
            card.grid(row=r, column=c_idx, sticky="nsew", padx=pad, pady=pad)
            hdr = tk.Frame(card, bg=PANEL, bd=0, highlightthickness=0)
            hdr.pack(side="top", fill="x")
            top_row = tk.Frame(hdr, bg=PANEL, bd=0, highlightthickness=0)
            top_row.pack(side="top", fill="x", padx=int(10 * k), pady=(int(8 * k), int(2 * k)))
            tk.Label(top_row, text=opt["label"], bg=PANEL, fg=TEXT, font=self.font(12 * k, True),
                     anchor="w").pack(side="left")
            if opt.get("recommended"):
                tk.Label(top_row, text="Recommended", bg=mix(KIND_COLORS["test"], PANEL, 0.72),
                         fg=KIND_COLORS["test"], font=self.font(9 * k, True),
                         padx=int(6 * k), pady=int(1 * k)).pack(side="left", padx=(int(6 * k), 0))
            n_steps = len(opt.get("steps") or ())
            n_files = int(opt.get("files_count") or 0)
            summary = "%d step%s \u00b7 %d file%s" % (n_steps, "" if n_steps == 1 else "s",
                                                    n_files, "" if n_files == 1 else "s")
            tk.Label(top_row, text=summary, bg=PANEL, fg=DIM, font=self.font(10 * k), anchor="e").pack(side="right")
            title_txt = opt.get("title") or opt["label"]
            if opt.get("recommended"):
                title_txt = re.sub(r"\s*\(?\brecommended\b\)?\s*", " ", title_txt, flags=re.I).strip(" :-\u2013\u2014")
            title_txt = re.sub(r"^" + re.escape(opt["label"]) + r"\s*[:.\-\u2013\u2014]\s*", "", title_txt,
                               flags=re.I).strip()
            if title_txt and title_txt.lower() != opt["label"].lower():
                tk.Label(hdr, text=title_txt, bg=PANEL, fg=DIM, font=self.font(10 * k), anchor="w", justify="left",
                         wraplength=int(290 * k)).pack(side="top", fill="x", padx=int(10 * k), pady=(0, int(6 * k)))
            else:
                tk.Frame(hdr, bg=PANEL, height=int(4 * k)).pack(side="top", fill="x")
            tk.Frame(card, bg=LINE, height=1, bd=0, highlightthickness=0).pack(side="top", fill="x")
            body_box = tk.Frame(card, bg=BG, bd=0, highlightthickness=0)
            body_box.pack(side="top", fill="both", expand=True)
            txt = tk.Text(body_box, wrap="word", bg=BG, fg=TEXT, bd=0, highlightthickness=0, padx=int(10 * k),
                          pady=int(8 * k), cursor="arrow", insertwidth=0, selectbackground="#2f4a6b",
                          selectforeground=TEXT, inactiveselectbackground="#2f4a6b", font=self.font(12 * k),
                          exportselection=False)
            sb = _DarkScroll(tk, body_box, txt.yview, orient="vertical", bg=BG, k=k)
            txt.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            txt.pack(side="left", fill="both", expand=True)
            self._configure_list_tags(txt, max(0.88, k * 0.92), mono)
            col_rules = []
            # Omit redundant first meta line in compare columns since the card header already shows the option title.
            col_blocks = [b for bi, b in enumerate(opt.get("blocks") or ()) if not (bi == 0 and b.get("t") == "meta")]
            self._render_report_blocks(txt, col_blocks, col_rules, ts=ts, planned=True, show_sent=False)
            self.list_cmp_rules.append((txt, col_rules))
            self.list_cmp_bars.append(sb)
            txt.bind("<Configure>", self._list_resized)
        if self.list_note is not None:
            self.list_note.configure(
                text="Comparing %d plan options separately. Click a path to copy it.  Esc closes this window."
                % len(opts), fg=DIM)
        self._list_resized()

    def fill_list(self):
        """Write the list into its window: the same parts in the same order as the visual in the chat."""
        text, doc = self.list_text, self.list_doc
        if text is None or not doc:
            return
        opts = doc.get("options") or []
        sel = max(0, min(len(opts) - 1, int(doc.get("selected", 0)))) if opts else 0
        if len(opts) < 2:
            self.list_compare = False
        self._list_build_tabs(opts, sel)
        if self.list_compare and len(opts) >= 2:
            self._list_show_compare(opts, doc.get("ts", 0.0))
            return
        if self.list_cmp_frame is not None:
            try:
                self.list_cmp_frame.destroy()
            except self.tk.TclError:
                pass
            self.list_cmp_frame = None
            self.list_cmp_rules = []
            self.list_cmp_bars = []
        if self.list_single_frame is not None and not self.list_single_frame.winfo_manager():
            self.list_single_frame.pack(fill="both", expand=True)
        self.list_rules = []
        self._render_report_blocks(text, doc["blocks"], self.list_rules, ts=doc.get("ts", 0.0),
                                   planned=bool(doc.get("planned")), show_sent=True)
        if self.list_note is not None:
            if len(opts) >= 2:
                self.list_note.configure(
                    text="Viewing %s (%d of %d options). Use the tabs above or Compare all.  Click a path to copy it."
                    % (opts[sel]["label"], sel + 1, len(opts)), fg=DIM)
            else:
                self.list_note.configure(text="Click a path to copy it.  Esc closes this window.", fg=DIM)
        self._list_resized()

    def _hist_icon(self, c, x0, cy, s, on):
        """The icon for the earlier tasks in the top bar: a clock (7.2: with an arrow that turned back; 7.8, the owner:
        a whole clock, its circle without a break)."""
        r = 6.5 * s
        cx = x0 + r
        col = HIST_COLOR if on else DIM
        w = max(1.2, 1.4 * s)
        _oval(c, cx - r, cy - r, cx + r, cy + r, outline=col, width=w)
        _line(c, cx, cy - r * 0.55, cx, cy, cx + r * 0.42, cy + r * 0.28, fill=col, width=w, capstyle="round",
                      joinstyle="round")

    def _list_icon(self, c, x0, cy, s, fresh, t):
        """The icon for the list in the top bar: a small sheet with three rows in the list's own colours."""
        w, h = 15 * s, 17 * s
        y0 = cy - h / 2
        news = self.list_new and time.time() - self.list_new < 12 and int(t * 2.5) % 2 == 0
        edge = TEXT if (news or self.list_win is not None) else (DIM if fresh else FAINT)
        rrect(c, x0, y0, x0 + w, y0 + h, 3 * s, fill=mix(edge, PANEL, 0.86), outline=edge, width=max(1, s * 1.1))
        for i, key in enumerate(("c", "e", "x")):
            yy = y0 + h * (0.28 + 0.22 * i)
            q = 1.4 * s
            _oval(c, x0 + 4 * s - q, yy - q, x0 + 4 * s + q, yy + q, outline="",
                          fill=LIST_STATE[key][1] if fresh else FAINT)
            _line(c, x0 + 7.5 * s, yy, x0 + w - 3 * s, yy, fill=DIM if fresh else FAINT, width=max(1, s),
                          capstyle="round")

    def _replay_icon(self, c, x0, cy, s, on):
        """7.98: the replay's icon in the top bar: a play sign in a ring, in the replay's colour while a replay runs
        or under the pointer."""
        r = 7 * s
        cx = x0 + 7.5 * s
        col = REPLAY_COLOR if (on or self.lit("rptop")) else DIM
        _oval(c, cx - r, cy - r, cx + r, cy + r, outline=col, width=max(1.2, 1.4 * s),
              fill=mix(REPLAY_COLOR, PANEL, 0.75) if on else "")
        q = 3.4 * s
        _poly(c, cx - q * 0.55, cy - q, cx - q * 0.55, cy + q, cx + q * 0.95, cy, fill=col, outline="")

    def _ue_icon(self, c, x0, cy, s, running, opening, t=0.0):
        """Quick-open Unreal Engine icon in the top bar: a stylized 'u' emblem inside a matching circular ring.
        DIM when idle, editor teal on hover or while running, gently pulsing while launching."""
        r = 7 * s
        cx = x0 + 7.5 * s
        ue_col = KIND_COLORS["editor"]
        lit = self.lit("ue")
        if opening:
            pulse = 0.5 + 0.5 * math.sin(t * 6.0)
            col = mix(ue_col, TEXT, 0.25 + 0.35 * pulse)
            fill = mix(ue_col, PANEL, 0.58 + 0.18 * (1.0 - pulse))
        elif running:
            col = mix(ue_col, TEXT, 0.25) if lit else ue_col
            fill = mix(ue_col, PANEL, 0.76)
        elif lit:
            col = ue_col
            fill = ""
        else:
            col = DIM
            fill = ""
        w = max(1.2, 1.4 * s)
        _oval(c, cx - r, cy - r, cx + r, cy + r, outline=col, width=w, fill=fill)
        sw = max(1.3, 1.55 * s)
        # Stylized calligraphic Unreal 'u': top-left flared hook -> left stem -> curved bowl -> taller right stem + foot
        _line(c,
              cx - 0.50 * r, cy - 0.12 * r,
              cx - 0.27 * r, cy - 0.34 * r,
              cx - 0.27 * r, cy + 0.25 * r,
              cx - 0.08 * r, cy + 0.41 * r,
              cx + 0.24 * r, cy + 0.18 * r,
              fill=col, width=sw, capstyle="round", joinstyle="round")
        _line(c,
              cx + 0.25 * r, cy - 0.44 * r,
              cx + 0.25 * r, cy + 0.35 * r,
              cx + 0.48 * r, cy + 0.22 * r,
              fill=col, width=sw, capstyle="round", joinstyle="round")

    # -- drawing ----------------------------------------------------------------------------------------------------
    def role_color(self, who):
        df = getattr(self, "df", None)
        base = df.base_role(who) if (df is not None and hasattr(df, "base_role")) else (who or DIRECTOR)
        if base in (DIRECTOR, YOU):         # 7.6: the human's own words in a group that goes on
            return TEXT
        if base not in self.colors:
            order = self.feed.roles
            i = order.index(base) if base in order else len(self.colors)
            self.colors[base] = ROLE_COLORS[i % len(ROLE_COLORS)]
        return self.colors[base]

    def fit(self, text, font, width):
        text = " ".join(str(text or "").split())
        if font.measure(text) <= width:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if font.measure(text[:mid].rstrip() + "…") <= width:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo].rstrip() + "…"

    def _fit_k(self, room, parts, gap=0.0):
        """7.9: for "Fit the text": how much smaller the texts `parts` ([(text, px, slanted)], side by side, `gap`
        apart in all) are drawn so that all of them fit in `room`, the same for all. (1.0, True) when they fit as
        they are; (1.0, False) with the option off (they are cut as before); else (k, fits) with k down to
        FIT_LEAST, where fits is False when even that is too wide (then they are cut at that size)."""
        def wide(k):
            return sum((self.ifont(px * k) if slant else self.font(px * k)).measure(" ".join(str(text).split()))
                       for text, px, slant in parts if text) + gap
        if wide(1.0) <= room:
            return 1.0, True
        if not getattr(self, "fit_all", False) or room <= 0:
            return 1.0, False
        top = max(px for _t, px, _s in parts)
        for size in range(int(top) - 1, max(7, int(top * self.FIT_LEAST)) - 1, -1):
            if wide(size / float(top)) <= room:
                return size / float(top), True
        return max(7, int(top * self.FIT_LEAST)) / float(top), False

    def wrap2(self, text, font, width):
        """`text` on at most two lines of `width`."""
        words = " ".join(str(text or "").split()).split(" ")
        first = ""
        while words and font.measure((first + " " + words[0]).strip()) <= width:
            first = (first + " " + words.pop(0)).strip()
        if not first and words:
            return [self.fit(" ".join(words), font, width)]
        return [first] + ([self.fit(" ".join(words), font, width)] if words else [])

    # -- 7.3: pictures ----------------------------------------------------------------------------------------------
    def art(self):
        """The window's pictures (Art: the files beside this one), made on first use."""
        found = getattr(self, "_art", None)
        if found is None:
            found = self._art = Art(os.path.dirname(os.path.abspath(__file__)))
        return found

    def pictures_ok(self):
        """True where the window can show pictures: a Tk with photo images that has not failed to make one."""
        return not getattr(self, "no_pictures", False) and hasattr(self.tk, "PhotoImage")

    def picture(self, key, make):
        """A picture made by make() and kept under `key` for the next drawings (the 48 last used are kept); None
        where the window cannot show pictures: the caller then draws flat colour, as 7.2 did."""
        cache = getattr(self, "_pictures", None)
        if cache is None:
            cache = self._pictures = []
        for i, (k, img) in enumerate(cache):
            if k == key:
                cache.append(cache.pop(i))
                return img
        if not self.pictures_ok():
            return None
        try:
            img = make()
        except Exception as exc:  # noqa: BLE001 - this Tk cannot make pictures: flat colour from now on
            self.no_pictures = True
            self._trouble(exc)
            return None
        cache.append((key, img))
        del cache[:-48]
        return img

    def ground(self, y):
        """The window's own colour at height y: BG_TOP down to GROUND_FLAT (the headline's picture is laid on that
        colour), then the gradient to BG_BOTTOM in GROUND_BANDS bands."""
        flat, H = self.ground_flat(), int(self.geo[3])
        if y < flat or H <= flat:
            return BG_TOP
        band = min(GROUND_BANDS - 1, int((y - flat) * GROUND_BANDS // max(1, H - flat)))
        return mix(BG_TOP, BG_BOTTOM, (band + 0.5) / GROUND_BANDS)

    def ground_flat(self):
        return min(int(self.geo[3]), int(GROUND_FLAT * self.scale()))

    def _card(self, c, x0, y0, x1, y1, r):
        """A box of the body (7.3): a picture with a soft gradient and smooth corners on the window's gradient; the
        7.2 flat box where pictures cannot be shown."""
        X0, Y0, X1, Y1 = int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1))
        w, h = X1 - X0, Y1 - Y0
        if w >= 4 and h >= 4:
            n = int(math.ceil(r)) + 1
            corners = tuple(self.ground(Y0 + y) for y in list(range(n)) + list(range(h - n, h)))
            img = self.picture(("card", w, h, round(r, 2), corners), lambda: box_image(
                self.tk, self.root, w, h, r, CARD_TOP, CARD_BOTTOM, lambda y: self.ground(Y0 + y)))
            if img is not None:
                return _image(c, X0, Y0, img)
        return rrect(c, x0, y0, x1, y1, r, fill=CARD, outline="")

    def _art_tile(self, c, kind, x, y, box, t, moves):
        """7.3: the kind's animation in the tile box at (x, y), `box` pixels wide, played ART_FPS times a second
        while `moves`, else still; in a box too small for the animations, the small sign. True when shown; False
        when the window draws the 7.2 picture instead (no pictures here, or none for this kind)."""
        if kind not in ICONS or not self.pictures_ok():
            return False
        cx, cy = x + box / 2.0, y + box / 2.0
        size = art_size(box)
        if size is None:
            img = self.art().small(self.tk, self.root, kind, small_size(box))
            if img is None:
                return False
            px = img.width()
            _image(c, int(round(cx - px / 2.0)), int(round(cy - px / 2.0)), img)
            return True
        entry = self.art().frames(self.tk, self.root, kind, size)
        if entry is None:
            return False
        first = int(t * ART_FPS) % entry[1] if moves else 0
        Art.show(entry, first)
        px = entry[2]
        c.create_image(int(round(cx - px / 2.0)), int(round(cy - px / 2.0)), anchor="nw", image=entry[3])
        if moves:
            state = [first]

            def play(cc, tt, entry=entry, state=state):
                i = int(tt * ART_FPS) % entry[1]
                if i != state[0]:
                    state[0] = i
                    Art.show(entry, i)
            self.moving(c, play)
        return True

    def _icon_72(self, c, kind, ix0, top, isz, t, moves, col, s):
        """The 7.2 headline picture, drawn with the canvas's own shapes: where the 7.3 pictures cannot be shown."""
        rrect(c, ix0, top, ix0 + isz, top + isz, isz * 0.22, fill=mix(col, BG, 0.86), outline=mix(col, BG, 0.6),
              width=max(1, s))
        pad = isz * 0.1
        draw_icon = ICONS.get(kind, icon_think)
        if moves:
            def halo(cc, tt):
                g = (2 + 2.5 * wave(tt, 3.2)) * s
                rrect(cc, ix0 - g, top - g, ix0 + isz + g, top + isz + g, isz * 0.22 + g, fill="",
                      outline=mix(col, BG, 0.55 + 0.3 * wave(tt, 3.2)), width=max(1, s))
                draw_icon(cc, ix0 + pad, top + pad, isz - 2 * pad, tt, col)
            self.moving(c, halo)
        else:
            draw_icon(c, ix0 + pad, top + pad, isz - 2 * pad, t, col)

    def _small_sign(self, c, kind, x, y, box):
        """7.3: a list row's small still sign, where the 7.2 mini_icon drew its tile; False to draw that one."""
        if kind not in ICONS or not self.pictures_ok():
            return False
        img = self.art().small(self.tk, self.root, kind, small_size(box * 0.88))
        if img is None:
            return False
        px = img.width()
        _image(c, int(round(x + box * 0.44 - px / 2.0)), int(round(y + box * 0.5 - px / 2.0)), img)
        return True

    def moving(self, canvas, fn):
        """7.2: a part of the window that moves. fn(c, t) draws it on c in the whole window's coordinates; it is
        drawn now, and then again on its own FPS_MOVING times a second (animate) while the rest of the window
        stands, so a smooth picture costs a few shapes per frame, not the whole window."""
        anims = getattr(self, "anims", None)
        if anims is None:
            anims = self.anims = []
        anims.append((canvas, fn))
        try:
            fn(_Moving(canvas), getattr(self, "t_draw", 0.0))
        except Exception as exc:  # noqa: BLE001 - a moving part that cannot be drawn is left out
            self._trouble(exc)

    def animate(self):
        """7.2: draw the moving parts again (the rest of the window stays as the last full drawing left it)."""
        anims = getattr(self, "anims", None) or []
        if not anims:
            return
        t = self.now() - self.t0 if self.frozen is None else self.frozen * 1.0 + 0.4
        canvases = []
        for cv, _fn in anims:
            if cv not in canvases:
                canvases.append(cv)
        for cv in canvases:
            cv.delete("moving")
        sm = getattr(self, "_smooth", None)
        if sm is not None:
            sm.tidy(moving_only=True)       # 7.4: no moving part is on the canvases now
            sm.frame_start()
        for cv, fn in anims:
            try:
                fn(_Moving(cv), t)
            except Exception as exc:  # noqa: BLE001
                self._trouble(exc)
        if sm is not None:
            sm.frame_end()
        if self.bc is not self.c and self.bc in canvases:
            self.bc.move("moving", 0, -self.head_h())

    def lit(self, key):
        """7.2: True when the pointer rests on the thing `key` (a button, a row): it is drawn lit."""
        return key is not None and getattr(self, "hot", None) == key

    def _button_bg(self, c, cx, cy, s, key, danger=False):
        """A top bar button's round square, lit under the pointer (the close button turns red)."""
        if self.lit(key):
            q = 10 * s
            rrect(c, cx - q, cy - q * 0.9, cx + q, cy + q * 0.9, 5 * s,
                  fill=mix(KIND_COLORS["blocked"], PANEL, 0.25) if danger else CARD_HI, outline="")
        self.hover_rects.append((cx - 13 * s, 0, cx + 13 * s, self.head_h(), key))

    def ifont(self, px):
        """A slanted font for the why of an action (the plain one where the system has no slant)."""
        if not hasattr(self, "tkfont"):
            return self.font(px)
        key = (int(px), "italic")
        fonts = self.fonts
        if key not in fonts:
            try:
                fonts[key] = _Widths(self.tkfont.Font(family=self.fam, size=-max(7, int(px)), slant="italic"))
            except Exception:  # noqa: BLE001
                fonts[key] = self.font(px)
        return fonts[key]

    def _section(self, x, y, text, s, col=None, key=None, drag_end=None):
        """A section's heading: a small triangle and the name in capitals (as the owner's picture heads its
        panels). 7.5: with a `key`, a click on the heading folds the box to its heading and the next one opens it
        (the triangle points right while it is folded; the window remembers it). 10.43: dockable panels (Actions,
        Team, Files) can also be dragged by their heading to rearrange the layout."""
        c = self.bc
        cy = y + 7 * s
        q = 2.6 * s
        f = self.font(9 * s, True)
        lit = False
        dockable = key in LAYOUT_PANELS and key not in getattr(self, "folded", ())
        if key is None:
            rrect(c, x, cy - 1.1 * s, x + 2 * q, cy + 1.1 * s, 1.1 * s, fill=col or FAINT, outline="")
        else:
            shut = key in getattr(self, "folded", ())
            lit = self.lit(("fold", key)) or (dockable and self.lit(("dock", key)))
            fill = col or FAINT
            if lit:
                fill = mix(fill, TEXT, 0.35)
            if shut:
                _poly(c, x + 0.45 * q, cy - q * 0.95, x + 1.75 * q, cy, x + 0.45 * q, cy + q * 0.95, fill=fill,
                      outline="")
            else:
                _poly(c, x, cy - q * 0.55, x + 2 * q, cy - q * 0.55, x + q, cy + q * 0.75, fill=fill, outline="")
            x0, x1, y0, y1 = x - 4 * s, x + 2 * q + 11 * s + f.measure(text), y - 2 * s, y + 16 * s
            self.zones.append((x0, y0, x1, y1, "fold:" + key))
            self.hover_rects.append((x0, y0, x1, y1, ("fold", key)))
            self._help(x0, y0, x1, y1, "fold")
            self.tips.append((x0, y0, x1, y1, ("fold", key), "Click to open this box" if shut else
                              ("Click to fold · Drag heading to move" if dockable else
                               "Click to fold this box to its heading")))
            if dockable and drag_end is not None and drag_end > x1 + 6 * s:
                gx = x1 + 2 * s
                gcol = DIM if lit else mix(FAINT, CARD, 0.35)
                dot_r = max(0.8, 0.9 * s)
                for ci in (0, 1):
                    for ri in (-1, 0, 1):
                        px = gx + ci * 2.8 * s
                        py = cy + ri * 2.6 * s
                        _oval(c, px - dot_r, py - dot_r, px + dot_r, py + dot_r, fill=gcol, outline="")
                self.zones.append((x1, y0, drag_end, y1, "dock:" + key))
                self.hover_rects.append((x1, y0, drag_end, y1, ("dock", key)))
                self.tips.append((x1, y0, drag_end, y1, ("dock", key),
                                  "Drag to move %s to another spot" % LAYOUT_NAMES.get(key, text)))
        c.create_text(x + 2 * q + 5 * s, cy, anchor="w", text=text, fill=TEXT if lit else DIM, font=f)

    @staticmethod
    def _chip_w(text, font, s, glyph_kind=None):
        """How wide _chip draws a chip."""
        return font.measure(text) + (13 * s if glyph_kind else 0) + 14 * s

    def _chip(self, c, x, cy, text, col, font, s, glyph_kind=None, anchor="w", filled=True):
        """A small rounded label (a chip, as the badges of the owner's picture): returns its right (or, anchored
        "e", its left) edge."""
        h = 16 * s
        gw = 13 * s if glyph_kind else 0
        w = self._chip_w(text, font, s, glyph_kind)
        x0 = x if anchor == "w" else x - w
        pill(c, x0, cy - h / 2, x0 + w, cy + h / 2, fill=mix(col, PANEL, 0.82) if filled else "",
             outline="" if filled else mix(col, PANEL, 0.45), width=max(1, s))
        if glyph_kind:
            glyph(c, glyph_kind, x0 + 7 * s + 4 * s, cy, 4.6 * s, col)
        c.create_text(x0 + 7 * s + gw, cy, anchor="w", text=text, fill=col, font=font)
        return x0 + w if anchor == "w" else x0

    def smooth_shapes(self):
        """7.4: the window's canvases draw their shapes smooth (Smooth) where pictures can be shown; returns the
        Smooth, or None where the canvas's own shapes are drawn (no pictures here, or Smooth ran into trouble)."""
        for key in getattr(self, "_smooth_ids", ()):
            _SMOOTH.pop(key, None)
        self._smooth_ids = []
        sm = getattr(self, "_smooth", None)
        if not self.pictures_ok():
            return None
        if sm is None:
            sm = self._smooth = Smooth(self.tk, self.root)
        said = self.__dict__.setdefault("_smooth_said", set())
        for exc in (sm.flat_trouble, sm.failed):
            if exc is not None and str(exc) not in said:      # each trouble told once
                said.add(str(exc))
                self._trouble(exc)
        if sm.failed is not None:
            return None
        for cv in (self.c, self.bc):
            _SMOOTH[id(cv)] = sm
            self._smooth_ids.append(id(cv))
        return sm

    def draw(self):
        try:
            self._draw_all()
        finally:
            sm = getattr(self, "_smooth", None)
            if sm is not None:
                sm.finish()                 # 7.4: (when the drawing stopped early) nothing left half done
                sm.frame = None

    def _draw_all(self):
        hc, bc = self.c, self.bc
        hc.delete("all")
        if bc is not hc:
            bc.delete("all")
        sm = self.smooth_shapes()
        if sm is not None:
            sm.tidy()                       # 7.4: nothing is on the canvases now: the kept pictures can go
        W, H = self.geo[2], self.geo[3]
        self.anims, self.hover_rects = [], []
        self._drawn_size, self._drawn_status = (W, H), self.status
        if W < 20 or H < 20:
            return
        if sm is not None:
            # 7.4: the still part of this drawing goes into one picture per canvas (Smooth.begin), the moving parts
            # drawn with it into solid pictures on it (frame_start)
            sm.frame_start()
            sm.begin([(hc, W, self.head_h() if bc is not hc else H)] + ([(bc, W, H)] if bc is not hc else []))
        # 7.3: the window's colour: BG_TOP behind the headline, then its gradient in bands (plain rectangles, cheap to
        # draw; a band differs from the next by one shade at most). The body window shows it from below the top bar:
        # everything on it moves up by the top bar's height at the end.
        iw, ih = int(W), int(H)
        flat = self.ground_flat()
        for cv in ((hc,) if bc is hc else (hc, bc)):
            _rect(cv, 0, 0, iw, flat, fill=BG_TOP, outline="")
            if ih > flat:
                for b in range(GROUND_BANDS):
                    y0 = flat + (ih - flat) * b // GROUND_BANDS
                    y1 = flat + (ih - flat) * (b + 1) // GROUND_BANDS
                    _rect(cv, 0, y0, iw, y1, fill=self.ground(y0), outline="")
        s = self.scale()
        rp = getattr(self, "rp", None)
        now = self._replay_now() if rp else self.now()  # 7.91: a replay shows its step's moment
        t = time.time() - self.t0 if rp else now - self.t0 if self.frozen is None else self.frozen * 1.0 + 0.4
        self.t_draw = t
        live = self.feed
        df = self.df = self.viewed()            # the task on view: the task of now, or one of the history
        past = df is not live and not rp
        v = df.view(now)
        lv = live.view(now) if past else v      # what the agents do right now: the top bar's dot and the frame
        kind = v["kind"]
        col = KIND_COLORS.get(lv["kind"], DIM)
        alert = lv["kind"] in ("wait", "blocked")
        hh = self.head_h()
        self.zones, self.tips, self.targets = [], [], {}
        self.helps = []
        others_w = self.others_waiting(now)
        _wp, wait_settled = self._wait_state(now, lv=lv, others=others_w)
        self._wait_settled = wait_settled
        self._past_draw = past
        self._resting_draw = lv["kind"] in ("idle", "done", "quiet") or wait_settled or past
        # the frame: a hairline; while an agent waits for the human (or a rule stopped it) it glows in that colour
        acol = col
        if not alert and others_w:
            # 7.1: another session waits for the human's yes: the amber frame, whatever the session in front does
            alert, acol = True, KIND_COLORS["wait"]
        for cv in ((hc,) if bc is hc else (hc, bc)):
            _rect(cv, 0, 0, W - 1, H - 1, outline=LINE, width=1)
            if alert:
                if wait_settled:
                    _rect(cv, 0, 0, W - 1, H - 1, outline=acol, width=2)
                else:
                    self.moving(cv, lambda c, tt: c.create_rectangle(0, 0, W - 1, H - 1, width=2,
                                                                     outline=mix(LINE, acol, 0.35 + 0.65 * wave(tt, 4))))
        if self.view == "bar":
            # 7.8: the bar view: the top bar alone, with who is at work, what and why
            try:
                self._bar_view(W, s, t, now, lv, col, hh)
            finally:
                if sm is not None:
                    sm.finish()
                    sm.frame_end()
            return
        # the top bar
        c = hc
        bw, bh = int(W) - 3, int(hh) - 2
        bar = self.picture(("bar", bw, bh), lambda: gradient_image(
            self.tk, self.root, bw, bh, [mix(PANEL_TOP, PANEL_BOTTOM, y / float(max(1, bh - 1))) for y in range(bh)]))
        if bar is not None and bw > 0 and bh > 0:
            _image(c, 1, 1, bar)
        else:
            _rect(c, 1, 1, W - 2, hh - 1, fill=PANEL, outline="")
        _line(c, 1, hh - 1, W - 1, hh - 1, fill=LINE)
        busy = lv["kind"] not in ("idle", "done", "quiet") and not wait_settled
        tab = self.embedded
        # 9.1, the owner: "make the top bar collapse to be a part of the tabs bar": in a tab of the app its left part
        # is the app's tabs (the project's name and dot are on its tab), laid over the top bar by the app
        lead = self.host.tabs_width() if tab else 0
        ox, r = 13 * s, 4 * s
        if busy and not tab:
            def orb(cc, tt):
                u = (tt * 0.8) % 1.0
                g = r * (1.0 + 1.6 * u)
                _oval(cc, ox - g, hh / 2 - g, ox + g, hh / 2 + g, outline=mix(col, PANEL, u), width=max(1, s))
            self.moving(c, orb)
        if not tab:
            _oval(c, ox - r, hh / 2 - r, ox + r, hh / 2 + r, fill=col, outline="")
        f_small = self.font(10 * s)
        f_chip = self.font(10 * s, True)
        label = "Tasks" if self.page else ("Earlier task" if df.frozen else "Other session") if past else \
            KIND_WORDS.get(kind, kind)
        bar_end = self._top_buttons(W, s)[0][1] - 4 * s     # 7.1: the buttons at the right (9.1: one in a tab)
        chip_col = HIST_COLOR if (self.page or past) else col
        chip_w = f_chip.measure(label) + 13 * s + 14 * s
        self._chip(c, bar_end, hh / 2, label, chip_col, f_chip, s, glyph_kind=None if (self.page or past) else kind,
                   anchor="e")
        room = bar_end - chip_w - (lead + 10 * s if tab else 24 * s) - 10 * s     # between the dot and the chip
        ix = bar_end - chip_w - 10 * s
        self.list_zone = self.hist_zone = self.ue_zone = None
        if self.list_shown(kind) and not self.page and room > 60 * s:
            # the touched-files list of the task on view: its icon, left of the chip
            ix -= 15 * s
            self._button_bg(c, ix + 7.5 * s, hh / 2, s, "list")
            self._list_icon(c, ix, hh / 2, s, True, t)
            self.list_zone = (ix - 4 * s, ix + 15 * s + 4 * s)
            self.tips.append((self.list_zone[0], 0, self.list_zone[1], hh, "list",
                              ("Planned report: the files the plan will change. Opens it, a second click "
                               "closes it") if self.list_doc.get("planned") else
                              "Report of this task: opens it, a second click closes it"))
            ix -= 11 * s
            room -= 15 * s + 11 * s
        self.replay_zone = None
        if not self.page and (rp or df.steps) and room > 60 * s:
            # 7.98, the owner: "make the replay an icon you can click up by where the report also is": replays the
            # task on view, step by step (a second click, or the replay's own x, closes it). Until 7.97 a button in
            # the strip of an earlier task and the menu only.
            ix -= 15 * s
            self._button_bg(c, ix + 7.5 * s, hh / 2, s, "rptop")
            self._replay_icon(c, ix, hh / 2, s, bool(rp))
            self.replay_zone = (ix - 4 * s, ix + 15 * s + 4 * s)
            self.tips.append((self.replay_zone[0], 0, self.replay_zone[1], hh, "rptop",
                              "Close the replay" if rp else
                              "Replay this task step by step: who did what and why, with the files of each step"))
            ix -= 11 * s
            room -= 15 * s + 11 * s
        if (self.task_count() or past or self.page) and room > 60 * s:
            # the earlier tasks: their icon opens the page that lists them
            ix -= 13 * s
            self._button_bg(c, ix + 6.5 * s, hh / 2, s, "tasks")
            self._hist_icon(c, ix, hh / 2, s, self.page or past)
            self.hist_zone = (ix - 4 * s, ix + 13 * s + 4 * s)
            self.tips.append((self.hist_zone[0], 0, self.hist_zone[1], hh, "tasks",
                              "Close the list of tasks" if self.page else "Earlier tasks: opens the list of tasks"))
            ix -= 11 * s
            room -= 13 * s + 11 * s
        if (self.local or self.demo) and room > 60 * s:
            # quick-open this project in Unreal Editor (or bring an already-open editor window to the front)
            ix -= 15 * s
            opening = bool(getattr(self, "opening_editor", False))
            running = bool(isinstance(self.status, dict) and self.status.get("editor") == "running")
            self._button_bg(c, ix + 7.5 * s, hh / 2, s, "ue")
            self._ue_icon(c, ix, hh / 2, s, running, opening, t)
            self.ue_zone = (ix - 4 * s, ix + 15 * s + 4 * s)
            tip = ("Opening Unreal Editor..." if opening else
                   "Unreal Editor is running: click to bring it to the front" if running else
                   "Open this project in Unreal Editor")
            self.tips.append((self.ue_zone[0], 0, self.ue_zone[1], hh, "ue", tip))
            ix -= 11 * s
            room -= 15 * s + 11 * s
        timer = ""
        if self.shown("timers") and df.task_started and (df.current or df.say) and not self.page:
            # how long the task has run; it stands still once the turn has ended, and when the agent went quiet
            timer = clock(df.until(now) - df.task_started)
            if room - f_small.measure(timer) - 16 * s < 50 * s:
                timer = ""          # a narrow window: the name matters more
        f_name = self.font(11 * s, True)
        shown_name = self.fit(self.name, f_name, max(30 * s, min(W * 0.45, room - (
            f_small.measure(timer) + 16 * s if timer else 0))))
        if not tab:
            c.create_text(24 * s, hh / 2, anchor="w", text=shown_name, fill=TEXT, font=f_name)
            self._help(0, 0, max(30 * s, ix - 34 * s), hh, "name")
        self._help(bar_end - chip_w, 0, bar_end, hh, "chip")
        if self.list_zone:
            self._help(self.list_zone[0], 0, self.list_zone[1], hh, "list")
        if self.replay_zone:
            self._help(self.replay_zone[0], 0, self.replay_zone[1], hh, "rptop")
        if self.hist_zone:
            self._help(self.hist_zone[0], 0, self.hist_zone[1], hh, "tasks")
        if self.ue_zone:
            self._help(self.ue_zone[0], 0, self.ue_zone[1], hh, "ue")
        if timer:
            tx0 = lead + 6 * s if tab else 31 * s + f_name.measure(shown_name)
            if tab:
                self._help(tx0, 0, tx0 + f_small.measure(timer) + 12 * s, hh, "timer")     # 9.2
            pill(c, tx0, hh / 2 - 7.5 * s, tx0 + f_small.measure(timer) + 12 * s, hh / 2 + 7.5 * s, fill=CARD)
            c.create_text(tx0 + 6 * s, hh / 2, anchor="w", text=timer, fill=DIM, font=f_small)
        # the buttons (7.1; until 7.0 "–" switched the view and nothing minimized the window): the view, minimize,
        # close; 9.1: in a tab of the app the view only
        self._draw_top_buttons(c, W, hh, s)
        try:
            if getattr(self, "embedded", False) and self.host.body_hidden():
                pass                    # 9.4: the app's fade: only the top row is there
            elif self.page:
                self._tasks_page(W, H, s, t, now, hh)
            else:
                self._draw_body(W, H, s, t, v, now, hh)
        finally:
            if sm is not None:
                sm.finish()                 # 7.4: the still part complete, then the moving parts on it
                sm.frame_end()
            if bc is not hc:
                bc.move("all", 0, -hh)       # the body window starts below the top bar

    def _bar_view(self, W, s, t, now, v, col, hh):
        """7.8, the owner: "an even smaller option for the overlay that's literally just the bar (and doesn't ever
        have the see through when the mouse gets near), showing what the agent is working on and what they're doing
        and why (similar to the tasks shown in the overlay)". One strip: the state's dot, the agent, what it does and
        why (as a row of the Actions box), how long the task has run, and the three buttons (the first leads back to
        the view the bar came from)."""
        c = self.c
        self.list_zone = self.hist_zone = self.replay_zone = self.ue_zone = None  # no icons in the bar view
        bw, bh = int(W) - 3, int(hh) - 2
        bar = self.picture(("bar", bw, bh), lambda: gradient_image(
            self.tk, self.root, bw, bh, [mix(PANEL_TOP, PANEL_BOTTOM, y / float(max(1, bh - 1))) for y in range(bh)]))
        if bar is not None and bw > 0 and bh > 0:
            _image(c, 1, 1, bar)
        else:
            _rect(c, 1, 1, W - 2, hh - 1, fill=PANEL, outline="")
        kind = v["kind"]
        busy = kind not in ("idle", "done", "quiet") and not getattr(self, "_wait_settled", False)
        ox, r = 13 * s, 4 * s
        if busy:
            def orb(cc, tt):
                u = (tt * 0.8) % 1.0
                g = r * (1.0 + 1.6 * u)
                _oval(cc, ox - g, hh / 2 - g, ox + g, hh / 2 + g, outline=mix(col, PANEL, u), width=max(1, s))
            self.moving(c, orb)
        _oval(c, ox - r, hh / 2 - r, ox + r, hh / 2 + r, fill=col, outline="")
        x = 24 * s
        if not self._small_sign(c, kind, x, hh / 2 - 7 * s, 14 * s):
            mini_icon(c, kind, x, hh / 2 - 7 * s, 14 * s, KIND_COLORS.get(kind, DIM))
        x += 20 * s
        f_name, f_row, f_why, f_small = self.font(10 * s, True), self.font(10 * s), self.ifont(10 * s), \
            self.font(9 * s)
        df = self.feed
        timer = ""
        if self.shown("timers") and df.task_started and (df.current or df.say):
            timer = clock(df.until(now) - df.task_started)
        end = self._top_buttons(W, s)[0][1] - 4 * s - ((f_small.measure(timer) + 18 * s) if timer else 0)
        who = v["who"] if busy or kind == "wait" else ""
        wkey = (v.get("key") or who) if who else ""
        wname = df.actor_label(wkey) if wkey else ""
        what = " ".join(str(v["what"] or KIND_WORDS.get(kind, kind)).split())
        why = " ".join(str(v.get("why") or "").split())
        if who:
            c.create_text(x, hh / 2, anchor="w", text=wname, fill=self.role_color(wkey), font=f_name)
            x += f_name.measure(wname) + 6 * s
        room = max(0, end - x)
        why_text = (why if why.startswith("for: ") else "why: " + why) if why else ""
        # 7.9: "Fit the text": what and why smaller, the same size, until all of both fit
        k, fits = self._fit_k(room, [(what, 10 * s, False), (why_text, 10 * s, True)], 8 * s)
        if k < 1.0:
            f_row, f_why = self.font(10 * s * k), self.ifont(10 * s * k)
        if why_text and (room > 120 * s or (k < 1.0 and fits)):
            share = max(room * 0.5, room - f_why.measure(why_text) - 10 * s)
            what_text = self.fit(what, f_row, min(f_row.measure(what), share))
            c.create_text(x, hh / 2, anchor="w", text=what_text, fill=TEXT, font=f_row)
            wx = x + f_row.measure(what_text) + 8 * s
            c.create_text(wx, hh / 2, anchor="w", text=self.fit(why_text, f_why, end - wx), font=f_why,
                          fill=mix(KIND_COLORS.get(kind, DIM), DIM, 0.5))
        else:
            c.create_text(x, hh / 2, anchor="w", text=self.fit(what, f_row, room), fill=TEXT, font=f_row)
        self._help(0, 0, 24 * s, hh, "dot")
        self._help(24 * s, 0, end, hh, "bar")
        self.tips.append((24 * s, 0, end, hh, "barline", "\n".join(
            x for x in ((wname + ": " if wname else "") + what, why_text) if x)))
        if timer:
            tx0 = end + 6 * s
            pill(c, tx0, hh / 2 - 7.5 * s, tx0 + f_small.measure(timer) + 12 * s, hh / 2 + 7.5 * s, fill=CARD)
            c.create_text(tx0 + 6 * s, hh / 2, anchor="w", text=timer, fill=DIM, font=f_small)
        # the buttons, where the top bar has them: the next view (7.9: the full view), minimize, close (9.1: in a tab
        # of the app the view only)
        self._draw_top_buttons(c, W, hh, s)
        if self.embedded:
            return                  # 9.0: a tab is sized with the app's window
        # 7.9, the owner: the bar can be resized. Its grip is its right end, right of "x" (the lower right corner
        # of the other views would sit on "x"): sideways the length, up and down the size
        self.hover_rects.append((W - 8 * s, 0, W, hh, "size"))
        self._grip(W, hh, s, c, dots=2, lit=self.lit("size"))
        self.tips.append((W - 8 * s, 0, W, hh, "size", "Drag to resize: sideways for the length, up or down for the "
                                                       "size"))

    def _top_buttons(self, W=None, s=None):
        """[(key, x0)] of the top bar's buttons, each 26 * s wide, left to right: the view, minimize, close (7.1).
        9.1, the owner: "remove the extra minimize and exit window buttons since the buttons are already there": in
        a tab of the app only the view, right of which the full view has the app's menu (28 * s, drawn by the app).
        9.3: right of it the app's row end (its menu, and its window's own minimize, maximize and close where the
        window has no system frame: host.corner_width)."""
        W = self.geo[2] if W is None else W
        s = self.scale() if s is None else s
        if self.embedded:
            width = getattr(self.host, "corner_width", None)
            right = W - (width(False) if width else 28 * s)
            return [("view", right - 26 * s)]
        return [("view", W - 80 * s), ("min", W - 54 * s), ("close", W - 28 * s)]

    def _draw_top_buttons(self, c, W, hh, s):
        """The top bar's buttons (_top_buttons): the view (two chevrons: up folds the window to the next smaller
        view, the bar's point down, to the full view), minimize, close; their help and tooltips."""
        q, lw = 3.6 * s, max(1.2, 1.5 * s)
        tab = self.embedded
        up = (self.view == "full") if tab else (self.view != "bar")     # 9.4: a tab: full and small only
        for key, x0 in self._top_buttons(W, s):
            cx = x0 + 13 * s
            self._help(x0, 0, x0 + 26 * s, hh, "view_tab" if (tab and key == "view") else key)
            self._button_bg(c, cx, hh / 2, s, key, danger=(key == "close"))
            col = TEXT if self.lit(key) else DIM
            if key == "view":
                for dy in (-2.3 * s, 2.3 * s):
                    tip_y = hh / 2 + dy + (-1.5 * s if up else 1.5 * s)
                    end_y = hh / 2 + dy + (1.5 * s if up else -1.5 * s)
                    _line(c, cx - q, end_y, cx, tip_y, cx + q, end_y, fill=col, width=lw, capstyle="round",
                          joinstyle="round")
                if tab:
                    words = "Small view: only the headline" if up else "Full view: everything"
                elif self.view == "full":
                    words = "Small view: only the headline"
                elif self.view == "small":
                    words = "Bar view: just the bar (click again for the full view)"
                else:
                    words = "Full view: everything"
                self.tips.append((x0, 0, x0 + 26 * s, hh, "view", words))
            elif key == "min":
                _line(c, cx - 4.5 * s, hh / 2 + 0.5 * s, cx + 4.5 * s, hh / 2 + 0.5 * s, fill=col, width=lw,
                      capstyle="round")
                self.tips.append((x0, 0, x0 + 26 * s, hh, "min", "Minimize: the window waits in the taskbar or dock"))
            elif key == "close":
                _line(c, cx - q, hh / 2 - q, cx + q, hh / 2 + q, fill=col, width=lw, capstyle="round")
                _line(c, cx - q, hh / 2 + q, cx + q, hh / 2 - q, fill=col, width=lw, capstyle="round")
                self.tips.append((x0, 0, W if self.view != "bar" else W - 8 * s, hh, "close",
                                  "Close the window (`uak overlay` opens it again)"))

    def _toast(self, W, s, y, col, text, right="", bold_left=""):
        """7.2: a strip that says something about the window itself (another session waits; an earlier task is on
        view), drawn as the notices of the owner's picture: a tinted card with a bar of colour at its left."""
        c = self.bc
        h = 22 * s
        x0, x1 = 10 * s, W - 10 * s
        rrect(c, x0, y, x1, y + h, 6 * s, fill=mix(col, BG, 0.84), outline=mix(col, BG, 0.62), width=1)
        rrect(c, x0, y, x0 + 4 * s, y + h, 2 * s, fill=col, outline="")
        tx = x0 + 12 * s
        font_b, font = self.font(10 * s, True), self.font(10 * s)
        rw = font.measure(right) + 10 * s if right else 0
        if bold_left:
            c.create_text(tx, y + h / 2, anchor="w", text=bold_left, fill=col, font=font_b)
            tx += font_b.measure(bold_left) + 8 * s
        if text:
            c.create_text(tx, y + h / 2, anchor="w", text=self.fit(text, font_b, x1 - tx - rw - 6 * s), fill=col,
                          font=font_b)
        if right:
            c.create_text(x1 - 8 * s, y + h / 2, anchor="e", text=right, fill=DIM, font=font)
        return h

    def _wait_strip(self, W, s, y, now):
        """7.1: a question that another session waits with is always on the screen: a strip under the top bar
        that says so and quotes it, in the small view and on the page of tasks too. A click shows that session.
        (The window shows the session whose request came last; a question of another one stood behind it, unseen.)
        Returns the room it takes: 0 when no other session waits, or when this could not be drawn."""
        try:
            others = [f for f in self.others_waiting(now) if f is not self.df or self.page]
            if not others:
                return 0
            more = " (and %d more)" % (len(others) - 1) if len(others) > 1 else ""
            words = "Another session is waiting for your yes%s: %s" % (more, others[0].asks(now))
            h = self._toast(W, s, y + 4 * s, KIND_COLORS["wait"], words)
            self.targets["task:waits"] = others[0]
            self.zones.append((0, y, W, y + h + 8 * s, "task:waits"))
            self.tips.append((0, y, W, y + h + 8 * s, "waits", words + "\nClick to see that session."))
            self._help(0, y, W, y + h + 8 * s, "waits")
            return h + 8 * s
        except Exception as exc:  # noqa: BLE001 - the rest of the window is still drawn
            self._trouble(exc)
            return 0

    def _tasks_page(self, W, H, s, t, now, hh):
        """The page that lists the tasks, newest first: the task of now, the other tasks of the log (another
        session's among them), then the tasks of the history's files. A click on a row shows that task; the wheel
        or the bar at the right scrolls."""
        c = self.bc
        live = self.feed
        self._help(0, hh, W, H, "page")
        near = [None] + list(reversed(live.history))        # None: the task of now
        far = self.archive.rows
        total = len(near) + len(far)
        y = hh + self._wait_strip(W, s, hh, now) + 6 * s
        self._section(12 * s, y, "TASKS", s, HIST_COLOR)
        note = self.history_words() if total > 1 else "no earlier task yet"
        if self.clearing:
            note = "deleting a task..." if self.clearing == ONE_TASK else "deleting the tasks %s..." % self.clearing
        elif self.archive.reading:
            note += " · reading..."
        c.create_text(W - 12 * s, y + 7 * s, anchor="e", fill=DIM, font=self.font(9 * s),
                      text=self.fit(note, self.font(9 * s), W - 70 * s))
        y += 18 * s
        row_h = 38 * s
        n = int(max(1, (H - y - 14 * s) // row_h))
        off = self.scrolled("tasks", "tasks", total, n)
        f_title, f_small, f_chip = self.font(11 * s, True), self.font(10 * s), self.font(9 * s, True)
        for i in range(off, min(total, off + n)):
            ry = y + (i - off) * row_h
            if i < len(near):
                task = near[i]
                f = task or live
                facts = f.facts()
                target = task
                chosen = (task is None and self.sel is None) or (task is not None and task.key() == self.sel)
                running = task is not None and not f.frozen and f.working(live.last)
            else:
                facts, name = far[i - len(near)]
                task, f, target, running = facts, None, (facts, name), False
                chosen = self.sel is not None and (str(facts.get("s") or ""), facts.get("t0")) == self.sel
            zone = "task:%d" % i
            lit = self.lit(("task", i))
            if chosen or lit:
                rrect(c, 8 * s, ry + 2 * s, W - 14 * s, ry + row_h - 2 * s, 7 * s, fill=CARD_HI if lit else CARD,
                      outline=mix(ACCENT, CARD, 0.55) if chosen else "", width=1)
            if chosen:
                rrect(c, 8 * s, ry + 8 * s, 11 * s, ry + row_h - 8 * s, 1.5 * s, fill=ACCENT, outline="")
            self.hover_rects.append((0, ry, W - 14 * s, ry + row_h, ("task", i)))
            if task is None:
                lv = live.view(now)
                when, wcol, state = "now", KIND_COLORS.get(lv["kind"], DIM), True
                title = live.title() or "No task yet"
                took = clock(live.until(now) - live.task_started) if live.task_started else ""
                parts = [KIND_WORDS.get(lv["kind"], lv["kind"])] + ([took] if took else [])
            else:
                try:
                    t0, t1 = float(facts.get("t0") or 0), float(facts.get("t1") or 0)
                except (TypeError, ValueError):
                    t0 = t1 = 0.0
                when, wcol = ("running", KIND_COLORS["test"]) if running else (stamp(t0, now), HIST_COLOR)
                state = running
                if running and f.asks(now):
                    # 7.1: a session that waits for the human's yes is not "running"
                    when, wcol = "waiting", KIND_COLORS["wait"]
                title = str(facts.get("title") or "") or "A task without a name"
                parts = [clock(max(0, (f.until(live.last) if running else t1) - t0))]
            # 7.6: what the group is: a task's planning, or its work (until the report)
            phase = live.phase() if task is None else str(facts.get("ph") or "")
            if phase in ("plan", "work"):
                parts.insert(0, "Plan" if phase == "plan" else "Work")
            count = int(facts.get("n") or 0)
            parts.append("%d action%s" % (count, "" if count == 1 else "s"))
            if facts.get("ch"):
                parts.append("%d file%s changed" % (facts["ch"], "" if facts["ch"] == 1 else "s"))
            if facts.get("tests") is not None:
                parts.append("tests passed" if facts["tests"] else "tests failed")
            tx = 18 * s
            cy = ry + 13 * s
            if state:
                tw = self._chip(c, tx, cy, when, wcol, f_chip, s) - tx + 6 * s
            else:
                c.create_text(tx, cy, anchor="w", text=when, fill=wcol, font=f_small)
                tw = f_small.measure(when) + 8 * s
            listed = bool(facts.get("list")) or (task is None and bool(self.list_doc) and self.sel is None)
            c.create_text(tx + tw, cy, anchor="w", fill=TEXT, font=f_title,
                          text=self.fit(title, f_title, W - tx - tw - (44 if listed else 24) * s))
            c.create_text(tx, ry + 28 * s, anchor="w", fill=DIM, font=f_small,
                          text=self.fit(" · ".join(parts), f_small, W - tx - 30 * s))
            if listed:                      # this task has a touched-files list: the small sheet, as in the top bar
                self._list_icon(c, W - 36 * s, cy, s * 0.8, True, 0)
            self.targets[zone] = target
            self.zones.append((0, ry, W - 14 * s, ry + row_h, zone))
        self._bar("tasks", W - 6 * s, y, y + n * row_h, total, n, off, s)
        self._grip(W, H, s)

    def _draw_body(self, W, H, s, t, v, now, hh):
        """Everything below the top bar, drawn in the whole window's coordinates on the body's canvas."""
        c = self.bc
        kind = v["kind"]
        col = KIND_COLORS.get(kind, DIM)
        alert = kind in ("wait", "blocked")
        df = self.df
        rp = getattr(self, "rp", None)
        past = df is not self.feed and not rp
        top = hh + 10 * s
        if rp:
            h = self._replay_strip(W, s, hh + 6 * s, now)
            self._help(0, hh, W, hh + h + 10 * s, "replay")
            top += h + 8 * s
        elif past:
            # an earlier task is on view: the strip under the top bar says so, and a click on it leads back
            h = self._toast(W, s, hh + 6 * s, HIST_COLOR, "", right=("another session, " if not df.frozen else "") +
                            "task from " + stamp(df.task_started, now), bold_left="‹ Back to now")
            # 7.91 put a button here that replays it; 7.98: that is the replay icon in the top bar now
            self.zones.append((0, hh, W, hh + h + 10 * s, "now"))
            self.hover_rects.append((0, hh, W, hh + h + 10 * s, "now"))
            self._help(0, hh, W, hh + h + 10 * s, "earlier")
            top += h + 8 * s
        top += self._wait_strip(W, s, top - 10 * s, now)
        # the headline: the kind's picture on a tinted tile, the agent, what it does and why
        isz = 64 * s
        if H - top < isz + 4 * s:
            # 7.1: a strip above took room from a low window (the small view): a smaller picture, and below, no
            # line that would be cut
            isz = max(34 * s, H - top - 6 * s)
        ix0 = 12 * s
        moves = kind not in ("idle", "done", "quiet") and not past and not getattr(self, "_wait_settled", False)
        if not self._art_tile(c, kind, ix0, top, isz, t, moves):    # 7.3: the pre-rendered animation
            self._icon_72(c, kind, ix0, top, isz, t, moves, col, s)         # where it cannot be shown: 7.2's
        tx = ix0 + isz + 12 * s
        tw = W - tx - 12 * s
        self._help(ix0, top, ix0 + isz, top + isz, "picture")
        self._help(tx, top, W - 12 * s, top + 14 * s, "role")
        self._help(W - 64 * s, top, W - 8 * s, top + 14 * s, "since")
        who = v["who"]
        wkey = v.get("key") or who
        wcol = self.role_color(wkey)
        wname = df.actor_label(wkey)
        role_text = ("EARLIER TASK" if df.frozen else "ANOTHER SESSION: " + wname.upper()) \
            if past else wname.upper()
        self._chip(c, tx, top + 7 * s, role_text, HIST_COLOR if past else wcol, self.font(9 * s, True), s)
        since = ago(now - v["since"]) if v.get("since") else ""
        if since and kind not in ("idle",) and self.shown("timers"):
            slow = kind not in ("wait", "done", "blocked", "quiet") and now - v["since"] > STUCK_AFTER
            c.create_text(W - 12 * s, top + 7 * s, anchor="e", text=since, fill=KIND_COLORS["wait"] if slow else FAINT,
                          font=self.font(10 * s))
        f_big = self.font(16 * s, True)
        lines = self.wrap2(v["what"], f_big, tw)
        step = 20 * s
        whole = " ".join(str(v["what"] or "").split())
        if getattr(self, "fit_all", False) and " ".join(lines) != whole:
            # 7.9: "Fit the text": the headline smaller until it fits on its two lines
            for size in range(int(16 * s) - 1, max(7, int(16 * s * self.FIT_LEAST)) - 1, -1):
                f_big, step = self.font(size, True), max(9 * s, 20 * s * size / (16.0 * s))
                lines = self.wrap2(v["what"], f_big, tw)
                if " ".join(lines) == whole:
                    break
        y = top + 19 * s
        self._help(tx, y, W - 12 * s, y + step * min(2, len(lines)), "what")
        for ln in lines[:2]:
            c.create_text(tx, y + step / 2 - 1 * s, anchor="w", text=ln, fill=TEXT, font=f_big)
            y += step
        low = H - 3 * s if isz < 64 * s else H + 99 * s         # 7.1: in a low window, where a line would be cut
        if v["sub"] and len(lines) < 2 and y + 13 * s <= low:
            f_sub = self.font(11 * s * self._fit_k(tw, [(v["sub"], 11 * s, False)])[0])
            c.create_text(tx, y + 7 * s, anchor="w", text=self.fit(v["sub"], f_sub, tw), fill=DIM, font=f_sub)
            self._help(tx, y, W - 12 * s, y + 15 * s, "sub")
            y += 16 * s
        if v["why"] and min(y + 8 * s, top + 70 * s) + 6 * s <= low:
            wtext = v["why"] if v["why"].startswith("for: ") else "why: " + v["why"]
            f_wy = self.font(11 * s * self._fit_k(tw, [(wtext, 11 * s, False)])[0])     # 7.9: "Fit the text"
            c.create_text(tx, min(y + 8 * s, top + 70 * s), anchor="w", text=self.fit(wtext, f_wy, tw),
                          fill=mix(col, TEXT, 0.15) if not alert else TEXT, font=f_wy)
            wy = min(y + 8 * s, top + 70 * s)
            self._help(tx, wy - 8 * s, W - 12 * s, wy + 8 * s, "why")
        rule_y = top + isz + 12 * s
        if H - rule_y < 34 * s:
            self._grip(W, H, s)
            return
        # the rule under the headline; while an agent works a light runs along it
        _line(c, 12 * s, rule_y, W - 12 * s, rule_y, fill=LINE, width=max(1, s))
        if moves and kind not in ("wait", "blocked"):
            def sweep(cc, tt, ry=rule_y):
                u = (tt * 0.42) % 1.0
                span = (W - 24 * s)
                head = 12 * s + span * ease(min(1.0, u * 1.3))
                tail = 12 * s + span * ease(max(0.0, u * 1.3 - 0.35))
                if head - tail > 2:
                    _line(cc, tail, ry, head, ry, fill=mix(col, BG, 0.45), width=max(2, 2.4 * s),
                                   capstyle="round")
                    mid = tail + (head - tail) * 0.6
                    _line(cc, mid, ry, head, ry, fill=col, width=max(2, 2.4 * s), capstyle="round")
            self.moving(c, sweep)
        y = rule_y + 6 * s
        row_h = 17 * s
        # the editor's state, one row of chips
        if self.shown("status") and not past and not rp and self._status_row(12 * s, y, W - 24 * s, s, t):
            self._help(12 * s, y, W - 12 * s, y + 18 * s, "status")
            y += 21 * s         # the editor's state is of now, not of an earlier task
        room = H - y - 6 * s
        folded = getattr(self, "folded", set())
        # 7.5 + 10.43: any folded dockable section collapses to a strip at the bottom; its room goes to open sections
        shut = [k for k in ("steps", "team", "files") if self.shown(k) and k in folded]
        strip_h = 26 * s if shut and room >= 60 * s else 0
        if not strip_h:
            shut = []
        room -= strip_h
        visible = set()
        if self.shown("steps") and "steps" not in shut:
            visible.add("steps")
        if self.shown("team") and "team" not in shut:
            visible.add("team")
        if (self.shown("files") or self.shown("results")) and "files" not in shut:
            visible.add("files")
        # the agent's own step list (7.5: with a link to the plan's preview of what will change, when it sent one)
        plan = self.df.plan if self.shown("plan") else []
        planned = self.planned_count() if self.shown("plan") else None
        plan_opts = self.df.active_plan_options() if (self.shown("plan") and hasattr(self.df, "active_plan_options")) else []
        opt_h = 22 * s if (len(plan_opts) >= 2 and "plan" not in folded and room >= 44 * s) else 0
        plan_rows = 0
        if plan and "plan" not in folded:
            most = (room - 21 * s - opt_h) // row_h
            if visible:
                most = min(most, max(1, (room * 0.42 - 21 * s - opt_h) // row_h))
            plan_rows = int(max(0, min(len(plan), 5, most)))
        # 7.98: a list with no room for a row (a short window) keeps its heading, "3 of 7 done", and the whole list
        # under the pointer; until 7.97 the whole box went away unless it was folded
        head_only = not plan_rows and (bool(plan) or planned is not None or len(plan_opts) >= 2)
        if plan_rows or (head_only and room >= 24 * s):
            self._plan(12 * s, y, W - 24 * s, plan_rows, row_h, s, t, opt_h=opt_h)
            used = 21 * s + opt_h + (plan_rows * row_h + 6 * s if plan_rows else 2 * s)
            y += used
            room -= used
        dock_h = max(0.0, H - 8 * s - strip_h - y)
        self.panel_boxes = {}
        self.splitters = {}
        if visible and dock_h >= 24 * s:
            only_results = ("files" in visible and "team" not in visible and not self.shown("files") and
                            self.shown("results"))
            if only_results:
                want_bot = (2 + min(2, len(self._failed_names()))) * 15 * s + 18 * s
            else:
                want_bot = max(70 * s, min(136 * s, dock_h - 34 * s))
            default_v = max(0.22, min(0.82, 1.0 - (want_bot + 8 * s) / max(1.0, dock_h)))
            pruned = layout_prune(self.get_layout(), visible)
            boxes, splitters = layout_solve(pruned, 8 * s, y, W - 16 * s, dock_h, 8 * s, default_v_ratio=default_v)
            self.panel_boxes = boxes
            self.splitters = dict((sp["path"], sp) for sp in splitters)
            for key in ("steps", "team", "files"):
                if key not in boxes:
                    continue
                bx0, by0, bx1, by1 = boxes[key]
                bw, bh = max(1.0, bx1 - bx0), max(1.0, by1 - by0)
                if key == "steps":
                    self._actions(bx0, by0, bx1, by1, s, t, v, now, col, past, plan_rows)
                elif key == "team":
                    self._card(c, bx0, by0, bx1, by1, 8 * s)
                    self._team(bx0 + 8 * s, by0 + 5 * s, max(10 * s, bw - 16 * s), max(10 * s, bh - 10 * s), s, t, v)
                else:
                    self._card(c, bx0, by0, bx1, by1, 8 * s)
                    self._files(bx0 + 8 * s, by0 + 5 * s, max(10 * s, bw - 16 * s), max(10 * s, bh - 10 * s), s, t, now)
            if "steps" not in boxes:
                self.bars.pop("steps", None)
            self._draw_splitters(splitters, s)
            if getattr(self, "dock_drag", None):
                self._draw_dock_overlay(s)
        else:
            self.bars.pop("steps", None)
        if shut:
            self._folded_strip(W, H, s, v, shut, col, past)
        self._grip(W, H, s)

    def _actions(self, x0, y0, x1, y1, s, t, v, now, col, past, plan_rows):
        """Draw the Actions panel filling the given (x0, y0, x1, y1) box."""
        c = self.bc
        df = self.df
        kind = v["kind"]
        row_h = 17 * s
        self._card(c, x0, y0, x1, y1, 8 * s)
        self._section(x0 + 8 * s, y0 + 5 * s, "ACTIONS", s, col if not past else HIST_COLOR, key="steps",
                      drag_end=x1 - 8 * s)
        head_key = v.get("key") or v["who"]
        others = df.others_at_work(head_key) if kind != "quiet" else []
        yy = y0 + 23 * s
        n = int(max(0, (y1 - yy - 4 * s) // row_h))
        f_name, f_row, f_why, f_time = self.font(10 * s, True), self.font(10 * s), self.ifont(10 * s), self.font(9 * s)
        pad_r = 14 * s

        def row(ry, rwho, rkind, rwhat, rwhy, when, key, pulse=False, same_why=False, rkey=None):
            """One row: the kind's sign, who, what, and the why right after it."""
            if self.lit(key):
                rrect(c, x0 + 3 * s, ry + 1, x1 - 10 * s, ry + row_h - 1, 5 * s, fill=CARD_HI, outline="")
            self.hover_rects.append((x0 + 2 * s, ry, x1 - 12 * s, ry + row_h, key))
            scol = KIND_COLORS.get(rkind, DIM)
            disp_key = rkey or rwho
            rcol = self.role_color(disp_key)
            ix = x0 + 6 * s
            if pulse:
                def beat(cc, tt, ry=ry, rcol=rcol, cx=ix + 7 * s):
                    k = wave(tt, 5)
                    g = 3.5 * s * (1.0 + 0.7 * k)
                    _oval(cc, cx - g, ry + row_h / 2 - g, cx + g, ry + row_h / 2 + g,
                          outline=mix(rcol, CARD, 0.35 + 0.55 * k), width=max(1, s))
                _oval(c, ix + 4 * s, ry + row_h / 2 - 3 * s, ix + 10 * s, ry + row_h / 2 + 3 * s,
                      fill=rcol, outline="")
                self.moving(c, beat)
            elif not self._small_sign(c, rkind, ix, ry + 1 * s, row_h - 2 * s):
                mini_icon(c, rkind, ix, ry + 1 * s, row_h - 2 * s, scol)
            name = df.actor_label(disp_key)
            nx = ix + 20 * s
            c.create_text(nx, ry + row_h / 2, anchor="w", text=name, fill=rcol, font=f_name)
            x = nx + 6 * s + f_name.measure(name)
            keep = max(36 * s, f_time.measure(when) + 18 * s) if when else 14 * s
            room_w = max(12 * s, x1 - pad_r - keep - x)
            full_why = " ".join(str(rwhy).split()) if rwhy else ""
            why = (SAME_WHY if same_why else "why: " + full_why) if full_why else ""
            rf, wf = f_row, f_why
            k, fits = self._fit_k(room_w, [(rwhat or "", 10 * s, False), (why, 10 * s, True)], 9 * s)
            if k < 1.0:
                rf, wf = self.font(10 * s * k), self.ifont(10 * s * k)
            if why and (room_w > 90 * s or (k < 1.0 and fits)):
                own = rf.measure(" ".join(str(rwhat or "").split()))
                share = max(room_w * 0.45, room_w - wf.measure(why) - 14 * s)
                what_text = self.fit(rwhat, rf, min(own, share))
                c.create_text(x, ry + row_h / 2, anchor="w", text=what_text, fill=TEXT, font=rf)
                wx = x + rf.measure(what_text) + 9 * s
                c.create_text(wx, ry + row_h / 2, anchor="w", fill=mix(scol, DIM, 0.5), font=wf,
                              text=self.fit(why, wf, max(10 * s, x + room_w - wx)))
            else:
                c.create_text(x, ry + row_h / 2, anchor="w", text=self.fit(rwhat, rf, room_w), fill=TEXT,
                              font=rf)
            if same_why and full_why:
                # 10.46: hovering a ▲ row shows the full shared reason without scrolling back up
                self.tips.append((x0 + 2 * s, ry, x1 - 12 * s, ry + row_h, key, "why: " + full_why))
            if when and x1 - x0 > 120 * s:
                c.create_text(x1 - pad_r, ry + row_h / 2, anchor="e", fill=FAINT, font=f_time, text=when)

        rem = n
        for okey, line in others[:max(0, rem - 1) if rem > 1 else rem]:
            owho = line.get("who") or df.base_role(okey)
            row(yy, owho, line.get("kind", "think"), line["what"], line.get("why"),
                ago(now - line["ts"]) if self.shown("timers") else "", ("at work", okey, line["what"]),
                pulse=not getattr(self, "_wait_settled", False), rkey=okey)
            yy += row_h
            rem -= 1
        above = set((k, line["what"]) for k, line in others)
        in_headline = bool(df.current and df.steps and not past and kind not in ("done", "idle", "quiet") and
                           df.steps[-1][3] in (v["what"], v["sub"]))
        pairs = list(zip(df.steps, df.step_key_list()))
        if in_headline:
            pairs = pairs[:-1]
        acts = [(st, sk) for st, sk in pairs if (sk, st[3]) not in above and (st[1], st[3]) not in above]
        off = self.scrolled("steps", (df.task_started, past), len(acts), rem) if rem else 0
        steps = acts[max(0, len(acts) - rem - off):len(acts) - off] if rem else []
        if n:
            c.create_text(x1 - 10 * s, y0 + 12 * s, anchor="e", fill=DIM, font=self.font(9 * s),
                          text=("%d" % len(acts)) if len(acts) <= rem else
                          "%d–%d of %d" % (off + 1, off + len(steps), len(acts)))
        if rem and not steps and not others and not plan_rows:
            c.create_text(x0 + 10 * s, yy + row_h / 2, anchor="w",
                          text=self.fit("Every action of the task shows up here.", self.font(10 * s),
                                        max(20 * s, x1 - x0 - 20 * s)),
                          fill=FAINT, font=self.font(10 * s))
        box_top = yy
        self._help(x0, y0, x1, y1, "actions")
        shown_rows = list(reversed(steps))
        for i, ((ts, swho, skind, swhat, swhy), skey) in enumerate(shown_rows):
            when = (stamp(ts, now) if past else ago(now - ts)) if self.shown("timers") else ""
            above_why = shown_rows[i - 1][0][4] if i > 0 else ""
            row(yy, swho, skind, swhat, swhy, when, ("step", ts, skey, swhat),
                same_why=bool(swhy) and i > 0 and " ".join(str(swhy).split()) == " ".join(str(above_why or "").split()),
                rkey=skey)
            yy += row_h
        if rem:
            self._bar("steps", x1 - 5 * s, box_top, box_top + rem * row_h, len(acts), rem, off, s)
        else:
            self.bars.pop("steps", None)

    def _draw_splitters(self, splitters, s):
        """Register hit zones and draw subtle resize handles on borders between docked sections."""
        c = self.bc
        active_path = (getattr(self, "drag_split", None) or (None, None))[0]
        for sp in splitters:
            path = sp["path"]
            x0, y0, x1, y1 = sp["x0"], sp["y0"], sp["x1"], sp["y1"]
            hx0, hy0, hx1, hy1 = x0 - 2 * s, y0 - 2 * s, x1 + 2 * s, y1 + 2 * s
            self.zones.append((hx0, hy0, hx1, hy1, "split:" + path))
            self.hover_rects.append((hx0, hy0, hx1, hy1, ("split", path)))
            dragging = (active_path == path)
            lit = dragging or self.lit(("split", path))
            col = ACCENT if dragging else (DIM if lit else mix(LINE, BG, 0.35))
            if sp["orient"] == "h":
                mx = (x0 + x1) / 2.0
                my = (y0 + y1) / 2.0
                half = min(22 * s, max(8 * s, (y1 - y0) * 0.22))
                _line(c, mx, my - half, mx, my + half, fill=col, width=max(2, (3 if lit else 2) * s), capstyle="round")
            else:
                mx = (x0 + x1) / 2.0
                my = (y0 + y1) / 2.0
                half = min(26 * s, max(10 * s, (x1 - x0) * 0.14))
                _line(c, mx - half, my, mx + half, my, fill=col, width=max(2, (3 if lit else 2) * s), capstyle="round")

    def _draw_dock_overlay(self, s):
        """Draw the drop target highlight and floating label while dragging a section."""
        c = self.bc
        src = getattr(self, "dock_drag", None)
        if not src:
            return
        src_name = LAYOUT_NAMES.get(src, src).upper()
        target = getattr(self, "dock_target", None)
        if target:
            dst, side, (rx0, ry0, rx1, ry1) = target
            rrect(c, rx0 + 1 * s, ry0 + 1 * s, rx1 - 1 * s, ry1 - 1 * s, 8 * s,
                  fill=mix(ACCENT, BG, 0.80), outline=ACCENT, width=max(2, 2 * s))
            dst_name = LAYOUT_NAMES.get(dst, dst).upper()
            verb = ("Swap %s \u2194 %s" % (src_name, dst_name)) if side == "center" else \
                ("Dock %s %s of %s" % (src_name, side, dst_name))
            f = self.font(10 * s, True)
            tw = f.measure(verb) + 16 * s
            cx, cy = (rx0 + rx1) / 2.0, (ry0 + ry1) / 2.0
            rrect(c, cx - tw / 2.0, cy - 11 * s, cx + tw / 2.0, cy + 11 * s, 6 * s,
                  fill=PANEL, outline=ACCENT, width=max(1, s))
            c.create_text(cx, cy, anchor="center", text=verb, fill=TEXT, font=f)
        pos = getattr(self, "dock_pos", None)
        if pos:
            px, py = pos
            f = self.font(9 * s, True)
            tw = f.measure(src_name) + 16 * s
            rrect(c, px - tw / 2.0, py - 10 * s, px + tw / 2.0, py + 10 * s, 5 * s,
                  fill=CARD_HI, outline=ACCENT, width=max(1, s))
            c.create_text(px, py, anchor="center", text=src_name, fill=TEXT, font=f)

    def _folded_strip(self, W, H, s, v, shut, col=DIM, past=False):
        """7.5 + 10.43: the boxes the owner folded, as one strip at the very bottom: each its heading (a click opens
        it again) and, at the right, the words its heading carries when open."""
        c = self.bc
        y0, y1 = H - 8 * s - 20 * s, H - 8 * s
        if shut == ["team", "files"]:
            mid = W * 0.57
            parts = [("team", 8 * s, mid - 4 * s), ("files", mid + 4 * s, W - 8 * s)]
        elif len(shut) == 1:
            parts = [(shut[0], 8 * s, W - 8 * s)]
        else:
            gap = 8 * s
            each = (W - 16 * s - gap * (len(shut) - 1)) / float(len(shut))
            parts = [(k, 8 * s + i * (each + gap), 8 * s + i * (each + gap) + each) for i, k in enumerate(shut)]
        f = self.font(9 * s)
        for key, x0, x1 in parts:
            self._card(c, x0, y0, x1, y1, 7 * s)
            hx, hy = x0 + 8 * s, y0 + 3 * s
            if key == "steps":
                label = "ACTIONS"
                self._section(hx, hy, label, s, col if not past else HIST_COLOR, key="steps")
                words = "%d" % len(self.df.steps)
            elif key == "team":
                label = "TEAM"
                self._section(hx, hy, label, s, KIND_COLORS["delegate"], key="team")
                active = set() if v["kind"] in ("quiet", "idle", "done") else set(self.df.active)
                wkey = v.get("key") or v["who"]
                if v["who"] != DIRECTOR and v["kind"] not in ("idle", "done", "quiet"):
                    active.add(wkey)
                words = ", ".join(self.df.actor_label(n) for n in sorted(active, key=lambda k: self.df.actor_label(k).lower())) + " at work" if active else ""
            else:
                label = "FILES"
                self._section(hx, hy, label, s, KIND_COLORS["edit"], key="files")
                files = self.df.files
                edited = sum(1 for fi in files.values() if fi["edit"])
                words = ("%d changed · %d read" % (edited, len(files) - edited)) if files else ""
                if self.shown("results"):
                    said = [ch[4] for ch in self._results() if ch[1] != FAINT]
                    words = " · ".join([w for w in [words] + said if w])
            left = hx + 2.6 * s * 2 + 16 * s + self.font(9 * s, True).measure(label)
            if words and x1 - 10 * s - left > 18 * s:
                c.create_text(x1 - 10 * s, hy + 7 * s, anchor="e", fill=DIM, font=f,
                              text=self.fit(words, f, x1 - 10 * s - left))

    def _status_row(self, x, y, w, s, t):
        """The editor's state as chips: is it running, is the link to it up, is there a crash nobody looked at.
        Returns False (and draws nothing) for a project that has no editor of its own, or before the first answer."""
        st = self.status
        if not isinstance(st, dict) or not st.get("editor"):
            return False
        c = self.bc
        f = self.font(10 * s)
        cy = y + 8 * s
        green, amber, red = KIND_COLORS["test"], KIND_COLORS["wait"], KIND_COLORS["blocked"]
        running = st.get("editor") == "running"
        items = [("Editor running" if running else "Editor closed", green if running else FAINT)]
        link = st.get("link")
        if link == "connected":
            items.append(("Link connected", green))
        elif link == "not connected":
            items.append(("Link not connected", amber if running else FAINT))
        try:
            crashes = int(st.get("crashes") or 0)
        except (TypeError, ValueError):
            crashes = 0
        if crashes:
            items.append(("%d new crash%s" % (crashes, "" if crashes == 1 else "es"), red))
        px = x
        for text, col in items:
            wch = f.measure(text) + 24 * s
            if px + wch > x + w:
                break
            shown_col = col if col != FAINT else DIM
            pill(c, px, cy - 8 * s, px + wch, cy + 8 * s, fill=mix(col, BG, 0.86) if col != FAINT else CARD,
                 outline="")
            dx = px + 9 * s
            if col == red and not getattr(self, "_resting_draw", False):
                self.moving(c, lambda cc, tt, dx=dx, col=col: _oval(cc,
                    dx - 3 * s, cy - 3 * s, dx + 3 * s, cy + 3 * s, fill=mix(col, BG, 0.75 * (1 - wave(tt, 6))),
                    outline=col))
            else:
                _oval(c, dx - 3 * s, cy - 3 * s, dx + 3 * s, cy + 3 * s, fill=col, outline="")
            c.create_text(px + 16 * s, cy, anchor="w", text=text, fill=shown_col, font=f)
            px += wch + 6 * s
        return True

    def _plan(self, x, y, w, rows, row_h, s, t, opt_h=0):
        """The agent's own step list as a checklist: a count and its bar, optional multi-plan option tabs, then the
        steps around the one in work."""
        c = self.bc
        plan = self.df.plan
        done = self.df.plan_done()
        opts = self.df.active_plan_options() if hasattr(self.df, "active_plan_options") else []
        multi = len(opts) >= 2
        sel_opt = max(0, min(len(opts) - 1, int(getattr(self.df, "plan_opt_sel", 0)))) if multi else 0
        self._help(x - 4 * s, y - 2 * s, x + w + 4 * s, y + 21 * s + opt_h + rows * row_h + 4 * s, "plan")
        green = KIND_COLORS["test"]
        self._section(x, y, "PLAN", s, green, key="plan")
        f9 = self.font(9 * s)
        right = x + w
        if multi:
            words = "%d options" % len(opts)
            c.create_text(right, y + 7 * s, anchor="e", text=words, fill=ACCENT, font=f9)
            right -= f9.measure(words) + 12 * s
        elif plan:
            words = "%d of %d done" % (done, len(plan))
            c.create_text(right, y + 7 * s, anchor="e", text=words, fill=green if done == len(plan) else DIM, font=f9)
            right -= f9.measure(words) + 12 * s
        planned = self.planned_count()
        if planned is not None:
            # 7.5: the plan's preview of what will change (the planned list): how many files, a click shows them
            words = ("%d file%s planned" % (planned, "" if planned == 1 else "s")) if planned else "Planned report"
            lit = self.lit("plist")
            x1 = right
            x0 = x1 - f9.measure(words) - 14 * s
            if lit:
                rrect(c, x0 - 4 * s, y - 1 * s, x1 + 4 * s, y + 15 * s, 4 * s, fill=CARD_HI, outline="")
            sheet = TEXT if lit else DIM
            rrect(c, x0, y + 2 * s, x0 + 8 * s, y + 12 * s, 1.6 * s, fill=mix(sheet, PANEL, 0.86), outline=sheet,
                  width=max(1, s))
            for k in (0.35, 0.62):
                _line(c, x0 + 2.2 * s, y + 2 * s + 10 * s * k, x0 + 5.8 * s, y + 2 * s + 10 * s * k, fill=sheet,
                      width=max(1, 0.8 * s))
            c.create_text(x1, y + 7 * s, anchor="e", text=words, fill=sheet, font=f9)
            self.zones.append((x0 - 4 * s, y - 2 * s, x1 + 4 * s, y + 16 * s, "plist"))
            self.hover_rects.append((x0 - 4 * s, y - 2 * s, x1 + 4 * s, y + 16 * s, "plist"))
            self.tips.append((x0 - 4 * s, y - 2 * s, x1 + 4 * s, y + 16 * s, "plist",
                              "The planned report: the files the plan will change. Click to see it."))
            right = x0 - 12 * s
        # the bar beside the heading
        bx0, bx1 = x + 48 * s, right
        if multi or not plan or (not rows and "plan" not in getattr(self, "folded", ())):
            bx1 = bx0                       # no steps (only the plan's preview) or choosing among options: no bar
        if bx1 - bx0 > 30 * s:
            bw = max(3, 4 * s)
            _line(c, bx0, y + 7 * s, bx1, y + 7 * s, fill=LINE, width=bw, capstyle="round")
            if done:
                _line(c, bx0, y + 7 * s, bx0 + (bx1 - bx0) * done / float(len(plan)), y + 7 * s,
                              fill=green, width=bw, capstyle="round")
        if multi and opt_h:
            # Clickable pill tabs for each plan option + Compare chip on the right.
            ty0, ty1 = y + 18 * s, y + 36 * s
            tcy = (ty0 + ty1) / 2.0
            f_tb, f_tn = self.font(9 * s, True), self.font(9 * s)
            cmp_lbl = "Compare"
            cmp_w = f_tn.measure(cmp_lbl) + 12 * s
            cmp_x0, cmp_x1 = x + w - cmp_w, x + w
            cmp_lit = self.lit(("planopt", "cmp"))
            rrect(c, cmp_x0, ty0, cmp_x1, ty1, 5 * s, fill=CARD_HI if cmp_lit else CARD,
                  outline=ACCENT if cmp_lit else LINE, width=max(1, s))
            c.create_text((cmp_x0 + cmp_x1) / 2.0, tcy, text=cmp_lbl, fill=TEXT if cmp_lit else DIM, font=f_tn)
            self.zones.append((cmp_x0, ty0 - 1 * s, cmp_x1, ty1 + 1 * s, "planopt:cmp"))
            self.hover_rects.append((cmp_x0, ty0 - 1 * s, cmp_x1, ty1 + 1 * s, ("planopt", "cmp")))
            self.tips.append((cmp_x0, ty0 - 1 * s, cmp_x1, ty1 + 1 * s, "planopt:cmp",
                              "Open all %d plan options side by side to compare them." % len(opts)))
            doc_opts = (self.list_doc.get("options") or []) if self.list_doc else []
            px = x - 2 * s
            max_x = cmp_x0 - 6 * s
            for i, opt in enumerate(opts):
                active = i == sel_opt
                lbl = opt["label"] + (" \u2605" if opt.get("recommended") else "")
                ft = f_tb if active else f_tn
                pw = ft.measure(lbl) + 12 * s
                rem = len(opts) - i
                reserve = (f_tn.measure("+%d" % rem) + 14 * s) if i < len(opts) - 1 else 0
                if px + pw + reserve > max_x and i > 0:
                    more_lbl = "+%d" % rem
                    mw = f_tn.measure(more_lbl) + 10 * s
                    if px + mw <= max_x + 2 * s:
                        rrect(c, px, ty0, px + mw, ty1, 5 * s, fill=CARD, outline=LINE, width=max(1, s))
                        c.create_text(px + mw / 2.0, tcy, text=more_lbl, fill=DIM, font=f_tn)
                        self.zones.append((px, ty0 - 1 * s, px + mw, ty1 + 1 * s, "planopt:cmp"))
                        self.hover_rects.append((px, ty0 - 1 * s, px + mw, ty1 + 1 * s, ("planopt", "cmp")))
                    break
                if px + pw > max_x:
                    pw = max(36 * s, max_x - px)
                    lbl = self.fit(lbl, ft, pw - 10 * s)
                lit = self.lit(("planopt", i))
                fill = mix(ACCENT, CARD, 0.72) if active else (CARD_HI if lit else CARD)
                out_col = ACCENT if active else (mix(LINE, TEXT, 0.18) if lit else LINE)
                fg = TEXT if (active or lit) else DIM
                rrect(c, px, ty0, px + pw, ty1, 5 * s, fill=fill, outline=out_col, width=max(1, s))
                c.create_text(px + pw / 2.0, tcy, text=lbl, fill=fg, font=ft)
                self.zones.append((px, ty0 - 1 * s, px + pw, ty1 + 1 * s, "planopt:%d" % i))
                self.hover_rects.append((px, ty0 - 1 * s, px + pw, ty1 + 1 * s, ("planopt", i)))
                n_st = len(opt.get("steps") or ())
                tip = opt.get("title") or opt["label"]
                if i < len(doc_opts):
                    nf = int(doc_opts[i].get("files_count") or 0)
                    tip += "\n%d step%s · %d file%s planned" % (n_st, "" if n_st == 1 else "s",
                                                               nf, "" if nf == 1 else "s")
                elif n_st:
                    tip += "\n%d step%s" % (n_st, "" if n_st == 1 else "s")
                self.tips.append((px, ty0 - 1 * s, px + pw, ty1 + 1 * s, "planopt:%d" % i, tip))
                px += pw + 4 * s
        if plan and rows < len(plan):
            # 7.98: some steps are not on view (folded, a short window, more than five): the whole list under the
            # pointer, on the heading and the rows
            marks = {"completed": "\u2713", "in_progress": "\u25b8"}
            whole = "\n".join("%s %s" % (marks.get(p["status"], "\u25cb"), p["text"]) for p in plan[:30])
            if len(plan) > 30:
                whole += "\n+%d more" % (len(plan) - 30)
            if rows:
                self.tips.append((x - 4 * s, y + 17 * s + opt_h, x + w, y + 21 * s + opt_h + rows * row_h,
                                  "planall", whole))
            else:                           # the heading alone: its click still opens or folds the box
                shut = "plan" in getattr(self, "folded", ())
                self.tips.append((x - 4 * s, y - 2 * s, right, y + 16 * s, "planall",
                                  ("Click to open this box.\n\n" if shut else "") + whole))
        if not rows:
            return                          # 7.5: folded, or only the plan's preview: the heading alone
        # which rows: start one before the first step that is not done, so the last finished one stays in view
        first_open = next((i for i, p in enumerate(plan) if p["status"] != "completed"), len(plan))
        start = max(0, min(first_open - 1, len(plan) - rows))
        yy = y + 19 * s + opt_h
        self._card(c, x - 4 * s, yy - 2 * s, x + w, yy + rows * row_h + 2 * s, 7 * s)
        f = self.font(10 * s)
        for i in range(start, min(len(plan), start + rows)):
            p = plan[i]
            cy = yy + row_h / 2
            b = 10 * s
            bx = x + 4 * s
            state = p["status"]
            last_row = i == start + rows - 1 and start + rows < len(plan)
            if state == "completed":
                rrect(c, bx, cy - b / 2, bx + b, cy + b / 2, 3 * s, fill=green, outline=green)
                _tick(c, bx, cy, b, CARD, max(1.4, 1.6 * s))
                col = DIM
            elif state == "in_progress":
                rrect(c, bx, cy - b / 2, bx + b, cy + b / 2, 3 * s, fill=mix(TEXT, CARD, 0.88), outline=TEXT,
                      width=max(1, s))
                if getattr(self, "_resting_draw", False):
                    _oval(c, bx + b / 2 - b * 0.22, cy - b * 0.22, bx + b / 2 + b * 0.22, cy + b * 0.22,
                          fill=TEXT, outline="")
                else:
                    self.moving(c, lambda cc, tt, bx=bx, cy=cy, b=b: _oval(cc,
                        bx + b / 2 - b * (0.18 + 0.1 * wave(tt, 5)), cy - b * (0.18 + 0.1 * wave(tt, 5)),
                        bx + b / 2 + b * (0.18 + 0.1 * wave(tt, 5)), cy + b * (0.18 + 0.1 * wave(tt, 5)),
                        fill=TEXT, outline=""))
                col = TEXT
            else:
                rrect(c, bx, cy - b / 2, bx + b, cy + b / 2, 3 * s, fill="", outline=FAINT, width=max(1, s))
                col = DIM
            more = "   +%d more" % (len(plan) - start - rows) if last_row else ""
            c.create_text(bx + b + 8 * s, cy, anchor="w", fill=col, font=f,
                          text=self.fit(p["text"], f, w - b - 18 * s - (f.measure(more) if more else 0)) + more)
            yy += row_h

    def _failed_names(self):
        """The names of the tests that failed in the last run ([] after a run that passed)."""
        te = self.df.tests
        return list(te.get("names") or []) if te and not te.get("ok", True) else []

    def _grip(self, W, H, s, canvas=None, dots=3, lit=False):
        """The resize grip: six dots in a triangle whose square corner sits in the window's lower right corner (7.5:
        it pointed the other way). 7.9: the bar view's, three dots on the top bar's canvas, lit under the pointer."""
        if getattr(self, "embedded", False):
            return                  # 9.0: a tab is sized with the app's window, not by a grip of its own
        k = 3.5 if dots == 3 else 3.0
        for i in range(dots):
            for j in range(i + 1):
                px, py = W - (5 if dots == 3 else 3.5) * s - j * k * s, H - (5 if dots == 3 else 3.5) * s - \
                    (dots - 1 - i) * k * s
                q = 0.9 * s
                _oval(canvas or self.bc, px - q, py - q, px + q, py + q, fill=DIM if lit else FAINT, outline="")

    def _team(self, x, y, w, h, s, t, v):
        """The Director on top, optional ephemeral/parallel helpers right below, and the static specialists below as
        round badges (7.5: without initials, the owner's wish; the names stand under them); whoever works glows,
        with work travelling along its line."""
        c = self.bc
        df = self.df
        f = self.font(9 * s)
        self._help(x - 8 * s, y - 5 * s, x + w + 12 * s, y + h + 9 * s, "team")
        self._section(x, y, "TEAM", s, KIND_COLORS["delegate"], key="team", drag_end=x + w)
        # nobody is lit while the window has no news (6.8): whoever ran when the agent was interrupted stopped too
        resting = v["kind"] in ("idle", "done", "quiet")
        active = set() if v["kind"] == "quiet" else set(df.active)
        wkey = v.get("key") or v["who"]
        if v["who"] != DIRECTOR and not resting:
            active.add(wkey)
        if active:
            names = [df.actor_label(n) for n in sorted(active, key=lambda k: df.actor_label(k).lower())]
            c.create_text(x + w, y + 7 * s, anchor="e", fill=DIM, font=f,
                          text=self.fit(", ".join(names) + " at work", f, w - 50 * s))
        director_on = not active and not resting
        dx, dy = x + w / 2, y + 26 * s
        r = 8 * s
        ephemeral = dict(getattr(df, "ephemeral", {}) or {})
        eph_keys = sorted(ephemeral.keys(), key=lambda k: (
            0 if k in active else 1,
            ephemeral[k].get("started", 0.0) if k in active else -(ephemeral[k].get("stopped") or ephemeral[k].get("started", 0.0)),
            k))
        # Static roster: project's configured specialists (never ephemeral instance keys)
        roles = list(self.feed.roles)
        for who in sorted(df.worked):
            if who != DIRECTOR and who not in roles and who not in ephemeral:
                roles.append(who)
        n = len(roles)
        top = y + 44 * s

        # 10.46: when ad-hoc or parallel ephemeral helpers exist, place them in a compact row directly below Director
        # (above the static specialists) so comets travel straight from Director without crossing static nodes.
        eph_spots, eph_hidden, eph_more_at, eph_er, eph_fs = {}, [], None, 6.0 * s, 8 * s
        eph_cell_w = w
        if eph_keys:
            eph_top = y + 39 * s
            avail_all = max(16 * s, y + h - eph_top)
            tight = bool(n) and avail_all < 56 * s
            eph_er = (4.5 if tight else 5.8) * s
            eph_fs = (7.5 if tight else 8.0) * s
            eph_need = (2 * eph_er + (12 if tight else 14) * s)
            eph_need = min(eph_need, avail_all - (18 * s if n and avail_all > 34 * s else 0))
            min_cw = (40 if len(eph_keys) <= 4 else 32) * s
            eph_fit = max(1, int(w // min_cw))
            if len(eph_keys) > eph_fit:
                keep_e = max(1, eph_fit - 1)
                eph_shown, eph_hidden = eph_keys[:keep_e], eph_keys[keep_e:]
                eph_slots = eph_shown + [None]
            else:
                eph_slots = list(eph_keys)
            eph_cell_w = w / float(max(1, len(eph_slots)))
            epy = eph_top + eph_er + 2 * s
            for i, ek in enumerate(eph_slots):
                epx = x + w * (i + 0.5) / float(len(eph_slots))
                if ek is None:
                    eph_more_at = (epx, epy)
                else:
                    eph_spots[ek] = (epx, epy)
            if n and eph_top + eph_need + 4 * s < y + h - 8 * s:
                div_y = eph_top + eph_need + 1 * s
                _line(c, x + 6 * s, div_y, x + w - 6 * s, div_y, fill=mix(LINE, CARD, 0.35), width=max(1, 0.8 * s))
                top = div_y + 3 * s
            else:
                top = min(y + h, eph_top + eph_need + 2 * s)

        room = max(12 * s, y + h - top)
        # 7.95, the owner: "some of these sub-agents sometimes lose their labels". Rows with names were laid out
        # 26 pixels apart (at 100 percent), while a badge and the name under it need about 30: from a third row on
        # (more than ten in the team, which helpers the hooks saw join) the last row's names fell below the box and
        # were cut off, and names ran into the badges of the row below. A row is now as tall as a badge and its name
        # need (NAMED_ROWS: the usual size, then a smaller one); the rows that still do not fit are counted in the
        # last place ("+3 more", their names under the pointer), whoever works or worked first; only a box too low
        # for a single row of names shows dots without names. Every badge says under the pointer who it is.
        named, hidden, fs, more = False, [], 9 * s, None
        layouts = [(r * 0.95, 9 * s, 40 * s, 2 * r * 0.95 + 14 * s), (6 * s, 8 * s, 34 * s, 24 * s)]
        for rr, fs, cell_w, need in layouts:
            per_row = max(1, min(n, max(1, int(w // cell_w)))) if n else 1
            rows_n = -(-n // per_row) if n else 0
            if not rows_n or rows_n * need <= room + 0.5 * s:
                named = True
                break
        if not named and int((room + 0.5 * s) // need) >= 1:
            # the smaller size, as many rows as fit; the last place counts the rest
            fit_rows = int((room + 0.5 * s) // need)
            keep = max(1, per_row * fit_rows - 1)
            roles.sort(key=lambda who: (who not in active, who not in df.worked))   # stable: else the team's order
            roles, hidden = roles[:keep], roles[keep:]
            more = "+%d more" % len(hidden)
            rows_n, named = fit_rows, True
        if named:
            row_h = max(need, min(34 * s, room / rows_n)) if rows_n else room
        else:
            per_row = max(1, int(w // (16 * s)))
            rows_n = -(-n // per_row) if n else 0
            row_h = max(11 * s, min(18 * s, room / rows_n)) if rows_n else room
            fit_rows = max(1, int(room // row_h))
            if rows_n > fit_rows:
                keep = max(1, per_row * fit_rows - 2)
                # whoever works or worked stays in the picture
                roles.sort(key=lambda who: (who not in active, who not in df.worked))
                roles, hidden = roles[:keep], roles[keep:]
                rows_n = fit_rows
            rr = max(2.5 * s, min(r * 0.62, row_h * 0.3))
        slots = roles + ([None] if more else [])        # None: the place that counts the rest
        per_row = -(-len(slots) // rows_n) if rows_n else 1          # even rows: 9 are 5 and 4
        rows = [slots[i:i + per_row] for i in range(0, len(slots), per_row)]
        spots, more_at = {}, None
        for ri, row in enumerate(rows):
            for i, who in enumerate(row):
                if named and rows_n == 1 and not eph_keys:
                    py = y + h * 0.72 - 8 * s
                else:
                    py = top + row_h * ri + rr + 2 * s
                if who is None:
                    more_at = (x + w * (i + 0.5) / len(row), py)
                else:
                    spots[who] = (x + w * (i + 0.5) / len(row), py)
        if hidden:
            names = [role_label(who) for who in hidden]
            tip = "Also in the team: " + ", ".join(names[:20]) + (" and %d more" % (len(names) - 20)
                                                                   if len(names) > 20 else "")
            if more_at:
                fm = self.font(fs)
                c.create_text(more_at[0], more_at[1], anchor="center", text=more, fill=DIM, font=fm)
                half = fm.measure(more) / 2.0 + 2 * s
                self.tips.append((more_at[0] - half, more_at[1] - 8 * s, more_at[0] + half, more_at[1] + 8 * s,
                                  ("team", "more"), tip))
            else:
                c.create_text(x + w, y + h - 4 * s, anchor="e", text="+%d more" % len(hidden), fill=FAINT, font=f)
                self.tips.append((x + w - 60 * s, y + h - 12 * s, x + w, y + h + 4 * s, ("team", "more"), tip))
        if eph_hidden and eph_more_at:
            enames = [df.actor_label(k) for k in eph_hidden]
            etip = "More helpers: " + ", ".join(enames[:20]) + (" and %d more" % (len(enames) - 20)
                                                                if len(enames) > 20 else "")
            fm = self.font(eph_fs)
            em_txt = "+%d more" % len(eph_hidden)
            c.create_text(eph_more_at[0], eph_more_at[1], anchor="center", text=em_txt, fill=DIM, font=fm)
            half = fm.measure(em_txt) / 2.0 + 2 * s
            self.tips.append((eph_more_at[0] - half, eph_more_at[1] - 7 * s, eph_more_at[0] + half,
                              eph_more_at[1] + 7 * s, ("team", "eph_more"), etip))

        def curve(px, py, rad):
            """The line from the Director down to a badge: one soft S (a cubic curve, drawn as a polyline)."""
            my = (dy + r + py - rad) / 2.0
            return [(dx, dy + r), (dx, my), (px, my), (px, py - rad)]

        def samples(pts, n=14):
            return [along(pts, i / float(n)) for i in range(n + 1)]

        def along(pts, u):
            """A point on the cubic curve with the control points pts."""
            p0, p1, p2, p3 = pts
            q = 1 - u
            return (q ** 3 * p0[0] + 3 * q * q * u * p1[0] + 3 * q * u * u * p2[0] + u ** 3 * p3[0],
                    q ** 3 * p0[1] + 3 * q * q * u * p1[1] + 3 * q * u * u * p2[1] + u ** 3 * p3[1])

        still = resting or getattr(self, "_wait_settled", False) or getattr(self, "_past_draw", False)

        def draw_link(px, py, rad, col, on):
            pts = curve(px, py, rad)
            _line(c, *_flat(samples(pts)), fill=mix(col, CARD, 0.25) if on else LINE,
                  width=max(1, (1.8 if on else 1) * s), capstyle="round", joinstyle="round")
            if on and not still:
                def comet(cc, tt, pts=pts, col=col):
                    u = (tt * 0.75) % 1.0
                    for k, (back, rad_c, mixk) in enumerate(((0.08, 2.6, 0.55), (0.04, 2.2, 0.3), (0.0, 2.0, 0.0))):
                        uu = max(0.0, u - back)
                        fade = math.sin(math.pi * uu)
                        qx, qy = along(pts, uu)
                        g = rad_c * s * (0.6 + 0.4 * fade)
                        _oval(cc, qx - g, qy - g, qx + g, qy + g, outline="",
                              fill=mix(mix(col, CARD, mixk), CARD, 1 - fade))
                self.moving(c, comet)

        for who, (px, py) in spots.items():
            draw_link(px, py, rr, self.role_color(who), who in active)
        for ek, (epx, epy) in eph_spots.items():
            draw_link(epx, epy, eph_er, self.role_color(ek), ek in active)
        # the Director
        if director_on and not still:
            self.moving(c, lambda cc, tt: _oval(cc,
                dx - r - (2 + 2.5 * wave(tt, 4)) * s, dy - r - (2 + 2.5 * wave(tt, 4)) * s,
                dx + r + (2 + 2.5 * wave(tt, 4)) * s, dy + r + (2 + 2.5 * wave(tt, 4)) * s,
                outline=mix(TEXT, CARD, 0.3 + 0.6 * wave(tt, 4)), width=max(1, s)))
        _oval(c, dx - r, dy - r, dx + r, dy + r, fill=TEXT if director_on else mix(TEXT, CARD, 0.82),
                      outline=TEXT, width=max(1, 1.4 * s))
        c.create_text(dx + r + 5 * s, dy, anchor="w", text="Director", fill=TEXT if director_on else DIM, font=f)
        # Ephemeral helper badges (double-ringed to distinguish ad-hoc/parallel helpers from static roles)
        fn_e = self.font(eph_fs)
        for ek, (epx, epy) in eph_spots.items():
            col = self.role_color(ek)
            on = ek in active
            if on and not still:
                self.moving(c, lambda cc, tt, px=epx, py=epy, col=col, er=eph_er: _oval(cc,
                    px - er - (2.4 + 2.2 * wave(tt, 4)) * s, py - er - (2.4 + 2.2 * wave(tt, 4)) * s,
                    px + er + (2.4 + 2.2 * wave(tt, 4)) * s, py + er + (2.4 + 2.2 * wave(tt, 4)) * s,
                    outline=mix(col, CARD, 0.25 + 0.65 * wave(tt, 4)), width=max(1, 1.1 * s)))
            # Subtle outer halo ring marks an ephemeral/ad-hoc badge
            _oval(c, epx - eph_er - 1.8 * s, epy - eph_er - 1.8 * s,
                  epx + eph_er + 1.8 * s, epy + eph_er + 1.8 * s,
                  fill="", outline=mix(col, CARD, 0.45 if on else 0.72), width=max(1, 0.9 * s))
            _oval(c, epx - eph_er, epy - eph_er, epx + eph_er, epy + eph_er,
                  fill=col if on else mix(col, CARD, 0.78),
                  outline=col if on else mix(col, LINE, 0.4), width=max(1, 1.2 * s))
            lbl_y = epy + eph_er + 6.5 * s
            bottom = epy + eph_er + 2 * s
            if lbl_y + 4 * s <= y + h:
                c.create_text(epx, lbl_y, anchor="center",
                              text=self.fit(df.actor_short(ek), fn_e, max(16 * s, eph_cell_w - 3 * s)),
                              fill=col if on else DIM, font=fn_e)
                bottom = lbl_y + 5 * s
            lbl = df.actor_label(ek)
            base_lbl = role_label(df.base_role(ek))
            head = ("%s (%s)" % (lbl, base_lbl)) if base_lbl and base_lbl.lower() != lbl.lower() else lbl
            self.tips.append((epx - max(eph_er, 10 * s), epy - eph_er - 2 * s,
                              epx + max(eph_er, 10 * s), bottom, ("team", "eph", ek),
                              "%s: %s" % (head, "working now" if on else "finished this turn")))
        # Static specialist badges
        static_notes = getattr(df, "static_note", {}) or {}
        for who, (px, py) in spots.items():
            col = self.role_color(who)
            on, did = who in active, who in df.worked
            if on and not still:
                self.moving(c, lambda cc, tt, px=px, py=py, col=col: _oval(cc,
                    px - rr - (2 + 2.5 * wave(tt, 4)) * s, py - rr - (2 + 2.5 * wave(tt, 4)) * s,
                    px + rr + (2 + 2.5 * wave(tt, 4)) * s, py + rr + (2 + 2.5 * wave(tt, 4)) * s,
                    outline=mix(col, CARD, 0.25 + 0.65 * wave(tt, 4)), width=max(1, 1.2 * s)))
            _oval(c, px - rr, py - rr, px + rr, py + rr,
                          fill=col if on else (mix(col, CARD, 0.78) if did else CARD_HI),
                          outline=col if (on or did) else LINE, width=max(1, 1.3 * s))
            bottom = py + rr + 2 * s
            if named:
                cell = w / max(1, per_row)
                fn = self.font(fs)
                c.create_text(px, py + rr + (7 if fs > 8.5 * s else 6) * s, anchor="center",
                              text=self.fit(role_short(who), fn, cell - 2 * s), fill=col if on else (DIM if did else FAINT),
                              font=fn)
                bottom = py + rr + 13 * s
            # 7.95: under the pointer, who it is and what it did in this task (plus custom Role note if given)
            note = static_notes.get(who)
            base_name = role_label(who)
            head = ("%s (%s)" % (base_name, note)) if (note and note.lower() != base_name.lower()) else base_name
            self.tips.append((px - max(rr, 10 * s), py - rr - 2 * s, px + max(rr, 10 * s), bottom, ("team", who),
                              "%s: %s" % (head, "working now" if on else
                                          "worked on this task" if did else "not in this task yet")))

    def _files(self, x, y, w, h, s, t, now):
        """The files of this task as small squares per top folder (filled: changed, hollow: only read), and below
        them the last build and test results, with the names of the tests that failed. Each half only when its
        section is on."""
        self._help(x - 8 * s, y - 5 * s, x + w + 12 * s, y + h + 9 * s, "files")
        c = self.bc
        te = self.df.tests
        names = self._failed_names()
        # 7.4: the build and test chips side by side (as the editor's chips); where the box is too narrow for both,
        # shorter words ("12 passed"; the whole words show under the pointer), and only then one under the other
        f_chip = self.font(9 * s, True)
        chips = self._results()
        side = False
        for pick in ((0, 0), (0, 1), (1, 1)):
            texts = [chips[i][3 + k] for i, k in enumerate(pick)]
            if sum(self._chip_w(tx, f_chip, s, chips[i][2]) for i, tx in enumerate(texts)) + 6 * s <= w:
                side = True
                break
        if not side:
            texts = [chips[0][3], chips[1][3]]
        chip_lines = 1 if side else 2
        result_lines = (chip_lines + min(2, len(names))) if self.shown("results") else 0
        results_h = result_lines * 15 * s + (4 * s if result_lines else 0)
        if self.shown("files"):
            files = self.df.files
            edited = sum(1 for f in files.values() if f["edit"])
            self._section(x, y, "FILES", s, KIND_COLORS["edit"], key="files", drag_end=x + w)
            c.create_text(x + w, y + 7 * s, anchor="e", fill=DIM, font=self.font(9 * s),
                          text=("%d changed · %d read" % (edited, len(files) - edited)) if files else "none yet")
            groups = {}
            for path, f in files.items():
                top = path.split("/", 1)[0] if "/" in path else "(project)"
                groups.setdefault(top, []).append((path, f))
            yy = y + 20 * s
            sq = 9 * s
            room = h - 20 * s - results_h
            order = sorted(groups, key=lambda g: (-sum(1 for _p, f in groups[g] if f["edit"]), g))
            for top in order[:max(0, int(room // (15 * s)))]:
                c.create_text(x, yy + sq / 2, anchor="w", text=self.fit(top, self.font(9 * s), 54 * s), fill=DIM,
                              font=self.font(9 * s))
                px = x + 60 * s
                items = sorted(groups[top], key=lambda it: (-it[1]["edit"], it[0]))
                fits = int(max(1, (w - 60 * s - 16 * s) // (sq + 3 * s)))
                for path, f in items[:fits]:
                    col = self.role_color(f["who"]) if f["who"] != DIRECTOR else \
                        KIND_COLORS["edit" if f["edit"] else "read"]
                    if f["edit"]:
                        rrect(c, px, yy, px + sq, yy + sq, 2.2 * s, fill=col, outline="")
                    else:
                        rrect(c, px, yy, px + sq, yy + sq, 2.2 * s, fill=mix(col, CARD, 0.85), outline=col,
                              width=max(1, s))
                    if now - f["ts"] < 2.5 and not getattr(self, "_resting_draw", False):
                        # a file that was just touched flashes
                        self.moving(c, lambda cc, tt, px=px, yy=yy: rrect(
                            cc, px - 1.5 * s, yy - 1.5 * s, px + sq + 1.5 * s, yy + sq + 1.5 * s, 3 * s, fill="",
                            outline=mix(TEXT, CARD, wave(tt, 9)), width=max(1, s)))
                    # 7.1: the square's tooltip says which file it is (the squares touch: no gap without one)
                    self.tips.append((px - 1.5 * s, yy - 3 * s, px + sq + 1.5 * s, yy + sq + 3 * s, ("file", path),
                                      file_tip(path, f)))
                    if f["edit"]:       # 9.8: a click opens what changed in it, and why
                        self.zones.append((px - 1.5 * s, yy - 3 * s, px + sq + 1.5 * s, yy + sq + 3 * s,
                                           "file:" + path))
                    px += sq + 3 * s
                if len(items) > fits:
                    c.create_text(px, yy + sq / 2, anchor="w", text="+%d" % (len(items) - fits), fill=FAINT,
                                  font=self.font(8 * s))
                    rest = [path for path, _f in items[fits:]]
                    self.tips.append((px - 1.5 * s, yy - 3 * s, x + w, yy + sq + 3 * s, ("files", top),
                                      "\n".join(rest[:12] + (["and %d more" % (len(rest) - 12)]
                                                             if len(rest) > 12 else []))))
                yy += 15 * s
        if not result_lines:
            return
        # build and tests, as two chips
        by = y + h - result_lines * 15 * s
        right = self._badge(x, by, texts[0], chips[0][1], f_chip, s, chips[0][2])
        at = (right + 6 * s, by) if side else (x, by + 15 * s)
        end = self._badge(at[0], at[1], texts[1], chips[1][1], f_chip, s, chips[1][2])
        for (x0, y0, x1), chip, shown in zip(((x, by, right), (at[0], at[1], end)), chips, texts):
            if shown != chip[0]:
                self.tips.append((x0, y0, x1, y0 + 14 * s, ("result", chip[0]), chip[0]))
        # which tests failed: the first two by name, the rest counted
        small = self.font(9 * s)
        failed = max(len(names), int((te or {}).get("failed") or 0))
        for i, name in enumerate(names[:2]):
            more = "  +%d more" % (failed - 2) if i == 1 and failed > 2 else ""
            short_name = name.rsplit(".", 2)[-2] + "." + name.rsplit(".", 1)[-1] if name.count(".") >= 2 else name
            c.create_text(x + 6 * s, by + (15 * chip_lines + 15 * i) * s + 6 * s, anchor="w",
                          fill=KIND_COLORS["blocked"], font=small,
                          text=self.fit(short_name, small, w - 8 * s - small.measure(more)) + more)

    def _results(self):
        """The last build's and the last tests' chips: [(text, colour, sign, words, short words)] for each (FAINT:
        not run)."""
        b, te = self.df.build, self.df.tests
        if b:
            col = KIND_COLORS["test"] if b["ok"] else KIND_COLORS["blocked"]
            text = "Build OK" if b["ok"] else ("Build: %d error%s" % (b["errors"], "" if b["errors"] == 1 else "s")
                                               if b["errors"] else "Build failed")
            sign = "done" if b["ok"] else "blocked"
            short = "Build OK" if b["ok"] else "Build failed"
        else:
            col, text, sign, short = FAINT, "Build: not run", None, "No build"
        out = [(text, col, sign, text, short)]
        if te:
            ok = te.get("ok", not te["failed"])
            col = KIND_COLORS["test"] if ok else KIND_COLORS["blocked"]
            if ok:
                text = ("Tests: %d passed" % te["passed"]) if te["passed"] else "Tests passed"
                short = ("%d passed" % te["passed"]) if te["passed"] else "Passed"
            else:
                text = ("Tests: %d failed" % te["failed"]) if te["failed"] else "Tests failed"
                short = ("%d failed" % te["failed"]) if te["failed"] else "Failed"
            sign = "done" if ok else "blocked"
        else:
            col, text, sign, short = FAINT, "Tests: not run", None, "Not tested"
        return out + [(text, col, sign, text, short)]

    def _badge(self, x, y, text, col, font, s, sign=None):
        """A result as a chip (7.2): tinted, with a check or a cross; one that has not run is an outline. Returns
        its right edge."""
        return self._chip(self.bc, x, y + 7 * s, text, col if col != FAINT else DIM, font, s, glyph_kind=sign,
                          filled=col != FAINT)


# ------------------------------------------------------------------------------------------------ start
def single_instance(local_dir):
    """A lock that lives as long as this process: None when another overlay of this project runs already."""
    path = os.path.join(local_dir, LOCK)
    try:
        f = open(path, "a+")
    except OSError:
        return True         # cannot tell: run
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, IOError):
        f.close()
        return None
    return f


def main(argv=None):
    ap = argparse.ArgumentParser(description="UE AgentKit overlay window")
    ap.add_argument("--project", default=".", help="the project folder (the one that holds AgentKit/)")
    ap.add_argument("--demo", action="store_true", help="play a made-up task instead of reading the project")
    ap.add_argument("--at", type=float, default=None, help="with --demo: show the moment this many seconds in, still")
    ap.add_argument("--team", type=int, default=0, help="with --demo: this many more made-up specialists")
    ap.add_argument("--view", choices=["small", "full", "bar"], default=None)
    ap.add_argument("--size", default=None, help="WIDTHxHEIGHT")
    ap.add_argument("--framed", action="store_true", help="keep the normal window frame")
    ap.add_argument("--fade", action="store_true", help="start with \"fade under the cursor\" on")
    ap.add_argument("--minimized", action="store_true", help="start minimized to the taskbar")
    ap.add_argument("--scale", type=int, default=0, help="the window's size in percent (75 to 200)")
    ap.add_argument("--hide", default="", help="parts to switch off, with commas: " +
                    ", ".join(k for k, _label in SECTIONS))
    ap.add_argument("--fold", default="", help="boxes to fold to their heading, with commas (7.5): " +
                    ", ".join(FOLDS))
    ap.add_argument("--list", action="store_true", help="open the report too, when there is one")
    ap.add_argument("--tasks", action="store_true", help="open on the page that lists the tasks")
    ap.add_argument("--task", type=int, default=0, help="open on the Nth earlier task (1: the one before this)")
    ap.add_argument("--scroll", type=int, default=0, help="the box of actions, turned this many rows back")
    ap.add_argument("--check", action="store_true", help="only say whether this Python can show the window")
    a = ap.parse_args(argv)
    try:
        import tkinter as tk
        import tkinter.font as tkfont
    except Exception as exc:  # noqa: BLE001 - no tkinter in this Python
        sys.stderr.write("overlay: this Python has no tkinter (%s)\n" % exc)
        return 3
    if a.check:
        print("ok")
        return 0
    proj_abs = os.path.abspath(a.project)
    agentkit = os.path.join(proj_abs, "AgentKit")
    local = os.path.join(agentkit, ".local")
    # Linked git worktree: share main repo's AgentKit/.local (matching uak.py Project.local_dir).
    try:
        cur = os.path.realpath(proj_abs)
        for _ in range(40):
            dg = os.path.join(cur, ".git")
            if os.path.isdir(dg):
                break
            if os.path.isfile(dg):
                with open(dg, "r", encoding="utf-8", errors="replace") as _f:
                    _line = (_f.readline() or "").strip()
                if _line.lower().startswith("gitdir:"):
                    _gd = _line.split(":", 1)[1].strip()
                    if not os.path.isabs(_gd):
                        _gd = os.path.join(cur, _gd)
                    _gd = os.path.realpath(os.path.normpath(_gd))
                    _cm = os.path.join(_gd, "commondir")
                    _mg = ""
                    if os.path.isfile(_cm):
                        with open(_cm, "r", encoding="utf-8", errors="replace") as _cf:
                            _c = _cf.read().strip()
                        _mg = os.path.realpath(os.path.normpath(_c if os.path.isabs(_c) else os.path.join(_gd, _c)))
                    elif os.path.basename(os.path.dirname(_gd)).lower() == "worktrees":
                        _mg = os.path.dirname(os.path.dirname(_gd))
                    if _mg and os.path.isdir(_mg):
                        _mr = os.path.dirname(_mg)
                        _rel = os.path.relpath(os.path.realpath(proj_abs), cur)
                        _cand = os.path.normpath(os.path.join(_mr, _rel))
                        _mak = os.path.join(_cand, "AgentKit")
                        if os.path.isdir(_mak):
                            local = os.path.join(_mak, ".local")
                            if not os.path.isdir(agentkit):
                                agentkit = _mak
                break
            _p = os.path.dirname(cur)
            if _p == cur:
                break
            cur = _p
    except (OSError, IOError, ValueError):
        pass
    lock = True
    # a demo started in a project (`uak overlay --demo`) is that project's window too: one at a time, and
    # `uak overlay --stop` closes it
    in_project = os.path.isdir(agentkit) and a.at is None
    if not a.demo or in_project:
        if not os.path.isdir(agentkit):
            sys.stderr.write("overlay: no AgentKit folder in %s\n" % a.project)
            return 2
        try:
            os.makedirs(local, exist_ok=True)
        except OSError:
            pass
        lock = single_instance(local)
        if lock is None:
            return 0        # this project's overlay is on the screen already
        for name in (STOP, SHOW):       # a request to a window that was not there (7.1: SHOW)
            try:
                os.remove(os.path.join(local, name))
            except OSError:
                pass
    if os.name == "nt":
        try:                # sharp text on screens with scaling
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
        try:
            # 8.2: a program of its own on the taskbar from its first window on, so Windows shows the window's own
            # icon there and not Python's (Windows takes the icon of the program a window belongs to; a Python
            # window belongs to python.exe unless the process says it is another program). Asked before Tk makes a
            # window. 8.1 left the process alone because of the icon by the clock's notifications; that icon is gone.
            import ctypes
            set_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
            set_id.argtypes = [ctypes.c_wchar_p]
            set_id(APP_ID)
        except Exception:  # noqa: BLE001
            pass
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        sys.stderr.write("overlay: no screen to show the window on (%s)\n" % exc)
        return 4
    feed = Board(project_roles(agentkit) if not a.demo else
                ["uak-gameplay-engineer", "uak-blueprint-engineer", "uak-network-engineer", "uak-ui-engineer",
                 "uak-qa-engineer", "uak-code-reviewer", "uak-build-tools-engineer", "uak-systems-engineer",
                 "uak-kit-doctor"])
    if a.demo and a.team > 0:
        more = ("audio", "animation", "ai", "tools", "level-design", "vfx", "physics", "localization", "economy",
                "save-system", "analytics", "accessibility", "cinematics", "performance", "release")
        feed.roles += ["uak-%s-engineer" % more[i % len(more)] + ("" if i < len(more) else "-%d" % (i // len(more)))
                       for i in range(a.team)]
    name = project_name(agentkit) if not a.demo else "MyGame"
    app = Overlay(root, tk, tkfont, feed, name, local if (not a.demo or in_project) else "",
                  demo=demo_events() if a.demo else None,
                  frozen=a.at, framed=a.framed or sys.platform == "darwin", fade=True if a.fade else None)
    if a.hide:
        app.hidden |= set(k for k, _label in SECTIONS if k in [x.strip() for x in a.hide.split(",")])
    if a.fold:
        app.folded |= set(k for k in FOLDS if k in [x.strip() for x in a.fold.split(",")])
    if a.view:
        app.view = a.view
        app.zoom = app.dpi                      # 7.91: the default size of text (--scale sets another; 7.93: x scaling)
        app.geo[2] = int(round(app.BASE_W * app.zoom))
        app.geo[3] = int(round((app.BAR_H if a.view == "bar" else (app.BASE_H if a.view == "full" else app.SMALL_H))
                               * app.zoom))
        app.place()
        app._show_body(a.view != "bar")
    if a.size:
        try:
            w, h = (int(v) for v in a.size.lower().split("x", 1))
            app.geo[2:] = [max(app.MIN_W, w), app._bar_h(h) if app.view == "bar" else max(app.MIN_H, h)]
            app.place()
        except ValueError:
            pass
    if a.scale:
        app.set_scale(min(200, max(75, a.scale)) / 100.0)
    if a.minimized:
        root.after(40, app.minimize)
    if a.tasks or a.task or a.scroll:
        def history():
            app.archive.scan(force=True)
            for _ in range(40):                     # the history's files are read beside the window: wait for them
                if not app.archive.reading:
                    break
                time.sleep(0.05)
            if a.task:
                app.pick(app.nth_earlier(a.task))
            app.page = bool(a.tasks)
            app.draw()
            app.scroll_by("tasks" if a.tasks else "steps", a.scroll)
        root.after(400, history)
    if a.list:
        root.after(700, app.open_list)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    del lock
    return 0


if __name__ == "__main__":
    sys.exit(main())
