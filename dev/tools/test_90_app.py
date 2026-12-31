"""Tests of 9.0, the UE AgentKit app (src/agentkit/app.py, projects.py; gui.run_pipe; the overlay as a tab; uak's
way to the app) and its Windows installer (tools/build_installer.sh, tools/installer/).

The owner: "can we rework this project to make it into an actual application where it detects your unreal projects
(or you can set an additional directory for it to check) you can select your unreal project and it gives the option
to do the agentkit setup (or update, check up, etc.) or to open the agentkit overlay manually (which would be another
tab of this application) where a home icon would be in the top left corner to take you back to the "project select"
area. if the user happes to have multiple projects open at once it adds another tab to this application rather than
adding a new window for the agentkit overlay. for this advance it to v9."

Usage: python3 -I test_90_app.py [SRC_TREE]   (prints 'ok   <check>' or 'FAIL <check>' per check, 'FAILURES: N' last)
The real window needs a Python with tkinter and Xvfb (skipped without them); the installer needs makensis and
mingw-w64 (skipped without them).
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(HERE)
import testpaths  # noqa: E402
SRC = testpaths.src_tree(sys.argv)
FAILS = []
WORK = testpaths.work_dir("test_90_")


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        FAILS.append(name)
        if detail != "":
            print("     %s" % (detail,))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return default


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def agentkit():
    if os.path.join(SRC, "src") not in sys.path:
        sys.path.insert(0, os.path.join(SRC, "src"))
    import agentkit.projects as projects
    import agentkit.app as app
    return projects, app


def uproject(path, engine="5.7"):
    write(path, json.dumps({"FileVersion": 3, "EngineAssociation": engine, "Modules": []}))
    return path


def tk_python():
    for exe in [sys.executable] + [shutil.which(n) or "" for n in ("python3.12", "python3.13", "python3.11",
                                                                   "python3")]:
        if exe and subprocess.run([exe, "-I", "-c", "import tkinter"], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL).returncode == 0:
            return exe
    return ""


_BUNDLE = []


def bundle():
    """A test copy of the setup file built from the tree (never recorded as a release)."""
    if not _BUNDLE:
        out = os.path.join(WORK, "ue_agentkit_setup.cmd")
        p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "bundle.py"), SRC, out, "--no-record"],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        _BUNDLE.append(out if p.returncode == 0 and os.path.isfile(out) else "")
    return _BUNDLE[0]


PROBE_93 = r'''
import json, os, sys, time
src, apphome, docs = sys.argv[1:4]
sys.path.insert(0, os.path.join(src, "src"))
os.environ["UAK_APP_HOME"] = apphome
from agentkit import app as appmod, projects
import tkinter as tk, tkinter.font as tkfont
root = tk.Tk()
root.geometry("900x620+50+40")
ovmod = appmod.load_overlay(apphome)
A = appmod.App(root, tk, tkfont, ovmod, apphome, projects.load_settings(apphome), ["x"], None)
out = {}

def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        root.update()
        time.sleep(0.02)

class Ev(object):
    def __init__(self, x, y, xr, yr):
        self.x, self.y, self.x_root, self.y_root, self.widget = x, y, xr, yr, root

pump(2.0)
s = A.scale()
out["frame"] = [A.frameless, bool(root.overrideredirect()), A.corner_keys(False), A.corner_keys(True),
                abs(A.corner.winfo_width() - (28 + 3 * 36) * s) < 2, A.edge is not None,
                list(A._pads()) == [A.edge_w(), 1, A.edge_w()], appmod.ButtonHost(A).minimized,
                sorted(k for k in ("corner", "min", "max", "close_app", "drag") if k in appmod.APP_HELP)]
by = dict((p.name, p) for p in A.projects)
t = A.open_tab(by["Alpha"], focus=True)
pump(0.8)
ov = t.ov
W, s1 = ov.geo[2], ov.scale()
cw = A.corner_width(False)
out["tab"] = [abs(ov._top_buttons()[0][1] - (W - cw - 26 * s1)) < 1, A.corner.winfo_ismapped(),
              abs(A.corner.winfo_width() - cw) < 2]
# an empty part of the overlay's top bar moves the window; a double-click there maximizes it
xb = [x for x in range(int(A.tabs_width()) + 60, int(W), 6) if ov._zone(x, 5 * s1) == "bar"][0]
x0, y0 = root.winfo_x(), root.winfo_y()
ov._press(Ev(xb, 5, 300, 300))
ov._move(Ev(xb + 20, 15, 320, 310))
ov._move(Ev(xb + 40, 25, 340, 320))
ov._release(Ev(xb + 40, 25, 340, 320))
pump(0.3)
out["moved"] = [root.winfo_x() - x0, root.winfo_y() - y0, A.move_drag is None]
size0 = [root.winfo_width(), root.winfo_height()]
ov.click_zone = "bar"
ov._double(Ev(xb, 5, 0, 0))
pump(0.5)
box = ovmod.Overlay.screen_box(A, 0, 0, 10, 10)
out["max"] = [A.maximized, root.winfo_width() == box[2] - box[0], root.winfo_height() == box[3] - box[1],
              list(A._pads()) == [0, 0, 0], A.move_start(10, 10) is False]
A.toggle_max()
pump(0.5)
out["unmax"] = [A.maximized, [root.winfo_width(), root.winfo_height()] == size0, root.winfo_x() - x0,
                root.winfo_y() - y0]
# the edge makes the window larger
w0, h0 = root.winfo_width(), root.winfo_height()
zones = [A._edge_zone(w0 // 2, h0 - 2), A._edge_zone(2, h0 // 2), A._edge_zone(w0 - 2, h0 - 2), A._edge_zone(w0 - 2, 200)]
A._edge_press(Ev(w0 - 2, h0 // 2, 1000, 500))
A._edge_move(Ev(w0 - 2, h0 // 2, 1060, 500))
A._edge_release(None)
pump(0.3)
A._edge_press(Ev(w0 // 2, h0 - 2, 600, 900))
A._edge_move(Ev(w0 // 2, h0 - 2, 600, 940))
A._edge_release(None)
pump(0.3)
out["resize"] = [root.winfo_width() - w0, root.winfo_height() - h0, zones]
big_h = root.winfo_height()
# 9.4: the small view (9.1 to 9.3's "bar" reads as it): the row stays whole; never maximized
ov.set_view("bar")
pump(0.8)
out["collapsed"] = [A.corner.winfo_ismapped(), A.corner_keys(), A.strip.winfo_ismapped(),
                    root.winfo_height() == A.short_h("small") + 1 + A.edge_w(), A.view,
                    A._edge_zone(root.winfo_width() // 2, root.winfo_height() - 1)]
A.toggle_max()
pump(0.2)
out["collapsed_max"] = A.maximized
ov.set_view("full")
pump(0.8)
out["expanded_h"] = root.winfo_height() == big_h
# 9.4: maximized, then the small view: the window's size and place before maximizing, as short as the headline
before = [root.winfo_width(), root.winfo_x(), root.winfo_y()]
A.toggle_max()
pump(0.5)
ov.set_view("small")
pump(0.8)
ms = [A.maximized, [root.winfo_width(), root.winfo_x(), root.winfo_y()] == before,
      root.winfo_height() == A.short_h("small") + 1 + A.edge_w()]
ov.set_view("full")
pump(0.8)
out["max_small"] = ms + [root.winfo_height() == big_h, root.winfo_width() == before[0]]
# 9.4: fade when the mouse is near (the pointer is made up: the window asks for it)
P = [(5000, 5000)]
root.winfo_pointerxy = lambda: P[0]
inside = lambda: (root.winfo_x() + 300, root.winfo_y() + 300)
A.set_fade(True)
on_at_first = [A.fade, A.pinned, A.fading]
P[0] = inside()
pump(0.5)
held = [A.fading, root.winfo_height() == big_h]            # switched on from the menu: it stays until the pointer leaves
P[0] = (5000, 5000)
pump(0.5)
P[0] = inside()
pump(0.6)
faded = [A.fading, root.winfo_height() == A.row_h() + 2, A.strip.winfo_ismapped(), A.corner.winfo_ismapped(),
         t.body_hidden(), projects.load_settings(apphome).get("fade")]
pump(0.5)
still = [A.fading, root.winfo_height() == A.row_h() + 2]   # the pointer over where the page was: it stays away
A.pin()                                                     # a click on the top row
pump(0.5)
pinned = [A.fading, root.winfo_height() == big_h]
P[0] = (5000, 5000)
pump(0.5)
P[0] = inside()
pump(0.6)
again = [A.fading, A.pinned]
A.show_home()
pump(0.5)
home = [A.collapsed(), root.winfo_height() == big_h]       # the home page never fades
A.show_tab(t)
pump(0.5)
home.append([A.fading, A.pinned])                           # a tab just picked shows its page
A.set_fade(False)
pump(0.5)
off = [A.fading, root.winfo_height() == big_h]
P[0] = (5000, 5000)
out["fade"] = [on_at_first, held, faded, still, pinned, again, home, off]
# minimize: the taskbar button's posted minimize (Windows), else a frame for the time it is away
class FB(object):
    def __init__(self, ok, ic):
        self.ok, self.ic, self.asked = ok, ic, 0
    def minimize(self):
        self.asked += 1
        return self.ok
    def iconic(self):
        return self.ic
    def round(self, *a, **k):
        pass
    def destroy(self):
        pass
    def forget_window(self):
        FB.forgot += 1
FB.forgot = 0
A.button = FB(True, True)
A.minimize()
pump(1.2)
out["min_posted"] = [A.button.asked, A.framed_min]
A.button = FB(True, False)
A.minimize()
A.min_asked = time.time() - 5       # a moment later: not minimized by then (a screen without a window manager
A._minimize_check()                 # shows it again at once, so it is looked at here)
mid = [A.framed_min, bool(root.overrideredirect()), appmod.ButtonHost(A).minimized]
A.button = FB(False, False)         # (a button that is there, so it can let go of the window again)
A.raise_window()
pump(1.0)
out["min_framed"] = mid + [A.framed_min, bool(root.overrideredirect())]
out["forgot"] = FB.forgot
before = "%dx%d+%d+%d" % (root.winfo_width(), root.winfo_height(), root.winfo_x(), root.winfo_y())
A.toggle_max()
pump(0.3)
A.quit()
st = projects.load_settings(apphome)
out["saved"] = [st.get("maximized"), st.get("geometry") == before]
print(json.dumps(out))
'''

PROBE_94 = r'''
import json, os, sys, time, types
src, apphome, mode = sys.argv[1:4]
sys.path.insert(0, os.path.join(src, "src"))
os.environ["UAK_APP_HOME"] = apphome
from agentkit import app as appmod, projects
out_path = os.path.join(apphome, "probe_result.json")
sys.stdout = sys.stderr = None              # as pythonw.exe runs the installed app: no console
result = {}
if mode == "run":
    os.makedirs(os.path.join(apphome, "requests"), exist_ok=True)
    old = os.path.join(apphome, "requests", "0-installer-quit.json")     # as the installer left it, before this start
    open(old, "w").write('{"quit": true}')
    os.utime(old, (time.time() - 60, time.time() - 60))
    real_init = appmod.App.__init__
    def init(self, *a, **k):
        real_init(self, *a, **k)
        real_find = self.find_project
        def find(folder):
            if folder == "/unreadable":
                raise PermissionError("a folder the app may not read")
            return real_find(folder)
        self.find_project = find
        def two():
            projects.write_request(apphome, {"open": "/unreadable"})
            time.sleep(0.01)
            projects.write_request(apphome, {"show": True})
        shown = []
        real_raise = self.raise_window
        self.raise_window = lambda: (shown.append(1), real_raise())[1]
        result["shown"] = shown
        self.root.after(400, two)
        for ms in (900, 950, 1000):     # the same error three times: said once in full, then counted
            self.root.after(ms, lambda: (_ for _ in ()).throw(ValueError("a click that went wrong")))
        self.root.after(1600, lambda: projects.write_request(apphome, {"quit": True}))
    appmod.App.__init__ = init
    code = appmod.main(types.SimpleNamespace(open_project=None, launcher=None), "setup.cmd")
    result["code"] = code
elif mode == "overlay_fails":
    def boom(home):
        raise OSError("the overlay's file is held by another program")
    appmod.load_overlay = boom
    result["code"] = appmod.main(types.SimpleNamespace(open_project=None, launcher=None), "setup.cmd")
import faulthandler
result["fault"] = faulthandler.is_enabled()
result["stderr_is_log"] = sys.stderr is not None and getattr(sys.stderr, "name", "").endswith("app.log")
log_path = os.path.join(apphome, "app.log")
result["log"] = open(log_path, encoding="utf-8").read() if os.path.isfile(log_path) else ""
open(out_path, "w").write(json.dumps(result))
'''

def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


# -- finding projects ------------------------------------------------------------------------------------------------
def t_detect():
    print("\n== 9.0: the projects the app finds")
    projects, _app = agentkit()
    ue5 = ('[/Script/UnrealEd.EditorSettings]\n'
           'RecentlyOpenedProjectFiles=(ProjectName="C:/Work/Ascension/Ascension.uproject",LastOpenTime=2026.11.15-16.38.53)\n'
           'RecentlyOpenedProjectFiles=(ProjectName="",LastOpenTime=0001.01.01-00.00.00)\n'
           '-RecentlyOpenedProjectFiles=(ProjectName="C:/Old/Old.uproject",LastOpenTime=2020.01.01-00.00.00)\n'
           'CreatedProjectPaths=D:/Made\n')
    ue4 = '[/Script/UnrealEd.EditorSettings]\nRecentlyOpenedProjectFiles="D:\\Shooter\\Shooter.uproject"\n'
    got5, got4, made = projects.parse_recent(ue5), projects.parse_recent(ue4), projects.parse_created(ue5)
    import calendar
    check("P90-1 Unreal's recent projects are read in UE5's form (the path and the time it was opened, in UTC) and "
          "UE4's (the path; quotes and backslashes allowed); empty entries and removals (-) are left out; the folders "
          "projects were made in (CreatedProjectPaths) too",
          got5 == [("C:/Work/Ascension/Ascension.uproject", float(calendar.timegm((2026, 11, 15, 16, 38, 53, 0, 0, 0))))]
          and got4 == [("D:/Shooter/Shooter.uproject", 0.0)] and made == [os.path.normpath("D:/Made")],
          (got5, got4, made))
    # a made-up Windows user: Unreal's settings of two engine versions, the launcher's, Documents, an added folder
    base = os.path.join(WORK, "detect")
    local, user = os.path.join(base, "local"), os.path.join(base, "user")
    a = uproject(os.path.join(base, "work", "Ascension", "Ascension.uproject"))
    b = uproject(os.path.join(base, "old", "Shooter", "Shooter.uproject"), engine="4.27")
    c = uproject(os.path.join(base, "made", "Racer", "Racer.uproject"))
    d = uproject(os.path.join(base, "launcher", "Puzzle", "Puzzle.uproject"))
    e = uproject(os.path.join(user, "Documents", "Unreal Projects", "Sandbox", "Sandbox.uproject"))
    deep_ok = uproject(os.path.join(base, "added", "a", "b", "Deep", "Deep.uproject"))
    uproject(os.path.join(base, "added", "a", "b", "c", "d", "e", "TooDeep", "TooDeep.uproject"))
    uproject(os.path.join(base, "added", "Game", "Intermediate", "Hidden", "Hidden.uproject"))
    uproject(os.path.join(base, "added", "Game", "Game.uproject"))
    uproject(os.path.join(base, "added", "Game", "Plugins", "Inner", "Inner.uproject"))
    write(os.path.join(local, "UnrealEngine", "5.4", "Saved", "Config", "WindowsEditor", "EditorSettings.ini"),
          '[/Script/UnrealEd.EditorSettings]\nRecentlyOpenedProjectFiles=(ProjectName="%s",LastOpenTime='
          '2026.11.20-10.00.00)\nRecentlyOpenedProjectFiles=(ProjectName="%s",LastOpenTime=2026.11.01-10.00.00)\n'
          'CreatedProjectPaths=%s\n' % (a.replace("\\", "/"), os.path.join(base, "gone", "Gone.uproject"),
                                        os.path.join(base, "made")))
    write(os.path.join(local, "UnrealEngine", "4.27", "Saved", "Config", "Windows", "EditorSettings.ini"),
          "[/Script/UnrealEd.EditorSettings]\nRecentlyOpenedProjectFiles=%s\n" % b)
    write(os.path.join(local, "EpicGamesLauncher", "Saved", "Config", "Windows", "GameUserSettings.ini"),
          "[Launcher]\nCreatedProjectPaths=%s\n" % os.path.join(base, "launcher"))
    env = {"LOCALAPPDATA": local, "USERPROFILE": user}
    found = projects.find_projects([os.path.join(base, "added")], env=env, platform="win32")
    names = [p.name for p in found]
    srcs = {p.name: sorted(p.sources) for p in found}
    check("P90-2 the projects found on a made-up Windows: Unreal's recent ones (UE5 and UE4 settings, newest first; a "
          "file that is gone is left out), the folders projects were made in (Unreal's and the Epic Games "
          "Launcher's, one level down), Documents/Unreal Projects, and an added folder down to 4 levels; never "
          "inside a project folder, Intermediate or Plugins, nor deeper than 4 levels",
          names[:1] == ["Ascension"] and sorted(names) == sorted(["Ascension", "Shooter", "Racer", "Puzzle", "Sandbox",
                                                                  "Deep", "Game"]) and
          srcs["Ascension"] == ["recent"] and srcs["Racer"] == ["created"] and srcs["Puzzle"] == ["created"] and
          srcs["Sandbox"] == ["documents"] and srcs["Deep"] == ["added"] and
          [p.engine for p in found if p.name == "Shooter"] == ["4.27"], (names, srcs))
    del c, d, e, deep_ok
    mac = projects.recent_files(env={}, platform="darwin")
    plat = projects.user_settings_dir(env={}, platform="darwin")
    check("P90-2b macOS: Unreal's settings are under ~/Library/Application Support/Epic (the engine's "
          "UserSettingsDir); Linux under ~/.config/Epic",
          plat.endswith(os.path.join("Library", "Application Support", "Epic")) and isinstance(mac, list) and
          projects.user_settings_dir(env={}, platform="linux").endswith(os.path.join(".config", "Epic")), plat)
    # what AgentKit says about a project
    proj = os.path.join(base, "status")
    p = projects.Project(uproject(os.path.join(proj, "None", "None.uproject"))).read()
    states = [p.status("9.0")]
    for v in ("8.3", "9.0", "9.1"):
        q = projects.Project(uproject(os.path.join(proj, "V" + v.replace(".", ""), "P.uproject")))
        write(os.path.join(q.dir, "AgentKit", "project.json"), json.dumps({"generator_version": v}))
        states.append(q.read().status("9.0"))
    bad = projects.Project(uproject(os.path.join(proj, "Bad", "Bad.uproject")))
    write(os.path.join(bad.dir, "AgentKit", "project.json"), "{ broken")
    states.append(bad.read().status("9.0"))
    order = [projects.version_tuple(v) for v in ("7.99", "7.991", "8.0", "8.1", "8.3", "9.0")]
    check("P90-3 what the list says of each project: not set up, an update to 9.0 (set up by 8.3), up to date, set "
          "up by a newer kit, or that AgentKit/project.json cannot be read; versions are read as decimal numbers "
          "(7.991 after 7.99)",
          [s[0] for s in states] == ["none", "older", "current", "newer", "unknown"] and
          states[1][1] == "Update available (8.3 to 9.0)" and order == sorted(order) and order[0] < order[1],
          states)


def t_files():
    print("\n== 9.0: the app's folder, its requests and its lock")
    projects, app = agentkit()
    homes = [projects.app_home({"LOCALAPPDATA": "C:/L"}, "win32"), projects.app_home({}, "darwin"),
             projects.app_home({"XDG_DATA_HOME": "/x"}, "linux"), projects.app_home({"UAK_APP_HOME": "/t"}, "win32")]
    check("P90-4 the app's folder: %LOCALAPPDATA%\\UE AgentKit, ~/Library/Application Support/UE AgentKit, "
          "$XDG_DATA_HOME/ue-agentkit; UAK_APP_HOME stands in for it",
          homes[0] == os.path.join("C:/L", "UE AgentKit") and homes[1].endswith(
              os.path.join("Application Support", "UE AgentKit")) and homes[2] == os.path.join("/x", "ue-agentkit")
          and homes[3] == "/t", homes)
    home = os.path.join(WORK, "apphome")
    projects.write_request(home, {"open": "/a"})
    time.sleep(0.01)
    projects.write_request(home, {"open": "/b", "focus": True})
    write(os.path.join(home, "requests", "9999-damaged.json"), "{ no")
    taken = projects.take_requests(home)
    left = os.listdir(os.path.join(home, "requests"))
    projects.save_settings(home, {"folders": ["/x", 3], "open": ["/p"], "on_top": True})
    settings = projects.load_settings(home)
    projects.register(home, ["/app/UE AgentKit.exe"])
    reg = json.loads(read(os.path.join(home, "app.json")) or "{}")
    lock = projects.Lock(os.path.join(home, "app.lock"))
    second = projects.Lock(os.path.join(home, "app.lock"))
    held = (lock.held, second.held, projects.lock_free(os.path.join(home, "app.lock")))
    lock.release()
    check("P90-5 requests to the app are files read oldest first and removed (a damaged one too); the settings keep "
          "the added folders (text only) and the open tabs; app.json names the command that starts the app; one "
          "app at a time (the lock)",
          taken == [{"open": "/a"}, {"open": "/b", "focus": True}] and left == [] and settings["folders"] == ["/x"]
          and settings["open"] == ["/p"] and settings["on_top"] is True and
          reg.get("command") == ["/app/UE AgentKit.exe"] and held == (True, False, False) and
          projects.lock_free(os.path.join(home, "app.lock")), (taken, left, settings, reg, held))
    ns = types.SimpleNamespace(launcher=None)
    cmd = app.app_command(ns, "/kit/ue_agentkit_setup.cmd", exe="/usr/bin/python3")
    launcher = os.path.join(WORK, "UE AgentKit.exe")
    write(launcher, "")
    cmd2 = app.app_command(types.SimpleNamespace(launcher=launcher), "/kit/x.cmd")
    # a second start hands its request to the app that runs and ends
    lock = projects.Lock(os.path.join(home, "app.lock"))
    old = os.environ.get("UAK_APP_HOME")
    os.environ["UAK_APP_HOME"] = home
    try:
        rc = app.main(types.SimpleNamespace(open_project=os.path.join(WORK, "SomeProject"), launcher=None), None)
    finally:
        lock.release()
        if old is None:
            os.environ.pop("UAK_APP_HOME", None)
        else:
            os.environ["UAK_APP_HOME"] = old
    handed = projects.take_requests(home)
    check("P90-6 how a project's uak starts the app: the installed UE AgentKit.exe, else this Python with the setup "
          "file and --app; a second start while the app runs hands its project to it (a request) and ends",
          cmd == ["/usr/bin/python3", "-I", "-X", "utf8", "/kit/ue_agentkit_setup.cmd", "--app"] and
          cmd2 == [launcher] and rc == 0 and handed == [{"open": os.path.join(WORK, "SomeProject"), "focus": True}],
          (cmd, cmd2, rc, handed))


def t_uak_route():
    print("\n== 9.0: a project's uak opens its overlay as a tab of the app")
    uak = load("uak90", os.path.join(SRC, "content", "runtime", "uak.py"))
    home = os.path.join(WORK, "apphome_uak")
    proj = os.path.join(WORK, "routeproj")
    p = types.SimpleNamespace(dir=proj, local_dir=os.path.join(proj, "AgentKit", ".local"))
    spawned = []
    uak.spawn_detached = lambda cmd, **kw: spawned.append(cmd) or 1
    old = {k: os.environ.get(k) for k in ("UAK_APP_HOME", "UAK_NO_APP")}
    os.environ["UAK_APP_HOME"] = home
    os.environ.pop("UAK_NO_APP", None)
    try:
        none = (uak.app_command(), uak.app_open(p))
        exe = os.path.join(WORK, "fakeapp.exe")
        write(exe, "")
        write(os.path.join(home, "app.json"), json.dumps({"command": [exe]}))
        opened = uak.app_open(p)
        req = [json.loads(read(os.path.join(home, "requests", n))) for n in
               sorted(os.listdir(os.path.join(home, "requests")))]
        routed = uak.overlay_launch(p)
        gone = os.path.join(WORK, "moved.cmd")
        write(os.path.join(home, "app.json"), json.dumps({"command": [exe, "-I", gone, "--app"]}))
        moved = uak.app_command()
        write(os.path.join(home, "app.json"), json.dumps({"command": [exe]}))
        os.environ["UAK_NO_APP"] = "1"
        off = uak.app_command()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    check("P90-7 with the app (app.json names a program that is there) `uak overlay` and the session start ask it "
          "for the project's tab: a request {open, focus} and, the app not running, the app started with --open; "
          "without it (no app.json, a setup file that was moved, UAK_NO_APP) the project's own window as before",
          none == (None, (False, "no app")) and opened == (True, "app") and
          req[:1] == [{"open": proj, "focus": True}] and spawned[:1] == [[exe, "--open", proj]] and
          routed == (True, "app") and moved is None and off is None, (none, opened, req, spawned, routed, moved))
    text = read(os.path.join(SRC, "content", "runtime", "uak.py"))
    check("P90-8 while the app has a project's tab it holds the project's overlay.lock: every kit version's uak sees "
          "\"the overlay is open\" and asks it to come forward (overlay.show), which the tab answers",
          "return _lock_held(os.path.join(project.local_dir, \"overlay.lock\"))" in text and
          "overlay.lock" in read(os.path.join(SRC, "src", "agentkit", "app.py")))
    start = text.split("if overlay_on(p):           # 6.3: the overlay window comes with every session", 1)[-1][:700]
    check("P90-8b an agent's session start asks the app for its project's tab every time (opened, or brought to the "
          "front with the window: the owner's choice); without the app the project's window starts when it is not open",
          "app_open(p, focus=True, auto=True" in start and
          start.index("app_command()") < start.index("overlay_launch(p)") and
          "elif not overlay_running(p):" in start, start[:300])
    os.environ["UAK_APP_HOME"] = home
    try:
        first = uak.app_auto_open()
        for n in os.listdir(os.path.join(home, "requests")):
            os.remove(os.path.join(home, "requests", n))
        uak.app_open(p, focus=True, auto=True)
        req = [json.loads(read(os.path.join(home, "requests", n))) for n in os.listdir(os.path.join(home, "requests"))]
        write(os.path.join(home, "settings.json"), json.dumps({"auto_open": False, "folders": []}))
        off = uak.app_auto_open()
        write(os.path.join(home, "settings.json"), "{ not json")
        broken = uak.app_auto_open()
    finally:
        if old["UAK_APP_HOME"] is None:
            os.environ.pop("UAK_APP_HOME", None)
        else:
            os.environ["UAK_APP_HOME"] = old["UAK_APP_HOME"]
    check("P102-7 a session's start reads the app's one switch (settings.json \"auto_open\": false) before it asks "
          "for the tab: off, it asks for nothing and starts no window (app, or the project's own); a settings file "
          "that is missing or damaged counts as on. Its request says that it comes from a session's start",
          first is True and off is False and broken is True and req == [{"open": proj, "focus": True, "auto": True}]
          and start.index("if not app_auto_open():") < start.index("app_command()"), (first, off, broken, req))


def t_pipe():
    print("\n== 9.0: setup as a program of its own for the app (--pipe-ui)")
    setup = bundle()
    if not setup:
        check("P90-9 the test setup file builds", False)
        return
    proj = os.path.join(WORK, "pipeproj")
    testpaths.copy_fixture(os.path.join(testpaths.FIXTURES, "proj_template"), proj)
    engine = os.path.join(testpaths.FIXTURES, "UE_5.7")
    uproj = [n for n in os.listdir(proj) if n.endswith(".uproject")][0]
    base = [sys.executable, "-I", "-X", "utf8", setup, "--pipe-ui", "--project", os.path.join(proj, uproj),
            "--engine", engine]
    env = dict(os.environ, UAK_NO_APP="1")
    p = subprocess.run(base + ["--yes", "--agents", "claude"], cwd=proj, input="", stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=300, env=env, universal_newlines=True)
    lines = [ln for ln in p.stdout.splitlines() if ln.strip()]
    docs = []
    for ln in lines:
        try:
            docs.append(json.loads(ln))
        except ValueError:
            docs.append(None)
    made = json.loads(read(os.path.join(proj, "AgentKit", "project.json")) or "{}").get("generator_version")
    check("P90-9 setup run by the app talks in JSON lines only (its lines, its end), and does its work: the project is "
          "set up by this version",
          p.returncode == 0 and docs and None not in docs and docs[-1] == {"t": "done", "code": 0} and
          any(d.get("t") == "line" for d in docs) and made == testpaths.tree_version(SRC),
          (p.returncode, [ln[:100] for ln in lines[-3:]], made, p.stderr[-300:]))
    proc = subprocess.Popen(base, cwd=proj, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=env, universal_newlines=True, bufsize=1)
    asked, done = None, None
    deadline = time.time() + 120
    while time.time() < deadline:
        line = proc.stdout.readline()
        if not line:
            break
        doc = json.loads(line)
        if doc.get("t") == "ask" and asked is None:
            asked = doc
            proc.stdin.write('{"cancel": true}\n')
            proc.stdin.flush()
        elif doc.get("t") == "done":
            done = doc
            break
    proc.wait(30)
    check("P90-10 a question comes as {t: ask, kind, question, kw} and waits; the app's Cancel ({cancel: true}) stops "
          "setup there (code 130)", asked is not None and asked.get("kind") in ("choice", "multi", "yesno", "text",
                                                                               "number") and
          done == {"t": "done", "code": 130}, (asked, done))


PROBE = r'''
import json, os, sys, time
src, apphome, docs = sys.argv[1:4]
sys.path.insert(0, os.path.join(src, "src"))
os.environ["UAK_APP_HOME"] = apphome
from agentkit import app as appmod, projects
import tkinter as tk, tkinter.font as tkfont
root = tk.Tk()
root.geometry("900x620+50+40")
ovmod = appmod.load_overlay(apphome)
A = appmod.App(root, tk, tkfont, ovmod, apphome, projects.load_settings(apphome), ["x"], None)
out = {}

def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        root.update()
        time.sleep(0.02)

pump(2.0)
out["found"] = sorted((p.name, p.status()[0]) for p in A.projects)
by = dict((p.name, p) for p in A.projects)
lock_of = lambda name: os.path.join(by[name].dir, "AgentKit", ".local", "overlay.lock")
t1 = A.open_tab(by["Alpha"], focus=True)
pump(0.5)
out["one"] = [len(A.tabs), A.current is t1, projects.lock_free(lock_of("Alpha")), str(t1.frame.winfo_toplevel())]
projects.write_request(apphome, {"open": by["Beta"].dir, "focus": True})
pump(1.2)
out["two"] = [len(A.tabs), A.current is not None and A.current.project.name, [t.project.name for t in A.tabs],
              [w.winfo_class() for w in root.winfo_children() if w.winfo_class() == "Toplevel" and w.winfo_ismapped()]]
out["not_set_up"] = A.open_tab(by["Gamma"], focus=True) is None and len(A.tabs) == 2
A.show_home()
pump(0.3)
out["home"] = [A.current is None, A.home_page.winfo_ismapped() == 1]
# 9.5: the side panel's buttons
def side(kind):
    return [(("overlay" if b is A.b_overlay else "setup"), blue, b.cget("bg") == appmod.ACCENT, b.winfo_manager())
            for b, blue in A._side_buttons(kind)]
labels95 = []
class M95(object):
    def __init__(self, *a, **k):
        pass
    def add_command(self, label="", **k):
        labels95.append(label)
    def add_separator(self):
        pass
    def tk_popup(self, *a):
        pass
    def grab_release(self):
        pass
keep_menu = A.tk.Menu
A.tk.Menu = M95
A.more_menu()
A.tk.Menu = keep_menu
# 9.6: the update's line (the release page is a made-up file here)
rel = {"version": "99.0"}
api = os.path.join(apphome, "latest.json")
def ask(tag, manual):
    rel["version"] = tag
    open(api, "w").write(json.dumps(rel))
    os.environ["UAK_UPDATE_API"] = "file://" + api
    A.check_updates(manual=manual)
    pump(1.2)
    return [A.update_bar.winfo_manager(), A.update_label.cget("text")[:44], A.b_update.winfo_manager() and
            A.b_update.cget("text")]
u1 = ask("v99.0", False)
A._update_say("")
u2 = ask("v" + appmod.VERSION, False)
u3 = ask("v" + appmod.VERSION, True)
os.environ["UAK_UPDATE_API"] = "file://" + api + ".gone"
A.check_updates(manual=True)
pump(1.2)
u4 = [A.update_label.cget("text")[:30], A.b_update.cget("text")]
A._update_say("")
out["update96"] = [u1, u2, u3, u4, A.can_install({"url": "u", "sha256": "s"}),
                   isinstance(projects.load_settings(apphome).get("update_checked"), float)]
saved_geo_upd = A.root.geometry()
fit_rows = []
for umode, umsg in (("update", "UE AgentKit 99.0 is ready (you have %s). Update now closes the app, installs it and opens the app again." % appmod.VERSION),
                    ("page", "UE AgentKit 99.0 is online (you have %s). Get it from the download page." % appmod.VERSION)):
    A._update_say(umsg, umode)
    for uw in (980, 720, 440, 320):
        A.root.geometry("%dx680+20+20" % uw)
        pump(0.08)
        bar = A._bar()
        bu, bc, bl = bar["b_update"], bar["b_close"], bar["label"]
        fit_rows.append([umode, uw, bar["mode"][0],
                         bu.winfo_width() >= bu.winfo_reqwidth(),
                         bc.winfo_width() >= bc.winfo_reqwidth(),
                         bl.winfo_width() >= bl.winfo_reqwidth()])
A._update_say("")
A.root.geometry(saved_geo_upd)
pump(0.08)
out["update_btn_fit"] = fit_rows
out["side95"] = [side("current"), A.b_setup.winfo_manager(), side("older"), side("none"), labels95[1:3]]
A._details()
# 9.2: the home page's list: cards in the window's colours (no Windows list or scroll bar); the arrow keys pick
def classes(w):
    found = [w.winfo_class()]
    for ch in w.winfo_children():
        found += classes(ch)
    return found
home_classes = classes(A.home_page)
pl = A.plist
first = A.selected.name if A.selected else None
pl.move(1)
pump(0.1)
second = A.selected.name if A.selected else None
pl.move(-1)
pump(0.1)
out["home92"] = ["Treeview" in home_classes, "Scrollbar" in home_classes or "TScrollbar" in home_classes,
                 [p.name for p, _k, _w in pl.items], first, second, A.selected.name if A.selected else None,
                 isinstance(pl.bar, appmod.gui.ThinBar), pl.index_at(5) == 0, pl.bar.needed()]
# 9.2: new user help on at first; a part's hint shows after the pointer rests
class Ev(object):
    def __init__(self):
        self.x, self.y = 5, 5
        self.x_root, self.y_root = root.winfo_pointerxy()
A.hints.point(Ev(), "refresh")
pump(ovmod.TIP_DELAY + 0.5)
hint_on = bool(A.hints.win is not None and A.hints.win.winfo_children()[0].cget("text") == appmod.APP_HELP["refresh"])
A.hints.hide()
out["help_default"] = [A.help_on, hint_on]
out["top_default"] = A.on_top
asked_top = []
real_attributes = root.attributes
root.attributes = lambda *a: (asked_top.append(list(a)) if a and a[0] == "-topmost" and len(a) > 1 else None,
                              real_attributes(*a))[1]
A.toggle_top()
pump(0.2)
A.toggle_top()
pump(0.2)
root.attributes = real_attributes
out["top"] = [[bool(v) for _k, v in asked_top]]
full = root.winfo_height()
A.show_tab(A.tabs[1])
pump(0.5)
ov1 = A.tabs[1].ov
W1, s1 = ov1.geo[2], ov1.scale()
out["merged"] = [A.strip.winfo_ismapped(), A.corner.winfo_ismapped(), A.strip.winfo_width() == A.tabs_width(),
                 A.strip.winfo_height() == ov1.head_h(), [k for k, _x in ov1._top_buttons()],
                 abs(ov1._top_buttons()[0][1] - (W1 - 54 * s1)) < 1, abs(A.corner.winfo_width() - 28 * s1) < 2]
# the corner's menu
labels = []
class RecMenu(object):
    def __init__(self, *a, **k):
        pass
    def add_command(self, label="", **k):
        labels.append(label)
    def add_cascade(self, label="", menu=None, **k):
        labels.append(label)
    def add_separator(self):
        pass
    def tk_popup(self, *a):
        pass
    def grab_release(self):
        pass
real_menu = A.tk.Menu
A.tk.Menu = RecMenu
A.window_menu(0, 0)
A.tk.Menu = real_menu
out["menu"] = labels
# 9.2: "New user help" off: no hint, every tab's help off, kept; the overlay's own menu item is the app's
A.set_help(False)
pump(0.2)
A.hints.point(Ev(), "refresh")
pump(ovmod.TIP_DELAY + 0.5)
out["help_off"] = [A.hints.win is None, [t.ov.help_on for t in A.tabs], projects.load_settings(apphome).get("help")]
A.hints.hide()
A.tabs[0].ov.toggle_help()
pump(0.2)
out["help_back"] = [A.help_on, [t.ov.help_on for t in A.tabs], projects.load_settings(apphome).get("help")]
A.set_zoom(1.5 * A._dpi())
pump(0.3)
A.set_fit(True)
pump(0.3)
out["all_tabs"] = [[round(t.ov.zoom, 3) for t in A.tabs], [t.ov.fit_all for t in A.tabs], A.strip.winfo_height(),
                   A.tabs[1].ov.head_h()]
A.set_zoom(A._dpi())
A.set_fit(False)
pump(0.3)
A.tabs[1].ov.set_view("small")       # 9.1: the collapsed view (9.0's small view goes there too)
pump(0.6)
small_h = root.winfo_height()
out["collapsed"] = [A.strip.winfo_ismapped(), A.corner.winfo_ismapped(), [t.ov.view for t in A.tabs],
                    [k for k, _x in A.tabs[1].ov._top_buttons()]]
A.show_home()
pump(0.6)
back_h = root.winfo_height()
A.show_tab(A.tabs[1])
pump(0.6)
again_h = root.winfo_height()
A.tabs[1].ov.set_view("full")
pump(0.6)
out["views"] = [full, small_h, A.short_h("small"), back_h, again_h, root.winfo_height(), [t.ov.view for t in A.tabs]]
out["next"] = [A.tabs[1].ov.next_view(), ovmod.Overlay.SMALL_H]
boxes, end = A._tab_boxes(width=300)        # a narrow window: every tab is still there
out["tabs_fit"] = [[b[0] for b in boxes], all(b[3] - b[2] >= 30 for b in boxes)]
# overlay.show while another tab is in front: that tab comes forward
A.show_tab(A.tabs[1])
pump(0.2)
open(os.path.join(by["Alpha"].dir, "AgentKit", ".local", "overlay.show"), "w").write("show\n")
pump(1.5)
out["show"] = A.current is not None and A.current.project.name
# the overlay's own "x": the tab closes, its lock goes
A.tabs[0].ov.close()
pump(0.3)
out["closed"] = [[t.project.name for t in A.tabs], projects.lock_free(lock_of("Alpha"))]
# overlay.stop (uak overlay --stop): the tab closes
open(os.path.join(by["Beta"].dir, "AgentKit", ".local", "overlay.stop"), "w").write("stop\n")
pump(1.5)
out["stopped"] = [len(A.tabs), projects.lock_free(lock_of("Beta")), A.current is None]
# setup's page with a made-up setup program: a question, the answer as a JSON line, the end
child = os.path.join(apphome, "fake_setup.py")
open(child, "w").write("import json, sys\n"
    "print(json.dumps({'t': 'line', 'text': 'hello'}), flush=True)\n"
    "print(json.dumps({'t': 'ask', 'kind': 'yesno', 'question': 'Go on?', 'kw': {'default': True}}), flush=True)\n"
    "ans = sys.stdin.readline().strip()\n"
    "print(json.dumps({'t': 'line', 'text': 'got ' + ans}), flush=True)\n"
    "print(json.dumps({'t': 'done', 'code': 0}), flush=True)\n")
page, inner = A.new_page()
run = appmod.SetupRun(A, by["Gamma"], page, inner, "Test", [sys.executable, "-I", child])
A.setup_run = run
A.show_page(page)
run.start()
for _ in range(100):
    pump(0.05)
    if run.win.asked:
        break
out["asked"] = run.win.asked and run.win.asked[1]
run.win.answer(True)
for _ in range(100):
    pump(0.05)
    if run.win.code is not None:
        break
log = run.win.log.get("1.0", "end")
out["setup"] = ["hello" in log, 'got {"answer": true}' in log, run.win.code]
out["setup_bar"] = ["Scrollbar" in classes(page), "Canvas" in classes(page)]
A.show_home()
pump(0.2)
out["home_during_setup"] = A.page is page
run.win.finish()
pump(0.5)
out["after_setup"] = [A.setup_run is None, A.page is A.home_page]
A.open_tab(by["Alpha"], focus=True)
pump(0.3)
# 10.0: the phone companion
import urllib.request, urllib.error, socket as _socket
def cget(path):
    try:
        r = urllib.request.urlopen("http://127.0.0.1:%d%s" % (cport[0], path), timeout=5)
        return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:
        return 0, type(e).__name__
cport = [0]
out["comp_off"] = [A.hub is None, projects.load_settings(apphome).get("companion")]
A.settings["companion_port"] = 18931
A.set_companion(True)
pump(0.6)
cport[0] = A.hub.port if A.hub is not None else 0
bad, good = cget("/state?k=nope"), cget("/state?k=" + (A.hub.token if A.hub else ""))
cdoc = json.loads(good[1]) if good[0] == 200 else {}
out["comp_on"] = [bad[0], good[0], sorted(p["name"] for p in cdoc.get("projects", [])),
                  sorted(t.project.name for t in A.tabs if t.ov is not None), cdoc.get("version") == appmod.VERSION,
                  projects.load_settings(apphome).get("companion"), bool(A.hub and A.hub.wanted())]
out["comp_head"] = [bool(p.get("sessions") and p["sessions"][0].get("head", {}).get("what")) for p in cdoc.get("projects", [])]
A.companion_window()
pump(0.5)
kids = A.hub_win.uak_body.winfo_children() if A.hub_win is not None else []
canv = [w for w in kids if w.winfo_class() == "Canvas"]
entry = [w for w in kids if w.winfo_class() == "Entry"]
out["comp_win"] = [len(canv), bool(canv and len(canv[0].find_all()) > 100),
                   bool(entry and A.hub and entry[0].get() == A.hub.url()),
                   bool(entry and ("?k=" + A.hub.token) in entry[0].get())]
old_code = A.hub.token if A.hub else ""
A.companion_new_code()
pump(0.2)
out["comp_code"] = [cget("/state?k=" + old_code)[0], cget("/state?k=" + (A.hub.token if A.hub else ""))[0],
                    bool(A.hub) and A.hub.token != old_code,
                    projects.load_settings(apphome).get("companion_token") == (A.hub.token if A.hub else None)]
# away from home: the address the phone is given
def win_parts():
    kids = A.hub_win.uak_body.winfo_children() if A.hub_win is not None else []
    entries = [w.get() for w in kids if w.winfo_class() == "Entry"]
    labels = " ".join(str(w.cget("text")) for w in kids if w.winfo_class() in ("Label", "Radiobutton"))
    return len([w for w in kids if w.winfo_class() == "Canvas"]), entries, labels
appmod.companion.tailscale_info = lambda *a, **k: None
A.set_companion_reach("tailscale")
end = time.time() + 5
while A.ts.get("state") != "done" and time.time() < end:
    pump(0.1)
pump(0.5)
n_c, ents, labs = win_parts()
def all_buttons(w):
    found = []
    for c in w.winfo_children():
        if c.winfo_class() == "Button":
            found.append(str(c.cget("text")))
        found += all_buttons(c)
    return found
out["comp_ts_none"] = [n_c, ents, "Tailscale was not found on this PC" in labs,
                       "Look again" in all_buttons(A.hub_win.uak_body) and
                       "Set up Tailscale on this PC" in all_buttons(A.hub_win.uak_body)]
class FakeSetup(object):
    def __init__(self):
        self.state, self.text, self.changed, self.info = "signin", "Sign in to Tailscale in the browser page that opened.", True, None
    def busy(self):
        return self.state in ("installing", "signin")
A.ts_setup = FakeSetup()
pump(0.6)
mid_labels, mid_buttons = win_parts()[2], all_buttons(A.hub_win.uak_body)
A.ts_setup.info = {"ip": "100.99.98.97", "name": "pc.tail9.ts.net", "running": True}
A.ts_setup.state, A.ts_setup.text, A.ts_setup.changed = "done", "Tailscale is on.", True
pump(0.6)
out["comp_setup"] = ["Sign in to Tailscale in the browser page" in mid_labels,
                     "Set up Tailscale on this PC" not in mid_buttons, win_parts()[0],
                     win_parts()[1] == ["http://100.99.98.97:%d/?k=%s" % (A.hub.port, A.hub.token)]]
A.ts_setup = None
appmod.companion.tailscale_info = lambda *a, **k: {"ip": "100.101.102.103", "name": "pc.tail1.ts.net", "running": True}
A.companion_look()
end = time.time() + 5
while (A.ts.get("state") != "done" or A.ts.get("new")) and time.time() < end:
    pump(0.1)
pump(0.5)
n_c, ents, labs = win_parts()
out["comp_ts"] = [n_c, ents == ["http://100.101.102.103:%d/?k=%s" % (A.hub.port, A.hub.token)],
                  "found: pc.tail1.ts.net" in labs, projects.load_settings(apphome).get("companion_reach")]
A.set_companion_reach("custom")
pump(0.3)
n0, ents0, labs0 = win_parts()
A.set_companion_address("not an address!")
pump(0.3)
n1, ents1, labs1 = win_parts()
A.set_companion_address("https://my-pc.trycloudflare.com/")
pump(0.3)
n2, ents2, labs2 = win_parts()
out["comp_custom"] = [n0, "No address yet" in labs0, n1, "not an address" in labs1, n2,
                      ents2[-1] == "https://my-pc.trycloudflare.com/?k=" + A.hub.token,
                      projects.load_settings(apphome).get("companion_address")]
A.set_companion_address("http://my.example.com:8787")
pump(0.3)
out["comp_http"] = "not encrypted" in win_parts()[2]
A.set_companion_reach("home")
pump(0.3)
out["comp_home_again"] = [win_parts()[0], win_parts()[1] == [A.hub.url()]]
A.set_companion(False)
pump(0.3)
sk = _socket.socket()
sk.settimeout(2)
try:
    sk.connect(("127.0.0.1", cport[0]))
    refused = False
except OSError:
    refused = True
finally:
    sk.close()
out["comp_stop"] = [A.hub is None, refused, projects.load_settings(apphome).get("companion")]
try:
    A.hub_win.destroy()
except Exception:
    pass
A.hub_win = None
# 10.2: the Project rules page
from agentkit import hookrules
A.show_home()
A.selected = by["Alpha"]
A._details()
labels95[:] = []
A.tk.Menu = M95
A.more_menu()
A.tk.Menu = keep_menu
A.do_rules()
pump(0.5)
R = A.rules_page
def texts(w):
    got = []
    for c in w.winfo_children():
        if c.winfo_class() in ("Label", "Button"):
            got.append(c.cget("text"))
        got += texts(c)
    return got
t0 = texts(R.body)
out["rules_open"] = [labels95[:1], A.page is R.page, len(R.switches), all(r["on"] for r in R.switches),
                     sorted(R.entries), "Binary assets" in t0, "MCP servers" in t0,
                     sum(1 for t in t0 if t == "On"), sum(1 for t in t0 if t.startswith("Keep this one on.")),
                     [t for t in t0 if t in ("Never touch", "Ask me first", "Never run", "Ask before running")]]
R.entries["never_touch"].insert(0, " Content\\Core\\ ")
R.add("never_touch")
R.entries["never_run"].insert(0, "git   reset --hard")
R.add("never_run")
R.entries["ask_first"].insert(0, "*")
R.add("ask_first")
refused = R.notes["ask_first"].cget("text")
R.entries["never_touch"].insert(0, "Content/Core")
R.add("never_touch")
twice = R.notes["never_touch"].cget("text")
pump(0.2)
t1 = texts(R.body)
on_disk = hookrules.read_custom(by["Alpha"].dir)[0]
out["rules_add"] = [dict(on_disk), refused[:30], twice[:30], "Content/Core" in t1, "git reset --hard" in t1,
                    sum(1 for t in t1 if t == "Remove"), R.said]
R.remove("never_touch", "Content/Core")
pump(0.2)
out["rules_remove"] = [hookrules.read_custom(by["Alpha"].dir)[0]["never_touch"],
                       sum(1 for t in texts(R.body) if t == "Remove")]
R.toggle(next(r for r in R.switches if r["id"] == "binary-assets"))
R.toggle(next(r for r in R.switches if r["id"] == "mcp-servers"))
pump(0.2)
t2 = texts(R.body)
sw = dict((r["id"], r["on"]) for r in hookrules.read_switches(by["Alpha"].dir))
out["rules_switch"] = [sw["binary-assets"], sw["mcp-servers"], sw["version-control"],
                       sum(1 for t in t2 if t == "Off"), [t for t in t2 if t.startswith("! Off, but should")],
                       sum(1 for t in t2 if t.startswith("! This one should stay on.")),
                       [t for t in t2 if "of 15 are off" in t][:1] != []]
asked = []
R.confirm_all_off = lambda: asked.append(1) or False
R.set_all(False)
pump(0.2)
kept = sum(1 for r in hookrules.read_switches(by["Alpha"].dir) if r["on"])
R.confirm_all_off = lambda: asked.append(1) or True
R.set_all(False)
pump(0.2)
none_on = sum(1 for r in hookrules.read_switches(by["Alpha"].dir) if r["on"])
R.set_all(True)
pump(0.2)
all_on = sum(1 for r in hookrules.read_switches(by["Alpha"].dir) if r["on"])
out["rules_all"] = [len(asked), kept, none_on, all_on, R.said]
A.show_home()
pump(0.2)
stays = A.page is R.page
A.rules_done(R)
pump(0.2)
out["rules_close"] = [stays, A.rules_page is None, A.page is A.home_page]
import shutil as _sh
_sh.move(os.path.join(by["Beta"].dir, "AgentKit", "custom", "hooks"), os.path.join(by["Beta"].dir, "AgentKit", "custom", "hooks.away"))
A.selected = by["Beta"]
A.do_rules()
pump(0.3)
t3 = texts(A.rules_page.body)
out["rules_older"] = [any("no rule files yet" in t for t in t3), any(t.startswith("Go back, pick the project") and "Run setup again" in t for t in t3),
                      "On" in t3]
A.rules_done(A.rules_page)
_sh.move(os.path.join(by["Beta"].dir, "AgentKit", "custom", "hooks.away"), os.path.join(by["Beta"].dir, "AgentKit", "custom", "hooks"))
A.selected = by["Alpha"]
A._details()
# 10.2: "never open by itself", one switch for every project
labels[:] = []
A.tk.Menu = RecMenu
A.window_menu(0, 0)
A.tk.Menu = real_menu
auto_label = [m for m in labels if m.startswith("Open a project's overlay by itself")]
hint_on = A.d_hint.cget("text")
A.toggle_auto_open()
hint_off = A.d_hint.cget("text")
n_tabs = len(A.tabs)
projects.write_request(apphome, {"open": by["Beta"].dir, "focus": True, "auto": True})
pump(1.2)
dropped = len(A.tabs) == n_tabs
projects.write_request(apphome, {"open": by["Beta"].dir, "focus": True})
pump(1.2)
by_hand = [t.project.name for t in A.tabs]
A.close_tab(next(t for t in A.tabs if t.project.name == "Beta"))
pump(0.3)
saved_off = projects.load_settings(apphome).get("auto_open")
A.toggle_auto_open()
projects.write_request(apphome, {"open": by["Beta"].dir, "focus": True, "auto": True})
pump(1.2)
opened_again = [t.project.name for t in A.tabs]
A.close_tab(next(t for t in A.tabs if t.project.name == "Beta"))
pump(0.3)
out["auto_open"] = [auto_label, "opens by itself" in hint_on, "does not open by itself" in hint_off, dropped,
                    by_hand, saved_off, projects.load_settings(apphome).get("auto_open"), opened_again]
# 10.2: the check at the start asks at EVERY start; a failed check is tried again and is not "checked"
A.show_tab(A.tabs[0])
pump(0.2)
os.environ.pop("UAK_NO_UPDATE_CHECK", None)
appmod.AUTO_CHECK_RETRY_MS = 250
rel["version"] = "v99.0"
open(api, "w").write(json.dumps(rel))
os.environ["UAK_UPDATE_API"] = "file://" + api
A.settings["update_checked"] = time.time()          # checked a moment ago: 10.1 asked nothing for a day
A.update_news = ""
A._auto_check()
pump(1.2)
labels[:] = []
A.tk.Menu = RecMenu
A.window_menu(0, 0)
A.tk.Menu = real_menu
news = [A.update_news, labels[:1], A.current is not None, A.update_bar.winfo_manager()]
os.environ["UAK_UPDATE_API"] = "file://" + api + ".gone"
stamp = A.settings["update_checked"] = 12345.0
calls = []
real_check = A.check_updates
A.check_updates = lambda manual=True: calls.append(manual) or real_check(manual=manual)
A._auto_check()
pump(3.0)
failed = [list(calls), A.settings.get("update_checked") == stamp, A.update_news]
rel["version"] = "v" + appmod.VERSION
open(api, "w").write(json.dumps(rel))
os.environ["UAK_UPDATE_API"] = "file://" + api
A._auto_check()
pump(1.2)
A.check_updates = real_check
off_calls = len(calls)
A.auto_check = False
A._auto_check()
pump(0.4)
A.auto_check = True
out["auto_check"] = [news, failed, [A.update_news, A.settings.get("update_checked") > stamp],
                     len(calls) == off_calls]
os.environ["UAK_NO_UPDATE_CHECK"] = "1"
A._update_say("")
# 10.3: the review of 10.2
A.show_home()
A.selected = by["Alpha"]
A._details()
dA = by["Alpha"].dir
seal = hookrules.seal_path(dA, apphome)
had_seal = os.path.isfile(seal)
A.do_rules()
pump(0.4)
R = A.rules_page
R.entries["never_touch"].insert(0, "Content")
R.add("never_touch")
R.entries["never_touch"].insert(0, "/Content/Cor")
R.add("never_touch")
R.toggle(next(r for r in R.switches if r["id"] == "mcp-servers"))
pump(0.2)
sealed = hookrules.read_seal(dA, apphome)
t5 = texts(R.body)
out["seal103"] = [had_seal, os.path.isfile(seal), sorted(sealed["off"]), sealed["lists"]["never_touch"],
                  R.changes, sum(1 for t in t5 if t.startswith("! Nothing in the project has this name now")),
                  [t for t in t5 if t.startswith("They hold in:")]]
hookrules.set_switch(dA, "binary-assets", False)            # behind the page's back
hookrules.remove_custom(dA, "never_touch", "Content")
hookrules.add_custom(dA, "never_run", "git clean")
R.fill()
pump(0.2)
t6 = texts(R.body)
changed = [[k for _t, k in R.changes], "! These rules were changed outside this page" in t6,
           "Undo these changes" in t6, "Accept them" in t6]
R.undo()
pump(0.2)
undone = [R.changes, hookrules.read_custom(dA)[0]["never_touch"], hookrules.read_custom(dA)[0]["never_run"],
          sorted(hookrules.files_state(dA)[0]), R.said]
hookrules.add_custom(dA, "never_run", "git clean")
R.fill()
R.accept()
pump(0.2)
out["outside103"] = [changed, undone, R.changes, hookrules.read_seal(dA, apphome)["lists"]["never_run"], R.said]
blocker = os.path.join(dA, "AgentKit", "custom", "hooks", "snapshots.json")
os.remove(blocker)
os.mkdir(blocker)
R.toggle(next(r for r in R.switches if r["id"] == "snapshots"))
pump(0.2)
one = [R.said, R.state.cget("anchor"), R.state.winfo_width() > 300, R.state.cget("wraplength") > 200]
R.confirm_all_off = lambda: True
R.set_all(False)
pump(0.2)
out["notsaved103"] = [one, R.said, sorted(hookrules.files_state(dA)[0]),
                      [n for n in os.listdir(os.path.dirname(blocker)) if ".tmp" in n]]
os.rmdir(blocker)
hookrules.set_switch(dA, "snapshots", True)
R.fill()
# the update's line on the rules page
A.update_release = {"version": "99.0"}
A.update_news = "99.0"
A._update_say("UE AgentKit 99.0 is online (you have %s). Get it from the download page." % appmod.VERSION, "page")
pump(0.3)
on_rules = [A.page is R.page, A.update_bar.winfo_ismapped(), A.update_bar.master is R.page.uak_inner]
A.b_update_close.invoke()
pump(0.2)
closed = A.update_bar.winfo_manager()
commands = []
class CmdMenu(RecMenu):
    def add_command(self, label="", command=None, **k):
        commands.append((label, command))
A.tk.Menu = CmdMenu
A.window_menu(0, 0)
A.tk.Menu = real_menu
commands[0][1]()
pump(0.3)
again = [commands[0][0][:22], A.page is R.page, A.update_bar.winfo_ismapped(), A.update_label.cget("text")[:25]]
A.rules_done(R)
pump(0.3)
out["update103"] = [on_rules, closed, again, [A.page is A.home_page, A.update_bar.winfo_ismapped(),
                                              A.update_bar.master is A.home_inner]]
A._update_say("")
A.update_news = ""
# a project where no hook runs
pj = os.path.join(by["Beta"].dir, "AgentKit", "project.json")
doc = json.load(open(pj))
keep_pj = json.dumps(doc)
doc["answers"]["hooks"] = False
open(pj, "w").write(json.dumps(doc))
A.selected = by["Beta"]
A.do_rules()
pump(0.3)
off_words = [t for t in texts(A.rules_page.body) if "NOT ENFORCED" in t]
A.rules_done(A.rules_page)
doc["answers"]["hooks"] = True
doc["answers"]["agents"] = ["opencode"]
open(pj, "w").write(json.dumps(doc))
A.do_rules()
pump(0.3)
none_words = [t for t in texts(A.rules_page.body) if "NOT ENFORCED" in t]
A.rules_done(A.rules_page)
doc["answers"]["agents"] = ["claude", "opencode"]
open(pj, "w").write(json.dumps(doc))
A.do_rules()
pump(0.3)
some_words = [t for t in texts(A.rules_page.body) if t.startswith("They hold in:")]
A.rules_done(A.rules_page)
open(pj, "w").write(keep_pj)
out["nohooks103"] = [off_words, none_words, some_words]
A.selected = by["Alpha"]
A._details()
A.show_tab(A.tabs[0])
pump(0.2)
A.quit()
out["saved"] = projects.load_settings(apphome).get("open")
print(json.dumps(out))
'''


def t_window():
    print("\n== 9.0: the app's window on a virtual screen")
    tkpy, xvfb = tk_python(), shutil.which("Xvfb")
    if os.name == "nt" or not tkpy or not xvfb:
        testpaths.skip("test_90 P90-11..17: the real window needs a Python with tkinter and Xvfb")
        return
    setup = bundle()
    if not setup:
        check("P90-11 the test setup file builds", False)
        return
    home = os.path.join(WORK, "winhome")
    docs = os.path.join(home, "Documents", "Unreal Projects")
    engine = os.path.join(testpaths.FIXTURES, "UE_5.7")
    for name in ("Alpha", "Beta", "Gamma"):
        proj = os.path.join(docs, name)
        testpaths.copy_fixture(os.path.join(testpaths.FIXTURES, "proj_template"), proj)
        for f in os.listdir(proj):
            if f.endswith(".uproject"):
                os.rename(os.path.join(proj, f), os.path.join(proj, name + ".uproject"))
        if name != "Gamma":
            subprocess.run([sys.executable, "-I", "-X", "utf8", setup, "--project", os.path.join(proj, name + ".uproject"),
                            "--engine", engine, "--yes", "--agents", "claude"], cwd=proj, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=300, env=dict(os.environ, UAK_NO_APP="1"))
    apphome = os.path.join(WORK, "winapphome")
    display = ":%d" % (70 + os.getpid() % 20)
    xproc = subprocess.Popen([xvfb, display, "-screen", "0", "1400x900x24"], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        probe = os.path.join(WORK, "probe_90.py")
        write(probe, PROBE)
        env = dict(os.environ, DISPLAY=display, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                   UAK_NO_UPDATE_CHECK="1",
                   XDG_DATA_HOME=os.path.join(home, ".local", "share"), UAK_NO_APP="1")
        p = subprocess.run([tkpy, "-I", probe, SRC, apphome, docs], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, timeout=240)
        try:
            r = json.loads(p.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            r = {}
        err = p.stderr.decode("utf-8", "replace")[-1500:]
        check("P90-11 the home page lists the projects in Documents/Unreal Projects with what AgentKit says of them",
              r.get("found") == [["Alpha", "current"], ["Beta", "current"], ["Gamma", "none"]], (r.get("found"), err))
        check("P90-12 \"Open overlay\": the project's overlay is a tab of the app's window (no window of its own), shown "
              "at once, and the app holds the project's overlay.lock",
              r.get("one") == [1, True, False, "."], (r.get("one"), err))
        check("P90-13 a second project (asked for by a request, as its uak does when an agent starts) adds a second "
              "tab to the same window and is shown; no other window opens; a project that is not set up gets no tab",
              r.get("two") == [2, "Beta", ["Alpha", "Beta"], []] and r.get("not_set_up") is True, (r.get("two"), err))
        check("P90-14 the home icon goes back to the list of projects; \"Keep on top\" is on at first (9.1) and asks "
              "the window not to stay on top, then to (a virtual screen has no window manager to say it back)",
              r.get("home") == [True, True] and r.get("top_default") is True and r.get("top") == [[False, True]],
              (r.get("home"), r.get("top_default"), r.get("top"), err))
        h92 = r.get("home92") or [None] * 9
        s95 = r.get("side95") or [None] * 5
        u = r.get("update96") or [None] * 6
        check("P96-5 the owner: \"so I can have it check for updates\": a newer version online is said on the home page "
              "(here the app is not the installed one: the download page is offered; the installed app offers Update "
              "now); the app's own check says nothing when there is no news; asked from the menu it says \"You have the "
              "newest version\", or that the page could not be reached; the menu has Check for updates",
              u[0][0] == "pack" and u[0][1].startswith("UE AgentKit 99.0 is online (you have %s)" %
                                                       testpaths.tree_version(SRC)) and
              u[0][2] == "Open the download page" and u[1][0] == "" and
              u[2][0] == "pack" and u[2][1].startswith("You have the newest version") and u[2][2] == "" and
              u[3][0].startswith("Could not check for updates") and u[4] is False and u[5] is True and
              any(m == "Check for updates" for m in (r.get("menu") or [])) and
              any(m.startswith("Check for updates at start: on") for m in (r.get("menu") or [])), (u, err))
        ufit = r.get("update_btn_fit") or []
        check("P96-6 update banner buttons (Update now, Open the download page, Close) fit their text without clipping "
              "across wide, medium, narrow, and minimum window widths (responsive single-row -> stacked layout)",
              len(ufit) == 8 and all(row[3] and row[4] and row[5] for row in ufit) and
              any(row[2] == "wide" for row in ufit) and any(row[2] in ("stack", "compact") for row in ufit),
              (ufit, err))
        check("P95-1 the owner: \"make it so the open overlay is the blue button ... rather than having the rerun agent "
              "kit setup be a separate button from more\": a project that is up to date has Open overlay (blue) and "
              "More, with running setup again in More; with an update waiting, Open overlay (blue) and under it "
              "Update (not blue); not set up, Set up AgentKit is the blue one, above Open overlay",
              s95[0] == [["overlay", True, True, "pack"]] and s95[1] == "" and
              s95[2] == [["overlay", True, True, "pack"], ["setup", False, False, "pack"]] and
              s95[3] == [["setup", True, True, "pack"], ["overlay", False, False, "pack"]] and
              s95[4] and s95[4][1].startswith("Run setup again"), (s95, err))
        check("P92-1 the home page's projects are cards drawn in the window's colours with a thin scroll bar of its "
              "own (no Windows list or scroll bar on it); the arrow keys pick the next and the one before; the bar "
              "shows only when the cards do not fit",
              h92[0] is False and h92[1] is False and h92[2] == ["Alpha", "Beta", "Gamma"] and h92[3] in h92[2] and
              h92[4] in h92[2] and h92[4] != h92[3] and h92[5] == h92[3] and h92[6] is True and h92[7] is True and
              h92[8] is False, (h92, err))
        check("P92-2 new user help is on at first: a part's hint (what it does and why) shows after the pointer rests "
              "on it; \"New user help\" in the corner's menu (on); off, no hint shows and every tab's help is off "
              "too, and it is kept; the overlay's own menu item switches the app's (every tab) back on",
              r.get("help_default") == [True, True] and
              any(m.startswith("New user help (explains what you point at): on") for m in (r.get("menu") or [])) and
              r.get("help_off") == [True, [False, False], False] and
              r.get("help_back") == [True, [True, True], True], (r.get("help_default"), r.get("help_off"),
                                                                 r.get("help_back"), err))
        check("P92-3 setup's page scrolls with the window's own thin bar (no Windows scroll bar)",
              r.get("setup_bar") == [False, True], (r.get("setup_bar"), err))
        check("P91-1 the full view: the strip of tabs is part of the overlay's top bar (laid over its left part, as "
              "tall as it), the corner's menu over its right end; the overlay's top bar keeps only its view button "
              "(no minimize or close of its own: the window has those)",
              r.get("merged") == [1, 1, True, True, ["view"], True, True], (r.get("merged"), err))
        menu = r.get("menu") or []
        check("P91-2 the corner's menu: the view of the tabs, Text size, Fit the text, See-through, Keep on top; no "
              "snapping to a corner and no \"Close UE AgentKit\"; Text size and Fit the text are every tab's",
              any(m.startswith("View of the project tabs") for m in menu) and "Text size" in menu and
              any(m.startswith("Fit the text") for m in menu) and "See-through" in menu and
              any(m.startswith("Keep on top: on") for m in menu) and not any("Snap" in m or "Close UE" in m
                                                                           for m in menu) and
              (r.get("all_tabs") or [0, 0, 0, 0])[0] and len(set(r["all_tabs"][0])) == 1 and
              r["all_tabs"][1] == [True, True] and r["all_tabs"][2] == r["all_tabs"][3], (menu, r.get("all_tabs"), err))
        check("P91-3 (9.4: the small view in the collapsed bar's place) the small view keeps the tabs and the menu, "
              "every tab follows it, the view button leads back",
              r.get("collapsed") == [1, 1, ["small", "small"], ["view"]], (r.get("collapsed"), err))
        v = r.get("views") or [0] * 7
        check("P90-15 (9.4, the owner: \"only be full window view and small window view\") the small view of a "
              "project tab makes the window as short as the headline (the overlay's small view); the home page gets "
              "the full height back, the tab the short one again; the full view the full height; every tab follows "
              "the view; the view button goes full, small, full (no bar)",
              abs(v[1] - v[2]) <= 2 and v[2] > 60 and v[3] == v[0] and abs(v[4] - v[2]) <= 2 and v[5] == v[0] and
              v[6] == ["full", "full"] and (r.get("next") or [0])[0] == "small", (v, r.get("next"), err))
        check("P94-8 more tabs than the row has room for: every tab is still drawn, narrower (the ones past 60 percent "
              "of the window were left out and could not be reached)",
              r.get("tabs_fit") == [["home", "tab", "tab"], True], (r.get("tabs_fit"), err))
        check("P90-16 `uak overlay` for a project whose tab is open but behind (overlay.show) brings that tab forward; "
              "the overlay's own \"x\" closes its tab and lets go of the lock; `uak overlay --stop` (overlay.stop) "
              "closes a tab too",
              r.get("show") == "Alpha" and r.get("closed") == [["Beta"], True] and
              r.get("stopped") == [0, True, True], (r.get("show"), r.get("closed"), r.get("stopped"), err))
        check("P90-17 setup on the home tab: setup's lines and its question show on the page, the answer goes to setup "
              "as a JSON line, its end shows; the home icon shows the running setup; \"Back to projects\" goes back; "
              "the open tabs are kept for the next start",
              r.get("asked") == "Go on?" and r.get("setup") == [True, True, 0] and r.get("home_during_setup") is True
              and r.get("after_setup") == [True, True] and r.get("saved") == [os.path.join(docs, "Alpha")],
              (r.get("asked"), r.get("setup"), r.get("home_during_setup"), r.get("after_setup"), r.get("saved"), err))
        on = r.get("comp_on") or []
        check("P100-8 in the app: the phone companion is off until it is switched on (nothing listens, the setting "
              "is not set); switched on, the picture comes with the pairing code only, names the open project tabs "
              "with their headline and the app's version, and the setting is kept",
              r.get("comp_off") == [True, None] and on[:2] == [403, 200] and on[2] == on[3] and len(on[2]) >= 1 and
              on[4:] == [True, True, True] and all(r.get("comp_head") or [False]),
              (r.get("comp_off"), on, r.get("comp_head"), err))
        check("P100-10 away from home (the owner: \"I want to get it running in not local WiFi\"): the window asks "
              "where the phone will be. Through Tailscale: without Tailscale on the PC it says so, shows how to "
              "get it and no code; with it, the code holds the PC's Tailscale address. Another address: none yet "
              "shows no code; one that is no address is refused in words; an https address of a tunnel is taken as "
              "it is, with the pairing code, and kept; a plain http address on the internet gets a warning; back "
              "at home the local address is the code's again. While the automatic setup runs the window shows its "
              "step and no second setup button; when it is done the code with the PC's Tailscale address is there "
              "by itself",
              r.get("comp_ts_none") == [0, [], True, True] and r.get("comp_ts") == [1, True, True, "tailscale"] and
              r.get("comp_setup") == [True, True, 1, True] and
              r.get("comp_custom") == [0, True, 0, True, 1, True, "https://my-pc.trycloudflare.com"] and
              r.get("comp_http") is True and r.get("comp_home_again") == [1, True],
              (r.get("comp_ts_none"), r.get("comp_ts"), r.get("comp_custom"), r.get("comp_http"),
               r.get("comp_home_again"), err))
        check("P100-9 its window shows the address as a QR code and as text (with the code in it); 'New code' "
              "locks the old code out at once and is kept; switched off, the port is closed and the setting says off",
              r.get("comp_win") == [1, True, True, True] and r.get("comp_code") == [403, 200, True, True] and
              r.get("comp_stop") == [True, True, False],
              (r.get("comp_win"), r.get("comp_code"), r.get("comp_stop"), err))
        ro = r.get("rules_open") or [None] * 10
        check("P102-1 More has \"Project rules\" first; the page shows the four lists of the owner's own rules, each "
              "with a line to add to, and one switch per check of the kit, all on, named from its file (Binary "
              "assets, MCP servers), with \"Keep this one on\" under the nine that should stay on",
              (ro[0] or [""])[0].startswith("Project rules") and ro[1] is True and ro[2] == 15 and ro[3] is True and
              ro[4] == ["ask_before_run", "ask_first", "never_run", "never_touch"] and ro[5] and ro[6] and
              ro[7] == 15 and ro[8] == 9 and ro[9] == ["Never touch", "Ask me first", "Never run",
                                                       "Ask before running"], (ro, err))
        ra = r.get("rules_add") or [None] * 7
        check("P102-2 Add writes the entry to AgentKit/custom/hooks.json at once, tidied (\\ to /, single spaces), "
              "and shows it with a Remove button; an entry that would be everything, and one that is on the list "
              "already, are refused in words; Remove takes it out of the file and off the page",
              ra[0] == {"never_touch": ["Content/Core"], "ask_first": [], "never_run": ["git reset --hard"],
                        "ask_before_run": []} and ra[1].startswith("That would be every file") and
              ra[2].startswith("That one is on the list") and ra[3] and ra[4] and ra[5] == 2 and
              ra[6].startswith("Saved: Never run") and r.get("rules_remove") == [[], 1],
              (ra, r.get("rules_remove"), err))
        rs = r.get("rules_switch") or [None] * 7
        ral = r.get("rules_all") or [None] * 5
        check("P102-3 a switch writes \"on\" into the check's own file at once; a check that should stay on shows a "
              "warning when it is off (Binary assets), one without a warning does not (MCP servers), and the page "
              "says how many are off. \"All off...\" asks first (No changes nothing), then switches every check "
              "off; \"All on\" switches them back",
              rs[:4] == [False, False, True, 2] and rs[4] == ["! Off, but should stay on: Binary assets."] and
              rs[5] == 1 and rs[6] is True and ral[:4] == [2, 13, 0, 15] and
              ral[4] == "Saved: every check is on.", (rs, ral, err))
        check("P102-4 the home icon comes back to the rules page while it is open; \"Back to projects\" closes it. A "
              "project without AgentKit/custom/hooks gets one message and no switches (10.3: a project that is up "
              "to date is told to run setup again, which makes the files; 10.2 named an Update button that such a "
              "project does not have)",
              r.get("rules_close") == [True, True, True] and r.get("rules_older") == [True, True, False],
              (r.get("rules_close"), r.get("rules_older"), err))
        ao = r.get("auto_open") or [None] * 8
        check("P102-5 the owner: \"an option to set it to never auto open\": the corner's menu has \"Open a "
              "project's overlay by itself\", on at first. Off: a request that comes from a "
              "session's start is dropped (no tab), one the owner made still opens the tab, the home page's hint "
              "says so, and the setting is kept; on again, a session's start opens the tab as before",
              ao[0] == ["Open a project's overlay by itself: Open normally"] and ao[1] and ao[2] and
              ao[3] is True and ao[4] == ["Alpha", "Beta"] and ao[5] is False and ao[6] is True and
              ao[7] == ["Alpha", "Beta"], (ao, err))
        ac = r.get("auto_check") or [None] * 4
        check("P102-6 the owner: \"the check for updates on startup doesnt seem to work\": the start's check asks "
              "also when the last check was a moment ago (10.1: once a day at most); what it finds is seen from a "
              "project's tab too (the menu's first line names the version; the home page has the update's line); "
              "a check that fails is tried again twice and does not count as checked; a check that finds nothing "
              "newer takes the news away; with \"Check for updates at start\" off nothing is asked",
              ac[0] == ["99.0", ["UE AgentKit 99.0 is online (you have %s): show..." % testpaths.tree_version(SRC)],
                        True, "pack"] and ac[1] == [[False, False, False], True, "99.0"] and
              ac[2] == ["", True] and ac[3] is True, (ac, err))
        s3 = r.get("seal103") or [None] * 7
        check("P103-1 [5] the app keeps its own accepted copy of a project's rules, outside the project: it is there "
              "from the first time the page was open, and every click on the page (a new entry, a switch) is made "
              "in it too, so nothing shows as \"changed outside\". An entry that names nothing in the project gets "
              "a note. The page names the agents the rules hold in",
              s3[0] is True and s3[1] is True and s3[2] == ["mcp-servers"] and
              s3[3] == ["Content", "/Content/Cor"] and s3[4] == [] and s3[5] == 1 and
              s3[6] == ["They hold in: Claude Code."], (s3, err))
        o3 = r.get("outside103") or [None] * 5
        check("P103-2 [5] rule files changed behind the page's back (a check off, an entry gone, an entry added) "
              "show at the top with what would loosen the rules apart from what tightens them, and two buttons: "
              "Undo puts the files back to what the owner set; Accept makes the files the accepted copy",
              o3[0] == [["looser", "looser", "stricter"], True, True, True] and
              o3[1][0] == [] and o3[1][1] == ["Content", "/Content/Cor"] and o3[1][2] == ["git reset --hard"] and
              o3[1][3] == ["mcp-servers"] and o3[1][4].startswith("Saved: the changes made outside this page are "
                                                                  "undone") and
              o3[2] == [] and o3[3] == ["git reset --hard", "git clean"] and "accepted" in o3[4], (o3, err))
        n3 = r.get("notsaved103") or [None] * 4
        check("P103-3 [3] a save that fails is said in full on a line of its own under the title (left, wrapping; "
              "10.2 cut it off at the right so \"Not saved\" was not seen) and names the rule file; \"All off...\" "
              "with one file that cannot be written changes nothing and leaves no half-written file",
              n3[0][0].startswith("! Not saved: AgentKit/custom/hooks/snapshots.json is a folder") and
              n3[0][1] == "w" and n3[0][2] is True and n3[0][3] is True and
              n3[1].startswith("! Not saved:") and "Nothing was changed" in n3[1] and n3[2] == ["mcp-servers"] and
              n3[3] == [], (n3, err))
        u3 = r.get("update103") or [None] * 4
        check("P103-4 [3] the update's line shows on the page that is open: with the Project rules page open it is "
              "on that page; its Close takes it away; the menu's first line (\"... is online: show...\") brings "
              "it back there (10.2: nothing happened); back on the list of projects it is on that page",
              u3[0] == [True, 1, True] and u3[1] == "" and u3[2][0] == "UE AgentKit 99.0 is on" and
              u3[2][1:3] == [True, 1] and u3[2][3].startswith("UE AgentKit 99.0") and u3[3] == [True, 1, True],
              (u3, err))
        h3 = r.get("nohooks103") or [None] * 3
        check("P103-5 [3] the page says when nothing enforces it: hooks switched off in the project, or no agent "
              "of the project that runs the hooks (\"NOT ENFORCED\", with what to do); with one agent that has "
              "hooks and one that has none it names both",
              len(h3[0]) == 1 and "the hooks are switched off in this project" in h3[0][0] and
              len(h3[1]) == 1 and "none of this project's agents (OpenCode)" in h3[1][0] and
              h3[2] == ["They hold in: Claude Code. ! NOT in: OpenCode (no hooks: these agents only read the "
                        "written rules)."], (h3, err))
        # 9.3: the window without the system's frame (Windows; asked for here with UAK_APP_FRAMELESS=1)
        apphome93 = os.path.join(WORK, "winapphome93")
        probe93 = os.path.join(WORK, "probe_93.py")
        write(probe93, PROBE_93)
        p = subprocess.run([tkpy, "-I", probe93, SRC, apphome93, docs], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=dict(env, UAK_APP_FRAMELESS="1"), timeout=240)
        try:
            r = json.loads(p.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            r = {}
        err = p.stderr.decode("utf-8", "replace")[-1500:]
        f = r.get("frame") or [None] * 9
        check("P93-1 the owner: \"the minimize, exit app, etc. should be on the same row as the rest of it\": the window "
              "has no system frame; the row's right end has \"...\", minimize, maximize and close (the collapsed bar: "
              "minimize and close); a thin edge round the page; the taskbar button is made as the overlay window's "
              "(ButtonWin32.ensure); every new part has its new user help",
              f[0] is True and f[1] is True and f[2] == ["menu", "min", "max", "close"] and f[3] == f[2] and
              f[4] is True and f[5] is True and f[6] is True and f[7] is False and
              f[8] == ["close_app", "corner", "drag", "max", "min"], (f, err))
        check("P93-2 in a project tab the overlay's top bar leaves the row's end to those buttons; an empty part of it "
              "moves the window; a double-click there maximizes it (the screen without the taskbar, no edge, not moved "
              "by a drag), again: its size and place before",
              r.get("tab") == [True, 1, True] and r.get("moved") == [40, 20, True] and
              r.get("max") == [True, True, True, True, True] and r.get("unmax") == [False, True, 40, 20],
              (r.get("tab"), r.get("moved"), r.get("max"), r.get("unmax"), err))
        check("P93-3 the edge resizes the window: its sides sideways, its bottom down, the bottom corners both",
              r.get("resize") == [60, 40, ["s", "w", "se", "e"]], (r.get("resize"), err))
        check("P93-4 (9.4) the small view keeps the whole row (the tabs, the menu, the window's buttons), is as tall as "
              "the headline and the window's edge, is not resized at its bottom, is never maximized, and the full "
              "view gets its height back",
              r.get("collapsed") == [1, ["menu", "min", "max", "close"], 1, True, "small", None] and
              r.get("collapsed_max") is False and r.get("expanded_h") is True,
              (r.get("collapsed"), r.get("collapsed_max"), r.get("expanded_h"), err))
        fd = r.get("fade") or [None] * 8
        check("P94-6 the owner: \"the option to make the app opaque when the mouse gets near (except for the top bar and "
              "then everything reappears when clicking on the top bar and it resets when the mouse leaves the window "
              "area)\": switched on, the page stays until the pointer leaves; with the pointer over the window the "
              "page goes and the window is only its top row (tabs, menu and buttons there), also while the pointer is "
              "over where the page was; a click on the top row brings the page back until the pointer leaves; the "
              "home page never fades; it is kept; off, the page is back",
              fd[0] == [True, True, False] and fd[1] == [False, True] and fd[2] == [True, True, 1, 1, True, True] and
              fd[3] == [True, True] and fd[4] == [False, True] and fd[5] == [True, False] and
              fd[6] == [False, True, [False, True]] and fd[7] == [False, True], (fd, err))
        check("P94-7 maximized, then the small view: the window gets its size and place from before maximizing and is "
              "as short as the headline (it stayed as wide as the screen, at the old place); the full view has the "
              "full height again", r.get("max_small") == [False, True, True, True, True], (r.get("max_small"), err))
        check("P93-5 minimize: the taskbar button minimizes the window as it is (a posted message: 8.3's rule); where "
              "that did not happen, the window gets a frame for the time it is away and loses it when it is shown "
              "again (and the button is not restyled meanwhile)",
              r.get("min_posted") == [1, False] and r.get("min_framed") == [True, False, True, False, True],
              (r.get("min_posted"), r.get("min_framed"), err))
        check("P93-6 a maximized window is kept as maximized, with its size before (the next start maximizes it)",
              r.get("saved") == [True, True], (r.get("saved"), err))
        check("P94-3 (9.4) before the window gets its frame to be minimized, and before it loses it again, the taskbar "
              "button lets go of the window (its preview's hook comes off while the window is still there)",
              r.get("forgot") == 2, (r.get("forgot"), err))
        # 9.4: the app without a console (pythonw.exe): its record, its rounds after an error, a failed start
        probe94 = os.path.join(WORK, "probe_94.py")
        write(probe94, PROBE_94)
        res = {}
        for mode in ("run", "overlay_fails"):
            home94 = os.path.join(WORK, "winapphome94_" + mode)
            os.makedirs(home94, exist_ok=True)
            p = subprocess.run([tkpy, "-I", probe94, SRC, home94, mode], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, env=env, timeout=240)
            try:
                res[mode] = json.loads(read(os.path.join(home94, "probe_result.json")))
            except (ValueError, OSError):
                res[mode] = {"err": p.stderr.decode("utf-8", "replace")[-800:]}
        run, bad = res.get("run", {}), res.get("overlay_fails", {})
        text = run.get("log", "")
        check("P94-1 the owner: \"it just disappears\": without a console the app keeps a record (app.log in its "
              "folder: its start and each step, Python's errors, Python's fault handler for a hard crash); a round "
              "that goes wrong is written there and the rounds go on (a quit asked later still closes the app); an "
              "event that goes wrong is written there; a normal end says so",
              run.get("code") == 0 and run.get("fault") is True and run.get("stderr_is_log") is True and
              re.search(r"UE AgentKit \d+\.\d+", text) is not None and "no console" in text and
              "start: running" in text and
              "a request went wrong" in text and "PermissionError: a folder the app may not read" in text and
              "an event went wrong" in text and "ValueError: a click that went wrong" in text and
              text.rstrip().endswith("closed normally"), (run.get("code"), text[-1500:], run.get("err")))
        check("P94-5 the installer's request to quit that waited from before this start (no app ran then) does not "
              "close the app (it did, a moment after its start, since 9.0: \"it just disappears ... especially on first "
              "open\") and is removed; a request that goes wrong does not take the next one with it; the same error "
              "again is counted, not written in full each time; the installer removes its request itself",
              run.get("code") == 0 and "asked to close (a request)" in text and
              text.index("asked to close (a request)") > text.index("an event went wrong") and
              run.get("shown") == [1] and text.count("Traceback") == 2 and "the same again (2 times now)" in text and
              not os.path.exists(os.path.join(WORK, "winapphome94_run", "requests", "0-installer-quit.json")) and
              'Delete "${APPHOME}\\requests\\0-installer-quit.json"' in read(os.path.join(
                  HERE, "installer", "installer.nsi")).split("!macroend")[0],
              (run.get("code"), run.get("shown"), text.count("Traceback"), text[-900:]))
        check("P94-2 a start that fails (here: the overlay's code cannot be written) says why in the record instead of "
              "closing without a word (on Windows also in a message box), and ends with its own code",
              bad.get("code") == 5 and "the overlay's code could not be loaded" in bad.get("log", "") and
              "held by another program" in bad.get("log", ""), (bad.get("code"), bad.get("log", "")[-800:],
                                                                 bad.get("err")))
    finally:
        xproc.kill()


def t_companion():
    """10.0 (experimental), the owner: "a companion app that shows what the overlay shows ... Including the plans,
    it just needs to see connected sessions. For now this can just be an iOS app". The parts that need no window."""
    print("\n== 10.0: the phone companion (the server, the picture, the page, the QR code)")
    sys.path.insert(0, os.path.join(SRC, "src"))
    try:
        from agentkit import companion as co
    except ImportError:
        check("P100-1 agentkit.companion", False, "no module")
        return
    import hashlib
    import urllib.error
    import urllib.request
    # the QR code: read back by going the code's own way in reverse (format bits, mask, zigzag, blocks)
    def read_back(m):
        n = len(m)
        version = (n - 17) // 4
        fmt = 0
        for i, (r, c) in enumerate([(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8), (5, 8),
                                    (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]):
            fmt = (fmt << 1) | (1 if m[r][c] else 0)
        fmt ^= 0x5412
        level, mask = fmt >> 13, (fmt >> 10) & 7
        fixed = [[False] * n for _ in range(n)]
        for r in range(n):
            for c in range(n):
                if (r < 9 and c < 9) or (r < 9 and c >= n - 8) or (r >= n - 8 and c < 9) or r == 6 or c == 6:
                    fixed[r][c] = True
        cs = co._QR_ALIGN[version]
        for r0 in cs:
            for c0 in cs:
                if (r0 < 9 and c0 < 9) or (r0 < 9 and c0 > n - 10) or (r0 > n - 10 and c0 < 9):
                    continue
                for dr in range(-2, 3):
                    for dc in range(-2, 3):
                        fixed[r0 + dr][c0 + dc] = True
        if version >= 7:
            for i in range(18):
                fixed[i // 3][n - 11 + i % 3] = fixed[n - 11 + i % 3][i // 3] = True
        bits, up, col = [], True, n - 1
        while col > 0:
            if col == 6:
                col -= 1
            for r in (range(n - 1, -1, -1) if up else range(n)):
                for c in (col, col - 1):
                    if not fixed[r][c]:
                        bits.append(bool(m[r][c]) ^ co._qr_mask(mask, r, c))
            up, col = not up, col - 2
        total, ec, groups = co._QR_M[version]
        sizes = [size for count, size in groups for _ in range(count)]
        words = [int("".join("1" if b else "0" for b in bits[i:i + 8]), 2) for i in range(0, (total + ec * len(sizes)) * 8, 8)]
        blocks, at = [[] for _ in sizes], 0
        for i in range(max(sizes)):
            for b, size in enumerate(sizes):
                if i < size:
                    blocks[b].append(words[at])
                    at += 1
        eccs = [[] for _ in sizes]
        for i in range(ec):
            for b in range(len(sizes)):
                eccs[b].append(words[at])
                at += 1
        data = [w for b in blocks for w in b]
        stream = "".join(format(w, "08b") for w in data)
        length = int(stream[4:12], 2)
        text = bytes(int(stream[12 + 8 * i:20 + 8 * i], 2) for i in range(length))
        return level, stream[:4], text, all(co._rs_remainder(blocks[b], ec) == eccs[b] for b in range(len(sizes)))
    texts = ["http://192.168.1.23:8787/?k=Qm9nVXNfdG9rZW5fMTIzNDU2", "a", "x" * 26, "y" * 62, "z" * 106, "w" * 152,
             "s" * 180, "héllo ✓"]
    back = [read_back(co.qr_matrix(t)) for t in texts]
    known = hashlib.sha256("".join("1" if x else "0" for row in co.qr_matrix(texts[0]) for x in row).encode()).hexdigest()
    try:
        co.qr_matrix("q" * 181)
        too_long = False
    except ValueError:
        too_long = True
    check("P100-1 the QR code for the phone's address: for eight texts from 1 to 180 bytes (versions 1 to 9) the "
          "code read back gives the text, level M, byte mode and error correction words that fit; the code of a "
          "usual address is the one an independent QR reader read when this was written; more than 180 bytes is "
          "refused",
          all(b == (0, "0100", t.encode("utf-8"), True) for b, t in zip(back, texts)) and
          [len(co.qr_matrix(t)) for t in texts] == [33, 21, 25, 33, 41, 49, 53, 21] and too_long and
          known == KNOWN_QR, ([b[:2] + (b[3],) for b in back], known))
    # the picture
    ovmod = load("overlay_100", os.path.join(SRC, "content", "runtime", "overlay.py"))
    now = time.time()
    board = ovmod.Board(["uak-gameplay-engineer", "uak-qa-engineer"])
    lines = [
        {"ts": now - 600, "kind": "prompt", "what": "Add a dash <b>ability</b>", "session": "s1", "agent": "claude"},
        {"ts": now - 500, "kind": "wait", "what": "Waiting for you to approve the plan", "session": "s1",
         "agent": "claude", "from_plan": True, "todos": [{"text": "Add the component", "status": "pending"},
                                                         {"text": "Bind the input", "status": "pending"}]},
        {"ts": now - 400, "kind": "plan", "what": "Planning the steps", "session": "s1", "agent": "claude",
         "todos": [{"id": "1", "text": "Add the component", "status": "completed"},
                   {"id": "2", "text": "Bind the input", "status": "in_progress"}]},
        {"ts": now - 300, "kind": "edit", "who": "uak-gameplay-engineer", "what": "Editing DashComponent.cpp",
         "session": "s1", "agent": "claude", "files": ["Source/MyGame/Dash/DashComponent.cpp"]},
        {"ts": now - 200, "kind": "result", "of": "build", "ok": True, "session": "s1", "agent": "claude"},
        {"ts": now - 30, "kind": "say", "what": "Binding the Shift key", "why": "the component compiles",
         "session": "s1", "agent": "claude"},
        {"ts": now - 10, "kind": "edit", "what": "Editing PlayerCharacter.cpp", "session": "s1", "agent": "claude",
         "files": ["Source/MyGame/Player/PlayerCharacter.cpp"]}]
    for e in lines:
        board.add(e)

    class Broken(object):
        def front(self):
            raise RuntimeError("no front")
    doc = co.app_doc(ovmod, [("MyGame", board), ("Broken", Broken())], "10.0", now, "PC")
    one = (doc["projects"][0].get("sessions") or [{}])[0]
    check("P100-2 the picture of an open tab is what its overlay shows: the headline in the agent's words with its "
          "why, the request, the plan's steps with their states, the actions with who did them, the team, the "
          "changed files and the build's result; a tab whose picture cannot be made is named with the reason, and "
          "the other tabs are still there",
          doc["version"] == "10.0" and doc["projects"][0]["name"] == "MyGame" and
          doc["projects"][0]["state"] == "work" and one.get("head", {}).get("what") == "Binding the Shift key" and
          one["head"].get("why") == "the component compiles" and one.get("task") == "Add a dash <b>ability</b>" and
          [(p["text"], p["status"]) for p in one.get("plan", [])] == [("Add the component", "completed"),
                                                                     ("Bind the input", "in_progress")] and
          any(x["who"] == "Gameplay" and x["what"] == "Editing DashComponent.cpp" for x in one.get("steps", [])) and
          [t["name"] for t in one.get("team", [])] == ["Gameplay", "QA"] and
          any(f["path"].endswith("DashComponent.cpp") and f["edit"] for f in one.get("files", [])) and
          one.get("build", {}).get("ok") is True and doc["projects"][1].get("error", "").startswith("RuntimeError"),
          json.dumps(doc)[:1500])
    big = {"projects": [{"sessions": [{"report": {"text": "r" * 400000}, "steps": [{"what": "s" * 200}] * 3000,
                                      "files": [], "plan": []}]}]}
    small = co.encode_doc(big)
    check("P100-3 a picture that is too large is cut down (the report goes, then the older actions), never sent "
          "whole", len(small) <= co.STATE_MAX and b'"report"' not in small, len(small))
    # the server
    hub = co.Hub(host="127.0.0.1", port=18941)
    hub.start()

    def get(path, method="GET", headers=None):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (hub.port, path), method=method, headers=headers or {})
        try:
            r = urllib.request.urlopen(req, timeout=5)
            return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)
    try:
        hub.publish(doc)
        page = get("/")
        no_code, wrong, right = get("/state"), get("/state?k=" + hub.token[:-1] + "x"), get("/state?k=" + hub.token)
        by_header = get("/state", headers={"X-UAK-Key": hub.token})
        writes = [get("/state?k=" + hub.token, m)[0] for m in ("POST", "PUT", "DELETE", "PATCH")]
        icon, missing = get("/apple-touch-icon.png"), get("/AgentKit/project.json")
        check("P100-4 the server: the page comes without the code (it holds nothing of the projects); the picture "
              "comes only with the right pairing code (in the address or as a header) and is refused without it or "
              "with a wrong one; it answers GET only (POST, PUT, DELETE, PATCH: 405); the home screen's icon is a "
              "PNG; no file of the computer can be asked for",
              page[0] == 200 and b"MyGame" not in page[1] and hub.token.encode() not in page[1] and
              no_code[0] == 403 and wrong[0] == 403 and right[0] == 200 and by_header[0] == 200 and
              json.loads(right[1].decode("utf-8"))["projects"][0]["name"] == "MyGame" and writes == [405] * 4 and
              icon[0] == 200 and icon[1][:8] == b"\x89PNG\r\n\x1a\n" and missing[0] == 404 and hub.refused == 2 and
              hub.wanted(), (page[0], no_code[0], wrong[0], right[0], writes, icon[0], missing[0], hub.refused))
        check("P100-5 its answers say how a browser must treat them: never kept (no-store), never guessed at "
              "(nosniff), never put in a frame, and the page may load nothing from anywhere else",
              right[2].get("Cache-Control") == "no-store" and right[2].get("X-Content-Type-Options") == "nosniff" and
              page[2].get("X-Frame-Options") == "DENY" and "default-src 'none'" in
              page[2].get("Content-Security-Policy", ""), (right[2], page[2]))
    finally:
        hub.stop()
    # away from home
    kinds = [co.ip_kind(x) for x in ("192.168.1.5", "10.0.0.3", "172.20.1.1", "100.101.102.103", "100.63.1.1",
                                     "127.0.0.1", "169.254.1.1", "8.8.8.8", "x")]
    bases = {}
    for t in ("https://abc.trycloudflare.com/", "pc.tail1.ts.net", "100.101.102.103", "host:9000", "http://a/b",
              "a b", "https://x.y?z", "javascript:alert(1)", ""):
        try:
            bases[t] = co.normalize_base(t, 8787)
        except ValueError:
            bases[t] = None
    fake = os.path.join(WORK, "fake_tailscale")
    write(fake, "#!/bin/sh\necho '{\"BackendState\": \"Running\", \"Self\": {\"DNSName\": \"pc.tail1.ts.net.\", "
                "\"TailscaleIPs\": [\"100.101.102.103\", \"fd7a:115c:a1e0::1\"]}}'\n")
    os.chmod(fake, 0o755)
    ts = co.tailscale_info(places=(os.path.join(WORK, "no_such_program"), fake))
    none = co.tailscale_info(places=(os.path.join(WORK, "no_such_program"),))
    hub2 = co.Hub(host="127.0.0.1", port=18951)
    hub2.start()
    try:
        hub2.publish({"t": 1.0, "projects": [{"name": "A"}]})
        first = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/state?k=%s" % (hub2.port, hub2.token),
                                                  timeout=5).read().decode("utf-8"))
        hub2.publish({"t": 2.0, "projects": [{"name": "A"}]})
        same = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/state?k=%s&h=%s" % (
            hub2.port, hub2.token, first.get("tag")), timeout=5).read().decode("utf-8"))
        hub2.publish({"t": 3.0, "projects": [{"name": "B"}]})
        changed = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/state?k=%s&h=%s" % (
            hub2.port, hub2.token, first.get("tag")), timeout=5).read().decode("utf-8"))
        url_away = hub2.url(base="https://abc.trycloudflare.com")
    finally:
        hub2.stop()
    check("P100-11 away from home, the parts: an address is told apart as a home network's, Tailscale's "
          "(100.64.0.0/10), this computer's own or public; what the owner types becomes the start of the phone's "
          "address (https kept; a bare name or address gets http and the server's port) and anything with a path, a "
          "space, a question mark or another scheme is refused; Tailscale's own answer gives the PC's address and "
          "name, and no Tailscale gives None; the address with a tunnel's start carries the pairing code; a phone "
          "that has the picture gets a few bytes back until it changes (mobile data)",
          kinds == ["home", "home", "home", "tailscale", "public", "local", "local", "public", "local"] and
          bases == {"https://abc.trycloudflare.com/": "https://abc.trycloudflare.com",
                    "pc.tail1.ts.net": "http://pc.tail1.ts.net:8787", "100.101.102.103": "http://100.101.102.103:8787",
                    "host:9000": "http://host:9000", "http://a/b": None, "a b": None, "https://x.y?z": None,
                    "javascript:alert(1)": None, "": None} and
          ts is not None and (ts["ip"], ts["name"], ts["running"], ts["state"], ts["exe"]) ==
          ("100.101.102.103", "pc.tail1.ts.net", True, "Running", fake) and none is None and
          first.get("tag") and same == {"same": True, "tag": first["tag"], "t": same.get("t")} and
          changed.get("projects") == [{"name": "B"}] and changed.get("tag") != first["tag"] and
          url_away == "https://abc.trycloudflare.com/?k=" + hub2.token and
          [co.base_private(b) for b in ("https://x.example", "http://192.168.1.5:8787", "http://100.101.102.103:8787",
                                        "http://pc.tail1.ts.net:8787", "http://my.example.com:8787", "http://pc:8787",
                                        "http://[::1]:8787", "http://[fd7a:115c:a1e0::1]:8787")]
          == [True, True, True, True, False, True, True, True], (kinds, bases, ts, none, same, url_away))
    # the automatic setup of Tailscale, with stand-ins for Windows' installer (winget) and for Tailscale
    lab = os.path.join(WORK, "ts_lab")
    os.makedirs(lab)
    write(os.path.join(lab, "tailscale"), """#!/bin/sh
d=$(dirname "$0")
[ -f "$d/installed" ] || exit 127
if [ "$1" = "status" ]; then
  if [ -f "$d/signed" ]; then echo '{"BackendState": "Running", "AuthURL": "", "Self": {"DNSName": "pc.tail1.ts.net.", "TailscaleIPs": ["100.101.102.103"]}}'
  else echo '{"BackendState": "NeedsLogin", "AuthURL": "", "Self": {"DNSName": "", "TailscaleIPs": null}}'; fi
elif [ "$1" = "up" ]; then
  printf '\\nTo authenticate, visit:\\n\\n\\thttps://login.tailscale.com/a/1a2b3c4d5e\\n\\n'
  while [ ! -f "$d/signed" ]; do sleep 0.2; done
  echo Success.
fi
""")
    write(os.path.join(lab, "winget"), """#!/bin/sh
d=$(dirname "$0")
echo "$@" > "$d/winget.args"
[ -f "$d/refuse" ] && { echo "No package found matching input criteria."; exit 20; }
touch "$d/installed"; echo "Successfully installed"
""")
    for name in ("tailscale", "winget"):
        os.chmod(os.path.join(lab, name), 0o755)

    def run_setup(sign_after=None, **kw):
        opened, seen = [], []
        t = co.TailscaleSetup(opener=opened.append, places=(os.path.join(lab, "tailscale"),), poll=0.1, limit=15,
                              settle=5, **kw)
        t.start()
        end = time.time() + 25
        while time.time() < end and t.state not in ("done", "failed"):
            if t.changed:
                t.changed = False
                seen.append(t.state)
            if sign_after and opened and not os.path.exists(os.path.join(lab, "signed")):
                write(os.path.join(lab, "signed"), "x")
            time.sleep(0.05)
        return t, opened, seen
    t1, opened1, seen1 = run_setup(sign_after=True, winget=os.path.join(lab, "winget"))
    args1 = read(os.path.join(lab, "winget.args")).split()
    t1b, opened1b, _s = run_setup(winget=os.path.join(lab, "winget"))       # installed and signed in already
    os.remove(os.path.join(lab, "signed"))
    os.remove(os.path.join(lab, "installed"))
    write(os.path.join(lab, "refuse"), "x")
    t2, opened2, _s = run_setup(winget=os.path.join(lab, "winget"))
    t3, opened3, _s = run_setup(winget="")
    check("P100-12 the owner: \"an auto install feature so I don't need to do anything on the pc\". One run of the "
          "setup, with stand-ins: Windows' package manager is asked for Tailscale by its exact name, without "
          "questions (winget install --id Tailscale.Tailscale --exact --silent ...); then Tailscale's sign-in is "
          "started and the page it names (\"To authenticate, visit:\") is opened in the browser, once; when the "
          "sign-in is done the run ends with this PC's Tailscale address. A PC that has it all already is done at "
          "once and opens nothing. When Windows refuses, or has no package manager, the run says so in words, "
          "opens Tailscale's download page and never hangs",
          t1.state == "done" and seen1[:1] == ["installing"] and "signin" in seen1 and
          opened1 == ["https://login.tailscale.com/a/1a2b3c4d5e"] and t1.info["ip"] == "100.101.102.103" and
          args1[:4] == ["install", "--id", "Tailscale.Tailscale", "--exact"] and "--silent" in args1 and
          "--accept-package-agreements" in args1 and t1b.state == "done" and opened1b == [] and
          t2.state == "failed" and opened2 == [co.TAILSCALE_DOWNLOAD] and "could not install Tailscale" in t2.text and
          "code 20" in t2.text and t3.state == "failed" and opened3 == [co.TAILSCALE_DOWNLOAD] and
          "no winget" in t3.text, (t1.state, seen1, opened1, args1, t1b.state, t2.state, t2.text, t3.text))
    bad_open = []
    t4 = co.TailscaleSetup(opener=bad_open.append)
    t4._open("javascript:alert(1)")
    t4._open("http://login.tailscale.com/a/x")
    t4._open("https://login.tailscale.com/a/x")
    t4._open("https://login.tailscale.com/a/x")
    check("P100-13 the setup opens only https pages, each one once (an address a program printed is never handed "
          "to the browser as another kind of link)", bad_open == ["https://login.tailscale.com/a/x"], bad_open)
    text = co.PAGE
    check("P100-6 the page writes what agents wrote as text, never as HTML (no innerHTML, outerHTML, "
          "insertAdjacentHTML, document.write or eval): a request such as \"Add a dash <b>ability</b>\" cannot "
          "become markup or a script on the phone; it is made for the iPhone's home screen (its own icon, full "
          "screen) and loads nothing from another address",
          not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function", text) and
          "textContent" in text and 'name="apple-mobile-web-app-capable"' in text and
          'rel="apple-touch-icon"' in text and not re.search(r"(?:src|href)=\"https?://", text) and
          "https://" not in text.split("<script>")[1], "")
    check("P100-7 the pairing code is long and new each time (two codes differ, 16 random bytes), and the address "
          "names the computer's network address, the port and the code",
          co.new_token() != co.new_token() and len(co.new_token()) >= 20 and
          re.match(r"^http://\d+\.\d+\.\d+\.\d+:%d/\?k=%s$" % (hub.port, re.escape(hub.token)), hub.url()) is not None,
          hub.url())


KNOWN_QR = "d1596dba93ce22a1a04fb0e91975c626fc04d6ef830831866979bc2bac78fcf4"


def t_replace_retry():
    print("\n== 9.4: a file a virus scanner holds for a moment")
    sys.path.insert(0, os.path.join(SRC, "src"))
    from agentkit import projects as pj
    if not hasattr(pj, "replace_file"):
        check("P94-4 replace_file", False, "no replace_file")
        return
    tmp = os.path.join(WORK, "rr.tmp")
    write(tmp, "x")
    tries, sleeps = [], []

    def flaky(a, b):
        tries.append(a)
        if len(tries) < 3:
            raise PermissionError("in use")
        os.replace(a, b)
    pj.replace_file(tmp, os.path.join(WORK, "rr.json"), replace=flaky, sleep=sleeps.append)
    write(tmp, "y")

    def never(a, b):
        raise PermissionError("in use")
    raised = False
    try:
        pj.replace_file(tmp, os.path.join(WORK, "rr2.json"), replace=never, sleep=lambda s: None)
    except PermissionError:
        raised = True
    check("P94-4 writing the app's files (settings, app.json, requests, the overlay's code at a version's first start) "
          "tries again while Windows says the file is in use (a virus scanner looks at a new file); after the last try "
          "the refusal is raised and the temporary file is gone",
          len(tries) == 3 and len(sleeps) == 2 and read(os.path.join(WORK, "rr.json")) == "x" and raised and
          not os.path.exists(tmp), (tries, sleeps, raised))

def t_updates():
    print("\n== 9.6: updates from the release page")
    sys.path.insert(0, os.path.join(SRC, "src"))
    try:
        from agentkit import updates as up
    except ImportError:
        check("P96-1 agentkit.updates", False, "no module")
        return
    import hashlib
    import io
    order = ["7.9", "7.91", "7.99", "7.991", "8.0", "9.5", "9.6", "9.91", "10.0"]
    keys = [up.version_key(v) for v in order]
    check("P96-1 versions are compared as the kit numbers them (7.9 < 7.91 < 7.99 < 7.991 < 8.0 ... 9.6 < 9.91 < "
          "10.0; \"v9.6\" is 9.6); a text that is no version is never newer",
          keys == sorted(keys) and len(set(keys)) == len(keys) and up.newer("v9.6", "9.5") and
          not up.newer("9.5", "9.5") and not up.newer("9.5", "9.6") and not up.newer("latest", "9.5") and
          up.newer("9.91", "9.9") and not up.newer("9.10", "9.2"), keys)
    data = b"MZ made-up installer" * 100
    sha = hashlib.sha256(data).hexdigest()
    def doc(**kw):
        d = {"version": "9.9", "file": "UE_AgentKit_Setup_9.9.exe", "sha256": sha, "size": len(data)}
        d.update(kw)
        return d
    good = up.parse_release(doc())
    v_form = up.parse_release(doc(version="v9.9"))
    elsewhere = up.parse_release(doc(file="https://example.com/UE_AgentKit_Setup_9.9.exe"))
    no_sum = up.parse_release(doc(sha256="abc"))
    check("P96-2 (9.7) a release is read from releases/latest.json in the owner's repository: its version, its "
          "installer (the file UE_AgentKit_Setup_<version>.exe in that same folder, never another address) and its "
          "SHA-256; without a proper checksum or with another file name there is no installer to fetch; a text that "
          "is no version is no release",
          good and good["version"] == "9.9" and good["url"] == up.DOWNLOADS + "UE_AgentKit_Setup_9.9.exe" and
          up.DOWNLOADS == "https://raw.githubusercontent.com/joshua-woloszyn/ue-agentkit/main/releases/" and
          up.API_LATEST == up.DOWNLOADS + "latest.json" and good["sha256"] == sha and v_form["version"] == "9.9" and
          elsewhere["url"] == "" and no_sum["url"] == "" and up.parse_release(doc(version="nightly")) is None and
          up.parse_release([]) is None, (good, elsewhere))

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    asked = []

    def opener(req, timeout=0):
        asked.append((req.full_url, dict(req.header_items())))
        if req.full_url.endswith("latest.json"):
            return Resp(json.dumps(doc()).encode())
        return Resp(data)
    res = up.check("9.5", opener=opener)
    same = up.check("9.9", opener=opener)

    def broken(req, timeout=0):
        raise OSError("no network")
    off = up.check("9.5", opener=broken)
    folder = os.path.join(WORK, "updates96")
    path = up.download(res["release"], folder, opener=opener)
    bad = dict(res["release"], sha256="0" * 64)
    refused = []
    for rel in (bad, dict(res["release"], sha256=""), dict(res["release"], url="https://example.com/x.exe")):
        try:
            up.download(rel, os.path.join(WORK, "updates96b"), opener=opener)
            refused.append(False)
        except ValueError:
            refused.append(True)
    left = os.listdir(os.path.join(WORK, "updates96b")) if os.path.isdir(os.path.join(WORK, "updates96b")) else []
    sent = " ".join("%s %s" % (u, h) for u, h in asked).lower()
    check("P104-1 the owner: \"Keep name ue-agentkit\": the repository the app asks is "
          "joshua-woloszyn/ue-agentkit, without the dash the old one had at its end, in every address the app "
          "builds from it (the version file, the installer's folder, the page it opens)",
          up.REPO == "joshua-woloszyn/ue-agentkit" and not up.REPO.endswith("-") and
          up.API_LATEST == "https://raw.githubusercontent.com/joshua-woloszyn/ue-agentkit/main/releases/latest.json"
          and up.PAGE == "https://github.com/joshua-woloszyn/ue-agentkit/tree/main/releases" and
          "ue-agentkit-/" not in up.DOWNLOADS + up.PAGE + up.API_LATEST, (up.REPO, up.PAGE, up.API_LATEST))
    check("P96-3 the check says whether a newer version is online (and nothing when it cannot be reached); the "
          "installer is kept only when it has the checksum the release names (a wrong one, none, or another site: refused, "
          "nothing left behind); nothing about the computer or its projects is sent",
          res.get("ok") and res.get("newer") is True and same.get("newer") is False and off.get("ok") is False and
          read_bytes(path) == data and refused == [True, True, True] and left == [] and
          not any(w in sent for w in (os.path.basename(WORK).lower(), "project", "9.5")), (res, off, refused, left))
    nsi = read(os.path.join(HERE, "installer", "installer.nsi"))
    check("P96-4 the installer run without its pages (/S, by the app's Update now) starts the app again",
          "IfSilent 0 +2\n    Exec '\"$INSTDIR\\${APP}.exe\"'" in nsi, "")

def t_installer():
    print("\n== 9.0: the Windows installer")
    script = read(os.path.join(HERE, "build_installer.sh"))
    nsi = read(os.path.join(HERE, "installer", "installer.nsi"))
    launcher = read(os.path.join(HERE, "installer", "launcher.c"))
    check("P90-18 the installer installs for this user only (no administrator question), with a Start menu and a "
          "desktop shortcut and an entry to remove it; removing it takes app.json away (each project's own window "
          "again); the official Python is pinned by version and checksum; UE AgentKit.exe starts the bundled "
          "pythonw.exe isolated (-I) with the kit and --app",
          "RequestExecutionLevel user" in nsi and "$LOCALAPPDATA\\Programs\\${APP}" in nsi and
          "$SMPROGRAMS\\${APP}.lnk" in nsi and "$DESKTOP\\${APP}.lnk" in nsi and
          'Delete "${APPHOME}\\app.json"' in nsi and "PYVER=3.13.17" in script and script.count("PYSHA_") >= 5 and
          '-I -X utf8 \\"' in launcher and "--app --launcher" in launcher and "runtime\\\\pythonw.exe" in launcher)
    tools = [shutil.which(t) for t in ("makensis", "x86_64-w64-mingw32-gcc", "x86_64-w64-mingw32-windres")]
    setup = bundle()
    if not all(tools) or os.name == "nt":
        testpaths.skip("test_90 P90-19: building the installer needs makensis and mingw-w64 (apt-get install nsis "
                       "gcc-mingw-w64-x86-64)")
        return
    rt = os.path.join(WORK, "fake_runtime")
    for f in ("pythonw.exe", "python.exe", "python313.dll", os.path.join("Lib", "os.py")):
        write(os.path.join(rt, f), "made-up\n")
    out = os.path.join(WORK, "UE_AgentKit_Setup_test.exe")
    p = subprocess.run(["bash", os.path.join(HERE, "build_installer.sh"), setup, out], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, env=dict(os.environ, UAK_INSTALLER_RUNTIME=rt), timeout=600)
    log = p.stdout.decode("utf-8", "replace")
    listing = ""
    if shutil.which("7z") and os.path.isfile(out):
        listing = subprocess.run(["7z", "l", out], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode(
            "utf-8", "replace")
    again = subprocess.run(["bash", os.path.join(HERE, "build_installer.sh"), setup, out], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, env=dict(os.environ, UAK_INSTALLER_RUNTIME=rt), timeout=120)
    has = [n in listing for n in ("UE AgentKit.exe", "app.ico", "app/ue_agentkit_setup.cmd", "runtime/pythonw.exe",
                                  "Uninstall UE AgentKit.exe")] if listing else None
    check("P90-19 the installer builds (a made-up Python stands in for the download): UE AgentKit.exe, its icon, the "
          "kit, the Python and the uninstaller are in it; an installer that exists is never replaced",
          p.returncode == 0 and os.path.getsize(out) > 100000 and (has is None or all(has)) and
          again.returncode == 2 and "never replaced" in again.stdout.decode("utf-8", "replace"),
          (p.returncode, log[-600:], has))


PROBE_1043 = r'''
import json, os, sys, time
src, apphome, docs = sys.argv[1:4]
sys.path.insert(0, os.path.join(src, "src"))
os.environ["UAK_APP_HOME"] = apphome
from agentkit import app as appmod, projects
import tkinter as tk, tkinter.font as tkfont

def pump(root, sec):
    end = time.time() + sec
    while time.time() < end:
        root.update()
        time.sleep(0.02)

def all_classes(w):
    res = [w.winfo_class()]
    for ch in w.winfo_children():
        res += all_classes(ch)
    return res

root = tk.Tk()
root.geometry("920x640+40+40")
ovmod = appmod.load_overlay(apphome)
A = appmod.App(root, tk, tkfont, ovmod, apphome, projects.load_settings(apphome), ["x"], None)
out = {}
pump(root, 1.5)
by = dict((p.name, p) for p in A.projects)
lock_of = lambda name: os.path.join(by[name].dir, "AgentKit", ".local", "overlay.lock")

# 1. Multi-tab same project + shared lock + '+' strip zone + companion dedup
t1 = A.open_tab(by["Alpha"], focus=True)
pump(root, 0.3)
one_name = t1.display_name()
t2 = A.open_tab(by["Alpha"], focus=True, new_tab=True)
pump(root, 0.3)
two_names = [t.display_name() for t in A.tabs]
has_plus = any(z[4] == "new_tab" for z in A.strip_zones)
comp_names = [nm for nm, _b in A.companion_tabs()]
A.close_tab(t1)
pump(root, 0.2)
lock_after_one_closed = projects.lock_free(lock_of("Alpha"))
after_one_name = A.tabs[0].display_name() if A.tabs else ""
A.close_tab(t2)
pump(root, 0.2)
lock_after_all_closed = projects.lock_free(lock_of("Alpha"))
out["multitab"] = [one_name, two_names, has_plus, comp_names, lock_after_one_closed, after_one_name,
                   lock_after_all_closed]

# 2. Concurrent sessions auto-open second tab + session pinning + dismissal
t_a1 = A.open_tab(by["Alpha"], focus=True)
pump(root, 0.3)
now = time.time()
act_path = os.path.join(by["Alpha"].dir, "AgentKit", ".local", "activity.jsonl")
with open(act_path, "w", encoding="utf-8") as fh:
    for ev in (
        {"ts": now - 20, "session": "sA", "kind": "prompt", "what": "Agent A work"},
        {"ts": now - 15, "session": "sA", "kind": "edit", "what": "Editing A.cpp", "files": ["Source/A.cpp"]},
        {"ts": now - 10, "session": "sB", "kind": "prompt", "what": "Agent B work"},
        {"ts": now - 5, "session": "sB", "kind": "edit", "what": "Editing B.cpp", "files": ["Source/B.cpp"]},
    ):
        fh.write(json.dumps(ev) + "\n")
pump(root, 1.4)
A._check_concurrent_sessions()
pump(root, 0.3)
conc_tabs = [(t.project.name, t.display_name(), t.session) for t in A.tabs_of(by["Alpha"])]
# Close the 2nd tab -> sB is dismissed and does not auto-reopen
if len(A.tabs_of(by["Alpha"])) >= 2:
    A.close_tab(A.tabs_of(by["Alpha"])[1])
    pump(root, 0.2)
A._check_concurrent_sessions()
pump(root, 0.2)
after_dismiss = len(A.tabs_of(by["Alpha"]))
out["concurrent"] = [conc_tabs, after_dismiss]

# 3. Shared docking layout across tabs of different projects + saved named layout
t_b = A.open_tab(by["Beta"], focus=True)
pump(root, 0.3)
custom_tree = ovmod.layout_dock(ovmod.DEFAULT_LAYOUT, "files", "steps", "left")
A.set_layout(custom_tree)
A.save_named_layout("Files Left", custom_tree)
pump(root, 0.2)
all_same_layout = all(ovmod.layout_equal(t.ov.get_layout(), custom_tree) for t in A.tabs if t.ov is not None)
saved_layouts_disk = projects.load_settings(apphome).get("layouts") or {}
out["layout"] = [all_same_layout, "Files Left" in saved_layouts_disk]

# 4. Real Tk dark frameless Plan (open_list) and File Inspect (open_changes) windows
A.show_tab(t_a1)
pump(root, 0.2)
ov_a = t_a1.ov
ov_a.open_changes("Source/A.cpp")
pump(root, 0.2)
cw = ov_a.chg_win
chg_info = [cw is not None, bool(cw and cw.overrideredirect()),
            cw.winfo_children()[0].cget("bg") if (cw and cw.winfo_children()) else "",
            bool(cw and ("Scrollbar" in all_classes(cw) or "TScrollbar" in all_classes(cw)))]
ov_a.close_changes()
ov_a.list_doc = {"ts": now, "planned": True, "blocks": ovmod.parse_list_text(
    "Task: Demo\n\nStep 1: Edit\n- modified: Source/A.cpp -- demo edit\n")}
ov_a.open_list()
pump(root, 0.2)
lw = ov_a.list_win
lst_info = [lw is not None, bool(lw and lw.overrideredirect()),
            lw.winfo_children()[0].cget("bg") if (lw and lw.winfo_children()) else "",
            bool(lw and ("Scrollbar" in all_classes(lw) or "TScrollbar" in all_classes(lw)))]
ov_a.close_list()
out["popups"] = [chg_info, lst_info, ovmod.LINE]

# 5. Home filter ("Hide not set up") + drag-and-drop project reordering + persistence + multi-tab restore
A.open_tab(by["Alpha"], focus=False, new_tab=True)
pump(root, 0.2)
A.show_home()
pump(root, 0.2)
A.toggle_hide_no_agent()
pump(root, 0.2)
shown_filtered = [p.name for p in A.shown_projects]
scan_filtered = A.scan_label.cget("text")
# Reorder shown projects: move index 0 to after index 1 (dst_i=2)
A._reorder_projects(0, 2)
pump(root, 0.2)
shown_reordered = [p.name for p in A.shown_projects]
# Toggle filter back off: Gamma reappears without losing Beta/Alpha custom order
A.toggle_hide_no_agent()
pump(root, 0.2)
shown_unfiltered = [p.name for p in A.shown_projects]
# Turn filter back on so we verify both filter and order restore on fresh App start
A.toggle_hide_no_agent()
pump(root, 0.2)
saved_before_restart = projects.load_settings(apphome)
A.quit()

# Fresh App instance restores filter, custom project order, saved layout, and multiple Alpha tabs!
root2 = tk.Tk()
root2.geometry("920x640+40+40")
A2 = appmod.App(root2, tk, tkfont, ovmod, apphome, projects.load_settings(apphome), ["x"], None)
pump(root2, 1.5)
out["home_restore"] = [
    shown_filtered, "hidden: not set up" in scan_filtered, shown_reordered, shown_unfiltered,
    bool(saved_before_restart.get("hide_no_agent")),
    bool(A2.hide_no_agent),
    [p.name for p in A2.shown_projects],
    [t.project.name for t in A2.tabs],
    ovmod.layout_equal(A2.get_layout(), custom_tree),
    "Files Left" in A2.get_layouts(),
]
A2.quit()
print(json.dumps(out))
'''


def t_1043_multitab_home_layout():
    """10.43: multi-tab same project (manual + auto-open on concurrent sessions), shared docking layout,
    Home screen filter & drag-to-reorder persistence, and dark frameless Plan/File Inspect windows."""
    print("\n== 10.43: multi-tab same project, Home filter & reorder, shared layout, dark popups")
    tkpy = tk_python()
    xvfb = shutil.which("Xvfb")
    if os.name == "nt" or not tkpy or not xvfb:
        testpaths.skip("test_90 P1043: needs a Python with tkinter and Xvfb")
        return
    setup = bundle()
    home = os.path.join(WORK, "home1043")
    docs = os.path.join(home, "Documents", "Unreal Projects")
    engine = os.path.join(testpaths.FIXTURES, "UE_5.7")
    for name in ("Alpha", "Beta", "Gamma"):
        proj = os.path.join(docs, name)
        testpaths.copy_fixture(os.path.join(testpaths.FIXTURES, "proj_template"), proj)
        for f in os.listdir(proj):
            if f.endswith(".uproject"):
                os.rename(os.path.join(proj, f), os.path.join(proj, name + ".uproject"))
        if name != "Gamma":
            subprocess.run([sys.executable, "-I", "-X", "utf8", setup, "--project", os.path.join(proj, name + ".uproject"),
                            "--engine", engine, "--yes", "--agents", "claude"], cwd=proj, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=300, env=dict(os.environ, UAK_NO_APP="1"))
    apphome = os.path.join(WORK, "apphome1043")
    display = ":%d" % (72 + os.getpid() % 18)
    xproc = subprocess.Popen([xvfb, display, "-screen", "0", "1400x900x24"], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        probe = os.path.join(WORK, "probe_1043.py")
        write(probe, PROBE_1043)
        env = dict(os.environ, DISPLAY=display, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                   UAK_NO_UPDATE_CHECK="1", XDG_DATA_HOME=os.path.join(home, ".local", "share"), UAK_NO_APP="1")
        p = subprocess.run([tkpy, "-I", probe, SRC, apphome, docs], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, timeout=240)
        try:
            r = json.loads(p.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            r = {}
        err = p.stderr.decode("utf-8", "replace")[-1500:]
        mt = r.get("multitab") or [None] * 7
        check("P1043-1 multiple tabs of the same project share one overlay.lock (closing one keeps it, closing all "
              "releases it), number themselves #1/#2, show the '+' button, and deduplicate in companion_tabs",
              mt == ["Alpha", ["Alpha #1", "Alpha #2"], True, ["Alpha"], False, "Alpha", True], (mt, err))
        cc = r.get("concurrent") or [[], 0]
        check("P1043-2 two concurrent active sessions auto-open a second pinned tab for the same project, and "
              "closing that tab remembers dismissal so it does not auto-reopen",
              len(cc[0]) == 2 and {row[2] for row in cc[0]} == {"sA", "sB"} and cc[1] == 1, (cc, err))
        check("P1043-3 docking layout and saved named layouts are shared across all open project tabs and persisted "
              "to settings.json",
              r.get("layout") == [True, True], (r.get("layout"), err))
        pop = r.get("popups") or [[], [], ""]
        check("P1043-4 Plan and File Inspect windows open as frameless dark popups matching the overlay border "
              "(LINE) with custom dark scrollbars (no native Tk Scrollbar)",
              pop[0] == [True, True, pop[2], False] and pop[1] == [True, True, pop[2], False], (pop, err))
        hr = r.get("home_restore") or [None] * 10
        check("P1043-5 Home 'Hide not set up' filter and custom drag-and-drop project order work together and are "
              "remembered across restarts alongside saved layouts and multi-tab restores",
              hr[0] == ["Alpha", "Beta"] and hr[1] is True and hr[2] == ["Beta", "Alpha"] and
              hr[3] == ["Beta", "Alpha", "Gamma"] and hr[4] is True and hr[5] is True and
              hr[6] == ["Beta", "Alpha"] and hr[7].count("Alpha") == 2 and "Beta" in hr[7] and
              hr[8] is True and hr[9] is True, (hr, err))
    finally:
        xproc.kill()


PROBE_1045 = r'''
import json, os, sys, time
sys.path.insert(0, os.path.join(sys.argv[1], "src"))
apphome, docs = sys.argv[2], sys.argv[3]
os.environ["UAK_APP_HOME"] = apphome
import tkinter as tk
import tkinter.font as tkfont
from agentkit import app as appmod, projects

def pump(root, secs=0.4):
    end = time.time() + secs
    while time.time() < end:
        try:
            root.update()
        except tk.TclError:
            break
        time.sleep(0.02)

def write_act(proj_dir, events):
    path = os.path.join(proj_dir, "AgentKit", ".local", "activity.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for ev in events:
            fh.write(json.dumps(ev) + "\n")

def make_app(open_first=None):
    root = tk.Tk()
    root.geometry("920x640+40+40")
    ovmod = appmod.load_overlay(apphome)
    A = appmod.App(root, tk, tkfont, ovmod, apphome, projects.load_settings(apphome), ["x"], None,
                   open_first=open_first)
    pump(root, 1.3)
    return root, A

out = {}
now = time.time()
alpha_dir = os.path.join(docs, "Alpha")

# Case 1: Session A asking a question (waiting) + Session B started after A and actively running.
# User had only 1 tab open (pinned to waiting sA) when closing the app window -> reopen opens BOTH live tabs,
# focuses actively running sB immediately, shows task-name labels, keeps sB dot "work" (blue) & sA dot "wait" (amber),
# suppresses duplicate waiting banner on sB, and companion_tabs puts sB first.
write_act(alpha_dir, [
    {"ts": now - 40, "session": "sA", "kind": "prompt", "what": "Fix door key"},
    {"ts": now - 35, "session": "sA", "kind": "wait", "what": "Asking you a question", "detail": "Which key?"},
    {"ts": now - 20, "session": "sB", "kind": "prompt", "what": "Build shader"},
    {"ts": now - 10, "session": "sB", "kind": "edit", "what": "Editing Shader.cpp", "files": ["Source/Shader.cpp"]},
])
projects.save_settings(apphome, {
    "open": [alpha_dir],
    "open_tabs": [{"dir": alpha_dir, "session": "sA"}],
    "active_tab": 0,
})
r1, A1 = make_app()
by1 = dict((p.name, p) for p in A1.projects)
tabs1 = A1.tabs_of(by1["Alpha"])
t1_info = [(t.session, t.display_name(), t.state, bool(t.waiting)) for t in tabs1]
cur1_sid = A1.current.session if A1.current else None
comp1_front = A1.companion_tabs()[0][1].front().session if A1.companion_tabs() else None
A1.quit()
saved_after_1 = projects.load_settings(apphome)
out["case1_wait_run_reopen"] = [t1_info, cur1_sid, comp1_front,
                                [x.get("session") for x in (saved_after_1.get("open_tabs") or [])]]

# Case 2: Session A asked a question AND IS NOW STOPPED (stop) + Session B is currently running.
# Even if saved settings had 1 tab pinned to stopped sA (and auto_open is False!), reopening automatically switches
# that finished tab to running sB and focuses it immediately.
write_act(alpha_dir, [
    {"ts": now - 40, "session": "sA", "kind": "prompt", "what": "Fix door key"},
    {"ts": now - 35, "session": "sA", "kind": "wait", "what": "Asking you a question", "detail": "Which key?"},
    {"ts": now - 30, "session": "sA", "kind": "stop"},
    {"ts": now - 20, "session": "sB", "kind": "prompt", "what": "Build shader"},
    {"ts": now - 10, "session": "sB", "kind": "edit", "what": "Editing Shader.cpp", "files": ["Source/Shader.cpp"]},
])
projects.save_settings(apphome, {
    "auto_open": False,
    "open": [alpha_dir],
    "open_tabs": [{"dir": alpha_dir, "session": "sA"}],
    "active_tab": 0,
})
r2, A2 = make_app()
by2 = dict((p.name, p) for p in A2.projects)
tabs2 = A2.tabs_of(by2["Alpha"])
out["case2_stopped_run_reopen"] = [
    [(t.session, t.state) for t in tabs2],
    A2.current.session if A2.current else None,
]
A2.quit()

# Case 3: Close ALL tabs of Alpha (dismissed), click Open overlay from Home -> clears dismissals, opens both live
# sessions (sA waiting + sB running) and focuses running sB. Close sA while auto_open=False -> sB's dot stays "work"
# while sB.waiting becomes True, clicking banner (focus_session) reopens sA, and closing sA + clicking '+' opens sA!
write_act(alpha_dir, [
    {"ts": now - 40, "session": "sA", "kind": "prompt", "what": "Fix door key"},
    {"ts": now - 35, "session": "sA", "kind": "wait", "what": "Asking you a question", "detail": "Which key?"},
    {"ts": now - 20, "session": "sB", "kind": "prompt", "what": "Build shader"},
    {"ts": now - 10, "session": "sB", "kind": "edit", "what": "Editing Shader.cpp", "files": ["Source/Shader.cpp"]},
])
projects.save_settings(apphome, {"auto_open": False, "open": []})
r3, A3 = make_app()
by3 = dict((p.name, p) for p in A3.projects)
A3.selected = by3["Alpha"]
A3.do_open_overlay()
pump(r3, 0.4)
reopened_sids = [t.session for t in A3.tabs_of(by3["Alpha"])]
reopened_cur = A3.current.session if A3.current else None
# Close both tabs -> both added to dismissed_sessions
for t in list(A3.tabs_of(by3["Alpha"])):
    A3.close_tab(t)
pump(r3, 0.2)
# Click Open overlay again -> clears dismissals, reopens both live tabs and focuses running sB
A3.selected = by3["Alpha"]
A3.do_open_overlay()
pump(r3, 0.4)
after_close_all_sids = [t.session for t in A3.tabs_of(by3["Alpha"])]
after_close_all_cur = A3.current.session if A3.current else None
# Close waiting sA tab only -> sB tab stays blue ("work"), sB.waiting becomes True
tab_sa = next(t for t in A3.tabs_of(by3["Alpha"]) if t.session == "sA")
tab_sb = next(t for t in A3.tabs_of(by3["Alpha"]) if t.session == "sB")
A3.close_tab(tab_sa)
pump(r3, 0.4)
sb_state_unshown, _ = tab_sb.status()
sb_waiting_unshown = bool(tab_sb.waiting)
# Clicking '+' (new_tab=True) with auto_open=False picks unclaimed sA instead of cloning sB
t_plus = A3.open_tab(by3["Alpha"], focus=True, new_tab=True)
pump(r3, 0.3)
plus_sid = t_plus.session if t_plus else None
# Close sA again and test focus_session("sA") (what clicking the waiting banner calls)
A3.close_tab(t_plus)
pump(r3, 0.2)
tab_sb.focus_session("sA")
pump(r3, 0.3)
banner_focus_sid = A3.current.session if A3.current else None
A3.quit()
out["case3_dismiss_plus_banner"] = [
    sorted(reopened_sids), reopened_cur,
    sorted(after_close_all_sids), after_close_all_cur,
    sb_state_unshown, sb_waiting_unshown, plus_sid, banner_focus_sid,
]

# Case 4: Finished tab switches automatically to a new running session starting later (len(live) == 1),
# stale/rotated saved session falls back cleanly, and session-start request with session opens/focuses that session.
write_act(alpha_dir, [
    {"ts": now - 20, "session": "sB", "kind": "prompt", "what": "Build shader"},
    {"ts": now - 15, "session": "sB", "kind": "edit", "what": "Editing Shader.cpp", "files": ["Source/Shader.cpp"]},
])
projects.save_settings(apphome, {
    "auto_open": True,
    "open": [alpha_dir],
    "open_tabs": [{"dir": alpha_dir, "session": "sMISSING"}],
    "active_tab": 0,
})
r4, A4 = make_app()
by4 = dict((p.name, p) for p in A4.projects)
stale_recovered_sid = A4.tabs_of(by4["Alpha"])[0].effective_session()
# Force pin to sB, then stop sB and start brand-new sC -> tab switches automatically from finished sB to running sC
t4 = A4.tabs_of(by4["Alpha"])[0]
t4.session = "sB"
t4.ov.pin_session("sB")
t4.manual_pin = False
with open(os.path.join(alpha_dir, "AgentKit", ".local", "activity.jsonl"), "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"ts": now - 5, "session": "sB", "kind": "stop"}) + "\n")
    fh.write(json.dumps({"ts": now - 2, "session": "sC", "kind": "prompt", "what": "New task C"}) + "\n")
    fh.write(json.dumps({"ts": now - 1, "session": "sC", "kind": "edit", "what": "Editing C.cpp",
                         "files": ["Source/C.cpp"]}) + "\n")
pump(r4, 1.2)
switched_to_sc = t4.session
# Now while sC is live, a session-start request for sD arrives -> opens a second tab for sD and focuses sD
projects.write_request(apphome, {"open": alpha_dir, "focus": True, "auto": True, "session": "sD"})
pump(r4, 0.8)
sd_tabs = [t.session for t in A4.tabs_of(by4["Alpha"])]
sd_cur = A4.current.session if A4.current else None
A4.quit()
out["case4_reuse_stale_session_req"] = [stale_recovered_sid, switched_to_sc, sorted(sd_tabs), sd_cur]

print(json.dumps(out))
'''


def t_1045_multisession_reopen():
    """10.45: multi-session close & reopen, waiting/stopped vs running priority, task-name tab labels,
    per-tab status dots, waiting banner suppression, dismissal reset, '+' smart session pick, and finished-tab reuse."""
    print("\n== 10.45: multi-session close & reopen, focus priority, tab labels, and tab reuse")
    tkpy = tk_python()
    xvfb = shutil.which("Xvfb")
    if os.name == "nt" or not tkpy or not xvfb:
        testpaths.skip("test_90 P1045: needs a Python with tkinter and Xvfb")
        return
    setup = bundle()
    home = os.path.join(WORK, "home1045")
    docs = os.path.join(home, "Documents", "Unreal Projects")
    engine = os.path.join(testpaths.FIXTURES, "UE_5.7")
    proj = os.path.join(docs, "Alpha")
    testpaths.copy_fixture(os.path.join(testpaths.FIXTURES, "proj_template"), proj)
    for f in os.listdir(proj):
        if f.endswith(".uproject"):
            os.rename(os.path.join(proj, f), os.path.join(proj, "Alpha.uproject"))
    subprocess.run([sys.executable, "-I", "-X", "utf8", setup, "--project", os.path.join(proj, "Alpha.uproject"),
                    "--engine", engine, "--yes", "--agents", "claude"], cwd=proj, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=300, env=dict(os.environ, UAK_NO_APP="1"))
    apphome = os.path.join(WORK, "apphome1045")
    display = ":%d" % (74 + os.getpid() % 16)
    xproc = subprocess.Popen([xvfb, display, "-screen", "0", "1400x900x24"], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        probe = os.path.join(WORK, "probe_1045.py")
        write(probe, PROBE_1045)
        env = dict(os.environ, DISPLAY=display, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                   UAK_NO_UPDATE_CHECK="1", XDG_DATA_HOME=os.path.join(home, ".local", "share"), UAK_NO_APP="1")
        p = subprocess.run([tkpy, "-I", probe, SRC, apphome, docs], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, timeout=240)
        try:
            r = json.loads(p.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            r = {}
        err = p.stderr.decode("utf-8", "replace")[-1500:]
        c1 = r.get("case1_wait_run_reopen") or [[], None, None, []]
        by_sid = dict((row[0], row) for row in c1[0])
        check("P1045-1 reopening the window with a waiting session (sA) and an actively running session (sB) opens "
              "both tabs, focuses sB right away, labels tabs with task names, keeps sB's dot blue ('work') with no "
              "duplicate waiting banner, sends sB first to companion, and persists pinned sessions on quit",
              set(by_sid.keys()) == {"sA", "sB"} and c1[1] == "sB" and c1[2] == "sB" and
              by_sid["sA"][1] == "Alpha \u00b7 Fix door key" and by_sid["sB"][1] == "Alpha \u00b7 Build shader" and
              by_sid["sA"][2] == "wait" and by_sid["sB"][2] == "work" and by_sid["sB"][3] is False and
              set(c1[3]) == {"sA", "sB"}, (c1, err))
        c2 = r.get("case2_stopped_run_reopen") or [[], None]
        check("P1045-2 reopening the window when saved Tab 1 was pinned to a stopped question session (sA) and sB is "
              "actively running automatically switches Tab 1 to sB and focuses it (even with auto_open off)",
              c2[0] == [["sB", "work"]] and c2[1] == "sB", (c2, err))
        c3 = r.get("case3_dismiss_plus_banner") or [None] * 8
        check("P1045-3 Open overlay clears dismissed sessions and focuses the running session; closing a waiting tab "
              "surfaces the waiting alert on the running tab without turning its dot amber; '+' picks the unclaimed "
              "session even with auto_open off; clicking the waiting banner opens & focuses the waiting tab",
              c3 == [["sA", "sB"], "sB", ["sA", "sB"], "sB", "work", True, "sA", "sA"], (c3, err))
        c4 = r.get("case4_reuse_stale_session_req") or [None] * 4
        check("P1045-4 stale saved session pins fall back to live sessions, a finished auto-pinned tab switches "
              "automatically to a new running session starting later, and a session-start request with session opens "
              "and focuses a tab for that session",
              c4 == ["sB", "sC", ["sC", "sD"], "sD"], (c4, err))
    finally:
        xproc.kill()


PROBE_1046 = r'''
import json, os, sys, time
src, apphome, docs = sys.argv[1:4]
sys.path.insert(0, os.path.join(src, "src"))
os.environ["UAK_APP_HOME"] = apphome
from agentkit import app as appmod, hookrules, projects
import tkinter as tk, tkinter.font as tkfont

def pump(root, secs=0.5):
    end = time.time() + secs
    while time.time() < end:
        try:
            root.update()
        except tk.TclError:
            break
        time.sleep(0.02)

root = tk.Tk()
root.geometry("920x640+40+40")
ovmod = appmod.load_overlay(apphome)
A = appmod.App(root, tk, tkfont, ovmod, apphome, projects.load_settings(apphome), ["x"], None)
pump(root, 1.0)
p = next(x for x in A.projects if x.name == "Alpha")
A.selected = p
A.do_rules()
pump(root, 0.6)
rp = A.rules_page
before = rp.spawn_agents
btns = sorted(rp.spawn_buttons.keys())
rp.set_spawn_agents("never")
pump(root, 0.6)
after_never = (rp.spawn_agents, hookrules.read_spawn_agents(p.dir))
rp.set_spawn_agents("always")
pump(root, 0.6)
after_always = (rp.spawn_agents, hookrules.read_spawn_agents(p.dir))
rp.set_spawn_agents("ask")
pump(root, 0.6)
after_ask = (rp.spawn_agents, hookrules.read_spawn_agents(p.dir))
A.quit()
print(json.dumps({"before": before, "btns": btns, "never": list(after_never),
                  "always": list(after_always), "ask": list(after_ask)}))
'''


def t_1046_spawn_agents_rules_page():
    """10.46: spawn_agents setting on RulesPage (Not allowed / At user's request / Always) reads and writes
    AgentKit/project.json cleanly and rejects invalid modes."""
    print("\n== 10.46: Spawning extra agents option on Project rules page")
    sys.path.insert(0, os.path.join(SRC, "src"))
    from agentkit import hookrules as hr
    setup = bundle()
    home = os.path.join(WORK, "home1046")
    docs = os.path.join(home, "Documents", "Unreal Projects")
    engine = os.path.join(testpaths.FIXTURES, "UE_5.7")
    proj = os.path.join(docs, "Alpha")
    testpaths.copy_fixture(os.path.join(testpaths.FIXTURES, "proj_template"), proj)
    for f in os.listdir(proj):
        if f.endswith(".uproject"):
            os.rename(os.path.join(proj, f), os.path.join(proj, "Alpha.uproject"))
    subprocess.run([sys.executable, "-I", "-X", "utf8", setup, "--project", os.path.join(proj, "Alpha.uproject"),
                    "--engine", engine, "--yes", "--agents", "antigravity"], cwd=proj, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=300, env=dict(os.environ, UAK_NO_APP="1"))
    bad_refused = False
    try:
        hr.set_spawn_agents(proj, "invalid")
    except ValueError:
        bad_refused = True
    check("P1046-1 hookrules.read_spawn_agents defaults to 'ask' and set_spawn_agents refuses invalid values",
          hr.read_spawn_agents(proj) == "ask" and bad_refused, (hr.read_spawn_agents(proj), bad_refused))
    tkpy = tk_python()
    xvfb = shutil.which("Xvfb")
    if os.name == "nt" or not tkpy or not xvfb:
        testpaths.skip("test_90 P1046-2: needs a Python with tkinter and Xvfb")
        return
    apphome = os.path.join(WORK, "apphome1046")
    display = ":%d" % (78 + os.getpid() % 14)
    xproc = subprocess.Popen([xvfb, display, "-screen", "0", "1400x900x24"], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        probe = os.path.join(WORK, "probe_1046.py")
        write(probe, PROBE_1046)
        env = dict(os.environ, DISPLAY=display, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                   UAK_NO_UPDATE_CHECK="1", XDG_DATA_HOME=os.path.join(home, ".local", "share"), UAK_NO_APP="1")
        p = subprocess.run([tkpy, "-I", probe, SRC, apphome, docs], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, timeout=180)
        try:
            r = json.loads(p.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            r = {}
        err = p.stderr.decode("utf-8", "replace")[-1500:]
        check("P1046-2 RulesPage shows the 3-mode Spawning extra agents selector and saves never/always/ask to "
              "AgentKit/project.json",
              r.get("before") == "ask" and r.get("btns") == ["always", "ask", "never"] and
              r.get("never") == ["never", "never"] and r.get("always") == ["always", "always"] and
              r.get("ask") == ["ask", "ask"], (r, err))
    finally:
        xproc.kill()


PROBE_1047 = r'''
import json, os, subprocess, sys, time
src, apphome, docs = sys.argv[1:4]
sys.path.insert(0, os.path.join(src, "src"))
os.environ["UAK_APP_HOME"] = apphome
from agentkit import app as appmod, projects
import tkinter as tk, tkinter.font as tkfont

def pump(root, secs=0.5):
    end = time.time() + secs
    while time.time() < end:
        try:
            root.update()
        except tk.TclError:
            break
        time.sleep(0.02)

alpha_dir = os.path.join(docs, "Alpha")
uak_py = os.path.join(alpha_dir, "AgentKit", "tools", "uak.py")
os.makedirs(apphome, exist_ok=True)
projects.register(apphome, [sys.executable, "-c", "pass"])
app_lock = projects.Lock(os.path.join(apphome, projects.LOCK))

def fire_hook(args, payload):
    env = dict(os.environ, UAK_APP_HOME=apphome, DISPLAY="", WAYLAND_DISPLAY="")
    env.pop("UAK_NO_APP", None)
    p = subprocess.run([sys.executable, "-I", uak_py] + list(args),
                       input=json.dumps(payload).encode("utf-8"),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=alpha_dir, env=env, timeout=30)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

root = tk.Tk()
root.geometry("920x640+40+40")
ovmod = appmod.load_overlay(apphome)
A = appmod.App(root, tk, tkfont, ovmod, apphome, projects.load_settings(apphome), [sys.executable, "-c", "pass"], None)
pump(root, 0.9)
p = next(x for x in A.projects if x.name == "Alpha")

# 1) Open Alpha tab (acquires overlay.lock), then close it (releases overlay.lock + marks session dismissed)
t1 = A.open_tab(p, focus=True, session="ag-chat-1047")
pump(root, 0.4)
A.close_tab(t1)
pump(root, 0.3)
closed_state = [len(A.tabs_of(p)), A.current is None]

# 2) Antigravity PreInvocation (invocationNum=0) after tab close reopens & focuses Alpha's tab
rc_ag, out_ag, err_ag = fire_hook(
    ["hook", "prompt", "--agent", "antigravity"],
    {"conversationId": "ag-chat-1047", "rootConversationId": "ag-chat-1047", "cwd": alpha_dir,
     "workspacePaths": [alpha_dir], "invocationNum": 0, "lastUserInput": "Back from restart"},
)
pump(root, 1.0)
reopen_ag = [rc_ag, out_ag.strip(), len(A.tabs_of(p)), A.current.session if A.current else None]

# 3) While Alpha's tab is already open (overlay.lock held), new chats write NO request and open NO duplicate tab
req_dir = os.path.join(apphome, "requests")
os.makedirs(req_dir, exist_ok=True)
fire_hook(
    ["hook", "prompt", "--agent", "antigravity"],
    {"conversationId": "ag-chat-1047", "rootConversationId": "ag-chat-1047", "cwd": alpha_dir,
     "workspacePaths": [alpha_dir], "invocationNum": 0, "lastUserInput": "Follow up while open"},
)
reqs_while_open = sorted(f for f in os.listdir(req_dir) if f.endswith(".json"))
pump(root, 0.5)
while_open_state = [reqs_while_open, len(A.tabs_of(p))]

# 4) Close tab again, then Claude Code UserPromptSubmit reopens & focuses Alpha's tab on the Claude session
A.close_tab(A.tabs_of(p)[0])
pump(root, 0.3)
rc_cl, _o_cl, _e_cl = fire_hook(
    ["hook", "activity", "--agent", "claude"],
    {"session_id": "cl-chat-1047", "cwd": alpha_dir, "hook_event_name": "UserPromptSubmit",
     "prompt": "Check after break"},
)
pump(root, 1.0)
reopen_cl = [rc_cl, len(A.tabs_of(p)), A.current.session if A.current else None]

# 5) Close tab, switch auto_open OFF, send new chat -> tab stays CLOSED
A.close_tab(A.tabs_of(p)[0])
pump(root, 0.3)
A.toggle_auto_open()
pump(root, 0.2)
fire_hook(
    ["hook", "prompt", "--agent", "antigravity"],
    {"conversationId": "ag-chat-1047", "rootConversationId": "ag-chat-1047", "cwd": alpha_dir,
     "workspacePaths": [alpha_dir], "invocationNum": 0, "lastUserInput": "Should stay closed"},
)
pump(root, 0.8)
auto_off_state = [A.auto_open, len(A.tabs_of(p)), A.current is None]

A.quit()
app_lock.release()
print(json.dumps({
    "closed": closed_state,
    "reopen_ag": reopen_ag,
    "while_open": while_open_state,
    "reopen_cl": reopen_cl,
    "auto_off": auto_off_state,
    "err_ag": err_ag[-200:],
}))
'''


def t_1047_chat_auto_open():
    """10.47: sending a new chat message reopens a closed project overlay tab in the desktop app, skips when already
    open (overlay.lock held), and respects the app's auto_open=False toggle."""
    print("\n== 10.47: new chat auto-opens closed overlay tab in desktop app")
    tkpy = tk_python()
    xvfb = shutil.which("Xvfb")
    if os.name == "nt" or not tkpy or not xvfb:
        testpaths.skip("test_90 P1047-1: needs a Python with tkinter and Xvfb")
        return
    setup = bundle()
    home = os.path.join(WORK, "home1047")
    docs = os.path.join(home, "Documents", "Unreal Projects")
    engine = os.path.join(testpaths.FIXTURES, "UE_5.7")
    proj = os.path.join(docs, "Alpha")
    testpaths.copy_fixture(os.path.join(testpaths.FIXTURES, "proj_template"), proj)
    for f in os.listdir(proj):
        if f.endswith(".uproject"):
            os.rename(os.path.join(proj, f), os.path.join(proj, "Alpha.uproject"))
    subprocess.run([sys.executable, "-I", "-X", "utf8", setup, "--project", os.path.join(proj, "Alpha.uproject"),
                    "--engine", engine, "--yes", "--agents", "antigravity,claude"], cwd=proj, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=300, env=dict(os.environ, UAK_NO_APP="1"))
    apphome = os.path.join(WORK, "apphome1047")
    display = ":%d" % (80 + os.getpid() % 12)
    xproc = subprocess.Popen([xvfb, display, "-screen", "0", "1400x900x24"], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        probe = os.path.join(WORK, "probe_1047.py")
        write(probe, PROBE_1047)
        env = dict(os.environ, DISPLAY=display, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                   UAK_NO_UPDATE_CHECK="1", XDG_DATA_HOME=os.path.join(home, ".local", "share"), UAK_NO_APP="1")
        p = subprocess.run([tkpy, "-I", probe, SRC, apphome, docs], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, timeout=180)
        try:
            r = json.loads(p.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            r = {}
        err = p.stderr.decode("utf-8", "replace")[-1500:]
        check("P1047-1 new chat (Antigravity PreInvocation / Claude UserPromptSubmit) reopens a closed project overlay "
              "tab and focuses it, skips when already open (no duplicate tab), and stays closed when auto_open is off",
              r.get("closed") == [0, True] and
              r.get("reopen_ag") == [0, "{}", 1, "ag-chat-1047"] and
              r.get("while_open") == [[], 1] and
              r.get("reopen_cl") == [0, 1, "cl-chat-1047"] and
              r.get("auto_off") == [False, 0, True], (r, err))
    finally:
        xproc.kill()


PROBE_1050 = r'''
import json, os, sys, time, subprocess, importlib.util
src, apphome, docs = sys.argv[1:4]
sys.path.insert(0, os.path.join(src, "src"))
import tkinter as tk, tkinter.font as tkfont
from agentkit import app as appmod, projects

def pump(root, secs=0.4):
    end = time.time() + secs
    while time.time() < end:
        root.update()
        time.sleep(0.02)

def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

ovmod = appmod.load_overlay(apphome)
uak = load_mod("uak_1050", os.path.join(src, "content", "runtime", "uak.py"))
os.environ["UAK_APP_HOME"] = apphome
alpha_dir = os.path.join(docs, "Alpha")
beta_dir = os.path.join(docs, "Beta")

out = {}

# Helper to capture RecMenu cascades + items
class RecMenu(object):
    all = []
    def __init__(self, *a, **k):
        self.items = []
        RecMenu.all.append(self)
    def add_command(self, label="", command=None, **k):
        self.items.append(("cmd", label, command))
    def add_cascade(self, label="", menu=None, **k):
        self.items.append(("cas", label, menu))
    def add_separator(self):
        pass
    def tk_popup(self, *a):
        pass
    def grab_release(self):
        pass

def pname(p):
    return os.path.basename(p.dir)

def tname(t):
    return pname(t.project)

class FakeButton(object):
    def __init__(self):
        self.is_iconic = False
        self.min_calls = 0
        self.restore_calls = 0
        self.hwnd = 0
        self.events = []
    def minimize(self):
        self.min_calls += 1
        self.events.append("minimize")
        self.is_iconic = True
        return True
    def restore(self):
        self.restore_calls += 1
        self.events.append("restore")
        self.is_iconic = False
        return True
    def iconic(self):
        return self.is_iconic
    def round(self, *a, **k):
        self.events.append("round")
        self.hwnd = 12345
    def destroy(self):
        pass
    def forget_window(self):
        pass

# 1) Fresh launch with start_minimized=True calls button.round() before minimize(), starts minimized with Alpha tab
# active (keeps saved small view), and preserves _pending_max until restore transition.
projects.save_settings(apphome, {"auto_open": "minimized", "view": "small", "maximized": True, "open": [], "folders": [docs]})
root1 = tk.Tk()
A1 = appmod.App(root1, tk, tkfont, ovmod, apphome, projects.load_settings(apphome),
                [sys.executable], os.path.join(src, "src", "agentkit", "app.py"),
                open_first=alpha_dir, start_minimized=True)
fake_btn = FakeButton()
A1.button = fake_btn
max_calls_1 = []
orig_max1 = A1._maximize
def spy_max1(val):
    max_calls_1.append(val)
    return orig_max1(val)
A1._maximize = spy_max1
min_calls_1 = []
orig_min1 = A1.minimize
def spy_min1():
    min_calls_1.append(1)
    return orig_min1()
A1.minimize = spy_min1
pump(root1, 0.9)
round_before_min = (fake_btn.events[:2] == ["round", "minimize"])
out["fresh_min"] = [
    len(min_calls_1) >= 1,
    A1.is_minimized(),
    [tname(t) for t in A1.tabs],
    tname(A1.current) if A1.current else None,
    A1.view,
    round_before_min,
]

# 2) While already minimized, incoming auto request under "minimized" keeps it minimized and opens Beta tab
projects.write_request(apphome, {"open": beta_dir, "focus": False, "auto": True, "minimized": True})
pump(root1, 0.9)
out["stay_min"] = [A1.is_minimized(), [tname(t) for t in A1.tabs]]

# 3) Manual {"show": True} restores from minimized, triggers _pending_max on iconic True->False transition, AND switches to full view
projects.write_request(apphome, {"show": True})
pump(root1, 0.9)
out["manual_show"] = [A1.is_minimized(), A1.view, True in max_calls_1]
A1._maximize(False)

# 4) While already open and visible, incoming auto request under "minimized" NEVER force-minimizes or hijacks Home
min_calls_1.clear()
A1.close_tab(next(t for t in A1.tabs if tname(t) == "Beta"))
pump(root1, 0.3)
projects.write_request(apphome, {"open": beta_dir, "focus": True, "auto": True})
pump(root1, 0.9)
no_force_min_base = [len(min_calls_1), A1.is_minimized(), [tname(t) for t in A1.tabs],
                     tname(A1.current) if A1.current else None]
A1.close_tab(next(t for t in A1.tabs if tname(t) == "Beta"))
A1.show_home()
pump(root1, 0.3)
projects.write_request(apphome, {"open": beta_dir, "focus": True, "auto": True})
pump(root1, 0.8)
no_hijack_home = (A1.current is None and "Beta" in [tname(t) for t in A1.tabs])
out["no_force_min"] = no_force_min_base + [no_hijack_home]

# 5) 3-way menu cascade + persistence + Home hint
RecMenu.all = []
real_menu = A1.tk.Menu
A1.tk.Menu = RecMenu
A1.window_menu(0, 0)
A1.tk.Menu = real_menu
top_menu = RecMenu.all[0]
ao_entry = [it for it in top_menu.items if it[0] == "cas" and it[1].startswith("Open a project's overlay by itself")]
sub_items = [x[1] for x in ao_entry[0][2].items] if ao_entry else []
A1.selected = next(p for p in A1.projects if pname(p) == "Alpha")
A1._details()
hint_min = A1.d_hint.cget("text")
A1.set_auto_open_mode("off")
saved_off = projects.load_settings(apphome).get("auto_open")
hint_off = A1.d_hint.cget("text")
A1.close_tab(next(t for t in A1.tabs if tname(t) == "Beta"))
pump(root1, 0.3)
projects.write_request(apphome, {"open": beta_dir, "focus": True, "auto": True})
pump(root1, 0.8)
dropped_off = [tname(t) for t in A1.tabs]
# Manual open in "off" mode still opens in full view
A1.set_view("small")
pump(root1, 0.2)
projects.write_request(apphome, {"open": beta_dir, "focus": True})
pump(root1, 0.8)
manual_off = [[tname(t) for t in A1.tabs], A1.view]
# do_open_overlay() switches to full view too
A1.set_view("small")
A1.selected = next(p for p in A1.projects if pname(p) == "Alpha")
A1.do_open_overlay()
pump(root1, 0.3)
do_open_full = [A1.view, tname(A1.current) if A1.current else None]
# overlay.show (focus_best_tab) switches to full view too
A1.set_view("small")
A1.tabs[0].ov.show()
pump(root1, 0.3)
ov_show_full = A1.view
A1.set_auto_open_mode("minimized")
saved_min = projects.load_settings(apphome).get("auto_open")
A1.set_auto_open_mode("on")
saved_on = projects.load_settings(apphome).get("auto_open")
hint_on = A1.d_hint.cget("text")
out["menu_modes"] = [
    ao_entry[0][1] if ao_entry else "",
    sub_items,
    "minimized to the taskbar" in hint_min,
    "does not open by itself" in hint_off,
    "opens by itself" in hint_on,
    saved_off, saved_min, saved_on,
    dropped_off, manual_off, do_open_full, ov_show_full,
]
A1.quit()

# 6) Manual fresh start after saved view="small" opens in full view, not minimized
projects.save_settings(apphome, {"auto_open": "minimized", "view": "small", "open": [], "folders": [docs]})
root2 = tk.Tk()
A2 = appmod.App(root2, tk, tkfont, ovmod, apphome, projects.load_settings(apphome),
                [sys.executable], os.path.join(src, "src", "agentkit", "app.py"),
                start_minimized=False)
pump(root2, 0.5)
out["manual_fresh"] = [A2.view, A2.is_minimized()]
A2.quit()

# 7) uak helpers (app_auto_open_mode, app_open minimized, overlay_launch minimized)
spawned = []
uak.app_command = lambda: [sys.executable, "-c", "pass"]
uak.app_running = lambda: False
uak.spawn_detached = lambda cmd, **kw: spawned.append(list(cmd))
req_dir = os.path.join(apphome, "requests")
if os.path.isdir(req_dir):
    for n in os.listdir(req_dir):
        os.remove(os.path.join(req_dir, n))
p_alpha = uak.Project(alpha_dir)
uak.app_open(p_alpha, focus=True, auto=True, minimized=True)
reqs = [json.load(open(os.path.join(req_dir, n), encoding="utf-8")) for n in sorted(os.listdir(req_dir))]
mode_min = uak.app_auto_open_mode()
projects.save_settings(apphome, {"auto_open": False})
mode_off = uak.app_auto_open_mode()
projects.save_settings(apphome, {"auto_open": True})
mode_on = uak.app_auto_open_mode()
# Standalone overlay_launch minimized
uak.app_command = lambda: None
uak.has_screen = lambda: True
uak.overlay_python = lambda proj, fresh=False: sys.executable
uak.overlay_script = lambda: os.path.join(src, "content", "runtime", "overlay.py")
spawned_sa = []
uak.spawn_detached = lambda cmd, **kw: spawned_sa.append(list(cmd))
uak.overlay_launch(p_alpha, auto=True, minimized=True)
out["uak_helpers"] = [mode_min, mode_off, mode_on, reqs, "--minimized" in (spawned[0] if spawned else []),
                      "--minimized" in (spawned_sa[0] if spawned_sa else [])]

# 8) Standalone overlay.py --minimized calls minimize() and restores via button.restore() to full view
root3 = tk.Tk()
feed3 = ovmod.Board([])
ov3 = ovmod.Overlay(root3, tk, tkfont, feed3, "Alpha", "", demo=ovmod.demo_events(), framed=False)
ov3_btn = FakeButton()
ov3.button = ov3_btn
ov3.set_view("small")
root3.after(40, ov3.minimize)
pump(root3, 0.5)
ov3_min = bool(ov3.minimized and ov3_btn.iconic())
ov3.show()
pump(root3, 0.3)
out["standalone_ov"] = [ov3_min, bool(ov3.minimized or ov3_btn.iconic()), ov3.view]
ov3.close()

print(json.dumps(out))
'''


def t_1050_overlay_launch_mode():
    print("\n== 10.50: 3-way overlay launch mode (on / minimized / off) and manual full view")
    tkpy = tk_python()
    xvfb = shutil.which("Xvfb")
    if os.name == "nt" or not tkpy or not xvfb:
        testpaths.skip("test_90 P1050-1: needs a Python with tkinter and Xvfb")
        return
    setup = bundle()
    home = os.path.join(WORK, "home1050")
    docs = os.path.join(home, "Documents", "Unreal Projects")
    engine = os.path.join(testpaths.FIXTURES, "UE_5.7")
    for name in ("Alpha", "Beta"):
        proj = os.path.join(docs, name)
        testpaths.copy_fixture(os.path.join(testpaths.FIXTURES, "proj_template"), proj)
        subprocess.run([sys.executable, "-I", "-X", "utf8", setup, "--project", proj, "--engine", engine, "--yes",
                        "--agents", "claude", "--editor-link", "none", "--delegation", "flexible"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       env=dict(os.environ, HOME=home, UAK_NO_APP="1"), timeout=180)
    apphome = os.path.join(home, "apphome")
    os.makedirs(apphome, exist_ok=True)
    display = ":97"
    xproc = subprocess.Popen([xvfb, display, "-screen", "0", "1280x900x24", "-nolisten", "tcp"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        probe = os.path.join(WORK, "probe_1050.py")
        write(probe, PROBE_1050)
        env = dict(os.environ, DISPLAY=display, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                   UAK_NO_UPDATE_CHECK="1", XDG_DATA_HOME=os.path.join(home, ".local", "share"), UAK_NO_APP="1",
                   UAK_APP_FRAMELESS="1")
        p = subprocess.run([tkpy, "-I", probe, SRC, apphome, docs], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, timeout=180)
        try:
            r = json.loads(p.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            r = {}
        err = p.stderr.decode("utf-8", "replace")[-1500:]
        check("P1050-1 fresh app start with --minimized calls button.round before minimize, starts minimized with "
              "project tab ready, and keeps saved small view",
              r.get("fresh_min") == [True, True, ["Alpha"], "Alpha", "small", True], (r.get("fresh_min"), err))
        check("P1050-2 auto request while already minimized stays minimized; manual show restores, triggers "
              "_pending_max, and switches to full view; auto request while open never force-minimizes or hijacks Home",
              r.get("stay_min") == [True, ["Alpha", "Beta"]] and
              r.get("manual_show") == [False, "full", True] and
              r.get("no_force_min") == [0, False, ["Alpha", "Beta"], "Alpha", True],
              (r.get("stay_min"), r.get("manual_show"), r.get("no_force_min"), err))
        mm = r.get("menu_modes") or []
        check("P1050-3 3-way menu submenu persists true/minimized/false, updates Home hints, drops auto requests when "
              "off, and manual opens always switch to full view",
              len(mm) == 12 and
              mm[0] == "Open a project's overlay by itself: Open minimized" and
              mm[1] == ["     Open normally", "\u2713 Open minimized", "     Never open by itself"] and
              mm[2] is True and mm[3] is True and mm[4] is True and
              mm[5] is False and mm[6] == "minimized" and mm[7] is True and
              mm[8] == ["Alpha"] and mm[9] == [["Alpha", "Beta"], "full"] and
              mm[10] == ["full", "Alpha"] and mm[11] == "full", (mm, err))
        check("P1050-4 manual fresh start opens in full view even when small view was saved; uak helpers pass "
              "--minimized; standalone overlay.py --minimized starts minimized and restores to full view",
              r.get("manual_fresh") == ["full", False] and
              r.get("uak_helpers") == ["minimized", "off", "on",
                                       [{"open": os.path.join(docs, "Alpha"), "focus": False, "auto": True,
                                         "minimized": True}], True, True] and
              r.get("standalone_ov") == [True, False, "full"],
              (r.get("manual_fresh"), r.get("uak_helpers"), r.get("standalone_ov"), err))
    finally:
        xproc.kill()


PROBE_WAVE4 = r'''
import json, os, sys, time
src, apphome, docs = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, os.path.join(src, "src"))
import tkinter as tk, tkinter.font as tkfont
from agentkit import app as appmod, hookrules, projects

ovmod = appmod.load_overlay(apphome)
appmod.use_palette(ovmod)
root = tk.Tk()
settings = projects.load_settings(apphome)
settings["folders"] = [docs]
projects.save_settings(apphome, settings)
A = appmod.App(root, tk, tkfont, ovmod, apphome, settings, [sys.executable], "")

def pump(sec=0.25):
    end = time.time() + sec
    while time.time() < end:
        root.update()
        time.sleep(0.02)

pump(0.8)
out = {}
# 1) _fade_poll is NOT scheduled when fade is False, and restarts when set_fade(True)
out["fade_idle_none"] = (A.fade is False and A._fade_job is None)
A.set_fade(True)
pump(0.1)
fade_on_job = A._fade_job is not None
A.set_fade(False)
pump(0.2)
fade_off_job = A._fade_job is None
out["fade_cycle"] = [fade_on_job, fade_off_job]

# 2) Open RulesPage; test keyboard focus isolation on ProjectList
by = dict((p.name, p) for p in A.projects)
A.selected = by["Alpha"]
A._details()
sel_before = A.selected.name
A.do_rules()
pump(0.3)
R = A.rules_page
A.plist.move(1)
A.plist._open_key()
pump(0.1)
out["focus_isolated"] = [A.page is R.page, A.selected.name == sel_before, len(A.tabs) == 0]

# 3) Draft retention + smooth in-place toggle/add/remove via real button .invoke()
draft_entry = R.entries["ask_first"]
draft_entry.insert(0, "Config/MyDraft.ini")
entry_id_before = str(draft_entry)
btn_mcp = R.rows["mcp-servers"]
btn_mcp.invoke()
pump(0.15)
same_widget_toggle = (str(R.entries["ask_first"]) == entry_id_before and
                      R.entries["ask_first"].get() == "Config/MyDraft.ini" and
                      btn_mcp.cget("text") == "Off")
# Add via Entry + button invoke (keeps other draft intact in place)
R.entries["never_touch"].insert(0, "Content/Core")
add_btn = next(c for c in R.entries["never_touch"].master.winfo_children()
               if c.winfo_class() == "Button" and c.cget("text") == "Add")
add_btn.invoke()
pump(0.15)
same_widget_add = (str(R.entries["ask_first"]) == entry_id_before and
                   R.entries["ask_first"].get() == "Config/MyDraft.ini" and
                   R.entries["never_touch"].get() == "" and
                   "Content/Core" in R.lists["never_touch"])
# Also check draft survives a full fill() (e.g. Set All On)
R.set_all(True)
pump(0.15)
draft_after_fill = R.entries["ask_first"].get()
out["inplace_and_draft"] = [same_widget_toggle, same_widget_add, draft_after_fill == "Config/MyDraft.ini"]

# 4) Hand-edited hooks.json warning appears on RulesPage without breaking accept/diff/undo
hpath = hookrules.custom_path(by["Alpha"].dir)
with open(hpath, "w", encoding="utf-8") as f:
    json.dump({"never_touch": ["Content/Core", 12345], "bogus_list": ["x"]}, f)
R.fill()
pump(0.15)
def all_labels(w):
    res = []
    for c in w.winfo_children():
        if c.winfo_class() == "Label":
            res.append(c.cget("text"))
        res.extend(all_labels(c))
    return res
lbls = all_labels(R.body)
out["custom_warns"] = [len(R.lists_warnings) >= 2,
                       any("bogus_list" in t for t in lbls),
                       any("unreadable or blank" in t for t in lbls)]

# 5) _fit_view clamps oversized coordinates into screen work area
A.rules_done(R)
pump(0.15)
root.geometry("600x400+9999+9999")
pump(0.15)
A.shrunk = True
A.full_h = 500
A._fit_view()
pump(0.2)
sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
out["fit_view_clamped"] = [root.winfo_x() + root.winfo_width() <= sw + 2,
                           root.winfo_y() + root.winfo_height() <= sh + 2]

print(json.dumps(out))
A.quit()
'''


def t_wave4_app_rules_and_fade():
    """Wave 4 [3c]+[2c]: RulesPage in-place updates, draft retention, focus isolation, custom warnings, _fade_poll & _fit_view."""
    print("\n== Wave 4: RulesPage polish, _fade_poll idle stop, and _fit_view clamp")
    tkpy = tk_python()
    xvfb = shutil.which("Xvfb")
    if os.name == "nt" or not tkpy or not xvfb:
        testpaths.skip("test_90_app Wave 4: needs tkinter + Xvfb")
        return
    setup = bundle()
    home = os.path.join(WORK, "home_w4")
    docs = os.path.join(home, "Unreal Projects")
    os.makedirs(docs, exist_ok=True)
    engine = os.path.join(testpaths.FIXTURES, "UE_5.7")
    for name in ("Alpha", "Beta"):
        proj = os.path.join(docs, name)
        testpaths.copy_fixture(os.path.join(testpaths.FIXTURES, "proj_template"), proj)
        os.rename(os.path.join(proj, "MyGame.uproject"), os.path.join(proj, name + ".uproject"))
        subprocess.run([sys.executable, "-I", "-X", "utf8", setup, "--project", proj, "--engine", engine, "--yes",
                        "--agents", "claude", "--editor-link", "none", "--delegation", "flexible"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       env=dict(os.environ, HOME=home, UAK_NO_APP="1"), timeout=180)
    apphome = os.path.join(home, "apphome")
    os.makedirs(apphome, exist_ok=True)
    display = ":96"
    xproc = subprocess.Popen([xvfb, display, "-screen", "0", "1280x900x24", "-nolisten", "tcp"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        probe = os.path.join(WORK, "probe_wave4.py")
        write(probe, PROBE_WAVE4)
        env = dict(os.environ, DISPLAY=display, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                   UAK_NO_UPDATE_CHECK="1", XDG_DATA_HOME=os.path.join(home, ".local", "share"), UAK_NO_APP="1",
                   UAK_APP_FRAMELESS="1")
        p = subprocess.run([tkpy, "-I", probe, SRC, apphome, docs], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, timeout=120)
        try:
            r = json.loads(p.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            r = {}
        err = p.stderr.decode("utf-8", "replace")[-1200:]
        check("W4-APP-1 _fade_poll stays idle when fade is off and restarts cleanly on set_fade(True)",
              r.get("fade_idle_none") is True and r.get("fade_cycle") == [True, True],
              (r.get("fade_idle_none"), r.get("fade_cycle"), err))
        check("W4-APP-2 ProjectList keyboard navigation and Return are ignored while RulesPage is open",
              r.get("focus_isolated") == [True, True, True], (r.get("focus_isolated"), err))
        check("W4-APP-3 RulesPage updates toggle/add in place via real button invokes and retains drafts across fill()",
              r.get("inplace_and_draft") == [True, True, True], (r.get("inplace_and_draft"), err))
        check("W4-APP-4 hand-edited hooks.json warnings surface on RulesPage and _fit_view clamps off-screen coords",
              r.get("custom_warns") == [True, True, True] and r.get("fit_view_clamped") == [True, True],
              (r.get("custom_warns"), r.get("fit_view_clamped"), err))
    finally:
        xproc.kill()


def main():
    print("tree under test: %s" % SRC)
    for fn in (t_detect, t_files, t_uak_route, t_pipe, t_window, t_replace_retry, t_updates, t_companion,
               t_installer, t_1043_multitab_home_layout, t_1045_multisession_reopen, t_1046_spawn_agents_rules_page,
               t_1047_chat_auto_open, t_1050_overlay_launch_mode, t_wave4_app_rules_and_fade):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            check("%s ran without an exception" % fn.__name__, False, "%s: %s" % (type(e).__name__, e))
    print("FAILURES: %d" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
