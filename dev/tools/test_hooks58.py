"""Checks for the 5.8 fixes:
- 1 (severity 5): Claude Code's PowerShell tool reaches the hooks: a PowerShell PreToolUse call that writes a .uasset
  or an engine file is denied, one that runs p4 submit is asked about, PostToolUse records its VCS commands; the hook
  lines in .claude/settings.json (shared files, no version control) and .claude/settings.local.json (local files) name
  Bash and PowerShell; with local files on Windows they start Python directly (exec form, no Git Bash needed); setup
  and `uak doctor` say plainly when Git Bash is missing, when the exec form's Python is gone, when Claude Code is too
  old for it, and when older hook lines leave PowerShell out; no Bash deny rule is written (it turns PowerShell off).
- 2 (severity 4): `uak logs --errors` and the bridge's ue_log_tail (errors_only) show the Blueprint problems Unreal
  logs as warnings (Accessed None and the other LogScript warnings, Blueprint Runtime Error, LogBlueprint warnings)
  with their indented call-stack lines, and not ordinary warnings or Print String output.
- 3 (severity 3): on Claude Code the read-only roles lose the editor link's writer tools (disallowedTools), and the
  hook, which knows the calling role from agent_type, denies their edit calls, editor writer calls and shell commands
  that change files, asks about commands it does not know, and lets their read-only commands through; the Director's
  and the specialists' normal commands are decided as before.
- 5 (the second review of 5.8, before it was sent): every line and every command of a shell line is checked (also in
  script blocks and nested shells), bulk deletes are asked about, PowerShell's file commands are read with their
  options in any order, Claude's Monitor tool reaches the hooks; the log filter folds repeats and puts errors first
  (also with an offset), with one error pattern in uak and the bridge; the read-only roles may run everyday searches,
  lose Monitor, SendMessage and TaskStop, are never sent to `uak editor` or `uak py`, and a built-in role made writable
  is writable; on Windows without version control the hook lines start Python directly.

Usage: python3 -I -B tools/test_hooks58.py <src_tree>
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed.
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
sys.path.append(HERE)            # testpaths.py sits next to this script (appended: the standard library wins)
import testpaths  # noqa: E402
FIXTURES = testpaths.FIXTURES
SRC = testpaths.src_tree(sys.argv)
UAK = os.path.join(SRC, "content", "runtime", "uak.py")
BRIDGE_PY = os.path.join(SRC, "content", "bridge_plugin", "Content", "Python")
TEMPLATE = os.path.join(FIXTURES, "proj_template")
E57 = os.path.join(FIXTURES, "UE_5.7")
E58 = os.path.join(FIXTURES, "UE_5.8")
FAILS = []
WORK = testpaths.work_dir("test_hooks58_")
BUNDLE = os.path.join(WORK, "setup_new.cmd")


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else "\n     " + str(detail)[:2000]))
    if not cond:
        FAILS.append(name)


def read(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, IOError, UnicodeDecodeError):
        return default


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def new_project(name, vcs=""):
    proj = os.path.join(WORK, name)
    testpaths.copy_fixture(TEMPLATE, proj)
    env = dict(os.environ)
    env.pop("P4CONFIG", None)
    if vcs == "git":
        for args in (["init", "-q", "."], ["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit",
                                                          "-qm", "init"]):
            subprocess.run(["git"] + args, cwd=proj, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return proj, env


def pin_delegation(args):
    """6.4 made strict delegation the default of a new setup. These tests were written for flexible delegation (the
    Director may edit), so a run that takes every answer as it comes (--yes) and names no delegation gets
    --delegation flexible, as every setup before 6.4 had it. A run that asks its questions, reads an --answers file
    or names a delegation is left alone; so is one that passes delegation=False (the tests of the default)."""
    args = list(args)
    if "--yes" in args and "--delegation" not in args and "--answers" not in args:
        args += ["--delegation", "flexible"]
    return args


def setup(proj, env, args, engine=E57):
    args = pin_delegation(args)
    p = subprocess.run([sys.executable, "-I", "-X", "utf8", BUNDLE, "--project", proj, "--engine", engine] + args,
                       cwd=WORK, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=600)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def hook(proj, event, payload):
    """Run the project's own uak hook (through the POSIX launcher, as the Claude hook line does); (rc, decision or
    None, reason)."""
    log = os.path.join(proj, "AgentKit", ".local", "hooks.log")
    before = os.path.getsize(log) if os.path.isfile(log) else 0
    p = subprocess.run(["sh", os.path.join(proj, "AgentKit", "tools", "uak"), "hook", event, "--agent", "claude"],
                       input=json.dumps(payload).encode("utf-8"), cwd=proj, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=120, env=dict(os.environ, CLAUDE_PROJECT_DIR=proj))
    out = p.stdout.decode("utf-8", "replace").strip()
    err = p.stderr.decode("utf-8", "replace")
    # the hook fails open: on an exception it prints nothing and exits 0, which must not read as "allowed" here
    new = ""
    if os.path.isfile(log):
        with open(log, encoding="utf-8", errors="replace") as f:
            f.seek(before)
            new = f.read()
    crashed = [x for x in new.splitlines() if re.search(r"\b[A-Za-z]+(?:Error|Exception|Interrupt)\b|\[uak \S+ at ", x)]
    if crashed or "Traceback (most recent call last)" in err:
        return p.returncode, "crash", (crashed[-1] if crashed else err)[-400:]
    if not out:
        return p.returncode, None, err
    try:
        spec = json.loads(out)["hookSpecificOutput"]
        return p.returncode, spec.get("permissionDecision"), spec.get("permissionDecisionReason", "")
    except (ValueError, KeyError, TypeError):
        return p.returncode, "?", out


def call(tool, proj, command=None, path=None, role=None, **extra):
    payload = {"session_id": "s58", "cwd": proj, "hook_event_name": "PreToolUse", "tool_name": tool,
               "tool_input": dict(extra)}
    if command is not None:
        payload["tool_input"]["command"] = command
    if path is not None:
        payload["tool_input"]["file_path"] = path
    if role:
        payload.update(agent_id="agent-58", agent_type=role)
    return payload


uak = load("uak_under_test_58", UAK)


# ------------------------------------------------------------------------------------------------ the setup file
def build_bundle():
    p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "bundle.py"), SRC, BUNDLE, "--no-record"],
                       cwd=WORK, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    check("0 the setup file builds from the tree", p.returncode == 0 and os.path.isfile(BUNDLE),
          p.stdout.decode("utf-8", "replace")[-1500:])


def claude_settings(proj, local=False):
    return json.loads(read(os.path.join(proj, ".claude", "settings.local.json" if local else "settings.json"), "{}"))


def shell_matchers(settings, event):
    return [g.get("matcher") for g in (settings.get("hooks") or {}).get(event) or []
            if any("uak" in json.dumps(h) for h in g.get("hooks") or [])]


# ------------------------------------------------------------------------------------------------ 1 PowerShell
PS_PROJECT = {}


def ps_project():
    if "p" not in PS_PROJECT:
        proj, env = new_project("ps_shared", "git")
        rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "bridge", "--allow-editor-config",
                                    "--vcs-files", "shared"])
        check("1 setup (git, shared files, bridge) runs", rc == 0, out[-1500:])
        PS_PROJECT["p"] = proj
    return PS_PROJECT["p"]


def t_powershell_hooks():
    proj = ps_project()
    engine_file = os.path.join(E57, "Engine", "Build", "Build.version")
    cases = [
        ("Set-Content Content/Maps/Main.umap 'x'", "deny"),
        ("Copy-Item -Path C:/Temp/Door.uasset -Destination Content/Door.uasset", "deny"),
        ("Copy-Item notes.txt Content/Blueprints/BP_Door.uasset", "deny"),
        ("New-Item -Path Content -Name Fake.uasset -ItemType File", "deny"),
        ("'x' | Out-File -FilePath Intermediate/Build/x.txt", "deny"),
        ("Set-Content -Path '%s' -Value 5.9" % engine_file, "deny"),
        ("p4 submit -d \"done\"", "ask"),
        ("& p4.exe -c ws revert //depot/MyGame/...", "ask"),
        ("git push origin main", "ask"),
        ("Remove-Item Content/Blueprints/BP_Door.uasset", "ask"),
        ("Remove-Item -Recurse -Force Source/MyGame", "ask"),
    ]
    for command, want in cases:
        rc, got, why = hook(proj, "pre-tool", call("PowerShell", proj, command))
        check("1 PowerShell PreToolUse `%s`: %s" % (command, want), rc == 0 and got == want, "%s %s %s" % (rc, got, why))
    rc, got, why = hook(proj, "pre-tool", call("PowerShell", proj, "Get-ChildItem Source -Recurse | Select-String UFUNCTION"))
    check("1 PowerShell PreToolUse: a read-only command passes (no decision)", rc == 0 and got is None, why)
    log = os.path.join(proj, "AgentKit", ".local", "touched.jsonl")
    before = len(read(log).splitlines())
    post = call("PowerShell", proj, "p4 edit Source/MyGame/MyGame.cpp")
    post["hook_event_name"] = "PostToolUse"
    rc, got, why = hook(proj, "post-tool", post)
    lines = [json.loads(x) for x in read(log).splitlines()[before:] if x.strip()]
    check("1 PowerShell PostToolUse: the VCS command is in the touched-files log",
          rc == 0 and any(e.get("event") == "post-tool" and e.get("tool") == "PowerShell" and e.get("kind") == "vcs"
                          and "p4 edit" in e.get("command", "") for e in lines), lines)
    # the hook entries Claude Code reads
    st = claude_settings(proj)
    for event in ("PreToolUse", "PostToolUse"):
        ms = shell_matchers(st, event)
        check("1 shared settings.json: a %s hook line covers Bash and PowerShell (and the edit tools)" % event,
              any(all(uak.claude_matcher_covers(m, t) for t in ("Bash", "PowerShell", "Monitor", "Edit", "Write",
                                                                 "NotebookEdit")) for m in ms)
              if hasattr(uak, "claude_matcher_covers") else
              any(m and "PowerShell" in m.split("|") and "Bash" in m.split("|") for m in ms), ms)
    handlers = [h for g in st["hooks"]["PreToolUse"] + st["hooks"]["PostToolUse"] for h in g["hooks"]]
    check("1 shared settings.json: the hook lines are the shell form starting from \"${CLAUDE_PROJECT_DIR}\" with "
          "walk-up fallback (no args, no shell field: they work on macOS, Linux and Windows with Git Bash; 6.0 "
          "spells the variable with braces, as Claude Code's hooks page asks)",
          handlers and all(h["command"].startswith('d="${CLAUDE_PROJECT_DIR}";') and
                           'sh "$d/AgentKit/tools/uak" hook ' in h["command"] and "args" not in h and
                           "shell" not in h for h in handlers), handlers)
    writers = ("ue_run_python", "ue_console", "ue_live_coding_compile", "ue_run_tests", "ue_graph_import",
               "ue_graph_edit", "ue_graph_compile", "ue_graph_screenshot")
    # 6.0: the line fires for every MCP tool of every server (the editor's server may have any name, test_60.py), so
    # the bridge's read-only tools start the hook too; the hook lets them pass
    check("1 shared settings.json: the bridge's writer tools reach PreToolUse (for the read-only roles), and since "
          "6.0 every other MCP tool does too",
          any(all(uak.claude_matcher_covers(m, "mcp__unreal-mcp__" + t) for t in writers + ("ue_status",)) and
              uak.claude_matcher_covers(m, "mcp__unreal-mcp-proxy__call_tool")
              for m in shell_matchers(st, "PreToolUse") if m and "mcp__" in m), shell_matchers(st, "PreToolUse"))
    deny = (st.get("permissions") or {}).get("deny") or []
    check("1 no Bash (or PowerShell) deny rule: a Bash deny rule turns Claude Code's PowerShell tool off",
          not [d for d in deny if d.startswith(("Bash", "PowerShell"))], deny)


def t_settings_modes():
    """No version control (settings.json), local files (settings.local.json on this OS), no editor link."""
    proj, env = new_project("ps_none")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    st = claude_settings(proj)
    # 6.0: the line for MCP tools is written without an editor link too (an editor MCP server may reach the agent
    # another way, and the read-only wall must hold for it)
    check("1 no version control, no editor link: the hook lines cover PowerShell, and since 6.0 the line for MCP "
          "tools is written all the same",
          rc == 0 and any("PowerShell" in (m or "").split("|") for m in shell_matchers(st, "PreToolUse")) and
          [m for m in shell_matchers(st, "PreToolUse") if "mcp__" in (m or "")] == ["mcp__.*"],
          (shell_matchers(st, "PreToolUse"), out[-800:]))
    proj, env = new_project("ps_local", "git")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "bridge", "--allow-editor-config",
                                "--vcs-files", "local"])
    st = claude_settings(proj, local=True)
    # (6.3: the overlay's background line `hook activity` is not one of the lines that answer)
    handlers = [h for g in (st.get("hooks") or {}).get("PreToolUse") or [] for h in g["hooks"]
                if "hook activity" not in h.get("command", "")]
    # 6.0: the local-files line first looks for the launcher in the start folder and the folders above it
    # (test_60.py), then starts it with sh as before
    check("1 local files (this computer is not Windows): settings.local.json has the shell form with PowerShell in "
          "the matcher", rc == 0 and handlers and
          all('sh "$d/AgentKit/tools/uak" hook pre-tool --agent claude' in h["command"] and "args" not in h
              for h in handlers) and
          any("PowerShell" in (m or "").split("|") for m in shell_matchers(st, "PreToolUse")), (st, out[-800:]))


def t_windows_forms():
    """The forms per OS and mode, rendered by the tree's adapters with the OS switched (the tests run on Linux)."""
    sys.path.insert(0, os.path.join(SRC, "src"))
    try:
        from agentkit import adapters, util, generate
    except Exception as exc:                        # noqa: BLE001
        check("1 the tree's adapters load", False, repr(exc))
        return
    claude = adapters.load_registry()["claude"]
    facts = {"paths": {"uak": "Game/AgentKit/tools/uak", "uak_cmd": "Game\\AgentKit\\tools\\uak.cmd",
                       "agentkit": "Game/AgentKit/"},
             "hooks": True, "editor_link": True, "vcs_local": True,
             "hook_python": "C:\\Program Files\\Epic Games\\UE_5.7\\Engine\\Binaries\\ThirdParty\\Python3\\Win64\\"
                            "python.exe"}
    saved = util.IS_WINDOWS
    try:
        util.IS_WINDOWS = True
        outs = adapters.hook_outputs(claude, claude.hooks, facts)
        items = dict((o.json_key[-1], o.items) for o in outs)
        pre = [h for g in items.get("PreToolUse", []) for h in g["hooks"]]
        check("1 local files on Windows: exec form, Python started directly with walk-up from "
              "${CLAUDE_PROJECT_DIR} and uak.py path (works with and without Git Bash)",
              pre and all(h["command"] == facts["hook_python"] and h["args"][:3] == ["-X", "utf8", "-c"] and
                          "CLAUDE_PROJECT_DIR" in h["args"][3] and h["args"][4:] == [
                              "${CLAUDE_PROJECT_DIR}/Game/AgentKit/tools/uak.py", "hook", "pre-tool", "--agent",
                              "claude"] for h in pre), pre)
        check("1 local files on Windows: the matchers still name Bash, PowerShell and Monitor",
              any(g.get("matcher") == "Edit|Write|NotebookEdit|Bash|PowerShell|Monitor"
                  for g in items.get("PreToolUse", [])) and
              any(g.get("matcher") == "Edit|Write|NotebookEdit|Bash|PowerShell|Monitor"
                  for g in items.get("PostToolUse", [])), items)
        facts_shared = dict(facts, vcs_local=False)
        outs = adapters.hook_outputs(claude, claude.hooks, facts_shared)
        pre = [h for o in outs if o.json_key[-1] == "PreToolUse" for g in o.items for h in g["hooks"]]
        check("1 shared files on Windows: the shell form (one settings.json for every teammate's system)",
              pre and all("args" not in h and h["command"].startswith('d="${CLAUDE_PROJECT_DIR}";') and
                          'sh "$d/' in h["command"] for h in pre), pre)
        written = {".claude/settings.local.json"}
        notes, _m = generate.hooks_notes([("claude", "Claude Code", ".claude/settings.local.json")], written, facts,
                                         "git")
        check("1 setup note (local files, Windows): the exec form needs Claude Code 2.1.139 or newer",
              any("2.1.139" in n and "Python directly" in n for n in notes), notes)
        real = util.git_bash_found
        util.git_bash_found = lambda: False
        try:
            notes, _m = generate.hooks_notes([("claude", "Claude Code", ".claude/settings.json")],
                                             {".claude/settings.json"}, facts_shared, "git")
        finally:
            util.git_bash_found = real
        check("1 setup note (shared files, Windows without Git Bash): install Git for Windows, else 2.1.299+ blocks "
              "every edit", any("Git Bash" in n and "2.1.299" in n and "Git for Windows" in n for n in notes), notes)
    finally:
        util.IS_WINDOWS = saved
        sys.path.remove(os.path.join(SRC, "src"))


class _Doctor(object):
    def __init__(self):
        self.rows = []

    def __call__(self, checks, name, level, text, hint=""):
        self.rows.append((name, level, text, hint))


def t_doctor():
    """uak doctor on Claude's hook lines: old lines without PowerShell, Windows without Git Bash, the exec form."""
    if not hasattr(uak, "_doctor_claude_hooks"):
        check("1 uak doctor checks Claude Code's hook lines (PowerShell, Git Bash, exec form)", False,
              "no such check in this uak.py")
        return
    proj = os.path.join(WORK, "doctor_proj")
    testpaths.copy_fixture(TEMPLATE, proj)
    write(os.path.join(proj, "AgentKit", "project.json"), json.dumps({"agents": ["claude"], "hooks": True}))
    old_line = {"type": "command", "command": 'sh "$CLAUDE_PROJECT_DIR/AgentKit/tools/uak" hook pre-tool --agent '
                                              'claude', "timeout": 20}
    settings = os.path.join(proj, ".claude", "settings.json")
    write(settings, json.dumps({"hooks": {
        "PreToolUse": [{"matcher": "Edit|Write|NotebookEdit|Bash", "hooks": [old_line]}],
        "PostToolUse": [{"matcher": "Edit|Write|NotebookEdit|Bash", "hooks": [dict(old_line, command=old_line[
            "command"].replace("pre-tool", "post-tool"))]}]}}))
    p = uak.Project(proj) if hasattr(uak, "Project") else None
    if p is None:
        check("1 uak doctor: project loads", False)
        return
    saved = (uak._check, uak.IS_WINDOWS, uak._git_bash_found, uak.claude_code_version)
    try:
        rows = _Doctor()
        uak._check = rows
        uak._doctor_claude_hooks([], p)
        check("1 uak doctor: hook lines from 5.7 (no PowerShell) are a warning that names PowerShell",
              any(n == "claude hooks" and lv == "warn" and "PowerShell" in t for n, lv, t, _h in rows.rows), rows.rows)
        rows = _Doctor()
        uak._check = rows
        uak.IS_WINDOWS = True
        uak._git_bash_found = lambda: False
        uak._doctor_claude_hooks([], p)
        check("1 uak doctor on Windows without Git Bash (shell-form lines): a warning that 2.1.299+ blocks every edit "
              "and how to fix it", any(n == "hooks shell" and lv == "warn" and "2.1.299" in t and "Git for Windows" in h
                                       for n, lv, t, h in rows.rows), rows.rows)
        exec_line = {"type": "command", "command": os.path.join(WORK, "no-such-python.exe"),
                     "args": ["-X", "utf8", "${CLAUDE_PROJECT_DIR}/AgentKit/tools/uak.py", "hook", "pre-tool",
                              "--agent", "claude"], "timeout": 20}
        ps = "Edit|Write|NotebookEdit|Bash|PowerShell|Monitor"
        write(settings, json.dumps({}))
        write(os.path.join(proj, ".claude", "settings.local.json"), json.dumps({"hooks": {
            "PreToolUse": [{"matcher": ps, "hooks": [exec_line]}],
            "PostToolUse": [{"matcher": ps, "hooks": [dict(exec_line, args=[
                a.replace("pre-tool", "post-tool") for a in exec_line["args"]])]}]}}))
        rows = _Doctor()
        uak._check = rows
        uak.claude_code_version = lambda: (2, 1, 120)
        uak._doctor_claude_hooks([], p)
        names = [(n, lv) for n, lv, _t, _h in rows.rows]
        check("1 uak doctor, exec form: PowerShell covered, no Git Bash warning, a missing Python and a Claude Code "
              "older than 2.1.139 are warnings",
              ("claude hooks", "ok") in names and not any(n == "hooks shell" for n, _lv in names) and
              any(n == "claude hooks" and lv == "warn" and "not there" in t for n, lv, t, _h in rows.rows) and
              any(n == "claude version" and lv == "warn" and "2.1.139" in t for n, lv, t, _h in rows.rows), rows.rows)
    finally:
        uak._check, uak.IS_WINDOWS, uak._git_bash_found, uak.claude_code_version = saved
    for m, tool, want in (("Edit|Write|NotebookEdit|Bash|PowerShell", "PowerShell", True),
                          ("Edit|Write|NotebookEdit|Bash", "PowerShell", False), ("", "PowerShell", True),
                          ("Bash, PowerShell", "PowerShell", True), ("mcp__unreal-mcp__.*", "Bash", False),
                          ("mcp__unreal-mcp__.*", "mcp__unreal-mcp__ue_console", True), ("Bash.*", "Bash", True)):
        check("1 matcher %r covers %s: %s" % (m, tool, want), uak.claude_matcher_covers(m, tool) == want)


# ------------------------------------------------------------------------------------------------ 2 logs
# Real line shapes: "LogScript: Warning: Accessed None trying to read property ..." (UE 4.x and 5.x, the object and
# function on indented lines under it in 4.x), "LogScript: Warning: Script Msg: Divide by zero detected: ..." (4.2x),
# "LogScript: Warning: Script Msg: Modulo by zero detected: ..." (5.x), "... Script Msg: Attempted to access index ...",
# "LogScript: Warning: Attempted to access X via property Y, but X is pending kill" (4.x), the "Script call stack"
# lines, and Play In Editor's "Blueprint Runtime Error" message-log line.
LOG_SHOWN = [
    "[2021.06.10-09.12.33:123][518]LogScript: Warning: Accessed None trying to read property MyTarget",
    "\tBP_Door_C /Game/Maps/UEDPIE_0_Main.Main:PersistentLevel.BP_Door_C_1",
    "\tFunction /Game/Blueprints/BP_Door.BP_Door_C:ExecuteUbergraph_BP_Door:01A4",
    "[2021.06.10-09.12.33:124][518]PIE: Error: Blueprint Runtime Error: \"Accessed None trying to read property "
    "MyTarget\". Blueprint:  BP_Door Function:  Execute Ubergraph BP Door Graph:  EventGraph Node:  Set Actor Location",
    "[2024.05.01-11.43.22:884][646]LogScript: Warning: Accessed None trying to read property "
    "CallFunc_GetPlayerController_ReturnValue",
    "[2025.02.11-10.01.02:003][101]LogScript: Warning: Accessed None trying to read property PlayerRef",
    "[2025.02.11-10.01.02:003][101]LogScript: Warning: Script call stack:",
    "\t/Game/Blueprints/BP_Hud.BP_Hud_C.ExecuteUbergraph_BP_Hud",
    "[2019.10.18-13.12.07:768][ 36]LogScript: Warning: Script Msg: Divide by zero detected: -1.000000 / 0",
    "[2025.07.03-22.03.36:444][739]LogScript: Warning: Script Msg: Modulo by zero detected: 159.727097 % 0",
    "[2025.03.01-08.00.00:000][ 12]LogScript: Warning: Script Msg: Attempted to access index 3 from array 'Items' of "
    "length 2!",
    "[2020.12.24-10.00.00:000][ 40]LogScript: Warning: Attempted to access BP_Enemy_C_2 via property Target, but "
    "BP_Enemy_C_2 is pending kill",
    "[2025.05.05-12.00.00:000][  0]LogBlueprint: Warning: [AssetLog] Content/Blueprints/BP_Door.uasset: [Compiler] "
    "Unused variable OldTarget",
    "[2025.05.05-12.00.01:000][  0]LogBlueprint: Error: [Compiler] Cast To BP_Key has no target",
    "[2025.05.05-12.00.02:000][  0]LogOutputDevice: Error: Ensure condition failed: Index >= 0 [File:Door.cpp] "
    "[Line: 87]",
]
LOG_HIDDEN = [
    "[2025.05.05-12.00.03:000][  1]LogTemp: Warning: Door_3 has no key",
    "[2025.05.05-12.00.03:000][  1]LogNet: Warning: Network Failure: GameNetDriver[ConnectionLost]",
    "[2025.05.05-12.00.03:000][  1]LogStreaming: Warning: Failed to read file '../Foo.png' error.",
    "[2025.05.05-12.00.04:000][  2]LogBlueprintUserMessages: [BP_Door_C_1] Accessing the door",
    "[2025.05.05-12.00.04:000][  2]LogBlueprintUserMessages: Warning: [BP_Door_C_1] door is locked",
    "\tan indented line after an ordinary warning",
    "[2025.05.05-12.00.05:000][  3]LogInit: Display: Engine is initialized.",
]


def _log_text():
    """The shown and hidden lines mixed as in a real log; the indented hidden line follows an ordinary warning, so it
    must not be taken for a continuation of a shown line."""
    order = (LOG_HIDDEN[:1] + LOG_SHOWN[:4] + LOG_HIDDEN[1:2] + LOG_SHOWN[4:8] + LOG_HIDDEN[2:3] + LOG_SHOWN[8:12] +
             LOG_HIDDEN[3:6] + LOG_SHOWN[12:] + LOG_HIDDEN[6:])
    assert sorted(order) == sorted(LOG_SHOWN + LOG_HIDDEN)
    return "\n".join(order) + "\n"


def t_logs():
    proj = os.path.join(WORK, "logs_proj")
    testpaths.copy_fixture(TEMPLATE, proj)
    write(os.path.join(proj, "AgentKit", "project.json"), json.dumps({"agents": ["claude"]}))
    write(os.path.join(proj, "Saved", "Logs", "MyGame.log"), _log_text())
    p = subprocess.run([sys.executable, "-I", "-X", "utf8", UAK, "logs", "--errors", "--json", "--tail", "500"],
                       cwd=proj, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       env=dict(os.environ, UAK_ENGINE_ROOT=E57))
    try:
        got = json.loads(p.stdout.decode("utf-8", "replace"))["lines"]
    except (ValueError, KeyError):
        got = None
        check("2 uak logs --errors --json runs", False, p.stdout.decode("utf-8", "replace")[-1500:])
        return
    for line in LOG_SHOWN:
        check("2 uak logs --errors shows %r" % line[:90], line in got, got)
    for line in LOG_HIDDEN:
        check("2 uak logs --errors leaves out %r" % line[:90], line not in got)
    # the bridge's ue_log_tail with errors_only, on the same file
    fake = types.ModuleType("unreal")
    fake.log = fake.log_warning = fake.log_error = lambda *a: None
    sys.modules["unreal"] = fake
    sys.path.insert(0, BRIDGE_PY)
    try:
        from agentkit_bridge import tools
        bridge = types.SimpleNamespace(log_file=lambda: os.path.join(proj, "Saved", "Logs", "MyGame.log"),
                                       log_dir=os.path.join(proj, "Saved", "Logs"))
        text = tools.tool_log_tail(bridge, {"errors_only": True, "lines": 500}, None)
        shown = text.splitlines()[1:]
        for line in LOG_SHOWN:
            check("2 bridge ue_log_tail errors_only shows %r" % line[:80], line in shown, shown)
        for line in LOG_HIDDEN:
            check("2 bridge ue_log_tail errors_only leaves out %r" % line[:80], line not in shown)
        size = os.path.getsize(os.path.join(proj, "Saved", "Logs", "MyGame.log"))
        text = tools.tool_log_tail(bridge, {"errors_only": True, "lines": 500, "offset": 0}, None)
        check("2 bridge ue_log_tail errors_only with an offset shows Accessed None too",
              LOG_SHOWN[0] in text.splitlines() and ("next_offset=%d" % size) in text, text[-800:])
    finally:
        sys.path.remove(BRIDGE_PY)
        sys.modules.pop("unreal", None)
    # the text agents read says what the filter shows
    skill = read(os.path.join(SRC, "content", "skills", "uak-logs", "SKILL.md"))
    check("2 the uak-logs skill says --errors shows LogScript warnings, Blueprint Runtime Error and LogBlueprint "
          "warnings, and not other warnings",
          all(x in skill for x in ("`--errors` shows", "`LogScript` warning", "`Blueprint Runtime Error`",
                                   "`LogBlueprint` compile warnings", "Other warnings")), skill[:400])
    director = read(os.path.join(SRC, "content", "roles", "director.md"))
    gate = director.split("## Final verification gate", 1)[-1].split("\n## ", 1)[0]
    check("2 the Director's gate names the Blueprint script problems --errors shows",
          all(x in gate for x in ("logs --errors", "Accessed None", "LogScript", "Blueprint Runtime Error")))


# ------------------------------------------------------------------------------------------------ 3 read-only roles
READONLY_PASS = [
    "git status", "git diff", "git diff --staged", "git log --oneline -5", "git -C . show HEAD --stat",
    "git status --short && git diff | head -200", "git branch", "git stash list",
    "p4 opened", "p4 diff -du", "p4 -c ws opened //depot/...", "p4 login -s", "p4 info", "p4 change -o 123",
    "cm status", "cm diff", "cm checkconnection",
    "AgentKit/tools/uak doctor --json", "AgentKit/tools/uak info --json", "AgentKit/tools/uak problems --show", "AgentKit/tools/uak report --facts",
    "AgentKit/tools/uak report --show",
    "AgentKit/tools/uak touched", "AgentKit/tools/uak backup --list", "AgentKit/tools/uak impact AMyDoor",
    "AgentKit/tools/uak logs --errors", "AgentKit/tools/uak test \"Project.Functional Tests\"",
    "AgentKit/tools/uak build", "AgentKit/tools/uak cl", "sh AgentKit/tools/uak doctor",
    "& AgentKit\\tools\\uak.cmd doctor", "AgentKit\\tools\\uak.cmd logs --errors 2>&1",
    "python3 -X utf8 AgentKit/tools/uak.py info",
    "rg -n \"UPROPERTY\" Source", "cat AgentKit/.local/handoff.md", "ls -la Content", "head -50 Source/MyGame/MyGame.h",
    "Get-Content AgentKit\\.local\\handoff.md", "Get-ChildItem -Recurse Source | Select-String -Pattern UFUNCTION",
    "findstr /s /n UPROPERTY Source\\*.h", "cd Source && grep -rn TODO .", "find Source -name '*.h' | wc -l",
    "git diff > /dev/null", "Get-Content x.txt 2> $null", "echo $(ls Source)",
]
READONLY_DENY = [
    "sed -i 's/a/b/' Source/MyGame/MyGame.cpp", "echo x > Source/notes.txt", "Set-Content -Path notes.txt -Value x",
    "Copy-Item Source/MyGame/MyGame.cpp Source/MyGame/Copy.cpp", "rm Source/MyGame/MyGame.cpp",
    "git add -A", "git commit -m x", "git checkout -- Source", "p4 edit Source/MyGame/MyGame.cpp",
    "p4 submit -d x", "p4 revert //...", "cm checkin -c x", "AgentKit/tools/uak py fix.py",
    "AgentKit/tools/uak editor", "AgentKit/tools/uak start \"task\"", "AgentKit/tools/uak handoff",
    "AgentKit/tools/uak backup Source/MyGame/MyGame.cpp", "AgentKit/tools/uak problems --add \"x\"", "AgentKit/tools/uak report --plan",
    "AgentKit/tools/uak touched --clear", "AgentKit/tools/uak cl --reopen Source/a.cpp", "& AgentKit\\tools\\uak.cmd py x.py",
    "find . -name '*.tmp' -delete", "git status; touch Source/x.h", "echo $(rm -f Source/x.h)",
]
# 7.94: the commands inside $( ) are judged like any other, so `echo $(ls Source)` passes (READONLY_PASS) and a
# command the read-only list does not know is asked about inside $( ) too
READONLY_ASK = ["npm install", "python3 tools/make_stuff.py", "echo $(npm install)", "node build.js"]
SPECIALIST_PASS = [
    "git status", "git diff", "AgentKit/tools/uak build", "AgentKit/tools/uak test MyGame.", "p4 edit Source/MyGame/MyGame.cpp",
    "AgentKit/tools/uak py fix.py --headless", "echo '// note' >> Source/MyGame/MyGame.cpp",
    "cp Source/MyGame/MyGame.cpp Source/MyGame/MyGame2.cpp", "AgentKit/tools/uak start \"door task\"",
    "Set-Content -Path Source/MyGame/Notes.txt -Value x", "New-Item -ItemType Directory Source/MyGame/Doors",
    "Copy-Item Source/MyGame/MyGame.h Source/MyGame/Doors/Door.h", "npm install",
]


def t_readonly_roles():
    proj = ps_project()
    for role in ("uak-code-reviewer", "uak-kit-doctor"):
        for command in READONLY_PASS:
            for tool in ("Bash", "PowerShell"):
                rc, got, why = hook(proj, "pre-tool", call(tool, proj, command, role=role))
                if got is not None:
                    break
            check("3 %s: read-only command passes: %s" % (role, command), rc == 0 and got is None, "%s %s" % (got, why))
        for command in READONLY_DENY:
            rc, got, why = hook(proj, "pre-tool", call("Bash", proj, command, role=role))
            check("3 %s: denied: %s" % (role, command), got == "deny" and "read-only role" in why, "%s %s" % (got, why))
        for command in READONLY_ASK:
            rc, got, why = hook(proj, "pre-tool", call("PowerShell", proj, command, role=role))
            check("3 %s: asked about (not on the read-only list): %s" % (role, command), got == "ask", "%s %s" % (got,
                                                                                                                 why))
        rc, got, why = hook(proj, "pre-tool", call("Edit", proj, path=os.path.join(proj, "Source", "MyGame",
                                                                                   "MyGame.cpp"), role=role))
        check("3 %s: an edit call is denied" % role, got == "deny" and "read-only role" in why, "%s %s" % (got, why))
        for tool in ("ue_run_python", "ue_console", "ue_graph_import", "ue_graph_edit", "ue_live_coding_compile",
                     "ue_run_tests", "ue_graph_compile", "call_tool"):
            rc, got, why = hook(proj, "pre-tool", call("mcp__unreal-mcp__" + tool, proj, role=role, code="x"))
            check("3 %s: editor writer %s is denied" % (role, tool), got == "deny", "%s %s" % (got, why))
        for tool in ("ue_status", "ue_asset_info", "ue_log_tail", "ue_graph_export"):
            rc, got, why = hook(proj, "pre-tool", call("mcp__unreal-mcp__" + tool, proj, role=role, asset_path="/Game/X"))
            check("3 %s: editor reader %s passes" % (role, tool), rc == 0 and got is None, "%s %s" % (got, why))
    # a custom read-only role (setup took Write away in its agent file) is read-only too
    write(os.path.join(proj, ".claude", "agents", "uak-art-auditor.md"),
          "---\nname: uak-art-auditor\ndisallowedTools: Agent, Task, Write, Edit, NotebookEdit\n---\n\nbody\n")
    rc, got, why = hook(proj, "pre-tool", call("Bash", proj, "rm Source/MyGame/MyGame.cpp", role="uak-art-auditor"))
    check("3 a custom role whose agent file takes Write away is read-only too", got == "deny" and "read-only" in why,
          "%s %s" % (got, why))
    # the Director and the specialists: decided as before
    for role in (None, "uak-gameplay-engineer", "uak-blueprint-engineer"):
        for command in SPECIALIST_PASS:
            rc, got, why = hook(proj, "pre-tool", call("Bash", proj, command, role=role))
            check("3 %s: normal command still passes: %s" % (role or "director", command), rc == 0 and got is None,
                  "%s %s" % (got, why))
        rc, got, why = hook(proj, "pre-tool", call("mcp__unreal-mcp__ue_run_python", proj, role=role, code="x"))
        check("3 %s: editor writer still passes" % (role or "director"), rc == 0 and got is None, "%s %s" % (got, why))
        rc, got, why = hook(proj, "pre-tool", call("Edit", proj, path=os.path.join(proj, "Source", "MyGame",
                                                                                   "MyGame.cpp"), role=role))
        check("3 %s: an edit call still passes" % (role or "director"), rc == 0 and got is None, "%s %s" % (got, why))


def _frontmatter(path):
    lines = read(path).splitlines()
    out = {}
    for line in lines[1:]:
        if line == "---":
            break
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


BRIDGE_WRITERS = ("ue_run_python", "ue_console", "ue_live_coding_compile", "ue_run_tests", "ue_graph_import",
                  "ue_graph_edit", "ue_graph_compile", "ue_graph_screenshot")


def t_readonly_agent_files():
    # the bridge's own list: every tool its tools.py does not mark read-only is a writer the read-only roles lose
    text = read(os.path.join(BRIDGE_PY, "agentkit_bridge", "tools.py"))
    declared = re.findall(r'\(\s*"(ue_[a-z_]+)",\s*"[^"]*",.*?, (_READ_ONLY|_MUTATING|_ACTION)\),', text, re.S)
    writers = sorted(n for n, kind in declared if kind != "_READ_ONLY")
    readers = sorted(n for n, kind in declared if kind == "_READ_ONLY")
    check("3 the bridge's writer tools are exactly the ones the read-only roles lose", writers == sorted(BRIDGE_WRITERS)
          and len(declared) >= 16, (writers, len(declared)))
    check("3 uak hook's read-only editor tools are exactly the bridge's read-only tools",
          sorted(getattr(uak, "READONLY_EDITOR_TOOLS", ())) == readers, (readers,))
    proj = ps_project()
    for role in ("code-reviewer", "kit-doctor"):
        fm = _frontmatter(os.path.join(proj, ".claude", "agents", "uak-%s.md" % role))
        got = [x.strip() for x in fm.get("disallowedTools", "").split(",")]
        check("3 Claude %s (bridge): disallowedTools takes away every bridge writer tool" % role,
              all("mcp__unreal-mcp__" + t in got for t in BRIDGE_WRITERS) and
              not any("mcp__unreal-mcp__" + t in got for t in readers), got)
    fm = _frontmatter(os.path.join(proj, ".claude", "agents", "uak-gameplay-engineer.md"))
    check("3 Claude specialists keep the editor link (no mcp__ entry in disallowedTools)",
          "mcp__" not in fm.get("disallowedTools", ""), fm)
    # Epic's MCP (UE 5.8): the whole server and call_tool; a Blueprint-only reviewer's body names its shell
    proj, env = new_project("ro_native")
    shutil.rmtree(os.path.join(proj, "Source"), ignore_errors=True)
    up = os.path.join(proj, "MyGame.uproject")
    data = json.loads(read(up))
    data.pop("Modules", None)
    write(up, json.dumps(data, indent="\t"))
    rc, out = setup(proj, env, ["--yes", "--agents", "claude,copilot", "--editor-link", "native",
                                "--allow-editor-config"], engine=E58)
    fm = _frontmatter(os.path.join(proj, ".claude", "agents", "uak-code-reviewer.md"))
    got = [x.strip() for x in fm.get("disallowedTools", "").split(",")]
    check("3 Claude code-reviewer (Epic's MCP, 5.8): disallowedTools takes away the unreal-mcp server and call_tool",
          rc == 0 and "mcp__unreal-mcp" in got and "mcp__unreal-mcp__call_tool" in got, (got, out[-800:]))
    body = read(os.path.join(proj, ".claude", "agents", "uak-code-reviewer.md"))
    check("3 Claude Blueprint-only reviewer (no editor tools): its body says it has no editor link tool and a "
          "read-only shell, not 'nor a shell'", "no editor link tool (your shell is limited to read-only commands)"
          in body and "neither the editor link nor a shell" not in body, body[:1500])
    copilot = read(os.path.join(proj, ".github", "agents", "uak-code-reviewer.agent.md"))
    check("3 Copilot's reviewer text is unchanged (no shell there)", "neither the editor link nor a shell" in copilot)
    proj, env = new_project("ro_bp_bridge")
    shutil.rmtree(os.path.join(proj, "Source"), ignore_errors=True)
    write(os.path.join(proj, "MyGame.uproject"), json.dumps(data, indent="\t"))
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "bridge", "--allow-editor-config"])
    body = read(os.path.join(proj, ".claude", "agents", "uak-code-reviewer.md"))
    check("3 Claude Blueprint-only reviewer (bridge): only the read-only editor tools, and a read-only shell",
          rc == 0 and "a shell limited to read-only commands" in body and "`ue_asset_info`" in body and
          ") and no shell." not in body, body[:1500])


# ------------------------------------------------------------------------------------------------ 5.8 review fixes
# A second review of 5.8 (before it was sent) found shell lines the hook missed or misread, log floods that pushed
# errors out of view, and loose ends of the read-only roles; these checks cover each of those fixes.
R2_DIRECTOR = [
    # every command of a line counts, also on line 2 and later (Claude's PowerShell commands are often several lines)
    ("PowerShell", "$ErrorActionPreference = 'Stop'\nRemove-Item Content/Blueprints/BP_Door.uasset", "ask"),
    ("PowerShell", "Set-Location Content\nRemove-Item Maps/Main.umap", "ask"),
    ("PowerShell", "$x = 1\nSet-Content -Path Content/Maps/Main.umap -Value x", "deny"),
    ("Bash", "cd Content\nrm Maps/Main.umap", "ask"),
    ("Bash", "cd Source && rm MyGame/MyGame.cpp", "ask"),
    ("PowerShell", "if (Test-Path Content/Maps/Main.umap) {\n  Remove-Item Content/Maps/Main.umap\n}", "ask"),
    # bulk deletes: the names come from a pipe, find or xargs
    ("PowerShell", "Get-ChildItem Content -Recurse -Filter *.uasset | Remove-Item", "ask"),
    ("PowerShell", "gci Content -r *.uasset | ri", "ask"),
    ("PowerShell", "Get-ChildItem Content/Blueprints | Remove-Item -Force", "ask"),
    ("PowerShell", "Get-ChildItem Content -Filter *.uasset | ForEach-Object { Remove-Item $_.FullName }", "ask"),
    ("Bash", "find Content -name '*.uasset' -delete", "ask"),
    ("Bash", "ls Content/*.uasset | xargs rm", "ask"),
    # Set-Content, Out-File and Add-Content with a value option first, and the colon forms
    ("PowerShell", "Set-Content -Encoding utf8 Content/Maps/Main.umap x", "deny"),
    ("PowerShell", "'x' | Out-File -Encoding utf8 Content/Maps/Main.umap", "deny"),
    ("PowerShell", "Set-Content -Value 'a b' Content/Maps/Main.umap", "deny"),
    ("PowerShell", "Set-Content -LiteralPath:Content/Maps/Main.umap -Value x", "deny"),
    ("PowerShell", "'x' | Out-File -FilePath:Content/Maps/Main.umap", "deny"),
    ("PowerShell", "Add-Content -Enc utf8 -Path Content/Maps/Main.umap -Value x", "deny"),
    # PowerShell writes the parser did not know
    ("PowerShell", "sc Content/Maps/Main.umap x", "deny"),
    ("PowerShell", "Get-Date *> Content/Maps/Main.umap", "deny"),
    ("PowerShell", "[IO.File]::WriteAllText('Content/Maps/Main.umap', 'x')", "deny"),
    ("PowerShell", "[System.IO.File]::Delete('Content/Maps/Main.umap')", "ask"),
    ("PowerShell", "Invoke-WebRequest https://example.com/x -OutFile Content/x.uasset", "deny"),
    ("PowerShell", "Start-Process p4 -ArgumentList 'submit'", "ask"),
    # nested and encoded commands
    ("PowerShell", "pwsh -c \"Remove-Item Content/Maps/Main.umap\"", "ask"),
    ("PowerShell", "powershell -Command \"& {Set-Content -Path 'Content/Maps/Main.umap' -Value 'x'}\"", "deny"),
    ("PowerShell", "cmd /c del Content\\Maps\\Main.umap", "ask"),
    ("PowerShell", "cmd /c \"echo x > Content\\Maps\\Main.umap\"", "deny"),
    ("PowerShell", "pwsh -EncodedCommand UgBlAG0AbwB2AGUALQBJAHQAZQBtAA==", "ask"),
    ("Bash", "bash -c 'rm Content/Maps/Main.umap'", "ask"),
    # recursive deletes in PowerShell's short forms
    ("PowerShell", "ri Docs -Recurse", "ask"), ("PowerShell", "rd Docs -Recurse", "ask"),
    ("PowerShell", "del Docs -Recurse", "ask"), ("PowerShell", "Remove-Item Docs -r", "ask"),
    # a redirection that touches the word before it
    ("Bash", "echo x>Content/BP_Door.uasset", "deny"),
    # Claude's Monitor tool runs shell commands too
    ("Monitor", "p4 submit -d x", "ask"), ("Monitor", "echo x > Content/BP_Door.uasset", "deny"),
]
R2_DIRECTOR_PASS = [
    ("Bash", "git commit -m \"doors: a | b; c && d\""),
    ("Bash", "grep -rn \"a|b\" Source > /dev/null 2>&1"),
    ("PowerShell", "$t = @'\nRemove-Item Content/x.uasset\n'@\n$t | Set-Content Source/MyGame/notes.txt"),
    ("Bash", "cat > Source/MyGame/notes.txt <<'EOF'\nrm Content/x.uasset\nEOF"),
    ("PowerShell", "Get-ChildItem Source -Recurse -Filter *.h | Select-Object -First 5"),
    ("Bash", "echo '{ \"a\": 1 }' > Source/MyGame/x.json"),
    ("Monitor", "tail -f Saved/Logs/MyGame.log"),
]
R2_READONLY_PASS = [
    ("Bash", "grep -rnE \"UPROPERTY|UFUNCTION\" Source"), ("Bash", "rg -n \"BeginPlay|EndPlay\" Source"),
    ("Bash", "git log --format=\"%h|%an|%s\""), ("Bash", "grep -n \"if (a && b)\" Source/MyGame/MyGame.cpp"),
    ("Bash", "grep -c \";\" Source/MyGame/MyGame.cpp"), ("Bash", "grep -rn 'Cast<ACharacter>(Owner)' Source"),
    ("PowerShell", "Select-String -Pattern \"UPROPERTY|UFUNCTION\" -Path Source/MyGame/*.h"),
    ("PowerShell", "Select-String -Pattern \"deny|ask\" AgentKit/.local/hooks.log"),
    ("Bash", "find Source -name '*.h' | xargs grep UCLASS"), ("Bash", "awk '{print $1}' Source/MyGame/MyGame.h"),
    ("Bash", "for f in Source/*; do echo $f; done"), ("Bash", "python3 -m json.tool AgentKit/project.json"),
    ("Bash", "command -v git"), ("Bash", "find Source -name '*.h' -exec grep -l UCLASS {} +"),
    ("Bash", "sed -n '1,20p' Source/MyGame/MyGame.cpp"), ("Bash", "sed -n '/UCLASS/,/};/p' Source/MyGame/MyGame.h"),
    ("PowerShell", "Get-ChildItem -Recurse Source | Where-Object { $_.Length -gt 1000 } | Select-Object FullName"),
    ("PowerShell", "$files = Get-ChildItem Source -Recurse -Filter *.h; $files.Count"),
    ("PowerShell", "(Get-Content Source/MyGame/MyGame.h).Length"),
    ("PowerShell", "[IO.Path]::GetFileName('Source/MyGame/MyGame.h')"),
    ("PowerShell", "Get-ChildItem Source\n| Measure-Object"),
]
R2_READONLY_DENY = [
    ("Bash", "echo hi>Source/MyGame/a.cpp"), ("Bash", "sed -n 'w Source/MyGame/a.cpp' Source/MyGame/MyGame.h"),
    ("Bash", "sed 's/x/y/w notes.txt' Source/MyGame/MyGame.h"), ("Bash", "sed -n '1e touch notes.txt' x.txt"),
    ("Bash", "git diff --output=notes.txt"), ("Bash", "git log --output=notes.txt"),
    ("Bash", "p4 print -o notes.txt //depot/x"), ("Bash", "uniq in.txt out.txt"), ("Bash", "xxd in.bin out.txt"),
    ("Bash", "tree -o notes.txt"), ("Bash", "git grep --open-files-in-pager=vim x"), ("Bash", "rg --pre ./x.sh x"),
    ("PowerShell", "Get-ChildItem | Where-Object { Remove-Item $_.FullName }"),
    ("PowerShell", "Get-ChildItem | Sort-Object { Set-Content notes.txt y }"),
    ("PowerShell", "Get-ChildItem Source | Remove-Item"), ("PowerShell", "(Get-Item notes.txt).Delete()"),
    ("Bash", "echo x >| Source/a.cpp"), ("PowerShell", "Get-Date *> Source/a.txt"),
    ("PowerShell", "git status\ngit add -A"), ("Bash", "cd Source\nsed -i s/a/b/ MyGame/MyGame.cpp"),
    ("Monitor", "sed -i s/a/b/ Source/MyGame/MyGame.cpp"),
]


def t_round2_director():
    proj = ps_project()
    engine_dir = os.path.join(E57, "Engine", "Plugins", "Fake")
    cases = R2_DIRECTOR + [("PowerShell", "Expand-Archive x.zip -DestinationPath '%s'" % engine_dir, "deny")]
    for tool, command, want in cases:
        rc, got, why = hook(proj, "pre-tool", call(tool, proj, command))
        check("5 Director %s `%s`: %s" % (tool, command.replace("\n", "\\n")[:90], want), rc == 0 and got == want,
              "%s %s %s" % (rc, got, why))
    for tool, command in R2_DIRECTOR_PASS:
        rc, got, why = hook(proj, "pre-tool", call(tool, proj, command))
        check("5 Director %s `%s`: still passes" % (tool, command.replace("\n", "\\n")[:90]), rc == 0 and got is None,
              "%s %s %s" % (rc, got, why))
    rc, got, why = hook(proj, "pre-tool", call("Bash", proj, "rm Source/MyGame/MyGame.cpp", role="uak-gameplay-engineer"))
    check("5 a specialist's source delete is still asked about", got == "ask", "%s %s" % (got, why))
    # the parser never crashes on odd text (a crash would fail open)
    import random
    rnd = random.Random(58)
    alphabet = list("ab /\\.-$_@'\"`;&|(){}<>#*\n\t^:,=!0123456789") + [
        "rm ", "Remove-Item ", "sed ", "'w x'", "<<EOF\n", "EOF\n", "@'\n", "\n'@", "pwsh -c ", "cmd /c ",
        "Set-Content ", "-Path ", "[IO.File]::Delete(", "find ", "-exec ", "xargs ", "git ", "-o ", ">&", "*>", "$("]
    crashed = []
    for _n in range(3000):
        text = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 40)))
        try:
            uak.shell_write_targets(text, proj)
            uak.readonly_shell_verdict(text, True)
            uak.readonly_shell_verdict(text, False)
            uak.bulk_delete(text)
            uak.encoded_powershell(text)
        except Exception as exc:                    # noqa: BLE001
            crashed.append((text, repr(exc)))
    check("5 the shell parser never raises on 3000 random command lines", not crashed, crashed[:3])


def t_round2_readonly():
    proj = ps_project()
    for role in ("uak-code-reviewer", "uak-kit-doctor"):
        for tool, command in R2_READONLY_PASS:
            rc, got, why = hook(proj, "pre-tool", call(tool, proj, command, role=role))
            check("5 %s: everyday read passes: %s" % (role, command.replace("\n", "\\n")), rc == 0 and got is None,
                  "%s %s" % (got, why))
        for tool, command in R2_READONLY_DENY:
            rc, got, why = hook(proj, "pre-tool", call(tool, proj, command, role=role))
            check("5 %s: denied: %s" % (role, command.replace("\n", "\\n")), got == "deny" and "read-only" in why,
                  "%s %s" % (got, why))
    # a built-in role the owner made writable (AgentKit/custom/roles/code-reviewer.md, readonly: false)
    proj2, env = new_project("ro_override")
    reviewer = read(os.path.join(SRC, "content", "roles", "code-reviewer.md")).replace("readonly: true",
                                                                                        "readonly: false")
    write(os.path.join(proj2, "AgentKit", "custom", "roles", "code-reviewer.md"), reviewer)
    # 7.1: such a role file needs a person's yes before setup uses it (--accept-overrides)
    rc, out = setup(proj2, env, ["--yes", "--agents", "claude", "--editor-link", "none", "--accept-overrides"])
    fm = _frontmatter(os.path.join(proj2, ".claude", "agents", "uak-code-reviewer.md"))
    rc1, got1, why1 = hook(proj2, "pre-tool", call("Write", proj2, path=os.path.join(proj2, "Source", "MyGame",
                                                                                    "Notes.txt"),
                                                  role="uak-code-reviewer"))
    rc2, got2, why2 = hook(proj2, "pre-tool", call("Bash", proj2, "echo x > Source/MyGame/Notes.txt",
                                                  role="uak-code-reviewer"))
    rc3, got3, why3 = hook(proj2, "pre-tool", call("Bash", proj2, "echo x > Source/MyGame/Notes.txt",
                                                  role="uak-kit-doctor"))
    check("5 a built-in role made writable (readonly: false) is not treated as read-only; the Kit Doctor still is",
          rc == 0 and "Write" not in fm.get("disallowedTools", "") and got1 is None and got2 is None and
          got3 == "deny", (fm, got1, why1, got2, why2, got3, why3, out[-600:]))


# ---- 6.0, second build: what is called is the command (F-04) ---------------------------------------------------
# PowerShell runs whatever follows its call operator & or its dot-source operator ., and a word that starts with a dot
# is a program given by its path. The read-only check took all of these for expressions and let them pass.
R3_PS_DENY = [
    '& "C:\\Program Files\\Git\\bin\\git.exe" push origin main',
    '& "C:\\Program Files\\Git\\bin\\git.exe" reset --hard HEAD~1',
    '& "C:\\Program Files\\Perforce\\p4.exe" submit -d x',
    "& 'C:\\Program Files\\Git\\cmd\\git.exe' 'push'",
    '&"C:\\Program Files\\Git\\bin\\git.exe" push',
    '& "C:\\Program Files\\PlasticSCM5\\client\\cm.exe" checkin',
    ".\\AgentKit\\tools\\uak.cmd py -c \"import unreal; unreal.EditorAssetLibrary.delete_asset('/Game/X')\"",
    ".\\AgentKit\\tools\\uak.cmd editor",
    '& ".\\AgentKit\\tools\\uak.cmd" backup --restore --task',
    '& ".\\AgentKit\\tools\\uak.cmd" touched --clear',
    '"git" push',
    "Get-ChildItem Source; & \"C:\\Program Files\\Git\\bin\\git.exe\" push",
]
R3_PS_ASK = [
    ".\\Scripts\\deploy.ps1 -Force", "& $tool push", ". .\\Scripts\\setup.ps1", '& "C:\\tools\\thing.exe" --go',
    '$g = "git"; & $g push', "& (Get-Command git) push", "..\\tools\\run.bat", "./Scripts/deploy.sh",
    '. "C:\\Users\\me\\profile.ps1"',
]
R3_PS_PASS = [
    '& "C:\\Program Files\\Git\\bin\\git.exe" status', "& 'git' diff --stat", ".\\AgentKit\\tools\\uak.cmd doctor",
    '& ".\\AgentKit\\tools\\uak.cmd" info --json', "'text'", '"a" + "b"', "'{0} files' -f 3", "$x.Length -gt 10",
    "-join $a", "[Math]::Max(1, 2)", "1..10", "'a','b' | Select-Object -First 1",
    "$files = Get-ChildItem Source; $files.Count", "$name = 'Door'; Select-String -Pattern $name Source/MyGame/*.h",
    "& { Get-ChildItem Source }", '& "C:\\Program Files\\Perforce\\p4.exe" opened',
    "(Get-ChildItem Source).Count", "(Get-Content Source/MyGame/MyGame.h)[0]",
]
# the main agent: the same commands behind quotes or a variable are still asked about, and plain reads stay open
R3_DIRECTOR_ASK = [
    ("Bash", 'git "push"'), ("Bash", 'git -C "my repo" push'), ("Bash", 'p4 "submit" -d x'),
    ("Bash", '"git.exe" "push"'), ("PowerShell", "& 'C:\\Program Files\\Git\\cmd\\git.exe' 'push'"),
    ("Bash", "G=git; $G push"), ("PowerShell", '$g = "git"; & $g push'), ("Bash", "/bin/rm -rf Content/Old"),
    ("Bash", "git reset HEAD~1 --hard"), ("Bash", 'git -c user.name="A B" push'),
    ("PowerShell", '& "C:\\Program Files\\Perforce\\p4.exe" -c ws "submit" -d x'),
    ("Bash", "echo `git push`"),
]
R3_DIRECTOR_PASS = [
    ("Bash", 'git "status"'), ("Bash", 'git -C "my repo" log --oneline'), ("Bash", "G=git; $G status"),
    ("PowerShell", '$g = "git"; & $g diff'), ("Bash", 'p4 "opened"'), ("Bash", "/bin/rm /tmp/uak-notes.txt"),
    ("Bash", "MSG=push; git status"), ("Bash", "git reset HEAD~1"), ("Bash", "git branch --list"),
    ("Bash", "echo 'G=git; $G push is asked about'"),
]


def t_round3_calls():
    proj = ps_project()
    for role in ("uak-code-reviewer", "uak-kit-doctor"):
        for command in R3_PS_DENY:
            rc, got, why = hook(proj, "pre-tool", call("PowerShell", proj, command, role=role))
            check("6 %s, PowerShell: denied: %s" % (role, command), rc == 0 and got == "deny" and "read-only" in why,
                  "%s %s" % (got, why))
        for command in R3_PS_ASK:
            rc, got, why = hook(proj, "pre-tool", call("PowerShell", proj, command, role=role))
            check("6 %s, PowerShell: asked about (the hook cannot know the program): %s" % (role, command),
                  rc == 0 and got == "ask", "%s %s" % (got, why))
        for command in R3_PS_PASS:
            rc, got, why = hook(proj, "pre-tool", call("PowerShell", proj, command, role=role))
            check("6 %s, PowerShell: a read or an expression still passes: %s" % (role, command),
                  rc == 0 and got is None, "%s %s" % (got, why))
    for tool, command in R3_DIRECTOR_ASK:
        rc, got, why = hook(proj, "pre-tool", call(tool, proj, command))
        check("6 Director %s `%s`: asked about" % (tool, command), rc == 0 and got == "ask", "%s %s" % (got, why))
    for tool, command in R3_DIRECTOR_PASS:
        rc, got, why = hook(proj, "pre-tool", call(tool, proj, command))
        check("6 Director %s `%s`: still passes" % (tool, command), rc == 0 and got is None, "%s %s" % (got, why))
    import random
    rnd = random.Random(59)
    alphabet = list("ab /\\.-$_@'\"`;&|(){}<>#*\n\t^:,=!%0123456789") + [
        "git ", "push ", "p4 ", "submit ", "& ", ". ", "$g ", "G=git", "export ", "set ", "claude ", "mcp ", "add ",
        "npx ", "unreal_mcp_proxy ", "install ", "uak ", "py ", "-c ", "console ", "curl ", "http://127.0.0.1:8613/mcp "]
    crashed = []
    for _n in range(3000):
        text = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 40)))
        try:
            for ps in (True, False):
                for words in uak.line_commands(text, ps):
                    uak.vcs_ask_words(words)
                uak.readonly_shell_verdict(text, ps)
        except Exception as exc:                    # noqa: BLE001
            crashed.append((text, repr(exc)))
    check("6 the word-by-word command checks never raise on 3000 random command lines", not crashed, crashed[:3])


# The last round before 6.0 shipped (R-4, R-8): the same questions behind a wrapper program (timeout, sudo -u, nice
# -n, env -i, stdbuf), with an escaped space, through Start-Process -FilePath, through a variable set from a command,
# a quoted substitution and eval
R4_DIRECTOR_ASK = [
    ("Bash", 'timeout 60 git -C "my repo" push'), ("Bash", "git -C my\\ repo push"),
    ("Bash", 'sudo -u build git -C "/srv/my repo" push'), ("Bash", 'timeout 300 p4 -c "my ws" submit -d "x"'),
    ("Bash", 'timeout 30 /bin/rm -rf "my dir"'), ("Bash", 'nice -n 10 git -C "my repo" push'),
    ("Bash", 'env -i git -C "my repo" push'), ("Bash", 'timeout -s KILL 60 git -C "my repo" push'),
    ("Bash", 'timeout --signal=KILL 1m git "push"'), ("Bash", 'stdbuf -oL git -C "my repo" push'),
    ("Bash", 'env -u GIT_DIR FOO=1 git -C "my repo" push'), ("Bash", 'sudo -u build -- git "push"'),
    ("Bash", 'time -p git -C "my repo" push'), ("Bash", 'nohup setsid git -C "my repo" push &'),
    ("Bash", 'ionice -c 3 nice git -C "my repo" push'), ("Bash", 'timeout 60 bash -c "git -C \'my repo\' push"'),
    ("PowerShell", 'Start-Process -FilePath git -ArgumentList "push origin main" -Wait'),
    ("PowerShell", 'Start-Process -FilePath cmd -ArgumentList "/c del Content/BP_X.uasset"'),
    ("PowerShell", 'Start-Process -FilePath claude -ArgumentList "mcp add ue http://127.0.0.1:8613/mcp"'),
    ("PowerShell", 'Start-Process -FilePath git -ArgumentList "push","origin","main"'),
    ("PowerShell", 'Start-Process -FilePath "C:\\Program Files\\Git\\bin\\git.exe" "push origin main"'),
    ("PowerShell", 'Start-Process git "-C x push" -Wait'), ("PowerShell", 'saps -FilePath p4 -Args "submit -d x"'),
    ("PowerShell", 'Start-Process -NoNewWindow -FilePath git -ArgumentList push'),
    ("Bash", "CLAUDE=$(which claude); $CLAUDE mcp add ue http://127.0.0.1:8613/mcp"),
    ("Bash", '"$(which claude)" mcp add ue http://127.0.0.1:8613/mcp'),
    ("Bash", 'eval "claude mcp add ue http://127.0.0.1:8613/mcp"'), ("Bash", 'eval "git push"'),
    ("Bash", "C=`which claude`; $C mcp add ue http://127.0.0.1:8613/mcp"),
]
R4_DIRECTOR_PASS = [
    ("Bash", 'timeout 60 git -C "my repo" status'), ("Bash", "git -C my\\ repo log --oneline"),
    ("Bash", "timeout 600 AgentKit/tools/uak build"), ("Bash", "nice -n 10 AgentKit/tools/uak test MyGame."),
    ("Bash", "time -p ls Source"), ("Bash", "env -i PATH=/usr/bin ls"), ("Bash", "sudo -u build ls /srv"),
    ("Bash", "timeout 5 cat Config/DefaultGame.ini"), ("Bash", "echo 'behind timeout 60 the question still comes'"),
    ("Bash", "stdbuf -oL tail -f Saved/Logs/MyGame.log"), ("Bash", "CLAUDE=$(which claude); $CLAUDE mcp list"),
    ("Bash", 'eval "git status"'), ("Bash", "VERSION=$(git describe --tags); echo $VERSION"),
    ("PowerShell", 'Start-Process -FilePath git -ArgumentList "status" -Wait'),
    ("PowerShell", 'Start-Process -FilePath notepad -ArgumentList "Docs/push.txt"'),
    ("PowerShell", "Start-Process -FilePath AgentKit\\tools\\uak.cmd -ArgumentList build -Wait"),
]
# a read-only role: a wrapper in front never makes a command pass that is not on the read-only list (the wall only
# gets narrower), and a write behind it is denied
R4_READONLY_NOT_ALLOWED = [
    "timeout 60 git push", "nice -n 10 rm -f Source/MyGame/MyGame.cpp", "env -S 'git push' cat x",
    "timeout 5 sed -i s/a/b/ Source/MyGame/MyGame.cpp", "sudo -u me p4 submit -d x", "git -C my\\ repo push",
]


def t_round4_calls():
    proj = ps_project()
    for tool, command in R4_DIRECTOR_ASK:
        rc, got, why = hook(proj, "pre-tool", call(tool, proj, command))
        check("7 Director %s `%s`: asked about" % (tool, command), rc == 0 and got == "ask", "%s %s" % (got, why))
    for tool, command in R4_DIRECTOR_PASS:
        rc, got, why = hook(proj, "pre-tool", call(tool, proj, command))
        check("7 Director %s `%s`: still passes" % (tool, command), rc == 0 and got is None, "%s %s" % (got, why))
    for command in R4_READONLY_NOT_ALLOWED:
        rc, got, why = hook(proj, "pre-tool", call("Bash", proj, command, role="uak-code-reviewer"))
        check("7 uak-code-reviewer `%s`: denied or asked about, never allowed" % command,
              rc == 0 and got in ("deny", "ask"), "%s %s" % (got, why))
    # the wrapper table itself: what is left is the command the wrapper runs
    cases = [("timeout 60 git push", ["git", "push"]), ("timeout -k 5 -s KILL 1m git push", ["git", "push"]),
             ("sudo -u build -g staff git push", ["git", "push"]), ("nice -n 10 git push", ["git", "push"]),
             ("nice -10 git push", ["git", "push"]), ("env -i -u X A=1 git push", ["git", "push"]),
             ("stdbuf -oL -e0 git push", ["git", "push"]), ("time -p git push", ["git", "push"]),
             ("ionice -c 3 -n 7 git push", ["git", "push"]), ("setsid -w git push", ["git", "push"]),
             ("timeout", []), ("sudo -u", []), ("git push", ["git", "push"])]
    got = [(text, uak._command_words(text.split())) for text, _want in cases]
    check("7 the words of a command start after a wrapper program with its options and values",
          [g for _t, g in got] == [w for _t, w in cases], got)
    check("7 an option that hands a wrapper a command text of its own (env -S) is not skipped",
          uak._command_words("env -S 'git push' cat x".split())[:1] == ["-S"],
          uak._command_words("env -S 'git push' cat x".split()))


def t_round2_agent_files():
    proj = ps_project()
    for role in ("code-reviewer", "kit-doctor"):
        path = os.path.join(proj, ".claude", "agents", "uak-%s.md" % role)
        got = [x.strip() for x in _frontmatter(path).get("disallowedTools", "").split(",")]
        check("5 Claude %s: disallowedTools also takes away Monitor, SendMessage and TaskStop" % role,
              all(t in got for t in ("Monitor", "SendMessage", "TaskStop")), got)
        body = read(path)
        live = [l for l in body.splitlines() if "Live editor" in l]
        check("5 Claude %s: its text never sends it to `uak editor` or `uak py --headless`" % role,
              live and "start it with" not in body and "--headless` only while" not in body and
              "You never start the editor" in live[0] and "hand-back to the Director" in live[0], live)
    body = read(os.path.join(proj, ".claude", "agents", "uak-gameplay-engineer.md"))
    check("5 Claude specialists keep the live-editor line with `uak editor`", "start it with `AgentKit/tools/uak editor`"
          in body)
    fm = _frontmatter(os.path.join(proj, ".claude", "agents", "uak-gameplay-engineer.md"))
    check("5 Claude specialists keep Monitor and SendMessage", "Monitor" not in fm.get("disallowedTools", "") and
          "SendMessage" not in fm.get("disallowedTools", ""), fm)
    skill = read(os.path.join(SRC, "content", "skills", "uak-graph-explain", "SKILL.md"))
    check("5 uak-graph-explain tells read-only roles not to run `uak py` or `ue_run_python` (every branch)",
          skill.count("never runs `uak py`") == 2 and "(not for a read-only role: it skips this)" in skill)
    spec = uak.HOOK_AGENTS["claude"]["tools"]
    check("5 uak hook treats Claude's Monitor tool as a shell, and uak doctor checks it is covered",
          spec.get("Monitor") == "shell" and "Monitor" in uak.CLAUDE_HOOK_TOOLS)
    sys.path.insert(0, os.path.join(SRC, "src"))
    try:
        from agentkit import adapters
        # 6.0: the line fires for every MCP server (the editor's server may have any name: test_60.py), which covers
        # every tool the 5.8 line named
        check("5 the editor-link hook line fires for every MCP tool, so for the bridge's writer tools and Epic's "
              "call_tool", adapters.CLAUDE_MCP_MATCHER == "mcp__.*" and
              all(uak.claude_matcher_covers(adapters.CLAUDE_MCP_MATCHER, "mcp__unreal-mcp__" + t)
                  for t in list(BRIDGE_WRITERS) + ["call_tool"]))
    finally:
        sys.path.remove(os.path.join(SRC, "src"))


def t_round2_windows():
    sys.path.insert(0, os.path.join(SRC, "src"))
    try:
        from agentkit import adapters, util, generate
    except Exception as exc:                        # noqa: BLE001
        check("5 the tree's adapters load", False, repr(exc))
        return
    claude = adapters.load_registry()["claude"]
    py = "C:\\Python\\python.exe"
    base = {"paths": {"uak": "AgentKit/tools/uak", "uak_cmd": "AgentKit\\tools\\uak.cmd", "agentkit": "AgentKit/"},
            "hooks": True, "editor_link": False, "hook_python": py}
    saved, real = util.IS_WINDOWS, util.git_bash_found
    try:
        util.IS_WINDOWS = True
        util.git_bash_found = lambda: False
        none_facts = dict(base, vcs_local=False, vcs_files="none")
        outs = adapters.hook_outputs(claude, claude.hooks, none_facts)
        pre = [h for o in outs if o.json_key[-1] == "PreToolUse" for g in o.items for h in g["hooks"]]
        check("5 no version control on Windows: the exec form (settings.json is this computer's own; no Git Bash needed)",
              pre and all(h["command"] == py and h.get("args") for h in pre), pre)
        notes, _m = generate.hooks_notes([("claude", "Claude Code", ".claude/settings.json")],
                                         {".claude/settings.json"}, none_facts, "none")
        check("5 no version control on Windows: the setup note names the exec form, no Git Bash warning and no "
              "--vcs-files hint", any("Python directly" in n for n in notes) and
              not any("--vcs-files" in n or "Git Bash wasn't found" in n for n in notes), notes)
        shared = dict(base, vcs_local=False, vcs_files="shared")
        notes, _m = generate.hooks_notes([("claude", "Claude Code", ".claude/settings.json")],
                                         {".claude/settings.json"}, shared, "git")
        check("5 shared files on Windows without Git Bash: the warning names editor-link calls and the local-files way",
              any("editor-link call" in n and "--vcs-files local" in n and "2.1.299" in n for n in notes), notes)
        util.IS_WINDOWS = False
        notes, _m = generate.hooks_notes([("claude", "Claude Code", ".claude/settings.json")],
                                         {".claude/settings.json"}, shared, "git")
        check("5 shared files on any system: setup says Windows teammates need Git for Windows",
              any("teammates on Windows" in n and "Git for Windows" in n and "editor-link" in n for n in notes), notes)
        notes, _m = generate.hooks_notes([("claude", "Claude Code", ".claude/settings.json")],
                                         {".claude/settings.json"}, none_facts, "none")
        check("5 no version control on macOS/Linux: no teammates note", not any("teammates" in n for n in notes), notes)
    finally:
        util.IS_WINDOWS, util.git_bash_found = saved, real
        sys.path.remove(os.path.join(SRC, "src"))
    # uak doctor: the version the read-only check needs, Git Bash texts
    proj = os.path.join(WORK, "doctor_r2")
    testpaths.copy_fixture(TEMPLATE, proj)
    write(os.path.join(proj, "AgentKit", "project.json"), json.dumps({"agents": ["claude"], "hooks": True}))
    line = {"type": "command", "command": 'sh "$CLAUDE_PROJECT_DIR/AgentKit/tools/uak" hook pre-tool --agent claude',
            "timeout": 20}
    m = "Edit|Write|NotebookEdit|Bash|PowerShell|Monitor"
    write(os.path.join(proj, ".claude", "settings.json"), json.dumps({"hooks": {
        "PreToolUse": [{"matcher": m, "hooks": [line]}],
        "PostToolUse": [{"matcher": m, "hooks": [dict(line, command=line["command"].replace("pre-tool",
                                                                                              "post-tool"))]}]}}))
    p = uak.Project(proj)
    saved = (uak._check, uak.IS_WINDOWS, uak._git_bash_found, uak.claude_code_version)
    try:
        rows = _Doctor()
        uak._check = rows
        uak.claude_code_version = lambda: (2, 1, 50)
        uak._doctor_claude_hooks([], p)
        check("5 uak doctor: Claude Code older than 2.1.69 is a warning (the read-only roles' shells go unchecked)",
              any(n == "claude version" and lv == "warn" and "2.1.69" in t for n, lv, t, _h in rows.rows) and
              ("claude hooks", "ok") in [(n, lv) for n, lv, _t, _h in rows.rows], rows.rows)
        rows = _Doctor()
        uak._check = rows
        uak.IS_WINDOWS = True
        uak._git_bash_found = lambda: False
        uak.claude_code_version = lambda: (2, 1, 300)
        uak._doctor_claude_hooks([], p)
        check("5 uak doctor on Windows without Git Bash: editor-link calls are named as blocked too",
              any(n == "hooks shell" and lv == "warn" and "editor-link call" in t for n, lv, t, _h in rows.rows),
              rows.rows)
    finally:
        uak._check, uak.IS_WINDOWS, uak._git_bash_found, uak.claude_code_version = saved


def _bridge_tools():
    fake = types.ModuleType("unreal")
    fake.log = fake.log_warning = fake.log_error = lambda *a: None
    sys.modules["unreal"] = fake
    sys.path.insert(0, BRIDGE_PY)
    try:
        from agentkit_bridge import tools
    finally:
        sys.path.remove(BRIDGE_PY)
    return tools


def t_round2_logs():
    proj = os.path.join(WORK, "logs_r2")
    testpaths.copy_fixture(TEMPLATE, proj)
    write(os.path.join(proj, "AgentKit", "project.json"), json.dumps({"agents": ["claude"]}))
    ensure = ("[2025.05.05-12.00.02:000][  0]LogOutputDevice: Error: Ensure condition failed: Index >= 0 "
              "[File:Door.cpp] [Line: 87]")
    cpp = "[2025.05.05-12.00.02:001][  0]LogTemp: Error: Door.cpp(12): error C2065: 'Key': undeclared identifier"
    lines = [ensure, cpp]
    for k in range(500):                             # 500 Accessed None from 70 doors, logged every frame
        lines += ["[2025.05.05-12.%02d.%02d:000][%3d]LogScript: Warning: Accessed None trying to read property Target"
                  % (k // 60, k % 60, k), "\tBP_Door_C /Game/Maps/Main.Main:PersistentLevel.BP_Door_C_%d" % (k % 70),
                  "\tFunction /Game/Blueprints/BP_Door.BP_Door_C:ExecuteUbergraph_BP_Door:01A4"]
    log = os.path.join(proj, "Saved", "Logs", "MyGame.log")
    write(log, "\n".join(lines) + "\n")

    def run(*args):
        p = subprocess.run([sys.executable, "-I", "-X", "utf8", UAK, "logs", "--errors"] + list(args), cwd=proj,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, UAK_ENGINE_ROOT=E57))
        return p.stdout.decode("utf-8", "replace")
    out = run("--json")
    try:
        data = json.loads(out)
    except ValueError:
        check("5 uak logs --errors --json runs", False, out[-800:])
        return
    shown = data["lines"]
    check("5 uak logs --errors: an ensure and a C++ error before 500 repeated Accessed None are still shown",
          ensure in shown and cpp in shown and len(shown) <= 200 and data.get("left_out", 0) > 0,
          (len(shown), data.get("left_out"), shown[:3]))
    check("5 uak logs --errors: repeats are folded and messages are never cut",
          any("[repeated 8 times, last at 2025.05.05-12.08.19:000]" in x for x in shown) and
          not shown[2].startswith("\t") and len([x for x in shown if "Accessed None" in x]) * 3 == len(shown) - 2,
          shown[:6])
    text = run()
    check("5 uak logs --errors says when lines were left out and which --tail shows them all",
          "older lines not shown" in text and "--tail 212" in text, text[:400])
    tools = _bridge_tools()
    bridge = types.SimpleNamespace(log_file=lambda: log, log_dir=os.path.dirname(log))
    btext = tools.tool_log_tail(bridge, {"errors_only": True}, None)
    blines = btext.splitlines()
    check("5 bridge ue_log_tail errors_only: the ensure and the C++ error survive the flood, with a note on what was "
          "left out", ensure in blines and cpp in blines and "older lines not shown" in blines[0] and
          len(blines) <= 101, blines[:3])
    # offset mode: an error at the start of a run, then many ordinary lines
    size0 = os.path.getsize(log)
    with open(log, "a", encoding="utf-8") as f:
        f.write("[2025.05.05-13.00.00:000][ 10]LogScript: Warning: Accessed None trying to read property Key\n")
        for k in range(6000):
            f.write("[2025.05.05-13.00.01:000][ 11]LogTemp: Display: ordinary line %d\n" % k)
    btext = tools.tool_log_tail(bridge, {"errors_only": True, "offset": size0}, None)
    check("5 bridge ue_log_tail errors_only with an offset: an Accessed None followed by 6000 ordinary lines is found",
          any("property Key" in x for x in btext.splitlines()[1:]), btext[:400])
    # one pattern in both places, and the same lines from one sample list
    check("5 uak and the bridge use the same error pattern",
          uak.ERROR_LINE_RX.pattern == tools._ERROR_LINE.pattern and
          uak.SCRIPT_PROBLEM_RX.pattern == tools._SCRIPT_PROBLEM.pattern)
    sample = LOG_SHOWN + LOG_HIDDEN + ["=== Critical error: ===", "[2025.01.01-00.00.00:000][  0]LogTemp: Error (code 5)",
                                       "Door.cpp(3): error : something", ensure, ensure]
    check("5 uak logs --errors and ue_log_tail errors_only show the same lines for one sample",
          uak.error_log_lines(sample)[0] == tools.error_lines(sample)[0] and
          "=== Critical error: ===" in tools.error_lines(sample)[0],
          (uak.error_log_lines(sample)[0], tools.error_lines(sample)[0]))
    sys.modules.pop("unreal", None)
    skill = read(os.path.join(SRC, "content", "skills", "uak-logs", "SKILL.md"))
    check("5 the uak-logs skill says repeats are folded and errors come first, and no longer claims a "
          "'Script Msg: Accessed None' form", "[repeated N times" in skill and "come first" in skill and
          "may add `Script Msg:`" not in skill)
    director = read(os.path.join(SRC, "content", "roles", "director.md"))
    gate = director.split("## Final verification gate", 1)[-1].split("\n## ", 1)[0]
    check("5 the Director's gate names new LogBlueprint compile warnings",
          "`LogBlueprint` compile warnings" in gate and "logs --errors" in gate)


def main():
    print("tree under test: %s" % SRC)
    t0 = time.time()
    build_bundle()
    for fn in (t_powershell_hooks, t_settings_modes, t_windows_forms, t_doctor, t_logs, t_readonly_roles,
               t_readonly_agent_files, t_round2_director, t_round2_readonly, t_round3_calls, t_round4_calls, t_round2_agent_files,
               t_round2_windows, t_round2_logs):
        try:
            fn()
        except Exception as e:                      # a crash in one group fails it, the others still run
            import traceback
            traceback.print_exc()
            check("%s ran without an exception" % fn.__name__, False, repr(e))
    print("time: %.1f s" % (time.time() - t0))
    if FAILS:
        print("work folder kept: %s" % WORK)
    else:
        shutil.rmtree(WORK, ignore_errors=True)
    print("FAILURES: %d" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
