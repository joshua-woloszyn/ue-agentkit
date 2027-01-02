"""Detection: project, engine, code, networking, features, VCS, workspace root, running editor.

Everything here is read-only and capability-based (looks for files/plugins) rather than version tables.
"""

import glob
import json
import os
import re
import subprocess
import sys
from collections import OrderedDict, deque

from agentkit import util
from agentkit import vcs as vcs_mod

GUID_RE = re.compile(r"^\{?[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}?$")


class DetectError(Exception):
    pass


def _load_json_quiet(path, default=None):
    """util.load_json for files we only peek at (other plugins/projects, launcher data): a malformed, empty or
    half-merged file gives default instead of aborting setup."""
    try:
        return util.load_json(path, default)
    except ValueError:              # JSONDecodeError, UnicodeDecodeError
        return default


# =========================================================================== project

def _json_problem(path, exc):
    """One plain sentence on why a JSON file could not be read, for a message to the owner."""
    try:
        text = util.read_text(path) or ""
    except ValueError:
        text = ""
    if re.search(r"^(<<<<<<<|=======|>>>>>>>)", text, re.M):
        return "it holds version-control conflict markers (<<<<<<<, =======, >>>>>>>)"
    if not text.strip():
        return "it is empty"
    return "it is not valid JSON (%s)" % str(exc).split("\n")[0][:120]


def _version_number(value):
    """A version part of Build.version as an int: 9, "9", 9.0, and the leading digits of "9-preview"."""
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    m = re.match(r"\s*(\d+)", str(value))
    if not m:
        raise ValueError("%r is not a number" % (value,))
    return int(m.group(1))


class Project(object):
    def __init__(self, path, kind):
        self.path = os.path.abspath(path)            # .uproject or .uplugin
        self.dir = os.path.dirname(self.path)
        self.kind = kind                              # "game" | "plugin"
        self.name = os.path.splitext(os.path.basename(path))[0]
        # problem: "" or why the descriptor could not be read as a JSON object (merge conflict markers, an empty or
        # cut-off file, a list). It then counts as empty here, and setup stops with a plain message (cli.run).
        self.problem = ""
        try:
            self.descriptor = util.load_json(self.path, OrderedDict()) or OrderedDict()
            if not isinstance(self.descriptor, dict):
                raise ValueError("it holds a JSON %s, not an object" % type(self.descriptor).__name__)
        except (ValueError, RecursionError) as exc:
            self.descriptor = OrderedDict()
            self.problem = _json_problem(self.path, exc)
        self.association = self.descriptor.get("EngineAssociation", "") if kind == "game" else ""
        if not isinstance(self.association, str):
            self.association = str(self.association)

    @property
    def filename(self):
        return os.path.basename(self.path)

    def _entries(self, key):
        """7.1: the objects of a list in the descriptor ("Modules", "Plugins"). A value that is no list, and an
        item that is no object, are left out: a hand-edited descriptor such as "Modules": ["Core"] used to end
        setup with a Python error listing."""
        value = self.descriptor.get(key)
        return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []

    def modules(self):
        out = []
        for m in self._entries("Modules"):
            out.append(OrderedDict([("name", str(m.get("Name", "") or "")), ("type", str(m.get("Type", "Runtime")))]))
        return out

    def enabled_plugins(self):
        names = []
        for p in self._entries("Plugins"):
            if p.get("Enabled", True) and isinstance(p.get("Name", ""), str):
                names.append(p.get("Name", ""))
        for path in glob.glob(os.path.join(glob.escape(self.dir), "Plugins", "**", "*.uplugin"), recursive=True):
            names.append(os.path.splitext(os.path.basename(path))[0])
        return sorted(set(n for n in names if n))

    def target_platforms(self):
        value = self.descriptor.get("TargetPlatforms")
        return [str(v) for v in value if isinstance(v, str)] if isinstance(value, list) else []


def find_projects(start_dir):
    """Return (projects, problem). Looks in start_dir only (setup is pasted into the project folder)."""
    start_dir = os.path.abspath(start_dir)
    # glob.escape: a folder named "Game [v2]" is a path, not a character class (which could match a sibling folder)
    here = glob.escape(start_dir)
    if glob.glob(os.path.join(here, "*.uefnproject")):
        return [], "uefn"
    uprojects = sorted(glob.glob(os.path.join(here, "*.uproject")))
    if uprojects:
        return [Project(p, "game") for p in uprojects], None
    dirs_files = glob.glob(os.path.join(here, "*.uprojectdirs"))
    found = []
    for df in dirs_files:
        for line in (util.read_text(df, "") or "").splitlines():
            line = line.strip()
            if not line or line.startswith(";"):
                continue
            base = os.path.normpath(os.path.join(start_dir, line))
            for candidate in sorted(glob.glob(os.path.join(glob.escape(base), "*", "*.uproject"))):
                found.append(Project(candidate, "game"))
    if found:
        return found, None
    uplugins = sorted(glob.glob(os.path.join(here, "*.uplugin")))
    if uplugins:
        return [Project(p, "plugin") for p in uplugins], None
    return [], "none"


# =========================================================================== engine

_TARGET_CONFIGURATIONS = ("Debug", "DebugGame", "Development", "Shipping", "Test")


def _installed_platforms(engine_root):
    """(HasInstalledPlatformInfo, [InstalledPlatformConfigurations values]) from [InstalledPlatforms], merged over the
    engine's own config layers for the host platform the way UBT's ConfigHierarchy does: a plain key replaces, "+"
    adds, "-" removes a value, "!" clears the key."""
    plat = "Windows" if util.IS_WINDOWS else ("Mac" if sys.platform == "darwin" else "Linux")
    config = os.path.join(engine_root, "Engine", "Config")
    ext = os.path.join(engine_root, "Engine", "Platforms", plat, "Config")
    layers = (os.path.join(config, "BaseEngine.ini"),
              os.path.join(config, plat, "Base%sEngine.ini" % plat), os.path.join(ext, "Base%sEngine.ini" % plat),
              os.path.join(config, plat, "%sEngine.ini" % plat), os.path.join(ext, "%sEngine.ini" % plat))
    values = {"hasinstalledplatforminfo": [], "installedplatformconfigurations": []}
    for path in layers:
        section = None
        try:
            text = util.read_text(path, "") or ""
        except UnicodeError:            # a damaged UTF-16 file: nothing in it counts
            text = ""
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("["):
                section = line[1:-1].lower() if line.endswith("]") else None
                continue
            if section != "installedplatforms" or line.startswith(";"):
                continue
            op = line[:1] if line[:1] in ("+", "-", "!") else ""
            key, eq, value = line[len(op):].partition("=")
            items = values.get(key.strip().lower())
            if items is None or not (eq or op == "!"):
                continue
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] == '"':
                value = value[1:-1]
            if op == "!":
                del items[:]
            elif op == "-":
                items[:] = [v for v in items if v.lower() != value.lower()]
            elif op == "+":
                items.append(value)
            else:
                items[:] = [value]
    flag = values["hasinstalledplatforminfo"]
    return bool(flag) and flag[-1].lower() in ("true", "1"), values["installedplatformconfigurations"]


def _platform_field(entry, name):
    """A field of one InstalledPlatformConfigurations entry, read like UBT's ParseSubValue, or None."""
    at = entry.find(name + "=")
    if at < 0:
        return None
    value = entry[at + len(name) + 1:].split(",")[0].strip().rstrip(")").strip()
    if value.startswith('"') and value.rfind('"') > 0:
        value = value[1:value.rfind('"')]
    return value


def _engine_file(engine_root, rel):
    """True if `rel` (an engine-relative path from an ini, either slash) is a file; False for an unusable path."""
    try:
        return os.path.isfile(os.path.join(engine_root, *re.split(r"[\\/]", rel)))
    except ValueError:                  # an embedded NUL (Python 3.7 raises instead of returning False)
        return False


def installed_target_types(engine_root):
    """The target types ("Editor", "Game", "Client", "Server") the installed build at engine_root can build for a code
    project, as UBT decides before building (InstalledPlatformInfo.IsValid): its [InstalledPlatforms]
    InstalledPlatformConfigurations entries whose RequiredFile (the target receipt) is present. FinalizeInstalledBuild
    writes a Server entry for each server target an installed build was made with (BuildGraph WithServer=true);
    Epic's launcher builds have none. Without HasInstalledPlatformInfo=true UBT does not check, but then nothing shows
    which targets were built, so that gives no types."""
    has_info, entries = _installed_platforms(engine_root)
    types = set()
    for entry in entries if has_info else ():
        required = _platform_field(entry, "RequiredFile")
        if (_platform_field(entry, "PlatformName") and
                _platform_field(entry, "Configuration") in _TARGET_CONFIGURATIONS and
                _platform_field(entry, "ProjectType") in (None, "Any", "Code") and
                (required is None or _engine_file(engine_root, required))):
            types.add(_platform_field(entry, "PlatformType") or "Game")
    return types


class Engine(object):
    def __init__(self, root, source="", association=""):
        self.root = os.path.abspath(root)
        self.source = source                      # launcher | registry | ini | intree | path | scan
        self.association = association
        # version_problem: "" or why Engine/Build/Build.version could not be read (empty, cut off, not an object, a
        # version part that is no number). The version then counts as unknown (0.0.0), as for a missing file, and
        # setup says so in one plain line (cli.run) instead of ending in a Python error listing.
        self.version_file = os.path.join(self.root, "Engine", "Build", "Build.version")
        self.version_problem = ""
        self.major = self.minor = self.patch = 0
        info = {}
        try:
            info = util.load_json(self.version_file, {}) or {}
        except (ValueError, RecursionError) as exc:
            self.version_problem = _json_problem(self.version_file, exc)
        if not isinstance(info, dict):
            self.version_problem = "it holds a JSON %s, not an object" % type(info).__name__
            info = {}
        try:
            self.major = _version_number(info.get("MajorVersion", 0))
            self.minor = _version_number(info.get("MinorVersion", 0))
            self.patch = _version_number(info.get("PatchVersion", 0))
        except (ValueError, TypeError) as exc:
            self.version_problem = "a version number in it cannot be read (%s)" % exc
            self.major = self.minor = self.patch = 0
        self.changelist = info.get("Changelist", 0)
        self.branch = info.get("BranchName", "")

    @property
    def version(self):
        return "%d.%d.%d" % (self.major, self.minor, self.patch)

    @property
    def is_installed_build(self):
        return os.path.isfile(os.path.join(self.root, "Engine", "Build", "InstalledBuild.txt"))

    def can_build(self, target_type):
        """True if UBT lets this engine build `target_type` ("Server", "Client", ...) targets: a source build always;
        an installed build (Epic's launcher builds) only when it was made with them, see installed_target_types()."""
        if not self.is_installed_build:
            return True
        if getattr(self, "_target_types", None) is None:
            self._target_types = installed_target_types(self.root)
        return target_type in self._target_types

    @property
    def kind(self):
        """"source" if this engine can build Server targets (the engine.kind fact), else "launcher". An
        installed build made with server targets is "source" too: can_build("Client") tells whether it also has
        Client targets, and is_installed_build that it is not a source build."""
        return "source" if self.can_build("Server") else "launcher"

    def python(self):
        base = os.path.join(self.root, "Engine", "Binaries", "ThirdParty", "Python3")
        for rel in (("Win64", "python.exe"), ("Mac", "bin", "python3"), ("Linux", "bin", "python3")):
            candidate = os.path.join(base, *rel)
            if os.path.isfile(candidate):
                return candidate
        return ""

    def find_plugin(self, name):
        """Path to Engine plugin descriptor <name>.uplugin, or ''."""
        cache = getattr(self, "_plugin_cache", None)
        if cache is None:
            cache = {}
            for path in glob.glob(os.path.join(glob.escape(self.root), "Engine", "Plugins", "**", "*.uplugin"),
                                  recursive=True):
                cache[os.path.splitext(os.path.basename(path))[0]] = path
            self._plugin_cache = cache
        return cache.get(name, "")

    @property
    def has_native_mcp(self):
        return bool(self.find_plugin("ModelContextProtocol"))

    @property
    def has_python_plugin(self):
        return bool(self.find_plugin("PythonScriptPlugin"))

    def valid(self):
        return self.major > 0 and os.path.isdir(os.path.join(self.root, "Engine"))

    def as_dict(self):
        return OrderedDict([
            ("root", self.root), ("version", self.version), ("major", self.major), ("minor", self.minor),
            ("patch", self.patch), ("kind", self.kind), ("source", self.source),
        ])


def _launcher_installs():
    """{"5.5": root} from the Epic launcher database (Windows) or Mac equivalent."""
    out = OrderedDict()
    candidates = []
    if util.IS_WINDOWS:
        candidates.append(os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"),
                                       "Epic", "UnrealEngineLauncher", "LauncherInstalled.dat"))
    else:
        candidates.append(os.path.join(util.home(), "Library", "Application Support", "Epic",
                                       "UnrealEngineLauncher", "LauncherInstalled.dat"))
    for dat in candidates:
        data = _load_json_quiet(dat, None) if os.path.isfile(dat) else None
        if not isinstance(data, dict):
            continue
        items = data.get("InstallationList")
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue            # 7.1: a damaged launcher file never stops setup
            app = item.get("AppName", "")
            loc = item.get("InstallLocation", "")
            m = re.match(r"^UE_(\d+\.\d+)$", app if isinstance(app, str) else "")
            if m and loc and isinstance(loc, str):
                out[m.group(1)] = loc
    return out


def _registered_builds():
    """{association: root} for source/custom builds (registry on Windows, Install.ini elsewhere)."""
    out = OrderedDict()
    if util.IS_WINDOWS:
        try:
            import winreg
        except ImportError:
            winreg = None
        if winreg is not None:
            for sub in (r"Software\Epic Games\Unreal Engine\Builds", r"Software\Epic Games\UnrealEngine\Builds"):
                try:
                    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub)
                except OSError:
                    continue
                i = 0
                while True:
                    try:
                        name, value, _t = winreg.EnumValue(key, i)
                    except OSError:
                        break
                    out[name] = value
                    i += 1
            for ver_key in (r"SOFTWARE\EpicGames\Unreal Engine",):
                try:
                    key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, ver_key)
                except OSError:
                    continue
                i = 0
                while True:
                    try:
                        ver = winreg.EnumKey(key, i)
                    except OSError:
                        break
                    i += 1
                    try:
                        sub = winreg.OpenKey(key, ver)
                        loc, _t = winreg.QueryValueEx(sub, "InstalledDirectory")
                        out.setdefault(ver.split(".standalone")[0], loc)
                    except OSError:
                        pass
    else:
        for ini in (os.path.join(util.home(), "Library", "Application Support", "Epic", "UnrealEngine", "Install.ini"),
                    os.path.join(util.home(), ".config", "Epic", "UnrealEngine", "Install.ini")):
            text = util.read_text(ini, "") or ""
            in_section = False
            for line in text.splitlines():
                line = line.strip()
                if line.startswith("["):
                    in_section = line.lower() == "[installations]"
                elif in_section and "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip()
    return out


def _default_install_scan():
    roots = []
    if util.IS_WINDOWS:
        for env in ("ProgramFiles", "ProgramW6432"):
            base = os.environ.get(env)
            if base:
                roots.extend(glob.glob(os.path.join(glob.escape(base), "Epic Games", "UE_*")))
    else:
        roots.extend(glob.glob("/Users/Shared/Epic Games/UE_*"))
        roots.extend(glob.glob(os.path.join(glob.escape(util.home()), "UnrealEngine*")))
    return sorted(set(roots))


def installed_engines():
    """All engines we can find on this machine, newest first."""
    seen, engines = set(), []
    for ver, root in _launcher_installs().items():
        _add_engine(engines, seen, root, "launcher", ver)
    for assoc, root in _registered_builds().items():
        _add_engine(engines, seen, root, "registry", assoc)
    for root in _default_install_scan():
        _add_engine(engines, seen, root, "scan", "")
    engines.sort(key=lambda e: (e.major, e.minor, e.patch), reverse=True)
    return engines


def _add_engine(engines, seen, root, source, assoc):
    key = os.path.normcase(os.path.abspath(root))
    if key in seen:
        return
    e = Engine(root, source, assoc)
    if e.valid():
        seen.add(key)
        engines.append(e)


def resolve_engine(project, override_root=None):
    """Engine for this project. Returns (Engine or None, candidates list)."""
    if override_root:
        e = Engine(override_root, "path")
        return (e if e.valid() else None), []
    assoc = (project.association or "").strip()
    candidates = installed_engines()
    if project.kind == "game" and assoc == "":
        # In-tree project: walk up looking for Engine/Build/Build.version
        d = project.dir
        for _ in range(6):
            d = os.path.dirname(d)
            if os.path.isfile(os.path.join(d, "Engine", "Build", "Build.version")):
                return Engine(d, "intree", ""), candidates
    if assoc and ("/" in assoc or "\\" in assoc):
        # 7.1: an EngineAssociation that is a path names the engine folder itself, relative to the project file
        # (Unreal reads it that way: a project that keeps its engine next to it in the same repository)
        root = os.path.normpath(os.path.join(project.dir, os.path.expanduser(assoc)))
        e = Engine(root, "path", assoc)
        if e.valid():
            return e, candidates
    if assoc:
        registered = _registered_builds()
        if assoc in registered:
            e = Engine(registered[assoc], "registry", assoc)
            if e.valid():
                return e, candidates
        launcher = _launcher_installs()
        if assoc in launcher:
            e = Engine(launcher[assoc], "launcher", assoc)
            if e.valid():
                return e, candidates
        for e in candidates:
            if "%d.%d" % (e.major, e.minor) == assoc:
                return e, candidates
    if project.kind == "plugin":
        want = str(project.descriptor.get("EngineVersion", "") or "")
        for e in candidates:
            if want.startswith("%d.%d" % (e.major, e.minor)):
                return e, candidates
    return None, candidates


def engine_version_problems(project, override_root=None):
    """[(Build.version path, what is wrong with it)] for the engine folders this project points at (the folder given
    with --engine, the one registered or installed for its EngineAssociation) whose version file is there but
    cannot be read. Such a folder is not taken as the engine (Engine.valid), and setup says why."""
    roots = [override_root] if override_root else []
    assoc = (project.association or "").strip()
    if assoc and not override_root and ("/" in assoc or "\\" in assoc):
        roots.append(os.path.normpath(os.path.join(project.dir, os.path.expanduser(assoc))))
    if assoc and not override_root:
        for table in (_registered_builds(), _launcher_installs()):
            if assoc in table:
                roots.append(table[assoc])
    out = []
    for root in roots:
        e = Engine(root, "path")
        if e.version_problem and os.path.isdir(os.path.join(e.root, "Engine")) and \
                (e.version_file, e.version_problem) not in out:
            out.append((e.version_file, e.version_problem))
    return out


# =========================================================================== source scan

# Strings and comments are blanked before matching so Category="Server" or a commented-out UPROPERTY never count.
_STRIP_RE = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])\'|/\*.*?\*/|//[^\n]*', re.S)
_MACRO_RE = re.compile(r"\b(UPROPERTY|UFUNCTION)\s*\(")
_DOREP_RE = re.compile(r"\bDOREPLIFETIME\w*\s*\(")
REP_PROPERTY_SPECIFIERS = ("replicated", "replicatedusing")
RPC_SPECIFIERS = ("server", "client", "netmulticast")


def _strip_code(text):
    return _STRIP_RE.sub(lambda m: '""' if m.group(0)[:1] in "\"'" else " ", text)


def _specifier_names(args):
    """Lower-cased top-level specifier names of a UPROPERTY/UFUNCTION argument list (meta=(...) contents skipped)."""
    names, depth, token = set(), 0, []
    for ch in args + ",":
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            name = "".join(token).split("=")[0].strip().lower()
            if name:
                names.add(name)
            token = []
            continue
        if depth == 0 and ch != ")":
            token.append(ch)
    return names


def replication_counts(text):
    """(replicated properties, RPCs, DOREPLIFETIME lines) declared in one C++ file."""
    text = _strip_code(text)
    props = rpcs = 0
    for m in _MACRO_RE.finditer(text):
        depth, i, end = 1, m.end(), min(len(text), m.end() + 2000)
        while i < end and depth:
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
        names = _specifier_names(text[m.end():i - 1])
        if m.group(1) == "UPROPERTY":
            props += 1 if names & set(REP_PROPERTY_SPECIFIERS) else 0
        elif names & set(RPC_SPECIFIERS):
            rpcs += 1
    return props, rpcs, len(_DOREP_RE.findall(text))


def plugin_kinds(project_dir):
    """(vendor, game_features): folders of Marketplace/Fab-installed plugins in the project (their code says nothing
    about this game) and of Game Feature plugins (Plugins/GameFeatures/*, Lyra-style: the game's own gameplay code)."""
    vendor, features = [], []
    for dirpath, dirs, files in os.walk(os.path.join(project_dir, "Plugins")):
        uplugins = [f for f in files if f.lower().endswith(".uplugin")]
        if not uplugins:
            dirs[:] = [d for d in dirs if d not in ("Intermediate", "Binaries", "Content", "Resources", ".git")]
            continue
        dirs[:] = []                                 # plugins do not nest
        # A malformed descriptor (trailing comma, empty file) is the project's own plugin: count it like one.
        desc = _load_json_quiet(os.path.join(dirpath, uplugins[0]), {}) or {}
        if not isinstance(desc, dict):
            desc = {}
        folder = os.path.abspath(dirpath)
        if desc.get("MarketplaceURL") or desc.get("FabURL") or desc.get("Installed") is True:
            vendor.append(folder)
        elif "BuiltInInitialFeatureState" in desc or \
                "gamefeatures" in [p.lower() for p in os.path.relpath(folder, project_dir).split(os.sep)]:
            features.append(folder)
    return vendor, features


def third_party_plugin_dirs(project_dir):
    """Folders of Marketplace/Fab-installed plugins in the project."""
    return plugin_kinds(project_dir)[0]


def _under(path, parent):
    """True if path is parent or inside it (case-insensitive on Windows)."""
    c = os.path.normcase(os.path.normpath(os.path.abspath(path)))
    p = os.path.normcase(os.path.normpath(os.path.abspath(parent)))
    return c == p or c.startswith(p.rstrip(os.sep) + os.sep)


def _source_files(root, exts=(".h", ".cpp", ".cs"), limit=4000):
    out = []
    for base in (os.path.join(root, "Source"), os.path.join(root, "Plugins")):
        for dirpath, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in ("Intermediate", "Binaries", "ThirdParty", ".git")]
            for name in files:
                if name.endswith(exts):
                    out.append(os.path.join(dirpath, name))
                    if len(out) >= limit:
                        return out
    return out


def targets(project):
    out = []
    for path in sorted(glob.glob(os.path.join(glob.escape(project.dir), "Source", "*.Target.cs"))):
        text = util.read_text(path, "") or ""
        m = re.search(r"Type\s*=\s*TargetType\.(\w+)", text)
        name = os.path.basename(path)[: -len(".Target.cs")]
        out.append(OrderedDict([("name", name), ("type", m.group(1) if m else "Game")]))
    return out


def build_cs_deps(module_dir):
    deps = []
    for path in glob.glob(os.path.join(glob.escape(module_dir), "*.Build.cs")):
        text = util.read_text(path, "") or ""
        for block in re.findall(r"(?:Public|Private)DependencyModuleNames\.AddRange\s*\(\s*new\s+string\s*\[\s*\]\s*\{([^}]*)\}", text):
            deps.extend(re.findall(r'"([^"]+)"', block))
        deps.extend(re.findall(r'(?:Public|Private)DependencyModuleNames\.Add\s*\(\s*"([^"]+)"', text))
    return sorted(set(deps))


def scan_code(project):
    """Returns dict: lang, replication_hits (the game's own code: Source/ and Game Feature plugins), replicated_props,
    rpcs, plugin_replication_hits (the project's other plugins; Marketplace/Fab plugins are ignored), deps (all
    modules), iris, push_model, repgraph."""
    files = _source_files(project.dir)
    has_modules = bool(project.modules()) or any(f.endswith(".Build.cs") for f in files)
    iris, push, repgraph = False, False, False
    vendor, game_features = plugin_kinds(project.dir)
    own_dirs = [os.path.join(project.dir, "Source")] + game_features
    # [props, rpcs, doreps] for the project's Source/ and for its own (non-marketplace) plugins
    own, plug = [0, 0, 0], [0, 0, 0]
    deps = set()
    for path in files:
        text = util.read_text(path, "") or ""
        if path.endswith(".cs"):
            if re.search(r"bUseIris\s*=\s*true", text):
                iris = True
            if re.search(r"bWithPushModel\s*=\s*true", text):
                push = True
            if path.endswith(".Build.cs"):
                deps.update(build_cs_deps(os.path.dirname(path)))
            continue
        if any(_under(path, d) for d in own_dirs):
            bucket = own
        elif any(_under(path, v) for v in vendor):
            bucket = None
        else:
            bucket = plug
        if bucket is not None:
            for i, n in enumerate(replication_counts(text)):
                bucket[i] += n
        if "MARK_PROPERTY_DIRTY" in text or "bIsPushBased" in text:
            push = True
    ini = _config_text(project)
    if re.search(r"net\.Iris\.UseIrisReplication\s*=\s*1", ini):
        iris = True
    if re.search(r"net\.IsPushModelEnabled\s*=\s*1", ini):
        push = True
    if "ReplicationGraph" in ini or "ReplicationGraph" in deps:
        repgraph = True
    lang = "hybrid" if has_modules else "bp"
    # A replicated property is declared in the header and registered with DOREPLIFETIME in the .cpp: count it once.
    props = max(own[0], own[2])
    return {"lang": lang, "replication_hits": props + own[1], "replicated_props": props, "rpcs": own[1],
            "plugin_replication_hits": max(plug[0], plug[2]) + plug[1], "deps": sorted(deps),
            "iris": iris, "push_model": push, "repgraph": repgraph}


def _config_text(project):
    parts = []
    for name in ("DefaultEngine.ini", "DefaultGame.ini"):
        parts.append(util.read_text(os.path.join(project.dir, "Config", name), "") or "")
    return "\n".join(parts)


def guess_network(project, code, tgts):
    """Suggested game.mode/net.topology/net.backend from evidence (always confirmed by the wizard)."""
    plugins = set(project.enabled_plugins())
    ini = _config_text(project)
    has_server_target = any(t["type"] == "Server" for t in tgts)
    backend = "none"
    if plugins & {"OnlineSubsystemEOS", "OnlineServicesEOS", "OnlineServicesEOSGS", "EOSShared"} or "OnlineSubsystemEOS" in ini:
        backend = "eos"
    elif plugins & {"OnlineSubsystemSteam", "SteamSockets"} or "OnlineSubsystemSteam" in ini:
        backend = "steam"
    # Only the game's own code (Source/, Game Feature plugins) can make a game "multi": one network-ready plugin or an
    # online backend (Steam achievements, EOS leaderboards) is common in single-player games, so the backend never
    # counts and other plugins only tip a borderline case. Single-player code has no reason to declare replication,
    # so a replicated property next to an RPC, 3+ replicated properties or 2+ RPCs of the game's own are enough.
    props = code.get("replicated_props", code["replication_hits"])
    rpcs = code.get("rpcs", 0)
    plugin_hits = code.get("plugin_replication_hits", 0)
    score = props + 2 * rpcs + (1 if plugin_hits >= 3 else 0)
    multi = has_server_target or (props >= 1 and rpcs >= 1) or props >= 3 or rpcs >= 2 or \
        (props + rpcs >= 2 and plugin_hits >= 3)
    evidence = score + (20 if has_server_target else 0)
    mode = "multi" if multi else ("single_online" if backend != "none" else "single")
    topology = ""
    if mode == "multi":
        topology = "dedicated" if has_server_target else "listen"
    reasons = []
    if has_server_target:
        reasons.append("a Server target")
    if props or rpcs:
        reasons.append("%d replicated properties and %d RPCs in Source/" % (props, rpcs))
    if plugin_hits:
        reasons.append("%d replication hits in the project's own plugins" % plugin_hits)
    return {"mode": mode, "topology": topology, "backend": backend, "evidence": evidence,
            "reason": ", ".join(reasons)}


FEATURE_SIGNALS = OrderedDict([
    ("gas", {"plugins": ["GameplayAbilities"], "deps": ["GameplayAbilities"]}),
    ("ai", {"plugins": ["StateTree", "GameplayStateTree", "MassAI", "SmartObjects"], "deps": ["AIModule", "NavigationSystem", "GameplayTasks"]}),
    ("statetree", {"plugins": ["StateTree", "GameplayStateTree"], "deps": ["StateTreeModule"]}),
    ("mass", {"plugins": ["MassGameplay", "MassAI", "MassEntity"], "deps": ["MassEntity"]}),
    ("enhanced_input", {"plugins": ["EnhancedInput"], "deps": ["EnhancedInput"]}),
    ("commonui", {"plugins": ["CommonUI"], "deps": ["CommonUI"]}),
    ("ui", {"plugins": ["CommonUI", "ModelViewViewModel"], "deps": ["UMG", "Slate", "SlateCore", "CommonUI"]}),
    ("pcg", {"plugins": ["PCG"], "deps": ["PCG"]}),
    ("world", {"plugins": ["PCG", "Water", "Landmass"], "deps": []}),
    ("niagara", {"plugins": [], "deps": ["Niagara"]}),
    ("metasounds", {"plugins": ["Metasound"], "deps": ["MetasoundEngine"]}),
    ("animation", {"plugins": ["PoseSearch", "ControlRig", "IKRig", "Chooser", "MotionWarping"],
                   "deps": ["AnimGraphRuntime", "ControlRig", "PoseSearch", "MotionWarping"]}),
    ("game_features", {"plugins": ["GameFeatures", "ModularGameplay"], "deps": ["GameFeatures", "ModularGameplay"]}),
    ("sequencer", {"plugins": ["MovieRenderPipeline", "MoviePipelineMaskRenderPass", "MovieRenderPipelineCore"],
                   "deps": ["LevelSequence", "MovieScene", "MovieSceneTracks", "MovieRenderPipelineCore",
                            "MovieRenderPipelineRenderPasses", "MovieRenderPipelineSettings"]}),
    ("xr", {"plugins": ["OpenXR", "OculusXR", "SteamVR"], "deps": ["HeadMountedDisplay", "OpenXRHMD"]}),
])


def guess_features(project, code):
    plugins = set(project.enabled_plugins())
    deps = set(code.get("deps", []))
    feats = []
    for feat, sig in FEATURE_SIGNALS.items():
        if plugins & set(sig["plugins"]) or deps & set(sig["deps"]):
            feats.append(feat)
    if "game_features" not in feats and os.path.isdir(os.path.join(project.dir, "Plugins", "GameFeatures")):
        feats.append("game_features")
    if "localization" not in feats and os.path.isdir(os.path.join(project.dir, "Content", "Localization")):
        feats.append("localization")
    if "sequencer" not in feats and any(
            os.path.isdir(os.path.join(project.dir, "Content", d)) for d in ("Cinematics", "Sequences")):
        feats.append("sequencer")
    if project.kind == "game" and "ui" not in feats:
        feats.append("ui")        # nearly every game has UI; the wizard can untick it
    platforms_dir = os.path.join(project.dir, "Config")
    if any(os.path.isdir(os.path.join(platforms_dir, p)) for p in ("Android", "IOS")) or \
            set(project.target_platforms()) & {"Android", "IOS"}:
        feats.append("mobile")
    return feats


def declared_platforms(project):
    """Platforms the project itself names (.uproject TargetPlatforms, Config/<Platform>/ folders), maybe none."""
    found = list(project.target_platforms())
    cfg = os.path.join(project.dir, "Config")
    for name in ("Windows", "Mac", "Linux", "Android", "IOS"):
        if os.path.isdir(os.path.join(cfg, name)) and name not in found:
            found.append(name)
    return found


def platforms(project):
    """declared_platforms(), else this machine's platform."""
    return declared_platforms(project) or (
        ["Win64"] if util.IS_WINDOWS else ["Mac"] if sys.platform == "darwin" else ["Linux"])


# =========================================================================== VCS / workspace

OFFLINE = False     # set by the CLI for --offline runs: p4 is never called, not even to find the workspace root


def vcs(start_dir):
    """Returns (kind, root). Walks up from start_dir."""
    d = os.path.abspath(start_dir)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return "git", d
        if os.path.isdir(os.path.join(d, ".plastic")):
            return "plastic", d
        if os.path.isdir(os.path.join(d, ".svn")):
            return "svn", d
        for p4name in (os.environ.get("P4CONFIG") or ".p4config", ".p4config", "p4config.txt"):
            if os.path.isfile(os.path.join(d, p4name)):
                return "perforce", d
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    if os.environ.get("P4CLIENT") or os.environ.get("P4PORT"):
        return "perforce", os.path.abspath(start_dir)
    if util.which("p4") and not OFFLINE:
        try:
            kw = {"creationflags": 0x08000000} if util.IS_WINDOWS else {}
            out = subprocess.run(["p4", "-ztag", "-F", "%clientRoot%", "info"], cwd=start_dir,
                                 env=vcs_mod._p4_env(start_dir), timeout=4,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **kw).stdout
            out = vcs_mod.decode_output(out).strip()
            if out:
                s_abs = os.path.abspath(start_dir).lower().rstrip(os.sep)
                r_abs = os.path.abspath(out).lower().rstrip(os.sep)
                if s_abs == r_abs or s_abs.startswith(r_abs + os.sep):
                    return "perforce", os.path.abspath(out)
        except (OSError, subprocess.SubprocessError):
            pass
    return "none", ""


# Bounded walks for "which other projects live under this folder" (never descends into these).
SCAN_SKIP_DIRS = ("engine", "intermediate", "saved", "binaries", "deriveddatacache", "node_modules")
SCAN_MAX_DEPTH = 4
SCAN_MAX_DIRS = 5000            # folders listed
SCAN_MAX_ENTRIES = 250000       # names seen (art folders hold many files; listing them is cheap)


def _walk_bounded(root, extra_skip=(), stop_at_projects=True, status=None):
    """Yield (dirpath, dirs, files) under root breadth-first, so projects a level or two down are found before deep
    asset trees: depth <= SCAN_MAX_DEPTH, skipping build/VCS folders, at most SCAN_MAX_DIRS folders and
    SCAN_MAX_ENTRIES names. With stop_at_projects, folders holding a .uproject are not descended into.
    status["complete"] becomes False when a limit stopped the walk early: "nothing found" then means "unknown"."""
    root = os.path.normpath(os.path.abspath(root))
    skip = set(SCAN_SKIP_DIRS) | set(d.lower() for d in extra_skip)
    if status is None:
        status = {}
    status["complete"] = True
    queue = deque([(root, 0)])
    listed = seen = 0
    while queue:
        if listed >= SCAN_MAX_DIRS or seen >= SCAN_MAX_ENTRIES:
            status["complete"] = False
            return
        dirpath, depth = queue.popleft()
        listed += 1
        dirs, files = [], []
        try:
            with os.scandir(dirpath) as it:
                for entry in it:
                    try:
                        is_dir = entry.is_dir() and not entry.is_symlink()
                    except OSError:
                        is_dir = False
                    (dirs if is_dir else files).append(entry.name)
        except OSError:
            continue
        seen += len(dirs) + len(files)
        dirs.sort()
        files.sort()
        yield dirpath, dirs, files
        if (stop_at_projects and any(f.lower().endswith(".uproject") for f in files)) or depth >= SCAN_MAX_DEPTH:
            continue
        for d in dirs:
            if d.lower() not in skip and not d.startswith("."):
                queue.append((os.path.join(dirpath, d), depth + 1))


def root_plugins(root, project=None):
    """Paths of .uplugin files directly in root (a plugin project at the root of its repository) other than
    project's own. Plugins deeper down belong to a game's Plugins/ folder and are part of that game."""
    own = os.path.normcase(os.path.abspath(project.path)) if project is not None else ""
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    out = []
    for name in names:
        path = os.path.join(root, name)
        if name.lower().endswith(".uplugin") and os.path.isfile(path) and \
                os.path.normcase(os.path.abspath(path)) != own:
            out.append(path)
    return out


def scan_other_projects(root, project, engine=None):
    """(paths of .uproject files under root other than this project's, plus a plugin project's .uplugin directly in
    root, complete). complete is False when the bounded scan stopped early (huge repository): an empty list then does
    not prove there are no other projects."""
    extra = ()
    if engine is not None and _under(root, engine.root):
        extra = ("Templates", "FeaturePacks", "Samples")      # stock engine content, never set up as a game
    own = os.path.normcase(project.path)
    # a plugin at the root opens its agents in its own folder, the root: it counts whether it is set up yet or not
    out, status = root_plugins(root, project), {}
    for dirpath, _dirs, files in _walk_bounded(root, extra, status=status):
        for name in files:
            path = os.path.join(dirpath, name)
            if name.lower().endswith(".uproject") and os.path.normcase(os.path.abspath(path)) != own:
                out.append(path)
    return out, status["complete"]


def other_projects(root, project, engine=None):
    """Paths of .uproject files under root other than this project's (bounded scan; see scan_other_projects)."""
    return scan_other_projects(root, project, engine)[0]


def too_broad_root(path):
    """True for the user's home folder, any folder above it, and drive / filesystem roots: agents' user-level settings
    (~/.claude, ~/.codex, ...) live there, so they are never a workspace (e.g. a dotfiles git repo at home)."""
    p = os.path.normpath(os.path.abspath(path))
    if os.path.dirname(p) == p:
        return True
    home = util.home()
    return bool(home) and home != "~" and _under(home, p)


def root_candidate(project, vcs_root, engine):
    """The shared root agents could be opened in (engine tree for in-tree projects, else a VCS root at most 3 levels
    up), or '' when only the project folder makes sense. Never the home folder or a drive root."""
    pdir = project.dir
    if engine is not None and _under(pdir, engine.root) and not _under(engine.root, pdir) and \
            not too_broad_root(engine.root):
        return engine.root
    if vcs_root and _under(pdir, vcs_root) and not _under(vcs_root, pdir) and not too_broad_root(vcs_root):
        # Avoid absurd roots (e.g. a P4 client root that is a whole drive with many projects)
        if len(os.path.relpath(pdir, vcs_root).split(os.sep)) <= 3:
            return os.path.abspath(vcs_root)
    return ""


def workspace_root(project, vcs_root, engine):
    """Where agents are opened: the shared root from root_candidate() unless other Unreal projects live under it (they
    would overwrite each other's root AGENTS.md, .mcp.json, ...) or another project (e.g. a plugin at the root of its
    repository) is already set up there, else the project dir."""
    root = root_candidate(project, vcs_root, engine)
    if root:
        others, complete = scan_other_projects(root, project, engine)
        # a scan cut short by a huge repo proves nothing: stay in the project folder
        if complete and not others and not setups_at(root, project):
            return root
    return project.dir


def _saved_workspace(project_dir):
    """Absolute workspace a set-up project uses (AgentKit/manifest.json, else project.json answers), or ''."""
    agentkit = os.path.join(project_dir, "AgentKit")
    rel = None
    manifest = _load_json_quiet(os.path.join(agentkit, "manifest.json"), None)
    if isinstance(manifest, dict) and "workspace" in manifest:
        rel = manifest.get("workspace")
    if rel is None:
        data = _load_json_quiet(os.path.join(agentkit, "project.json"), None)
        if not isinstance(data, dict):
            return ""
        answers = data.get("answers")
        rel = answers.get("workspace") if isinstance(answers, dict) else None
    if not isinstance(rel, str):
        rel = "."
    return os.path.normpath(os.path.join(project_dir, rel or "."))


def _norm(path):
    return os.path.normcase(os.path.normpath(os.path.abspath(path)))


def _strictly_under(path, parent):
    """True if path is inside parent but not parent itself."""
    return _under(path, parent) and _norm(path) != _norm(parent)


def _project_files(dirpath, files=None):
    """Sorted .uproject/.uplugin names in dirpath (or ['AgentKit'] for a set-up folder without one)."""
    if files is None:
        try:
            files = os.listdir(dirpath)
        except OSError:
            files = []
    return sorted(f for f in files if f.lower().endswith((".uproject", ".uplugin"))) or ["AgentKit"]


def _setups_under(root, own_dir, status=None):
    """[(project dir, project file names, absolute saved workspace)] of every project under root (root included) set
    up with AgentKit, except the one in own_dir (bounded scan, see _walk_bounded)."""
    own = _norm(own_dir)
    out = []
    # Plugin projects inside a game (Game/Plugins/X) can be set up too, so descend into projects' Plugins/.
    skip = ("Content", "Source", "Config", "Build", "Platforms", "AgentKit")
    for dirpath, dirs, files in _walk_bounded(root, skip, stop_at_projects=False, status=status):
        if "AgentKit" not in dirs or _norm(dirpath) == own:
            continue
        theirs = _saved_workspace(dirpath)
        if theirs:
            out.append((dirpath, _project_files(dirpath, files), theirs))
    return out


def setups_at(root, project):
    """[(project dir, project file names)] of other projects under root already set up with agents opened in root."""
    return [(d, names) for d, names, theirs in _setups_under(root, project.dir) if _norm(theirs) == _norm(root)]


# Instruction files agents load from parent folders too: Codex concatenates AGENTS.md from the git root down to the
# folder it runs in, Claude Code reads every parent CLAUDE.md (which imports @AGENTS.md), Gemini CLI searches upward.
ROOT_INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")


def root_instruction_files(folder):
    """The ROOT_INSTRUCTION_FILES present in folder."""
    return [n for n in ROOT_INSTRUCTION_FILES if os.path.isfile(os.path.join(folder, n))]


def _scan_top(det, ws):
    """Highest shared root (VCS root, detected shared root, in-tree engine root) strictly above ws, or ''."""
    tops = [det.vcs_root, getattr(det, "root_candidate", "")]
    if det.engine is not None and _under(det.project.dir, det.engine.root):
        tops.append(det.engine.root)
    tops = [t for t in tops if t and _strictly_under(ws, t) and not too_broad_root(t)]
    return min(tops, key=lambda t: len(_norm(t))) if tops else ""


def ancestor_setups(det, workspace_dir):
    """Other projects set up with AgentKit whose workspace is a parent folder of workspace_dir: agents opened in
    workspace_dir load their root instruction files too (see ROOT_INSTRUCTION_FILES). Returns
    [(project dir, project file names, their workspace)]. This project's own earlier workspace is not listed (the
    same run cleans it up). Bounded scans; best effort."""
    ws = os.path.normpath(os.path.abspath(workspace_dir))
    own = _norm(det.project.dir)
    found = OrderedDict()
    # project folders that are parents of the workspace (a plugin repo's root, a game holding this plugin project)
    d = ws
    while os.path.dirname(d) != d:
        d = os.path.dirname(d)
        if _norm(d) != own and os.path.isdir(os.path.join(d, "AgentKit")):
            theirs = _saved_workspace(d)
            if theirs and _strictly_under(ws, theirs):
                found[_norm(d)] = (d, _project_files(d), theirs)
    # projects elsewhere in the repository / engine tree set up with agents opened in a shared parent folder
    top = _scan_top(det, ws)
    for qdir, names, theirs in (_setups_under(top, det.project.dir) if top else []):
        if _strictly_under(ws, theirs) and _norm(qdir) not in found:
            found[_norm(qdir)] = (qdir, names, theirs)
    return list(found.values())


def projects_below(det, workspace_dir):
    """Other Unreal projects in folders strictly below workspace_dir that do not open their agents there (set up in
    their own folder, or not set up yet): agents opened in them load this workspace's root instruction files too.
    Plugins inside a game project folder belong to it and only count when they were set up themselves.
    Returns [(project dir, project file names)]. Bounded scans; best effort."""
    ws = os.path.normpath(os.path.abspath(workspace_dir))
    found = OrderedDict()
    for path in scan_other_projects(ws, det.project, det.engine)[0]:
        qdir = os.path.dirname(os.path.abspath(path))
        theirs = _saved_workspace(qdir)
        if _norm(qdir) == _norm(ws) or (theirs and not _strictly_under(theirs, ws)):
            continue        # shares this workspace (workspace_conflicts) or opens its agents above it
        found.setdefault(_norm(qdir), (qdir, _project_files(qdir)))
    for qdir, names, theirs in _setups_under(ws, det.project.dir):
        if _norm(qdir) != _norm(ws) and _strictly_under(theirs, ws):
            found.setdefault(_norm(qdir), (qdir, names))
    return list(found.values())


def rerun_command(project_dir):
    return os.path.join(project_dir, "AgentKit", "agentkit.cmd" if util.IS_WINDOWS else "agentkit")


def _files_text(folder):
    names = root_instruction_files(folder)
    return ", ".join(names) if names else "its agent files"


def nested_workspace_warnings(det, workspace_dir):
    """Human-readable warnings (empty when none) about AgentKit workspaces nested in each other: agents opened in this
    workspace also load another project's root guide, or agents opened in other projects below it load this one.
    Nothing is overwritten, so these never stop setup."""
    ws = os.path.normpath(os.path.abspath(workspace_dir))
    out = []
    for qdir, names, theirs in ancestor_setups(det, ws):
        text = ("%s (%s) is set up with agents opened in %s, a parent folder of this workspace. Agents opened in %s "
                "also load %s from there: %s's guide, with its own project facts, rules and uak paths. "
                % (qdir, ", ".join(names), theirs, ws, _files_text(theirs), names[0].rsplit(".", 1)[0]))
        if _norm(qdir) == _norm(theirs):
            text += ("That folder is its project folder, so its files stay there; re-run %s once so its guide tells "
                     "agents working in other projects' folders to follow their own AGENTS.md." % rerun_command(qdir))
        else:
            text += ("To fix it, re-run %s and choose its project folder as the workspace: that moves its files out "
                     "of %s." % (rerun_command(qdir), theirs))
        out.append(text)
    at_ws = _saved_workspace(ws)        # '' unless a project in the workspace folder itself is set up
    if _norm(ws) != _norm(det.project.dir) and not (at_ws and _norm(at_ws) == _norm(ws)):
        # a plugin project at this workspace root (set up there, it is a workspace conflict instead) opens its agents
        # in its own folder, this workspace
        for path in root_plugins(ws, det.project):
            out.append("%s, an Unreal plugin project, lives in this workspace %s, which is its own project folder. "
                       "Agents opened there for the plugin load this project's guide, and setting the plugin up "
                       "stops (exit 4) because its agent files would overwrite this project's. To keep them apart, "
                       "re-run setup and choose this project's folder %s as the workspace (that moves these files "
                       "out of %s)." % (os.path.basename(path), ws, det.project.dir, ws))
    below = projects_below(det, ws)
    if below:
        listed = ", ".join("%s (%s)" % (util.relposix(d, ws), ", ".join(n)) for d, n in below[:6])
        if len(below) > 6:
            listed += ", ..."
        text = ("%d other Unreal project(s) live below this workspace: %s. Agents opened in their folders also load "
                "this project's root guide (%s) from %s; it tells them to follow their own project's AGENTS.md "
                "instead. " % (len(below), listed, ", ".join(root_instruction_files(ws) or ["AGENTS.md"]), ws))
        if _norm(ws) == _norm(det.project.dir):
            text += "If you open agents in those folders, set those projects up there too so each has its own guide."
        else:
            text += ("To keep them apart, re-run setup and choose this project's folder %s as the workspace (that "
                     "moves these files out of %s)." % (det.project.dir, ws))
        out.append(text)
    return out


def workspace_conflicts(det, workspace_dir):
    """Other projects under workspace_dir already set up with AgentKit at that same workspace root (their root files
    would be overwritten). Returns human-readable strings; empty when there is no conflict. When the bounded scan of a
    shared root is cut short (huge repository) the answer is unknown, which is reported as a conflict too, unless
    this project already uses that workspace (it was accepted, with --force if needed, on an earlier run)."""
    ws = _norm(workspace_dir)
    own = _norm(det.project.dir)
    out, status = [], {}
    for dirpath, names, theirs in _setups_under(workspace_dir, det.project.dir, status=status):
        if _norm(theirs) != ws:
            continue
        rel = util.relposix(dirpath, workspace_dir)
        out.append("%s (%s) is already set up with agents opened in %s" % (rel, ", ".join(names), workspace_dir))
    if not status.get("complete", True) and ws != own and \
            os.path.normcase(_saved_workspace(det.project.dir) or det.project.dir) != ws:
        out.append("%s is too large to check for other projects already set up there (stopped after %d folders / %d "
                   "names within %d levels). If no other Unreal project opens its agents there, pass --force once; "
                   "later runs of this project will not ask again" % (
                       workspace_dir, SCAN_MAX_DIRS, SCAN_MAX_ENTRIES, SCAN_MAX_DEPTH))
    return out


# =========================================================================== running editor

def editor_running(project):
    """True if an editor process appears to have this project open (best effort)."""
    try:
        if util.IS_WINDOWS:
            kw = {"creationflags": 0x08000000}
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=8, **kw).stdout.decode("utf-8", "replace")
            if not re.search(r'"(UnrealEditor|UE4Editor)\.exe"', out):
                return False
            # Narrow down via command lines: PowerShell Get-CimInstance first (Win11 24H2 removed wmic), wmic fallback.
            try:
                ps_script = ("Get-CimInstance -ClassName Win32_Process -Filter "
                             "\"Name='UnrealEditor.exe' OR Name='UE4Editor.exe'\" | "
                             "Select-Object -ExpandProperty CommandLine")
                cmd = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8, **kw)
                text = cmd.stdout.decode("utf-8", "replace")
                if cmd.returncode == 0 and text.strip():
                    return project.filename.lower() in text.lower() or project.name.lower() in text.lower()
            except (OSError, subprocess.SubprocessError):
                pass
            if util.which("wmic"):
                try:
                    cmd = subprocess.run(["wmic", "process", "where", "name like '%Editor.exe'", "get", "CommandLine"],
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8,
                                         **kw).stdout.decode("utf-8", "replace")
                    if cmd.strip():
                        return project.filename.lower() in cmd.lower() or project.name.lower() in cmd.lower()
                except (OSError, subprocess.SubprocessError):
                    pass
            return True
        out = subprocess.run(["ps", "-ax", "-o", "command"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=8).stdout.decode("utf-8", "replace")
        return any(("UnrealEditor" in line or "UE4Editor" in line) and project.filename in line for line in out.splitlines())
    except (OSError, subprocess.SubprocessError):
        return False


# =========================================================================== bundle

class Detection(object):
    """Everything detected about one project, consumed by profile.build_facts and the wizard."""

    def __init__(self, project, engine, engine_candidates, code, net, features, vcs_kind, vcs_root, workspace,
                 root_candidate=None, other_projects=None, others_complete=True, root_setups=None):
        self.project = project
        self.engine = engine
        self.engine_candidates = engine_candidates
        self.code = code
        self.net = net
        self.features = features
        self.vcs = vcs_kind
        self.vcs_root = vcs_root
        self.workspace = workspace
        # Shared root agents could be opened in ('' = none) and other .uproject files found under it
        self.root_candidate = workspace if root_candidate is None and workspace != project.dir else (root_candidate or "")
        self.other_projects = list(other_projects or [])
        # False when the scan for other projects under root_candidate was cut short (huge repo): workspace is then
        # the project folder, since "no other projects" could not be confirmed
        self.others_complete = others_complete
        # [(project dir, project file names)] of other projects already set up with agents opened in root_candidate
        self.root_setups = list(root_setups or [])
        self.targets = targets(project)
        self.platforms = platforms(project)

    def summary(self):
        e = self.engine
        return OrderedDict([
            ("project", self.project.name), ("kind", self.project.kind), ("path", self.project.path),
            ("engine", e.version if e else "not found"), ("engine_root", e.root if e else ""),
            ("engine_kind", e.kind if e else ""), ("native_mcp", bool(e and e.has_native_mcp)),
            ("lang", self.code["lang"]), ("modules", [m["name"] for m in self.project.modules()]),
            ("targets", [t["name"] + ":" + t["type"] for t in self.targets]),
            ("suggested_game_mode", self.net["mode"]), ("net_evidence", self.net.get("reason") or "none"),
            ("net_topology", self.net["topology"]),
            ("net_backend", self.net["backend"]), ("iris", self.code["iris"]),
            ("features", self.features), ("vcs", self.vcs), ("workspace", self.workspace),
        ])


def detect(project, engine_root=None):
    engine, candidates = resolve_engine(project, engine_root)
    code = scan_code(project)
    tgts = targets(project)
    net = guess_network(project, code, tgts)
    feats = guess_features(project, code)
    vkind, vroot = vcs(project.dir)
    root = root_candidate(project, vroot, engine)
    others, complete = scan_other_projects(root, project, engine) if root else ([], True)
    taken = setups_at(root, project) if root else []
    ws = root if root and complete and not others and not taken else project.dir
    return Detection(project, engine, candidates, code, net, feats, vkind, vroot, ws, root, others, complete, taken)
