# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

class Context(object):
    def __init__(self, args):
        self.args = args
        self._project = None
        self._engine = None

    def project(self):
        if self._project is None:
            d = locate_project_dir()
            if not d or not os.path.isdir(d):
                raise UakError("could not find the Unreal project", EXIT_ENV,
                               hint="uak.py must live in <Project>/AgentKit/tools/, or set UAK_PROJECT_DIR.")
            self._project = Project(d)
            if not self._project.descriptor_path:
                raise UakError("no .uproject or .uplugin found in %s" % d, EXIT_ENV)
        return self._project

    def engine(self):
        if self._engine is None:
            self._engine = resolve_engine(self.project())
        return self._engine


def _require_game(project, what):
    if project.kind == "plugin" or not project.uproject:
        raise UakError("`uak %s` needs a game project (.uproject); this is a plugin repository" % what, EXIT_USAGE,
                       hint="Open the plugin inside a host project, or use `uak build` / `uak package` (BuildPlugin).")


def cmd_info(ctx, a):
    p = ctx.project()
    data = {
        "uak_version": UAK_VERSION,
        "host_platform": host_platform(),
        "project": {"name": p.name, "kind": p.kind, "dir": p.dir, "descriptor": p.descriptor_path,
                    "engine_association": p.association, "cpp": p.is_cpp,
                    "config_error": p.config_error},
        "targets": target_table(p),
        "targets_found": [{"name": t["name"], "type": t["type"]} for t in p.targets()],
        "editor": {"link": p.editor_link, "port": p.editor_port, "url": p.editor_url},
        "game": {"mode": cfg_get(p.config, "game.mode") or "", "net_topology": cfg_get(p.config, "net.topology") or ""},
        "python": {"running": sys.executable, "configured": p.machine.get("python", "")},
    }
    try:
        e = ctx.engine()
        data["engine"] = {"root": e.root, "version": e.version, "label": e.label, "kind": e.kind,
                          "build_name": e.build_name, "source": e.source,
                          "editor": e.editor(), "editor_cmd": e.editor(cmd=True),
                          "build": e.build_script(), "uat": e.uat_script(),
                          "editor_exists": e.has_editor()}
    except UakError as err:
        data["engine"] = {"error": err.message, "hint": err.hint}
    st = editor_state(p) if p.uproject else EditorState(False)
    data["editor"]["running"] = st.running
    data["editor"]["pids"] = st.pids
    found = shown_crashes(new_crashes(p, ensure_crash_baseline(p))) if p.uproject else []
    data["crashes"] = {"new": [{k: v for k, v in c.items() if k != "mtime"} for c in found],
                       "total": len(crash_dirs(p)) if p.uproject else 0}
    session = load_session(p)
    data["session"] = {"started": session.get("started"), "task_started": session.get("task_started"),
                       "task_name": session.get("task_name"), "task_cl": session.get("task_cl")}
    if a.json:
        OUT.result(data)
        return EXIT_OK
    eng = data["engine"]
    rows = [
        ("Project", "%s (%s)  %s" % (p.name, p.kind, p.descriptor_path)),
        ("Engine", ("UE %s (%s)  %s" % (eng["version"] or "?", eng["build_name"], eng["root"]))
         if "root" in eng else "NOT FOUND: %s" % eng.get("error")),
    ]
    if "root" in eng:
        rows += [("Editor", eng["editor"]), ("Editor-Cmd", eng["editor_cmd"]),
                 ("Build", eng["build"]), ("RunUAT", eng["uat"])]
    rows += [
        ("Targets", "  ".join("%s=%s" % (k, v or "-") for k, v in sorted(data["targets"].items()))),
        ("Editor link", "%s  %s  (editor running: %s)" % (p.editor_link, p.editor_url,
                                                           "yes" if st.running else "no")),
        ("Game", "mode=%s topology=%s" % (data["game"]["mode"] or "-", data["game"]["net_topology"] or "-")),
        ("Python", sys.executable),
    ]
    if p.config_error:
        rows.append(("Warning", p.config_error))
    for line in crash_lines(found):
        rows.append(("Crash", line))
    for k, v in rows:
        OUT.text("%-12s %s" % (k, v))
    return EXIT_OK


_FILE_ATTRIBUTE_REPARSE_POINT = 0x400  # symlinks and junctions on Windows


def _is_link(st):
    """A symlink, or on Windows any reparse point: also a junction, which Python before 3.8 reports as a folder."""
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT)


def _remove(func, path, unlock):
    try:
        func(path)
        return True
    except OSError:
        if not unlock:
            return False
    try:
        os.chmod(path, stat.S_IWRITE)  # Windows: clear the read-only attribute
        func(path)
        return True
    except OSError:
        return False


def remove_tree(path):
    """Delete a folder uak created, as far as possible, ignoring errors. Unlike shutil.rmtree(ignore_errors=True)
    it removes read-only files on Windows (BuildPlugin copies the plugin's files, read-only in a Perforce workspace,
    into its host project and leaves them there when the build fails), takes paths longer than MAX_PATH, and never
    descends into a symlink or junction: it removes the link itself, so what the link points at is untouched."""
    if IS_WINDOWS:
        path = os.path.abspath(path)
        if not path.startswith("\\\\?\\"):
            path = ("\\\\?\\UNC\\" + path[2:]) if path.startswith("\\\\") else ("\\\\?\\" + path)
    _remove_tree(path)


def _remove_tree(path):
    try:
        st = os.lstat(path)
    except OSError:
        return
    if stat.S_ISDIR(st.st_mode) and not _is_link(st):
        try:
            names = os.listdir(path)
        except OSError:
            names = []
        for name in names:
            _remove_tree(os.path.join(path, name))
        _remove(os.rmdir, path, IS_WINDOWS)
    elif not _remove(os.remove, path, IS_WINDOWS and not _is_link(st)):
        _remove(os.rmdir, path, False)  # a junction or directory symlink on Windows: removes the link only


def _plugin_build(ctx, a, package_dir, label):
    p = ctx.project()
    e = ctx.engine()
    plat = a.platform or host_platform()
    cmd = e.uat_tool() + ["BuildPlugin", "-Plugin=" + p.descriptor_path, "-Package=" + package_dir,
                          "-TargetPlatforms=" + plat, "-unattended", "-utf8output"]
    e.require(e.uat_script(), "RunUAT")
    OUT.info("%s plugin %s with BuildPlugin -> %s" % (label, p.name, package_dir))
    rc = run_foreground(cmd, cwd=p.dir)
    if rc != 0:
        OUT.error("BuildPlugin failed (exit code %s)" % rc)
        if getattr(a, "json", False):
            OUT.result({"ok": False, "kind": "plugin", "plugin": p.name, "platform": plat,
                        "package_dir": package_dir, "dry_run": OUT.dry_run, "exit_code": EXIT_FAIL,
                        "tool_exit_code": rc})
        return EXIT_FAIL
    if getattr(a, "json", False):
        OUT.result({"ok": True, "kind": "plugin", "plugin": p.name, "platform": plat,
                    "package_dir": package_dir, "dry_run": OUT.dry_run, "exit_code": EXIT_OK})
    return EXIT_OK


def _try_live_coding(ctx, a, st):
    p = ctx.project()
    who = (" (pid %s)" % ", ".join(str(x) for x in st.pids)) if st.pids else ""
    OUT.info("The editor is running for this project%s." % who)
    if not st.certain:
        OUT.info("(Could not read editor command lines; it may be another project. Use --force if so.)")
    if p.editor_link in ("native", "bridge"):
        OUT.info("Trying Live Coding through the editor link (%s) ..." % p.editor_link)
        if OUT.dry_run:
            announce_mcp(p.editor_url, "tools/call",
                         "ue_live_coding_compile" if p.editor_link == "bridge"
                         else "call_tool LiveCodingToolset.LiveCodingToolset.CompileLiveCoding")
            if getattr(a, "json", False):
                OUT.result({"ok": True, "mode": "live_coding", "editor_link": p.editor_link,
                            "dry_run": True, "exit_code": EXIT_OK})
            return EXIT_OK
        client = McpClient(p.editor_url, timeout=900)
        try:
            spec = resolve_editor_tool(client, "live_coding")
            if spec is None:
                OUT.warn("the editor link exposes no Live Coding tool. " + NO_NATIVE_TOOL_HINT["live_coding"])
            else:
                asynchronous = spec["tool"] == "ue_live_coding_compile"
                marker = live_coding_marker(client) if asynchronous else (None, 0)
                res = invoke_editor_tool(client, spec, {}, timeout=900)
                ok, text = live_coding_outcome(res)
                if ok is None and asynchronous:
                    OUT.info("Live Coding compile requested; waiting for LogLiveCoding results ...")
                    ok, text = wait_live_coding_log(client, 900, marker)
                if text and not getattr(a, "json", False):
                    OUT.text(text)
                if ok is None:
                    OUT.warn("could not determine the Live Coding result; check `uak logs --errors`")
                    if getattr(a, "json", False):
                        OUT.result({"ok": False, "mode": "live_coding", "output": text, "exit_code": EXIT_FAIL,
                                    "error": "could not determine the Live Coding result"})
                    return EXIT_FAIL
                OUT.info("Note: Live Coding cannot apply header/reflection changes (new UPROPERTY/UFUNCTION/"
                         "UCLASS); close the editor (`uak editor close`) and run a full build for those.")
                if not ok:
                    OUT.error("Live Coding compile failed (see the Live Coding console or `uak logs --errors`)")
                    if getattr(a, "json", False):
                        OUT.result({"ok": False, "mode": "live_coding", "output": text, "exit_code": EXIT_FAIL})
                    return EXIT_FAIL
                OUT.info("Live Coding compile succeeded.")
                if getattr(a, "json", False):
                    OUT.result({"ok": True, "mode": "live_coding", "output": text, "exit_code": EXIT_OK})
                return EXIT_OK
        except McpUnreachable as e:
            OUT.warn(e.message)
            if e.hint or p.editor_link == "native":
                OUT.info(e.hint or mcp_unreachable_hint(p))
        except McpTimeout as e:
            OUT.warn(e.message)
        except McpError as e:
            OUT.warn("Live Coding call failed: %s" % e.message)
        finally:
            client.close()
    OUT.error("refusing a full editor build while the editor is running (its DLLs are loaded and Live "
              "Coding owns the build).")
    OUT.info("Options: press Ctrl+Alt+F11 in the editor for Live Coding; close the editor (`uak editor close`, "
             "which checks for unsaved work first) and re-run `uak build`; or pass --force to build anyway.")
    if getattr(a, "json", False):
        OUT.result({"ok": False, "mode": "live_coding", "exit_code": EXIT_USAGE,
                    "error": "refusing a full editor build while the editor is running"})
    return EXIT_USAGE


def cmd_build(ctx, a):
    p = ctx.project()
    if p.kind == "plugin":
        # BuildPlugin empties its -Package folder first: build into a new folder only this user can reach (a
        # fixed name in a shared temp folder can be planted as a link to someone's files), then remove it
        if OUT.dry_run:
            return _plugin_build(ctx, a, os.path.join(tempfile.gettempdir(), "uak-bp-XXXXXXXX"), "Building")
        out = tempfile.mkdtemp(prefix="uak-bp-")
        try:
            return _plugin_build(ctx, a, out, "Building")
        finally:
            remove_tree(out)
    e = ctx.engine()
    plat = a.platform or host_platform()
    config = a.config or "Development"
    ttype, tname = resolve_target(p, a.target)
    if tname is None:
        plugins = code_plugins(p)
        if not plugins or ttype != "editor":
            OUT.info("Blueprint-only project (no Source/*.Target.cs): nothing to compile.")
            if a.json:
                OUT.result({"ok": True, "skipped": True, "reason": "Blueprint-only project", "exit_code": EXIT_OK})
            return EXIT_OK
        # the editor target of the engine itself, built for this project: that compiles the project's code plugins
        tname = "UnrealEditor" if e.major >= 5 else "UE4Editor"
        OUT.info("Blueprint-only project with code plugin(s) %s: building %s for the project so they compile."
                 % (", ".join(plugins), tname))
    if ttype == "editor":
        st = editor_state(p)
        if st.running:
            if not a.force:
                return _try_live_coding(ctx, a, st)
            OUT.warn("--force: building %s although the editor is running" % tname)
    if ttype in ("server", "client") and not e.can_build(ttype.capitalize()):
        OUT.warn("launcher (installed) engines usually cannot build %s targets; a source-built engine is required"
                 % ttype.capitalize())
    e.require(e.build_script(), "Build script")
    base = e.build_tool() + [tname, plat, config, "-Project=" + p.uproject, "-WaitMutex", "-FromMsBuild"]
    cmds = ([base + ["-Clean"]] if a.clean else []) + [base]
    if a.background:
        jid = start_job(p, "build", cmds, p.dir)
        if a.json:
            OUT.result({"ok": True, "background": True, "job_id": jid, "target": tname, "platform": plat,
                        "config": config, "dry_run": OUT.dry_run, "exit_code": EXIT_OK})
        return EXIT_OK
    for cmd in cmds:
        rc = run_foreground(cmd, cwd=p.dir)
        if rc != 0:
            OUT.error("build of %s failed (exit code %s)" % (tname, rc))
            if a.json:
                OUT.result({"ok": False, "target": tname, "platform": plat, "config": config,
                            "dry_run": OUT.dry_run, "exit_code": EXIT_FAIL, "tool_exit_code": rc})
            return EXIT_FAIL
    if not OUT.dry_run:
        OUT.info("Build of %s %s %s succeeded." % (tname, plat, config))
    if a.json:
        OUT.result({"ok": True, "target": tname, "platform": plat, "config": config,
                    "dry_run": OUT.dry_run, "exit_code": EXIT_OK})
    return EXIT_OK


_PLUGIN_WALK_SKIP = frozenset(("binaries", "intermediate", "saved", "content", "deriveddatacache", ".git", "node_modules"))


def _iter_plugin_build_cs(project):
    """Yield (plugin_name, module_name, build_cs_path) for every *.Build.cs under Plugins/**/Source/<Module>/."""
    proot = os.path.join(project.dir, "Plugins")
    if not os.path.isdir(proot):
        return
    for cur, dirs, files in os.walk(proot):
        dirs[:] = sorted(d for d in dirs if d.lower() not in _PLUGIN_WALK_SKIP)
        parent = os.path.dirname(cur)
        if os.path.basename(parent).lower() != "source":
            continue
        plugin_dir = os.path.dirname(parent)
        if os.path.normcase(os.path.abspath(plugin_dir)) == os.path.normcase(os.path.abspath(proot)):
            continue
        plugin_name = os.path.basename(plugin_dir)
        for fn in sorted(files):
            if fn.endswith(".Build.cs"):
                yield plugin_name, fn[:-len(".Build.cs")], os.path.join(cur, fn)


def code_plugins(project):
    """Names of project plugins that have C++ modules (including nested Plugins/<Cat>/<Plugin>/Source/<Mod>/*.Build.cs)."""
    out = []
    for plugin_name, _mod, _path in _iter_plugin_build_cs(project):
        if plugin_name and plugin_name not in out:
            out.append(plugin_name)
    return out


def cmd_gen_project_files(ctx, a):
    p = ctx.project()
    _require_game(p, "gen-project-files")
    e = ctx.engine()
    e.require(e.build_script(), "Build script")
    cmd = e.build_tool() + ["-projectfiles", "-project=" + p.uproject, "-game", "-progress"]
    cmd.append("-rocket" if e.installed else "-engine")
    rc = run_foreground(cmd, cwd=p.dir)
    code = EXIT_OK if rc == 0 else EXIT_FAIL
    if a.json:
        OUT.result({"ok": code == EXIT_OK, "dry_run": OUT.dry_run, "command": cmd, "exit_code": code,
                    "tool_exit_code": rc})
    return code


def find_windows_clang():
    """clang-cl.exe in the places UBT searches on Windows (MicrosoftPlatformSDK.FindToolChainInstallations):
    %ProgramFiles%/LLVM, %LLVM_PATH%, and the LLVM component of Visual Studio installs. AutoSDK and custom
    Visual Studio locations are not searched; missing one only means clangdb falls back to MSVC."""
    roots = [os.path.join(os.environ.get("ProgramFiles") or r"C:\Program Files", "LLVM")]
    if os.environ.get("LLVM_PATH"):
        roots.append(os.environ["LLVM_PATH"])
    for pf in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        for vs in sorted(glob_in(os.path.join(pf, "Microsoft Visual Studio"), "*", "*")) if pf else []:
            roots += [os.path.join(vs, "VC", "Tools", "Llvm", "x64"), os.path.join(vs, "VC", "Tools", "Llvm")]
    for root in roots:
        exe = os.path.join(root, "bin", "clang-cl.exe")
        if os.path.isfile(exe):
            return exe
    return None


def installed_vs_majors():
    """Major versions (16 = 2019, 17 = 2022, 18 = 2026) of Visual Studio installs that have the C++ x64
    toolset, from vswhere; None when vswhere is unavailable (then the caller assumes the engine's default)."""
    pf86 = os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"
    vswhere = os.path.join(pf86, "Microsoft Visual Studio", "Installer", "vswhere.exe")
    if not os.path.isfile(vswhere):
        return None
    rc, out = capture([vswhere, "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                       "-property", "installationVersion"])
    if rc != 0:
        return None
    majors = set()
    for line in out.splitlines():
        m = re.match(r"\s*(\d+)\.", line)
        if m:
            majors.add(int(m.group(1)))
    return majors


def msvc_compiler_value(engine, vs_majors=None):
    """The WindowsCompiler enum value (UEBuildWindows.cs, parsed from -Compiler=) that selects MSVC on this
    engine. 5.8: VisualStudio2026, which also accepts VS2022 toolsets. 5.4-5.7: VisualStudio2022 (VS2019 was
    removed). 5.0-5.3 and UE4 still accept VisualStudio2019, so `vs_majors` (installed_vs_majors) picks the one
    that is installed; UE4 only knows VisualStudio2022 from 4.27."""
    have = vs_majors or set()
    ver = (engine.major, engine.minor)
    if ver >= (5, 8):
        return "VisualStudio2026"
    if ver >= (5, 4):
        return "VisualStudio2022"
    if engine.major >= 5:
        return "VisualStudio2019" if 16 in have and 17 not in have else "VisualStudio2022"
    return "VisualStudio2022" if ver >= (4, 27) and 17 in have and 16 not in have else "VisualStudio2019"


def clangdb_compiler_args(engine, plat, requested=None, clang=None, windows=None, vs_majors=None):
    """Extra UBT arguments that pick the compiler for -mode=GenerateClangDatabase.

    GenerateClangDatabase appends -Compiler=Clang unless the command line already has -Compiler= (UE5, and
    UE4 since at least 4.25), so on Windows without LLVM UBT stops with "Clang ... must be installed". We then
    ask for MSVC instead (the entries carry cl.exe flags, which clangd reads in clang-cl mode). `requested` is
    --compiler: auto (default), clang, msvc, or any UBT WindowsCompiler value passed through verbatim."""
    windows = IS_WINDOWS if windows is None else windows
    requested = (requested or "auto").strip()
    low = requested.lower()
    if low == "clang":
        return ["-Compiler=Clang"]
    if low == "msvc":
        return ["-Compiler=" + msvc_compiler_value(engine, vs_majors)]
    if low != "auto":
        if not re.match(r"^[A-Za-z][A-Za-z0-9_]*$", requested):
            raise UakError("--compiler %r is not a UBT compiler name" % requested, EXIT_USAGE,
                           "Use auto, clang, msvc, or a WindowsCompiler value such as VisualStudio2022.")
        return ["-Compiler=" + requested]
    if not windows or str(plat).lower() != "win64" or clang:
        return []  # Mac/Linux use clang natively; LLVM present: keep UBT's Clang default
    return ["-Compiler=" + msvc_compiler_value(engine, vs_majors)]


def cmd_clangdb(ctx, a):
    p = ctx.project()
    _require_game(p, "clangdb")
    e = ctx.engine()
    ttype, tname = resolve_target(p, a.target)
    if tname is None:
        raise UakError("Blueprint-only project: there is no C++ to index", EXIT_USAGE)
    e.require(e.build_script(), "Build script")
    plat = a.platform or host_platform()
    mode = (a.compiler or "auto").strip().lower()
    win64 = IS_WINDOWS and str(plat).lower() == "win64"
    clang = find_windows_clang() if (win64 and mode == "auto") else None
    vs_majors = installed_vs_majors() if (win64 and mode in ("auto", "msvc") and not clang) else None
    compiler = clangdb_compiler_args(e, plat, a.compiler, clang, IS_WINDOWS, vs_majors)
    if mode == "auto" and compiler:
        OUT.info("No clang-cl found (LLVM): generating with MSVC (%s); entries use cl.exe flags. "
                 "Use --compiler clang to force Clang." % compiler[0])
    cmd = e.build_tool() + ["-mode=GenerateClangDatabase", "-project=" + p.uproject, tname, plat,
                            a.config or "Development", "-OutputDir=" + p.dir] + compiler
    started = time.time()
    rc = run_foreground(cmd, cwd=p.dir)
    if rc != 0:
        hint = "Read the UBT error above; `doctor` checks the toolchain and engine path."
        if win64:
            hint = ("If UBT says Clang must be installed or is too old, re-run with --compiler msvc; if it cannot "
                    "find that Visual Studio version, name the installed one (e.g. --compiler VisualStudio2022) "
                    "and run `doctor`.")
        raise UakError("UBT GenerateClangDatabase failed (exit code %s)" % rc, EXIT_FAIL, hint)
    out = os.path.join(p.dir, "compile_commands.json")
    if not OUT.dry_run:
        engine_copy = os.path.join(e.root, "compile_commands.json")
        if (not os.path.isfile(out) or os.path.getmtime(out) < started) and os.path.isfile(engine_copy) \
                and os.path.getmtime(engine_copy) >= started:
            shutil.copyfile(engine_copy, out)  # older UBT ignores -OutputDir
        OUT.info("Wrote %s" % out)
    if a.json:
        OUT.result({"ok": True, "dry_run": OUT.dry_run, "target": tname, "platform": plat,
                    "config": a.config or "Development", "output": out, "exit_code": EXIT_OK})
    return EXIT_OK


# Headless editor runs get their own Saved/ folder: FPaths::ProjectUserDir() honours -UserDir=, which moves Saved/
# (Config/<Platform>Editor/*.ini, Logs, Autosaves, Automation) and the runtime Intermediate/ caches of that run (the
# same thing Epic's Gauntlet does for editor automation). The engine-agnostic EditorLayout/EditorSettings/
# EditorKeyBindings inis live under the user's UnrealEngine/<version>/Saved/Config instead, so they get per-file
# overrides (-<Name>INI=). --shared-saved opts out of all of it.
TEST_USERDIR_ISOLATION = True
ENGINE_AGNOSTIC_INIS = ("EditorLayout", "EditorSettings", "EditorKeyBindings")


def _isolated_userdir(project):
    return os.path.join(project.local_dir, "headless")


def _isolation_args(project):
    userdir = _isolated_userdir(project)
    args = ["-UserDir=" + userdir]
    for name in ENGINE_AGNOSTIC_INIS:
        args.append("-%sINI=%s" % (name, os.path.join(userdir, "Saved", "Config", "EngineAgnostic", name + ".ini")))
    return args


def _report_flag(engine):
    """UE 5 names the automation report folder -ReportExportPath=; UE 4 only knows -ReportOutputPath=."""
    return "-ReportOutputPath=" if getattr(engine, "major", 5) == 4 else "-ReportExportPath="


def cmd_test(ctx, a):
    p = ctx.project()
    _require_game(p, "test")
    if getattr(a, "last", False):
        return _test_last(p, a)
    if getattr(a, "fresh", False):
        raise UakError("--fresh goes with --last", EXIT_USAGE)
    _TEST_MARK.clear()
    try:
        return _cmd_test_run(ctx, a, p)
    except UakError as exc:
        _test_run_broke(p, "%s (exit code %s)" % (exc.message, exc.code), exc.code)
        raise
    except KeyboardInterrupt:
        _test_run_broke(p, "the run was interrupted", EXIT_INTERRUPTED)
        raise


def _cmd_test_run(ctx, a, p):
    st = editor_state(p)
    if st.running and not a.headless and not OUT.dry_run:
        who = " (pid %s)" % ", ".join(str(x) for x in st.pids) if st.pids else ""
        if not st.certain:
            who = " (pid %s, project not identified: refusing to be safe)" % ", ".join(str(x) for x in st.pids)
        if p.editor_link == "bridge":
            return _test_in_editor(ctx, a, p, st)
        if p.editor_link == "native":
            return _test_in_editor_native(ctx, a, p, st)
        raise UakError("the editor has this project open%s, so uak does not start a headless editor beside it (a "
                       "second instance loads the same packages and rewrites the user's Saved/Config on exit)" % who,
                       EXIT_USAGE,
                       hint="Run the tests in the open editor (Session Frontend > Automation, or the console: "
                            "Automation RunTests <filter>), close the editor (`uak editor close`, or ask the human "
                            "if anything is unsaved), or pass --headless to run a second, isolated editor instance "
                            "anyway.")
    pending = None if a.force else live_coding_pending(p)
    if pending:
        live = {"bridge": "run the tests in the open editor with the MCP tool ue_run_tests (unreal-mcp), or ",
                "native": "run the tests in the open editor through the AutomationTest toolset (unreal-mcp), or "}
        raise UakError("Live Coding compiled changes that the module DLLs on disk lack (%s); a headless run loads "
                       "those DLLs, so it would test the old code" % pending, EXIT_USAGE,
                       hint="To test the current code, %sclose the editor (`uak editor close`, or ask the human if "
                            "unsaved) and run `uak build` (a full build), then `uak test`. --force runs the old "
                            "binaries anyway."
                            % live.get(p.editor_link, ""))
    filt = (a.filter or "").strip() or ("Project.+%s." % p.name)
    mark_test_started(p, filt, "headless")      # from here on the kept result is this run's, however it ends
    e = ctx.engine()
    editor_cmd = e.require(e.editor(cmd=True), "Editor (Cmd) binary")
    # 7.1: a folder of its own for every run (two runs in one second used to share one, and the second run then
    # read the first run's report: a wrong "all passed")
    report_dir = _new_run_dir(os.path.join(p.local_dir, "test-reports"), make=not OUT.dry_run)
    log_path = os.path.join(report_dir, "test.log")
    cmd = [editor_cmd, p.uproject, "-ExecCmds=Automation RunTests %s;Quit" % filt, "-unattended", "-nopause",
           "-nullrhi", "-nosplash", "-nosound", "-log", _report_flag(e) + report_dir]
    isolated = TEST_USERDIR_ISOLATION and not getattr(a, "shared_saved", False)
    if isolated:
        if not OUT.dry_run:
            ensure_dir(_isolated_userdir(p))
        cmd.extend(_isolation_args(p))
    timeout = a.timeout or 3600
    OUT.info("Running automation tests '%s' headless (timeout %ds%s)"
             % (filt, timeout, "; Saved/ isolated in %s" % _isolated_userdir(p) if isolated else ""))
    rc, timed_out = run_logged(cmd, log_path, cwd=p.dir, echo=_test_echo, timeout=timeout)
    if OUT.dry_run:
        if a.json:
            OUT.result({"ok": True, "dry_run": True, "mode": "headless", "filter": filt,
                        "report_dir": report_dir, "log": log_path, "command": cmd, "exit_code": EXIT_OK})
        return EXIT_OK
    result = {"filter": filt, "report_dir": report_dir, "log": log_path, "editor_exit_code": rc,
              "timed_out": timed_out}
    if isolated:
        result["editor_log"] = os.path.join(_isolated_userdir(p), "Saved", "Logs", p.name + ".log")
    index = os.path.join(report_dir, "index.json")
    summary = None
    if os.path.isfile(index):
        try:
            summary = parse_automation_report(index)
        except (ValueError, OSError, IOError) as err:
            OUT.warn("could not parse %s: %s" % (index, err))
    if summary:
        result.update(summary)
    if timed_out:
        code = EXIT_TIMEOUT
        reason = "timed out after %ds" % timeout
    elif summary is None:
        code = EXIT_FAIL
        reason = "no report written (no tests matched '%s', or the editor failed to start; see the log)" % filt
    elif summary["failed"] > 0:
        code = EXIT_FAIL
        reason = "%d test(s) failed" % summary["failed"]
    elif summary["in_process"] > 0 or summary["not_run"] > 0:
        # 9.9: a test the report leaves "in process" is where the editor ended; "not run" ones never started.
        # Neither is a pass (this used to read "all tests passed" when the editor still exited with 0)
        code = EXIT_FAIL
        reason = ("%d test(s) did not finish and %d did not run (the editor ended before the run was over; see "
                  "the log)" % (summary["in_process"], summary["not_run"]))
    elif summary["total"] == 0:
        code = EXIT_FAIL
        reason = "no tests matched '%s'" % filt
        if "Functional Tests" not in filt and not os.path.isdir(os.path.join(p.dir, "Source")):
            reason += ('; Blueprint functional tests are named "Project.Functional Tests.<map path>.<actor>", so try '
                       'uak test "Project.Functional Tests"')
    elif rc != 0:
        code = EXIT_FAIL
        reason = "tests passed but the editor exited with code %s (see the log)" % rc
    else:
        code = EXIT_OK
        reason = "all tests passed"
    result["ok"] = code == EXIT_OK
    result["exit_code"] = code
    result["reason"] = reason
    result["result_file"] = keep_test_result(p, result, "headless")
    _prune_test_reports(p)
    if summary:
        note_result(p, "test", passed=summary["succeeded"], failed=summary["failed"], ok=code == EXIT_OK,
                    names=[_plain(t.get("name"), 80) for t in summary["failures"][:6]])
    else:
        note_result(p, "test", ok=code == EXIT_OK)
    if a.json:
        OUT.result(result)
        return code
    if summary:
        OUT.text("Automation: %d passed (%d with warnings), %d failed, %d not run, %d skipped  [%d tests]"
                 % (summary["succeeded"], summary["succeeded_with_warnings"], summary["failed"],
                    summary["not_run"], summary["skipped"], summary["total"]))
        for t in summary["failures"]:
            OUT.text("FAIL  %s  (%s)" % (t["name"], t["path"]))
            for msg in t["errors"][:20]:
                OUT.text("      error: %s" % msg)
    OUT.text("%s: %s" % ("OK" if code == EXIT_OK else "FAILED", reason))
    OUT.text("Report: %s\nLog:    %s" % (report_dir, log_path))
    if result.get("result_file"):
        OUT.text("Result file (every test, pass or fail; `uak test --last` prints it): %s" % result["result_file"])
    if result.get("editor_log"):
        OUT.text("Editor log (isolated Saved/): %s  (`uak logs` reads it when it is the newest)" % result["editor_log"])
    return code


_TEST_DONE_RX = _rx(r"Test Completed\. Result=\{(\w+)\}\s*Name=\{(.*?)\}\s*Path=\{(.*?)\}")
_TEST_QUEUE_EMPTY = "Automation Test Queue Empty"
_TEST_NO_MATCH = "No automation tests matched"


def _test_in_editor(ctx, a, p, st):
    """Run the filter in the open editor through the bridge (ue_run_tests), then poll ue_log_tail for the results.
    A 4.3 bridge returns the log offset the run started at and serves `ue_log_tail` from an offset, so only this
    run's lines are read; an older bridge falls back to equal-sized tail windows anchored on the run's own
    "Found N automation tests" line. Exit codes as for the headless run."""
    filt = (a.filter or "").strip() or ("Project.+%s." % p.name)
    timeout = a.timeout or 1800
    mark_test_started(p, filt, "editor")
    OUT.info("The editor has this project open (pid %s): running '%s' through the editor link %s"
             % (", ".join(str(x) for x in st.pids) or "?", filt, p.editor_url))
    client = McpClient(p.editor_url, timeout=60, handshake_timeout=min(10.0, float(timeout)))
    try:
        try:
            client.initialize()
            before = tool_result_text(client.call_tool("ue_log_tail", {"lines": 2000})).splitlines()
        except McpUnreachable as err:
            if err.hint:
                raise UakError(err.message, EXIT_ENV, hint=err.hint)
            raise UakError("%s; the editor is open but its MCP server does not answer" % err.message, EXIT_ENV,
                           hint="Check `uak doctor`. Never start a headless editor beside the open one; ask the human "
                                "to save and close it, or pass --headless to run an isolated instance anyway.")
        announce_mcp(client.url, "tools/call", "ue_run_tests")
        res = client.call_tool("ue_run_tests", {"filter": filt})
        if res.get("isError"):
            raise UakError("ue_run_tests failed: %s" % tool_result_text(res)[:400], EXIT_FAIL)
        try:
            info = json.loads(tool_result_text(res))
        except ValueError:
            info = {}
        offset = info.get("log_offset") if isinstance(info, dict) else None
        found_rx = re.compile(r"Found \d+ automation tests based on")
        anchor_count = len([l for l in before if found_rx.search(l)])
        deadline = time.time() + timeout
        results, finished, no_match = [], False, False
        unreachable = 0
        # 7.1: `lost` counts log bytes an older bridge skipped (it answered with the newest lines only and the end
        # of the file as next_offset); `more` is the 7.1 bridge saying that lines remain behind its answer
        lost, more = 0, False
        while time.time() < deadline:
            if not more:
                time.sleep(2.0)
            try:
                if offset is not None:
                    text = tool_result_text(client.call_tool("ue_log_tail", {"lines": 5000, "offset": offset}))
                    lines = text.splitlines()
                    head = lines[0] if lines and lines[0].startswith("#") else ""
                    m = re.search(r"next_offset=(\d+)", head)
                    new_lines = lines[1:] if head else lines
                    more = "more=1" in head
                    if m:
                        got = sum(len(l.encode("utf-8", "replace")) + 1 for l in new_lines)
                        if "in_order=1" not in head and ("dropped to fit" in head or
                                                         int(m.group(1)) - offset > got * 1.15 + 4096):
                            lost += max(1, int(m.group(1)) - offset - got)
                        offset = int(m.group(1))
                    results.extend(l for l in new_lines if _TEST_DONE_RX.search(l))
                    window = new_lines
                else:
                    lines = tool_result_text(client.call_tool("ue_log_tail", {"lines": 2000})).splitlines()
                    anchors = [i for i, l in enumerate(lines) if found_rx.search(l)]
                    # our run's "Found N automation tests" line is the first one beyond those seen before the run
                    if len(anchors) <= anchor_count:
                        window = []
                    else:
                        window = lines[anchors[anchor_count] + 1:]
                    results = [l for l in window if _TEST_DONE_RX.search(l)]
                unreachable = 0
            except McpUnreachable:
                unreachable += 1
                if unreachable >= 3:
                    raise UakError("the editor's MCP server stopped answering during the run (editor closed or "
                                   "crashed?)", EXIT_ENV, hint="Check `uak logs --crash`. Do not start a headless "
                                   "editor if the editor is still open.")
                continue
            except McpError:
                continue
            if any(_TEST_NO_MATCH in l for l in window):
                no_match, finished = True, True
                break
            if any(_TEST_QUEUE_EMPTY in l for l in window):
                finished = True
                break
    finally:
        client.close()
    parsed = []
    seen = set()
    for line in results:
        m = _TEST_DONE_RX.search(line)
        key = (m.group(2), m.group(3))
        if key in seen:
            continue
        seen.add(key)
        parsed.append({"result": m.group(1), "name": m.group(2), "path": m.group(3)})
    failed = [t for t in parsed if t["result"].lower() not in ("passed", "success", "succeeded", "skipped")]
    result = {"filter": filt, "mode": "editor", "editor_url": p.editor_url, "total": len(parsed),
              "failed": len(failed), "succeeded": len(parsed) - len(failed), "tests": parsed, "timed_out": not finished}
    if not finished:
        code, reason = EXIT_TIMEOUT, "timed out after %ds waiting for the editor's test queue to empty" % timeout
    elif no_match:
        code, reason = EXIT_FAIL, "no tests matched '%s'" % filt
    elif failed:
        code, reason = EXIT_FAIL, "%d test(s) failed" % len(failed)
    elif lost:
        # 7.1: never "all passed" when part of the log was not seen (a failed test's line may be in it)
        code, reason = EXIT_FAIL, ("the editor wrote log lines faster than they could be read (about %d KB were "
                                   "skipped), so results may be missing: this is NOT a pass. Run `uak test` again; "
                                   "if it happens again, restart the editor (it then loads AgentKitBridge %s, "
                                   "which reads every line) or run the tests with the editor closed"
                                   % (lost // 1024 + 1, UAK_VERSION))
    elif not parsed:
        code, reason = EXIT_FAIL, "the test queue emptied without any 'Test Completed' lines (see the editor log)"
    else:
        code, reason = EXIT_OK, "all tests passed"
    result["ok"] = code == EXIT_OK
    result["exit_code"] = code
    result["reason"] = reason
    result["log_skipped_bytes"] = lost
    result["result_file"] = keep_test_result(p, result, "editor")
    note_result(p, "test", passed=result["succeeded"], failed=result["failed"], ok=code == EXIT_OK,
                names=[_plain(t.get("name"), 80) for t in failed[:6]])
    if a.json:
        OUT.result(result)
        return code
    OUT.text("Automation (in the open editor): %d passed, %d failed  [%d tests]"
             % (result["succeeded"], result["failed"], result["total"]))
    for t in failed:
        OUT.text("FAIL  %s  (%s)" % (t["name"], t["path"]))
    OUT.text("%s: %s" % ("OK" if code == EXIT_OK else "FAILED", reason))
    OUT.text("Details: the editor log (`uak logs --errors`) and the Session Frontend > Automation window.")
    if result.get("result_file"):
        OUT.text("Result file (every test, pass or fail; `uak test --last` prints it): %s" % result["result_file"])
    return code


NATIVE_TEST_HINT = ("Run the tests in the open editor through the native MCP link yourself: list_toolsets, then "
                    "call_tool on the AutomationTestToolset (DiscoverTests, then ListTests {nameFilter, tagFilter, "
                    "limit}, then RunTests {testNames} or RunTestsByFilter {filterExpression}, then GetTestResults); "
                    "or close the editor (`uak editor close`, or ask the human if unsaved); or pass --headless to run "
                    "a second, isolated editor instance anyway.")


def _filter_matches(name, filt):
    """Automation RunTests semantics: '+' separates alternatives, each a case-insensitive substring of the full name."""
    low = name.lower()
    return any(part.strip() and part.strip().lower() in low for part in filt.split("+"))


def _test_in_editor_native(ctx, a, p, st):
    """UE 5.8+: run the filter in the open editor through Epic's AutomationTestToolset (DiscoverTests, ListTests,
    RunTests, GetTestStatus, GetTestResults). The results JSON keys are Epic's and may change between 5.8.x
    releases, so the raw results are printed for the agent and only the counts are interpreted."""
    filt = (a.filter or "").strip() or ("Project.+%s." % p.name)
    timeout = a.timeout or 1800
    who = " (pid %s)" % ", ".join(str(x) for x in st.pids) if st.pids else ""
    refuse = ("the editor has this project open%s, so uak does not start a headless editor beside it (a second "
              "instance loads the same packages and rewrites the user's Saved/Config on exit)" % who)
    mark_test_started(p, filt, "editor-native")
    OUT.info("The editor has this project open%s: running '%s' through the native editor link %s" % (who, filt, p.editor_url))
    client = McpClient(p.editor_url, timeout=max(60.0, float(timeout)), handshake_timeout=min(10.0, float(timeout)))
    try:
        try:
            client.initialize()
            tools = dict((t.get("name"), t) for t in client.list_tools() if t.get("name"))
        except McpUnreachable as err:
            if err.hint:
                raise UakError(err.message, EXIT_ENV, hint=err.hint)
            raise UakError("%s; the editor is open but its MCP server does not answer" % err.message, EXIT_ENV,
                           hint=mcp_unreachable_hint(p) + " Or pass --headless to run an isolated instance anyway.")
        toolset = None
        if "list_toolsets" in tools and "call_tool" in tools:
            catalog = tool_result_text(client.call_tool("list_toolsets", {}))
            for ts_name, _desc in parse_toolset_catalog(catalog):
                if ts_name.split(".")[-1].lower() == "automationtesttoolset":
                    toolset = ts_name
                    break

            def call(name, args):
                announce_mcp(client.url, "tools/call", "call_tool %s.%s" % (toolset, name))
                spec = {"toolset": toolset, "tool": name, "call_schema": tools["call_tool"].get("inputSchema") or {}}
                res = client.call_tool("call_tool", native_call_args(spec, args), timeout=timeout)
                text = unwrap_return_value(tool_result_text(res))
                if res.get("isError"):
                    raise UakError("%s failed: %s" % (name, text[:400]), EXIT_FAIL)
                return text
        else:
            direct = [n for n in tools if n.split(".")[-1] in ("RunTests", "ListTests")]
            if direct:
                toolset = direct[0].rsplit(".", 1)[0] if "." in direct[0] else ""

                def call(name, args):
                    full = ("%s.%s" % (toolset, name)) if toolset else name
                    announce_mcp(client.url, "tools/call", full)
                    res = client.call_tool(full, args, timeout=timeout)
                    text = unwrap_return_value(tool_result_text(res))
                    if res.get("isError"):
                        raise UakError("%s failed: %s" % (name, text[:400]), EXIT_FAIL)
                    return text
        if toolset is None:
            raise UakError(refuse + "; the editor's MCP server has no automation test toolset (enable the "
                           "AutomationTestToolset plugin, or All Toolsets)", EXIT_USAGE, hint=NATIVE_TEST_HINT)
        call("DiscoverTests", {})
        listing = call("ListTests", {"nameFilter": "", "tagFilter": "", "limit": 0})
        try:
            names = json.loads(listing).get("tests") or []
        except (ValueError, AttributeError):
            names = []
        chosen = [n for n in names if isinstance(n, str) and _filter_matches(n, filt)]
        if not chosen:
            result = {"filter": filt, "mode": "editor-native", "total": 0, "failed": 0, "succeeded": 0,
                      "ok": False, "exit_code": EXIT_FAIL, "reason": "no tests matched '%s' (%d tests discovered)"
                      % (filt, len(names))}
            result["result_file"] = keep_test_result(p, dict(result, tests=[]), "editor-native")
            if a.json:
                OUT.result(result)
            else:
                OUT.text("FAILED: " + result["reason"])
            return EXIT_FAIL
        OUT.info("Running %d test(s) in the open editor (timeout %ds)" % (len(chosen), timeout))
        summary = call("RunTests", {"testNames": chosen})
        status = ""
        results = ""
        try:
            status = call("GetTestStatus", {})
            results = call("GetTestResults", {})
        except (UakError, McpError):
            pass
    finally:
        client.close()
    primary_blob = "\n".join([summary or "", status or ""])
    full_blob = "\n".join([primary_blob, results or ""])

    def _count_in(text, words):
        for w in words:
            m = re.search(r'"?%s"?\s*[:=]\s*(\d+)' % w, text, re.I)
            if m:
                return int(m.group(1))
        return None

    failed = _count_in(primary_blob, ("failed", "failures", "numfailed", "fail"))
    passed = _count_in(primary_blob, ("passed", "succeeded", "numpassed", "success"))
    if failed is None:
        failed = _count_in(results or "", ("failed", "failures", "numfailed", "fail"))
    if passed is None:
        passed = _count_in(results or "", ("passed", "succeeded", "numpassed", "success"))
    if (failed is None or passed is None) and (results or "").strip():
        try:
            rdata = json.loads(results)
            items = rdata if isinstance(rdata, list) else (
                rdata.get("tests") or rdata.get("results") if isinstance(rdata, dict) else None)
            if isinstance(items, list) and items:
                p_cnt, f_cnt, seen = 0, 0, 0
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    if isinstance(item.get("passed"), bool):
                        seen += 1
                        p_cnt += 1 if item["passed"] else 0
                        f_cnt += 0 if item["passed"] else 1
                    elif isinstance(item.get("succeeded"), bool):
                        seen += 1
                        p_cnt += 1 if item["succeeded"] else 0
                        f_cnt += 0 if item["succeeded"] else 1
                    else:
                        st_val = str(item.get("state") or item.get("status") or item.get("result") or "").lower()
                        if st_val in ("success", "succeeded", "passed", "pass"):
                            seen += 1
                            p_cnt += 1
                        elif st_val in ("fail", "failed", "failure", "error"):
                            seen += 1
                            f_cnt += 1
                if seen:
                    if passed is None:
                        passed = p_cnt
                    if failed is None:
                        failed = f_cnt
        except (ValueError, TypeError, AttributeError):
            pass
    low = full_blob.lower()
    if failed is None and re.search(r"\bfail(?:ed|ure|ures)?\b", low):
        failed = -1              # failures mentioned, count unknown
    result = {"filter": filt, "mode": "editor-native", "editor_url": p.editor_url, "tests": chosen,
              "total": len(chosen), "failed": failed, "succeeded": passed, "summary": summary[:4000],
              "status": status[:2000], "results": results[:20000]}
    if failed is None and passed is None:
        code, reason = EXIT_FAIL, "the run finished, but uak could not verify test pass/fail counts; read the results below"
    elif failed:
        code, reason = EXIT_FAIL, ("%d test(s) failed" % failed) if failed > 0 else "failures reported"
    elif not passed:
        code, reason = EXIT_FAIL, "0 tests passed (no verified test passes)"
    else:
        code, reason = EXIT_OK, "%d test(s) passed" % passed
    result["ok"] = code == EXIT_OK
    result["exit_code"] = code
    result["reason"] = reason
    result["result_file"] = keep_test_result(p, result, "editor-native")
    note_result(p, "test", ok=code == EXIT_OK, **dict((k, v) for k, v in (("passed", passed), ("failed", failed))
                                                      if isinstance(v, int) and v >= 0))
    if a.json:
        OUT.result(result)
        return code
    OUT.text("Automation (in the open editor, native toolset): %s" % (summary.strip()[:600] or "(no summary)"))
    if results.strip():
        OUT.text("Results: %s" % results.strip()[:3000])
    OUT.text("%s: %s" % ("OK" if code == EXIT_OK else "FAILED", reason))
    return code


# ---------------------------------------------------------------------------
# 9.9: the last test run as one file
# ---------------------------------------------------------------------------
LAST_TEST_FILE = "last-test.json"
LAST_TEST_SCHEMA = 1
LAST_TEST_HOWS = ("headless", "editor", "editor-native")
_TEST_MARK = {}                 # the run in progress: {"filter", "how"} once mark_test_started wrote its file
LAST_TEST_MAX = 5000            # tests kept by name; a longer run keeps every failed one and the first of the rest
_TEST_PASS_WORDS = ("success", "passed", "succeeded", "pass")
_TEST_SKIP_WORDS = ("skipped", "skip", "notrun", "notenoughparticipants")


def _test_state_word(value):
    """One of pass, fail, skipped, unknown for a test's state as any of the three ways of running names it."""
    word = re.sub(r"[^a-z]", "", str(value or "").lower())
    if word in _TEST_PASS_WORDS:
        return "pass"
    if word in _TEST_SKIP_WORDS:
        return "skipped"
    if not word or word == "unknown":
        return "unknown"
    return "fail"                   # fail, failed, inprocess (the editor died in it), and any word not known


def last_test_doc(result, how):
    """9.9: one shape for the result of `uak test`, whichever way it ran (how: headless, editor, editor-native), so
    a reviewer reads the same fields every time: counts, and every test by name with its state and messages."""
    tests = []
    for t in result.get("tests") or []:
        if isinstance(t, dict):
            row = {"name": str(t.get("name") or "?"), "path": str(t.get("path") or ""),
                   "state": _test_state_word(t.get("state") if "state" in t else t.get("result"))}
            if t.get("errors"):
                row["errors"] = [str(x) for x in t["errors"][:50]]
            if t.get("warnings"):
                row["warnings"] = [str(x) for x in t["warnings"][:50]]
        else:
            row = {"name": str(t), "path": "", "state": "unknown"}      # the native link names the tests only
        tests.append(row)
    failed_rows = [t for t in tests if t["state"] == "fail"]
    dropped = 0
    if len(tests) > LAST_TEST_MAX:
        rest = [t for t in tests if t["state"] != "fail"]
        keep = max(0, LAST_TEST_MAX - len(failed_rows))
        dropped = len(rest) - keep
        tests = failed_rows + rest[:keep]

    def number(key):
        v = result.get(key)
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None
    passed, failed = number("succeeded"), number("failed")
    counts_known = passed is not None and failed is not None
    # "ok" is True only for a run that is known to have passed: the run said so, no test of it is in a failed state,
    # and (where the tests' states are not known: the native link) the counts were read and name a passed test.
    # None: the run ended and uak cannot tell (`uak test --last` then exits 1 and says so)
    ok = result.get("ok") is True and not failed_rows
    if ok and how == "editor-native" and not (counts_known and passed > 0 and failed == 0):
        ok = None
    doc = {"schema": LAST_TEST_SCHEMA, "t": iso_now(), "ts": round(time.time(), 3), "how": how,
           "filter": result.get("filter") or "", "ok": ok,
           "verdict": "pass" if ok is True else "unknown" if ok is None else "fail",
           "exit_code": result.get("exit_code"), "reason": result.get("reason") or "",
           "timed_out": bool(result.get("timed_out")),
           "counts_known": counts_known,
           "passed": passed, "failed": failed, "skipped": number("skipped"), "not_run": number("not_run"),
           "total": number("total"), "failures": [t["name"] for t in failed_rows], "tests": tests}
    if dropped:
        doc["tests_dropped"] = dropped
    if result.get("unfinished"):
        doc["unfinished"] = True
    for key in ("report_dir", "log", "editor_log"):
        if result.get(key):
            doc[key] = result[key]
    if how == "editor-native":
        doc["raw"] = {"summary": result.get("summary") or "", "status": result.get("status") or "",
                      "results": result.get("results") or ""}
    return doc


def keep_test_result(project, result, how):
    """Write the run to AgentKit/.local/last-test.json (`uak test --last` reads it). Returns the file's path, or
    None when it could not be written: a file for the reviewer never fails a test run."""
    if OUT.dry_run:
        return None
    try:
        path = os.path.join(project.local_dir, LAST_TEST_FILE)
        ensure_dir(project.local_dir)
        write_json_atomic(path, last_test_doc(result, how))
        return path
    except (OSError, IOError, ValueError, TypeError) as exc:
        OUT.warn("could not write %s: %s" % (LAST_TEST_FILE, exc))
        return None


def mark_test_started(project, filt, how):
    """9.9: the kept result becomes "this run started and did not finish" before anything runs, so a run that dies
    (the editor's link breaks, uak is stopped, the computer goes off) never leaves the result of an older run for
    `uak test --last` to print as the current one. The run's own end overwrites it."""
    if OUT.dry_run:
        return
    _TEST_MARK.update(filter=filt, how=how)
    keep_test_result(project, {"filter": filt, "ok": False, "exit_code": None, "unfinished": True,
                               "reason": "this run started and did not finish (it was stopped, or uak or the "
                                         "editor ended in it)"}, how)


def _test_run_broke(project, why, code):
    """A run that ended with an error after it started: the kept result says so, with the error."""
    if _TEST_MARK and not OUT.dry_run:
        keep_test_result(project, {"filter": _TEST_MARK.get("filter"), "ok": False, "exit_code": code,
                                   "unfinished": True, "reason": "the run did not finish: " + str(why)[:600]},
                         _TEST_MARK.get("how"))


_STALE_SKIP_DIRS = ("binaries", "intermediate", "saved", "deriveddatacache", ".git", ".vs", ".idea", "node_modules",
                    "__pycache__", "agentkit")
STALE_SCAN_MAX = 200000         # files looked at; past that the answer says it is not complete


def files_changed_after(project, ts, roots=("Source", "Plugins", "Config", "Content"), limit=8):
    """9.9: {"count", "files" (newest first, at most `limit`), "complete"}: the project's files under `roots`
    written after the time `ts`, by their own time stamps (whoever changed them: an agent, a human, a sync), build
    products and caches left out. count None: the folders could not be read."""
    hits, seen = [], 0
    try:
        for root in roots:
            top = os.path.join(project.dir, root)
            if not os.path.isdir(top):
                continue
            for folder, dirs, files in os.walk(top):
                dirs[:] = [d for d in dirs if d.lower() not in _STALE_SKIP_DIRS]
                for name in files:
                    seen += 1
                    if seen > STALE_SCAN_MAX:
                        raise StopIteration
                    full = os.path.join(folder, name)
                    try:
                        t = os.path.getmtime(full)
                    except (OSError, IOError):
                        continue
                    if t > ts:
                        hits.append((t, os.path.relpath(full, project.dir).replace("\\", "/")))
    except StopIteration:
        pass
    except (OSError, IOError):
        return {"count": None, "files": [], "complete": False}
    hits.sort(reverse=True)
    return {"count": len(hits), "files": [name for _t, name in hits[:limit]], "complete": seen <= STALE_SCAN_MAX}


def _stale_note(stale, what):
    """One line for a kept result that files were changed after, or "" (none were, as far as could be seen)."""
    if stale.get("count") is None:
        return "NOTE: uak could not read the project's folders to see whether files changed after this %s." % what
    if not stale["count"]:
        return "" if stale.get("complete") else ("NOTE: the project has too many files to look at all of them; no "
                                                 "changed one was seen in the part looked at.")
    return ("NOTE: %d file(s) were changed after this %s (%s%s): it does NOT describe the project as it is now; "
            "run it again." % (stale["count"], what, ", ".join(stale["files"]),
                               ", ..." if stale["count"] > len(stale["files"]) else ""))


def read_last_test(project):
    """The kept result when it is one this kit wrote (the fields `uak test --last` reads are there and of the right
    kind), else None: a file someone made by hand never counts as a passed run."""
    doc = load_json_or(os.path.join(project.local_dir, LAST_TEST_FILE), None)
    if not isinstance(doc, dict) or doc.get("schema") != LAST_TEST_SCHEMA or doc.get("how") not in LAST_TEST_HOWS:
        return None
    if doc.get("ok") not in (True, False, None) or not isinstance(doc.get("tests"), list):
        return None
    if not isinstance(doc.get("ts"), (int, float)) or isinstance(doc.get("ts"), bool):
        return None
    return doc


def _test_last(p, a):
    """`uak test --last`: print the last run's result file. Exit 0 only when that run is known to have passed; 1
    when it failed, did not finish, cannot be told, or no run is kept. --fresh: also 1 when files of the project
    were changed after the run."""
    if a.filter:
        raise UakError("--last prints the last run and takes no test filter", EXIT_USAGE)
    path = os.path.join(p.local_dir, LAST_TEST_FILE)
    doc = read_last_test(p)
    if doc is None:
        there = os.path.isfile(path)
        why = ("%s is not a result file of this kit's `uak test`: run `uak test`" % path if there else
               "no test run is kept on this computer yet: run `uak test`")
        if a.json:
            OUT.result({"ok": False, "found": False, "file": path, "reason": why})
            return EXIT_FAIL
        raise UakError(why, EXIT_FAIL, hint="Every `uak test` run writes this file.")
    ts = float(doc["ts"])
    age = max(0.0, time.time() - ts)
    stale = files_changed_after(p, ts)
    passed_run = doc.get("ok") is True
    code = EXIT_OK if passed_run else EXIT_FAIL
    if getattr(a, "fresh", False) and passed_run and stale.get("count") != 0:
        code = EXIT_FAIL
    if a.json:
        OUT.result(dict(doc, found=True, file=path, age_seconds=int(age), changed_after=stale.get("count"),
                        changed_files=stale.get("files"), changed_scan_complete=bool(stale.get("complete")),
                        stale=stale.get("count") != 0, exit_code_now=code))
        return code
    how = {"headless": "headless editor", "editor": "in the open editor", "editor-native":
           "in the open editor (native toolset)"}[doc["how"]]
    OUT.text("Last test run: %s (%s ago), %s, filter '%s'" % (doc.get("t") or "?", _ago(age), how,
                                                             doc.get("filter") or ""))
    if doc.get("counts_known"):
        OUT.text("%s passed, %s failed%s%s  [%s tests]"
                 % (doc.get("passed"), doc.get("failed"),
                    ", %s skipped" % doc["skipped"] if doc.get("skipped") else "",
                    ", %s not run" % doc["not_run"] if doc.get("not_run") else "",
                    doc.get("total") if doc.get("total") is not None else "?"))
    elif not doc.get("unfinished"):
        OUT.text("The counts could not be read for this run; the editor's own text follows.")
        raw = doc.get("raw") if isinstance(doc.get("raw"), dict) else {}
        for key in ("summary", "results"):
            if str(raw.get(key) or "").strip():
                OUT.text("%s: %s" % (key.capitalize(), str(raw[key]).strip()[:3000]))
    for t in doc["tests"]:
        if isinstance(t, dict) and t.get("state") == "fail":
            OUT.text("FAIL  %s%s" % (t.get("name"), "  (%s)" % t["path"] if t.get("path") else ""))
            for msg in (t.get("errors") or [])[:20]:
                OUT.text("      error: %s" % msg)
    word = "OK" if passed_run else "NOT KNOWN" if doc.get("ok") is None else "FAILED"
    OUT.text("%s: %s" % (word, doc.get("reason") or ""))
    if doc.get("ok") is None:
        OUT.text("uak cannot tell whether this run passed (exit 1): read the editor's text above, or run the tests "
                 "with the editor closed, where every test's result is read.")
    note = _stale_note(stale, "run")
    if note:
        OUT.text(note)
        if code != EXIT_OK and passed_run:
            OUT.text("FAILED (--fresh): the run passed, but it is older than the project's files.")
    OUT.text("File: %s" % path)
    return code


