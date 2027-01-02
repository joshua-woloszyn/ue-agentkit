"""Editor link outputs: native UE MCP (5.8+) or our AgentKitBridge content plugin (<= 5.7).

Chosen by capability (is the plugin present in this engine?), not by a version table.
Edits to the .uproject / ini files only happen when the user consented (answers["editor_consent"]).
The bridge plugin files are only written with consent too: they are committed with the project, so
installing them is a team-wide decision. Everything consent covers is committed and shared: AgentKit never writes
per-user, per-machine files such as the Saved/ ini the editor keeps its preferences in (a re-run only removes the
bAutoStartServer=True an earlier AgentKit put there, see native_user_ini).
"""

import glob
import ipaddress
import os
import re
import sys
from collections import OrderedDict

from agentkit import _content, util
from agentkit.outputs import FileOut, IniOut, UpluginOut

NATIVE_SECTION = "/Script/ModelContextProtocolEngine.ModelContextProtocolSettings"
NATIVE_INI = "Config/DefaultEditorPerProjectUserSettings.ini"
# Local mode (facts vcs_local: AgentKit's files stay on this computer) never changes the shared Default ini: the port
# goes into the project's per-user layer instead (UE ConfigHierarchy GameDirUser, Config/User<Type>.ini), which the
# editor reads above the Default and platform files and which teams do not put in version control.
NATIVE_LOCAL_INI = "Config/UserEditorPerProjectUserSettings.ini"
# UModelContextProtocolSettings::ServerPortNumber default (UE 5.8 ModelContextProtocolSettings.h): the port the editor
# serves on when no ini layer sets one, and the one Epic's ModelContextProtocol.GenerateClientConfig writes then
EPIC_DEFAULT_PORT = 8000
PORT_FIX = ("re-run setup and enter %d at 'Editor MCP port' (in 'Customize more' on a first run, 'Change project "
            "settings' later)")

# Toolsets enabled with native MCP: (plugin name, condition word or None for always)
NATIVE_TOOLSETS = [
    ("EditorToolset", None),
    ("AutomationTestToolset", None),
    ("LiveCodingToolset", "cpp"),
    ("ConfigSettingsToolset", None),
    ("GameplayTagsToolset", None),
    ("GASToolsets", "features:gas"),
    ("NiagaraToolsets", "features:niagara"),
    ("PCGToolset", "features:pcg"),
    ("StateTreeToolset", "features:statetree"),
    ("UMGToolSet", "features:ui"),
    ("MVVMToolset", "features:ui"),
    ("AIModuleToolset", "features:ai"),
    ("AnimationAssistantToolset", "features:tech_art"),
]

# Toolsets whose .uplugin depends on a runtime plugin that is off by default (UE 5.8 GASToolsets -> GameplayAbilities):
# added editor-only (EDITOR_ONLY), they turn that plugin on for the editor only, because UBT and the plugin manager
# skip the dependencies of a reference that is not enabled for a target (UEBuildTarget.cs AddPlugin,
# PluginManager.cpp IsEnabledForTarget). Work that needs it would then run in PIE but be missing from packaged builds.
# So such a toolset is only added when the game already turns the runtime plugin on (see _game_enables).
# (toolset, runtime plugin, its name in Edit > Plugins)
NATIVE_RUNTIME_DEPENDENCIES = [
    ("GASToolsets", "GameplayAbilities", "Gameplay Abilities"),
]

BRIDGE_PLUGIN_DIR = "Plugins/AgentKitBridge/"
GRAPH_PLUGIN_DIR = "Plugins/AgentKitGraph/"
# Local mode with Epic's native MCP: a descriptor-only plugin, on by default ("EnabledByDefault": true), whose
# "Plugins" list turns on Unreal MCP and its toolsets for Editor targets, so the shared .uproject is not changed.
# UE's plugin manager enables a project plugin that is on by default and follows its enabled dependencies
# (FPluginManager::ConfigureEnabledPlugins), as it does for AgentKitBridge's PythonScriptPlugin.
MCP_PLUGIN_NAME = "AgentKitMCP"
MCP_PLUGIN_DIR = "Plugins/AgentKitMCP/"
KIT_PLUGIN_DIRS = (BRIDGE_PLUGIN_DIR, GRAPH_PLUGIN_DIR, MCP_PLUGIN_DIR)
GRAPH_NOTE = ("AgentKitGraph (%s): a small C++ editor plugin that lets agents read and write Blueprint graphs (the "
              "editor's copy-paste text, node positions, comment boxes, custom-event RPC flags, variable replication, "
              "compile, graph screenshots) through editor Python and the bridge's ue_graph_* tools. It is source: "
              "run `%s build` once (a C++ toolchain is needed; the editor also offers to rebuild it when you open "
              "the project), restart the editor, then `uak graph-selftest` proves it works. Run the build again "
              "after an AgentKit update that changes the plugin. Editor only; packaged games get nothing from it. "
              "Turn it off with --no-graph-plugin or in setup.")

BRIDGE_ENABLE_HINT = ("re-run AgentKit/agentkit.cmd (or AgentKit/agentkit) and allow the editor change, or run it "
                      "with --editor-link bridge --allow-editor-config")
# local mode (AgentKit's files local): the plugin folder is not in version control, so teammates get nothing from it
BRIDGE_TEAMMATES_LOCAL = ("teammates get nothing from version control (the plugin folder stays on this computer); "
                          "each person who wants it runs setup.")
BRIDGE_SECURITY = ("Activation: it only serves on machines that ran AgentKit setup for this project "
                   "(AgentKit/.local/machine.json, not committed) or that set UAK_BRIDGE=on; teammates who just "
                   "sync the project get an idle plugin. Turn it off with UAK_BRIDGE=off or the editor argument "
                   "-NoAgentKitBridge. Security: it only listens on 127.0.0.1 and blocks browsers, but has no login "
                   "by default, so any other program or user account on this machine can call it and run Python "
                   "and console commands in your editor. To require a shared secret, set UAK_BRIDGE_TOKEN in the "
                   "editor's environment and have your agents send 'Authorization: Bearer <token>'; AgentKit's "
                   "own uak commands send it when UAK_BRIDGE_TOKEN is set (see the UE AgentKit README).")

# Plugin references we add are restricted to Editor targets so games never compile/stage them.
EDITOR_ONLY = {"TargetAllowList": ["Editor"]}
BRIDGE_ENTRY = {"TargetAllowList": ["Editor"], "WhitelistTargets": ["Editor"]}   # UE4 spelling too


def _check(cond, facts):
    if cond is None:
        return True
    from agentkit import templating
    return templating.check(cond, facts)


def mcp_plugin_descriptor(names):
    """The AgentKitMCP .uplugin text (local mode, native MCP): no code, no content, on by default, and it turns on
    `names` (Unreal MCP and its toolsets) for Editor targets only."""
    import json
    from collections import OrderedDict
    from agentkit import VERSION
    data = OrderedDict([
        ("FileVersion", 3), ("Version", 1), ("VersionName", VERSION), ("FriendlyName", "AgentKit MCP (local)"),
        ("Description", "UE AgentKit, local mode: turns on Epic's Unreal MCP plugin and its toolsets for the editor "
                        "on this computer only, without changing the shared .uproject. It has no code and no content "
                        "and adds nothing to packaged builds."),
        ("Category", "Editor"), ("CreatedBy", "UE AgentKit"), ("EnabledByDefault", True), ("CanContainContent", False),
        ("IsBetaVersion", False), ("IsExperimentalVersion", False), ("Installed", False),
        ("Plugins", [OrderedDict([("Name", n), ("Enabled", True), ("TargetAllowList", ["Editor"])]) for n in names]),
    ])
    return json.dumps(data, indent="\t") + "\n"


def native_target_ini(facts):
    """The ini file AgentKit writes the native MCP port into: the shared Default file, or in local mode the project's
    per-user layer (NATIVE_LOCAL_INI)."""
    return NATIVE_LOCAL_INI if facts.get("vcs_local") else NATIVE_INI


def native_plugins(engine, facts):
    names = ["ModelContextProtocol"]
    for name, cond in NATIVE_TOOLSETS:
        if engine.find_plugin(name) and _check(cond, facts):
            names.append(name)
    return names


def _load_quiet(path):
    """Descriptor dict at `path`, or None. Trailing commas and comments are read like UE's JSON reader does (many 5.8
    engine .uplugin files have them)."""
    try:
        text = util.read_text(path) if path else None
        data = util.loads_jsonc(text) if text is not None else None
    except (ValueError, RecursionError):        # not JSON, or text that cannot be decoded
        return None
    return data if isinstance(data, dict) else None


def _reference(entry, name):
    return isinstance(entry, dict) and entry.get("Name") == name


def _references(descriptor):
    plugins = descriptor.get("Plugins") if isinstance(descriptor, dict) else None
    return plugins if isinstance(plugins, list) else []


def _for_game(ref):
    """True when plugin reference `ref` (a "Plugins" item of a .uproject or .uplugin) turns its plugin on for the game's
    own targets: enabled and not limited to Editor targets (UE 5.8 FPluginReferenceDescriptor::IsEnabledForTarget)."""
    if not isinstance(ref, dict) or not isinstance(ref.get("Name"), str) or not ref.get("Enabled", True):
        return False
    allow = ref.get("TargetAllowList") or ref.get("WhitelistTargets")
    return not isinstance(allow, list) or any(t != "Editor" for t in allow)


def _game_enables(project, engine, name, via=()):
    """True when plugin `name` is on for the game's own targets, not only the editor. Follows UE 5.8's plugin manager
    (FPluginManager::ConfigureEnabledPlugins, ConfigureEnabledPluginForTarget): starting from the .uproject's references
    enabled for a target other than Editor, the plugins in the project's Plugins/ folder that are on by default and not
    listed there, and `name` itself when it is on by default, it follows each plugin's enabled dependencies (the
    "Plugins" list of its .uplugin), so a project that enables SmartObjects, which depends on GameplayAbilities, counts.
    Reaching a plugin in `via` (one known to depend on `name`) counts as reaching `name`. Engine plugins that are on by
    default are not walked: reading every engine descriptor takes seconds, and on stock UE 5.8 none of them leads to
    GameplayAbilities."""
    descriptor = project.descriptor if isinstance(project.descriptor, dict) else {}
    listed, queue = set(), []
    for ref in _references(descriptor):
        if isinstance(ref, dict) and isinstance(ref.get("Name"), str):
            listed.add(ref["Name"])
            if _for_game(ref):
                queue.append(ref["Name"])
    local, loaded = {}, {}
    for path in sorted(glob.glob(os.path.join(glob.escape(project.dir), "Plugins", "**", "*.uplugin"), recursive=True)):
        local.setdefault(os.path.splitext(os.path.basename(path))[0], path)

    def find(plugin):       # the project's own plugin wins over the engine's, as in UE
        if plugin not in loaded:
            loaded[plugin] = _load_quiet(local.get(plugin) or (engine.find_plugin(plugin) if engine is not None else ""))
        return loaded[plugin]

    for plugin in sorted(local):
        # a project plugin is on unless its descriptor says "EnabledByDefault": false (FPlugin::IsEnabledByDefault)
        if plugin not in listed and (find(plugin) or {}).get("EnabledByDefault") is not False:
            queue.append(plugin)

    if name not in listed and name not in local and not descriptor.get("DisableEnginePluginsByDefault"):
        if (find(name) or {}).get("EnabledByDefault") is True:
            return True
    wanted = set(via) | set([name])
    seen = set(queue)
    while queue:
        plugin = queue.pop()
        if plugin in wanted:
            return True
        for ref in _references(find(plugin)):
            if _for_game(ref) and ref["Name"] not in seen:
                seen.add(ref["Name"])
                queue.append(ref["Name"])
    return False


def _runtime_gaps(det, engine, names, notes, uproject):
    """Drops from `names` each toolset of NATIVE_RUNTIME_DEPENDENCIES whose runtime plugin the game does not turn on,
    with a note. One the .uproject already enables (an earlier AgentKit added it) stays, so the editor keeps loading
    the user's assets that need the plugin, and the note names the gap."""
    for toolset, runtime, label in NATIVE_RUNTIME_DEPENDENCIES:
        if toolset not in names or _game_enables(det.project, engine, runtime, via=(toolset,)):
            continue        # (a toolset entry that is not limited to Editor turns its dependency on for the game too)
        entry = '{"Name": "%s", "Enabled": true}' % runtime
        if any(_reference(p, toolset) and p.get("Enabled", True) for p in _references(det.project.descriptor)):
            notes.append("%s is enabled in %s for the editor only, so it turns %s on for the editor only: the game's "
                         "targets do not get it, and work that needs it runs in PIE but is missing from packaged "
                         "builds. Add %s to the Plugins list in %s (Edit > Plugins may show %s as on already, through "
                         "%s)." % (toolset, uproject, runtime, entry, uproject, label, toolset))
            continue
        names.remove(toolset)
        notes.append("AgentKit did not add the %s toolset: %s does not turn the %s plugin on for the game, and the "
                     "editor-only toolset would turn it on for the editor only, so work that needs it would run in PIE "
                     "but be missing from packaged builds. Turn on %s in Edit > Plugins (or add %s to the Plugins list "
                     "in %s), then re-run setup to add the toolset." % (toolset, uproject, runtime, label, entry,
                                                                          uproject))


# --------------------------------------------------------------------------- the MCP port the user already uses
# Reading only: unreadable or malformed files are skipped, so detection never stops a setup.

def _read(path):
    try:
        return util.read_text(path)
    except ValueError:              # undecodable UTF-16
        return None


def _parse_port(value):
    try:
        port = int(str(value).strip().strip('"'))
    except ValueError:
        return None
    return port if 1 <= port <= 65535 else None


def _platform_names():
    """(ini platform, saved-config folder) of this OS: Saved/Config/<PlatformName()>, which is WindowsEditor etc."""
    if sys.platform == "darwin":
        return "Mac", "MacEditor"
    if sys.platform.startswith(("win", "cygwin", "msys")):
        return "Windows", "WindowsEditor"
    return "Linux", "LinuxEditor"


def native_ini_layers():
    """Project ini files that can hold the native MCP settings (config=EditorPerProjectUserSettings), lowest
    precedence first: UE 5.8 ConfigHierarchy ProjectDefault, ProjectPlatform and GameDirUser, then the per-user file
    the editor saves (Editor Preferences) in Saved/Config/<platform>Editor/, which overrides them all.
    AgentKit writes only the first one (NATIVE_INI: the port, committed and shared)."""
    plat, saved = _platform_names()
    return [NATIVE_INI,
            "Config/%s/%sEditorPerProjectUserSettings.ini" % (plat, plat),
            "Config/UserEditorPerProjectUserSettings.ini",
            "Saved/Config/%s/EditorPerProjectUserSettings.ini" % saved]


def native_user_ini():
    """The per-user, per-machine native settings file (under Saved/, never versioned), where Editor Preferences saves
    Auto Start Server. The open editor rewrites it from memory, and it holds each user's own choice, so AgentKit never
    writes it. A re-run only removes the bAutoStartServer=True an earlier AgentKit (round 3-4) set there, where it
    still holds that value, and never puts back the value it replaced (recorded on whichever machine ran that setup)."""
    return native_ini_layers()[-1]


def _ini_doc(project_dir, rel):
    from agentkit import formats
    text = _read(os.path.join(project_dir, *rel.split("/")))
    return formats.IniDoc(text.encode("utf-8")) if text else None


def _drop_ours(doc, entries):
    """Edit IniDoc `doc` as the writer does once AgentKit's native-section keys `entries` (its manifest entries for
    that file) are no longer wanted (writer.take_back_ini): each goes back to the value it replaced, unless you
    changed it since; in the per-user Saved/ file AgentKit's own value is only removed."""
    from agentkit import writer
    for e in entries:
        writer.take_back_ini(doc, e, e["path"])


def _has_native_section(doc):
    header = "[%s]" % NATIVE_SECTION
    return doc is not None and any(line.strip() == header for line in doc.lines)


def ini_ports(project_dir, without_ours=False):
    """[(rel path, ServerPortNumber or None)] for each native ini layer that has the native MCP section, lowest
    precedence first. without_ours: each layer as it reads once AgentKit's own keys (AgentKit/manifest.json) are
    removed or their previous values restored, which is what the writer does when the link is no longer native
    (it deletes an emptied section, and an emptied file it created)."""
    ours = _our_native_entries(project_dir) if without_ours else {}
    found = []
    for rel in native_ini_layers():
        doc = _ini_doc(project_dir, rel)
        if doc is not None and rel in ours:
            _drop_ours(doc, ours[rel])
        if not _has_native_section(doc):
            continue
        value = doc.get(NATIVE_SECTION, "ServerPortNumber")
        found.append((rel, _parse_port(value) if value is not None else None))
    return found


_LOOPBACK = ("127.0.0.1", "localhost", "[::1]", "::1", "0.0.0.0")
_URL = re.compile(r"^https?://([^/:\s]+|\[[^\]\s]*\])(?::(\d+))?(?:[/?#]|$)", re.I)


def _url_port(value):
    """Port of the first loopback http(s) URL with an explicit port in an MCP entry (url, httpUrl, serverUrl or an
    argument of a stdio proxy such as mcp-remote), or None."""
    if isinstance(value, str):
        m = _URL.match(value.strip())
        if m and m.group(2) and (m.group(1).lower() in _LOOPBACK or m.group(1).startswith("127.")):
            return _parse_port(m.group(2))
        return None
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
    for item in items:
        port = _url_port(item)
        if port is not None:
            return port
    return None


# Epic's optional MCP proxy (Engine/Plugins/Experimental/ModelContextProtocol/Extras/Proxy/unreal_mcp_proxy): its
# installer replaces the direct unreal-mcp entry of an MCP client file with a stdio entry named unreal-mcp-proxy and
# keeps the entry it replaced under _upstreamEntry (Epic's Claude Code plugin, skills/unreal-mcp/references/setup.md:
# "Configure one Unreal connection, not both the proxy and a duplicate direct HTTP connection"). The exact JSON is not
# published, so the entry is read loosely: the name, the program it runs, an _upstreamEntry inside it, beside it or at
# the top of the file, and any URL on this machine inside it.
PROXY_KEY = "unreal-mcp-proxy"
PROXY_MARK = "_upstreamEntry"
PROXY_PROGRAM = "unreal_mcp_proxy"
_ANY_URL = re.compile(r"https?://(\[[^\]\s]*\]|[^/:\s\"']+):(\d{1,5})(?=[/?#\s\"']|$)", re.I)


def _all_ports(value):
    """Every port of a loopback http(s) URL found anywhere inside an MCP entry, in order."""
    out = []
    if isinstance(value, str):
        for m in _ANY_URL.finditer(value):
            host = m.group(1).lower()
            port = _parse_port(m.group(2))
            if port is not None and (host in _LOOPBACK or host.startswith("127.")):
                out.append(port)
    elif isinstance(value, dict):
        for item in value.values():
            out.extend(_all_ports(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            out.extend(_all_ports(item))
    return out


def _mentions(value, word):
    """True when `word` is a key or part of a text anywhere inside an MCP entry (lower case compare)."""
    if isinstance(value, str):
        return word.lower() in value.lower()
    if isinstance(value, dict):
        return any(word.lower() in str(k).lower() or _mentions(v, word) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(_mentions(v, word) for v in value)
    return False


def _file_servers(path, fmt, key):
    """{server name: entry} of one MCP client file ({} when it has none; None when it is missing or unreadable). A
    TOML file gives {key: text} per [table.name] table; a stray _upstreamEntry at the top of a JSON file is returned
    under that name."""
    text = _read(path)
    if not text:
        return None
    if fmt == "continue_yaml":
        return None
    if fmt == "toml":
        servers, current = {}, None
        head = re.compile(r'^\[\s*%s\s*\.\s*(?:"([^"]+)"|\'([^\']+)\'|([A-Za-z0-9_-]+))\s*(?:\.[^\]]*)?\]\s*(?:#.*)?$'
                          % re.escape(".".join(key)))
        for raw in util.norm_text(text).split("\n"):
            line = raw.strip()
            if line.startswith("["):
                m = head.match(line)
                current = (m.group(1) or m.group(2) or m.group(3)) if m else None
                if current is not None:
                    servers.setdefault(current, {})
            elif current is not None and line and not line.startswith("#") and "=" in line:
                k, _sep, v = line.partition("=")
                servers[current][k.strip().strip("\"'")] = v.strip()
        return servers
    try:
        doc = util.loads_jsonc(text)
    except ValueError:
        return None
    node = doc
    for part in key:
        node = node.get(part) if isinstance(node, dict) else None
    servers = dict((str(k), v) for k, v in node.items()) if isinstance(node, dict) else {}
    if isinstance(doc, dict) and PROXY_MARK in doc and PROXY_MARK not in servers:
        servers[PROXY_MARK] = doc[PROXY_MARK]
    return servers


def other_connections(path, fmt, key, port=None):
    """[(name, port or None, is proxy)] of the entries in one MCP client file that reach the Unreal editor under
    another name than AgentKit's unreal-mcp: Epic's proxy (named unreal-mcp-proxy, running unreal_mcp_proxy or keeping
    an _upstreamEntry), and, with `port`, any other entry with a URL on this machine at that port. An entry merely
    named like a further editor (Epic's docs: unreal-mcp-5-8, on a port of its own) is another editor's and is left
    out. The port of a proxy is the editor's port behind it."""
    from agentkit import adapters
    servers = _file_servers(path, fmt, key)
    out = []
    stray = _all_ports(servers.get(PROXY_MARK)) if servers else []
    for name, entry in (servers or {}).items():
        if name in (adapters.SERVER_KEY, PROXY_MARK):
            continue
        ports = _all_ports(entry)
        proxy = name.strip().lower() == PROXY_KEY or _mentions(entry, PROXY_MARK) or _mentions(entry, PROXY_PROGRAM)
        if proxy:
            upstream = _all_ports(entry.get(PROXY_MARK)) if isinstance(entry, dict) else []
            found = (upstream or ports or stray or [None])[0]
            out.append((name, found, True))
        elif port is not None and port in ports:
            out.append((name, port, False))
    return out


def client_specs():
    """[(path, format, key)] of every project-level MCP client file the built-in adapters write (first one wins)."""
    from agentkit import adapters
    out, seen = [], set()
    for spec in adapters.BUILTIN:
        for m in spec.get("mcp") or []:
            if m["path"] in seen:
                continue
            seen.add(m["path"])
            out.append((m["path"], m.get("format", "json"), list(m.get("key") or [m.get("table", "mcp_servers")])))
    return out


def _toml_entry(text, table):
    """(exists, port) of TOML table `table` (key list): its url = "..." line under a [table] header; a table defined
    another way (inline, dotted keys) only counts as existing."""
    from agentkit import formats
    if not formats.toml_defines(text, table):
        return False, None
    current = None
    for raw in util.norm_text(text).split("\n"):
        line = raw.strip()
        if line.startswith("["):
            inner, _rest = formats._toml_split(line[1:], "]") if not line.startswith("[[") else (None, None)
            current = formats.toml_key(inner) if inner is not None else None
            continue
        if current != table:
            continue
        key, value = formats._toml_split(line, "=")
        if key is not None and formats.toml_key(key) == ["url"]:
            return True, _url_port(value.strip().strip("\"'"))
    return True, None


def _client_entry(path, fmt, key):
    """(exists, port, JSON value or None) of the unreal-mcp entry in one client file."""
    from agentkit import adapters
    text = _read(path)
    if not text:
        return False, None, None
    if fmt == "toml":
        exists, port = _toml_entry(text, key + [adapters.SERVER_KEY])
        return exists, port, None
    if fmt == "continue_yaml":
        m = re.search(r"^\s*url:\s*[\"']?([^\"'\s#]+)", text, re.M)
        return True, _url_port(m.group(1)) if m else None, None
    try:
        node = util.loads_jsonc(text)
    except ValueError:
        return False, None, None
    for part in key + [adapters.SERVER_KEY]:
        if not isinstance(node, dict) or part not in node:
            return False, None, None
        node = node[part]
    return True, _url_port(node), node


def _manifest_owned(project_dir, rels=None):
    """{normalized absolute path: hashes AgentKit recorded for its JSON unreal-mcp value, or None for a TOML block /
    file of ours} for the MCP client files AgentKit/manifest.json lists (`rels`: also these workspace-relative
    files, for the MCP files of custom adapters)."""
    try:
        data = util.load_json(os.path.join(project_dir, "AgentKit", "manifest.json"), None)
    except ValueError:
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        return {}
    ws = data.get("workspace") or "."
    if not isinstance(ws, str):
        return {}
    from agentkit import adapters
    base = os.path.join(project_dir, ws)
    paths = set(rel for rel, _fmt, _key in client_specs()) | set(rels or [])
    owned = {}
    for e in data["entries"]:
        if not isinstance(e, dict) or e.get("path") not in paths:
            continue
        kind, key = e.get("kind"), e.get("key")
        path = _norm(os.path.join(base, *e["path"].split("/")))
        if kind == "json" and isinstance(key, list) and key and key[-1] == adapters.SERVER_KEY:
            owned[path] = set(h for h in (e.get("sha"), e.get("pending_sha")) if h)
        elif (kind == "block" and e.get("id") == "mcp") or kind == "file":
            owned[path] = None
    return owned


def _norm(path):
    return os.path.normcase(os.path.normpath(os.path.abspath(path)))


def client_entries(dirs, project_dir=None):
    """[(absolute path, port or None)] of the existing unreal-mcp entries in the MCP client files AgentKit manages,
    looked up in each folder of `dirs` (workspace first, then the project folder: Epic's GenerateClientConfig writes
    there). With project_dir, entries AgentKit/manifest.json records as AgentKit's own, unchanged since, are left out
    (the writer updates them); one the user edited since is kept by the writer, so it is listed."""
    owned = _manifest_owned(project_dir) if project_dir else {}
    out, seen = [], set()
    for d in dirs:
        for rel, fmt, key in client_specs():
            path = os.path.join(d, *rel.split("/"))
            norm = _norm(path)
            if norm in seen:
                continue
            seen.add(norm)
            exists, port, value = _client_entry(path, fmt, key)
            if not exists:
                continue
            if norm in owned and (owned[norm] is None or util.sha(value) in owned[norm]):
                continue
            out.append((path, port))
    return out


def _our_native_entries(project_dir):
    """{native ini layer rel path: [manifest entries]} of the keys AgentKit/manifest.json records as AgentKit's in
    the native MCP section of each native ini layer (NATIVE_INI and native_user_ini() in practice); {} without a
    readable manifest."""
    try:
        data = util.load_json(os.path.join(project_dir, "AgentKit", "manifest.json"), None)
    except ValueError:
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list) or \
            not isinstance(data.get("workspace") or ".", str):
        return {}
    ws = data.get("workspace") or "."
    layers = dict((_norm(os.path.join(project_dir, *rel.split("/"))), rel) for rel in native_ini_layers())
    out = {}
    for e in data["entries"]:
        if not (isinstance(e, dict) and e.get("kind") == "ini" and e.get("section") == NATIVE_SECTION and
                isinstance(e.get("key"), str) and isinstance(e.get("path"), str)):
            continue
        rel = layers.get(_norm(os.path.join(project_dir, ws, *e["path"].split("/"))))
        if rel:
            out.setdefault(rel, []).append(e)
    return out


def native_server_port(project_dir, dropping_ours=False):
    """(ini rel path, port, explicit) for Epic's native MCP server according to the ini layers: the highest-precedence
    ServerPortNumber (explicit True), else EPIC_DEFAULT_PORT when a layer has the section (explicit False);
    (None, None, False) when none has it. dropping_ours: the link is no longer native, so this run removes AgentKit's
    own keys from NATIVE_INI and native_user_ini() (restoring the values they replaced): those layers count as they
    read afterwards."""
    layers = ini_ports(project_dir, without_ours=dropping_ours)
    for rel, port in reversed(layers):
        if port is not None:
            return rel, port, True
    return (layers[-1][0], EPIC_DEFAULT_PORT, False) if layers else (None, None, False)


def existing_port(det):
    """The native MCP port this project's editor and MCP clients already use, or None (first-run default only;
    a saved editor_port always wins). In order: ServerPortNumber of the highest-precedence ini layer that sets it;
    the port of an existing unreal-mcp client entry; Epic's default port when native MCP is set up but no ini sets
    a port. Only for engines with native MCP: the bridge serves on its own per-project port."""
    engine = det.engine
    if engine is None or not engine.has_native_mcp:
        return None
    layers = ini_ports(det.project.dir)
    for _rel, port in reversed(layers):
        if port is not None:
            return port
    dirs = [det.workspace or det.project.dir, det.project.dir]
    entries = client_entries(dirs)
    for _path, port in entries:
        if port is not None:
            return port
    # Epic's proxy entry (it replaced the direct one): the editor's port is the one behind it
    for _path, _name, port, proxy in proxy_entries(dirs):
        if proxy and port is not None:
            return port
    if layers or entries:
        return EPIC_DEFAULT_PORT
    return None


def proxy_entries(dirs, port=None):
    """[(absolute path, name, port or None, is proxy)] of the other editor connections (other_connections) in the MCP
    client files AgentKit manages, looked up in each folder of `dirs`."""
    out, seen = [], set()
    for d in dirs:
        for rel, fmt, key in client_specs():
            path = os.path.join(d, *rel.split("/"))
            norm = _norm(path)
            if norm in seen:
                continue
            seen.add(norm)
            for name, found, proxy in other_connections(path, fmt, key, port):
                out.append((path, name, found, proxy))
    return out


def enabled_client_specs(enabled):
    """[(path, format, key, [adapters that read it])] of the project-level MCP client files the enabled agents
    read (custom adapters included; a file two agents share, such as .mcp.json, is listed once)."""
    out, index = [], {}
    for a in (enabled or {}).values():
        for m in a.get("mcp") or []:
            if not isinstance(m, dict) or not m.get("path"):
                continue
            if m["path"] in index:
                index[m["path"]][3].append(a)
                continue
            index[m["path"]] = (m["path"], m.get("format", "json"),
                                list(m.get("key") or [m.get("table", "mcp_servers")]), [a])
            out.append(index[m["path"]])
    return out


def proxy_cover(agents, facts):
    """(sentence, open) on what keeps a read-only role (code reviewer, Kit Doctor) from the editor's MCP server when
    it is reached through Epic's proxy entry, said per agent that reads the file, from what that agent really has
    (adapters.readonly_mcp_wall): Claude Code has a tool allowlist and hooks that see every MCP call; an agent whose
    read-only roles list their tools one by one gets no tool of a server AgentKit did not name; for every other agent
    nothing technical holds the role. `open` is true when at least one agent is of that last kind."""
    from agentkit import adapters, generate
    missing = set(facts.get("hooks_missing") or [])
    full, listed, none = [], [], []
    for a in agents:
        wall = adapters.readonly_mcp_wall(a)
        (full if wall == "full" else listed if wall == "list" else none).append(a)
    parts = []
    for a in full:
        hooked = bool(facts.get("hooks_write")) and bool(a.get("hooks")) and a.id not in missing
        parts.append("On %s the %sread-only roles' tool lists cover the editor's MCP server under that name too%s."
                     % (generate.short_name(a.name), "hooks and the " if hooked else "",
                        "" if hooked else " (its hooks are not installed)"))
    if listed:
        if facts.get("readonly_editor_mcp") and facts.get("native_mcp"):
            meta_ones = [a for a in listed if isinstance((a.get("agents") or {}).get("readonly_editor"), dict)]
            none_ones = [a for a in listed if a not in meta_ones]
            if meta_ones:
                parts.append("In %s the read-only roles (code reviewer, Kit Doctor) get only Epic's read-only "
                             "discovery tools of that server (--readonly-editor-mcp; call_tool stays withheld)."
                             % generate.join_names(generate.short_name(a.name) for a in meta_ones))
            if none_ones:
                parts.append("In %s the read-only roles (code reviewer, Kit Doctor) get no tool of that server: their "
                             "tool list names each tool they may use."
                             % generate.join_names(generate.short_name(a.name) for a in none_ones))
        else:
            parts.append("In %s the read-only roles (code reviewer, Kit Doctor) get no tool of that server: their tool "
                         "list names each tool they may use." % generate.join_names(generate.short_name(a.name)
                                                                                    for a in listed))
    if none:
        parts.append("AgentKit has no hook or tool list for %s that covers this server: a read-only role (code "
                     "reviewer, Kit Doctor) may reach the editor through it there, and only the rule text holds it "
                     "back." % generate.join_names(generate.short_name(a.name) for a in none))
    return " ".join(parts), bool(none)


def proxy_files(det, answers, facts, enabled):
    """One record per MCP client file of an enabled agent, in the folder agents are opened in, that holds Epic's
    proxy entry: OrderedDict(rel, path, name, port (the editor port behind the proxy, or None when the file does not
    say), agents, direct ("ours": AgentKit's own unreal-mcp entry is in the file too, "yours": one that is yours, or
    ""), kept). `kept`: the proxy is the project's one editor connection there, so setup writes no unreal-mcp entry
    into that file (and takes its own out). That is so only when Epic's MCP server is the project's editor link, and
    never when a direct entry works while the proxy does not: AgentKit's own entry stays while the proxy points at
    another port than the editor's, or at one the file does not name, and so does an entry of the owner's that
    points at the editor's port (the texts then name `unreal-mcp`, the entry that reaches the editor)."""
    from agentkit import adapters, profile
    if not facts.get("editor_link"):
        return []
    ws = profile.workspace_dir(det, answers)
    owned = _manifest_owned(det.project.dir, [spec[0] for spec in enabled_client_specs(enabled)])
    port = facts["editor"]["port"]
    out = []
    for rel, fmt, key, agents in enabled_client_specs(enabled):
        path = os.path.join(ws, *rel.split("/"))
        found = other_connections(path, fmt, key)
        if not found:
            continue
        name, their_port, _proxy = found[0]
        exists, direct_port, value = _client_entry(path, fmt, key)
        norm = _norm(path)
        direct = "" if not exists else "ours" if norm in owned and (
            owned[norm] is None or util.sha(value) in owned[norm]) else "yours"
        native = facts["editor"]["link"] == "native"
        works = direct == "ours" or (direct == "yours" and direct_port == port)
        kept = native and not (works and their_port != port)
        out.append(OrderedDict([("rel", rel), ("path", path), ("name", name), ("port", their_port),
                                ("agents", agents), ("direct", direct), ("kept", kept)]))
    return out


def kept_connections(det, answers, facts, enabled=None):
    """({workspace-relative client file: server name}, notes, the notes that name no problem) for the MCP client
    files of the enabled agents that hold Epic's proxy entry (proxy_files). Where Epic's MCP server is the project's
    editor link, the proxy is the one connection of that file: setup writes no unreal-mcp entry there, since Epic says
    to keep one Unreal connection, and an unreal-mcp entry of AgentKit's own next to it is removed by the writer; one
    that is yours stays, with a note. AgentKit's own entry is kept while the proxy points at another port than the
    editor's (it is then the entry that works; port_notes says how to make the ports match). With AgentKitBridge the
    proxy belongs to Epic's own server, which is not the project's editor link: AgentKit's entry is always written
    and kept, and one note says whose the proxy is. (Another entry that merely points at the editor's port keeps
    AgentKit's entry beside it: `uak doctor` names the two.)"""
    from agentkit import adapters, profile
    if not facts.get("editor_link"):
        return {}, [], []
    ws = profile.workspace_dir(det, answers)
    pdir = det.project.dir
    port = facts["editor"]["port"]
    kept, notes, fine = {}, [], []
    # local files: an MCP file in version control is never changed by setup (localmode.LocalRun.local_facts), so no
    # note may say that this run writes or removes an entry there
    frozen = set(facts.get("mcp_versioned") or [])
    cannot = ("the file is in version control, and with AgentKit's files local setup never changes such a file")
    for f in proxy_files(det, answers, facts, enabled):
        rel, name, their_port = f["rel"], f["name"], f["port"]
        cover, open_wall = proxy_cover(f["agents"], facts)
        problem = open_wall
        if facts["editor"]["link"] != "native":
            text = ("Editor link: %s has Epic's MCP proxy entry `%s`%s. It belongs to Epic's own MCP server, which is "
                    "not this project's editor link: agents reach the editor through AgentKitBridge, %s. Setup "
                    "leaves the proxy entry as it is; if you "
                    "do not use Epic's server, remove that entry." % (
                        rel, name, " (port %d)" % their_port if their_port else "",
                        "AgentKit's own `%s` entry (port %d), which setup writes and keeps" % (adapters.SERVER_KEY, port)
                        if rel not in frozen else
                        "the `%s` entry (port %d) that is in that file" % (adapters.SERVER_KEY, port) if f["direct"]
                        else "with an `%s` entry for port %d (%s). Setup cannot write that entry into %s (%s): add "
                             "it by hand" % (adapters.SERVER_KEY, port, facts["editor"]["url"], rel, cannot)))
            if rel in frozen and not f["direct"]:
                problem = True
            if their_port == port:
                problem = True
                text += (" It points at AgentKitBridge's own port, so agents get two connections to the same editor: "
                         "remove the proxy entry.")
        elif not f["kept"]:
            problem = True
            mine = f["direct"] == "yours"
            text = ("Editor link: %s has Epic's MCP proxy entry `%s` %s next to %s `%s` entry (port %d, "
                    "the port the editor is set to). Setup %s: %s entry is the one that reaches the "
                    "editor. %s" % (
                        rel, name, "for port %d" % their_port if their_port else "whose port setup could not read",
                        "your own" if mine else "AgentKit's own", adapters.SERVER_KEY, port,
                        "changes neither" if mine else "keeps both", "your `%s`" % adapters.SERVER_KEY if mine else
                        "AgentKit's",
                        ("Give the proxy the editor's port, or remove the proxy entry. " if mine else "") +
                        "See the port mismatch note for the fix." if their_port else
                        "If the proxy connects to port %d too, delete %s entry or re-run setup after you "
                        "wrote the port into the proxy entry: Epic says to keep one Unreal connection, not the proxy "
                        "and a direct one." % (port, "your `%s`" % adapters.SERVER_KEY if mine else "AgentKit's")))
        else:
            kept[rel] = name
            text = ("Editor link: %s already has Epic's MCP proxy entry `%s`%s. Setup leaves it as it is and adds no "
                    "`%s` entry next to it (Epic: keep one Unreal connection, not the proxy and a direct one)." % (
                        rel, name, " (editor port %d)" % their_port if their_port else "", adapters.SERVER_KEY))
            if f["direct"]:
                problem = True
                text += (" That file also has a direct `%s` entry. Setup cannot take it out (%s): delete one of the "
                         "two by hand." % (adapters.SERVER_KEY, cannot) if rel in frozen else
                         " This run removes AgentKit's own `%s` entry from that file." % adapters.SERVER_KEY
                         if f["direct"] == "ours" else
                         " That file also has a direct `%s` entry that is yours: delete one of the two." %
                         adapters.SERVER_KEY)
            if their_port is None:
                problem = True
                text += (" Setup could not read which port this entry connects to. The editor is set to port %d: "
                         "make sure the proxy uses %d too (Epic's default is 8000), or re-run setup and enter the "
                         "proxy's port at 'Editor MCP port'." % (port, port))
            elif their_port != port:
                problem = True
        text += " " + cover if cover else ""
        notes.append(text)
        if not problem:
            fine.append(text)
    if _norm(ws) != _norm(pdir):
        for path, name, _port, _proxy in proxy_entries([pdir]):
            notes.append("Editor link: %s has Epic's MCP proxy entry `%s`, which an agent opened in %s does not read. "
                         "An agent started in the project folder gets that entry and AgentKit's own: start agents in "
                         "%s, or move the entry into that folder's file and re-run setup." % (
                             _rel(path, ws), name, ws, ws))
    return kept, notes, fine


def _server_key():
    from agentkit import adapters
    return adapters.SERVER_KEY


def _rel(path, ws):
    try:
        return util.relposix(path, ws)
    except ValueError:              # another drive
        return path


def port_notes(det, answers, facts, writes_ini, enabled=None):
    """Warnings when the port agents are told to use is not the one the editor or a kept client entry uses."""
    from agentkit import profile
    target = native_target_ini(facts)
    port = facts["editor"]["port"]
    link = facts["editor"]["link"]
    ws = profile.workspace_dir(det, answers)
    pdir = det.project.dir
    prefix = facts["paths"]["project"]          # ini paths as the workspace sees them, like the writer's notes
    out = []
    if link == "native":
        layers = ini_ports(pdir)
        kept = writes_ini and _port_kept(pdir, port, target)
        sets_port = writes_ini and not kept     # this run sets the target ini's ServerPortNumber to `port`
        # what this run writes overrides the layers below the target, not the ones above it
        above = native_ini_layers()[native_ini_layers().index(target):]
        override = [(rel, p) for rel, p in layers if p is not None and not (sets_port and rel == target) and
                    not (sets_port and rel not in above)]
        if override and override[-1][1] != port:
            rel, theirs = override[-1]
            how = (" (your edit, which AgentKit keeps)" if kept and rel == target else
                   ", which overrides AgentKit's setting" if writes_ini else "")
            out.append("Editor MCP port mismatch: %s sets ServerPortNumber=%d%s, so the editor serves MCP on port %d, "
                       "not on %d that agents are told to use. Fix: remove ServerPortNumber from that file (or set "
                       "Editor Preferences > Model Context Protocol > Server Port Number = %d), or " % (
                           prefix + rel, theirs, how, theirs, port, port) + PORT_FIX % theirs + ".")
        elif sets_port:
            ours = [p for rel, p in layers if rel == target and p is not None]
            if ours and ours[0] != port:
                out.append("Native Unreal MCP: ServerPortNumber in %s changes from %d to %d (uninstall undoes it). "
                           "MCP clients you set up yourself for port %d need the new port." % (
                               prefix + target, ours[0], port, ours[0]))
    native = None                   # Epic's native server port when the bridge runs on an engine that has one
    if link == "bridge" and det.engine is not None and det.engine.has_native_mcp:
        rel, native, explicit = native_server_port(pdir, dropping_ours=True)
        if native is None and (det.engine.major, det.engine.minor) >= (5, 9):
            # UE 5.9: Epic's own server is on by default and starts with the editor, with no ini line at all
            native = EPIC_DEFAULT_PORT
        if native == port:
            other = profile.default_port(det.project.name)
            if rel is None:
                how = ("on UE 5.9 Epic's own MCP server starts with the editor and uses its default port %d (Epic's "
                       "5.9 preview documentation)" % port)
            elif explicit:
                how = "%s gives Epic's native MCP server port %d" % (prefix + rel, port)
            else:
                how = ("%s sets up Epic's native MCP server without a ServerPortNumber, so it uses its default port %d"
                       % (prefix + rel, port))
            out.append("Editor MCP port clash: %s, the port AgentKitBridge uses, so they cannot both serve while the "
                       "editor runs. Fix: " % how + PORT_FIX % (other if other != port else port + 1) + ".")
    dirs = [ws] if _norm(ws) == _norm(pdir) else [ws, pdir]
    # Epic's proxy on another port than the editor's. Only where Epic's MCP server is the project's editor link: with
    # AgentKitBridge the proxy is Epic's own server's (kept_connections says so), and moving the bridge onto that
    # server's port would only make the two clash.
    beside = dict((_norm(f["path"]), f) for f in proxy_files(det, answers, facts, enabled))
    for path, name, theirs, proxy in proxy_entries(dirs) if link == "native" else ():
        if proxy and theirs is not None and theirs != port:
            ours_kept = _norm(path) in beside and not beside[_norm(path)]["kept"]
            mine = ours_kept and beside[_norm(path)]["direct"] == "yours"
            out.append("Editor MCP port mismatch: Epic's MCP proxy entry `%s` in %s connects to port %d, but the "
                       "Unreal Editor MCP server is set to port %d (%s), so %s. Fix: " % (
                           name, _rel(path, ws), theirs, port, facts["editor"]["url"],
                           "that entry does not reach the editor. Agents still reach it through your own `%s` "
                           "entry in the same file" % _server_key() if mine else
                           "that entry does not reach the editor. Agents still reach it through AgentKit's own `%s` "
                           "entry in the same file, which setup keeps until the two ports match" % _server_key()
                           if ours_kept else
                           "agents using that entry cannot reach the editor. Setup did not change the proxy entry")
                       + PORT_FIX % theirs + ", or install the proxy again for port %d%s." % (
                           port, "" if mine or not ours_kept else
                           "; setup then keeps the proxy as the one connection"))
    wrong = [(path, p) for path, p in client_entries(dirs, pdir) if p is not None and p != port]
    if wrong:
        where = ", ".join("%s (port %d)" % (_rel(path, ws), p) for path, p in wrong)
        what = "the Unreal Editor MCP server" if link == "native" else "AgentKitBridge"
        # never advise moving the bridge onto the native server's port: that only trades this note for a clash
        advisable = [p for _path, p in wrong if p != native]
        fix = (" Fix: delete that entry and re-run setup (AgentKit then writes its own), or " + PORT_FIX % advisable[0]
               if advisable else
               " That entry points at Epic's native MCP server (port %d), not at AgentKitBridge. Fix: delete it and "
               "re-run setup (AgentKit then writes its own), or switch the editor link to native" % native)
        out.append("Editor MCP port mismatch: your own unreal-mcp entry in %s was kept, but %s uses port %d (%s), so "
                   "agents using that entry cannot reach the editor.%s." % (where, what, port, facts["editor"]["url"],
                                                                            fix))
    return out


# --------------------------------------------------------------------------- where Unreal's HTTP server listens
# UE 5.8 HTTPServer (Engine/Source/Runtime/Online/HTTPServer/Private/HttpServerConfig.cpp, HttpListener.cpp): every
# FHttpServerModule listener, the native MCP server's included, binds to [HTTPServer.Listeners] DefaultBindAddress
# of the Engine config (GEngineIni; "localhost" when unset), unless a ListenerOverrides entry for its port sets
# BindAddress. "localhost" is loopback, "any" all interfaces, anything else an IP address.

HTTP_LISTENERS = "HTTPServer.Listeners"


def engine_ini_layers():
    """Project Engine ini files, lowest precedence first: UE 5.8 ConfigHierarchy ProjectDefault, ProjectPlatform and
    GameDirUser, then the file the editor saves in Saved/Config/<platform>Editor/."""
    plat, saved = _platform_names()
    return ["Config/DefaultEngine.ini",
            "Config/%s/%sEngine.ini" % (plat, plat),
            "Config/UserEngine.ini",
            "Saved/Config/%s/Engine.ini" % saved]


def _listener_settings(project_dir):
    """((rel, DefaultBindAddress) or None, [(rel, ListenerOverrides entry)]) merged over engine_ini_layers() the way
    the config system combines them: a plain Key= line replaces what lower layers set, + and . add, - removes an
    equal entry and ! clears."""
    bind, overrides = None, []
    for rel in engine_ini_layers():
        text = _read(os.path.join(project_dir, *rel.split("/")))
        if not text:
            continue
        section, replaced = None, False
        for raw in util.norm_text(text).split("\n"):
            line = raw.strip()
            if not line or line[0] in ";#":
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip()
                continue
            if section != HTTP_LISTENERS:
                continue
            key, _sep, value = line.partition("=")
            key, value = key.strip(), value.strip()
            op = key[:1] if key[:1] in ("+", ".", "-", "!") else ""
            name = key[len(op):].strip()
            if name.lower() == "defaultbindaddress" and op in ("", "+", "."):
                bind = (rel, value.strip('"'))
            elif name.lower() == "listeneroverrides":
                if op == "!":
                    overrides = []
                elif op == "-":
                    overrides = [o for o in overrides if o[1] != value]
                elif op == "" and not replaced:
                    overrides, replaced = [(rel, value)], True
                else:
                    overrides.append((rel, value))
    return bind, overrides


def _fparse_value(stream, match):
    """FParse::Value(Stream, Match, FString&): the text after the first case-insensitive occurrence of `match`
    outside double quotes ("quoted value" or up to , ) or whitespace), or None."""
    lower, want, i, quoted = stream.lower(), match.lower(), 0, False
    while i < len(stream):
        if stream[i] == '"':
            quoted = not quoted
        elif not quoted and lower.startswith(want, i):
            rest = stream[i + len(match):]
            if rest.startswith('"'):
                end = rest.find('"', 1)
                return rest[1:end] if end >= 0 else rest[1:]
            return re.match(r"[ \t]*([^,) \t]*)", rest).group(1)
        i += 1
    return None


def http_bind_address(project_dir, port):
    """(rel path, setting, address) the editor's HTTP server binds `port` to, per the project's Engine ini files:
    setting is "DefaultBindAddress" or "ListenerOverrides"; rel is None for the engine default "localhost"."""
    bind, overrides = _listener_settings(project_dir)
    rel, setting, address = (bind[0], "DefaultBindAddress", bind[1]) if bind else (None, "DefaultBindAddress",
                                                                                  "localhost")
    for orel, entry in overrides:
        # HttpServerConfig.cpp: parentheses dropped, Port= required (Strtoi), the first override for the port wins
        text = entry.strip().replace("(", "").replace(")", "")
        value = _fparse_value(text, "Port=")
        m = re.match(r"[+-]?\d+", value or "")
        if value is None or not m or int(m.group(0)) != port:
            continue
        override = _fparse_value(text, "BindAddress=")
        if override is not None:
            rel, setting, address = orel, "ListenerOverrides", override
        break
    return rel, setting, address


def _network_exposed(address):
    """True when Unreal's HTTP listener on `address` accepts connections from other machines: "any", or a valid IP
    address that is not loopback (an invalid one makes the listener fail instead)."""
    value = (address or "").strip().lower()
    if value == "any":
        return True
    if value in ("", "localhost"):
        return False
    try:
        return not ipaddress.ip_address(value.strip("[]")).is_loopback
    except ValueError:
        return False


def bind_notes(det, facts):
    """A warning when the project's Engine config makes the native MCP server listen beyond 127.0.0.1."""
    port = facts["editor"]["port"]
    rel, setting, address = http_bind_address(det.project.dir, port)
    if not _network_exposed(address):
        return []
    where = "all network interfaces" if address.strip().lower() in ("any", "0.0.0.0", "::", "[::]") else address
    return ["Editor MCP server reachable from the network: %s sets [%s] %s, so Unreal's HTTP server, and with it the "
            "native MCP server on port %d, listens on %s, not only on 127.0.0.1. It has no login: anyone who can "
            "reach this machine on port %d can call its tools, which change your project and its settings. Unless "
            "another device must reach it, add +ListenerOverrides=(Port=%d, BindAddress=localhost) to [%s] in "
            "%sConfig/DefaultEngine.ini (Remote Control keeps the address it uses), and keep port %d closed in "
            "your firewall." % (facts["paths"]["project"] + rel, HTTP_LISTENERS,
                                ("%s=%s" % (setting, address)) if setting == "DefaultBindAddress" else
                                "ListenerOverrides for port %d with BindAddress=%s" % (port, address),
                                port, where, port, port, HTTP_LISTENERS, facts["paths"]["project"], port)]


def _committed_autostart(project_dir):
    """The committed native ini layers (NATIVE_INI, the platform one) that still set bAutoStartServer=True once
    AgentKit's own keys are gone from them: an unauthenticated server that starts in every teammate's editor."""
    ours = _our_native_entries(project_dir)
    found = []
    for rel in native_ini_layers()[:2]:
        doc = _ini_doc(project_dir, rel)
        if doc is None:
            continue
        _drop_ours(doc, [e for e in ours.get(rel, []) if e["key"] == "bAutoStartServer"])
        value = doc.get(NATIVE_SECTION, "bAutoStartServer")
        if value is not None and value.strip().strip('"').lower() in ("true", "1", "yes", "on"):
            found.append(rel)
    return found


def _earlier_autostart(project_dir, rel):
    """(entry, current value) of the bAutoStartServer AgentKit/manifest.json records as AgentKit's in native ini layer
    `rel` (an earlier AgentKit wrote it; this one no longer does), or None."""
    for e in _our_native_entries(project_dir).get(rel, []):
        if e["key"] == "bAutoStartServer":
            doc = _ini_doc(project_dir, rel)
            return e, doc.get(NATIVE_SECTION, e["key"]) if doc is not None else None
    return None


def _port_kept(project_dir, port, target=NATIVE_INI):
    """True when the target ini's ServerPortNumber is one you changed after AgentKit wrote it (writer.ini_kept): the
    writer keeps it instead of setting `port`."""
    from agentkit import writer
    found = _ini_doc(project_dir, target)
    current = found.get(NATIVE_SECTION, "ServerPortNumber") if found is not None else None
    if current is None or current == str(port):
        return False
    return any(e["key"] == "ServerPortNumber" and writer.ini_kept(e, current)
               for e in _our_native_entries(project_dir).get(target, []))


# Epic's own skills for Claude Code (its plugin "Unreal Engine Skills for Claude Code": the skills unreal-mcp,
# create-toolset and unreal-skill). uak.py has the same name and the same one-line rule (`uak doctor`, "Epic skills").
EPIC_CLAUDE_PLUGIN = "unreal-engine-skills-for-claude-code"
EPIC_SKILLS_RULE = ("Where Epic's skills and this project's rules differ, the project's rules win (they know this "
                    "project's engine, version control and setup): a full build with the editor closed after a new or "
                    "changed UPROPERTY, UFUNCTION or UCLASS (not Live Coding); save all only via `uak save` (backs up "
                    "existing files first, never raw Save All); no .uproject or Saved/ ini edit to turn MCP on (setup "
                    "did that)")


def epic_claude_plugin(det, answers, own=True):
    """Where Epic's Claude Code plugin can be seen for this project, as short texts ([] when nowhere): turned on in
    `enabledPlugins` of the project's or the user's Claude settings, a copy in a `.claude/plugins` folder of the
    project, or the user's list of installed plugins. Read-only, and only for setup's notes: no generated file
    depends on it (the user's own folder differs per computer). own: Claude Code is one of the project's agents, so
    the user's own settings and plugin list count too (they are true for the computer, not for a project set up for
    Codex alone). A plugin a settings file switches off (`enabledPlugins` false) is not counted from the installed
    list."""
    from agentkit import profile
    ws = os.path.normpath(profile.workspace_dir(det, answers))
    pdir = os.path.normpath(det.project.dir)
    folders = [ws] + ([pdir] if os.path.normcase(pdir) != os.path.normcase(ws) else [])
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(util.home(), ".claude")
    files = [(os.path.join(d, ".claude", name), ".claude/" + name) for d in folders
             for name in ("settings.json", "settings.local.json")]
    if own:
        files.append((os.path.join(home, "settings.json"), "your own Claude settings"))
    seen, off = [], False
    for full, label in files:
        data = _load_quiet(full)
        enabled = data.get("enabledPlugins") if data else None
        if not isinstance(enabled, dict):
            continue
        values = [v for k, v in enabled.items() if str(k).startswith(EPIC_CLAUDE_PLUGIN)]
        if any(values) and label not in seen:
            seen.append(label)
        elif values and not any(values):
            off = True
    for d in folders:
        root = os.path.join(d, ".claude", "plugins")
        base = root.rstrip(os.sep).count(os.sep)
        for cur, dirs, names in os.walk(root) if os.path.isdir(root) else ():
            if cur.count(os.sep) - base >= 4:
                dirs[:] = []
            hit = os.path.basename(cur).startswith(EPIC_CLAUDE_PLUGIN)
            if not hit and "plugin.json" in names and os.path.basename(cur) == ".claude-plugin":
                hit = (_load_quiet(os.path.join(cur, "plugin.json")) or {}).get("name") == EPIC_CLAUDE_PLUGIN
            if hit:
                if ".claude/plugins" not in seen:
                    seen.append(".claude/plugins")
                break
    listed = own and not off and \
        EPIC_CLAUDE_PLUGIN in (_read(os.path.join(home, "plugins", "installed_plugins.json")) or "")
    if listed and "your own Claude settings" not in seen:
        seen.append("your installed Claude plugins")
    return seen


def epic_skills_note(det, answers, facts, claude=True):
    """The setup note when Epic's Claude Code plugin can be seen, or None: the agent then has two sets of
    instructions, and the note says which wins. claude: Claude Code is one of the project's agents."""
    from agentkit import profile
    seen = epic_claude_plugin(det, answers, own=claude)
    proxy = []
    if not seen:
        # Epic's MCP proxy entry is a sign too: its setup steps are part of Epic's plugin
        ws = profile.workspace_dir(det, answers)
        for path, _name, _port, is_proxy in proxy_entries([ws, det.project.dir]):
            rel = _rel(path, ws)
            if is_proxy and rel not in proxy:
                proxy.append(rel)
        if not proxy:
            return None
    tail = ""
    if facts.get("bridge"):
        tail = (" Here `unreal-mcp` is AgentKitBridge with `ue_*` tools, not Epic's server: the tool names in Epic's "
                "`unreal-mcp` skill do not apply.")
    elif facts.get("native_mcp") and facts.get("vcs_local"):
        tail = (" With AgentKit's files local, Unreal MCP is already on through %sPlugins/AgentKitMCP: nothing is "
                "added to the shared .uproject." % facts["paths"]["project"])
    more = ("%srules/ue-editor-link.md (\"Next to Epic's own skills\")" if facts.get("editor_link") else
            "%srules/agent-safety.md (\"When another tool's instructions disagree with these rules\")"
            ) % facts["paths"]["agentkit"]
    if seen:
        lead = ("Epic's Unreal skills for Claude Code are on (seen in %s), so Claude Code has two sets of "
                "instructions." % ", ".join(seen))
    else:
        lead = ("Epic's MCP proxy is set up here (its entry is in %s). Its setup steps come with Epic's Unreal skills "
                "for Claude Code: if those skills are installed too (setup sees them only in the Claude settings and "
                "plugin folders), Claude Code has two sets of instructions." % ", ".join(proxy))
    return "%s %s.%s The agents are told the same; more: %s." % (lead, EPIC_SKILLS_RULE, tail, more)


def native_security(facts):
    """The security sentences of the setup note on Epic's MCP server. They say only what Epic's own texts confirm:
    no login on the server (5.8 and 5.9 pages); on UE 5.9 a tool that runs editor Python (`execute_python`); on UE 5.8
    a script tool whose reach Epic's texts describe in two ways (its plugin README: arbitrary Python inside the editor
    process; its UEFN page: no `unreal` module, six allowed imports)."""
    base = ("Security: the server has no login, so any other program or user account on this computer can call the "
            "editor's tools while it runs, and those tools can change and delete things in the project. ")
    if facts.get("mcp_autostart"):
        return base + ("Epic's 5.9 page adds that a web page served from this computer can call them too. On UE 5.9 "
                       "the tools include `execute_python`, which runs any Python inside the editor: treat the "
                       "running server like a program that can do whatever you can do in the editor.")
    return base + ("Epic's own README says its script tool, `execute_tool_script`, runs arbitrary Python inside the "
                   "editor; AgentKit could not confirm how far that goes on UE 5.8, so treat the running server like "
                   "a program that can do whatever you can do in the editor.")


def native_step(facts, port=None):
    """7.1: what the human does to turn Epic's MCP on where setup did not (no yes to editor changes, or a plugin
    project): the words of setup's own note, which the texts for agents repeat (profile: fact native_step)."""
    port = facts["editor"]["port"] if port is None else port
    if facts.get("mcp_autostart"):
        return ("On UE 5.9 'Unreal MCP' is on by default: in the editor enable 'All Toolsets' or the toolsets you "
                "want (Edit > Plugins) and set %s > Server Port Number = %d." % (facts["mcp_prefs"], port))
    return ("In the editor enable 'Unreal MCP' + 'All Toolsets' (Edit > Plugins), set Editor Preferences > Model "
            "Context Protocol > Server Port Number = %d and Auto Start Server = on." % port)


def outputs(det, answers, facts, notes, enabled=None):
    link = facts["editor"]["link"]
    engine = det.engine
    p = facts["paths"]["project"]
    uproject = p + det.project.filename
    outs = []
    consent = bool(answers.get("editor_consent"))
    local = bool(facts.get("vcs_local"))
    if link == "native" and engine is not None and engine.has_native_mcp:
        port = facts["editor"]["port"]
        if consent and det.project.kind == "game":
            names = native_plugins(engine, facts)
            _runtime_gaps(det, engine, names, notes, uproject)
            if local:
                # local mode: the plugins are turned on by AgentKit's own local carrier plugin, not the .uproject
                outs.append(FileOut(p + MCP_PLUGIN_DIR + MCP_PLUGIN_NAME + ".uplugin", mcp_plugin_descriptor(names),
                                    "editor", newline="\r\n"))
            else:
                for name in names:
                    outs.append(UpluginOut(uproject, name, "editor", extra=EDITOR_ONLY))
            # Only the port is written: into the committed Default ini, so every teammate's server matches the
            # committed agent configs, or in local mode into the project's per-user ini (NATIVE_LOCAL_INI). Auto-start
            # stays each user's own Editor Preference (Epic's default: off on UE 5.8, on on UE 5.9): a committed True
            # would start an unauthenticated server in every teammate's editor on 5.8, and the per-user Saved/ ini
            # holds each user's own choice and is rewritten from memory by the open editor.
            outs.append(IniOut(p + native_target_ini(facts), NATIVE_SECTION, "ServerPortNumber", port, "editor"))
            # UE 5.9 (Epic's 5.9 preview documentation): the server starts with the editor by default, and its
            # settings moved to Editor Preferences > Agentic Workflows
            autostart = bool(facts.get("mcp_autostart"))
            if autostart:
                start = ("leave Auto Start Server on in %s (Epic's default on UE 5.9), or start the editor with "
                         "`%s editor`" % (facts["mcp_prefs"], facts["paths"]["uak"]))
            else:
                start = ("start the editor with `%s editor`, which starts the server, or turn on %s > Auto Start "
                         "Server (the editor saves that for you only)" % (facts["paths"]["uak"], facts["mcp_prefs"]))
            if local:
                who = ("AgentKit's files are local to this computer: the plugins are turned on by %s%s (on by default, "
                       "editor only) and the port is set in %s, so the shared %s and Default ini are not changed. "
                       "Teammates run setup themselves" % (p, MCP_PLUGIN_DIR + MCP_PLUGIN_NAME + ".uplugin",
                                                           p + NATIVE_LOCAL_INI, uproject))
            elif autostart:
                who = ("Teammates who sync get the plugins and port %d, and the server starts in their editors too"
                       % port)
            else:
                who = "Teammates who sync get the plugins and port %d and start the server the same way" % port
            if autostart:
                starts = ("On UE 5.9 its MCP server starts with the editor (Epic's default; `%s editor` starts it in "
                          "any case) and listens on %s" % (facts["paths"]["uak"], facts["editor"]["url"]))
            else:
                starts = ("Its MCP server does not start by itself (Epic's default on UE 5.8): %s; it then listens "
                          "on %s" % (start, facts["editor"]["url"]))
            notes.append("Native Unreal MCP: restart the editor once so the newly enabled plugins load. %s. %s. %s"
                         % (starts, who, native_security(facts)))
            from agentkit import writer
            earlier = _earlier_autostart(det.project.dir, NATIVE_INI)
            if earlier and not writer.ini_kept(*earlier):
                notes.append("Native Unreal MCP: an earlier AgentKit setup set bAutoStartServer=True in %s, which is "
                             "committed, so the unauthenticated server started in every teammate's editor. This run "
                             "removes it there (restoring the value it replaced). To have the server start with the "
                             "editor, %s." % (p + NATIVE_INI, start))
            earlier = _earlier_autostart(det.project.dir, native_user_ini())
            if earlier:
                entry, current = earlier
                # the entry may come from another machine (the manifest is committed): its previous value is that
                # machine's, so nothing is put back here (writer.take_back_ini)
                if writer.ini_kept(entry, current):
                    what = "Your bAutoStartServer=%s there is kept." % current
                elif current is None:
                    what = "It is not set in this machine's file, which AgentKit leaves as it is."
                else:
                    what = ("This run removes bAutoStartServer=%s from this machine's file, so the server no longer "
                            "starts with the editor here (if you turned Auto Start Server on yourself, turn it back "
                            "on)." % current)
                notes.append("Native Unreal MCP: an earlier AgentKit setup turned on auto-start in %s, the per-user "
                             "Editor Preferences file, and recorded that in the committed AgentKit/manifest.json. "
                             "AgentKit no longer writes that file: it holds each user's own choice, and the open editor "
                             "rewrites it. %s To have the server start with the editor, %s." % (
                                 p + native_user_ini(), what, start))
        else:
            # 7.1: the human's step is one text (native_step): the rule, AGENTS.md and the role files say the same
            # words, instead of telling agents that the plugins are on
            again = (" Or let setup do it: run it again with --allow-editor-config." if det.project.kind == "game"
                     else "")
            if facts.get("mcp_autostart"):
                notes.append("Native Unreal MCP is available but AgentKit did not turn its toolsets on. %s %s%s"
                             % (native_step(facts, port), native_security(facts), again))
            else:
                notes.append("Native Unreal MCP is available but plugins were not enabled. %s%s"
                             % (native_step(facts, port), again))
        for rel in _committed_autostart(det.project.dir):
            notes.append("Native Unreal MCP: %s sets bAutoStartServer=True. That file is committed, so the MCP server "
                         "(no login) starts in every teammate's editor who syncs. Unless that is intended, remove the "
                         "line; each user can turn on Auto Start Server in Editor Preferences instead (saved per "
                         "user).%s" % (p + rel, " On UE 5.9 the server starts by default even without that line."
                                       if facts.get("mcp_autostart") else ""))
        notes.extend(bind_notes(det, facts))
        notes.extend(port_notes(det, answers, facts, consent and det.project.kind == "game", enabled))
    elif link == "native":
        # 7.1: Epic's MCP chosen (--editor-link native, an answers file, a saved answer) where setup cannot turn it
        # on; this used to pass without a word, and the agents' MCP files then name a server that never answers
        if engine is not None:
            notes.append("Warning: the editor link is \"native\" (Epic's Unreal MCP), but this engine (UE %s) does not "
                         "have it: it comes with UE 5.8. Nothing will answer at %s, and the texts for agents say so. "
                         "Pick another link: run setup again with --editor-link bridge (AgentKitBridge, AgentKit's "
                         "own small plugin, which works on this engine) or --editor-link none."
                         % (engine.version, facts["editor"]["url"]))
        else:
            notes.append("Warning: the editor link is \"native\" (Epic's Unreal MCP), but setup found no engine, so it "
                         "could not check that this engine has it (UE 5.8 or newer) and enabled no plugin. Run "
                         "setup again with --engine <engine folder>.")
    elif link == "bridge":
        if det.project.kind != "game":
            notes.append("AgentKitBridge needs a game project (.uproject); it was not installed.")
        elif not consent:
            # No plugin files at all: the plugin is committed, so it would reach every teammate's editor.
            notes.append("AgentKitBridge was NOT installed because editor changes were not allowed, so agents have "
                         "no live editor access (%s will not answer). To enable it later, %s."
                         % (facts["editor"]["url"], BRIDGE_ENABLE_HINT))
        else:
            by_uplugin = facts.get("bridge_activation") == "uplugin"
            for path in _content.listdir("bridge_plugin/"):
                rel = path[len("bridge_plugin/"):]
                newline = "\r\n" if rel.endswith(".uplugin") else "\n"
                text = _content.read(path)
                if by_uplugin and rel.endswith(".uplugin"):
                    text = bridge_uplugin_enabled_by_default(text)
                outs.append(FileOut(p + BRIDGE_PLUGIN_DIR + rel, text, "editor", newline=newline))
            if by_uplugin:
                # Activation through the plugin's own descriptor: nothing is written to the .uproject. The plugin is
                # then listed for every target, but it has no code modules and its Python content is editor-only
                # (PythonScriptPlugin is an editor plugin), so packaged builds still get nothing from it.
                how = ("It is turned on by \"EnabledByDefault\": true in its own .uplugin (%s: no .uproject entry); "
                       "Edit > Plugins shows it enabled. " % ("AgentKit's files are local to this computer" if local
                                                             else "your choice"))
            else:
                # The .uplugin has EnabledByDefault=false: this editor-only entry is what loads it, and it keeps the
                # plugin out of game targets. The .uplugin itself enables PythonScriptPlugin + EditorScriptingUtilities
                # for Editor targets only.
                outs.append(UpluginOut(uproject, "AgentKitBridge", "editor", extra=BRIDGE_ENTRY))
                how = ""
            notes.append("AgentKitBridge (%s): restart the editor once. While the editor is open it serves MCP on %s. "
                         "%sIt enables the Python Editor Script Plugin for the editor only; packaged games are "
                         "unaffected. %s" % (p + BRIDGE_PLUGIN_DIR, facts["editor"]["url"], how,
                                             BRIDGE_SECURITY.replace("teammates who just sync the project get an idle "
                                                                     "plugin.", BRIDGE_TEAMMATES_LOCAL)
                                             if local else BRIDGE_SECURITY))
            notes.extend(port_notes(det, answers, facts, False, enabled))
    if facts.get("graph_plugin"):
        for path in _content.listdir("graph_plugin/"):
            rel = path[len("graph_plugin/"):]
            newline = "\r\n" if rel.endswith((".uplugin", ".cs", ".h", ".cpp")) else "\n"
            text = _content.read(path)
            if local and rel.endswith(".uplugin"):
                # local mode: on by its own descriptor, the shared .uproject is not changed (its one module is an
                # Editor module, which UBT builds for editor targets only)
                text = bridge_uplugin_enabled_by_default(text)
            outs.append(FileOut(p + GRAPH_PLUGIN_DIR + rel, text, "editor", newline=newline))
        if not local:
            outs.append(UpluginOut(uproject, "AgentKitGraph", "editor", extra=BRIDGE_ENTRY))
        notes.append(GRAPH_NOTE % (p + GRAPH_PLUGIN_DIR, facts["paths"]["uak"]))
    elif answers.get("graph_plugin") and det.project.kind == "game" and not consent:
        notes.append("AgentKitGraph was NOT installed because editor changes were not allowed (it adds %s). Re-run "
                     "setup and allow the editor change, or pass --allow-editor-config."
                     % ("an editor plugin in %s%s, which the editor loads; with AgentKit's files local the shared "
                        ".uproject is not changed" % (p, GRAPH_PLUGIN_DIR.rstrip("/")) if local else
                        "a plugin entry to %s" % uproject))
    other = other_mcp_note(engine, facts)
    if other:
        notes.append(other)
    return outs


def other_mcp_note(engine, facts):
    """UE 5.9 with AgentKitBridge or no editor link: Epic's own MCP server is on by default there and starts with the
    editor (Epic's 5.9 preview documentation), whatever link this project uses. The owner is told, since that server
    has no login; None on other engines and when Epic's MCP is the project's link (its own note says it)."""
    if facts["editor"]["link"] == "native" or not engine or (engine.major, engine.minor) < (5, 9):
        return None
    return ("Unreal Engine 5.9: Epic's own MCP server is on by default and starts with the editor (port 8000 unless "
            "you changed it), also in this project, which %s. It has no login: while the editor runs, any program on "
            "this computer can call its tools. AgentKit does not use it here and writes no entry for it. If you do "
            "not want it, turn Auto Start Server off in %s. (From Epic's 5.9 preview documentation; not tried in a "
            "5.9 editor.)" % ("uses AgentKitBridge as its editor link" if facts["editor"]["link"] == "bridge" else
                              "has no editor link", facts["mcp_prefs"]))


def bridge_uplugin_enabled_by_default(text):
    """The bridge's .uplugin text with "EnabledByDefault": true (activation without a .uproject entry)."""
    return re.sub(r'("EnabledByDefault"\s*:\s*)false', r"\1true", text, count=1)


# ---- MCP servers the owner lets the read-only roles use (6.1: --readonly-mcp) ----------------------------------------
_KIT_UAK = []


def kit_uak():
    """The kit's own runtime (content/runtime/uak.py, never an override from AgentKit/custom) as a module, loaded once:
    setup judges the owner's MCP entries with the functions `uak hook` and `uak doctor` use (readonly_mcp_review,
    readonly_mcp_name_problem, readonly_mcp_servers), so the three always agree. Importing it only defines things."""
    if not _KIT_UAK:
        import types
        module = types.ModuleType("agentkit_kit_uak")
        module.__file__ = "uak.py"
        exec(compile(_content.read("runtime/uak.py", overrides=False), "AgentKit/tools/uak.py", "exec"),
             module.__dict__)
        _KIT_UAK.append(module)
    return _KIT_UAK[0]


def _mcp_dirs(det, answers):
    from agentkit import profile
    ws = profile.workspace_dir(det, answers)
    pdir = det.project.dir
    same = os.path.normcase(os.path.realpath(ws)) == os.path.normcase(os.path.realpath(pdir))
    return [ws] + ([] if same else [pdir])


def _port(answers):
    try:
        return int(answers.get("editor_port"))
    except (TypeError, ValueError):
        return None


_MCP_SCAN_PATHS = (
    ".mcp.json", ".gemini/settings.json", ".cursor/mcp.json", ".vscode/mcp.json",
    ".kiro/settings/mcp.json", ".codex/config.toml", ".factory/mcp.json", ".qwen/settings.json",
    ".agents/mcp.json", ".continue/mcpServers/unreal-mcp.yaml", "opencode.json", ".kilocode/mcp.json",
)


def _any_mcp_file(dirs):
    """Fast check whether any project MCP config file exists so setup skips compiling 1.6 MB uak.py when none do."""
    for d in dirs:
        for rel in _MCP_SCAN_PATHS:
            if os.path.isfile(os.path.join(d, *rel.split("/"))):
                return True
    return False


def readonly_mcp_candidates(det, answers):
    """The MCP servers in the project's MCP files that the read-only roles could be given (the setup question lists
    them): every server whose name and entry are not the editor's, sorted."""
    dirs = _mcp_dirs(det, answers)
    if not _any_mcp_file(dirs):
        return []
    uak = kit_uak()
    servers = uak.readonly_mcp_servers(dirs)
    review = uak.readonly_mcp_review(sorted(servers), servers, _port(answers))
    return [r["name"] for r in review if not r["problem"]]


def parse_readonly_mcp(text):
    """The server names of a --readonly-mcp value or of the setup question's answer: separated by commas, each as
    typed (spaces at the ends dropped), each once; "none" (or nothing) is the empty list."""
    out = []
    for part in str(text or "").split(","):
        name = part.strip()
        if name and name not in out:
            out.append(name)
    return [] if [n.lower() for n in out] in ([], ["none"]) else out


def _claude_deny_form(spelled):
    return "mcp__%s" % spelled if "__" not in spelled and not spelled.endswith("_") else "mcp__%s__*" % spelled


def readonly_mcp_plan(det, answers, enabled, hooked=()):
    """What the read-only roles (code reviewer, Kit Doctor) get of the MCP servers the owner named (answers
    "readonly_mcp"), per enabled agent, or None when the owner named none (the files are then exactly as without the
    option). OrderedDict:
    - review: uak.readonly_mcp_review per name (problem: never given; found: in an MCP file of the project);
    - grant: {agent id: [names]}: only agents whose documentation names a whole server in a role's tool list
      (adapters.READONLY_MCP_FORMS), only names in that agent's own MCP file, never one that is or may be the editor's;
    - skip: {agent id: [(name or "", why)]}: what an agent of that kind did not get, and why;
    - claude_deny: the entries Claude Code's read-only roles get in disallowedTools in place of `mcp__*` (applied
      before their `tools` list): Epic's proxy, every other entry of the project that reaches the editor, and a
      server whose tool names begin like an allowed one's (`a__b` next to `a`);
    - notes: setup's notes on all of it, in plain words."""
    from agentkit import adapters
    from agentkit.generate import join_names, short_name
    names = [n for n in (answers.get("readonly_mcp") or []) if isinstance(n, str)]
    if not names:
        return None
    uak = kit_uak()
    servers = uak.readonly_mcp_servers(_mcp_dirs(det, answers))
    review = uak.readonly_mcp_review(names, servers, _port(answers))
    usable = [r["name"] for r in review if not r["problem"] and r["found"]]
    plan = OrderedDict([("review", review), ("grant", OrderedDict()), ("skip", OrderedDict()), ("claude_deny", []),
                        ("notes", [])])
    files = dict((a.id, sorted(set(m["path"] for m in a.get("mcp") or []))) for a in enabled.values())
    for a in enabled.values():
        wall = adapters.readonly_mcp_wall(a)
        if not a.get("agents") or not wall:
            continue                    # no read-only role files, or nothing technical there: nothing changes
        if a.id not in adapters.READONLY_MCP_FORMS:
            plan["skip"][a.id] = [("", uak.readonly_mcp_name_problem("x", a.id))]
            continue
        give, skip = [], []
        for name in usable:
            readers = set(r for _rel, rs, _e in servers.get(name, []) for r in rs)
            twins = [s for s in servers if s != name and
                     uak.claude_server_spelling(s) == uak.claude_server_spelling(name)]
            if a.id not in readers:
                skip.append((name, "it is not in %s" % " or ".join(files.get(a.id) or ["its MCP file"])))
            elif uak.readonly_mcp_name_problem(name, a.id):
                skip.append((name, uak.readonly_mcp_name_problem(name, a.id)))
            elif a.id == "claude" and twins:
                skip.append((name, "`%s` has the same name in Claude Code's tool names, so the two cannot be told "
                                   "apart" % twins[0]))
            elif a.id == "claude" and any(uak.claude_skips_entry(e) for _rel, rs, e in servers.get(name, [])
                                          if "claude" in rs):
                skip.append((name, "its entry in .mcp.json has no \"type\", and Claude Code skips such an entry: add "
                                   "\"type\": \"http\" next to its \"url\", then run setup again"))
            else:
                give.append(name)
        plan["grant"][a.id] = give
        if skip:
            plan["skip"][a.id] = skip
    claude = plan["grant"].get("claude") or []
    if claude:
        ports = uak.readonly_mcp_editor_ports(servers, _port(answers))
        deny = [_claude_deny_form(uak.claude_server_spelling(uak.EDITOR_PROXY_SERVER))]
        given = [uak.claude_server_spelling(n) for n in claude]
        for name in servers:
            spelled = uak.claude_server_spelling(name)
            editor = any(uak.readonly_mcp_entry_problem(name, e, ports) for _r, _rs, e in servers[name]) or \
                uak.readonly_mcp_name_problem(name).startswith("it is named like")
            shadow = spelled not in given and any((spelled + "__").startswith(g + "__") for g in given)
            if editor and spelled != adapters.SERVER_KEY:
                form = _claude_deny_form(spelled)
            elif shadow:
                form = "mcp__%s__*" % spelled
            else:
                continue
            if form not in deny:
                deny.append(form)
        plan["claude_deny"] = deny
    own = uak.claude_own_mcp_entries(_mcp_dirs(det, answers)) if claude else {}
    plan["claude_own"] = [(n, own[n][0][0]) for n in claude if own.get(n)]
    plan["servers"] = servers
    plan["hooked"] = list(hooked)
    plan["notes"] = readonly_mcp_notes(plan, enabled)
    return plan


def readonly_mcp_kept(plan, enabled, actions, workspace=None):
    """{agent id: [(file, plain role name, has_new)]}: the read-only role files that should give the allowed servers
    but that setup kept as the owner's own copy this run (the Writer's conflict or skip), so they give nothing."""
    kept = OrderedDict()
    by_path = dict((a.path, a) for a in actions)
    paths = [a.path for a in actions if a.op in ("conflict", "skip")]
    for aid, names in ((plan or {}).get("grant") or {}).items():
        agents = enabled[aid].get("agents") if aid in enabled else None
        if not names or not agents:
            continue
        for role, plain in (("code-reviewer", "the code reviewer"), ("kit-doctor", "the Kit Doctor")):
            rel = "%s/uak-%s%s" % (agents["dir"], role, agents.get("ext") or ".md")
            hit = next((p for p in paths if p == rel or p.endswith("/" + rel)), None)
            if hit is not None:
                new_p = hit + ".agentkit-new"
                new_act = by_path.get(new_p)
                has_new = (new_act is not None and new_act.op == "create") or (
                    (new_act is None or new_act.op != "delete") and bool(workspace) and
                    os.path.isfile(os.path.join(workspace, *new_p.split("/")))
                )
                kept.setdefault(aid, []).append((rel, plain, has_new))
    return kept


def readonly_mcp_notes(plan, enabled, kept=None):
    """Setup's notes on --readonly-mcp: what each agent's read-only roles got, the names that were refused or not
    found, the role files that are the owner's own copy and so got nothing (`kept`, readonly_mcp_kept: the notes are
    made again once the Writer has decided), and the one rule for the editor. One note per point. Printed on every
    run while the option is set: no word "warning"."""
    from agentkit import adapters
    from agentkit.generate import join_names, short_name
    servers, hooked, kept = plan.get("servers") or {}, plan.get("hooked") or (), kept or {}
    notes = []
    refused = [r for r in plan["review"] if r["problem"]]
    for r in refused:
        notes.append("--readonly-mcp: `%s` is never given to the read-only roles: %s." % (r["name"], r["problem"]))
    for r in plan["review"]:
        if not r["problem"] and not r["found"]:
            near = [s for s in servers if s.lower() == r["name"].lower()]
            notes.append("--readonly-mcp: `%s` is in no MCP file of this project, so the read-only roles get nothing "
                         "from it yet. AgentKit keeps the name: add the server to your agent's MCP file in the project "
                         "folder, then run setup again.%s" % (r["name"], (" The files have `%s`: the name must match "
                                                                          "exactly, capitals too." % near[0])
                                                              if near else ""))
    if refused:
        notes.append("--readonly-mcp: to drop a name from the list, run setup with --readonly-mcp and only the names "
                     "you want (or --no-readonly-mcp for none).")
    got, parts, given = [], [], []
    for aid, names in plan["grant"].items():
        mine = kept.get(aid) or []
        if names and len(mine) < 2:
            given.append(aid)
            got.append("%s: %s%s" % (short_name(enabled[aid].name), ", ".join("`%s`" % n for n in names),
                                     " (%s only)" % ("the Kit Doctor" if mine[0][1] == "the code reviewer" else
                                                     "the code reviewer") if mine else ""))
        why = [("`%s` (%s)" % (n, w)) if n else w for n, w in plan["skip"].get(aid, [])]
        if why:
            parts.append("%s %s: %s." % (short_name(enabled[aid].name), "did not get" if names else "got none",
                                         "; ".join(why)))
        for item in (mine if names else []):
            rel, plain = item[0], item[1]
            has_new = item[2] if len(item) > 2 else True
            if has_new:
                how = "copy what changed from %s.agentkit-new into it, then run setup again." % rel
            else:
                how = ("add the server to it yourself or run setup with --overwrite (setup keeps a backup of yours), "
                       "then run setup again.")
            parts.append("%s's file for %s (%s) is your own copy, so it did not get %s: %s" % (
                plain[0].upper() + plain[1:], short_name(enabled[aid].name), rel,
                join_names(["`%s`" % n for n in names]), how))
    for aid, skip in plan["skip"].items():
        if aid not in plan["grant"]:
            parts.append("%s: none, because %s." % (short_name(enabled[aid].name), skip[0][1]))
    able = [a for a in enabled if a in adapters.READONLY_MCP_FORMS and enabled[a].get("agents")]
    open_ones = [short_name(a.name) for a in enabled.values() if a.get("agents") and a.get("mcp") and
                 not adapters.readonly_mcp_wall(a)]
    if got:
        notes.append("The code reviewer and the Kit Doctor may use these MCP servers to read (--readonly-mcp): %s."
                     % "; ".join(got))
    else:
        notes.append("The code reviewer and the Kit Doctor got no MCP server from --readonly-mcp.%s"
                     % ("" if able else " No agent in this project can give them one."))
    notes.extend(parts)
    for name, where in plan.get("claude_own") or []:
        if "claude" in given:
            notes.append("Claude Code uses the `%s` from your own Claude Code settings (~/.claude.json), not the one "
                         "in .mcp.json, so the hook asks before each call the read-only roles make to it. If you do "
                         "not need it there, run: claude mcp remove %s -s %s" % (name, name, where))
    if open_ones:
        notes.append("Nothing changes for %s: AgentKit has no tool list for the read-only roles there, so they may "
                     "already reach every MCP server, and only their text holds them back." % join_names(open_ones))
    if "claude" in given and "claude" in hooked:
        again = " Claude Code's hooks check that again at every call, because an entry can change after setup."
    elif "claude" in given:
        again = (" Claude Code's hooks would check that again at every call, but they are not installed in this "
                 "project.")
    else:
        again = ""
    unseen = [short_name(enabled[a].name) for a in given if a != "claude"]
    if unseen:
        again += (" No hook sees the MCP calls of %s: after you change an MCP file, run setup again, and it checks "
                  "the list again." % join_names(unseen))
    notes.append("The editor's MCP server is never on that list, whatever it is called: AgentKit's own `unreal-mcp`, "
                 "Epic's MCP proxy, any entry that runs a proxy to the editor or points at the editor's port on this "
                 "computer, and any entry whose address is filled in later from a variable." + again)
    return notes


def claude_other_editor_denies(det, answers, keep_server):
    """Claude Code `disallowedTools` server entries for every editor MCP server OTHER than `keep_server` (used when
    --readonly-editor-mcp replaces `mcp__*` on Claude Code's read-only roles with explicit statically read-only tools
    on `keep_server`)."""
    from agentkit import adapters
    dirs = _mcp_dirs(det, answers)
    keep_spelled = adapters.claude_server_spelling(keep_server or adapters.SERVER_KEY)
    deny = []
    for base in (adapters.SERVER_KEY, "unreal-mcp-proxy"):
        sp = adapters.claude_server_spelling(base)
        if sp != keep_spelled:
            form = _claude_deny_form(sp)
            if form not in deny:
                deny.append(form)
    if not _any_mcp_file(dirs):
        return deny
    uak = kit_uak()
    servers = uak.readonly_mcp_servers(dirs)
    ports = uak.readonly_mcp_editor_ports(servers, _port(answers))
    for name, entries in servers.items():
        sp = uak.claude_server_spelling(name)
        if sp == keep_spelled:
            continue
        is_ed = any(uak.readonly_mcp_entry_problem(name, e, ports) for _r, _rs, e in entries) or \
            uak.readonly_mcp_name_problem(name).startswith("it is named like")
        if is_ed:
            form = _claude_deny_form(sp)
            if form not in deny:
                deny.append(form)
    return deny


def readonly_editor_mcp_notes(facts, enabled):
    """Plain setup notes for opt-in --readonly-editor-mcp (empty when the option is off)."""
    if not facts.get("readonly_editor_mcp"):
        return []
    from agentkit import adapters
    from agentkit.generate import join_names, short_name
    if not facts.get("editor_link"):
        return ["Read-only editor MCP (--readonly-editor-mcp): no editor link is enabled in this project yet, so "
                "read-only roles got no editor MCP tools."]
    link = (facts.get("editor") or {}).get("link") or "none"
    takers = [short_name(a.name) for a in enabled.values()
              if isinstance((a.get("agents") or {}).get("readonly_editor"), dict)
              and (a.get("agents") or {})["readonly_editor"].get("field")]
    skipped = [short_name(a.name) for a in enabled.values()
               if a.get("agents") and short_name(a.name) not in takers]
    what = ("Epic's read-only discovery tools only (%s; `call_tool` stays denied)"
            % ", ".join("`%s`" % t for t in adapters.EDITOR_META_READ_TOOLS)
            if link == "native" else "AgentKitBridge's read-only tools")
    notes = []
    if takers:
        notes.append("Read-only editor MCP (--readonly-editor-mcp): the code reviewer and Kit Doctor got %s on %s."
                     % (what, join_names(takers)))
    else:
        notes.append("Read-only editor MCP (--readonly-editor-mcp): none of the enabled agents support per-tool "
                     "editor MCP allowlists (Claude Code, Copilot, Gemini CLI, Devin and Kiro do).")
    if skipped:
        notes.append("Read-only editor MCP (--readonly-editor-mcp) left %s unchanged (no per-tool editor MCP allowlist "
                     "in their read-only role files)." % join_names(skipped))
    return notes

