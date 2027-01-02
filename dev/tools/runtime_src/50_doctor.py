# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------

def _toml_unquote(token):
    token = token.strip()
    if token.startswith("'") and token.endswith("'"):
        return token[1:-1]
    try:
        return json.loads(token)
    except ValueError:
        return token.strip('"')


def codex_trusted_paths(config_path):
    trusted = []
    try:
        text = read_text(config_path)
    except (OSError, IOError):
        return trusted
    key_rx = r'("(?:[^"\\]|\\.)*"|\'[^\']*\')'
    section = None
    in_projects_table = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^\[\s*projects\s*\.\s*%s\s*\]" % key_rx, line)
        if m:
            section, in_projects_table = _toml_unquote(m.group(1)), False
            continue
        if re.match(r"^\[\s*projects\s*\]", line):
            section, in_projects_table = None, True
            continue
        if line.startswith("["):
            section, in_projects_table = None, False
            continue
        if section is not None:
            m = re.match(r"^trust_level\s*=\s*[\"']([^\"']*)[\"']", line)
            if m and m.group(1).lower() == "trusted":
                trusted.append(section)
        elif in_projects_table:
            m = re.match(r"^%s\s*=\s*\{(.*)\}" % key_rx, line)
            if m and re.search(r"trust_level\s*=\s*[\"']trusted[\"']", m.group(2)):
                trusted.append(_toml_unquote(m.group(1)))
    return trusted


def codex_trust(project_dir):
    """None if Codex is not configured, else (trusted, config path)."""
    home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    cfg = os.path.join(home, "config.toml")
    if not os.path.isfile(cfg):
        return None
    proj = norm_for_compare(project_dir)
    for t in codex_trusted_paths(cfg):
        tn = norm_for_compare(t)
        if tn and (proj == tn or proj.startswith(tn + "/")):
            return True, cfg
    return False, cfg


def _check(checks, name, status, detail, hint=None):
    checks.append({"name": name, "status": status, "detail": detail, "hint": hint})


def doctor_checks(ctx):
    """Every doctor check as a list of {name, status, detail, hint} (also used by `uak problems`)."""
    checks = []
    p = ctx.project()
    # project.json
    if p.config_error:
        _check(checks, "project.json", "fail", p.config_error, "Re-run AgentKit setup (AgentKit/agentkit.cmd).")
    else:
        missing = [k for k in ("project.name",) if not cfg_get(p.config, k)]
        link = str(cfg_get(p.config, "editor.link") or "none")
        if missing:
            _check(checks, "project.json", "warn", "missing keys: %s" % ", ".join(missing))
        elif link not in ("native", "bridge", "none"):
            _check(checks, "project.json", "warn", "editor.link=%r is not native|bridge|none" % link)
        else:
            _check(checks, "project.json", "ok", "%s (%s, editor.link=%s)" % (p.config_path, p.name, link))
    _check(checks, "project", "ok" if p.descriptor_path else "fail", p.descriptor_path or "no .uproject/.uplugin")
    # engine
    engine = None
    try:
        engine = ctx.engine()
        detail = "UE %s (%s) at %s [from %s]" % (engine.version or "?", engine.build_name, engine.root, engine.source)
        if engine.has_editor():
            _check(checks, "engine", "ok", detail)
        else:
            _check(checks, "engine", "fail", detail + "; editor binary missing: " + engine.editor(),
                   "Verify the engine install (Epic Games Launcher > Verify).")
        want = str(p.machine.get("engine_version") or "")
        if want and engine.version and want != engine.version:
            _check(checks, "engine version", "warn", "machine.json says %s, engine is %s" % (want, engine.version),
                   "Re-run AgentKit setup if the project moved to another engine.")
        if (engine.major, engine.minor) > CHECKED_ENGINE:
            _check(checks, "engine newer", "warn",
                   newer_engine_text(engine.major, engine.minor, p.editor_link),
                   "Look for a newer AgentKit. Until then, check what AgentKit says about the editor link in the "
                   "editor itself before you rely on it." if p.editor_link == "native" else
                   "Look for a newer AgentKit.")
    except UakError as err:
        _check(checks, "engine", "fail", err.message, err.hint)
    # toolchain
    _doctor_toolchain(checks, p, engine)
    # python.txt
    py_txt = os.path.join(p.local_dir, "python.txt")
    if not os.path.isfile(py_txt):
        _check(checks, "python.txt", "warn", "%s missing (launchers fall back to PATH)" % py_txt,
               "Re-run AgentKit setup to record a working Python.")
    else:
        lines = read_text(py_txt).splitlines()
        py = lines[0].strip().strip('"') if lines else ""
        if not py or not os.path.isfile(py):
            _check(checks, "python.txt", "fail", "points to a missing interpreter: %r" % py,
                   "Edit AgentKit/.local/python.txt or re-run AgentKit setup.")
        else:
            rc, out = capture([py, "-c", "import sys;print('%d.%d.%d' % sys.version_info[:3])"])
            ver = out.strip()
            ok = rc == 0 and tuple(int(x) for x in (ver.split(".") + ["0", "0"])[:2] if x.isdigit()) >= (3, 7)
            _check(checks, "python.txt", "ok" if ok else "fail", "%s (Python %s)" % (py, ver or "did not run"))
    # plugins and editor link
    if p.uproject:
        _doctor_plugins(checks, p, engine.root if engine else None)
    _doctor_mcp(checks, p)
    _doctor_epic_skills(checks, p)
    _doctor_kit(checks, p)
    # Codex trust (read-only: never edits the file)
    trust = codex_trust(p.dir)
    if trust is not None:
        trusted, cfg = trust
        if trusted:
            _check(checks, "codex trust", "ok", "project is trusted in %s" % cfg)
        else:
            _check(checks, "codex trust", "warn", "%s does not mark this project trusted" % cfg,
                   "Codex ignores project .codex/ config (MCP, agents) until trusted: run `codex` here and accept "
                   "the trust prompt, or add [projects.\"%s\"] trust_level = \"trusted\"."
                   % p.dir.replace("\\", "\\\\"))
    return checks


def cmd_doctor(ctx, a):
    checks = doctor_checks(ctx)
    reminder = report_reminder(ctx.project())
    if reminder:
        _check(checks, "kit problems", "info", reminder)
    try:
        found = cleanup_findings(ctx.project())         # 7.97
    except Exception:  # noqa: BLE001
        found = []
    if found:
        _check(checks, "cleanup", "info", cleanup_words(found))
    fails = [c for c in checks if c["status"] == "fail"]
    warns = [c for c in checks if c["status"] == "warn"]
    if a.json:
        OUT.result({"ok": not fails, "failures": len(fails), "warnings": len(warns), "checks": checks})
    else:
        for c in checks:
            OUT.text("[%-4s] %-20s %s" % ({"ok": "ok", "warn": "warn", "fail": "FAIL", "info": "info"}[c["status"]],
                                          c["name"], c["detail"]))
            if c.get("hint") and c["status"] != "ok":
                OUT.text("       %-20s hint: %s" % ("", c["hint"]))
        OUT.text("doctor: %d failure(s), %d warning(s)" % (len(fails), len(warns)))
    return EXIT_FAIL if fails else EXIT_OK


def newer_engine_text(major, minor, link="native"):
    """What it means that the project's engine is newer than CHECKED_ENGINE, in plain words. link: the project's
    editor link; the part on Epic's MCP server is only for a project that uses it."""
    checked = "%d.%d" % CHECKED_ENGINE
    head = ("Unreal Engine %d.%d is newer than the engines this AgentKit was checked against (up to Unreal Engine %s; "
            "AgentKit's own version, %s, is not an engine version). Not affected: builds with the editor closed. "
            % (major, minor, checked, UAK_VERSION))
    if link == "bridge":
        return head + ("Live Coding, tests in the open editor and `uak py --live` go through AgentKitBridge, the "
                       "kit's own editor plugin, and were not tried on %d.%d. This project does not use Epic's MCP "
                       "server as its editor link, so what Epic changed there does not touch the agents' "
                       "instructions" % (major, minor))
    if link != "native":
        return head + ("This project has no editor link, so no command of it goes through one, and what Epic "
                       "changed in its MCP server does not touch the agents' instructions")
    return head + ("Live Coding, tests in the open editor and `uak py --live` go through the editor link and were "
                   "not tried on %d.%d. What AgentKit tells agents about the editor link (how its MCP server "
                   "starts, the names of its tools, Python in the editor) was checked on Unreal Engine %s only. %s"
                   % (major, minor, checked, docs_engine_text(major, minor)))


def docs_engine_text(major, minor):
    """How far the editor-link text can be trusted on an engine newer than CHECKED_ENGINE."""
    docs = "%d.%d" % DOCS_ENGINE
    if (major, minor) == DOCS_ENGINE:
        return ("For %s it follows Epic's documentation of the %s preview, was not tried in a %s editor, and may be "
                "wrong there" % (docs, docs, docs))
    return ("For %d.%d it describes Unreal Engine %s as Epic documented its preview, and may be wrong on %d.%d"
            % (major, minor, docs, major, minor))


# Epic's MCP plugins (UE 5.8 and newer): the server, the plugin that turns every toolset on, the registry, and the
# toolset plugins, whose names end in Toolset or Toolsets
_MCP_PLUGIN_RX = _rx(r"^(?:ModelContextProtocol|AllToolsets|ToolsetRegistry|\w+Toolsets?)$", re.I)
_MCP_PLUGIN_WORD_RX = _rx(r"[A-Za-z_]\w*")


def _doctor_missing_mcp_plugins(checks, p, plugins, uproject):
    """.uproject entries that turn on one of Epic's MCP plugins the engine does not have (an agent followed setup
    steps written for UE 5.8 on an older engine, or the project moved back to one)."""
    if not plugins.engine_root or not os.path.isdir(os.path.join(plugins.engine_root, "Engine", "Plugins")):
        return
    missing = []
    for entry in plugins.explicit.values():
        name = str(entry.get("Name") or "").strip()
        if _MCP_PLUGIN_RX.match(name) and plugin_reference_enabled(entry) and entry.get("Optional") is not True \
                and plugins.locate(name) is None:
            missing.append(name)
    if not missing:
        return
    version = read_build_version(plugins.engine_root) or ""
    old = bool(version) and tuple(int(x) for x in version.split(".")[:2]) < (5, 8)
    _check(checks, "missing plugins", "warn",
           "%s turns on %s, but this engine%s has no such plugin%s%s: the editor may ask to turn %s off or fail to "
           "open the project" % (uproject, ", ".join(sorted(missing)), " (UE %s)" % version if version else "",
                                 "" if len(missing) == 1 else "s",
                                 " (Epic's MCP plugins come with UE 5.8 and newer)" if old else "",
                                 "it" if len(missing) == 1 else "them"),
           "Ask the human, then remove %s from %s.%s" % (
               "that entry" if len(missing) == 1 else "those entries", uproject,
               " On this engine the editor link is AgentKitBridge: its MCP server is also called `unreal-mcp`, but "
               "it is AgentKit's own, with `ue_*` tools, and steps written for Epic's MCP do not apply to it."
               if p.editor_link == "bridge" else ""))


def _python_plugin_gap(plugins, uproject_name):
    """Why PythonScriptPlugin is not enabled for the editor, as a predicate after the plugin name."""
    name = "PythonScriptPlugin"
    if plugins.explicitly_disabled(name):
        needers = plugins.blocked_by(name)
        return 'is set to "Enabled": false in %s%s' % (
            uproject_name, (" although %s depend%s on it" % (", ".join(needers), "" if len(needers) > 1 else "s"))
            if needers else "")
    why = "is not enabled for the editor: %s does not enable it, no enabled plugin depends on it, " \
          "and it is not enabled by default" % uproject_name
    if not plugins.engine_root:
        why += " (engine not found, so only project plugins were checked)"
    return why


def _doctor_plugins(checks, p, engine_root=None):
    """Editor plugin checks. PluginResolver follows .uplugin dependencies like the engine, so the bridge's
    PythonScriptPlugin (an AgentKitBridge dependency) and UE 5.8's (ModelContextProtocol -> ToolsetRegistry ->
    PythonScriptPlugin) count as enabled although the .uproject does not list it."""
    link = p.editor_link
    plugins = p.plugins(engine_root)
    uproject = os.path.basename(p.uproject)
    if link == "bridge":
        hit = plugins.locate("AgentKitBridge")
        if not plugins.is_enabled("AgentKitBridge"):
            _check(checks, "AgentKitBridge", "fail", "editor.link=bridge but the plugin is not enabled in %s" % uproject,
                   "Re-run AgentKit setup; it enables AgentKitBridge for the editor in the .uproject.")
        elif not hit:
            _check(checks, "AgentKitBridge", "fail",
                   "enabled in %s but Plugins/AgentKitBridge/AgentKitBridge.uplugin is missing" % uproject,
                   "Re-run AgentKit setup to restore the plugin files.")
        else:
            desc = uplugin_descriptor(hit[1])
            deps = desc.get("Plugins") if desc is not None else None
            # setup keeps a modified descriptor (--overwrite would also replace every other file you changed)
            restore = "Delete %s and re-run AgentKit setup; it writes the descriptor again." % hit[1]
            # the engine rejects a whole descriptor whose Plugins list has an entry that is not an object with a
            # Name and an Enabled field (FPluginReferenceDescriptor::Read)
            if desc is None or (isinstance(deps, list) and not all(
                    isinstance(d, dict) and str(d.get("Name") or "").strip() and "Enabled" in d for d in deps)):
                _check(checks, "AgentKitBridge", "fail", "%s is not a valid plugin descriptor, so the editor will not "
                       "load it" % hit[1], restore)
            elif not any(isinstance(d, dict) and str(d.get("Name") or "").strip().lower() == "pythonscriptplugin" and
                         plugin_reference_enabled(d) for d in (deps if isinstance(deps, list) else [])):
                _check(checks, "AgentKitBridge", "fail", "%s no longer enables PythonScriptPlugin, which the bridge "
                       "runs on" % hit[1], restore)
            else:
                _check(checks, "AgentKitBridge", "ok", "%s (%s)" % (plugins.describe("AgentKitBridge", uproject),
                                                                    hit[1]))
    if cfg_get(p.config, "graph_plugin"):
        hit = plugins.locate("AgentKitGraph")
        if not hit:
            _check(checks, "AgentKitGraph", "fail", "graph_plugin is on but Plugins/AgentKitGraph is missing",
                   "Re-run AgentKit setup and allow the editor change (answer yes to it, or pass "
                   "--allow-editor-config): setup writes the plugin only with that yes. Then `uak build`.")
        elif not plugins.is_enabled("AgentKitGraph"):
            _check(checks, "AgentKitGraph", "warn", "present but not enabled in %s" % uproject,
                   "Re-run AgentKit setup and allow the editor change, or enable it in Edit > Plugins.")
        else:
            built = graph_plugin_binaries(p)
            modules = [b for b in built if os.path.splitext(b)[1].lower() in (".dll", ".so", ".dylib")] or built
            stale = graph_plugin_stale(p, max(modules, key=os.path.getmtime)) if modules else []
            if built and stale:
                _check(checks, "AgentKitGraph", "warn", "compiled from older sources: the binary lacks %s (an "
                       "AgentKit update changed the plugin), so agents get the old graph functions"
                       % ", ".join(stale), GRAPH_REBUILD_HINT)
            elif built and graph_plugin_source_newer(p, max(modules, key=os.path.getmtime)):
                # 7.1
                src, when = graph_plugin_source_newer(p, max(modules, key=os.path.getmtime))
                _check(checks, "AgentKitGraph", "warn", "compiled before its source last changed (%s, changed %s; "
                       "compiled %s): an AgentKit update changed the plugin, so agents still get the old graph code"
                       % (os.path.basename(src), time.strftime("%Y-%m-%d %H:%M", time.localtime(when)),
                          time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(
                              max(modules, key=os.path.getmtime))))), GRAPH_REBUILD_HINT)
            elif built:
                _check(checks, "AgentKitGraph", "ok", "enabled and compiled (%s)" % os.path.basename(built[0]))
                _doctor_graph_selftest(checks, p, max(modules, key=os.path.getmtime))
            else:
                _check(checks, "AgentKitGraph", "warn", "enabled but not compiled yet: agents cannot edit Blueprint "
                                                        "graphs until it is",
                       "Save and close the editor, run `uak build` (the editor also offers to build it when you open "
                       "the project), run `uak graph-selftest` while the editor is still closed, then open it again.")
    psp = "PythonScriptPlugin"
    needed = "needed for `uak py --headless`%s" % (" and the bridge" if link == "bridge" else "")
    if plugins.is_enabled(psp) and plugins.engine_root and plugins.locate(psp) is None:
        # enabled, but the engine has no such plugin: the editor refuses to load whatever needs it
        _check(checks, psp, "fail" if link == "bridge" else "warn",
               "%s, but %s has no PythonScriptPlugin (%s)" % (plugins.describe(psp, uproject), plugins.engine_root,
                                                              needed),
               "Use an engine that includes the Python Editor Script Plugin (Epic's launcher builds do).")
    elif plugins.is_enabled(psp):
        _check(checks, psp, "ok", plugins.describe(psp, uproject))
    elif plugins.explicitly_disabled(psp):
        _check(checks, psp, "warn" if plugins.blocked_by(psp) or link != "bridge" else "fail",
               "%s (%s)" % (_python_plugin_gap(plugins, uproject), needed),
               'Remove the PythonScriptPlugin entry with "Enabled": false from %s, or enable '
               "'Python Editor Script Plugin' in Edit > Plugins." % uproject)
    else:
        if link == "bridge":
            hint = ("AgentKitBridge's .uplugin enables it as a dependency: fix the AgentKitBridge check (see its "
                    "hint), or enable 'Python Editor Script Plugin' in Edit > Plugins.")
        elif link == "native":
            hint = ("Re-run AgentKit setup (on UE 5.8 ModelContextProtocol enables it through ToolsetRegistry), "
                    "or enable 'Python Editor Script Plugin' in Edit > Plugins.")
        else:
            hint = "Enable 'Python Editor Script Plugin' in Edit > Plugins (the editor saves it to %s)." % uproject
        _check(checks, psp, "fail" if link == "bridge" else "warn",
               "%s (%s)" % (_python_plugin_gap(plugins, uproject), needed), hint)
    if link == "native":
        mcp = "ModelContextProtocol"
        if plugins.is_enabled(mcp):
            _check(checks, mcp, "ok", plugins.describe(mcp, uproject))
        else:
            _check(checks, mcp, "warn", "editor.link=native but the plugin is not enabled for the editor",
                   "Re-run AgentKit setup, or enable it in Edit > Plugins.")
    _doctor_missing_mcp_plugins(checks, p, plugins, uproject)


def _doctor_graph_selftest(checks, p, binary=None):
    """Whether `uak graph-selftest` has proven the compiled plugin on this machine, with this kit version, this
    engine and this binary."""
    rec = load_session(p).get("graph_selftest")
    engine_now = str(p.machine.get("engine_version") or "")
    try:
        built_after = binary is not None and os.path.getmtime(binary) > (_parse_iso(rec.get("time")) or 0) + 60 \
            if isinstance(rec, dict) else False
    except OSError:
        built_after = False
    if not isinstance(rec, dict):
        _check(checks, "graph self-test", "info", "not run yet on this machine",
               "Run `uak graph-selftest` (editor closed, or open with the bridge link): it builds, edits, lays out, "
               "comments, compiles and deletes a throwaway Blueprint to prove the graph tools work on this engine.")
    elif not rec.get("ok"):
        _check(checks, "graph self-test", "warn", "FAILED at %s (steps: %s)" % (rec.get("time"),
                                                                                 ", ".join(rec.get("failed") or [])),
               "Agents cannot rely on the graph tools until it passes. " + GRAPH_REBUILD_HINT + " If a step keeps "
               "failing, give its error to the build-tools engineer.")
    elif rec.get("version") != UAK_VERSION:
        _check(checks, "graph self-test", "info", "passed with uak %s at %s; this is %s"
               % (rec.get("version"), rec.get("time"), UAK_VERSION), "Run `uak graph-selftest` again after the update.")
    elif engine_now and rec.get("engine") and rec.get("engine") != engine_now:
        _check(checks, "graph self-test", "info", "passed on UE %s at %s; the project now uses UE %s"
               % (rec.get("engine"), rec.get("time"), engine_now), "Run `uak graph-selftest` again.")
    elif built_after:
        _check(checks, "graph self-test", "info", "passed at %s, but the plugin was rebuilt since" % rec.get("time"),
               "Run `uak graph-selftest` again.")
    else:
        _check(checks, "graph self-test", "ok", "passed at %s (%s mode)%s"
               % (rec.get("time"), rec.get("mode"), "; skipped: %s" % ", ".join(rec["skipped"])
                  if rec.get("skipped") else ""))


ANTIGRAVITY_HOOK_NAME = "ue-agentkit"


def _hook_settings_files(p):
    """Host settings files that may hold AgentKit's hook entries, relative to the workspace."""
    ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, "workspace") or ".")))
    return [("claude", os.path.join(ws, ".claude", "settings.json"), ("hooks",)),
            ("claude", os.path.join(ws, ".claude", "settings.local.json"), ("hooks",)),
            ("cursor", os.path.join(ws, ".cursor", "hooks.json"), ("hooks",)),
            ("gemini", os.path.join(ws, ".gemini", "settings.json"), ("hooks",)),
            ("copilot", os.path.join(ws, ".github", "hooks", "uak-agentkit.json"), ("hooks",)),
            # Antigravity: hooks.json maps hook names to their events; AgentKit's entries sit under its own name
            ("antigravity", os.path.join(ws, ".agents", "hooks.json"), (ANTIGRAVITY_HOOK_NAME,)),
            # 9.9: Codex, Qwen Code, Factory Droid (Claude Code's layout in a file of their own) and Goose (a
            # project plugin: adapters.GOOSE_PLUGIN)
            ("codex", os.path.join(ws, ".codex", "hooks.json"), ("hooks",)),
            ("qwen", os.path.join(ws, ".qwen", "settings.json"), ("hooks",)),
            ("factory", os.path.join(ws, ".factory", "hooks.json"), ("hooks",)),
            ("goose", os.path.join(ws, ".agents", "plugins", "ue-agentkit", "hooks", "hooks.json"), ("hooks",))]


# Antigravity's own signs on a computer: its commands, and its folders below the home folder (the same list as
# setup's detection, adapters.py, "antigravity" -> "detect"; a test compares them)
ANTIGRAVITY_COMMANDS = ("agy", "antigravity")
ANTIGRAVITY_HOME_SIGNS = (".gemini/antigravity-cli", ".gemini/antigravity", ".gemini/antigravity-ide",
                          ".gemini/config", ".gemini/bin/agy.version.json", ".local/bin/agy", "AppData/Local/agy/bin")


def gemini_not_here(p):
    """True when this project's agent list has Gemini CLI and not Antigravity, this computer has no `gemini`
    command, and Antigravity is installed on it (AgentKit 5.8 took such a computer for Gemini CLI, and a saved agent
    list is kept). Antigravity reads none of Gemini CLI's files."""
    agents = _enabled_agents(p)
    if "gemini" not in agents or "antigravity" in agents or which("gemini"):
        return False
    home = os.path.expanduser("~")
    return any(which(c) for c in ANTIGRAVITY_COMMANDS) or \
        any(os.path.exists(os.path.join(home, *rel.split("/"))) for rel in ANTIGRAVITY_HOME_SIGNS)


def _doctor_agents(checks, p):
    """Agents in the project's list that do not fit this computer."""
    if gemini_not_here(p):
        setup = os.path.join(p.agentkit_dir, "agentkit.cmd" if IS_WINDOWS else "agentkit")
        if not re.match(r"^[A-Za-z0-9_.:/\\~+-]+$", setup):          # one word for a shell: in quotes
            setup = '"%s"' % (setup if IS_WINDOWS else re.sub(r'([\\$`"])', r"\\\1", setup))
        _check(checks, "agents", "warn", "Gemini CLI is in this project's agent list, but this computer has no "
                                         "`gemini` command, and Antigravity is installed here. Antigravity does not "
                                         "use Gemini CLI's files: it has no specialists, no hooks and no editor link "
                                         "from AgentKit",
               "To add Antigravity, run: %s --add-agent antigravity   (if nobody on your team uses Gemini CLI, take "
               "that out too: add --remove-agent gemini)." % setup)


def _doctor_kit(checks, p):
    """The kit's own state: delegation, spawn_agents, hooks, touched log, offline setups, conflicts, version control login."""
    delegation = str(cfg_get(p.config, "delegation") or "flexible")
    _check(checks, "delegation", "info", "%s (change it: re-run AgentKit setup, Customize more)" % delegation)
    spawn_agents = str(cfg_get(p.config, "spawn_agents") or "ask")
    _check(checks, "spawn agents", "info",
           "%s (change it: --spawn-agents never|ask|always or Project rules in the app)" % spawn_agents)
    _doctor_overlay(checks, p)
    _doctor_rules(checks, p)
    _doctor_agents(checks, p)
    want_hooks = cfg_get(p.config, "hooks") is not False
    agents = _enabled_agents(p)
    found = installed_hook_hosts(p)
    if not want_hooks and not any(a in set(x for x, _path, _k in _hook_settings_files(p)) for a in agents):
        _check(checks, "hooks", "info", "off in project.json; turning them on would change nothing here: this kit "
                                        "has hooks only for Claude Code, Codex, Cursor, GitHub Copilot, Gemini CLI, "
                                        "Antigravity, Qwen Code, Factory Droid and Goose, and none of them is in this "
                                        "project's agent list (%s)"
               % (", ".join(agents) or "none"))
    elif not want_hooks:
        _check(checks, "hooks", "info", "off in project.json (edits to binary assets and build products are not "
                                        "denied, no touched-files log)",
               "Re-run AgentKit setup and answer yes to hooks (Customize more), or pass --hooks.")
    # local mode leaves a host settings file that is in version control alone (setup records which), so no re-run
    # writes those hooks: say that instead of "re-run setup"
    skipped = p.machine.get("hooks_not_installed")
    skipped = [x for x in skipped if isinstance(x, str)] if isinstance(skipped, list) and \
        project_vcs_files(p) == "local" else []
    if want_hooks and skipped:
        _check(checks, "hooks", "warn", "NOT installed for %s: the settings file is in version control, and with "
                                        "AgentKit's files local setup never changes such a file" % ", ".join(skipped),
               "Those agents rely on the rule text alone. Shared files (--vcs-files shared) would install them.")
    # agents this kit has hooks for whose hook lines are switched off in the file, or are not in it
    local_missed = set(x.split(" ", 1)[0] for x in skipped)
    states = hook_host_states(p) if want_hooks else []
    for agent in sorted(set(a for a, state, _r, _w in states if state == "off")):
        rels = [r for a, state, r, _w in states if a == agent and state == "off"]
        why = [w for a, state, _r, w in states if a == agent and state == "off"][0]
        _check(checks, "hooks", "warn", "switched OFF for %s: %s in %s. %s has NO hooks: nothing blocks a wrong call "
                                        "there and its edits are not in the touched-files log"
               % (agent, why, ", ".join(rels), agent),
               "To switch them on again, take that setting out of the file (or set it the other way). AgentKit "
               "setup leaves it as you set it.")
    for agent, state, rel, why in states:
        if state == "partial":
            _check(checks, "hooks", "warn", "the lines that check a call before it runs are missing for %s: %s holds "
                                            "other AgentKit hook lines, but not those. Nothing blocks a wrong call "
                                            "there" % (agent, rel.replace("\\", "/")),
                   "Re-run AgentKit setup (Regenerate): it writes them back. If setup then says `Tool hooks NOT "
                   "installed` for that agent, follow that note.")
        if state == "unread":
            _check(checks, "hooks", "warn", "NOT installed for %s: %s holds AgentKit's hook lines, but it %s. %s has "
                                            "NO hooks: nothing blocks a wrong call there and its edits are not in "
                                            "the touched-files log" % (agent, rel.replace("\\", "/"), why, agent),
                   "Take the comment (or the comma) out of that file, then run `uak doctor` again.")
        if state == "missing" and agent not in local_missed:
            # Claude Code skips a settings file with a comment completely: lines added by hand would not run there
            by_hand = "(Claude Code does not read a settings file that has a comment)" if agent == "claude" else \
                "or add the lines setup prints there by hand"
            _check(checks, "hooks", "warn", "NOT installed for %s: %s %s. %s has NO hooks: nothing blocks a wrong "
                                            "call there and its edits are not in the touched-files log"
                   % (agent, rel, why, agent),
                   "Re-run AgentKit setup (Regenerate): it writes them. If it then shows a line `? %s`, it could not "
                   "change that file: make the file plain JSON (an object, no comments) and run setup again%s."
                   % (rel.replace("\\", "/"), (", " if agent != "claude" else " ") + by_hand))
    if not want_hooks:
        pass
    elif found:
        _check(checks, "hooks", "ok", "installed for " + ", ".join(found))
    # the enabled agents this kit has no hooks for: said by name, so "installed" is never read as "every agent"
    hook_hosts = set(a for a, _path, _k in _hook_settings_files(p))
    without = [a for a in agents if a not in hook_hosts]
    if want_hooks and without and (found or states or skipped):
        _check(checks, "hooks", "info", "NONE for %s: this kit has no hooks for %s, so nothing blocks a wrong "
                                        "call there and %s edits are not in the touched-files log; the rule "
                                        "text is %s only wall"
               % (", ".join(without), "it" if len(without) == 1 else "them",
                  "its" if len(without) == 1 else "their", "its" if len(without) == 1 else "their"))
    elif want_hooks and not (found or states or skipped):
        _check(checks, "hooks", "info", "none of the enabled agents (%s) has hook support in this kit: nothing "
                                        "blocks a wrong call, and the rule text is the only wall"
               % (", ".join(agents) or "none"))
    log = touched_log_path(p)
    if os.path.isfile(log):
        entries = read_touched(p)
        _check(checks, "touched log", "ok", "%d entries in %s (last %s)" % (len(entries), log,
                                                                             entries[-1].get("t") if entries else "-"))
    elif want_hooks and found:
        _check(checks, "touched log", "info", "no entries yet (%s is written by the hooks on the first edit)" % log)
    unopened = p.machine.get("unopened") if isinstance(p.machine.get("unopened"), list) else []
    if unopened:
        _check(checks, "offline setup", "warn", "%d generated file(s) were written while Perforce was unreachable "
                                                "and are not in a changelist: %s%s"
               % (len(unopened), ", ".join(unopened[:5]), " ..." if len(unopened) > 5 else ""),
               "Re-run AgentKit setup once p4 works (it opens them), or `p4 reconcile -n` then `p4 reconcile` on "
               "the workspace folder (P4V: Reconcile Offline Work).")
    elif p.machine.get("last_setup_offline"):
        _check(checks, "offline setup", "info", "the last AgentKit setup on this machine ran without version "
                                                "control (--offline or p4 unreachable)")
    if found and not IS_WINDOWS:
        launcher = os.path.join(p.agentkit_dir, "tools", "uak")
        if os.path.isfile(launcher) and not os.access(launcher, os.X_OK):
            _check(checks, "hook launcher", "warn", "%s is not executable (the hook commands run it through `sh`, "
                                                    "so they still work; `uak` from a shell does not)" % launcher,
                   "chmod +x AgentKit/tools/uak AgentKit/agentkit, or re-run AgentKit setup.")
    if found:
        _doctor_hooks_seen(checks, p, found)
        _doctor_hook_folders(checks, p, found)
    if any(f.startswith("claude") for f in found):
        _doctor_claude_hooks(checks, p)
    if any(f.startswith("gemini") for f in found):
        _doctor_gemini_hooks(checks, p)
    if any(f.startswith("antigravity") for f in found):
        _doctor_antigravity_hooks(checks, p)
    sh_hosts = []
    for a, n in (("cursor", "Cursor"), ("qwen", "Qwen Code"), ("factory", "Factory Droid"), ("goose", "Goose")):
        if not any(f.startswith(a + " ") for f in found):
            continue
        if a == "qwen":
            qraw = ""
            try:
                qws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, "workspace") or ".")))
                qraw = read_text(os.path.join(qws, ".qwen", "settings.json"))
            except (OSError, IOError):
                pass
            if qraw and "exec sh " not in qraw and "sh \"" not in qraw:
                continue        # Qwen Code on local/no-VCS Windows runs Python directly without sh
        sh_hosts.append(n)
    if IS_WINDOWS and sh_hosts and not which("sh"):
        # 9.9: their hook lines are `sh` lines (Qwen Code's own file on Windows starts Python directly instead)
        _check(checks, "hook shell", "warn", "the hook lines of %s are `sh` lines, and no `sh` is on PATH on this "
                                            "computer: where the agent cannot run them it works without hooks and "
                                            "says nothing" % ", ".join(sh_hosts),
               "Install Git for Windows (it brings sh), then check that a session's first lines say the hooks are "
               "active (Goose shows no such line: `uak doctor`, line `hooks seen`).")
    if IS_WINDOWS and any(f.startswith("codex ") for f in found):
        _check(checks, "codex hooks", "info", "Codex hooks on Windows run via PowerShell and walk up to find "
                                             "AgentKit/tools/uak.cmd (approve new or changed hooks in /hooks or "
                                             "Desktop Settings > Hooks)")
    if p.uproject:
        found_crashes = shown_crashes(new_crashes(p, ensure_crash_baseline(p)))
        if found_crashes:
            _check(checks, "crashes", "warn", "%d not looked at yet: %s"
                   % (len(found_crashes), "; ".join(crash_lines(found_crashes))),
                   "Run `uak logs --crash` first (it shows the error and call stack and marks them seen) and tell "
                   "the human.")
    session = load_session(p)
    if session.get("task_started"):
        _check(checks, "task timer", "info", "task started %s, session started %s (`uak touched --summary`)"
               % (session.get("task_started"), session.get("started") or "-"))
    conflicts = _find_agentkit_new(p.dir)
    if conflicts:
        _check(checks, "conflicts", "warn", "%d generated file(s) you edited have AgentKit's own version beside them "
                                            "(<file>.agentkit-new; it may be the same as before your edit): %s%s"
               % (len(conflicts), ", ".join(conflicts[:5]), " ..." if len(conflicts) > 5 else ""),
               "Compare each <file> with <file>.agentkit-new, keep what you need (or move your change to "
               "AgentKit/custom/), then delete the .agentkit-new copy. --overwrite on setup replaces your copies.")
    vcs = project_vcs_kind(p)
    snaps = len(_read_backup_index(p))
    if vcs == "none":
        _check(checks, "version control", "warn", "none detected: `uak backup` snapshots are the only safety net "
                                                  "(%d on this machine)" % snaps,
               "Put the project under version control (git or Perforce); until then agents snapshot before every change.")
    elif snaps:
        _check(checks, "snapshots", "info", "%d file snapshot(s) in %s (`uak backup --list`)" % (snaps, backups_root(p)))
    files_mode = project_vcs_files(p)
    vcs_name = {"perforce": "Perforce", "git": "git", "plastic": "Plastic"}.get(vcs, vcs)
    if files_mode == "local":
        _check(checks, "AgentKit files", "ok", "local to this computer (setup choice vcs_files: local): never added, "
                                               "checked out or submitted, and the shared .uproject and Default ini "
                                               "files are not changed")
        if vcs == "perforce":
            value, source, config = p4ignore_setting(p)
            sep = ";" if IS_WINDOWS else ":"
            entries = [v.strip() for v in (value or "").split(sep) if v.strip()]
            if value is None:
                _check(checks, "P4IGNORE", "info", "not checked (p4 not available or UAK_OFFLINE)")
            elif LOCAL_P4IGNORE in [os.path.basename(v.replace("\\", "/")) for v in entries]:
                _check(checks, "P4IGNORE", "ok", "names %s, so p4 reconcile skips AgentKit's files" % LOCAL_P4IGNORE)
            else:
                # the whole new value first (the entries it has, as written), then the command quoted as one argument:
                # a Windows list's ";" would end the command in PowerShell and Git Bash
                full = sep.join((entries or [".p4ignore"]) + [LOCAL_P4IGNORE])
                if source == "config":
                    hint = "Change the P4IGNORE line in %s to `P4IGNORE=%s` (p4 reads it from there)." % (config, full)
                elif source == "env":
                    hint = ("Set the P4IGNORE environment variable to `%s` (it is set there, which `p4 set` cannot "
                            "override), then open a new terminal." % full)
                else:
                    hint = ("Run `p4 set \"P4IGNORE=%s\"` once, in a %s (any folder works)."
                            % (full, "Command Prompt" if IS_WINDOWS else "terminal"))
                _check(checks, "P4IGNORE", "warn", "does not name %s (now %s), so `p4 reconcile` and P4V's Reconcile "
                       "Offline Work offer AgentKit's local files for add" % (LOCAL_P4IGNORE, value or "unset"), hint)
    elif files_mode == "shared":
        _check(checks, "AgentKit files", "info", "shared through %s (setup choice vcs_files: shared): teammates sync "
                                                 "them; `--vcs-files local` keeps them on each computer instead"
               % vcs_name)
    if vcs == "perforce":
        state, text = p4_login_state(p.dir)
        if state == "ok":
            _check(checks, "perforce login", "ok", text or "ticket valid")
        elif state == "expired":
            _check(checks, "perforce login", "warn", "not logged in or ticket expired (%s)" % text,
                   "Ask the human to run `p4 login`; agents cannot check files out until then.")
        else:
            _check(checks, "perforce login", "info", "not checked: %s" % text)


# hosts that read their settings file (hooks, deny rules) only from the folder they are started in, never from a
# parent folder: (agent, settings files in that folder). Claude Code: code.claude.com/docs/en/settings; Gemini CLI:
# its docs/hooks ("Project settings: .gemini/settings.json in the current directory").
START_FOLDER_HOSTS = (("claude", (".claude/settings.json", ".claude/settings.local.json")),
                      ("gemini", (".gemini/settings.json",)),
                      # 9.9: these read their hooks from the folder they are started in too
                      ("qwen", (".qwen/settings.json",)),
                      ("factory", (".factory/hooks.json",)),
                      ("goose", (".agents/plugins/ue-agentkit/hooks/hooks.json",)))
START_FOLDER_NAMES = {"claude": "Claude Code", "gemini": "Gemini CLI", "qwen": "Qwen Code",
                      "factory": "Factory Droid", "goose": "Goose", "antigravity": "Antigravity"}
HOOKS_ACTIVE_LINE = "UE AgentKit %s hooks are active" % UAK_VERSION


def _has_uak_hooks(path, key="hooks"):
    node = load_json_or(path, None)
    node = node.get(key) if isinstance(node, dict) else None
    text = json.dumps(node) if node is not None else ""
    return "uak" in text and "hook" in text


def _doctor_rules(checks, p):
    """10.2: the owner's say over the checks: which stock rules are switched off (AgentKit/custom/hooks/<name>.json)
    and what the owner's own lists hold (AgentKit/custom/hooks.json). A file that cannot be read is said, never passed
    over. 10.3: what the HOOK goes by is said (the files and the accepted copy together), what the files say without
    the human's accept, whether any agent's hooks run at all, and entries that name nothing in the project."""
    rules = effective_rules(p)
    states, mine = rules["states"], rules["lists"]
    where = "the UE AgentKit app: pick the project, More, Project rules"
    for text in rules["problems"]:
        _check(checks, "project rules", "warn", text + (": none of its rules is in force, and every change an agent "
                                                         "makes is put to you" if rules["unreadable"] and
                                                         CUSTOM_RULES_FILE in text and "cannot be read" in text
                                                         else ""),
               "Put it right in %s (or by hand)." % where)
    hooked = []
    wanted = cfg_get(p.config, "hooks") is not False
    try:
        hooked = installed_hook_hosts(p) if wanted else []
    except Exception:  # noqa: BLE001 - the lines below are still worth having
        hooked = []
    if not wanted:
        _check(checks, "project rules", "warn",
               "NOT ENFORCED: the hooks are switched off in this project (AgentKit/project.json), so no check and "
               "none of your own rules is in force, whatever the switches say",
               "To switch the hooks on: run AgentKit setup again (in the app: More, Run setup again).")
    elif not hooked:
        _check(checks, "project rules", "warn",
               "NOT ENFORCED: none of this project's agent programs runs AgentKit's hooks, so no check and none of "
               "your own rules is in force, whatever the switches say",
               "The hooks exist for Claude Code, Cursor, Gemini CLI, GitHub Copilot, Antigravity, Codex, Qwen Code, "
               "Factory Droid and Goose: add one of them with AgentKit setup.")
    off = [r for r in HOOK_RULE_IDS if not states.get(r, True)]
    keep = [r for r in off if r in HOOK_RULES_KEEP]
    count = "%d of AgentKit's %d checks %s switched off in this project: %s" % (
        len(off), len(HOOK_RULE_IDS), "is" if len(off) == 1 else "are", ", ".join(hook_rule_name(r) for r in off))
    if keep:
        _check(checks, "project rules", "warn",
               "%s. Of these, %s should stay on (agents can then break assets, lose work or switch the other "
               "checks off)." % (count, ", ".join(hook_rule_name(r) for r in keep)),
               "Switch them on again in %s (AgentKit/custom/%s/<name>.json)." % (where, HOOK_RULES_DIR))
    elif off:
        _check(checks, "project rules", "info", count + ".")
    else:
        _check(checks, "project rules", "ok", "all %d of AgentKit's checks are on" % len(HOOK_RULE_IDS))
    if not states.get("strict-delegation", True) and str(cfg_get(p.config, "delegation") or "").lower() == "strict":
        _check(checks, "project rules", "info", "delegation is strict in project.json, but the Strict delegation "
                                                "check is switched off: the hook does not hold the Director to it")
    if rules["diff"]:
        _check(checks, "project rules", "warn",
               "the rule files were changed outside the app and you have not accepted that: %s. Until then the "
               "stricter of the two holds." % "; ".join(rules["diff"][:8]) +
               (" (and %d more)" % (len(rules["diff"]) - 8) if len(rules["diff"]) > 8 else ""),
               "Look at them in %s and click Accept or Undo there. Without the app, in your own terminal: "
               "`AgentKit/tools/uak rules --accept`." % where)
    elif not rules["sealed"] and (off or any(mine[k] for k in CUSTOM_RULE_LISTS)):
        _check(checks, "project rules", "info",
               "no accepted copy of these rules is kept outside the project yet, so a change to the files by "
               "anything else than you is not noticed",
               "Open %s once (it keeps the copy), or run `AgentKit/tools/uak rules --accept` in your own "
               "terminal." % where)
    parts = ["%s: %s" % (CUSTOM_RULE_LABELS[key], ", ".join("`%s`" % x for x in mine[key][:12]) +
                         (" and %d more" % (len(mine[key]) - 12) if len(mine[key]) > 12 else ""))
             for key in CUSTOM_RULE_LISTS if mine[key]]
    if parts:
        _check(checks, "your own rules", "ok", "; ".join(parts) + " (AgentKit/custom/%s)" % CUSTOM_RULES_FILE)
    else:
        _check(checks, "your own rules", "info", "none yet (folders agents never touch, commands they never run: "
                                                 "%s)" % where)
    nothing = custom_entries_naming_nothing(p, mine)
    if nothing:
        _check(checks, "your own rules", "warn",
               "nothing in the project has this name now, so this protects nothing yet (a slip in the name?): %s"
               % ", ".join("`%s`" % x for x in nothing[:10]),
               "A path is written from the project folder (Content/Core), or as a name with * (*.pem).")


def custom_entries_naming_nothing(project, lists):
    """The never-touch and ask-first entries without a wildcard that name no file or folder that exists now."""
    out = []
    for key in ("never_touch", "ask_first"):
        for text in lists.get(key) or []:
            forms = custom_path_pattern(text)
            if not forms or forms[0][1]:
                continue
            there = False
            for p, _wild, absolute, _rx1, _rx2 in forms:
                full = p if absolute else os.path.join(project.dir, *p.split("/"))
                if os.path.lexists(full) or _exists_any_case(project.dir, p, absolute):
                    there = True
            if not there and text not in out:
                out.append(text)
    return out


def _exists_any_case(root, pattern, absolute):
    """True when the lower-case path `pattern` (from `root`) names something on disk in any letter case (the hook
    compares without letter case; on Linux and macOS the disk does not)."""
    if absolute:
        return False
    here = root
    for part in [x for x in pattern.split("/") if x]:
        try:
            match = next((n for n in os.listdir(here) if n.lower() == part), None)
        except (OSError, IOError):
            return False
        if match is None:
            return False
        here = os.path.join(here, match)
    return True


def cmd_rules(ctx, a):
    """10.3: `uak rules`: what the hook goes by in this project (the checks that are off, the owner's own lists,
    what the files say without the human's accept). `uak rules --accept` keeps the files as they are now as the
    accepted copy: the human's step, in their own terminal (the hook refuses it to an agent)."""
    p = ctx.project()
    rules = effective_rules(p)
    if a.accept:
        if not sys.stdin.isatty():
            # 10.3: an agent's shell has no terminal. The hook refuses this command to agents in every form it can
            # read; this stops the forms it cannot
            raise UakError("`uak rules --accept` is your own step: run it yourself in a terminal window, in the "
                           "project folder (it does not run from an agent, a script or a pipe). In the UE AgentKit "
                           "app the Project rules page does the same.", EXIT_FAIL)
        bad = rules["unreadable"] or rules.get("file_unreadable")
        if bad:
            raise UakError("AgentKit/custom/%s cannot be read (%s): put the file right first."
                           % (CUSTOM_RULES_FILE, bad), EXIT_FAIL)
        full = write_seal(p, rules["file_states"], rules["file_lists"])
        if not a.json:
            OUT.text("Accepted: the rule files of this project as they are now.")
            OUT.text("The copy is kept in %s" % full)
        rules = effective_rules(p)
    off = [r for r in HOOK_RULE_IDS if not rules["states"].get(r, True)]
    doc = {"ok": True, "off": off, "lists": rules["lists"], "accepted_copy": rules["sealed"],
           "not_accepted": rules["diff"], "problems": rules["problems"]}
    if a.accept:
        doc["accepted"] = True
    if a.json:
        OUT.result(doc)
        return EXIT_OK
    OUT.text("Checks switched off: %s" % (", ".join(hook_rule_name(r) for r in off) or "none (all %d are on)"
                                         % len(HOOK_RULE_IDS)))
    for key in CUSTOM_RULE_LISTS:
        OUT.text("%-19s %s" % (CUSTOM_RULE_LABELS[key].capitalize() + ":",
                               ", ".join("`%s`" % x for x in rules["lists"][key]) or "-"))
    for text in rules["problems"]:
        OUT.text("! " + text)
    if rules["diff"]:
        OUT.text("! Changed outside the app and not accepted (the stricter of the two holds):")
        for text in rules["diff"]:
            OUT.text("    " + text)
        OUT.text("  Accept it on the Project rules page of the UE AgentKit app, or run `uak rules --accept` in "
                 "your own terminal.")
    elif not rules["sealed"]:
        OUT.text("No accepted copy is kept outside the project yet (`uak rules --accept`, or open the Project "
                 "rules page of the app once).")
    return EXIT_OK


def _doctor_hook_folders(checks, p, found):
    """Where the hooks load: Claude Code and Gemini CLI read their settings only from the folder they are started in.
    Names that folder (and the project folder's own copy when the .uproject is in a subfolder of it), warns when that
    copy is missing, and says when the hooks last announced a session start."""
    entries = list(START_FOLDER_HOSTS)
    ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, "workspace") or ".")))
    if project_vcs_kind(p) != "git" and not os.path.exists(os.path.join(ws, ".git")) and \
            not os.path.exists(os.path.join(ws, ".jj")):
        entries.append(("antigravity", (".agents/hooks.json",)))
    hosts = [(a, files) for a, files in entries if any(f.startswith(a + " ") for f in found)]
    if not hosts:
        return
    pdir = os.path.normpath(p.dir)
    names = " and ".join(START_FOLDER_NAMES[a] for a, _f in hosts)
    below = os.path.normcase(ws) != os.path.normcase(pdir)
    missing = []
    if below:
        for agent, files in hosts:
            key = ANTIGRAVITY_HOOK_NAME if agent == "antigravity" else "hooks"
            if not any(_has_uak_hooks(os.path.join(pdir, *f.split("/")), key) for f in files):
                missing.append(agent)
    session = load_session(p)
    seen = ("the hooks last announced a session start at %s%s" % (
        session.get("started"), " in %s" % session["start_cwd"] if session.get("start_cwd") else "")
        if session.get("started") else "the hooks have not announced a session start on this computer yet")
    where = "%s%s" % (ws, " or in %s (the project folder has its own copy of the hook settings)" % pdir
                      if below and not missing else "")
    detail = ("%s read%s the hooks and deny rules only when started in %s. Started in another folder, an agent has no "
              "hooks, and its session start does not show the line \"%s\"; %s"
              % (names, "s" if len(hosts) == 1 else "", where, HOOKS_ACTIVE_LINE, seen))
    if missing:
        _check(checks, "hooks folder", "warn", detail + ". The project folder %s has no hook settings for %s, so an "
               "agent started next to the .uproject has no hooks" % (pdir, ", ".join(missing)),
               "Re-run AgentKit setup (6.0 or newer writes them there too), and start agents in %s." % ws)
    else:
        _check(checks, "hooks folder", "info", detail)


def _doctor_hooks_seen(checks, p, found):
    """Per agent with hooks: when its hooks last announced a session start on this computer. That line at session
    start is the one proof that an agent's hook lines really run here: a host may skip them without a word (another
    start folder, a shell that cannot run the line, a folder it does not trust yet)."""
    session = load_session(p)
    seen = session.get("hooks_seen") if isinstance(session.get("hooks_seen"), dict) else {}
    agents = []
    for f in found:
        if f.split(" ", 1)[0] not in agents:
            agents.append(f.split(" ", 1)[0])
    shown, never = [], []
    for agent in agents:
        rec = seen.get(agent)
        if isinstance(rec, dict) and rec.get("t"):
            shown.append("%s %s" % (agent, rec["t"]))
        elif session.get("host") == agent and session.get("started"):     # a record an older uak wrote
            shown.append("%s %s" % (agent, session["started"]))
        else:
            never.append(agent)
    detail = "session starts the hooks announced on this computer: %s" % (", ".join(shown) or "none yet")
    if never and shown:
        detail += "; none yet for %s" % ", ".join(never)
    ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, "workspace") or ".")))
    _check(checks, "hooks seen", "info", detail,
           ("Nothing shows yet that the hook lines of %s run on this computer. Start %s once in %s: a session whose "
            "hooks run begins with the line \"%s\"." % (", ".join(never), "it" if len(never) == 1 else "each", ws,
                                                       HOOKS_ACTIVE_LINE)) if never else None)


def uak_hook_commands(path):
    """Every command line in a host's hook file that runs `uak hook`, whatever the file's layout (found by walking
    the JSON)."""
    out = []

    def walk(node):
        if isinstance(node, dict):
            command = node.get("command")
            if isinstance(command, str) and re.search(r"\buak(?:\.py|\.cmd)?\b", command) and \
                    re.search(r"\bhook\b", command):
                out.append(command)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(load_json_or(path, None))
    return out


def hook_line_shell(command):
    """The shell a uak hook line is written for: "powershell" (it starts a program with the call operator &), "cmd"
    (it runs uak.cmd, no sh) or "sh"."""
    text = command.strip()
    if text.startswith("&"):
        return "powershell"
    if re.search(r"(?:^|[\s;&|(])sh\s", text):
        return "sh"
    return "cmd" if "uak.cmd" in text else "sh"


def _doctor_gemini_hooks(checks, p):
    """Gemini CLI's hook lines against the shell it runs them in: bash on macOS and Linux, PowerShell on Windows
    (gemini-cli packages/core/src/utils/shell-utils.ts). A line PowerShell cannot run most likely does not block
    (the exit code of that failure was not confirmed): Gemini CLI then goes on without hooks."""
    ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, "workspace") or ".")))
    lines = uak_hook_commands(os.path.join(ws, ".gemini", "settings.json"))
    if not lines:
        return
    kinds = set(hook_line_shell(c) for c in lines)
    shared = project_vcs_files(p) == "shared"
    if "powershell" in kinds:
        first = next(c for c in lines if hook_line_shell(c) == "powershell").strip()
        m = re.match(r"&\s*'((?:[^']|'')*)'", first)
        exe = m.group(1).replace("''", "'") if m else ""
        if not IS_WINDOWS:
            _check(checks, "gemini hooks", "warn", "the Gemini CLI hook lines are PowerShell lines (setup writes "
                                                   "them on Windows); here Gemini CLI runs hooks in bash, where "
                                                   "they do not run: Gemini CLI has NO hooks on this computer",
                   "Re-run AgentKit setup on this computer.")
        elif exe and not os.path.isfile(exe):
            _check(checks, "gemini hooks", "warn", "the Gemini CLI hook lines start %s, which is not there any more: "
                                                   "the hooks cannot start, and Gemini CLI most likely goes on "
                                                   "without them" % exe,
                   "Re-run AgentKit setup on this computer: it writes the Python it runs with.")
        else:
            _check(checks, "gemini hooks", "info", "the Gemini CLI hook lines start Python directly through "
                                                   "PowerShell (%s). They follow Gemini CLI's source; they were not "
                                                   "tried on a real Windows PC, so check `hooks seen` after the first "
                                                   "Gemini session" % (exe or "the Python setup ran with"))
    if "sh" in kinds and IS_WINDOWS:
        _check(checks, "gemini hooks", "warn", "Gemini CLI on Windows runs hook lines in PowerShell. AgentKit's "
                                               "Gemini hook lines here are `sh` lines%s, which do not run there: "
                                               "Gemini CLI has NO hooks on this computer (most likely nothing is "
                                               "blocked or logged; the rule text still applies)"
               % (" shared with the team" if shared else ""),
               "Keep AgentKit's files local (--vcs-files local): setup then writes hook lines PowerShell can run on "
               "this computer." if shared else "Re-run AgentKit setup (6.0 or newer) on this computer: it writes "
               "hook lines PowerShell can run.")
    elif "sh" in kinds and shared:
        _check(checks, "gemini hooks", "info", "the Gemini CLI hook lines in .gemini/settings.json are shared with "
                                               "the team and are `sh` lines: on Windows, Gemini CLI runs hooks in "
                                               "PowerShell, where they do not run, so a teammate on Windows who uses "
                                               "Gemini CLI has no hooks",
               "Windows teammates who use Gemini CLI: keep AgentKit's files local (--vcs-files local); setup then "
               "writes hook lines PowerShell can run.")


def _doctor_antigravity_hooks(checks, p):
    """Antigravity's hook lines (.agents/hooks.json) against the shell it runs them in: `sh -c` on macOS and Linux,
    cmd.exe on Windows (agy changelog 1.5.8; the guide inside the Antigravity App). A hook line that fails does not
    block there (antigravity.google/docs/build-plugins: "failing open"), so nothing here says the hooks protect: the
    `hooks seen` line is the proof."""
    ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, "workspace") or ".")))
    lines = uak_hook_commands(os.path.join(ws, ".agents", "hooks.json"))
    if not lines:
        return
    kinds = set(hook_line_shell(c) for c in lines)
    shared = project_vcs_files(p) == "shared"
    if "cmd" in kinds and not IS_WINDOWS:
        _check(checks, "antigravity hooks", "warn", "the Antigravity hook lines are cmd lines (setup writes them on "
                                                    "Windows); here Antigravity runs hooks through `sh`, where they "
                                                    "do not run: Antigravity has NO hooks on this computer",
               "Re-run AgentKit setup on this computer.")
    if "sh" in kinds and IS_WINDOWS:
        _check(checks, "antigravity hooks", "warn", "Antigravity on Windows runs hook lines through cmd.exe. "
                                                    "AgentKit's Antigravity hook lines here are `sh` lines%s, which "
                                                    "do not run there: Antigravity has NO hooks on this computer "
                                                    "(nothing is blocked or logged; the rule text still applies)"
               % (" shared with the team" if shared else ""),
               "Keep AgentKit's files local (--vcs-files local): setup then writes hook lines cmd.exe can run on "
               "this computer." if shared else "Re-run AgentKit setup (6.0 or newer) on this computer: it writes "
               "hook lines cmd.exe can run.")
    elif "sh" in kinds and shared:
        _check(checks, "antigravity hooks", "info", "the Antigravity hook lines in .agents/hooks.json are shared "
                                                    "with the team and are `sh` lines: on Windows, Antigravity runs "
                                                    "hooks through cmd.exe, where they do not run, so a teammate on "
                                                    "Windows who uses Antigravity has no hooks",
               "Windows teammates who use Antigravity: keep AgentKit's files local (--vcs-files local); setup then "
               "writes hook lines cmd.exe can run.")
    _check(checks, "antigravity hooks", "info",
           "Antigravity does not stop when a hook line fails: it runs the tool as if there were no hook. It loads "
           "these hooks only after you trust the folder, and only when it is started in %s (or, inside a git "
           "repository, in a folder below it). They were built from Google's documentation and not tried in a real "
           "Antigravity: `hooks seen` says whether they have run here, and `/hooks` in agy lists what it loaded" % ws)


def _git_bash_found():
    """Whether Claude Code can find Git Bash on this Windows computer: CLAUDE_CODE_GIT_BASH_PATH, Git for Windows in
    its usual folders, or the bin\\bash.exe beside the git.exe on PATH. WSL's bash.exe (System32) does not count."""
    for env in ("CLAUDE_CODE_GIT_BASH_PATH",):
        if os.environ.get(env) and os.path.isfile(os.environ[env]):
            return True
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LocalAppData")):
        if base and (os.path.isfile(os.path.join(base, "Git", "bin", "bash.exe")) or
                     os.path.isfile(os.path.join(base, "Programs", "Git", "bin", "bash.exe"))):
            return True
    git = which("git")
    if git:
        root = os.path.dirname(os.path.dirname(os.path.realpath(git)))     # ...\Git\cmd\git.exe -> ...\Git
        if os.path.isfile(os.path.join(root, "bin", "bash.exe")):
            return True
    bash = which("bash")
    return bool(bash) and "system32" not in os.path.normcase(bash)


# Claude Code versions the hook lines need (code.claude.com/docs/en/changelog): agent_type in hook input (which
# subagent made the call, so the hook keeps a read-only role's shell read-only) since 2.1.69; the exec form ("args")
# since 2.1.139; before 2.1.299 a hook that fails on Windows without Git Bash lets the call through, from then on it
# blocks.
CLAUDE_AGENT_TYPE_VERSION = (2, 1, 69)
CLAUDE_EXEC_FORM_VERSION = (2, 1, 139)
CLAUDE_HOOK_TOOLS = ("Bash", "PowerShell", "Monitor", "Edit", "Write", "NotebookEdit",
                     "Agent", "Task", "SendMessage")
CLAUDE_PRE_ONLY_TOOLS = ("EnterWorktree", "CronCreate", "RemoteTrigger", "ScheduleWakeup", "TaskStop")


def claude_matcher_covers(matcher, tool):
    """Whether a Claude Code hook matcher fires for `tool` (code.claude.com/docs/en/hooks, Matcher patterns): empty or
    "*" matches all; letters, digits, _, -, spaces, "," and "|" only is a list of exact names; anything else is an
    unanchored JavaScript regular expression (tried here with Python's, which agrees on these simple forms)."""
    if not isinstance(matcher, str) or matcher.strip() in ("", "*"):
        return True
    if re.match(r"^[A-Za-z0-9_\- ,|]+$", matcher):
        return tool in [x.strip() for x in re.split(r"[|,]", matcher)]
    try:
        return re.search(matcher, tool) is not None
    except re.error:
        return False


def claude_hook_handlers(p):
    """[(settings file, event, matcher, handler)] of the uak hook handlers in Claude Code's settings files that can
    answer (not the overlay's background lines)."""
    out = []
    for agent, path, _keys in _hook_settings_files(p):
        if agent != "claude":
            continue
        hooks = load_json_or(path, None)
        hooks = hooks.get("hooks") if isinstance(hooks, dict) else None
        if not isinstance(hooks, dict):
            continue
        for event, groups in hooks.items():
            for group in groups if isinstance(groups, list) else []:
                if not isinstance(group, dict):
                    continue
                for handler in group.get("hooks") or []:
                    if not isinstance(handler, dict):
                        continue
                    text = " ".join([str(handler.get("command") or "")] + [str(x) for x in handler.get("args") or []])
                    if handler.get("async") or re.search(r"\bhook\s+activity\b", text):
                        continue    # 6.3: the overlay's background lines answer nothing, so they cover nothing
                    if re.search(r"\buak(?:\.py|\.cmd)?\b", text) and re.search(r"\bhook\b", text):
                        out.append((path, event, group.get("matcher"), handler))
    return out


def claude_roles_without_allowlist(p):
    """Names of the read-only roles in .claude/agents (those whose disallowedTools names Write) that have no `tools`
    allowlist: they inherit every MCP tool their denylist does not name."""
    ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, "workspace") or ".")))
    out = []
    for path in sorted(glob_in(os.path.join(ws, ".claude", "agents"), SPECIALIST_PREFIX + "*.md")):
        try:
            text = read_text(path)
        except (OSError, IOError, ValueError):
            continue
        if not text.startswith("---"):
            continue
        head = text.split("\n---", 1)[0]
        dis_block = re.search(r"^disallowedTools:[ \t]*(.*?)(?=\n[A-Za-z_][\w-]*:|\Z)", head, re.M | re.S)
        tools_block = re.search(r"^tools:[ \t]*(.*?)(?=\n[A-Za-z_][\w-]*:|\Z)", head, re.M | re.S)
        has_write_deny = bool(dis_block and re.search(r"\bWrite\b", dis_block.group(1)))
        has_tools = bool(tools_block and re.search(r"\S", tools_block.group(1)))
        if has_write_deny and not has_tools:
            out.append(os.path.basename(path)[:-3])
    return out


def claude_code_version():
    """(major, minor, patch) of the `claude` on PATH, or None when there is none or it does not answer. That is the
    only copy doctor can ask: a host that starts Claude Code over ACP (the Unreal Assistant panel, Zed, JetBrains)
    runs its own copy, the one named by CLAUDE_CODE_EXECUTABLE, else the one that came with its adapter."""
    exe = which("claude")
    if not exe:
        return None
    _rc, text = capture([exe, "--version"], timeout=15)
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


CLAUDE_OTHER_COPY = ("An agent started by another program over ACP (the Unreal Assistant panel, Zed, JetBrains) may "
                     "run its own copy of Claude Code, which this check does not see")


def _doctor_claude_hooks(checks, p):
    """Claude Code's hook lines: they cover the PowerShell tool as well as Bash; the exec form's Python exists and
    Claude Code is new enough for it; the shell form on Windows has Git Bash."""
    handlers = claude_hook_handlers(p)
    if not handlers:
        return
    core_tools = ("Bash", "PowerShell", "Monitor", "Edit", "Write", "NotebookEdit")
    missing_core = []
    for event in ("PreToolUse", "PostToolUse"):
        for tool in core_tools:
            if not any(e == event and claude_matcher_covers(m, tool) for _f, e, m, _h in handlers):
                missing_core.append("%s %s" % (event, tool))
    missing_orch = []
    for tool in ("Agent", "Task", "SendMessage") + CLAUDE_PRE_ONLY_TOOLS:
        if not any(e == "PreToolUse" and claude_matcher_covers(m, tool) for _f, e, m, _h in handlers):
            missing_orch.append("PreToolUse %s" % tool)
    for tool in ("Agent", "Task", "SendMessage"):
        if not any(e == "PostToolUse" and claude_matcher_covers(m, tool) for _f, e, m, _h in handlers):
            missing_orch.append("PostToolUse %s" % tool)
    if missing_core:
        _check(checks, "claude hooks", "warn", "the hook lines do not cover %s (made by an older AgentKit setup): "
                                               "commands Claude runs there skip the safety checks and the touched-"
                                               "files log" % ", ".join(missing_core),
               "Re-run AgentKit setup (Regenerate). On Windows, PowerShell is Claude Code's main shell.")
    if missing_orch:
        _check(checks, "claude hooks", "warn", "the hook lines do not cover %s (made by an older AgentKit setup): "
                                               "subagent spawning, worktrees, or scheduled triggers can skip safety "
                                               "checks" % ", ".join(missing_orch),
               "Re-run AgentKit setup (Regenerate).")
    # the editor's MCP server under any name: the hook line for MCP tools, and the read-only roles' allowlist
    probe = "mcp__%s__call_tool" % EDITOR_PROXY_SERVER
    every_server = any(e == "PreToolUse" and claude_matcher_covers(m, probe) and
                       claude_matcher_covers(m, "mcp__any__tool") for _f, e, m, _h in handlers)
    if not missing_core:
        _check(checks, "claude hooks", "ok", "cover edits and the shell tools (Bash, PowerShell, Monitor)%s"
               % (", and the tools of every MCP server" if every_server else ""))
    if not every_server:
        _check(checks, "claude hooks", "warn", "the hook lines do not fire for every MCP server (made by an older "
                                               "AgentKit setup): the editor's MCP server under another name than "
                                               "`%s` (Epic's proxy `%s`, for example) skips the read-only wall and "
                                               "strict delegation" % (EDITOR_SERVER, EDITOR_PROXY_SERVER),
               "Re-run AgentKit setup (Regenerate).")
    open_roles = claude_roles_without_allowlist(p)
    if open_roles:
        _check(checks, "claude roles", "warn", "the read-only role%s %s ha%s no `tools` list (made by an older "
                                               "AgentKit setup, or edited): an MCP server AgentKit does not name, "
                                               "such as Epic's proxy `%s`, gives %s its tools"
               % ("" if len(open_roles) == 1 else "s", ", ".join(open_roles), "s" if len(open_roles) == 1 else "ve",
                  EDITOR_PROXY_SERVER, "it" if len(open_roles) == 1 else "them"),
               "Re-run AgentKit setup (Regenerate); a file you changed gets a .agentkit-new copy to compare.")
    execs = [h for _f, _e, _m, h in handlers if h.get("args")]
    shells = [(f, h) for f, _e, _m, h in handlers if not h.get("args")]
    if execs:
        exe = str(execs[0].get("command") or "")
        if not (os.path.isfile(exe) or which(exe)):
            _check(checks, "claude hooks", "warn", "the hook lines start %s, which is not there any more: Claude Code "
                                                   "skips the hooks (a hook error notice on every edit)" % exe,
                   "Re-run AgentKit setup on this computer: it writes the Python it runs with.")
    # the version: agent_type (read-only roles) for every hook line, args for the exec form
    need = CLAUDE_EXEC_FORM_VERSION if execs else CLAUDE_AGENT_TYPE_VERSION
    need_text = ".".join(str(x) for x in need)
    why = ("these hook lines need Claude Code %s or newer for their args field" % need_text if execs else
           "the read-only roles' shell check needs Claude Code %s or newer, which tells the hook which subagent made "
           "the call" % need_text)
    version = claude_code_version()
    exe = which("claude") or ""
    which_one = "the `claude` on PATH%s" % (", %s" % exe if exe else "")
    if version is None:
        _check(checks, "claude version", "info", "could not ask `claude --version` (%s): %s. %s"
               % (which_one if exe else "no `claude` on PATH", why, CLAUDE_OTHER_COPY))
    elif version < need:
        _check(checks, "claude version", "warn", "Claude Code %s (%s) is older than %s: %s; older versions %s. %s"
               % (".".join(str(x) for x in version), which_one, need_text, why,
                  "run them wrongly and skip the safety checks" if execs else
                  "leave the code reviewer's and the Kit Doctor's shell commands unchecked", CLAUDE_OTHER_COPY),
               "Update Claude Code (`claude update`).")
    else:
        _check(checks, "claude version", "ok", "%s (%s): %s. %s" % (".".join(str(x) for x in version), which_one, why,
                                                                    CLAUDE_OTHER_COPY))
    if shells and IS_WINDOWS and not _git_bash_found():
        _check(checks, "hooks shell", "warn", "Claude Code runs AgentKit's hook lines through Git Bash, and no Git "
                                              "Bash was found: Claude Code 2.1.299 or newer then blocks every file "
                                              "edit, shell command, editor-link call and other MCP tool call (\"Git "
                                              "Bash wasn't found\"), older versions skip the hooks without a word",
               "Install Git for Windows (git-scm.com) or set CLAUDE_CODE_GIT_BASH_PATH to its bin\\bash.exe.%s"
               % (" With AgentKit's files local (--vcs-files local), setup writes hook lines that need no Git Bash."
                  if project_vcs_files(p) == "shared" else " Then run setup again."))
    elif any(os.path.basename(f) == "settings.json" for f, _h in shells) and project_vcs_files(p) == "shared":
        _check(checks, "hooks shell", "info", "the hook lines in .claude/settings.json are shared with the team and run "
                                              "through Git Bash on Windows: a teammate on Windows without Git for "
                                              "Windows gets every file edit, shell command, editor-link call and other "
                                              "MCP tool call blocked by Claude Code 2.1.299 or newer",
               "Windows teammates who use Claude Code install Git for Windows (git-scm.com), or the team keeps "
               "AgentKit's files local (--vcs-files local).")


def _find_agentkit_new(root, limit=50):
    """Paths (relative to root) of <file>.agentkit-new conflict copies, pruning engine-sized folders. A Content
    folder is one of those, except in AgentKit's own plugins: Plugins/AgentKitBridge/Content/Python holds the bridge's
    Python files, which setup generates and the owner may have changed."""
    out = []
    prune = {"binaries", "intermediate", "saved", "deriveddatacache", "content", ".git", "node_modules"}
    for dirpath, dirnames, filenames in os.walk(root):
        own_plugin = (os.path.basename(dirpath).lower().startswith("agentkit") and
                      os.path.basename(os.path.dirname(dirpath)).lower() == "plugins")
        dirnames[:] = [d for d in dirnames if d.lower() not in prune or (own_plugin and d.lower() == "content")]
        for name in filenames:
            if name.endswith(".agentkit-new"):
                out.append(os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/"))
                if len(out) >= limit:
                    return out
    return out


def _doctor_toolchain(checks, p, engine):
    need = "fail" if p.is_cpp else "warn"
    if IS_WINDOWS:
        pf86 = os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"
        vswhere = os.path.join(pf86, "Microsoft Visual Studio", "Installer", "vswhere.exe")
        if os.path.isfile(vswhere):
            rc, out = capture([vswhere, "-latest", "-products", "*", "-requires",
                               "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"])
            path = out.strip().splitlines()[0] if out.strip() else ""
            if path:
                rc2, ver = capture([vswhere, "-latest", "-products", "*", "-requires",
                                    "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property",
                                    "catalog_productDisplayVersion"])
                _check(checks, "MSVC", "ok", "%s (%s)" % (path, ver.strip() or "?"))
            else:
                _check(checks, "MSVC", need, "Visual Studio found but no C++ x64 toolset",
                       "Install the 'Game development with C++' workload.")
        else:
            _check(checks, "MSVC", need, "vswhere.exe not found (no Visual Studio)",
                   "Install Visual Studio 2022 with the 'Game development with C++' workload.")
        if p.is_cpp:
            clang = find_windows_clang()
            if clang:
                _check(checks, "clang-cl", "ok", "%s (`clangdb` lets UBT index with Clang)" % clang)
            else:
                mode = "MSVC (-Compiler=%s)" % msvc_compiler_value(engine, installed_vs_majors()) if engine \
                    else "MSVC"
                _check(checks, "clang-cl", "info", "no LLVM clang-cl found; `clangdb` indexes with %s" % mode)
        bundled = glob_in(os.path.join(engine.dir, "Binaries", "ThirdParty", "DotNet"), "*", "win-x64", "dotnet.exe") \
            if engine else []
        dotnet = bundled[0] if bundled else which("dotnet")
        _check(checks, "dotnet", "ok" if dotnet else need, dotnet or "no bundled or PATH dotnet",
               None if dotnet else "UE5 bundles .NET in Engine/Binaries/ThirdParty/DotNet; verify the engine install.")
    elif IS_MAC:
        rc, out = capture(["xcode-select", "-p"])
        _check(checks, "Xcode", "ok" if rc == 0 and out.strip() else need, out.strip() or "xcode-select -p failed",
               None if rc == 0 else "Install Xcode and run `sudo xcode-select -s /Applications/Xcode.app`.")
    else:
        sdk = os.environ.get("LINUX_MULTIARCH_ROOT") or (glob_in(
            os.path.join(engine.dir, "Extras", "ThirdPartyNotUE", "SDKs", "HostLinux"), "*") if engine else [])
        clang = which("clang") or which("clang++")
        found = clang or (sdk[0] if isinstance(sdk, list) and sdk else sdk)
        _check(checks, "clang", "ok" if found else need, found or "no clang toolchain found",
               None if found else "Install the UE Linux toolchain (LINUX_MULTIARCH_ROOT) or clang.")


def _doctor_mcp(checks, p):
    if p.editor_link == "none":
        _check(checks, "editor MCP", "info", "editor.link is none (live editor access disabled)")
        _doctor_mcp_clients(checks, p)          # an agent's MCP file may still hold an entry for the editor
        _doctor_readonly_mcp(checks, p)
        _doctor_readonly_editor_mcp(checks, p)
        return
    client = McpClient(p.editor_url, timeout=3)
    try:
        tools = client.list_tools()
        names = [t.get("name") for t in tools]
        kind = "tool search" if "call_tool" in names else "%d tools" % len(names)
        _check(checks, "editor MCP", "ok", "%s reachable (%s, %s)" % (p.editor_url, p.editor_link, kind))
    except McpUnreachable as e:
        running = editor_state(p).running
        if e.hint:          # the connection broke during the answer, or another program has the port
            _check(checks, "editor MCP", "fail", e.message, e.hint)
        else:
            _check(checks, "editor MCP", "warn" if not running else "fail",
                   "%s not reachable%s" % (p.editor_url, " although the editor is running" if running
                                           else " (editor not running?)"),
                   mcp_unreachable_hint(p) if not running or p.editor_link == "native" else
                   "Check that the AgentKitBridge plugin is enabled and listening on port %d." % p.editor_port)
    except McpTimeout as e:
        _check(checks, "editor MCP", "fail", e.message,
               "Ask the human to look at the editor window: a dialog box or a long task blocks its MCP server.")
    except McpError as e:
        _check(checks, "editor MCP", "fail", "%s answered with an error: %s" % (p.editor_url, e.message))
    finally:
        client.close()
    _doctor_mcp_clients(checks, p)
    _doctor_readonly_mcp(checks, p)
    _doctor_readonly_editor_mcp(checks, p)


READONLY_MCP_AGENT_NAMES = {"claude": "Claude Code", "copilot": "GitHub Copilot", "gemini": "Gemini CLI"}
# the read-only roles' files of the agents that can be given one whole server (READONLY_MCP_FORMS), below the folder
# agents are opened in, and the roles' plain names
READONLY_MCP_ROLE_FILES = {"claude": ".claude/agents/%s.md", "copilot": ".github/agents/%s.agent.md",
                           "gemini": ".gemini/agents/%s.md"}
READONLY_MCP_ROLE_NAMES = (("uak-code-reviewer", "the code reviewer"), ("uak-kit-doctor", "the Kit Doctor"))


def readonly_mcp_form(agent, name):
    """How `agent`'s read-only role files name every tool of the server `name` (READONLY_MCP_FORMS)."""
    return READONLY_MCP_FORMS[agent].format(server=claude_server_spelling(name) if agent == "claude" else name)


def readonly_mcp_missing_files(ws, agent, name):
    """The read-only role files of `agent` below `ws` that exist but do not name the server `name` (the owner's own
    copy, kept by setup), as (relative path, plain role name)."""
    out = []
    form = readonly_mcp_form(agent, name)
    for role, plain in READONLY_MCP_ROLE_NAMES:
        rel = READONLY_MCP_ROLE_FILES[agent] % role
        try:
            text = read_text(os.path.join(ws, *rel.split("/")))
        except (OSError, IOError, ValueError):
            continue
        head = text.split("\n---", 1)[0] if text.startswith("---") else text     # the tool lists, not the body
        if form not in head:
            out.append((rel, plain))
    return out


def _manifest_kept_file(p, ws, rel):
    """True when AgentKit/manifest.json shows `rel` was kept as the owner's own modified copy (even if no
    .agentkit-new file sits beside it because setup skipped writing a duplicate copy)."""
    mpath = os.path.join(p.agentkit_dir, "manifest.json")
    doc = load_json_or(mpath, {}) or {}
    entries = doc.get("entries") if isinstance(doc, dict) else None
    if not isinstance(entries, list):
        return False
    ent = next((e for e in entries if isinstance(e, dict) and e.get("kind") == "file" and
                (e.get("path") == rel or str(e.get("path") or "").endswith("/" + rel))), None)
    if not ent:
        return False
    if ent.get("conflict"):
        return True
    want = ent.get("sha")
    if not want:
        return True
    try:
        text = read_text(os.path.join(ws, *rel.split("/"))).replace("\r\n", "\n").replace("\r", "\n")
    except (OSError, IOError, ValueError):
        return False
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:len(want)] != want


def _doctor_readonly_mcp(checks, p):
    """One line on the MCP servers the owner let the read-only roles use (setup's --readonly-mcp; nothing when there
    are none): which agents give them to the code reviewer and the Kit Doctor, and a warning for a name that is in no
    MCP file of the project, whose entry now reaches the editor (the hook then refuses those calls), that a role file
    of the owner's own does not give, that Claude Code skips, or that Claude Code takes from the user's own config."""
    names = cfg_get(p.config, "readonly_mcp")
    if not isinstance(names, list) or not names:
        return
    ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, "workspace") or ".")))
    dirs = [ws] + ([p.dir] if os.path.normcase(os.path.normpath(p.dir)) != os.path.normcase(ws) else [])
    servers = readonly_mcp_servers(dirs)
    agents = _enabled_agents(p)
    own = claude_own_mcp_entries(dirs) if "claude" in agents else {}
    good, bad = [], []
    for item in readonly_mcp_review(names, servers, p.editor_port):
        name = item["name"]
        if item["problem"]:
            where = " in %s" % ", ".join(item["files"]) if item["files"] else ""
            bad.append(("`%s`%s: %s, so the read-only roles get nothing from it (the hook refuses those calls)"
                        % (name, where, item["problem"]), "Fix or remove that entry, then run setup again; or run "
                        "setup with --readonly-mcp and only the names you want."))
            continue
        if not item["found"]:
            near = [s for s in servers if isinstance(name, str) and s.lower() == name.lower()]
            bad.append(("`%s` is in no MCP file of this project, so the read-only roles get nothing from it%s"
                        % (name, (". The files have `%s`: the name must match exactly, capitals too" % near[0])
                           if near else ""),
                        "Add the server to your agent's MCP file in the project folder (Claude Code: "
                        "`claude mcp add --scope project ...`), then run setup again."))
            continue
        readers = sorted(set(a for _rel, rs, _e in servers.get(name, []) for a in rs))
        takers, waiting = [], False
        for a in ("claude", "copilot", "gemini"):
            if a not in agents or a not in readers or readonly_mcp_name_problem(name, a):
                continue
            if a == "claude" and any(claude_skips_entry(e) for rel, rs, e in servers.get(name, [])
                                     if "claude" in rs):
                bad.append(("`%s` in .mcp.json has no \"type\", so Claude Code skips that entry and its read-only "
                            "roles get nothing from it" % name, "Add \"type\": \"http\" next to its \"url\" in "
                            ".mcp.json, then run setup again."))
                continue
            missing = readonly_mcp_missing_files(ws, a, name)
            for rel, plain in missing:
                # 6.2 / 10.52: "your own copy" when setup kept the owner's file (with X.agentkit-new beside it, or
                # recorded as modified/conflicting in manifest.json when AgentKit's output did not change again).
                if os.path.isfile(os.path.join(ws, *(rel + ".agentkit-new").split("/"))):
                    bad.append(("`%s`: %s's file for %s (%s) is your own copy and does not give it, so %s gets "
                                "nothing from it" % (name, plain, READONLY_MCP_AGENT_NAMES[a], rel, plain),
                                "Copy what changed from %s.agentkit-new into %s (setup writes that copy when it "
                                "keeps yours), then run setup again." % (rel, rel)))
                elif _manifest_kept_file(p, ws, rel):
                    bad.append(("`%s`: %s's file for %s (%s) is your own copy and does not give it, so %s gets "
                                "nothing from it" % (name, plain, READONLY_MCP_AGENT_NAMES[a], rel, plain),
                                "Add the server to %s yourself or run setup with --overwrite (setup keeps a backup "
                                "of yours), then run setup again." % rel))
                else:
                    waiting = True
                    bad.append(("`%s`: %s's file for %s (%s) does not give it yet, so %s gets nothing from it. "
                                "Setup writes it there, and it has not done so since the server was added or changed"
                                % (name, plain, READONLY_MCP_AGENT_NAMES[a], rel, plain),
                                "Run setup again (AgentKit/agentkit --yes). Its notes say what each role got; when "
                                "a role still gets nothing, they say why."))
            if len(missing) < len(READONLY_MCP_ROLE_NAMES):
                takers.append(READONLY_MCP_AGENT_NAMES[a])
            if a == "claude" and own.get(name):
                bad.append(("`%s`: Claude Code uses the `%s` from your own Claude Code settings (~/.claude.json), not "
                            "the one in .mcp.json, so the hook asks before each call the read-only roles make to it"
                            % (name, name), "If you do not need it there, run: claude mcp remove %s -s %s"
                            % (name, own[name][0][0])))
        good.append("`%s` (%s)" % (name, ", ".join(takers) if takers else
                                   "not given yet: see the warning below" if waiting else
                                   "no agent in this project can give it to them, so they get nothing"))
    if good:
        _check(checks, "read-only MCP", "info", "the code reviewer and the Kit Doctor may use these MCP servers to read "
                                               "(set with setup's --readonly-mcp): %s" % "; ".join(good))
    for detail, hint in bad:
        _check(checks, "read-only MCP", "warn", detail, hint)


_READONLY_EDITOR_MCP_AGENTS = (
    ("claude", "Claude Code", ".claude/agents/%s.md", "tools"),
    ("copilot", "GitHub Copilot", ".github/agents/%s.agent.md", "tools"),
    ("gemini", "Gemini CLI", ".gemini/agents/%s.md", "tools"),
    ("devin", "Devin", ".devin/agents/%s.md", "allowed-tools"),
    ("kiro", "Kiro", ".kiro/agents/%s.md", "tools"),
)


def _frontmatter_field_values(text, field):
    """Extract raw string tokens from a single YAML frontmatter key (inline CSV, inline list, or block list)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return []
    fm = []
    for line in lines[1:]:
        if line.strip() == "---":
            break
        fm.append(line)
    out = []
    in_list = False
    prefix = field + ":"
    for line in fm:
        s = line.strip()
        if in_list:
            if s.startswith("- "):
                out.append(s[2:].strip().strip("'\""))
                continue
            if line and not line[0].isspace():
                in_list = False
            else:
                continue
        if line.startswith(prefix):
            val = line[len(prefix):].strip()
            if not val:
                in_list = True
            elif val.startswith("[") and val.endswith("]"):
                for item in val[1:-1].split(","):
                    t = item.strip().strip("'\"")
                    if t:
                        out.append(t)
            else:
                for item in val.split(","):
                    t = item.strip().strip("'\"")
                    if t:
                        out.append(t)
    return out


def _doctor_readonly_editor_mcp(checks, p):
    """Report opt-in --readonly-editor-mcp status and verify allowlist role files match (silent when off)."""
    if not cfg_get(p.config, "readonly_editor_mcp"):
        return
    if p.editor_link == "none":
        _check(checks, "read-only editor MCP", "warn",
               "--readonly-editor-mcp is on, but this project has no editor link",
               "Enable a native or bridge editor link in setup, or turn it off with --no-readonly-editor-mcp.")
        return
    ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, "workspace") or ".")))
    agents = _enabled_agents(p)
    want_tool = "list_toolsets" if p.editor_link == "native" else "ue_status"
    bad_tool = "call_tool" if p.editor_link == "native" else "ue_run_python"
    takers, bad = [], []
    for aid, label, pat, field in _READONLY_EDITOR_MCP_AGENTS:
        if aid not in agents:
            continue
        ok_any = False
        for role, plain in READONLY_MCP_ROLE_NAMES:
            rel = pat % role
            full = os.path.join(ws, *rel.split("/"))
            if not os.path.isfile(full):
                continue
            try:
                text = read_text(full)
            except (OSError, IOError, ValueError):
                continue
            vals = _frontmatter_field_values(text, field)
            if any(v.endswith(bad_tool) for v in vals):
                bad.append(("%s's file for %s (%s) lists `%s` in `%s` (unsafe for a read-only role)"
                            % (plain, label, rel, bad_tool, field),
                            "Run setup again (AgentKit/agentkit --yes --overwrite) to restore the read-only tool list."))
            elif any(v.endswith(want_tool) for v in vals):
                ok_any = True
            else:
                bad.append(("%s's file for %s (%s) does not list `%s` yet" % (plain, label, rel, want_tool),
                            "Run setup again (AgentKit/agentkit --yes) or copy changes from %s.agentkit-new." % rel))
        if ok_any:
            takers.append(label)
    what = ("Epic's read-only discovery tools only (call_tool stays denied)" if p.editor_link == "native"
            else "AgentKitBridge's read-only tools")
    if takers:
        _check(checks, "read-only editor MCP", "info",
               "--readonly-editor-mcp is on (%s): granted on %s" % (what, ", ".join(takers)))
    else:
        _check(checks, "read-only editor MCP", "warn",
               "--readonly-editor-mcp is on (%s), but no enabled agent role file grants those tools yet" % what,
               "Run setup again (AgentKit/agentkit --yes) or use Claude Code, Copilot, Gemini CLI, Devin or Kiro.")
    for detail, hint in bad:
        _check(checks, "read-only editor MCP", "warn", detail, hint)


# Epic's own skills for Claude Code (the plugin "Unreal Engine Skills for Claude Code": skills unreal-mcp,
# create-toolset and unreal-skill, and a session-start note). Its text was written for Epic's own setup steps and
# differs from this project's rules in a few places; CLAUDE.md and ue-editor-link say which side wins.
EPIC_CLAUDE_PLUGIN = "unreal-engine-skills-for-claude-code"
EPIC_SKILLS_RULE = ("Where Epic's skills and this project's rules differ, the project's rules win (they know this "
                    "project's engine, version control and setup): a full build with the editor closed after a new or "
                    "changed UPROPERTY, UFUNCTION or UCLASS (not Live Coding); save all only via `uak save` (backs up "
                    "existing files first, never raw Save All); no .uproject or Saved/ ini edit to turn MCP on (setup "
                    "did that)")


def claude_config_dir():
    """The user's Claude Code folder (CLAUDE_CONFIG_DIR, else ~/.claude)."""
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def epic_claude_plugin(p):
    """Where Epic's Claude Code plugin can be seen for this project, as short texts ([] when nowhere): turned on in
    `enabledPlugins` of the project's or the user's Claude settings, a copy in a `.claude/plugins` folder of the
    project, or the user's list of installed plugins. Read-only; a plugin installed some other way is not seen.
    The user's own settings and plugin list count only when Claude Code is one of the project's agents (they are
    true for the computer, not for a project set up for Codex alone), and a plugin a settings file switches off
    (`enabledPlugins` false) is not counted from the installed list."""
    seen = []
    own = "claude" in _enabled_agents(p)
    off = False
    ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, "workspace") or ".")))
    folders = [ws] + ([p.dir] if os.path.normcase(os.path.normpath(p.dir)) != os.path.normcase(ws) else [])
    files = [(os.path.join(d, ".claude", name), ".claude/" + name) for d in folders
             for name in ("settings.json", "settings.local.json")]
    home = claude_config_dir()
    if own:
        files.append((os.path.join(home, "settings.json"), "your own Claude settings"))
    for full, label in files:
        data = load_json_or(full, None)
        enabled = data.get("enabledPlugins") if isinstance(data, dict) else None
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
                described = load_json_or(os.path.join(cur, "plugin.json"), None)
                hit = isinstance(described, dict) and described.get("name") == EPIC_CLAUDE_PLUGIN
            if hit:
                if ".claude/plugins" not in seen:
                    seen.append(".claude/plugins")
                break
    try:
        listed = own and not off and \
            EPIC_CLAUDE_PLUGIN in read_text(os.path.join(home, "plugins", "installed_plugins.json"))
    except (OSError, IOError, ValueError):
        listed = False
    if listed and "your own Claude settings" not in seen:
        seen.append("your installed Claude plugins")
    return seen


def epic_proxy_files(p):
    """The MCP client files (in the folder agents are opened in and in the project folder) that hold Epic's MCP proxy
    entry, as short names. The proxy's setup steps are written in Epic's Claude Code plugin, so the entry is a sign
    that Epic's instructions are in use here even when the plugin itself cannot be seen."""
    ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, "workspace") or ".")))
    folders = [ws] + ([p.dir] if os.path.normcase(os.path.normpath(p.dir)) != os.path.normcase(ws) else [])
    found = []
    for folder in folders:
        for _agent, rel, fmt, table in MCP_CLIENT_FILES:
            servers = mcp_file_servers(os.path.join(folder, *rel.split("/")), fmt, table)
            if servers and any(e["proxy"] for e in editor_mcp_entries(servers)) and rel not in found:
                found.append(rel)
    return found


def _doctor_epic_skills(checks, p):
    """Says the one-line rule when Epic's Claude Code plugin can be seen, or Epic's MCP proxy entry (its setup steps
    are part of that plugin): the agent then has, or may have, two sets of instructions."""
    seen = epic_claude_plugin(p)
    proxy = [] if seen else epic_proxy_files(p)
    if not seen and not proxy:
        return
    tail = ""
    if p.editor_link == "bridge":
        tail = (" Here `unreal-mcp` is AgentKitBridge with `ue_*` tools, not Epic's server: the tool names in Epic's "
                "`unreal-mcp` skill do not apply.")
    elif p.editor_link == "native" and project_vcs_files(p) == "local":
        tail = (" With AgentKit's files local, Unreal MCP is already on through Plugins/AgentKitMCP: nothing is added "
                "to the shared .uproject.")
    where = "AgentKit/rules/ue-editor-link.md (\"Next to Epic's own skills\")" if p.editor_link != "none" else \
        "AgentKit/rules/agent-safety.md (\"When another tool's instructions disagree with these rules\")"
    if seen:
        lead = ("Epic's Unreal skills for Claude Code are on (seen in %s), so Claude Code has two sets of "
                "instructions." % ", ".join(seen))
    else:
        lead = ("Epic's MCP proxy is set up here (its entry is in %s). Its setup steps come with Epic's Unreal skills "
                "for Claude Code: if those skills are installed too (uak sees them only in the Claude settings and "
                "plugin folders), Claude Code has two sets of instructions." % ", ".join(proxy))
    _check(checks, "Epic skills", "info", "%s %s.%s More: %s." % (lead, EPIC_SKILLS_RULE, tail, where))


# What keeps an agent's read-only roles (code reviewer, Kit Doctor) from an MCP server AgentKit did not write, such
# as Epic's proxy `unreal-mcp-proxy` (the same table as setup's adapters.readonly_mcp_wall; test_60.py compares
# them): "full" = a tool allowlist and hook lines that see every MCP call (Claude Code); "list" = the role's tool
# list names each tool it may use, so another server gives it nothing. Every other agent: nothing technical, only
# the rule text.
READONLY_MCP_WALLS = {"claude": "full", "copilot": "list", "gemini": "list", "antigravity": "list", "devin": "list",
                      "kiro": "list"}


def proxy_cover(agents, hooked):
    """(text, open): what keeps a read-only role from the editor's MCP server reached through Epic's proxy, for the
    enabled agents that read one MCP file. hooked: the agents whose hook lines are installed. open: at least one of
    them has neither a hook nor a tool list for it."""
    parts, none = [], []
    for agent in agents:
        wall = READONLY_MCP_WALLS.get(agent, "")
        if wall == "full":
            parts.append("the %sread-only roles' tool lists cover it under that name%s" % (
                "hooks and the " if agent in hooked else "", "" if agent in hooked else
                " (the hooks of %s are not installed)" % agent))
        elif wall == "list":
            parts.append("the read-only roles of %s get no tool of that server (their tool list names each tool)"
                         % agent)
        else:
            none.append(agent)
    if none:
        parts.append("AgentKit has no hook or tool list for %s that covers it: a read-only role (code reviewer, Kit "
                     "Doctor) may reach the editor through it there, and only the rule text holds it back"
                     % ", ".join(none))
    return "; ".join(parts), bool(none)


PROXY_OPEN_HINT = ("A limit of that agent, not a fault in your setup: nothing technical keeps its read-only roles from "
                   "changing the editor through this server. Claude Code has hooks and tool lists for it.")


def _doctor_further_editors(checks, rel, others):
    for e in others:
        _check(checks, "MCP config", "info", "%s also has `%s`%s, named like a further editor's MCP server: the "
                                             "hooks treat its tools as editor tools too"
               % (rel, e["name"], " (port %d)" % e["ports"][0] if e["ports"] else ""))


def _doctor_mcp_clients(checks, p):
    """What the enabled agents' own MCP config really connects to the editor, compared with project.json: the check
    above only asks the URL `uak` itself uses. Names a missing entry, another port, Epic's proxy (and, per agent,
    what keeps a read-only role from it), two connections to the editor in one file, and (see _doctor_claude_hooks)
    hook lines that do not cover a renamed server. With AgentKitBridge, Epic's proxy is the connection of Epic's own
    MCP server, which is not the project's editor link: it is named, never taken for the link."""
    agents = _enabled_agents(p)
    ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, "workspace") or ".")))
    link, port = p.editor_link, p.editor_port
    hooked = set(f.split(" ", 1)[0] for f in installed_hook_hosts(p)) if cfg_get(p.config, "hooks") is not False \
        else set()
    seen = set()
    for agent, rel, fmt, table in MCP_CLIENT_FILES:
        if agent not in agents or rel in seen:
            continue
        seen.add(rel)
        readers = [a for a, r, _f, _t in MCP_CLIENT_FILES if r == rel and a in agents]
        path = os.path.join(ws, *rel.split("/"))
        servers = mcp_file_servers(path, fmt, table)
        entries = editor_mcp_entries(servers, port if link != "none" else None) if servers else []
        direct = [e for e in entries if _server_key(e["name"]) == EDITOR_SERVER]
        proxies = [e for e in entries if e["proxy"]]
        first_proxy = proxies[0] if proxies else None
        same_port = [e for e in entries if e not in direct and e not in proxies and port in e["ports"]]
        others = [e for e in entries if e not in direct and e not in proxies and e not in same_port]
        if link == "none":
            if entries:
                # no link of the project's own, but this file gives its agents one: say what holds a read-only role
                cover, open_wall = proxy_cover(readers, hooked)
                _check(checks, "MCP config", "warn" if open_wall else "info",
                       "%s has %s for the editor's MCP server, although this project has no editor link (editor.link "
                       "is none in project.json): %s can reach the editor through it; %s"
                       % (rel, ", ".join("`%s`" % e["name"] for e in entries), ", ".join(readers), cover),
                       PROXY_OPEN_HINT if open_wall else None)
            continue
        # AgentKitBridge: Epic's proxy on another port is the connection of Epic's own server, not the editor link
        epic_own = [e for e in proxies if port not in e["ports"]] if link == "bridge" else []
        proxies = [e for e in proxies if e not in epic_own]
        for e in epic_own:
            cover, open_wall = proxy_cover(readers, hooked)
            _check(checks, "MCP config", "warn" if open_wall else "info",
                   "%s also has Epic's MCP proxy `%s`%s. It belongs to Epic's own MCP server, which is not this "
                   "project's editor link (that is AgentKitBridge, `%s`, port %d); %s"
                   % (rel, e["name"], " (port %d)" % e["ports"][0] if e["ports"] else "", EDITOR_SERVER, port, cover),
                   PROXY_OPEN_HINT if open_wall else None)
        if not direct + proxies + same_port:
            _check(checks, "MCP config", "warn",
                   "%s %s, so %s has no connection to the editor (project.json: %s)"
                   % (rel, "is missing or cannot be read" if servers is None else "has no entry for the editor",
                      agent, p.editor_url),
                   "Re-run AgentKit setup. With AgentKit's files local, setup leaves a file that is in version "
                   "control alone: then add the `%s` entry by hand." % EDITOR_SERVER)
            _doctor_further_editors(checks, rel, others)
            continue
        problems = 0
        live = [e for e in direct + proxies + same_port if not e["ports"] or port in e["ports"]]
        for e in direct + proxies + same_port:
            wrong = [x for x in e["ports"] if x != port]
            if e["ports"] and port not in e["ports"]:
                problems += 1
                works = [x for x in live if x["ports"]]
                _check(checks, "MCP config", "warn",
                       "%s: %s `%s` connects to port %d, but project.json says the editor serves on port %d: %s"
                       % (rel, "Epic's MCP proxy" if e["proxy"] else "the entry", e["name"], wrong[0], port,
                          "that entry does not reach the editor (%s still reaches it through `%s` in the same file)"
                          % (agent, works[0]["name"]) if works else
                          "%s talks to another port than `uak` and the editor's setting" % agent),
                       "Re-run AgentKit setup: it prints the fix (set AgentKit's port to %d, or change that entry)."
                       % wrong[0])
        # a proxy whose port is not written in the file: nobody can tell from the file that it reaches this editor
        # (Epic's default port is 8000), and setup keeps AgentKit's own entry next to it on purpose
        unknown = [e for e in proxies if not e["ports"]]
        if len(live) > 1 and direct and unknown and len(live) - len(unknown) == 1 and link == "native":
            problems += 1
            _check(checks, "MCP config", "warn",
                   "%s has `%s` (port %d) and Epic's MCP proxy %s, whose port is not written in the file: `%s` "
                   "reaches the editor, and the file does not say whether the proxy does"
                   % (rel, direct[0]["name"], port, ", ".join("`%s`" % e["name"] for e in unknown),
                      direct[0]["name"]),
                   "If the proxy connects to port %d too, delete the `%s` entry (Epic says to keep one Unreal "
                   "connection, not the proxy and a direct one). If it connects to another port or editor, keep "
                   "both. A setup re-run changes neither." % (port, direct[0]["name"]))
        elif len(live) > 1:
            problems += 1
            names = ", ".join("`%s`" % e["name"] for e in live)
            # a setup re-run takes AgentKit's own entry out only where setup counts the proxy as the one connection:
            # Epic's MCP as editor link and the file's first proxy entry on the editor's port
            rerun = link == "native" and first_proxy is not None and port in first_proxy["ports"]
            _check(checks, "MCP config", "warn",
                   "%s has %d connections to the same editor (%s): the agent sees every editor tool more than once%s"
                   % (rel, len(live), names,
                      "; Epic says to keep one, not the proxy and a direct one" if proxies else ""),
                   "Delete the proxy entry: this project's editor link is AgentKitBridge, and Epic's proxy is made "
                   "for Epic's own MCP server." if link == "bridge" and proxies else
                   "Re-run AgentKit setup (it takes its own `%s` entry out when Epic's proxy is there on the editor's "
                   "port), or delete one of them." % EDITOR_SERVER if proxies and direct and rerun else
                   "Delete one of them and keep the one you use (a setup re-run changes neither here)."
                   if proxies and direct else
                   "Delete all but one of them.")
        if not problems:
            status, hint = "ok", None
            if proxies:
                cover, open_wall = proxy_cover(readers, hooked)
                known = port in proxies[0]["ports"]
                detail = ("%s: %s reaches the editor through Epic's MCP proxy `%s`%s; %s"
                          % (rel, agent, proxies[0]["name"],
                             " (editor port %d)" % port if known else ", whose port is not written in the file: make "
                             "sure it connects to port %d, the port the editor is set to (project.json)" % port,
                             cover))
                if open_wall:
                    status, hint = "warn", PROXY_OPEN_HINT
                elif not known:
                    status, hint = "warn", ("If the proxy uses another port (Epic's default is 8000), re-run AgentKit "
                                            "setup and enter that port at 'Editor MCP port'.")
            else:
                first = (direct or same_port)[0]
                detail = "%s: %s reaches the editor through `%s`%s" % (
                    rel, agent, first["name"], " (port %d)" % port if port in first["ports"] else "")
            _check(checks, "MCP config", status, detail, hint)
        _doctor_further_editors(checks, rel, others)
        if os.path.normcase(ws) != os.path.normcase(os.path.normpath(p.dir)):
            below = mcp_file_servers(os.path.join(p.dir, *rel.split("/")), fmt, table)
            extra = editor_mcp_entries(below, port) if below else []
            if extra:
                _check(checks, "MCP config", "info",
                       "%s in the project folder also has %s: an agent started there gets it besides the entry in "
                       "the folder agents are opened in (%s)"
                       % (rel, ", ".join("`%s`" % e["name"] for e in extra), ws))
    if "antigravity" in agents:
        gpath = os.path.join(os.path.expanduser("~"), ".gemini", "config", "mcp_config.json")
        gservers = mcp_file_servers(gpath, "json", "mcpServers") if os.path.isfile(gpath) else None
        gentries = editor_mcp_entries(gservers, port if link != "none" else None) if gservers else []
        if gentries:
            _check(checks, "MCP config", "info",
                   "~/.gemini/config/mcp_config.json also has %s for the editor: Antigravity loads global MCP servers "
                   "in every project" % ", ".join("`%s`" % e["name"] for e in gentries))


# ---------------------------------------------------------------------------
# mcp-proxy: stdio (newline-delimited JSON-RPC) <-> Streamable HTTP
# ---------------------------------------------------------------------------

class McpProxy(object):
    def __init__(self, url, stdin=None, stdout=None, timeout=1800.0):
        self.client = McpClient(url, timeout=timeout, client_name="uak-mcp-proxy")
        self.client.initialized = True  # the stdio client drives the handshake
        self.stdin = stdin if stdin is not None else sys.stdin.buffer
        self.stdout = stdout if stdout is not None else sys.stdout
        self.lock = threading.Lock()
        self.reinit_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.init_params = None
        self.threads = []

    def emit(self, msg):
        line = json.dumps(msg, separators=(",", ":"))
        with self.lock:
            self.stdout.write(line + "\n")
            self.stdout.flush()

    def _error(self, rid, code, message):
        self.emit({"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}})

    def run(self):
        while True:
            raw = self.stdin.readline()
            if not raw:
                break
            line = raw.decode("utf-8", "replace").strip() if isinstance(raw, bytes) else raw.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                self._error(None, -32700, "Parse error")
                continue
            self.dispatch(msg)
        for t in self.threads:
            t.join(30)
        self.client.close()
        return EXIT_OK

    def dispatch(self, msg):
        if isinstance(msg, dict) and msg.get("method") == "initialize":
            with self.state_lock:
                self.init_params = msg.get("params")
            self.forward(msg, initialize=True)
            return
        if _request_ids(msg):
            t = threading.Thread(target=self.forward, args=(msg,))
            t.daemon = True
            t.start()
            self.threads = [x for x in self.threads if x.is_alive()] + [t]
        else:
            self.forward(msg)  # notifications and responses: in order, synchronously

    def _reinitialize(self, stale_session):
        with self.reinit_lock:
            with self.state_lock:
                cur = self.client.session_id
            if cur != stale_session:
                return True  # another request already started a new session
            return self._reinitialize_locked()

    def _reinitialize_locked(self):
        rid = "uak-proxy-reinit-%s" % uuid.uuid4().hex[:6]
        with self.state_lock:
            self.client.session_id = None
            self.client.protocol_version = None
            params = self.init_params or {}
        try:
            status, hdrs, msgs = self.client.post({"jsonrpc": "2.0", "id": rid, "method": "initialize",
                                                   "params": params}, expect_ids=[rid])
            resp = _find_response(msgs, rid)
            if resp is None or "error" in resp:
                return False
            with self.state_lock:
                self.client.session_id = hdrs.get("mcp-session-id") or None
                self.client.protocol_version = (resp.get("result") or {}).get("protocolVersion") or None
            self.client.post({"jsonrpc": "2.0", "method": "notifications/initialized"})
            sys.stderr.write("uak mcp-proxy: session expired; re-initialized\n")
            return True
        except McpError:
            return False

    def forward(self, msg, initialize=False, _retry=True):
        ids = _request_ids(msg)
        answered = set()

        def on_message(m):
            if _is_response(m):
                answered.add(m.get("id"))
            self.emit(m)

        def _do_post():
            with self.state_lock:
                if initialize:
                    self.client.session_id = None
                    self.client.protocol_version = None
                session_used_local = self.client.session_id
            status_local, hdrs_local, msgs_local = self.client.post(msg, on_message=on_message, expect_ids=ids)
            if initialize and 200 <= status_local < 300:
                new_ver = None
                for m in msgs_local:
                    if _is_response(m) and isinstance(m.get("result"), dict):
                        new_ver = m["result"].get("protocolVersion") or None
                with self.state_lock:
                    self.client.session_id = hdrs_local.get("mcp-session-id") or None
                    if new_ver is not None:
                        self.client.protocol_version = new_ver
            return session_used_local, status_local, hdrs_local, msgs_local

        try:
            if initialize:
                with self.reinit_lock:
                    session_used, status, hdrs, msgs = _do_post()
            else:
                session_used, status, hdrs, msgs = _do_post()
        except McpUnreachable as e:
            for rid in ids:
                self._error(rid, -32000, "unreal-mcp: %s. Is the Unreal Editor running with its MCP server "
                                         "enabled?" % e.message)
            return
        except McpError as e:
            for rid in ids:
                if rid not in answered:
                    self._error(rid, -32001, "unreal-mcp: %s" % e.message)
            return
        if status >= 300:
            with self.state_lock:
                has_init = self.init_params is not None
            if (status == 404 and session_used and not initialize and _retry
                    and has_init and self._reinitialize(session_used)):
                return self.forward(msg, _retry=False)
            for m in msgs:
                if _is_response(m):
                    answered.add(m.get("id"))
                self.emit(m)
        for rid in ids:
            if rid not in answered:
                self._error(rid, -32002, "unreal-mcp: HTTP %d without a JSON-RPC response" % status)


def cmd_mcp_proxy(ctx, a):
    url = a.url
    if not url:
        try:
            url = ctx.project().editor_url
        except UakError:
            raise UakError("give the MCP URL, e.g. uak mcp-proxy http://127.0.0.1:8000/mcp", EXIT_USAGE)
    sys.stderr.write("uak mcp-proxy: stdio <-> %s\n" % url)
    sys.stderr.flush()
    if OUT.dry_run:
        return EXIT_OK
    return McpProxy(url).run()


