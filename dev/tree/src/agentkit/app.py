"""9.0, the owner: "can we rework this project to make it into an actual application where it detects your unreal
projects (or you can set an additional directory for it to check) you can select your unreal project and it gives the
option to do the agentkit setup (or update, check up, etc.) or to open the agentkit overlay manually (which would be
another tab of this application) where a home icon would be in the top left corner to take you back to the "project
select" area. if the user happes to have multiple projects open at once it adds another tab to this application rather
than adding a new window for the agentkit overlay."

9.1, the owner: "make the top bar collapse to be a part of the tabs bar ... the tabs switch to not be there in collapsed
view and instead its just the what and why, with no ability to switch tabs ... make sure the color scheme matches ...
remove the extra minimize and exit window buttons ... make keep on top the default with the ability to turn it off next
to the see through options and such, remove the corner snapping feature all together, and remove the option to "close
ue agentkit""; and the text size and "forced text fit" in the corner's menu. Two views ("One collapsed bar").

9.2, the owner: "add back in the "new user hints mode", and make the home screen more aesthetically pleasing, right now
the scroll and project window are contrasting the rest of the apps design. if theres any way to add in the "what and
why" when hovering over the icon in the task bar, add that". New user help for the app's own parts too (Hints, APP_HELP,
"New user help" in the corner's menu, for every tab), the list of projects drawn in the window's colours (ProjectList,
gui.ThinBar), and the taskbar button's preview a picture of who works, what and why (overlay.ButtonWin32.preview_*).

9.3, the owner: "The top of the window still doesn't look like it works with the rest of the app, if anything the
minimize, exit app, etc. should be on the same row as the rest of it instead of being a jarring extra row that doesn't
match color". On Windows the window has no system frame: minimize, maximize and close are the app's own, at the right
end of its one row (the corner, after "..."; in the collapsed bar minimize and close), an empty part of the row moves
the window and a double-click on it maximizes it, and a thin edge round the window resizes it (`frameless`).

9.4, the owner: "It has a big problem with crashing, especially on first open" ("it just disappears and this has been
since v9"), and: "Fix all these issues ... don't do any of your separate proposed fixes that add or change features".
The installed app runs on pythonw.exe, which has no console: every error went nowhere, and a line that wrote one
raised a second error instead (the app's rounds stopped for good; a failed start closed the app without a word). Now
the app keeps a record (start_log: app.log in the app's folder, Python's fault handler for a hard crash, the errors of
window events), its rounds go on after an error (tick), and a failed start says why (report_startup). The cause of
"especially on first open" was the installer's request to quit, left waiting when no app ran (projects.take_requests).

9.4 also, the owner: "Some features are missing like the option to make the app opaque when the mouse gets near (except
for the top bar and then everything reappears when clicking on the top bar and it resets when the mouse leaves the
window area), or the cycling of full window view, small window view, and bar only view( remove bar only view and make
it only be full window view and small window view, collapsed window view of just the bar can be removed since the
taskbar app displays that information)": the views of a project tab are full and small (set_view, short), and "Fade
when the mouse is near" (set_fade, _fade_poll: the page under the top row goes while the pointer is over the window).

9.6, the owner: "How can we set it up so that it doesn't need to be downloaded on my computer each time and versions
are automatically updated online so I can have it check for updates ?", and: "Leave the "update agentkit to..." as the
users option to update". The app looks at the owner's release page (agentkit/updates.py; "Check for updates" in the
corner's menu, and by itself once a day) and can fetch and run the installer of a newer version (update_now); a
project is still updated only by its own button.

The owner's answers (9.0): a normal window with a "Keep on top" switch; a real
Windows installer (tools/installer); an agent that starts working opens or brings forward its project's tab; and
besides "Set up" / "Update" and "Open overlay", one "More..." button for Check up, Change settings, Clean up notes and
memory, and Open in Unreal / the folder ("you can add all those actions behind a single button option").

One window: a strip of tabs at the top (the home icon first: the list of projects; then one tab per open project, with
its status dot), and below it the page of the tab picked. A project's tab is the overlay itself (content/runtime/
overlay.py, Overlay with host=): the same drawing, in the app's window. Setup runs as a program of its own (gui.run_pipe)
and asks its questions on the home page. A project's `uak overlay` reaches the app through app.json and requests/
(agentkit/projects.py); while a tab is open the app holds the project's overlay.lock, so every kit version's `uak`
sees "the overlay is open" and asks it to come forward through overlay.show, which the tab answers.

Standard library only (tkinter).
"""

import importlib.util
import os
import queue
import traceback
import subprocess
import sys
import threading
import time

from agentkit import VERSION, _content, companion, gui, hookrules, projects, updates, util

BG, PANEL, CARD, LINE = gui.BG, gui.PANEL, gui.CARD, gui.LINE
TEXT, DIM, FAINT, ACCENT, AMBER, GREEN = gui.TEXT, gui.DIM, gui.FAINT, gui.ACCENT, gui.AMBER, gui.GREEN
RED = "#ff6b7a"
APP_ID = "UEAgentKit.Overlay"   # the overlay's taskbar program id (overlay.APP_ID): one program on the taskbar
TICK_MS = 300
AUTO_CHECK_RETRY_MS = 60000  # 10.2: a failed check at the start is tried again after this long (twice)
URGENCY = {"wait": 4, "blocked": 3, "work": 2, "done": 1, "idle": 0}
# 9.4, the owner: "remove bar only view and make it only be full window view and small window view, collapsed window
# view of just the bar can be removed since the taskbar app displays that information" (9.1 to 9.3: full and collapsed)
VIEW_LABELS = (("full", "Full view: everything"), ("small", "Small view: only the headline"))
AUTO_OPEN_MODES = (
    ("on", "Open normally"),
    ("minimized", "Open minimized"),
    ("off", "Never open by itself"),
)


def _normalize_auto_open(value):
    if value is False or (isinstance(value, str) and value.strip().lower() in ("off", "never", "false")):
        return "off"
    if isinstance(value, str) and value.strip().lower() == "minimized":
        return "minimized"
    return "on"
FADE_MS = 100               # how often the pointer is looked for while "Fade when the mouse is near" is on
SIZES = (75, 100, 125, 150, 200)        # the text sizes the menu offers, in percent (the overlay's SCALES)
# 9.2, the owner: "add back in the "new user hints mode"": what each part of the app's own window shows and why it is
# there, in its tooltip while "New user help" is on (Hints). The parts of a project's tab are the overlay's (HELP).
APP_HELP = {
    "home": "Home: your Unreal projects. Why: pick one here to set up AgentKit in it, update it, or open its overlay.",
    "tab": "A project's overlay, as a tab of this window: who is working there, what they do and why. The dot is the "
           "kind of work going on now (blue: working, yellow: waiting for your yes, red: stopped by a safety rule, "
           "green: done). Why: one window for every project you have open.",
    "close": "Closes this tab. Nothing in the project changes, and the tab opens again by itself when an agent starts "
             "working there.",
    "new_tab": "Opens another tab for this project so you can watch multiple agents working on separate tasks at the "
               "same time. Right-click a tab to pick which agent session it follows.",
    "filter": "Hides projects that do not have AgentKit set up yet (remembered next time you open the app).",
    "corner": "The window's options: the view of the project tabs (full or small), the text size, fitting the text, "
              "the phone companion (experimental), "
              "see-through, fading when the mouse is near, keep on top, and this help. Why: everything about the "
              "window in one place.",
    "list": "Every Unreal project found on this computer: its name, what AgentKit says about it (not set up, set up, "
            "an update is ready), its engine and its folder. Click one to see what you can do with it; double-click "
            "opens its overlay; drag a project up or down to set your own order. Scroll with the mouse wheel or the "
            "thin bar at the right.",
    "details": "The project picked in the list: where it is, whether AgentKit is set up in it, and which Unreal "
               "Engine it uses.",
    "setup": "Sets up AgentKit in this project, or updates it to %s. Setup asks a few questions first; nothing "
             "changes before you answer." % VERSION,
    "overlay": "Opens this project's overlay as a tab of this window: who is working, what they do and why. It also "
               "opens by itself when an agent starts working in the project.",
    "more": "More for this project: its rules for agents, check up (the kit's health check), run setup again, "
            "clean up notes and memory, open it in the Unreal Editor or open its folder.",
    "rules": "This project's rules for agents. Why: you say which folders agents never touch and which commands "
             "they never run, and you can switch each of AgentKit's own checks off or on.",
    "add": "Adds a folder to look in, for projects kept somewhere other than Unreal's usual places.",
    "refresh": "Looks for projects again (after you made, moved or copied one).",
    "folders": "Where AgentKit looked for projects. Click to stop looking in a folder you added.",
    "update": "News about a newer UE AgentKit. Update now fetches it from the release page, closes the app, installs "
              "it and opens the app again. Your projects and settings stay; each project is updated only when you "
              "click its Update button.",
    # 9.3: the window's own buttons and its row (no system frame on Windows)
    "min": "Minimize: the window waits in the taskbar; its icon there brings it back.",
    "max": "Maximize: the window fills the screen; click again for its size before. A double-click on an empty part "
           "of the top row does the same.",
    "close_app": "Closes UE AgentKit. Nothing in your projects changes; it opens again by itself when an agent starts "
                 "working, or from the Start menu.",
    "drag": "An empty part of the top row: drag it to move the window, double-click it to fill the screen. Drag the "
            "window's thin edge to make it larger or smaller.",
}
KIND_COLORS = {"none": "dim", "older": "amber", "current": "green", "newer": "amber"}


def use_palette(ovmod):
    """9.1, the owner: "make sure the color scheme matches so it looks better": the app's window (its home page, the
    setup page, the strip of tabs) in the overlay's colours, the same as its tabs. The setup window's page reads its
    colours from gui's names when it draws, so those are set too (this process runs no setup window of its own)."""
    global BG, PANEL, CARD, LINE, TEXT, DIM, FAINT
    BG, PANEL, CARD, LINE = ovmod.BG, ovmod.PANEL, ovmod.CARD, ovmod.LINE
    TEXT, DIM, FAINT = ovmod.TEXT, ovmod.DIM, ovmod.FAINT
    gui.BG, gui.PANEL, gui.CARD, gui.LINE = BG, PANEL, CARD, LINE
    gui.TEXT, gui.DIM, gui.FAINT = TEXT, DIM, FAINT
NO_WINDOW = 0x08000000
LOG_NAME = "app.log"
LOG_MAX = 512 * 1024        # bytes; a larger record is kept as app.log.old and a new one begins
_LOG = {"file": None, "path": None, "quiet": False}
_STARTED = [None]           # when this process took the app's lock (main)


# -- 9.4: the app's record of what happened ---------------------------------------------------------------------------
def start_log(home):
    """The app's record, app.log in its folder (the installed app has no console: pythonw.exe). Without a console
    Python's own error output goes there too (sys.stderr, and on Windows the C library's stderr, where a "Fatal Python
    error" is written), and Python's fault handler writes there what ran when the process was stopped by Windows
    ("Windows fatal exception: access violation"). With a console the errors also go to it, as before. Returns the
    record's path, None when it cannot be written."""
    path = os.path.join(home, LOG_NAME)
    try:
        os.makedirs(home, exist_ok=True)
        try:                    # a long record is kept aside; when that cannot be done it just goes on
            if os.path.isfile(path) and os.path.getsize(path) > LOG_MAX:
                os.replace(path, path + ".old")
        except OSError:
            pass
        f = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return None
    quiet = sys.stderr is None
    _LOG.update(file=f, path=path, quiet=quiet)
    if sys.stdout is None:
        sys.stdout = f
    if quiet:
        sys.stderr = f
        if os.name == "nt":
            _crt_stderr_to(path)
    try:
        import faulthandler
        # (this thread only: on Windows the handler also sees errors that a library catches itself, and then
        # writes "Windows fatal exception" although the app goes on; the fewer lines such a false alarm has, the better)
        faulthandler.enable(file=f, all_threads=False)
    except Exception:  # noqa: BLE001
        pass
    where = sys.platform
    if os.name == "nt":
        try:
            v = sys.getwindowsversion()
            where = "Windows %d.%d.%d" % (v.major, v.minor, v.build)
        except Exception:  # noqa: BLE001
            pass
    log("=== UE AgentKit %s started (Python %s, %s, pid %d%s)" % (
        VERSION, sys.version.split()[0], where, os.getpid(), ", no console" if quiet else ""))
    return path


def _crt_stderr_to(path):
    """Windows without a console: the C library's stderr (where Python writes a fatal error before it ends) appends
    to the record too. Nothing when that cannot be done."""
    try:
        import ctypes
        crt = ctypes.CDLL("ucrtbase")
        crt.__acrt_iob_func.restype = ctypes.c_void_p
        crt.__acrt_iob_func.argtypes = [ctypes.c_uint]
        crt._wfreopen.restype = ctypes.c_void_p
        crt._wfreopen.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p]
        crt._wfreopen(path, "a", crt.__acrt_iob_func(2))
    except Exception:  # noqa: BLE001
        pass


def log(text):
    """One line (or more) in the record, with the time; to the console too where there is one. Never raises."""
    line = "%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text)
    f = _LOG["file"]
    outs = [f] if f is not None else []
    if sys.stderr is not None and sys.stderr is not f:
        outs.append(sys.stderr)
    for out in outs:
        try:
            out.write(line)
            out.flush()
        except Exception:  # noqa: BLE001
            pass


_SEEN = {}


def log_error(where, text):
    """An error in the record: in full the first time; the same one again is counted and said in one line at its
    2nd, 10th, 100th ... time (an error that comes back in every round must not fill the disk)."""
    key = (where, text)
    n = _SEEN[key] = _SEEN.get(key, 0) + 1
    if len(_SEEN) > 500:
        _SEEN.clear()
    if n == 1:
        log("%s:\n%s" % (where, text))
    elif n in (2, 10, 100, 1000, 10000, 100000):
        log("%s: the same again (%d times now): %s" % (where, n, text.strip().splitlines()[-1][:300]))


def log_exception(where):
    log_error(where, traceback.format_exc().rstrip())


def report_startup(text):
    """A start that failed: in the record, on the console where there is one, and (Windows without a console) in a
    message box, so the app never closes without a word."""
    log("UE AgentKit: %s" % text)
    if os.name == "nt" and (_LOG["quiet"] or _LOG["file"] is None):
        try:
            import ctypes
            words = "UE AgentKit could not start: %s" % text
            if _LOG["path"]:
                words += "\n\nWhat happened is written in:\n%s" % _LOG["path"]
            # an error box in front of the other windows (MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST)
            ctypes.windll.user32.MessageBoxW(None, words, "UE AgentKit", 0x10 | 0x10000 | 0x40000)
        except Exception:  # noqa: BLE001
            pass


def hex_rgb(rgb):
    return "#%02x%02x%02x" % tuple(int(c) for c in rgb)


def load_overlay(home):
    """The overlay's code (content/runtime/overlay.py and its pictures), written to the app's folder for this version
    and loaded from there: its pictures are found beside it, as in a project's AgentKit/tools."""
    folder = os.path.join(home, "runtime", VERSION)
    names = ["runtime/overlay.py"] + ["runtime/art/%s" % n for n in ("overlay_art_64.txt", "overlay_art_96.txt",
                                                                       "overlay_art_128.txt", "overlay_art_small.txt")]
    path = os.path.join(folder, "overlay.py")
    for rel in names:
        if not _content.exists(rel):
            continue
        text = _content.read(rel, overrides=False)
        dest = os.path.join(folder, *rel.split("/")[1:])
        try:
            with open(dest, encoding="utf-8") as f:
                same = f.read() == text
        except OSError:
            same = False
        if not same:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = "%s.%d.tmp" % (dest, os.getpid())
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            projects.replace_file(tmp, dest, tries=20, wait=0.15)   # 9.4: while a virus scanner holds the file
    spec = importlib.util.spec_from_file_location("uak_app_overlay", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def app_command(args, script_path, exe=None):
    """How a project's `uak` starts this app ([program, arguments]): the installed UE AgentKit.exe, else this Python
    (pythonw.exe on Windows: no console) with this setup file."""
    launcher = getattr(args, "launcher", None)
    if launcher and os.path.isfile(launcher):
        return [os.path.abspath(launcher)]
    exe = exe or sys.executable or "python3"
    if os.name == "nt":
        folder, name = os.path.split(exe)
        if name.lower() == "python.exe" and os.path.isfile(os.path.join(folder, "pythonw.exe")):
            exe = os.path.join(folder, "pythonw.exe")
    return [exe, "-I", "-X", "utf8", os.path.abspath(script_path), "--app"]


def windows_identity():
    """Windows, before the first window: sharp text on screens with scaling, and the app's own taskbar program (its
    icon, not Python's: overlay.main does the same)."""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        pass
    try:
        import ctypes
        set_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        set_id.argtypes = [ctypes.c_wchar_p]
        set_id(APP_ID)
    except Exception:  # noqa: BLE001
        pass


def shortcut_paths(env=None):
    """The installer's shortcuts (tools/installer/installer.nsi): the Start menu's and the desktop's UE AgentKit.lnk
    (the desktop where Windows says it is, also when OneDrive moved it)."""
    env = os.environ if env is None else env
    out = []
    appdata = env.get("APPDATA")
    if appdata:
        out.append(os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "UE AgentKit.lnk"))
    desktop = None
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
        desktop = os.path.expandvars(str(winreg.QueryValueEx(key, "Desktop")[0]))
        winreg.CloseKey(key)
    except (OSError, ImportError):
        desktop = os.path.join(env.get("USERPROFILE") or os.path.expanduser("~"), "Desktop")
    if desktop:
        out.append(os.path.join(desktop, "UE AgentKit.lnk"))
    return [p for p in out if os.path.isfile(p)]


def stamp_shortcuts(paths, aumid=APP_ID):
    """The installed app's shortcuts get the window's taskbar program id (System.AppUserModel.ID), so the window
    and a pinned shortcut are one button on the taskbar and "Pin to taskbar" pins the shortcut (Windows' rule for a
    program with its own id). COM through ctypes (IShellLinkW, IPersistFile, IPropertyStore): files only, no window
    is touched. Returns how many were stamped; never raises."""
    if os.name != "nt" or not paths:
        return 0
    try:
        import ctypes
        ole = ctypes.windll.ole32

        class GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort),
                        ("d", ctypes.c_ubyte * 8)]

        class PROPERTYKEY(ctypes.Structure):
            _fields_ = [("fmtid", GUID), ("pid", ctypes.c_uint32)]

        class PROPVARIANT(ctypes.Structure):
            _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                        ("r3", ctypes.c_ushort), ("data", ctypes.c_void_p), ("more", ctypes.c_void_p)]

        def guid(text):
            g = GUID()
            ole.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
            return g

        def call(obj, index, args, types):
            table = ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0]
            fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(
                ctypes.cast(table, ctypes.POINTER(ctypes.c_void_p))[index])
            return fn(obj, *args)
        ole.CoInitializeEx(None, 0x2)
        clsid, iid_link = guid("{00021401-0000-0000-C000-000000000046}"), guid("{000214F9-0000-0000-C000-000000000046}")
        iid_file, iid_store = guid("{0000010B-0000-0000-C000-000000000046}"), guid("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")
        key = PROPERTYKEY()
        key.fmtid, key.pid = guid("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"), 5      # PKEY_AppUserModel_ID
        done = 0
        for path in paths:
            link, pf, ps = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
            if ole.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid_link), ctypes.byref(link)) or \
                    not link.value:
                continue
            try:
                vp = (ctypes.c_void_p, ctypes.c_void_p)
                call(link.value, 0, (ctypes.byref(iid_file), ctypes.byref(pf)), vp)      # QueryInterface
                call(link.value, 0, (ctypes.byref(iid_store), ctypes.byref(ps)), vp)
                if not (pf.value and ps.value):
                    continue
                if call(pf.value, 5, (path, 2), (ctypes.c_wchar_p, ctypes.c_uint32)) != 0:     # Load, read-write
                    continue
                text = ctypes.create_unicode_buffer(aumid)
                pv = PROPVARIANT()
                pv.vt, pv.data = 31, ctypes.addressof(text)                                    # VT_LPWSTR
                if call(ps.value, 6, (ctypes.byref(key), ctypes.byref(pv)), vp) == 0 and \
                        call(ps.value, 7, (), ()) == 0 and \
                        call(pf.value, 6, (None, 1), (ctypes.c_wchar_p, ctypes.c_int)) == 0:   # SetValue Commit Save
                    done += 1
            finally:
                for obj in (ps, pf, link):
                    if obj.value:
                        call(obj.value, 2, (), ())                                             # Release
        return done
    except Exception:  # noqa: BLE001 - the shortcuts stay as they are; the app works
        return 0


def open_path(path):
    """Open a file or folder as a double-click in the file manager would (a .uproject: in the Unreal Editor), as a
    program of its own, never inside the app's window procedure."""
    if os.name == "nt":
        subprocess.Popen(["cmd", "/c", "start", "", path], creationflags=NO_WINDOW, close_fds=True)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


# -- a tab --------------------------------------------------------------------------------------------------------------
class Tab(object):
    """One project's overlay as a tab: its frame, the Overlay drawing in it (overlay.Overlay with host=self), and a
    reference to the project's overlay.lock while open. Multiple tabs for the same project share one lock and can each
    follow a different agent session."""

    def __init__(self, app, project, session=None, pinned_at=None):
        self.app, self.project = app, project
        self.session = str(session).strip() if session else None
        self.manual_pin = False
        self.pinned_at = (0.0 if pinned_at is None and not self.session else
                          (time.time() if pinned_at is None else float(pinned_at)))
        self._drawn_name = ""
        self.frame = app.tk.Frame(app.body, bg=BG)
        self.ov, self.lock, self.has_lock, self.state, self.why, self.waiting = None, None, False, "idle", "", False

    def effective_session(self):
        """The session ID this tab is currently showing (pinned ID, or its Board's front session)."""
        if self.session:
            return self.session
        if self.ov is not None and hasattr(self.ov.feed, "front"):
            try:
                sid = str(getattr(self.ov.feed.front(), "session", "") or "").strip()
                if sid:
                    return sid
            except Exception:  # noqa: BLE001
                pass
        return None

    def display_name(self):
        same = self.app.tabs_of(self.project)
        if len(same) <= 1 or self not in same:
            return self.project.name

        def _hint(t):
            if t.ov is not None and hasattr(t.ov.feed, "front"):
                try:
                    title = (t.ov.feed.front().title() or "").strip()
                    if title:
                        return self.app.ovmod.short(title, 22)
                except Exception:  # noqa: BLE001
                    pass
            return ""

        hint = _hint(self)
        if not hint:
            return "%s #%d" % (self.project.name, same.index(self) + 1)
        label = "%s \u00b7 %s" % (self.project.name, hint)
        if sum(1 for t in same if _hint(t) == hint) > 1:
            label = "%s #%d" % (label, same.index(self) + 1)
        return label

    # what Overlay asks of its host ------------------------------------------------------------------------------
    @property
    def on_top(self):
        return self.app.on_top

    @property
    def alpha(self):
        return self.app.alpha

    def minimize_app(self):
        self.app.minimize()

    def focus_tab(self, ov=None):
        self.app._manual_shown = True
        if self.app.view != "full":
            self.app.set_view("full")
        self.app.show_tab(self, raise_window=True)

    def focus_best_tab(self):
        self.app._manual_shown = True
        if self.app.view != "full":
            self.app.set_view("full")
        best = self.app._best_tab(self.app.tabs_of(self.project)) or self
        self.app.show_tab(best, raise_window=True)

    def focus_session(self, sid):
        sid = str(sid or "").strip()
        if sid:
            self.app.dismissed_sessions.get(self.project.key(), set()).discard(sid)
            self.app.open_tab(self.project, focus=True, session=sid)
        else:
            self.app.show_tab(self, raise_window=True)

    def open_sessions(self, exclude_self=False):
        out = set()
        for t in self.app.tabs_of(self.project):
            if exclude_self and t is self:
                continue
            sid = t.effective_session()
            if sid:
                out.add(sid)
        return out

    def close_tab(self, ov=None):
        self.app.close_tab(self)

    def stop_project(self):
        self.app.close_project_tabs(self.project)

    def open_another_tab(self):
        self.app.open_tab(self.project, focus=True, new_tab=True)

    def session_changed(self, ov, sid):
        self.session = str(sid).strip() if sid else None
        self.manual_pin = bool(getattr(ov, "manual_pin", False) and self.session)
        self.pinned_at = time.time() if self.session else 0.0
        if self.session:
            self.app.dismissed_sessions.get(self.project.key(), set()).discard(self.session)
        self.app._remember_tabs()
        self.app.titles_dirty = True
        self.app._layout()

    def get_layout(self):
        return self.app.get_layout()

    def get_layouts(self):
        return self.app.get_layouts()

    def set_layout(self, tree):
        self.app.set_layout(tree)

    def save_named_layout(self, name, tree):
        self.app.save_named_layout(name, tree)

    def delete_named_layout(self, name):
        self.app.delete_named_layout(name)

    def title_changed(self, ov=None):
        self.app.titles_dirty = True

    def view_changed(self, ov, view):
        self.app.set_view(view)

    def zoom_changed(self, ov, zoom):
        self.app.set_zoom(zoom)

    def set_alpha(self, value):
        self.app.set_alpha(value)

    def toggle_top(self):
        self.app.toggle_top()

    def set_fit(self, on):
        self.app.set_fit(on)

    def set_help(self, on):
        self.app.set_help(on)

    def tabs_width(self):
        """9.1: how much of the top bar's left the app's tabs take (the overlay draws its own items right of it)."""
        return self.app.tabs_width()

    # 9.3: the window's own buttons at the row's right end, and moving the window by the overlay's top bar
    @property
    def frameless(self):
        return self.app.frameless

    def corner_width(self, collapsed):
        return self.app.corner_width(collapsed)

    # 9.4: the app's fade ("Fade when the mouse is near")
    @property
    def fade(self):
        return self.app.fade

    def toggle_fade(self):
        self.app.set_fade(not self.app.fade)

    def pin(self):
        self.app.pin()

    def body_hidden(self):
        return self.app.collapsed()

    def move_start(self, x_root, y_root):
        return self.app.move_start(x_root, y_root)

    def move_to(self, x_root, y_root):
        self.app.move_to(x_root, y_root)

    def move_end(self):
        self.app.move_end()

    def toggle_max(self):
        self.app.toggle_max()

    def tab_shown(self, ov=None):
        return self.app.current is self and not self.app.is_minimized()

    # opening and closing ----------------------------------------------------------------------------------------
    def open(self, ovmod):
        """Acquire (or share) the project's overlay.lock, then create its Overlay."""
        main_dir = hookrules.worktree_main_dir(self.project.dir)
        agentkit = os.path.join(self.project.dir, "AgentKit")
        if not os.path.isdir(agentkit) and main_dir != os.path.abspath(self.project.dir):
            alt_ak = os.path.join(main_dir, "AgentKit")
            if os.path.isdir(alt_ak):
                agentkit = alt_ak
        local = hookrules.local_dir_for(self.project.dir)
        ok, why = self.app.acquire_project_lock(self.project, local)
        if not ok:
            self.why = why
            return False
        self.has_lock = True
        feed = ovmod.Board(ovmod.project_roles(agentkit))
        if self.session and hasattr(feed, "pin_session"):
            feed.pin_session(self.session)
        app = self.app
        self.ov = ovmod.Overlay(app.root, app.tk, app.tkfont, feed, self.project.name, local, host=self,
                                tools_dir=os.path.join(agentkit, "tools"))
        self.ov.view = app.view
        self.ov.zoom = app.zoom_for(self.ov)
        self.ov.fit_all = app.fit
        self.ov.help_on = app.help_on       # 9.2: "New user help" is the window's, for every tab
        return True

    def close(self):
        if self.ov is not None:
            self.ov.tab_closed = True
            for name in ("close_list", "close_changes", "close_save_layout", "replay_close"):
                try:
                    getattr(self.ov, name)()
                except Exception:  # noqa: BLE001
                    pass
            try:
                self.ov._tip_hide()
                self.ov._save_state()
            except Exception:  # noqa: BLE001
                pass
        if self.has_lock:
            self.has_lock = False
            self.app.release_project_lock(self.project)
        elif self.lock is not None:
            self.lock.release()
            self.lock = None
        try:
            self.frame.destroy()
        except self.app.tk.TclError:
            pass

    def status(self, now=None):
        """10.45: this tab's own session state for its dot (never overridden by another open tab's waiting) and its
        headline block. `self.waiting` tracks unshown waiting sessions for the banner and taskbar."""
        ov = self.ov
        if ov is None:
            return "idle", {}
        try:
            now = ov.now() if now is None else now
            v = ov.feed.view(now)
            waiting = bool(ov.others_waiting(now))
            self.waiting = waiting          # 9.4: for the taskbar button too ("another session asks")
            return self.app.ovmod.status_state(v, False), v
        except Exception:  # noqa: BLE001
            return "idle", {}


# -- the app ------------------------------------------------------------------------------------------------------------
class App(object):
    def __init__(self, root, tk, tkfont, ovmod, home, settings, command, script_path, open_first=None,
                 installed=False, start_minimized=False):
        self.root, self.tk, self.tkfont, self.ovmod, self.home = root, tk, tkfont, ovmod, home
        self.installed = installed      # started by the installed UE AgentKit.exe
        self.settings, self.command, self.script_path = settings, command, script_path
        self.tabs, self.current, self.page = [], None, None
        self.project_locks = {}         # 10.43: project.key() -> [Lock, refcount] so multiple tabs share overlay.lock
        self.dismissed_sessions = {}    # 10.43: project.key() -> set(sid) closed manually by the owner
        # 9.4: a request to quit older than this start is not for this app (take_requests); the start is when the
        # app took its lock (main), so a request written while the window was being made still counts
        self.started = _STARTED[0] or time.time()
        # 9.6: updates from the owner's release page (agentkit/updates.py)
        self.updater, self.update_release, self.update_manual = updates.Worker(), None, False
        self.auto_check = settings.get("update_check") is not False
        self.update_news = ""       # 10.2: the newer version the start's check found (a dot on the menu button)
        self.update_state, self.update_closed = None, False     # 10.3: what the update's line says (_update_say)
        # 10.2, the owner: "an option to set it to never auto open": 3-way mode for every project (the menu)
        self.auto_open_mode = _normalize_auto_open(settings.get("auto_open"))
        self.auto_open = (self.auto_open_mode != "off")
        self.start_minimized = bool(start_minimized)
        self._manual_shown = False
        self.rules_page = None      # 10.2: the Project rules page while it is open
        self.projects, self.shown_projects, self.scanning, self.scan_id = [], [], False, 0
        self.hide_no_agent = settings.get("hide_no_agent") is True
        raw_order = settings.get("project_order")
        self.project_order = [str(k) for k in raw_order if isinstance(k, str) and k.strip()] if isinstance(raw_order, list) else []
        self.selected = None
        # 9.1, the owner: "make keep on top the default with the ability to turn it off"
        self.on_top = settings.get("on_top") is not False
        try:
            self.alpha = min(1.0, max(0.5, float(settings.get("alpha") or 1.0)))
        except (TypeError, ValueError):
            self.alpha = 1.0
        # 9.4: full or small (9.1 to 9.3's collapsed bar reads as the small view). Manual open always uses full view.
        self.view = "small" if (self.start_minimized and settings.get("view") in ("small", "bar")) else "full"
        # 9.4, the owner: "the option to make the app opaque when the mouse gets near (except for the top bar and
        # then everything reappears when clicking on the top bar and it resets when the mouse leaves the window
        # area)": the overlay's "Fade under the cursor" for the app (set_fade, _fade_poll)
        self.fade = settings.get("fade") is True
        self.fading, self.pinned, self.unfaded_at, self.restored_at = False, False, 0.0, 0.0
        self._fade_job = None
        try:
            self.zoom = float(settings.get("zoom") or 0) or None
        except (TypeError, ValueError):
            self.zoom = None
        self.fit = settings.get("fit_text") is True          # 9.1: "Fit the text" for every tab
        self.help_on = settings.get("help") is not False     # 9.2: "New user help", on at first
        # 9.3: on Windows no system frame (its title bar was a row of its own in Windows' colours): the window's own
        # minimize, maximize and close in the app's row. UAK_APP_FRAMELESS=1 / 0 asks for it or not elsewhere too.
        env = os.environ.get("UAK_APP_FRAMELESS", "")
        self.frameless = env == "1" or (util.IS_WINDOWS and env != "0")
        self.maximized = self.frameless and settings.get("maximized") is True
        self.normal_geo, self.framed_min, self.min_asked = None, False, None
        self.edge_drag, self.move_drag, self.pads_now, self.corner_hot, self.corner_zones = None, None, None, None, []
        self.full_h = settings.get("full_h") if isinstance(settings.get("full_h"), int) else None
        self.titles_dirty, self.pending, self.closing, self.shrunk = True, [], False, False
        self.spacers = []           # the top of each page, under the strip of tabs (_layout keeps it as tall)
        self.button, self.setup_run, self.output_run = None, None, None
        self.k = gui.screen_scale(root)
        fam = "Segoe UI" if util.IS_WINDOWS else ("Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans")
        self.fam = fam
        self.f_title, self.f_big = (fam, 15, "bold"), (fam, 13, "bold")
        self.f, self.f_small, self.f_bold = (fam, 10), (fam, 9), (fam, 10, "bold")
        root.title("UE AgentKit")
        root.configure(bg=BG)
        self.wsys = str(root.tk.call("tk", "windowingsystem"))
        if self.frameless:
            root.overrideredirect(True)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        geo = ovmod.parse_geometry(settings.get("geometry")) if settings.get("geometry") else None
        if geo and 400 <= geo[0] and 200 <= geo[1]:
            # 9.4: where it was, on the screen it was on (it was pulled to the main screen at every start); a place
            # that is on no screen any more is moved into the nearest one
            try:
                left, top, right, bottom = ovmod.Overlay.screen_box(self, geo[2], geo[3], geo[0], geo[1])
            except Exception:  # noqa: BLE001
                left, top, right, bottom = 0, 0, sw, sh
            gw, gh = min(geo[0], right - left), min(geo[1], bottom - top)
            root.geometry("%dx%d+%d+%d" % (gw, gh, max(left, min(geo[2], right - gw)),
                                           max(top, min(geo[3], bottom - gh))))
            geo = (gw, gh, max(left, min(geo[2], right - gw)), max(top, min(geo[3], bottom - gh)))
        else:
            root.geometry("%dx%d" % (min(int(980 * self.k), int(sw * 0.9)), min(int(680 * self.k), int(sh * 0.85))))
        root.minsize(int(320 * self.k), int(20 * self.k))
        self._pending_max = bool(self.maximized and self.start_minimized)
        self._was_minimized = False
        if self.maximized:          # 9.3: maximized when it was closed: its size before kept for the way back
            self.normal_geo = geo and tuple(geo[:4])
            if not self.start_minimized:
                self.root.after(50, lambda: self._maximize(True))
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self._style()
        self.hints = Hints(self)
        # 9.3: a window without a frame gets an edge of its own under the page: a hairline round it, the row's
        # colours beside the row, and a few pixels to grab for a new size (draw_edge, _edge_*)
        self.edge = None
        if self.frameless:
            self.edge = tk.Canvas(root, bg=BG, highlightthickness=0, bd=0)
            self.edge.place(x=0, y=0, relwidth=1.0, relheight=1.0)
            self.edge.bind("<Configure>", lambda e: self.draw_edge())
            self.edge.bind("<Motion>", self._edge_motion)
            self.edge.bind("<Leave>", lambda e: self.edge.configure(cursor=""))
            self.edge.bind("<ButtonPress-1>", self._edge_press)
            self.edge.bind("<B1-Motion>", self._edge_move)
            self.edge.bind("<ButtonRelease-1>", self._edge_release)
            root.bind("<Map>", self._mapped, add="+")
        self.body = tk.Frame(root, bg=BG)
        self.body.pack(fill="both", expand=True)
        # 9.1, the owner: "make the top bar collapse to be a part of the tabs bar". The strip of tabs (the house icon,
        # one tab per project) and the corner's menu are laid over the top of the page: over the overlay's own top
        # bar on a project tab (its left part, and its right end), over the top of the home page elsewhere; the
        # (_layout)
        self.strip = tk.Canvas(root, bg=PANEL, highlightthickness=0, bd=0)
        self.strip.bind("<Button-1>", self._strip_click)
        self.strip.bind("<B1-Motion>", lambda e: self.move_to(e.x_root, e.y_root))
        self.strip.bind("<ButtonRelease-1>", lambda e: self.move_end())
        self.strip.bind("<Double-Button-1>", self._strip_double)
        for seq in ("<Button-3>", "<Button-2>", "<Control-Button-1>"):
            self.strip.bind(seq, self._strip_menu)
        self.strip.bind("<Motion>", self._strip_motion)
        self.strip.bind("<Leave>", lambda e: self._strip_motion(None))
        self.strip.bind("<Configure>", lambda e: self.draw_strip())
        self.corner = tk.Canvas(root, bg=PANEL, highlightthickness=0, bd=0, cursor="hand2")
        self.corner.bind("<ButtonPress-1>", self._corner_press)
        self.corner.bind("<ButtonRelease-1>", self._corner_release)
        self.corner.bind("<Motion>", lambda e: self.draw_corner(self._corner_at(e.x)))
        self.corner.bind("<Leave>", lambda e: self.draw_corner(""))
        self.corner.bind("<Configure>", lambda e: self.draw_corner())
        self.strip_zones, self.strip_hot = [], None
        self.hints.add(self.strip, lambda e: self._strip_at(e.x, e.y)[0] or ("drag" if self.frameless else None))
        self.hints.add(self.corner, lambda e: {"menu": "corner", "close": "close_app"}.get(
            self._corner_at(e.x), self._corner_at(e.x)))
        if self.zoom is None:
            self.zoom = self.k
        self.home_page, self.home_inner = self.new_page()
        self._build_home()
        self._set_icon()
        self._apply_window()
        self.show_home()
        self.refresh()
        self._startup_restore = False
        self._saved_active_tab = settings.get("active_tab")
        saved_tabs = settings.get("open_tabs")
        if isinstance(saved_tabs, list) and saved_tabs:
            for item in saved_tabs:
                if isinstance(item, dict) and item.get("dir"):
                    self.pending.append({"open": item["dir"], "session": item.get("session"), "focus": False,
                                         "quiet": True, "new_tab": True, "restore": True})
                    self._startup_restore = True
        else:
            for folder in list(settings.get("open") or []):
                self.pending.append({"open": folder, "focus": False, "quiet": True, "new_tab": True, "restore": True})
                self._startup_restore = True
        if open_first:
            if self.start_minimized:
                self.pending.append({"open": open_first, "focus": False, "auto": True, "minimized": True})
            else:
                self.pending.append({"open": open_first, "focus": True})
        if os.name == "nt":
            self._button_start()
        if self.start_minimized:
            self.root.after(40, self._apply_start_minimized)
        # 10.0 (experimental): the phone companion, when the owner switched it on
        self.hub, self.hub_error, self.hub_win, self.hub_sent = None, "", None, 0.0
        self.ts = {"state": "unknown", "info": None, "new": False}     # this computer in Tailscale, once asked
        self.ts_setup = None        # companion.TailscaleSetup while "Set up Tailscale on this PC" runs
        self.hub_note = ""
        if settings.get("companion") is True:
            self.companion_start()
        root.after(TICK_MS, self.tick)
        self._ensure_fade_poll()
        root.after(5000, self._auto_check)

    def _apply_start_minimized(self):
        if self.closing or self._manual_shown:
            return
        if self.button is not None and not getattr(self.button, "hwnd", 0):
            try:
                self.button.round("UE AgentKit", {"kind": "idle"}, False, [])
            except Exception:  # noqa: BLE001
                pass
        self.minimize()

    # -- look -----------------------------------------------------------------------------------------------------
    def _style(self):
        from tkinter import ttk
        self.ttk = ttk
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except self.tk.TclError:
            pass
        # 9.1: every menu of the window (the corner's, More..., a tab's right-click menu) in the same colours
        for key, value in (("background", PANEL), ("foreground", TEXT), ("activeBackground", self.ovmod.CARD_HI),
                           ("activeForeground", TEXT), ("disabledForeground", FAINT), ("selectColor", TEXT),
                           ("relief", "flat"), ("activeBorderWidth", 0)):
            self.root.option_add("*Menu." + key, value)

    def make_button(self, parent, text, command, primary=False, state="normal"):
        """9.2: the other buttons a shade lighter than the panels (on the side panel they were its own colour)."""
        b = self.tk.Button(parent, text=text, command=command, bd=0, padx=int(14 * self.k), pady=int(6 * self.k),
                           cursor="hand2", disabledforeground=FAINT, state=state, highlightthickness=0)
        self.paint_button(b, primary)
        return b

    def paint_button(self, b, primary):
        """A button as the blue one (the thing to do next) or as the others."""
        ov = self.ovmod
        b.configure(font=self.f_bold if primary else self.f,
                    bg=ACCENT if primary else ov.CARD_HI, fg="#0b1220" if primary else TEXT,
                    activebackground="#7cbcff" if primary else ov.mix(ov.CARD_HI, TEXT, 0.14),
                    activeforeground="#0b1220" if primary else TEXT)

    def _side_buttons(self, kind):
        """9.5: the side panel's buttons for a project (its AgentKit kind; None: no project picked): which are
        there, top to bottom, and which one is blue. [(button, blue)]."""
        if kind == "none":          # not set up: no overlay yet, setting it up is the thing to do
            order = [(self.b_setup, True), (self.b_overlay, False)]
        elif kind in ("older", "newer"):
            order = [(self.b_overlay, True), (self.b_setup, False)]
        else:                       # up to date (or none picked): setup again is in More
            order = [(self.b_overlay, True)]
        pad = int(14 * self.k)
        for b in (self.b_setup, self.b_overlay):
            b.pack_forget()
        for b, blue in order:
            self.paint_button(b, blue)
            b.pack(fill="x", padx=pad, pady=(0, int(6 * self.k)), before=self.b_more)
        return order

    def _set_icon(self):
        ov = self.ovmod
        try:
            import base64
            self.icon_pictures = [self.tk.PhotoImage(master=self.root, format="png",
                                                     data=base64.b64encode(ov.png_argb(n, ov.app_icon_pixels(n))))
                                  for n in (16, 24, 32, 48, 64, 256)]
            self.root.iconphoto(True, *self.icon_pictures)
        except Exception:  # noqa: BLE001 - a Tk without PNG: Tk's own icon
            pass

    # -- the home page --------------------------------------------------------------------------------------------
    def new_page(self):
        """A page of the window: its top as tall as the strip of tabs over it (_layout), then the page's own part.
        Returns (the page, its own part)."""
        page = self.tk.Frame(self.body, bg=BG)
        top = self.tk.Frame(page, bg=BG, height=self.row_h())
        top.pack(fill="x")
        top.pack_propagate(False)
        self.spacers.append(top)
        inner = self.tk.Frame(page, bg=BG)
        inner.pack(fill="both", expand=True)
        page.uak_inner = inner      # 10.3: where the update's line goes when this page is the one shown
        return page, inner

    def _build_home(self):
        tk, k = self.tk, self.k
        page = self.home_inner
        head = tk.Frame(page, bg=BG)
        head.pack(fill="x", padx=int(16 * k), pady=(int(14 * k), int(6 * k)))
        tk.Label(head, text="Your Unreal projects", bg=BG, fg=TEXT, font=self.f_title).pack(side="left")
        b_refresh = self.make_button(head, "Refresh", self.refresh)
        b_refresh.pack(side="right")
        b_add = self.make_button(head, "Add a folder...", self.add_folder)
        b_add.pack(side="right", padx=(0, int(8 * k)))
        self.b_filter = self.make_button(head, "", self.toggle_hide_no_agent)
        self.b_filter.pack(side="right", padx=(0, int(8 * k)))
        self._style_filter_button()
        self.hints.add(b_refresh, "refresh")
        self.hints.add(b_add, "add")
        self.hints.add(self.b_filter, "filter")
        self.scan_label = tk.Label(page, text="", bg=BG, fg=DIM, font=self.f_small, anchor="w")
        self.scan_label.pack(fill="x", padx=int(16 * k))
        main = tk.Frame(page, bg=BG)
        main.pack(fill="both", expand=True, padx=int(16 * k), pady=(int(6 * k), int(8 * k)))
        # the panel on the right first: a narrow window makes the list narrower, never the panel. 9.2: a card of the
        # window's colours with a hairline round it, as the overlay's boxes
        side = tk.Frame(main, bg=PANEL, width=int(300 * k), highlightthickness=1, highlightbackground=LINE,
                        highlightcolor=LINE)
        side.pack(side="right", fill="y", padx=(int(12 * k), 0))
        side.pack_propagate(False)
        self.side = side
        left = tk.Frame(main, bg=BG)
        left.pack(side="left", fill="both", expand=True)
        # 9.2: the projects as cards in the window's colours, with a thin scroll bar of its own (ProjectList)
        self.plist = ProjectList(self, left, self._pick_index, self._double_pick, on_reorder=self._reorder_projects)
        self.plist.frame.pack(fill="both", expand=True)
        self.hints.add(self.plist.canvas, lambda e: "list" if self.plist.index_at(e.y) is not None else None)
        self.d_name = tk.Label(side, text="", bg=PANEL, fg=TEXT, font=self.f_big, anchor="w", justify="left",
                               wraplength=int(270 * k))
        self.d_name.pack(fill="x", padx=int(14 * k), pady=(int(14 * k), int(2 * k)))
        self.d_path = tk.Label(side, text="", bg=PANEL, fg=FAINT, font=self.f_small, anchor="w", justify="left",
                               wraplength=int(270 * k))
        self.d_path.pack(fill="x", padx=int(14 * k))
        self.d_status = tk.Label(side, text="", bg=PANEL, fg=DIM, font=self.f, anchor="w", justify="left",
                                 wraplength=int(270 * k))
        self.d_status.pack(fill="x", padx=int(14 * k), pady=(int(10 * k), int(10 * k)))
        # 9.5, the owner: "switch the open overlay and rerun ... buttons and make it so the open overlay is the blue
        # button ... make that lower button be all under "more" rather than having the rerun agent kit setup be a
        # separate button": Open overlay first and blue; running setup again is in More. A project that is not set
        # up has "Set up AgentKit" as its blue button (it has no overlay yet); one with an update waiting has
        # "Update AgentKit to ..." under Open overlay, not blue (_details, _side_buttons)
        self.b_overlay = self.make_button(side, "Open overlay", self.do_open_overlay, primary=True)
        self.b_overlay.pack(fill="x", padx=int(14 * k), pady=(0, int(6 * k)))
        self.b_setup = self.make_button(side, "Set up AgentKit", self.do_setup)
        self.b_setup.configure(wraplength=int(242 * k))
        self.b_setup.pack(fill="x", padx=int(14 * k), pady=(0, int(6 * k)))
        self.b_more = self.make_button(side, "More...  ▾", self.more_menu)
        self.b_more.pack(fill="x", padx=int(14 * k), pady=(0, int(6 * k)))
        self.d_hint = tk.Label(side, text="", bg=PANEL, fg=FAINT, font=self.f_small, anchor="w", justify="left",
                               wraplength=int(270 * k))
        self.d_hint.pack(fill="x", padx=int(14 * k), pady=(int(6 * k), 0))
        for w, key in ((self.d_name, "details"), (self.d_path, "details"), (self.d_status, "details"),
                       (self.b_setup, "setup"), (self.b_overlay, "overlay"), (self.b_more, "more")):
            self.hints.add(w, key)
        self.folders_label = tk.Label(page, text="", bg=BG, fg=FAINT, font=self.f_small, anchor="w", justify="left",
                                      wraplength=int(900 * k))
        self.folders_label.pack(fill="x", padx=int(16 * k), pady=(0, int(12 * k)))
        self.folders_label.bind("<Button-1>", lambda e: self.folders_menu(e))
        self.hints.add(self.folders_label, "folders")
        self._details()

    def _folders_words(self):
        added = self.settings.get("folders") or []
        base = "Looked in: Unreal's list of recent projects, %s" % ", ".join(projects.default_folders())
        if added:
            base += ", and your folders: %s (click here to remove one)" % ", ".join(added)
        return base

    def refresh(self):
        """Look for projects again (in the background: a large folder never holds up the window)."""
        if self.scanning:
            return
        self.scanning = True
        self.scan_id += 1
        my_id, added = self.scan_id, list(self.settings.get("folders") or [])
        self.scan_label.configure(text="Looking for projects...")
        self.folders_label.configure(text=self._folders_words())
        found = queue.Queue()

        def work():
            try:
                found.put(projects.find_projects(added))
            except Exception as exc:  # noqa: BLE001
                found.put(exc)

        threading.Thread(target=work, daemon=True).start()

        def wait():
            try:
                result = found.get_nowait()
            except queue.Empty:
                self.root.after(100, wait)
                return
            self.scanning = False
            if my_id != self.scan_id:
                return
            if isinstance(result, Exception):
                self.scan_label.configure(text="Looking for projects failed: %s" % result)
                return
            self.projects = result
            self._fill()

        self.root.after(100, wait)

    def _style_filter_button(self):
        if not hasattr(self, "b_filter"):
            return
        on = bool(getattr(self, "hide_no_agent", False))
        self.b_filter.configure(text=("\u2713 Hide not set up" if on else "Hide not set up"))
        self.paint_button(self.b_filter, on)

    def toggle_hide_no_agent(self):
        """10.43: filter out projects without AgentKit set up, remembered across app launches."""
        self.hide_no_agent = not bool(getattr(self, "hide_no_agent", False))
        self.settings["hide_no_agent"] = self.hide_no_agent
        projects.save_settings(self.home, self.settings)
        self._style_filter_button()
        self._fill()

    def _apply_project_order(self):
        order = getattr(self, "project_order", None) or []
        if not order or len(self.projects) < 2:
            return
        rank = dict((os.path.normcase(k), idx) for idx, k in enumerate(order))
        end = len(rank)
        self.projects.sort(key=lambda p: (rank.get(os.path.normcase(p.key()), end),))

    def _reorder_projects(self, src_i, dst_i):
        """10.43: move the dragged card in shown_projects from src_i to dst_i and persist custom order."""
        shown = list(getattr(self, "shown_projects", []))
        if not (0 <= src_i < len(shown)):
            return
        dst_i = max(0, min(len(shown), int(dst_i)))
        item = shown.pop(src_i)
        if dst_i > src_i:
            dst_i -= 1
        if dst_i == src_i:
            return
        shown.insert(dst_i, item)
        shown_keys = set(p.key() for p in shown)
        # Re-slot shown projects in their new order while preserving relative positions of any filtered-out projects
        it = iter(shown)
        self.projects = [next(it) if p.key() in shown_keys else p for p in self.projects]
        self.project_order = [p.key() for p in self.projects]
        self.settings["project_order"] = list(self.project_order)
        projects.save_settings(self.home, self.settings)
        self.selected = item
        self._fill()

    def _fill(self):
        self._apply_project_order()
        keep = self.selected.key() if self.selected else os.path.normcase(str(self.settings.get("last") or ""))
        pick, items, shown = None, [], []
        hidden = 0
        for p in self.projects:
            kind, words = p.status()
            if getattr(self, "hide_no_agent", False) and kind == "none":
                hidden += 1
                continue
            if pick is None and (p.key() == keep or os.path.normcase(p.dir) == keep):
                pick = len(shown)
            shown.append(p)
            items.append((p, kind, words))
        self.shown_projects = shown
        n, total = len(shown), len(self.projects)
        if not total:
            none = ("No Unreal projects found yet. Click \"Add a folder...\" and pick the folder that holds your "
                    "projects (each one has a .uproject file).")
            msg = none
        elif not n and hidden:
            none = ("All %d project%s are hidden because AgentKit is not set up in them. Click \"Hide not set up\" "
                    "above to show them." % (hidden, "" if hidden == 1 else "s"))
            msg = "0 of %d project%s shown (%d hidden: not set up)." % (total, "" if total == 1 else "s", hidden)
        elif hidden:
            none = ""
            msg = "%d of %d project%s shown (%d hidden: not set up)." % (n, total, "" if total == 1 else "s", hidden)
        else:
            none = ""
            msg = "%d project%s found." % (n, "" if n == 1 else "s")
        self.scan_label.configure(text=msg)
        if pick is None and shown:
            pick = 0
        self.plist.fill(items, pick, empty=none)
        self._pick_index(pick)

    def _pick_index(self, i):
        """A project picked in the list (its place in self.shown_projects; None: none)."""
        shown = getattr(self, "shown_projects", self.projects)
        p = shown[i] if i is not None and 0 <= i < len(shown) else None
        self.selected = p
        if p is not None:
            self.settings["last"] = p.path
        self._details()

    def _double_pick(self):
        if self.page is not self.home_page:
            return
        p = self.selected
        if p and p.kit_version not in (None, "?"):
            self.do_open_overlay()

    def _details(self):
        p = self.selected
        if p is None:
            self.d_name.configure(text="Pick a project")
            self.d_path.configure(text="")
            self.d_status.configure(text="Click a project in the list to set up AgentKit or open its overlay.",
                                    fg=DIM)
            self._side_buttons(None)
            for b in (self.b_setup, self.b_overlay, self.b_more):
                b.configure(state="disabled")
            self.d_hint.configure(text="")
            return
        kind, words = p.status()
        self.d_name.configure(text=p.name)
        self.d_path.configure(text=p.path)
        color = {"none": DIM, "older": AMBER, "current": GREEN, "newer": AMBER}.get(kind, DIM)
        engine = ("Unreal Engine %s" % p.engine) if p.engine and p.engine != "source build" else (
            "Engine: a source build" if p.engine else "Engine: not named in the .uproject")
        self.d_status.configure(text="AgentKit: %s\n%s" % (words, engine), fg=color)
        primary = {"none": "Set up AgentKit", "older": "Update AgentKit to %s" % VERSION,
                   "newer": "Set up again with %s" % VERSION}.get(kind, "Run setup again")
        self._side_buttons(kind)
        self.b_setup.configure(text=primary, state="normal")
        set_up = kind not in ("none",)
        self.b_overlay.configure(state="normal" if set_up else "disabled")
        self.b_more.configure(state="normal")
        hint = {"none": "Setup asks a few questions (which agents you use, what kind of game) and adds AgentKit to "
                        "this project. Nothing is changed before you answer.",
                "older": "This project was set up by AgentKit %s. Update keeps your answers and brings in %s."
                         % (p.kit_version, VERSION),
                "current": "Open overlay shows what the agents do in this project, as a tab of this window. " + {
                    "on": "It also opens by itself when an agent starts working here.",
                    "minimized": "When an agent starts working here, it opens minimized to the taskbar (stays open if already open).",
                    "off": "It does not open by itself (you switched that off in the ... menu).",
                }[self.auto_open_mode],
                "newer": "A newer AgentKit set this project up. Setting it up with this one goes back to %s."
                         % VERSION}.get(kind, "")
        self.d_hint.configure(text=hint)

    def add_folder(self):
        from tkinter import filedialog
        folder = filedialog.askdirectory(parent=self.root, title="A folder that holds Unreal projects",
                                         initialdir=projects.documents_folder())
        if not folder:
            return
        folder = os.path.normpath(folder)
        added = self.settings.setdefault("folders", [])
        if os.path.normcase(folder) not in [os.path.normcase(f) for f in added]:
            added.append(folder)
            projects.save_settings(self.home, self.settings)
        self.refresh()

    def folders_menu(self, e):
        added = self.settings.get("folders") or []
        if not added:
            return
        m = self.tk.Menu(self.root, tearoff=0)
        for f in added:
            m.add_command(label="Stop looking in %s" % f, command=lambda f=f: self.remove_folder(f))
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def remove_folder(self, folder):
        added = self.settings.get("folders") or []
        self.settings["folders"] = [f for f in added if f != folder]
        projects.save_settings(self.home, self.settings)
        self.refresh()

    def more_menu(self):
        p = self.selected
        if p is None:
            return
        set_up = p.kit_version not in (None, "?")
        m = self.tk.Menu(self.root, tearoff=0)
        # 10.2: the owner's own rules for agents and a switch for each of the kit's checks
        m.add_command(label="Project rules (what agents may do here)...", command=self.do_rules,
                      state="normal" if set_up else "disabled")
        m.add_command(label="Check up (the kit's health check)", command=self.do_checkup,
                      state="normal" if set_up else "disabled")
        m.add_command(label="Run setup again (change the setup answers)", command=self.do_settings,
                      state="normal" if set_up else "disabled")
        m.add_command(label="Clean up notes and memory...", command=self.do_cleanup,
                      state="normal" if set_up else "disabled")
        if set_up and self.tabs_of(p):
            m.add_command(label="Open another overlay tab",
                          command=lambda proj=p: self.open_tab(proj, focus=True, new_tab=True))
        m.add_separator()
        m.add_command(label="Open in Unreal Editor", command=lambda: self._open(p.path))
        m.add_command(label="Open the project folder", command=lambda: self._open(p.dir))
        b = self.b_more
        try:
            m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        finally:
            m.grab_release()

    def _open(self, path):
        try:
            open_path(path)
        except Exception as exc:  # noqa: BLE001
            self.scan_label.configure(text="Could not open %s: %s" % (path, exc))

    # -- setup, check up, clean up (pages of the home tab) --------------------------------------------------------
    def do_setup(self):
        p = self.selected
        if p is None:
            return
        kind, _words = p.status()
        if kind == "newer":
            from tkinter import messagebox
            ok = messagebox.askyesno(
                "Downgrade AgentKit?",
                "This project was set up with UE AgentKit %s, which is newer than this app (%s).\n\n"
                "Downgrade it to %s anyway?" % (p.kit_version, VERSION, VERSION),
                parent=self.root,
            )
            if not ok:
                return
            self.run_setup(p, ["--force"], "Downgrading AgentKit")
            return
        self.run_setup(p, ["--yes"] if kind == "older" else [], "Updating AgentKit" if kind == "older" else
                       "Setting up AgentKit")

    def do_settings(self):
        if self.selected is not None:
            self.run_setup(self.selected, [], "Changing the settings")

    def run_setup(self, project, extra, title):
        """Setup for this project as a program of its own (gui.run_pipe), its questions on a page of the home tab."""
        if self.setup_run is not None:
            self.show_home()
            return
        if not self.script_path or not os.path.isfile(self.script_path):
            self.scan_label.configure(text="Setup cannot be started: the app's setup file is not known.")
            return
        page, inner = self.new_page()
        run = SetupRun(self, project, page, inner, title, [self.ovmod.console_python(), "-I", "-X", "utf8",
                                                    self.script_path, "--pipe-ui", "--project", project.path] + extra)
        self.setup_run = run
        self.show_page(page)
        run.start()

    def _forget_page(self, page):
        p_s = str(page)
        self.spacers = [sp for sp in self.spacers if str(sp) != p_s and not str(sp).startswith(p_s + ".")]

    def setup_done(self, run, code):
        if self.setup_run is run:
            self.setup_run = None
        try:                        # 10.3: (hookrules.seal_missing: only when the project has none yet)
            hookrules.seal_missing(run.project.dir, self.home)
        except Exception:  # noqa: BLE001
            log_exception("app: the accepted copy of the rules after setup")
        self._forget_page(run.page)
        try:
            run.page.destroy()
        except self.tk.TclError:
            pass
        self.show_home()
        self.refresh()

    def do_checkup(self):
        p = self.selected
        if p is not None:
            self.run_output(p, "Check up: %s" % p.name, ["doctor"],
                            "The kit's health check of this project. A line marked with ! is a problem to look at; "
                            "each one says what to do.")

    def do_cleanup(self):
        p = self.selected
        if p is not None:
            self.run_output(p, "Clean up notes and memory: %s" % p.name, ["tidy"], self.ovmod.CLEANUP_HOW)

    def run_output(self, project, title, uak_args, words):
        uak = os.path.join(project.dir, "AgentKit", "tools", "uak.py")
        if not os.path.isfile(uak):
            self.scan_label.configure(text="%s has no AgentKit/tools/uak.py: run setup first." % project.name)
            return
        page, inner = self.new_page()
        run = OutputRun(self, page, inner, title, words, [self.ovmod.console_python(), "-X", "utf8", uak] + uak_args,
                        project.dir)
        self.output_run = run
        self.show_page(page)
        run.start()

    def output_done(self, run):
        if self.output_run is run:
            self.output_run = None
        run.stop()
        self._forget_page(run.page)
        try:
            run.page.destroy()
        except self.tk.TclError:
            pass
        self.show_home()

    def do_rules(self):
        """10.2: the Project rules page of the picked project, as a page of the home tab."""
        p = self.selected
        if p is None:
            return
        if self.rules_page is not None:
            self.rules_done(self.rules_page)
        page, inner = self.new_page()
        self.rules_page = RulesPage(self, p, page, inner)
        self.show_page(page)

    def rules_done(self, rules):
        if self.rules_page is rules:
            self.rules_page = None
        self._forget_page(rules.page)
        try:
            rules.page.destroy()
        except self.tk.TclError:
            pass
        self.show_home()

    # -- pages and tabs -------------------------------------------------------------------------------------------
    def show_page(self, page):
        if self.page is not None and self.page is not page:
            self.page.pack_forget()
        self.page = page
        page.pack(fill="both", expand=True)
        self._layout()
        self._fit_view()
        if getattr(page, "uak_inner", None) is not None:
            self._update_render()       # 10.3: the update's line is on whichever page of the home tab is shown
        try:
            if page is self.home_page and getattr(self, "plist", None) is not None:
                self.plist.canvas.focus_set()
            elif self.rules_page is not None and page is self.rules_page.page:
                self.rules_page.canvas.focus_set()
            else:
                page.focus_set()
        except self.tk.TclError:
            pass

    def show_home(self):
        """The home icon: the list of projects (or a setup or check up that is running on it)."""
        self.current = None
        run = self.setup_run or self.output_run or self.rules_page
        self.show_page(run.page if run is not None else self.home_page)
        self.titles_dirty = True

    def show_tab(self, tab, raise_window=False):
        if tab not in self.tabs:
            return
        self.current = tab
        if self.fade:
            # 9.4: a tab just opened or picked shows its page (it went away at once under the pointer); it fades
            # when the pointer comes back after leaving, as after a click on the top row
            self.pinned, self.fading = True, False
        self.show_page(tab.frame)
        if tab.ov is not None:
            tab.ov.minimized = False
            tab.ov.redraw()
        if raise_window:
            self.raise_window()
        self.titles_dirty = True

    def raise_window(self):
        """Back from the taskbar and in front of the other windows (never taking the keyboard from them)."""
        self._manual_shown = True
        try:
            if self.frameless and self.button is not None:
                iconic = getattr(self.button, "iconic", None)
                restore = getattr(self.button, "restore", None)
                if iconic is not None and restore is not None and iconic():
                    restore()
            if self.root.state() in ("iconic", "withdrawn"):
                self.root.deiconify()
            if self.framed_min:
                self._unframe()
            self.root.lift()
            if not self.on_top:
                self.root.attributes("-topmost", True)
                self.root.after(150, lambda: self.root.attributes("-topmost", self.on_top))
            if getattr(self, "_pending_max", False):
                self._pending_max = False
                self.root.after(50, lambda: self._maximize(True))
        except self.tk.TclError:
            pass

    def find_project(self, folder):
        want = os.path.normcase(os.path.normpath(os.path.abspath(folder)))
        for p in self.projects:
            if os.path.normcase(p.dir) == want or p.key() == want:
                return p
        for path in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if path.lower().endswith(".uproject"):
                return projects.Project(os.path.join(folder, path), "request").read()
        if folder.lower().endswith(".uproject") and os.path.isfile(folder):
            return projects.Project(folder, "request").read()
        return None

    # -- shared project locks and shared layouts (10.43) ----------------------------------------------------------
    def acquire_project_lock(self, project, local):
        """Acquire or share the project's overlay.lock so multiple tabs can view the same project concurrently."""
        key = project.key()
        entry = self.project_locks.get(key)
        if entry is not None:
            entry[1] += 1
            return True, ""
        try:
            os.makedirs(local, exist_ok=True)
        except OSError as exc:
            return False, "cannot use %s: %s" % (local, exc)
        lock = projects.Lock(os.path.join(local, "overlay.lock"))
        if not lock.held:
            try:                    # the project's own overlay window (or an older kit's): asked to close
                with open(os.path.join(local, "overlay.stop"), "w") as f:
                    f.write("stop\n")
            except OSError:
                pass
            return False, "the project's own overlay window is open: it is asked to close"
        for name in ("overlay.stop", "overlay.show"):   # a request to a window that is not there any more
            try:
                os.remove(os.path.join(local, name))
            except OSError:
                pass
        self.project_locks[key] = [lock, 1]
        return True, ""

    def release_project_lock(self, project):
        key = project.key()
        entry = self.project_locks.get(key)
        if entry is None:
            return
        entry[1] -= 1
        if entry[1] <= 0:
            self.project_locks.pop(key, None)
            try:
                entry[0].release()
            except Exception:  # noqa: BLE001
                pass

    def get_layout(self):
        return self.ovmod.layout_normalize(self.settings.get("layout"))

    def get_layouts(self):
        raw = self.settings.get("layouts")
        if not isinstance(raw, dict):
            return {}
        return dict((str(k), self.ovmod.layout_normalize(v))
                    for k, v in raw.items() if isinstance(k, str) and k.strip())

    def set_layout(self, tree):
        clean = self.ovmod.layout_normalize(tree)
        self.settings["layout"] = self.ovmod.layout_copy(clean)
        projects.save_settings(self.home, self.settings)
        for t in self.tabs:
            if t.ov is not None:
                t.ov.layout = self.ovmod.layout_copy(clean)
                t.ov.redraw()

    def save_named_layout(self, name, tree):
        clean = self.ovmod.layout_normalize(tree)
        saved = self.get_layouts()
        saved[name] = self.ovmod.layout_copy(clean)
        self.settings["layouts"] = saved
        self.settings["layout"] = self.ovmod.layout_copy(clean)
        projects.save_settings(self.home, self.settings)

    def delete_named_layout(self, name):
        saved = self.get_layouts()
        if name in saved:
            saved.pop(name, None)
            self.settings["layouts"] = saved
            projects.save_settings(self.home, self.settings)

    # -- tabs -----------------------------------------------------------------------------------------------------
    def tabs_of(self, project):
        key = project.key()
        return [t for t in self.tabs if t.project.key() == key]

    def tab_of(self, project, session=None):
        same = self.tabs_of(project)
        if not same:
            return None
        if session:
            for t in same:
                if t.session == session:
                    return t
            return None
        return self._best_tab(same) or same[0]

    def _tab_rank(self, tab):
        """10.45 / 10.50: rank a tab so fresh running beats waiting-for-input, which beats long-silent persistent
        running tabs (> QUIET_AFTER_LONG), which beat finished/idle."""
        state, _v = tab.status()
        prio = {"work": 4, "wait": 3, "blocked": 2, "done": 1, "idle": 0}.get(state, 0)
        last_ts, started_ts = 0.0, 0.0
        if tab.ov is not None and hasattr(tab.ov.feed, "front"):
            try:
                f = tab.ov.feed.front()
                last_ts = float(getattr(f, "last", 0.0) or 0.0)
                started_ts = float(getattr(f, "task_started", 0.0) or 0.0)
                if state == "work" and hasattr(f, "news") and hasattr(tab.ov, "now"):
                    if tab.ov.now() - f.news() > self.ovmod.QUIET_AFTER_LONG:
                        prio = 2.5
            except Exception:  # noqa: BLE001
                pass
        return (prio, last_ts, started_ts, 1 if tab is self.current else 0)

    def _best_tab(self, tabs=None):
        pool = self.tabs if tabs is None else list(tabs)
        if not pool:
            return None
        return max(pool, key=self._tab_rank)

    def _pick_unclaimed_session(self, project):
        """10.45: pick an unclaimed live (or recent) session when the user clicks '+' / 'New tab'."""
        same = self.tabs_of(project)
        ov = next((t.ov for t in same if t.ov is not None), None)
        if ov is None or not hasattr(ov.feed, "active_sessions"):
            return None
        now = ov.now()
        claimed = set(s for s in (t.effective_session() for t in same) if s)
        for sid, _f in ov.feed.active_sessions(now):
            if sid and sid not in claimed:
                return sid
        feeds = getattr(ov.feed, "feeds", None) or {}
        recent = sorted((sid for sid in feeds if sid and sid not in claimed),
                        key=lambda k: (-(feeds[k].last or 0.0), k))
        return recent[0] if recent else None

    def _is_tab_reusable(self, tab, feeds, live_set, now, now_wall):
        """10.45: True when `tab` is an auto-pinned tab whose session has finished/stopped (safe to switch to a
        new running session); False for live sessions, manual pins, and freshly started sessions (< 30s grace)."""
        if tab.manual_pin or not tab.session or tab.session in live_set:
            return False
        if tab.session not in feeds:
            return (now_wall - tab.pinned_at) > 30.0
        f = feeds[tab.session]
        if not f.finished and now - (f.last or 0.0) <= 30.0:
            return False
        return True

    def open_tab(self, project, focus=True, tries=0, new_tab=False, session=None, restore=False,
                 clear_dismissed=False, raise_window=None):
        """Open a project's overlay as a tab. With new_tab=True, opens another tab for the same project so multiple
        agents can be watched side by side on separate tasks."""
        session = str(session).strip() if session else None
        if clear_dismissed:
            self.dismissed_sessions.pop(project.key(), None)
        tab = None
        if not new_tab:
            if session:
                tab = self.tab_of(project, session=session)
                if tab is None:
                    same = self.tabs_of(project)
                    # 1) Claim an existing unpinned tab of this project if one is free
                    for cand in same:
                        if cand.session is None:
                            tab = cand
                            break
                    # 2) 10.45: Reuse a finished/idle auto-pinned tab when no unpinned tab is free
                    if tab is None and same:
                        ov0 = next((t.ov for t in same if t.ov is not None), None)
                        now0 = ov0.now() if ov0 is not None else time.time()
                        feeds0 = (getattr(ov0.feed, "feeds", None) or {}) if ov0 is not None else {}
                        live_set = set(s for s, _f in ov0.feed.active_sessions(now0)) if (
                            ov0 is not None and hasattr(ov0.feed, "active_sessions")) else set()
                        now_wall = time.time()
                        for cand in same:
                            if self._is_tab_reusable(cand, feeds0, live_set, now0, now_wall):
                                tab = cand
                                break
                    if tab is not None:
                        tab.session = session
                        tab.manual_pin = False
                        tab.pinned_at = time.time()
                        if tab.ov is not None:
                            tab.ov.pin_session(session)
            else:
                tab = self.tab_of(project)
        elif session is None and not restore:
            # 10.45: manual '+' / 'New tab': pick another unclaimed live/recent session instead of cloning Tab 1
            pick = self._pick_unclaimed_session(project)
            if pick:
                for cand in self.tabs_of(project):
                    if cand.session is None:
                        eff = cand.effective_session()
                        if eff and eff != pick:
                            cand.session = eff
                            cand.pinned_at = time.time()
                            if cand.ov is not None:
                                cand.ov.pin_session(eff)
                session = pick
        if tab is None:
            if project.kit_version is None:
                self.scan_label.configure(text="%s is not set up yet: set up AgentKit first." % project.name)
                return None
            tab = Tab(self, project, session=session, pinned_at=0.0 if restore else None)
            try:
                opened = tab.open(self.ovmod)
            except Exception as exc:  # noqa: BLE001
                tab.close()         # 9.4: the project's lock is let go (it stayed held: no tab for it any more)
                log_exception("app: the overlay of %s could not open" % project.name)
                self.scan_label.configure(text="The overlay of %s cannot open: %s (see app.log)." % (project.name, exc))
                return None
            if not opened:
                tab.close()
                if tries < 8:       # the project's own window was asked to close: again in a moment
                    self.root.after(500, lambda: self.open_tab(project, focus, tries + 1, new_tab=new_tab,
                                                               session=session, restore=restore,
                                                               clear_dismissed=clear_dismissed,
                                                               raise_window=raise_window))
                else:
                    self.scan_label.configure(text="The overlay of %s cannot open: %s." % (project.name, tab.why))
                return None
            # Keep multiple tabs of the same project grouped side by side
            same = self.tabs_of(project)
            if same:
                insert_at = self.tabs.index(same[-1]) + 1
                self.tabs.insert(insert_at, tab)
            else:
                self.tabs.append(tab)
            if session:
                self.dismissed_sessions.get(project.key(), set()).discard(session)
            self._remember_tabs()
        if clear_dismissed and not new_tab and not restore:
            self._reconcile_project_sessions(project, focus_new=False, open_live=True)
            if session is None:
                tab = self._best_tab(self.tabs_of(project)) or tab
        if focus:
            self.show_tab(tab, raise_window=focus if raise_window is None else bool(raise_window))
        self._layout()
        return tab

    def do_open_overlay(self):
        if self.selected is not None:
            self._manual_shown = True
            if self.view != "full":
                self.set_view("full")
            self.open_tab(self.selected, focus=True, clear_dismissed=True)

    def close_project_tabs(self, project):
        for t in list(self.tabs_of(project)):
            self.close_tab(t)

    def close_tab(self, tab):
        if tab not in self.tabs:
            return
        i = self.tabs.index(tab)
        eff = tab.session or tab.effective_session()
        self.tabs.remove(tab)
        if eff:
            self.dismissed_sessions.setdefault(tab.project.key(), set()).add(eff)
        was = self.current is tab
        tab.close()
        self._remember_tabs()
        if was:
            if self.tabs:
                self.show_tab(self.tabs[min(i, len(self.tabs) - 1)])
            else:
                self.show_home()
        else:
            self._layout()

    def _remember_tabs(self):
        self.settings["open"] = [t.project.dir for t in self.tabs]
        self.settings["open_tabs"] = [{"dir": t.project.dir, "session": t.session} for t in self.tabs]
        self.settings["active_tab"] = (self.tabs.index(self.current)
                                       if (self.current is not None and self.current in self.tabs) else "home")
        projects.save_settings(self.home, self.settings)

    # -- the strip of tabs and the corner's menu (9.1) ------------------------------------------------------------
    def scale(self):
        """How large the strip and the tabs' top bars are drawn: the tabs' text size (zoom), kept within the overlay's
        bounds (Overlay._zc)."""
        tab = self.current or (self.tabs[0] if self.tabs else None)
        if tab is not None and tab.ov is not None:
            return tab.ov._zc(tab.ov.zoom or self.zoom)
        return min(2.4 * self.k, max(0.62 * self.k, self.zoom or self.k))

    def row_h(self):
        """The height of the strip: the overlay's top bar's (Overlay.head_h), so the two are one row."""
        return int(round(self.ovmod.Overlay.BAR_H * self.scale()))

    def zoom_for(self, ov):
        return ov._zc(self.zoom) if self.zoom else ov.zoom

    def _tab_font(self, s, bold):
        cache = getattr(self, "_tab_fonts", None)
        if cache is None:
            cache = self._tab_fonts = {}
        key = (-max(7, int(round(10 * s))), bool(bold))
        f = cache.get(key)
        if f is None:
            f = self.tkfont.Font(family=self.fam, size=key[0], weight="bold" if key[1] else "normal")
            cache[key] = f
        return f

    def _new_tab_w(self):
        return (self.row_h() * 1.05) if self.tabs else 0.0

    def _tab_boxes(self, width=None):
        """[(what, tab, x0, x1)] of the strip, left to right: the house icon, then one per project tab; and where the
        last one ends. A tab is as wide as its name, never so wide that the tabs take more than 60 percent of the
        window (names get "..." then)."""
        s = self.scale()
        row = self.row_h()
        width = width or max(1, self.root.winfo_width())
        boxes, x = [], 0.0
        hw = row * 1.5
        boxes.append(("home", None, x, x + hw))
        x += hw
        plus_w = self._new_tab_w()
        limit = max(width * 0.6, hw + 90 * s) - plus_w
        wants = [min(220 * s, 30 * s + self._tab_font(s, self.current is tab).measure(tab.display_name()) + 14 * s)
                 for tab in self.tabs]
        room = max(34 * s, limit - x)
        if wants and sum(wants) > room:
            # 9.4: more tabs than fit: every tab is there, narrower (until 9.3 the ones past 60 percent of the window
            # were not drawn and could not be reached); the one shown keeps more of its name
            each = max(34 * s, room / float(len(wants)))
            wants = [min(w, each * (1.6 if tab is self.current else 1.0)) for w, tab in zip(wants, self.tabs)]
            over = sum(wants) - max(room, 34 * s * len(wants))
            if over > 0:
                wants = [max(34 * s, w - over / len(wants)) for w in wants]
        for tab, tw in zip(self.tabs, wants):
            boxes.append(("tab", tab, x, x + tw))
            x += tw
        return boxes, x + 4 * s

    def tabs_width(self):
        return int(self._tab_boxes()[1] + self._new_tab_w())

    def _ground(self, c, w, h, left_line=True):
        """The overlay's top bar's colours: a hairline above and below, its gradient between."""
        ov = self.ovmod
        c.create_rectangle(0, 0, w, h, fill=ov.PANEL, outline="")
        for y in range(1, max(2, h - 1)):
            c.create_line(0, y, w, y, fill=ov.mix(ov.PANEL_TOP, ov.PANEL_BOTTOM, (y - 1) / float(max(1, h - 3))))
        c.create_line(0, 0, w, 0, fill=ov.LINE)
        c.create_line(0, h - 1, w, h - 1, fill=ov.LINE)
        if left_line:
            c.create_line(0, 0, 0, h, fill=ov.LINE)

    def _layout(self):
        """Where the strip of tabs and the corner's menu go for the page shown: over the top of the home page (or a
        setup), over the left part and the right end of a project tab's top bar (9.4: in both of its views, and
        while the page is faded away)."""
        row = self.row_h()
        for top in self.spacers:
            try:
                top.configure(height=row)
            except self.tk.TclError:
                pass
        self._apply_pads()
        cw = self.corner_width()
        if self.current is None:
            self.strip.place(in_=self.body, x=0, y=0, relwidth=1.0, width=-cw, height=row)
        else:
            self.strip.place(in_=self.body, x=0, y=0, relwidth=0, width=self.tabs_width(), height=row)
        if cw:
            self.corner.place(in_=self.body, relx=1.0, x=-cw, y=0, width=cw, height=row)
        else:
            self.corner.place_forget()
        for c in (self.strip, self.corner):     # above the page (a canvas's own lift raises its items)
            if c.winfo_manager():
                self.root.tk.call("raise", str(c))
        self.draw_strip()
        self.draw_corner()
        if self.current is not None and self.current.ov is not None:
            self.current.ov.redraw()        # its top bar leaves room for the tabs (Tab.tabs_width)

    def draw_strip(self):
        c = self.strip
        ov = self.ovmod
        try:
            c.delete("all")
            w, h = max(1, c.winfo_width()), max(1, c.winfo_height())
        except self.tk.TclError:
            return
        self._ground(c, w, h)
        s = self.scale()
        zones = []
        boxes, _end = self._tab_boxes()
        for what, tab, x0, x1 in boxes:
            active = (what == "home" and self.current is None) or (tab is not None and self.current is tab)
            hot = self.strip_hot in ((what,) if tab is None else (("tab", id(tab)), ("close", id(tab))))
            if active or hot:
                c.create_rectangle(x0 + 2 * s, 3 * s, x1 - 2 * s, h - 3 * s, outline="",
                                   fill=ov.CARD_HI if active else ov.mix(ov.PANEL, ov.CARD_HI, 0.5))
            if what == "home":
                cx, cy, r = (x0 + x1) / 2.0, h / 2.0 + 0.5 * s, 5 * s
                col = TEXT if active or hot else DIM
                c.create_polygon(cx - r - 1.5 * s, cy - 0.5 * s, cx, cy - r - 2 * s, cx + r + 1.5 * s, cy - 0.5 * s,
                                 fill=col, outline="")
                c.create_rectangle(cx - r + 1 * s, cy - 0.5 * s, cx + r - 1 * s, cy + r, fill=col, outline="")
                c.create_rectangle(cx - 1.5 * s, cy + 1.8 * s, cx + 1.5 * s, cy + r,
                                   fill=ov.CARD_HI if active else ov.PANEL, outline="")
                zones.append((x0, 0, x1, h, "home", None))
                continue
            dot = hex_rgb(ov.STATE_COLORS.get(tab.state, ov.STATE_COLORS["idle"]))
            r = 3.6 * s
            c.create_oval(x0 + 12 * s - r, h / 2.0 - r, x0 + 12 * s + r, h / 2.0 + r, fill=dot, outline="")
            f = self._tab_font(s, active)
            room = x1 - x0 - 34 * s
            full_label = tab.display_name()
            label = full_label
            while label and f.measure(label) > room:
                label = label[:-1]
            if label != full_label and label:
                label = label[:-1] + "\u2026"
            c.create_text(x0 + 21 * s, h / 2.0, text=label, anchor="w", fill=TEXT if active else DIM, font=f)
            xx, q = x1 - 10 * s, 2.8 * s
            xc = TEXT if self.strip_hot == ("close", id(tab)) else (DIM if active or hot else FAINT)
            lw = max(1, 1.3 * s)
            c.create_line(xx - q, h / 2.0 - q, xx + q, h / 2.0 + q, fill=xc, width=lw, capstyle="round")
            c.create_line(xx - q, h / 2.0 + q, xx + q, h / 2.0 - q, fill=xc, width=lw, capstyle="round")
            zones.append((xx - 7 * s, 0, xx + 7 * s, h, "close", tab))
            zones.append((x0, 0, x1, h, "tab", tab))
        plus_w = self._new_tab_w()
        if plus_w > 0 and boxes:
            px0 = boxes[-1][3]
            px1 = px0 + plus_w
            hot = self.strip_hot == ("new_tab",)
            if hot:
                c.create_rectangle(px0 + 2 * s, 3 * s, px1 - 2 * s, h - 3 * s, outline="",
                                   fill=ov.mix(ov.PANEL, ov.CARD_HI, 0.5))
            cx, cy, q = (px0 + px1) / 2.0, h / 2.0, 4.0 * s
            col = TEXT if hot else DIM
            lw = max(1, 1.5 * s)
            c.create_line(cx - q, cy, cx + q, cy, fill=col, width=lw, capstyle="round")
            c.create_line(cx, cy - q, cx, cy + q, fill=col, width=lw, capstyle="round")
            zones.append((px0, 0, px1, h, "new_tab", None))
        self.strip_zones = zones

    def collapsed(self):
        """The window is only its top row now: a project tab whose page is faded away (9.4; 9.1 to 9.3: the
        collapsed view)."""
        return self.current is not None and self.fade and self.fading

    def short(self):
        """Why the window is shorter than its full height now, or None: "faded" (only the top row) or "small" (a
        project tab in the small view: the headline). The home page is always full."""
        if self.current is None:
            return None
        return "faded" if self.collapsed() else ("small" if self.view == "small" else None)

    def corner_keys(self, collapsed=False):
        """9.3: the row's right end, left to right: the menu ("..."), then, on a window without the system's frame,
        its own minimize, maximize and close."""
        return ["menu"] + (["min", "max", "close"] if self.frameless else [])

    def _corner_w(self, key):
        return (28 if key == "menu" else 36) * self.scale()

    def corner_width(self, collapsed=None):
        """How wide the row's right end is (the overlay's top bar leaves it free: Tab.corner_width)."""
        return int(round(sum(self._corner_w(k) for k in self.corner_keys())))

    def draw_corner(self, hot=None):
        """The row's right end: the menu ("...": the view of the tabs, the text, see-through, keep on top, help) and
        9.3's window buttons, drawn as the overlay's own top bar buttons (a round square under the pointer; red under
        the pointer for close)."""
        c, ov = self.corner, self.ovmod
        if hot is not None:
            self.corner_hot = hot or None
        try:
            c.delete("all")
            w, h = max(1, c.winfo_width()), max(1, c.winfo_height())
        except self.tk.TclError:
            return
        self._ground(c, w, h, left_line=False)
        if not self.frameless:
            c.create_line(w - 1, 0, w - 1, h, fill=ov.LINE)
        s = self.scale()
        lw, x, zones = max(1.2, 1.4 * s), 0.0, []
        for key in self.corner_keys():
            bw = self._corner_w(key)
            cx, cy = x + bw / 2.0, h / 2.0
            lit = self.corner_hot == key
            if lit:
                ov.rrect(c, x + 3 * s, 3 * s, x + bw - 3 * s, h - 3 * s, 5 * s, outline="",
                         fill=ov.mix(ov.KIND_COLORS["blocked"], ov.PANEL, 0.25) if key == "close" else ov.CARD_HI)
            col = TEXT if lit else DIM
            if key == "menu":
                for i in (-1, 0, 1):
                    dx = cx + i * 4.5 * s
                    c.create_oval(dx - 1.4 * s, cy - 1.4 * s, dx + 1.4 * s, cy + 1.4 * s, fill=col, outline="")
                if self.update_news:        # 10.2: a newer version is online (said in the menu's first line)
                    c.create_oval(cx + 6 * s, cy - 8.5 * s, cx + 11 * s, cy - 3.5 * s, fill=ACCENT, outline="")
            elif key == "min":
                c.create_line(cx - 5 * s, cy + 0.5 * s, cx + 5 * s, cy + 0.5 * s, fill=col, width=lw)
            elif key == "max":
                q = 4.5 * s
                if self.maximized:      # two squares: back to its size before
                    c.create_rectangle(cx - q + 2 * s, cy - q - 1 * s, cx + q + 1 * s, cy + q - 2 * s, outline=col,
                                       width=lw)
                    c.create_rectangle(cx - q - 1 * s, cy - q + 2 * s, cx + q - 2 * s, cy + q + 1 * s, outline=col,
                                       width=lw, fill=ov.CARD_HI if lit else ov.mix(ov.PANEL_TOP, ov.PANEL_BOTTOM, 0.5))
                else:
                    c.create_rectangle(cx - q, cy - q, cx + q, cy + q, outline=col, width=lw)
            elif key == "close":
                q = 4.3 * s
                c.create_line(cx - q, cy - q, cx + q, cy + q, fill=col, width=lw, capstyle="round")
                c.create_line(cx - q, cy + q, cx + q, cy - q, fill=col, width=lw, capstyle="round")
            zones.append((x, x + bw, key))
            x += bw
        self.corner_zones = zones

    def _corner_at(self, x):
        for x0, x1, key in self.corner_zones:
            if x0 <= x < x1:
                return key
        return None

    def _corner_press(self, e):
        self.pin()
        key = self._corner_at(e.x)
        self.corner_down = key
        if key == "menu":
            self.window_menu(e.x_root, e.y_root)

    def _corner_release(self, e):
        """The window's buttons act when the mouse button is let go on them (as Windows' own do)."""
        key, down = self._corner_at(e.x), getattr(self, "corner_down", None)
        self.corner_down = None
        if key != down:             # pressed on one button, let go elsewhere: nothing
            return
        if key == "min":
            self.minimize()
        elif key == "max":
            self.toggle_max()
        elif key == "close":
            self.quit()

    def _strip_at(self, x, y):
        for x0, y0, x1, y1, what, tab in self.strip_zones:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return what, tab
        return None, None

    def _strip_motion(self, e):
        if e is None:
            hot = None
        else:
            what, tab = self._strip_at(e.x, e.y)
            hot = (what, id(tab)) if tab is not None else what
        if hot != self.strip_hot:
            self.strip_hot = hot
            self.draw_strip()

    def _strip_double(self, e):
        """9.3: a double-click on an empty part of the row: the window fills the screen, or is its size before."""
        if self._strip_at(e.x, e.y)[0] is None:
            self.toggle_max()

    def _strip_click(self, e):
        self.pin()
        what, tab = self._strip_at(e.x, e.y)
        if what is None:
            self.move_start(e.x_root, e.y_root)     # 9.3: an empty part of the row moves the window
        elif what == "home":
            self.show_home()
        elif what == "new_tab":
            src = self.current or (self.tabs[-1] if self.tabs else None)
            if src is not None:
                self.open_tab(src.project, focus=True, new_tab=True)
        elif what == "tab":
            self.show_tab(tab)
        elif what == "close":
            self.close_tab(tab)

    def _strip_menu(self, e):
        """10.43: right-click a project tab to open another tab for that project, pin an agent session, or close it."""
        self.pin()
        what, tab = self._strip_at(e.x, e.y)
        if tab is None:
            return
        tk = self.tk
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="New tab for %s" % tab.project.name,
                      command=lambda p=tab.project: self.open_tab(p, focus=True, new_tab=True))
        if tab.ov is not None:
            smenu = tk.Menu(m, tearoff=0)
            pinned = getattr(tab.ov.feed, "pinned_session", None)
            smenu.add_command(label=("\u2713 " if not pinned else "     ") + "Auto (follow latest)",
                              command=lambda ov=tab.ov: ov.pin_session(None, manual=True))
            feeds = getattr(tab.ov.feed, "feeds", None) or {}
            now_s = tab.ov.now()
            real_sids = [sid for sid in feeds if sid]
            if real_sids:
                smenu.add_separator()

                def _sk(k):
                    f = feeds[k]
                    lim = f.running_limit() if hasattr(f, "running_limit") else self.ovmod.QUIET_AFTER_LONG
                    if f.working(now_s) and not f.asks(now_s) and now_s - f.news() <= lim:
                        g = 0
                    elif f.asks(now_s):
                        g = 1
                    else:
                        g = 2
                    return (g, -(f.last or 0.0), k)

                for sid in sorted(real_sids, key=_sk):
                    f = feeds[sid]
                    lim = f.running_limit() if hasattr(f, "running_limit") else self.ovmod.QUIET_AFTER_LONG
                    st = "waiting" if f.asks(now_s) else (
                        "running" if f.working(now_s) and now_s - f.news() <= lim else
                        ("stopped" if f.finished else "idle"))
                    title = self.ovmod.short(f.task or (f.current or {}).get("what") or sid, 36)
                    smenu.add_command(label=("\u2713 " if pinned == sid else "     ") + "%s (%s)" % (title, st),
                                      command=lambda ov=tab.ov, s_id=sid: ov.pin_session(s_id, manual=True))
            m.add_cascade(label="Agent session", menu=smenu)
        m.add_separator()
        m.add_command(label="Close this tab", command=lambda t=tab: self.close_tab(t))
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def window_menu(self, x, y):
        """The corner's menu. 9.1, the owner: keep on top "next to the see through options and such", the text size
        and "forced text fit" there too; no snapping to a corner and no "Close UE AgentKit" (the window's own close
        button does that)."""
        tk = self.tk
        m = tk.Menu(self.root, tearoff=0)
        if self.update_news:        # 10.2: what the start's check found, where it is seen from a project's tab too
            m.add_command(label="UE AgentKit %s is online (you have %s): show..." % (self.update_news, VERSION),
                          command=self.show_update)
            m.add_separator()
        views = tk.Menu(m, tearoff=0)
        for key, label in VIEW_LABELS:
            views.add_command(label=("\u2713 " if self.view == key else "     ") + label,
                              command=lambda v=key: self.set_view(v))
        m.add_cascade(label="View of the project tabs", menu=views)
        size = tk.Menu(m, tearoff=0)
        now = int(round(100 * (self.zoom or self.k) / self.k / 25.0) * 25)
        for pct in SIZES:
            size.add_command(label=("\u2713 " if pct == now else "     ") + "%d%%" % pct,
                             command=lambda p=pct: self.set_zoom(p / 100.0 * self._dpi()))
        m.add_cascade(label="Text size", menu=size)
        m.add_command(label="Fit the text (smaller instead of cut off): %s" % ("on" if self.fit else "off"),
                      command=lambda: self.set_fit(not self.fit))
        see = tk.Menu(m, tearoff=0)
        for pct in self.ovmod.SEE_THROUGH:      # (the same choices as a tab's own menu)
            a = 1.0 - pct / 100.0
            see.add_command(label=("\u2713 " if abs(self.alpha - a) < 0.03 else "     ") + "%d%%" % pct,
                            command=lambda a=a: self.set_alpha(a))
        m.add_cascade(label="See-through", menu=see)
        # 9.4: the overlay's "Fade under the cursor", for the app
        m.add_command(label="Fade when the mouse is near: %s" % ("on" if self.fade else "off"),
                      command=lambda: self.set_fade(not self.fade))
        m.add_command(label="Keep on top: %s" % ("on" if self.on_top else "off"), command=self.toggle_top)
        # 9.2, the owner: "add back in the "new user hints mode""
        m.add_command(label="New user help (explains what you point at): %s" % ("on" if self.help_on else "off"),
                      command=lambda: self.set_help(not self.help_on))
        # 10.2 / 3-way: open normally, open minimized, or never open by itself (one setting, every project)
        ao = tk.Menu(m, tearoff=0)
        for key, label in AUTO_OPEN_MODES:
            ao.add_command(label=("\u2713 " if self.auto_open_mode == key else "     ") + label,
                           command=lambda mode=key: self.set_auto_open_mode(mode))
        m.add_cascade(label="Open a project's overlay by itself: %s" % dict(AUTO_OPEN_MODES)[self.auto_open_mode],
                      menu=ao)
        # 10.0 (experimental): what the tabs show, on a phone
        m.add_command(label="Phone companion (experimental): %s..." % ("on" if self.hub is not None else "off"),
                      command=self.companion_window)
        m.add_separator()
        # 9.6: updates from the release page
        m.add_command(label="Check for updates", command=lambda: self.check_updates(manual=True),
                      state="disabled" if self.updater.busy else "normal")
        m.add_command(label="Check for updates at start: %s" % ("on" if self.auto_check else "off"),
                      command=self.toggle_auto_check)
        m.add_command(label="UE AgentKit %s" % VERSION, state="disabled")
        try:
            m.tk_popup(x, y)
        finally:
            m.grab_release()

    # -- 10.0 (experimental): the phone companion --------------------------------------------------------------------
    def companion_start(self):
        """Start the companion's server (companion.Hub) with the kept pairing code. True when it listens; else
        self.hub_error says why."""
        if self.hub is not None:
            return True
        token = self.settings.get("companion_token")
        if not (isinstance(token, str) and len(token) >= 16):
            token = companion.new_token()
            self.settings["companion_token"] = token
        port = self.settings.get("companion_port")
        hub = companion.Hub(token=token, port=port if isinstance(port, int) and 1024 <= port < 65500
                            else companion.DEFAULT_PORT)
        try:
            hub.start()
        except Exception as exc:  # noqa: BLE001 - no port, no network: said in its window, never worth the app
            self.hub_error = "could not start (%s)" % (str(exc) or type(exc).__name__)
            log("companion: " + self.hub_error)
            return False
        self.hub, self.hub_error, self.hub_sent = hub, "", 0.0
        self.hub_failed = False
        if self.settings.get("companion_port") != hub.port or self.settings.get("companion_token") != token:
            # the port it got is tried first next time: the phone's home screen icon keeps its address
            self.settings["companion_port"] = hub.port
            projects.save_settings(self.home, self.settings)
        log("companion: listening on port %d" % hub.port)
        self._companion(force=True)
        return True

    def set_companion(self, on):
        if on:
            self.companion_start()
        elif self.hub is not None:
            self.hub.stop()
            self.hub = None
            log("companion: switched off")
        self.settings["companion"] = self.hub is not None
        projects.save_settings(self.home, self.settings)
        self._companion_fill()

    def companion_new_code(self):
        """A new pairing code: a phone that has the old one shows nothing any more until it scans the new one."""
        self.settings["companion_token"] = companion.new_token()
        if self.hub is not None:
            self.hub.token = self.settings["companion_token"]
        projects.save_settings(self.home, self.settings)
        self._companion_fill()

    def companion_tabs(self):
        by_proj, order = {}, []
        for t in self.tabs:
            if t.ov is None:
                continue
            k = t.project.key()
            if k not in by_proj:
                order.append(k)
            by_proj.setdefault(k, []).append(t)
        out = []
        for k in order:
            best = self._best_tab(by_proj[k]) or by_proj[k][0]
            out.append((best.project.name, best.ov.feed))
        return out

    def _companion(self, force=False):
        """The picture for the phone, made here (the window's own thread) and handed to the server as text: every
        second while a phone asks, else every ten."""
        if self.ts.get("new"):          # the answer of the look for Tailscale came (from its own thread)
            self.ts["new"] = False
            self._companion_fill()
        setup = self.ts_setup
        if setup is not None and setup.changed:     # a step of the automatic setup (its own thread too)
            setup.changed = False
            if setup.state == "done":
                self.ts.update(info=setup.info, state="done")
            self._companion_fill()
        hub = self.hub
        if hub is None:
            return
        now = time.time()
        if not force and now - self.hub_sent < (1.0 if hub.wanted(now) else 10.0):
            return
        self.hub_sent = now
        try:
            import socket
            hub.publish(companion.app_doc(self.ovmod, self.companion_tabs(), VERSION, now, socket.gethostname()))
            self.hub_failed = False
        except Exception:  # noqa: BLE001
            if not getattr(self, "hub_failed", False):      # written once, not every second
                log_exception("companion: the picture could not be made")
            self.hub_failed = True
        win = self.hub_win
        if win is not None:
            try:
                seen = hub.wanted(now)
                if seen != getattr(win, "uak_seen", None):
                    self._companion_fill()
            except Exception:  # noqa: BLE001
                pass

    def companion_window(self):
        """The companion's own small window: on or off, the address as a QR code, and how to put it on the phone."""
        tk = self.tk
        if self.hub_win is not None:
            try:
                self.hub_win.lift()
                self.hub_win.focus_force()
                return
            except tk.TclError:
                self.hub_win = None
        win = tk.Toplevel(self.root)
        win.title("Phone companion (experimental)")
        win.configure(bg=BG)
        try:
            win.attributes("-topmost", bool(self.on_top))
        except tk.TclError:
            pass
        win.resizable(False, False)

        def closed():
            self.hub_win = None
            win.destroy()
        win.protocol("WM_DELETE_WINDOW", closed)
        win.bind("<Escape>", lambda e: closed())
        self.hub_win = win
        win.uak_body = tk.Frame(win, bg=BG)
        win.uak_body.pack(fill="both", expand=True, padx=int(18 * self.k), pady=int(16 * self.k))
        self._companion_fill()
        try:
            win.update_idletasks()
            x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - win.winfo_reqwidth()) // 2)
            y = self.root.winfo_rooty() + int(40 * self.k)
            win.geometry("+%d+%d" % (max(0, x), max(0, y)))
        except tk.TclError:
            pass

    def _companion_fill(self):
        win, tk, k = self.hub_win, self.tk, self.k
        if win is None:
            return
        try:
            body = win.uak_body
            for child in body.winfo_children():
                child.destroy()
        except tk.TclError:
            self.hub_win = None
            return
        wrap = int(380 * k)

        def words(text, color=None, bold=False, pad=6):
            lab = tk.Label(body, text=text, bg=BG, fg=color or TEXT, justify="left", anchor="w", wraplength=wrap,
                           font=self.f_bold if bold else self.f)
            lab.pack(fill="x", anchor="w", pady=(0, int(pad * k)))
            return lab
        hub = self.hub
        words("See on your phone what the project tabs show: who is working, what and why, the plan, the latest "
              "actions, the files and the last build and test. It only shows; nothing can be changed from the "
              "phone.", DIM)
        if hub is None:
            words("Off." + (" It %s." % self.hub_error if self.hub_error else ""),
                  AMBER if self.hub_error else TEXT, bold=True)
            self.make_button(body, "Switch on", lambda: self.set_companion(True), primary=True).pack(anchor="w")
            words("")
            words("When it is on, this computer answers on your local network (Wi-Fi) to a phone that has the "
                  "pairing code. Windows may ask once whether to allow that: allow it for private networks.", DIM)
            win.uak_seen = None
            return
        reach = self.companion_reach()
        url, problem = self.companion_url()
        seen = hub.wanted()
        win.uak_seen = seen
        words("On. %s" % ("A phone is connected." if seen else "No phone is looking right now."),
              GREEN if seen else TEXT, bold=True)
        # where the phone will be: that decides the address it is given
        words("Where will the phone be?", DIM, pad=2)
        var = tk.StringVar(master=win, value=reach)
        win.uak_var = var
        ts = self.ts.get("info")
        ts_words = ("looking for Tailscale on this PC..." if self.ts.get("state") == "looking" else
                    "not found on this PC" if ts is None else
                    "found, but switched off" if not (ts.get("running") and ts.get("ip")) else
                    "found: %s" % (ts.get("name") or ts.get("ip")))
        for key, label in (("home", "At home: on the same Wi-Fi as this PC"),
                           ("tailscale", "Anywhere, through Tailscale (%s)" % ts_words),
                           ("custom", "Another address (a tunnel, or a name of your own)")):
            tk.Radiobutton(body, text=label, value=key, variable=var, command=lambda k2=key: self.set_companion_reach(k2),
                           bg=BG, fg=TEXT, selectcolor=CARD, activebackground=BG, activeforeground=TEXT,
                           highlightthickness=0, bd=0, anchor="w", justify="left", wraplength=wrap - int(30 * k),
                           font=self.f).pack(fill="x", anchor="w")
        if reach == "custom":
            row0 = tk.Frame(body, bg=BG)
            row0.pack(fill="x", pady=(int(4 * k), 0))
            box = tk.Entry(row0, bg=CARD, fg=TEXT, insertbackground=TEXT, bd=0, relief="flat", font=self.f,
                           highlightthickness=1, highlightbackground=LINE)
            box.insert(0, str(self.settings.get("companion_address") or ""))
            box.pack(side="left", fill="x", expand=True, ipady=int(4 * k))
            box.bind("<Return>", lambda e: self.set_companion_address(box.get()))
            self.make_button(row0, "Use", lambda: self.set_companion_address(box.get())).pack(
                side="left", padx=(int(8 * k), 0))
        tk.Frame(body, bg=BG, height=int(8 * k)).pack()
        if self.hub_note:
            words(self.hub_note, AMBER)
        if problem:
            words(problem, AMBER)
            if reach == "tailscale":
                setup = self.ts_setup
                if setup is not None and setup.text and setup.state != "done":
                    words(setup.text, TEXT if setup.busy() else AMBER, bold=setup.busy())
                if setup is None or not setup.busy():
                    words("Tailscale is a free program that links your own devices over the internet, privately "
                          "and encrypted. \"Set up Tailscale on this PC\" has Windows install it and opens its "
                          "sign-in page. Two things only you can do: click Yes when Windows asks for permission, "
                          "and sign in.\nOn the iPhone: install Tailscale from the App Store, sign in with the "
                          "same account and switch it on.", DIM)
                    row1 = tk.Frame(body, bg=BG)
                    row1.pack(fill="x", pady=(0, int(8 * k)))
                    self.make_button(row1, "Set up Tailscale on this PC", self.companion_setup_tailscale,
                                     primary=True).pack(side="left")
                    self.make_button(row1, "Look again", self.companion_look).pack(side="left", padx=(int(8 * k), 0))
            elif reach == "custom":
                words("Type the address a tunnel program gives you for this PC's port %d (for example "
                      "https://something.trycloudflare.com), then click Use." % hub.port, DIM)
        if url:
            try:
                matrix = companion.qr_matrix(url)
                n, quiet = len(matrix), 4
                cell = max(3, int(round(230 * k / (n + 2 * quiet))))
                size = cell * (n + 2 * quiet)
                c = tk.Canvas(body, width=size, height=size, bg="#ffffff", highlightthickness=0, bd=0)
                for r in range(n):
                    for col in range(n):
                        if matrix[r][col]:
                            x0, y0 = (col + quiet) * cell, (r + quiet) * cell
                            c.create_rectangle(x0, y0, x0 + cell, y0 + cell, fill="#000000", outline="")
                c.pack(anchor="w", pady=(int(4 * k), int(10 * k)))
            except Exception:  # noqa: BLE001 - the address is below all the same
                log_exception("companion: the QR code could not be drawn")
            first = {"home": "1. Phone and PC on the same Wi-Fi.",
                     "tailscale": "1. Tailscale switched on, on the iPhone (any Wi-Fi or mobile data).",
                     "custom": "1. The tunnel (or your own address) is running on this PC."}[reach]
            words(first + "\n2. Point the iPhone's camera at the code and open the link in Safari.\n3. In Safari: "
                          "Share, then Add to Home Screen. It then opens like an app.")
            entry = tk.Entry(body, bg=CARD, fg=TEXT, bd=0, relief="flat", font=self.f, readonlybackground=CARD,
                             highlightthickness=1, highlightbackground=LINE)
            entry.insert(0, url)
            entry.configure(state="readonly")
            entry.pack(fill="x", pady=(0, int(8 * k)), ipady=int(4 * k))
            win.uak_url = url
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x", pady=(0, int(8 * k)))
        self.make_button(row, "Switch off", lambda: self.set_companion(False)).pack(side="left")
        self.make_button(row, "New code", self.companion_new_code).pack(side="left", padx=(int(8 * k), 0))
        note = {"home": "Whoever has this code and is on your network can read what the phone shows; the address is "
                        "not encrypted. If the phone cannot connect, allow UE AgentKit in the Windows Firewall for "
                        "private networks.",
                "tailscale": "Only devices signed in to your Tailscale account can reach this address, and "
                             "Tailscale encrypts the way. The phone's home screen icon made at home does not work "
                             "away: scan this code and add it again. This one works at home too, while "
                             "Tailscale is on, on the phone.",
                "custom": "A public address can be opened from anywhere on the internet: only the code in it "
                          "keeps others out. Use an https address, and \"New code\" if the link was ever shared."}[reach]
        words(note + " \"New code\" locks out every phone until it scans again.", DIM, pad=0)

    def companion_reach(self):
        reach = self.settings.get("companion_reach")
        return reach if reach in companion.REACHES else "home"

    def companion_url(self):
        """(the address for the phone, "") for the way the owner chose, or ("", what is missing)."""
        hub, reach = self.hub, self.companion_reach()
        if hub is None:
            return "", "The companion is off."
        if reach == "tailscale":
            if self.ts.get("state") == "unknown":
                self.companion_look()
            ts = self.ts.get("info")
            if self.ts.get("state") == "looking":
                return "", "Looking for Tailscale on this PC..."
            if ts is None:
                return "", "Tailscale was not found on this PC."
            if not (ts.get("running") and ts.get("ip")):
                return "", "Tailscale is installed on this PC but switched off or not signed in: open it and sign in."
            return hub.url(ts["ip"]), ""
        if reach == "custom":
            try:
                return hub.url(base=companion.normalize_base(self.settings.get("companion_address"), hub.port)), ""
            except ValueError:
                return "", "No address yet."
        ip = companion.lan_ip()
        if companion.ip_kind(ip) == "local":
            return "", ("This computer has no address on a local network right now (no Wi-Fi or cable?): a phone "
                        "cannot reach it.")
        return hub.url(ip), ""

    def set_companion_reach(self, reach):
        if reach in companion.REACHES:
            self.settings["companion_reach"] = reach
            self.hub_note = ""
            projects.save_settings(self.home, self.settings)
            if reach == "tailscale":
                self.companion_look()
        self._companion_fill()

    def set_companion_address(self, text):
        hub = self.hub
        try:
            base = companion.normalize_base(text, hub.port if hub is not None else companion.DEFAULT_PORT)
            self.settings["companion_address"] = base
            self.hub_note = "" if companion.base_private(base) else \
                "This address is not encrypted (http): on the internet, others on the way can read it."
            projects.save_settings(self.home, self.settings)
        except ValueError as exc:
            self.hub_note = "That is %s." % exc
        self._companion_fill()

    def companion_setup_tailscale(self):
        """10.0, the owner: "an auto install feature so I don't need to do anything on the pc": Windows installs
        Tailscale, its sign-in page opens, and the window goes on by itself when this PC is in the owner's Tailscale
        network (companion.TailscaleSetup, in a thread of its own; `_companion` shows each step)."""
        if self.ts_setup is not None and self.ts_setup.busy():
            return
        self.ts_setup = companion.TailscaleSetup()
        self.ts_setup.start()
        log("companion: setting Tailscale up")
        self._companion_fill()

    def companion_look(self):
        """Ask Tailscale for this computer's address, in a thread of its own (the program can take a moment); the
        window's round shows the answer (self.ts["new"])."""
        if self.ts.get("state") == "looking":
            return
        self.ts.update(state="looking")
        ts = self.ts

        def look():
            try:
                info = companion.tailscale_info()
            except Exception:  # noqa: BLE001
                info = None
            ts.update(info=info, state="done", new=True)
        threading.Thread(target=look, daemon=True).start()

    # -- the window -------------------------------------------------------------------------------------------------
    def _dpi(self):
        tab = self.tabs[0] if self.tabs else None
        return getattr(tab.ov, "dpi", self.k) if tab is not None and tab.ov is not None else self.k

    def _apply_window(self):
        try:
            self.root.attributes("-topmost", bool(self.on_top))
            self.root.attributes("-alpha", self.alpha)
        except self.tk.TclError:
            pass

    def toggle_top(self):
        self.on_top = not self.on_top
        self.settings["on_top"] = self.on_top
        self._apply_window()
        projects.save_settings(self.home, self.settings)

    def set_help(self, on):
        """9.2: "New user help" on or off, for the window and every project tab (the overlay's help_on)."""
        self.help_on = bool(on)
        self.settings["help"] = self.help_on
        self.hints.hide()
        for t in self.tabs:
            if t.ov is not None:
                t.ov.help_on = self.help_on
                try:
                    t.ov._tip_hide()
                    t.ov.redraw()
                except Exception:  # noqa: BLE001
                    pass
        projects.save_settings(self.home, self.settings)

    def set_alpha(self, value):
        self.alpha = min(1.0, max(0.5, float(value)))
        self.settings["alpha"] = self.alpha
        self._apply_window()
        projects.save_settings(self.home, self.settings)

    def set_zoom(self, zoom):
        """The text size of every project tab (and so the height of the strip and of the small view)."""
        self.zoom = zoom
        self.settings["zoom"] = round(zoom, 3)
        for t in self.tabs:
            if t.ov is not None:
                t.ov.zoom = t.ov._zc(zoom)
                t.ov.redraw()
        projects.save_settings(self.home, self.settings)
        self._layout()
        self._fit_view(again=True)

    def set_fit(self, on):
        """9.1: "Fit the text" for every project tab: what is done and why get smaller before they are cut."""
        self.fit = bool(on)
        self.settings["fit_text"] = self.fit
        for t in self.tabs:
            if t.ov is not None:
                t.ov.fit_all = self.fit
                t.ov.redraw()
        projects.save_settings(self.home, self.settings)

    def set_view(self, view):
        """The view of the project tabs: the full one (everything) or the small one (the headline: who is working,
        what and why; the window is that short while a project tab is shown; the home page is always full)."""
        view = "small" if view in ("small", "bar") else "full"
        self.view = view
        self.settings["view"] = view
        for t in self.tabs:
            if t.ov is not None and t.ov.view != view:
                t.ov.view = view
                t.ov.redraw()
        projects.save_settings(self.home, self.settings)
        self._layout()
        self._fit_view()

    def _fit_view(self, again=False):
        """The window's height for the page shown: on a project tab in the small view as tall as the headline, with
        its page faded away as tall as the top row (the full height is kept), else the full height again."""
        try:
            w, h = self.root.winfo_width(), self.root.winfo_height()
            x, y = self.root.winfo_x(), self.root.winfo_y()
        except self.tk.TclError:
            return
        if w <= 1:
            return
        orig_w, orig_h, orig_x, orig_y = w, h, x, y
        small = self.short()
        unmax = False
        if small == "small" and self.maximized:     # the small view is never a maximized window
            g = self.normal_geo
            self._maximize(False)
            unmax = True
            if g:                   # (its size and place before, as asked for: the system sizes the window a moment later)
                w, h, x, y = g[0], g[1], g[2], g[3]
                orig_w, orig_h, orig_x, orig_y = w, h, x, y
        try:
            left, top, right, bottom = self.ovmod.Overlay.screen_box(self, x, y, w, h)
        except Exception:  # noqa: BLE001
            left, top, right, bottom = 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        max_w, max_h = max(200, right - left), max(80, bottom - top)
        need_w = False
        if self.current is None and not self.maximized and w < self.home_min_w():
            w = min(self.home_min_w(), max_w)   # 9.4: a width made for the small view is too narrow for the list of projects
            need_w = True
        if small:
            if not self.shrunk:
                # (not while the full height was asked for a moment ago and the window is not that tall yet: the
                # top row's height would be kept as the full one, and the page would never come back)
                if not (time.time() - self.restored_at < 0.8 and self.full_h and h < self.full_h):
                    self.full_h = h
                if not self.maximized:
                    self.settings["full_h"] = self.full_h
            _side, top_p, bottom_p = self._pads()
            want, self.shrunk = self.short_h(small) + top_p + bottom_p, True
        elif self.shrunk:
            want, self.shrunk, self.restored_at = (self.full_h or h), False, time.time()
        elif need_w:
            want = h
        else:
            return
        if not self.maximized:
            w = min(w, max_w)
            want = min(want, max_h)
            nx = max(left, min(x, right - w))
            ny = max(top, min(y, bottom - want))
        else:
            nx, ny = x, y
        if abs(want - orig_h) > 1 or w != orig_w or (nx, ny) != (orig_x, orig_y) or unmax:
            try:
                if not self.maximized and ((nx, ny) != (orig_x, orig_y) or unmax):
                    self.root.geometry("%dx%d+%d+%d" % (w, want, nx, ny))
                else:
                    self.root.geometry("%dx%d" % (w, want))
            except self.tk.TclError:
                pass

    # -- 9.3: the window without a frame: its edge, moving, maximizing, minimizing -------------------------------
    def edge_w(self):
        return max(3, int(round(4 * self.k)))

    def _pads(self):
        """(left and right, top, bottom): how far the page sits inside the window's edge. Maximized, or with the
        system's frame: none. Only the top row (the page faded away): a hairline above and below."""
        if not self.frameless or self.maximized:
            return 0, 0, 0
        e = self.edge_w()
        return (e, 1, 1) if self.collapsed() else (e, 1, e)

    def _apply_pads(self):
        pads = self._pads()
        if pads != self.pads_now:
            self.pads_now = pads
            try:
                self.body.pack_configure(padx=pads[0], pady=(pads[1], pads[2]))
            except self.tk.TclError:
                pass
        self.draw_edge()

    def draw_edge(self):
        """The window's edge under the page: the page's colour, the row's colours beside the row (so the row reaches
        the window's sides), and a hairline round it all."""
        c, ov = self.edge, self.ovmod
        if c is None:
            return
        try:
            c.delete("all")
            w, h = max(1, c.winfo_width()), max(1, c.winfo_height())
        except self.tk.TclError:
            return
        _side, top, _bottom = self._pads()
        row = self.row_h()
        c.create_rectangle(0, 0, w, h, fill=BG, outline="")
        end = h if self.collapsed() else min(h, top + row)
        for y in range(top, end):
            c.create_line(0, y, w, y, fill=ov.mix(ov.PANEL_TOP, ov.PANEL_BOTTOM, (y - top) / float(max(1, row - 1))))
        if not self.collapsed():
            c.create_line(0, top + row - 1, w, top + row - 1, fill=ov.LINE)
        c.create_rectangle(0, 0, w - 1, h - 1, outline=ov.LINE)

    def _edge_zone(self, x, y):
        """What a point of the edge resizes: "w", "e", "s", "sw", "se" (the small view and the faded window: their sides only)."""
        if not self.frameless or self.maximized:
            return None
        try:
            w, h = self.root.winfo_width(), self.root.winfo_height()
        except self.tk.TclError:
            return None
        g = max(8, int(round(12 * self.k)))
        if not self.short() and y >= h - self.edge_w() - 1:
            return "sw" if x < g else ("se" if x > w - g else "s")
        if y < 1 or (self.short() and y >= h - 2):
            return None
        if not self.short() and y > h - g:
            return "sw" if x < w / 2.0 else "se"
        return "w" if x < w / 2.0 else "e"

    CURSORS = {"w": "sb_h_double_arrow", "e": "sb_h_double_arrow", "s": "sb_v_double_arrow"}

    def _edge_motion(self, e):
        zone = self._edge_zone(e.x, e.y)
        if zone in ("se", "sw"):
            cur = ("size_nw_se" if zone == "se" else "size_ne_sw") if self.wsys == "win32" else (
                "bottom_right_corner" if zone == "se" else "bottom_left_corner")
        else:
            cur = self.CURSORS.get(zone, "")
        try:
            self.edge.configure(cursor=cur)
        except self.tk.TclError:
            pass

    def _edge_press(self, e):
        zone = self._edge_zone(e.x, e.y)
        if zone:
            r = self.root
            self.edge_drag = (zone, e.x_root, e.y_root, r.winfo_x(), r.winfo_y(), r.winfo_width(), r.winfo_height())

    def _edge_move(self, e):
        d = self.edge_drag
        if not d:
            return
        zone, x0, y0, wx, wy, ww, wh = d
        dx, dy = e.x_root - x0, e.y_root - y0
        min_w, min_h = int(320 * self.k), int(200 * self.k)
        x, w, h = wx, ww, wh
        if "e" in zone:
            w = max(min_w, ww + dx)
        if "w" in zone:
            w = max(min_w, ww - dx)
            x = wx + ww - w
        if "s" in zone and not self.short():
            h = max(min_h, wh + dy)
        try:
            self.root.geometry("%dx%d+%d+%d" % (w, h, x, wy))
        except self.tk.TclError:
            pass

    def _edge_release(self, e):
        self.edge_drag = None

    def move_start(self, x_root, y_root):
        """An empty part of the row (or of the overlay's top bar) was pressed: the window
        follows the pointer (move_to) until the button is let go. Not with the system's frame (it has its own
        title bar) and not while maximized."""
        if not self.frameless or self.maximized:
            self.move_drag = None
            return False
        self.hints.hide()
        self.move_drag = (x_root, y_root, self.root.winfo_x(), self.root.winfo_y())
        return True

    def move_to(self, x_root, y_root):
        d = self.move_drag
        if not d:
            return
        try:
            self.root.geometry("+%d+%d" % (d[2] + x_root - d[0], d[3] + y_root - d[1]))
        except self.tk.TclError:
            pass

    def move_end(self):
        self.move_drag = None

    def toggle_max(self):
        """The maximize button and a double-click on the row: the window fills the screen it is on (without the
        taskbar), or gets its size before back. The small view is never maximized."""
        if not self.frameless or self.short():
            return
        self._maximize(not self.maximized)

    def _maximize(self, on):
        r = self.root
        try:
            if on:
                if not self.maximized:
                    self.normal_geo = (r.winfo_width(), r.winfo_height(), r.winfo_x(), r.winfo_y())
                g = self.normal_geo or (r.winfo_width(), r.winfo_height(), r.winfo_x(), r.winfo_y())
                left, top, right, bottom = self.ovmod.Overlay.screen_box(self, g[2], g[3], g[0], g[1])
                self.maximized = True
                r.geometry("%dx%d+%d+%d" % (right - left, bottom - top, left, top))
            else:
                self.maximized = False
                g = self.normal_geo
                if g:
                    r.geometry("%dx%d+%d+%d" % g)
        except self.tk.TclError:
            pass
        self.settings["maximized"] = self.maximized
        self._layout()

    MIN_WAIT = 0.8      # seconds a posted minimize may take before the window gets a frame to be minimized

    def home_min_w(self):
        return int(640 * self.k)

    def short_h(self, kind):
        """How tall the page is in the small view (the overlay's small view: Overlay.SMALL_H at the text's size) or
        faded away (the top row)."""
        if kind == "small":
            return max(self.row_h() + 1, int(round(self.ovmod.Overlay.SMALL_H * self.scale())))
        return self.row_h()

    # -- 9.4: fade when the mouse is near ------------------------------------------------------------------------
    def set_fade(self, on):
        """ "Fade when the mouse is near", on or off: while the pointer is over the window of a project tab, the page
        under the top row goes away (what is behind the window shows, and takes the clicks); a click on the top row
        brings it back until the pointer leaves the window. The overlay's own window makes its body faint instead
        (one window cannot be faint in part: the page goes altogether). Switched on from a menu, the page stays
        until the pointer leaves (as the overlay's)."""
        self.fade = bool(on)
        self.settings["fade"] = self.fade
        self.pinned = self.fade
        if not self.fade and self.fading:
            self.fading = False
        projects.save_settings(self.home, self.settings)
        self._layout()
        self._fit_view()
        self._ensure_fade_poll()

    def _ensure_fade_poll(self):
        """Start the 75ms pointer poll only when fade is enabled or a faded view is still unwinding."""
        if self.closing or self._fade_job is not None:
            return
        if not (self.fade or self.fading):
            return
        try:
            self._fade_job = self.root.after(FADE_MS, self._fade_poll)
        except self.tk.TclError:
            self._fade_job = None

    def pin(self):
        """A click on the top row: the faded page is back until the pointer leaves the window."""
        if not self.fade:
            return
        self.pinned = True
        if self.fading:
            self.fading, self.unfaded_at = False, time.time()
            self._layout()
            self._fit_view()

    def _unfaded_box(self):
        """The window's place and size with its page there (x, y, w, h)."""
        r = self.root
        h = r.winfo_height()
        # (for a moment after the page came back the window is still as short as the row: the system sizes it a
        # little later, and the pointer must not count as outside meanwhile)
        if self.fading or time.time() - self.unfaded_at < 0.6:
            _side, top, bottom = self._pads()
            h = (self.short_h("small") + top + bottom) if self.view == "small" else max(h, self.full_h or h)
        return r.winfo_x(), r.winfo_y(), r.winfo_width(), h

    def fade_wanted(self, px, py):
        """Whether the page is to be faded away with the pointer at (px, py) on the screen; a pointer that left the
        window ends the click's hold (`pinned`). The pointer is asked for, not waited for (the overlay's way)."""
        if not self.fade or self.current is None or self.is_minimized():
            self.pinned = False if not self.fade else self.pinned
            return False
        x, y, w, h = self._unfaded_box()
        over = x - 3 <= px <= x + w + 3 and y - 3 <= py <= y + h + 3
        if self.pinned and not over:
            self.pinned = False
        return over and not self.pinned

    def _fade_poll(self):
        self._fade_job = None
        if self.closing:
            return
        try:
            ov = self.current.ov if self.current is not None else None
            busy = bool(self.move_drag or self.edge_drag or (ov is not None and ov.drag))
            if not busy and (self.fade or self.fading):
                px, py = self.root.winfo_pointerxy()
                want = self.fade_wanted(px, py)
                if want != self.fading:
                    self.fading = want
                    if not want:
                        self.unfaded_at = time.time()
                    self.hints.hide()
                    self._layout()
                    self._fit_view()
        except Exception:  # noqa: BLE001
            log_exception("app: fade")
        if self.fade or self.fading:
            self._ensure_fade_poll()

    # -- 9.6: updates ---------------------------------------------------------------------------------------------
    def _bar(self):
        """The update's line of the page that is shown now (a page of the home tab; behind a project's tab: the home
        page's), made the first time it is asked for. 10.3: until 10.2 the line was the home page's alone, so the
        menu's "is online: show..." and "Check for updates" said nothing while the Project rules page, a setup or a
        check-up was open."""
        page = self.page if getattr(self.page, "uak_inner", None) is not None else self.home_page
        bar = getattr(page, "uak_bar", None)
        if bar is None:
            tk, k, inner = self.tk, self.k, page.uak_inner
            frame = tk.Frame(inner, bg=PANEL, highlightthickness=1, highlightbackground=LINE, highlightcolor=LINE)
            btns = tk.Frame(frame, bg=PANEL)
            b_close = self.make_button(btns, "Close", self._update_close)
            b_update = self.make_button(btns, "Update now", self.update_now, primary=True)
            label = tk.Label(frame, text="", bg=PANEL, fg=TEXT, font=self.f, anchor="w", justify="left",
                             wraplength=int(560 * k))
            self.hints.add(frame, "update")
            self.hints.add(label, "update")
            bar = page.uak_bar = {"bar": frame, "btns": btns, "label": label, "b_update": b_update, "b_close": b_close,
                                  "mode": None, "wrap": 0, "upd_wrap": 0}
            frame.bind("<Configure>", lambda e, b=bar: self._bar_layout(b))
        return bar

    def _bar_layout(self, bar, force=False):
        """Lay out the update bar so its buttons always keep their full width (never clipped) and its message wraps to
        the real bar width. Wide windows keep one row (buttons packed before the label); narrower windows stack the
        buttons cleanly under the message; very narrow windows stack the two buttons as well."""
        k = self.k
        try:
            frame, btns, label = bar["bar"], bar["btns"], bar["label"]
            b_upd, b_cls = bar["b_update"], bar["b_close"]
            state = getattr(self, "update_state", None)
            has_upd = bool(state and state.get("button"))
            w = frame.winfo_width()
            if w <= 1:
                mw = frame.master.winfo_width()
                rw = self.root.winfo_width()
                w = (mw - int(32 * k)) if mw > 1 else ((rw - int(32 * k)) if rw > 1 else int(900 * k))
            avail = max(int(160 * k), w - 4)
            gap, pad = int(8 * k), int(8 * k)
            # Measure natural button widths without an old wraplength artificially shrinking b_upd.
            if bar.get("upd_wrap"):
                b_upd.configure(wraplength=0)
                bar["upd_wrap"] = 0
            cls_w = b_cls.winfo_reqwidth()
            upd_w = b_upd.winfo_reqwidth() if has_upd else 0
            row_btns_w = cls_w + (upd_w + gap if has_upd else 0)
            min_lbl = int(220 * k)
            if avail >= row_btns_w + min_lbl + int(32 * k):
                kind = "wide"
            elif avail >= row_btns_w + int(16 * k):
                kind = "stack"
            else:
                kind = "compact"
            mode = (kind, has_upd)
            if force or bar.get("mode") != mode:
                bar["mode"] = mode
                for widget in (btns, label, b_cls, b_upd):
                    widget.pack_forget()
                if kind == "compact":
                    if has_upd:
                        b_upd.pack(side="top", anchor="e", pady=(0, int(6 * k)))
                    b_cls.pack(side="top", anchor="e")
                else:
                    b_cls.pack(side="right")
                    if has_upd:
                        b_upd.pack(side="right", padx=(0, gap))
                if kind == "wide":
                    # Pack buttons FIRST so Tk gives them their full width before the label takes what remains.
                    btns.pack(side="right", anchor="center", padx=(0, pad), pady=int(6 * k))
                    label.pack(side="left", fill="x", expand=True, padx=int(12 * k), pady=int(8 * k))
                else:
                    label.pack(side="top", fill="x", padx=int(12 * k), pady=(int(8 * k), int(4 * k)))
                    btns.pack(side="top", anchor="e", padx=pad, pady=(0, int(8 * k)))
            if has_upd and upd_w > avail - int(16 * k):
                uwrap = max(int(80 * k), avail - int(44 * k))
                b_upd.configure(wraplength=uwrap)
                bar["upd_wrap"] = uwrap
            wrap = max(int(120 * k), (avail - row_btns_w - int(36 * k)) if kind == "wide" else (avail - int(24 * k)))
            if force or abs(wrap - (bar.get("wrap") or 0)) >= 4:
                bar["wrap"] = wrap
                label.configure(wraplength=wrap)
        except (self.tk.TclError, AttributeError):
            pass

    update_bar = property(lambda self: self._bar()["bar"])
    update_label = property(lambda self: self._bar()["label"])
    b_update = property(lambda self: self._bar()["b_update"])
    b_update_close = property(lambda self: self._bar()["b_close"])

    def _update_say(self, text, button=None, color=None, reopen=True):
        """The update's line: `text` ("" takes it away) and its button ("update", "page" or None). It shows on the
        page of the home tab that is open (the projects, the Project rules, a setup, a check-up)."""
        self.update_state = {"text": text, "button": button, "color": color} if text else None
        if reopen:
            self.update_closed = False
        self._update_render()

    def _update_close(self):
        """The line's Close: it goes away; while a newer version is known the menu's first line brings it back."""
        self.update_closed = True
        self._update_render()

    def show_update(self):
        """The menu's "UE AgentKit X is online ...: show...": the home tab, with the update's line on it again."""
        self.update_closed = False
        if self.update_state is None and self.update_release:
            rel = self.update_release
            if self.can_install(rel):
                self.update_state = {"text": "UE AgentKit %s is ready (you have %s). Update now closes the app, "
                                             "installs it and opens the app again." % (rel["version"], VERSION),
                                     "button": "update", "color": None}
            else:
                self.update_state = {"text": "UE AgentKit %s is online (you have %s). Get it from the download "
                                             "page." % (rel["version"], VERSION), "button": "page", "color": None}
        self.show_home()
        self._update_render()

    def _update_render(self):
        state = getattr(self, "update_state", None)
        try:
            bar = self._bar()
            if state is None or getattr(self, "update_closed", False):
                bar["bar"].pack_forget()
                return
            bar["label"].configure(text=state["text"], fg=state["color"] or TEXT)
            button = state["button"]
            if button:
                bar["b_update"].configure(text="Update now" if button == "update" else "Open the download page",
                                          command=self.update_now if button == "update" else
                                          lambda: self._open(updates.PAGE),
                                          state="disabled" if self.updater.busy == "download" else "normal")
            self._bar_layout(bar, force=True)
            if not bar["bar"].winfo_manager():
                others = [w for w in bar["bar"].master.winfo_children() if w is not bar["bar"]]
                kw = {"after": others[0]} if others else {}
                bar["bar"].pack(fill="x", padx=int(16 * self.k), pady=(int(6 * self.k), int(6 * self.k)), **kw)
        except (self.tk.TclError, AttributeError):
            pass

    def toggle_auto_check(self):
        self.auto_check = not self.auto_check
        self.settings["update_check"] = self.auto_check
        projects.save_settings(self.home, self.settings)

    def set_auto_open_mode(self, mode):
        """Set the 3-way auto-open mode ('on', 'minimized', or 'off') for every project."""
        mode = _normalize_auto_open(mode)
        self.auto_open_mode = mode
        self.auto_open = (mode != "off")
        self.settings["auto_open"] = True if mode == "on" else ("minimized" if mode == "minimized" else False)
        projects.save_settings(self.home, self.settings)
        try:
            self._details()
        except self.tk.TclError:
            pass

    def toggle_auto_open(self):
        """10.2: toggle "Open a project's overlay by itself" between on and off."""
        self.set_auto_open_mode("off" if self.auto_open else "on")

    def _auto_check(self, tries=0):
        """A while after every start: is there a newer version? Said only when there is. 10.2, the owner: "the check
        for updates on startup doesnt seem to work": it ran once a day at most (a start within a day of the last
        check asked nothing), a check that failed counted as that day's check, and its news stood only on the home
        page. Now every start asks, a failed check is tried again (twice, a minute apart: a PC that starts the app
        before its network is up), and the news is also a dot on the menu button and the menu's first line."""
        if self.closing or not self.auto_check or os.environ.get("UAK_NO_UPDATE_CHECK"):
            return                                          # (the tests ask nothing of the network)
        self.auto_tries = tries
        self.check_updates(manual=False)

    def check_updates(self, manual=True):
        """Ask the release page for the newest version, in a thread of its own; `_update_results` says the answer.
        Asked from the menu, the answer is always said (on the home page); the app's own check says only news."""
        if not self.updater.start("check", lambda: updates.check(VERSION)):
            return
        self.update_manual = bool(manual)
        if manual:
            self.show_home()
            self._update_say("Looking for a newer version...")

    def can_install(self, rel):
        """The app can install this release itself: the installed Windows app, and a release with an installer and
        its checksum."""
        return bool(self.installed and os.name == "nt" and rel.get("url") and rel.get("sha256"))

    def _update_results(self):
        if self.updater.busy == "download" and self.updater.progress:
            got, size = self.updater.progress
            self._update_say("Downloading UE AgentKit %s... %s" % (
                (self.update_release or {}).get("version", ""),
                ("%d%%" % (100 * got // size)) if size else ("%d MB" % (got // (1024 * 1024)))),
                reopen=False)
        for kind, result in self.updater.take():
            if kind == "check":
                if result.get("ok"):
                    self.settings["update_checked"] = time.time()       # (when the release page last answered)
                    projects.save_settings(self.home, self.settings)
                if not result.get("ok"):
                    log("update check: %s" % result.get("why"))
                    if self.update_manual:
                        self._update_say("Could not check for updates: %s. You have UE AgentKit %s." % (
                            result.get("why"), VERSION), "page", AMBER)
                    elif getattr(self, "auto_tries", 0) < 2 and not self.closing:
                        self.root.after(AUTO_CHECK_RETRY_MS, lambda t=self.auto_tries + 1: self._auto_check(t))
                elif result.get("newer"):
                    rel = self.update_release = result["release"]
                    log("update check: %s is online (this is %s)" % (rel["version"], VERSION))
                    self.update_news = str(rel["version"])
                    self.draw_corner()
                    if self.can_install(rel):
                        self._update_say("UE AgentKit %s is ready (you have %s). Update now closes the app, installs "
                                         "it and opens the app again." % (rel["version"], VERSION), "update")
                    else:
                        self._update_say("UE AgentKit %s is online (you have %s). Get it from the download page."
                                         % (rel["version"], VERSION), "page")
                else:
                    if self.update_news:
                        self.update_news = ""
                        self.draw_corner()
                    if self.update_manual:
                        self._update_say("You have the newest version (UE AgentKit %s)." % VERSION, None, GREEN)
            elif kind == "download":
                if not result.get("ok"):
                    log("update download: %s" % result.get("why"))
                    self._update_say("The update could not be downloaded: %s." % result.get("why"), "page", AMBER)
                    continue
                if self.setup_run is not None:
                    self._update_say("The update is downloaded. Finish the setup that is running, then click "
                                     "Update now again.", "update")
                    continue
                try:
                    log("update: starting %s" % result["path"])
                    updates.run_installer(result["path"])
                except Exception as exc:  # noqa: BLE001
                    log_exception("update: the installer did not start")
                    self._update_say("The installer could not be started: %s." % exc, "page", AMBER)
                    continue
                self.quit()         # the installer waits a moment for that, installs, and starts the app again
                return

    def update_now(self):
        rel = self.update_release
        if not rel or not self.can_install(rel):
            self._open(updates.PAGE)
            return
        if self.setup_run is not None:
            self._update_say("A setup is running. Finish it first, then click Update now.", "update", AMBER)
            return
        folder = os.path.join(self.home, "updates")
        worker = self.updater

        def job():
            def progress(got, size):
                worker.progress = (got, size)
            return {"ok": True, "path": updates.download(rel, folder, progress=progress)}
        if worker.start("download", job):
            self._update_say("Downloading UE AgentKit %s..." % rel["version"])

    def minimize(self):
        """The window to the taskbar. With the system's frame: Tk's iconify. 9.3, without a frame on Windows: as the
        overlay's own window (8.2, 8.3): the taskbar button minimizes it as it is (a posted message, looked at a
        moment later); where that cannot be done, the window gets a frame for the time it is away and loses it when
        it is shown again (`_mapped`)."""
        self.hints.hide()
        if not self.frameless:
            try:
                self.root.iconify()
            except self.tk.TclError:
                pass
            return
        button = self.button
        try:
            if button is not None and button.minimize():
                self.min_asked = time.time()
                self.root.after(int(self.MIN_WAIT * 1000), self._minimize_check)
                return
        except Exception:  # noqa: BLE001
            pass
        self._minimize_framed()

    def _minimize_check(self):
        asked, self.min_asked = self.min_asked, None
        if asked and not self.is_minimized():
            self._minimize_framed()

    def _forget_button_window(self):
        """9.4: before the window gets or loses its frame (Tk makes it anew), the taskbar button lets go of it
        (overlay.TaskbarButton.forget_window: its preview's hook comes off while the window is still there)."""
        forget = getattr(self.button, "forget_window", None)
        if forget is not None:
            try:
                forget()
            except Exception:  # noqa: BLE001
                log_exception("app: the taskbar button could not let go of the window")

    def _minimize_framed(self):
        self._forget_button_window()
        try:
            if self.wsys == "x11":
                self.root.withdraw()        # a window manager takes a frameless window in only when shown anew
            self.root.overrideredirect(False)
            self.root.update_idletasks()
            self.framed_min = True
            self.root.iconify()
        except self.tk.TclError:
            self._unframe()

    def _mapped(self, e):
        """The window was shown: back from the taskbar after a minimize with a frame, it loses the frame again."""
        if e.widget is self.root and self.framed_min:
            try:
                self.root.after(40, self._unframe_if_shown)
            except self.tk.TclError:
                pass

    def _unframe_if_shown(self):
        if not self.framed_min:
            return
        try:
            if str(self.root.state()) in ("iconic", "withdrawn", "icon"):
                return
        except self.tk.TclError:
            return
        self._unframe()

    def _unframe(self):
        self.framed_min = False
        self._forget_button_window()
        try:
            if self.wsys == "x11":
                self.root.withdraw()
                self.root.overrideredirect(True)
                self.root.deiconify()
            else:
                self.root.overrideredirect(True)
        except self.tk.TclError:
            pass
        self._apply_window()
        self.titles_dirty = True
        self._layout()
        if getattr(self, "_pending_max", False):
            self._pending_max = False
            try:
                self.root.after(50, lambda: self._maximize(True))
            except self.tk.TclError:
                pass

    def is_minimized(self):
        try:
            if str(self.root.state()) in ("iconic", "withdrawn"):
                return True
        except self.tk.TclError:
            return False
        button = self.button
        if self.frameless and button is not None:       # 9.3: Windows minimized it without telling Tk's state
            try:
                return bool(button.iconic())
            except Exception:  # noqa: BLE001
                return False
        return False

    # -- the taskbar button (Windows) -----------------------------------------------------------------------------
    def _button_start(self):
        try:
            self.button = self.ovmod.TaskbarButton(ButtonHost(self))
        except Exception:  # noqa: BLE001 - no taskbar status, the window works
            self.button = None
            log_exception("app: no taskbar button")
            if self.frameless:
                # 9.4: without it a window without a frame has no place on the taskbar or in Alt+Tab: the
                # system's frame then (its own title bar and buttons)
                try:
                    self.root.overrideredirect(False)
                    self.frameless = False
                    self._layout()
                except self.tk.TclError:
                    pass

    def button_hwnd(self):
        try:
            return int(str(self.root.wm_frame()), 16)
        except Exception:  # noqa: BLE001
            return 0

    def reshow(self):
        try:
            self.root.withdraw()
            self.root.deiconify()
        except self.tk.TclError:
            pass

    # -- every round ----------------------------------------------------------------------------------------------
    def tick(self):
        """One round: requests, the tabs' states, the taskbar. 9.4: an error is written in the record and the next
        round comes all the same (until 9.3 writing it raised a second error without a console, and the rounds
        stopped for good: no tab opened any more and nothing was brought up to date)."""
        if self.closing:
            return
        try:
            self._requests()
            self._update_results()
            self._statuses()
            self._companion()
            if self.framed_min:         # 9.3: shown again where the system did not say so (<Map>)
                self._unframe_if_shown()
            now_min = self.is_minimized()
            if getattr(self, "_was_minimized", False) and not now_min and getattr(self, "_pending_max", False):
                self._pending_max = False
                try:
                    self.root.after(50, lambda: self._maximize(True))
                except self.tk.TclError:
                    pass
            self._was_minimized = now_min
        except Exception:  # noqa: BLE001 - never worth the window
            log_exception("app: a round went wrong")
        finally:
            if not self.closing:
                try:
                    self.root.after(TICK_MS, self.tick)
                except self.tk.TclError:
                    pass

    def _requests(self):
        """The requests waiting (a project's `uak`, a second start of the app, the installer), each one on its own:
        9.4: one that goes wrong is written in the record and the others are still done."""
        todo = self.pending + projects.take_requests(self.home, self.started)
        self.pending = []
        for req in todo:
            if req.get("quit"):
                log("asked to close (a request)")
                self.quit()
                return
        restore_reqs = [r for r in todo if r.get("restore")]
        other_reqs = [r for r in todo if not r.get("restore")]
        for req in restore_reqs:
            try:
                self._request(req)
            except Exception:  # noqa: BLE001
                log_exception("app: a restore request went wrong (%s)" % str(req)[:200])
        if self._startup_restore:
            self._startup_restore = False
            try:
                self._reconcile_restored_tabs(had_explicit_focus=any(r.get("focus") for r in other_reqs))
            except Exception:  # noqa: BLE001
                log_exception("app: reconciling restored tabs went wrong")
        for req in other_reqs:
            try:
                self._request(req)
            except Exception:  # noqa: BLE001
                log_exception("app: a request went wrong (%s)" % str(req)[:200])

    def _reconcile_restored_tabs(self, had_explicit_focus=False):
        """10.45: after restoring saved tabs on startup, open tabs for all live (running + waiting) sessions of
        restored projects, re-bind dead/unpinned tabs, and focus the actively running session right away."""
        seen = set()
        for t in list(self.tabs):
            k = t.project.key()
            if k in seen:
                continue
            seen.add(k)
            self._reconcile_project_sessions(t.project, focus_new=False, open_live=True)
        if had_explicit_focus or self.current is not None or not self.tabs:
            return
        best = self._best_tab(self.tabs)
        if best is not None and best.status()[0] in ("work", "wait", "blocked"):
            self.show_tab(best)
            return
        saved_active = getattr(self, "_saved_active_tab", None)
        if isinstance(saved_active, int) and 0 <= saved_active < len(self.tabs):
            self.show_tab(self.tabs[saved_active])

    def _request(self, req):
        if req.get("show"):
            self._manual_shown = True
            self.raise_window()
            if self.view != "full":
                self.set_view("full")
        folder = req.get("open")
        if folder and req.get("auto") and self.auto_open_mode == "off":
            return                  # 10.2: the owner opens the overlay by hand
        if folder:
            p = self.find_project(folder)
            if p is None:
                if not req.get("quiet"):
                    self.scan_label.configure(text="No Unreal project in %s." % folder)
                return
            if not any(q.key() == p.key() for q in self.projects):
                self.projects.append(p)
                self._fill()
            is_auto = bool(req.get("auto"))
            is_restore = bool(req.get("restore"))
            quiet_min = is_auto and (self.auto_open_mode == "minimized" or bool(req.get("minimized")))
            if not is_auto and not is_restore:
                self._manual_shown = True
                if req.get("focus") and self.view != "full":
                    self.set_view("full")
            focus = bool(req.get("focus")) and not quiet_min
            raise_win = focus
            select_only = quiet_min and (self.is_minimized() or
                                         (self.start_minimized and not self._manual_shown and self.current is None))
            req_session = req.get("session")
            if is_auto and self.tabs_of(p):
                # 10.43 / 10.45: a session-start auto request while this project already has a tab open — poll the log
                # once, switch an idle/finished tab or open a second tab for the new session, and focus it.
                for t in self.tabs_of(p):
                    if t.ov is not None:
                        try:
                            t.ov._feed()
                        except Exception:  # noqa: BLE001
                            pass
                if req_session:
                    if req_session in self.dismissed_sessions.get(p.key(), set()):
                        return
                    self.open_tab(p, focus=(focus or select_only), session=req_session, raise_window=raise_win)
                    return
                opened = self._check_concurrent_sessions(focus_new=focus, only_project=p, include_fresh=True)
                if opened:
                    return
            self.open_tab(p, focus=(focus or select_only), new_tab=bool(req.get("new_tab")), session=req_session,
                          restore=is_restore, clear_dismissed=(not is_restore and not is_auto),
                          raise_window=raise_win)

    def _reconcile_project_sessions(self, project, focus_new=False, include_fresh=False, open_live=False):
        """10.45: reconcile open tabs of `project` against its live (running + waiting) sessions:
        - clear stale pins whose session left the log (rotation/clear) and duplicate pins
        - switch unpinned or auto-pinned finished/idle tabs to unclaimed live sessions (running before waiting)
        - open a new tab for any remaining live session when `open_live` or `self.auto_open` is True
        - separate remaining duplicate unpinned tabs onto distinct recent sessions."""
        tabs = self.tabs_of(project)
        if not tabs:
            return []
        ov = next((t.ov for t in tabs if t.ov is not None), None)
        if ov is None or not hasattr(ov.feed, "active_sessions"):
            return []
        now = ov.now()
        feeds = getattr(ov.feed, "feeds", None) or {}
        live = [sid for sid, _f in ov.feed.active_sessions(now)]
        if include_fresh:
            for sid, f in feeds.items():
                if sid and sid not in live and now - (f.last or 0.0) <= 60.0:
                    live.append(sid)
        live_set = set(live)
        key = project.key()
        dismissed = self.dismissed_sessions.get(key)
        if dismissed:
            dismissed.intersection_update(live_set)
        changed = False
        now_wall = time.time()
        # 1) Clear stale pins whose session is no longer in this activity log (restored from a previous run
        # after log rotation/clear, or a session with no lines after 30s — never a freshly started session).
        if feeds:
            for t in tabs:
                if t.session and t.session not in feeds and (now_wall - t.pinned_at > 30.0):
                    t.session = None
                    t.manual_pin = False
                    t.pinned_at = 0.0
                    if t.ov is not None:
                        t.ov.pin_session(None)
                    changed = True
        # 2) Deduplicate two auto-pinned tabs locked to the exact same session
        seen_pins = set()
        for t in tabs:
            if t.session:
                if t.session in seen_pins and not t.manual_pin:
                    t.session = None
                    t.pinned_at = 0.0
                    if t.ov is not None:
                        t.ov.pin_session(None)
                    changed = True
                else:
                    seen_pins.add(t.session)
        opened = []
        claimed = set(t.session for t in tabs if t.session)
        unclaimed = [s for s in live if s not in claimed and (open_live or not dismissed or s not in dismissed)]
        # A single unpinned tab with <= 1 live session already follows Board.front() cleanly in Auto mode
        need_assign = bool(unclaimed) and not (len(tabs) == 1 and tabs[0].session is None and len(live) <= 1)
        if need_assign:
            for sid in unclaimed:
                target = next((t for t in tabs if t.session is None), None)
                if target is None:
                    # 10.45: reuse an auto-pinned tab whose session has finished/stopped
                    target = next((t for t in tabs if self._is_tab_reusable(t, feeds, live_set, now, now_wall)), None)
                if target is not None:
                    target.session = sid
                    target.manual_pin = False
                    target.pinned_at = now_wall
                    claimed.add(sid)
                    if target.ov is not None:
                        target.ov.pin_session(sid)
                    changed = True
                elif open_live or self.auto_open:
                    nt = self.open_tab(project, focus=focus_new, new_tab=True, session=sid)
                    if nt is not None:
                        claimed.add(sid)
                        tabs.append(nt)
                        opened.append(nt)
        # 3) Separate any remaining unpinned tabs when 2+ tabs exist for this project
        tabs = self.tabs_of(project)
        if len(tabs) >= 2 and any(t.session is None for t in tabs):
            claimed = set(t.session for t in tabs if t.session)
            pool = [s for s in live if s not in claimed]
            pool += sorted((sid for sid in feeds if sid and sid not in claimed and sid not in live_set),
                           key=lambda k: (-(feeds[k].last or 0.0), k))
            for t in tabs:
                if t.session is None and pool:
                    pick = pool.pop(0)
                    t.session = pick
                    t.manual_pin = False
                    t.pinned_at = now_wall
                    claimed.add(pick)
                    if t.ov is not None:
                        t.ov.pin_session(pick)
                    changed = True
        if changed:
            self._remember_tabs()
            self.titles_dirty = True
            self._layout()
        return opened

    def _check_concurrent_sessions(self, focus_new=False, only_project=None, include_fresh=False):
        """10.43 / 10.45: keep open project tabs synced with live sessions (switch finished tabs to new running
        sessions, separate duplicate unpinned tabs, and auto-open extra tabs when auto_open is on)."""
        by_proj = {}
        for t in self.tabs:
            by_proj.setdefault(t.project.key(), t.project)
        opened = []
        only_key = only_project.key() if only_project is not None else None
        for key, proj in list(by_proj.items()):
            if only_key is not None and key != only_key:
                continue
            opened.extend(self._reconcile_project_sessions(proj, focus_new=focus_new, include_fresh=include_fresh,
                                                           open_live=False))
        return opened

    def _statuses(self):
        self._check_concurrent_sessions(focus_new=False)
        changed, names_changed = False, False
        best, best_tab, best_v = -1, None, {}
        any_unshown_waiting = False
        for t in self.tabs:
            state, v = t.status()
            if state != t.state:
                t.state, changed = state, True
            if t.waiting:
                any_unshown_waiting = True
            dname = t.display_name()
            if dname != t._drawn_name:
                t._drawn_name, names_changed = dname, True
            if URGENCY.get(state, 0) > best:
                best, best_tab, best_v = URGENCY.get(state, 0), t, v
        if names_changed:
            self._layout()
        elif changed:
            self.draw_strip()
        if changed or names_changed or self.titles_dirty:
            self.titles_dirty = False
            title = "UE AgentKit"
            if self.current is not None:
                _s, v = self.current.status()
                shown_name = self.current.display_name()
                one, two, _st = self.ovmod.status_lines(shown_name, v)
                title = "%s - %s" % (one, two) if two else one
                title = "UE AgentKit: %s" % title if not one.startswith(shown_name) else title
            try:
                if self.root.title() != title:
                    self.root.title(title)
            except self.tk.TclError:
                pass
        if self.button is not None:
            name = best_tab.display_name() if best_tab else "UE AgentKit"
            plan = getattr(best_tab.ov.feed, "plan", None) if best_tab and best_tab.ov else None
            v = best_v if best_tab else {"kind": "idle"}
            self.button.round(name, v, bool(any_unshown_waiting), plan or [])

    def quit(self):
        if self.closing:
            return
        self.closing = True
        try:
            if self.maximized and self.normal_geo:      # 9.3: its size before maximizing, and that it was
                self.settings["geometry"] = "%dx%d+%d+%d" % self.normal_geo
            elif self.root.state() == "normal" and not self.is_minimized():
                self.settings["geometry"] = "%dx%d+%d+%d" % (self.root.winfo_width(), self.full_h if (
                    self.shrunk and self.full_h) else self.root.winfo_height(), self.root.winfo_x(),
                    self.root.winfo_y())
        except self.tk.TclError:
            pass
        # 9.4: whatever goes wrong on the way out, the window goes (it stayed, and could not be closed any more)
        for step in (self._save_at_quit, lambda: [t.close() for t in list(self.tabs)],
                     lambda: self.hub is not None and self.hub.stop(),
                     lambda: self.setup_run is not None and self.setup_run.stop(),
                     lambda: self.output_run is not None and self.output_run.stop(),
                     lambda: self.button is not None and self.button.destroy()):
            try:
                step()
            except Exception:  # noqa: BLE001
                log_exception("app: closing")
        try:
            self.root.destroy()
        except self.tk.TclError:
            pass

    def _save_at_quit(self):
        self.settings["maximized"] = bool(self.maximized)
        self.settings["open"] = [t.project.dir for t in self.tabs]
        self.settings["open_tabs"] = [{"dir": t.project.dir, "session": t.session} for t in self.tabs]
        self.settings["active_tab"] = (self.tabs.index(self.current)
                                       if (self.current is not None and self.current in self.tabs) else "home")
        self.settings.pop("snap", None)         # 9.1: no snapping any more
        projects.save_settings(self.home, self.settings)


class ProjectList(object):
    """9.2, the owner: "make the home screen more aesthetically pleasing, right now the scroll and project window are
    contrasting the rest of the apps design". Windows' own list and scroll bar were white and grey on the dark page;
    now the projects are cards drawn in the window's colours: a card per project with its status dot, its name, what
    AgentKit says about it (in that colour), its engine and its folder; the card under the pointer lighter, the picked
    one lit with the window's accent at its left (the overlay's picked rows), and a thin scroll bar of the window's
    colours (gui.ThinBar) that shows only when the cards do not fit. A click picks, a double-click (or Enter) opens
    the overlay, the arrow keys move."""

    def __init__(self, app, parent, on_pick, on_open, on_reorder=None):
        tk, k = app.tk, app.k
        self.app, self.tk, self.k, self.ov = app, tk, k, app.ovmod
        self.on_pick, self.on_open, self.on_reorder = on_pick, on_open, on_reorder
        self.items, self.sel, self.hot, self.empty = [], None, None, ""
        self.drag = None            # (src_index, start_y, moved, drop_slot)
        self.f_name = app.tkfont.Font(root=app.root, font=(app.fam, 11, "bold"))
        self.f_small = app.tkfont.Font(root=app.root, font=(app.fam, 9))
        self.frame = tk.Frame(parent, bg=BG)
        self.canvas = tk.Canvas(self.frame, bg=BG, highlightthickness=0, bd=0, takefocus=1)
        self.bar = gui.ThinBar(tk, self.frame, self.canvas.yview, BG, k)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.bar.pack(side="right", fill="y", padx=(int(4 * k), 0))
        self.canvas.pack(side="left", fill="both", expand=True)
        c = self.canvas
        c.bind("<Configure>", lambda e: self.draw())
        c.bind("<Motion>", self._motion)
        c.bind("<Leave>", lambda e: self._set_hot(None))
        c.bind("<ButtonPress-1>", self._click)
        c.bind("<B1-Motion>", self._drag_move)
        c.bind("<ButtonRelease-1>", self._drag_release)
        c.bind("<Double-Button-1>", self._double)
        c.bind("<MouseWheel>", lambda e: self._wheel(-1 if e.delta > 0 else 1))
        c.bind("<Button-4>", lambda e: self._wheel(-1))
        c.bind("<Button-5>", lambda e: self._wheel(1))
        c.bind("<Up>", lambda e: self.move(-1))
        c.bind("<Down>", lambda e: self.move(1))
        c.bind("<Return>", lambda e: self._open_key())

    def _open_key(self):
        if not self.canvas.winfo_ismapped() or self.app.page is not self.app.home_page:
            return
        self.on_open()
        return "break"

    def row_h(self):
        return int(round(56 * self.k))

    def step(self):
        """A card and the gap below it."""
        return self.row_h() + int(round(8 * self.k))

    def fill(self, items, pick, empty=""):
        """items: [(project, its AgentKit kind, its words)]; pick: the place of the card to light (None: none)."""
        self.items, self.sel, self.hot, self.empty, self.drag = list(items), pick, None, empty, None
        self.draw()
        if pick is not None:
            self.see(pick)

    def index_at(self, y):
        """The card at the canvas's point y (in the canvas's own pixels), or None (a gap, below the last)."""
        y = self.canvas.canvasy(y)
        i = int(y // self.step())
        if 0 <= i < len(self.items) and y - i * self.step() <= self.row_h():
            return i
        return None

    def drop_slot_at(self, y):
        """Insertion slot 0..len(self.items) for a vertical canvas coordinate y."""
        if not self.items:
            return 0
        cy = self.canvas.canvasy(y)
        slot = int((cy + self.row_h() * 0.5) // self.step())
        return max(0, min(len(self.items), slot))

    def see(self, i):
        c = self.canvas
        total = float(max(1, len(self.items) * self.step()))
        h = max(1, c.winfo_height())
        y0, y1, first = i * self.step(), i * self.step() + self.row_h(), c.canvasy(0)
        if y0 < first:
            c.yview_moveto(y0 / total)
        elif y1 > first + h:
            c.yview_moveto(max(0.0, (y1 - h + 2) / total))

    def move(self, d):
        if not self.canvas.winfo_ismapped() or self.app.page is not self.app.home_page:
            return
        if not self.items:
            return
        i = 0 if self.sel is None else max(0, min(len(self.items) - 1, self.sel + d))
        self.pick(i)
        return "break"

    def pick(self, i):
        self.sel = i
        self.draw()
        if i is not None:
            self.see(i)
        self.on_pick(i)

    def _click(self, e):
        try:
            self.canvas.focus_set()
        except self.tk.TclError:
            pass
        i = self.index_at(e.y)
        if i is not None:
            if i != self.sel:
                self.pick(i)
            if self.on_reorder is not None and len(self.items) > 1:
                self.drag = [i, e.y, False, i]
        else:
            self.drag = None

    def _drag_move(self, e):
        d = self.drag
        if d is None:
            return
        src, y0, moved, _slot = d
        if not moved and abs(e.y - y0) < int(8 * self.k):
            return
        d[2] = True
        h = max(1, self.canvas.winfo_height())
        if self.bar.needed():
            if e.y < 18 * self.k:
                self.canvas.yview_scroll(-1, "units")
            elif e.y > h - 18 * self.k:
                self.canvas.yview_scroll(1, "units")
        slot = self.drop_slot_at(e.y)
        if slot != d[3] or not moved:
            d[3] = slot
            try:
                self.canvas.configure(cursor="fleur")
            except self.tk.TclError:
                pass
            self.draw()

    def _drag_release(self, e):
        d, self.drag = self.drag, None
        if d is None:
            return
        src, _y0, moved, slot = d
        try:
            self.canvas.configure(cursor="hand2" if self.index_at(e.y) is not None else "")
        except self.tk.TclError:
            pass
        if moved and self.on_reorder is not None and slot not in (src, src + 1):
            self.on_reorder(src, slot)
        elif moved:
            self.draw()

    def _double(self, e):
        self.drag = None
        if self.index_at(e.y) is not None:
            self.on_open()

    def _wheel(self, d):
        if self.bar.needed():
            self.canvas.yview_scroll(d, "units")
        return "break"

    def _motion(self, e):
        if self.drag and self.drag[2]:
            return
        self._set_hot(self.index_at(e.y))

    def _set_hot(self, i):
        if i != self.hot:
            self.hot = i
            try:
                self.canvas.configure(cursor="hand2" if i is not None else "")
            except self.tk.TclError:
                pass
            self.draw()

    @staticmethod
    def elide(font, text, room, left=False):
        """`text` cut to `room` pixels with "..." at its end (left: at its start, for a folder: its end matters)."""
        if font.measure(text) <= room:
            return text
        while text and font.measure(("\u2026" + text) if left else (text + "\u2026")) > room:
            text = text[1:] if left else text[:-1]
        return (("\u2026" + text) if left else (text + "\u2026")) if text else ""

    def draw(self):
        c, k, ov = self.canvas, self.k, self.ov
        try:
            c.delete("all")
            w, h = max(1, c.winfo_width()), max(1, c.winfo_height())
        except self.tk.TclError:
            return
        row, step = self.row_h(), self.step()
        c.configure(yscrollincrement=max(1, step // 2))
        c.configure(scrollregion=(0, 0, w, max(h, len(self.items) * step - (step - row))))
        if not self.items:
            if self.empty:
                c.create_text(w / 2.0, max(40 * k, h * 0.35), text=self.empty, fill=DIM, font=self.f_small,
                              width=max(120, w - 80 * k), justify="center")
            return
        colors = {"dim": FAINT, "amber": AMBER, "green": GREEN}
        right = w - 16 * k
        dragging = self.drag if (self.drag and self.drag[2]) else None
        for i, (p, kind, words) in enumerate(self.items):
            y0 = i * step
            y1, mid = y0 + row, y0 + row / 2.0
            picked, hot = i == self.sel, i == self.hot
            is_src = dragging is not None and i == dragging[0]
            fill = ov.mix(ov.CARD, BG, 0.35) if is_src else (
                ov.CARD_HI if picked else (ov.mix(ov.CARD, ov.CARD_HI, 0.7) if hot else ov.CARD))
            outline = ov.ACCENT if is_src else (ov.mix(LINE, TEXT, 0.12) if picked else LINE)
            ov.rrect(c, 0.5, y0 + 0.5, w - 1.5, y1 - 0.5, 8 * k, fill=fill, outline=outline)
            if picked:          # the overlay's mark of a picked row: the accent at its left
                c.create_line(5 * k, y0 + 13 * k, 5 * k, y1 - 13 * k, fill=ov.ACCENT, width=max(2, 3 * k),
                              capstyle="round")
            col = colors.get(KIND_COLORS.get(kind, "dim"), FAINT)
            r = 4.5 * k
            cx, cy = 20 * k, mid - 9 * k
            c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=col, outline="")
            # the engine at the right of the first line, as a small tag
            engine = ("UE %s" % p.engine) if p.engine and p.engine != "source build" else (
                "Source build" if p.engine else "")
            tag_w = 0
            if engine:
                tw = self.f_small.measure(engine)
                tag_w = tw + 14 * k
                ov.rrect(c, right - tag_w, cy - 9 * k, right, cy + 9 * k, 6 * k, fill=ov.mix(fill, BG, 0.35),
                         outline=LINE)
                c.create_text(right - tag_w / 2.0, cy, text=engine, fill=DIM, font=self.f_small)
            x = 34 * k
            c.create_text(x, cy, anchor="w", fill=TEXT, font=self.f_name,
                          text=self.elide(self.f_name, p.name, right - tag_w - 12 * k - x))
            # the second line: what AgentKit says (in its colour), the folder at the right (its end shown)
            ly = mid + 11 * k
            said = self.elide(self.f_small, words, (right - x) * 0.55)
            c.create_text(x, ly, anchor="w", fill=col if kind != "none" else DIM, font=self.f_small, text=said)
            room = right - x - self.f_small.measure(said) - 18 * k
            if room > 40 * k:
                c.create_text(right, ly, anchor="e", fill=FAINT, font=self.f_small,
                              text=self.elide(self.f_small, p.dir, room, left=True))
        if dragging is not None:
            slot = dragging[3]
            iy = max(2 * k, slot * step - int(round(4 * k)))
            c.create_line(8 * k, iy, w - 8 * k, iy, fill=ov.ACCENT, width=max(2, 2.5 * k), capstyle="round")
            dr = 3.2 * k
            c.create_oval(8 * k - dr, iy - dr, 8 * k + dr, iy + dr, fill=ov.ACCENT, outline="")
            c.create_oval(w - 8 * k - dr, iy - dr, w - 8 * k + dr, iy + dr, fill=ov.ACCENT, outline="")


class Hints(object):
    """9.2, the owner: "add back in the "new user hints mode"". 7.91's "New user help" (the overlay's HELP: what each
    part shows and why it is there) for the app's own parts too: the house icon, the tabs, the corner's menu, the list
    of projects and the buttons beside it (APP_HELP). On at first; "New user help" in the corner's menu switches it off
    for the whole window, every project tab with it (App.set_help). The overlay's own tooltip: after the pointer rests
    a moment, beside it, in the window's colours."""

    def __init__(self, app):
        self.app = app
        self.win, self.job, self.want, self.at = None, None, None, (0, 0)

    def add(self, widget, what):
        """what: a key of APP_HELP, or a function (event) -> a key or None (a canvas whose parts differ)."""
        widget.bind("<Enter>", lambda e: self.point(e, what), add="+")
        widget.bind("<Motion>", lambda e: self.point(e, what), add="+")
        widget.bind("<Leave>", lambda e: self.hide(), add="+")
        widget.bind("<ButtonPress>", lambda e: self.hide(), add="+")

    def point(self, e, what):
        try:
            key = what(e) if callable(what) else what
        except Exception:  # noqa: BLE001
            key = None
        if not self.app.help_on or not APP_HELP.get(key):
            key = None
        self.at = (e.x_root, e.y_root)
        if key == self.want:
            return
        self.hide()
        if key:
            self.want = key
            self.job = self.app.root.after(int(self.app.ovmod.TIP_DELAY * 1000), self.show)

    def show(self):
        self.job = None
        app, tk = self.app, self.app.tk
        key = self.want
        if not key or self.win is not None or not app.help_on:
            return
        try:
            px, py = app.root.winfo_pointerxy()
            if abs(px - self.at[0]) > 3 or abs(py - self.at[1]) > 3:
                self.want = None
                return
            k = max(0.9, min(1.6, app.k))
            win = tk.Toplevel(app.root)
            win.withdraw()
            win.overrideredirect(True)
            win.configure(bg=LINE)
            label = tk.Label(win, text=APP_HELP[key], justify="left", anchor="w", bg=app.ovmod.CARD_HI, fg=TEXT,
                             bd=0, font=(app.fam, 10), padx=int(9 * k), pady=int(5 * k), wraplength=int(400 * k))
            label.pack(padx=1, pady=1)
            w, h = label.winfo_reqwidth() + 2, label.winfo_reqheight() + 2
            sw, sh = app.root.winfo_screenwidth(), app.root.winfo_screenheight()
            x, y = max(0, min(px + 14, sw - w - 2)), py + 18
            if y + h > sh - 2:
                y = max(0, py - h - 10)
            win.geometry("+%d+%d" % (x, y))
            try:
                win.attributes("-topmost", True)
            except tk.TclError:
                pass
            win.deiconify()
            win.lift()
            self.win = win
        except Exception:  # noqa: BLE001 - a hint is never worth the window
            self.hide()

    def hide(self):
        job, self.job = self.job, None
        win, self.win = self.win, None
        self.want = None
        try:
            if job is not None:
                self.app.root.after_cancel(job)
            if win is not None:
                win.destroy()
        except Exception:  # noqa: BLE001
            pass


class ButtonHost(object):
    """What overlay.TaskbarButton asks of its window, for the app's: its Windows window, and whether it needs a style
    change for its button (`minimized` true skips ButtonWin32.ensure: a window with the system's frame has its
    taskbar button already, and so has one minimized with a frame for the time it is away; 9.3: a window without a
    frame gets it as the overlay's own window does). pinnable: the installed app (its shortcuts carry the window's
    id: stamp_shortcuts)."""

    @property
    def minimized(self):
        return not self.app.frameless or self.app.framed_min

    def __init__(self, app):
        self.app = app
        self.pinnable = bool(getattr(app, "installed", False))

    def button_hwnd(self):
        return self.app.button_hwnd()

    def reshow(self):
        self.app.reshow()


# -- setup and `uak` as programs of their own ---------------------------------------------------------------------------
class PipeReply(object):
    """What the setup window's question puts its answer into: one JSON line to setup's input."""

    def __init__(self, proc):
        self.proc = proc

    def put(self, answer):
        import json
        doc = {"cancel": True} if answer is gui.CANCEL else {"answer": answer}
        try:
            self.proc.stdin.write(json.dumps(doc) + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            pass


class SetupRun(object):
    """Setup for one project (gui.run_pipe), shown with the setup window's own page (gui.SetupWindow) on the home tab."""

    def __init__(self, app, project, page, inner, title, cmd):
        self.app, self.project, self.page, self.cmd = app, project, page, cmd
        self.proc = None
        self.win = gui.SetupWindow(app.tk, app.root, "%s: %s" % (title, project.name), parent=inner,
                                   on_close=self._closed, close_words="Back to projects")
        self.win.shown = lambda: app.page is page       # 9.4: Enter answers only a question that is on the screen
        self.win.opener = open_path

    def start(self):
        import json
        kw = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL,
              "cwd": self.project.dir, "bufsize": 1, "universal_newlines": True, "encoding": "utf-8",
              "errors": "replace"}
        if os.name == "nt":
            kw["creationflags"] = NO_WINDOW
        try:
            self.proc = subprocess.Popen(self.cmd, **kw)
        except OSError as exc:
            self.win.out.put(("line", "Setup could not start: %s" % exc))
            self.win.out.put(("done", 1))
            self.app.root.after(40, self.win.pump)
            return
        out, reply = self.win.out, PipeReply(self.proc)

        def read():
            done = False
            for line in self.proc.stdout:
                line = line.rstrip("\n")
                try:
                    doc = json.loads(line)
                except ValueError:
                    doc = {"t": "line", "text": line}
                if not isinstance(doc, dict):
                    continue
                if doc.get("t") == "line":
                    out.put(("line", str(doc.get("text", ""))))
                elif doc.get("t") == "ask":
                    out.put(("ask", doc.get("kind"), doc.get("question", ""), doc.get("kw") or {}, reply))
                elif doc.get("t") == "done":
                    done = True
                    out.put(("done", int(doc.get("code") or 0)))
            code = self.proc.wait()
            if not done:
                out.put(("line", "Setup ended without saying why (exit code %s)." % code))
                out.put(("done", code or 1))

        threading.Thread(target=read, daemon=True).start()
        self.app.root.after(40, self.win.pump)

    def _closed(self, code):
        self.win.stopped = True
        self.stop()
        self.app.setup_done(self, code)

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.stdin.write('{"cancel": true}\n')
                self.proc.stdin.flush()
            except (OSError, ValueError):
                pass


class RulesPage(object):
    """10.2: the Project rules page of one project. The owner: "a way to set per project what directories it can
    never touch, or specific actions it can never do", "the option to turn on or off ALL hooks, with a brief
    description of what they enforce, and a warning if they are ones that should probably be kept on. take the name
    of the hook from its file name". Top: the owner's four lists (AgentKit/custom/hooks.json), each with its entries,
    a Remove button per entry and a line to add one. Below: one switch per stock rule (AgentKit/custom/hooks/<name>.json;
    the name shown is the file's name). Every click writes the file at once; the hooks read it at their next call.
    10.3 (the review of 10.2): every click is also made in the app's own ACCEPTED COPY of the rules (hookrules.seal_*),
    which the hook holds against the files: what changed the files without the owner shows at the top, with Accept
    and Undo. The page says when no hook runs in the project, a failed save is said in full under the title, and
    "All off..." changes all files or none."""

    def __init__(self, app, project, page, inner):
        tk, k = app.tk, app.k
        self.app, self.project, self.page = app, project, page
        self.entries, self.notes, self.wraps, self.said = {}, {}, [], ""
        head = tk.Frame(inner, bg=PANEL)
        head.pack(fill="x")
        tk.Label(head, text="Project rules: %s" % project.name, bg=PANEL, fg=TEXT, font=app.f_title,
                 anchor="w").pack(fill="x", padx=int(16 * k), pady=(int(10 * k), 0))
        # 10.3: the last save's words on a line of their own that wraps (they were cut off at the title's right)
        self.state = tk.Label(head, text=" ", bg=PANEL, fg=DIM, font=app.f, anchor="w", justify="left")
        self.state.pack(fill="x", padx=int(16 * k), pady=(int(2 * k), int(8 * k)))
        self.head_wraps = [(self.state, 40)]
        row = tk.Frame(inner, bg=BG)
        row.pack(side="bottom", fill="x", padx=int(16 * k), pady=(int(6 * k), int(12 * k)))
        app.make_button(row, "Back to projects", lambda: app.rules_done(self), primary=True).pack(side="right")
        b_folder = app.make_button(row, "Open the rules folder", self.open_folder)
        b_folder.pack(side="left")
        box = tk.Frame(inner, bg=BG)
        box.pack(fill="both", expand=True, padx=(int(16 * k), int(8 * k)), pady=(int(8 * k), 0))
        self.canvas = tk.Canvas(box, bg=BG, highlightthickness=0, bd=0)
        self.bar = gui.ThinBar(tk, box, self.canvas.yview, BG, k)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=BG)
        self.body_id = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._width)
        # the first look at a project's rules keeps them as the accepted copy (what the owner sees is what is kept)
        try:
            self.first_seal = hookrules.seal_missing(project.dir, app.home)
        except Exception:  # noqa: BLE001
            self.first_seal = False
            log_exception("rules: the accepted copy")
        self.fill()

    # -- the page's parts ---------------------------------------------------------------------------------------------
    def _width(self, e=None):
        try:
            w = max(260, self.canvas.winfo_width())
            self.canvas.itemconfigure(self.body_id, width=w)
        except self.app.tk.TclError:
            return
        alive = []
        for label, margin in self.wraps:
            try:
                if label.winfo_exists():
                    label.configure(wraplength=max(200, w - int(margin * self.app.k)))
                    alive.append((label, margin))
            except self.app.tk.TclError:
                pass
        self.wraps = alive
        for label, margin in self.head_wraps:
            try:
                if label.winfo_exists():
                    label.configure(wraplength=max(200, w - int(margin * self.app.k)))
            except self.app.tk.TclError:
                pass

    def _wheel(self, widget):
        """The mouse wheel scrolls the page from anywhere on it."""
        def roll(d):
            if self.bar.first > 0.0 or self.bar.last < 1.0:
                self.canvas.yview_scroll(d, "units")
            return "break"
        for w in [widget] + list(widget.winfo_children()):
            if w is not widget:
                self._wheel(w)
        widget.bind("<MouseWheel>", lambda e: roll(-1 if e.delta > 0 else 1))
        widget.bind("<Button-4>", lambda e: roll(-1))
        widget.bind("<Button-5>", lambda e: roll(1))

    def words(self, parent, text, color=DIM, font=None, margin=60, pady=(0, 0), padx=0):
        label = self.app.tk.Label(parent, text=text, bg=parent.cget("bg"), fg=color, font=font or self.app.f,
                                  anchor="w", justify="left")
        label.pack(fill="x", pady=pady, padx=padx)
        self.wraps.append((label, margin))
        return label

    def say(self, text, color=DIM):
        self.said = text
        try:
            self.state.configure(text=text or " ", fg=color)
        except self.app.tk.TclError:
            pass

    def open_folder(self):
        folder = hookrules.rules_dir(self.project.dir)
        self.app._open(folder if os.path.isdir(folder) else os.path.join(self.project.dir, "AgentKit", "custom"))

    def _enforced_words(self, state):
        """(the line under the title's intro that says where the rules hold, its colour)."""
        if not state["known"]:
            return "", DIM
        if not state["wanted"]:
            return ("! NOT ENFORCED: the hooks are switched off in this project, so nothing on this page is in "
                    "force. To switch them on: Back to projects, More, Run setup again, and answer yes to the "
                    "hooks."), AMBER
        if not state["hooked"]:
            return ("! NOT ENFORCED: none of this project's agents (%s) runs AgentKit's hooks, so nothing on this "
                    "page is in force. The hooks exist for Claude Code, Cursor, Gemini CLI, GitHub Copilot, "
                    "Antigravity, Codex, Qwen Code, Factory Droid and Goose." % (
                        ", ".join(state["unhooked"]) or "none set up")), AMBER
        text = "They hold in: %s." % ", ".join(state["hooked"])
        if state["unhooked"]:
            return text + " ! NOT in: %s (no hooks: these agents only read the written rules)." % ", ".join(
                state["unhooked"]), AMBER
        return text, DIM

    def _make_entry_row(self, parent, key, entry):
        """Build one custom-list entry row inside `parent` and return its frame."""
        app, tk, k = self.app, self.app.tk, self.app.k
        row_box = tk.Frame(parent, bg=PANEL)
        row_box.pack(fill="x", pady=(int(2 * k), 0))
        line = tk.Frame(row_box, bg=PANEL)
        line.pack(fill="x")
        b = app.make_button(line, "Remove", lambda key=key, entry=entry: self.remove(key, entry))
        b.configure(padx=int(8 * k), pady=int(2 * k))
        b.pack(side="right")
        tk.Label(line, text=entry, bg=PANEL, fg=TEXT, font=app.f, anchor="w").pack(side="left", fill="x",
                                                                                   expand=True)
        try:
            nothing = hookrules.names_nothing(self.project.dir, key, entry)
        except Exception:  # noqa: BLE001
            nothing = False
        if nothing:     # 10.3: an entry that fits nothing was "Saved" and protected nothing
            self.words(row_box, "! Nothing in the project has this name now, so this protects nothing yet. A "
                                "path is written from the project folder (Content/Core).", AMBER, app.f_small,
                       margin=120)
        return row_box

    def _summary_text(self):
        off = [r for r in (self.switches or []) if not r["on"]]
        return ("Each check has a switch. Its name is the name of its file in AgentKit/custom/hooks/. Off "
                "means: the hook no longer stops or asks. The written rules the agents read stay the same, "
                "so an agent may still ask you in the chat. "
                + ("All %d are on." % len(self.switches) if not off else
                   "%d of %d are off." % (len(off), len(self.switches))))

    def _refresh_switch_summary(self):
        """Update the switch summary count and dynamic '! Off, but should stay on:' warning in place."""
        k = self.app.k
        if getattr(self, "summary_label", None) is None:
            return
        try:
            self.summary_label.configure(text=self._summary_text())
            risky = [r for r in (self.switches or []) if not r["on"] and r["keep_on"]]
            if risky:
                self.risky_label.configure(text="! Off, but should stay on: %s." % ", ".join(r["name"] for r in risky))
                if not self.risky_label.winfo_manager():
                    self.risky_label.pack(fill="x", pady=(0, int(2 * k)), after=self.summary_label)
            else:
                self.risky_label.configure(text="")
                if self.risky_label.winfo_manager():
                    self.risky_label.pack_forget()
        except self.app.tk.TclError:
            pass

    def fill(self, clear_entry=None):
        """Build the page from the files, preserving unsaved drafts, focused input, cursor index, and scroll offset."""
        app, tk, k = self.app, self.app.tk, self.app.k
        try:
            top = self.canvas.yview()[0]
        except tk.TclError:
            top = 0.0
        drafts, focus_key, focus_idx = {}, None, None
        try:
            focused = app.root.focus_get()
        except tk.TclError:
            focused = None
        for key, field in list(getattr(self, "entries", {}).items()):
            if key == clear_entry:
                continue
            try:
                if field.winfo_exists():
                    val = field.get()
                    if val:
                        drafts[key] = val
                    if focused is field:
                        focus_key = key
                        focus_idx = field.index("insert")
            except tk.TclError:
                pass
        for w in self.body.winfo_children():
            w.destroy()
        self.wraps, self.entries, self.notes = [], {}, {}
        self.list_hosts, self.list_row_frames, self.row_widgets = {}, {}, {}
        self.summary_label = self.risky_label = self.spawn_desc_label = None
        self.switches = hookrules.read_switches(self.project.dir)
        self.lists, self.lists_problem = hookrules.read_custom(self.project.dir)
        self.lists_warnings = hookrules.read_custom_problems(self.project.dir) if not self.lists_problem else []
        body = self.body
        if self.switches is None:
            old = self.project.status()[0] in ("older",)
            self.words(body, "This project has no rule files yet (AgentKit/custom/hooks is not there), so its hooks "
                             "read no project rules." if not old else
                             "This project was set up by an AgentKit older than 10.2, so its hooks do not read "
                             "project rules yet.", AMBER, app.f_bold, pady=(int(6 * k), int(4 * k)))
            self.words(body, ("Go back, pick the project and click \"Update AgentKit to %s\". Then open this page "
                              "again." % VERSION) if old else
                       "Go back, pick the project, click More, then \"Run setup again\": setup makes the files. "
                       "Then open this page again.")
            self._wheel(self.canvas)
            self._width()
            return
        try:
            self.hooks = hookrules.hooks_state(self.project.dir)
        except Exception:  # noqa: BLE001
            self.hooks = {"wanted": True, "hooked": [], "unhooked": [], "known": False}
        where, color = self._enforced_words(self.hooks)
        self.words(body, "What agents may and may not do in this project. A change here counts from an agent's "
                         "next step. Agents cannot change these rules themselves.", pady=(0, int(4 * k)))
        if where:
            self.words(body, where, color, app.f_bold if color == AMBER else None, pady=(0, int(10 * k)))
        if self.project.status()[0] == "older":
            # an older kit's hook does not know everything this page says (10.2 does not hold the accepted copy)
            self.words(body, "! This project is still on AgentKit %s. Update it to %s (Back to projects, then "
                             "\"Update AgentKit to %s\") so that its hooks hold these rules the way this page "
                             "says." % (self.project.kit_version, VERSION, VERSION), AMBER, app.f_bold,
                       pady=(0, int(10 * k)))
        # 10.3: what the files say that the owner did not set here
        try:
            self.changes = hookrules.diff(self.project.dir, app.home)
        except Exception:  # noqa: BLE001
            self.changes = []
        if self.changes:
            card = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=AMBER, highlightcolor=AMBER)
            card.pack(fill="x", pady=(0, int(10 * k)))
            pad = tk.Frame(card, bg=PANEL)
            pad.pack(fill="x", padx=int(12 * k), pady=int(10 * k))
            self.words(pad, "! These rules were changed outside this page", AMBER, app.f_bold)
            self.words(pad, "Not by you here: by hand in the files, by a command, or by a change of branch. "
                            "Nothing became looser by it: what would make the rules looser waits for you.", DIM,
                       pady=(0, int(4 * k)))
            for text, kind in self.changes[:20]:
                self.words(pad, "- " + text, TEXT if kind == "looser" else DIM)
            if len(self.changes) > 20:
                self.words(pad, "- and %d more." % (len(self.changes) - 20), DIM)
            line = tk.Frame(pad, bg=PANEL)
            line.pack(fill="x", pady=(int(8 * k), 0))
            b = app.make_button(line, "Undo these changes", self.undo, primary=True)
            b.configure(padx=int(12 * k), pady=int(3 * k))
            b.pack(side="left")
            b = app.make_button(line, "Accept them", self.accept)
            b.configure(padx=int(12 * k), pady=int(3 * k))
            b.pack(side="left", padx=(int(8 * k), 0))
        # 10.46: separate from delegation: spawning extra (ad-hoc) agents (never / ask / always)
        self.spawn_agents = hookrules.read_spawn_agents(self.project.dir)
        card = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=LINE, highlightcolor=LINE)
        card.pack(fill="x", pady=(0, int(12 * k)))
        pad = tk.Frame(card, bg=PANEL)
        pad.pack(fill="x", padx=int(12 * k), pady=int(10 * k))
        self.words(pad, "Spawning extra agents", TEXT, app.f_bold)
        self.words(pad, "Controls whether the Director may create or spawn extra ad-hoc agents beyond the installed "
                        "AgentKit specialists (separate from strict/flexible delegation).", DIM, pady=(0, int(6 * k)))
        btn_row = tk.Frame(pad, bg=PANEL)
        btn_row.pack(fill="x", pady=(0, int(4 * k)))
        self.spawn_buttons = {}
        cur_desc = ""
        for idx, (mode, label, desc) in enumerate(hookrules.SPAWN_AGENT_MODES):
            active = (self.spawn_agents == mode)
            if active:
                cur_desc = desc
            b = app.make_button(btn_row, label, lambda m=mode: self.set_spawn_agents(m), primary=active)
            b.configure(padx=int(10 * k), pady=int(3 * k))
            b.pack(side="left", padx=(0 if idx == 0 else int(8 * k), 0))
            self.spawn_buttons[mode] = b
        self.spawn_desc_label = self.words(pad, cur_desc, DIM, app.f_small, pady=(int(2 * k), 0))
        self.words(body, "Your own rules", TEXT, app.f_big, pady=(0, int(2 * k)))
        if self.lists_problem:
            self.words(body, "! " + self.lists_problem, AMBER, pady=(0, int(6 * k)))
        for warn in self.lists_warnings[:6]:
            self.words(body, "! AgentKit/custom/hooks.json: " + warn, AMBER, app.f_small, pady=(0, int(3 * k)))
        for key, title, what, example in hookrules.LISTS:
            card = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=LINE, highlightcolor=LINE)
            card.pack(fill="x", pady=(int(6 * k), 0))
            pad = tk.Frame(card, bg=PANEL)
            pad.pack(fill="x", padx=int(12 * k), pady=int(10 * k))
            self.words(pad, title, TEXT, app.f_bold)
            self.words(pad, what, DIM, pady=(0, int(4 * k)))
            entries_box = tk.Frame(pad, bg=PANEL)
            entries_box.pack(fill="x")
            row_map = {}
            for entry in self.lists[key]:
                row_map[entry] = self._make_entry_row(entries_box, key, entry)
            empty_lbl = tk.Label(entries_box, text="Nothing yet." if not self.lists[key] else "", bg=PANEL, fg=FAINT,
                                 font=app.f, anchor="w", justify="left")
            if not self.lists[key]:
                empty_lbl.pack(fill="x")
            self.wraps.append((empty_lbl, 60))
            self.list_hosts[key] = (entries_box, empty_lbl, example)
            self.list_row_frames[key] = row_map
            line = tk.Frame(pad, bg=PANEL)
            line.pack(fill="x", pady=(int(6 * k), 0))
            b = app.make_button(line, "Add", lambda key=key: self.add(key))
            b.configure(padx=int(12 * k), pady=int(3 * k))
            b.pack(side="right", padx=(int(8 * k), 0))
            field = tk.Entry(line, bg=BG, fg=TEXT, insertbackground=TEXT, font=app.f, bd=0, highlightthickness=1,
                             highlightbackground=LINE, highlightcolor=ACCENT)
            field.pack(side="left", fill="x", expand=True, ipady=int(4 * k))
            field.bind("<Return>", lambda e, key=key: self.add(key))
            if key in drafts:
                field.insert(0, drafts[key])
            self.entries[key] = field
            self.notes[key] = self.words(pad, "For example: %s" % example, FAINT, app.f_small, pady=(int(3 * k), 0))
        head = tk.Frame(body, bg=BG)
        head.pack(fill="x", pady=(int(18 * k), int(2 * k)))
        tk.Label(head, text="AgentKit's own checks", bg=BG, fg=TEXT, font=app.f_big, anchor="w").pack(side="left")
        b_off = app.make_button(head, "All off...", lambda: self.set_all(False))
        b_off.configure(padx=int(10 * k), pady=int(3 * k))
        b_off.pack(side="right")
        b_on = app.make_button(head, "All on", lambda: self.set_all(True))
        b_on.configure(padx=int(10 * k), pady=int(3 * k))
        b_on.pack(side="right", padx=(0, int(8 * k)))
        self.summary_label = self.words(body, self._summary_text(), DIM, pady=(0, int(2 * k)))
        risky = [r for r in self.switches if not r["on"] and r["keep_on"]]
        self.risky_label = tk.Label(body, text=("! Off, but should stay on: %s." % ", ".join(r["name"] for r in risky))
                                    if risky else "", bg=BG, fg=AMBER, font=app.f, anchor="w", justify="left")
        self.wraps.append((self.risky_label, 60))
        if risky:
            self.risky_label.pack(fill="x", pady=(0, int(2 * k)))
        self.rows = {}
        for r in self.switches:
            card = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=LINE, highlightcolor=LINE)
            card.pack(fill="x", pady=(int(6 * k), 0))
            b = app.make_button(card, "On" if r["on"] else "Off", lambda r=r: self.toggle(r), primary=r["on"])
            b.configure(width=4, padx=int(8 * k), pady=int(4 * k))
            b.pack(side="right", padx=int(12 * k), pady=int(10 * k), anchor="n")
            pad = tk.Frame(card, bg=PANEL)
            pad.pack(side="left", fill="x", expand=True, padx=int(12 * k), pady=int(10 * k))
            name_lbl = self.words(pad, r["name"], TEXT if r["on"] else DIM, app.f_bold, margin=170)
            self.words(pad, r["enforces"], DIM, margin=170)
            if r["problem"]:
                self.words(pad, "! " + r["problem"], AMBER, margin=170)
            keep_lbl = None
            if r["keep_on"] and not r["on"]:
                keep_lbl = self.words(pad, "! This one should stay on. " + r["keep_on"], AMBER, margin=170,
                                      pady=(int(3 * k), 0))
            elif r["keep_on"]:
                keep_lbl = self.words(pad, "Keep this one on. " + r["keep_on"], FAINT, app.f_small, margin=170,
                                      pady=(int(3 * k), 0))
            self.rows[r["id"]] = b
            self.row_widgets[r["id"]] = {"row": r, "btn": b, "name": name_lbl, "keep": keep_lbl}
        self.words(body, "Two things have no switch: agents can never change the rules on this page, and while "
                         "AgentKit/project.json or your own rules file cannot be read every change is put to you. "
                         "The app keeps its own copy of what you set here; a change to the files that was not made "
                         "here cannot make the rules looser until you accept it at the top of this page.", FAINT,
                   app.f_small, pady=(int(10 * k), int(12 * k)))
        self._wheel(self.canvas)
        self._width()
        if focus_key and focus_key in self.entries:
            try:
                self.entries[focus_key].focus_set()
                if focus_idx is not None:
                    self.entries[focus_key].icursor(focus_idx)
            except tk.TclError:
                pass
        self.app.root.after(30, lambda: self._back_to(top))

    def _back_to(self, top):
        try:
            self.canvas.update_idletasks()
            self.canvas.yview_moveto(top)
        except self.app.tk.TclError:
            pass

    def _changes_changed(self):
        try:
            now_changes = hookrules.diff(self.project.dir, self.app.home)
        except Exception:  # noqa: BLE001
            now_changes = []
        return now_changes != getattr(self, "changes", [])

    # -- what the buttons do -------------------------------------------------------------------------------------------
    def _write(self, what, job, seal=None, on_ok=None, clear_entry=None):
        """Do one change: `job` writes the project's file(s), `seal` then makes the same change in the app's own
        accepted copy. What went wrong is said in full under the title (10.3: it stood cut off at the right)."""
        try:
            job()
        except (OSError, ValueError) as exc:
            log("rules: %s: %s" % (what, exc))
            self.fill()
            self.say("! Not saved: %s." % str(exc).rstrip(".")[:600], AMBER)
            return False
        note = ""
        if seal is not None:
            try:
                seal()
            except (OSError, ValueError) as exc:
                log("rules: the accepted copy: %s" % exc)
                note = (" ! The app could not keep its own copy of this (%s), so the hook may not count it yet."
                        % str(exc)[:200])
        if on_ok is not None and not self._changes_changed():
            try:
                on_ok()
            except self.app.tk.TclError:
                self.fill(clear_entry=clear_entry)
        else:
            self.fill(clear_entry=clear_entry)
        self.say("Saved: %s.%s" % (what, note), AMBER if note else GREEN)
        return True

    def add(self, key):
        field = self.entries.get(key)
        if field is None:
            return
        entry, why = hookrules.clean_entry(key, field.get())
        if not entry:
            self.notes[key].configure(text=why, fg=AMBER)
            return
        if entry in self.lists[key]:
            self.notes[key].configure(text="That one is on the list already.", fg=AMBER)
            return
        title = next(row[1] for row in hookrules.LISTS if row[0] == key)
        d, home = self.project.dir, self.app.home

        def apply_add():
            self.lists[key].append(entry)
            field.delete(0, "end")
            host = self.list_hosts.get(key)
            if host is not None:
                entries_box, empty_lbl, example = host
                if empty_lbl.winfo_manager():
                    empty_lbl.configure(text="")
                    empty_lbl.pack_forget()
                row_frame = self._make_entry_row(entries_box, key, entry)
                self.list_row_frames.setdefault(key, {})[entry] = row_frame
                self._wheel(row_frame)
                self.notes[key].configure(text="For example: %s" % example, fg=FAINT)
                self._width()

        self._write("%s: %s" % (title, entry), lambda: hookrules.add_custom(d, key, entry),
                    lambda: hookrules.seal_entry(d, home, key, entry, True),
                    on_ok=apply_add, clear_entry=key)

    def remove(self, key, entry):
        title = next(row[1] for row in hookrules.LISTS if row[0] == key)
        d, home = self.project.dir, self.app.home

        def apply_remove():
            self.lists[key] = [x for x in self.lists[key] if x != entry]
            row_frame = self.list_row_frames.get(key, {}).pop(entry, None)
            if row_frame is not None:
                row_frame.destroy()
            host = self.list_hosts.get(key)
            if host is not None and not self.lists[key]:
                _box, empty_lbl, _example = host
                empty_lbl.configure(text="Nothing yet.")
                if not empty_lbl.winfo_manager():
                    empty_lbl.pack(fill="x")
            self._width()

        self._write("removed from %s: %s" % (title, entry), lambda: hookrules.remove_custom(d, key, entry),
                    lambda: hookrules.seal_entry(d, home, key, entry, False), on_ok=apply_remove)

    def toggle(self, row):
        on = not row["on"]
        d, home = self.project.dir, self.app.home

        def apply_toggle():
            row["on"] = on
            w = self.row_widgets.get(row["id"])
            if w is not None:
                w["btn"].configure(text="On" if on else "Off")
                self.app.paint_button(w["btn"], on)
                w["name"].configure(fg=TEXT if on else DIM)
                if w["keep"] is not None and row["keep_on"]:
                    if on:
                        w["keep"].configure(text="Keep this one on. " + row["keep_on"], fg=FAINT, font=self.app.f_small)
                    else:
                        w["keep"].configure(text="! This one should stay on. " + row["keep_on"], fg=AMBER,
                                            font=self.app.f)
            self._refresh_switch_summary()
            self._width()

        self._write("%s is %s" % (row["name"], "on" if on else "off"),
                    lambda: hookrules.set_switch(d, row["id"], on),
                    lambda: hookrules.seal_switch(d, home, row["id"], on),
                    on_ok=apply_toggle)

    def confirm_all_off(self):
        from tkinter import messagebox
        return messagebox.askyesno(
            "Switch every check off?",
            "This switches every one of AgentKit's checks off in %s.\n\nAgents can then write binary assets, delete "
            "files, push to version control and change AgentKit itself without asking.\n\nYour own rules at the top "
            "of the page stay in force. Switch every check off?" % self.project.name,
            icon="warning", default="no", parent=self.app.root)

    def set_all(self, on):
        rows = [r for r in (self.switches or []) if r["on"] != on]
        if not rows:
            self.say("They are all %s already." % ("on" if on else "off"))
            return
        if not on and not self.confirm_all_off():
            return
        d, home = self.project.dir, self.app.home

        def seal():
            for r in rows:
                hookrules.seal_switch(d, home, r["id"], on)
        self._write("every check is %s" % ("on" if on else "off"),
                    lambda: hookrules.set_switches(d, dict((r["id"], on) for r in rows)), seal)

    def set_spawn_agents(self, mode):
        if mode == getattr(self, "spawn_agents", None):
            return
        row_info = next((row for row in hookrules.SPAWN_AGENT_MODES if row[0] == mode), (mode, mode, ""))
        label, desc = row_info[1], row_info[2]
        d = self.project.dir

        def apply_spawn():
            self.spawn_agents = mode
            for m, btn in self.spawn_buttons.items():
                self.app.paint_button(btn, m == mode)
            if self.spawn_desc_label is not None:
                self.spawn_desc_label.configure(text=desc)
            self._width()

        self._write("spawning extra agents: %s" % label, lambda: hookrules.set_spawn_agents(d, mode),
                    on_ok=apply_spawn)

    def accept(self):
        """The changes made outside the page become the owner's own."""
        d, home = self.project.dir, self.app.home
        self._write("the changes made outside this page are accepted", lambda: hookrules.accept(d, home))

    def undo(self):
        """The files go back to what the owner set here."""
        d, home = self.project.dir, self.app.home
        self._write("the changes made outside this page are undone", lambda: hookrules.undo(d, home))


class OutputRun(object):
    """A `uak` command of the project (doctor, tidy) with its output on a page of the home tab."""

    def __init__(self, app, page, inner, title, words, cmd, cwd):
        tk, k = app.tk, app.k
        self.app, self.page, self.cmd, self.cwd = app, page, cmd, cwd
        page = inner
        self.lines = queue.Queue()
        head = tk.Frame(page, bg=PANEL)
        head.pack(fill="x")
        tk.Label(head, text=title, bg=PANEL, fg=TEXT, font=app.f_title, anchor="w").pack(side="left",
                                                                                        padx=int(16 * k),
                                                                                        pady=int(10 * k))
        self.state = tk.Label(head, text="Running...", bg=PANEL, fg=DIM, font=app.f, anchor="e")
        self.state.pack(side="right", padx=int(16 * k))
        tk.Label(page, text=words, bg=BG, fg=DIM, font=app.f, anchor="w", justify="left",
                 wraplength=int(900 * k)).pack(fill="x", padx=int(16 * k), pady=(int(10 * k), int(6 * k)))
        box = tk.Frame(page, bg=LINE)
        box.pack(fill="both", expand=True, padx=int(16 * k), pady=(0, int(8 * k)))
        mono = ("Consolas" if util.IS_WINDOWS else "Menlo" if sys.platform == "darwin" else "DejaVu Sans Mono", 10)
        self.text = tk.Text(box, bg=PANEL, fg=TEXT, font=mono, bd=0, highlightthickness=0, wrap="word",
                            padx=int(10 * k), pady=int(8 * k), insertwidth=0)
        bar = gui.ThinBar(tk, box, self.text.yview, PANEL, k)      # 9.2: in the window's colours
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y", padx=(0, 1), pady=1)
        self.text.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=1)
        self.text.tag_configure("warn", foreground=AMBER)
        self.text.configure(state="disabled")
        row = tk.Frame(page, bg=BG)
        row.pack(fill="x", padx=int(16 * k), pady=(0, int(12 * k)))
        app.make_button(row, "Back to projects", lambda: app.output_done(self), primary=True).pack(side="right")
        self.done = False
        self.proc = None

    def start(self):
        kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "cwd": self.cwd,
              "universal_newlines": True, "encoding": "utf-8", "errors": "replace"}
        if os.name == "nt":
            kw["creationflags"] = NO_WINDOW

        def work():
            try:
                proc = subprocess.Popen(self.cmd, **kw)
                self.proc = proc
                for line in proc.stdout:
                    self.lines.put(line.rstrip("\n"))
                self.lines.put((proc.wait(),))
            except OSError as exc:
                self.lines.put("Could not run it: %s" % exc)
                self.lines.put((1,))

        threading.Thread(target=work, daemon=True).start()
        self.app.root.after(60, self.pump)

    def stop(self):
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.5)
            except (OSError, subprocess.SubprocessError):
                try:
                    proc.kill()
                except OSError:
                    pass

    def pump(self):
        try:
            while True:
                item = self.lines.get_nowait()
                if isinstance(item, tuple):
                    self.done = True
                    self.state.configure(text="Finished" if item[0] == 0 else "Finished: something needs a look",
                                         fg=GREEN if item[0] == 0 else AMBER)
                    continue
                self.text.configure(state="normal")
                self.text.insert("end", item + "\n", ("warn",) if item.lstrip().startswith(("!", "WARN")) else ())
                self.text.configure(state="disabled")
                self.text.see("end")
        except queue.Empty:
            pass
        except self.app.tk.TclError:
            return
        if not self.done:
            self.app.root.after(60, self.pump)


def main(args, script_path):
    """--app: the UE AgentKit app. A second start hands its request (--open) to the app that runs and ends."""
    home = projects.app_home()
    _STARTED[0] = time.time()
    lock = projects.Lock(os.path.join(home, projects.LOCK))
    folder = getattr(args, "open_project", None)
    start_min = bool(getattr(args, "minimized", False))
    if not lock.held:
        if folder:
            req = {"open": os.path.abspath(folder), "focus": not start_min}
            if start_min:
                req["auto"] = True
                req["minimized"] = True
            projects.write_request(home, req)
        elif not start_min:
            projects.write_request(home, {"show": True})
        return 0
    start_log(home)             # 9.4: what happens from here on is written in app.log
    installed = bool(getattr(args, "launcher", None))
    settings = projects.load_settings(home)
    if installed and os.name == "nt" and settings.get("stamped") != VERSION:
        log("start: the shortcuts get the window's taskbar id")
        stamp_shortcuts(shortcut_paths())       # once per version: the shortcuts the installer made
        settings["stamped"] = VERSION
        projects.save_settings(home, settings)
    log("start: the window")
    try:
        windows_identity()
        import tkinter as tk
        import tkinter.font as tkfont
        root = tk.Tk()
    except Exception as exc:  # noqa: BLE001 - no tkinter, no screen
        log_exception("start: the window")
        # (the lock is kept while the box is up: a second start, and the installer, see an app that runs)
        report_startup("the app cannot open a window here (%s). Setup still works: run it with --console." % exc)
        lock.release()
        return 4
    log("start: the overlay's code")
    try:
        ovmod = load_overlay(home)
    except Exception as exc:  # noqa: BLE001
        log_exception("start: the overlay's code")
        try:
            root.destroy()
        except Exception:  # noqa: BLE001
            pass
        report_startup("the overlay's code could not be loaded: %s" % exc)
        lock.release()
        return 5
    log("start: the app")
    try:
        use_palette(ovmod)
        command = app_command(args, script_path)
        projects.register(home, command)
        App(root, tk, tkfont, ovmod, home, settings, command, script_path,
            open_first=os.path.abspath(folder) if folder else None, installed=installed,
            start_minimized=start_min)
    except Exception as exc:  # noqa: BLE001
        log_exception("start: the app")
        try:
            root.destroy()
        except Exception:  # noqa: BLE001
            pass
        report_startup("the app could not start: %s" % exc)
        lock.release()
        return 6
    # an error in a window event (a click, a timer): written in the record (Tk's own way printed it to a console
    # that the installed app does not have)
    root.report_callback_exception = lambda kind, value, tb: log_error(
        "app: an event went wrong", "".join(traceback.format_exception(kind, value, tb)).rstrip())
    log("start: running")
    code = 0
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    except Exception:  # noqa: BLE001
        log_exception("app: the window's loop stopped")
        code = 7
    log("closed normally" if code == 0 else "closed after an error")
    lock.release()
    return code
