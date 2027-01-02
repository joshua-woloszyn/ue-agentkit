# ---------------------------------------------------------------------------
# 9.9: `uak check`: the code and the assets checked without the editor's window
# ---------------------------------------------------------------------------
CHECK_KINDS = ("headers", "includes", "analyze", "assets", "refs")
CHECK_CODE_KINDS = ("headers", "includes", "analyze")
CHECK_WHAT = {
    "headers": "Unreal's header tool alone (UPROPERTY, UFUNCTION, UCLASS ... markup), nothing is compiled",
    "includes": "a compile without unity files and precompiled headers: a file that misses an #include fails",
    "analyze": "UnrealBuildTool's static analyzer",
    "assets": "the Data Validation commandlet (the project's validation rules, on every asset)",
    "refs": "redirectors and references to assets that are not there (a report; nothing is changed)",
}
CHECK_SCHEMA = 1
CHECK_TIMEOUTS = {"headers": 900, "includes": 7200, "analyze": 10800, "assets": 3600, "refs": 1800}
CHECK_ISSUES_MAX = 400          # issues kept in a result file; the counts are of all of them
CHECK_ECHO_MAX = 200            # lines of a running check printed as they come
# PVS-Studio is left out on purpose: UnrealBuildTool writes its findings to a file of its own, not to the output
# this check reads, so the check would say OK whatever it found
STATIC_ANALYZERS = {"default": "Default", "visualcpp": "VisualCpp", "clang": "Clang"}
CHECK_STALE_ROOTS = {"headers": ("Source", "Plugins"), "includes": ("Source", "Plugins"),
                     "analyze": ("Source", "Plugins"), "assets": ("Content", "Plugins"),
                     "refs": ("Content", "Plugins")}
_ISSUE_MSVC_RX = _rx(r"^\s*(?:\d+>)?(?P<file>(?:[A-Za-z]:)?[^:\n]+?)\((?P<line>\d+)(?:,(?P<col>\d+))?(?:[-,]\d+)*\)\s*:\s*"
                     r"(?P<sev>fatal error|error|warning)\s*(?P<code>[A-Za-z]+\d+)?\s*:\s*(?P<msg>.*)$", re.I)
_ISSUE_CLANG_RX = _rx(r"^\s*(?P<file>(?:[A-Za-z]:)?[^:\n]+?):(?P<line>\d+):(?:(?P<col>\d+):)?\s*"
                      r"(?P<sev>fatal error|error|warning):\s*(?P<msg>.*)$", re.I)
_ISSUE_BARE_RX = _rx(r"^\s*(?:\w[\w .-]*?\s*:\s*)?(?P<sev>fatal error|error|warning)\s*(?P<code>[A-Za-z]+\d+)?\s*:\s*"
                     r"(?P<msg>[^\s\d].*)$", re.I)
_COMPILED_RX = _rx(r"\[\d+/\d+\]\s+(?:Compile|Analyze)\s+(?:\[[^\]]*\]\s+)?(\S+)")


def check_dir(project):
    return os.path.join(project.local_dir, "checks")


def check_file(project, name):
    return os.path.join(check_dir(project), "last-%s.json" % name)


def _real(path):
    try:
        return os.path.normcase(os.path.realpath(path))
    except (OSError, ValueError):
        return os.path.normcase(os.path.abspath(path))


def parse_build_issues(lines, project_dir=None, bases=()):
    """The errors and warnings of a compiler's, UnrealBuildTool's or the header tool's output, one for each place:
    [{"file", "line", "col", "severity" (error|warning), "code", "message", "in_project"}]. The forms read:
    `File.h(12): error C2065: text` (MSVC, the header tool), `File.cpp:12:5: warning: text` (Clang), and a line
    without a file (`error: text`, `UnrealBuildTool : error : text`). A file named from another folder (the tools
    name some from Engine/Source) is looked for under each of `bases`; whether a file is the project's is decided
    on the real paths (a link, a junction or a mapped drive in the way changes nothing)."""
    out, seen = [], set()
    root = _real(project_dir) + os.sep if project_dir else None
    for raw in lines:
        line = raw.rstrip("\r\n")
        if len(line) > 4000:
            continue
        m = _ISSUE_MSVC_RX.match(line) or _ISSUE_CLANG_RX.match(line)
        if m:
            d = m.groupdict()
            name = d["file"].strip()
        else:
            m = _ISSUE_BARE_RX.match(line)
            if not m:
                continue
            d = dict(m.groupdict(), line=None, col=None)
            name = ""
        sev = "warning" if d["sev"].lower() == "warning" else "error"
        msg = (d.get("msg") or "").strip()
        code = d.get("code") or ""
        if not code:
            tail = re.search(r"\[(-W[\w.+=-]+|[a-z]+\.[\w.]+)\]\s*$", msg)      # Clang names the check at the end
            code = tail.group(1) if tail else ""
        inside = False
        if name and root:
            full = name
            if not os.path.isabs(name):
                for base in tuple(bases) + (project_dir,):
                    if base and os.path.exists(os.path.normpath(os.path.join(base, name))):
                        full = os.path.normpath(os.path.join(base, name))
                        break
            inside = (_real(full) + os.sep).startswith(root)
            if inside:
                name = os.path.relpath(_real(full), root).replace("\\", "/")
        key = (name.lower(), d.get("line"), sev, msg)
        if key in seen:
            continue
        seen.add(key)
        out.append({"file": name, "line": int(d["line"]) if d.get("line") else None,
                    "col": int(d["col"]) if d.get("col") else None, "severity": sev, "code": code,
                    "message": msg[:1000], "in_project": inside})
    return out


def _issue_text(i):
    where = i.get("file") or ""
    if where and i.get("line"):
        where += ":%s" % i["line"]
    return "%s%s%s: %s%s" % (where + "  " if where else "", i.get("severity"),
                             " " + i["code"] if i.get("code") else "", i.get("message"),
                             "   (from an earlier run: this file was not compiled again)" if i.get("carried") else "")


CHECK_RUNS_KEEP = 12            # run folders (logs) kept under AgentKit/.local/checks; the last-*.json files stay
CHECK_RUN_MIN_AGE = 12 * 3600   # ... and never one younger than this: it may be a check that is still running


def _check_prune(project):
    """The oldest run folders go (their names sort by time): never one a kept result names, and never one written
    in the last hours (a long check may still be running in it)."""
    root = check_dir(project)
    try:
        runs = sorted(n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n)) and re.match(r"^\d{8}", n))
    except (OSError, IOError):
        return
    named = set()
    for name in CHECK_KINDS + ("refs-asset",):
        doc = load_json_or(check_file(project, name), None)
        if isinstance(doc, dict) and doc.get("log"):
            named.add(os.path.basename(os.path.dirname(str(doc["log"]))))
    now = time.time()
    for name in runs[:-CHECK_RUNS_KEEP]:
        full = os.path.join(root, name)
        try:
            newest = max([os.path.getmtime(full)] + [os.path.getmtime(os.path.join(full, f)) for f in os.listdir(full)])
        except (OSError, IOError, ValueError):
            continue
        if name not in named and now - newest > CHECK_RUN_MIN_AGE:
            remove_tree(full)


_CHECK_MARK = {}                # the check in progress: {"name"} once its "started" file is written


def _check_keep(project, name, doc, prune=True):
    """Write the result of a check to AgentKit/.local/checks/last-<name>.json; its path, or None."""
    doc = dict(doc, schema=CHECK_SCHEMA, t=iso_now(), ts=round(time.time(), 3))
    try:
        ensure_dir(check_dir(project))
        path = check_file(project, name)
        write_json_atomic(path, doc)
        doc["result_file"] = path
        if prune:
            _check_prune(project)
    except (OSError, IOError, ValueError, TypeError) as exc:
        OUT.warn("could not write the result file of the check: %s" % exc)
        doc["result_file"] = None
    return doc


def _check_started(project, kind, name=None):
    """As for the tests (mark_test_started): from here on the kept result is this run's, however it ends."""
    if OUT.dry_run:
        return
    _CHECK_MARK.update(name=name or kind, kind=kind)
    _check_keep(project, name or kind, {"kind": kind, "ok": False, "exit_code": None, "unfinished": True,
                                        "reason": "this check started and did not finish (it was stopped, or uak "
                                                  "ended in it)"}, prune=False)


def read_check(project, name, kind):
    """A kept result when it is one this kit wrote, else None."""
    doc = load_json_or(check_file(project, name), None)
    if not isinstance(doc, dict) or doc.get("schema") != CHECK_SCHEMA or doc.get("kind") != kind:
        return None
    if doc.get("ok") not in (True, False) or not isinstance(doc.get("ts"), (int, float)):
        return None
    return dict(doc, result_file=check_file(project, name))


def _check_print(doc):
    kind = doc.get("kind")
    issues = [i for i in doc.get("issues") or [] if isinstance(i, dict)]
    code_check = kind in CHECK_CODE_KINDS
    mine = [i for i in issues if i.get("in_project" if code_check else "validation")]
    rest = [i for i in issues if i not in mine]
    for i in mine[:60]:
        OUT.text(("%-7s " % str(i.get("severity") or "").upper()) + (_issue_text(i) if "file" in i else
                                                                    str(i.get("message") or "")))
    if len(mine) > 60:
        OUT.text("... and %d more (all of them are in the result file)" % (len(mine) - 60))
    if rest and not code_check:
        OUT.text("Error lines of other parts of the editor in this run (not findings of the validation; an asset "
                 "that does not load shows here): %d" % len(rest))
        for i in rest[:15]:
            OUT.text("  %s: %s" % (i.get("category") or "?", i.get("message") or ""))
    elif rest:
        errors = [i for i in rest if i.get("severity") == "error"]
        OUT.text("Outside the project (the engine, plugins of the engine) or without a file: %d error(s), %d "
                 "warning(s)%s" % (len(errors), len(rest) - len(errors), ":" if errors else ""))
        for i in errors[:10]:
            OUT.text("  ERROR   " + _issue_text(i))
    if kind == "refs" and not doc.get("unfinished"):
        _refs_print(doc)
    for line in doc.get("summary") or []:
        OUT.text("  " + str(line))
    OUT.text("%s: %s" % ("OK" if doc.get("ok") is True else "FAILED", doc.get("reason") or ""))
    if doc.get("log"):
        OUT.text("Log:         %s" % doc["log"])
    if doc.get("result_file"):
        OUT.text("Result file: %s" % doc["result_file"])


def _check_finish(project, a, kind, doc, code, name=None):
    doc = _check_keep(project, name or kind, dict(doc, kind=kind, ok=code == EXIT_OK, exit_code=code))
    _CHECK_MARK.clear()
    if a.json:
        OUT.result(doc)
    else:
        _check_print(doc)
    return code


_CHECK_OPTIONS = (("module", ("includes", "analyze")), ("analyzer", ("analyze",)),
                  ("target", CHECK_CODE_KINDS), ("config", CHECK_CODE_KINDS), ("platform", CHECK_CODE_KINDS),
                  ("path", ("refs",)), ("shared_saved", ("assets", "refs")))


def cmd_check(ctx, a):
    """9.9: checks an agent can run by itself and read as a file. `uak check` alone lists them."""
    p = ctx.project()
    _require_game(p, "check")
    if a.last:
        return _check_last(p, a)
    if not a.what:
        if a.json:
            OUT.result({"checks": dict(CHECK_WHAT)})
            return EXIT_OK
        OUT.text("uak check <what>   (each writes AgentKit/.local/checks/last-<what>.json; --last prints it again)")
        for kind in CHECK_KINDS:
            OUT.text("  %-9s %s" % (kind, CHECK_WHAT[kind]))
        return EXIT_OK
    if a.asset and a.what != "refs":
        raise UakError("only `uak check refs` takes an asset (%s)" % a.asset, EXIT_USAGE)
    for option, kinds in _CHECK_OPTIONS:
        if getattr(a, option, None) and a.what not in kinds:
            raise UakError("--%s is an option of `uak check %s`, not of `uak check %s`"
                           % (option.replace("_", "-"), "`, `uak check ".join(kinds), a.what), EXIT_USAGE)
    _CHECK_MARK.clear()
    try:
        if a.what in CHECK_CODE_KINDS:
            return _check_code(ctx, a, p, a.what)
        if a.what == "assets":
            return _check_assets(ctx, a, p)
        return _check_refs(ctx, a, p)
    except (UakError, KeyboardInterrupt) as exc:
        if _CHECK_MARK and not OUT.dry_run:
            why = "the check was interrupted" if isinstance(exc, KeyboardInterrupt) else \
                "%s (exit code %s)" % (exc.message, exc.code)
            _check_keep(p, _CHECK_MARK["name"], {"kind": _CHECK_MARK["kind"], "ok": False, "unfinished": True,
                                                 "exit_code": getattr(exc, "code", EXIT_INTERRUPTED),
                                                 "reason": "the check did not finish: " + why[:600]}, prune=False)
        raise


def _check_last(p, a):
    kinds = [a.what] if a.what else list(CHECK_KINDS)
    docs = []
    for kind in kinds:
        doc = read_check(p, kind, kind)
        if doc is not None:
            doc["stale"] = files_changed_after(p, float(doc["ts"]), roots=CHECK_STALE_ROOTS[kind])
            docs.append(doc)
    if a.what:
        if not docs:
            why = "no result of `uak check %s` is kept on this computer yet" % a.what
            if a.json:
                OUT.result({"ok": False, "found": False, "kind": a.what, "reason": why})
                return EXIT_FAIL
            raise UakError(why, EXIT_FAIL, hint="Run `uak check %s` first." % a.what)
        doc = docs[0]
        if a.json:
            OUT.result(dict(doc, found=True))
        else:
            OUT.text("Last `uak check %s`: %s (%s ago)" % (a.what, doc.get("t") or "?",
                                                         _ago(time.time() - float(doc["ts"]))))
            _check_print(doc)
            note = _stale_note(doc["stale"], "check")
            if note:
                OUT.text(note)
        return EXIT_OK if doc.get("ok") is True else EXIT_FAIL
    if a.json:
        OUT.result({"checks": dict((d["kind"], d) for d in docs)})
    elif not docs:
        OUT.text("No check is kept on this computer yet. `uak check` lists them.")
    else:
        for d in docs:
            changed = d["stale"].get("count")
            OUT.text("%-9s %-6s %s (%s ago%s)" % (d["kind"], "OK" if d.get("ok") is True else "FAILED",
                                                  d.get("reason") or "", _ago(time.time() - float(d["ts"])),
                                                  "; %d file(s) changed since: run it again" % changed if changed
                                                  else ""))
    return EXIT_OK if docs and all(d.get("ok") is True for d in docs) else EXIT_FAIL


def project_modules(project):
    """Names of the C++ modules of the project and of its plugins (their *.Build.cs files, including nested plugins)."""
    out = []
    for build_cs in glob_in(os.path.join(project.dir, "Source"), "*", "*.Build.cs"):
        name = os.path.basename(build_cs)[:-len(".Build.cs")]
        if name and name not in out:
            out.append(name)
    for _plugin, name, _build_cs in _iter_plugin_build_cs(project):
        if name and name not in out:
            out.append(name)
    return out


ANALYZE_STATE_FILE = "analyze-findings.json"


def _analyze_key(doc):
    return [doc.get(k) for k in ("target", "platform", "config", "analyzer", "modules")]


def _carried_findings(project, doc_now, issues, log_lines):
    """9.9 (review): UnrealBuildTool compiles again only what changed, and a file that only had analyzer warnings
    counts as done. A second `uak check analyze` therefore prints nothing for it. So the findings of earlier runs
    in the project's files stay findings while their file is as it was then and this run did not compile it again
    (the run names what it compiles: "[3/9] Compile A.cpp"). They are kept in a file of their own
    (checks/analyze-findings.json), so a run that broke in between loses none. Returns those issues, marked
    "carried"."""
    state = load_json_or(os.path.join(check_dir(project), ANALYZE_STATE_FILE), None)
    if not isinstance(state, dict) or state.get("key") != _analyze_key(doc_now):
        return []                           # another target or analyzer: its findings say nothing about this one
    compiled = set(os.path.basename(m.group(1)).lower() for m in (_COMPILED_RX.search(l) for l in log_lines) if m)
    have = set((i["file"].lower(), i["line"], i["message"]) for i in issues)
    out = []
    for i in state.get("issues") or []:
        if not (isinstance(i, dict) and i.get("file") and isinstance(i.get("seen_ts"), (int, float))):
            continue
        key = (str(i["file"]).lower(), i.get("line"), i.get("message"))
        full = os.path.join(project.dir, str(i["file"]))
        try:
            unchanged = os.path.getmtime(full) <= float(i["seen_ts"])
        except (OSError, IOError):
            continue                        # the file is gone: so is its finding
        if key in have or not unchanged or os.path.basename(full).lower() in compiled:
            continue
        out.append(dict(i, carried=True, in_project=True, severity="warning"))
    return out


def _keep_analyze_state(project, doc_now, issues):
    """The findings in the project's files as they stand after a run that finished."""
    mine = [dict((k, i.get(k)) for k in ("file", "line", "col", "code", "message", "seen_ts"))
            for i in issues if i.get("in_project") and i.get("severity") == "warning"]
    try:
        write_json_atomic(os.path.join(check_dir(project), ANALYZE_STATE_FILE),
                          {"key": _analyze_key(doc_now), "issues": mine[:CHECK_ISSUES_MAX * 5]})
    except (OSError, IOError, ValueError, TypeError):
        pass


def _check_code(ctx, a, p, kind):
    e = ctx.engine()
    plat = a.platform or host_platform()
    config = a.config or "Development"
    ttype, tname = resolve_target(p, a.target or "editor")
    if tname is None:
        plugins = code_plugins(p)
        if plugins and ttype != "editor":
            raise UakError("this project's only C++ is in its plugins (%s), which compile with the editor target"
                           % ", ".join(plugins), EXIT_USAGE, hint="Run `uak check %s` without --target." % kind)
        if not plugins:
            doc = {"reason": "Blueprint-only project (no Source/*.Target.cs): there is no C++ to check",
                   "issues": [], "errors": 0, "warnings": 0, "nothing_to_check": True}
            if OUT.dry_run:
                OUT.info(doc["reason"])
                return EXIT_OK
            return _check_finish(p, a, kind, doc, EXIT_OK)
        tname = "UnrealEditor" if e.major >= 5 else "UE4Editor"
    modules = list(a.module or [])
    analyzer = STATIC_ANALYZERS[(a.analyzer or "default").lower()] if kind == "analyze" else None
    if kind == "headers":
        if (e.major, getattr(e, "minor", 0) or 0) < (5, 1):
            raise UakError("`uak check headers` runs Unreal's header tool through UnrealBuildTool, which %s cannot "
                           "do on its own (UE 5.1 and newer can)" % e.label, EXIT_USAGE,
                           hint="`uak build` runs the header tool as its first step.")
    elif ttype == "editor" and not OUT.dry_run:
        st = editor_state(p)
        if st.running and not a.force:
            raise UakError("the editor has this project open, and `uak check %s` compiles the editor's code "
                           "(UnrealBuildTool refuses that while Live Coding is on)" % kind, EXIT_USAGE,
                           hint="Close the editor (`uak editor close`, which checks for unsaved work first; if "
                                "refused, ask the human to save and close it), then run it again; `uak check "
                                "headers` works while the editor is open. --force tries anyway.")
    _check_started(p, kind)
    if kind == "headers":
        tool = e.ubt_tool()
        e.require(tool[-1], "UnrealBuildTool script")
        # Epic's form (Unreal Header Tool, "UHT Command-Line"): the target and the project in ONE argument.
        # On Windows, cmd.exe mangles embedded quotes inside an argument passed to RunUBT.bat when the project path
        # holds a space: invoke UnrealBuildTool.exe directly when present, else pass -Project as its own argument.
        if IS_WINDOWS:
            ubt_exe = os.path.join(e.dir, "Binaries", "DotNET", "UnrealBuildTool", "UnrealBuildTool.exe")
            if os.path.isfile(ubt_exe):
                tool = [ubt_exe]
                target_args = ['-Target=%s %s %s -Project="%s"' % (tname, plat, config, p.uproject)]
            elif " " in p.uproject:
                target_args = ["-Target=%s %s %s" % (tname, plat, config), "-Project=" + p.uproject]
            else:
                target_args = ['-Target=%s %s %s -Project="%s"' % (tname, plat, config, p.uproject)]
        else:
            target_args = ['-Target=%s %s %s -Project="%s"' % (tname, plat, config, p.uproject)]
        cmd = tool + ["-Mode=UnrealHeaderTool"] + target_args + [
            "-WarningsAsErrors", "-NoOutput", "-NoLog", "-WaitMutex"]
    else:
        e.require(e.build_script(), "Build script")
        if not modules and not e.installed:
            # a source-built engine: without -Module= this would compile the whole engine again, without unity files
            modules = project_modules(p)
            if modules:
                OUT.info("Source-built engine: only the project's own modules are checked (%s); --module names "
                         "others." % ", ".join(modules))
        cmd = e.build_tool() + [tname, plat, config, "-Project=" + p.uproject, "-WaitMutex", "-FromMsBuild",
                                "-DisableUnity", "-NoLink"]
        cmd += ["-NoPCH", "-NoSharedPCH"] if kind == "includes" else ["-StaticAnalyzer=" + analyzer]
        cmd += ["-Module=" + m for m in modules]
    run_dir = _new_run_dir(check_dir(p), make=not OUT.dry_run)
    log_path = os.path.join(run_dir, kind + ".log")
    timeout = a.timeout or CHECK_TIMEOUTS[kind]
    bases = (os.path.join(e.dir, "Source"), e.dir, e.root)
    OUT.info("Checking %s: %s (timeout %ds)" % (kind, CHECK_WHAT[kind], timeout))
    if kind != "headers":
        OUT.info("This compiles the code again in another way and can take long. It does not link (-NoLink), so the "
                 "editor and the game keep the program files they have.")
    shown = [0]

    def echo(line):
        # errors, and what is in the project's own files; never thousands of warnings of the engine's headers
        if len(line) > 4000 or shown[0] >= CHECK_ECHO_MAX:
            return False
        found = parse_build_issues([line], p.dir, bases)
        if found and (found[0]["severity"] == "error" or found[0]["in_project"]):
            shown[0] += 1
            return True
        return False

    rc, timed_out = run_logged(cmd, log_path, cwd=p.dir, timeout=timeout, echo=echo)
    if OUT.dry_run:
        if a.json:
            OUT.result({"ok": True, "dry_run": True, "kind": kind, "command": cmd, "log": log_path, "exit_code": EXIT_OK})
        return EXIT_OK
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            log_lines = f.read().splitlines()
    except (OSError, IOError) as exc:
        # never "no issue" for a log that cannot be read
        return _check_finish(p, a, kind, {"reason": "the log of this run could not be read (%s), so its result "
                                                    "is not known" % exc, "command": cmd, "tool_exit_code": rc,
                                          "timed_out": timed_out, "log": log_path, "issues": []},
                             EXIT_TIMEOUT if timed_out else EXIT_FAIL)
    issues = parse_build_issues(log_lines, p.dir, bases)
    now = round(time.time(), 3)
    for i in issues:
        i["seen_ts"] = now
    doc = {"target": tname, "platform": plat, "config": config, "analyzer": analyzer, "modules": sorted(modules)}
    carried = _carried_findings(p, doc, issues, log_lines) if kind == "analyze" else []
    issues += carried
    if kind == "analyze" and not timed_out and rc == 0:
        _keep_analyze_state(p, doc, issues)     # a run that broke or was cut short proves nothing new
    mine = [i for i in issues if i["in_project"]]
    errors = len([i for i in issues if i["severity"] == "error"])
    my_warnings = len([i for i in mine if i["severity"] == "warning"])
    bad_arg = next((i["message"] for i in issues if re.search(r"invalid argument|unknown argument|unrecognized "
                                                              r"(?:option|argument)", i["message"], re.I)), None)
    if timed_out:
        code, reason = EXIT_TIMEOUT, "timed out after %ds" % timeout
    elif bad_arg and rc != 0:
        code, reason = EXIT_FAIL, ("this engine's UnrealBuildTool does not take one of the options of this check "
                                   "(%s); see the log" % bad_arg[:200])
    elif errors:
        # an error line fails the check whatever the tool's exit code says (a wrapper script can lose it)
        code, reason = EXIT_FAIL, "%d error(s)" % errors
    elif rc != 0:
        code, reason = EXIT_FAIL, (
            "%d warning(s), which this check counts as errors, as a build does" % len(issues) if issues and
            kind == "headers" else "UnrealBuildTool ended with exit code %s and no error line uak can read; see "
                                   "the log" % rc)
    elif kind == "analyze" and my_warnings:
        code, reason = EXIT_FAIL, "%d finding(s) in the project's files" % my_warnings
        if carried:
            reason += (" (%d of them from an earlier run: their files were not compiled again and are as they "
                       "were)" % len(carried))
    else:
        code, reason = EXIT_OK, {"headers": "the header tool found nothing wrong",
                                 "includes": "every file compiles on its own includes",
                                 "analyze": "no finding in the project's files"}[kind]
        if kind != "analyze" and my_warnings:
            reason += " (%d warning(s) in the project's files)" % my_warnings
        if bad_arg:
            reason += "; UnrealBuildTool said of one option: %s" % bad_arg[:160]
    shown_issues = sorted(issues, key=lambda i: (not i["in_project"], i["severity"] != "error"))
    doc.update({"reason": reason, "command": cmd, "tool_exit_code": rc, "timed_out": timed_out, "log": log_path,
                "errors": errors, "warnings": len(issues) - errors, "in_project": len(mine),
                "carried": len(carried), "issues": shown_issues[:CHECK_ISSUES_MAX],
                "issues_dropped": max(0, len(shown_issues) - CHECK_ISSUES_MAX)})
    return _check_finish(p, a, kind, doc, code)


_VALIDATION_LINE_RX = _rx(r"^(?:\[[^\]]*\])*\s*(?P<cat>\w+): (?:(?P<sev>Error|Warning|Display|Log|Verbose): )?(?P<msg>.*)$")
_VALIDATION_CATS = ("logcontentvalidation", "assetcheck", "logassetcheck", "logdatavalidation")
_VALIDATION_COUNTS_RX = _rx(r"Files Checked:\s*(\d+).*?Passed:\s*(\d+).*?Failed:\s*(\d+)", re.I)
_ASSET_PATH_RX = _rx(r"(/[A-Za-z0-9_]+(?:/[A-Za-z0-9_.+-]*[A-Za-z0-9_])+)")


def parse_validation_log(lines):
    """What a Data Validation run says in the editor's log: {"issues": [{"severity", "category", "asset", "message",
    "validation": bool}], "summary": [the validation's own closing lines], "checked", "failed" (its own counts, None
    when it names none), "said_failed" (it wrote "Data validation FAILED"), "no_commandlet"}. Lines of the
    validation's own log categories are its findings (with or without a word for how grave: the closing lines have
    none); the errors of other categories (an asset that does not load, a missing file) are kept too, marked
    validation: False."""
    issues, summary, seen, missing = [], [], set(), False
    checked = failed = None
    said_failed = False
    for raw in lines:
        line = raw.rstrip("\r\n")
        if "looked like a commandlet, but we could not find the class" in line or \
                ("DataValidation" in line and "Can't find" in line and "ommandlet" in line):
            missing = True
        m = _VALIDATION_LINE_RX.match(line)
        if not m:
            continue
        cat, sev, msg = m.group("cat"), (m.group("sev") or "").lower(), m.group("msg").strip()
        own = cat.lower() in _VALIDATION_CATS or "validat" in cat.lower()
        if sev not in ("error", "warning"):
            if not own:
                continue
            counts = _VALIDATION_COUNTS_RX.search(msg)
            if counts:
                checked, failed = int(counts.group(1)), int(counts.group(3))
            if re.search(r"data validation failed", msg, re.I):
                said_failed = True
            if re.search(r"\b(validat\w*|succe\w+|fail\w*|checked|assets?)\b", msg, re.I) and \
                    not msg.lower().startswith(("validating ", "validated asset")) and msg[:300] not in summary:
                summary.append(msg[:300])
            continue
        if sev == "warning" and not own:
            continue
        key = (cat, sev, msg)
        if key in seen:
            continue
        seen.add(key)
        asset = _ASSET_PATH_RX.search(msg)
        issues.append({"severity": sev, "category": cat, "asset": asset.group(1) if asset else "",
                       "message": msg[:1000], "validation": own})
    return {"issues": issues, "summary": summary[-12:], "no_commandlet": missing, "checked": checked,
            "failed": failed, "said_failed": said_failed}


def _headless_guard(p, a, what):
    """The same rule as `uak test` and `uak py`: no second editor beside the open one, unless --force."""
    st = editor_state(p)
    if st.running and not a.force and not OUT.dry_run:
        who = " (pid %s)" % ", ".join(str(x) for x in st.pids) if st.pids else ""
        raise UakError("the editor has this project open%s, so uak does not start a headless editor beside it (a "
                       "second instance loads the same packages and rewrites the user's Saved/Config on exit)" % who,
                       EXIT_USAGE, hint="%s, close the editor (`uak editor close`, or ask the human if unsaved), or "
                                        "pass --force to run a second, isolated editor instance anyway." % what)


def _check_assets(ctx, a, p):
    _headless_guard(p, a, "In the open editor the same check is Tools > Validate Data (or right-click a folder > "
                          "Validate Assets in Folder)")
    _check_started(p, "assets")
    e = ctx.engine()
    editor_cmd = e.require(e.editor(cmd=True), "Editor (Cmd) binary")
    if not OUT.dry_run and not p.plugins(e.root).is_enabled("DataValidation"):
        OUT.warn("the Data Validation plugin does not look enabled for this project; the commandlet will not be "
                 "found without it")
    run_dir = _new_run_dir(check_dir(p), make=not OUT.dry_run)
    log_path = os.path.join(run_dir, "assets.log")
    # -stdout -FullStdOutLogOutput: the whole log on the output this check reads (the validation's closing lines
    # are plain log lines, which the editor does not print otherwise)
    cmd = [editor_cmd, p.uproject, "-run=DataValidation", "-unattended", "-nopause", "-nosplash", "-nullrhi",
           "-nosound", "-stdout", "-FullStdOutLogOutput"]
    isolated = TEST_USERDIR_ISOLATION and not a.shared_saved
    if isolated:
        if not OUT.dry_run:
            ensure_dir(_isolated_userdir(p))
        cmd.extend(_isolation_args(p))
    timeout = a.timeout or CHECK_TIMEOUTS["assets"]
    OUT.info("Checking assets: %s (timeout %ds). No asset is saved or changed." % (CHECK_WHAT["assets"], timeout))
    started = time.time()
    rc, timed_out = run_logged(cmd, log_path, cwd=p.dir, timeout=timeout, echo=lambda line: False)
    if OUT.dry_run:
        if a.json:
            OUT.result({"ok": True, "dry_run": True, "kind": "assets", "command": cmd, "log": log_path, "exit_code": EXIT_OK})
        return EXIT_OK
    lines, unread = [], None
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except (OSError, IOError) as exc:
        unread = str(exc)
    # the editor's own log file of this run, where it is this run's (a headless run with a Saved/ of its own)
    own_log = os.path.join(_isolated_userdir(p), "Saved", "Logs", p.name + ".log") if isolated else None
    try:
        if own_log and os.path.getmtime(own_log) >= started - 2:
            with open(own_log, "r", encoding="utf-8", errors="replace") as f:
                lines += f.read().splitlines()
    except (OSError, IOError):
        pass
    parsed = parse_validation_log(lines)
    issues = sorted(parsed["issues"], key=lambda i: (not i["validation"], i["severity"] != "error"))
    found = [i for i in issues if i["validation"]]
    errors = len([i for i in found if i["severity"] == "error"])
    other = len(issues) - len(found)
    if timed_out:
        code, reason = EXIT_TIMEOUT, "timed out after %ds" % timeout
    elif unread is not None:
        code, reason = EXIT_FAIL, "the log of this run could not be read (%s), so its result is not known" % unread
    elif parsed["no_commandlet"]:
        code, reason = EXIT_FAIL, ("this editor has no Data Validation commandlet (enable the Data Validation "
                                   "plugin in the project: Edit > Plugins)")
    elif errors or parsed["failed"] or parsed["said_failed"]:
        code, reason = EXIT_FAIL, ("%s asset(s) failed the validation" % parsed["failed"] if parsed["failed"] else
                                   "%d error line(s) of the validation" % errors if errors else
                                   "the validation says it failed; see the log")
    elif rc != 0:
        code, reason = EXIT_FAIL, ("the editor ended with exit code %s%s; see the log"
                                   % (rc, " and %d other error line(s)" % other if other else ""))
    else:
        code, reason = EXIT_OK, "the validation found no error"
        if parsed["checked"] is not None:
            reason += " (%d asset(s) checked)" % parsed["checked"]
        else:
            reason += " (it did not say how many assets it checked: see the log if that matters)"
        if len(found) - errors:
            reason += "; %d warning(s)" % (len(found) - errors)
        if other:
            reason += "; %d error line(s) of other parts of the editor are listed" % other
    doc = {"reason": reason, "command": cmd, "tool_exit_code": rc, "timed_out": timed_out, "log": log_path,
           "errors": errors, "warnings": len(found) - errors, "other_errors": other,
           "assets_checked": parsed["checked"], "assets_failed": parsed["failed"],
           "issues": issues[:CHECK_ISSUES_MAX], "issues_dropped": max(0, len(issues) - CHECK_ISSUES_MAX),
           "summary": parsed["summary"],
           "note": "By default only validators written in C++ run (Epic's documentation); a project's Blueprint or "
                   "Python validators run where the project has set that up."}
    return _check_finish(p, a, "assets", doc, code)


REFS_MARKER = "UAK_REFS_RESULT "
REFS_LIMIT = 300                # rows of each list kept in the result file
_REFS_SCRIPT = r"""
import json
import unreal

OUT_FILE = %(out)s
ROOT = %(root)s
ONE = %(one)s
LIMIT = %(limit)d
SKIP = ("/Script/", "/Temp/", "/Memory/", "/Engine/Transient")

reg = unreal.AssetRegistryHelpers.get_asset_registry()
scan_errors = []
for wait in ("search_all_assets", "wait_for_completion"):
    try:
        getattr(reg, wait)(True) if wait == "search_all_assets" else getattr(reg, wait)()
    except Exception as exc:
        scan_errors.append("%%s: %%s" %% (wait, exc))
try:
    OPT = unreal.AssetRegistryDependencyOptions(include_soft_package_references=True,
                                                include_hard_package_references=True,
                                                include_searchable_names=False,
                                                include_soft_management_references=False,
                                                include_hard_management_references=False)
except Exception:
    OPT = unreal.AssetRegistryDependencyOptions()
_there = {}


def names(values):
    return sorted(set(str(v) for v in (values or [])))


def there(package):
    if package not in _there:
        ok = None
        try:
            ok = bool(reg.get_assets_by_package_name(package))
        except Exception:
            ok = None
        if not ok:
            try:
                ok = bool(unreal.EditorAssetLibrary.does_asset_exist(package))
            except Exception:
                ok = True if ok is None else ok      # cannot tell: never called missing
        _there[package] = ok
    return _there[package]


def missing_of(package):
    return [d for d in names(reg.get_dependencies(package, OPT)) if not d.startswith(SKIP) and not there(d)]


def package_of(text):
    text = str(text or "").strip()
    if "'" in text:
        text = text.split("'")[1]
    return text.split(".")[0].split(":")[0]


def class_filter(name, module):
    kw = dict(package_paths=[ROOT], recursive_paths=True)
    if hasattr(unreal, "TopLevelAssetPath"):
        try:
            return unreal.ARFilter(class_paths=[unreal.TopLevelAssetPath(module, name)], **kw)
        except Exception:
            pass
    return unreal.ARFilter(class_names=[name], **kw)


doc = {"root": ROOT, "scan_errors": scan_errors}
if ONE:
    pkg = package_of(ONE)
    doc["asset"] = pkg
    doc["exists"] = there(pkg)
    doc["referencers"] = names(reg.get_referencers(pkg, OPT))
    doc["dependencies"] = names(reg.get_dependencies(pkg, OPT))
    doc["dependencies_missing"] = missing_of(pkg) if doc["exists"] else []
else:
    redirectors = []
    for ad in reg.get_assets(class_filter("ObjectRedirector", "/Script/CoreUObject")) or []:
        pkg = str(ad.package_name)
        target, known = None, False
        try:
            raw_tag = ad.get_tag_value("DestinationObject")
            if isinstance(raw_tag, (tuple, list)) and len(raw_tag) >= 2:
                known = bool(raw_tag[0])
                target = raw_tag[1] if known else None
            else:
                target = raw_tag
                known = target is not None
        except Exception:
            target = None
        target_pkg = package_of(target) if target else ""
        if target_pkg in ("None", "none"):
            target_pkg = ""                 # a redirector that points at nothing
        users = names(reg.get_referencers(pkg, OPT))
        redirectors.append({"path": pkg, "target": target_pkg,
                            "target_exists": there(target_pkg) if target_pkg else (False if known else None),
                            "referencer_count": len(users), "referencers": users[:20]})
    redirectors.sort(key=lambda r: (r["target_exists"] is not False, -r["referencer_count"], r["path"]))
    packages = set()
    try:
        path_assets = reg.get_assets_by_path(ROOT, recursive=True) or []
    except TypeError:
        path_assets = reg.get_assets_by_path(ROOT, True) or []
    for ad in path_assets:
        packages.add(str(ad.package_name))
    redirector_names = set(r["path"] for r in redirectors)
    missing = []
    for pkg in sorted(packages):
        if pkg in redirector_names:
            continue
        gone = missing_of(pkg)
        if gone:
            missing.append({"package": pkg, "missing": gone[:20]})
    doc["assets"] = len(packages)
    doc["redirectors_total"] = len(redirectors)
    doc["redirectors_broken"] = len([r for r in redirectors if r["target_exists"] is False])
    doc["redirectors_in_use"] = len([r for r in redirectors if r["referencer_count"]])
    doc["redirectors"] = redirectors[:LIMIT]
    doc["missing_total"] = len(missing)
    doc["missing"] = missing[:LIMIT]
with open(OUT_FILE, "w", encoding="utf-8") as f:
    json.dump(doc, f)
print("%(marker)s" + OUT_FILE)
"""


def refs_script(out_file, root, one, limit=REFS_LIMIT):
    return _REFS_SCRIPT % {"out": json.dumps(out_file), "root": json.dumps(root), "one": json.dumps(one or ""),
                           "limit": limit, "marker": REFS_MARKER}


def _refs_print(doc):
    if doc.get("asset"):
        OUT.text("%s%s" % (doc["asset"], "" if doc.get("exists") else "   (NOT in the asset registry)"))
        for key, title in (("referencers", "Used by"), ("dependencies", "Uses"),
                           ("dependencies_missing", "Uses, but NOT there")):
            rows = doc.get(key) or []
            OUT.text("%s (%d)%s" % (title, len(rows), ":" if rows else ""))
            for r in rows[:80]:
                OUT.text("  " + str(r))
            if len(rows) > 80:
                OUT.text("  ... and %d more (all of them are in the result file)" % (len(rows) - 80))
        return
    OUT.text("%s assets under %s; %s redirector(s): %s broken (their target is not there), %s still used by assets"
             % (doc.get("assets", "?"), doc.get("root"), doc.get("redirectors_total", 0),
                doc.get("redirectors_broken", 0), doc.get("redirectors_in_use", 0)))
    for r in (doc.get("redirectors") or [])[:40]:
        state = ("BROKEN" if r.get("target_exists") is False else "in use" if r.get("referencer_count") else
                 "unused")
        OUT.text("  %-7s %s -> %s%s" % (state, r.get("path"), r.get("target") or "(nothing)",
                                         "   used by %d" % r["referencer_count"] if r.get("referencer_count")
                                         else ""))
    OUT.text("%s asset(s) point at a package that is not in the asset registry%s"
             % (doc.get("missing_total", 0), ":" if doc.get("missing") else ""))
    for m in (doc.get("missing") or [])[:40]:
        OUT.text("  %s -> %s" % (m.get("package"), ", ".join(str(x) for x in m.get("missing") or [])))
    if doc.get("redirectors_total"):
        OUT.text("uak does not fix redirectors (that rewrites and checks out assets). A human does it in the "
                 "editor: Content Browser, right-click the folder, Fix Up Redirectors (UE 5.x: Update Redirector "
                 "References).")


def _refs_report(out_file, one):
    """The report file the script wrote, with its fields made the kinds the rest expects; None when it is not one."""
    report = load_json_or(out_file, None)
    if not isinstance(report, dict):
        return None

    def rows(key):
        return [r for r in report.get(key) or [] if isinstance(r, (dict, str))] \
            if isinstance(report.get(key), list) else []

    def number(key):
        v = report.get(key)
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
    if one:
        if not isinstance(report.get("asset"), str):
            return None
        return {"asset": report["asset"], "exists": report.get("exists") is True,
                "referencers": [str(x) for x in rows("referencers")],
                "dependencies": [str(x) for x in rows("dependencies")],
                "dependencies_missing": [str(x) for x in rows("dependencies_missing")],
                "scan_errors": [str(x) for x in rows("scan_errors")]}
    if "assets" not in report:
        return None
    return {"assets": number("assets"), "redirectors_total": number("redirectors_total"),
            "redirectors_broken": number("redirectors_broken"), "redirectors_in_use": number("redirectors_in_use"),
            "redirectors": [r for r in rows("redirectors") if isinstance(r, dict)],
            "missing_total": number("missing_total"), "missing": [r for r in rows("missing") if isinstance(r, dict)],
            "scan_errors": [str(x) for x in rows("scan_errors")]}


def _check_refs(ctx, a, p):
    root = (a.path or "/Game").rstrip("/") or "/Game"
    if not root.startswith("/"):
        raise UakError("--path is a content path such as /Game or /Game/Characters, not %s" % root, EXIT_USAGE)
    one = (a.asset or "").strip()
    if one and not one.startswith("/"):
        raise UakError("name the asset by its content path, such as /Game/Characters/BP_Hero, not %s" % one,
                       EXIT_USAGE)
    # one asset's users is a lookup, not the project's verdict: it has a result file of its own
    name = "refs-asset" if one else "refs"
    live = False
    if not OUT.dry_run:
        st = editor_state(p)
        live = bool(st.running and p.editor_link == "bridge" and not a.force)
        if not live:
            _headless_guard(p, a, "With the native editor link, ask the editor through its own asset tools")
    _check_started(p, "refs", name)
    run_dir = _new_run_dir(check_dir(p), make=not OUT.dry_run)
    out_file = os.path.join(run_dir, "refs.json")
    code_text = refs_script(out_file, root, one)
    OUT.info("Checking references: %s%s" % (CHECK_WHAT["refs"], " (in the open editor, which does not answer while "
                                                               "the report runs)" if live else ""))
    doc = {"root": root, "mode": "live" if live else "headless"}
    failed = None
    if live:
        text, is_error, _spec, _res = _live_tool_run(ctx, a, "python", code_text, "Python")
        if OUT.dry_run:
            if a.json:
                OUT.result({"ok": True, "dry_run": True, "kind": "refs", "mode": "live", "root": root,
                            "exit_code": EXIT_OK})
            return EXIT_OK
        # the report file is the proof (the link does not always hand back what the script printed)
        if is_error or not os.path.isfile(out_file):
            failed = ("the editor's Python did not finish the report (on a large project the link's time limit can "
                      "end the wait before the report is done: try one folder with --path, or run it with the editor "
                      "closed): %s" % ((text or "").strip()[-400:] or "no text"))
    else:
        if a.timeout is None:
            a.timeout = CHECK_TIMEOUTS["refs"]
        r = _py_headless_run(ctx, a, code_text, log_name="check-refs", echo=lambda line: False,
                             command="check refs")
        if OUT.dry_run:
            if a.json:
                OUT.result({"ok": True, "dry_run": True, "kind": "refs", "mode": "headless", "root": root,
                            "log": r["log"], "exit_code": EXIT_OK})
            return EXIT_OK
        doc["log"] = r["log"]
        if r["code"] != EXIT_OK and not os.path.isfile(out_file):
            failed = ("timed out" if r["timed_out"] else
                      "the headless editor's Python failed (editor exit code %s); see the log" % r["rc"])
    report = None
    if failed is None:
        report = _refs_report(out_file, one)
        if report is None:
            failed = "the report file was not written, or is not a report (%s)" % out_file
    if failed is not None:
        return _check_finish(p, a, "refs", dict(doc, reason=failed), EXIT_FAIL, name)
    doc.update(report)
    if one:
        gone = doc["dependencies_missing"]
        if not doc["exists"]:
            code, reason = EXIT_FAIL, "%s is not in the asset registry" % doc["asset"]
        elif gone:
            code, reason = EXIT_FAIL, "it uses %d package(s) that are not there" % len(gone)
        else:
            code, reason = EXIT_OK, ("used by %d, uses %d; nothing it uses is missing"
                                     % (len(doc["referencers"]), len(doc["dependencies"])))
    else:
        broken, missing = doc["redirectors_broken"], doc["missing_total"]
        if not doc["assets"]:
            # a folder that is not there (a typing mistake) or an asset registry that was not read: never "all fine"
            code, reason = EXIT_FAIL, ("no asset was found under %s: check the path%s"
                                       % (root, "; the asset registry said: " + "; ".join(doc["scan_errors"])[:300]
                                          if doc["scan_errors"] else ""))
        elif broken or missing:
            code, reason = EXIT_FAIL, ("%d broken redirector(s), %d asset(s) with a reference to a package that is "
                                       "not there" % (broken, missing))
        else:
            code, reason = EXIT_OK, "no broken redirector and no reference to a missing package"
            if doc["redirectors_in_use"]:
                reason += " (%d redirector(s) are still used: a human can fix them up)" % doc["redirectors_in_use"]
    return _check_finish(p, a, "refs", dict(doc, reason=reason), code, name)


_EDITOR_CLOSE_MARKER = "__UAK_EDITOR_CLOSE__:"

_EDITOR_SAFE_CLOSE_PY = """import json, unreal

def _pkg_names(items):
    out = []
    for item in (items or []):
        name = ""
        for fn in ("get_path_name", "get_name"):
            if hasattr(item, fn):
                try:
                    name = str(getattr(item, fn)())
                    if name:
                        break
                except Exception:
                    pass
        out.append(name or str(item))
    return out

pie = None
sub_le = None
if hasattr(unreal, "get_editor_subsystem") and hasattr(unreal, "LevelEditorSubsystem"):
    try:
        sub_le = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    except Exception:
        sub_le = None
if sub_le is not None and hasattr(sub_le, "is_in_play_in_editor"):
    try:
        pie = bool(sub_le.is_in_play_in_editor())
    except Exception:
        pie = None
if pie is None and hasattr(unreal, "EditorLevelLibrary") and hasattr(unreal.EditorLevelLibrary, "get_pie_worlds"):
    try:
        pie = len(unreal.EditorLevelLibrary.get_pie_worlds(False) or []) > 0
    except Exception:
        pie = None
if pie is None:
    _ues = None
    if hasattr(unreal, "get_editor_subsystem") and hasattr(unreal, "UnrealEditorSubsystem"):
        try:
            _ues = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        except Exception:
            _ues = None
    for _owner in (_ues, getattr(unreal, "EditorLevelLibrary", None)):
        if _owner is not None and hasattr(_owner, "get_game_world"):
            try:
                pie = _owner.get_game_world() is not None
                break
            except Exception:
                pass

current_map = ""
world = None
if hasattr(unreal, "get_editor_subsystem") and hasattr(unreal, "UnrealEditorSubsystem"):
    try:
        _ues2 = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        if _ues2 is not None and hasattr(_ues2, "get_editor_world"):
            world = _ues2.get_editor_world()
    except Exception:
        world = None
if world is None and hasattr(unreal, "EditorLevelLibrary") and hasattr(unreal.EditorLevelLibrary, "get_editor_world"):
    try:
        world = unreal.EditorLevelLibrary.get_editor_world()
    except Exception:
        world = None
if world is not None:
    try:
        _pkg = str(world.get_path_name()).split(".", 1)[0]
        if _pkg.startswith("/") and not _pkg.startswith(("/Temp/", "/Engine/Transient")):
            current_map = _pkg
    except Exception:
        pass

_utils = getattr(unreal, "EditorLoadingAndSavingUtils", None)
if _utils is None or not hasattr(_utils, "get_dirty_content_packages") or not hasattr(_utils, "get_dirty_map_packages"):
    _out = {"ok": False, "reason": "dirty_api_missing", "map": current_map}
else:
    try:
        _dirty_content = _pkg_names(_utils.get_dirty_content_packages())
        _dirty_maps = _pkg_names(_utils.get_dirty_map_packages())
    except Exception as _exc:
        _out = {"ok": False, "reason": "dirty_check_error", "error": str(_exc), "map": current_map}
    else:
        if pie:
            _out = {"ok": False, "reason": "pie_running", "pie_running": True,
                    "dirty_content": _dirty_content, "dirty_maps": _dirty_maps, "map": current_map}
        elif _dirty_content or _dirty_maps:
            _out = {"ok": False, "reason": "dirty", "pie_running": False,
                    "dirty_content": _dirty_content, "dirty_maps": _dirty_maps, "map": current_map}
        else:
            _quitted = False
            _syslib = getattr(unreal, "SystemLibrary", None)
            try:
                if _syslib is not None and hasattr(_syslib, "quit_editor"):
                    _syslib.quit_editor()
                    _quitted = True
                elif _syslib is not None and hasattr(_syslib, "execute_console_command") and world is not None:
                    _syslib.execute_console_command(world, "QUIT_EDITOR")
                    _quitted = True
            except Exception as _qexc:
                _out = {"ok": False, "reason": "quit_error", "error": str(_qexc), "map": current_map}
            else:
                _out = {"ok": True, "reason": "clean", "quitted": _quitted, "pie_running": False,
                        "dirty_content": [], "dirty_maps": [], "map": current_map}

_line = "__UAK_EDITOR_CLOSE__:" + json.dumps(_out)
print(_line)
_line
"""


def _parse_editor_close_output(text):
    """Parse the JSON payload emitted by _EDITOR_SAFE_CLOSE_PY, or None."""
    if not text:
        return None
    for line in reversed(str(text).splitlines()):
        idx = line.find(_EDITOR_CLOSE_MARKER)
        if idx >= 0:
            raw = line[idx + len(_EDITOR_CLOSE_MARKER):].strip()
            try:
                data = json.loads(raw)
                if isinstance(data, dict):
                    return data
            except ValueError:
                pass
    return None


def _format_dirty_packages(dirty_maps, dirty_content, limit=12):
    items = [("map " + m) for m in (dirty_maps or [])] + list(dirty_content or [])
    if len(items) <= limit:
        return ", ".join(items)
    return "%s ... and %d more" % (", ".join(items[:limit]), len(items) - limit)


def _win_close_editor_window(pid, project_name=""):
    """Windows only: post polite WM_CLOSE (same as clicking X) to the main editor window of `pid`.
    Never force-kills; refuses if the window is already disabled by a modal dialog.
    Returns (status, hwnd) where status is 'sent', 'dialog_open', 'no_window', 'post_failed', or 'unsupported'."""
    if not IS_WINDOWS:
        return "unsupported", None
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        enum_cb_t = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        u32.EnumWindows.argtypes = [enum_cb_t, ctypes.c_void_p]
        u32.EnumWindows.restype = ctypes.c_int
        u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
        u32.GetWindowThreadProcessId.restype = wintypes.DWORD
        u32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        u32.IsWindowVisible.restype = ctypes.c_int
        u32.IsWindowEnabled.argtypes = [ctypes.c_void_p]
        u32.IsWindowEnabled.restype = ctypes.c_int
        u32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        u32.GetWindow.restype = ctypes.c_void_p
        u32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
        u32.GetWindowTextLengthW.restype = ctypes.c_int
        u32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
        u32.GetWindowTextW.restype = ctypes.c_int
        u32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        u32.PostMessageW.restype = ctypes.c_int

        target = int(pid)
        candidates = []

        def _cb(hwnd, _lparam):
            wpid = wintypes.DWORD(0)
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
            if wpid.value != target:
                return 1
            if not u32.IsWindowVisible(hwnd):
                return 1
            if u32.GetWindow(hwnd, 4):  # GW_OWNER: skip owned dialogs/popups
                return 1
            n = u32.GetWindowTextLengthW(hwnd)
            title = ""
            if n > 0:
                buf = ctypes.create_unicode_buffer(n + 1)
                u32.GetWindowTextW(hwnd, buf, n + 1)
                title = buf.value
            candidates.append((hwnd, title, bool(u32.IsWindowEnabled(hwnd))))
            return 1

        cb = enum_cb_t(_cb)
        u32.EnumWindows(cb, 0)
        if not candidates:
            return "no_window", None
        proj_low = (project_name or "").lower()

        def _score(item):
            _h, title, _en = item
            low = title.lower()
            hit = 2 if ("unreal editor" in low or (proj_low and proj_low in low)) else (1 if low else 0)
            return (hit, len(title))

        hwnd, _title, enabled = max(candidates, key=_score)
        if not enabled:
            return "dialog_open", hwnd
        if not u32.PostMessageW(hwnd, 0x0010, 0, 0):  # WM_CLOSE
            return "post_failed", hwnd
        return "sent", hwnd
    except Exception:
        return "post_failed", None


def _win_hwnd_dialog_blocked(hwnd):
    """Windows only: True when `hwnd` is still visible yet disabled (e.g. Unreal's Save Content modal dialog)."""
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        import ctypes
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.IsWindow.argtypes = [ctypes.c_void_p]
        u32.IsWindow.restype = ctypes.c_int
        u32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        u32.IsWindowVisible.restype = ctypes.c_int
        u32.IsWindowEnabled.argtypes = [ctypes.c_void_p]
        u32.IsWindowEnabled.restype = ctypes.c_int
        return bool(u32.IsWindow(hwnd) and u32.IsWindowVisible(hwnd) and not u32.IsWindowEnabled(hwnd))
    except Exception:
        return False


def _wait_editor_exit(pids, timeout, main_hwnd=None, poll=0.5, dialog_grace=6.0):
    """Wait until all `pids` exit cleanly (never force-kills). Returns 'closed', 'dialog_open', or 'timeout'."""
    if not pids:
        return "closed"
    deadline = time.time() + max(0.1, float(timeout))
    dialog_since = None
    while True:
        if not any(pid_alive(pid) for pid in pids):
            time.sleep(min(0.5, float(poll)))
            return "closed"
        if main_hwnd is not None:
            if _win_hwnd_dialog_blocked(main_hwnd):
                if dialog_since is None:
                    dialog_since = time.time()
                elif time.time() - dialog_since >= dialog_grace:
                    return "dialog_open"
            else:
                dialog_since = None
        if time.time() >= deadline:
            return "timeout"
        time.sleep(poll)


_EDITOR_SAVE_MARKER = "__UAK_EDITOR_SAVE__:"

_EDITOR_DIRTY_INSPECT_PY = """import json, unreal

def _pkg_names(items):
    out = []
    for item in (items or []):
        name = ""
        for fn in ("get_path_name", "get_name"):
            if hasattr(item, fn):
                try:
                    name = str(getattr(item, fn)())
                    if name:
                        break
                except Exception:
                    pass
        if name:
            out.append(name.split(".", 1)[0])
    return out

pie = None
sub_le = None
if hasattr(unreal, "get_editor_subsystem") and hasattr(unreal, "LevelEditorSubsystem"):
    try:
        sub_le = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    except Exception:
        sub_le = None
if sub_le is not None and hasattr(sub_le, "is_in_play_in_editor"):
    try:
        pie = bool(sub_le.is_in_play_in_editor())
    except Exception:
        pie = None
if pie is None and hasattr(unreal, "EditorLevelLibrary") and hasattr(unreal.EditorLevelLibrary, "get_pie_worlds"):
    try:
        pie = len(unreal.EditorLevelLibrary.get_pie_worlds(False) or []) > 0
    except Exception:
        pie = None
if pie is None:
    _ues = None
    if hasattr(unreal, "get_editor_subsystem") and hasattr(unreal, "UnrealEditorSubsystem"):
        try:
            _ues = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        except Exception:
            _ues = None
    for _owner in (_ues, getattr(unreal, "EditorLevelLibrary", None)):
        if _owner is not None and hasattr(_owner, "get_game_world"):
            try:
                pie = _owner.get_game_world() is not None
                break
            except Exception:
                pass

_utils = getattr(unreal, "EditorLoadingAndSavingUtils", None)
if _utils is None or not hasattr(_utils, "get_dirty_content_packages") or not hasattr(_utils, "get_dirty_map_packages"):
    _out = {"ok": False, "reason": "dirty_api_missing", "pie_running": bool(pie)}
else:
    try:
        _dc = _pkg_names(_utils.get_dirty_content_packages())
        _dm_all = _pkg_names(_utils.get_dirty_map_packages())
    except Exception as _exc:
        _out = {"ok": False, "reason": "dirty_check_error", "error": str(_exc), "pie_running": bool(pie)}
    else:
        _dm, _trans = [], []
        for _m in _dm_all:
            if _m.startswith(("/Temp/", "/Engine/Transient")):
                _trans.append(_m)
            else:
                _dm.append(_m)
        _out = {"ok": True, "pie_running": bool(pie), "dirty_content": _dc,
                "dirty_maps": _dm, "transient_maps": _trans}

_line = "__UAK_EDITOR_SAVE__:" + json.dumps(_out)
print(_line)
_line
"""


def _editor_save_packages_py(targets, save_all=True):
    """Build editor Python code that re-checks PIE, saves only `targets` (already backed up), and verifies dirty state."""
    return (
        "import json, unreal\n"
        "_TARGETS = " + json.dumps(list(targets)) + "\n"
        "_SAVE_ALL = " + ("True" if save_all else "False") + "\n"
        "def _pkg_name(item):\n"
        "    for fn in ('get_path_name', 'get_name'):\n"
        "        if hasattr(item, fn):\n"
        "            try:\n"
        "                v = str(getattr(item, fn)())\n"
        "                if v:\n"
        "                    return v.split('.', 1)[0]\n"
        "            except Exception:\n"
        "                pass\n"
        "    return str(item).split('.', 1)[0]\n"
        "pie = False\n"
        "if hasattr(unreal, 'get_editor_subsystem') and hasattr(unreal, 'LevelEditorSubsystem'):\n"
        "    try:\n"
        "        _le = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)\n"
        "        if _le is not None and hasattr(_le, 'is_in_play_in_editor'):\n"
        "            pie = bool(_le.is_in_play_in_editor())\n"
        "    except Exception:\n"
        "        pass\n"
        "if not pie and hasattr(unreal, 'EditorLevelLibrary') and hasattr(unreal.EditorLevelLibrary, 'get_pie_worlds'):\n"
        "    try:\n"
        "        pie = len(unreal.EditorLevelLibrary.get_pie_worlds(False) or []) > 0\n"
        "    except Exception:\n"
        "        pass\n"
        "if pie:\n"
        "    _out = {'ok': False, 'reason': 'pie_running', 'saved': [], 'still_dirty': list(_TARGETS)}\n"
        "else:\n"
        "    _utils = getattr(unreal, 'EditorLoadingAndSavingUtils', None)\n"
        "    _eal = getattr(unreal, 'EditorAssetLibrary', None)\n"
        "    _wanted = set(_TARGETS)\n"
        "    _all_pkgs = []\n"
        "    if _utils is not None:\n"
        "        if hasattr(_utils, 'get_dirty_map_packages'):\n"
        "            _all_pkgs.extend(_utils.get_dirty_map_packages() or [])\n"
        "        if hasattr(_utils, 'get_dirty_content_packages'):\n"
        "            _all_pkgs.extend(_utils.get_dirty_content_packages() or [])\n"
        "    _by_name = {}\n"
        "    for _p in _all_pkgs:\n"
        "        _by_name[_pkg_name(_p)] = _p\n"
        "    _failed = []\n"
        "    try:\n"
        "        if _SAVE_ALL:\n"
        "            _matched = [_by_name[t] for t in _TARGETS if t in _by_name]\n"
        "            if _matched and _utils is not None and hasattr(_utils, 'save_packages'):\n"
        "                _utils.save_packages(_matched, True)\n"
        "            elif _matched and _utils is not None and hasattr(_utils, 'save_dirty_packages'):\n"
        "                _cur_real = set(k for k in _by_name if not k.startswith(('/Temp/', '/Engine/Transient')))\n"
        "                if _cur_real - _wanted:\n"
        "                    _out = {'ok': False, 'reason': 'changed_during_backup', 'saved': [], 'still_dirty': sorted(_cur_real)}\n"
        "                    _line = '__UAK_EDITOR_SAVE__:' + json.dumps(_out)\n"
        "                    print(_line)\n"
        "                    raise SystemExit(0)\n"
        "                _utils.save_dirty_packages(True, True)\n"
        "            elif _matched and _eal is not None and hasattr(_eal, 'save_asset'):\n"
        "                for t in _TARGETS:\n"
        "                    if not _eal.save_asset(t, only_if_is_dirty=True):\n"
        "                        _failed.append(t)\n"
        "        else:\n"
        "            for t in _TARGETS:\n"
        "                if t in _by_name and _utils is not None and hasattr(_utils, 'save_packages'):\n"
        "                    if not _utils.save_packages([_by_name[t]], False):\n"
        "                        _failed.append(t)\n"
        "                elif _eal is not None and hasattr(_eal, 'save_asset'):\n"
        "                    if not _eal.save_asset(t, only_if_is_dirty=False):\n"
        "                        _failed.append(t)\n"
        "                else:\n"
        "                    _failed.append(t)\n"
        "        _rem = set()\n"
        "        if _utils is not None:\n"
        "            if hasattr(_utils, 'get_dirty_map_packages'):\n"
        "                _rem.update(_pkg_name(x) for x in (_utils.get_dirty_map_packages() or []))\n"
        "            if hasattr(_utils, 'get_dirty_content_packages'):\n"
        "                _rem.update(_pkg_name(x) for x in (_utils.get_dirty_content_packages() or []))\n"
        "        _still = [t for t in _TARGETS if t in _rem or t in _failed]\n"
        "        _saved = [t for t in _TARGETS if t not in _still]\n"
        "        _out = {'ok': not _still, 'reason': 'saved' if not _still else 'partial', 'saved': _saved, 'still_dirty': _still}\n"
        "    except SystemExit:\n"
        "        _out = _out\n"
        "    except Exception as _exc:\n"
        "        _out = {'ok': False, 'reason': 'save_error', 'error': str(_exc), 'saved': [], 'still_dirty': list(_TARGETS)}\n"
        "_line = '__UAK_EDITOR_SAVE__:' + json.dumps(_out)\n"
        "print(_line)\n"
        "_line\n"
    )


def _parse_editor_save_output(text):
    """Parse the JSON payload emitted by _EDITOR_DIRTY_INSPECT_PY / _editor_save_packages_py, or None."""
    if not text:
        return None
    for line in reversed(str(text).splitlines()):
        idx = line.find(_EDITOR_SAVE_MARKER)
        if idx >= 0:
            raw = line[idx + len(_EDITOR_SAVE_MARKER):].strip()
            try:
                data = json.loads(raw)
                if isinstance(data, dict):
                    return data
            except ValueError:
                pass
    return None


def _norm_asset_pkg(path):
    """Normalize an Unreal asset/package path to '/Mount/Path' (dropping any '.ObjectName' suffix)."""
    p = str(path or "").strip().replace("\\", "/")
    if not p:
        return ""
    if not p.startswith("/"):
        p = "/" + p
    p = p.split(".", 1)[0]
    while "//" in p:
        p = p.replace("//", "/")
    return p.rstrip("/")


def _resolve_package_disk_file(project, pkg_path):
    """Resolve a UE package path ('/Game/...' or '/PluginName/...') to its existing .uasset/.umap file inside
    `project.dir`, or None if it is transient, does not exist on disk yet, or points outside the project."""
    pkg = _norm_asset_pkg(pkg_path)
    if not pkg or pkg.startswith(("/Temp/", "/Engine/", "/Script/")):
        return None
    parts = [x for x in pkg.split("/") if x]
    if len(parts) < 2 or any(seg in (".", "..") for seg in parts):
        return None
    mount, rest = parts[0], parts[1:]
    if mount.lower() == "game":
        base = os.path.join(project.dir, "Content")
    else:
        plugins = find_uplugins(os.path.join(project.dir, "Plugins"))
        uplugin = next((vp[1] if isinstance(vp, tuple) else vp for kp, vp in plugins.items()
                        if kp.lower() == mount.lower()), None)
        if not uplugin:
            return None
        base = os.path.join(os.path.dirname(uplugin), "Content")
    proj_real = os.path.normcase(os.path.realpath(project.dir))
    for ext in (".uasset", ".umap"):
        cand = os.path.join(base, *rest) + ext
        if os.path.isfile(cand):
            cand_real = os.path.normcase(os.path.realpath(cand))
            if cand_real == proj_real or cand_real.startswith(proj_real + os.sep):
                return cand
    return None


def _editor_save(ctx, a, p, assets=()):
    """Back up existing dirty .uasset/.umap files into AgentKit/.local/backups/ and save unsaved work in the live
    Unreal Editor. Returns (exit_code, result_dict)."""
    timeout = getattr(a, "timeout", None)
    if timeout is not None and timeout <= 0:
        raise UakError("--timeout must be a positive number of seconds", EXIT_USAGE)
    st = editor_state(p)
    if not st.running:
        raise UakError("the editor is not running for this project, so there is nothing open to save", EXIT_USAGE,
                       hint="Start the editor with `uak editor` first.")
    if p.editor_link == "none":
        raise UakError("no editor link is configured (editor.link is 'none' in AgentKit/project.json), so uak cannot "
                       "save assets inside the running editor", EXIT_USAGE,
                       hint="Save in the editor (Ctrl+Shift+S), or re-run AgentKit setup to enable an editor link.")
    explicit = [_norm_asset_pkg(x) for x in (assets or ()) if _norm_asset_pkg(x)]
    if OUT.dry_run:
        what = (", ".join(explicit)) if explicit else "all dirty assets and maps"
        OUT.info("[dry-run] Would snapshot existing dirty files into AgentKit/.local/backups/ and save %s." % what)
        return EXIT_OK, {"ok": True, "dry_run": True, "mode": "explicit" if explicit else "all",
                         "targets": explicit, "saved": [], "backups": [], "exit_code": EXIT_OK}

    call_timeout = timeout or 120
    client = McpClient(p.editor_url, timeout=call_timeout, handshake_timeout=5.0)
    try:
        py_spec = resolve_editor_tool(client, "python")
        if py_spec is not None:
            # 1. Inspect PIE + dirty packages (read-only)
            res1 = invoke_editor_tool(client, py_spec, editor_tool_args(py_spec, "python", _EDITOR_DIRTY_INSPECT_PY),
                                      timeout=min(30, call_timeout))
            text1 = unwrap_return_value(tool_result_text(res1))
            info1 = _parse_editor_save_output(text1)
            if res1.get("isError") or info1 is None:
                raise UakError("could not inspect unsaved changes in the editor (%s)"
                               % (_plain(text1, 200) or "no response"), EXIT_FAIL,
                               hint="Check `uak logs --errors` or save in the editor.")
            if info1.get("pie_running"):
                raise UakError("Play In Editor is active; refusing to save while PIE is running", EXIT_USAGE,
                               hint="Stop Play In Editor first, then run `uak save`.")
            if not info1.get("ok"):
                detail = info1.get("error") or info1.get("reason") or "unknown"
                raise UakError("could not list unsaved packages in this editor (%s)" % detail, EXIT_FAIL,
                               hint="Save in the editor (Ctrl+Shift+S).")
            transient_maps = list(info1.get("transient_maps") or [])
            if explicit:
                targets = explicit
                save_all = False
            else:
                targets = list(info1.get("dirty_maps") or []) + list(info1.get("dirty_content") or [])
                save_all = True
                if not targets:
                    if transient_maps:
                        raise UakError("only transient/untitled map(s) have unsaved changes (%s); save them in the "
                                       "editor to choose a file name" % ", ".join(transient_maps), EXIT_USAGE,
                                       hint="Use File > Save Current Level As in the editor.")
                    OUT.info("No unsaved changes in the editor.")
                    return EXIT_OK, {"ok": True, "already_clean": True, "mode": "all", "saved": [],
                                     "still_dirty": [], "transient_maps": [], "backup_stamp": None, "backups": [],
                                     "new_assets": [], "exit_code": EXIT_OK}

            # 2. Snapshot every existing target .uasset/.umap file on disk BEFORE Unreal writes over it
            to_backup, new_assets = [], []
            for pkg in targets:
                disk = _resolve_package_disk_file(p, pkg)
                if disk:
                    to_backup.append(disk)
                else:
                    new_assets.append(pkg)
            stamp, backups, _keep = _backup_snapshot_files(p, to_backup, note="before uak save")
            if stamp:
                OUT.info("Backed up %d existing file(s) before saving (stamp %s; restore with `uak backup --restore <file> --stamp %s`)."
                         % (len(backups), stamp, stamp))

            # 3. Save only the backed-up/known targets and verify remaining dirty state
            save_py = _editor_save_packages_py(targets, save_all=save_all)
            res2 = invoke_editor_tool(client, py_spec, editor_tool_args(py_spec, "python", save_py),
                                      timeout=call_timeout)
            text2 = unwrap_return_value(tool_result_text(res2))
            info2 = _parse_editor_save_output(text2)
            if res2.get("isError") or info2 is None:
                raise UakError("editor save failed (%s)%s"
                               % (_plain(text2, 200) or "no response",
                                  ("; pre-save backups kept under stamp %s" % stamp) if stamp else ""),
                               EXIT_FAIL)
            if info2.get("reason") == "pie_running":
                raise UakError("Play In Editor started before saving; aborted without saving", EXIT_USAGE)
            if info2.get("reason") == "changed_during_backup":
                raise UakError("new unsaved changes appeared while taking pre-save backups; re-run `uak save` so "
                               "every dirty file is backed up first", EXIT_USAGE)
            saved = list(info2.get("saved") or [])
            still_dirty = list(info2.get("still_dirty") or [])
            ok = bool(info2.get("ok")) and not still_dirty
            out = {"ok": ok, "already_clean": False, "mode": "all" if save_all else "explicit",
                   "saved": saved, "still_dirty": still_dirty, "transient_maps": transient_maps,
                   "backup_stamp": stamp, "backups": backups, "new_assets": new_assets,
                   "exit_code": EXIT_OK if ok else EXIT_FAIL}
            if transient_maps:
                OUT.warn("Skipped unsaved transient/untitled map(s) with no filename yet: %s"
                         % ", ".join(transient_maps))
            if not ok:
                err_extra = info2.get("error") or ""
                why = (", ".join(still_dirty[:10]) + (" ..." if len(still_dirty) > 10 else "")) if still_dirty else err_extra
                raise UakError("some packages could not be saved (%s)%s"
                               % (why or "unknown error",
                                  ("; pre-save backups kept under stamp %s" % stamp) if stamp else ""),
                               EXIT_FAIL,
                               hint="Check if files are read-only / not checked out in Perforce, or check `uak logs --errors`.")
            OUT.info("Saved %d package(s)%s." % (len(saved), (" (pre-save backup stamp: %s)" % stamp) if stamp else ""))
            return EXIT_OK, out

        # No live Python tool (e.g. stock UE 5.8 native MCP)
        if not explicit:
            raise UakError("this editor link (%s) exposes no live editor Python tool, so `uak save` cannot list, "
                           "back up, and save all unsaved packages automatically" % p.editor_link, EXIT_USAGE,
                           hint="Pass explicit asset paths (`uak save /Game/Path/Asset`), switch to AgentKitBridge "
                                "or UE 5.9 (`PythonScriptingTools`), or press Ctrl+Shift+S in the editor.")
        save_spec = resolve_editor_tool(client, "save_assets")
        if save_spec is None:
            raise UakError("the editor MCP server at %s exposes no `save_assets` or Python tool" % p.editor_url,
                           EXIT_ENV, hint="Save in the editor (Ctrl+Shift+S), or switch to AgentKitBridge.")
        to_backup, new_assets = [], []
        for pkg in explicit:
            disk = _resolve_package_disk_file(p, pkg)
            if disk:
                to_backup.append(disk)
            else:
                new_assets.append(pkg)
        stamp, backups, _keep = _backup_snapshot_files(p, to_backup, note="before uak save")
        if stamp:
            OUT.info("Backed up %d existing file(s) before saving (stamp %s)." % (len(backups), stamp))
        props = (save_spec.get("schema") or {}).get("properties") or {}
        arg_sample = editor_tool_args(save_spec, "save_assets", explicit)
        first_key = next(iter(arg_sample), "")
        single_str = isinstance(props.get(first_key), dict) and props[first_key].get("type") == "string"
        if single_str and len(explicit) > 1:
            for pkg in explicit:
                r = invoke_editor_tool(client, save_spec, editor_tool_args(save_spec, "save_assets", [pkg]),
                                       timeout=call_timeout)
                if r.get("isError"):
                    raise UakError("failed to save %s: %s" % (pkg, _plain(tool_result_text(r), 200)), EXIT_FAIL)
        else:
            r = invoke_editor_tool(client, save_spec, arg_sample, timeout=call_timeout)
            if r.get("isError"):
                raise UakError("failed to save assets: %s" % _plain(tool_result_text(r), 200), EXIT_FAIL)
        OUT.info("Saved %d asset(s) via %s%s." % (len(explicit), describe_spec(save_spec),
                                                  (" (pre-save backup stamp: %s)" % stamp) if stamp else ""))
        return EXIT_OK, {"ok": True, "already_clean": False, "mode": "explicit", "saved": explicit,
                         "still_dirty": [], "transient_maps": [], "backup_stamp": stamp, "backups": backups,
                         "new_assets": new_assets, "exit_code": EXIT_OK}
    except McpTimeout:
        raise UakError("editor MCP timed out while saving (a modal dialog or busy editor may be blocking it)",
                       EXIT_USAGE, hint="Check the editor window and retry.")
    except McpUnreachable as exc:
        raise UakError(exc.message, EXIT_ENV, hint=exc.hint or mcp_unreachable_hint(p))
    except McpError as exc:
        raise UakError("editor MCP error while saving: %s" % exc.message, EXIT_FAIL)
    finally:
        client.close()


def cmd_save(ctx, a):
    p = ctx.project()
    _require_game(p, "save")
    code, info = _editor_save(ctx, a, p, assets=getattr(a, "assets", None) or ())
    if a.json:
        OUT.result(info)
    return code


def _editor_close(ctx, a, p, quiet_if_closed=False):
    """Close this project's running Unreal Editor only when no unsaved work or PIE is active. Never force-kills."""
    if getattr(a, "timeout", None) is not None and a.timeout <= 0:
        raise UakError("--timeout must be a positive number of seconds", EXIT_USAGE)
    st = editor_state(p)
    if not st.running:
        if not quiet_if_closed:
            OUT.info("The editor is not running for this project.")
        return EXIT_OK, {"ok": True, "action": "close", "already_closed": True, "closed": False,
                         "map": "", "exit_code": EXIT_OK}
    if OUT.dry_run:
        save_note = "back up and save all unsaved work, then " if getattr(a, "save", False) else ""
        OUT.info("[dry-run] Would %scheck for unsaved changes and close the editor cleanly (pid %s)."
                 % (save_note, ", ".join(str(x) for x in st.pids) or "?"))
        return EXIT_OK, {"ok": True, "action": "close", "dry_run": True, "closed": False,
                         "pids": list(st.pids), "map": "", "exit_code": EXIT_OK}
    if not st.certain:
        raise UakError("an editor process is running (pid %s), but uak could not read its command line to confirm "
                       "it belongs to this project, so it will not close it"
                       % ", ".join(str(x) for x in st.pids), EXIT_USAGE,
                       hint="Ask the human to save and close the editor.")
    if len(st.pids) > 1:
        raise UakError("more than one editor process is running for this project (pids %s), so uak will not close "
                       "them automatically" % ", ".join(str(x) for x in st.pids), EXIT_USAGE,
                       hint="Ask the human to save and close the editors.")

    save_info = None
    if getattr(a, "save", False):
        _sc, save_info = _editor_save(ctx, a, p, assets=())

    # 1. If a live editor Python tool is reachable (Bridge or UE 5.9 PythonScriptingTools), atomically check PIE and
    #    dirty packages on the game thread before closing.
    py_spec_found = False
    close_invoked = False
    before_fatal = log_fatal_line(p, include_headless=False)
    if p.editor_link in ("bridge", "native"):
        client = McpClient(p.editor_url, timeout=15, handshake_timeout=5.0)
        try:
            spec = resolve_editor_tool(client, "python")
            if spec is not None:
                py_spec_found = True
                close_invoked = True
                res = invoke_editor_tool(client, spec, editor_tool_args(spec, "python", _EDITOR_SAFE_CLOSE_PY),
                                         timeout=15)
                text = unwrap_return_value(tool_result_text(res))
                parsed = _parse_editor_close_output(text)
                if res.get("isError") or parsed is None:
                    raise UakError("could not verify unsaved changes in the editor (%s)"
                                   % (_plain(text, 200) or "no response"), EXIT_USAGE,
                                   hint="Ask the human to save and close the editor.")
                reason = parsed.get("reason") or ""
                if reason == "pie_running":
                    raise UakError("Play In Editor is active, so uak did not close the editor", EXIT_USAGE,
                                   hint="Stop Play In Editor (or ask the human to stop PIE, save, and close the editor).")
                if reason == "dirty":
                    listed = _format_dirty_packages(parsed.get("dirty_maps"), parsed.get("dirty_content"))
                    raise UakError("refusing to close the editor because there are unsaved changes: %s" % listed,
                                   EXIT_USAGE,
                                   hint="Run `uak save` (backs up existing files first) or `uak editor close --save`, "
                                        "or ask the human to save/discard those changes.")
                if reason != "clean":
                    detail = parsed.get("error") or reason or "unknown"
                    raise UakError("could not verify unsaved packages in this editor (%s), so uak did not close it"
                                   % detail, EXIT_USAGE,
                                   hint="Ask the human to save and close the editor.")
                saved_map = parsed.get("map") or ""
                method = "python_quit" if parsed.get("quitted") else ""
                hwnd = None
                if not parsed.get("quitted"):
                    if IS_WINDOWS and st.pids:
                        wstat, hwnd = _win_close_editor_window(st.pids[0], p.name)
                        if wstat != "sent":
                            raise UakError("verified no unsaved changes, but could not send window close (%s)" % wstat,
                                           EXIT_USAGE, hint="Ask the human to close the editor.")
                        method = "wm_close"
                    else:
                        raise UakError("verified no unsaved changes, but this editor exposed no way to exit cleanly",
                                       EXIT_USAGE, hint="Ask the human to close the editor.")
                wait_timeout = a.timeout or 30
                OUT.info("No unsaved changes detected; waiting for the editor (pid %s) to exit cleanly ..."
                         % (", ".join(str(x) for x in st.pids) or "?"))
                outcome = _wait_editor_exit(st.pids, wait_timeout, main_hwnd=hwnd)
                if outcome != "closed":
                    raise UakError("the editor did not exit within %ds (it may have an open dialog or background task); "
                                   "left running" % wait_timeout, EXIT_TIMEOUT,
                                   hint="Ask the human to close the editor.")
                OUT.info("Editor closed cleanly.")
                res_doc = {"ok": True, "action": "close", "already_closed": False, "closed": True,
                           "method": method, "pids": list(st.pids), "map": saved_map, "exit_code": EXIT_OK}
                if save_info is not None:
                    res_doc["save"] = save_info
                return EXIT_OK, res_doc
        except McpTimeout:
            raise UakError("editor MCP timed out while checking for unsaved changes (a modal dialog or busy editor "
                           "may be blocking it)", EXIT_USAGE,
                           hint="Inspect open popups with `uak editor popups` (or clean up a crashed/hung editor with "
                                "`uak editor cleanup`), or ask the human to finish the dialog and save.")
        except McpUnreachable as exc:
            if py_spec_found:
                # quit_editor() can close the Bridge HTTP server before the response flushes (McpDropped).
                # If the editor PID exits promptly with no new crash, treat it as a clean python_quit.
                if close_invoked and isinstance(exc, McpDropped) and st.pids:
                    drop_wait = min(a.timeout or 30, 15)
                    outcome = _wait_editor_exit(st.pids, drop_wait)
                    if outcome == "closed":
                        after_fatal = log_fatal_line(p, include_headless=False)
                        new_fatal = bool(after_fatal and (before_fatal is None or after_fatal[1] != before_fatal[1]))
                        has_crash = any(pr.get("role") in ("crash_reporter", "werfault")
                                        for pr in list_project_unreal_processes(p))
                        if not new_fatal and not has_crash:
                            OUT.info("Editor closed cleanly.")
                            res_doc = {"ok": True, "action": "close", "already_closed": False, "closed": True,
                                       "method": "python_quit", "pids": list(st.pids), "map": "", "exit_code": EXIT_OK}
                            if save_info is not None:
                                res_doc["save"] = save_info
                            return EXIT_OK, res_doc
                raise UakError("editor MCP disconnected while checking for unsaved changes", EXIT_ENV,
                               hint="Check the editor state (`uak info`) or run `uak editor cleanup` if it crashed.")
            # MCP server is not listening: fall through to polite Windows WM_CLOSE fallback below
        except McpError as exc:
            raise UakError("editor MCP error while checking for unsaved changes: %s" % exc.message, EXIT_USAGE,
                           hint="Ask the human to save and close the editor.")
        finally:
            client.close()

    # 2. No live editor Python tool available (UE 5.8 native MCP, no link, or MCP server not started).
    #    On Windows, polite WM_CLOSE triggers Unreal's own Save Content prompt and stays open if anything is unsaved.
    #    On macOS/Linux, SIGTERM can skip the save prompt, so refuse safely instead.
    if not IS_WINDOWS:
        raise UakError("cannot verify unsaved changes without a live editor Python tool on this platform, so uak will "
                       "not close the editor", EXIT_USAGE,
                       hint="Ask the human to save and close the editor (or use AgentKitBridge / UE 5.9 "
                            "PythonScriptingTools).")
    if not st.pids:
        raise UakError("cannot send a polite window close without a confirmed editor PID", EXIT_USAGE,
                       hint="Ask the human to save and close the editor.")
    OUT.info("No live editor Python tool available; sending a polite window close to pid %d (Unreal will prompt and "
             "stay open if anything is unsaved) ..." % st.pids[0])
    wstat, hwnd = _win_close_editor_window(st.pids[0], p.name)
    if wstat == "dialog_open":
        raise UakError("the editor appears to have a modal dialog open, so uak did not close it", EXIT_USAGE,
                       hint="Inspect the dialog with `uak editor popups` and handle it with `uak editor popup` "
                            "(or ask the human to finish the dialog and save).")
    if wstat != "sent":
        raise UakError("could not find the main Unreal Editor window for pid %d (%s)" % (st.pids[0], wstat),
                       EXIT_USAGE, hint="Run `uak editor cleanup` if the editor crashed, or ask the human to close it.")
    wait_timeout = a.timeout or 20
    outcome = _wait_editor_exit(st.pids, wait_timeout, main_hwnd=hwnd)
    if outcome == "closed":
        OUT.info("Editor closed cleanly.")
        res_doc = {"ok": True, "action": "close", "already_closed": False, "closed": True,
                   "method": "wm_close", "pids": list(st.pids), "map": "", "exit_code": EXIT_OK}
        if save_info is not None:
            res_doc["save"] = save_info
        return EXIT_OK, res_doc
    if outcome == "dialog_open":
        raise UakError("the editor stayed open with a dialog (likely unsaved changes waiting for 'Save Content'); "
                       "left running", EXIT_USAGE,
                       hint="Inspect with `uak editor popups` (use `uak editor popup` to decide, or ask the human to "
                            "save/discard their changes).")
    raise UakError("the editor did not close within %ds (it likely has unsaved changes or an open dialog); "
                   "left running" % wait_timeout, EXIT_USAGE,
                   hint="Inspect with `uak editor popups` or run `uak editor cleanup` if the editor is hung/crashed.")


def _editor_focus_running(p, pids):
    """Best-effort focus of an already-running Unreal Editor main window for project `p` (Windows Win32)."""
    if not IS_WINDOWS or not pids:
        return False
    procs = [{"pid": int(pid), "name": "UnrealEditor.exe", "role": "editor"} for pid in pids]
    try:
        wins = _inspect_project_windows(procs, project_name=p.name)
    except Exception:  # noqa: BLE001
        return False
    main_windows = wins.get("main_windows") or {}
    for pid in pids:
        info = main_windows.get(int(pid))
        hwnd = info.get("hwnd") if isinstance(info, dict) else 0
        if hwnd:
            try:
                if _win_focus_hwnd(hwnd):
                    return True
            except Exception:  # noqa: BLE001
                pass
    return False


def _editor_launch(ctx, a, p, map_override=None, action="open", close_info=None, extra_json=None):
    e = ctx.engine()
    if action == "open":
        st = editor_state(p)
        if st.running and st.certain and not OUT.dry_run:
            want_focus = bool(getattr(a, "focus", False))
            focused = _editor_focus_running(p, st.pids) if want_focus else False
            if focused:
                OUT.info("Brought the running Unreal Editor window to the front (pid %s)."
                         % ", ".join(str(x) for x in st.pids))
            else:
                OUT.info("The editor is already running for this project (pid %s)." % ", ".join(str(x) for x in st.pids))
            if p.editor_link != "none":
                OUT.info("Editor MCP: %s" % p.editor_url)
            if p.editor_link == "native":
                OUT.info("If it does not answer, this editor's MCP server is not running on that port: ask the human to "
                         "run `ModelContextProtocol.StartServer %d` in the editor's console, or to check %s (Auto Start "
                         "Server on, Server Port Number %d) and restart the editor."
                         % (p.editor_port, mcp_settings_place(project_engine_version(p)), p.editor_port))
            if a.json:
                doc = {"ok": True, "already_running": True, "pids": list(st.pids),
                       "editor_link": p.editor_link, "editor_url": p.editor_url, "exit_code": EXIT_OK}
                if want_focus:
                    doc["focused"] = focused
                OUT.result(doc)
            return EXIT_OK
    editor = e.require(e.editor(), "Editor binary")
    cmd = [editor, p.uproject]
    m = map_arg(p, map_override if map_override is not None else a.map)
    if m:
        cmd.append(m)
    if p.editor_link == "native" and not a.no_mcp:
        cmd += ["-ModelContextProtocolStartServer", "-ModelContextProtocolPort=%d" % p.editor_port]
    pid = spawn_detached(cmd, cwd=p.dir)
    if pid:
        OUT.info("Editor starting (pid %d). Log: %s" % (pid, os.path.join(p.dir, "Saved", "Logs", p.name + ".log")))
    if p.editor_link != "none" and not a.no_mcp:
        OUT.info("Editor MCP (%s) will listen on %s once loading finishes." % (p.editor_link, p.editor_url))
    if a.json:
        doc = {"ok": True, "already_running": False, "pid": pid, "dry_run": OUT.dry_run,
               "editor_link": p.editor_link, "editor_url": p.editor_url if not a.no_mcp else None,
               "command": cmd, "exit_code": EXIT_OK}
        if action != "open":
            doc["action"] = action
            doc["closed"] = bool((close_info or {}).get("closed"))
            doc["close_method"] = (close_info or {}).get("method", "")
            doc["map"] = m or ""
            if (close_info or {}).get("save") is not None:
                doc["save"] = close_info["save"]
        if extra_json:
            for k, v in extra_json.items():
                doc.setdefault(k, v)
        OUT.result(doc)
    return EXIT_OK


_DESTRUCTIVE_POPUP_BUTTON_RX = _rx(
    r"\b(?:don['\u2019]?t\s+save|do\s+not\s+save|discard(?:\s+all|\s+changes)?|save\s+none|"
    r"skip\s+saving|close\s+without\s+saving|lose\s+changes|(?:force\s+)?delete(?:\s+all)?|"
    r"destroy|overwrite(?:\s+all)?|wipe|erase)\b", re.I)
_DELETE_DIALOG_RX = _rx(
    r"\b(?:confirm\s+delete|delete\s+(?:asset|file|package|actor|selected)|force\s+delete|"
    r"discard\s+changes|are\s+you\s+sure\s+you\s+want\s+to\s+delete|permanently\s+delete|"
    r"overwrite\s+existing)\b", re.I)
_SAVE_DIALOG_RX = _rx(
    r"\b(?:save\s+(?:content|assets?|packages?|levels?|changes)|unsaved\s+(?:content|assets?|packages?|changes))\b",
    re.I)
_AFFIRMATIVE_BUTTON_RX = _rx(r"^(?:yes|ok|confirm|continue|proceed|force|yes\s+to\s+all)$", re.I)
_DIALOG_LOG_HINT_RX = _rx(
    r"(?:LogDialogs|FMessageDialog|Restore\s+Packages?|Package\s+Recovery|Missing\s+.*Modules|"
    r"Fatal\s+error|Assertion\s+failed|Ensure\s+condition\s+failed|Save\s+Content|Unhandled\s+Exception)", re.I)

_POPUP_VKEYS = {
    "enter": 0x0D, "return": 0x0D,
    "esc": 0x1B, "escape": 0x1B,
    "space": 0x20,
    "tab": 0x09,
    "y": 0x59, "n": 0x4E,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
}


def _clean_button_label(text):
    return re.sub(r"\s+", " ", str(text or "").replace("&", "")).strip()


def _write_rgb_png(path, width, height, rgb_bytes):
    """Write a 24-bit RGB PNG using Python stdlib only (struct + zlib)."""
    import struct
    import zlib

    def _chunk(ctype, data):
        body = ctype + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    stride = width * 3
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        off = y * stride
        rows.extend(rgb_bytes[off:off + stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + _chunk(b"IEND", b"")
    ensure_dir(os.path.dirname(path))
    with open(path, "wb") as f:
        f.write(png)


def _win_capture_hwnd_png(hwnd, out_path):
    """Windows only: capture window `hwnd` to a PNG file via PrintWindow/BitBlt (zero third-party deps)."""
    if not IS_WINDOWS or not hwnd:
        return False
    import ctypes
    from ctypes import wintypes

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
            ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
            ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
        ]

    u32 = ctypes.WinDLL("user32", use_last_error=True)
    g32 = ctypes.WinDLL("gdi32", use_last_error=True)
    u32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]
    u32.GetWindowRect.restype = ctypes.c_int
    u32.GetDC.argtypes = [ctypes.c_void_p]
    u32.GetDC.restype = ctypes.c_void_p
    u32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    u32.ReleaseDC.restype = ctypes.c_int
    u32.PrintWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    u32.PrintWindow.restype = ctypes.c_int
    g32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    g32.CreateCompatibleDC.restype = ctypes.c_void_p
    g32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    g32.CreateCompatibleBitmap.restype = ctypes.c_void_p
    g32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    g32.SelectObject.restype = ctypes.c_void_p
    g32.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           ctypes.c_void_p, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    g32.BitBlt.restype = ctypes.c_int
    g32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT,
                              ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    g32.GetDIBits.restype = ctypes.c_int
    g32.DeleteObject.argtypes = [ctypes.c_void_p]
    g32.DeleteObject.restype = ctypes.c_int
    g32.DeleteDC.argtypes = [ctypes.c_void_p]
    g32.DeleteDC.restype = ctypes.c_int

    rect = wintypes.RECT()
    if not u32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False
    w, h = int(rect.right - rect.left), int(rect.bottom - rect.top)
    if w < 1 or h < 1 or w > 8192 or h > 8192:
        return False
    screen_dc = u32.GetDC(None)
    if not screen_dc:
        return False
    mem_dc = None
    hbm = None
    old_bm = None
    try:
        mem_dc = g32.CreateCompatibleDC(screen_dc)
        if not mem_dc:
            return False
        hbm = g32.CreateCompatibleBitmap(screen_dc, w, h)
        if not hbm:
            return False
        old_bm = g32.SelectObject(mem_dc, hbm)
        ok = bool(u32.PrintWindow(hwnd, mem_dc, 2))  # PW_RENDERFULLCONTENT for DWM/Slate
        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h  # top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0  # BI_RGB
        buf = (ctypes.c_ubyte * (w * h * 4))()
        got = g32.GetDIBits(mem_dc, hbm, 0, h, buf, ctypes.byref(bmi), 0) if ok else 0
        raw = bytes(buf) if got else b""
        if not got or not any(raw):
            ok = bool(u32.PrintWindow(hwnd, mem_dc, 0))
            got = g32.GetDIBits(mem_dc, hbm, 0, h, buf, ctypes.byref(bmi), 0) if ok else 0
            raw = bytes(buf) if got else b""
        if not got or not any(raw):
            if g32.BitBlt(mem_dc, 0, 0, w, h, screen_dc, rect.left, rect.top, 0x00CC0020):  # SRCCOPY
                got = g32.GetDIBits(mem_dc, hbm, 0, h, buf, ctypes.byref(bmi), 0)
                raw = bytes(buf) if got else b""
        if not got or len(raw) != w * h * 4:
            return False
        rgb = bytearray(w * h * 3)
        rgb[0::3] = raw[2::4]
        rgb[1::3] = raw[1::4]
        rgb[2::3] = raw[0::4]
        _write_rgb_png(out_path, w, h, bytes(rgb))
        return True
    except Exception:  # noqa: BLE001
        return False
    finally:
        if old_bm and mem_dc:
            g32.SelectObject(mem_dc, old_bm)
        if hbm:
            g32.DeleteObject(hbm)
        if mem_dc:
            g32.DeleteDC(mem_dc)
        u32.ReleaseDC(None, screen_dc)


def _win_uia_inspect(hwnd):
    """Best-effort UI Automation inspection of a Slate/Unreal window on Windows. Returns (texts, buttons)."""
    if not IS_WINDOWS or not hwnd:
        return [], []
    script = (
        "Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes; "
        "$el = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]%d); "
        "if (-not $el) { exit 0 }; "
        "$all = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, "
        "[System.Windows.Automation.Condition]::TrueCondition); "
        "$texts = @(); $btns = @(); "
        "foreach ($c in $all) { "
        "  $ct = $c.Current.ControlType; $nm = [string]$c.Current.Name; "
        "  if (-not $nm) { continue }; "
        "  if ($ct -eq [System.Windows.Automation.ControlType]::Button -and $c.Current.IsEnabled) { $btns += $nm } "
        "  elseif ($ct -eq [System.Windows.Automation.ControlType]::Text) { $texts += $nm } "
        "}; "
        "@{texts=($texts | Select-Object -First 20); buttons=($btns | Select-Object -First 20)} | ConvertTo-Json -Compress"
        % int(hwnd)
    )
    rc, out = capture(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout=4)
    if rc != 0 or not out.strip():
        return [], []
    try:
        doc = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return [], []
    if not isinstance(doc, dict):
        return [], []
    texts = doc.get("texts") or []
    btns = doc.get("buttons") or []
    if isinstance(texts, str):
        texts = [texts]
    if isinstance(btns, str):
        btns = [btns]
    out_texts = [str(x).strip() for x in texts if str(x).strip()]
    out_btns = [{"label": str(b).strip(), "clean_label": _clean_button_label(b), "source": "uia"}
                for b in btns if str(b).strip()]
    return out_texts, out_btns


def _win_uia_invoke(hwnd, button_label):
    """Best-effort UI Automation InvokePattern click on a named button inside `hwnd`."""
    if not IS_WINDOWS or not hwnd or not button_label:
        return False
    esc = str(button_label).replace("'", "''")
    script = (
        "Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes; "
        "$el = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]%d); "
        "if (-not $el) { exit 2 }; "
        "$cond = New-Object System.Windows.Automation.PropertyCondition("
        "[System.Windows.Automation.AutomationElement]::ControlTypeProperty, "
        "[System.Windows.Automation.ControlType]::Button); "
        "$all = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond); "
        "$want = '%s'.ToLowerInvariant(); "
        "foreach ($c in $all) { "
        "  $nm = ([string]$c.Current.Name).Replace('&','').Trim().ToLowerInvariant(); "
        "  if ($nm -eq $want -and $c.Current.IsEnabled) { "
        "    $pat = $c.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); "
        "    $pat.Invoke(); Write-Output 'INVOKED'; exit 0 "
        "  } "
        "}; exit 1" % (int(hwnd), esc)
    )
    rc, out = capture(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout=6)
    return rc == 0 and "INVOKED" in out


_POPUP_TITLE_RX = _rx(
    r"\b(?:missing\s+.*modules?|restore\s+packages?|package\s+recovery|save\s+content|"
    r"confirm\s+delete|warning|error|message|alert|confirm|assertion\s+failed|crash\s+reporter|"
    r"failed\s+to\s+(?:load|open|compile)|recompile|rebuild\s+.*now|plugin.*missing|"
    r"convert\s+project|open\s+project|unreal\s+project\s+browser|check\s+out\s+files?|"
    r"source\s+control|unsaved\s+changes?)\b", re.I)
_WS_THICKFRAME = 0x00040000


def _window_size(w):
    rc = w.get("rect") or [0, 0, 0, 0]
    return max(0, int(rc[2]) - int(rc[0])), max(0, int(rc[3]) - int(rc[1]))


def _is_dialog_title(title):
    t = str(title or "")
    return bool(_POPUP_TITLE_RX.search(t) or _SAVE_DIALOG_RX.search(t) or _DELETE_DIALOG_RX.search(t))


def _is_floating_asset_editor(w, main):
    """True for large, resizable, unowned, responsive non-dialog top-level windows (e.g. Blueprint, Material,
    Animation, or docked-out Output Log / Content Browser windows) open alongside an enabled main editor."""
    if main is None or not main.get("enabled"):
        return False
    if w.get("owner_hwnd") or w.get("hung") or w.get("class_name") == "#32770":
        return False
    if _is_dialog_title(w.get("title")):
        return False
    width, height = _window_size(w)
    style = w.get("style")
    if style is not None:
        return bool(style & _WS_THICKFRAME) and width >= 500 and height >= 350
    return width >= 640 and height >= 420


def _classify_project_windows(raw_wins, proc_by_pid, project_name="", inspect_children=None):
    """Pure window classifier for `_win_list_project_windows`: elects main Unreal Editor windows (never mistaking
    a lone startup dialog for the main editor), excludes floating non-modal Blueprint/Material/Asset editors while
    keeping modal/owned/startup/dialog-titled Slate popups, and tags Win32/CrashReportClient/hung windows."""
    proj_low = (project_name or "").lower()
    main_windows = {}
    by_pid = {}
    for w in raw_wins:
        by_pid.setdefault(w["pid"], []).append(w)

    for pid, wins in by_pid.items():
        pr = proc_by_pid.get(pid)
        if not pr or pr.get("role") != "editor":
            continue
        top = []
        for w in wins:
            if w.get("owner_hwnd") or w.get("class_name") == "#32770":
                continue
            if _is_dialog_title(w.get("title")):
                continue
            width, height = _window_size(w)
            low = (w.get("title") or "").lower()
            if (width >= 640 and height >= 400) or ("unreal editor" in low and width >= 400 and height >= 300):
                top.append(w)
        if not top:
            continue

        def _score(w):
            low = (w.get("title") or "").lower()
            width, height = _window_size(w)
            area = width * height
            hit = 2 if ("unreal editor" in low or (proj_low and proj_low in low)) else (1 if low else 0)
            return (hit, area, len(w.get("title") or ""))

        main_windows[pid] = max(top, key=_score)

    popups = []
    popups_by_pid = {}
    for w in raw_wins:
        pid = w["pid"]
        main = main_windows.get(pid)
        is_main = main is not None and main["hwnd"] == w["hwnd"]
        if w["role"] in ("crash_reporter", "werfault") or "crash reporter" in (w.get("title") or "").lower():
            kind = "crash_reporter"
        elif w["class_name"] == "#32770":
            kind = "win32_dialog"
        elif is_main:
            if w["hung"]:
                kind = "hung_editor"
            else:
                continue
        elif _is_floating_asset_editor(w, main):
            continue
        else:
            kind = "slate_popup"
        if inspect_children is not None:
            texts, btns = inspect_children(w, kind)
        else:
            texts, btns = [], []
        item = dict(w, kind=kind, text=texts, buttons=btns)
        popups.append(item)
        popups_by_pid.setdefault(pid, []).append(item)

    for pid, main in main_windows.items():
        if not main["enabled"] and not main["hung"] and not popups_by_pid.get(pid):
            popups.append(dict(main, kind="modal_blocked", text=[], buttons=[]))

    return {"popups": popups, "main_windows": main_windows}


def _win_list_project_windows(procs, project_name=""):
    """Windows only: inspect visible top-level windows & popups for `procs`.
    Returns {"popups": [...], "main_windows": {pid: {...}}}."""
    if not IS_WINDOWS or not procs:
        return {"popups": [], "main_windows": {}}
    import ctypes
    from ctypes import wintypes

    u32 = ctypes.WinDLL("user32", use_last_error=True)
    enum_cb_t = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    u32.EnumWindows.argtypes = [enum_cb_t, ctypes.c_void_p]
    u32.EnumWindows.restype = ctypes.c_int
    u32.EnumChildWindows.argtypes = [ctypes.c_void_p, enum_cb_t, ctypes.c_void_p]
    u32.EnumChildWindows.restype = ctypes.c_int
    u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    u32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    u32.IsWindowVisible.restype = ctypes.c_int
    u32.IsWindowEnabled.argtypes = [ctypes.c_void_p]
    u32.IsWindowEnabled.restype = ctypes.c_int
    u32.IsHungAppWindow.argtypes = [ctypes.c_void_p]
    u32.IsHungAppWindow.restype = ctypes.c_int
    u32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    u32.GetWindow.restype = ctypes.c_void_p
    u32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    u32.GetWindowTextLengthW.restype = ctypes.c_int
    u32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    u32.GetWindowTextW.restype = ctypes.c_int
    u32.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    u32.GetClassNameW.restype = ctypes.c_int
    u32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]
    u32.GetWindowRect.restype = ctypes.c_int
    u32.GetDlgCtrlID.argtypes = [ctypes.c_void_p]
    u32.GetDlgCtrlID.restype = ctypes.c_int
    u32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    u32.GetWindowLongW.restype = ctypes.c_long

    def _wtext(h):
        n = u32.GetWindowTextLengthW(h)
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(min(n + 1, 4096))
        u32.GetWindowTextW(h, buf, len(buf))
        return buf.value

    def _wclass(h):
        buf = ctypes.create_unicode_buffer(256)
        n = u32.GetClassNameW(h, buf, 256)
        return buf.value[:n] if n > 0 else ""

    def _child_info(hwnd):
        texts, btns = [], []

        def _ccb(ch, _lp):
            if not u32.IsWindowVisible(ch):
                return 1
            cls = _wclass(ch).lower()
            txt = _wtext(ch).strip()
            if not txt:
                return 1
            if cls == "button":
                if not u32.IsWindowEnabled(ch):
                    return 1
                btype = u32.GetWindowLongW(ch, -16) & 0x0F  # BS_TYPEMASK
                if btype in (0x00, 0x01, 0x0C, 0x0D, 0x0E, 0x0F):  # push / commandlink / split buttons
                    btns.append({"label": txt, "clean_label": _clean_button_label(txt),
                                 "ctrl_hwnd": int(ch), "ctrl_id": int(u32.GetDlgCtrlID(ch)), "source": "win32"})
            elif cls in ("static", "edit", "syslink") or "richedit" in cls:
                if txt not in texts:
                    texts.append(txt)
            return 1

        ccb = enum_cb_t(_ccb)
        u32.EnumChildWindows(hwnd, ccb, 0)
        return texts, btns

    proc_by_pid = {int(pr["pid"]): pr for pr in procs}
    raw_wins = []

    def _cb(hwnd, _lp):
        wpid = wintypes.DWORD(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        pid = int(wpid.value)
        if pid not in proc_by_pid:
            return 1
        if not u32.IsWindowVisible(hwnd):
            return 1
        rc = wintypes.RECT()
        rect = [0, 0, 0, 0]
        if u32.GetWindowRect(hwnd, ctypes.byref(rc)):
            rect = [int(rc.left), int(rc.top), int(rc.right), int(rc.bottom)]
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        cls = _wclass(hwnd)
        pr = proc_by_pid[pid]
        if (w < 40 or h < 24) and cls != "#32770" and pr["role"] not in ("crash_reporter", "werfault"):
            return 1
        owner = u32.GetWindow(hwnd, 4)  # GW_OWNER
        raw_wins.append({
            "hwnd": int(hwnd),
            "pid": pid,
            "process": pr["name"],
            "role": pr["role"],
            "class_name": cls,
            "title": _wtext(hwnd).strip(),
            "owner_hwnd": int(owner) if owner else 0,
            "enabled": bool(u32.IsWindowEnabled(hwnd)),
            "hung": bool(u32.IsHungAppWindow(hwnd)),
            "style": int(u32.GetWindowLongW(hwnd, -16)) & 0xFFFFFFFF,
            "rect": rect,
        })
        return 1

    cb = enum_cb_t(_cb)
    u32.EnumWindows(cb, 0)

    def _inspect_children(w, kind):
        texts, btns = _child_info(w["hwnd"])
        if not btns and w["class_name"] != "#32770" and kind in ("slate_popup", "crash_reporter"):
            utexts, ubtns = _win_uia_inspect(w["hwnd"])
            for t in utexts:
                if t not in texts:
                    texts.append(t)
            btns.extend(ubtns)
        return texts, btns

    return _classify_project_windows(raw_wins, proc_by_pid, project_name=project_name,
                                     inspect_children=_inspect_children)


def _inspect_project_windows(procs, project_name=""):
    """Inspect visible project Unreal windows/popups (Windows Win32; graceful fallback on POSIX)."""
    if IS_WINDOWS:
        return _win_list_project_windows(procs, project_name=project_name)
    popups = []
    for pr in procs:
        if pr["role"] in ("crash_reporter", "werfault"):
            popups.append({
                "hwnd": 0, "pid": pr["pid"], "process": pr["name"], "role": pr["role"],
                "class_name": "", "title": pr["name"], "owner_hwnd": 0,
                "enabled": True, "hung": False, "rect": [0, 0, 0, 0],
                "kind": "crash_reporter", "text": [], "buttons": [],
            })
    return {"popups": popups, "main_windows": {}}


def _recent_dialog_log_hints(project, limit=8):
    """Recent dialog / crash lines from the project's newest editor log (helpful context for Slate popups)."""
    try:
        path = _pick_log(project, None)
        if not path or not os.path.isfile(path):
            return []
        lines = _tail_text_lines(path, 32768)[-120:]
    except Exception:  # noqa: BLE001
        return []
    out = []
    for raw in lines:
        s = raw.strip()
        if s and _DIALOG_LOG_HINT_RX.search(s):
            out.append(s[:220])
    return out[-limit:]


def _popup_action_destructive(popup, action, value=""):
    """(is_destructive, reason) for taking `action` with `value` on `popup`.
    Polite --close and --key esc/tab are always safe. Clicking Don't Save/Discard/Delete, confirming a
    Delete/Discard dialog, or sending blind --key/--click-at to a Save/Delete dialog counts as destructive."""
    if action == "close":
        return False, ""
    val = str(value or "").strip()
    title = str(popup.get("title") or "")
    blob = " ".join([title] + [str(t) for t in (popup.get("text") or [])])
    if action == "click":
        if _DESTRUCTIVE_POPUP_BUTTON_RX.search(val):
            return True, "button '%s'" % val
        if _DELETE_DIALOG_RX.search(blob) and _AFFIRMATIVE_BUTTON_RX.match(val):
            return True, "button '%s' on '%s'" % (val, title or "delete dialog")
        return False, ""
    if action == "key":
        if val.lower() in ("esc", "escape", "tab"):
            return False, ""
        if _DELETE_DIALOG_RX.search(blob) or _SAVE_DIALOG_RX.search(blob):
            return True, "key '%s' on '%s'" % (val, title or "save/delete dialog")
        return False, ""
    if action == "click_at":
        if _DELETE_DIALOG_RX.search(blob) or _SAVE_DIALOG_RX.search(blob):
            return True, "click-at %s on '%s'" % (val, title or "save/delete dialog")
        return False, ""
    return False, ""


def _win_verify_hwnd_in_pids(hwnd, valid_pids):
    """Windows only: verify `hwnd` is still a live visible window owned by one of `valid_pids`."""
    if not IS_WINDOWS or not hwnd:
        return False
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.IsWindow.argtypes = [ctypes.c_void_p]
    u32.IsWindow.restype = ctypes.c_int
    u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    if not u32.IsWindow(hwnd):
        return False
    wpid = wintypes.DWORD(0)
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
    return int(wpid.value) in valid_pids


def _win_hwnd_alive(hwnd):
    if not IS_WINDOWS or not hwnd:
        return False
    import ctypes
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.IsWindow.argtypes = [ctypes.c_void_p]
    u32.IsWindow.restype = ctypes.c_int
    u32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    u32.IsWindowVisible.restype = ctypes.c_int
    return bool(u32.IsWindow(hwnd) and u32.IsWindowVisible(hwnd))


def _win_focus_hwnd(hwnd):
    """Bring `hwnd` to the foreground and return True only when Windows confirms it is the foreground window."""
    import ctypes
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.IsIconic.argtypes = [ctypes.c_void_p]
    u32.IsIconic.restype = ctypes.c_int
    u32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    u32.ShowWindow.restype = ctypes.c_int
    u32.BringWindowToTop.argtypes = [ctypes.c_void_p]
    u32.BringWindowToTop.restype = ctypes.c_int
    u32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    u32.SetForegroundWindow.restype = ctypes.c_int
    u32.GetForegroundWindow.argtypes = []
    u32.GetForegroundWindow.restype = ctypes.c_void_p
    if u32.IsIconic(hwnd):
        u32.ShowWindow(hwnd, 9)  # SW_RESTORE
    u32.BringWindowToTop(hwnd)
    ok = bool(u32.SetForegroundWindow(hwnd))
    time.sleep(0.08)
    fg = u32.GetForegroundWindow()
    return bool(ok and fg and int(fg) == int(hwnd))


def _win_popup_perform(hwnd, action, value, button_info=None, valid_pids=()):
    """Windows only: perform one verified action ('close'|'click'|'key'|'click_at') on `hwnd`.
    Returns (ok, method, closed, detail)."""
    if not IS_WINDOWS:
        return False, "unsupported", False, "Win32 popup control is only available on Windows"
    if not _win_verify_hwnd_in_pids(hwnd, set(valid_pids)):
        return False, "stale_hwnd", False, "popup window %s is no longer an open Unreal window for this project" % hwnd
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
    u32.PostMessageW.restype = ctypes.c_int
    u32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]
    u32.GetWindowRect.restype = ctypes.c_int
    u32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    u32.SetCursorPos.restype = ctypes.c_int
    u32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_void_p]
    u32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]

    method = action
    if action == "close":
        if not u32.PostMessageW(hwnd, 0x0010, 0, 0):  # WM_CLOSE
            return False, "wm_close", False, "PostMessageW(WM_CLOSE) failed"
        method = "wm_close"
    elif action == "click":
        if button_info and button_info.get("source") == "win32" and button_info.get("ctrl_hwnd"):
            ch = int(button_info["ctrl_hwnd"])
            cid = int(button_info.get("ctrl_id") or 0)
            u32.PostMessageW(ch, 0x00F5, 0, 0)  # BM_CLICK
            time.sleep(0.15)
            if _win_hwnd_alive(hwnd) and cid > 0:
                u32.PostMessageW(hwnd, 0x0111, cid & 0xFFFF, ch)  # WM_COMMAND / BN_CLICKED
            method = "win32_bm_click"
        elif button_info and button_info.get("source") == "uia":
            if not _win_uia_invoke(hwnd, button_info["clean_label"]):
                return False, "uia_invoke", False, "UI Automation invoke failed for button '%s'" % button_info["clean_label"]
            method = "uia_invoke"
        else:
            return False, "no_button", False, "button control is not directly clickable"
    elif action == "key":
        vk = _POPUP_VKEYS.get(str(value or "").lower())
        if not vk:
            return False, "bad_key", False, "unsupported key '%s'" % value
        if not _win_focus_hwnd(hwnd):
            return False, "focus_failed", False, "could not focus popup window %s; refused to send key input" % hwnd
        if not _win_verify_hwnd_in_pids(hwnd, set(valid_pids)):
            return False, "stale_hwnd", False, "popup closed before key was sent"
        u32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.03)
        u32.keybd_event(vk, 0, 0x0002, 0)  # KEYEVENTF_KEYUP
        method = "win32_key"
    elif action == "click_at":
        x, y = value
        rc = wintypes.RECT()
        if not u32.GetWindowRect(hwnd, ctypes.byref(rc)):
            return False, "click_at", False, "could not read popup window bounds"
        w, h = int(rc.right - rc.left), int(rc.bottom - rc.top)
        if x < 0 or y < 0 or x >= w or y >= h:
            return False, "click_at", False, "coordinates (%d,%d) are outside popup size %dx%d" % (x, y, w, h)
        if not _win_focus_hwnd(hwnd):
            return False, "focus_failed", False, "could not focus popup window %s; refused to send click input" % hwnd
        if not _win_verify_hwnd_in_pids(hwnd, set(valid_pids)):
            return False, "stale_hwnd", False, "popup closed before click was sent"
        u32.SetCursorPos(int(rc.left) + x, int(rc.top) + y)
        time.sleep(0.04)
        u32.mouse_event(0x0002, 0, 0, 0, 0)  # MOUSEEVENTF_LEFTDOWN
        time.sleep(0.03)
        u32.mouse_event(0x0004, 0, 0, 0, 0)  # MOUSEEVENTF_LEFTUP
        method = "win32_click_at"
    else:
        return False, "unknown", False, "unknown popup action '%s'" % action

    time.sleep(0.4)
    closed = not _win_hwnd_alive(hwnd)
    return True, method, closed, ""


def _terminate_pid(pid, polite_hwnd=None, grace=3.0):
    """Terminate a crashed/hung Unreal or CrashReportClient PID (never kills our own PID or parent)."""
    pid = int(pid)
    if pid <= 0 or pid in (os.getpid(), os.getppid()):
        return False, "refused_self"
    if not pid_alive(pid):
        return True, "already_exited"
    if IS_WINDOWS and polite_hwnd:
        try:
            import ctypes
            u32 = ctypes.WinDLL("user32", use_last_error=True)
            u32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
            u32.PostMessageW.restype = ctypes.c_int
            u32.PostMessageW(int(polite_hwnd), 0x0010, 0, 0)  # WM_CLOSE
            deadline = time.time() + max(0.2, float(grace))
            while time.time() < deadline:
                if not pid_alive(pid):
                    return True, "wm_close"
                time.sleep(0.15)
        except Exception:  # noqa: BLE001
            pass
    if IS_WINDOWS:
        subprocess.call(["taskkill", "/PID", str(pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
        time.sleep(0.3)
        return (not pid_alive(pid)), "taskkill"
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return (not pid_alive(pid)), "sigterm"
    deadline = time.time() + max(0.2, float(grace))
    while time.time() < deadline:
        if not pid_alive(pid):
            return True, "sigterm"
        time.sleep(0.15)
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    time.sleep(0.2)
    return (not pid_alive(pid)), "sigkill"


def _prune_old_popup_shots(project, max_age=86400.0, keep=20):
    folder = os.path.join(project.local_dir, "popups")
    if not os.path.isdir(folder):
        return 0
    now = time.time()
    files = []
    for name in os.listdir(folder):
        if not name.lower().endswith(".png"):
            continue
        full = os.path.join(folder, name)
        try:
            st = os.stat(full)
            files.append((st.st_mtime, full))
        except OSError:
            pass
    files.sort(reverse=True)
    removed = 0
    for idx, (mtime, full) in enumerate(files):
        if idx >= keep or (now - mtime) > max_age:
            try:
                os.remove(full)
                removed += 1
            except OSError:
                pass
    return removed


def _editor_popups(ctx, a, p):
    """Read-only inspection of open Unreal popups, dialogs, crash reporters, and hung windows for `p`."""
    procs = list_project_unreal_processes(p)
    win_info = _inspect_project_windows(procs, p.name)
    popups = list(win_info.get("popups") or [])
    want_shot = bool(getattr(a, "screenshot", False))
    if want_shot and not OUT.dry_run and IS_WINDOWS:
        _prune_old_popup_shots(p)
        shots_dir = os.path.join(p.local_dir, "popups")
        for pop in popups:
            if pop.get("hwnd"):
                out_png = os.path.join(shots_dir, "popup_%d.png" % int(pop["hwnd"]))
                if _win_capture_hwnd_png(pop["hwnd"], out_png):
                    pop["screenshot"] = os.path.relpath(out_png, p.dir).replace(os.sep, "/")
    log_hints = _recent_dialog_log_hints(p) if popups else []
    autonomy = str(cfg_get(p.config, "autonomy") or "balanced").lower()
    out_popups = []
    for pop in popups:
        btns = [b["clean_label"] for b in (pop.get("buttons") or []) if b.get("clean_label")]
        entry = {
            "hwnd": pop.get("hwnd", 0),
            "pid": pop.get("pid", 0),
            "process": pop.get("process", ""),
            "role": pop.get("role", ""),
            "kind": pop.get("kind", ""),
            "title": pop.get("title", ""),
            "class_name": pop.get("class_name", ""),
            "hung": bool(pop.get("hung")),
            "rect": pop.get("rect", [0, 0, 0, 0]),
            "text": pop.get("text", []),
            "buttons": btns,
        }
        if pop.get("screenshot"):
            entry["screenshot"] = pop["screenshot"]
        out_popups.append(entry)
    doc = {
        "ok": True,
        "action": "popups",
        "platform": sys.platform,
        "autonomy": autonomy,
        "processes": [{"pid": pr["pid"], "name": pr["name"], "role": pr["role"]} for pr in procs],
        "popups": out_popups,
        "log_hints": log_hints,
        "exit_code": EXIT_OK,
    }
    if a.json:
        OUT.result(doc)
        return EXIT_OK
    if not out_popups:
        if procs:
            OUT.info("No open Unreal popups or crash dialogs found (%d project Unreal process(es) running)." % len(procs))
        else:
            OUT.info("No Unreal processes or popups running for %s." % p.name)
        return EXIT_OK
    OUT.text("Open Unreal popups for %s (%d):" % (p.name, len(out_popups)))
    for pop in out_popups:
        flags = []
        if pop["hung"]:
            flags.append("HUNG")
        if pop["kind"]:
            flags.append(pop["kind"])
        OUT.text("  - hwnd=%d  pid=%d (%s)  [%s]  %r"
                 % (pop["hwnd"], pop["pid"], pop["process"], ", ".join(flags), pop["title"] or "(untitled)"))
        for line in (pop["text"] or [])[:6]:
            OUT.text("      text: %s" % line[:180])
        if pop["buttons"]:
            OUT.text("      buttons: %s" % ", ".join("[%s]" % b for b in pop["buttons"]))
        elif pop["kind"] in ("slate_popup", "crash_reporter", "modal_blocked"):
            OUT.text("      buttons: (Slate UI; run `uak editor popups --screenshot` to view, then `uak editor popup --key/--click-at/--close`)")
        if pop.get("screenshot"):
            OUT.text("      screenshot: %s" % pop["screenshot"])
    if log_hints:
        OUT.text("\nRecent dialog/crash lines in editor log:")
        for line in log_hints[-5:]:
            OUT.text("  %s" % line)
    return EXIT_OK


def _match_popup_button(popup, wanted):
    want = _clean_button_label(wanted).lower()
    if not want:
        return None, "button label is empty"
    btns = popup.get("buttons") or []
    exact = [b for b in btns if b.get("clean_label", "").lower() == want]
    if len(exact) == 1:
        return exact[0], ""
    if len(exact) > 1:
        return exact[0], ""
    sub = [b for b in btns if want in b.get("clean_label", "").lower()]
    if len(sub) == 1:
        return sub[0], ""
    if len(sub) > 1:
        return None, "button '%s' matched multiple buttons: %s" % (wanted, ", ".join(b["clean_label"] for b in sub))
    if btns:
        return None, "button '%s' not found; available buttons: %s" % (wanted, ", ".join(b["clean_label"] for b in btns))
    return None, ("no Win32/UIA buttons exposed on this popup (likely a Slate window); run `uak editor popups "
                  "--screenshot` to read it, then use `--key <enter|esc|y|n>`, `--click-at X,Y`, or `--close`")


def _parse_click_at(raw):
    m = re.match(r"^\s*(\d+)\s*[,xX]\s*(\d+)\s*$", str(raw or ""))
    if not m:
        raise UakError("--click-at must be X,Y (non-negative pixel coordinates inside the popup window, e.g. 180,120)",
                       EXIT_USAGE)
    return int(m.group(1)), int(m.group(2))


def _editor_popup_act(ctx, a, p):
    """Act on / decide one open Unreal popup for this project (--click, --key, --click-at, or --close)."""
    click_lbl = getattr(a, "click", None)
    key_name = getattr(a, "key", None)
    click_at_raw = getattr(a, "click_at", None)
    do_close = bool(getattr(a, "close", False))
    chosen = [name for name, on in (("click", bool(click_lbl)), ("key", bool(key_name)),
                                    ("click_at", bool(click_at_raw)), ("close", do_close)) if on]
    if len(chosen) != 1:
        raise UakError("pass exactly one popup action: --click LABEL, --key KEY, --click-at X,Y, or --close",
                       EXIT_USAGE, hint="Run `uak editor popups` first to see open popups and buttons.")
    act_kind = chosen[0]
    act_val = (click_lbl if act_kind == "click" else
               key_name.strip().lower() if act_kind == "key" else
               _parse_click_at(click_at_raw) if act_kind == "click_at" else "")
    if act_kind == "key" and act_val not in _POPUP_VKEYS:
        raise UakError("unsupported --key '%s' (supported: %s)"
                       % (key_name, ", ".join(sorted(_POPUP_VKEYS.keys()))), EXIT_USAGE)

    procs = list_project_unreal_processes(p)
    win_info = _inspect_project_windows(procs, p.name)
    popups = list(win_info.get("popups") or [])
    want_hwnd = getattr(a, "hwnd", None)
    target = None
    if want_hwnd is not None:
        for pop in popups:
            if int(pop.get("hwnd") or 0) == int(want_hwnd):
                target = pop
                break
        if target is None:
            raise UakError("no open Unreal popup with hwnd=%s belongs to %s" % (want_hwnd, p.name), EXIT_USAGE,
                           hint="Run `uak editor popups` to list current popups for this project.")
    else:
        actionable = [pop for pop in popups if pop.get("kind") != "hung_editor"]
        if not actionable:
            if popups:
                raise UakError("only a hung Unreal Editor window is present (no dialog popup); use `uak editor cleanup`",
                               EXIT_USAGE)
            raise UakError("no open Unreal popups found for %s" % p.name, EXIT_USAGE)
        if len(actionable) > 1:
            listing = "; ".join("hwnd=%d %r" % (x["hwnd"], x["title"] or x["kind"]) for x in actionable[:5])
            raise UakError("multiple Unreal popups are open (%s); pass --hwnd ID to choose one" % listing, EXIT_USAGE,
                           hint="Run `uak editor popups` to inspect each popup.")
        target = actionable[0]

    btn_info = None
    if act_kind == "click":
        btn_info, err = _match_popup_button(target, click_lbl)
        if err:
            raise UakError(err, EXIT_USAGE)
        act_val = btn_info["clean_label"]

    destructive, why_destr = _popup_action_destructive(
        target, act_kind, "%d,%d" % act_val if act_kind == "click_at" else act_val)
    autonomy = str(cfg_get(p.config, "autonomy") or "balanced").lower()
    allow_destr = bool(getattr(a, "allow_destructive", False))
    if destructive and autonomy != "autonomous" and not allow_destr:
        raise UakError(
            "refusing destructive Unreal popup action (%s) at autonomy level '%s' without human approval"
            % (why_destr, autonomy),
            EXIT_USAGE,
            hint="Ask the human first, then re-run with `--allow-destructive` once approved (in autonomous mode this "
                 "runs without asking; polite `--close` or `--key esc` cancels safely).")

    if OUT.dry_run:
        doc = {"ok": True, "action": "popup", "dry_run": True, "hwnd": target["hwnd"], "pid": target["pid"],
               "title": target["title"], "popup_action": act_kind,
               "value": ("%d,%d" % act_val) if act_kind == "click_at" else act_val,
               "destructive": destructive, "autonomy": autonomy, "exit_code": EXIT_OK}
        if a.json:
            OUT.result(doc)
        else:
            OUT.info("Would perform %s on popup hwnd=%d (%r)%s."
                     % (act_kind, target["hwnd"], target["title"],
                        " [destructive: allowed by autonomous mode]" if destructive and autonomy == "autonomous" else ""))
        return EXIT_OK

    valid_pids = [int(pr["pid"]) for pr in procs]
    ok, method, closed, detail = _win_popup_perform(
        target["hwnd"], act_kind, act_val, button_info=btn_info, valid_pids=valid_pids)
    if not ok:
        raise UakError("could not perform %s on popup hwnd=%d: %s" % (act_kind, target["hwnd"], detail), EXIT_ENV)
    doc = {
        "ok": True,
        "action": "popup",
        "hwnd": target["hwnd"],
        "pid": target["pid"],
        "title": target["title"],
        "popup_action": act_kind,
        "value": ("%d,%d" % act_val) if act_kind == "click_at" else act_val,
        "method": method,
        "closed": closed,
        "destructive": destructive,
        "autonomy": autonomy,
        "exit_code": EXIT_OK,
    }
    if a.json:
        OUT.result(doc)
    else:
        OUT.info("Performed %s on popup hwnd=%d (%r) via %s (%s)."
                 % (act_kind, target["hwnd"], target["title"] or target["kind"], method,
                    "popup closed" if closed else "popup still open — re-check with `uak editor popups`"))
    return EXIT_OK


def _active_job_pids(project):
    """PIDs of currently running `uak` background jobs (jobs/*.json) and foreground runs (active-runs/*.json)."""
    out = set()
    for folder in (jobs_dir(project), os.path.join(project.local_dir, "active-runs")):
        if not os.path.isdir(folder):
            continue
        is_fg = os.path.basename(folder) == "active-runs"
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            if not name.endswith(".json"):
                continue
            path = os.path.join(folder, name)
            rec = load_json_or(path, None)
            if not isinstance(rec, dict):
                continue
            if not is_fg and rec.get("status") != "running":
                continue
            any_alive = False
            for key in ("pid", "runner_pid"):
                val = rec.get(key)
                if isinstance(val, int) and val > 0 and pid_alive(val):
                    out.add(val)
                    any_alive = True
            if is_fg and not any_alive:
                try:
                    os.remove(path)
                except OSError:
                    pass
    return out


def _editor_cleanup(ctx, a, p):
    """Clean up crashed/hung Unreal processes & CrashReportClient windows for this project.
    Never force-kills a healthy, responding Unreal Editor."""
    procs = list_project_unreal_processes(p)
    win_info = _inspect_project_windows(procs, p.name)
    main_windows = win_info.get("main_windows") or {}
    popups = list(win_info.get("popups") or [])

    crash_attached_pids = set()
    for pr in procs:
        if pr["role"] in ("crash_reporter", "werfault") and pr.get("target_pid"):
            crash_attached_pids.add(int(pr["target_pid"]))
    has_crash_reporter = any(pr["role"] in ("crash_reporter", "werfault") for pr in procs)

    # Check only the project's main Saved/Logs/ (never isolated headless logs) so a headless crash never kills
    # a live GUI editor that is still starting up.
    fatal = None
    try:
        fatal = log_fatal_line(p, include_headless=False)
    except Exception:  # noqa: BLE001
        fatal = None

    crashes_info = []
    try:
        for c in new_crashes(p):
            if not c.get("duplicate"):
                crashes_info.append({"kind": c["kind"], "path": c["path"], "time": c["time"], "line": c["line"]})
    except Exception:  # noqa: BLE001
        pass

    active_jobs = _active_job_pids(p)
    include_headless = bool(getattr(a, "include_headless", False))

    killed = []
    kept_healthy = []
    kept_headless = []
    failed_kill = []
    self_pids = {os.getpid(), os.getppid()}

    # 1. CrashReportClient / WerFault windows belonging to this project
    for pr in procs:
        if pr["role"] not in ("crash_reporter", "werfault"):
            continue
        pid = int(pr["pid"])
        polite = next((w["hwnd"] for w in popups if w.get("pid") == pid and w.get("hwnd")), None)
        if OUT.dry_run:
            killed.append({"pid": pid, "name": pr["name"], "role": pr["role"], "reason": "crash_reporter", "method": "dry_run"})
            continue
        ok, meth = _terminate_pid(pid, polite_hwnd=polite, grace=2.5)
        rec = {"pid": pid, "name": pr["name"], "role": pr["role"], "reason": "crash_reporter", "method": meth}
        (killed if ok else failed_kill).append(rec)

    # 2. UnrealEditor / UE4Editor processes: ONLY terminate if confirmed crashed or hung
    for pr in procs:
        if pr["role"] != "editor":
            continue
        pid = int(pr["pid"])
        if pid in self_pids:
            continue
        main = main_windows.get(pid)
        reason = ""
        if pid in crash_attached_pids:
            reason = "crash_reporter_attached"
        elif main and main.get("hung"):
            # Confirm hung across a brief pause so a normal frame hitch is never mistaken for a hang
            if not OUT.dry_run and not has_crash_reporter:
                time.sleep(1.2)
                recheck = _inspect_project_windows([pr], p.name).get("main_windows", {}).get(pid)
                if recheck and recheck.get("hung"):
                    reason = "hung_window"
            else:
                reason = "hung_window"
        elif main is None and IS_WINDOWS and fatal:
            # Only treat a windowless editor as crashed when a fatal main-editor log line was written AFTER
            # this editor process started (never from an older crash or an unattached stale crash reporter).
            started = pr.get("started")
            fatal_ts = float(fatal[0])
            if started is not None:
                if fatal_ts >= float(started) - 1.0:
                    reason = "crashed_no_window"
            elif (time.time() - fatal_ts) < 120.0:
                reason = "crashed_no_window"

        if not reason:
            pid_popups = [{"hwnd": w["hwnd"], "title": w["title"], "kind": w["kind"]}
                          for w in popups if w.get("pid") == pid and w.get("kind") != "hung_editor"]
            kept_healthy.append({
                "pid": pid,
                "name": pr["name"],
                "modal_blocked": bool(main and not main.get("enabled")),
                "popups": pid_popups,
            })
            continue
        if OUT.dry_run:
            killed.append({"pid": pid, "name": pr["name"], "role": "editor", "reason": reason, "method": "dry_run"})
            continue
        ok, meth = _terminate_pid(pid, polite_hwnd=None, grace=2.0)
        rec = {"pid": pid, "name": pr["name"], "role": "editor", "reason": reason, "method": meth}
        (killed if ok else failed_kill).append(rec)

    # 3. Orphaned / crashed headless UnrealEditor-Cmd processes for this project
    for pr in procs:
        if pr["role"] != "headless":
            continue
        pid = int(pr["pid"])
        if pid in self_pids:
            continue
        ppid = int(pr.get("ppid") or 0)
        is_tracked = (pid in active_jobs) or (ppid in active_jobs)
        pid_wins = [w for w in popups if w.get("pid") == pid]
        is_hung_or_crashed = (pid in crash_attached_pids or
                              any(w.get("hung") or w.get("kind") == "win32_dialog" for w in pid_wins))
        if is_hung_or_crashed or (include_headless and not is_tracked):
            reason = "crashed_or_hung_headless" if is_hung_or_crashed else "orphan_headless"
            if OUT.dry_run:
                killed.append({"pid": pid, "name": pr["name"], "role": "headless", "reason": reason, "method": "dry_run"})
                continue
            ok, meth = _terminate_pid(pid, polite_hwnd=None, grace=2.0)
            rec = {"pid": pid, "name": pr["name"], "role": "headless", "reason": reason, "method": meth}
            (killed if ok else failed_kill).append(rec)
        else:
            kept_headless.append({"pid": pid, "name": pr["name"], "tracked_job": is_tracked})

    pruned_shots = 0 if OUT.dry_run else _prune_old_popup_shots(p)
    reopen_asked = bool(getattr(a, "reopen", False))
    reopened = False
    if reopen_asked:
        if kept_healthy or failed_kill:
            OUT.warn("Did not reopen editor because an existing project editor process is still running.")
        else:
            reopened = True

    doc = {
        "ok": not failed_kill,
        "action": "cleanup",
        "dry_run": OUT.dry_run,
        "killed": killed,
        "failed": failed_kill,
        "kept_healthy": kept_healthy,
        "kept_headless": kept_headless,
        "pruned_screenshots": pruned_shots,
        "recent_crashes": crashes_info[:3],
        "reopen": reopened,
        "exit_code": EXIT_OK if not failed_kill else EXIT_FAIL,
    }
    if reopened:
        if not a.json and killed:
            OUT.info("Cleaned up %d crashed/hung Unreal process(es); reopening editor..." % len(killed))
        return _editor_launch(
            ctx, a, p, action="cleanup",
            close_info={"closed": bool(killed), "method": "cleanup"},
            extra_json={
                "killed": killed,
                "failed": failed_kill,
                "kept_healthy": kept_healthy,
                "kept_headless": kept_headless,
                "pruned_screenshots": pruned_shots,
                "recent_crashes": crashes_info[:3],
                "reopen": True,
            },
        )

    if a.json:
        OUT.result(doc)
        return EXIT_OK if not failed_kill else EXIT_FAIL

    prefix = "Would clean up: " if OUT.dry_run else "Cleaned up: "
    if killed:
        OUT.info(prefix + ", ".join("%s (pid %d, %s)" % (k["name"], k["pid"], k["reason"]) for k in killed) + ".")
    else:
        OUT.info("No crashed or hung Unreal processes found for %s." % p.name)
    for kh in kept_healthy:
        if kh["modal_blocked"] or kh["popups"]:
            OUT.warn("Editor pid %d is responsive with an open popup — left running. Inspect with `uak editor popups` "
                     "and decide with `uak editor popup`." % kh["pid"])
        else:
            OUT.info("Editor pid %d is healthy and responsive — left running (use `uak editor close` or `restart`)."
                     % kh["pid"])
    if kept_headless:
        OUT.info("Left %d headless commandlet process(es) running (pass `--include-headless` to terminate orphan "
                 "headless runs)." % len(kept_headless))
    if failed_kill:
        OUT.error("Could not terminate: %s" % ", ".join("%s (pid %d)" % (x["name"], x["pid"]) for x in failed_kill))
    if crashes_info:
        top = crashes_info[0]
        OUT.info("Latest crash: %s (%s) — %s (run `uak logs --crash` for full report)"
                 % (top["time"], os.path.basename(top["path"]), top["line"][:140]))
    return EXIT_OK if not failed_kill else EXIT_FAIL


def cmd_editor(ctx, a):
    p = ctx.project()
    _require_game(p, "editor")
    action = getattr(a, "action", None) or "open"
    if action not in ("close", "restart") and getattr(a, "save", False):
        raise UakError("--save only applies to `uak editor close` or `uak editor restart`", EXIT_USAGE)
    if action == "close":
        code, info = _editor_close(ctx, a, p)
        if a.json:
            OUT.result(info)
        return code
    if action == "restart":
        code, close_info = _editor_close(ctx, a, p, quiet_if_closed=True)
        if code != EXIT_OK:
            return code
        target_map = a.map or close_info.get("map") or None
        return _editor_launch(ctx, a, p, map_override=target_map, action="restart", close_info=close_info)
    if action == "popups":
        return _editor_popups(ctx, a, p)
    if action == "popup":
        return _editor_popup_act(ctx, a, p)
    if action == "cleanup":
        return _editor_cleanup(ctx, a, p)
    return _editor_launch(ctx, a, p, action="open")


def _py_headless(ctx, a, code_text):
    r = _py_headless_run(ctx, a, code_text)
    if OUT.dry_run:
        if a.json:
            OUT.result({"ok": True, "dry_run": True, "mode": "headless", "log": r["log"], "exit_code": EXIT_OK})
        return EXIT_OK
    code = r["code"]
    if a.json:
        OUT.result({"ok": code == EXIT_OK, "mode": "headless", "exit_code": code, "editor_exit_code": r["rc"],
                    "log": r["log"], "output": r["lines"]})
    elif code != EXIT_OK:
        OUT.error("python script failed (editor exit code %s%s); log: %s"
                  % (r["rc"], ", Python error" if r["py_error"] else "", r["log"]))
    return code


def _py_headless_run(ctx, a, code_text, log_name="py", echo=None, command="py --headless"):
    """Run Python in a headless editor (-run=pythonscript). Returns {"code", "rc", "timed_out", "py_error", "log",
    "lines"}; lines holds the LogPython, traceback, error and fatal lines (echo(line) -> bool decides what is also
    printed; the default prints them unless --json)."""
    p = ctx.project()
    _require_game(p, command)
    st = editor_state(p)
    if st.running and not getattr(a, "force", False) and not OUT.dry_run:
        who = " (pid %s)" % ", ".join(str(x) for x in st.pids) if st.pids else ""
        live_cmd = "uak %s --live" % command.split()[0]
        live = ("run it live through the bridge (`%s`), " % live_cmd if p.editor_link == "bridge" else
                "use the native toolsets for editor work, " if p.editor_link == "native" else "")
        raise UakError("the editor has this project open%s, so uak does not start a headless editor beside it (a "
                       "second instance loads the same packages and rewrites the user's Saved/Config on exit)" % who,
                       EXIT_USAGE, hint="%sclose the editor (`uak editor close`, or ask the human if unsaved), or "
                                        "pass --force to run a second, isolated editor instance anyway." % live)
    e = ctx.engine()
    editor_cmd = e.require(e.editor(cmd=True), "Editor (Cmd) binary")
    warn_live_coding_pending(p, "headless Python")
    created_tmp = False
    if getattr(a, "file", None):
        script = norm_user_path(a.file)
    else:
        script = os.path.join(p.local_dir, "tmp", "uak_%s_%s_%s.py" % (log_name.replace("-", "_"), timestamp(),
                                                                        uuid.uuid4().hex[:4]))
        if not OUT.dry_run:
            ensure_dir(os.path.dirname(script))
            with open(script, "w", encoding="utf-8") as f:
                f.write(code_text)
            created_tmp = True
    try:
        plugins = p.plugins(e.root)
        if not plugins.is_enabled("PythonScriptPlugin"):
            OUT.warn("PythonScriptPlugin %s; -run=pythonscript will fail"
                     % _python_plugin_gap(plugins, os.path.basename(p.uproject)))
        # Forward slashes: UE's ExecutePythonScript commandlet treats \t/\r/\n in -script= as escape sequences on Windows
        script_arg = script.replace("\\", "/")
        cmd = [editor_cmd, p.uproject, "-run=pythonscript", "-script=" + script_arg, "-unattended", "-nopause",
               "-nosplash", "-nullrhi", "-nosound"]
        if TEST_USERDIR_ISOLATION and not getattr(a, "shared_saved", False):
            userdir = _isolated_userdir(p)
            if not OUT.dry_run:
                ensure_dir(userdir)
            cmd.append("-UserDir=" + userdir)
        log_path = _new_log_path(os.path.join(p.local_dir, "logs"), log_name, make=not OUT.dry_run)
        lines = []
        show = echo if echo is not None else (lambda line: not a.json)

        def collect(line):
            if "LogPython" in line or "Traceback" in line or ": Error:" in line or "Fatal" in line:
                lines.append(line)
                return bool(show(line))
            return False

        rc, timed_out = run_logged(cmd, log_path, cwd=p.dir, echo=collect, timeout=a.timeout or 1800)
        py_error = any("LogPython: Error" in l or "Traceback" in l for l in lines)
        code = EXIT_TIMEOUT if timed_out else (EXIT_FAIL if rc != 0 or py_error else EXIT_OK)
        return {"code": code, "rc": rc, "timed_out": timed_out, "py_error": py_error, "log": log_path, "lines": lines}
    finally:
        if created_tmp:
            try:
                if os.path.exists(script):
                    os.remove(script)
            except OSError:
                pass
        _prune_local_tmp(p)
        _prune_local_logs(p)


def _live_tool_call(ctx, a, kind, value, label):
    text, is_error, spec, res = _live_tool_run(ctx, a, kind, value, label)
    if res is None:
        if a.json:
            OUT.result({"ok": True, "dry_run": True, "mode": "live", "kind": kind, "exit_code": EXIT_OK})
        return EXIT_OK              # dry run
    if a.json:
        OUT.result({"ok": not is_error, "mode": "live", "tool": describe_spec(spec), "text": text, "result": res})
    elif text:
        OUT.text(text)
    return EXIT_FAIL if is_error else EXIT_OK


def _live_tool_run(ctx, a, kind, value, label):
    """Call the editor's tool of `kind` (python, console) through the MCP link. Returns (text, is_error, spec,
    result); result is None on a dry run."""
    p = ctx.project()
    if p.editor_link == "none":
        raise UakError("no editor link configured (editor.link is 'none' in AgentKit/project.json)", EXIT_USAGE,
                       hint="Re-run AgentKit setup to enable the editor link, or use `uak py --headless`.")
    if OUT.dry_run:
        if p.editor_link == "bridge":
            how = TOOL_KINDS[kind]["direct"][0]
        else:
            how = "<%s tool found via tools/list or list_toolsets and the describe tool, then call_tool>" % kind
        announce_mcp(p.editor_url, "tools/call", "%s (%s, %d chars)" % (how, label, len(value)))
        return "", False, None, None
    client = McpClient(p.editor_url, timeout=a.timeout or 600)
    try:
        spec = resolve_editor_tool(client, kind)
        if spec is None:
            raise UakError("the editor MCP server at %s exposes no %s tool" % (p.editor_url, label), EXIT_ENV,
                           hint=NO_NATIVE_TOOL_HINT[kind])
        res = invoke_editor_tool(client, spec, editor_tool_args(spec, kind, value), timeout=a.timeout or 600)
    except McpUnreachable as e:
        raise UakError(e.message, EXIT_ENV, hint=e.hint or mcp_unreachable_hint(p))
    finally:
        client.close()
    text = unwrap_return_value(tool_result_text(res))
    return text, bool(res.get("isError")), spec, res


def cmd_py(ctx, a):
    if (a.file is None) == (a.code is None):
        raise UakError("give exactly one of FILE or -c CODE", EXIT_USAGE)
    if a.file is not None:
        path = norm_user_path(a.file)
        if not os.path.isfile(path):
            raise UakError("script not found: %s" % path, EXIT_USAGE)
        code_text = read_text(path)
    else:
        code_text = a.code
    p = ctx.project()
    mode = "live" if a.live else "headless" if a.headless else None
    if mode is None:
        running = editor_state(p).running
        if running and p.editor_link == "none":
            raise UakError("the editor has this project open and there is no editor link, so `uak py` cannot run "
                           "live and must not start a headless editor beside the open one", EXIT_USAGE,
                           hint="Close the editor (`uak editor close`, or ask the human if unsaved), then run "
                                "`uak py FILE --headless`; or re-run AgentKit setup to add an editor link.")
        if running and p.editor_link == "native":
            # Epic's MCP has a tool for editor Python on UE 5.9 (execute_python) and none this kit knows of on UE
            # 5.8, and a headless run must not share the project with an open editor: refuse instead of guessing
            # (`--live` tries whatever Python tool the server offers)
            raise UakError("the editor is open and `uak py` does not pick a mode by itself on the native editor link "
                           "(Epic's MCP)", EXIT_USAGE,
                           hint="Pass --live to try the editor's own Python tool (UE 5.9: `execute_python`; UE "
                                "5.8: none that this kit knows of; uak asks the editor what it has and says so when "
                                "there is none), or close the editor (`uak editor close`, or ask the human if "
                                "unsaved), then run `uak py FILE --headless`.")
        mode = "live" if running else "headless"
        OUT.info("(py: using %s mode)" % mode)
    if mode == "live":
        return _live_tool_call(ctx, a, "python", code_text, "Python")
    return _py_headless(ctx, a, code_text)


# ---------------------------------------------------------------------------
# AgentKitGraph self-test: proves the compiled plugin works on this engine with a throwaway Blueprint
# ---------------------------------------------------------------------------
SELFTEST_MARKER = "UAK_SELFTEST_RESULT "
GRAPH_REBUILD_HINT = ("Save and close the editor, run `uak build` (a full build: Live Coding cannot add the plugin's "
                      "new functions), run `uak graph-selftest` while the editor is still closed, then open the editor "
                      "again.")


def graph_plugin_binaries(project):
    """The compiled AgentKitGraph editor module files (UE5 UnrealEditor-, UE4 UE4Editor- prefixes)."""
    hit = project.plugins().locate("AgentKitGraph")
    plugin_dir = os.path.dirname(hit[1]) if hit else os.path.join(project.dir, "Plugins", "AgentKitGraph")
    binaries = os.path.join(plugin_dir, "Binaries")
    found = []
    # UBT names: [lib]UnrealEditor-AgentKitGraph[-Win64-DebugGame].dll|.so|.dylib (lib on Linux; the suffix for any
    # configuration but Development); UE4Editor- on UE4
    for prefix in ("", "lib"):
        for editor in ("UnrealEditor", "UE4Editor"):
            for tail in (".*", "-*"):
                for f in glob_in(binaries, "*", prefix + editor + "-AgentKitGraph" + tail):
                    if f not in found and not f.lower().endswith((".modules", ".target")):
                        found.append(f)
    return found


def graph_plugin_stale(project, binary):
    """UFUNCTION names declared in the plugin's header that the compiled binary does not contain (the binary was
    built from older sources: an AgentKit update changed the plugin). [] when it cannot tell."""
    hit = project.plugins().locate("AgentKitGraph")
    plugin_dir = os.path.dirname(hit[1]) if hit else os.path.join(project.dir, "Plugins", "AgentKitGraph")
    header = os.path.join(plugin_dir, "Source", "AgentKitGraph", "Public", "AgentKitGraphLibrary.h")
    try:
        names = re.findall(r"UFUNCTION\([^)]*\)\s*static\s+\w+\s+(\w+)\s*\(", read_text(header))
        with open(binary, "rb") as f:
            data = f.read()
    except (OSError, IOError):
        return []
    if not names or len(data) < 1024:
        return []
    return [n for n in names if n.encode("ascii") not in data and n.encode("utf-16-le") not in data]


GRAPH_SOURCE_NEWER_SECONDS = 900    # a version control sync writes source and binary minutes apart, in any order


def graph_plugin_source_newer(project, binary):
    """(file, its time) of the plugin's newest C++ file when it is more than GRAPH_SOURCE_NEWER_SECONDS newer than
    the compiled binary, else None. 7.1: an AgentKit update can change the plugin's C++ without adding a function
    (6.9 did), which the name check of graph_plugin_stale cannot see; doctor then called an old binary "compiled"."""
    hit = project.plugins().locate("AgentKitGraph")
    plugin_dir = os.path.dirname(hit[1]) if hit else os.path.join(project.dir, "Plugins", "AgentKitGraph")
    newest = None
    try:
        built = os.path.getmtime(binary)
        for folder, _dirs, files in os.walk(os.path.join(plugin_dir, "Source")):
            for name in files:
                if name.lower().endswith((".h", ".cpp", ".cs")):
                    full = os.path.join(folder, name)
                    t = os.path.getmtime(full)
                    if newest is None or t > newest[1]:
                        newest = (full, t)
    except (OSError, IOError):
        return None
    if newest and newest[1] - built > GRAPH_SOURCE_NEWER_SECONDS:
        return newest
    return None


SELFTEST_GRAPH = "EventGraph"
GRAPH_SELFTEST_PY = r"""
# UE AgentKit graph self-test: runs inside the editor's Python. Creates a throwaway Actor Blueprint, exercises the
# AgentKitGraphLibrary calls that need no editor window (FocusGraph and ScreenshotGraph are only checked to exist),
# compiles, then deletes the asset (unless KEEP). Prints one JSON report line.
import json
import re
import traceback
import unreal

KEEP = __KEEP__
FOLDER = __FOLDER__
NAME = __NAME__
GRAPH = __GRAPH__
report = {"ok": False, "steps": [], "asset": FOLDER + "/" + NAME, "kept": False}
state = {}


def step(name, func):
    entry = {"step": name, "ok": False}
    try:
        detail = func()
        entry["ok"] = True
        if detail is not None:
            entry["detail"] = detail
            if str(detail).startswith("skipped"):
                entry["skipped"] = True
    except Exception as exc:  # noqa: BLE001 - every step is reported, none may stop the report
        entry["error"] = "%s: %s" % (type(exc).__name__, exc)
        entry["trace"] = traceback.format_exc().splitlines()[-3:]
    report["steps"].append(entry)
    return entry["ok"]


def call(result_text):
    data = json.loads(result_text)
    if not data.get("ok"):
        raise RuntimeError(data.get("error") or str(result_text)[:200])
    return data


def guids_of(data):
    return [n.get("guid") for n in data.get("nodes", []) if n.get("guid")]


def _parse_ue_color(text):
    m = re.match(r"^\(R=([-\d.]+),G=([-\d.]+),B=([-\d.]+)(?:,A=([-\d.]+))?\)$", str(text or "").strip())
    if not m:
        return None
    return (float(m.group(1)), float(m.group(2)), float(m.group(3)))


REBUILD = ("save and close the editor, run `uak build` (a full build: Live Coding cannot add the plugin's new "
           "functions), run `uak graph-selftest` while the editor is still closed, then open the editor again")


def plugin():
    lib = getattr(unreal, "AgentKitGraphLibrary", None)
    if lib is None:
        raise RuntimeError("unreal.AgentKitGraphLibrary is missing: the AgentKitGraph plugin is not compiled or not "
                           "enabled (" + REBUILD + ")")
    state["lib"] = lib
    return "unreal.AgentKitGraphLibrary found"


def not_in_pie():
    sub = getattr(unreal, "LevelEditorSubsystem", None)
    get = getattr(unreal, "get_editor_subsystem", None)
    if sub is None or get is None:
        return "skipped: this engine cannot tell whether Play In Editor runs"
    if get(sub).is_in_play_in_editor():
        raise RuntimeError("Play In Editor is running: stop it first (assets cannot be deleted during PIE)")
    return "not in Play In Editor"


def screenshot_api():
    missing = [n for n in ("focus_graph", "screenshot_graph") if not hasattr(state["lib"], n)]
    if missing:
        raise RuntimeError("the compiled plugin predates graph screenshots (%s missing): " % ", ".join(missing)
                           + REBUILD)
    return "focus_graph and screenshot_graph present (captures need the live editor: ue_graph_screenshot)"


def create():
    tools = unreal.AssetToolsHelpers.get_asset_tools()
    factory = unreal.BlueprintFactory()
    factory.set_editor_property("parent_class", unreal.Actor)
    bp = tools.create_asset(NAME, FOLDER, unreal.Blueprint, factory)
    if bp is None:
        raise RuntimeError("AssetTools.create_asset returned None")
    state["bp"] = bp
    return bp.get_path_name()


def list_graphs():
    data = call(state["lib"].list_graphs(state["bp"]))
    names = [g.get("name") for g in data.get("graphs", [])]
    if GRAPH not in names:
        raise RuntimeError("no %s among %s" % (GRAPH, names))
    return names


def list_nodes():
    data = call(state["lib"].list_nodes(state["bp"], GRAPH))
    state["guids0"] = guids_of(data)
    return "%d nodes" % len(state["guids0"])


def add_comment():
    want_text = "AgentKit self-test comment"
    res = call(state["lib"].add_comment(state["bp"], GRAPH, want_text, -600, -400, 400, 120, "teal"))
    nodes = call(state["lib"].list_nodes(state["bp"], GRAPH)).get("nodes", [])
    new_nodes = [n for n in nodes if n.get("guid") and n.get("guid") not in state["guids0"]]
    if len(new_nodes) != 1:
        raise RuntimeError("expected 1 new node after add_comment, found %d" % len(new_nodes))
    node = new_nodes[0]
    got_text = node.get("comment") if "comment" in node else (res.get("node") or {}).get("comment")
    if got_text != want_text:
        raise RuntimeError("add_comment did not keep its text: expected %r, got %r" % (want_text, got_text))
    got_color = node.get("color") if "color" in node else (res.get("node") or {}).get("color")
    rgb = _parse_ue_color(got_color)
    if not rgb or not (rgb[0] < 0.30 and rgb[1] > 0.45 and rgb[2] > 0.40):
        raise RuntimeError("add_comment did not keep teal colour: got %r" % (got_color,))
    state["comment"] = node["guid"]
    return "comment node %s" % node["guid"]


def export():
    data = call(state["lib"].export_graph_text(state["bp"], GRAPH, [state["comment"]]))
    text = data.get("text") or ""
    if "Begin Object" not in text:
        raise RuntimeError("export text has no Begin Object block")
    state["text"] = text
    return "%d characters" % len(text)


def import_():
    data = call(state["lib"].import_graph_text(state["bp"], GRAPH, state["text"], 0, 300))
    created = guids_of(data)
    if len(created) != 1:
        raise RuntimeError("expected 1 imported node, got %d" % len(created))
    state["imported"] = created
    return "imported %s" % created[0]


def delete_nodes():
    call(state["lib"].delete_nodes(state["bp"], GRAPH, state["imported"]))
    guids = guids_of(call(state["lib"].list_nodes(state["bp"], GRAPH)))
    if any(g in guids for g in state["imported"]):
        raise RuntimeError("the imported node is still there after delete_nodes")
    return "%d nodes" % len(guids)


def comment_around():
    if not state["guids0"]:
        return "skipped: the new Blueprint has no nodes to surround"
    want_text = "Self-test: placeholder events. What: nothing yet. Why: engine default"
    before = set(guids_of(call(state["lib"].list_nodes(state["bp"], GRAPH))))
    res = call(state["lib"].add_comment_around_nodes(state["bp"], GRAPH, state["guids0"],
                                                     want_text, "orange", 40))
    nodes = call(state["lib"].list_nodes(state["bp"], GRAPH)).get("nodes", [])
    added = [n for n in nodes if n.get("guid") and n.get("guid") not in before]
    node = added[0] if added else (res.get("node") or {})
    got_text = node.get("comment")
    if got_text != want_text:
        raise RuntimeError("add_comment_around_nodes did not keep its text: expected %r, got %r"
                           % (want_text, got_text))
    got_color = node.get("color")
    rgb = _parse_ue_color(got_color)
    if not rgb or not (rgb[0] > 0.70 and rgb[1] > 0.35 and rgb[2] < 0.35):
        raise RuntimeError("add_comment_around_nodes did not keep orange colour: got %r" % (got_color,))
    return "comment box around %d nodes" % len(state["guids0"])


def arrange():
    call(state["lib"].arrange_graph(state["bp"], GRAPH, 0, 0))
    return "arranged"


def set_positions():
    # the test's own comment node always exists; the plugin snaps positions to the 16-unit graph grid
    guid = state["comment"]
    target = (1232, 560)
    call(state["lib"].set_node_positions(state["bp"], GRAPH, json.dumps([{"guid": guid, "x": target[0],
                                                                          "y": target[1]}])))
    for n in call(state["lib"].list_nodes(state["bp"], GRAPH)).get("nodes", []):
        if n.get("guid") == guid:
            x, y = int(n.get("x", 0)), int(n.get("y", 0))
            if abs(x - target[0]) > 16 or abs(y - target[1]) > 16:
                raise RuntimeError("node did not move: it is at %s,%s, asked for %s,%s" % (x, y, target[0], target[1]))
            return "moved to %s,%s" % (x, y)
    raise RuntimeError("the moved node was not found")


def event_net_mode():
    text = ("Begin Object Class=/Script/BlueprintGraph.K2Node_CustomEvent Name=\"K2Node_CustomEvent_0\"\n"
            "   CustomFunctionName=\"UAK_SelfTestEvent\"\n   NodePosX=0\n   NodePosY=800\nEnd Object\n")
    try:
        created = guids_of(call(state["lib"].import_graph_text(state["bp"], GRAPH, text, 0, 0)))
    except Exception as exc:  # noqa: BLE001 - a hand-written node may not import on every engine
        return "skipped: a custom event could not be imported from text here (%s)" % exc
    if not created:
        return "skipped: the custom event import created no node"
    call(state["lib"].set_custom_event_net_mode(state["bp"], "UAK_SelfTestEvent", "server", True))
    call(state["lib"].delete_nodes(state["bp"], GRAPH, created))
    return "UAK_SelfTestEvent set to Run on Server, Reliable, then deleted"


def variable():
    lib = getattr(unreal, "BlueprintEditorLibrary", None)
    add = getattr(lib, "add_member_variable", None) if lib is not None else None
    if add is None:
        return "skipped: BlueprintEditorLibrary.add_member_variable is not available in this engine"
    basic = getattr(lib, "get_basic_type_by_name", None)
    try:
        if basic is not None:
            pin = basic("bool")
        else:
            pin = unreal.EdGraphPinType()
            pin.set_editor_property("pin_category", "bool")
    except Exception as exc:  # noqa: BLE001 - the pin type is not scriptable on every engine
        return "skipped: no scriptable bool pin type here (%s)" % exc
    if not add(state["bp"], "SelfTestFlag", pin):
        raise RuntimeError("add_member_variable returned false")
    state["var"] = True
    return "SelfTestFlag (bool) added"


def replication():
    if not state.get("var"):
        return "skipped: no variable was added"
    call(state["lib"].set_variable_replication(state["bp"], "SelfTestFlag", "replicated", "None"))
    return "SelfTestFlag replicated"


def compile_():
    data = call(state["lib"].compile_blueprint(state["bp"]))
    return "%s errors, %s warnings" % (data.get("num_errors", 0), data.get("num_warnings", 0))


def cleanup():
    lib = unreal.EditorAssetLibrary
    if KEEP:
        lib.save_loaded_asset(state["bp"])
        report["kept"] = True
        return "kept and saved"
    if lib.delete_loaded_asset(state["bp"]):
        return "deleted"
    if lib.delete_asset(report["asset"]):
        return "deleted by path"
    raise RuntimeError("could not delete %s: delete it in the Content Browser" % report["asset"])


if step("plugin", plugin) and step("not_in_pie", not_in_pie) and step("screenshot_api", screenshot_api) \
        and step("create", create):
    for _name, _func in (("list_graphs", list_graphs), ("list_nodes", list_nodes), ("add_comment", add_comment),
                         ("export", export), ("import", import_), ("delete_nodes", delete_nodes),
                         ("comment_around", comment_around), ("arrange", arrange), ("set_positions", set_positions),
                         ("event_net_mode", event_net_mode), ("variable", variable), ("replication", replication),
                         ("compile", compile_)):
        step(_name, _func)
    step("cleanup", cleanup)
report["ok"] = all(s["ok"] for s in report["steps"])
print("__MARKER__" + json.dumps(report))
"""


def _selftest_code(keep):
    user = re.sub(r"[^A-Za-z0-9_]", "_", os.environ.get("USERNAME") or os.environ.get("USER") or "agentkit")
    folder = "/Game/Developers/%s/AgentKitSelfTest" % user
    name = "BP_AgentKitSelfTest_%s" % uuid.uuid4().hex[:6]
    code = GRAPH_SELFTEST_PY.replace("__KEEP__", "True" if keep else "False")
    code = code.replace("__FOLDER__", json.dumps(folder)).replace("__NAME__", json.dumps(name))
    code = code.replace("__GRAPH__", json.dumps(SELFTEST_GRAPH)).replace("__MARKER__", SELFTEST_MARKER)
    # one function, called and deleted: the bridge runs live Python in the agent's persistent session scope, which
    # must not keep the test's helper names
    body = "\n".join(("    " + line) if line.strip() else "" for line in code.strip("\n").splitlines())
    code = "def _uak_graph_selftest():\n%s\n\n\ntry:\n    _uak_graph_selftest()\nfinally:\n    del _uak_graph_selftest\n" % body
    return code, folder + "/" + name


def _selftest_report(lines):
    """The JSON report from the editor's output lines, or None."""
    for line in reversed(lines or []):
        if SELFTEST_MARKER in line:
            try:
                data = json.loads(line.split(SELFTEST_MARKER, 1)[1].strip())
            except ValueError:
                return None
            return data if isinstance(data, dict) else None
    return None


def cmd_graph_selftest(ctx, a):
    p = ctx.project()
    _require_game(p, "graph-selftest")
    if not cfg_get(p.config, "graph_plugin"):
        OUT.warn("graph_plugin is off in AgentKit/project.json: unless the AgentKitGraph plugin was added by hand, the "
                 "test will report the library as missing (re-run AgentKit setup with --graph-plugin)")
    code, asset = _selftest_code(a.keep)
    mode = "live" if a.live else "headless" if a.headless else None
    if mode is None:
        running = editor_state(p).running
        if running and p.editor_link == "bridge":
            mode = "live"
        elif running:
            raise UakError("the editor has this project open and %s, so the self-test does not pick the open editor "
                           "by itself" % ("the native link (Epic's MCP) may have no tool for editor Python"
                                          if p.editor_link == "native" else "there is no editor link"), EXIT_USAGE,
                           hint="Close the editor (`uak editor close`, or ask the human if unsaved), then run "
                                "`uak graph-selftest --headless`."
                           + (" On UE 5.9 `uak graph-selftest --live` can try the editor's own `execute_python` tool."
                              if p.editor_link == "native" else ""))
        else:
            mode = "headless"
        OUT.info("(graph-selftest: %s mode, test asset %s)" % (mode, asset))
    if mode == "headless" and not OUT.dry_run and not graph_plugin_binaries(p):
        # a headless editor would stop on the missing module; live, the script's own plugin step reports it
        raise UakError("the AgentKitGraph plugin is not compiled (no AgentKitGraph editor module under "
                       "Plugins/AgentKitGraph/Binaries)", EXIT_ENV, hint=GRAPH_REBUILD_HINT)
    if mode == "live":
        text, is_error, _spec, res = _live_tool_run(ctx, a, "python", code, "Python")
        if res is None:
            if a.json:
                OUT.result({"ok": True, "dry_run": True, "mode": "live", "asset": asset, "exit_code": EXIT_OK})
            return EXIT_OK
        lines = (text or "").splitlines()
        log = None
        editor_rc = None
    else:
        def quiet(line):
            return not a.json and SELFTEST_MARKER not in line and ("Traceback" in line or ": Error:" in line
                                                                    or "Fatal" in line)
        r = _py_headless_run(ctx, a, code, log_name="graph-selftest", echo=quiet, command="graph-selftest --headless")
        if OUT.dry_run:
            if a.json:
                OUT.result({"ok": True, "dry_run": True, "mode": "headless", "asset": asset, "log": r["log"],
                            "exit_code": EXIT_OK})
            return EXIT_OK
        lines = list(r["lines"])
        log = r["log"]
        editor_rc = r["rc"]
        if _selftest_report(lines) is None and os.path.isfile(log):
            lines += tail_lines(log, 200)
    report = _selftest_report(lines)
    if report is None:
        timed_out = mode == "headless" and r["timed_out"]
        why = "timed out" if timed_out else "the self-test script printed no report"
        fail_rec = {"version": UAK_VERSION, "ok": False, "time": iso_now(), "mode": mode,
                    "failed": ["no report (%s)" % ("timed out" if timed_out else "editor exit code %s" % editor_rc)],
                    "engine": str(p.machine.get("engine_version") or "")}
        _update_session(p, lambda s: (s.__setitem__("graph_selftest", fail_rec), True)[1])
        detail = {"ok": False, "mode": mode, "asset": asset, "log": log, "editor_exit_code": editor_rc,
                  "error": why}
        if a.json:
            OUT.result(detail)
        else:
            OUT.error("graph self-test: %s (%s mode%s)%s"
                      % (why, mode, ", editor exit code %s" % editor_rc if editor_rc is not None else "",
                         "; log: %s" % log if log else ""))
            for line in lines[-12:]:
                OUT.text("  " + line)
            OUT.text("The test asset may still exist at %s (Content Browser: Settings > Show Developers Content)."
                     % asset)
        return EXIT_TIMEOUT if timed_out else EXIT_FAIL
    steps = report.get("steps") or []
    failed = [s["step"] for s in steps if not s.get("ok")]
    skipped = [s["step"] for s in steps if s.get("skipped")]
    library_missing = any(s.get("step") in ("plugin", "screenshot_api") and not s.get("ok") for s in steps[:3])
    ok = bool(report.get("ok"))
    record = {"version": UAK_VERSION, "ok": ok, "time": iso_now(), "mode": mode, "failed": failed,
              "skipped": skipped, "engine": str(p.machine.get("engine_version") or "")}
    _update_session(p, lambda s: (s.__setitem__("graph_selftest", record), True)[1])
    if a.json:
        OUT.result({"ok": ok, "mode": mode, "asset": asset, "log": log, "steps": steps, "failed": failed,
                    "skipped": skipped, "kept": bool(report.get("kept")), "library_missing": library_missing})
    else:
        OUT.text("AgentKitGraph self-test (%s mode) on %s: %s%s" % (mode, asset, "PASS" if ok else "FAIL",
                                                                   " (%d skipped: %s)" % (len(skipped), ", ".join(skipped))
                                                                   if skipped else ""))
        for s in steps:
            flag = "skip" if s.get("skipped") else ("ok" if s.get("ok") else "FAIL")
            OUT.text("  %-4s %-16s %s" % (flag, s.get("step"), s.get("detail") or s.get("error") or ""))
            if not s.get("ok"):
                for t in s.get("trace") or []:
                    OUT.text("       %s" % t)
        if report.get("kept"):
            OUT.text("Test asset kept at %s: delete it when done (Content Browser: Settings > Show Developers "
                     "Content)." % asset)
        elif not ok and failed and failed[-1] == "cleanup":
            OUT.text("The test asset may still exist at %s: delete it in the Content Browser (Settings > Show "
                     "Developers Content)." % asset)
        if log:
            OUT.info("   log: %s" % log)
        if library_missing:
            OUT.text("Hint: " + GRAPH_REBUILD_HINT)
    if library_missing:
        return EXIT_ENV
    return EXIT_OK if ok else EXIT_FAIL


def cmd_console(ctx, a):
    command = " ".join(a.command).strip()
    if not command:
        raise UakError("give a console command", EXIT_USAGE)
    return _live_tool_call(ctx, a, "console", command, "console")


def read_packet_profiles(engine, project):
    names = {}
    files = [os.path.join(engine.dir, "Config", "BaseEngine.ini"), os.path.join(project.dir, "Config", "DefaultEngine.ini")]
    for path in files:
        try:
            text = read_text(path)
        except (OSError, IOError):
            continue
        for m in re.finditer(r"^\s*\[PacketSimulationProfile\.([A-Za-z0-9_]+)\]", text, re.M):
            names[m.group(1).lower()] = m.group(1)
    return names


def net_emulation_args(engine, project, level):
    level = (level or "none").strip().lower()
    if level in ("", "none", "off"):
        return []
    profiles = read_packet_profiles(engine, project)
    if level in profiles:
        return ["-PktEmulationProfile=" + profiles[level]]
    preset = NET_PRESETS.get(level)
    if preset is None:
        raise UakError("unknown --net level %r (average, bad, terrible, none, or a PacketSimulationProfile name)"
                       % level, EXIT_USAGE)
    if engine.major >= 5:
        return ["-%s=%d" % (k, v) for k, v in preset]
    values = dict(preset)
    lag = (values["PktLagMin"] + values["PktLagMax"]) // 2
    return ["-PktLag=%d" % lag, "-PktLagVariance=%d" % (values["PktLagMax"] - lag), "-PktLoss=%d" % values["PktLoss"]]


def find_server_binary(project, engine, plat):
    """A staged/packaged dedicated server, if one exists (Binaries/ builds need cooked content)."""
    cook = {"Win64": "WindowsServer", "Linux": "LinuxServer", "Mac": "MacServer"}.get(plat, plat + "Server")
    _, server_target = resolve_target(project, "server")
    server_target = server_target or (project.name + "Server")
    exe = ".exe" if plat == "Win64" else ""
    roots = [os.path.join(project.dir, "Saved", "StagedBuilds", cook),
             os.path.join(project.dir, "Saved", "Packages", cook)]
    for root in roots:
        for cand in (os.path.join(root, server_target + exe),
                     os.path.join(root, project.name, "Binaries", plat, server_target + exe)):
            if os.path.isfile(cand):
                return cand
    built = os.path.join(project.dir, "Binaries", plat, server_target + exe)
    if os.path.isfile(built):
        OUT.info("Note: %s exists but is not staged; run `uak package --server` to use it. "
                 "Using the editor in -server mode." % built)
    return None


def _server_cmd(ctx, port, map_value, listen):
    p = ctx.project()
    e = ctx.engine()
    plat = host_platform()
    abslog = os.path.join(p.dir, "Saved", "Logs", "%s_%s.log" % (p.name, "Listen" if listen else "Server"))
    if listen:
        m = map_value or default_map(p)
        if not m:
            raise UakError("a listen server needs a map", EXIT_USAGE,
                           hint="Pass --map /Game/Maps/YourMap (no GameDefaultMap in Config/DefaultEngine.ini).")
        editor = e.require(e.editor(), "Editor binary")
        warn_live_coding_pending(p, "the listen server")
        return [editor, p.uproject, m + "?listen", "-game", "-log", "-port=%d" % port, "-windowed",
                "-ResX=960", "-ResY=540", "-WinX=0", "-WinY=40", "-abslog=" + abslog]
    server_bin = find_server_binary(p, e, plat)
    if server_bin:
        cmd = [server_bin]
        if map_value:
            cmd.append(map_value)
        return cmd + ["-log", "-port=%d" % port, "-abslog=" + abslog]
    if not e.can_build("Server") and str(cfg_get(p.config, "net.topology") or "") in ("dedicated", "both"):
        OUT.info("Note: launcher engines cannot build Server targets; using the editor in -server mode "
                 "(a source-built engine is needed for a real dedicated server build).")
    editor = e.require(e.editor(cmd=True), "Editor (Cmd) binary")
    warn_live_coding_pending(p, "the server")
    cmd = [editor, p.uproject]
    if map_value:
        cmd.append(map_value)
    return cmd + ["-server", "-log", "-port=%d" % port, "-abslog=" + abslog]


def cmd_server(ctx, a):
    p = ctx.project()
    _require_game(p, "server")
    port = a.port or 7777
    cmd = _server_cmd(ctx, port, map_arg(p, a.map), a.listen)
    OUT.info("Starting a local %s server on port %d" % ("listen" if a.listen else "dedicated", port))
    if a.background:
        jid = start_job(p, "server", [cmd], p.dir)
        if a.json:
            OUT.result({"ok": True, "background": True, "job_id": jid, "port": port, "listen": bool(a.listen),
                        "dry_run": OUT.dry_run, "command": cmd, "exit_code": EXIT_OK})
        return EXIT_OK
    rc = run_foreground(cmd, cwd=p.dir)
    code = EXIT_OK if rc == 0 else EXIT_FAIL
    if a.json:
        OUT.result({"ok": code == EXIT_OK, "background": False, "port": port, "listen": bool(a.listen),
                    "dry_run": OUT.dry_run, "command": cmd, "exit_code": code, "tool_exit_code": rc})
    return code


def udp_port_in_use(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.bind(("0.0.0.0", port))
        return False
    except OSError:
        return True
    finally:
        s.close()


def cmd_clients(ctx, a):
    p = ctx.project()
    _require_game(p, "clients")
    e = ctx.engine()
    n = a.count
    if n < 1 or n > 16:
        raise UakError("N must be between 1 and 16", EXIT_USAGE)
    host = (a.host or "127.0.0.1:7777").strip()
    hostname, _, port_s = host.partition(":")
    port = int(port_s) if port_s.isdigit() else 7777
    net_args = net_emulation_args(e, p, a.net)
    server_job = None
    if a.map:
        local = hostname in ("127.0.0.1", "localhost", "0.0.0.0", "")
        if local and (OUT.dry_run or not udp_port_in_use(port)):
            OUT.info("No server on port %d: starting a dedicated server on %s first" % (port, a.map))
            server_job = start_job(p, "server", [_server_cmd(ctx, port, map_arg(p, a.map), False)], p.dir)
            if not OUT.dry_run:
                for _ in range(240):
                    if udp_port_in_use(port):
                        break
                    time.sleep(0.5)
                else:
                    OUT.warn("the server did not open port %d within 120s; launching clients anyway" % port)
        else:
            OUT.info("A server is already listening on %s; --map ignored." % host)
    editor = e.require(e.editor(), "Editor binary")
    warn_live_coding_pending(p, "each client")
    pids = []
    cmds = []
    for i in range(n):
        col, row = i % 2, i // 2
        abslog = os.path.join(p.dir, "Saved", "Logs", "%s_Client%d.log" % (p.name, i + 1))
        cmd = [editor, p.uproject, host, "-game", "-windowed", "-ResX=960", "-ResY=540",
               "-WinX=%d" % (col * 960), "-WinY=%d" % (40 + row * 580), "-log", "-abslog=" + abslog] + net_args
        cmds.append(cmd)
        pid = spawn_detached(cmd, cwd=p.dir)
        if pid:
            pids.append(pid)
    if not OUT.dry_run:
        OUT.info("Started %d client(s) (pid %s) connecting to %s%s. Logs: Saved/Logs/%s_Client<N>.log"
                 % (n, ", ".join(str(x) for x in pids), host,
                    (" with net emulation '%s'" % a.net) if net_args else "", p.name))
    if a.json:
        OUT.result({"ok": True, "count": n, "host": host, "pids": pids, "server_job": server_job,
                    "dry_run": OUT.dry_run, "commands": cmds, "exit_code": EXIT_OK})
    return EXIT_OK


# what BuildPlugin puts at the top of its -Package folder, besides names from the plugin's own folder (its
# FilterPlugin.ini can add any of those): BuildPluginCommand.Automation.cs CreateHostProject / FilterPluginFiles
_BUILDPLUGIN_OUTPUTS = ("HostProject", "Binaries", "Content", "Intermediate", "Resources", "Shaders", "Source")
_OS_CLUTTER = ("thumbs.db", "desktop.ini", ".ds_store")


def plugin_package_dir_ok(p, out):
    """May BuildPlugin, which deletes everything in its -Package folder first, use `out`? Yes when it is missing
    or empty, or when it holds an earlier package of this plugin (the descriptor BuildPlugin writes is marked
    "Installed") or what a failed run of it left (HostProject/Plugins/<Plugin>), and nothing else: a top-level
    entry that BuildPlugin cannot have written for this plugin belongs to something else in a shared folder."""
    try:
        entries = os.listdir(out)
    except OSError:
        return True  # missing (BuildPlugin creates it), or not a folder BuildPlugin could empty
    if not entries:
        return True
    descriptor = os.path.basename(p.descriptor_path)
    try:
        # not .git and the like, nor AgentKit: a packaged folder never has those, and they matter elsewhere
        own = [name for name in os.listdir(os.path.dirname(p.descriptor_path))
               if not name.startswith(".") and name.lower() != "agentkit"]
    except OSError:
        own = []
    allowed = set(name.lower() for name in own + [descriptor] + list(_BUILDPLUGIN_OUTPUTS) + list(_OS_CLUTTER))
    if any(name.lower() not in allowed for name in entries):
        return False
    try:
        if read_json_lenient(os.path.join(out, descriptor)).get("Installed") is True:
            return True
    except (OSError, IOError, ValueError, AttributeError):
        pass
    return os.path.isfile(os.path.join(out, "HostProject", "Plugins", os.path.splitext(descriptor)[0], descriptor))


def cmd_package(ctx, a):
    p = ctx.project()
    plat = a.platform or host_platform()
    if p.kind == "plugin":
        out = norm_user_path(a.archive) if a.archive else os.path.join(os.path.dirname(p.dir), p.name + "_Package")
        if not a.force and not plugin_package_dir_ok(p, out):
            inner = os.path.join(out, p.name)
            source = os.path.abspath(os.path.dirname(p.descriptor_path))
            key, src = os.path.normcase(os.path.abspath(inner)), os.path.normcase(source)
            if key == src or key.startswith(os.path.join(src, "")):
                # not the plugin's own folder or one inside it: a sibling, like the default output folder
                inner = os.path.join(os.path.dirname(source), p.name + "_Package")
            raise UakError("%s holds files that are not an earlier package of %s: BuildPlugin deletes everything in "
                           "its output folder before it builds (not to the Recycle Bin)" % (out, p.name), EXIT_USAGE,
                           hint="Package into a new or empty folder (e.g. --archive \"%s\"), or pass --force to let "
                                "BuildPlugin empty this one." % inner)
        return _plugin_build(ctx, a, out, "Packaging")
    e = ctx.engine()
    config = a.config or "Shipping"
    archive = norm_user_path(a.archive) if a.archive else os.path.join(p.dir, "Saved", "Packages")
    if resolve_target(p, "editor")[1]:
        st = editor_state(p)
        if st.running:
            if not a.force:
                who = (" (pid %s)" % ", ".join(str(x) for x in st.pids)) if st.pids else ""
                maybe = "" if st.certain else (" (Could not read editor command lines; if it is another project, "
                                               "pass --force.)")
                raise UakError("refusing to package while the editor is running for this project%s" % who, EXIT_USAGE,
                               hint="BuildCookRun also builds the editor target, which UBT refuses while the editor's "
                                    "Live Coding is active, and the cook would not see changes Live Coding patched "
                                    "into the open editor. Close the editor (`uak editor close`, or ask the human to "
                                    "save and close it), then re-run `uak package`; --force packages anyway.%s" % maybe)
            OUT.warn("--force: packaging although the editor is running")
    e.require(e.uat_script(), "RunUAT")
    cmd = e.uat_tool() + ["BuildCookRun", "-project=" + p.uproject, "-noP4", "-utf8output", "-unattended",
                          "-platform=" + plat, "-clientconfig=" + config, "-build", "-cook", "-stage", "-pak",
                          "-archive", "-archivedirectory=" + archive]
    if a.server:
        cmd += ["-server", "-serverplatform=" + plat, "-serverconfig=" + config]
    if a.client:
        cmd += ["-client"]
    if (a.server and not e.can_build("Server")) or (a.client and not e.can_build("Client")):
        OUT.warn("launcher engines usually cannot build Server/Client targets; use a source-built engine")
    rc = run_foreground(cmd, cwd=p.dir)
    if rc != 0:
        OUT.error("BuildCookRun failed (exit code %s)" % rc)
        if a.json:
            OUT.result({"ok": False, "platform": plat, "config": config, "archive": archive,
                        "dry_run": OUT.dry_run, "exit_code": EXIT_FAIL, "tool_exit_code": rc})
        return EXIT_FAIL
    if not OUT.dry_run:
        OUT.info("Packaged to %s" % archive)
    if a.json:
        OUT.result({"ok": True, "platform": plat, "config": config, "archive": archive,
                    "dry_run": OUT.dry_run, "exit_code": EXIT_OK})
    return EXIT_OK


def _log_dirs(p):
    """The project's Saved/Logs and the isolated Saved/Logs of headless runs (uak test, uak py --headless)."""
    return [os.path.join(p.dir, "Saved", "Logs"), os.path.join(_isolated_userdir(p), "Saved", "Logs")]


def _pick_log(p, name, include_headless=True):
    dirs = _log_dirs(p) if include_headless else [os.path.join(p.dir, "Saved", "Logs")]
    if name:
        for logs in dirs:
            for cand in (name, os.path.join(logs, name), os.path.join(logs, name + ".log")):
                if os.path.isfile(cand):
                    return cand
        matches = [f for logs in dirs for f in glob_in(logs, "*.log") if name.lower() in os.path.basename(f).lower()]
        return max(matches, key=os.path.getmtime) if matches else None
    mains = [m for m in (os.path.join(logs, p.name + ".log") for logs in dirs) if os.path.isfile(m)]
    if mains:
        return max(mains, key=os.path.getmtime)       # the newest of the editor's and the headless run's log
    found = [f for logs in dirs for f in glob_in(logs, "*.log")]
    return max(found, key=os.path.getmtime) if found else None


def _crash_folder_info(d, tail):
    """What a crash report folder says: time, CrashType, ErrorMessage, CallStack, EngineVersion, log tail."""
    info = {"crash": d, "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(d)))}
    ctx_file = os.path.join(d, "CrashContext.runtime-xml")
    if os.path.isfile(ctx_file):
        text = read_text(ctx_file)
        for tag in ("ErrorMessage", "CrashType", "CallStack", "EngineVersion"):
            m = re.search(r"<%s>(.*?)</%s>" % (tag, tag), text, re.S)
            if m:
                info[tag] = _html_unescape(m.group(1)).strip()
    logs = glob_in(d, "*.log")
    if logs:
        log = max(logs, key=os.path.getmtime)
        info["log"] = log
        try:
            info["log_tail"] = _tail_text_lines(log, _CRASH_LOG_TAIL_BYTES)[-tail:] if tail > 0 else []
        except (OSError, IOError):
            info["log_tail"] = []
    return info


def _fatal_log_excerpt(path, tail):
    """The editor log from a few lines before its first fatal line to the end (the call stack follows it)."""
    try:
        lines = _tail_text_lines(path, _CRASH_LOG_TAIL_BYTES)
    except (OSError, IOError):
        return []
    for i, line in enumerate(lines):
        if _FATAL_LOG_RX.search(line):
            return lines[max(0, i - 5):][:max(tail, 80)]
    return lines[-tail:]


def _show_crash(p, a):
    """The crashes announced as new (newest first; the newest one in full), else the newest crash report. Marks the
    new ones seen: the agent has looked, so the session start, `uak info` and `uak doctor` stop announcing them."""
    tail = a.tail or 60
    found = new_crashes(p)
    shown = shown_crashes(found)
    dirs = crash_dirs(p)
    if found and not OUT.dry_run and not getattr(a, "no_mark", False):
        mark_crashes_seen(p, found)
    if not shown and not dirs:
        if a.json:
            OUT.result({"crash": None, "count": 0, "new": []})
        else:
            OUT.text("No crash reports in %s and no fatal error in the newest editor log"
                     % os.path.join(p.dir, "Saved", "Crashes"))
        return EXIT_OK
    item = shown[0] if shown else None
    if item is not None and item["kind"] == "log":
        info = {"crash": None, "log": item["path"], "time": item["time"], "fatal_line": item["line"],
                "log_tail": _fatal_log_excerpt(item["path"], tail)}
    else:
        info = _crash_folder_info(item["path"] if item else dirs[0], tail)
        if item is not None and item.get("type"):
            info["CrashType"] = info.get("CrashType") or item["type"]
    info.update({"count": len(dirs), "new": [{k: v for k, v in c.items() if k != "mtime"} for c in shown]})
    if a.json:
        OUT.result(info)
        return EXIT_OK
    if len(shown) > 1:
        OUT.text("New since the last look (%d), newest first; the newest is shown in full at the end:" % len(shown))
        for c in shown[1:]:
            if c["kind"] == "log":
                OUT.text("  - fatal error in %s (no crash report) at %s: %s" % (c["path"], c["time"], c["line"]))
                continue
            older = _crash_folder_info(c["path"], 0)
            OUT.text("  - %s  [%s]%s" % (c["path"], c["time"], "  %s" % older["CrashType"] if older.get("CrashType")
                                         else ""))
            if older.get("ErrorMessage"):
                OUT.text("    ErrorMessage: %s" % " ".join(older["ErrorMessage"].split())[:300])
            for l in (older.get("CallStack") or "").splitlines()[:15]:
                OUT.text("      " + l.strip())
        OUT.text("")
    if item is None:
        OUT.text("No new crash. Newest crash report (%d total): %s  [%s]" % (len(dirs), info["crash"], info["time"]))
    elif item["kind"] == "log":
        OUT.text("Fatal error in %s (no crash report)  [%s]" % (item["path"], item["time"]))
        OUT.text("Fatal line: %s" % item["line"])
    else:
        OUT.text("New crash (%d crash reports in total): %s  [%s]" % (len(dirs), info["crash"], info["time"]))
    for tag in ("CrashType", "ErrorMessage", "EngineVersion"):
        if info.get(tag):
            OUT.text("%s: %s" % (tag, info[tag]))
    if info.get("CallStack"):
        OUT.text("CallStack:\n" + "\n".join("  " + l.strip() for l in info["CallStack"].splitlines()[:40]))
    if info.get("log_tail"):
        OUT.text("--- %s (%d lines) ---" % (info["log"], len(info["log_tail"])))
        OUT.text("\n".join(info["log_tail"]))
    return EXIT_OK


def cmd_logs(ctx, a):
    p = ctx.project()
    if a.crash:
        return _show_crash(p, a)
    path = _pick_log(p, a.name)
    if not path:
        raise UakError("no log found in %s" % os.path.join(p.dir, "Saved", "Logs"), EXIT_ENV,
                       hint="Run the editor or game once, or pass --name NAME.")
    count = a.tail or 200
    lines = read_text(path).splitlines()
    left_out = 0
    if a.errors:
        # whole messages, repeats folded, errors and ensures before Blueprint warnings: a flood of one warning never
        # pushes an error out of view
        lines, left_out = error_log_lines(lines, count)
    else:
        lines = lines[-count:]
    if a.json:
        result = {"log": path, "errors_only": bool(a.errors), "lines": lines}
        if a.errors:
            result["left_out"] = left_out
        OUT.result(result)
        return EXIT_OK
    if a.errors:
        OUT.info("== %s (%d lines: errors, ensures and assertions first, then Blueprint problems; repeats folded)"
                 % (path, len(lines)))
        if left_out:
            OUT.info("== %d older lines not shown (Blueprint warnings before errors): see them all with --tail %d"
                     % (left_out, len(lines) + left_out))
    else:
        OUT.info("== %s (last %d lines)" % (path, len(lines)))
    if lines:
        OUT.text("\n".join(lines))
    return EXIT_OK


def cmd_jobs(ctx, a):
    p = ctx.project()
    jobs = load_jobs(p)
    if a.id:
        match = [j for j in jobs if j["id"] == a.id] or [j for j in jobs if j["id"].startswith(a.id)]
        if not match:
            raise UakError("no job %r in %s" % (a.id, jobs_dir(p)), EXIT_USAGE)
        job = match[-1]
        lines = tail_lines(job.get("log", ""), a.tail or 40)
        if a.json:
            out = dict((k, v) for k, v in job.items() if not k.startswith("_"))
            out["tail"] = lines
            OUT.result(out)
            return EXIT_OK
        OUT.text("%s  %s  exit=%s  started=%s  finished=%s" % (job["id"], job.get("status"), job.get("exit_code"),
                                                                job.get("started"), job.get("finished") or "-"))
        OUT.text("log: %s" % job.get("log"))
        if lines:
            OUT.text("\n".join(lines))
        return EXIT_OK
    if a.json:
        OUT.result([dict((k, v) for k, v in j.items() if not k.startswith("_")) for j in jobs])
        return EXIT_OK
    if not jobs:
        OUT.text("No background jobs in %s" % jobs_dir(p))
        return EXIT_OK
    for j in jobs:
        OUT.text("%-34s %-10s exit=%-5s %s" % (j["id"], j.get("status"), j.get("exit_code"), j.get("log")))
    return EXIT_OK


