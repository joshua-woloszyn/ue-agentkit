"""9.0, the owner: "rework this project to make it into an actual application where it detects your unreal projects
(or you can set an additional directory for it to check)".

What the UE AgentKit app knows about the computer, without a window: where the app keeps its settings (app_home), the
Unreal projects it finds (Unreal's own list of recently opened projects, the usual "Unreal Projects" folder, and the
folders the human added), what AgentKit says about each one (not set up, set up by an older or this version), and the
small files the projects' `uak` uses to reach the app (app.json, requests/). Standard library only.
"""

import calendar
import glob
import json
import os
import re
import sys
import time

from agentkit import VERSION

APP_NAME = "UE AgentKit"
SETTINGS = "settings.json"
REGISTRY = "app.json"           # the running app's command line: how a project's `uak overlay` starts or reaches it
REQUESTS = "requests"           # one small JSON file per request ({"open": project folder, "focus": true}, {"quit": 1})
LOCK = "app.lock"
# folders never looked into for projects: an engine's or a project's own output, version control, system folders
SKIP_DIRS = {"intermediate", "saved", "binaries", "deriveddatacache", "content", "plugins",
             "agentkit", ".git", ".svn", ".vs", ".vscode", ".idea", "node_modules", "$recycle.bin",
             "system volume information", "windows", "program files", "program files (x86)", "programdata",
             "appdata", "library", "engine"}
SCAN_DEPTH = 4                  # folders below an added folder that are looked into (a project folder: not deeper)
SCAN_LIMIT = 20000              # folders looked at in one search, at most (a whole drive added by mistake stays quick)


def app_home(env=None, platform=None):
    """The app's own folder: settings, the registry file, requests, the lock. Windows: %LOCALAPPDATA%\\UE AgentKit;
    macOS: ~/Library/Application Support/UE AgentKit; elsewhere $XDG_DATA_HOME/ue-agentkit (~/.local/share).
    UAK_APP_HOME stands in for it (the tests). The projects' uak.py works it out the same way."""
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    forced = (env.get("UAK_APP_HOME") or "").strip()
    if forced:
        return forced
    if platform.startswith("win"):
        base = env.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(base, APP_NAME)
    if platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", APP_NAME)
    base = env.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "ue-agentkit")


def _read_json(path, default):
    """The JSON object in `path` (a dict), else `default` (also for a file that holds something else)."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else default
    except (OSError, ValueError):
        return default


def replace_file(tmp, path, tries=4, wait=0.1, replace=None, sleep=None):
    """os.replace(tmp, path), tried again a few times when Windows says the file is in use (9.4: a virus scanner
    looks at a file just written and holds it for a moment, most often at the app's first start of a version, when
    its files are new). The last refusal is raised; the temporary file is removed then. Few tries by default (the
    window waits meanwhile); the overlay's code at a start asks for more (app.load_overlay)."""
    replace = os.replace if replace is None else replace
    sleep = time.sleep if sleep is None else sleep
    for i in range(tries):
        try:
            replace(tmp, path)
            return
        except PermissionError:
            if i == tries - 1:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            sleep(wait)


def _write_json(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
    replace_file(tmp, path)


def load_settings(home):
    """The app's settings: {"folders": [added folders], "on_top", "alpha", "geometry", "view", "snap", "zoom",
    "open": [project folders with a tab], "open_tabs": [{"dir", "session"}], "active_tab", "last": the project picked last}."""
    doc = _read_json(os.path.join(home, SETTINGS), {})
    folders = doc.get("folders")
    doc["folders"] = [str(f) for f in folders if isinstance(f, str) and f.strip()] if isinstance(folders, list) else []
    opened = doc.get("open")
    doc["open"] = [str(f) for f in opened if isinstance(f, str)] if isinstance(opened, list) else []
    if "open_tabs" in doc:
        raw_tabs = doc.get("open_tabs")
        clean = []
        if isinstance(raw_tabs, list):
            for item in raw_tabs:
                if isinstance(item, dict) and isinstance(item.get("dir"), str) and item["dir"].strip():
                    sid = item.get("session")
                    sid = str(sid).strip() or None if isinstance(sid, str) else None
                    clean.append({"dir": item["dir"], "session": sid})
        doc["open_tabs"] = clean
    return doc


def save_settings(home, doc):
    try:
        _write_json(os.path.join(home, SETTINGS), doc)
        return True
    except OSError:
        return False


def register(home, command, version=VERSION):
    """Write app.json: how a project's `uak overlay` starts the app ([program, arguments...]) when it is not running.
    The app writes it at every start, so it always names the app that ran last."""
    try:
        _write_json(os.path.join(home, REGISTRY), {"version": version, "command": list(command), "pid": os.getpid(),
                                                   "started": time.time()})
        return True
    except OSError:
        return False


def write_request(home, doc):
    """A request to the running app (it reads them every few tenths of a second): a new file, never one that is
    being read."""
    folder = os.path.join(home, REQUESTS)
    os.makedirs(folder, exist_ok=True)
    name = "%.6f-%d.json" % (time.time(), os.getpid())
    tmp = os.path.join(folder, name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f)
    replace_file(tmp, os.path.join(folder, name))
    return os.path.join(folder, name)


def take_requests(home, started=None):
    """The requests waiting, oldest first; each file is removed as it is read (a damaged one too). 9.4: a request to
    quit that was written before this app started (`started`, a time) is not for it and is dropped: the installer
    asks a running app to close with such a file, and when no app ran the file waited and closed the next app a
    moment after its start ("it just disappears ... especially on first open", since 9.0)."""
    folder = os.path.join(home, REQUESTS)
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json"))
    except OSError:
        return []
    out = []
    for name in names:
        path = os.path.join(folder, name)
        doc = _read_json(path, {})
        try:
            written = os.path.getmtime(path)
        except OSError:
            written = None
        try:
            os.remove(path)
        except OSError:
            continue                # another app took it (cannot be, with the lock) or it is in use: next time
        if doc.get("quit") and started is not None and written is not None and written < started:
            continue                # an old request to quit: for an app that ran before this one
        if doc:
            out.append(doc)
    return out


class Lock(object):
    """A lock that lives as long as this process (the app is one window per computer). held: this process has it."""

    def __init__(self, path):
        self.path, self.f, self.held = path, None, False
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            self.f = open(path, "a+")
        except OSError:
            self.held = True        # cannot tell: run
            return
        try:
            if os.name == "nt":
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.held = True
        except (OSError, IOError):
            self.f.close()
            self.f = None

    def release(self):
        if self.f is not None:
            try:
                self.f.close()
            except OSError:
                pass
        self.f, self.held = None, False


def lock_free(path):
    """True when no process holds the lock file at `path` (it may not exist)."""
    if not os.path.isfile(path):
        return True
    probe = Lock(path)
    free = probe.held and probe.f is not None
    probe.release()
    return free


# -- the projects ---------------------------------------------------------------------------------------------------
class Project(object):
    """One Unreal project: its .uproject, its folder, the engine it names, where it was found, and AgentKit's word on
    it (kit_version: the version that set it up last, None: not set up)."""

    def __init__(self, path, source="folder", opened=0.0):
        self.path = os.path.normpath(os.path.abspath(path))
        self.dir = os.path.dirname(self.path)
        self.name = os.path.splitext(os.path.basename(self.path))[0]
        self.sources = {source}
        self.opened = float(opened or 0.0)
        self.engine = ""
        self.kit_version = None
        self.kit_problem = ""

    def key(self):
        return os.path.normcase(self.path)

    def read(self):
        """The engine the .uproject names, and AgentKit's project.json (generator_version)."""
        doc = _read_json(self.path, {})
        engine = doc.get("EngineAssociation")
        self.engine = str(engine) if isinstance(engine, str) else ""
        if self.engine.startswith("{"):
            self.engine = "source build"
        pj = os.path.join(self.dir, "AgentKit", "project.json")
        self.kit_version, self.kit_problem = None, ""
        if os.path.isfile(pj):
            data = _read_json(pj, None)
            if not isinstance(data, dict):
                self.kit_version, self.kit_problem = "?", "AgentKit/project.json cannot be read"
            else:
                self.kit_version = str(data.get("generator_version") or "?")
        return self

    def status(self, current=VERSION):
        """("none" | "older" | "current" | "newer" | "unknown", words)."""
        if self.kit_version is None:
            return "none", "Not set up"
        if self.kit_version == "?":
            return "unknown", self.kit_problem or "Set up, version unknown"
        mine, theirs = version_tuple(current), version_tuple(self.kit_version)
        if theirs < mine:
            return "older", "Update available (%s to %s)" % (self.kit_version, current)
        if theirs > mine:
            return "newer", "Set up by a newer kit (%s)" % self.kit_version
        return "current", "Up to date (%s)" % current


def version_tuple(text):
    m = re.match(r"^\s*(\d+)(?:\.(\d+))?", str(text or ""))
    if not m:
        return (0, 0)
    major, minor = m.group(1), m.group(2) or "0"
    # read as a decimal number (the versioning rule): 7.991 is after 7.99, 8.1 after 8.0
    return (int(major), float("0." + minor))


def documents_folder(env=None, platform=None):
    """The human's Documents folder (Windows: where it really is, also when OneDrive moved it; Linux: the one
    user-dirs.dirs names, as `xdg-user-dir DOCUMENTS`)."""
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    if platform.startswith("win"):
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
            value, _kind = winreg.QueryValueEx(key, "Personal")
            winreg.CloseKey(key)
            path = os.path.expandvars(str(value))
            if os.path.isdir(path):
                return path
        except (OSError, ImportError):
            pass
        base = env.get("USERPROFILE") or os.path.expanduser("~")
        return os.path.join(base, "Documents")
    home = os.path.expanduser("~")
    if platform != "darwin":
        dirs = os.path.join(env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "user-dirs.dirs")
        try:
            with open(dirs, encoding="utf-8", errors="replace") as f:
                for line in f:
                    m = re.match(r'^\s*XDG_DOCUMENTS_DIR\s*=\s*"?([^"\n]+)"?', line)
                    if m:
                        return m.group(1).replace("$HOME", home)
        except OSError:
            pass
    return os.path.join(home, "Documents")


def default_folders(env=None, platform=None):
    """Where Unreal puts new projects: Documents/Unreal Projects."""
    return [os.path.join(documents_folder(env, platform), "Unreal Projects")]


def user_settings_dir(env=None, platform=None):
    """Where Unreal keeps a user's settings (the engine's UserSettingsDir): Windows %LOCALAPPDATA%; macOS
    ~/Library/Application Support/Epic; Linux ~/.config/Epic (engine source: DesktopPlatformBase, Paths)."""
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    home = os.path.expanduser("~")
    if platform.startswith("win"):
        return env.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
    if platform == "darwin":
        return os.path.join(home, "Library", "Application Support", "Epic")
    return os.path.join(env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "Epic")


def recent_files(env=None, platform=None):
    """Unreal's own settings files that list the projects opened recently and the folders projects were made in:
    every installed engine version keeps its own EditorSettings.ini (UE5 in <Platform>Editor, UE4 in <Platform>;
    very old ones EditorGameAgnostic.ini), and the Epic Games Launcher its GameUserSettings.ini."""
    platform = sys.platform if platform is None else platform
    base = user_settings_dir(env, platform)
    plat = "Windows" if platform.startswith("win") else "Mac" if platform == "darwin" else "Linux"
    found = []
    for sub in (plat + "Editor", plat):
        for name in ("EditorSettings.ini", "EditorGameAgnostic.ini"):
            found.extend(sorted(glob.glob(os.path.join(base, "UnrealEngine", "*", "Saved", "Config", sub, name))))
    launcher = os.path.join(base, "EpicGamesLauncher", "Saved", "Config", plat, "GameUserSettings.ini")
    if os.path.isfile(launcher):
        found.append(launcher)
    return found


_RECENT_LINE = re.compile(r"^\s*\+?RecentlyOpenedProjectFiles\s*=\s*(.*)$", re.IGNORECASE)
_CREATED_LINE = re.compile(r"^\s*\+?CreatedProjectPaths\s*=\s*(.*)$", re.IGNORECASE)
_PROJECT_NAME = re.compile(r'ProjectName\s*=\s*"([^"]+)"', re.IGNORECASE)
_OPEN_TIME = re.compile(r"LastOpenTime\s*=\s*(\d{4})\.(\d{2})\.(\d{2})-(\d{2})\.(\d{2})\.(\d{2})", re.IGNORECASE)


def parse_recent(text):
    """[(path, when opened or 0)] from an EditorSettings.ini: RecentlyOpenedProjectFiles lines, UE4's form (the
    path itself) and UE5's ((ProjectName="...",LastOpenTime=...), the time in UTC). Empty entries are left out."""
    out = []
    for line in (text or "").splitlines():
        m = _RECENT_LINE.match(line)
        if not m:
            continue
        value = m.group(1).strip()
        when = 0.0
        named = _PROJECT_NAME.search(value)
        if named:
            path = named.group(1)
            t = _OPEN_TIME.search(value)
            if t:
                try:
                    when = float(calendar.timegm(tuple(int(t.group(i)) for i in range(1, 7)) + (0, 0, 0)))
                except (OverflowError, ValueError):
                    when = 0.0
        else:
            path = value.strip('"')
        path = path.strip().strip('"').replace("\\", "/")
        if path.lower().endswith(".uproject"):
            out.append((path, when))
    return out


def parse_created(text):
    """The folders projects were made in (CreatedProjectPaths lines): the engine looks one level below each."""
    out = []
    for line in (text or "").splitlines():
        m = _CREATED_LINE.match(line)
        if m:
            folder = m.group(1).strip().strip('"').replace("\\", "/")
            if folder:
                out.append(os.path.normpath(folder))
    return out


def _ini_texts(env=None, platform=None):
    for ini in recent_files(env, platform):
        try:
            with open(ini, encoding="utf-8-sig", errors="replace") as f:
                yield f.read()
        except OSError:
            continue


def recent_projects(env=None, platform=None):
    """[(path, when)] of every project Unreal lists as opened recently, newest first, each once."""
    seen = {}
    for text in _ini_texts(env, platform):
        for path, when in parse_recent(text):
            key = os.path.normcase(os.path.normpath(path))
            if key not in seen or when > seen[key][1]:
                seen[key] = (os.path.normpath(path), when)
    return sorted(seen.values(), key=lambda pw: -pw[1])


def created_folders(env=None, platform=None):
    """The folders Unreal and the Epic Games Launcher say projects were made in, each once."""
    out, seen = [], set()
    for text in _ini_texts(env, platform):
        for folder in parse_created(text):
            if os.path.normcase(folder) not in seen:
                seen.add(os.path.normcase(folder))
                out.append(folder)
    return out


def scan_folder(folder, depth=SCAN_DEPTH, limit=SCAN_LIMIT, stop=None):
    """The .uproject files in `folder` and its folders down to `depth` levels. A folder holding a .uproject is a
    project: nothing below it is looked into; nor are folders that never hold projects (SKIP_DIRS). At most
    `limit` folders; stop() true: done at once."""
    found, looked = [], [0]

    def walk(path, left):
        if looked[0] >= limit or (stop and stop()):
            return
        looked[0] += 1
        try:
            entries = list(os.scandir(path))
        except OSError:
            return
        here = [e.path for e in entries if e.is_file() and e.name.lower().endswith(".uproject")]
        if here:
            found.extend(here)
            return
        if left <= 0:
            return
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False) and e.name.lower() not in SKIP_DIRS and not e.name.startswith("."):
                    walk(e.path, left - 1)
            except OSError:
                continue

    if os.path.isdir(folder):
        walk(folder, depth)
    return found


def find_projects(added=(), env=None, platform=None, stop=None, recent=True):
    """Every project found: Unreal's recent list, Documents/Unreal Projects, the added folders. [Project], read: the
    ones Unreal opened last first, then the others by name. A recent project whose file is gone is left out."""
    projects = {}

    def add(path, source, when=0.0):
        if not os.path.isfile(path):
            return
        p = Project(path, source, when)
        k = p.key()
        if k in projects:
            projects[k].sources.add(source)
            projects[k].opened = max(projects[k].opened, p.opened)
        else:
            projects[k] = p

    if recent:
        for path, when in recent_projects(env, platform):
            add(path, "recent", when)
    for folder in default_folders(env, platform):
        for path in scan_folder(folder, stop=stop):
            add(path, "documents")
    if recent:
        for folder in created_folders(env, platform):
            for path in scan_folder(folder, depth=1, stop=stop):
                add(path, "created")
    for folder in added:
        for path in scan_folder(folder, stop=stop):
            add(path, "added")
    out = [p.read() for p in projects.values()]
    return sorted(out, key=lambda p: (-p.opened, p.name.lower()))
