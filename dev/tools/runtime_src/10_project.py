# ---------------------------------------------------------------------------
# plugins (which plugins the editor gets, resolved like FPluginManager)
# ---------------------------------------------------------------------------

# Folders that never hold a plugin descriptor; skipping them keeps the engine scan to ~1000 folders.
PLUGIN_SCAN_PRUNE = frozenset(("intermediate", "binaries", "content", "source", "resources"))
PLUGIN_SCAN_MAX_DIRS = 20000
_UPLUGIN_INDEX = {}         # normcased Plugins dir -> {lower name: (name, .uplugin path)}
_UPLUGIN_DESCRIPTORS = {}   # normcased .uplugin path -> dict, or None when unreadable
_JSON_TRAILING_COMMA = _rx(r'("(?:\\.|[^"\\])*")|,(\s*[}\]])')


def read_json_lenient(path):
    """read_json that also takes the trailing commas the engine's JSON reader accepts (dozens of engine
    .uplugin files have them)."""
    text = read_text(path)
    try:
        return json.loads(text)
    except ValueError:
        return json.loads(_JSON_TRAILING_COMMA.sub(lambda m: m.group(1) or m.group(2), text))


def find_uplugins(plugins_dir, max_dirs=PLUGIN_SCAN_MAX_DIRS):
    """{lower name: (name, path)} for the .uplugin files under plugins_dir, found the way
    FPluginManager::FindPluginsInDirectory does: one descriptor per folder, nothing below a plugin's own folder.
    The walk is bounded and cached per process."""
    key = os.path.normcase(os.path.abspath(plugins_dir))
    found = _UPLUGIN_INDEX.get(key)
    if found is not None:
        return found
    found = {}
    visited = 0
    for dirpath, dirnames, filenames in os.walk(plugins_dir):
        visited += 1
        if visited > max_dirs:
            break
        hits = sorted(f for f in filenames if f.lower().endswith(".uplugin"))
        if hits:
            name = hits[0][:-len(".uplugin")]
            found.setdefault(name.lower(), (name, os.path.join(dirpath, hits[0])))
            del dirnames[:]
            continue
        dirnames[:] = sorted(d for d in dirnames if d.lower() not in PLUGIN_SCAN_PRUNE and not d.startswith("."))
    _UPLUGIN_INDEX[key] = found
    return found


def uplugin_descriptor(path):
    """The parsed .uplugin at path, or None if it is missing or malformed (cached per process)."""
    key = os.path.normcase(os.path.abspath(path))
    if key not in _UPLUGIN_DESCRIPTORS:
        try:
            data = read_json_lenient(path)
        except (ValueError, OSError, IOError):
            data = None
        _UPLUGIN_DESCRIPTORS[key] = data if isinstance(data, dict) else None
    return _UPLUGIN_DESCRIPTORS[key]


def _ref_list(entry, key, legacy_key):
    value = entry.get(key) if key in entry else entry.get(legacy_key)
    return [str(x).lower() for x in value] if isinstance(value, list) else []


def plugin_reference_enabled(entry, target="Editor", platform=None):
    """FPluginReferenceDescriptor::IsEnabledForTarget/IsEnabledForPlatform for one .uproject or .uplugin
    "Plugins" entry: "Enabled": true and not filtered out by the allow/deny lists (UE4 names too)."""
    if not isinstance(entry, dict) or entry.get("Enabled") is not True:
        return False
    tgt = (target or "Editor").lower()
    allow = _ref_list(entry, "TargetAllowList", "WhitelistTargets")
    if (allow and tgt not in allow) or tgt in _ref_list(entry, "TargetDenyList", "BlacklistTargets"):
        return False
    plat = (platform or host_platform()).lower()
    allow = _ref_list(entry, "PlatformAllowList", "WhitelistPlatforms")
    if (allow or entry.get("HasExplicitPlatforms") is True) and plat not in allow:
        return False
    return plat not in _ref_list(entry, "PlatformDenyList", "BlacklistPlatforms")


class PluginResolver(object):
    """Which plugins the engine enables for a project and target, resolved the way
    FPluginManager::ConfigureEnabledPlugins does: the .uproject references, then plugins enabled by default
    (project plugins unless their .uplugin opts out, engine plugins that opt in, unless the .uproject sets
    DisableEnginePluginsByDefault), each with its .uplugin "Plugins" dependencies, transitively. So the bridge's
    PythonScriptPlugin (an AgentKitBridge dependency) and UE 5.8's (ModelContextProtocol -> ToolsetRegistry ->
    PythonScriptPlugin) count as enabled. One deliberate difference: an explicit "Enabled": false in the .uproject
    wins over a dependency; `blocked_by` names the plugins that need it so doctor can flag the conflict.
    Descriptors are found and read lazily, only as far as a question needs."""

    UPROJECT = ".uproject"
    BY_DEFAULT = "EnabledByDefault"

    def __init__(self, descriptor, project_dir, engine_root=None, target="Editor", platform=None):
        self.descriptor = descriptor if isinstance(descriptor, dict) else {}
        self.project_dir = project_dir
        self.engine_root = engine_root
        self.target = target
        self.platform = platform
        self.explicit = {}      # lower name -> first .uproject entry for it (later duplicates are ignored)
        plugins = self.descriptor.get("Plugins")
        for entry in plugins if isinstance(plugins, list) else []:
            name = str(entry.get("Name") or "").strip() if isinstance(entry, dict) else ""
            if name:
                self.explicit.setdefault(name.lower(), entry)
        self.enabled_by = {}    # lower name -> (name, UPROJECT | BY_DEFAULT | name of the plugin that needs it)
        self.blocked = {}       # lower name -> enabled plugins that depend on it although the .uproject disables it
        self._queue = []
        self._next = 0
        self._defaults_added = False
        self._project_index = None
        self._engine_index = None
        for entry in self.explicit.values():
            if plugin_reference_enabled(entry, target, platform):
                self._enable(str(entry["Name"]).strip(), self.UPROJECT)

    def explicitly_disabled(self, name):
        entry = self.explicit.get(name.lower())
        return entry is not None and entry.get("Enabled") is False

    def _enable(self, name, by):
        key = name.lower()
        if key in self.enabled_by:
            return
        if by != self.UPROJECT and self.explicitly_disabled(name):
            needers = self.blocked.setdefault(key, [])
            if by not in needers:
                needers.append(by)
            return
        self.enabled_by[key] = (name, by)
        self._queue.append(name)

    def _index_project(self):
        if self._project_index is None:
            dirs = [os.path.join(self.project_dir, "Plugins")]
            extra = self.descriptor.get("AdditionalPluginDirectories")
            for d in extra if isinstance(extra, list) else []:
                if isinstance(d, str) and d.strip():
                    dirs.append(os.path.join(self.project_dir, d.strip()))
            index = {}
            for d in dirs:
                for key, hit in find_uplugins(d).items():
                    index.setdefault(key, hit)
            self._project_index = index
        return self._project_index

    def _index_engine(self):
        if self._engine_index is None:
            self._engine_index = (find_uplugins(os.path.join(self.engine_root, "Engine", "Plugins"))
                                  if self.engine_root else {})
        return self._engine_index

    def locate(self, name):
        """(name, .uplugin path, "project" | "engine") for a plugin, or None if it is not on disk.
        A project plugin hides an engine plugin of the same name."""
        key = name.lower()
        hit = self._index_project().get(key)
        if hit:
            return hit[0], hit[1], "project"
        hit = self._index_engine().get(key)
        return (hit[0], hit[1], "engine") if hit else None

    def _expand(self):
        while self._next < len(self._queue):
            name = self._queue[self._next]
            self._next += 1
            hit = self.locate(name)
            deps = ((hit and uplugin_descriptor(hit[1])) or {}).get("Plugins")
            for dep in deps if isinstance(deps, list) else []:
                if not plugin_reference_enabled(dep, self.target, self.platform):
                    continue
                dep_name = str(dep.get("Name") or "").strip()
                if not dep_name or (dep.get("Optional") is True and self.locate(dep_name) is None):
                    continue
                self._enable(dep_name, name)

    def _add_defaults(self):
        if self._defaults_added:
            return
        self._defaults_added = True
        project, engine = self._index_project(), self._index_engine()
        engine_defaults = self.descriptor.get("DisableEnginePluginsByDefault") is not True
        for kind, index in (("project", project), ("engine", engine)):
            if kind == "engine" and not engine_defaults:
                continue
            for key in sorted(index):
                if key in self.explicit or key in self.enabled_by or (kind == "engine" and key in project):
                    continue
                name, path = index[key]
                desc = uplugin_descriptor(path)
                if desc is None:
                    continue
                flag = desc.get("EnabledByDefault")
                if (flag is True) if kind == "engine" else (flag is not False):
                    self._enable(name, self.BY_DEFAULT)
        self._expand()

    def resolve_all(self):
        self._expand()
        self._add_defaults()
        return self

    def is_enabled(self, name):
        """True if the target gets the plugin. Reads the engine's descriptors only when the .uproject and the
        chains below its own references do not already answer."""
        key = name.lower()
        self._expand()
        if key not in self.enabled_by and not self.explicitly_disabled(name):
            self._add_defaults()
        return key in self.enabled_by

    def blocked_by(self, name):
        """Enabled plugins that depend on `name` although the .uproject sets it "Enabled": false."""
        self.resolve_all()
        return list(self.blocked.get(name.lower(), []))

    def chain(self, name):
        """(names from the root down to `name`, UPROJECT | BY_DEFAULT | None) for an enabled plugin."""
        names, key, seen = [], name.lower(), set()
        while key in self.enabled_by and key not in seen:
            seen.add(key)
            plugin, by = self.enabled_by[key]
            names.insert(0, plugin)
            if by in (self.UPROJECT, self.BY_DEFAULT):
                return names, by
            key = by.lower()
        return names, None

    def describe(self, name, uproject_name=".uproject"):
        """One line on how an enabled plugin gets enabled."""
        names, root = self.chain(name)
        if not names:
            return "not enabled"
        where = ("enabled in %s" % uproject_name) if root == self.UPROJECT else "enabled by default"
        if len(names) == 1:
            return where
        return "dependency of %s (%s): %s" % (names[0], where, " -> ".join(names))


# ---------------------------------------------------------------------------
# project
# ---------------------------------------------------------------------------

def locate_project_dir():
    env = os.environ.get("UAK_PROJECT_DIR")
    if env:
        return os.path.abspath(env)
    here = os.path.dirname(os.path.abspath(__file__))
    if (os.path.basename(here).lower() == "tools"
            and os.path.basename(os.path.dirname(here)).lower() == "agentkit"):
        from_file = os.path.dirname(os.path.dirname(here))
        try:
            cwd = os.getcwd()
            wt_root, main_root = _git_worktree_main(cwd)
            if wt_root and main_root:
                ff_real = os.path.realpath(from_file)
                ff_norm = os.path.normcase(ff_real)
                wt_norm = os.path.normcase(wt_root).rstrip(os.sep)
                main_norm = os.path.normcase(main_root).rstrip(os.sep)
                in_wt = (ff_norm == wt_norm or ff_norm.startswith(wt_norm + os.sep))
                in_main = (ff_norm == main_norm or ff_norm.startswith(main_norm + os.sep))
                if in_main and not in_wt:
                    rel_in_repo = os.path.relpath(ff_real, main_root)
                    cand = os.path.normpath(os.path.join(wt_root, rel_in_repo))
                    if os.path.isdir(cand):
                        return os.path.abspath(cand)
        except (OSError, ValueError):
            pass
        return from_file
    cur = os.path.abspath(os.getcwd())
    while True:
        if (os.path.isfile(os.path.join(cur, "AgentKit", "project.json"))
                or glob_in(cur, "*.uproject")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def _git_worktree_main(path):
    """10.46: if `path` sits inside a linked git worktree (a `.git` file pointing into `<main>/.git/worktrees/<name>`),
    return `(worktree_root, main_repo_root)` as real paths; else `(None, None)`. Pure file read, no subprocess."""
    try:
        cur = os.path.realpath(os.path.abspath(path))
    except OSError:
        return None, None
    if not os.path.isdir(cur):
        cur = os.path.dirname(cur)
    for _ in range(40):
        dotgit = os.path.join(cur, ".git")
        if os.path.isdir(dotgit):
            return None, None           # already in the main repo
        if os.path.isfile(dotgit):
            try:
                line = read_text(dotgit).splitlines()[0].strip()
            except (OSError, IOError, IndexError):
                return None, None
            if not line.lower().startswith("gitdir:"):
                return None, None
            gd = line.split(":", 1)[1].strip()
            if not os.path.isabs(gd):
                gd = os.path.join(cur, gd)
            gd = os.path.realpath(os.path.normpath(gd))
            common = os.path.join(gd, "commondir")
            main_git = ""
            if os.path.isfile(common):
                try:
                    c = read_text(common).strip()
                    main_git = os.path.realpath(os.path.normpath(c if os.path.isabs(c) else os.path.join(gd, c)))
                except (OSError, IOError):
                    main_git = ""
            if not main_git and os.path.basename(os.path.dirname(gd)).lower() == "worktrees":
                main_git = os.path.dirname(os.path.dirname(gd))
            if main_git and os.path.isdir(main_git):
                main_root = os.path.dirname(main_git)
                if os.path.isdir(main_root) and os.path.normcase(main_root) != os.path.normcase(cur):
                    return cur, main_root
            return None, None
        parent = os.path.dirname(cur)
        if parent == cur:
            return None, None
        cur = parent
    return None, None


def _worktree_main_project_dir(project_dir):
    """Map a linked git worktree project dir back to its equivalent folder in the main repo, or return project_dir."""
    pdir = os.path.abspath(project_dir)
    wt_root, main_root = _git_worktree_main(pdir)
    if wt_root and main_root:
        try:
            rel_wt = os.path.relpath(os.path.realpath(pdir), wt_root)
            cand = os.path.normpath(os.path.join(main_root, rel_wt))
            if os.path.isdir(cand):
                return os.path.abspath(cand)
        except (OSError, ValueError):
            pass
    return pdir


def resolve_local_dir(project_dir):
    """Unified AgentKit/.local path: maps linked git worktrees back to the main repo's AgentKit/.local when present."""
    pdir = os.path.abspath(project_dir)
    main_dir = _worktree_main_project_dir(pdir)
    if main_dir != pdir and os.path.isdir(os.path.join(main_dir, "AgentKit")):
        return os.path.join(main_dir, "AgentKit", ".local")
    return os.path.join(pdir, "AgentKit", ".local")


class Project(object):
    def __init__(self, project_dir):
        self.dir = os.path.abspath(project_dir)
        self.agentkit_dir = os.path.join(self.dir, "AgentKit")
        # 10.46: when invoked inside a linked git worktree (e.g. Antigravity Workspace: "branch"/"share"), resolve back
        # to the main repo's project folder so the accepted rules seal, machine.json (engine root), and .local state stay shared
        self.worktree_root, self.main_repo_root = _git_worktree_main(self.dir)
        self.main_dir = self.dir
        if self.worktree_root and self.main_repo_root:
            try:
                rel_wt = os.path.relpath(os.path.realpath(self.dir), self.worktree_root)
                cand = os.path.normpath(os.path.join(self.main_repo_root, rel_wt))
                if os.path.isdir(cand):
                    self.main_dir = os.path.abspath(cand)
            except ValueError:
                pass
        main_local = os.path.join(self.main_dir, "AgentKit", ".local")
        if self.main_dir != self.dir and os.path.isdir(os.path.join(self.main_dir, "AgentKit")):
            self.local_dir = main_local
        else:
            self.local_dir = os.path.join(self.agentkit_dir, ".local")
        self.config_path = os.path.join(self.agentkit_dir, "project.json")
        if not os.path.isfile(self.config_path) and self.main_dir != self.dir:
            alt_cfg = os.path.join(self.main_dir, "AgentKit", "project.json")
            if os.path.isfile(alt_cfg):
                self.config_path = alt_cfg
        self.machine_path = os.path.join(self.local_dir, "machine.json")
        self.config = {}
        self.config_error = None
        if os.path.isfile(self.config_path):
            try:
                self.config = read_json(self.config_path)
                if not isinstance(self.config, dict):
                    raise ValueError("top level is not an object")
            except (ValueError, OSError, IOError) as e:
                self.config = {}
                self.config_error = "%s: %s" % (self.config_path, e)
        else:
            self.config_error = "%s not found" % self.config_path
        self.machine = load_json_or(self.machine_path, {})
        if not isinstance(self.machine, dict):
            self.machine = {}
        self._descriptor = None
        self._targets = None
        self._plugins = {}
        self.descriptor_path, self.kind = self._find_descriptor()
        name = cfg_get(self.config, "project.name")
        if not name and self.descriptor_path:
            name = os.path.splitext(os.path.basename(self.descriptor_path))[0]
        self.name = name or os.path.basename(self.dir)

    def _find_descriptor(self):
        configured = cfg_get(self.config, "project.uproject") or cfg_get(self.config, "project.uplugin")
        kind = cfg_get(self.config, "project.kind")
        if configured:
            path = configured if os.path.isabs(configured) else os.path.join(self.dir, configured)
            if os.path.isfile(path):
                if not kind:
                    kind = "plugin" if path.lower().endswith(".uplugin") else "game"
                return os.path.abspath(path), kind
        found = sorted(glob_in(self.dir, "*.uproject"))
        name = cfg_get(self.config, "project.name")
        if found:
            pick = [f for f in found if name and os.path.basename(f).lower() == (name + ".uproject").lower()]
            return os.path.abspath((pick or found)[0]), kind or "game"
        found = sorted(glob_in(self.dir, "*.uplugin"))
        if found:
            return os.path.abspath(found[0]), "plugin"
        return None, kind or "game"

    @property
    def uproject(self):
        if self.kind == "plugin" or not self.descriptor_path:
            return None
        return self.descriptor_path

    def descriptor(self):
        if self._descriptor is None:
            self._descriptor = load_json_or(self.descriptor_path, {}) if self.descriptor_path else {}
            if not isinstance(self._descriptor, dict):
                self._descriptor = {}
        return self._descriptor

    @property
    def association(self):
        return str(self.descriptor().get("EngineAssociation") or "").strip()

    @property
    def editor_link(self):
        link = str(cfg_get(self.config, "editor.link") or "none").strip().lower()
        return link if link in ("native", "bridge") else "none"

    @property
    def editor_port(self):
        port = cfg_get(self.config, "editor.port")
        try:
            return int(port)
        except (TypeError, ValueError):
            return 8000 if self.editor_link == "native" else 8123

    @property
    def editor_url(self):
        url = cfg_get(self.config, "editor.url")
        if isinstance(url, str) and url.startswith("http"):
            return url
        return "http://127.0.0.1:%d/mcp" % self.editor_port

    def has_source(self):
        src = os.path.join(self.dir, "Source")
        return bool(glob_in(src, "*.Target.cs") or glob_in(src, "*", "*.Build.cs"))

    @property
    def is_cpp(self):
        return self.has_source() or bool(self.descriptor().get("Modules"))

    def targets(self):
        if self._targets is None:
            out = []
            for path in sorted(glob_in(os.path.join(self.dir, "Source"), "*.Target.cs")):
                try:
                    text = read_text(path)
                except (OSError, IOError):
                    continue
                m = re.search(r"class\s+(\w+)\s*:\s*TargetRules", text)
                name = m.group(1) if m else os.path.basename(path)[:-len(".Target.cs")]
                if name.endswith("Target") and len(name) > len("Target"):
                    name = name[:-len("Target")]
                mt = re.search(r"Type\s*=\s*TargetType\s*\.\s*(\w+)", text)
                out.append({"name": name, "type": (mt.group(1) if mt else "Game"), "file": path})
            self._targets = out
        return self._targets

    def engine_root_hint(self):
        """The engine root from UAK_ENGINE_ROOT or machine.json, without detection or side effects."""
        for root in (os.environ.get("UAK_ENGINE_ROOT"), self.machine.get("engine_root")):
            root = normalize_engine_root(root) if isinstance(root, str) else None
            if root:
                return root
        return None

    def plugins(self, engine_root=None):
        """PluginResolver for the editor target (one per engine root)."""
        root = engine_root or self.engine_root_hint()
        key = os.path.normcase(os.path.abspath(root)) if root else ""
        if key not in self._plugins:
            self._plugins[key] = PluginResolver(self.descriptor(), self.dir, root)
        return self._plugins[key]

    def plugin_enabled(self, plugin_name, engine_root=None):
        """True if the editor gets the plugin: enabled in the .uproject (Editor-only entries count), enabled by
        default, or a dependency of an enabled plugin, transitively. An explicit "Enabled": false wins."""
        return self.plugins(engine_root).is_enabled(plugin_name)

    def ini_value(self, key, files=("DefaultEngine.ini",)):
        for fname in files:
            path = os.path.join(self.dir, "Config", fname)
            try:
                text = read_text(path)
            except (OSError, IOError):
                continue
            m = re.search(r"^\s*%s\s*=\s*(.+?)\s*$" % re.escape(key), text, re.M | re.I)
            if m:
                return m.group(1).strip().strip('"')
        return None


def resolve_target(project, target):
    """Return (type, target name); name is None for a Blueprint-only project."""
    t = (target or "editor").strip()
    key = t.lower()
    if key in TARGET_TYPES:
        preferred = project.name + TARGET_SUFFIX[key]
        found = [x for x in project.targets() if x["type"].lower() == key]
        for x in found:
            if x["name"].lower() == preferred.lower():
                return key, x["name"]
        if found:
            return key, sorted(found, key=lambda x: x["name"])[0]["name"]
        if not project.has_source():
            return key, None
        return key, preferred
    for x in project.targets():
        if x["name"].lower() == key:
            return x["type"].lower(), x["name"]
    for k in ("editor", "server", "client"):
        if key.endswith(k):
            return k, t
    return "game", t


def target_table(project):
    return dict((k, resolve_target(project, k)[1]) for k in TARGET_TYPES)


def map_arg(project, value):
    if not value:
        return None
    value = value.strip()
    if value.lower().endswith(".umap"):
        path = value if os.path.isabs(value) else os.path.join(project.dir, value)
        rel = os.path.relpath(os.path.abspath(path), os.path.join(project.dir, "Content"))
        if not rel.startswith(".."):
            return "/Game/" + rel[:-5].replace("\\", "/")
        return value[:-5]
    return value


def default_map(project, server=False):
    keys = ("ServerDefaultMap", "GameDefaultMap") if server else ("GameDefaultMap",)
    for key in keys:
        value = project.ini_value(key)
        if value:
            value = value.split(".")[0] if "." in value.rsplit("/", 1)[-1] else value
            return value
    return None


# ---------------------------------------------------------------------------
# engine detection and layout
# ---------------------------------------------------------------------------

def read_build_version(root):
    data = load_json_or(os.path.join(root, "Engine", "Build", "Build.version"), None)
    if not isinstance(data, dict):
        return None
    try:
        return "%d.%d.%d" % (int(data.get("MajorVersion")), int(data.get("MinorVersion")),
                             int(data.get("PatchVersion", 0)))
    except (TypeError, ValueError):
        return None


def normalize_engine_root(path):
    if not path:
        return None
    path = os.path.abspath(os.path.expanduser(str(path).strip().strip('"')))
    if os.path.isdir(os.path.join(path, "Engine", "Build")) or os.path.isdir(os.path.join(path, "Engine", "Binaries")):
        return path
    if os.path.basename(path).lower() == "engine" and os.path.isdir(os.path.join(path, "Build")):
        return os.path.dirname(path)
    return None


def _win_reg_values(hive_name, subkey):
    try:
        import winreg
    except ImportError:
        return {}
    hive = getattr(winreg, hive_name)
    out = {}
    for view in (0, getattr(winreg, "KEY_WOW64_64KEY", 0)):
        try:
            key = winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ | view)
        except OSError:
            continue
        try:
            i = 0
            while True:
                try:
                    name, value, _ = winreg.EnumValue(key, i)
                except OSError:
                    break
                out[name] = value
                i += 1
        finally:
            winreg.CloseKey(key)
        if out:
            break
    return out


def _launcher_dat_paths():
    if IS_WINDOWS:
        base = os.environ.get("ProgramData") or r"C:\ProgramData"
        return [os.path.join(base, "Epic", "UnrealEngineLauncher", "LauncherInstalled.dat")]
    if IS_MAC:
        return [os.path.expanduser("~/Library/Application Support/Epic/UnrealEngineLauncher/LauncherInstalled.dat")]
    return []


def _install_ini_paths():
    if IS_MAC:
        return [os.path.expanduser("~/Library/Application Support/Epic/UnrealEngine/Install.ini")]
    if IS_LINUX:
        return [os.path.expanduser("~/.config/Epic/UnrealEngine/Install.ini")]
    return []


def _parse_install_ini(path):
    out = {}
    try:
        text = read_text(path)
    except (OSError, IOError):
        return out
    section = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
        elif section == "installations" and "=" in line and not line.startswith(";"):
            key, _, value = line.partition("=")
            out[key.strip()] = value.strip()
    return out


def engine_candidates(association, project_dir):
    """Yield (path, source description) candidates for the engine root."""
    assoc = (association or "").strip()
    if not assoc:
        cur = os.path.abspath(project_dir)
        while True:
            yield cur, "parent folder containing Engine/"
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
        return
    key = assoc.lower()
    # registered source builds (GUID or custom names)
    if IS_WINDOWS:
        for name, value in _win_reg_values("HKEY_CURRENT_USER", r"Software\Epic Games\Unreal Engine\Builds").items():
            if name.strip().lower() == key:
                yield value, r"HKCU\Software\Epic Games\Unreal Engine\Builds"
    for ini in _install_ini_paths():
        for name, value in _parse_install_ini(ini).items():
            if name.lower() == key:
                yield value, ini
    # launcher installs: "5.5" -> AppName "UE_5.5"
    app = "ue_" + key
    for dat in _launcher_dat_paths():
        data = load_json_or(dat, {})
        for item in (data.get("InstallationList") or []) if isinstance(data, dict) else []:
            if str(item.get("AppName", "")).lower() == app:
                yield item.get("InstallLocation"), dat
    if IS_WINDOWS:
        vals = _win_reg_values("HKEY_LOCAL_MACHINE", r"SOFTWARE\EpicGames\Unreal Engine\%s" % assoc)
        if vals.get("InstalledDirectory"):
            yield vals["InstalledDirectory"], r"HKLM\SOFTWARE\EpicGames\Unreal Engine\%s" % assoc
        pf = os.environ.get("ProgramFiles") or r"C:\Program Files"
        yield os.path.join(pf, "Epic Games", "UE_" + assoc), "default launcher location"
    elif IS_MAC:
        yield "/Users/Shared/Epic Games/UE_" + assoc, "default launcher location"
    if os.path.isabs(assoc):
        yield assoc, "EngineAssociation path"


def detect_engine_root(association, project_dir):
    tried = []
    for path, source in engine_candidates(association, project_dir):
        root = normalize_engine_root(path) if path else None
        if root and (read_build_version(root) or os.path.isdir(os.path.join(root, "Engine", "Binaries"))):
            return root, source
        if path:
            tried.append("%s (%s)" % (path, source))
    raise UakError(
        "could not find the Unreal Engine for EngineAssociation %r" % (association or ""),
        EXIT_ENV,
        hint="Looked in: %s. Set engine_root in AgentKit/.local/machine.json or UAK_ENGINE_ROOT."
             % ("; ".join(tried[:6]) or "nothing to check"))


_TARGET_CONFIGURATIONS = ("Debug", "DebugGame", "Development", "Shipping", "Test")


def _installed_platforms(engine_root):
    """(HasInstalledPlatformInfo, [InstalledPlatformConfigurations values]) from [InstalledPlatforms], merged over the
    engine's own config layers for the host platform the way UBT's ConfigHierarchy does: a plain key replaces, "+"
    adds, "-" removes a value, "!" clears the key. Same as the setup's src/agentkit/detect.py."""
    plat = "Windows" if IS_WINDOWS else ("Mac" if IS_MAC else "Linux")
    config = os.path.join(engine_root, "Engine", "Config")
    ext = os.path.join(engine_root, "Engine", "Platforms", plat, "Config")
    layers = (os.path.join(config, "BaseEngine.ini"),
              os.path.join(config, plat, "Base%sEngine.ini" % plat), os.path.join(ext, "Base%sEngine.ini" % plat),
              os.path.join(config, plat, "%sEngine.ini" % plat), os.path.join(ext, "%sEngine.ini" % plat))
    values = {"hasinstalledplatforminfo": [], "installedplatformconfigurations": []}
    for path in layers:
        section = None
        try:
            with open(path, "rb") as f:
                raw = f.read()
            if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
                text = raw.decode("utf-16")
            else:
                text = (raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw).decode("utf-8", "replace")
        except (IOError, OSError, UnicodeError):    # missing, or a damaged UTF-16 file: nothing in it counts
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


def installed_target_types(engine_root):
    """The target types ("Editor", "Game", "Client", "Server") the installed build at engine_root can build for a code
    project, as UBT decides (InstalledPlatformInfo.IsValid): its InstalledPlatformConfigurations entries whose
    RequiredFile (the target receipt) is present. An installed build made with WithServer=true lists Server entries;
    Epic's launcher builds have none. Same as the setup's src/agentkit/detect.py, so uak and the guides agree."""
    has_info, entries = _installed_platforms(engine_root)
    types = set()
    for entry in entries if has_info else ():
        required = _platform_field(entry, "RequiredFile")
        if required is not None:
            try:
                required = os.path.isfile(os.path.join(engine_root, *re.split(r"[\\/]", required)))
            except ValueError:          # an embedded NUL (Python 3.7 raises instead of returning False)
                required = False
        if (_platform_field(entry, "PlatformName") and
                _platform_field(entry, "Configuration") in _TARGET_CONFIGURATIONS and
                _platform_field(entry, "ProjectType") in (None, "Any", "Code") and required is not False):
            types.add(_platform_field(entry, "PlatformType") or "Game")
    return types


class Engine(object):
    def __init__(self, root, source=""):
        self.root = os.path.abspath(root)
        self.source = source
        self.dir = os.path.join(self.root, "Engine")
        self.version = read_build_version(self.root) or ""
        parts = (self.version or "0.0").split(".")
        try:
            self.major, self.minor = int(parts[0]), int(parts[1])
        except (ValueError, IndexError):
            self.major, self.minor = 0, 0
        if not self.major:
            ue4 = glob_in(os.path.join(self.dir, "Binaries"), "*", "UE4Editor*")
            self.major = 4 if ue4 else 5
        self.installed = os.path.isfile(os.path.join(self.dir, "Build", "InstalledBuild.txt"))
        self._target_types = None

    def can_build(self, target_type):
        """True if UBT lets this engine build `target_type` ("Server", "Client", ...) targets: a source build always,
        an installed build only when it was made with them (installed_target_types)."""
        if not self.installed:
            return True
        if self._target_types is None:
            self._target_types = installed_target_types(self.root)
        return target_type in self._target_types

    @property
    def kind(self):
        """"source" if this engine can build Server targets (the generated guides' engine.kind), else "launcher"."""
        return "source" if self.can_build("Server") else "launcher"

    @property
    def build_name(self):
        """What info and doctor call the build: "source", "launcher", or, for an installed build made with server
        targets, the targets it has (the setup's doctor says the same)."""
        if self.installed and self.can_build("Server"):
            return "installed build with Server%s targets" % (" and Client" if self.can_build("Client") else "")
        return self.kind

    @property
    def label(self):
        return "UE %d.%d" % (self.major, self.minor) if self.version else "UE %d" % self.major

    @property
    def editor_base(self):
        return "UE4Editor" if self.major == 4 else "UnrealEditor"

    def binaries(self, plat=None):
        return os.path.join(self.dir, "Binaries", plat or host_platform())

    def editor_candidates(self, cmd=False):
        base = self.editor_base
        if IS_WINDOWS:
            return [os.path.join(self.binaries("Win64"), base + ("-Cmd" if cmd else "") + ".exe")]
        if IS_MAC:
            mac = self.binaries("Mac")
            app = os.path.join(mac, base + ".app", "Contents", "MacOS", base)
            return [os.path.join(mac, base + "-Cmd"), app] if cmd else [app]
        lin = self.binaries("Linux")
        return [os.path.join(lin, base + "-Cmd"), os.path.join(lin, base)] if cmd else [os.path.join(lin, base)]

    def editor(self, cmd=False):
        cands = self.editor_candidates(cmd)
        for c in cands:
            if os.path.isfile(c):
                return c
        if cmd:  # fall back to the GUI binary
            for c in self.editor_candidates(False):
                if os.path.isfile(c):
                    return c
        return cands[-1] if (cmd and not IS_WINDOWS) else cands[0]

    def has_editor(self, cmd=False):
        return os.path.isfile(self.editor(cmd))

    def build_script(self):
        bf = os.path.join(self.dir, "Build", "BatchFiles")
        if IS_WINDOWS:
            return os.path.join(bf, "Build.bat")
        if IS_MAC:
            return os.path.join(bf, "Mac", "Build.sh")
        return os.path.join(bf, "Linux", "Build.sh")

    def uat_script(self):
        bf = os.path.join(self.dir, "Build", "BatchFiles")
        return os.path.join(bf, "RunUAT.bat" if IS_WINDOWS else "RunUAT.sh")

    @staticmethod
    def script_prefix(path):
        return [path] if IS_WINDOWS else ["bash", path]

    def build_tool(self):
        return self.script_prefix(self.build_script())

    def ubt_tool(self):
        """9.9: RunUBT (UnrealBuildTool with any -Mode=) where the engine has it; else the build script, which
        hands its arguments to UnrealBuildTool the same way."""
        bf = os.path.join(self.dir, "Build", "BatchFiles")
        script = os.path.join(bf, "RunUBT.bat" if IS_WINDOWS else "RunUBT.sh")
        return self.script_prefix(script if os.path.isfile(script) else self.build_script())

    def uat_tool(self):
        return self.script_prefix(self.uat_script())

    def require(self, path, what):
        if not OUT.dry_run and not os.path.isfile(path):
            raise UakError("%s not found: %s" % (what, path), EXIT_ENV,
                           hint="Check the engine install (%s), or set engine_root in AgentKit/.local/machine.json."
                                % self.root)
        return path


def resolve_engine(project, persist=True):
    """UAK_ENGINE_ROOT > machine.json engine_root > detection from EngineAssociation."""
    env = os.environ.get("UAK_ENGINE_ROOT")
    if env:
        root = normalize_engine_root(env)
        if not root:
            raise UakError("UAK_ENGINE_ROOT=%s is not an engine root (no Engine/ folder)" % env, EXIT_ENV)
        return Engine(root, "UAK_ENGINE_ROOT")
    configured = project.machine.get("engine_root") if isinstance(project.machine, dict) else None
    root = normalize_engine_root(configured)
    if root:
        return Engine(root, "machine.json")
    if configured:
        OUT.warn("engine_root %s from machine.json no longer exists; re-detecting" % configured)
    root, source = detect_engine_root(project.association, project.dir)
    engine = Engine(root, source)
    # only refresh a machine.json that AgentKit setup wrote: its presence is the AgentKitBridge plugin's
    # per-machine opt-in, so uak never creates it on a machine where setup did not run, and never replaces one
    # it cannot read (that would drop the "python"/"host" fields that mark setup's file, and a hand edit)
    if persist and not OUT.dry_run and os.path.isfile(project.machine_path):
        current = load_json_or(project.machine_path, None)
        if not isinstance(current, dict):
            OUT.warn("%s is not a valid JSON object, so uak leaves it as it is (in JSON, write paths with / or "
                     "doubled backslashes)" % project.machine_path)
            return engine
        try:
            current["engine_root"] = engine.root
            current["engine_version"] = engine.version
            write_json_atomic(project.machine_path, current)
        except (OSError, IOError):
            pass
    return engine


# ---------------------------------------------------------------------------
# running editor detection
# ---------------------------------------------------------------------------

_EDITOR_NAMES = ("UnrealEditor", "UE4Editor")
_NON_INTERACTIVE_RX = _rx(r"(?:^|\s|\")-(?:run=|game\b|server\b)", re.I)


def _win_editor_pids():
    pids = []
    for name in _EDITOR_NAMES:
        rc, out = capture(["tasklist", "/FI", "IMAGENAME eq %s.exe" % name, "/FO", "CSV", "/NH"])
        for line in out.splitlines():
            parts = [p.strip('"') for p in line.strip().split('","')]
            if len(parts) >= 2 and parts[1].isdigit():
                pids.append(int(parts[1]))
    return pids


def _win_cmdlines():
    script = ("Get-CimInstance -ClassName Win32_Process -Filter "
              "'Name=''UnrealEditor.exe'' OR Name=''UE4Editor.exe''' | "
              "ForEach-Object { [string]$_.ProcessId + '|' + $_.CommandLine }")
    out = {}
    rc, text = capture(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout=30)
    if rc == 0:
        for line in text.splitlines():
            pid, sep, cmdline = line.partition("|")
            if sep and pid.strip().isdigit():
                out[int(pid.strip())] = cmdline.strip()
        return out
    if which("wmic"):
        for name in _EDITOR_NAMES:
            rc, text = capture(["wmic", "process", "where", "name='%s.exe'" % name, "get",
                                "ProcessId,CommandLine", "/format:list"])
            cmdline = None
            for line in text.replace("\r", "").splitlines():
                if line.startswith("CommandLine="):
                    cmdline = line[len("CommandLine="):]
                elif line.startswith("ProcessId=") and line[len("ProcessId="):].strip().isdigit():
                    out[int(line[len("ProcessId="):].strip())] = cmdline or ""
                    cmdline = None
    return out


def list_editor_processes():
    """[(pid, command line or None)] for running editor processes."""
    if IS_WINDOWS:
        pids = _win_editor_pids()
        if not pids:
            return []
        cmdlines = _win_cmdlines()
        return [(pid, cmdlines.get(pid)) for pid in pids]
    rc, out = capture(["ps", "axww", "-o", "pid=,command="])
    procs = []
    rx = re.compile(r"(UnrealEditor|UE4Editor)(\.app/Contents/MacOS/(UnrealEditor|UE4Editor))?(\s|$)")
    for line in out.splitlines():
        line = line.strip()
        pid, _, cmdline = line.partition(" ")
        if pid.isdigit() and rx.search(cmdline) and "-Cmd" not in cmdline.split(" -")[0]:
            procs.append((int(pid), cmdline.strip()))
    return procs


def _path_in_text(path_norm, text_norm):
    """True when `path_norm` (forward-slashed, lowered) appears in `text_norm` at path/token boundaries."""
    if not path_norm or not text_norm:
        return False
    return re.search(r'(?:^|[\s"\'=<>])%s(?=$|[\s"\'/\\,;:<>])' % re.escape(path_norm), text_norm) is not None


def _cmdline_uproject_paths(cmdline_norm):
    """Return explicit .uproject tokens that include a non-trivial directory component (forward-slashed, lowered)."""
    paths = []
    for m in re.finditer(r'(?:[^\s"\']+=)?"([^"]+)"|(?:[^\s"\']+=)?\'([^\']+)\'|(\S+)', cmdline_norm):
        tok = (m.group(1) or m.group(2) or m.group(3) or "").strip()
        if not tok:
            continue
        if m.group(3) and "=" in tok and not tok.startswith("/") and not re.match(r"^[a-z]:/", tok):
            _, _, rhs = tok.partition("=")
            tok = rhs.strip("\"'")
        if tok.endswith(".uproject") and "/" in tok:
            # './MyGame.uproject' has no real folder name; treat it like a bare filename
            if tok.startswith("./") and "/" not in tok[2:]:
                continue
            paths.append(tok)
    return paths


def cmdline_mentions_project(cmdline, uproject):
    c = cmdline.replace("\\", "/").lower()
    u_raw = uproject.replace("\\", "/").lower()
    u_norm = os.path.normpath(uproject).replace("\\", "/").lower()
    if _path_in_text(u_raw, c) or (u_norm != u_raw and _path_in_text(u_norm, c)):
        return True
    explicit = _cmdline_uproject_paths(c)
    if explicit:
        for tok in explicit:
            if tok == u_raw or os.path.normpath(tok).replace("\\", "/").lower() == u_norm:
                return True
        # Command line explicitly names another project's full .uproject path: never fall back to basename.
        return False
    base = re.escape(os.path.basename(u_norm))
    return re.search(r'(^|[\s"\'/=])%s(["\'\s]|$)' % base, c) is not None


class EditorState(object):
    def __init__(self, running, pids=(), certain=True):
        self.running = running
        self.pids = list(pids)
        self.certain = certain


def editor_state(project):
    forced = os.environ.get("UAK_EDITOR_STATE", "").strip().lower()
    if forced in ("running", "stopped"):
        return EditorState(forced == "running")
    if not project.uproject:
        return EditorState(False)
    mine, unknown = [], []
    for pid, cmdline in list_editor_processes():
        if cmdline is None:
            unknown.append(pid)
        elif not _NON_INTERACTIVE_RX.search(cmdline) and cmdline_mentions_project(cmdline, project.uproject):
            mine.append(pid)
    if mine:
        return EditorState(True, mine, True)
    if unknown:
        return EditorState(True, unknown, False)
    return EditorState(False)


_UNREAL_ALL_WIN_NAMES = (
    "UnrealEditor.exe", "UE4Editor.exe",
    "UnrealEditor-Cmd.exe", "UE4Editor-Cmd.exe",
    "CrashReportClient.exe", "CrashReportClientEditor.exe",
    "WerFault.exe",
)
_WERFAULT_PID_RX = _rx(r"(?:^|\s)[/-]p\s+(\d+)\b", re.I)


def _pid_start_time(pid):
    """Best-effort Unix epoch start time of `pid` (Linux /proc; None when unavailable)."""
    if IS_WINDOWS:
        return None
    try:
        return float(os.stat("/proc/%d" % int(pid)).st_mtime)
    except (OSError, ValueError):
        return None


def _list_all_unreal_processes():
    """Return [{"pid", "ppid", "name", "cmdline", "started"}] for Unreal Editor, commandlets, CrashReportClient, and WerFault."""
    rows = []
    if IS_WINDOWS:
        filt = " OR ".join("Name=''%s''" % n for n in _UNREAL_ALL_WIN_NAMES)
        script = ("Get-CimInstance -ClassName Win32_Process -Filter '%s' | "
                  "ForEach-Object { $s = if ($_.CreationDate) { "
                  "[string][int64](New-TimeSpan -Start ([DateTime]'1970-01-01T00:00:00Z') "
                  "-End $_.CreationDate.ToUniversalTime()).TotalSeconds } else { '' }; "
                  "[string]$_.ProcessId + '|' + [string]$_.ParentProcessId + '|' + "
                  "$s + '|' + [string]$_.Name + '|' + [string]$_.CommandLine }" % filt)
        rc, text = capture(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout=30)
        if rc == 0:
            for line in text.splitlines():
                parts = line.split("|", 4)
                if len(parts) == 5 and parts[0].strip().isdigit():
                    ppid = int(parts[1].strip()) if parts[1].strip().isdigit() else 0
                    started = float(parts[2].strip()) if parts[2].strip().isdigit() else None
                    rows.append({
                        "pid": int(parts[0].strip()),
                        "ppid": ppid,
                        "started": started,
                        "name": parts[3].strip(),
                        "cmdline": parts[4].strip(),
                    })
            return rows
        if which("wmic"):
            for name in _UNREAL_ALL_WIN_NAMES:
                rc, text = capture(["wmic", "process", "where", "name='%s'" % name, "get",
                                    "ProcessId,ParentProcessId,CommandLine", "/format:list"], timeout=20)
                cur = {}
                for line in text.replace("\r", "").splitlines():
                    if not line.strip():
                        if cur.get("pid"):
                            rows.append(cur)
                        cur = {}
                    elif line.startswith("CommandLine="):
                        cur["cmdline"] = line[len("CommandLine="):]
                    elif line.startswith("ParentProcessId=") and line[len("ParentProcessId="):].strip().isdigit():
                        cur["ppid"] = int(line[len("ParentProcessId="):].strip())
                    elif line.startswith("ProcessId=") and line[len("ProcessId="):].strip().isdigit():
                        cur["pid"] = int(line[len("ProcessId="):].strip())
                        cur["name"] = name
                        cur.setdefault("ppid", 0)
                        cur.setdefault("cmdline", "")
                        cur.setdefault("started", None)
                if cur.get("pid"):
                    rows.append(cur)
        return rows
    rc, out = capture(["ps", "axww", "-o", "pid=,ppid=,command="])
    rx = re.compile(r"(UnrealEditor-Cmd|UE4Editor-Cmd|UnrealEditor|UE4Editor|CrashReportClientEditor|CrashReportClient)")
    for line in out.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 3 or not parts[0].isdigit():
            continue
        m = rx.search(parts[2].split(" -")[0])
        if not m:
            continue
        pid = int(parts[0])
        rows.append({
            "pid": pid,
            "ppid": int(parts[1]) if parts[1].isdigit() else 0,
            "started": _pid_start_time(pid),
            "name": m.group(1),
            "cmdline": parts[2].strip(),
        })
    return rows


def _crash_dir_matches_project(cmdline, project):
    """True when a CrashReportClient command line points to `project`'s full path or a crash folder whose
    CrashContext.runtime-xml explicitly names `project`'s full path / .uproject (never bare project name alone)."""
    if not cmdline:
        return False
    c_norm = cmdline.replace("\\", "/").lower()
    pdir = os.path.normpath(project.dir).replace("\\", "/").lower().rstrip("/")
    u_norm = os.path.normpath(project.uproject).replace("\\", "/").lower() if project.uproject else ""
    if pdir and _path_in_text(pdir, c_norm):
        return True
    if u_norm and _path_in_text(u_norm, c_norm):
        return True
    # Check any crash folder path token on the command line for CrashContext.runtime-xml
    for m in re.finditer(r'(?:[^\s"\']+=)?"([^"]+)"|(?:[^\s"\']+=)?\'([^\']+)\'|(\S+)', cmdline):
        cand = (m.group(1) or m.group(2) or m.group(3) or "").strip()
        if m.group(3) and "=" in cand and not cand.startswith("/") and not re.match(r"^[A-Za-z]:[\\/]", cand):
            _, _, rhs = cand.partition("=")
            cand = rhs.strip("\"'")
        cand = cand.rstrip("\\/")
        if not cand or cand.startswith("-"):
            continue
        xml = os.path.join(cand, "CrashContext.runtime-xml") if os.path.isdir(cand) else ""
        if xml and os.path.isfile(xml):
            try:
                with open(xml, "rb") as f:
                    raw = f.read(32768)
                head = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8", "replace")
            except Exception:  # noqa: BLE001
                head = ""
            head_norm = head.replace("\\", "/").lower()
            if head_norm and ((pdir and _path_in_text(pdir, head_norm)) or
                              (u_norm and _path_in_text(u_norm, head_norm))):
                return True
    return False


def list_project_unreal_processes(project):
    """Project-scoped Unreal processes: [{"pid", "ppid", "name", "role", "cmdline", "target_pid", "started"}].
    Roles: 'editor', 'headless', 'crash_reporter', 'werfault'. Strictly limited to `project`."""
    if not project.uproject:
        return []
    raw = _list_all_unreal_processes()
    out = []
    project_pids = set()
    deferred_crash = []
    deferred_wer = []
    for row in raw:
        name = str(row.get("name") or "")
        low = name.lower()
        cmd = str(row.get("cmdline") or "")
        pid = int(row.get("pid") or 0)
        ppid = int(row.get("ppid") or 0)
        started = row.get("started")
        if not pid:
            continue
        if low.startswith(("unrealeditor-cmd", "ue4editor-cmd")):
            if cmdline_mentions_project(cmd, project.uproject):
                out.append({"pid": pid, "ppid": ppid, "name": name, "role": "headless",
                            "cmdline": cmd, "target_pid": None, "started": started})
                project_pids.add(pid)
        elif low.startswith(("unrealeditor", "ue4editor")):
            if cmdline_mentions_project(cmd, project.uproject):
                role = "headless" if _NON_INTERACTIVE_RX.search(cmd) else "editor"
                out.append({"pid": pid, "ppid": ppid, "name": name, "role": role,
                            "cmdline": cmd, "target_pid": None, "started": started})
                project_pids.add(pid)
        elif low.startswith("crashreportclient"):
            deferred_crash.append((pid, ppid, name, cmd, started))
        elif low.startswith("werfault"):
            deferred_wer.append((pid, ppid, name, cmd, started))
    for pid, ppid, name, cmd, started in deferred_crash:
        attached = ppid if ppid in project_pids else None
        if attached is not None or _crash_dir_matches_project(cmd, project):
            out.append({"pid": pid, "ppid": ppid, "name": name, "role": "crash_reporter",
                        "cmdline": cmd, "target_pid": attached, "started": started})
            project_pids.add(pid)
    for pid, ppid, name, cmd, started in deferred_wer:
        m = _WERFAULT_PID_RX.search(cmd)
        target = int(m.group(1)) if m else None
        if (target and target in project_pids) or ppid in project_pids:
            out.append({"pid": pid, "ppid": ppid, "name": name, "role": "werfault",
                        "cmdline": cmd, "target_pid": target or (ppid if ppid in project_pids else None),
                        "started": started})
    return out


def _newest_file(folder, names):
    """(name, mtime) of the most recently modified of `names` in `folder`; (None, -1.0) when none is readable."""
    best, when = None, -1.0
    for name in names:
        try:
            stamp = os.path.getmtime(os.path.join(folder, name))
        except OSError:
            continue
        if stamp > when:
            best, when = name, stamp
    return best, when


def _editor_module_dlls(owner, plat):
    """{lower module name: modified time of the DLL a new editor process loads for it} for one project or plugin
    folder, from the manifests UBT writes next to the Development editor DLLs: Binaries/<Plat>/UnrealEditor.modules
    (UE4Editor.modules on UE4, <Target>.modules for a unique build environment). Other configurations add
    -<Plat>-<Config> to the manifest name (ModuleManifest.GetStandardFileName) and load only with -debug."""
    folder = os.path.join(owner, "Binaries", plat)
    found = {}
    try:
        names = os.listdir(folder)
    except OSError:
        return found
    for name in names:
        low = name.lower()
        if not low.endswith(".modules") or "-" in low or "editor" not in low:
            continue
        manifest = load_json_or(os.path.join(folder, name), None)
        modules = manifest.get("Modules") if isinstance(manifest, dict) else None
        if not isinstance(modules, dict):
            continue
        for module, dll in modules.items():
            try:
                stamp = os.path.getmtime(os.path.join(folder, str(dll)))
            except OSError:
                continue
            key = str(module).lower()
            found[key] = max(stamp, found.get(key, stamp))
    return found


def live_coding_pending(project, plat=None):
    """Path of a Live Coding object file whose change the module DLLs on disk do not contain yet, or None.

    Live Coding compiles each changed file to <name>.lc.obj next to its <name>.obj and links the result into
    the running editor's memory only (UBT HotReload.cs PatchActionGraphForLiveCoding): the module DLL on disk
    keeps the code of the last build that linked it. A new editor process (headless tests, -run=pythonscript,
    -server, -game) loads the Development editor DLLs, so a .lc.obj newer than its module's DLL means that
    process runs the old code. Live Coding in any target or configuration counts, since the source changed; a
    Development editor build (`uak build`) recompiles the changed files and relinks the DLL, which clears it."""
    plat = plat or host_platform()
    owners = [project.dir] + sorted(os.path.dirname(path) for _, path in
                                    find_uplugins(os.path.join(project.dir, "Plugins")).values())
    for owner in owners:
        dlls = _editor_module_dlls(owner, plat)
        if not dlls:
            continue
        base = os.path.join(owner, "Intermediate", "Build", plat)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d.lower() != "inc"]  # UHT output, no object files
            lc = [f for f in filenames if f.lower().endswith(".lc.obj")]
            if not lc:
                continue
            # .../<Target>/<Config>/<Module>: the deepest folder named after a module the editor loads
            parts = os.path.relpath(dirpath, base).split(os.sep)
            built = next((dlls[part.lower()] for part in reversed(parts) if part.lower() in dlls), None)
            if built is None:
                continue  # not a module of this editor (renamed or removed since)
            name, when = _newest_file(dirpath, lc)
            if name and when > built:
                return os.path.join(dirpath, name)
    return None


def warn_live_coding_pending(project, what):
    pending = live_coding_pending(project)
    if pending:
        OUT.warn("%s loads module DLLs that lack the Live Coding changes compiled since they were built (%s); close "
                 "the editor and run `uak build` first to include them" % (what, pending))


