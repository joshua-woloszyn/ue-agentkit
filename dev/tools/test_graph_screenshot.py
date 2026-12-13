"""Unit test of ue_graph_screenshot in agentkit_bridge/tools.py (the bridge plugin) against a fake `unreal` module.
Usage: python3 -I -B tools/test_graph_screenshot.py SRC_TREE
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed."""
import json
import os
import shutil
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(HERE)            # testpaths.py sits next to this script (appended: the standard library wins)
import testpaths  # noqa: E402
SRC = testpaths.src_tree(sys.argv)
PY = os.path.join(SRC, "content", "bridge_plugin", "Content", "Python")

# ---------------------------------------------------------------- fake unreal
ue = types.ModuleType("unreal")
ue.logs = []
ue.callbacks = {}
ue.next_handle = [0]


class Blueprint(object):
    def __init__(self, path):
        self.path = path


class EditorAssetLibrary(object):
    @staticmethod
    def load_asset(path):
        return Blueprint(path) if path.startswith("/Game/") else None


class AgentKitGraphLibrary(object):
    calls = []
    editor_open = True          # what FocusGraph finds right away
    editor_open_later = True    # what a second FocusGraph finds
    capture_error = ""
    graphs = ["EventGraph", "UpdateHealth", "UserConstructionScript"]
    # one document tab stack: FocusGraph brings its graph to the front, and only the front graph can be captured
    tab_stack = False
    front = None

    @classmethod
    def list_graphs(cls, bp):
        cls.calls.append(("list", bp.path))
        return json.dumps({"ok": True, "blueprint": bp.path,
                           "graphs": [{"name": g, "kind": "function", "nodes": 3} for g in cls.graphs]})

    @classmethod
    def focus_graph(cls, bp, graph, zoom=False):
        first = not any(c[0] == "focus" for c in cls.calls)
        cls.calls.append(("focus", bp.path, str(graph), zoom))
        found = cls.editor_open if first else cls.editor_open_later
        name = "EventGraph" if str(graph) == "None" else str(graph)
        if found:
            cls.front = (bp.path, name)
        return json.dumps({"ok": True, "graph": name, "graph_editor": found, "zoomed": bool(zoom and found)})

    @classmethod
    def screenshot_graph(cls, bp, graph, path, zoom):
        cls.calls.append(("shot", bp.path, str(graph), path, zoom))
        if cls.capture_error:
            return json.dumps({"ok": False, "error": cls.capture_error})
        if cls.tab_stack and cls.front != (bp.path, str(graph)):
            return json.dumps({"ok": False, "error": "the graph editor for '%s' is open but not visible (another tab "
                                                     "is in front)" % graph})
        with open(path, "wb") as handle:
            handle.write(b"\x89PNG fake")
        return json.dumps({"ok": True, "path": path, "width": 10, "height": 10})


def register_slate_post_tick_callback(fn):
    ue.next_handle[0] += 1
    ue.callbacks[ue.next_handle[0]] = fn
    return ue.next_handle[0]


def unregister_slate_post_tick_callback(handle):
    ue.callbacks.pop(handle, None)


def tick(dt=1.0 / 60):
    for handle in sorted(ue.callbacks):  # snapshot, as Slate's broadcast skips callbacks added meanwhile
        fn = ue.callbacks.get(handle)
        if fn is not None:
            fn(dt)


ue.Blueprint = Blueprint
ue.EditorAssetLibrary = EditorAssetLibrary
ue.AgentKitGraphLibrary = AgentKitGraphLibrary
ue.register_slate_post_tick_callback = register_slate_post_tick_callback
ue.unregister_slate_post_tick_callback = unregister_slate_post_tick_callback
ue.log = lambda m: ue.logs.append(("info", m))
ue.log_warning = lambda m: ue.logs.append(("warning", m))
ue.log_error = lambda m: ue.logs.append(("error", m))
sys.modules["unreal"] = ue
sys.path.insert(0, PY)

from agentkit_bridge import tools  # noqa: E402
from agentkit_bridge.mcp_server import ToolError  # noqa: E402

proj = testpaths.work_dir("graph_shot_")    # in the tests' scratch folder
bridge = types.SimpleNamespace(project_dir=proj, bridge_version="test", url="", log_file=lambda: "")
failures = []


def expect(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        failures.append(what)


def reset(**kw):
    AgentKitGraphLibrary.calls = []
    AgentKitGraphLibrary.editor_open = kw.get("open", True)
    AgentKitGraphLibrary.editor_open_later = kw.get("later", True)
    AgentKitGraphLibrary.capture_error = kw.get("error", "")
    AgentKitGraphLibrary.tab_stack = kw.get("tab_stack", False)
    AgentKitGraphLibrary.front = None
    ue.logs[:] = []


def shots_dir():
    return os.path.join(proj, "AgentKit", ".local", "screenshots")


def clear_shots():
    shutil.rmtree(shots_dir(), ignore_errors=True)


def run_ticks(n, dt=1.0 / 60):
    for _ in range(n):
        tick(dt)


def settle(limit=400, dt=1.0 / 60):
    """Tick until no capture is pending; returns the ticks used."""
    n = 0
    while (tools._CAPTURE_QUEUE or ue.callbacks) and n < limit:
        tick(dt)
        n += 1
    return n


def kinds(kind):
    return [c for c in AgentKitGraphLibrary.calls if c[0] == kind]


try:
    # spec shape and build_tools
    names = [s[0] for s in tools.TOOL_SPECS]
    expect("ue_graph_screenshot" in names, "ue_graph_screenshot is in TOOL_SPECS")
    spec = [s for s in tools.TOOL_SPECS if s[0] == "ue_graph_screenshot"][0]
    expect(spec[5] is True and spec[6] == tools._ACTION, "game_thread True and _ACTION annotations")
    expect(spec[3]["properties"]["zoom_to_fit"]["default"] is True and spec[3]["required"] == ["asset_path"],
           "schema: zoom_to_fit default true, asset_path required")
    built = {t.name: t for t in tools.build_tools(bridge)}
    expect(built["ue_graph_screenshot"].timeout == 120.0, "timeout 120 s")
    expect("ue_graph_screenshot" in tools.INSTRUCTIONS, "INSTRUCTIONS name the tool")
    expect(tools._graph_json('{"ok": true, "x": 1}') == {"ok": True, "x": 1}, "_graph_json works (json imported)")

    # 1. no zoom: capture on the third tick, PNG written, callback gone
    reset()
    out = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero.BP_Hero", "graph": "EventGraph",
                                               "zoom_to_fit": False}, None)
    path = out["path"]
    expect(out["ready"] is False and out["ok"] is True, "returns at once with ready false")
    expect(os.path.dirname(path) == os.path.join(proj, "AgentKit", ".local", "screenshots"), "path under .local/screenshots")
    expect(os.path.basename(path).startswith("BP_Hero_EventGraph_") and path.endswith(".png"), "file name <asset>_<graph>_<ts>.png: " + os.path.basename(path))
    expect(AgentKitGraphLibrary.calls[0] == ("focus", "/Game/BP/BP_Hero", "EventGraph", False), "focus_graph called during the call")
    expect(len(ue.callbacks) == 1 and not os.path.exists(path), "one tick callback pending, no file yet")
    tick(); tick()
    expect(not os.path.exists(path), "no capture after two ticks")
    tick()
    expect(os.path.exists(path), "captured on the third tick")
    expect(not ue.callbacks and not tools._CAPTURE_QUEUE, "callback unregistered and released")
    shot = [c for c in AgentKitGraphLibrary.calls if c[0] == "shot"]
    expect(len(shot) == 1 and shot[0][4] is False, "screenshot_graph called once with zoom False")
    tick()
    expect(len([c for c in AgentKitGraphLibrary.calls if c[0] == "shot"]) == 1, "no second capture")

    # 2. zoom (default): waits for SCREENSHOT_ZOOM_SECONDS too; default graph resolves to the real name
    reset()
    out = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Door"}, None)
    expect(out["zoom_to_fit"] is True and out["graph"] == "EventGraph", "zoom default true, graph name resolved")
    expect(AgentKitGraphLibrary.calls[0][3] is True and AgentKitGraphLibrary.calls[0][2] == "None", "focus_graph asked to zoom, default graph")
    n = 0
    while not os.path.exists(out["path"]) and n < 200:
        tick(1.0 / 60)
        n += 1
    expect(36 <= n <= 40, "zoom capture after about 0.6 s of ticks (%d ticks at 60 fps)" % n)

    # 3. graph editor not there at first: refocus on the first tick, then capture
    reset(open=False, later=True)
    out = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Door", "zoom_to_fit": False}, None)
    tick()
    focus_calls = [c for c in AgentKitGraphLibrary.calls if c[0] == "focus"]
    expect(len(focus_calls) == 2, "refocused on the first tick")
    tick(); tick()
    expect(os.path.exists(out["path"]), "captured after the refocus")

    # 4. capture error: error file and a warning, callback gone
    reset(error="the graph editor for 'EventGraph' is open but not visible")
    out = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Door", "zoom_to_fit": False}, None)
    for _ in range(5):
        tick()
    expect(not os.path.exists(out["path"]) and os.path.exists(out["error_path"]), "error file written, no PNG")
    with open(out["error_path"], encoding="utf-8") as handle:
        expect("not visible" in handle.read(), "error file carries the reason")
    expect(any(level == "warning" for level, _ in ue.logs), "warning logged")
    expect(not ue.callbacks and not tools._CAPTURE_QUEUE, "callback released after failure")

    # 5. exception inside the tick (asset gone) does not escape
    reset()
    out = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Door", "zoom_to_fit": False}, None)
    saved = EditorAssetLibrary.load_asset
    EditorAssetLibrary.load_asset = staticmethod(lambda p: None)
    try:
        for _ in range(4):
            tick()
    finally:
        EditorAssetLibrary.load_asset = saved
    expect(os.path.exists(out["error_path"]) and not ue.callbacks, "exception in tick becomes an error file")

    # 5b. two calls in the same millisecond get different files
    reset()
    a = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Twin", "zoom_to_fit": False}, None)
    b = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Twin", "zoom_to_fit": False}, None)
    expect(a["path"] != b["path"], "parallel calls get distinct paths: %s / %s" % (os.path.basename(a["path"]), os.path.basename(b["path"])))
    expect(a["queued"] == 0 and b["queued"] == 1, "second call is queued behind the first")
    for _ in range(3):
        tick()
    expect(os.path.exists(a["path"]) and not os.path.exists(b["path"]), "first captured on its third tick, second not yet")
    for _ in range(3):
        tick()
    expect(os.path.exists(a["path"]) and os.path.exists(b["path"]) and not ue.callbacks, "both captured")

    # 7. finding 24: two graphs of one Blueprint share a tab stack; the later call must not hide the earlier graph
    for gap, zoom in ((0, True), (0, False), (8, True), (30, True)):
        reset(tab_stack=True)
        a = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "graph": "EventGraph",
                                                 "zoom_to_fit": zoom}, None)
        run_ticks(gap)
        b = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "graph": "UpdateHealth",
                                                 "zoom_to_fit": zoom}, None)
        expect(b["ready"] is False and b["queued"] == 1 and b["graph"] == "UpdateHealth",
               "tab stack gap %d zoom %s: second call returns at once, queued 1" % (gap, zoom))
        expect(len(kinds("focus")) == 1, "tab stack gap %d zoom %s: no FocusGraph during the queued call" % (gap, zoom))
        settle()
        expect(os.path.exists(a["path"]) and os.path.exists(b["path"]),
               "tab stack gap %d zoom %s: both graphs captured" % (gap, zoom))
        expect(not os.path.exists(a["error_path"]) and not os.path.exists(b["error_path"]),
               "tab stack gap %d zoom %s: no error files" % (gap, zoom))
        order = [(c[0], c[2]) for c in AgentKitGraphLibrary.calls if c[0] in ("focus", "shot")]
        expect(order == [("focus", "EventGraph"), ("shot", "EventGraph"), ("focus", "UpdateHealth"),
                         ("shot", "UpdateHealth")],
               "tab stack gap %d zoom %s: focus B only after shot A: %s" % (gap, zoom, order))
        expect(not ue.callbacks and not tools._CAPTURE_QUEUE, "tab stack gap %d zoom %s: queue empty" % (gap, zoom))

    # 7b. the queued capture waits its own ticks (and zoom time) after its FocusGraph
    reset(tab_stack=True)
    a = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "graph": "EventGraph"}, None)
    b = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "graph": "UpdateHealth"}, None)
    n = 0
    while not os.path.exists(a["path"]) and n < 200:
        tick()
        n += 1
    m = 0
    while not os.path.exists(b["path"]) and m < 200:
        tick()
        m += 1
    expect(36 <= n <= 40 and 36 <= m <= 40, "each zoomed capture waits about 0.6 s after its own focus (%d, %d ticks)" % (n, m))
    expect([c[3] for c in kinds("focus")] == [True, True], "queued capture focuses with zoom")

    # 7c. three Blueprints, the default graph and a name in the wrong case resolve through ListGraphs
    reset(tab_stack=True)
    first = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Door", "zoom_to_fit": False}, None)
    second = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "zoom_to_fit": False}, None)
    third = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "graph": "updatehealth",
                                                 "zoom_to_fit": False}, None)
    expect(second["graph"] == "EventGraph" and third["graph"] == "UpdateHealth" and third["queued"] == 2,
           "queued calls resolve the default graph and the real name: %s, %s" % (second["graph"], third["graph"]))
    expect("UpdateHealth" in os.path.basename(third["path"]), "queued file name uses the real graph name")
    expect("2 earlier screenshots are still being captured" in third["note"], "note says how many are ahead")
    expect(len(kinds("list")) == 2 and len(kinds("focus")) == 1, "queued calls use ListGraphs, not FocusGraph")
    settle()
    expect(all(os.path.exists(r["path"]) for r in (first, second, third)), "three queued captures all written")
    expect([c[2] for c in kinds("focus")] == ["None", "EventGraph", "UpdateHealth"], "each focused in call order")

    # 7d. an unknown graph name in a queued call is refused at once and queues nothing
    reset()
    a = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "zoom_to_fit": False}, None)
    try:
        tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "graph": "Nope"}, None)
        expect(False, "unknown graph in a queued call raises")
    except ToolError as exc:
        expect("not found" in str(exc) and len(tools._CAPTURE_QUEUE) == 1, "unknown graph in a queued call raises ToolError")
    settle()

    # 7e. a failed capture still starts the next one
    reset(error="Slate could not capture")
    a = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "zoom_to_fit": False}, None)
    b = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "graph": "UpdateHealth",
                                             "zoom_to_fit": False}, None)
    run_ticks(3)
    expect(os.path.exists(a["error_path"]), "first capture failed with an error file")
    AgentKitGraphLibrary.capture_error = ""
    settle()
    expect(os.path.exists(b["path"]) and not tools._CAPTURE_QUEUE and not ue.callbacks, "second capture ran after the failure")

    # 7f. a queued capture that cannot focus fails alone (error file) and the one after it still runs
    reset()
    a = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "zoom_to_fit": False}, None)
    b = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Gone", "zoom_to_fit": False}, None)
    c = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "graph": "UpdateHealth",
                                             "zoom_to_fit": False}, None)
    saved = EditorAssetLibrary.load_asset
    EditorAssetLibrary.load_asset = staticmethod(lambda p: None if "BP_Gone" in p else Blueprint(p))
    try:
        settle()
    finally:
        EditorAssetLibrary.load_asset = saved
    expect(os.path.exists(a["path"]) and os.path.exists(b["error_path"]) and os.path.exists(c["path"]),
           "queued capture whose asset vanished fails alone, the next one runs")
    with open(b["error_path"], encoding="utf-8") as handle:
        expect("not found" in handle.read(), "its error file names the reason")
    expect(not tools._CAPTURE_QUEUE and not ue.callbacks, "queue empty after the failure chain")

    # 7g. the queue is capped
    reset()
    results = [tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "zoom_to_fit": False}, None)
               for _ in range(tools.SCREENSHOT_MAX_QUEUED)]
    try:
        tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero"}, None)
        expect(False, "call beyond the queue cap raises")
    except ToolError as exc:
        expect("already waiting" in str(exc), "call beyond the queue cap raises ToolError")
    used = settle(limit=2000)
    expect(all(os.path.exists(r["path"]) for r in results) and len(set(r["path"] for r in results)) == len(results),
           "all %d capped captures written to distinct files (%d ticks)" % (len(results), used))
    expect(len(ue.callbacks) == 0, "no callback left after the queue drained")

    # 7h. a running capture whose callback never ticks is failed by the next call instead of blocking the queue
    reset()
    saved_register = ue.register_slate_post_tick_callback
    ue.register_slate_post_tick_callback = lambda fn: 999  # inert handle: never called
    try:
        stuck = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "zoom_to_fit": False}, None)
    finally:
        ue.register_slate_post_tick_callback = saved_register
    tools._CAPTURE_QUEUE[0].started -= tools.SCREENSHOT_STUCK_SECONDS + 1
    fresh = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "graph": "UpdateHealth",
                                                 "zoom_to_fit": False}, None)
    expect(os.path.exists(stuck["error_path"]), "stuck capture gets an error file")
    settle()
    expect(os.path.exists(fresh["path"]) and not tools._CAPTURE_QUEUE, "the next capture runs after the stuck one")
    # a capture that has ticked is never treated as stuck
    reset()
    a = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero"}, None)
    tick()
    tools._CAPTURE_QUEUE[0].started -= tools.SCREENSHOT_STUCK_SECONDS + 1
    b = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "graph": "UpdateHealth"}, None)
    expect(not os.path.exists(a["error_path"]) and b["queued"] == 1, "a capture that ticked is not failed as stuck")
    settle()
    expect(os.path.exists(a["path"]) and os.path.exists(b["path"]), "both written")

    # 8. finding 47: the screenshots folder keeps the newest SCREENSHOTS_KEEP files
    reset()
    clear_shots()
    os.makedirs(shots_dir())
    base = 1700000000
    for i in range(45):
        name = "BP_Old_EventGraph_%03d.%s" % (i, "error.txt" if i % 5 == 0 else "png")
        p = os.path.join(shots_dir(), name)
        with open(p, "wb") as handle:
            handle.write(b"x")
        os.utime(p, (base + i, base + i))
    other = os.path.join(shots_dir(), "notes.txt")
    with open(other, "w") as handle:
        handle.write("not ours")
    os.utime(other, (base - 100, base - 100))
    keep = tools.SCREENSHOTS_KEEP
    out = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "zoom_to_fit": False}, None)
    left = sorted(n for n in os.listdir(shots_dir()) if n.startswith("BP_Old_"))
    expect(keep == 40 and len(left) == keep - 1, "pruned to the newest %d old files when scheduling (%d left)" % (keep - 1, len(left)))
    expect(left[0] == "BP_Old_EventGraph_%03d.png" % (45 - keep + 1) and left[-1] == "BP_Old_EventGraph_044.png",
           "the oldest were deleted, the newest kept: %s .. %s" % (left[0], left[-1]))
    expect(os.path.exists(other), "files that are not PNGs or error files are left alone")
    settle()
    ours = [n for n in os.listdir(shots_dir()) if n.endswith((".png", ".error.txt"))]
    expect(len(ours) == keep and os.path.exists(out["path"]), "after the capture the folder holds %d files" % keep)

    # 8b. a pending capture's file is never deleted, even when it is among the oldest
    reset()
    clear_shots()
    os.environ["UAK_SCREENSHOTS_KEEP"] = "3"
    try:
        expect(tools._screenshots_keep() == 3, "UAK_SCREENSHOTS_KEEP overrides the limit")
        os.makedirs(shots_dir())
        for i in range(6):
            p = os.path.join(shots_dir(), "BP_Old_G_%d.png" % i)
            with open(p, "wb") as handle:
                handle.write(b"x")
            os.utime(p, (base + 10 + i, base + 10 + i))
        a = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "zoom_to_fit": False}, None)
        # simulate a file at the pending path that is older than everything else
        with open(a["path"], "wb") as handle:
            handle.write(b"pending")
        os.utime(a["path"], (base, base))
        with open(a["error_path"], "w") as handle:
            handle.write("old")
        os.utime(a["error_path"], (base, base))
        b = tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Hero", "graph": "UpdateHealth",
                                                 "zoom_to_fit": False}, None)
        expect(os.path.exists(a["path"]) and os.path.exists(a["error_path"]),
               "pending capture's PNG and error path survive pruning")
        left = sorted(n for n in os.listdir(shots_dir()) if n.startswith("BP_Old_"))
        expect(left == ["BP_Old_G_4.png", "BP_Old_G_5.png"], "other old files pruned to keep - 1: %s" % left)
        os.remove(a["error_path"])
        settle()
        expect(os.path.exists(b["path"]), "queued capture written after pruning")
        os.environ["UAK_SCREENSHOTS_KEEP"] = "abc"
        expect(tools._screenshots_keep() == 40, "an invalid UAK_SCREENSHOTS_KEEP falls back to 40")
        os.environ["UAK_SCREENSHOTS_KEEP"] = "0"
        expect(tools._screenshots_keep() == 40, "UAK_SCREENSHOTS_KEEP of 0 falls back to 40, like UAK_BACKUPS_KEEP")
    finally:
        os.environ.pop("UAK_SCREENSHOTS_KEEP", None)
    expect(tools._prune_screenshots(os.path.join(proj, "missing"), set(), 5) == 0, "pruning a missing folder is a no-op")

    # 9. one wording for a stale or missing plugin binary; tool description names the queue and the limit
    one = ("save and close the editor, run `uak build` (a full build: Live Coding cannot add the plugin's new "
           "functions), run `uak graph-selftest` while the editor is still closed, then open the editor again")
    for name in ("GRAPH_SCREENSHOT_HINT", "GRAPH_LIB_HINT"):
        text = getattr(tools, name)
        expect(one in text and "do not work around it" in text and "Director or the human" in text,
               name + " uses the one rebuild wording and says to report it")
        expect("restart" not in text.lower() and "Re-run AgentKit setup" not in text, name + " has no older wording")
    with open(tools.__file__, encoding="utf-8") as handle:
        source = handle.read()
    graph_part = source[source.index("GRAPH_REBUILD = "):source.index("# registry")]
    expect("restart" not in graph_part and "uak build" in graph_part,
           "no 'restart' wording left in the graph section of tools.py")
    saved_lib = ue.AgentKitGraphLibrary
    del ue.AgentKitGraphLibrary
    try:
        tools.tool_graph_list(bridge, {"asset_path": "/Game/BP/BP_Hero"}, None)
        expect(False, "missing library raises")
    except ToolError as exc:
        expect("AgentKitGraphLibrary is missing" in str(exc) and one in str(exc),
               "missing library: ToolError names AgentKitGraphLibrary and the one fix")
    finally:
        ue.AgentKitGraphLibrary = saved_lib
    desc = spec[2]
    expect("one at a time" in desc and "newest 40 files" in desc and "'queued'" in desc,
           "tool description names the queue and the 40-file limit")
    clear_shots()

    # 6. bad input and an old plugin
    for args, what in (({"asset_path": "Game/x"}, "bad asset path"), ({"asset_path": "/Engine/x"}, "missing asset")):
        try:
            tools.tool_graph_screenshot(bridge, args, None)
            expect(False, what + " raises")
        except ToolError:
            expect(True, what + " raises ToolError")
    saved_focus = AgentKitGraphLibrary.focus_graph
    del AgentKitGraphLibrary.focus_graph
    try:
        tools.tool_graph_screenshot(bridge, {"asset_path": "/Game/BP/BP_Door"}, None)
        expect(False, "old plugin raises")
    except ToolError as exc:
        expect("older" in str(exc), "old plugin gives the rebuild hint")
    finally:
        AgentKitGraphLibrary.focus_graph = saved_focus
    expect(tools._file_part("BP Hero/../x", "B") == "BP_Hero_x", "file part sanitised")
finally:
    if failures:
        print("work folder kept: %s" % proj)
    else:
        shutil.rmtree(proj, ignore_errors=True)

print("FAILURES: %d" % len(failures))
sys.exit(1 if failures else 0)
