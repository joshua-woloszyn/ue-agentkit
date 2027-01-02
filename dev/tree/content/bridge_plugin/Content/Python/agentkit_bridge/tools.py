"""Editor tools exposed by the AgentKit MCP bridge.

Everything that touches `unreal` runs on the game thread (the dispatcher guarantees
it). Only ue_log_tail is served on the HTTP thread, and it does plain file IO on
data captured at start-up.

Engine differences between UE 4.26 and 5.7 are absorbed by the small helpers in
the "compat" section, each guarded with hasattr so a missing API degrades to a
fallback instead of an AttributeError.
"""

import builtins
import functools
import io
import json
import os
import re
import sys
import threading
import time
import traceback

import unreal

from . import settings
from .mcp_server import Tool, ToolError

INSTRUCTIONS = (
    "Live Unreal Editor via AgentKitBridge. Each call runs on the editor game thread "
    "with a timeout, so keep calls short and start with ue_status. Prefer the specific "
    "tools (ue_find_assets, ue_asset_info, ue_level_actors, ue_selected, ue_log_tail) "
    "over ue_run_python. Asset paths look like /Game/Folder/Asset. Console output, "
    "Live Coding and test results land in the editor log: read it with ue_log_tail. "
    "Blueprint graphs: ue_graph_list, ue_graph_nodes, ue_graph_export, ue_graph_import, "
    "ue_graph_edit, ue_graph_compile and ue_graph_screenshot (with the AgentKitGraph plugin)."
)

MAX_OUTPUT_CHARS = 200000
CAPTURE_MAX_LINES = 200
ERRORS_SCAN_BYTES = 16 * 1024 * 1024

# the same pattern as ERROR_LINE_RX in AgentKit/tools/uak.py (`uak logs --errors`), so both show the same lines
_ERROR_LINE = re.compile(
    r": (Error|Fatal)[: ]|Fatal error|Ensure condition failed|Assertion failed|"
    r"\berror [A-Z]+\d+\s*:|Unhandled Exception|=== Critical error: ===|\): error ")
# Blueprint problems Unreal logs as warnings (the same set as `uak logs --errors`): every LogScript warning (Accessed
# None, "Script Msg: ..." such as divide by zero or an array index out of range, access to a pending-kill object),
# Blueprint compile warnings (LogBlueprint), and any "Accessed None" or "Blueprint Runtime Error" line. Ordinary
# warnings and Print String output (LogBlueprintUserMessages) are left out.
_SCRIPT_PROBLEM = re.compile(
    r"\bLog(?:Script|ScriptCore|Blueprint): Warning:|\bAccessed None\b|\bBlueprint Runtime Error\b"
)
# an indented line continuing the message above (a script call stack, the Blueprint and function of an Accessed None)
_CONTINUATION = re.compile(r"^[ \t]+\S")
CONTINUATION_MAX = 8


# ---------------------------------------------------------------------------
# compat: thin wrappers over APIs that moved between UE 4.26 and 5.7
# ---------------------------------------------------------------------------
def _ue(name):
    return getattr(unreal, name, None)


def _has(obj, name):
    return obj is not None and hasattr(obj, name)


def _s(value):
    """str() of an unreal.Name/str; '' for None and the 'None' name."""
    if value is None:
        return ""
    text = str(value)
    return "" if text == "None" else text


def full_path(path):
    if not path:
        return ""
    paths = _ue("Paths")
    if _has(paths, "convert_relative_path_to_full"):
        try:
            path = paths.convert_relative_path_to_full(path)
        except Exception:
            pass
    return os.path.normpath(os.path.abspath(path))


def project_dir():
    paths = _ue("Paths")
    if _has(paths, "project_dir"):
        return full_path(paths.project_dir())
    return full_path(unreal.SystemLibrary.get_project_directory())


def project_log_dir():
    paths = _ue("Paths")
    if _has(paths, "project_log_dir"):
        return full_path(paths.project_log_dir())
    if _has(paths, "project_saved_dir"):
        return os.path.join(full_path(paths.project_saved_dir()), "Logs")
    return os.path.join(project_dir(), "Saved", "Logs")


def project_name():
    paths = _ue("Paths")
    if _has(paths, "get_project_file_path"):
        try:
            uproject = paths.get_project_file_path()
            if uproject:
                return os.path.splitext(os.path.basename(uproject))[0]
        except Exception:
            pass
    lib = _ue("SystemLibrary")
    if _has(lib, "get_game_name"):
        return lib.get_game_name()
    return os.path.basename(project_dir().rstrip("\\/"))


def engine_version():
    try:
        return unreal.SystemLibrary.get_engine_version()
    except Exception:
        return "unknown"


def editor_subsystem(class_name):
    """UE5 editor subsystems (UE4 has fewer of them and no EditorActorSubsystem)."""
    cls = _ue(class_name)
    if cls is None or not hasattr(unreal, "get_editor_subsystem"):
        return None
    try:
        return unreal.get_editor_subsystem(cls)
    except Exception:
        return None


def editor_world():
    sub = editor_subsystem("UnrealEditorSubsystem")  # UE 5.0+
    if _has(sub, "get_editor_world"):
        world = sub.get_editor_world()
        if world is not None:
            return world
    lib = _ue("EditorLevelLibrary")  # UE4 (deprecated in UE5)
    if _has(lib, "get_editor_world"):
        return lib.get_editor_world()
    return None


def pie_running():
    """True/False, or None when this engine version offers no way to tell."""
    sub = editor_subsystem("LevelEditorSubsystem")
    if _has(sub, "is_in_play_in_editor"):
        try:
            return bool(sub.is_in_play_in_editor())
        except Exception:
            pass
    lib = _ue("EditorLevelLibrary")
    if _has(lib, "get_pie_worlds"):
        try:
            return len(lib.get_pie_worlds(False)) > 0
        except Exception:
            pass
    for owner in (editor_subsystem("UnrealEditorSubsystem"), lib):
        if _has(owner, "get_game_world"):
            try:
                return owner.get_game_world() is not None
            except Exception:
                pass
    return None


def _actor_list(method):
    sub = editor_subsystem("EditorActorSubsystem")  # UE 5.0+
    if _has(sub, method):
        return list(getattr(sub, method)() or [])
    lib = _ue("EditorLevelLibrary")  # UE4
    if _has(lib, method):
        return list(getattr(lib, method)() or [])
    return None


def all_level_actors():
    actors = _actor_list("get_all_level_actors")
    if actors is not None:
        return actors
    world = editor_world()
    statics = _ue("GameplayStatics")
    if world is not None and _has(statics, "get_all_actors_of_class"):
        return list(statics.get_all_actors_of_class(world, unreal.Actor) or [])
    raise ToolError("This engine version exposes no API to list level actors "
                    "(enable the EditorScriptingUtilities plugin).")


def selected_level_actors():
    actors = _actor_list("get_selected_level_actors")
    if actors is None:
        raise ToolError("This engine version exposes no API for the actor selection "
                        "(enable the EditorScriptingUtilities plugin).")
    return actors


def world_name(world):
    if world is None:
        return ""
    try:
        return world.get_name()
    except Exception:
        return ""


def world_package(world):
    if world is None:
        return ""
    try:
        return world.get_path_name().split(".", 1)[0]
    except Exception:
        return ""


def asset_registry():
    helpers = _ue("AssetRegistryHelpers")
    if _has(helpers, "get_asset_registry"):
        return helpers.get_asset_registry()
    raise ToolError("unreal.AssetRegistryHelpers is not available in this editor.")


def asset_class(asset_data):
    """(short name, class path) of an AssetData's class.

    UE 5.1+ has asset_class_path (TopLevelAssetPath); UE4 and 5.0 have asset_class (a
    Name, deprecated in 5.1, so it is only read when asset_class_path is missing).
    """
    if hasattr(asset_data, "asset_class_path"):
        class_path = asset_data.asset_class_path
        name = _s(getattr(class_path, "asset_name", ""))
        package = _s(getattr(class_path, "package_name", ""))
        if name:
            return name, ("%s.%s" % (package, name) if package else name)
    if hasattr(asset_data, "asset_class"):
        name = _s(asset_data.asset_class)
        return name, name
    return "", ""


def asset_object_path(asset_data):
    # Built from package_name + asset_name: object_path is deprecated in UE 5.1+.
    return "%s.%s" % (_s(asset_data.package_name), _s(asset_data.asset_name))


def asset_summary(asset_data):
    name, _class_path = asset_class(asset_data)
    return {"name": _s(asset_data.asset_name), "class": name, "path": asset_object_path(asset_data)}


def asset_tag(asset_data, tag):
    getter = getattr(asset_data, "get_tag_value", None)
    if getter is None:
        return None
    try:
        value = getter(tag)
    except Exception:
        return None
    if isinstance(value, tuple):  # (found, value) on some versions
        value = value[1] if (len(value) > 1 and value[0]) else None
    if value is None or isinstance(value, bool):
        return None
    return str(value) or None


def selected_assets():
    lib = _ue("EditorUtilityLibrary")
    if _has(lib, "get_selected_asset_data"):  # does not load the assets
        return [asset_summary(ad) for ad in (lib.get_selected_asset_data() or [])]
    if _has(lib, "get_selected_assets"):  # older engines: loads them
        out = []
        for obj in lib.get_selected_assets() or []:
            out.append({"name": obj.get_name(), "class": obj.get_class().get_name(),
                        "path": obj.get_path_name()})
        return out
    return None


def actor_label(actor):
    if hasattr(actor, "get_actor_label"):
        try:
            return actor.get_actor_label()
        except Exception:
            pass
    return actor.get_name()


def actor_summary(actor):
    info = {"label": actor_label(actor), "name": actor.get_name(),
            "class": actor.get_class().get_name(), "path": actor.get_path_name()}
    try:
        loc = actor.get_actor_location()
        info["location"] = [round(loc.x, 2), round(loc.y, 2), round(loc.z, 2)]
    except Exception:
        pass
    if hasattr(actor, "get_folder_path"):
        try:
            folder = _s(actor.get_folder_path())
            if folder:
                info["folder"] = folder
        except Exception:
            pass
    return info


def actor_class_matches(actor, wanted):
    """Exact class name, a native parent class name, or a class path; case-insensitive.
    'BP_Door' and 'BP_Door_C' are equivalent."""
    want = wanted.strip().lower()
    alt = want[:-2] if want.endswith("_c") else want + "_c"
    names = set()
    try:
        cls = actor.get_class()
        names.add(cls.get_name().lower())
        names.add(cls.get_path_name().lower())
    except Exception:
        pass
    for klass in type(actor).__mro__:
        names.add(klass.__name__.lower())
    return want in names or alt in names


def execute_console(command):
    unreal.SystemLibrary.execute_console_command(editor_world(), command)


def _flush_log_now():
    if hasattr(unreal, "log_flush"):  # UE 5.x
        try:
            unreal.log_flush()
            return
        except Exception:
            pass
    try:
        execute_console("FLUSHLOG")
    except Exception:
        pass


def flush_log(bridge=None, on_game_thread=True, timeout=0.5):
    """Flush Unreal's log buffer. Never touches `unreal` off the game thread: when called from the HTTP thread
    (on_game_thread=False), marshals through bridge.dispatcher with a short timeout so a busy editor never stalls
    ue_log_tail."""
    if on_game_thread:
        _flush_log_now()
        return
    disp = getattr(bridge, "dispatcher", None) if bridge is not None else None
    if disp is None:
        return
    try:
        disp.call(_flush_log_now, timeout)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# log files (pure file IO: safe on any thread)
# ---------------------------------------------------------------------------
def _log_encoding(handle):
    """(encoding, BOM length) of an open log file. UE writes UTF-8; very old logs UTF-16."""
    handle.seek(0)
    head = handle.read(3)
    if head.startswith(b"\xff\xfe"):
        return "utf-16-le", 2
    if head.startswith(b"\xfe\xff"):
        return "utf-16-be", 2
    if head.startswith(b"\xef\xbb\xbf"):
        return "utf-8", 3
    return "utf-8", 0


def _read_from(path, offset, max_bytes):
    """Decode the bytes of a log after `offset`, at most the last max_bytes of them.
    Returns (lines, cut) where cut means the first line may be partial."""
    size = os.path.getsize(path)
    with open(path, "rb") as handle:
        encoding, bom = _log_encoding(handle)
        start = max(bom, offset, size - max_bytes)
        if bom == 2 and (start - bom) % 2:
            start += 1
        handle.seek(start)
        data = handle.read(max(0, size - start))
    return data.decode(encoding, "replace").splitlines(), start > max(bom, offset)


def read_tail_lines(path, max_bytes):
    """The lines in the last max_bytes of a log file."""
    lines, cut = _read_from(path, 0, max_bytes)
    return lines[1:] if (cut and lines) else lines


def read_new_lines(path, offset, max_lines, max_bytes=512 * 1024, cut_out=None):
    """Non-empty lines appended to a log since `offset` (bytes), at most the last max_lines of the last max_bytes;
    cut_out (a list) gets True when max_bytes left out the start."""
    try:
        if os.path.getsize(path) <= offset:
            return []
        lines, cut = _read_from(path, offset, max_bytes)
    except OSError:
        return []
    if cut and lines:
        lines = lines[1:]
    if cut_out is not None:
        cut_out.append(cut)
    lines = [line for line in lines if line.strip()]
    return lines[-max_lines:] if max_lines else lines


def read_lines_from(path, offset, max_lines, max_chars):
    """(lines, stop, more): the non-empty lines that follow byte `offset` in a log, oldest first, at most max_lines
    of them and max_chars characters; `stop` is the byte offset right behind the last line taken (a line the editor
    has not finished writing is left for the next read) and `more` says that lines remain behind it."""
    chunk = max(4096, min(4 * 1024 * 1024, max_chars * 4))
    try:
        size = os.path.getsize(path)
        if size <= offset:
            return [], max(0, min(offset, size)), False
        with open(path, "rb") as f:
            encoding, bom = _log_encoding(f)
            start = max(bom, offset)
            step = 2 if bom == 2 else 1
            if step == 2 and (start - bom) % 2:
                start += 1
            if size <= start:
                return [], size, False
            f.seek(start)
            data = f.read(chunk)
    except OSError:
        return [], offset, False
    nl = b"\n\x00" if encoding == "utf-16-le" else (b"\x00\n" if encoding == "utf-16-be" else b"\n")
    out, used, pos, chars = [], 0, 0, 0
    while len(out) < max_lines:
        end = data.find(nl, pos)
        if end >= 0 and step == 2:
            # ensure match falls on a 2-byte code-unit boundary
            while end >= 0 and (end - pos) % 2:
                end = data.find(nl, end + 1)
        if end < 0:
            break                       # the rest is a line still being written (or more than was read)
        text = data[pos:end].decode(encoding, "replace").rstrip("\r")
        if text.strip():
            if out and chars + len(text) + 1 > max_chars:
                break
            out.append(text[:max_chars])
            chars += len(text) + 1
        pos = used = end + len(nl)
    if used == 0 and len(data) >= chunk:
        # A single line longer than the chunk buffer: emit its prefix and advance so callers never loop forever.
        usable = len(data) - (len(data) % step)
        text = data[:usable].decode(encoding, "replace").rstrip("\r")
        if text.strip():
            out.append(text[:max_chars])
        used = usable
    return out, start + used, start + used < size


def is_error_line(line):
    return _ERROR_LINE.search(line) is not None or _SCRIPT_PROBLEM.search(line) is not None


# the "[2025.05.05-12.00.02:000][101]" time and frame a log line starts with
_LOG_PREFIX = re.compile(r"^\[([^\]]*)\]\[\s*\d+\]")


def error_entries(lines):
    """The messages errors_only shows, as [(lines, is an error)]: error, fatal, ensure and assertion lines (is an
    error) and the Blueprint problems logged as warnings, each with up to CONTINUATION_MAX indented lines under it.
    The same as `uak logs --errors` (error_log_entries in uak.py)."""
    out, more = [], 0
    for line in lines:
        error = _ERROR_LINE.search(line) is not None
        if error or _SCRIPT_PROBLEM.search(line):
            out.append(([line], error))
            more = CONTINUATION_MAX
        elif more and _CONTINUATION.match(line):
            out[-1][0].append(line)
            more -= 1
        else:
            more = 0
    return out


def fold_entries(entries):
    """Repeated messages (the same text after the time and frame, the same indented lines) folded into one, where it
    last appeared, ending with how often it came and when last."""
    seen = {}
    order = []
    for index, (lines, error) in enumerate(entries):
        m = _LOG_PREFIX.match(lines[0])
        key = (lines[0][m.end():] if m else lines[0],) + tuple(lines[1:])
        if key in seen:
            seen[key]["count"] += 1
            seen[key].update(index=index, lines=lines, when=m.group(1) if m else "")
        else:
            seen[key] = {"count": 1, "index": index, "lines": lines, "error": error, "when": m.group(1) if m else ""}
            order.append(key)
    out = []
    for item in sorted((seen[k] for k in order), key=lambda x: x["index"]):
        lines = list(item["lines"])
        if item["count"] > 1:
            lines[0] += "   [repeated %d times%s]" % (item["count"], ", last at " + item["when"] if item["when"] else "")
        out.append((lines, item["error"]))
    return out


def limit_entries(entries, count):
    """(lines, lines left out) of at most `count` lines of whole messages: the newest errors first, then the newest
    Blueprint warnings in the room left, in log order. A message is never cut."""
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


def error_lines(lines, count=None):
    """The errors_only lines (error_entries, repeats folded), and how many lines `count` left out."""
    entries = fold_entries(error_entries(lines))
    if count is None:
        return [line for lines_, _e in entries for line in lines_], 0
    return limit_entries(entries, count)


def _left_out_note(left_out, shown):
    if not left_out:
        return ""
    return "; %d older lines not shown (Blueprint warnings before errors): ask for lines=%d" % (left_out,
                                                                                               shown + left_out)


class _LogCapture(object):
    """Best-effort capture of what a console command writes to the editor log."""

    def __init__(self, bridge):
        self.path = bridge.log_file()
        self.offset = 0
        if self.path:
            # Flush buffered lines before recording offset so prior output does not leak into this capture.
            flush_log()
            try:
                self.offset = os.path.getsize(self.path)
            except OSError:
                self.path = ""

    def lines(self):
        if not self.path:
            return []
        flush_log()
        return read_new_lines(self.path, self.offset, CAPTURE_MAX_LINES)


# ---------------------------------------------------------------------------
# bridge context
# ---------------------------------------------------------------------------
class BridgeContext(object):
    """Editor facts captured on the game thread at start-up, plus ue_run_python scopes.

    The plain attributes are safe to read from any thread; python scopes are only
    touched on the game thread.
    """

    def __init__(self, bridge_version, host="127.0.0.1", port=0, mcp_path="/mcp", dispatcher=None):
        self.bridge_version = bridge_version
        self.host = host
        self.port = port
        self.mcp_path = mcp_path
        self.dispatcher = dispatcher
        self.project_dir = project_dir()
        self.project_name = project_name()
        self.log_dir = project_log_dir()
        self.engine_version = engine_version()
        self._scopes = {}

    @property
    def url(self):
        return "http://%s:%d%s" % (self.host, self.port, self.mcp_path)

    def log_file(self):
        """The editor log being written: newest <Project>*.log, else newest *.log."""
        try:
            names = os.listdir(self.log_dir)
        except OSError:
            return ""
        preferred = (self.project_name or "").lower()
        best = None
        for name in names:
            low = name.lower()
            if not low.endswith(".log") or "-backup-" in low:
                continue
            path = os.path.join(self.log_dir, name)
            try:
                key = (1 if preferred and low.startswith(preferred) else 0, os.path.getmtime(path))
            except OSError:
                continue
            if best is None or key > best[0]:
                best = (key, path)
        return best[1] if best else ""

    def python_scope(self, session_id):
        scope = self._scopes.get(session_id)
        if scope is None:
            scope = {"__name__": "__agentkit__", "__builtins__": builtins, "unreal": unreal}
            self._scopes[session_id] = scope
        return scope

    def drop_python_scope(self, session_id):
        self._scopes.pop(session_id, None)


# ---------------------------------------------------------------------------
# tool implementations: handler(bridge, args, call)
# ---------------------------------------------------------------------------
def tool_status(bridge, args, call):
    world = editor_world()
    return {
        "bridge_version": bridge.bridge_version,
        "project": bridge.project_name,
        "project_dir": bridge.project_dir,
        "engine_version": engine_version(),
        "map": world_name(world),
        "map_path": world_package(world),
        "pie_running": pie_running(),
        "python": sys.version.split()[0],
        "url": bridge.url,
        "log_file": bridge.log_file(),
    }


def _clip(text):
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    return text[:MAX_OUTPUT_CHARS] + "\n... [output truncated at %d characters]" % MAX_OUTPUT_CHARS


def tool_run_python(bridge, args, call):
    code = args.get("code") or ""
    mode = args.get("mode") or "exec"
    if not code.strip():
        raise ToolError("'code' must not be empty")
    try:
        compiled = compile(code, "<ue_run_python>", mode)
    except SyntaxError:
        detail = "".join(traceback.format_exception_only(*sys.exc_info()[:2])).rstrip()
        hint = "\n(mode=eval takes one expression; use mode=exec for statements)" if mode == "eval" else ""
        raise ToolError(detail + hint)
    scope = bridge.python_scope(call.session_id)
    out, err = io.StringIO(), io.StringIO()
    saved = sys.stdout, sys.stderr
    value, failure = None, None
    sys.stdout, sys.stderr = out, err
    try:
        if mode == "eval":
            value = eval(compiled, scope)
        else:
            exec(compiled, scope)
    except BaseException:  # includes SystemExit from exit()
        etype, evalue, tb = sys.exc_info()
        failure = "".join(traceback.format_exception(etype, evalue, tb.tb_next)).rstrip()
    finally:
        sys.stdout, sys.stderr = saved
    parts = []
    if out.getvalue():
        parts.append(out.getvalue().rstrip("\n"))
    if err.getvalue():
        parts.append("[stderr]\n" + err.getvalue().rstrip("\n"))
    if failure is not None:
        parts.append(failure)
        raise ToolError(_clip("\n".join(parts)))
    if mode == "eval":
        try:
            shown = repr(value)
        except Exception as exc:
            shown = "<repr failed: %s>" % exc
        parts.append(("[result]\n" + shown) if parts else shown)
    return _clip("\n".join(parts)) if parts else "(no output)"


def tool_console(bridge, args, call):
    command = (args.get("command") or "").strip()
    if not command:
        raise ToolError("'command' must not be empty")
    if "\n" in command or "\r" in command:
        raise ToolError("one console command per call (no newlines)")
    capture = _LogCapture(bridge)
    execute_console(command)
    lines = capture.lines()
    result = {"command": command, "executed": True, "log": lines}
    if any("Command not recognized" in line for line in lines):
        result["recognized"] = False
    if not lines:
        result["note"] = ("No new log output (many commands only change state or draw in "
                          "the viewport). Use ue_log_tail to read the log.")
    return result


def _normalize_content_path(path):
    path = (path or "/Game").strip().replace("\\", "/")
    if path.lower().startswith("content/"):
        path = "/Game/" + path[len("content/"):]
    if not path.startswith("/"):
        path = "/" + path
    if len(path) > 1:
        path = path.rstrip("/")
    return path


def tool_find_assets(bridge, args, call):
    path = _normalize_content_path(args.get("path"))
    wanted = (args.get("class_name") or "").strip().lower()
    needle = (args.get("name_contains") or "").strip().lower()
    limit = args.get("limit") or 100
    registry = asset_registry()
    try:
        found = registry.get_assets_by_path(path, True)
    except TypeError:
        found = registry.get_assets_by_path(path, recursive=True)
    matches = []
    for asset_data in found or []:
        name = _s(asset_data.asset_name)
        if needle and needle not in name.lower():
            continue
        class_name, class_path = asset_class(asset_data)
        if wanted and wanted not in (class_name.lower(), class_path.lower()):
            continue
        matches.append((asset_object_path(asset_data), name, class_name))
    matches.sort(key=lambda item: item[0].lower())
    shown = matches[:limit]
    result = {
        "path": path,
        "total": len(matches),
        "returned": len(shown),
        "truncated": len(matches) > len(shown),
        "assets": [{"name": name, "class": cls, "path": obj} for obj, name, cls in shown],
    }
    notes = []
    try:
        if registry.is_loading_assets():
            notes.append("The asset registry is still scanning: results may be incomplete.")
    except Exception:
        pass
    if not matches:
        notes.append("Nothing found. Folders look like /Game/Characters or /PluginName/...; "
                      "class_name is an exact class (StaticMesh, Blueprint, Texture2D, ...).")
    if notes:
        result["note"] = " ".join(notes)
    return result


def _split_asset_path(raw):
    path = raw.strip().strip('"').replace("\\", "/")
    quoted = re.match(r"^[A-Za-z0-9_]+'(.*)'$", path)  # Class'/Game/X.X' (copy reference)
    if quoted:
        path = quoted.group(1)
    if path.lower().startswith("content/"):
        path = "/Game/" + path[len("content/"):]
    path = path.split(":", 1)[0]  # drop sub-object
    leaf = path.rsplit("/", 1)[-1]
    if "." in leaf:
        package, obj = path.rsplit(".", 1)
    else:
        package, obj = path, leaf
    return package, obj


def _package_links(registry, method, package):
    getter = getattr(registry, method, None)
    if getter is None:
        return None
    options = _ue("AssetRegistryDependencyOptions")
    try:
        names = getter(package, options()) if options is not None else getter(package)
    except Exception:
        return None
    return sorted(set(_s(name) for name in (names or []) if _s(name)))


_INFO_TAGS = ("ParentClass", "NativeParentClass", "BlueprintType", "Triangles", "Vertices",
              "LODs", "Materials", "Dimensions", "Format", "Skeleton", "Duration")


def tool_asset_info(bridge, args, call):
    package, obj = _split_asset_path(args.get("asset_path") or "")
    if not package.startswith("/") or len(package) < 2:
        raise ToolError("asset_path must look like /Game/Folder/Asset or /Game/Folder/Asset.Asset")
    registry = asset_registry()
    try:
        candidates = list(registry.get_assets_by_package_name(package) or [])
    except Exception:
        candidates = []
    wanted = {obj.lower(), obj[:-2].lower() if obj.lower().endswith("_c") else obj.lower()}
    chosen = None
    for asset_data in candidates:
        if _s(asset_data.asset_name).lower() in wanted:
            chosen = asset_data
            break
    if chosen is None and candidates:
        chosen = candidates[0]
    if chosen is None:
        library = _ue("EditorAssetLibrary")
        if _has(library, "find_asset_data"):
            try:
                asset_data = library.find_asset_data("%s.%s" % (package, obj))
                if asset_data is not None and (not hasattr(asset_data, "is_valid") or asset_data.is_valid()):
                    chosen = asset_data
            except Exception:
                pass
    if chosen is None:
        raise ToolError("Asset not found: %s. List assets with ue_find_assets (path=/Game/...)." % package)

    info = asset_summary(chosen)
    info["class_path"] = asset_class(chosen)[1]
    info["package"] = _s(chosen.package_name)
    info["folder"] = _s(chosen.package_path)
    for flag, method in (("is_redirector", "is_redirector"), ("is_loaded", "is_asset_loaded")):
        if hasattr(chosen, method):
            try:
                info[flag] = bool(getattr(chosen, method)())
            except Exception:
                pass
    tags = {}
    for tag in _INFO_TAGS:
        value = asset_tag(chosen, tag)
        if value:
            tags[tag] = value
    if tags:
        info["tags"] = tags
    others = [asset_summary(ad) for ad in candidates if ad is not chosen]
    if others:
        info["other_assets_in_package"] = others[:20]
    for key, method in (("dependencies", "get_dependencies"), ("referencers", "get_referencers")):
        links = _package_links(registry, method, info["package"])
        if links is None:
            continue
        content = [p for p in links if not p.startswith("/Script/")]
        info[key] = {"total": len(content), "packages": content[:100]}
        scripts = len(links) - len(content)
        if scripts:
            info[key]["script_packages"] = scripts
    return info


def tool_level_actors(bridge, args, call):
    wanted = (args.get("class_name") or "").strip()
    needle = (args.get("name_contains") or "").strip().lower()
    limit = args.get("limit") or 100
    matches = []
    for actor in all_level_actors():
        if actor is None:
            continue
        if wanted and not actor_class_matches(actor, wanted):
            continue
        label = actor_label(actor)
        if needle and needle not in label.lower() and needle not in actor.get_name().lower():
            continue
        matches.append((label.lower(), actor))
    matches.sort(key=lambda item: item[0])
    shown = [actor_summary(actor) for _label, actor in matches[:limit]]
    world = editor_world()
    return {
        "map": world_name(world),
        "map_path": world_package(world),
        "total": len(matches),
        "returned": len(shown),
        "truncated": len(matches) > len(shown),
        "actors": shown,
    }


def tool_selected(bridge, args, call):
    actors = [actor_summary(a) for a in selected_level_actors() if a is not None]
    result = {"actors": actors[:500], "actor_count": len(actors)}
    assets = selected_assets()
    if assets is None:
        result["assets_note"] = "Content Browser selection is not scriptable in this engine version."
    else:
        result["assets"] = assets[:500]
        result["asset_count"] = len(assets)
    return result


def tool_live_coding_compile(bridge, args, call):
    if sys.platform != "win32":
        raise ToolError("Live Coding is only available in Windows editors. "
                        "Close the editor and build instead (uak build).")
    capture = _LogCapture(bridge)
    execute_console("LiveCoding.Compile")
    lines = capture.lines()
    if any("Command not recognized" in line for line in lines):
        raise ToolError("LiveCoding.Compile is not available. Enable Live Coding (Editor "
                        "Preferences > General > Live Coding) and restart the editor, or "
                        "close the editor and run uak build.")
    return {
        "requested": True,
        "log": lines,
        "note": ("Live Coding compiles in the background: poll ue_log_tail (errors_only=true "
                 "for compile errors) for LogLiveCoding lines such as 'Live coding succeeded'. "
                 "Header/reflection changes (new UPROPERTY, UCLASS, USTRUCT) need a full build "
                 "with the editor closed."),
    }


def _clip_keep_tail(header, lines):
    """Log output: when the text is too long, drop the OLDEST lines so the newest (the results) always survive."""
    while lines and len(header) + sum(len(l) + 1 for l in lines) > MAX_OUTPUT_CHARS:
        drop = max(1, len(lines) // 10)
        lines = lines[drop:]
        header = header + " (older lines dropped to fit)" if "dropped" not in header else header
    return header + "\n" + "\n".join(lines)


def tool_log_tail(bridge, args, call):
    count = args.get("lines") or 100
    errors_only = bool(args.get("errors_only"))
    offset = args.get("offset")
    path = bridge.log_file()
    if not path:
        raise ToolError("No log file found in %s" % bridge.log_dir)
    if offset is not None:
        # lines appended since a byte offset (ue_run_tests returns log_offset): clients read only their own run
        try:
            offset = int(offset)
        except (TypeError, ValueError):
            raise ToolError("'offset' must be an integer byte offset")
        flush_log(bridge, on_game_thread=False)
        note = ""
        if errors_only:
            # everything after the offset is searched first (up to ERRORS_SCAN_BYTES), then cut to `count` lines of
            # whole messages, errors first: an early error is not lost behind ordinary lines that follow it
            cut = []
            lines, left_out = error_lines(read_new_lines(path, max(0, offset), 0, ERRORS_SCAN_BYTES, cut), count)
            note = _left_out_note(left_out, len(lines))
            if cut and cut[0]:
                note += "; only the last %d MB after the offset were searched" % (ERRORS_SCAN_BYTES // (1024 * 1024))
        else:
            # 7.1: the lines that FOLLOW the offset, oldest first, and next_offset is where this answer stops, so a
            # caller that reads on from next_offset misses nothing. (Until 7.0 it gave the newest lines and the end
            # of the file as next_offset: a burst of log lines between two reads lost test results.)
            lines, stop, more = read_lines_from(path, max(0, offset), count, MAX_OUTPUT_CHARS - 400)
            # in_order=1 tells `uak test` that nothing lies between the offset and next_offset but these lines
            return "# %s: %d lines after offset %d; next_offset=%d; in_order=1%s\n%s" % (
                path, len(lines), offset, stop, "; more=1 (read on from next_offset)" if more else "",
                "\n".join(lines))
        try:
            size = os.path.getsize(path)
        except OSError:
            size = offset
        header = "# %s: %d %s after offset %d; next_offset=%d%s" % (
            path, len(lines), "error lines" if errors_only else "lines", offset, size, note)
        return _clip_keep_tail(header, lines)
    note = ""
    if errors_only:
        lines, left_out = error_lines(read_tail_lines(path, ERRORS_SCAN_BYTES), count)
        note = _left_out_note(left_out, len(lines))
    else:
        budget = min(max(count * 1024, 128 * 1024), ERRORS_SCAN_BYTES)
        lines = read_tail_lines(path, budget)[-count:]
    header = "# %s: last %d %s%s" % (path, len(lines), "error lines" if errors_only else "lines", note)
    return _clip_keep_tail(header, lines)


def tool_run_tests(bridge, args, call):
    test_filter = (args.get("filter") or "").strip()
    if not test_filter:
        raise ToolError("'filter' must not be empty, e.g. Project. or MyGame.Inventory")
    if "\n" in test_filter or "\r" in test_filter:
        raise ToolError("'filter' must be a single line")
    command = "Automation RunTests %s" % test_filter
    capture = _LogCapture(bridge)
    execute_console(command)
    return {
        "command": command,
        "started": True,
        "log_offset": capture.offset,
        "log": capture.lines(),
        "note": ("Tests run asynchronously in this editor over the next frames; avoid PIE or "
                 "other test runs meanwhile. Results go to the editor log: poll ue_log_tail "
                 "with offset=log_offset, then with each answer's next_offset (it gives the lines "
                 "that follow, oldest first, so none is lost), for 'Test Completed. Result=' lines "
                 "and 'Automation Test Queue Empty' at the end (errors_only=true lists failures). They also show in the Session "
                 "Frontend / Test Automation window. For a headless run with a JSON report, "
                 "close the editor and use uak test."),
    }


# ---------------------------------------------------------------------------
# Blueprint graphs through the AgentKitGraph C++ plugin (unreal.AgentKitGraphLibrary), when it is installed
# ---------------------------------------------------------------------------
# The one fix for a missing or stale plugin binary (the same words as uak graph-selftest and the rules).
GRAPH_REBUILD = ("save and close the editor, run `uak build` (a full build: Live Coding cannot add the plugin's new "
                 "functions), run `uak graph-selftest` while the editor is still closed, then open the editor again")
GRAPH_REPORT = "Report it to the Director or the human; do not work around it. The fix: " + GRAPH_REBUILD + "."
GRAPH_LIB_HINT = ("unreal.AgentKitGraphLibrary is missing: the AgentKitGraph editor plugin is not loaded, so graphs "
                  "cannot be edited from here. If the project has Plugins/AgentKitGraph/, its binary is missing or "
                  "stale (`uak doctor` shows its state). "
                  + GRAPH_REPORT + " If there is no such folder, the plugin is not installed: write the graph as "
                  "paste-able Blueprint text for the human (uak-graph-text skill) and say that enabling the graph "
                  "plugin in AgentKit setup would let agents edit graphs themselves.")


def _graph_lib():
    lib = getattr(unreal, "AgentKitGraphLibrary", None)
    if lib is None:
        raise ToolError(GRAPH_LIB_HINT)
    return lib


def _load_blueprint(asset_path):
    path = (asset_path or "").strip()
    if not path.startswith("/"):
        raise ToolError("asset_path must look like /Game/Folder/BP_Asset")
    library = _ue("EditorAssetLibrary")
    bp = library.load_asset(path.split(".")[0]) if library is not None else None
    if bp is None:
        raise ToolError("Asset not found: %s" % path)
    if not isinstance(bp, unreal.Blueprint):
        raise ToolError("%s is a %s, not a Blueprint" % (path, type(bp).__name__))
    return bp


def _graph_json(text):
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {"ok": False, "raw": text}
    if isinstance(data, dict) and data.get("ok") is False and data.get("error"):
        raise ToolError(data["error"])
    return data


def tool_graph_list(bridge, args, call):
    return _graph_json(_graph_lib().list_graphs(_load_blueprint(args.get("asset_path"))))


def tool_graph_nodes(bridge, args, call):
    return _graph_json(_graph_lib().list_nodes(_load_blueprint(args.get("asset_path")), args.get("graph") or "None"))


def tool_graph_export(bridge, args, call):
    guids = [str(g) for g in (args.get("node_guids") or [])]
    return _graph_json(_graph_lib().export_graph_text(_load_blueprint(args.get("asset_path")),
                                                      args.get("graph") or "None", guids))


def tool_graph_import(bridge, args, call):
    text = args.get("text") or ""
    if not text.strip():
        raise ToolError("'text' is empty: pass Blueprint copy-paste node text")
    bp = _load_blueprint(args.get("asset_path"))
    with unreal.ScopedEditorTransaction("AgentKit: import graph nodes"):
        result = _graph_json(_graph_lib().import_graph_text(bp, args.get("graph") or "None", text,
                                                            int(args.get("offset_x") or 0), int(args.get("offset_y") or 0)))
    result["note"] = ("Check the created nodes' pins (a call to a function the Blueprint cannot see imports with no "
                      "pins) and re-set RPC flags on imported custom events (op event_net_mode), then ue_graph_compile.")
    return result


_GRAPH_OPS = ("set_positions", "delete", "comment", "comment_around", "arrange", "event_net_mode",
              "variable_replication")


def _op_int(op, key, default, index):
    val = op.get(key)
    if val is None:
        return default
    if isinstance(val, bool):
        raise ToolError("ops[%d]: '%s' must be an integer" % (index, key))
    if isinstance(val, int):
        return val
    if isinstance(val, float) and val.is_integer():
        return int(val)
    if isinstance(val, str) and re.match(r"^-?[0-9]+$", val.strip()):
        return int(val.strip())
    raise ToolError("ops[%d]: '%s' must be an integer" % (index, key))


def _op_bool(op, key, default, index):
    val = op.get(key)
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, int) and val in (0, 1):
        return bool(val)
    if isinstance(val, str) and val.strip().lower() in ("true", "false", "1", "0"):
        return val.strip().lower() in ("true", "1")
    raise ToolError("ops[%d]: '%s' must be a boolean" % (index, key))


def tool_graph_edit(bridge, args, call):
    ops = args.get("ops") or []
    if not isinstance(ops, list) or not ops:
        raise ToolError("'ops' must be a non-empty list of operations: %s" % ", ".join(_GRAPH_OPS))
    lib = _graph_lib()
    bp = _load_blueprint(args.get("asset_path"))
    graph = args.get("graph") or "None"
    results = []
    with unreal.ScopedEditorTransaction("AgentKit: edit graph"):
        for index, op in enumerate(ops):
            if not isinstance(op, dict) or op.get("op") not in _GRAPH_OPS:
                raise ToolError("ops[%d]: 'op' must be one of %s" % (index, ", ".join(_GRAPH_OPS)))
            kind = op["op"]
            if kind == "set_positions":
                out = lib.set_node_positions(bp, graph, json.dumps(op.get("positions") or []))
            elif kind == "delete":
                out = lib.delete_nodes(bp, graph, [str(g) for g in (op.get("node_guids") or [])])
            elif kind == "comment":
                out = lib.add_comment(bp, graph, str(op.get("text") or ""),
                                      _op_int(op, "x", 0, index), _op_int(op, "y", 0, index),
                                      _op_int(op, "width", 400, index), _op_int(op, "height", 200, index),
                                      str(op.get("color") or ""))
            elif kind == "comment_around":
                out = lib.add_comment_around_nodes(bp, graph, [str(g) for g in (op.get("node_guids") or [])],
                                                   str(op.get("text") or ""), str(op.get("color") or ""),
                                                   _op_int(op, "padding", 40, index))
            elif kind == "arrange":
                out = lib.arrange_graph(bp, graph, _op_int(op, "column_spacing", 0, index),
                                        _op_int(op, "row_spacing", 0, index))
            elif kind == "event_net_mode":
                out = lib.set_custom_event_net_mode(bp, str(op.get("event") or ""), str(op.get("mode") or "none"),
                                                    _op_bool(op, "reliable", False, index))
            else:
                out = lib.set_variable_replication(bp, str(op.get("variable") or ""), str(op.get("mode") or "none"),
                                                   str(op.get("rep_notify") or "None"))
            results.append({"op": kind, "result": _graph_json(out)})
    return {"ok": True, "results": results, "note": "compile with ue_graph_compile, then save"}


def tool_graph_compile(bridge, args, call):
    bp = _load_blueprint(args.get("asset_path"))
    result = _graph_json(_graph_lib().compile_blueprint(bp))
    saved = False
    if args.get("save") and result.get("ok"):
        library = _ue("EditorAssetLibrary")
        try:
            saved = bool(library.save_loaded_asset(bp, False))
        except Exception as exc:  # noqa: BLE001
            result["save_error"] = str(exc)
    result["saved"] = saved
    return result


# ---------------------------------------------------------------------------
# graph screenshots: one at a time, FocusGraph first, ScreenshotGraph a few editor frames later
# ---------------------------------------------------------------------------
GRAPH_SCREENSHOT_HINT = ("The installed AgentKitGraph plugin has no screenshot functions: its binary is stale (built "
                         "from an older AgentKit). " + GRAPH_REPORT)
# Slate ticks to count before capturing: a graph tab opened by FocusGraph is laid out and drawn on the next frames.
SCREENSHOT_WAIT_TICKS = 2
# With zoom_to_fit the graph panel moves the view to the fitted zoom over several frames; long enough to settle.
SCREENSHOT_ZOOM_SECONDS = 0.6
# Capture after this many ticks whatever the frame times say.
SCREENSHOT_MAX_TICKS = 600
# Captures waiting at most (the running one included); a call beyond that is refused.
SCREENSHOT_MAX_QUEUED = 20
# A running capture whose tick callback has not run once after this long is failed, so it cannot block the queue.
SCREENSHOT_STUCK_SECONDS = 60.0
# Files kept in AgentKit/.local/screenshots (PNGs and .error.txt files; UAK_SCREENSHOTS_KEEP overrides). Older ones are
# deleted when a new capture is scheduled.
SCREENSHOTS_KEEP = 40
# Captures in call order. Only the first runs: its tick callback is registered, and FocusGraph brings its graph to the
# front. The next one focuses its own graph only once the first has finished or failed, so a later call can never
# hide the graph of an earlier capture (a Blueprint editor's graphs share one tab stack). The list also keeps every
# capture, and the bound method registered as its tick callback, alive until it has run.
_CAPTURE_QUEUE = []


def screenshot_dir(bridge):
    return os.path.join(settings.local_dir(bridge.project_dir), "screenshots")


def _file_part(text, fallback):
    part = re.sub(r"[^A-Za-z0-9_-]+", "_", text or "").strip("_")
    return part[:80] or fallback


def _screenshot_path(bridge, asset_path, graph):
    """<Project>/AgentKit/.local/screenshots/<asset>_<graph>_<timestamp>.png, never one in use or still pending."""
    asset = asset_path.split(".")[0].rstrip("/").rsplit("/", 1)[-1]
    now = time.time()
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-%03d" % int((now % 1) * 1000)
    name = "%s_%s_%s" % (_file_part(asset, "Blueprint"), _file_part(graph, "Graph"), stamp)
    base = os.path.join(screenshot_dir(bridge), name)
    pending = set(capture.path for capture in _CAPTURE_QUEUE)
    path, count = base + ".png", 1
    while path in pending or os.path.exists(path) or os.path.exists(_error_path(path)):
        count += 1
        path = "%s-%d.png" % (base, count)
    return path


def _error_path(png_path):
    return os.path.splitext(png_path)[0] + ".error.txt"


def _screenshots_keep():
    """UAK_SCREENSHOTS_KEEP when it is a whole number above 0, else SCREENSHOTS_KEEP (as UAK_BACKUPS_KEEP)."""
    value = os.environ.get("UAK_SCREENSHOTS_KEEP")
    try:
        keep = int(value) if value else 0
    except ValueError:
        keep = 0
    return keep if keep > 0 else SCREENSHOTS_KEEP


def _prune_screenshots(folder, protected, keep):
    """Leave the newest keep - 1 files (the capture being scheduled makes keep), never a path in protected.

    Only PNGs and .error.txt files are touched. Returns the number of files deleted."""
    try:
        names = os.listdir(folder)
    except OSError:
        return 0
    files = []
    for name in names:
        if not name.endswith((".png", ".error.txt")):
            continue
        path = os.path.join(folder, name)
        try:
            files.append((os.path.getmtime(path), path))
        except OSError:
            pass
    files.sort(reverse=True)
    removed = 0
    for _, path in files[max(0, keep - 1):]:
        if path in protected:
            continue
        try:
            os.remove(path)
            removed += 1
        except OSError:
            pass
    return removed


def _graph_name(lib, bp, asset_path, graph):
    """The real name of a graph (the first one for none) from ListGraphs, which touches no UI. Raises ToolError."""
    graphs = [_s(item.get("name")) for item in (_graph_json(lib.list_graphs(bp)).get("graphs") or [])
              if isinstance(item, dict)]
    graphs = [name for name in graphs if name]
    wanted = _s(graph)
    if not wanted:
        if not graphs:
            raise ToolError("%s has no graphs to capture" % asset_path)
        return graphs[0]
    for name in graphs:
        if name.lower() == wanted.lower():  # graph names (FName) compare without case, as FocusGraph does
            return name
    raise ToolError("graph '%s' not found in %s (ue_graph_list shows the names)" % (wanted, asset_path))


class _GraphCapture(object):
    """One deferred graph screenshot, run from its own Slate post-tick callback (game thread) when it is first in
    _CAPTURE_QUEUE.

    Focuses its graph (unless the tool call already did), counts SCREENSHOT_WAIT_TICKS ticks (and
    SCREENSHOT_ZOOM_SECONDS when zooming) so the graph editor is laid out and drawn, captures once, unregisters
    itself and starts the next capture. The tool call has already returned by then, so a failure goes to
    <name>.error.txt next to the PNG and to the editor log.
    """

    def __init__(self, asset_path, graph, zoom):
        self.asset_path = asset_path
        self.graph = graph
        self.path = ""
        self.zoom = zoom
        self.focused = False
        self.editor_ready = False
        self.ticks = 0
        self.waited = 0.0
        self.handle = None
        self.started = 0.0
        self.last_tick = 0.0
        self.done = False
        self.error = ""
        self.event = threading.Event()

    def focus(self):
        """FocusGraph: opens the graph's tab in front (and fits the view). Raises ToolError when it fails."""
        focused = _graph_json(_graph_lib().focus_graph(_load_blueprint(self.asset_path), self.graph, self.zoom))
        self.focused = True
        self.editor_ready = bool(focused.get("graph_editor"))
        return focused

    def start(self):
        """Run now: focus the graph unless the tool call already did, then count ticks. Raises when it cannot."""
        if not self.focused:
            self.focus()
        now = time.time()
        self.started = now
        self.last_tick = now
        self.handle = unreal.register_slate_post_tick_callback(self.on_tick)

    def on_tick(self, delta_seconds):
        if self.done:
            return
        try:
            self.ticks += 1
            self.last_tick = time.time()
            try:
                self.waited += max(0.0, float(delta_seconds))
            except (TypeError, ValueError):
                pass
            if self.ticks == 1 and not self.editor_ready:
                # the graph editor did not exist yet when the graph was focused: focus (and zoom) again now
                self.focus()
                self.waited = 0.0
            settling = self.ticks <= SCREENSHOT_WAIT_TICKS or (self.zoom and self.waited < SCREENSHOT_ZOOM_SECONDS)
            if settling and self.ticks < SCREENSHOT_MAX_TICKS:
                return
            self.finish(self.capture())
        except Exception as exc:  # noqa: BLE001 - nothing may escape into the engine tick
            self.finish(str(exc) or type(exc).__name__)

    def capture(self):
        """'' when the PNG was written, else the error text."""
        # zoom_to_fit is False here: FocusGraph already asked the panel to fit, and a new request now would show
        # the view at the start of its move
        text = _graph_lib().screenshot_graph(_load_blueprint(self.asset_path), self.graph, self.path, False)
        try:
            data = json.loads(text)
        except (TypeError, ValueError):
            return "unexpected answer from ScreenshotGraph: %r" % (text,)
        if not isinstance(data, dict) or not data.get("ok"):
            return (data.get("error") if isinstance(data, dict) else "") or "ScreenshotGraph failed"
        return ""

    def finish(self, error, start_next=True):
        if self.done:
            return
        self.done = True
        self.error = error or ""
        if self.handle is not None:
            try:
                unreal.unregister_slate_post_tick_callback(self.handle)
            except Exception:  # noqa: BLE001
                pass
        if self in _CAPTURE_QUEUE:
            _CAPTURE_QUEUE.remove(self)
        if not error:
            unreal.log("[AgentKitBridge] ue_graph_screenshot: wrote %s" % self.path)
        else:
            unreal.log_warning("[AgentKitBridge] ue_graph_screenshot failed for %s (%s): %s"
                               % (self.asset_path, self.graph, error))
            try:
                with io.open(_error_path(self.path), "w", encoding="utf-8") as handle:
                    handle.write("%s\n" % error)
            except (IOError, OSError):
                pass
        self.event.set()
        if start_next:
            _start_next_capture()


_CAPTURE_EVENTS = {}


def _remember_capture(path, capture):
    _CAPTURE_EVENTS[path] = capture
    if len(_CAPTURE_EVENTS) > 32:
        for old_path in list(_CAPTURE_EVENTS.keys())[:-16]:
            if _CAPTURE_EVENTS[old_path].done:
                _CAPTURE_EVENTS.pop(old_path, None)


def _start_next_capture():
    """Start the first waiting capture (game thread). One that cannot start fails alone and the next is tried."""
    while _CAPTURE_QUEUE and _CAPTURE_QUEUE[0].handle is None:
        head = _CAPTURE_QUEUE[0]
        try:
            head.start()
        except Exception as exc:  # noqa: BLE001 - runs inside the previous capture's tick callback
            head.finish(str(exc) or type(exc).__name__, start_next=False)


def tool_graph_screenshot(bridge, args, call):
    lib = _graph_lib()
    if not (_has(lib, "focus_graph") and _has(lib, "screenshot_graph")):
        raise ToolError(GRAPH_SCREENSHOT_HINT)
    if not hasattr(unreal, "register_slate_post_tick_callback"):
        raise ToolError("This editor's Python has no Slate tick callback, so the capture cannot be scheduled.")
    asset_path = (args.get("asset_path") or "").strip()
    bp = _load_blueprint(asset_path)
    zoom = args.get("zoom_to_fit")
    zoom = True if zoom is None else bool(zoom)
    now = time.time()
    head = _CAPTURE_QUEUE[0] if _CAPTURE_QUEUE else None
    if head is not None and head.started:
        stuck_zero = (head.ticks == 0 and now - head.started > SCREENSHOT_STUCK_SECONDS)
        stuck_stalled = (head.ticks > 0 and head.last_tick and now - head.last_tick > SCREENSHOT_STUCK_SECONDS)
        if stuck_zero or stuck_stalled:
            head.finish("the editor stopped ticking this capture (%d s): take the screenshot again"
                        % SCREENSHOT_STUCK_SECONDS)
    if len(_CAPTURE_QUEUE) >= SCREENSHOT_MAX_QUEUED:
        raise ToolError("%d graph screenshots are already waiting to be captured; wait for their PNGs, then call "
                        "again." % len(_CAPTURE_QUEUE))
    capture = _GraphCapture(asset_path, args.get("graph") or "None", zoom)
    ahead = len(_CAPTURE_QUEUE)
    if ahead:
        # an earlier capture is running: focusing this graph now would hide that capture's graph, so only check
        # the name; this capture focuses its graph when its turn comes
        capture.graph = _graph_name(lib, bp, asset_path, capture.graph)
    else:
        focused = capture.focus()
        capture.graph = _s(focused.get("graph")) or _s(args.get("graph")) or "None"
    capture.path = path = _screenshot_path(bridge, asset_path, capture.graph)
    folder = os.path.dirname(path)
    try:
        if not os.path.isdir(folder):
            os.makedirs(folder)
    except OSError as exc:
        raise ToolError("Cannot create %s: %s" % (folder, exc))
    protected = set()
    for item in _CAPTURE_QUEUE + [capture]:
        protected.update((item.path, _error_path(item.path)))
    _prune_screenshots(folder, protected, _screenshots_keep())
    _CAPTURE_QUEUE.append(capture)
    _remember_capture(path, capture)
    if not ahead:
        try:
            capture.start()
        except Exception:
            _CAPTURE_QUEUE.remove(capture)
            _CAPTURE_EVENTS.pop(path, None)
            raise
    if ahead:
        when = ("%d earlier screenshot%s %s still being captured, one at a time: the editor opens this graph and "
                "captures it after %s, so allow about a second per capture. "
                % (ahead, "" if ahead == 1 else "s", "is" if ahead == 1 else "are", "it" if ahead == 1 else "them"))
    else:
        when = ("The editor opened this graph and captures it a few frames after this call (it needs a frame to lay "
                "the graph out), so the PNG appears within about a second. ")
    return {
        "ok": True,
        "ready": False,
        "queued": ahead,
        "path": path,
        "error_path": _error_path(path),
        "asset_path": asset_path,
        "graph": capture.graph,
        "zoom_to_fit": zoom,
        "note": (when + "Poll for the file at 'path'. If it is not there after a few seconds, read 'error_path' or "
                 "ue_log_tail. Hosts that can read images (Claude Code's Read tool) can open the PNG and look at it; "
                 "otherwise give the path to the human. A big graph fitted to the view shows the layout, not "
                 "readable node text."),
    }


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------
def _limit(maximum=1000):
    return {"type": "integer", "minimum": 1, "maximum": maximum, "default": 100,
            "description": "Maximum number of results (1-%d, default 100)." % maximum}


def _schema(properties=None, required=None):
    schema = {"type": "object", "properties": properties or {}}
    if required:
        schema["required"] = list(required)
    return schema


_READ_ONLY = {"readOnlyHint": True, "openWorldHint": False}
_MUTATING = {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}
_ACTION = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}

# Seconds the HTTP thread waits for the game thread (None = settings.DEFAULT_TIMEOUT).
TOOL_TIMEOUTS = {
    "ue_status": 30.0,
    "ue_graph_import": 120.0,
    "ue_graph_edit": 120.0,
    "ue_graph_compile": 300.0,
    "ue_graph_screenshot": 120.0,  # the first open of a big Blueprint editor can take a while
    "ue_run_python": 300.0,
    "ue_find_assets": 120.0,
    "ue_selected": 30.0,
}


def _after_graph_screenshot(args, is_error, text):
    """HTTP-thread post-step: when wait=True, block on the capture's completion Event without blocking the game thread."""
    if is_error or not args.get("wait"):
        return is_error, text
    try:
        doc = json.loads(text)
    except (TypeError, ValueError):
        return is_error, text
    path = doc.get("path") if isinstance(doc, dict) else ""
    capture = _CAPTURE_EVENTS.get(path)
    if capture is None:
        return is_error, text
    ahead = int(doc.get("queued") or 0)
    wait_seconds = min(60.0, 15.0 + 5.0 * max(0, ahead))
    capture.event.wait(wait_seconds)
    if capture.done:
        if capture.error:
            doc["ok"] = False
            doc["ready"] = False
            doc["error"] = capture.error
            doc["note"] = "Graph screenshot failed: %s" % capture.error
            return True, json.dumps(doc, indent=2, ensure_ascii=False, default=str)
        doc["ready"] = True
        doc["note"] = ("PNG written at 'path'. Hosts that can read images (Claude Code's Read tool) can open the PNG "
                       "and look at it; otherwise give the path to the human.")
        return False, json.dumps(doc, indent=2, ensure_ascii=False, default=str)
    doc["note"] = ("Capture did not finish within %.0fs; still queued. " % wait_seconds) + str(doc.get("note") or "")
    return False, json.dumps(doc, indent=2, ensure_ascii=False, default=str)


TOOL_AFTER_DISPATCH = {
    "ue_graph_screenshot": _after_graph_screenshot,
}

TOOL_SPECS = (
    ("ue_status", "Editor status",
     "Health check and context: project, engine version, open map, whether PIE is running, "
     "bridge version and the editor log file.",
     _schema(), tool_status, True, _READ_ONLY),
    ("ue_run_python", "Run editor Python",
     "Run Python in the editor on the game thread. mode=exec runs statements and returns "
     "printed output; mode=eval evaluates one expression and returns its repr. `unreal` is "
     "pre-imported and variables persist between calls in the same MCP session.",
     _schema({
         "code": {"type": "string", "description": "Python source code."},
         "mode": {"type": "string", "enum": ["exec", "eval"], "default": "exec",
                  "description": "exec (statements, default) or eval (one expression)."},
     }, ["code"]), tool_run_python, True, _MUTATING),
    ("ue_console", "Run console command",
     "Execute an editor console command (for example 'stat unit', 'r.ScreenPercentage 50', "
     "'obj list class=StaticMesh') in the editor world. Returns the log lines it produced "
     "(best effort).",
     _schema({"command": {"type": "string", "description": "One console command."}},
             ["command"]), tool_console, True, _MUTATING),
    ("ue_find_assets", "Find assets",
     "Search the asset registry under a content folder (recursive) by exact class and/or "
     "name substring. Does not load assets.",
     _schema({
         "path": {"type": "string", "default": "/Game",
                  "description": "Content folder, e.g. /Game/Characters (default /Game)."},
         "class_name": {"type": "string",
                        "description": "Exact asset class, e.g. StaticMesh, Blueprint, Material, "
                                       "Texture2D, WidgetBlueprint, or a class path "
                                       "/Script/Engine.StaticMesh. Subclasses are not matched."},
         "name_contains": {"type": "string",
                           "description": "Case-insensitive substring of the asset name."},
         "limit": _limit(),
     }), tool_find_assets, True, _READ_ONLY),
    ("ue_asset_info", "Asset details",
     "Details of one asset from the asset registry: class, package, useful tags (for "
     "Blueprints the parent class), dependencies and referencers. Does not load the asset.",
     _schema({"asset_path": {"type": "string",
                             "description": "Object or package path, e.g. /Game/Characters/BP_Hero "
                                            "or /Game/Characters/BP_Hero.BP_Hero."}},
             ["asset_path"]), tool_asset_info, True, _READ_ONLY),
    ("ue_level_actors", "List level actors",
     "List actors in the editor level, filtered by class (native parent classes match "
     "subclasses) and/or a label/name substring.",
     _schema({
         "class_name": {"type": "string",
                        "description": "Actor class, e.g. StaticMeshActor, PointLight, Pawn, BP_Door."},
         "name_contains": {"type": "string",
                           "description": "Case-insensitive substring of the actor label or name."},
         "limit": _limit(),
     }), tool_level_actors, True, _READ_ONLY),
    ("ue_selected", "Editor selection",
     "The actors selected in the level editor and the assets selected in the Content Browser.",
     _schema(), tool_selected, True, _READ_ONLY),
    ("ue_live_coding_compile", "Live Coding compile",
     "Trigger a Live Coding compile of the project's C++ (Windows editors). Asynchronous: "
     "read the result with ue_log_tail.",
     _schema(), tool_live_coding_compile, True, _ACTION),
    ("ue_log_tail", "Editor log tail",
     "The last lines of the running editor's log file, optionally only errors (Error/Fatal "
     "lines, assertion and ensure failures, compiler errors, and Blueprint problems logged as "
     "warnings: Accessed None and other LogScript warnings, Blueprint Runtime Error, LogBlueprint "
     "compile warnings). Works even while the editor is busy.",
     _schema({
         "lines": {"type": "integer", "minimum": 1, "maximum": 5000, "default": 100,
                   "description": "Number of lines (1-5000, default 100)."},
         "errors_only": {"type": "boolean", "default": False,
                         "description": "Only error lines and Blueprint script problems such as Accessed "
                                        "None, repeats folded, errors first (default false)."},
         "offset": {"type": "integer", "minimum": 0,
                    "description": "Return the lines appended after this byte offset instead of the tail "
                                   "(ue_run_tests returns log_offset); the header carries next_offset."},
     }), tool_log_tail, False, _READ_ONLY),
    ("ue_graph_list", "List Blueprint graphs",
     "Graphs of a Blueprint (event graph, functions, macros, delegates) with node counts. Needs the AgentKitGraph "
     "plugin.",
     _schema({"asset_path": {"type": "string", "description": "Blueprint asset, e.g. /Game/Characters/BP_Hero."}},
             ["asset_path"]), tool_graph_list, True, _READ_ONLY),
    ("ue_graph_nodes", "List graph nodes",
     "Nodes of one graph with positions, pins, defaults and links (as guid:pin). Needs the AgentKitGraph plugin.",
     _schema({"asset_path": {"type": "string"},
              "graph": {"type": "string", "description": "Graph name from ue_graph_list (default: the first)."}},
             ["asset_path"]), tool_graph_nodes, True, _READ_ONLY),
    ("ue_graph_export", "Export graph as text",
     "The graph (or the given nodes) as the editor's copy-paste node text: positions, pins, links, comment boxes. "
     "Use it to read a graph and as the template for new nodes. Needs the AgentKitGraph plugin.",
     _schema({"asset_path": {"type": "string"}, "graph": {"type": "string"},
              "node_guids": {"type": "array", "items": {"type": "string"},
                             "description": "Only these nodes (guids from ue_graph_nodes); empty = whole graph."}},
             ["asset_path"]), tool_graph_export, True, _READ_ONLY),
    ("ue_graph_import", "Import graph text",
     "Paste Blueprint node text (from ue_graph_export, edited) into a graph, moved by an offset. One editor "
     "transaction (Ctrl+Z undoes it). Needs the AgentKitGraph plugin.",
     _schema({"asset_path": {"type": "string"}, "graph": {"type": "string"},
              "text": {"type": "string", "description": "Blueprint copy-paste node text."},
              "offset_x": {"type": "integer", "default": 0}, "offset_y": {"type": "integer", "default": 0}},
             ["asset_path", "text"]), tool_graph_import, True, _MUTATING),
    ("ue_graph_edit", "Edit graph layout and flags",
     "Batch of operations in one transaction: set_positions {positions:[{guid,x,y}]}, delete {node_guids}, "
     "comment {text,x,y,width,height,color}, comment_around {node_guids,text,color,padding}, arrange "
     "{column_spacing,row_spacing}, event_net_mode {event,mode:none|server|client|multicast,reliable}, "
     "variable_replication {variable,mode:none|replicated|repnotify,rep_notify}. Needs the AgentKitGraph plugin.",
     _schema({"asset_path": {"type": "string"}, "graph": {"type": "string"},
              "ops": {"type": "array", "items": {"type": "object"}, "description": "Operations, in order."}},
             ["asset_path", "ops"]), tool_graph_edit, True, _MUTATING),
    ("ue_graph_compile", "Compile Blueprint",
     "Compile a Blueprint and return its errors and warnings; save=true also saves it when there are no errors. "
     "Needs the AgentKitGraph plugin.",
     _schema({"asset_path": {"type": "string"},
              "save": {"type": "boolean", "default": False, "description": "Save the asset after a clean compile."}},
             ["asset_path"]), tool_graph_compile, True, _ACTION),
    ("ue_graph_screenshot", "Screenshot a Blueprint graph",
     "Open the graph in the Blueprint editor (its window comes to the front), fit the view to all nodes, and save a "
     "PNG of the graph a few frames later under AgentKit/.local/screenshots/ (it keeps the newest %d files). "
     "Returns at once with the PNG path and ready=false unless wait=true: the file appears within about a second, so "
     "poll for it (or pass wait=true). Several calls are captured one at a time in call order, about a second each "
     "('queued' says how many are ahead). Hosts that can read images (Claude Code's Read tool) can open it; otherwise "
     "give the path to the human. Needs the AgentKitGraph plugin and a visible editor window." % _screenshots_keep(),
     _schema({"asset_path": {"type": "string", "description": "Blueprint asset, e.g. /Game/Characters/BP_Hero."},
              "graph": {"type": "string", "description": "Graph name from ue_graph_list (default: the first)."},
              "zoom_to_fit": {"type": "boolean", "default": True,
                              "description": "Fit the view to all nodes first (default true); false keeps the "
                                             "current view."},
              "wait": {"type": "boolean", "default": False,
                       "description": "Wait until the PNG is written (up to ~15s) and return ready=true "
                                      "(default false returns immediately)."}},
             ["asset_path"]), tool_graph_screenshot, True, _ACTION),
    ("ue_run_tests", "Run automation tests",
     "Start Automation tests in the running editor ('Automation RunTests <filter>'). "
     "Asynchronous: results go to the editor log (ue_log_tail).",
     _schema({"filter": {"type": "string",
                         "description": "Test name or prefix, e.g. Project., MyGame.Inventory; "
                                        "join several with +."}},
             ["filter"]), tool_run_tests, True, _ACTION),
)


def build_tools(bridge):
    """Tool objects bound to a BridgeContext (call on the game thread)."""
    tools = []
    for name, title, description, schema, handler, game_thread, annotations in TOOL_SPECS:
        tools.append(Tool(
            name=name,
            title=title,
            description=description,
            input_schema=schema,
            handler=functools.partial(handler, bridge),
            game_thread=game_thread,
            timeout=TOOL_TIMEOUTS.get(name),
            annotations=dict(annotations),
            after_dispatch=TOOL_AFTER_DISPATCH.get(name),
        ))
    return tools
