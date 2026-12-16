"""Checks for 5.6: AgentKit's files local only (setup choice vcs_files: local | shared).

- the question is asked only under team version control (Perforce, git, Plastic), and a new setup defaults to local;
- local mode with (fake) Perforce makes no p4 add/edit/delete/reopen/revert call, writes .agentkit.p4ignore, prints
  the P4IGNORE command without running it, and leaves the .uproject and the versioned ini files byte-identical
  (plugins turned on by their own .uplugin; UE 5.8 native MCP through Plugins/AgentKitMCP and the per-user ini);
- a file in the depot (p4 fstat) or tracked by git is never changed in local mode;
- git local mode leaves .gitignore alone and lists the kit in .git/info/exclude, so `git status` shows nothing;
- shared mode writes the same files as 5.5 (only the files 5.6 changes differ);
- an upgrade from a 5.5 project keeps shared and prints the one line once;
- switching shared -> local takes two steps: step 1 changes nothing in the project and prints the commands (revert -k
  for files only opened, delete -k with a new changelist for depot files, the team files' entries, the teammates);
  step 2 (once version control says none of AgentKit's files is in it) sets up local mode (git: the commands work);
- a stateful fake Perforce (fakep4_state.py) answers fstat from a depot model: 5.5 files opened for add and never
  submitted, depot files synced read-only (decided as a non-root user would: os.access honours the mode bits), a
  teammate's shared setup (mixed modes), local -> shared with depot files (p4 edit, not add) and offline (unopened);
- a local re-run with Perforce offline or with Plastic never prints the untrack note from a guess; Plastic's switch is
  confirmed by the human;
- switching local -> shared opens the kit files for add (Perforce) without p4 delete for the local ignore file;
- uninstall in local mode makes no p4 call that changes anything and leaves files in version control alone;
- the agent text carries the local-only line only in local mode; a versioned team AGENTS.md / CLAUDE.md /
  .claude/settings.json: AgentKit/AGENTS.local.md reaches Claude Code, hooks go to .claude/settings.local.json;
- --answers and --vcs-files; uak doctor shows the mode and quotes the whole P4IGNORE value; uak cl keeps AgentKit's
  files out of the changelist, never the .uproject.

Usage: python3 -I -B tools/test56_local.py <src_tree>
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed.
"""
import difflib
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(HERE)            # testpaths.py sits next to this script (appended: the standard library wins)
import testpaths  # noqa: E402
FIXTURES = testpaths.FIXTURES
SRC = testpaths.src_tree(sys.argv)
TEMPLATE = os.path.join(FIXTURES, "proj_template")
E57 = os.path.join(FIXTURES, "UE_5.7")
E58 = os.path.join(FIXTURES, "UE_5.8")
FAKEBIN = os.path.join(FIXTURES, "fakebin")
FAKEP4 = os.path.join(HERE, "fakep4_state.py")
OLD55 = testpaths.old_release("5.5")    # a real 5.5 project (shared was its only mode); "" = those checks SKIP
PREV = testpaths.prev_release()         # the previous release (UAK_PREV_RELEASE); "" = the comparison SKIPs
FAILS = []
WORK = testpaths.work_dir("test56_local_")
BUNDLE = os.path.join(WORK, "setup_new.cmd")
P4_OPENS = ("add", "edit", "delete", "reopen", "revert", "submit", "move", "integrate", "copy")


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


def md5(path):
    with open(path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def tree_hashes(root, skip_dirs=(".git",)):
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in skip_dirs]
        for n in files:
            full = os.path.join(d, n)
            out[os.path.relpath(full, root).replace(os.sep, "/")] = md5(full)
    return out


def new_project(name, vcs=""):
    proj = os.path.join(WORK, name)
    testpaths.copy_fixture(TEMPLATE, proj)
    env = dict(os.environ)
    env.pop("P4CONFIG", None)
    env.pop("P4IGNORE", None)
    if vcs == "git":
        git(proj, "init", "-q", ".")
        git(proj, "add", "-A")
        git(proj, "commit", "-qm", "init")
    elif vcs == "p4":
        with open(os.path.join(proj, ".p4config"), "w") as f:
            f.write("P4PORT=perforce:1666\nP4CLIENT=ws\n")
        fake = os.path.join(WORK, name + "_p4")
        os.makedirs(fake)
        env.update(PATH=FAKEBIN + os.pathsep + env.get("PATH", ""), P4_FAKE_MODE="online", P4_FAKE_DIR=fake,
                   P4_FAKE_LOG=os.path.join(fake, "p4.log"))
    elif vcs == "p4s":
        # the stateful fake: the template's files are in the depot and synced (read-only), as in a real workspace
        with open(os.path.join(proj, ".p4config"), "w") as f:
            f.write("P4PORT=perforce:1666\nP4CLIENT=ws\n")
        fake = os.path.join(WORK, name + "_p4")
        os.makedirs(os.path.join(fake, "bin"))
        wrapper = os.path.join(fake, "bin", "p4")
        with open(wrapper, "w") as f:
            f.write('#!/bin/sh\nexec "%s" -I "%s" "$@"\n' % (sys.executable, FAKEP4))
        os.chmod(wrapper, 0o755)
        env.update(PATH=os.path.join(fake, "bin") + os.pathsep + env.get("PATH", ""), P4_FAKE_MODE="online",
                   P4_FAKE_DIR=fake, P4_FAKE_LOG=os.path.join(fake, "p4.log"), P4_FAKE_STATEFUL="1")
        files = [os.path.join(d, n) for d, _ds, ns in os.walk(proj) for n in ns if n != ".p4config"]
        p4(env, "add", *files)
        p4(env, "submit")
        open(env["P4_FAKE_LOG"], "w").close()
    return proj, env


def p4(env, *args, stdin=None):
    """Run the fake p4 (the user's own commands in a test)."""
    p = subprocess.run(["p4"] + list(args), input=stdin.encode("utf-8") if stdin is not None else None,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def depot(env):
    return json.loads(read(os.path.join(env["P4_FAKE_DIR"], "depot.json"), "{}") or "{}")


def depot_put(env, paths, have=True):
    """A teammate submitted these files (and, with have, this client synced them: read-only)."""
    data = depot(env)
    for p in paths:
        f = data.setdefault("files", {}).get(p) or {"rev": 0}
        data["files"][p] = {"rev": f["rev"] + 1, "action": "add"}
        if have:
            data.setdefault("have", {})[p] = data["files"][p]["rev"]
            if os.path.exists(p):
                os.chmod(p, os.stat(p).st_mode & ~0o222)
        else:
            data.setdefault("have", {}).pop(p, None)
            if os.path.exists(p):
                os.chmod(p, os.stat(p).st_mode | 0o200)
    with open(os.path.join(env["P4_FAKE_DIR"], "depot.json"), "w") as f:
        json.dump(data, f)


def new_change(env):
    rc, out = p4(env, "change", "-i", stdin="Change: new\nDescription: remove AgentKit\n")
    import re
    return re.search(r"Change (\d+) created", out).group(1)


def p4_calls(env, *verbs):
    return [" ".join(c) for c in p4_log(env) if c and c[0] in verbs]


def only_queries(env):
    """Every p4 call setup made was a read-only query (fstat through -x -, set without a value, info, login -s,
    print -q)."""
    bad = []
    for c in p4_log(env):
        if c[:4] == ["-ztag", "-x", "-", "fstat"] or c[:2] in (["login", "-s"], ["print", "-q"], ["-ztag", "info"]) or \
                (c[:1] == ["set"] and not any("=" in x for x in c[1:])) or \
                c[:3] == ["-ztag", "-F", "%clientRoot%"] or c[:2] == ["-ztag", "fstat"]:
            continue
        bad.append(" ".join(c))
    return bad


def git(proj, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.invalid")
    p = subprocess.run(["git", "-C", proj] + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    return p.returncode, p.stdout.decode("utf-8", "replace")


NOROOT = """import os, runpy, sys
_access = os.access
def access(path, mode, *a, **k):
    ok = _access(path, mode, *a, **k)
    if ok and mode & os.W_OK:
        try:
            return bool(os.stat(path).st_mode & 0o200)
        except OSError:
            return ok
    return ok
os.access = access
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def pin_delegation(args):
    """6.4 made strict delegation the default of a new setup. These tests were written for flexible delegation (the
    Director may edit), so a run that takes every answer as it comes (--yes) and names no delegation gets
    --delegation flexible, as every setup before 6.4 had it. A run that asks its questions, reads an --answers file
    or names a delegation is left alone; so is one that passes delegation=False (the tests of the default)."""
    args = list(args)
    if "--yes" in args and "--delegation" not in args and "--answers" not in args:
        args += ["--delegation", "flexible"]
    return args


def setup(proj, env, args, bundle=BUNDLE, engine=E57, noroot=False):
    """Run setup from outside the project (so the project folder holds only what setup writes). noroot: os.access
    honours the read-only bit, as for a normal (non-root) Windows or Linux account, where a synced Perforce file is
    not writable until it is checked out or its read-only bit is cleared."""
    args = pin_delegation(args)
    pre = [sys.executable, "-I", "-X", "utf8"]
    if noroot or env.get("P4_FAKE_STATEFUL") == "1":     # with the stateful fake p4 every run is a non-root one
        shim = os.path.join(WORK, "noroot.py")
        if not os.path.isfile(shim):
            with open(shim, "w") as f:
                f.write(NOROOT)
        pre.append(shim)
    p = subprocess.run(pre + [bundle, "--project", proj, "--engine", engine] + args,
                       cwd=WORK, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=600,
                       preexec_fn=None if os.name == "nt" else _ctrl_c_as_for_a_person)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def _ctrl_c_as_for_a_person():
    """A setup run by a test takes Ctrl+C the way it does when a person runs it. A shell starts a background job
    (`... &`) with Ctrl+C switched off, and every program below it inherits that: the check of an interrupted run
    (2a #5) then never saw its interrupt and failed, whenever the tests were started that way (found in 6.8)."""
    import signal
    signal.signal(signal.SIGINT, signal.SIG_DFL)


def setup_pty(proj, env, extra=(), engine=E57):
    """An interactive first run that accepts every default (stdin is a terminal, so the wizard asks)."""
    import pty
    master, slave = pty.openpty()
    proc = subprocess.Popen([sys.executable, "-I", "-X", "utf8", BUNDLE, "--project", proj, "--engine", engine]
                            + list(extra), cwd=WORK, stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            env=env)
    os.close(slave)
    os.write(master, b"\n" * 40)
    out = proc.communicate(timeout=600)[0].decode("utf-8", "replace")
    os.close(master)
    return proc.returncode, out


def p4_log(env):
    return [line.split() for line in read(env.get("P4_FAKE_LOG", "")).splitlines() if line.strip()]


def p4_opens(env):
    return [" ".join(c) for c in p4_log(env) if c and c[0] in P4_OPENS]


def answers_of(proj):
    data = json.loads(read(os.path.join(proj, "AgentKit", "project.json"), "{}") or "{}")
    return data.get("answers", {}), data.get("vcs", {})


def uak(proj, env, *args):
    p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", os.path.join(proj, "AgentKit", "tools", "uak.py")]
                       + list(args), cwd=proj, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=120,
                       input=None)
    return p.returncode, p.stdout.decode("utf-8", "replace")


LOCAL_LINE = "stay local: never add or"
NEW_LINE = "AgentKit can now keep its files on this computer only"
QUESTION = "Keep the AgentKit files on this computer only"


# ------------------------------------------------------------------------------------------------ 1 the question
def t_question():
    proj, env = new_project("ask_git", "git")
    rc, out = setup_pty(proj, env)
    a, v = answers_of(proj)
    check("1 interactive first run under git asks where AgentKit's files live, default local",
          rc == 0 and QUESTION in out and a.get("vcs_files") == "local" and v.get("files") == "local", out[-2500:])
    proj, env = new_project("ask_none")
    rc, out = setup_pty(proj, env)
    a, v = answers_of(proj)
    check("1 without version control the question is not asked (and nothing is decided)",
          rc == 0 and QUESTION not in out and a.get("vcs_files") is None and v.get("files") == "none", out[-2500:])
    proj, env = new_project("ask_p4", "p4")
    rc, out = setup_pty(proj, env)
    check("1 interactive first run under Perforce asks it too (names Perforce)",
          rc == 0 and QUESTION in out and "share them through Perforce?" in out, out[-2500:])


# ------------------------------------------------------------------------------------------------ 2 Perforce local
def t_p4_local():
    proj, env = new_project("p4_local", "p4")
    # a versioned CLAUDE.md the team already has (p4 fstat says it is in the depot)
    with open(os.path.join(proj, "CLAUDE.md"), "w") as f:
        f.write("# Team notes for Claude\n")
    claude = os.path.join(proj, "CLAUDE.md")
    with open(os.path.join(env["P4_FAKE_DIR"], "fstat.txt"), "w") as f:
        f.write("... clientFile %s\n... headAction add\n\n" % claude)
    before = dict((p, md5(os.path.join(proj, p))) for p in ("MyGame.uproject", "Config/DefaultEngine.ini",
                                                           "CLAUDE.md"))
    rc, out = setup(proj, env, ["--yes", "--agents", "claude,codex,cursor", "--editor-link", "bridge",
                                "--allow-editor-config", "--graph-plugin"])
    check("2 Perforce first run (--yes) exit 0, local by default", rc == 0 and answers_of(proj)[1].get("files") ==
          "local", out[-2500:])
    check("2 local: no p4 add/edit/delete/reopen/revert at all (fake p4 log)", not p4_opens(env), p4_opens(env)[:10])
    # 5.6 review: every candidate is asked in one fstat (paths on stdin), P4IGNORE is read with `p4 set -q`
    check("2 local: the only p4 calls are one read-only fstat (every candidate, paths on stdin) and `p4 set` queries",
          not only_queries(env) and len([c for c in p4_log(env) if "fstat" in c]) == 1, p4_log(env))
    after = dict((p, md5(os.path.join(proj, p))) for p in before)
    check("2 local: .uproject, Config/DefaultEngine.ini and the depot's CLAUDE.md byte-identical", before == after,
          (before, after))
    rule = read(os.path.join(proj, ".claude", "rules", "agentkit-guide.md"))
    # 5.6 review #15: the team's CLAUDE.md is in Perforce, so the guide reaches Claude Code through an always-loaded
    # rule file (no `paths` field), not a CLAUDE.local.md suggestion
    check("2 local: CLAUDE.md left alone; AgentKit's guide reaches Claude through .claude/rules/agentkit-guide.md",
          "? CLAUDE.md" in out.replace("  ", " ") and "guide for AI coding agents" in rule and
          "Claude Code specifics" in rule and not rule.startswith("---") and "settings.local.json" in rule and
          "CLAUDE.local.md" not in out and ".claude/rules/agentkit-guide.md" in out, out[-3000:] + rule[:300])
    ign = read(os.path.join(proj, ".agentkit.p4ignore"))
    check("2 local: .agentkit.p4ignore lists the kit (AgentKit/, plugins, skills folders, AGENTS.md, itself)",
          all(x in ign.splitlines() for x in ("/AgentKit/", "/Plugins/AgentKitBridge/", "/Plugins/AgentKitGraph/",
                                              "/AGENTS.md", "/.agentkit.p4ignore", "/.claude/skills/uak-build/",
                                              "*.agentkit-new")), ign[:800])
    sep = ";" if os.name == "nt" else ":"
    check("2 local: the P4IGNORE command is printed with the whole assignment quoted, not run (#8, #17)",
          'p4 set "P4IGNORE=.p4ignore%s.agentkit.p4ignore"' % sep in out and
          not any(c and c[0] == "set" and any("=" in x for x in c[1:]) for c in p4_log(env)), out[-2000:])
    check("2 local: bridge and graph plugins on by their own .uplugin",
          '"EnabledByDefault": true' in read(os.path.join(proj, "Plugins/AgentKitBridge/AgentKitBridge.uplugin")) and
          '"EnabledByDefault": true' in read(os.path.join(proj, "Plugins/AgentKitGraph/AgentKitGraph.uplugin")))
    check("2 local: no .p4ignore and no .gitignore written", not os.path.exists(os.path.join(proj, ".p4ignore"))
          and not os.path.exists(os.path.join(proj, ".gitignore")))
    agents = read(os.path.join(proj, "AGENTS.md"))
    check("2 local: root AGENTS.md says AgentKit's files stay local (Perforce wording)",
          LOCAL_LINE + " submit them" in agents, agents[:1500])
    check("2 local: digest, footer and rule carry the local line",
          "stay on this computer: never add" in read(os.path.join(proj, "AgentKit/tools/digest.md")) and
          "stay on this computer: never add" in read(os.path.join(proj, ".claude/agents/uak-gameplay-engineer.md")) and
          "never put them in the task changelist" in read(os.path.join(proj, "AgentKit/rules/vcs-perforce.md")))
    check("2 local: AgentKit/README.md says local", "(local: this computer only)" in
          read(os.path.join(proj, "AgentKit/README.md")))
    # a re-run is quiet and still calls nothing that opens files; the AgentKit files are writable and unopened
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out2 = setup(proj, env, ["--yes"])
    check("2 local re-run: exit 0, nothing changes, no p4 open call",
          rc == 0 and not p4_opens(env) and " 0 create" not in out2 and "create," not in out2 and
          "update" not in out2.split("Notes")[0].split("Changes")[-1], out2[-2000:])
    # uak doctor shows the mode and the P4IGNORE gap; uak cl keeps kit files out of the changelist
    rc, doc = uak(proj, env, "doctor")
    check("2 uak doctor: AgentKit files local, P4IGNORE does not name the kit list; the hint quotes the whole new value "
          "inside the command (#3, #13, #18)",
          "AgentKit files" in doc and "local to this computer" in doc and "P4IGNORE" in doc and
          "does not name .agentkit.p4ignore" in doc and
          'Run `p4 set "P4IGNORE=.p4ignore%s.agentkit.p4ignore"` once, in a ' % sep in doc, doc[-2500:])
    env2 = dict(env, P4IGNORE=".p4ignore:.agentkit.p4ignore" if os.name != "nt" else ".p4ignore;.agentkit.p4ignore")
    rc, doc = uak(proj, env2, "doctor")
    check("2 uak doctor: P4IGNORE ok once it names the kit list", "names .agentkit.p4ignore" in doc, doc[-1500:])
    rc, st = uak(proj, env, "start", "local task")
    hook = json.dumps({"session_id": "s1", "cwd": proj, "agent_id": "a1", "agent_type": "uak-gameplay-engineer",
                       "tool_name": "Edit", "tool_input": {"file_path": os.path.join(
                           proj, "AgentKit", "custom", "notes", "gameplay-engineer.md")}, "tool_response": {}})
    subprocess.run([sys.executable, "-I", "-B", os.path.join(proj, "AgentKit", "tools", "uak.py"), "hook",
                    "post-tool", "--agent", "claude"], input=hook.encode(), cwd=proj, env=env,
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    open(env["P4_FAKE_LOG"], "w").close()
    rc, cl = uak(proj, env, "cl")
    check("2 uak cl: an edited area notes file is listed as AgentKit's local file, never asked of p4 fstat",
          rc == 0 and "AgentKit's files, local to this computer" in cl and "gameplay-engineer.md" in cl and
          not any("gameplay-engineer.md" in " ".join(c) for c in p4_log(env)), cl + str(p4_log(env)))
    rc, cl = uak(proj, env, "cl", "--reopen", "AgentKit/custom/notes/gameplay-engineer.md")
    check("2 uak cl --reopen refuses AgentKit's local files", rc == 2 and "local to this computer" in cl and
          not any(c and c[0] == "reopen" for c in p4_log(env)), cl)
    # uninstall: no p4 call, local files gone
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out3 = setup(proj, env, ["--uninstall", "--yes"])
    check("2 local uninstall: only read-only p4 queries, kit files and .agentkit.p4ignore removed, CLAUDE.md untouched",
          rc == 0 and not only_queries(env) and not os.path.exists(os.path.join(proj, ".agentkit.p4ignore")) and
          not os.path.exists(os.path.join(proj, "AGENTS.md")) and
          not os.path.exists(os.path.join(proj, "AgentKit", "project.json")) and
          md5(claude) == before["CLAUDE.md"], out3[-2500:] + str(p4_log(env)))


def t_p4_native58():
    proj, env = new_project("p4_native58", "p4")
    up = md5(os.path.join(proj, "MyGame.uproject"))
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "native", "--allow-editor-config"],
                    engine=E58)
    carrier = read(os.path.join(proj, "Plugins/AgentKitMCP/AgentKitMCP.uplugin"))
    user_ini = read(os.path.join(proj, "Config/UserEditorPerProjectUserSettings.ini"))
    try:
        desc = json.loads(carrier)
    except ValueError:
        desc = {}
    check("2 UE 5.8 native, local: Unreal MCP turned on by Plugins/AgentKitMCP (editor only), .uproject unchanged",
          rc == 0 and desc.get("EnabledByDefault") is True and
          any(p.get("Name") == "ModelContextProtocol" and p.get("TargetAllowList") == ["Editor"]
              for p in desc.get("Plugins", [])) and md5(os.path.join(proj, "MyGame.uproject")) == up, out[-2500:])
    check("2 UE 5.8 native, local: port in the per-user ini, no Default ini created, no p4 open call",
          "ServerPortNumber=" in user_ini and
          not os.path.exists(os.path.join(proj, "Config/DefaultEditorPerProjectUserSettings.ini")) and
          not p4_opens(env) and "/Config/UserEditorPerProjectUserSettings.ini" in
          read(os.path.join(proj, ".agentkit.p4ignore")), out[-2500:])
    rc, doc = uak(proj, env, "doctor")
    check("2 UE 5.8 native, local: uak doctor finds ModelContextProtocol enabled (through AgentKitMCP)",
          "ModelContextProtocol" in doc and "editor.link=native but the plugin is not enabled" not in doc, doc[-2500:])


# ------------------------------------------------------------------------------------------------ 3 git local
def t_git_local():
    proj, env = new_project("git_local")
    with open(os.path.join(proj, ".gitignore"), "w") as f:
        f.write("Binaries/\nIntermediate/\n")
    with open(os.path.join(proj, ".mcp.json"), "w") as f:
        f.write('{"mcpServers": {"team": {"command": "x"}}}\n')
    git(proj, "init", "-q", ".")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "init")
    gi, mcp = md5(os.path.join(proj, ".gitignore")), md5(os.path.join(proj, ".mcp.json"))
    rc, out = setup(proj, env, ["--yes", "--agents", "claude,cursor,gemini", "--editor-link", "bridge",
                                "--allow-editor-config"])
    _r, status = git(proj, "status", "--porcelain", "--untracked-files=all")
    exclude = read(os.path.join(proj, ".git", "info", "exclude"))
    check("3 git local: exit 0, `git status` shows nothing (every kit file excluded, no tracked file changed)",
          rc == 0 and status.strip() == "", status[:1500] + out[-1500:])
    check("3 git local: .gitignore byte-identical, no .gitattributes, kit listed in .git/info/exclude",
          md5(os.path.join(proj, ".gitignore")) == gi and not os.path.exists(os.path.join(proj, ".gitattributes")) and
          "agentkit-local" in exclude and "/AgentKit" in exclude and "/AGENTS.md" in exclude, exclude[:1000])
    check("3 git local: the tracked .mcp.json is left alone (skip line)", md5(os.path.join(proj, ".mcp.json")) == mcp
          and "? .mcp.json" in out.replace("  ", " "), out[-2500:])
    check("3 git local: root AGENTS.md says commit, not submit", LOCAL_LINE + " commit them" in
          read(os.path.join(proj, "AGENTS.md")))
    check("3 git local: vcs-git rule names .git/info/exclude", ".git/info/exclude" in
          read(os.path.join(proj, "AgentKit/rules/vcs-git.md")))
    rc, doc = uak(proj, env, "doctor")
    check("3 git local: uak doctor shows the mode", "AgentKit files" in doc and "local to this computer" in doc,
          doc[-1500:])
    rc, out = setup(proj, env, ["--uninstall", "--yes"])
    _r, status = git(proj, "status", "--porcelain")
    check("3 git local uninstall: exclude block gone, .gitignore untouched, tree clean again",
          rc == 0 and "agentkit-local" not in read(os.path.join(proj, ".git", "info", "exclude")) and
          md5(os.path.join(proj, ".gitignore")) == gi and
          all(line.endswith("AgentKit/") for line in status.splitlines() if line.strip()), status + out[-1500:])


# ------------------------------------------------------------------------------------------------ 4 = previous release
# Files that differ from the previous release in every project: the copy of the setup file and the state files (they
# hold the version and file hashes).
ALLOWED_PREV_DIFF = ("AgentKit/setup/ue_agentkit_setup.cmd", "AgentKit/project.json", "AgentKit/manifest.json")
# PREV_CHANGED: every change this release makes to a generated file, per file, compared with the previous release
# after version strings are made equal (see _norm_version). Each change is one hunk: the changed lines ("- " removed,
# "+ " added) with up to two unchanged lines ("  ") before and after, so the same line added in another place is a
# different hunk. A file that changes in different ways for different projects (git, Perforce, no version control;
# bridge or native editor link) lists every hunk any of them shows. Any other difference fails the check, and so does
# a hunk no project shows; the failing check names the hunks, and the whole entry to put here is printed at the end of
# the test56_local log (search for PREV_CHANGED_FOR).
# PREV_CHANGED_FOR is the release these hunks belong to. Starting a new release: set PREV_CHANGED = {},
# PREV_P4_NEW = [] and PREV_CHANGED_FOR to the new version, and add hunks only for what the new release changes.
# A file that is new or gone in this release starts with the hunk ["file: new"] or ["file: gone"].
# 6.8: two more one-line hunks say how a file is compared (prev_hunks reads them from the entry itself, so they go
# away with the entry when the next release starts):
#   ["file: moved from <path>"]  this file continues the file the previous release had at <path>: its hunks are the
#                                differences to that file (a move alone is no hunk). It is one more `p4 add`.
#   ["file: copy of <tree path>"] 7.3: a made file (the overlay's pictures) whose lines are no use to read: it must be
#                                exactly the tree's file at <tree path> (content/...), and that is checked instead of
#                                listing its lines. With ["file: new"] for a file the previous release did not have.
#   ["file: replaced"]           the path stays and the content is another file altogether: its one other hunk is
#                                every line of the new file (the old lines are not listed).
# 7.0 (first shipped as 6.10, then 6.91): against 6.91, only the 6.91 -> 7.0 words in AgentKit/tools/uak_main.py.
PREV_CHANGED_FOR = "10.3"
PREV_CHANGED = {
    "AgentKit/custom/README.md": [
        [
            "  - `notes.md` and `notes/`: agents add what they learned; you edit them freely.",
            "  - `rules/` and `skills/`: yours; an agent may draft a file there when you ask for one.",
            "- - `hooks.json`: **yours alone.** Your own rules for agents in this project: folders and files they never touch (`never_touch`) or ask about first (`ask_first`), commands they never run (`never_run`) or ask about first (`ask_before_run`). Fill it in the UE AgentKit app (pick the project, **More**, **Project rules**) or by hand; no setup run is needed, the hooks read it at every call. The switches of AgentKit's own checks are in `hooks/<name>.json` here (`\"on\": true` or `false`; a check's name is its file's name). No agent can change either: that is the one check without a switch.",
            "+ - `hooks.json`: **yours alone.** Your own rules for agents in this project: folders and files they never touch (`never_touch`) or ask about first (`ask_first`), commands they never run (`never_run`) or ask about first (`ask_before_run`). Fill it in the UE AgentKit app (pick the project, **More**, **Project rules**) or by hand; no setup run is needed, the hooks read it at every call. The app keeps its own copy of what you accepted, outside the project, and the hooks go by the stricter of the two: what you ADD by hand holds at once; what you take out or switch off by hand counts only after you accepted it (the page shows it with Accept and Undo; without the app, run `../tools/uak rules --accept` in your own terminal). `../tools/uak rules` shows what the hooks go by. The switches of AgentKit's own checks are in `hooks/<name>.json` here (`\"on\": true` or `false`; a check's name is its file's name). No agent can change either: that is the one check without a switch.",
            "  - `roles/`, `overrides/` and `adapters/`: **yours alone.** These three decide which roles may write, what the safety hooks run and which hook lines an agent gets. An AI agent does not create or change a file there, also not to get around something a rule or a hook refused: it reports the refusal to you instead. In agents with hooks, the hook asks you before an agent writes there.",
            "  - Setup names, on every run, each file here that replaces the kit's program, start file, launchers or overlay window (`overrides/runtime/`, `overrides/instructions/agentkit.*`), that makes the code reviewer or the Kit Doctor writable or changes a built-in role's tier or skills, or that stands in for one of the kit's own agents (`adapters/<id>.json` with a built-in id). A new or changed one of these must be accepted by a person: setup asks when you run it in a terminal, and a run without questions (`--yes`, or no terminal) stops and changes nothing until you run it with `--accept-overrides`. If setup names a file you did not put there, delete it and run setup again."
        ]
    ],
    "AgentKit/custom/hooks.json": [
        [
            "    \"never_run\": [],",
            "    \"ask_before_run\": [],",
            "-   \"_how\": \"Your own rules for agents in this project. Fill them in the UE AgentKit app (pick the project, More, Project rules) or here. never_touch / ask_first: a folder or file from the project folder (Content/Core), or a name with * (*.pem). never_run / ask_before_run: the words of a command (git reset --hard). Agents cannot change this file.\"",
            "+   \"_how\": \"Your own rules for agents in this project. Fill them in the UE AgentKit app (pick the project, More, Project rules) or here. never_touch / ask_first: a folder or file from the project folder (Content/Core), or a name with * (*.pem). never_run / ask_before_run: the words of a command (git reset --hard: the program first, then words it is run with). An entry you add by hand holds at once; one you take out by hand still holds until you accepted that (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/agent-hook-settings.json": [
        [
            "    \"enforces\": \"You are asked before an agent changes an agent program's own hook and permission files (for example .claude/settings.json).\",",
            "    \"keep_on\": \"An agent that can change these files can switch every other check off.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/binary-assets.json": [
        [
            "    \"enforces\": \"Agents cannot write .uasset, .umap and other binary Unreal files directly. They change assets through the editor instead.\",",
            "    \"keep_on\": \"A binary asset written as a plain file is usually a broken asset.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/build-and-saved-folders.json": [
        [
            "    \"on\": true,",
            "    \"enforces\": \"Agents cannot write in Binaries, Intermediate, DerivedDataCache or Saved. Those are made by the build and the editor.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/bulk-delete.json": [
        [
            "    \"enforces\": \"You are asked before a command that deletes files it does not name one by one (a search piped into a delete, find -delete, xargs rm).\",",
            "    \"keep_on\": \"One wrong search can delete far more than was meant.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/delete-project-files.json": [
        [
            "    \"enforces\": \"You are asked before an agent deletes or moves an asset, a map or a source file.\",",
            "    \"keep_on\": \"Without it an agent can delete your work without asking.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/engine-files.json": [
        [
            "    \"enforces\": \"Agents cannot change files of the Unreal Engine itself.\",",
            "    \"keep_on\": \"A changed engine file breaks every project that uses that engine.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/kit-files.json": [
        [
            "    \"enforces\": \"Agents cannot change AgentKit's own files: its program, the roles' tool limits, its records and the files setup generated. You are asked before an agent runs setup with changed answers.\",",
            "    \"keep_on\": \"An agent that can change these files can switch every other check off.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/mcp-servers.json": [
        [
            "    \"on\": true,",
            "    \"enforces\": \"You are asked before an agent changes which MCP servers the agents can call (the link to the editor is one of them).\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/outside-project.json": [
        [
            "    \"on\": true,",
            "    \"enforces\": \"You are asked before an agent's edit tool writes a file outside the project, and before a command writes to shell start files or system files.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/project-settings-files.json": [
        [
            "    \"on\": true,",
            "    \"enforces\": \"You are asked before an agent changes the .uproject or a .uplugin file (unless the project's autonomy is \\\"autonomous\\\"), and before it changes a Config .ini file (when autonomy is \\\"ask\\\").\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/role-limits.json": [
        [
            "    \"on\": true,",
            "    \"enforces\": \"Read-only roles (code reviewer, Kit Doctor) cannot change files, and the Housekeeper only changes notes and scratch files.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/snapshots.json": [
        [
            "    \"enforces\": \"Agents cannot change the snapshots that `uak backup` keeps. You are asked before one is deleted and before a whole task is undone.\",",
            "    \"keep_on\": \"The snapshots are the way back when a change goes wrong.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/strict-delegation.json": [
        [
            "    \"on\": true,",
            "    \"enforces\": \"In a project set up with strict delegation: only the specialist agents change project files, the Director does not. Does nothing in a project with flexible delegation.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/unreadable-changes.json": [
        [
            "    \"enforces\": \"A patch or command the hook cannot read (an encoded command, a patch from a pipe, more files than it can check) is sent back to the agent or put to you.\",",
            "    \"keep_on\": \"Without it a change nobody checked goes through.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/custom/hooks/version-control.json": [
        [
            "    \"enforces\": \"You are asked before commands that publish or throw away work: git push, reset, clean, restore and branch deletion; Perforce submit, shelve, revert, sync and delete; Plastic checkin and undo; GitHub pull requests and releases; recursive deletes.\",",
            "    \"keep_on\": \"These are the commands that are hard or impossible to undo.\",",
            "-   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \\\"on\\\" here to true or false. The rule's name is this file's name. Agents cannot change this file.\"",
            "+   \"_how\": \"Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \\\"on\\\" here to true or false; switching a check OFF by hand counts only after you accepted it (the app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The rule's name is this file's name. Agents cannot change this file.\"",
            "  }"
        ]
    ],
    "AgentKit/tools/uak_main.py": [
        [
            "  import fnmatch",
            "  import glob",
            "+ import hashlib",
            "  import json",
            "  import os"
        ],
        [
            "  ",
            "  def _doctor_rules(checks, p):",
            "-     \"\"\"10.2: the owner's say over the checks: which stock rules are switched off (AgentKit/custom/hooks/<name>.json) and",
            "-     what the owner's own lists hold (AgentKit/custom/hooks.json). A file that cannot be read is said, never passed",
            "-     over: its rule stays on, its lists are not in force.\"\"\"",
            "-     states, problems = hook_rule_states(p)",
            "-     mine, more = custom_rules(p)",
            "+     \"\"\"10.2: the owner's say over the checks: which stock rules are switched off (AgentKit/custom/hooks/<name>.json)",
            "+     and what the owner's own lists hold (AgentKit/custom/hooks.json). A file that cannot be read is said, never passed",
            "+     over. 10.3: what the HOOK goes by is said (the files and the accepted copy together), what the files say without",
            "+     the human's accept, whether any agent's hooks run at all, and entries that name nothing in the project.\"\"\"",
            "+     rules = effective_rules(p)",
            "+     states, mine = rules[\"states\"], rules[\"lists\"]",
            "      where = \"the UE AgentKit app: pick the project, More, Project rules\"",
            "-     for text in problems + more:",
            "-         _check(checks, \"project rules\", \"warn\", text, \"Put it right in %s (or by hand).\" % where)",
            "+     for text in rules[\"problems\"]:",
            "+         _check(checks, \"project rules\", \"warn\", text + (\": none of its rules is in force, and every change an agent \"",
            "+                                                          \"makes is put to you\" if rules[\"unreadable\"] and",
            "+                                                          CUSTOM_RULES_FILE in text and \"cannot be read\" in text",
            "+                                                          else \"\"),",
            "+                \"Put it right in %s (or by hand).\" % where)",
            "+     hooked = []",
            "+     wanted = cfg_get(p.config, \"hooks\") is not False",
            "+     try:",
            "+         hooked = installed_hook_hosts(p) if wanted else []",
            "+     except Exception:  # noqa: BLE001 - the lines below are still worth having",
            "+         hooked = []",
            "+     if not wanted:",
            "+         _check(checks, \"project rules\", \"warn\",",
            "+                \"NOT ENFORCED: the hooks are switched off in this project (AgentKit/project.json), so no check and \"",
            "+                \"none of your own rules is in force, whatever the switches say\",",
            "+                \"To switch the hooks on: run AgentKit setup again (in the app: More, Run setup again).\")",
            "+     elif not hooked:",
            "+         _check(checks, \"project rules\", \"warn\",",
            "+                \"NOT ENFORCED: none of this project's agent programs runs AgentKit's hooks, so no check and none of \"",
            "+                \"your own rules is in force, whatever the switches say\",",
            "+                \"The hooks exist for Claude Code, Cursor, Gemini CLI, GitHub Copilot, Antigravity, Codex, Qwen Code, \"",
            "+                \"Factory Droid and Goose: add one of them with AgentKit setup.\")",
            "      off = [r for r in HOOK_RULE_IDS if not states.get(r, True)]",
            "      keep = [r for r in off if r in HOOK_RULES_KEEP]",
            "+     count = \"%d of AgentKit's %d checks %s switched off in this project: %s\" % (",
            "+         len(off), len(HOOK_RULE_IDS), \"is\" if len(off) == 1 else \"are\", \", \".join(hook_rule_name(r) for r in off))",
            "      if keep:",
            "          _check(checks, \"project rules\", \"warn\",",
            "-                \"%d of AgentKit's %d checks are switched off in this project: %s. Of these, %s should stay on \"",
            "-                \"(agents can then break assets, lose work or switch the other checks off).\"",
            "-                % (len(off), len(HOOK_RULE_IDS), \", \".join(hook_rule_name(r) for r in off),",
            "-                   \", \".join(hook_rule_name(r) for r in keep)),",
            "+                \"%s. Of these, %s should stay on (agents can then break assets, lose work or switch the other \"",
            "+                \"checks off).\" % (count, \", \".join(hook_rule_name(r) for r in keep)),",
            "                 \"Switch them on again in %s (AgentKit/custom/%s/<name>.json).\" % (where, HOOK_RULES_DIR))",
            "      elif off:",
            "-         _check(checks, \"project rules\", \"info\",",
            "-                \"%d of AgentKit's %d checks are switched off in this project: %s.\"",
            "-                % (len(off), len(HOOK_RULE_IDS), \", \".join(hook_rule_name(r) for r in off)))",
            "+         _check(checks, \"project rules\", \"info\", count + \".\")",
            "      else:",
            "          _check(checks, \"project rules\", \"ok\", \"all %d of AgentKit's checks are on\" % len(HOOK_RULE_IDS))",
            "-     labels = ((\"never_touch\", \"never touch\"), (\"ask_first\", \"ask first\"), (\"never_run\", \"never run\"),",
            "-               (\"ask_before_run\", \"ask before running\"))",
            "-     parts = [\"%s: %s\" % (label, \", \".join(\"`%s`\" % x for x in mine[key][:12]) +",
            "+     if not states.get(\"strict-delegation\", True) and str(cfg_get(p.config, \"delegation\") or \"\").lower() == \"strict\":",
            "+         _check(checks, \"project rules\", \"info\", \"delegation is strict in project.json, but the Strict delegation \"",
            "+                                                 \"check is switched off: the hook does not hold the Director to it\")",
            "+     if rules[\"diff\"]:",
            "+         _check(checks, \"project rules\", \"warn\",",
            "+                \"the rule files were changed outside the app and you have not accepted that: %s. Until then the \"",
            "+                \"stricter of the two holds.\" % \"; \".join(rules[\"diff\"][:8]) +",
            "+                (\" (and %d more)\" % (len(rules[\"diff\"]) - 8) if len(rules[\"diff\"]) > 8 else \"\"),",
            "+                \"Look at them in %s and click Accept or Undo there. Without the app, in your own terminal: \"",
            "+                \"`AgentKit/tools/uak rules --accept`.\" % where)",
            "+     elif not rules[\"sealed\"] and (off or any(mine[k] for k in CUSTOM_RULE_LISTS)):",
            "+         _check(checks, \"project rules\", \"info\",",
            "+                \"no accepted copy of these rules is kept outside the project yet, so a change to the files by \"",
            "+                \"anything else than you is not noticed\",",
            "+                \"Open %s once (it keeps the copy), or run `AgentKit/tools/uak rules --accept` in your own \"",
            "+                \"terminal.\" % where)",
            "+     parts = [\"%s: %s\" % (CUSTOM_RULE_LABELS[key], \", \".join(\"`%s`\" % x for x in mine[key][:12]) +",
            "                           (\" and %d more\" % (len(mine[key]) - 12) if len(mine[key]) > 12 else \"\"))",
            "-              for key, label in labels if mine[key]]",
            "+              for key in CUSTOM_RULE_LISTS if mine[key]]",
            "      if parts:",
            "          _check(checks, \"your own rules\", \"ok\", \"; \".join(parts) + \" (AgentKit/custom/%s)\" % CUSTOM_RULES_FILE)"
        ],
        [
            "          _check(checks, \"your own rules\", \"info\", \"none yet (folders agents never touch, commands they never run: \"",
            "                                                   \"%s)\" % where)",
            "+     nothing = custom_entries_naming_nothing(p, mine)",
            "+     if nothing:",
            "+         _check(checks, \"your own rules\", \"warn\",",
            "+                \"nothing in the project has this name now, so this protects nothing yet (a slip in the name?): %s\"",
            "+                % \", \".join(\"`%s`\" % x for x in nothing[:10]),",
            "+                \"A path is written from the project folder (Content/Core), or as a name with * (*.pem).\")",
            "+ ",
            "+ ",
            "+ def custom_entries_naming_nothing(project, lists):",
            "+     \"\"\"The never-touch and ask-first entries without a wildcard that name no file or folder that exists now.\"\"\"",
            "+     out = []",
            "+     for key in (\"never_touch\", \"ask_first\"):",
            "+         for text in lists.get(key) or []:",
            "+             forms = custom_path_pattern(text)",
            "+             if not forms or forms[0][1]:",
            "+                 continue",
            "+             there = False",
            "+             for p, _wild, absolute, _rx1, _rx2 in forms:",
            "+                 full = p if absolute else os.path.join(project.dir, *p.split(\"/\"))",
            "+                 if os.path.lexists(full) or _exists_any_case(project.dir, p, absolute):",
            "+                     there = True",
            "+             if not there and text not in out:",
            "+                 out.append(text)",
            "+     return out",
            "+ ",
            "+ ",
            "+ def _exists_any_case(root, pattern, absolute):",
            "+     \"\"\"True when the lower-case path `pattern` (from `root`) names something on disk in any letter case (the hook",
            "+     compares without letter case; on Linux and macOS the disk does not).\"\"\"",
            "+     if absolute:",
            "+         return False",
            "+     here = root",
            "+     for part in [x for x in pattern.split(\"/\") if x]:",
            "+         try:",
            "+             match = next((n for n in os.listdir(here) if n.lower() == part), None)",
            "+         except (OSError, IOError):",
            "+             return False",
            "+         if match is None:",
            "+             return False",
            "+         here = os.path.join(here, match)",
            "+     return True",
            "+ ",
            "+ ",
            "+ def cmd_rules(ctx, a):",
            "+     \"\"\"10.3: `uak rules`: what the hook goes by in this project (the checks that are off, the owner's own lists,",
            "+     what the files say without the human's accept). `uak rules --accept` keeps the files as they are now as the",
            "+     accepted copy: the human's step, in their own terminal (the hook refuses it to an agent).\"\"\"",
            "+     p = ctx.project()",
            "+     rules = effective_rules(p)",
            "+     if a.accept:",
            "+         if not sys.stdin.isatty():",
            "+             # 10.3: an agent's shell has no terminal. The hook refuses this command to agents in every form it can",
            "+             # read; this stops the forms it cannot",
            "+             raise UakError(\"`uak rules --accept` is your own step: run it yourself in a terminal window, in the \"",
            "+                            \"project folder (it does not run from an agent, a script or a pipe). In the UE AgentKit \"",
            "+                            \"app the Project rules page does the same.\", EXIT_FAIL)",
            "+         if rules[\"unreadable\"]:",
            "+             raise UakError(\"AgentKit/custom/%s cannot be read (%s): put the file right first.\"",
            "+                            % (CUSTOM_RULES_FILE, rules[\"unreadable\"]), EXIT_FAIL)",
            "+         full = write_seal(p, rules[\"file_states\"], rules[\"file_lists\"])",
            "+         OUT.text(\"Accepted: the rule files of this project as they are now.\")",
            "+         OUT.text(\"The copy is kept in %s\" % full)",
            "+         rules = effective_rules(p)",
            "+     off = [r for r in HOOK_RULE_IDS if not rules[\"states\"].get(r, True)]",
            "+     doc = {\"off\": off, \"lists\": rules[\"lists\"], \"accepted_copy\": rules[\"sealed\"], \"not_accepted\": rules[\"diff\"],",
            "+            \"problems\": rules[\"problems\"]}",
            "+     if a.json:",
            "+         OUT.result(doc)",
            "+         return EXIT_OK",
            "+     OUT.text(\"Checks switched off: %s\" % (\", \".join(hook_rule_name(r) for r in off) or \"none (all %d are on)\"",
            "+                                          % len(HOOK_RULE_IDS)))",
            "+     for key in CUSTOM_RULE_LISTS:",
            "+         OUT.text(\"%-19s %s\" % (CUSTOM_RULE_LABELS[key].capitalize() + \":\",",
            "+                                \", \".join(\"`%s`\" % x for x in rules[\"lists\"][key]) or \"-\"))",
            "+     for text in rules[\"problems\"]:",
            "+         OUT.text(\"! \" + text)",
            "+     if rules[\"diff\"]:",
            "+         OUT.text(\"! Changed outside the app and not accepted (the stricter of the two holds):\")",
            "+         for text in rules[\"diff\"]:",
            "+             OUT.text(\"    \" + text)",
            "+         OUT.text(\"  Accept it on the Project rules page of the UE AgentKit app, or run `uak rules --accept` in \"",
            "+                  \"your own terminal.\")",
            "+     elif not rules[\"sealed\"]:",
            "+         OUT.text(\"No accepted copy is kept outside the project yet (`uak rules --accept`, or open the Project \"",
            "+                  \"rules page of the app once).\")",
            "+     return EXIT_OK",
            "  ",
            "  "
        ],
        [
            "          if looks_like_patch(text):",
            "              found += patch_targets(text, strip)",
            "+     # 10.3: where the patch is applied. `cd AgentKit/custom && patch -p1 <<...` and `patch -d DIR`, `git apply",
            "+     # --directory=DIR`, `git -C DIR apply` put the patch's names below another folder; 10.2 read them from the",
            "+     # call's own folder, so such a patch changed files the hook judged under other names",
            "+     m = _SHELL_PATCH_RX.search(command)",
            "+     prefix = \"\"",
            "+     if m:",
            "+         for cd in re.finditer(r\"(?:^|[;&|(\\n])\\s*(?:cd|chdir|pushd|Set-Location|sl)\\s+(\\\"[^\\\"\\n]+\\\"|'[^'\\n]+'|[^\\s;&|]+)\",",
            "+                               command[:m.start()], re.I):",
            "+             step = cd.group(1).strip(\"\\\"'\")",
            "+             prefix = step if os.path.isabs(step) else os.path.join(prefix, step)",
            "+         rest = command[m.start():].split(\"\\n\", 1)[0]",
            "+         d = re.search(r\"(?:\\s-d\\s*|\\s--directory[= ]|\\s-C\\s+)(\\\"[^\\\"\\n]+\\\"|'[^'\\n]+'|[^\\s;&|<]+)\", \" \" + rest)",
            "+         if d:",
            "+             step = d.group(1).strip(\"\\\"'\")",
            "+             prefix = step if os.path.isabs(step) else os.path.join(prefix, step)",
            "+     if prefix and re.search(r\"[$`%*?]\", prefix):",
            "+         return []                   # a folder the hook cannot name: the patch counts as one it cannot read",
            "      out, seen = [], set()",
            "      for path, verb in found:",
            "+         if prefix and not os.path.isabs(path):",
            "+             path = os.path.join(prefix, path).replace(os.sep, \"/\")",
            "+             if verb and verb.startswith(\"mv-from>\") and not os.path.isabs(verb[8:]):",
            "+                 verb = \"mv-from>\" + os.path.join(prefix, verb[8:]).replace(os.sep, \"/\")",
            "          if path not in seen:",
            "              seen.add(path)"
        ],
        [
            "      if sub == \"report\" and flags & {\"--show\", \"--facts\"}:",
            "          return None             # 7.8: the task's report, only read",
            "+     if sub == \"rules\" and not flags & {\"--accept\", \"--seal\"}:",
            "+         return None             # 10.3: the project's rules, only read",
            "      if sub == \"cl\" and not [x for x in more if not x.startswith(\"-\")] and not flags & {\"--new\", \"--reopen\"}:",
            "          return None"
        ],
        [
            "  ",
            "  # 10.2: the owner's own say over the checks. Each stock rule of the hook has a switch file of its own,",
            "- # AgentKit/custom/hooks/<name>.json ({\"on\": true}); the rule's name is the file's name. A missing or unreadable file means on.",
            "- # The owner's own lists are in AgentKit/custom/hooks.json. Agents change neither (a wall without a switch).",
            "+ # AgentKit/custom/hooks/<name>.json ({\"on\": true}); the rule's name is the file's name. A missing or unreadable file",
            "+ # means on. The owner's own lists are in AgentKit/custom/hooks.json. Agents change neither (a wall without a switch).",
            "+ # 10.3: the files alone are not the last word. The app (or `uak rules --accept`, in the human's own terminal) keeps",
            "+ # the ACCEPTED copy of a project's rules outside the project (SEAL_DIR in the app's folder). While both are there the",
            "+ # stricter of the two holds: a check is off only when the file AND the accepted copy say so, a list entry holds when",
            "+ # EITHER names it. So whatever changes the files without the human (an agent's command the hook could not read, a",
            "+ # project-wide replace, a branch switch) can make the rules stricter and never looser.",
            "  HOOK_RULES_DIR = \"hooks\"",
            "  HOOK_RULE_IDS = (\"binary-assets\", \"delete-project-files\", \"bulk-delete\", \"version-control\", \"engine-files\","
        ],
        [
            "  CUSTOM_RULES_FILE = \"hooks.json\"",
            "  CUSTOM_RULE_LISTS = (\"never_touch\", \"ask_first\", \"never_run\", \"ask_before_run\")",
            "- CUSTOM_RULES_MAX = 200          # entries read per list",
            "+ CUSTOM_RULE_LABELS = {\"never_touch\": \"never touch\", \"ask_first\": \"ask first\", \"never_run\": \"never run\",",
            "+                       \"ask_before_run\": \"ask before running\"}",
            "+ CUSTOM_RULES_MAX = 2000         # entries read per list (10.2 read 200 and passed over the rest without a word)",
            "+ SEAL_DIR = \"rules\"              # in the app's folder (app_home): the accepted copy of each project's rules",
            "+ SEAL_VERSION = 1",
            "+ HOLDS_BUDGET = 1.0              # seconds a delete of a folder may take to be looked through for a *.ext entry",
            "+ HOLDS_MAX = 200000              # ... and names looked at",
            "  _OFF_WORDS = frozenset((\"off\", \"no\", \"false\", \"0\"))",
            "  "
        ],
        [
            "  ",
            "  ",
            "+ def _rule_json(path):",
            "+     \"\"\"A rule file's JSON as people save it (10.3): UTF-8 with or without a mark, UTF-16 (what Windows PowerShell's",
            "+     `>` and Set-Content write), // and /* */ comments, a comma after the last entry. Raises OSError or ValueError;",
            "+     a file nested too deep to read is a ValueError too, never a crash of the hook.\"\"\"",
            "+     try:",
            "+         return loads_json_lenient(read_text(path))",
            "+     except RecursionError:",
            "+         raise ValueError(\"it is nested too deep to read\")",
            "+ ",
            "+ ",
            "  def hook_rule_states(project):",
            "-     \"\"\"({rule id: on}, [problems]) from the switch files. Off only when a readable file says so (\"on\": false);",
            "-     anything else (no file, a file that is not JSON, no \"on\") leaves the rule on.\"\"\"",
            "+     \"\"\"({rule id: on}, [problems]) from the switch FILES. Off only when a readable file says so (\"on\": false);",
            "+     anything else (no file, a file that is not JSON, no \"on\") leaves the rule on. What counts for the hook is",
            "+     effective_rules (the files and the accepted copy together).\"\"\"",
            "      states, problems = {}, []",
            "      folder = hook_rules_dir(project)"
        ],
        [
            "              continue",
            "          try:",
            "-             with open(full, encoding=\"utf-8-sig\") as f:",
            "-                 doc = json.load(f)",
            "+             doc = _rule_json(full)",
            "          except (OSError, IOError, ValueError) as exc:",
            "              problems.append(\"AgentKit/custom/%s/%s.json cannot be read (%s): the rule stays on\" % ("
        ],
        [
            "  ",
            "  ",
            "+ def _custom_lists(doc, where, problems):",
            "+     \"\"\"{list: [entries]} from a parsed hooks.json (or the accepted copy's \"lists\"). 10.3: a list's name is read",
            "+     without its letter case and with - or a blank for _ (\"Never-Touch\"), and one line of text stands for a list of",
            "+     one, so a slip in a hand-edited file drops nothing without a word.\"\"\"",
            "+     out = dict((key, []) for key in CUSTOM_RULE_LISTS)",
            "+     if not isinstance(doc, dict):",
            "+         return out",
            "+     seen = set()",
            "+     for raw, value in doc.items():",
            "+         key = str(raw).strip().lower().replace(\"-\", \"_\").replace(\" \", \"_\")",
            "+         if key not in CUSTOM_RULE_LISTS:",
            "+             if not str(raw).startswith(\"_\"):",
            "+                 problems.append('%s: \"%s\" is not a list AgentKit knows: it does nothing' % (where, str(raw)[:40]))",
            "+             continue",
            "+         if value is None:",
            "+             continue",
            "+         if isinstance(value, str):",
            "+             value = [value]",
            "+         if not isinstance(value, list):",
            "+             problems.append('%s: \"%s\" is not a list: left out' % (where, raw))",
            "+             continue",
            "+         if key in seen:",
            "+             problems.append('%s: \"%s\" is there twice: both are read' % (where, key))",
            "+         seen.add(key)",
            "+         for item in value[:CUSTOM_RULES_MAX]:",
            "+             text = item.strip() if isinstance(item, str) else \"\"",
            "+             if not text or len(text) > 300 or \"\\n\" in text:",
            "+                 problems.append('%s: an entry of \"%s\" is not a line of text: left out' % (where, key))",
            "+             elif text not in out[key]:",
            "+                 out[key].append(text)",
            "+         if len(value) > CUSTOM_RULES_MAX:",
            "+             problems.append('%s: \"%s\" has more than %d entries: the rest is NOT in force' % (",
            "+                 where, key, CUSTOM_RULES_MAX))",
            "+     return out",
            "+ ",
            "+ ",
            "  def custom_rules(project):",
            "-     \"\"\"({list name: [entries]}, [problems]) from AgentKit/custom/hooks.json: the owner's own never-touch and",
            "-     ask-first paths and never-run and ask-before-run commands. An entry is a line of text; anything else is named",
            "-     as a problem and left out.\"\"\"",
            "+     \"\"\"({list name: [entries]}, [problems], why the file cannot be read or \"\") from AgentKit/custom/hooks.json: the",
            "+     owner's own never-touch and ask-first paths and never-run and ask-before-run commands. An entry is a line of",
            "+     text; anything else is named as a problem and left out. A file that cannot be read at all gives empty lists and",
            "+     the reason: the caller must not take that for \"no rules\" (HookPolicy puts every change to the human then, unless",
            "+     the accepted copy has the lists).\"\"\"",
            "      out = dict((key, []) for key in CUSTOM_RULE_LISTS)",
            "      problems = []",
            "      full = custom_rules_path(project)",
            "+     where = \"AgentKit/custom/%s\" % CUSTOM_RULES_FILE",
            "      if not os.path.isfile(full):",
            "-         return out, problems",
            "+         return out, problems, \"\"",
            "      try:",
            "-         with open(full, encoding=\"utf-8-sig\") as f:",
            "-             doc = json.load(f)",
            "+         doc = _rule_json(full)",
            "      except (OSError, IOError, ValueError) as exc:",
            "-         return out, [\"AgentKit/custom/%s cannot be read (%s): none of its rules is in force\" % (",
            "-             CUSTOM_RULES_FILE, str(exc)[:80])]",
            "+         why = str(exc)[:80]",
            "+         return out, [\"%s cannot be read (%s)\" % (where, why)], why",
            "      if not isinstance(doc, dict):",
            "-         return out, [\"AgentKit/custom/%s is not a JSON object: none of its rules is in force\" % CUSTOM_RULES_FILE]",
            "+         return out, [\"%s is not a JSON object\" % where], \"it is not a JSON object\"",
            "+     return _custom_lists(doc, where, problems), problems, \"\"",
            "+ ",
            "+ ",
            "+ # ---- 10.3: the accepted copy of a project's rules, outside the project ----------------------------------------------",
            "+ def seal_dir():",
            "+     return os.path.join(app_home(), SEAL_DIR)",
            "+ ",
            "+ ",
            "+ def seal_path(project_dir):",
            "+     \"\"\"The accepted copy's file for a project folder (the same name src/agentkit/hookrules.py works out).\"\"\"",
            "+     full = os.path.normcase(os.path.realpath(project_dir))",
            "+     name = re.sub(r\"[^A-Za-z0-9._-]+\", \"_\", os.path.basename(full))[:40] or \"project\"",
            "+     tag = hashlib.sha256(full.encode(\"utf-8\", \"surrogateescape\")).hexdigest()[:16]",
            "+     return os.path.join(seal_dir(), \"%s-%s.json\" % (name, tag))",
            "+ ",
            "+ ",
            "+ def read_seal(project):",
            "+     \"\"\"(the accepted copy {\"off\": set of rule ids, \"lists\": {...}} or None when there is none, problem). A copy that",
            "+     is there and cannot be read counts as \"everything on, no list of its own\" and is named as a problem.\"\"\"",
            "+     full = seal_path(project.dir)",
            "+     if not os.path.isfile(full):",
            "+         return None, \"\"",
            "+     try:",
            "+         doc = _rule_json(full)",
            "+         if not isinstance(doc, dict):",
            "+             raise ValueError(\"it is not a JSON object\")",
            "+     except (OSError, IOError, ValueError) as exc:",
            "+         return {\"off\": set(), \"lists\": dict((k, []) for k in CUSTOM_RULE_LISTS)}, (",
            "+             \"the accepted copy of this project's rules (%s) cannot be read (%s): every check counts as on until \"",
            "+             \"the rules are accepted again\" % (full, str(exc)[:80]))",
            "+     off = doc.get(\"off\") if isinstance(doc.get(\"off\"), list) else []",
            "+     return {\"off\": set(str(x) for x in off if isinstance(x, str)),",
            "+             \"lists\": _custom_lists(doc.get(\"lists\") if isinstance(doc.get(\"lists\"), dict) else {}, \"\", [])}, \"\"",
            "+ ",
            "+ ",
            "+ def write_seal(project, states, lists):",
            "+     \"\"\"Keep `states` ({rule: on}) and `lists` as the accepted copy (`uak rules --accept`; the app writes the same",
            "+     file through hookrules.py).\"\"\"",
            "+     full = seal_path(project.dir)",
            "+     ensure_dir(os.path.dirname(full))",
            "+     write_json_atomic(full, {\"v\": SEAL_VERSION, \"project\": project.dir, \"t\": iso_now(),",
            "+                              \"off\": sorted(r for r in HOOK_RULE_IDS if not states.get(r, True)),",
            "+                              \"lists\": dict((k, list(lists.get(k) or [])) for k in CUSTOM_RULE_LISTS)})",
            "+     return full",
            "+ ",
            "+ ",
            "+ def effective_rules(project):",
            "+     \"\"\"What the hook goes by: {\"states\": {rule: on}, \"lists\": {...}, \"problems\": [...], \"sealed\": an accepted copy is",
            "+     there, \"diff\": [what the files say that the accepted copy does not, in words], \"ignored_off\": [rules the files",
            "+     switch off without the human's accept: they stay on], \"unreadable\": why hooks.json cannot be read (\"\" when it",
            "+     can, or when the accepted copy stands in for it)}.\"\"\"",
            "+     file_states, problems = hook_rule_states(project)",
            "+     file_lists, more, unreadable = custom_rules(project)",
            "+     problems = problems + more",
            "+     seal, seal_problem = read_seal(project)",
            "+     out = {\"states\": dict(file_states), \"lists\": file_lists, \"problems\": problems, \"sealed\": seal is not None,",
            "+            \"diff\": [], \"ignored_off\": [], \"unreadable\": unreadable, \"file_states\": file_states,",
            "+            \"file_lists\": file_lists}",
            "+     if seal is None:",
            "+         return out",
            "+     if seal_problem:",
            "+         problems.append(seal_problem)",
            "+     diff = out[\"diff\"]",
            "+     for rule in HOOK_RULE_IDS:",
            "+         file_off, seal_off = not file_states.get(rule, True), rule in seal[\"off\"]",
            "+         out[\"states\"][rule] = not (file_off and seal_off)",
            "+         if file_off and not seal_off:",
            "+             out[\"ignored_off\"].append(rule)",
            "+             diff.append(\"%s is switched off in its file but not in the accepted copy: it stays ON\" %",
            "+                         hook_rule_name(rule))",
            "+         elif seal_off and not file_off:",
            "+             diff.append(\"%s is switched on in its file (the accepted copy has it off): it is ON\" %",
            "+                         hook_rule_name(rule))",
            "+     lists = {}",
            "      for key in CUSTOM_RULE_LISTS:",
            "-         value = doc.get(key)",
            "-         if value is None:",
            "+         theirs = seal[\"lists\"].get(key) or []",
            "+         mine = [] if unreadable else file_lists[key]",
            "+         lists[key] = theirs + [x for x in mine if x not in theirs]",
            "+         if unreadable:",
            "              continue",
            "-         if not isinstance(value, list):",
            "-             problems.append('AgentKit/custom/%s: \"%s\" is not a list: left out' % (CUSTOM_RULES_FILE, key))",
            "-             continue",
            "-         for item in value[:CUSTOM_RULES_MAX]:",
            "-             text = item.strip() if isinstance(item, str) else \"\"",
            "-             if not text or len(text) > 300 or \"\\n\" in text:",
            "-                 problems.append('AgentKit/custom/%s: an entry of \"%s\" is not a line of text: left out' % (",
            "-                     CUSTOM_RULES_FILE, key))",
            "-             elif text not in out[key]:",
            "-                 out[key].append(text)",
            "-         if len(value) > CUSTOM_RULES_MAX:",
            "-             problems.append('AgentKit/custom/%s: \"%s\" has more than %d entries: the rest is left out' % (",
            "-                 CUSTOM_RULES_FILE, key, CUSTOM_RULES_MAX))",
            "-     for key in doc:",
            "-         if key not in CUSTOM_RULE_LISTS and not str(key).startswith(\"_\"):",
            "-             problems.append('AgentKit/custom/%s: \"%s\" is not a list AgentKit knows: it does nothing' % (",
            "-                 CUSTOM_RULES_FILE, str(key)[:40]))",
            "-     return out, problems",
            "+         for entry in theirs:",
            "+             if entry not in mine:",
            "+                 diff.append(\"`%s` is gone from the %s list in the file: it still HOLDS\" % (",
            "+                     entry, CUSTOM_RULE_LABELS[key]))",
            "+         for entry in mine:",
            "+             if entry not in theirs:",
            "+                 diff.append(\"`%s` is new on the %s list in the file: it holds\" % (entry, CUSTOM_RULE_LABELS[key]))",
            "+     if unreadable:",
            "+         diff.append(\"AgentKit/custom/%s cannot be read: the accepted copy's lists hold\" % CUSTOM_RULES_FILE)",
            "+         out[\"unreadable\"] = \"\"",
            "+     out[\"lists\"] = lists",
            "+     return out",
            "+ ",
            "+ ",
            "+ # ---- the owner's own paths --------------------------------------------------------------------------------------------",
            "+ def _wild_rx(pattern):",
            "+     \"\"\"A path entry with * (any letters) and ? (one letter) as a pattern. 10.3: [ and ] are letters of the name (a",
            "+     folder called [WIP]), as an owner means them; 10.2 read them as a set of letters and the entry fitted nothing.\"\"\"",
            "+     return re.compile(\"\".join(\".*\" if c == \"*\" else \".\" if c == \"?\" else re.escape(c) for c in pattern) + r\"\\Z\",",
            "+                       re.S)",
            "  ",
            "  ",
            "  def custom_path_pattern(text):",
            "-     \"\"\"An entry of never_touch / ask_first as (pattern, wild, absolute): lower case, / between the parts, no ./ at",
            "-     the start and no / at the end.\"\"\"",
            "-     p = str(text).strip().replace(\"\\\\\", \"/\").lower()",
            "+     \"\"\"An entry of never_touch / ask_first as the forms it stands for, each (pattern, wild, absolute, rx, rx below):",
            "+     lower case, / between the parts, no ./ at the start, no / or /. at the end, no doubled /. 10.3: what an owner",
            "+     types and 10.2 never matched: /Game/Core is Content/Core; an entry with a / in front (/Content/Core) is read",
            "+     both as a path from the project folder and as a path from the drive's root; ~ is the home folder.\"\"\"",
            "+     p = str(text).strip().strip(\"\\\"'\").replace(\"\\\\\", \"/\")",
            "+     if p.startswith(\"~\"):",
            "+         p = os.path.expanduser(p).replace(\"\\\\\", \"/\")",
            "+     unc = p.startswith(\"//\")",
            "+     p = re.sub(r\"/{2,}\", \"/\", p).lower()",
            "+     if unc:",
            "+         p = \"/\" + p",
            "      while p.startswith(\"./\"):",
            "          p = p[2:]",
            "-     absolute = p.startswith(\"/\") or bool(re.match(r\"[a-z]:/\", p))",
            "-     p = p.rstrip(\"/\") or p",
            "-     return p, bool(re.search(r\"[*?\\[]\", p)), absolute",
            "+     while p.endswith(\"/.\"):",
            "+         p = p[:-2]",
            "+     if re.match(r\"^[a-z]:$\", p):",
            "+         p += \"/\"",
            "+     if len(p) > 1 and not re.match(r\"^[a-z]:/$\", p):",
            "+         p = p.rstrip(\"/\") or \"/\"",
            "+     wild = bool(re.search(r\"[*?]\", p))",
            "+     forms = []",
            "+     if re.match(r\"^/game(?:/|$)\", p):",
            "+         forms.append((\"content\" + p[5:], False))",
            "+     elif re.match(r\"^[a-z]:/\", p) or unc:",
            "+         forms.append((p, True))",
            "+     elif p.startswith(\"/\"):",
            "+         forms.append((p, True))",
            "+         if p.strip(\"/\"):",
            "+             forms.append((p.strip(\"/\"), False))",
            "+     else:",
            "+         forms.append((p, False))",
            "+     return [(q, wild, absolute, _wild_rx(q) if wild else None, _wild_rx(q + \"/*\") if wild else None)",
            "+             for q, absolute in forms if q]",
            "  ",
            "  "
        ],
        [
            "      \"\"\"True when the path (rel: from the project folder, full: absolute; both lower case with /) is what the entry",
            "      names: the file or folder itself, anything inside the folder, or a name the wildcard fits.\"\"\"",
            "-     p, wild, absolute = pattern",
            "+     p, wild, absolute, rx, below = pattern",
            "      path = full if absolute else rel",
            "      if not wild:",
            "-         return path == p or path.startswith(p + \"/\")",
            "+         return path == p or path == p.rstrip(\"/\") or path.startswith(p if p.endswith(\"/\") else p + \"/\")",
            "      if \"/\" not in p:",
            "-         return any(fnmatch.fnmatchcase(part, p) for part in path.split(\"/\"))",
            "-     return fnmatch.fnmatchcase(path, p) or fnmatch.fnmatchcase(path, p + \"/*\")",
            "+         return any(rx.match(part) for part in path.split(\"/\"))",
            "+     return bool(rx.match(path) or below.match(path))",
            "  ",
            "  ",
            "  def custom_path_holds(pattern, rel, full, disk):",
            "-     \"\"\"True when the folder (rel / full as in custom_path_fits; disk: its real path) holds something the entry names:",
            "-     deleting or moving the folder takes that along. A wildcard without a folder (*.pem) is looked for on disk, up to",
            "-     a few thousand files.\"\"\"",
            "-     p, wild, absolute = pattern",
            "+     \"\"\"Whether the folder (rel / full as in custom_path_fits; disk: its real path) holds something the entry names",
            "+     (deleting or moving the folder takes that along): True, False, or None when the hook could not look through all",
            "+     of it in time. A wildcard without a folder (*.pem) is looked for on disk. 10.3: 10.2 stopped at 4000 names and",
            "+     then said \"it holds one\", so no large folder could be deleted any more (rm -rf Intermediate) and the reason was",
            "+     false; now the whole folder is read, and past HOLDS_BUDGET the answer is \"not known\" (a question, not a refusal).\"\"\"",
            "+     p, wild, absolute, rx, _below = pattern",
            "      path = full if absolute else rel",
            "      if not wild or \"/\" in p:",
            "-         stem = re.split(r\"[*?\\[]\", p)[0] if wild else p",
            "-         return stem.startswith(path + \"/\") or (path in (\"\", \".\") and not absolute)",
            "-     seen = 0",
            "+         stem = re.split(r\"[*?]\", p)[0] if wild else p",
            "+         return stem.startswith(path.rstrip(\"/\") + \"/\") or (path in (\"\", \".\") and not absolute)",
            "+     seen, until = 0, time.time() + HOLDS_BUDGET",
            "      try:",
            "          for _root, dirs, files in os.walk(disk):",
            "              for name in dirs + files:",
            "-                 seen += 1",
            "-                 if fnmatch.fnmatchcase(name.lower(), p):",
            "+                 if rx.match(name.lower()):",
            "                      return True",
            "-             if seen > 4000:",
            "-                 return True         # more than is looked at one by one: counted as a hit, never as silence",
            "+             seen += len(dirs) + len(files)",
            "+             if seen > HOLDS_MAX or time.time() > until:",
            "+                 return None",
            "      except (OSError, IOError, ValueError):",
            "-         pass",
            "+         return None",
            "      return False",
            "  ",
            "  ",
            "- def custom_command_rx(text):",
            "-     \"\"\"An entry of never_run / ask_before_run as a pattern: its words, in this order and next to each other,",
            "-     anywhere in the command; * in a word stands for any letters. No letter case. `git push` fits `git push origin`,",
            "-     `git.exe push` and `\"git\" push`, not `git pushall` and not `mygit push`.\"\"\"",
            "-     words = str(text).split()",
            "+ # ---- the owner's own commands -----------------------------------------------------------------------------------------",
            "+ def custom_command_entry(text):",
            "+     \"\"\"An entry of never_run / ask_before_run, read as a command: its first word is the PROGRAM, the others are",
            "+     words the command must have. 10.3: 10.2 looked for the entry's words anywhere in the line's text, so `rm` also",
            "+     refused `cat rm.txt`, and `git reset --hard` a commit message that names it; and it wanted the words next to",
            "+     each other, so `git -C . reset --hard` passed. Now a command fits when the program it runs is the entry's first",
            "+     word and it has the entry's other words: plain words in the entry's order (other words may stand between),",
            "+     options anywhere (--hard; the letters of -rf also as -fr, -r -f or -rfv). * in a word stands for any letters;",
            "+     a word that is only * stands for anything, also nothing.\"\"\"",
            "+     words = [w.strip(\"\\\"'\") for w in str(text).split()]",
            "+     words = [w for w in words if w]",
            "      if not words:",
            "          return None",
            "+     entry = {\"text\": \" \".join(str(text).split()), \"program\": _program_name(words[0]), \"plain\": [], \"long\": [],",
            "+              \"short\": set(), \"rx\": None}",
            "+     for w in words[1:]:",
            "+         low = w.lower()",
            "+         if low == \"*\":",
            "+             continue",
            "+         if re.match(r\"^-[a-z]{1,3}$\", low):",
            "+             entry[\"short\"].update(low[1:])",
            "+         elif low.startswith(\"-\") or (low.startswith(\"/\") and len(low) <= 3):",
            "+             entry[\"long\"].append(low)",
            "+         else:",
            "+             entry[\"plain\"].append(_wild_rx(low))",
            "+     # the 10.2 way, kept for a line the hook cannot split into commands",
            "      parts = []",
            "      for i, word in enumerate(words):"
        ],
        [
            "          parts.append(\"[\\\"']?\" + body + (r\"(?:\\.(?:exe|cmd|bat|sh|py))?\" if i == 0 else \"\") + \"[\\\"']?\")",
            "      try:",
            "-         return re.compile(r\"(?<![\\w-])\" + r\"\\s+\".join(parts) + r\"(?![\\w-])\", re.I)",
            "+         entry[\"rx\"] = re.compile(r\"(?<![\\w./\\\\-])\" + r\"\\s+\".join(parts) + r\"(?![\\w.-])\", re.I)",
            "+         entry[\"program_rx\"] = _wild_rx(entry[\"program\"])",
            "      except re.error:",
            "          return None",
            "+     return entry",
            "+ ",
            "+ ",
            "+ def custom_command_fits(entry, words):",
            "+     \"\"\"True when the command `words` (the program first, quotes removed, what stands before a command left out) is",
            "+     what the entry names.\"\"\"",
            "+     if not words or not entry[\"program_rx\"].match(_program_name(words[0])):",
            "+         return False",
            "+     args = [w.lower() for w in words[1:]]",
            "+     at = 0",
            "+     for rx in entry[\"plain\"]:",
            "+         while at < len(args) and not rx.match(args[at]):",
            "+             at += 1",
            "+         if at >= len(args):",
            "+             return False",
            "+         at += 1",
            "+     for flag in entry[\"long\"]:",
            "+         if not any(a == flag or a.startswith(flag + \"=\") or a.startswith(flag + \":\") for a in args):",
            "+             return False",
            "+     if entry[\"short\"]:",
            "+         have = set()",
            "+         for a in args:",
            "+             if re.match(r\"^-[a-z]+$\", a):",
            "+                 have.update(a[1:])",
            "+         if not entry[\"short\"] <= have:",
            "+             return False",
            "+     return True",
            "+ ",
            "+ ",
            "+ def commands_run(words):",
            "+     \"\"\"The commands inside one command's words: the command itself, and what find runs for each file (-exec, -ok).\"\"\"",
            "+     out = [words]",
            "+     for i, w in enumerate(words[:-1]):",
            "+         if w in (\"-exec\", \"-execdir\", \"-ok\", \"-okdir\"):",
            "+             out.append(_command_words(words[i + 1:]))",
            "+     return out",
            "+ ",
            "+ ",
            "+ # programs whose output is a list of NAMES (what a pipe then hands to xargs, a loop or ForEach-Object)",
            "+ _NAME_LISTERS = frozenset((\"find\", \"ls\", \"dir\", \"get-childitem\", \"gci\", \"echo\", \"printf\", \"write-output\", \"fd\",",
            "+                            \"locate\", \"tree\", \"where\", \"git\", \"rg\", \"grep\", \"egrep\", \"fgrep\", \"findstr\", \"p4\",",
            "+                            \"select-string\", \"sls\", \"resolve-path\", \"get-item\", \"gi\", \"realpath\", \"readlink\",",
            "+                            \"basename\", \"dirname\"))",
            "+ # programs that make a second name for a file or folder: a link to a protected place is a second door into it",
            "+ _LINK_MAKERS = frozenset((\"ln\", \"mklink\", \"junction\", \"fsutil\", \"new-item\", \"ni\", \"link\"))",
            "+ _INDEX_ONLY_GIT = frozenset((\"add\", \"commit\", \"stage\"))        # they record what is on disk and change no file",
            "+ # programs that run the script named by their first plain word (that word is what RUNS, not a file worked on)",
            "+ _SCRIPT_RUNNERS = frozenset((\"sh\", \"bash\", \"zsh\", \"dash\", \"ksh\", \"python\", \"python3\", \"py\", \"pythonw\", \"pwsh\",",
            "+                              \"powershell\", \"cmd\", \"node\", \"call\", \"start\", \"source\", \".\", \"start-process\", \"saps\",",
            "+                              \"invoke-command\", \"icm\", \"watch\", \"time\", \"nice\", \"nohup\", \"env\", \"command\", \"exec\",",
            "+                              \"wsl\", \"npx\", \"uv\", \"poetry\", \"flock\", \"strace\", \"ionice\", \"chronic\", \"caffeinate\"))",
            "+ _PERMISSION_PROGRAMS = (\"chmod\", \"chown\", \"chgrp\", \"attrib\", \"icacls\", \"cacls\")",
            "+ _ASSIGN_SEGMENT_RX = _rx(r\"^\\s*(?:(?:export|set|local|declare|readonly|typeset|setx)\\s+)?\\$?(?:env:)?[A-Za-z_]\\w*\\s*=\")",
            "+ # programs the read-only list does not know (its answer is \"ask\") that are known to CHANGE the files they name",
            "+ _CHANGERS = frozenset((\"unzip\", \"gunzip\", \"bunzip2\", \"unxz\", \"gzip\", \"bzip2\", \"xz\", \"zstd\", \"chmod\", \"chown\", \"chgrp\",",
            "+                        \"attrib\", \"icacls\", \"cacls\", \"takeown\", \"shred\", \"truncate\", \"dd\", \"patch\", \"rsync\", \"robocopy\",",
            "+                        \"xcopy\", \"ln\", \"mklink\", \"install\", \"perl\", \"ruby\", \"expand-archive\", \"set-acl\",",
            "+                        \"set-itemproperty\", \"clear-content\", \"rename-item\", \"ren\", \"rename\"))",
            "+ _ARCHIVE_PACKERS = frozenset((\"zip\", \"7z\", \"7za\", \"compress-archive\"))     # they read what they name",
            "+ _RULES_TEXT_RX = _rx(r\"custom[\\\\/]+hooks(?![\\w-])\", re.I)",
            "+ _RULES_ACCEPT_RX = _rx(_BIN + r\"(?:uak(?:_main|_start)?|agentkit)(?:\\.cmd|\\.py)?[\\\"']?(?:\\s+-\\S+){0,16}\\s+rules\\b[^;&|]{0,1000}?\\s\"",
            "+                               r\"--(?:accept|seal)\\b\", re.I)",
            "+ _CODE_STRING_RX = _rx(r\"[rRbBuU]{0,2}(?:'([^'\\n]{1,400})'|\\\"([^\\\"\\n]{1,400})\\\")\")",
            "+ _CONTENT_PATH_RX = _rx(r\"(?<![\\w.:/-])/([A-Za-z][A-Za-z0-9_]{0,63})((?:/[A-Za-z0-9_\\-. ]{1,128})*)\")",
            "+ _ENGINE_MOUNTS = frozenset((\"engine\", \"script\", \"temp\", \"memory\", \"extra\", \"config\", \"enginedata\", \"niagara\",",
            "+                             \"paper2d\", \"usr\", \"bin\", \"tmp\", \"etc\", \"home\", \"var\", \"opt\", \"dev\", \"proc\", \"mnt\"))",
            "+ _GOING_WORDS_RX = _rx(r\"delet|remov|renam|move|destroy|unlink|rmtree|rmdir|obliterat|purge|wipe\", re.I)",
            "+ # options whose value is a pattern for what to leave out or to look for, not a place the command works on",
            "+ # (grep --exclude-dir=AgentKit, Get-ChildItem -Exclude AgentKit, find -not -path './AgentKit/*', rg -g '!AgentKit/**')",
            "+ _PATTERN_OPTION_RX = _rx(r\"^--?(?:exclude|include|ignore|glob|filter|name|iname|path|ipath|wholename|iwholename|\"",
            "+                          r\"regex|iregex|not|prune|g|x|pattern|regexp)(?:-[a-z-]+)?$\", re.I)",
            "+ _EXCLUDE_OPTION_RX = _rx(r\"^--?(?:exclude|ignore|not|prune|x)(?:-[a-z-]+)?$\", re.I)",
            "+ _SCRIPT_WORD_RX = _rx(r\"[\\\\/]|\\.(?:py|pyw|sh|bash|cmd|bat|ps1|js|mjs|cjs|rb|pl)$\", re.I)",
            "  ",
            "  "
        ],
        [
            "          self._own_dirs = ()         # the calling agent's own data folders (own_data_dirs), set per call in decide()",
            "          self._whole = self._kit_all = None",
            "-         # 10.2: the owner's switches (one per stock rule) and the owner's own lists",
            "-         self.switches = hook_rule_states(project)[0]",
            "-         mine = custom_rules(project)[0]",
            "-         self.never_touch = [(t, custom_path_pattern(t)) for t in mine[\"never_touch\"]]",
            "-         self.ask_first = [(t, custom_path_pattern(t)) for t in mine[\"ask_first\"]]",
            "-         self.never_run = [(t, rx) for t, rx in ((t, custom_command_rx(t)) for t in mine[\"never_run\"]) if rx]",
            "-         self.ask_before_run = [(t, rx) for t, rx in ((t, custom_command_rx(t)) for t in mine[\"ask_before_run\"]) if rx]",
            "+         # 10.2: the owner's switches (one per stock rule) and the owner's own lists. 10.3: as effective_rules gives",
            "+         # them (the files and the accepted copy together, the stricter of the two)",
            "+         self.rules = effective_rules(project)",
            "+         self.switches = self.rules[\"states\"]",
            "+         mine = self.rules[\"lists\"]",
            "+         self.never_touch = [(t, f) for t in mine[\"never_touch\"] for f in custom_path_pattern(t)]",
            "+         self.ask_first = [(t, f) for t in mine[\"ask_first\"] for f in custom_path_pattern(t)]",
            "+         self.never_run = [e for e in (custom_command_entry(t) for t in mine[\"never_run\"]) if e]",
            "+         self.ask_before_run = [e for e in (custom_command_entry(t) for t in mine[\"ask_before_run\"]) if e]",
            "+         self._glob_budget = [24, time.time() + 0.4]     # wildcards looked up on disk per call, and until when",
            "+         self.rules_dir = os.path.normcase(os.path.realpath(hook_rules_dir(project)))",
            "+         self.rules_file = os.path.normcase(os.path.realpath(custom_rules_path(project)))",
            "+         try:",
            "+             self.app_dir = os.path.normcase(os.path.realpath(app_home()))",
            "+         except (OSError, ValueError):",
            "+             self.app_dir = \"\"",
            "          if not self.on(\"strict-delegation\"):",
            "              self.delegation = \"flexible\"",
            "  ",
            "      def on(self, rule):",
            "-         \"\"\"True unless the owner switched this stock rule off (AgentKit/custom/hooks/<rule>.json).\"\"\"",
            "+         \"\"\"True unless the owner switched this stock rule off (AgentKit/custom/hooks/<rule>.json, and accepted).\"\"\"",
            "          return self.switches.get(rule, True)",
            "  ",
            "      # -- 10.2: the owner's own rules ---------------------------------------------------------------------------------",
            "+     def is_rules_path(self, full):",
            "+         \"\"\"True for the files the wall stands round: a switch file (or the folder of them), the owner's lists, and",
            "+         the app's own folder, where the accepted copy of the rules is kept.\"\"\"",
            "+         norm = os.path.normcase(os.path.normpath(full))",
            "+         return norm == self.rules_file or self._under(norm, self.rules_dir) or \\",
            "+             bool(self.app_dir and self._under(norm, self.app_dir))",
            "+ ",
            "+     def hooks_stand_on(self, full):",
            "+         \"\"\"\"\" or what `full` is, for the files the hooks themselves stand on: AgentKit's own program (every hook",
            "+         runs from AgentKit/tools/), the Python it starts with, and the agent programs' hook settings. 10.3: an",
            "+         edit tool or a command the hook can read never got at them; one line it could NOT read did (`python -c",
            "+         \"open('AgentKit/tools/uak_main.py', 'w')\"` leaves a hook that checks nothing), and that makes every other",
            "+         wall worth nothing. Each under the switch of its stock rule (Kit files, Agent hook settings).\"\"\"",
            "+         inside = self._under(full, self.project_dir)",
            "+         if inside and self.on(\"kit-files\"):",
            "+             parts = [x.lower() for x in self.rel(full).split(\"/\")]",
            "+             if parts[:2] == [\"agentkit\", \"tools\"]:",
            "+                 return \"part of AgentKit's own program, which every hook runs from\"",
            "+             if parts[:2] == [\"agentkit\", \".local\"] and len(parts) == 3 and (",
            "+                     parts[2] == \"python.txt\" or parts[2].startswith(KIT_CODE_PREFIX)):",
            "+                 return \"what AgentKit's hooks start with\"",
            "+         if self.on(\"agent-hook-settings\"):",
            "+             hook_files = [x.lower() for x in HOOK_CONFIG_FILES]",
            "+             ws_rel = self.rel_ws(full)",
            "+             if (ws_rel is not None and ws_rel.lower() in hook_files) or (inside and self.rel(full).lower()",
            "+                                                                          in hook_files):",
            "+                 return \"an agent program's hook and permission settings, written by AgentKit setup\"",
            "+             if not inside and not self._under(full, self.workspace):",
            "+                 guarded = outside_guarded(full)",
            "+                 if guarded and \"agent program\" in guarded:",
            "+                     return guarded",
            "+         return \"\"",
            "+ ",
            "      def rules_guard(self, full, lower_parts, inside, changing_folder, shell):",
            "          \"\"\"The one wall without a switch: the switch files and the owner's own rules are the human's. (decision,",
            "          reason) or None. changing_folder: the target is deleted or moved.\"\"\"",
            "+         if self.app_dir and self._under(os.path.normcase(os.path.normpath(full)), self.app_dir):",
            "+             return \"deny\", (\"%s is in the UE AgentKit app's own folder, where the app keeps its settings and the \"",
            "+                             \"copy of each project's rules that the human accepted: agents never change it.\" %",
            "+                             full.replace(os.sep, \"/\"))",
            "          if not inside:",
            "              return None"
        ],
        [
            "                              \"changes it on the Project rules page of the UE AgentKit app.\" % self.rel(full))",
            "          if rel in (\"agentkit\", \"agentkit/custom\") and changing_folder:",
            "-             return \"deny\", (\"%s holds the project's rules for agents (AgentKit/custom/hooks/, AgentKit/custom/%s): agents \"",
            "-                             \"do not delete or move it.\" % (self.rel(full), CUSTOM_RULES_FILE))",
            "+             return \"deny\", (\"%s holds the project's rules for agents (AgentKit/custom/hooks/, AgentKit/custom/%s): \"",
            "+                             \"agents do not delete or move it.\" % (self.rel(full), CUSTOM_RULES_FILE))",
            "          if rel in (\"agentkit\", \"agentkit/custom\") and shell:",
            "              return \"ask\", (\"%s as a whole is the target of this command, and it holds the project's rules for \"",
            "-                            \"agents (AgentKit/custom/hooks/, AgentKit/custom/%s): that needs the human's yes. To add a \"",
            "-                            \"note, a rule or a skill, name the file.\" % (self.rel(full), CUSTOM_RULES_FILE))",
            "+                            \"agents (AgentKit/custom/hooks/, AgentKit/custom/%s): that needs the human's yes. To add \"",
            "+                            \"a note, a rule or a skill, name the file.\" % (self.rel(full), CUSTOM_RULES_FILE))",
            "          return None",
            "+ ",
            "+     _LIST_WORDS = (",
            "+         (\"deny\", \"never-touch\", \"agents do not change, delete or move it\"),",
            "+         (\"ask\", \"ask-first\", \"a change there needs the human's yes\"))",
            "  ",
            "      def custom_path(self, full, changing_folder=False):",
            "          \"\"\"(decision, reason) from the owner's own lists for a write to, or a delete or move of, `full`; or None.\"\"\"",
            "+         hit = self.custom_hit(full, changing_folder)",
            "+         if not hit:",
            "+             return None",
            "+         decision, text, how = hit",
            "+         name, words = [(n, w) for d, n, w in self._LIST_WORDS if d == decision][0]",
            "+         shown = self.rel(full)",
            "+         if how == \"unknown\":",
            "+             return \"ask\", (\"%s is a folder with more files than AgentKit's hook can look through in time, so it \"",
            "+                            \"cannot tell whether it holds what this project's %s list names (`%s`): the human \"",
            "+                            \"decides whether it is deleted or moved. The human set this list on the Project rules \"",
            "+                            \"page of the UE AgentKit app (AgentKit/custom/%s).\" % (shown, name, text,",
            "+                                                                                   CUSTOM_RULES_FILE))",
            "+         return decision, (\"%s %s this project's %s list (`%s`): %s. The human set this on the Project rules page \"",
            "+                           \"of the UE AgentKit app (AgentKit/custom/%s).\" % (",
            "+                               shown, \"is on\" if how == \"fits\" else \"holds what is on\", name, text, words,",
            "+                               CUSTOM_RULES_FILE))",
            "+ ",
            "+     def custom_hit(self, full, changing_folder=False):",
            "+         \"\"\"(decision, the entry as written, \"fits\" | \"holds\" | \"unknown\") for `full`, or None. The strongest first:",
            "+         a never-touch entry before an ask-first one; \"unknown\" (a folder too large to look through) only when",
            "+         nothing else fits.\"\"\"",
            "          if not self.never_touch and not self.ask_first:",
            "              return None"
        ],
        [
            "          inside = self._under(full, self.project_dir)",
            "          rel = self.rel(full).lower() if inside else \"\\0\"",
            "-         for entries, decision, words in (",
            "-                 (self.never_touch, \"deny\", \"is on this project's never-touch list (`%s`): agents do not change, \"",
            "-                                            \"delete or move it. The human set this on the Project rules page of \"",
            "-                                            \"the UE AgentKit app (AgentKit/custom/%s).\"),",
            "-                 (self.ask_first, \"ask\", \"is on this project's ask-first list (`%s`): a change there needs the \"",
            "-                                         \"human's yes. The human set this on the Project rules page of the UE \"",
            "-                                         \"AgentKit app (AgentKit/custom/%s).\")):",
            "+         unknown = None",
            "+         for entries, decision in ((self.never_touch, \"deny\"), (self.ask_first, \"ask\")):",
            "              for text, pattern in entries:",
            "                  if custom_path_fits(pattern, rel, low):",
            "-                     return decision, (\"%s \" % self.rel(full)) + words % (text, CUSTOM_RULES_FILE)",
            "-                 if changing_folder and os.path.isdir(full) and custom_path_holds(pattern, rel, low, full):",
            "-                     return decision, (\"%s holds what \" % self.rel(full)) + words % (text, CUSTOM_RULES_FILE)",
            "-         return None",
            "+                     return decision, text, \"fits\"",
            "+             if not changing_folder or not os.path.isdir(full):",
            "+                 continue",
            "+             for text, pattern in entries:",
            "+                 holds = custom_path_holds(pattern, rel, low, full)",
            "+                 if holds:",
            "+                     return decision, text, \"holds\"",
            "+                 if holds is None and unknown is None:",
            "+                     unknown = (decision, text, \"unknown\")",
            "+         return unknown",
            "+ ",
            "+     def owner_says(self, path, cwd, going=False):",
            "+         \"\"\"(decision, reason) of the wall and the owner's lists for one path (no stock rule), or None.\"\"\"",
            "+         full = self._abs(path, cwd)",
            "+         inside = self._under(full, self.project_dir)",
            "+         guard = self.rules_guard(full, [x.lower() for x in self.rel(full).split(\"/\")], inside, going, False)",
            "+         if guard:",
            "+             return guard",
            "+         return self.custom_path(full, going)",
            "  ",
            "      def custom_command(self, call):",
            "-         \"\"\"(decision, reason) from the owner's never-run and ask-before-run lists for a shell call; or None.\"\"\"",
            "-         if call.kind != \"shell\" or not call.command or not (self.never_run or self.ask_before_run):",
            "+         \"\"\"(decision, reason) from the owner's never-run and ask-before-run lists for a shell call; or None. Also:",
            "+         agents never accept the rules themselves (`uak rules --accept` is the human's, in their own terminal).\"\"\"",
            "+         if call.kind != \"shell\" or not call.command:",
            "              return None",
            "          texts = [call.command] + nested_commands(call.command)"
        ],
        [
            "          if glued != call.command:",
            "              texts += [glued] + nested_commands(glued)",
            "-         for text, rx in self.never_run:",
            "-             if any(rx.search(t) for t in texts):",
            "-                 return \"deny\", (\"This command runs `%s`, which is on this project's never-run list: agents do not \"",
            "-                                 \"run it. The human set this on the Project rules page of the UE AgentKit app \"",
            "-                                 \"(AgentKit/custom/%s). Say what you wanted to do and let the human run it.\"",
            "-                                 % (text, CUSTOM_RULES_FILE))",
            "-         for text, rx in self.ask_before_run:",
            "-             if any(rx.search(t) for t in texts):",
            "-                 return \"ask\", (\"This command runs `%s`, which is on this project's ask-before-running list: it \"",
            "-                                \"needs the human's yes first. The human set this on the Project rules page of the \"",
            "-                                \"UE AgentKit app (AgentKit/custom/%s).\" % (text, CUSTOM_RULES_FILE))",
            "+         if any(_RULES_ACCEPT_RX.search(t) for t in texts):",
            "+             return \"deny\", (\"This command accepts the project's rules for agents as they are in the files now \"",
            "+                             \"(`uak rules --accept`). That is the human's step, in their own terminal or on the \"",
            "+                             \"Project rules page of the UE AgentKit app: agents never do it.\")",
            "+         if not (self.never_run or self.ask_before_run):",
            "+             return None",
            "+         powershell = call.tool.lower() == \"powershell\"",
            "+         commands = []",
            "+         try:",
            "+             for t in texts:",
            "+                 for words in line_commands(t, powershell):",
            "+                     commands.extend(commands_run(words))",
            "+         except (ValueError, IndexError, RecursionError):",
            "+             commands = []",
            "+         for entries, decision in ((self.never_run, \"deny\"), (self.ask_before_run, \"ask\")):",
            "+             for entry in entries:",
            "+                 if any(custom_command_fits(entry, words) for words in commands) or \\",
            "+                         (not commands and any(entry[\"rx\"].search(t) for t in texts)):",
            "+                     if decision == \"deny\":",
            "+                         return \"deny\", (\"This command runs `%s`, which is on this project's never-run list: agents \"",
            "+                                         \"do not run it. The human set this on the Project rules page of the UE \"",
            "+                                         \"AgentKit app (AgentKit/custom/%s). Say what you wanted to do and let the \"",
            "+                                         \"human run it.\" % (entry[\"text\"], CUSTOM_RULES_FILE))",
            "+                     return \"ask\", (\"This command runs `%s`, which is on this project's ask-before-running list: \"",
            "+                                    \"it needs the human's yes first. The human set this on the Project rules page \"",
            "+                                    \"of the UE AgentKit app (AgentKit/custom/%s).\" % (entry[\"text\"],",
            "+                                                                                     CUSTOM_RULES_FILE))",
            "          return None",
            "+ ",
            "+     # -- 10.3: what a call NAMES, where the hook's own reading of a command finds no write ------------------------------",
            "+     def _named_paths(self, segment, words, quoted, cwd):",
            "+         \"\"\"The protected places one command names (absolute paths; a switch file, the owner's lists, the app's",
            "+         folder, AgentKit/ or AgentKit/custom/ as a whole, a never-touch or ask-first path): its words, the value of",
            "+         an option (of=FILE, --out=FILE), what a wildcard names on disk, and the texts in quotes inside a word of",
            "+         code (python -c \"open('FILE', 'w')\").\"\"\"",
            "+         found, seen = [], set()",
            "+         cands = []",
            "+         before = \"\"",
            "+         # the words that are what RUNS (the program; the script a shell or an interpreter is given; what find",
            "+         # -exec runs): `AgentKit/tools/uak backup FILE` and `python3 AgentKit/tools/uak.py ...` run the kit, they do",
            "+         # not work on it",
            "+         cmd = _command_words(words)",
            "+         offset = len(words) - len(cmd)",
            "+         runs = set([offset])",
            "+         if cmd and _plain_verb(cmd[0]) in _SCRIPT_RUNNERS:",
            "+             for i, w in enumerate(cmd[1:], 1):",
            "+                 # the script: the first word that is no option and looks like a file's name (no code text, no value",
            "+                 # of an option such as `-X utf8`)",
            "+                 if not w.startswith(\"-\") and not re.match(r\"^/[A-Za-z?]{1,2}$\", w) and \\",
            "+                         not re.search(r\"[\\s()'\\\"=;]\", w) and _SCRIPT_WORD_RX.search(w):",
            "+                     runs.add(offset + i)",
            "+                     break",
            "+         for i, w in enumerate(words[:-1]):",
            "+             if w in (\"-exec\", \"-execdir\", \"-ok\", \"-okdir\"):",
            "+                 runs.add(i + 1)",
            "+         before2 = \"\"",
            "+         for index, (word, was_quoted) in enumerate(zip(words, list(quoted) + [False] * len(words))):",
            "+             two_back, option = before2, before",
            "+             before2, before = before, word",
            "+             if not word or len(word) > 1024:",
            "+                 continue",
            "+             inline = \"=\" in word and _PATTERN_OPTION_RX.match(word.split(\"=\", 1)[0])",
            "+             if _PATTERN_OPTION_RX.match(option) or inline:",
            "+                 # a pattern: what to look for or to leave out, no place the command works on. One that leaves out",
            "+                 # (--exclude-dir=AgentKit, -not -path X, -g '!X') names nothing; one that picks (find -path",
            "+                 # './AgentKit/tools/*') counts for the wall and for what the hooks stand on, not for a folder as a",
            "+                 # whole or the owner's lists",
            "+                 value = word.split(\"=\", 1)[1] if inline else word",
            "+                 left_out = _EXCLUDE_OPTION_RX.match(word.split(\"=\", 1)[0] if inline else option) or \\",
            "+                     value.startswith(\"!\") or (not inline and two_back in (\"-not\", \"!\"))",
            "+                 if not left_out and \"\\n\" not in value:",
            "+                     cands.append((value, \"pattern\"))",
            "+                 continue",
            "+             if \"\\n\" not in word:",
            "+                 cands.append((word, \"run\" if index in runs else \"word\"))",
            "+                 if \"=\" in word:",
            "+                     cands.append((word.split(\"=\", 1)[1], \"word\"))",
            "+                 if \":\" in word[2:] and word.startswith((\"-\", \"/\")):",
            "+                     cands.append((word.split(\":\", 1)[1], \"word\"))",
            "+             if was_quoted and re.search(r\"['\\\"(]\", word) and index not in runs:",
            "+                 for m in _CODE_STRING_RX.finditer(word[:20000]):",
            "+                     cands.append((m.group(1) or m.group(2), \"code\"))",
            "+         if _RULES_TEXT_RX.search(segment) and self.project_dir:",
            "+             cands.append((self.rules_dir, \"word\"))",
            "+         for cand, kind in cands[:300]:",
            "+             cand = cand.strip().strip(\"\\\"'\")",
            "+             if not cand or cand.startswith(\"-\") or \"://\" in cand or len(cand) > 1024:",
            "+                 continue",
            "+             forms = [cand] + ([cand.replace(\"\\\\\", \"/\")] if os.sep == \"/\" and \"\\\\\" in cand else [])",
            "+             for form in forms:",
            "+                 names = [form]",
            "+                 if re.search(r\"[*?\\[]\", form):",
            "+                     stem = re.split(r\"[*?\\[]\", form)[0]",
            "+                     names = [os.path.dirname(stem) or stem]",
            "+                     # what the wildcard names on disk, within a budget for the whole call (a line of 200 wildcards",
            "+                     # over a folder of 30,000 files must not cost the hook its seconds); the folder in front of the",
            "+                     # wildcard is looked at in any case",
            "+                     budget = self._glob_budget",
            "+                     if budget[0] > 0 and time.time() < budget[1]:",
            "+                         budget[0] -= 1",
            "+                         try:",
            "+                             base = form if os.path.isabs(form) else os.path.join(cwd, form)",
            "+                             for n, hit in enumerate(glob.iglob(base)):",
            "+                                 names.append(hit)",
            "+                                 if n >= 200 or time.time() > budget[1]:",
            "+                                     break",
            "+                         except (OSError, ValueError, re.error):",
            "+                             pass",
            "+                 for name in names:",
            "+                     try:",
            "+                         full = self._abs(_expand_home(name), cwd)",
            "+                     except (ValueError, OSError):",
            "+                         continue",
            "+                     if full in seen:",
            "+                         continue",
            "+                     seen.add(full)",
            "+                     if self.is_rules_path(full):",
            "+                         found.append(full)",
            "+                     elif kind != \"pattern\" and (self.custom_hit(full) or os.path.normcase(full) in (",
            "+                             os.path.normcase(os.path.realpath(self.p.agentkit_dir)),",
            "+                             os.path.normcase(os.path.realpath(os.path.join(self.p.agentkit_dir, \"custom\"))))):",
            "+                         found.append(full)",
            "+                     elif kind != \"run\" and self.hooks_stand_on(full) and (",
            "+                             kind == \"code\" or os.path.lexists(full) or",
            "+                             not self._under(full, os.path.normcase(os.path.realpath(self.p.agentkit_dir)))):",
            "+                         # (in AgentKit/ a plain word counts only when it names what is there: with the folder",
            "+                         # itself as the place a command runs in, every word of the command would be \"a file in it\";",
            "+                         # a name inside code, and an agent's settings file, count also when the file is new)",
            "+                         found.append(full)",
            "+         return found",
            "+ ",
            "+     def _reads_only(self, segment, words, redirects, powershell, cwd):",
            "+         \"\"\"(None, \"\") when this one command only reads (the read-only roles' list), or records without changing a",
            "+         file (git add, git commit, a snapshot by `uak backup`); else (\"deny\", why) for a known writer and (\"ask\",",
            "+         why) for a program the list does not know.\"\"\"",
            "+         cmd = _command_words(words)",
            "+         if cmd:",
            "+             verb = _plain_verb(cmd[0])",
            "+             if verb == \"git\":",
            "+                 sub = next((w for i, w in enumerate(cmd[1:]) if not w.startswith(\"-\") and",
            "+                             cmd[i] not in _GIT_VALUE_OPTS), \"\")",
            "+                 if sub in _INDEX_ONLY_GIT:",
            "+                     return None, \"\"",
            "+             if _program_name(cmd[0]) in (\"uak\", \"agentkit\") and \"backup\" in cmd[1:4] and \"--restore\" not in cmd:",
            "+                 return None, \"\"",
            "+             if verb in (\"tar\", \"bsdtar\"):",
            "+                 first = next((w for w in cmd[1:] if not w.startswith(\"--\")), \"\")",
            "+                 extracts = bool(re.match(r\"^-?[A-Za-z]*x\", first)) or any(w in (\"--extract\", \"--get\") for w in cmd)",
            "+                 if not extracts:",
            "+                     return None, \"\"         # packing or listing: it reads what it names",
            "+                 return \"deny\", \"`tar -x` unpacks files into the folder it names\"",
            "+             if verb in _ARCHIVE_PACKERS and not (verb.startswith(\"7z\") and any(w in (\"x\", \"e\") for w in cmd[1:3])):",
            "+                 return None, \"\"",
            "+         try:",
            "+             verdict = readonly_shell_verdict(segment, powershell, cwd)",
            "+         except (ValueError, IndexError, RecursionError):",
            "+             verdict = (\"ask\", \"the hook cannot read it\")",
            "+         if verdict[0] == \"ask\" and cmd and (_plain_verb(cmd[0]) in _CHANGERS or _plain_verb(cmd[0]).startswith(\"7z\")):",
            "+             verdict = (\"deny\", \"`%s` changes the files it names\" % _plain_verb(cmd[0]))",
            "+         if verdict[0] is None and any(re.search(r\"[$`%]|UAKSUBST\", t) for t in redirects):",
            "+             return \"deny\", \"it writes to a file whose name the hook cannot see\"",
            "+         return verdict",
            "+ ",
            "+     def _parser_reads_operands(self, segment, words, cwd):",
            "+         \"\"\"True when the hook's own reading of write targets knows this command's operands (cp, mv, rm, tee, sed -i",
            "+         with a quoted script, the PowerShell file cmdlets...): classify_path then judges each target, so a protected",
            "+         path it only reads FROM (cp FILE elsewhere) is no change. Not for a program that makes a link: the name it",
            "+         makes is a second way to the file.\"\"\"",
            "+         cmd = _command_words(words)",
            "+         if not cmd or _plain_verb(cmd[0]) in _LINK_MAKERS or re.search(r\"[$`%]|UAKSUBST\", segment):",
            "+             return False            # (an operand that is a variable or another command's output: not known)",
            "+         try:",
            "+             return any(verb != \"redirect\" for verb, _t in shell_write_targets(segment, cwd))",
            "+         except (ValueError, IndexError, RecursionError):",
            "+             return False",
            "+ ",
            "+     def _named_verdict(self, full, verdict, handed_on):",
            "+         \"\"\"(decision, reason) for a protected place a command names while it is not known to only read.\"\"\"",
            "+         why = verdict[1] or \"it is not a command that only reads\"",
            "+         how = \"hands on to a command that does not only read\" if handed_on else \"names\"",
            "+         if self.is_rules_path(full):",
            "+             return \"deny\", (\"This command %s %s, which holds the project's rules for agents (the switches of \"",
            "+                             \"AgentKit's checks, the human's own lists, or the copy the human accepted), and %s. \"",
            "+                             \"Agents never change the rules: the human does, on the Project rules page of the UE \"",
            "+                             \"AgentKit app. To read a rule file, use a command that only reads (cat, type, grep).\"",
            "+                             % (how, self.rel(full), why))",
            "+         stands = self.hooks_stand_on(full)",
            "+         if stands:",
            "+             if verdict[0] == \"ask\" or why.lstrip(\"`\").startswith(_PERMISSION_PROGRAMS) or \"settings\" in stands:",
            "+                 # (an agent's settings file: a question, as its stock rule asks for a write the hook can read)",
            "+                 return \"ask\", (\"This command %s %s, which is %s, and the hook cannot tell what it does to it (%s): \"",
            "+                                \"the human decides. Without it no hook runs, or the hooks are switched off.\"",
            "+                                % (how, self.rel(full), stands, why))",
            "+             return \"deny\", (\"This command %s %s, which is %s, and %s: agents do not change it (a hook that cannot \"",
            "+                             \"start checks nothing). A change to AgentKit itself is the human's: report it.\"",
            "+                             % (how, self.rel(full), stands, why))",
            "+         hit = self.custom_hit(full)",
            "+         if hit:",
            "+             decision, text, _how = hit",
            "+             name = \"never-touch\" if decision == \"deny\" else \"ask-first\"",
            "+             if verdict[0] == \"ask\" or decision == \"ask\":",
            "+                 return \"ask\", (\"This command %s %s, which is on this project's %s list (`%s`), and the hook cannot \"",
            "+                                \"tell whether it changes it (%s): the human decides. To only read it, use a command \"",
            "+                                \"that only reads (cat, type, grep, git diff).\" % (how, self.rel(full), name, text,",
            "+                                                                                why))",
            "+             return \"deny\", (\"This command %s %s, which is on this project's never-touch list (`%s`), and %s: \"",
            "+                             \"agents do not change, delete or move it. The human set this on the Project rules \"",
            "+                             \"page of the UE AgentKit app (AgentKit/custom/%s).\" % (how, self.rel(full), text, why,",
            "+                                                                                    CUSTOM_RULES_FILE))",
            "+         return \"ask\", (\"This command %s %s as a whole, which holds the project's rules for agents \"",
            "+                        \"(AgentKit/custom/hooks/, AgentKit/custom/%s), and %s: that needs the human's yes.\"",
            "+                        % (how, self.rel(full), CUSTOM_RULES_FILE, why))",
            "+ ",
            "+     def named_decisions(self, call):",
            "+         \"\"\"10.3: [(decision, reason)] for the protected places a shell line names in a command whose write targets",
            "+         the hook's own reading does not find: `perl -pi`, `python -c`, `git mv`, `git checkout -- PATH`, `tar -x -C`,",
            "+         `unzip -d`, `dd of=`, `chmod`, a hard link, `find PATH | xargs sed -i` (the names come through the pipe).",
            "+         The review of 10.2 switched every check off with one such line. A command that only reads passes.\"\"\"",
            "+         out = []",
            "+         if call.kind != \"shell\" or not call.command:",
            "+             return out",
            "+         powershell = call.tool.lower() == \"powershell\"",
            "+         start = call.cwd if call.cwd and os.path.isdir(call.cwd) else self.p.dir",
            "+         texts = [call.command] + nested_commands(call.command)[:6]",
            "+         spent = [0]",
            "+         self._glob_budget = [24, time.time() + 0.4]",
            "+         for text in texts:",
            "+             out.extend(self._named_line(text, start, powershell, spent))",
            "+         return [d for d in out if d and d[0]]",
            "+ ",
            "+     def _named_line(self, text, start, powershell, spent, depth=0):",
            "+         \"\"\"named_decisions for one command text. What $( ), backquotes and <( ) print goes into the command around",
            "+         them, so the places they name count as named by that command (sed -i ... $(find DIR), echo x > $(echo",
            "+         FILE)); the commands inside are judged as a line of their own too.\"\"\"",
            "+         out, extra = [], []",
            "+         try:",
            "+             if depth < 3 and _has_substitution(text, powershell):",
            "+                 split = _split_substitutions(text, powershell)",
            "+                 if split:",
            "+                     text, inner = split",
            "+                     for part in inner[:8]:",
            "+                         out.extend(self._named_line(part, start, powershell, spent, depth + 1))",
            "+                         for _sep, seg in shell_segments(part):",
            "+                             words, _redirects, quoted = _shell_words(seg)",
            "+                             extra += self._named_paths(seg, words, quoted, start)",
            "+             segments = shell_segments(text)",
            "+         except (ValueError, IndexError, RecursionError):",
            "+             return out",
            "+         cwd, pipe, carried, linked = start, [], [], [False]",
            "+         for sep, seg in segments + [(\";\", \"\")]:",
            "+             if sep != \"|\" and pipe:",
            "+                 out.extend(self._named_pipe(pipe, cwd, powershell, spent, extra, carried, linked))",
            "+                 if extra and any(\"UAKSUBST\" in p[0] for p in pipe):",
            "+                     # `for f in $(find DIR)`, `F=$(ls DIR)`: the names go on to the commands that follow in the line",
            "+                     carried = list(extra)",
            "+                 for p in pipe:",
            "+                     if _ASSIGN_SEGMENT_RX.match(p[0]):",
            "+                         # F=PATH; cmd \"$F\": the place the variable holds is named by what follows in the line",
            "+                         carried = carried + [f for f in self._named_paths(p[0], p[1], p[3], cwd) if f not in carried]",
            "+                 first = _command_words(pipe[0][1])",
            "+                 if len(pipe) == 1 and len(first) >= 2 and _plain_verb(first[0]) in (",
            "+                         \"cd\", \"chdir\", \"pushd\", \"set-location\", \"sl\", \"push-location\"):",
            "+                     try:",
            "+                         there = self._abs(_expand_home(first[-1]), cwd)",
            "+                         if os.path.isdir(there):",
            "+                             cwd = there",
            "+                     except (ValueError, OSError):",
            "+                         pass",
            "+                 pipe = []",
            "+             if seg and spent[0] < 4000:",
            "+                 words, redirects, quoted = _shell_words(seg)",
            "+                 pipe.append((seg, words, redirects, quoted))",
            "+         return out",
            "+ ",
            "+     @staticmethod",
            "+     def _tree_dest(cmd):",
            "+         \"\"\"The destination word of a command that copies a tree INTO its destination (rsync, robocopy, xcopy, cp -T,",
            "+         mv -T): the files land in that folder itself, not in a new folder below it. None for any other command.\"\"\"",
            "+         if not cmd:",
            "+             return None",
            "+         verb = _plain_verb(cmd[0])",
            "+         plain = [w for w in cmd[1:] if not w.startswith(\"-\") and not re.match(r\"^/[A-Za-z]{1,6}(?::\\S*)?$\", w)]",
            "+         if verb == \"robocopy\":",
            "+             return plain[1] if len(plain) > 1 else None",
            "+         if verb in (\"rsync\", \"xcopy\") or (verb in (\"cp\", \"mv\", \"copy-item\", \"move-item\") and",
            "+                                            any(w in (\"-T\", \"--no-target-directory\") for w in cmd[1:])):",
            "+             return plain[-1] if len(plain) > 1 else None",
            "+         return None",
            "+ ",
            "+     def _named_pipe(self, pipe, cwd, powershell, spent, extra=(), carried=(), linked=None):",
            "+         \"\"\"named_decisions for the commands of one pipe (a single command is a pipe of one). extra: the places",
            "+         named inside a $( ) of this line.\"\"\"",
            "+         named = []",
            "+         for seg, words, _redirects, quoted in pipe:",
            "+             spent[0] += len(words)",
            "+             named.append(self._named_paths(seg, words, quoted, cwd) if spent[0] < 4000 else [])",
            "+         linked = linked if linked is not None else [False]",
            "+         out, upstream = [], list(carried)",
            "+         for (seg, words, redirects, _quoted), own in zip(pipe, named):",
            "+             cmd = _command_words(words)",
            "+             verb = _plain_verb(cmd[0]) if cmd else \"\"",
            "+             links = verb in _LINK_MAKERS and (verb != \"new-item\" and verb != \"ni\" or",
            "+                                               re.search(r\"link|junction\", seg, re.I)) and \\",
            "+                 (verb != \"fsutil\" or \"hardlink\" in seg.lower())",
            "+             if linked[0] and not links and (redirects or self._reads_only(seg, words, redirects, powershell,",
            "+                                                                           cwd)[0] is not None):",
            "+                 # a link made earlier in this same line is not there yet when the hook looks, so a write through it",
            "+                 # shows as a write to some other place (ln -s PROJECT /tmp/p && echo x > /tmp/p/AgentKit/...)",
            "+                 out.append((\"ask\", \"This line makes a link and then changes files in the same line. The hook \"",
            "+                                    \"cannot see where a write through the new link lands (the link is not there \"",
            "+                                    \"yet when it looks), so the human decides. Make the link in one command and \"",
            "+                                    \"use it in the next: then every write is checked as usual.\"))",
            "+                 linked[0] = False",
            "+             if links:",
            "+                 linked[0] = True",
            "+         if not any(named) and not extra and not carried:",
            "+             return out",
            "+         for (seg, words, redirects, _quoted), own in zip(pipe, named):",
            "+             verdict = self._reads_only(seg, words, redirects, powershell, cwd)",
            "+             cmd = _command_words(words)",
            "+             if verdict[0] is None:",
            "+                 if cmd and _plain_verb(cmd[0]) in _NAME_LISTERS:",
            "+                     upstream += own         # names it hands on (find DIR | xargs ..., ls DIR | while read ...)",
            "+                 continue",
            "+             for full in upstream:",
            "+                 out.append(self._named_verdict(full, verdict, True))",
            "+             understood = self._parser_reads_operands(seg, words, cwd)",
            "+             dest = self._tree_dest(cmd)",
            "+             if dest is not None:",
            "+                 own, understood = self._named_paths(dest, [dest], [False], cwd), False",
            "+             if \"UAKSUBST\" in seg:",
            "+                 own = own + [f for f in extra if f not in own]",
            "+             if own and not understood:",
            "+                 for full in own:",
            "+                     out.append(self._named_verdict(full, verdict, False))",
            "+         return out",
            "+ ",
            "+     def _content_path_file(self, mount, rest):",
            "+         \"\"\"The project folder a content path stands for: /Game/A/B is Content/A/B; /Plugin/A is that plugin's",
            "+         Content/A when the project has the plugin. None for the engine's own places.\"\"\"",
            "+         low = mount.lower()",
            "+         if low == \"game\":",
            "+             return os.path.join(self.p.dir, \"Content\", *[x for x in rest.split(\"/\") if x])",
            "+         if low in _ENGINE_MOUNTS:",
            "+             return None",
            "+         for pattern in (os.path.join(self.p.dir, \"Plugins\", mount, \"Content\"),",
            "+                         os.path.join(self.p.dir, \"Plugins\", \"*\", mount, \"Content\")):",
            "+             for found in glob.glob(pattern)[:2]:",
            "+                 return os.path.join(found, *[x for x in rest.split(\"/\") if x])",
            "+         return None",
            "+ ",
            "+     def named_editor_decisions(self, call):",
            "+         \"\"\"10.3: the wall and the owner's lists for a call to the Unreal editor (the editor link). Assets are",
            "+         changed through the editor, so a never-touch folder under Content/ meant nothing in 10.2 for the one way",
            "+         agents change what is in it. What the call's arguments name is read: content paths (/Game/Core/BP_Hero is",
            "+         Content/Core/BP_Hero.uasset), file paths, and both inside a script's or a console command's text. A call",
            "+         that only reads passes.\"\"\"",
            "+         effect, label = self.editor_call_effect(call)",
            "+         if effect in (\"read\", \"gate\"):",
            "+             return []",
            "+         try:",
            "+             text = \"\\n\".join(text_values(call.input))[:200000]",
            "+         except (TypeError, ValueError, RecursionError):",
            "+             return []",
            "+         going = bool(_GOING_WORDS_RX.search(text)) or bool(_GOING_WORDS_RX.search(call.mcp_tool or call.tool or \"\"))",
            "+         cands, seen = [], set()",
            "+         for m in _CONTENT_PATH_RX.finditer(text):",
            "+             base = self._content_path_file(m.group(1), (m.group(2) or \"\").split(\".\")[0].rstrip(\"/ \"))",
            "+             if base:",
            "+                 cands += [base, base + \".uasset\", base + \".umap\"]",
            "+         strings = [v for v in text.split(\"\\n\") if 0 < len(v) <= 1024]",
            "+         strings += [m.group(1) or m.group(2) for m in _CODE_STRING_RX.finditer(text)]",
            "+         for s in strings[:400]:",
            "+             s = s.strip()",
            "+             if not s or \"://\" in s or not re.search(r\"[\\\\/.]\", s) or s.startswith(\"/Game/\"):",
            "+                 continue",
            "+             s = s.replace(\"\\\\\", \"/\") if os.sep == \"/\" else s",
            "+             first = re.split(r\"[\\\\/]\", s.lstrip(\"./\\\\\"))[0]",
            "+             if os.path.isabs(s) or (first and os.path.lexists(os.path.join(self.p.dir, first))):",
            "+                 cands.append(s if os.path.isabs(s) else os.path.join(self.p.dir, s))",
            "+         out = []",
            "+         for cand in cands[:600]:",
            "+             try:",
            "+                 full = self._abs(cand, self.p.dir)",
            "+             except (ValueError, OSError):",
            "+                 continue",
            "+             if full in seen:",
            "+                 continue",
            "+             seen.add(full)",
            "+             if self.is_rules_path(full):",
            "+                 out.append((\"deny\", \"This editor call (%s) names %s, which holds the project's rules for agents, \"",
            "+                                     \"in a script or command that changes something: agents never change the \"",
            "+                                     \"rules. The human does, on the Project rules page of the UE AgentKit app.\"",
            "+                             % (label, self.rel(full))))",
            "+                 continue",
            "+             hit = self.custom_hit(full, going)",
            "+             if not hit:",
            "+                 continue",
            "+             decision, entry, how = hit",
            "+             name = \"never-touch\" if decision == \"deny\" else \"ask-first\"",
            "+             shown = self.rel(full)",
            "+             if decision == \"ask\" or effect == \"unknown\" or how == \"unknown\":",
            "+                 out.append((\"ask\", \"This editor call (%s) names %s, which %s this project's %s list (`%s`)%s: the \"",
            "+                                    \"human decides. The human set this list on the Project rules page of the UE \"",
            "+                                    \"AgentKit app (AgentKit/custom/%s).\" % (",
            "+                                        label, shown, \"is on\" if how == \"fits\" else \"may hold what is on\", name,",
            "+                                        entry, \", and the hook cannot tell whether the call changes it\"",
            "+                                        if effect == \"unknown\" else \"\", CUSTOM_RULES_FILE)))",
            "+             else:",
            "+                 out.append((\"deny\", \"This editor call (%s) names %s, which %s this project's never-touch list \"",
            "+                                     \"(`%s`): agents do not change, delete or move it, in the editor either. The \"",
            "+                                     \"human set this on the Project rules page of the UE AgentKit app \"",
            "+                                     \"(AgentKit/custom/%s).\" % (label, shown, \"is on\" if how == \"fits\" else",
            "+                                                                 \"holds what is on\", entry, CUSTOM_RULES_FILE)))",
            "+         return out",
            "  ",
            "      # -- the editor's MCP servers ---------------------------------------------------------------------------------"
        ],
        [
            "                                               (inside and lower_parts[0] == \"content\" and not ext))",
            "          deleting = verb in DELETE_VERBS or moved_asset",
            "+         if inside and lower_parts == [\"agentkit\", \".local\"] and (deleting or verb == \"mv-from\"):",
            "+             # 10.3: the folder as a whole. 10.2 guarded what is in it by name, so only the \"recursive delete\"",
            "+             # question (the Version control switch) stood before `rm -rf AgentKit/.local`, and nothing before a move",
            "+             if self.on(\"snapshots\"):",
            "+                 return \"ask\", (\"%s holds the snapshots `uak backup` keeps (the way back when a change goes wrong) \"",
            "+                                \"and AgentKit's records of this computer: deleting or moving it needs the human's \"",
            "+                                \"yes (agent-safety).\" % rel)",
            "+             if self.on(\"kit-files\"):",
            "+                 return \"deny\", (\"%s holds AgentKit's machine state (the hook log, session and machine records, the \"",
            "+                                 \"Python it starts with); agents do not delete or move it.\" % rel)",
            "          if inside and lower_parts[:3] == [\"agentkit\", \".local\", \"backups\"] and (deleting or verb == \"mv-from\") and \\",
            "                  self.on(\"snapshots\"):"
        ],
        [
            "              if self.in_own_dirs(full):",
            "                  return None, \"\"      # the agent's own plan, task and scratch files",
            "+             guarded = outside_guarded(full)",
            "              if shell:",
            "-                 guarded = outside_guarded(full)",
            "                  if guarded and self.on(\"agent-hook-settings\" if \"agent program\" in guarded else \"outside-project\"):",
            "                      return \"ask\", (\"%s is %s: a shell command that writes there needs the human's yes \""
        ],
        [
            "                  return None, \"\"      # a shell scratch file",
            "              if not self.on(\"outside-project\"):",
            "+                 # 10.3: \"Outside project\" off must not open the agent programs' own settings to the edit tools",
            "+                 # (~/.claude/settings.json: every hook can be switched off there). They are \"Agent hook settings\"",
            "+                 if guarded and \"agent program\" in guarded and self.on(\"agent-hook-settings\"):",
            "+                     return \"ask\", (\"%s is %s: changing it needs the human's yes (agent-safety).\" % (rel, guarded))",
            "                  return None, \"\"",
            "              return \"ask\", \"%s is outside the project and the workspace: writing there needs the human's yes (agent-safety).\" % rel"
        ],
        [
            "          \"\"\"(decision, reason): decision is \"allow\", \"ask\" or \"deny\".\"\"\"",
            "          verdict = self._decide(call)",
            "-         if verdict[0] == \"allow\" and (call.kind in (\"edit\", \"shell\") or call.mcp_server) and self.p.config_error and \\",
            "+         changes = call.kind in (\"edit\", \"shell\", \"editor\") or bool(call.mcp_server)",
            "+         if verdict[0] == \"allow\" and changes and self.rules[\"unreadable\"] and self._may_change(call):",
            "+             # 10.3: 10.2 took a hooks.json it could not read for \"no rules of the owner's\" and said nothing (a comma",
            "+             # too many in a hand-edited file switched every list off). As with project.json: the human decides",
            "+             return \"ask\", (\"AgentKit/custom/%s cannot be read (%s), so the hook does not know this project's \"",
            "+                            \"never-touch and never-run lists: the human decides each change until the file is put \"",
            "+                            \"right (the Project rules page of the UE AgentKit app and `uak doctor` say what is \"",
            "+                            \"wrong with it).\" % (CUSTOM_RULES_FILE, self.rules[\"unreadable\"]))",
            "+         if verdict[0] in (\"deny\", \"ask\") and self.rules[\"ignored_off\"]:",
            "+             # 10.3: a check switched off in its file without the human's accept still counts; say so once per answer",
            "+             verdict = (verdict[0], verdict[1] + \" (Note: %s %s switched off in the project's files, but the human \"",
            "+                                                 \"has not accepted that in the UE AgentKit app, so %s.)\" % (",
            "+                            \", \".join(hook_rule_name(r) for r in self.rules[\"ignored_off\"][:6]),",
            "+                            \"is\" if len(self.rules[\"ignored_off\"]) == 1 else \"are\",",
            "+                            \"it still counts\" if len(self.rules[\"ignored_off\"]) == 1 else \"they still count\"))",
            "+         if verdict[0] == \"allow\" and changes and self.p.config_error and \\",
            "                  os.path.isfile(self.p.config_path):",
            "              # 6.9: a project.json nobody can read used to leave the hooks on their defaults without a word (no strict"
        ],
        [
            "          return verdict",
            "  ",
            "+     def _may_change(self, call):",
            "+         \"\"\"False for a call that plainly only reads (a read-only shell line, an editor call that only reads).\"\"\"",
            "+         try:",
            "+             if call.kind == \"shell\":",
            "+                 return readonly_shell_verdict(call.command or \"\", call.tool.lower() == \"powershell\",",
            "+                                               call.cwd)[0] is not None or bool(shell_write_targets(call.command or \"\"))",
            "+             if call.kind == \"editor\" or (call.mcp_server and self.is_editor_call(call)):",
            "+                 return self.editor_call_effect(call)[0] not in (\"read\", \"gate\")",
            "+         except (ValueError, IndexError, RecursionError):",
            "+             pass",
            "+         return True",
            "+ ",
            "      def _decide(self, call):",
            "          \"\"\"10.2: the owner's own lists hold for every caller (a role with limits included); a deny of theirs ends",
            "          it, a question of theirs stands unless a stock rule denies.\"\"\"",
            "          mine = [self.custom_command(call) or (None, \"\")]",
            "+         try:",
            "+             if call.kind == \"shell\":",
            "+                 mine += self.named_decisions(call)                  # 10.3",
            "+             elif call.kind == \"editor\" or (call.mcp_server and self.is_editor_call(call)):",
            "+                 mine += self.named_editor_decisions(call)           # 10.3",
            "+         except (ValueError, OSError, RecursionError) as exc:",
            "+             mine.append((\"ask\", \"AgentKit's hook could not read what this call names (%s), so it cannot check it \"",
            "+                                 \"against the project's own rules: the human decides.\" % type(exc).__name__))",
            "          if call.kind == \"edit\":",
            "              verbs = getattr(call, \"path_verbs\", {})"
        ],
        [
            "                  if held:",
            "                      return held",
            "+                 try:",
            "+                     mine = self.owner_says(target, call.cwd)        # 10.3: also for an asset (10.2 skipped it)",
            "+                 except (ValueError, OSError):",
            "+                     mine = None",
            "+                 if mine:",
            "+                     return mine[0], \"`uak backup --restore` would put an older copy over it. \" + mine[1]",
            "                  if os.path.splitext(target)[1].lower() in BINARY_ASSET_EXTS:",
            "                      continue"
        ],
        [
            "  ",
            "  ",
            "+ RULES_DIFF_FILE = \"rules-diff.json\"",
            "+ ",
            "+ ",
            "+ def note_rules_change(project, call, rules):",
            "+     \"\"\"After a tool call: when what the rule files say without the human's accept is not what it was after the",
            "+     call before, write it down once (hooks.log, the touched-files log, a line in the overlay).\"\"\"",
            "+     diff = list(rules.get(\"diff\") or [])",
            "+     path = os.path.join(project.local_dir, RULES_DIFF_FILE)",
            "+     last = load_json_or(path, None)",
            "+     before = last.get(\"diff\") if isinstance(last, dict) and isinstance(last.get(\"diff\"), list) else []",
            "+     if diff == before:",
            "+         return False",
            "+     write_json_atomic(path, {\"t\": iso_now(), \"diff\": diff})",
            "+     if not diff or set(diff) <= set(before):",
            "+         return False                # accepted or undone since: nothing new to say",
            "+     new = [d for d in diff if d not in before]",
            "+     hooks_log(project, \"the rule files changed without the human's accept (after %s %s): %s\" % (",
            "+         call.agent, call.tool, \"; \".join(new)[:600]))",
            "+     try:",
            "+         append_touched(project, {\"t\": iso_now(), \"event\": \"rules-changed\", \"decision\": \"not accepted\",",
            "+                                  \"agent\": call.agent, \"who\": _who(call), \"tool\": call.tool, \"kind\": call.kind,",
            "+                                  \"command\": (call.command or \"\")[:300], \"reason\": \"; \".join(new)[:300],",
            "+                                  \"session\": call.session})",
            "+     except (OSError, IOError, ValueError):",
            "+         pass",
            "+     if overlay_on(project):",
            "+         append_activity(project, {\"kind\": \"blocked\", \"agent\": call.agent, \"who\": _activity_who(call),",
            "+                                   \"session\": call.session, \"what\": \"The project's rules were changed\",",
            "+                                   \"detail\": _plain(\"Not by you in the app, so the stricter rules hold: \"",
            "+                                                    + \"; \".join(new), 160)})",
            "+     return True",
            "+ ",
            "+ ",
            "  def app_auto_open():",
            "      \"\"\"10.2: False when the owner switched \"Open a project's overlay by itself\" off in the app's menu (the app's"
        ],
        [
            "                      hooks_log(p, \"touched log not writable: %s\" % exc)",
            "              return EXIT_OK",
            "+         # 10.3: the rule files changed and the human has not accepted it (a command the hook could not read, a",
            "+         # project-wide replace, a branch switch): said once per change, in the log, the touched-files log and the",
            "+         # overlay. The change cannot make the rules looser (effective_rules), so this is news, not an alarm",
            "+         try:",
            "+             note_rules_change(p, call, policy.rules)",
            "+         except Exception as exc:  # noqa: BLE001 - never worth a failed hook",
            "+             hooks_log(p, \"rules change not noted: %s: %s\" % (type(exc).__name__, exc))",
            "          # post-tool: the touched-files log. Antigravity runs PostToolUse after a failed tool call too, with the error",
            "          # text in the input (\"error\": empty when the call worked): a failed edit or command changed nothing"
        ],
        [
            "      add(\"status\", cmd_status, \"one screen: are the safety hooks on, does a question wait for you, the last build \"",
            "                                \"and test result, and what needs your attention\")",
            "+     p = add(\"rules\", cmd_rules, \"this project's rules for agents as the hooks go by them (checks that are off, your \"",
            "+                                 \"own never-touch and never-run lists); --accept keeps the rule files as they are \"",
            "+                                 \"now as the accepted copy (your step, in your own terminal)\")",
            "+     p.add_argument(\"--accept\", \"--seal\", dest=\"accept\", action=\"store_true\",",
            "+                    help=\"accept the rule files as they are now (agents cannot run this)\")",
            "  ",
            "      p = add(\"build\", cmd_build, \"build a target with UnrealBuildTool (Live Coding when the editor runs)\")"
        ]
    ]
}
# 7.92: p4 calls this release makes in every Perforce project of the comparison that the previous release did not,
# read-only ones only (queries that open, change or submit nothing). Reset with PREV_CHANGED when a release starts.
PREV_P4_NEW = []
PREV_P4_READ_ONLY = ("-ztag info", "-ztag clients", "set", "login -s", "-ztag -x - fstat", "fstat")


PREV_CONTEXT = 2
PREV_PASSES = (     # (label, engine, editor link arguments): every agent, with the bridge on 5.7 and Epic's MCP on 5.8
    ("bridge", E57, ["--editor-link", "bridge", "--allow-editor-config", "--graph-plugin"]),
    ("native", E58, ["--editor-link", "native", "--allow-editor-config", "--graph-plugin"]),
)


def _norm_version(text):
    """AgentKit's own version strings made equal (the release number in text, the plugin descriptors' Version /
    VersionName, the bridge's BRIDGE_VERSION and the runtime's UAK_VERSION)."""
    text = re.sub(r'UE AgentKit \d+\.\d+', 'UE AgentKit X', text)
    text = re.sub(r'"Version": \d+,', '"Version": N,', text)
    text = re.sub(r'"VersionName": "\d+\.\d+"', '"VersionName": "X"', text)
    text = re.sub(r'UAK_VERSION = "\d+\.\d+"', 'UAK_VERSION = "X"', text)
    return re.sub(r'BRIDGE_VERSION = "\d+\.\d+"', 'BRIDGE_VERSION = "X"', text)


def same_but_version(old, new):
    """True when two files differ only in AgentKit's own version strings."""
    if not (os.path.isfile(old) and os.path.isfile(new)):
        return False
    return _norm_version(read(old)) == _norm_version(read(new))


PREV_ENTRY = []         # the PREV_CHANGED entry to use, printed at the end of the log (MAINTAINING.md, Start here)


def _show_hunks(by_file, per_file=3, lines=8):
    """A few lines of each hunk, per file, for a FAIL message (the whole entry is printed at the end of the log)."""
    out = []
    for p in sorted(by_file):
        for h in by_file[p][:per_file]:
            out.append("  %s:" % p)
            out += ["    " + x[:110] for x in h[:lines]] + (["    ..."] if len(h) > lines else [])
        if len(by_file[p]) > per_file:
            out.append("  %s: %d more" % (p, len(by_file[p]) - per_file))
    return "\n".join(out)


def hunks(old, new):
    """The changes between two files after version strings are made equal: a list of hunks, each a list of lines
    ("  " unchanged, "- " removed, "+ " added) with up to PREV_CONTEXT unchanged lines before and after the change."""
    a = _norm_version(read(old)).splitlines() if os.path.isfile(old) else []
    b = _norm_version(read(new)).splitlines() if os.path.isfile(new) else []
    out = [["file: new"]] if not os.path.isfile(old) else [["file: gone"]] if not os.path.isfile(new) else []
    for group in difflib.SequenceMatcher(None, a, b, autojunk=False).get_grouped_opcodes(PREV_CONTEXT):
        h = []
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                h += ["  " + x for x in a[i1:i2]]
            else:
                h += ["- " + x for x in a[i1:i2]] + ["+ " + x for x in b[j1:j2]]
        out.append(h)
    return out


def _marks(expected, p):
    return [h[0] for h in expected.get(p, []) if len(h) == 1 and h[0].startswith("file: ")]


def prev_hunks(a, b, p, expected):
    """The hunks of file p between the previous release's project `a` and this build's project `b`, compared the way
    the entry says (see "file: moved from" and "file: replaced" above PREV_CHANGED)."""
    marks = _marks(expected, p)
    copy = next((m[len("file: copy of "):] for m in marks if m.startswith("file: copy of ")), None)
    if copy:
        head = [] if os.path.isfile(os.path.join(a, p)) else [["file: new"]]
        same = os.path.isfile(os.path.join(b, p)) and read(os.path.join(b, p)) == read(os.path.join(SRC, copy))
        return head + [["file: copy of " + copy] if same else ["file: differs from " + copy]]
    moved = next((m[len("file: moved from "):] for m in marks if m.startswith("file: moved from ")), None)
    if moved and not os.path.isfile(os.path.join(a, p)) and os.path.isfile(os.path.join(b, p)):
        return [["file: moved from " + moved]] + hunks(os.path.join(a, moved), os.path.join(b, p))
    if "file: replaced" in marks and os.path.isfile(os.path.join(a, p)) and os.path.isfile(os.path.join(b, p)):
        return [["file: replaced"]] + hunks(os.path.join(a, p + ".no-such-file"), os.path.join(b, p))[1:]
    return hunks(os.path.join(a, p), os.path.join(b, p))


def _setup_version(bundle):
    p = subprocess.run([sys.executable, "-I", "-X", "utf8", bundle, "--version"], cwd=WORK, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT)
    m = re.search(r"UE AgentKit (\d+\.\d+)", p.stdout.decode("utf-8", "replace"))
    return m.group(1) if m else ""


_AGENTS = {}


def agent_ids(bundle):
    """The agent ids a setup file supports (its --list-agents), in its order."""
    if bundle not in _AGENTS:
        proj, env = new_project("list_agents_%d" % len(_AGENTS))
        p = subprocess.run([sys.executable, "-I", "-X", "utf8", bundle, "--project", proj, "--engine", E57,
                            "--list-agents"], cwd=WORK, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
        _AGENTS[bundle] = re.findall(r"^ [* ] (\S+) +.*\[tier ", p.stdout.decode("utf-8", "replace"), re.M)
        shutil.rmtree(proj, ignore_errors=True)
    return _AGENTS[bundle]


def common_agents():
    """Every agent both the previous release and this build support (the comparisons use all of them)."""
    new = agent_ids(BUNDLE)
    old = set(agent_ids(PREV))
    return ",".join(a for a in new if a in old)


def _need_prev(what):
    """True when the previous release is there; else a SKIP (or a FAIL when tools/package.sh needs it)."""
    if PREV:
        return True
    if os.environ.get("UAK_REQUIRE_PREV") == "1":       # tools/package.sh: a release never ships without it
        check("4 %s ran (UAK_PREV_RELEASE is needed to package)" % what, False)
    else:
        testpaths.skip("test56 4: %s: set UAK_PREV_RELEASE to the previous release's ue_agentkit_setup.cmd (5.6 or "
                       "newer)" % what)
    return False


def t_shared_same_as_prev():
    """Shared mode (git, Perforce) and a project without version control get the same files, with the same content,
    as from the previous release, apart from version strings and exactly the hunks PREV_CHANGED lists. Every agent
    both releases know, with the bridge on UE 5.7 and with Epic's MCP on UE 5.8."""
    if not _need_prev("the comparison with the previous release"):
        return
    prev_v, tree_v = _setup_version(PREV), testpaths.tree_version(SRC)
    same_v = prev_v == tree_v
    if same_v:
        expected = {}
    elif PREV_CHANGED and PREV_CHANGED_FOR != tree_v:
        check("4 PREV_CHANGED belongs to this release (%s)" % tree_v, False,
              "PREV_CHANGED holds the hunks of release %s. Set PREV_CHANGED = {} and PREV_CHANGED_FOR = \"%s\" in %s, "
              "then add only what %s changes." % (PREV_CHANGED_FOR, tree_v, os.path.basename(__file__), tree_v))
        expected = {}
    else:
        expected = PREV_CHANGED
    agents = common_agents()
    print("note comparing with the previous release %s (%s) for tree %s, agents %s" % (PREV, prev_v or "?", tree_v,
                                                                                        agents))
    seen, unexpected = set(), {}
    for link, engine, link_args in PREV_PASSES:
        for kind in ("git", "p4", ""):
            label = "%s, %s" % (kind and kind + " shared" or "no version control", link)
            tag = "%s_%s" % (kind or "none", link)
            a, env_a = new_project("same_prev_%s_old" % tag, kind)
            b, env_b = new_project("same_prev_%s_new" % tag, kind)
            args = ["--yes", "--agents", agents] + link_args + (["--vcs-files", "shared"] if kind else [])
            rc_a, out_a = setup(a, env_a, args, bundle=PREV, engine=engine)
            rc_b, out_b = setup(b, env_b, args, engine=engine)
            ha, hb = tree_hashes(a, (".git", ".backup", ".local")), tree_hashes(b, (".git", ".backup", ".local"))
            differ = sorted(p for p in set(ha) | set(hb) if ha.get(p) != hb.get(p) and p not in ALLOWED_PREV_DIFF and
                            not same_but_version(os.path.join(a, p), os.path.join(b, p)))
            wrong = []
            for p in differ:
                for h in prev_hunks(a, b, p, expected):
                    seen.add((p, tuple(h)))
                    if h not in expected.get(p, []):
                        if p not in wrong:
                            wrong.append(p)
                        if h not in unexpected.setdefault(p, []):
                            unexpected[p].append(h)
            detail = "%s\n%s" % (wrong[:20], _show_hunks(dict((p, [h for h in prev_hunks(a, b, p, expected)
                                                                    if h not in expected.get(p, [])]) for p in wrong)))
            if wrong and same_v:
                detail = ("the previous release (%s) has the tree's version, so no generated file may differ. Bump the "
                          "version first (MAINTAINING.md, Start here), then run the tests again: they print the "
                          "PREV_CHANGED entry to check. Files: %s" % (prev_v, detail))
            check("4 %s: the same files with the same content as the previous release (apart from version strings, the "
                  "setup copy, the state files and the exact hunks in PREV_CHANGED)" % label,
                  rc_a == 0 and rc_b == 0 and not wrong, detail if wrong else (out_a[-800:] + out_b[-800:]))
            if kind == "p4":
                norm = lambda env, root: sorted(" ".join(c).replace(root, "<P>") for c in p4_log(env))
                la, lb = norm(env_a, a), norm(env_b, b)
                # a file that is new in this release (PREV_CHANGED: "file: new", or "file: moved from ...": a new
                # path) is one more `p4 add`, nothing else
                added = sorted("add <P>/%s" % p for p, hs in expected.items() if
                               any(m == "file: new" or m.startswith("file: moved from ") for m in _marks(expected, p)) and
                               os.path.isfile(os.path.join(b, p)))
                # a file that is gone in this release (PREV_CHANGED: "file: gone") is one `p4 add` fewer
                gone = set("add <P>/%s" % p for p, hs in expected.items() if "file: gone" in _marks(expected, p) and
                           os.path.isfile(os.path.join(a, p)) and not os.path.exists(os.path.join(b, p)))
                la_now = [x for x in la if x not in gone]
                new_calls = list(PREV_P4_NEW) if PREV_CHANGED_FOR == tree_v else []
                check("4 p4 shared, %s: the same p4 calls as the previous release (every generated file opened for "
                      "add), plus one add for each file PREV_CHANGED lists as new, one fewer for each it lists as "
                      "gone, plus the read-only calls PREV_P4_NEW lists" % link,
                      sorted(la_now + added + new_calls) == lb and any(x.startswith("add ") for x in lb) and
                      all(c.startswith(PREV_P4_READ_ONLY) for c in new_calls),
                      ([x for x in lb if x not in la_now + added + new_calls][:10],
                       [x for x in la_now + new_calls if x not in lb][:10]))
            elif kind == "git":
                check("4 git shared, %s: .gitignore block, no exclude block" % link,
                      "agentkit-new" in read(os.path.join(b, ".gitignore")) and
                      "agentkit-local" not in read(os.path.join(b, ".git", "info", "exclude")))
            check("4 %s: no local-only line in the agent text" % label,
                  LOCAL_LINE not in read(os.path.join(b, "AGENTS.md")) and "stay on this computer" not in
                  read(os.path.join(b, "AgentKit/tools/digest.md")))
            if not wrong and rc_a == 0 and rc_b == 0:
                shutil.rmtree(a, ignore_errors=True)
                shutil.rmtree(b, ignore_errors=True)

    stale = dict((p, [h for h in hs if (p, tuple(h)) not in seen]) for p, hs in expected.items())
    stale = dict((p, hs) for p, hs in stale.items() if hs)
    check("4 every PREV_CHANGED hunk is a real difference in some project (no leftovers from an older release)",
          not stale, "%s: no project shows these hunks: remove them from PREV_CHANGED\n%s" % (sorted(stale),
                                                                                         _show_hunks(stale)))
    if (unexpected or stale) and not same_v:
        want = {}
        for p in sorted(set(expected) | set(unexpected)):
            hs = [h for h in expected.get(p, []) if h not in stale.get(p, [])] + unexpected.get(p, [])
            if hs:
                want[p] = hs
        PREV_ENTRY.append("If these differences are wanted (each one named in the CHANGELOG), put this in %s (check "
                          "every line):\nPREV_CHANGED_FOR = \"%s\"\nPREV_CHANGED = %s" %
                          (os.path.basename(__file__), tree_v, json.dumps(want, indent=4, sort_keys=True,
                                                                          ensure_ascii=False)))
        print("     The whole PREV_CHANGED entry to use is printed at the end of this log (search for PREV_CHANGED_FOR).")


def t_update_from_prev():
    """A project the previous release set up updates cleanly with this build: no .agentkit-new file, no 'you modified
    it' message, and afterwards the same files as a new project set up by this build (every file AgentKit owns
    updated, the new version strings), apart from AgentKit/custom/ (starter files are never changed). Shared git and
    Perforce, local git and Perforce, and no version control, with every agent."""
    if not _need_prev("updating a project set up by the previous release"):
        return
    agents = common_agents()
    for kind, files in (("git", "shared"), ("p4", "shared"), ("", ""), ("git", "local"), ("p4", "local")):
        label = "%s %s" % (kind, files) if kind else "no version control"
        tag = "%s_%s" % (kind or "none", files or "none")
        old, env_o = new_project("upd_prev_%s" % tag, kind)
        new, env_n = new_project("upd_new_%s" % tag, kind)
        args = ["--yes", "--agents", agents, "--editor-link", "bridge", "--allow-editor-config",
                "--graph-plugin"] + (["--vcs-files", files] if kind else [])
        rc1, out1 = setup(old, env_o, args, bundle=PREV)
        rc2, out2 = setup(old, env_o, ["--yes"])
        rc3, out3 = setup(new, env_n, args)
        left = sorted(p for p in tree_hashes(old, (".git",)) if p.endswith(".agentkit-new"))
        ho, hn = tree_hashes(old, (".git", ".backup", ".local")), tree_hashes(new, (".git", ".backup", ".local"))
        differ = sorted(p for p in set(ho) | set(hn) if ho.get(p) != hn.get(p) and not p.startswith("AgentKit/custom/"))
        ok = rc1 == 0 and rc2 == 0 and rc3 == 0 and not left and "you modified it" not in out2 and not differ
        check("4 %s: a project set up by the previous release updates cleanly (no .agentkit-new, every file AgentKit "
              "owns updated, the same files as a new project)" % label, ok,
              "rc %s/%s/%s; .agentkit-new: %s; differ from a new project: %s\n%s" % (rc1, rc2, rc3, left[:10],
                                                                                    differ[:10], out2[-1500:]))
        if ok:
            shutil.rmtree(old, ignore_errors=True)
            shutil.rmtree(new, ignore_errors=True)


# The walls (MAINTAINING.md, "Rules that must not break"), written here and not read from adapters.py, so a change
# there that widens one fails. A wall may only get narrower: "only" = no tool beyond these (plus the bridge's
# read-only editor tools), "has" = all of these, "is" = exactly this. Read-only roles stay read-only, and no
# specialist may delegate.
READONLY_ROLES = ("code-reviewer", "kit-doctor")
READONLY_EDITOR = ("ue_status", "ue_find_assets", "ue_asset_info", "ue_level_actors", "ue_selected", "ue_log_tail",
                   "ue_graph_list", "ue_graph_nodes", "ue_graph_export")
# Claude keeps every tool a read-only role is not denied, so with the bridge it must also lose each editor writer tool
# (5.8); test_hooks58.py checks Epic's MCP (the whole unreal-mcp server) and the hook that keeps its shell read-only.
CLAUDE_EDITOR_WRITERS = ["mcp__unreal-mcp__" + t for t in ("ue_run_python", "ue_console", "ue_live_coding_compile",
                                                           "ue_run_tests", "ue_graph_import", "ue_graph_edit",
                                                           "ue_graph_compile", "ue_graph_screenshot")]
# 6.0: Claude's read-only roles also have a "tools" allowlist of reading tools (plus the bridge's read-only editor
# tools by name), so an MCP server under any name gives them nothing (test_60.py checks the hook and Epic's MCP).
CLAUDE_READING_TOOLS = ["Read", "Grep", "Glob", "LSP", "Bash", "PowerShell", "WebFetch", "WebSearch", "TodoWrite",
                        "Skill", "ToolSearch"]
READONLY_WALLS = {
    ".claude/agents": [("disallowedTools", "has", ["Agent", "Task", "Write", "Edit", "NotebookEdit", "Monitor",
                                                   "SendMessage", "TaskStop"] + CLAUDE_EDITOR_WRITERS),
                       ("tools", "only", CLAUDE_READING_TOOLS)],
    ".github/agents": [("tools", "only", ["read", "search"])],
    ".cursor/agents": [("readonly", "is", "true")],
    ".gemini/agents": [("tools", "only", ["read_file", "read_many_files", "list_directory", "glob", "grep_search"])],
    # 6.0: Antigravity hands a custom agent the workspace's MCP servers apart from `tools`; inheritMcp false stops it
    ".agents/agents": [("tools", "only", ["view_file", "grep_search"]), ("inheritMcp", "is", "false")],
    ".devin/agents": [("allowed-tools", "only", ["read", "grep", "glob"])],
    ".opencode/agents": [("permission", "has", ["edit: deny", "task: deny"])],
    ".kilo/agents": [("permission", "has", ["edit: deny", "task: deny"])],
    ".kiro/agents": [("tools", "only", ["read"]), ("excludedTools", "has", ["subagent"])],
    ".junie/agents": [("tools", "only", ["Read", "Glob", "Grep"])],
    ".factory/droids": [("tools", "is", "read-only")],
    ".augment/agents": [("disabled_tools", "has", ["edit", "write", "bash"])],
}
NO_DELEGATION_WALLS = {
    ".claude/agents": [("disallowedTools", "has", ["Agent", "Task"])],
    ".github/agents": [("agents", "is", "[]")],
    ".opencode/agents": [("permission", "has", ["task: deny"])],
    ".kilo/agents": [("permission", "has", ["task: deny"])],
    ".kiro/agents": [("excludedTools", "has", ["subagent"])],
    # 6.0, second build: Antigravity has no switch against delegation, but its `tools` line is an allowlist, and
    # the kit's list holds no tool that starts or steers another agent (invoke_subagent, define_subagent,
    # manage_subagents)
    ".agents/agents": [("tools", "only", ["view_file", "grep_search", "find_by_name", "list_dir", "write_to_file",
                                          "replace_file_content", "multi_replace_file_content", "run_command",
                                          "manage_task"])],
}
PROMPT_ONLY_AGENT_DIRS = (".codex/agents",)      # no field for it: the role text says read-only


def _frontmatter(path):
    """The simple frontmatter setup writes: {key: text}, the first '---' block."""
    lines = read(path).splitlines()
    out = {}
    if lines[:1] != ["---"]:
        return out
    for line in lines[1:]:
        if line == "---":
            break
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def _items(value):
    """'[a, b]' or '{a: b, c: d}' or 'a, b' as a list of items ('a', 'b' / 'a: b', 'c: d')."""
    v = value.strip()
    if v[:1] in "[{" and v[-1:] in "]}":
        v = v[1:-1]
    return [x.strip().strip('"\'') for x in v.split(",") if x.strip()]


def _wall_problems(fm, walls):
    bad = []
    for field, how, want in walls:
        if field not in fm:
            bad.append("%s is missing" % field)
            continue
        got = fm[field]
        if how == "is" and got != want:
            bad.append("%s is %r, must be %r" % (field, got, want))
        elif how == "has":
            missing = [w for w in want if w not in _items(got)]
            if missing:
                bad.append("%s lacks %s" % (field, missing))
        elif how == "only":
            extra = [x for x in _items(got) if x not in want and not any(
                x == t or re.search(r"[/_]%s$" % re.escape(t), x) for t in READONLY_EDITOR)]
            if extra:
                bad.append("%s also allows %s" % (field, extra))
    return bad


# 6.0, second build: the wall in the text. Every read-only role's file, in every agent, says never to start the
# editor or run `uak editor` or `uak py`, never sends the role to them, and its live-editor line names the bridge's
# read-only tools only when the file's own tool list grants them (Claude's line never lists them: its `tools` line
# does).
READONLY_NEVER = "You never start the editor or run `AgentKit/tools/uak editor` or `AgentKit/tools/uak py`"
READONLY_SENDS = ("start it with `AgentKit/tools/uak editor`", "use `AgentKit/tools/uak py --headless` only while")


def _live_editor_problems(path, fm):
    text = read(path)
    live = [l for l in text.splitlines() if l.startswith("- Live editor:") or l.startswith("- Editor:")]
    if len(live) != 1:
        return ["%d live-editor lines, must be 1" % len(live)]
    bad = []
    if READONLY_NEVER not in live[0]:
        bad.append("the live-editor line does not say never to start the editor or run uak editor / uak py")
    bad += ["tells a read-only role: %s" % s for s in READONLY_SENDS if s in text]
    granted = [x for field in ("tools", "allowed-tools") for x in _items(fm.get(field, ""))
               if re.search(r"[/_]ue_[a-z_]+$", x)]
    named = "`ue_status`" in live[0]
    if named != bool(granted) and "/.claude/" not in path.replace(os.sep, "/"):
        bad.append("the live-editor line %s the bridge's read-only tools, but the tool list grants %d of them"
                   % ("names" if named else "does not name", len(granted)))
    if "none for you" in live[0] and granted:
        bad.append("the live-editor line says \"none for you\", but the tool list grants editor tools")
    return bad


def t_walls():
    """Read-only roles stay read-only and specialists cannot delegate, in every agent's generated files: a hybrid
    project and a Blueprint-only one (where read-only roles get the bridge's read-only editor tools)."""
    roles_dir = os.path.join(SRC, "content", "roles")
    for r in READONLY_ROLES:
        check("4 walls: the %s role is read-only in the tree" % r,
              re.search(r"^readonly: true\s*$", read(os.path.join(roles_dir, r + ".md")), re.M) is not None)
    agents = ",".join(agent_ids(BUNDLE))
    for flavour in ("hybrid", "bp"):
        proj, env = new_project("walls_%s" % flavour)
        if flavour == "bp":
            shutil.rmtree(os.path.join(proj, "Source"), ignore_errors=True)
            up = os.path.join(proj, "MyGame.uproject")
            data = json.loads(read(up))
            data.pop("Modules", None)
            with open(up, "w", encoding="utf-8") as f:
                json.dump(data, f, indent="\t")
        rc, out = setup(proj, env, ["--yes", "--agents", agents, "--editor-link", "bridge", "--allow-editor-config",
                                    "--graph-plugin"])
        problems, seen_dirs, text_problems, text_files = [], set(), [], 0
        for d, walls in sorted(READONLY_WALLS.items()) + [(d, None) for d in PROMPT_ONLY_AGENT_DIRS]:
            folder = os.path.join(proj, d)
            for r in READONLY_ROLES:
                files = glob.glob(os.path.join(folder, "uak-%s.*" % r))
                if not files:
                    problems.append("%s: no file for %s" % (d, r))
                    continue
                seen_dirs.add(d)
                text_files += 1
                text_problems += ["%s/%s: %s" % (d, os.path.basename(files[0]), x)
                                  for x in _live_editor_problems(files[0], _frontmatter(files[0]))]
                if walls is None:
                    if "read-only" not in read(files[0]):
                        problems.append("%s: %s does not say read-only" % (d, os.path.basename(files[0])))
                    continue
                problems += ["%s/%s: %s" % (d, os.path.basename(files[0]), x)
                             for x in _wall_problems(_frontmatter(files[0]), walls)]
        check("4 walls (%s project, %d agents): every read-only role stays read-only in every agent's files" %
              (flavour, len(agents.split(","))), rc == 0 and not problems, problems[:20] or out[-1500:])
        check("4 walls (%s project): the text of every read-only role's file (%d files) never sends it to the "
              "editor, `uak editor` or `uak py`, and names the bridge's read-only tools only where its own tool "
              "list grants them" % (flavour, text_files), rc == 0 and text_files >= 2 * len(READONLY_WALLS) and
              not text_problems, text_problems[:20])
        problems += text_problems
        problems = []
        for d, walls in sorted(NO_DELEGATION_WALLS.items()):
            for f in sorted(glob.glob(os.path.join(proj, d, "uak-*"))):
                if os.path.basename(f).startswith("uak-director."):
                    continue
                problems += ["%s/%s: %s" % (d, os.path.basename(f), x) for x in _wall_problems(_frontmatter(f), walls)]
        check("4 walls (%s project): no specialist may delegate, in every agent with a field for it" % flavour,
              rc == 0 and not problems, problems[:20])
        if flavour == "bp":
            granted = [x for x in _items(_frontmatter(os.path.join(proj, ".github/agents/uak-code-reviewer.agent.md"))
                                         .get("tools", "")) if "ue_" in x]
            check("4 walls: a Blueprint-only project's reviewer gets the bridge's read-only editor tools (the check "
                  "above saw them)", bool(granted), granted)
        if rc == 0 and not problems:
            shutil.rmtree(proj, ignore_errors=True)


# ------------------------------------------------------------------------------------------------ 5 upgrade 5.5
def t_upgrade_55():
    if not OLD55:
        testpaths.skip("test56 5: upgrade from a 5.5 project: no 5.5 setup file (set UAK_OLD_RELEASES or UAK_OLD_5_5)")
        return
    proj, env = new_project("up55", "p4")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "bridge", "--allow-editor-config"],
                    bundle=OLD55)
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes"])
    a, v = answers_of(proj)
    check("5 upgrade from 5.5 (Perforce): keeps shared and prints the one line",
          rc == 0 and a.get("vcs_files") == "shared" and v.get("files") == "shared" and out.count(NEW_LINE) == 1 and
          "--vcs-files local" in out, out[-2500:])
    check("5 upgrade from 5.5: still shared behaviour (.p4ignore block kept, no .agentkit.p4ignore)",
          "agentkit-new" in read(os.path.join(proj, ".p4ignore")) and
          not os.path.exists(os.path.join(proj, ".agentkit.p4ignore")))
    rc, out = setup(proj, env, ["--yes"])
    check("5 upgrade: the line is printed once, not on the next run", rc == 0 and NEW_LINE not in out, out[-1500:])


# ------------------------------------------------------------------------------------------------ 6 switching
SHARED_ARGS = ["--yes", "--agents", "claude,cursor", "--editor-link", "bridge", "--allow-editor-config",
               "--vcs-files", "shared"]


def kit_tree(proj):
    return tree_hashes(proj, (".git", ".local", ".backup"))


def t_switch_p4_opened():
    """5.5-style: the shared setup opened every file for add (and the .uproject for edit) and nobody submitted."""
    proj, env = new_project("sw_opened", "p4s")
    if OLD55:                       # the real 5.5 setup (shared was its only mode)
        rc, out = setup(proj, env, SHARED_ARGS[:-2], bundle=OLD55)
    else:                           # without it, this release's shared mode opens the files the same way
        rc, out = setup(proj, env, SHARED_ARGS)
    d = depot(env)
    up = os.path.join(proj, "MyGame.uproject")
    check("6a 5.5 setup with the stateful fake: files opened for add, the .uproject for edit, nothing submitted",
          rc == 0 and d["opened"].get(up, {}).get("action") == "edit" and
          d["opened"].get(os.path.join(proj, "AGENTS.md"), {}).get("action") == "add", out[-1500:])
    snap = kit_tree(proj)
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"], noroot=True)
    revert = read(os.path.join(proj, "AgentKit", ".local", "revert.txt"))
    machine = json.loads(read(os.path.join(proj, "AgentKit", ".local", "machine.json"), "{}") or "{}")
    check("6a step 1 (#1): exit 0, nothing in the project changed, only read-only p4 queries",
          rc == 0 and kit_tree(proj) == snap and not only_queries(env), only_queries(env) + [out[-2000:]])
    check("6a step 1 (#1): prints `p4 -x revert.txt revert -k` for the files only opened, no delete -k for them",
          "step 1 of 2" in out and "revert -k" in out and "revert.txt" in out and
          os.path.join(proj, "AGENTS.md") in revert.splitlines() and "delete -k" not in out, out[-3000:] + revert[:300])
    check("6a step 1: the .uproject opened for edit is named, with `p4 revert` if nothing else changed in it",
          "MyGame.uproject is opened for edit" in out and "p4 revert" in out and "AgentKitBridge" in out, out[-3000:])
    check("6a step 1 (#11, #20): project.json untouched (5.5's, so shared), the request is in machine.json",
          answers_of(proj)[1].get("files") != "local" and answers_of(proj)[0].get("vcs_files") != "local" and
          machine.get("vcs_files_requested") == "local", machine)
    check("6a step 1: nothing was submitted, so the teammates paragraph is not shown", "Teammates" not in out,
          out[-2000:])
    # the human runs a. and reverts the .uproject (p4 revert restores the depot copy)
    p4(env, "-x", os.path.join(proj, "AgentKit", ".local", "revert.txt"), "revert", "-k")
    shutil.copyfile(os.path.join(TEMPLATE, "MyGame.uproject" + testpaths.FIXTURE_SUFFIX), up)
    p4(env, "revert", up)
    os.chmod(up, 0o444)
    up_md5 = md5(up)
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    a, v = answers_of(proj)
    machine = json.loads(read(os.path.join(proj, "AgentKit", ".local", "machine.json"), "{}") or "{}")
    check("6a step 2: the pending request is applied by a plain re-run (local saved, request cleared, no p4 open call)",
          rc == 0 and v.get("files") == "local" and a.get("vcs_files") == "local" and
          "vcs_files_requested" not in machine and not only_queries(env) and "step 2 of 2" in out,
          only_queries(env) + [out[-2500:]])
    check("6a step 2: kit files updated for local mode, .agentkit.p4ignore written, the shared .p4ignore (only "
          "AgentKit's, never submitted) removed, .uproject untouched",
          LOCAL_LINE in read(os.path.join(proj, "AGENTS.md")) and
          os.path.isfile(os.path.join(proj, ".agentkit.p4ignore")) and
          not os.path.exists(os.path.join(proj, ".p4ignore")) and md5(up) == up_md5, out[-2500:])


def t_switch_p4_depot():
    """Shared setup submitted and synced read-only; step 1 prints delete -k with a new changelist; after the human
    submits the removal, step 2 updates the read-only files (decided as a non-root user)."""
    proj, env = new_project("sw_depot", "p4s")
    rc, out = setup(proj, env, SHARED_ARGS)
    p4(env, "submit")
    up = os.path.join(proj, "MyGame.uproject")
    snap = kit_tree(proj)
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"], noroot=True)
    untrack = read(os.path.join(proj, "AgentKit", ".local", "untrack.txt"))
    flat = out.replace("\n", " ")
    check("6b step 1: exit 0, nothing changed, only read-only p4 queries (#11: project.json and manifest.json too)",
          rc == 0 and kit_tree(proj) == snap and not only_queries(env), only_queries(env) + [out[-1500:]])
    check("6b step 1 (#24): a new changelist, `p4 -x untrack.txt delete -k -c <number>`, submit that one only",
          "p4 change" in out and "delete -k -c <number>" in out and "never the default changelist" in flat and
          os.path.join(proj, "AgentKit") + os.sep + "..." in untrack.splitlines(), out[-3000:] + untrack[:400])
    check("6b step 1: the team files' entries are named (.uproject plugin entry, .p4ignore block), never in the list",
          "MyGame.uproject: plugin entry AgentKitBridge" in out and ".p4ignore: AgentKit's block" in out and
          "missing plugins" in out and os.path.join(proj, ".p4ignore") not in untrack.splitlines() and
          up not in untrack.splitlines(), out[-3000:] + untrack)
    check("6b step 1 (#19): teammates lose their copies incl. AgentKit/custom/, copy ue_agentkit_setup.cmd next to the "
          ".uproject and run it once; then run setup again here",
          "custom/ included" in flat and "ue_agentkit_setup.cmd next to the .uproject" in flat and
          "local is the default" in flat and "run setup again here" in flat, out[-3000:])
    # still waiting: a re-run without the flag repeats step 1 and changes nothing
    rc, out2 = setup(proj, env, ["--yes"], noroot=True)
    check("6b a re-run while the files are still in the depot repeats step 1", rc == 0 and "step 1 of 2" in out2 and
          kit_tree(proj) == snap, out2[-1500:])
    # the human: new changelist, delete -k, takes AgentKit's .uproject entry out, deletes .p4ignore, submits it
    n = new_change(env)
    p4(env, "-x", os.path.join(proj, "AgentKit", ".local", "untrack.txt"), "delete", "-k", "-c", n)
    p4(env, "edit", "-c", n, up)
    doc = json.loads(read(up))
    doc["Plugins"] = [x for x in doc.get("Plugins", []) if not x.get("Name", "").startswith("AgentKit")]
    with open(up, "w") as f:
        json.dump(doc, f, indent="\t")
    p4(env, "delete", "-c", n, os.path.join(proj, ".p4ignore"))
    p4(env, "submit", "-c", n)
    agents = os.path.join(proj, "AGENTS.md")
    check("6b after the submit the kit files are still here, read-only (delete -k)", os.path.isfile(agents) and
          not os.stat(agents).st_mode & 0o200)
    up_md5 = md5(up)
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    check("6b step 2 (#0, #12): read-only kit files are updated (fstat decides, never the read-only bit), no "
          "\"still in Perforce\" note, no skip line for a kit file",
          rc == 0 and "step 2 of 2" in out and LOCAL_LINE in read(agents) and os.stat(agents).st_mode & 0o200 and
          "still in Perforce" not in out and "? AgentKit/" not in out.replace("  ", " ") and
          "? AGENTS.md" not in out.replace("  ", " ") and answers_of(proj)[1].get("files") == "local" and
          not only_queries(env), out[-3000:])
    check("6b step 2: the .uproject the human edited is untouched", md5(up) == up_md5)
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    check("6b a third run changes nothing", rc == 0 and "create," not in out and " update" not in
          out.split("Notes")[0].split("Changes")[-1] and "AgentKit no longer manages" not in out, out[-2000:])
    # uak cl (#2): an edited .uproject goes in the changelist, never under "AgentKit's files, local"
    rc, st = uak(proj, env, "cl", "uproject task")
    p4(env, "edit", up)
    hook = json.dumps({"session_id": "s1", "cwd": proj, "agent_id": "a1", "agent_type": "uak-gameplay-engineer",
                       "tool_name": "Edit", "tool_input": {"file_path": up}, "tool_response": {}})
    subprocess.run([sys.executable, "-I", "-B", os.path.join(proj, "AgentKit", "tools", "uak.py"), "hook",
                    "post-tool", "--agent", "claude"], input=hook.encode(), cwd=proj, env=env,
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    # D9: even a uplugin entry in the manifest never makes the .uproject one of AgentKit's files
    man_path = os.path.join(proj, "AgentKit", "manifest.json")
    man = json.loads(read(man_path))
    man["entries"].append({"kind": "uplugin", "path": "MyGame.uproject", "name": "AgentKitBridge", "previous": None,
                           "owner": "editor"})
    with open(man_path, "w") as f:
        json.dump(man, f)
    rc, cl = uak(proj, env, "cl")
    local_part = cl.split("AgentKit's files, local")[1] if "AgentKit's files, local" in cl else ""
    rc2, cl2 = uak(proj, env, "cl", "--reopen", "MyGame.uproject")
    check("6b uak cl (#2, D9): an edited .uproject is never filed as AgentKit's local file; --reopen accepts it",
          "MyGame.uproject" in cl and "MyGame.uproject" not in local_part and rc2 == 0, cl + cl2)


def t_switch_p4_entries_remain():
    """#14: entries left in team files are re-checked; the ones still there are named once and dropped."""
    proj, env = new_project("sw_remain", "p4s")
    setup(proj, env, SHARED_ARGS)
    p4(env, "submit")
    setup(proj, env, ["--yes", "--vcs-files", "local"])
    n = new_change(env)
    p4(env, "-x", os.path.join(proj, "AgentKit", ".local", "untrack.txt"), "delete", "-k", "-c", n)
    p4(env, "submit", "-c", n)          # the .uproject entry and the .p4ignore block stay
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    man = read(os.path.join(proj, "AgentKit", "manifest.json"))
    check("6c step 2 with AgentKit's .uproject entry still there: named once as no longer managed, dropped from the "
          "manifest (#14, D2)",
          rc == 0 and "AgentKit no longer manages its entries" in out and
          "MyGame.uproject (plugin entry AgentKitBridge)" in out and "missing plugins" in out and
          '"uplugin"' not in man and '"MyGame.uproject"' not in man, out[-2500:])
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    check("6c the next run does not repeat it", rc == 0 and "AgentKit no longer manages" not in out and
          "? MyGame.uproject" not in out.replace("  ", " "), out[-1500:])
    # uninstall in local mode (D10): no p4 call that changes anything, the .uproject (in Perforce) untouched
    up_md5 = md5(os.path.join(proj, "MyGame.uproject"))
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--uninstall", "--yes", "--vcs-files", "shared"])
    check("6c local uninstall (D10): --vcs-files is not used, no p4 call that changes anything, .uproject untouched, "
          "kit files gone",
          rc == 0 and "is not used by --uninstall" in out and not only_queries(env) and
          md5(os.path.join(proj, "MyGame.uproject")) == up_md5 and not os.path.exists(os.path.join(proj, "AGENTS.md"))
          and not os.path.exists(os.path.join(proj, "AgentKit", "project.json")), only_queries(env) + [out[-2000:]])


def t_switch_p4_offline():
    """D3: shared -> local while Perforce cannot be asked changes nothing and says why."""
    proj, env = new_project("sw_offline", "p4s")
    setup(proj, env, SHARED_ARGS)
    p4(env, "submit")
    snap = tree_hashes(proj, (".git",))
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local", "--offline"])
    check("6d shared -> local offline: exit 0, nothing changed (no request saved), says it could not check and why",
          rc == 0 and tree_hashes(proj, (".git",)) == snap and "could not check whether AgentKit's files are in "
          "Perforce" in out and "--offline" in out and not p4_log(env) and "still in Perforce" not in out, out[-2000:])
    env2 = dict(env, P4_FAKE_MODE="offline")
    rc, out = setup(proj, env2, ["--yes", "--vcs-files", "local"])
    check("6d shared -> local with the server unreachable: the same, with p4's reason",
          rc == 0 and tree_hashes(proj, (".git",)) == snap and "could not check" in out and
          "cannot reach the server" in out, out[-2000:])


def t_p4_local_offline_rerun():
    """#4: a local re-run with Perforce offline or unreachable prints no untrack note and skips no kit file."""
    proj, env = new_project("p4_offline_rerun", "p4s")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    snap = kit_tree(proj)
    for label, extra, e in (("--offline", ["--offline"], env), ("unreachable", [], dict(env, P4_FAKE_MODE="offline"))):
        rc, out = setup(proj, e, ["--yes"] + extra, noroot=True)
        flat = out.replace("  ", " ")
        check("6e local re-run, Perforce %s (#4): no untrack note, no skip line for AgentKit's files, nothing changes"
              % label, rc == 0 and "still in Perforce" not in out and "untrack" not in out and
              "? AgentKit/" not in flat and "? AGENTS.md" not in flat and kit_tree(proj) == snap and
              "step 1" not in out, out[-2500:])


def t_mixed_p4():
    """D4 (#9): the last setup here was local and a teammate submitted a shared setup."""
    proj, env = new_project("mixed_p4", "p4s")
    setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    kit = [os.path.join(proj, "AGENTS.md"), os.path.join(proj, "AgentKit", "roles", "director.md"),
           os.path.join(proj, "AgentKit", "project.json")]
    depot_put(env, kit, have=False)
    snap = kit_tree(proj)
    rc, out = setup(proj, env, ["--yes"])
    check("6f mixed modes (D4, #9): nothing changed, says a teammate's shared setup, both ways out (not synced here: "
          "the removal runs where they are synced)",
          rc == 0 and kit_tree(proj) == snap and "in Perforce now" in out and "teammate's shared setup" in out and
          "--vcs-files shared" in out and "whoever submitted them runs setup there with --vcs-files local" in out and
          "cannot be mixed" in out and "This run changed nothing" in out and "still in Perforce" not in out,
          out[-2500:])
    depot_put(env, kit, have=True)
    rc, outs = setup(proj, env, ["--yes"])
    check("6f mixed modes, synced here: the step 1 commands (delete -k with a new changelist)",
          rc == 0 and "in Perforce now" in outs and "delete -k -c <number>" in outs and kit_tree(proj) == snap,
          outs[-2500:])
    depot_put(env, kit, have=False)
    # local -> shared now: the depot copies are not synced here, so setup asks for a sync first
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "shared"])
    check("6f then --vcs-files shared with the depot files not synced here: changes nothing, says to sync them",
          rc == 0 and kit_tree(proj) == snap and "sync -f" in out and not p4_calls(env, "add", "edit"), out[-1500:])
    # opened only (a reconcile while P4IGNORE was not set): revert -k
    proj, env = new_project("mixed_p4_opened", "p4s")
    setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    p4(env, "add", os.path.join(proj, "AGENTS.md"), os.path.join(proj, "AgentKit", "roles", "director.md"))
    rc, out = setup(proj, env, ["--yes"])
    check("6f files opened for add by a reconcile: revert -k, with the P4IGNORE advice; nothing changed",
          rc == 0 and "opened in Perforce on this computer" in out and "revert -k" in out and "P4IGNORE" in out,
          out[-1500:])


def t_local_to_shared_p4():
    """D5 (#6, #7, #10): local -> shared asks fstat; depot files get p4 edit, the rest p4 add."""
    proj, env = new_project("l2s_p4", "p4s")
    setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    director = os.path.join(proj, "AgentKit", "roles", "director.md")
    agents = os.path.join(proj, "AGENTS.md")
    depot_put(env, [director, agents], have=True)   # a teammate's identical files, synced here (p4 sync -k)
    before = set(os.path.join(d, n) for d, _ds, ns in os.walk(proj) for n in ns)
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "shared", "--delegation", "strict"], noroot=True)
    adds = [c.split()[-1] for c in p4_calls(env, "add")]
    edits = [c.split()[-1] for c in p4_calls(env, "edit")]
    import re
    m = re.search(r"setup opened (\d+) file\(s\) for add", out)
    # the note counts what share_local_files opened: the files the local setup had written (new files this run
    # creates are opened for add by the Writer itself)
    added_ok = len([p for p in adds if p in before and depot(env)["opened"].get(p, {}).get("action") == "add"])
    check("6g local -> shared: depot files changed through p4 edit (not add), the others opened for add",
          rc == 0 and director in edits and agents in edits and director not in adds and agents not in adds and
          any(p.endswith("qa-engineer.md") for p in adds) and
          any(p.endswith(os.path.join("AgentKit", "project.json")) for p in adds), (adds[:5], edits, out[-1500:]))
    check("6g the note counts the files really opened and says submit", m is not None and
          int(m.group(1)) == added_ok and "Submit them" in out, out[-1500:])
    # offline (#7): the files go in machine.json's unopened list and the next online run opens them
    proj, env = new_project("l2s_p4_offline", "p4s")
    setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes", "--offline", "--vcs-files", "shared"])
    unopened = json.loads(read(os.path.join(proj, "AgentKit", ".local", "machine.json"))).get("unopened", [])
    check("6g local -> shared offline (#7): no p4 call, AGENTS.md, a role and project.json in the unopened list, "
          "the note says submit", rc == 0 and not p4_log(env) and "AGENTS.md" in unopened and
          "AgentKit/roles/director.md" in unopened and "AgentKit/project.json" in unopened and "submit" in out,
          (unopened[:6], out[-1500:]))
    rc, out = setup(proj, env, ["--yes"])
    adds = [c.split()[-1] for c in p4_calls(env, "add")]
    check("6g the next online run opens them for add", rc == 0 and
          any(a.endswith(os.path.join("roles", "director.md")) for a in adds) and
          any(a.endswith(os.path.join("AgentKit", "project.json")) for a in adds), (adds[:6], out[-1200:]))


def t_switch_p4():
    proj, env = new_project("switch_p4", "p4")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "bridge", "--allow-editor-config",
                                "--vcs-files", "shared"])
    # everything setup wrote is now in the depot (the static fake's fstat.txt)
    with open(os.path.join(env["P4_FAKE_DIR"], "fstat.txt"), "w") as f:
        for d, _dirs, files in os.walk(proj):
            for n in files:
                f.write("... clientFile %s\n... headAction add\n\n" % os.path.join(d, n))
    snap = tree_hashes(proj, (".git", ".local"))
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"])
    # 5.6 review (#11, #20): step 1 changes nothing at all, project.json and manifest.json included
    check("6 p4 shared -> local: step 1, exit 0, no p4 open call, no project file changed (state files included)",
          rc == 0 and not p4_opens(env) and tree_hashes(proj, (".git", ".local")) == snap, p4_opens(env)[:10] +
          [out[-1500:]])
    # local -> shared on a project that was local: opens the kit files for add, no p4 delete of the local list
    proj, env = new_project("switch_p4_back", "p4")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "shared"])
    log = p4_log(env)
    check("6 p4 local -> shared: kit files opened for add (project.json too), .agentkit.p4ignore removed without p4",
          rc == 0 and any(c[0] == "add" and c[-1].endswith("director.md") for c in log) and
          any(c[0] == "add" and c[-1].endswith("project.json") for c in log) and
          not any(c[0] == "delete" for c in log) and not os.path.exists(os.path.join(proj, ".agentkit.p4ignore")) and
          "agentkit-new" in read(os.path.join(proj, ".p4ignore")), [" ".join(c) for c in log][:8] + [out[-1500:]])


def t_switch_git():
    proj, env = new_project("switch_git", "git")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude,cursor", "--editor-link", "none", "--vcs-files", "shared"])
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "agentkit shared")
    gi = md5(os.path.join(proj, ".gitignore"))
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"])
    _r, status = git(proj, "status", "--porcelain")
    # 5.6 review (#11, #20): step 1 changes nothing, so `git status` stays clean (no M on project.json/manifest.json)
    check("6 git shared -> local: step 1, `git status` clean (state files untouched), .gitignore untouched",
          rc == 0 and status.strip() == "" and md5(os.path.join(proj, ".gitignore")) == gi and "step 1 of 2" in out and
          answers_of(proj)[1].get("files") == "shared", status + out[-1500:])
    line = [x for x in out.splitlines() if "rm -r --cached --ignore-unmatch --pathspec-from-file" in x]
    check("6 git shared -> local: prints the git rm --cached command, the .gitignore block for the same commit",
          bool(line) and ".gitignore: AgentKit's block" in out, out[-2500:])
    if not line:
        return
    cmd = line[0].strip()
    import shlex
    parts = shlex.split(cmd)
    rc1, o1 = git(proj, *parts[3:]) if parts[:2] == ["git", "-C"] else (1, cmd)
    git(proj, "commit", "-qm", "agentkit local")
    rc2, out2 = setup(proj, env, ["--yes"])
    _r, status = git(proj, "status", "--porcelain", "--untracked-files=all")
    _r, files = git(proj, "ls-files")
    check("6 git: after the printed command and a commit, a plain re-run finishes the switch (step 2), git sees none "
          "of the kit", rc1 == 0 and rc2 == 0 and "step 2 of 2" in out2 and
          status.strip() == "" and
          "AgentKit/" not in files and "AGENTS.md" not in files and
          answers_of(proj)[1].get("files") == "local" and
          os.path.isfile(os.path.join(proj, "AgentKit", "roles", "director.md")), o1 + status + out2[-1500:])
    check("6 git step 2: the .gitignore block (still committed) is named once as no longer managed",
          "AgentKit no longer manages its entries" in out2 and ".gitignore (AgentKit's block" in out2, out2[-2000:])


def t_switch_git_no_cli():
    """D3: shared -> local in a git repository with no git command on PATH: nothing changes, it says why."""
    proj, env = new_project("switch_git_nocli", "git")
    setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none", "--vcs-files", "shared"])
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "agentkit shared")
    empty = os.path.join(WORK, "empty_path")
    os.makedirs(empty, exist_ok=True)
    rc, out = setup(proj, dict(env, PATH=empty), ["--yes", "--vcs-files", "local"])
    _r, status = git(proj, "status", "--porcelain", "--untracked-files=all")
    check("6h git without a git CLI, shared -> local (D3, #5): nothing changed, could not check (git not on PATH)",
          rc == 0 and status.strip() == "" and "could not check whether AgentKit's files are in git" in out and
          "git was not found on PATH" in out and answers_of(proj)[1].get("files") == "shared", status + out[-1500:])


def t_uninstall_mixed_p4():
    """D10: a local uninstall leaves files in version control alone (state files included) and says which."""
    proj, env = new_project("uninstall_mixed", "p4s")
    setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    kept = [os.path.join(proj, "AGENTS.md"), os.path.join(proj, "AgentKit", "project.json")]
    depot_put(env, kept, have=True)
    before = dict((p, md5(p)) for p in kept)
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--uninstall", "--yes"])
    check("6i local uninstall with AGENTS.md and project.json in the depot: both left as they are, said why; the other "
          "kit files removed; no p4 call that changes anything",
          rc == 0 and before == dict((p, md5(p)) for p in kept if os.path.exists(p)) and
          not os.path.exists(os.path.join(proj, "AgentKit", "roles", "director.md")) and
          "never deletes or changes a file in version control" in out and "AgentKit/project.json" in out and
          not only_queries(env), only_queries(env) + [out[-2000:]])


def t_versioned_team_files_git():
    """D6, D7 (#15, #16): the team's AGENTS.md, CLAUDE.md and .claude/settings.json are committed."""
    proj, env = new_project("team_git")
    with open(os.path.join(proj, "AGENTS.md"), "w") as f:
        f.write("# Team guide\n\nTeam rules.\n")
    with open(os.path.join(proj, "CLAUDE.md"), "w") as f:
        f.write("# Team Claude notes\n")
    os.makedirs(os.path.join(proj, ".claude"))
    with open(os.path.join(proj, ".claude", "settings.json"), "w") as f:
        f.write('{"permissions": {"allow": ["Bash(ls:*)"]}}\n')
    git(proj, "init", "-q", ".")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "init")
    team = dict((p, md5(os.path.join(proj, p))) for p in ("AGENTS.md", "CLAUDE.md", ".claude/settings.json"))
    rc, out = setup(proj, env, ["--yes", "--agents", "claude,codex,cursor,copilot", "--editor-link", "none"])
    guide = read(os.path.join(proj, "AgentKit", "AGENTS.local.md"))
    rule = read(os.path.join(proj, ".claude", "rules", "agentkit-guide.md"))
    local = json.loads(read(os.path.join(proj, ".claude", "settings.local.json"), "{}") or "{}")
    _r, status = git(proj, "status", "--porcelain", "--untracked-files=all")
    flat = out.replace("\n", " ")
    check("7a git: team AGENTS.md, CLAUDE.md, .claude/settings.json byte-identical, `git status` clean",
          rc == 0 and team == dict((p, md5(os.path.join(proj, p))) for p in team) and status.strip() == "",
          status + out[-2000:])
    check("7a D6: AgentKit's root guide is in AgentKit/AGENTS.local.md, and reaches Claude Code through "
          ".claude/rules/agentkit-guide.md (CLAUDE.md is the team's)",
          "guide for AI coding agents" in guide and "guide for AI coding agents" in rule and
          "Claude Code specifics" in rule and "@AGENTS.md" not in rule, guide[:300] + rule[:300])
    check("7a D6: Copilot's own instruction file points at AgentKit/AGENTS.local.md; the note names the agents that "
          "read only the team's AGENTS.md; no @AGENTS.md suggestion",
          "AgentKit/AGENTS.local.md" in read(os.path.join(proj, ".github", "copilot-instructions.md")) and
          "went to AgentKit/AGENTS.local.md" in flat and "read only the team's AGENTS.md" not in flat
          # review round 2 #12: Cursor's session-start hook is installed, so it names the local guide itself
          # (9.9: Codex has a session-start hook too, so no agent of this project is left to be told by hand)
          and "OpenAI Codex, Cursor are told to read it first by their session-start hooks" in flat
          and "@AGENTS.md" not in out and "CLAUDE.local.md" not in out, out[-3000:])
    check("7a D6: the agent text names AgentKit/AGENTS.local.md as the guide (digest, footer)",
          "`AgentKit/AGENTS.local.md` has them in full" in read(os.path.join(proj, "AgentKit", "tools", "digest.md"))
          and "`AgentKit/AGENTS.local.md`" in read(os.path.join(proj, ".claude", "agents", "uak-qa-engineer.md")))
    deny = (local.get("permissions") or {}).get("deny") or []
    check("7a D7: Claude Code's hooks and permission entries are in .claude/settings.local.json (listed in the local "
          "ignore list), the note says installed for Claude Code",
          "PreToolUse" in (local.get("hooks") or {}) and "Edit(.claude/settings.local.json)" in deny and
          "Edit(**/*.uasset)" in deny and "/.claude/settings.local.json" in
          read(os.path.join(proj, ".git", "info", "exclude")) and "Tool hooks installed for Claude Code" in out and
          "settings.local.json" in rule, json.dumps(local)[:500] + out[-1500:])
    rc, doc = uak(proj, env, "doctor")
    check("7a uak doctor finds Claude's hooks in settings.local.json", "installed for claude (.claude/settings.local.json)"
          in doc, doc[-2000:])
    # a team AGENTS.md but no CLAUDE.md: AgentKit's own CLAUDE.md imports both
    proj, env = new_project("team_git2")
    with open(os.path.join(proj, "AGENTS.md"), "w") as f:
        f.write("# Team guide\n")
    git(proj, "init", "-q", ".")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "init")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    claude = read(os.path.join(proj, "CLAUDE.md"))
    check("7b D6: no team CLAUDE.md: AgentKit's CLAUDE.md imports the team's AGENTS.md and AgentKit/AGENTS.local.md",
          rc == 0 and "@AGENTS.md\n@AgentKit/AGENTS.local.md" in claude and
          not os.path.exists(os.path.join(proj, ".claude", "rules", "agentkit-guide.md")), claude[:300])
    # a committed team CLAUDE.md that imports @AGENTS.md, no team AGENTS.md: AgentKit writes AGENTS.md, and the rule
    # carries only Claude Code's part (the guide arrives through the team's import)
    proj, env = new_project("team_git4")
    with open(os.path.join(proj, "CLAUDE.md"), "w") as f:
        f.write("@AGENTS.md\n# Team Claude notes\n")
    git(proj, "init", "-q", ".")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "init")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    rule = read(os.path.join(proj, ".claude", "rules", "agentkit-guide.md"))
    check("7e D6: the team CLAUDE.md imports @AGENTS.md: AGENTS.md gets AgentKit's block, the rule carries only the "
          "Claude Code part",
          rc == 0 and "agentkit:begin" in read(os.path.join(proj, "AGENTS.md")) and "Claude Code specifics" in rule and
          "guide for AI coding agents" not in rule and "`@AGENTS.md` line" in out, rule[:400] + out[-1500:])
    # a committed .cursor/hooks.json: hooks NOT installed for Cursor, doctor says why
    proj, env = new_project("team_git3")
    os.makedirs(os.path.join(proj, ".cursor"))
    with open(os.path.join(proj, ".cursor", "hooks.json"), "w") as f:
        f.write('{"version": 1, "hooks": {}}\n')
    git(proj, "init", "-q", ".")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "init")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude,cursor", "--editor-link", "none"])
    flat = out.replace("\n", " ")
    check("7c D7: a committed .cursor/hooks.json: hooks NOT installed for Cursor (it says why), installed for Claude",
          rc == 0 and "Tool hooks NOT installed for Cursor: its settings file .cursor/hooks.json is in git" in flat and
          "Tool hooks installed for Claude Code:" in flat and "Tool hooks installed for Claude Code, Cursor" not in flat,
          out[-2500:])
    rc, doc = uak(proj, env, "doctor")
    check("7c uak doctor: hooks NOT installed for cursor because the file is in version control, not \"Re-run\"",
          "NOT installed for cursor (.cursor/hooks.json)" in doc and "Re-run AgentKit setup (Regenerate)" not in doc,
          doc[-2500:])


def t_versioned_team_files_p4():
    """D6 under Perforce: the team's AGENTS.md and CLAUDE.md (which imports @AGENTS.md) are in the depot."""
    proj, env = new_project("team_p4", "p4s")
    os.makedirs(os.path.join(proj, ".claude"))
    for name, text in (("AGENTS.md", "# Team guide\n"), ("CLAUDE.md", "@AGENTS.md\n# Team Claude notes\n"),
                       (".claude/settings.json", '{"permissions": {"allow": ["Bash(ls:*)"]}}\n')):
        path = os.path.join(proj, *name.split("/"))
        with open(path, "w") as f:
            f.write(text)
        depot_put(env, [path])
    team = dict((p, md5(os.path.join(proj, p))) for p in ("AGENTS.md", "CLAUDE.md", ".claude/settings.json"))
    rc, out = setup(proj, env, ["--yes", "--agents", "claude,gemini", "--editor-link", "none"], noroot=True)
    rule = read(os.path.join(proj, ".claude", "rules", "agentkit-guide.md"))
    # 6.0: Gemini CLI has a session-start hook too, so its hook names the local guide (before: the owner had to)
    check("7d Perforce: team AGENTS.md and CLAUDE.md in the depot are untouched; the guide reaches Claude through the "
          "rule (the team CLAUDE.md's @AGENTS.md would only load the team's AGENTS.md); Gemini is told by its "
          "session-start hook",
          rc == 0 and team == dict((p, md5(os.path.join(proj, p))) for p in team) and not only_queries(env) and
          "guide for AI coding agents" in rule and
          "Gemini CLI is told to read it first by its session-start hook" in out.replace("\n", " ") and
          "SessionStart" in read(os.path.join(proj, ".gemini", "settings.json"))
          and "/.claude/settings.local.json" in read(os.path.join(proj, ".agentkit.p4ignore")) and
          "PreToolUse" in read(os.path.join(proj, ".claude", "settings.local.json")) and
          "Tool hooks installed for Claude Code" in out, out[-2500:])


# ------------------------------------------------------------------------------------------------ 3b Plastic local
def t_plastic_local():
    proj, env = new_project("plastic_local")
    os.makedirs(os.path.join(proj, ".plastic"))
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    conf = read(os.path.join(proj, "ignore.conf"))
    check("3b Plastic local: a private ignore.conf lists the kit and itself; no cm call is needed",
          rc == 0 and answers_of(proj)[1].get("files") == "local" and "agentkit-local" in conf and
          "/AgentKit" in conf.splitlines() and "/ignore.conf" in conf.splitlines(), conf[:600] + out[-1000:])
    check("3b Plastic local: root AGENTS.md says check in", LOCAL_LINE + " check them in" in
          read(os.path.join(proj, "AGENTS.md")))
    snap = kit_tree(proj)
    rc, out = setup(proj, env, ["--yes"])
    flat = out.replace("  ", " ")
    check("3b Plastic local re-run (#4): no untrack note, no skip line for AgentKit's files, nothing changes",
          rc == 0 and "still in Plastic" not in out and "cm remove" not in out and "? AgentKit/" not in flat and
          "? ignore.conf" not in flat and kit_tree(proj) == snap, out[-2000:])
    proj, env = new_project("plastic_own_conf")
    os.makedirs(os.path.join(proj, ".plastic"))
    with open(os.path.join(proj, "ignore.conf"), "w") as f:
        f.write("Binaries\nIntermediate\n")
    before = md5(os.path.join(proj, "ignore.conf"))
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    check("3b Plastic local: an ignore.conf AgentKit did not create (maybe versioned) is left alone, with a skip line",
          rc == 0 and md5(os.path.join(proj, "ignore.conf")) == before and "? ignore.conf" in out.replace("  ", " ")
          and "/AgentKit" in read(os.path.join(proj, "AgentKit", ".local", "plastic-ignore-lines.txt")) and
          "plastic-ignore-lines.txt to it" in out, out[-1500:])


def t_plastic_switch():
    """D3 (#5): Plastic cannot be asked; shared -> local is step 1 for AgentKit's existing files, confirmed later."""
    proj, env = new_project("plastic_switch")
    os.makedirs(os.path.join(proj, ".plastic"))
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none", "--vcs-files", "shared"])
    snap = kit_tree(proj)
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"])
    flat = out.replace("\n", " ")
    check("3c Plastic shared -> local (#5): step 1 changes nothing (ignore.conf and AGENTS.md included), prints cm "
          "remove --nodisk for AgentKit's files and the ignore.conf block for the same check-in",
          rc == 0 and kit_tree(proj) == snap and "step 1 of 2" in out and 'cm remove --nodisk ' in out and
          '"AgentKit"' in out and
          '"AGENTS.md"' in out and "ignore.conf: AgentKit's block" in out and "--vcs-files local" in flat and
          answers_of(proj)[1].get("files") == "shared", out[-3000:])
    rc, out = setup(proj, env, ["--yes"])
    check("3c a --yes re-run without the flag cannot confirm: step 1 again, nothing changed",
          rc == 0 and "step 1 of 2" in out and kit_tree(proj) == snap, out[-1500:])
    rc, out = setup_pty(proj, env, ["--vcs-files", "local"])
    check("3c an interactive run asks \"Did you check in the removal?\" (default No): step 1 again",
          "Did you check in the removal" in out and "step 1 of 2" in out and kit_tree(proj) == snap, out[-1500:])
    conf = md5(os.path.join(proj, "ignore.conf"))
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"])
    check("3c (review #10) the same `--yes --vcs-files local` again does not count as the yes: step 1 again",
          rc == 0 and "step 1 of 2" in out and kit_tree(proj) == snap and "--removal-checked-in" in out, out[-1500:])
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local", "--removal-checked-in"])
    check("3c --yes --vcs-files local --removal-checked-in confirms: step 2, local saved, AGENTS.md updated, the "
          "shared ignore.conf (maybe in Plastic) left alone, its lines handed over",
          rc == 0 and "step 2 of 2" in out and answers_of(proj)[1].get("files") == "local" and
          LOCAL_LINE in read(os.path.join(proj, "AGENTS.md")) and md5(os.path.join(proj, "ignore.conf")) == conf and
          "plastic-ignore-lines.txt" in out, out[-2500:])


def t_doctor_p4ignore():
    """D8 (#3, #8, #13, #17, #18): the whole P4IGNORE value is built first and quoted inside the command; the user's
    entries are kept as written; a value from the environment or the P4CONFIG file is changed where it is set."""
    proj, env = new_project("p4ignore_hint", "p4s")
    sep = ";" if os.name == "nt" else ":"
    glob_ign = os.path.join(WORK, "global.p4ignore")
    rc, out = setup(proj, dict(env, P4_FAKE_SET_P4IGNORE=glob_ign), ["--yes", "--agents", "claude",
                                                                     "--editor-link", "none"])
    check("8 setup keeps the registry P4IGNORE entry as written (an absolute path) and quotes the whole value",
          'p4 set "P4IGNORE=%s%s.agentkit.p4ignore"' % (glob_ign, sep) in out, out[-1500:])
    cases = [
        ("unset", env, 'Run `p4 set "P4IGNORE=.p4ignore%s.agentkit.p4ignore"` once, in a ' % sep),
        ("registry", dict(env, P4_FAKE_SET_P4IGNORE=glob_ign),
         'Run `p4 set "P4IGNORE=%s%s.agentkit.p4ignore"` once, in a ' % (glob_ign, sep)),
        ("environment", dict(env, P4IGNORE=".p4ignore"),
         "Set the P4IGNORE environment variable to `.p4ignore%s.agentkit.p4ignore`" % sep),
    ]
    for label, e, want in cases:
        rc, doc = uak(proj, e, "doctor")
        check("8 uak doctor P4IGNORE hint, %s: %s" % (label, want), want in doc and "does not name" in doc,
              doc[-1500:])
    with open(os.path.join(proj, ".p4config"), "a") as f:
        f.write("P4IGNORE=.p4ignore\n")
    env = dict(env, P4CONFIG=".p4config")       # p4 reads the file only when P4CONFIG names it (review #22)
    rc, doc = uak(proj, env, "doctor")
    want = "Change the P4IGNORE line in %s to `P4IGNORE=.p4ignore%s.agentkit.p4ignore`" % (
        os.path.join(proj, ".p4config"), sep)
    check("8 uak doctor P4IGNORE hint, P4CONFIG file: change that line", want in doc, doc[-1500:])
    rc, doc = uak(proj, dict(env, P4IGNORE=".p4ignore%s.agentkit.p4ignore" % sep), "doctor")
    check("8 uak doctor: the P4CONFIG file wins over the environment, as in p4", "does not name" in doc, doc[-800:])


# ------------------------------------------------------------------------------------------------ 7 answers / flag
def t_answers_flag():
    proj, env = new_project("ans_git", "git")
    path = os.path.join(WORK, "ans_shared.json")
    with open(path, "w") as f:
        json.dump({"vcs_files": "shared"}, f)
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none", "--answers", path])
    check("7 --answers {\"vcs_files\": \"shared\"} on a new git setup gives shared",
          rc == 0 and answers_of(proj)[0].get("vcs_files") == "shared" and
          "agentkit-new" in read(os.path.join(proj, ".gitignore")), out[-1500:])
    bad = os.path.join(WORK, "ans_bad.json")
    with open(bad, "w") as f:
        json.dump({"vcs_files": "maybe"}, f)
    rc, out = setup(proj, env, ["--yes", "--answers", bad])
    check("7 --answers with an unknown vcs_files value stops with exit 3", rc == 3 and "vcs_files" in out, out[-800:])
    rc, out = setup(proj, env, ["--vcs-files", "local"])        # a flag alone applies without the menu
    check("7 --vcs-files local switches a shared project (flag applies without questions)",
          rc == 0 and answers_of(proj)[0].get("vcs_files") == "local", out[-1500:])
    p = subprocess.run([sys.executable, "-I", BUNDLE, "--help"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    check("7 --help documents --vcs-files", b"--vcs-files {local,shared}" in p.stdout)


# ------------------------------------------------------------------------------------------------ review round 2 (A)
def t2a_pty(proj, env, data, extra=(), engine=E57):
    """An interactive run (stdin is a terminal) fed `data`; with the stateful fake p4 it runs as a non-root user."""
    import pty
    pre = [sys.executable, "-I", "-X", "utf8"]
    if env.get("P4_FAKE_STATEFUL") == "1":
        shim = os.path.join(WORK, "noroot.py")
        if not os.path.isfile(shim):
            with open(shim, "w") as f:
                f.write(NOROOT)
        pre.append(shim)
    master, slave = pty.openpty()
    proc = subprocess.Popen(pre + [BUNDLE, "--project", proj, "--engine", engine] + list(extra), cwd=WORK, stdin=slave,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    os.close(slave)
    os.write(master, data)
    out = proc.communicate(timeout=600)[0].decode("utf-8", "replace")
    os.close(master)
    return proc.returncode, out


def t2a_depot_edit(env, fn):
    data = depot(env)
    for k in ("files", "have", "opened", "changes", "content"):
        data.setdefault(k, {})
    fn(data)
    with open(os.path.join(env["P4_FAKE_DIR"], "depot.json"), "w") as f:
        json.dump(data, f)


def t2a_letters(out):
    """The step letters step 1 printed, in order."""
    import re
    return [m.group(1) for m in re.finditer(r"(?m)^  ([a-z])\. ", out)]


def t2a_shared_then_step1(name, args=None):
    """A shared setup submitted to the stateful fake, then step 1 of the switch to local files."""
    proj, env = new_project(name, "p4s")
    setup(proj, env, args or SHARED_ARGS)
    p4(env, "submit")
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"], noroot=True)
    return proj, env, rc, out


def t2a_git_subfolder():
    """#0: the project is a subfolder of the git repository and agents open in the project folder: step 1's git rm
    runs from the repository's top folder (below it, --pathspec-from-file refuses to run) and works as printed."""
    import shlex
    repo = os.path.join(WORK, "git_sub_repo")
    os.makedirs(repo)
    proj = os.path.join(repo, "MyGame")
    testpaths.copy_fixture(TEMPLATE, proj)
    with open(os.path.join(repo, "README.md"), "w") as f:
        f.write("repo\n")
    git(repo, "init", "-q", ".")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    env = dict(os.environ)
    ans = os.path.join(WORK, "t2a_ws_dot.json")
    with open(ans, "w") as f:
        json.dump({"workspace": "."}, f)
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none", "--vcs-files", "shared",
                                "--answers", ans])
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "agentkit shared")
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"])
    line = [x for x in out.splitlines() if "--pathspec-from-file" in x]
    letters = t2a_letters(out)
    check("2a #0 git, project in a subfolder of the repository: step 1 runs git rm from the top folder; #27 the steps "
          "are lettered a, b, ... with no gap", rc == 0 and bool(line) and ('-C "%s"' % repo) in line[0] and
          letters and letters == [chr(ord("a") + i) for i in range(len(letters))], out[-2500:])
    if not line:
        return
    parts = shlex.split(line[0].strip())
    rc1, o1 = git(repo, *parts[3:])
    git(repo, "commit", "-qm", "agentkit local")
    rc2, out2 = setup(proj, env, ["--yes"])
    _r, files = git(repo, "ls-files")
    check("2a #0 the printed command works as printed and the next run finishes the switch",
          rc1 == 0 and rc2 == 0 and "step 2 of 2" in out2 and "MyGame/AgentKit/" not in files and
          "MyGame/AGENTS.md" not in files, o1 + out2[-1500:])


def t2a_menu_uninstall_pending():
    """#1: the re-run menu's Uninstall while a switch to local files waits follows the last applied setup (shared:
    p4 delete), as --uninstall does."""
    proj, env, rc, out = t2a_shared_then_step1("t2a_menu_unin")
    director = os.path.join(proj, "AgentKit", "roles", "director.md")
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = t2a_pty(proj, env, b"5\ny\ny\n")
    deletes = p4_calls(env, "delete")
    check("2a #1 menu Uninstall during a waiting switch: a shared uninstall (p4 delete), not a local one",
          rc == 0 and any(c.endswith("director.md") for c in deletes) and not os.path.exists(director) and
          "left as it is" not in out and "Uninstall" in out, deletes[:5] + [out[-2000:]])


def t2a_cancel_after_submit():
    """#2: --vcs-files shared after step 1's removal was submitted is a cancel: AgentKit's files are opened for add
    again, and a shared uninstall in that state removes them without p4."""
    proj, env, rc, out = t2a_shared_then_step1("t2a_cancel")
    untrack = os.path.join(proj, "AgentKit", ".local", "untrack.txt")
    n = new_change(env)
    p4(env, "-x", untrack, "delete", "-k", "-c", n)
    p4(env, "submit", "-c", n)
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "shared"], noroot=True)
    agents = os.path.join(proj, "AGENTS.md")
    director = os.path.join(proj, "AgentKit", "roles", "director.md")
    opened = depot(env).get("opened", {})
    machine = json.loads(read(os.path.join(proj, "AgentKit", ".local", "machine.json"), "{}") or "{}")
    flat = out.replace("\n", " ")
    check("2a #2 cancel after the removal was submitted: kit files (state files too) opened for add again, says "
          "cancelled and submit, request cleared, no p4 edit warning",
          rc == 0 and opened.get(agents, {}).get("action") == "add" and
          opened.get(director, {}).get("action") == "add" and
          opened.get(os.path.join(proj, "AgentKit", "project.json"), {}).get("action") == "add" and
          "switch to local files was cancelled" in flat and "Submit them so teammates get them back" in flat and
          answers_of(proj)[1].get("files") == "shared" and "vcs_files_requested" not in machine and
          "could not be opened" not in flat and "without being opened" not in flat, out[-2500:])
    # the same window, an uninstall instead: files no longer in the depot are removed without p4
    proj, env, rc, out = t2a_shared_then_step1("t2a_cancel_unin")
    n = new_change(env)
    p4(env, "-x", os.path.join(proj, "AgentKit", ".local", "untrack.txt"), "delete", "-k", "-c", n)
    p4(env, "submit", "-c", n)
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--uninstall", "--yes"], noroot=True)
    kit_calls = [c for c in p4_calls(env, "delete", "edit", "revert", "add")
                 if os.path.join(proj, "AgentKit") in c or c.endswith("AGENTS.md")]
    check("2a #2 shared uninstall while the switch waits and the removal was submitted: AgentKit's files removed "
          "without p4, no \"written or deleted without being opened\" note",
          rc == 0 and not kit_calls and not os.path.exists(os.path.join(proj, "AGENTS.md")) and
          not os.path.exists(os.path.join(proj, "AgentKit", "roles", "director.md")) and
          "without being opened" not in out, kit_calls[:5] + [out[-2000:]])


def t2a_pending_delete():
    """#3, #23: the removal opened for delete in changelist N but not submitted: step 1 names N and says submit it;
    nothing of it goes in a revert or delete list; the p4 commands say where to run them."""
    proj, env, rc, out = t2a_shared_then_step1("t2a_pending")
    check("2a #23 Perforce step 1 says where to run the p4 commands (a command prompt in the workspace, P4V's Open "
          "Command Window Here)", ("Run the p4 commands below in a command prompt in %s" % proj) in out and
          "Open Command Window Here" in out, out[-2500:])
    n = new_change(env)
    p4(env, "-x", os.path.join(proj, "AgentKit", ".local", "untrack.txt"), "delete", "-k", "-c", n)
    snap = kit_tree(proj)
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    flat = out.replace("\n", " ")
    letters = t2a_letters(out)
    check("2a #3 re-run before the submit: says the files wait in changelist %s, submit it; no revert -k, no new "
          "delete -k; nothing changed; #27 steps a, b, ... with no gap" % n,
          rc == 0 and ("opened for delete in changelist %s, waiting for submit" % n) in flat and
          ("submit changelist %s only" % n) in flat and "revert -k" not in out and "delete -k" not in out and
          kit_tree(proj) == snap and letters == [chr(ord("a") + i) for i in range(len(letters))], out[-2500:])
    p4(env, "submit", "-c", n)
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    check("2a #3 after submitting that changelist, the next run finishes the switch", rc == 0 and "step 2 of 2" in out,
          out[-1500:])


def t2a_nonascii_p4():
    """#4, #20: a workspace path with a non-ASCII letter: the fstat query, the step 1 lists and the switch work."""
    proj, env, rc, out = t2a_shared_then_step1("Jürgen_p4")
    untrack = os.path.join(proj, "AgentKit", ".local", "untrack.txt")
    raw = open(untrack, "rb").read() if os.path.isfile(untrack) else b""
    check("2a #4 non-ASCII workspace path: step 1 (the depot files were found), the list holds the path",
          rc == 0 and "step 1 of 2" in out and os.path.join(proj, "AgentKit").encode("utf-8") in raw, out[-2000:])
    n = new_change(env)
    p4(env, "-x", untrack, "delete", "-k", "-c", n)
    p4(env, "submit", "-c", n)
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    check("2a #4 non-ASCII workspace path: the printed delete -k worked, step 2 finishes", rc == 0 and
          "step 2 of 2" in out, out[-1500:])


def t2a_import_vcs():
    sys.path.insert(0, os.path.join(SRC, "src"))
    for name in list(sys.modules):
        if name == "agentkit" or name.startswith("agentkit."):
            del sys.modules[name]
    from agentkit import util as u, vcs as v
    return u, v


def t2a_fake_env(fake, extra):
    saved = dict(os.environ)
    binp = os.path.join(fake, "bin")
    os.makedirs(binp, exist_ok=True)
    with open(os.path.join(binp, "p4"), "w") as f:
        f.write('#!/bin/sh\nexec "%s" -I "%s" "$@"\n' % (sys.executable, FAKEP4))
    os.chmod(os.path.join(binp, "p4"), 0o755)
    os.environ.update(PATH=binp + os.pathsep + saved.get("PATH", ""), P4_FAKE_DIR=fake,
                      P4_FAKE_LOG=os.path.join(fake, "p4.log"), P4_FAKE_MODE="online")
    for k in ("P4CONFIG", "P4CHARSET", "P4IGNORE", "P4_FAKE_ENCODING", "P4_FAKE_CASE"):
        os.environ.pop(k, None)
    os.environ.update(extra)
    return saved


def t2a_p4_windows_encoding():
    """#4, #20: on Windows p4 reads and prints paths in the ANSI code page unless P4CHARSET says utf8: setup encodes
    and decodes them so (simulated: a fake p4 that speaks cp1252, the code page given as cp1252)."""
    u, v = t2a_import_vcs()
    ws = os.path.join(WORK, "Jörg_ws")
    os.makedirs(ws)
    agents = os.path.join(ws, "AGENTS.md")
    with open(agents, "w") as f:
        f.write("# Team\n")
    fake = os.path.join(WORK, "t2a_enc_p4")
    os.makedirs(fake)
    with open(os.path.join(fake, "depot.json"), "w") as f:
        json.dump({"files": {agents: {"rev": 1, "action": "add"}}, "have": {agents: 1}}, f)
    saved = t2a_fake_env(fake, {"P4_FAKE_ENCODING": "cp1252"})
    win, ansi = u.IS_WINDOWS, v.ansi_encoding
    try:
        u.IS_WINDOWS = True
        v.ansi_encoding = lambda: "cp1252"
        v._SET_CACHE.clear()
        states, why = v.p4_states(ws, ["AGENTS.md", "CLAUDE.md"], ["AgentKit/"])
        listing = v.encode_p4_list([agents], v.p4_encoding(ws))
        v.ansi_encoding = lambda: "utf-8"        # what 5.6 before this fix sent: the fake (cp1252) finds nothing
        v._SET_CACHE.clear()
        before = v.p4_states(ws, ["AGENTS.md"], [])[0]
        v.ansi_encoding = lambda: "cp1252"
        os.environ["P4CHARSET"] = "utf8"
        v._SET_CACHE.clear()
        utf8 = v.p4_encoding(ws)
    finally:
        u.IS_WINDOWS, v.ansi_encoding = win, ansi
        os.environ.clear()
        os.environ.update(saved)
        v._SET_CACHE.clear()
    check("2a #4/#20 Windows (simulated): paths go to p4 in the ANSI code page and its answer is read in it; the -x "
          "lists too; P4CHARSET=utf8 means UTF-8",
          states is not None and states.get("AGENTS.md", {}).get("depot") and "CLAUDE.md" not in states and
          listing == (agents + "\n").encode("cp1252") and utf8 == "utf-8" and not before, (states, why, before, utf8))


def t2a_case_insensitive():
    """#21: fstat answers in the depot's spelling; on Windows (and for a case-insensitive server) it is matched to the
    spelling setup asked for."""
    u, v = t2a_import_vcs()
    ws = os.path.join(WORK, "t2a_case_ws")
    os.makedirs(os.path.join(ws, "config"))
    depot_path = os.path.join(ws, "config", "AGENTS.md")
    with open(depot_path, "w") as f:
        f.write("# Team\n")
    kit = os.path.join(ws, "agentkit", "roles", "director.md")
    fake = os.path.join(WORK, "t2a_case_p4")
    os.makedirs(fake)
    with open(os.path.join(fake, "depot.json"), "w") as f:
        json.dump({"files": {depot_path: {"rev": 1, "action": "add"}, kit: {"rev": 1, "action": "add"}},
                   "have": {depot_path: 1, kit: 1}}, f)
    saved = t2a_fake_env(fake, {"P4_FAKE_CASE": "insensitive"})
    win, ansi = u.IS_WINDOWS, v.ansi_encoding
    try:
        u.IS_WINDOWS = True
        v.ansi_encoding = lambda: "utf-8"       # "mbcs" exists on Windows only
        v._SET_CACHE.clear()
        on_win = v.p4_states(ws, ["Config/AGENTS.md"], ["AgentKit/"])[0]
        u.IS_WINDOWS = False
        v._SET_CACHE.clear()
        server = v.p4_states(ws, ["Config/AGENTS.md"], ["AgentKit/"])[0]
    finally:
        u.IS_WINDOWS, v.ansi_encoding = win, ansi
        os.environ.clear()
        os.environ.update(saved)
        v._SET_CACHE.clear()
    check("2a #21 fstat's depot spelling (config/, agentkit/) is matched to the asked one (Config/AGENTS.md, "
          "AgentKit/...) on Windows and for a case-insensitive server",
          on_win is not None and "Config/AGENTS.md" in on_win and "AgentKit/roles/director.md" in on_win and
          server is not None and "Config/AGENTS.md" in server and "AgentKit/roles/director.md" in server,
          (on_win, server))


def t2a_interrupted_share():
    """#5: Ctrl+C during the `p4 add` loop of local -> shared: the files not yet opened are in machine.json's
    unopened list, the next run opens them, and the list then empties (it is not re-added on every run)."""
    proj, env = new_project("t2a_intr", "p4s")
    setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    rc, out = setup(proj, dict(env, P4_FAKE_INTERRUPT_ADD="20"), ["--yes", "--vcs-files", "shared"], noroot=True)
    unopened = json.loads(read(os.path.join(proj, "AgentKit", ".local", "machine.json"), "{}") or "{}").get(
        "unopened", [])
    still = [r for r in unopened if os.path.join(proj, *r.split("/")) not in depot(env).get("opened", {})]
    check("2a #5 interrupted local -> shared: cancelled, project.json shared, the rest is in machine.json's unopened",
          rc == 130 and answers_of(proj)[1].get("files") == "shared" and len(still) > 10, (rc, len(still),
                                                                                         out[-1500:]))
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    opened = depot(env).get("opened", {})
    left = json.loads(read(os.path.join(proj, "AgentKit", ".local", "machine.json"), "{}") or "{}").get("unopened")
    check("2a #5 the next run opens them for add and the list is empty afterwards; no teammate notice",
          rc == 0 and all(opened.get(os.path.join(proj, *r.split("/")), {}).get("action") == "add" for r in still) and
          left == [] and "came from a teammate" not in out, (left, out[-1500:]))
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    check("2a #5 a third run adds nothing again", rc == 0 and not p4_calls(env, "add"), p4_calls(env, "add")[:5])


def t2a_step1_unsynced():
    """#6: a teammate's file in AgentKit's folder that is not synced here: step 1 syncs it first (so delete -k takes
    it and the owner keeps a copy); after the printed steps the switch finishes instead of repeating step 1."""
    proj, env = new_project("t2a_unsynced", "p4s")
    setup(proj, env, SHARED_ARGS)
    p4(env, "submit")
    role = os.path.join(proj, "AgentKit", "custom", "roles", "level-designer.md")
    t2a_depot_edit(env, lambda d: (d["files"].__setitem__(role, {"rev": 1, "action": "add"}),
                                   d["content"].__setitem__(role, "# Level designer\n")))
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"], noroot=True)
    sync = os.path.join(proj, "AgentKit", ".local", "sync.txt")
    check("2a #6 step 1 with a depot file not synced here: a sync step before the delete, the file in its list",
          rc == 0 and ("p4 -x \"%s\" sync" % sync) in out and role in read(sync).splitlines() and
          out.index("sync.txt") < out.index("delete -k"), out[-3000:])
    p4(env, "-x", sync, "sync")
    n = new_change(env)
    p4(env, "-x", os.path.join(proj, "AgentKit", ".local", "untrack.txt"), "delete", "-k", "-c", n)
    p4(env, "submit", "-c", n)
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    check("2a #6 after the printed steps the switch finishes; the teammate's file is kept here",
          rc == 0 and "step 2 of 2" in out and read(role) == "# Level designer\n", out[-2000:])


def t2a_team_content():
    """#7, #14, #31: files AgentKit created that also hold the team's own entries stay in Perforce (step c: remove
    only AgentKit's entries); step d names AgentKit's files the team changed; #18, #26: after step 2 AgentKit's files
    are writable."""
    proj, env = new_project("t2a_team_content", "p4s")
    setup(proj, env, SHARED_ARGS)
    p4(env, "submit")
    settings = os.path.join(proj, ".claude", "settings.json")
    agents = os.path.join(proj, "AGENTS.md")
    director = os.path.join(proj, "AgentKit", "roles", "director.md")
    p4(env, "edit", settings, agents, director)
    data = json.loads(read(settings))
    data["env"] = {"TEAM": "1"}
    with open(settings, "w") as f:
        json.dump(data, f, indent=2)
    with open(agents, "a") as f:
        f.write("\n## Team notes\nOur own rules.\n")
    with open(director, "a") as f:
        f.write("\nTeam change.\n")
    p4(env, "submit")
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"], noroot=True)
    untrack = read(os.path.join(proj, "AgentKit", ".local", "untrack.txt")).splitlines()
    flat = out.replace("\n", " ")
    check("2a #14/#7 step 1: .claude/settings.json and AGENTS.md (team entries beside AgentKit's) stay out of the "
          "untrack list and are listed to keep, with only AgentKit's entries removed",
          rc == 0 and settings not in untrack and agents not in untrack and
          ".claude/settings.json: AgentKit's entries" in flat and "AGENTS.md: AgentKit's block" in flat and
          "keep the file, remove only AgentKit's entries" in flat, out[-3500:] + str(untrack[:8]))
    check("2a #31 step d names AgentKit's file the team changed (its removal deletes the team's change for everyone)",
          "AgentKit/roles/director.md (your team changed it)" in flat, out[-2500:])
    team = dict((p, md5(p)) for p in (settings, agents))
    n = new_change(env)
    p4(env, "-x", os.path.join(proj, "AgentKit", ".local", "untrack.txt"), "delete", "-k", "-c", n)
    p4(env, "submit", "-c", n)
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    notes = os.path.join(proj, "AgentKit", "custom", "notes.md")
    check("2a #14 step 2 finishes; the team's files stay as they are (AgentKit's guide goes to AGENTS.local.md)",
          rc == 0 and "step 2 of 2" in out and team == dict((p, md5(p)) for p in team) and
          os.path.isfile(os.path.join(proj, "AgentKit", "AGENTS.local.md")), out[-2500:])
    check("2a #18/#26 after step 2 AgentKit's own files are writable again (custom/notes.md), and the run says so",
          os.stat(notes).st_mode & 0o200 and os.stat(director).st_mode & 0o200 and
          "of AgentKit's own files writable" in out, out[-2000:])


def t2a_unsynced_output():
    """#8: a team file in the depot that is not synced here yet (.mcp.json, AGENTS.md) is never created over."""
    proj, env = new_project("t2a_unsynced_out", "p4s")
    mcp = os.path.join(proj, ".mcp.json")
    agents = os.path.join(proj, "AGENTS.md")

    def put(d):
        for p, text in ((mcp, '{"mcpServers": {"team": {"command": "x"}}}\n'), (agents, "# Team guide\n")):
            d["files"][p] = {"rev": 1, "action": "add"}
            d["content"][p] = text
    t2a_depot_edit(env, put)
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "bridge", "--allow-editor-config"],
                    noroot=True)
    flat = out.replace("  ", " ")
    check("2a #8 depot files not synced here: not created (skip line says not synced yet); the guide goes to "
          "AgentKit/AGENTS.local.md",
          rc == 0 and not os.path.exists(mcp) and not os.path.exists(agents) and "? .mcp.json" in flat and
          "not synced on this computer yet" in out and os.path.isfile(os.path.join(proj, "AgentKit", "AGENTS.local.md")),
          out[-2500:])


def t2a_uninstall_keeps_manifest():
    """#9: a local uninstall never rewrites a manifest.json that is in Perforce."""
    proj, env = new_project("t2a_unin_manifest", "p4s")
    setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    kept = [os.path.join(proj, "AgentKit", "project.json"), os.path.join(proj, "AgentKit", "manifest.json")]
    depot_put(env, kept, have=True)
    before = dict((p, md5(p)) for p in kept)
    rc, out = setup(proj, env, ["--uninstall", "--yes"], noroot=True)
    check("2a #9 local uninstall: manifest.json in the depot is byte-identical and still read-only",
          rc == 0 and before == dict((p, md5(p)) for p in kept if os.path.exists(p)) and
          not os.stat(kept[1]).st_mode & 0o200, out[-2000:])


def t2a_team_guide_after_local():
    """#11: the team commits / submits its own AGENTS.md or CLAUDE.md after a local setup created one here: not a
    mixed-modes stop; AgentKit leaves it alone and its guide moves to AgentKit/AGENTS.local.md (or the rule)."""
    proj, env = new_project("t2a_team_after_git", "git")
    setup(proj, env, ["--yes", "--agents", "claude,codex", "--editor-link", "none"])
    with open(os.path.join(proj, "AGENTS.md"), "w") as f:     # what the pull of the team's commit leaves here
        f.write("# Team guide\n")
    git(proj, "add", "-f", "AGENTS.md")
    git(proj, "commit", "-qm", "team guide")
    rc, out = setup(proj, env, ["--yes"])
    guide = read(os.path.join(proj, "AgentKit", "AGENTS.local.md"))
    check("2a #11 git: a team AGENTS.md committed after a local setup: no mixed-modes stop, AGENTS.md left alone, "
          "AgentKit's guide in AgentKit/AGENTS.local.md, one note",
          rc == 0 and "in git now" not in out and read(os.path.join(proj, "AGENTS.md")) == "# Team guide\n" and
          "guide for AI coding agents" in guide and "AgentKit had created AGENTS.md" in out, out[-2500:])
    proj, env = new_project("t2a_team_after_p4", "p4s")
    setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    claude = os.path.join(proj, "CLAUDE.md")
    mine = md5(claude)
    t2a_depot_edit(env, lambda d: (d["files"].__setitem__(claude, {"rev": 1, "action": "add"}),
                                   d["content"].__setitem__(claude, "# Team Claude notes\n")))
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    flat = out.replace("\n", " ")
    check("2a #11 Perforce: a team CLAUDE.md submitted, not synced here: no mixed-modes stop, the local copy is left "
          "alone, the guide reaches Claude through the rule, the note says to `p4 sync -f` it",
          rc == 0 and "in Perforce now" not in out and md5(claude) == mine and
          os.path.isfile(os.path.join(proj, ".claude", "rules", "agentkit-guide.md")) and "p4 sync -f" in flat and
          "AgentKit had created CLAUDE.md" in flat, out[-2500:])


def t2a_wrong_client():
    """#19: p4 answers "not under client's root" (p4 uses another workspace): cannot ask, never "nothing is in
    Perforce"; the reason names the workspace and P4CLIENT / P4CONFIG."""
    proj, env = new_project("t2a_wrong_client", "p4s")
    setup(proj, env, SHARED_ARGS)
    p4(env, "submit")
    wrap = os.path.join(WORK, "t2a_wrong_bin")
    os.makedirs(wrap, exist_ok=True)
    with open(os.path.join(wrap, "p4"), "w") as f:
        f.write('#!/bin/sh\nfor a in "$@"; do if [ "$a" = fstat ]; then cat > /dev/null; echo "$@" >> "$P4_FAKE_LOG"; '
                'echo "Path \'$PWD/AGENTS.md\' is not under client\'s root \'/old/ws\'." >&2; exit 1; fi; done\n'
                'exec "%s" -I "%s" "$@"\n' % (sys.executable, FAKEP4))
    os.chmod(os.path.join(wrap, "p4"), 0o755)
    env2 = dict(env, PATH=wrap + os.pathsep + env["PATH"], P4_FAKE_CLIENT="old_ws", P4_FAKE_ROOT="/old/ws")
    snap = kit_tree(proj)
    rc, out = setup(proj, env2, ["--yes", "--vcs-files", "local"], noroot=True)
    flat = out.replace("\n", " ")
    check("2a #19 wrong p4 workspace: the switch is refused (cannot check), nothing changed, the reason names the "
          "workspace and P4CLIENT/P4CONFIG",
          rc == 0 and "Not switched to local files" in out and kit_tree(proj) == snap and "old_ws" in flat and
          "P4CLIENT" in flat and "step 2 of 2" not in out, out[-2000:])
    proj, env = new_project("t2a_wrong_client2", "p4s")
    agents = os.path.join(proj, "AGENTS.md")
    with open(agents, "w") as f:
        f.write("# Team guide\n")
    depot_put(env, [agents])
    before = md5(agents)
    env2 = dict(env, PATH=wrap + os.pathsep + env["PATH"], P4_FAKE_CLIENT="old_ws", P4_FAKE_ROOT="/old/ws")
    rc, out = setup(proj, env2, ["--yes", "--agents", "claude", "--editor-link", "none"], noroot=True)
    check("2a #19 wrong p4 workspace, new local setup: the team AGENTS.md is left alone (a guess, never \"not in "
          "Perforce\")", rc == 0 and md5(agents) == before and
          os.path.isfile(os.path.join(proj, "AgentKit", "AGENTS.local.md")), out[-2000:])


def t2a_p4config_source():
    """#22: where P4IGNORE comes from is p4's own answer: a p4config.txt p4 does not read (P4CONFIG unset) is never
    named; a P4CONFIG set in the registry (`p4 set`) names the file p4 does read."""
    proj, env = new_project("t2a_p4config", "p4s")
    setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    with open(os.path.join(proj, "p4config.txt"), "w") as f:
        f.write("P4IGNORE=.p4ignore\n")
    rc, doc = uak(proj, env, "doctor")
    rc2, out = setup(proj, env, ["--yes"])
    sep = ";" if os.name == "nt" else ":"
    check("2a #22 P4CONFIG unset: a p4config.txt p4 never reads is not named (uak doctor and setup say `p4 set`)",
          "p4config.txt" not in doc and ('Run `p4 set "P4IGNORE=.p4ignore%s.agentkit.p4ignore"`' % sep) in doc and
          "p4config.txt" not in out, doc[-1500:] + out[-1000:])
    cfg = os.path.join(proj, "p4.cfg")
    with open(cfg, "w") as f:
        f.write("P4IGNORE=.p4ignore\n")
    env2 = dict(env, P4_FAKE_SET_P4CONFIG="p4.cfg")
    rc, doc = uak(proj, env2, "doctor")
    rc2, out = setup(proj, env2, ["--yes"])
    check("2a #22 P4CONFIG set in the registry: uak doctor and setup name that file",
          ("Change the P4IGNORE line in %s" % cfg) in doc and ("change the P4IGNORE line in %s" % cfg) in out,
          doc[-1500:] + out[-1000:])


def t2a_step2_plugin_now():
    """#30: step 2 with AgentKit's .uproject plugin entry still there: remove it now (the plugin folders already left
    Perforce, so teammates' editors miss them)."""
    proj, env, rc, out = t2a_shared_then_step1("t2a_plugin_now")
    n = new_change(env)
    p4(env, "-x", os.path.join(proj, "AgentKit", ".local", "untrack.txt"), "delete", "-k", "-c", n)
    p4(env, "submit", "-c", n)
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    flat = out.replace("\n", " ")
    check("2a #30 step 2: the leftover .uproject plugin entry is to be removed now, not once nobody uses the shared "
          "setup", rc == 0 and "Remove the .uproject plugin entry (AgentKitBridge) now" in flat and
          "missing plugins" in flat, out[-2500:])


def t2a_git_teammate_shares():
    """#24, #25: git, this computer local; a teammate commits a shared setup. Before the pull, --vcs-files shared
    says pull instead of "add and commit"; after the pull (which replaces the local copies), setup says what
    happened, where the copy of custom/ is, and removes local mode's leftovers."""
    import re
    a = os.path.join(WORK, "t2a_tm_a")
    testpaths.copy_fixture(TEMPLATE, a)
    git(a, "-c", "init.defaultBranch=main", "init", "-q", ".")
    git(a, "add", "-A")
    git(a, "commit", "-qm", "init")
    origin = os.path.join(WORK, "t2a_tm_origin.git")
    subprocess.run(["git", "clone", "-q", "--bare", a, origin], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    git(a, "remote", "add", "origin", origin)
    git(a, "fetch", "-q", "origin")
    git(a, "branch", "-q", "-u", "origin/main")
    b = os.path.join(WORK, "t2a_tm_b")
    subprocess.run(["git", "clone", "-q", origin, b], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    env = dict(os.environ)
    setup(a, env, ["--yes", "--agents", "claude", "--editor-link", "none"])         # A: local
    notes = os.path.join(a, "AgentKit", "custom", "notes.md")
    with open(notes, "a") as f:
        f.write("\n- my local lesson\n")
    setup(a, env, ["--yes"])
    setup(b, env, ["--yes", "--agents", "claude", "--editor-link", "none", "--vcs-files", "shared"])   # B: shared
    git(b, "add", "-A")
    git(b, "commit", "-qm", "agentkit shared")
    git(b, "push", "-q", "origin", "HEAD:main")
    git(a, "fetch", "-q", "origin")
    snap = kit_tree(a)
    rc, out = setup(a, env, ["--yes", "--vcs-files", "shared"])
    check("2a #24 git: --vcs-files shared before pulling a teammate's shared commit: changed nothing, says pull "
          "(never \"add and commit\")",
          rc == 0 and "already shared in git" in out and "add and commit" not in out and kit_tree(a) == snap and
          "Do not add or commit" in out, out[-2000:])
    rc_pull, pulled = git(a, "pull", "-q", "--no-rebase", "origin", "main")
    rc, out = setup(a, env, ["--yes"])
    exclude = read(os.path.join(a, ".git", "info", "exclude"))
    local = read(os.path.join(a, ".claude", "settings.local.json"))
    copy = read(os.path.join(a, "AgentKit", ".local", "last-local", "custom", "notes.md"))
    check("2a #25 after the pull: setup says a teammate's shared setup replaced the local files (custom/ included) "
          "and where the copy is; the copy holds the local note",
          rc_pull == 0 and rc == 0 and "came from a teammate's shared setup" in out and "AgentKit/custom/ included" in
          out and "last-local" in out and "my local lesson" in copy, pulled + out[-2500:])
    check("2a #24 the shared run removed local mode's leftovers: the agentkit-local block in .git/info/exclude and "
          "AgentKit's hooks in .claude/settings.local.json",
          "agentkit-local" not in exclude and "PreToolUse" not in local and
          not os.path.exists(os.path.join(a, ".claude", "rules", "agentkit-guide.md")), exclude + local[:300] +
          out[-1500:])
    rc, out = setup(a, env, ["--yes"])
    check("2a #25 the notice is shown once", rc == 0 and "came from a teammate" not in out, out[-1000:])


# ------------------------------------------------------------------------------------------------ review round 2 (B)
def t2b_hook(proj, env, args, payload):
    """Run the project's uak with `payload` (JSON) on stdin, as a host runs a hook."""
    p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", os.path.join(proj, "AgentKit", "tools", "uak.py")]
                       + list(args), cwd=proj, input=json.dumps(payload).encode("utf-8"), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, env=env, timeout=120)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def t2b_json(text):
    try:
        return json.loads(text.strip().splitlines()[-1]) if text.strip() else {}
    except (ValueError, IndexError):
        return {}


def t2b_team_git(name, files):
    """A git project whose team files ({path: text}) are committed (personal files too: `git add -f`)."""
    proj, env = new_project(name)
    for rel, text in files.items():
        path = os.path.join(proj, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
    git(proj, "init", "-q", ".")
    git(proj, "add", "-A")
    git(proj, "add", "-f", *files)
    git(proj, "commit", "-qm", "init")
    return proj, env


def t2b_edit_denied(proj, env, rel):
    rc, out = t2b_hook(proj, env, ["hook", "pre-tool", "--agent", "claude"],
                       {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(proj, *rel.split("/"))},
                        "cwd": proj})
    return (t2b_json(out).get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"


def t2b_guide_runtime():
    """#12 #16 #17: with a committed team AGENTS.md the session-start and compaction texts name
    AgentKit/AGENTS.local.md and say to read it first, Cursor is told by its session-start hook (only while its hooks
    are installed), the specialists' "Always on" line names the local guide, and the hooks deny edits to it."""
    proj, env = t2b_team_git("t2b_guide", {"AGENTS.md": "# Team guide\n", "CLAUDE.md": "# Team Claude notes\n"})
    rc, out = setup(proj, env, ["--yes", "--agents", "claude,codex,cursor", "--editor-link", "none"])
    flat = out.replace("\n", " ")
    _rc, start = t2b_hook(proj, env, ["hook", "session-start", "--agent", "cursor", "--cursor-event", "sessionStart"],
                          {"source": "startup"})
    ctx = t2b_json(start).get("additional_context", "")
    check("2b #12 session-start (Cursor): names AgentKit/AGENTS.local.md as AgentKit's guide and says to read it first",
          rc == 0 and "AgentKit's guide for this project is AgentKit/AGENTS.local.md" in ctx and "read it first" in ctx
          and "Read AGENTS.md" not in ctx, start[-1500:] + out[-1500:])
    _rc, comp = t2b_hook(proj, env, ["hook", "session-start", "--agent", "claude"], {"source": "compact"})
    text = (t2b_json(comp).get("hookSpecificOutput") or {}).get("additionalContext", "")
    check("2b #12 compaction reminder: \"Full rules: AgentKit/AGENTS.local.md\", never the team's AGENTS.md",
          "Full rules: AgentKit/AGENTS.local.md." in text and "Full rules: AGENTS.md" not in text and
          "re-read `AgentKit/AGENTS.local.md`" in text, comp[-1500:])
    check("2b #12 the D6 note: Cursor and (9.9) Codex are told by their session-start hooks; no agent must be told "
          "by hand", "OpenAI Codex, Cursor are told to read it first by their session-start hooks" in flat and
          "read only the team's AGENTS.md" not in flat, out[-2500:])
    roles = [read(os.path.join(proj, ".claude", "agents", "uak-qa-engineer.md")),
             read(os.path.join(proj, "AgentKit", "roles", "gameplay-engineer.md")),
             read(os.path.join(proj, ".codex", "agents", "uak-gameplay-engineer.toml"))]
    check("2b #17 the specialists' Always on line names AgentKit/AGENTS.local.md (agent files and playbooks)",
          all("Always on (in `AgentKit/AGENTS.local.md`" in r and "in the root `AGENTS.md`" not in r for r in roles),
          [r[-900:] for r in roles])
    check("2b #16 the hooks deny edits to AgentKit/AGENTS.local.md (and AgentKit/README.md), not AgentKit/custom/",
          t2b_edit_denied(proj, env, "AgentKit/AGENTS.local.md") and t2b_edit_denied(proj, env, "AgentKit/README.md")
          and not t2b_edit_denied(proj, env, "AgentKit/custom/notes.md"))
    check("2b #16 AgentKit/README.md: project knowledge never goes in AGENTS.local.md (setup regenerates it)",
          # 6.0: this project has Claude Code, Cursor and Codex. 9.9: all three have hooks now, so the sentence
          # names no agent (it named Claude Code and Cursor while Codex had none)
          "Not in `AGENTS.local.md`: setup regenerates it, and the hooks deny edits to it." in
          read(os.path.join(proj, "AgentKit", "README.md")))
    rc, out = setup(proj, env, ["--yes", "--no-hooks"])
    flat = out.replace("\n", " ")
    check("2b #12 with --no-hooks Cursor gets no session-start hook: the note lists it with the agents to tell",
          rc == 0 and "read only the team's AGENTS.md: OpenAI Codex, Cursor." in flat and
          "session-start hook" not in flat, out[-2500:])
    # no team AGENTS.md: the guide is AGENTS.md, as before
    proj, env = new_project("t2b_guide_own", "git")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude,cursor", "--editor-link", "none"])
    _rc, start = t2b_hook(proj, env, ["hook", "session-start", "--agent", "cursor", "--cursor-event", "sessionStart"],
                          {"source": "startup"})
    _rc, comp = t2b_hook(proj, env, ["hook", "session-start", "--agent", "claude"], {"source": "compact"})
    text = (t2b_json(comp).get("hookSpecificOutput") or {}).get("additionalContext", "")
    check("2b #12 without a team AGENTS.md: session start says \"Read AGENTS.md\", the reminder \"Full rules: "
          "AGENTS.md\", the Always on line names the root AGENTS.md",
          rc == 0 and "Read AGENTS.md and" in start and "AGENTS.local.md" not in start and
          "Full rules: AGENTS.md." in text and "Always on (in the root `AGENTS.md`" in
          read(os.path.join(proj, ".claude", "agents", "uak-qa-engineer.md")), start[-800:] + text[-500:])


def t2b_folder_rules():
    """#13: a committed team Source/AGENTS.md: AgentKit's C++ folder rules go to AgentKit/folders/Source.AGENTS.md,
    which the guide, OpenCode's instructions and setup's note name; the team's file is not changed."""
    proj, env = t2b_team_git("t2b_folders", {"AGENTS.md": "# Team guide\n", "Source/AGENTS.md": "# Team C++ notes\n"})
    before = md5(os.path.join(proj, "Source", "AGENTS.md"))
    rc, out = setup(proj, env, ["--yes", "--agents", "codex,opencode,copilot", "--editor-link", "none"])
    flat = out.replace("\n", " ")
    local = read(os.path.join(proj, "AgentKit", "folders", "Source.AGENTS.md"))
    guide = read(os.path.join(proj, "AgentKit", "AGENTS.local.md"))
    oc = json.loads(read(os.path.join(proj, "opencode.json"), "{}") or "{}").get("instructions") or []
    _r, status = git(proj, "status", "--porcelain", "--untracked-files=all")
    check("2b #13 the team's Source/AGENTS.md is unchanged; AgentKit's C++ rules are in "
          "AgentKit/folders/Source.AGENTS.md; `git status` stays clean",
          rc == 0 and md5(os.path.join(proj, "Source", "AGENTS.md")) == before and
          "# Source/: rules for agents working in this folder" in local and "UPROPERTY" in local and
          "Your team's Source/AGENTS.md is in version control" in local and status.strip() == "",
          status + local[:400] + out[-1500:])
    check("2b #13 the guide and OpenCode's instructions name the local folder file, not the team's Source/AGENTS.md",
          "- `AgentKit/folders/Source.AGENTS.md`: C++ rules for `Source/` (and its own `AGENTS.md`)" in guide and
          "- `Source/AGENTS.md`:" not in guide and "AgentKit/folders/Source.AGENTS.md" in oc and
          "Source/AGENTS.md" not in oc and "AgentKit's rules for folders whose `AGENTS.md` is the team's are in "
          "`AgentKit/folders/`" in read(os.path.join(proj, ".github", "copilot-instructions.md")),
          [l for l in guide.splitlines() if "AGENTS.md`:" in l] + oc)
    check("2b #13 setup's note says where the folder rules went (not in the generic left-alone note)",
          "Your team's Source/AGENTS.md is in git, so AgentKit's folder rules for it went to "
          "AgentKit/folders/Source.AGENTS.md (on this computer only), and AgentKit's guide points there." in flat and
          not any("Left alone because" in l and "Source/AGENTS.md" in l for l in out.splitlines()), out[-2500:])
    snap = kit_tree(proj)
    rc, out = setup(proj, env, ["--yes"])
    check("2b #13 a re-run changes nothing; the hooks deny edits to AgentKit/folders/",
          rc == 0 and kit_tree(proj) == snap and t2b_edit_denied(proj, env, "AgentKit/folders/Source.AGENTS.md"),
          out[-1500:])
    # shared files: AgentKit's block goes into the team's Source/AGENTS.md as in 5.5, no AgentKit/folders/
    proj, env = t2b_team_git("t2b_folders_sh", {"Source/AGENTS.md": "# Team C++ notes\n"})
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "shared", "--agents", "codex", "--editor-link", "none"])
    check("2b #13 shared files: the block goes into the team's Source/AGENTS.md, no AgentKit/folders/",
          rc == 0 and "agentkit:begin" in read(os.path.join(proj, "Source", "AGENTS.md")) and
          not os.path.exists(os.path.join(proj, "AgentKit", "folders")) and
          "- `Source/AGENTS.md`: C++ rules" in read(os.path.join(proj, "AGENTS.md")), out[-1500:])


def t2b_claude_settings_versioned():
    """#15: .claude/settings.local.json in version control: Claude's text says its deny list and hooks are NOT
    installed instead of describing them."""
    proj, env = t2b_team_git("t2b_cls", {".claude/settings.local.json": '{"permissions": {"allow": ["Bash(ls)"]}}\n'})
    rc, out = setup(proj, env, ["--yes", "--agents", "claude,codex", "--editor-link", "none"])
    claude = read(os.path.join(proj, "CLAUDE.md"))
    skill = read(os.path.join(proj, ".claude", "skills", "report", "SKILL.md"))
    check("2b #15 CLAUDE.md says AgentKit's deny list and hooks are NOT installed (the settings file is in version "
          "control) and no longer describes them; the report skill names no permissions at all (7.8)",
          rc == 0 and "Tool hooks NOT installed for Claude Code" in out and
          "AgentKit's deny list and hooks are NOT installed for Claude Code here" in claude and
          "denies reads of build products" not in claude and "Hooks in `" not in claude and
          "uak report" in skill.replace("tools/uak", "uak") and "visualize" not in skill and
          "allow" not in skill.lower(), claude + out[-1500:])
    proj, env = new_project("t2b_cls_ok", "git")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    claude = read(os.path.join(proj, "CLAUDE.md"))
    check("2b #15 settings.local.json not versioned: CLAUDE.md still names its deny list and hooks",
          rc == 0 and "`.claude/settings.local.json` denies reads of build products" in claude and
          "Hooks in `.claude/settings.local.json`" in claude and "NOT installed" not in claude, claude)


def t2b_texts():
    """#28 #29 #32 #26: the local-files line names AgentKit's folder and the ignore list (never "the agent folders"),
    the wizard's local option and team sentence, the bridge note's teammates clause, the read-only exception."""
    proj, env = new_project("t2b_texts", "git")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude,codex", "--editor-link", "bridge",
                                "--allow-editor-config"])
    root = read(os.path.join(proj, "AGENTS.md"))
    footer = read(os.path.join(proj, ".claude", "agents", "uak-qa-engineer.md"))
    digest = read(os.path.join(proj, "AgentKit", "tools", "digest.md"))
    check("2b #28 the local-files line names the AgentKit folder and the list in .git/info/exclude, never \"the agent "
          "folders\"; footer and digest say other files in .claude/, .github/ are project files",
          rc == 0 and "AgentKit's files (the AgentKit folder and the others listed in `.git/info/exclude`) stay local: "
          "never add or commit them" in root and "agent folders" not in root and
          all("the agent files listed in `.git/info/exclude`) stay on this computer" in t and "the agent folders" not in t
              and "Other files in `.claude/`, `.github/`, `.vscode/` and such folders are project files as usual." in t
              for t in (footer, digest)), root[:1500])
    check("2b #32 local: the bridge note says teammates get nothing from version control (no idle plugin)",
          "teammates get nothing from version control (the plugin folder stays on this computer)" in out and
          "idle plugin" not in out, out[-3000:])
    proj, env = new_project("t2b_texts_sh", "git")
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "shared", "--agents", "claude", "--editor-link", "bridge",
                                "--allow-editor-config"])
    check("2b #32 shared: the bridge note keeps \"teammates who just sync the project get an idle plugin\"",
          rc == 0 and "teammates who just sync the project get an idle plugin" in out and
          "teammates get nothing" not in out, out[-2000:])
    proj, env = new_project("t2b_wizard", "git")
    rc, out = setup_pty(proj, env)
    flat = " ".join(out.split())
    check("2b #29 the wizard's local option says AgentKit/custom/ notes stay on this computer; with git the team "
          "sentence says a shared commit replaces local files on the next pull",
          rc == 0 and "your AgentKit/custom/ notes and roles stay on this computer too" in flat and
          "a teammate's shared commit replaces local AgentKit files on the next pull" in flat, out[-3000:])
    proj, env = new_project("t2b_p4_rule", "p4")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    rule = read(os.path.join(proj, "AgentKit", "rules", "vcs-perforce.md"))
    check("2b #26 Perforce local: the rule says a read-only AgentKit file is a leftover (run setup again, never p4 edit)",
          rc == 0 and "AgentKit's own files are the exception: they are not in Perforce" in rule and
          "the agent files listed in `.agentkit.p4ignore`" in read(os.path.join(proj, "AgentKit", "tools", "digest.md")),
          rule[-1500:])


def t2b_docs():
    """Docs halves of #14/#31, #23, #24/#25, #26: AgentKit/README.md per version control and mode, and the release
    docs next to the setup file (QUICKSTART, README, CHANGELOG)."""
    proj, env = new_project("t2b_doc_git", "git")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    rd = read(os.path.join(proj, "AgentKit", "README.md"))
    check("2b #25 git local README: a shared commit replaces local files on the next pull, custom/ included; #24 "
          "teammates copy custom/, pull and run setup once",
          rc == 0 and "a teammate's shared commit replaces your local AgentKit files on your next pull without a "
          "warning, `custom/` included" in rd and "they pull and run setup once" in rd and
          "follow what it prints" not in rd, rd[:4000])
    proj, env = new_project("t2b_doc_p4", "p4")
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "shared", "--agents", "claude", "--editor-link", "none"])
    rd = read(os.path.join(proj, "AgentKit", "README.md"))
    check("2b #23 #26 #14 Perforce shared README (shared -> local): the folder to run p4 in, the writable files after "
          "the switch, a created file with team entries stays a team file",
          rc == 0 and "Open Command Window Here" in rd and "makes AgentKit's files writable again" in rd and
          "counts as a team file" in rd, rd[:5000])
    proj, env = new_project("t2b_doc_p4l", "p4")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    rd = read(os.path.join(proj, "AgentKit", "README.md"))
    check("2b #24 Perforce local README (local -> shared): teammates run setup with --vcs-files shared, then the "
          "sync -f it prints",
          rc == 0 and "run the `p4 ... sync -f` command it prints and run setup again" in rd and
          "replaces your local AgentKit files" not in rd, rd[:4000])
    proj, env = new_project("t2b_doc_plastic")
    os.makedirs(os.path.join(proj, ".plastic"))
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "shared", "--agents", "claude", "--editor-link", "none"])
    rd = read(os.path.join(proj, "AgentKit", "README.md"))
    check("2b Plastic shared README: the confirmation without questions is --removal-checked-in",
          rc == 0 and "`--vcs-files local --removal-checked-in`" in rd and "counts as yes" not in rd, rd[:4000])
    dist = testpaths.DOCS
    docs = dict((n, read(os.path.join(dist, n))) for n in ("QUICKSTART.md", "README.md", "CHANGELOG.md"))
    if all(docs.values()):
        want = {"QUICKSTART.md": ("replaces your local AgentKit files on your next pull", "Open Command Window Here",
                                  "stays in version control: you remove only AgentKit's entries",
                                  "makes AgentKit's files writable again", "sync -f", "AgentKit/folders/"),
                "README.md": ("replaces your local AgentKit files on your next pull", "Open Command Window Here",
                              "counts as a team file", "--removal-checked-in", "sync -f", "AgentKit/folders/",
                              "makes AgentKit's own files writable again"),
                "CHANGELOG.md": ("replaces local AgentKit files on the next pull", "Open Command Window Here",
                                 "counts as a team file", "--removal-checked-in", "sync -f", "AgentKit/folders/",
                                 "clears the read-only bit")}
        missing = [(n, w) for n, ws in want.items() for w in ws if w not in docs[n]]
        check("2b release docs (QUICKSTART, README, CHANGELOG) cover the round 2 changes", not missing, missing)


# ------------------------------------------------------------------------------------------------ review round 3
def t3_root_bundle(proj):
    """The 5.6 bundle copied next to the .uproject, as QUICKSTART says (returns its path)."""
    path = os.path.join(proj, "ue_agentkit_setup.cmd")
    shutil.copyfile(BUNDLE, path)
    return path


def t3_step1_names_setup_file():
    """#0 #1 #3/#12 #4 #2/#10: a real 5.5 shared setup, submitted; the owner pastes the 5.6 file next to the .uproject
    and runs it with --vcs-files local. Step 1 names that file (AgentKit/agentkit still runs the 5.5 copy), the new
    changelist is an empty one, AgentKit's .p4ignore is opened for delete (not edit); after the printed steps the same
    file finishes the switch and .agentkit.p4ignore lists the setup file next to the .uproject."""
    if not OLD55:
        testpaths.skip("test56 3 #0: step 1 over a real 5.5 shared setup: no 5.5 setup file (set UAK_OLD_RELEASES or "
                       "UAK_OLD_5_5)")
        return
    proj, env = new_project("t3_names", "p4s")
    rc, out = setup(proj, env, SHARED_ARGS[:-2], bundle=OLD55)
    p4(env, "submit")
    old_copy = md5(os.path.join(proj, "AgentKit", "setup", "ue_agentkit_setup.cmd"))
    root = t3_root_bundle(proj)
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"], bundle=root, noroot=True)
    flat = " ".join(out.split())
    ran = "the setup file you just ran (ue_agentkit_setup.cmd next to MyGame.uproject)"
    check("3 #0 step 1 run from the 5.6 file next to the .uproject over a 5.5 setup: the last step and the cancel line "
          "name that file, never AgentKit/agentkit (still the 5.5 copy, unchanged)",
          rc == 0 and "step 1 of 2" in out and
          "Then run the setup file you just ran again (ue_agentkit_setup.cmd next to MyGame.uproject), not "
          "AgentKit/agentkit" in flat and ("To cancel it, run %s with --vcs-files shared" % ran) in flat and
          "run setup again here (AgentKit/agentkit" not in flat and
          md5(os.path.join(proj, "AgentKit", "setup", "ue_agentkit_setup.cmd")) == old_copy, out[-3500:])
    check("3 #0 step 1: the teammates step says to keep a copy of the file that ran, not AgentKit/setup's",
          "keep a copy of the setup file you just ran (ue_agentkit_setup.cmd next to MyGame.uproject) for them" in flat
          and "AgentKit/setup/ue_agentkit_setup.cmd for them" not in flat, out[-3000:])
    check("3 #1 step 1: a new, empty changelist (delete the Files: lines in `p4 change`; P4V: no files ticked), and "
          "check that none of your other work is in it",
          "create a new, empty changelist (`p4 change`: type a description and delete the lines under Files: before "
          "you save, or your other open files move into it; in P4V: New Pending Changelist with no files ticked)"
          in flat and "after checking that none of your other work is in it" in flat, out[-3000:])
    check("3 #3/#12 step 1: AgentKit's own .p4ignore is opened for delete in that changelist, not for edit",
          ".p4ignore: AgentKit's block" in flat and "AgentKit created this file: if nothing else is in it, open it "
          "for delete instead (`p4 delete -c <number>`, in P4V: Mark for Delete), not for edit" in flat, out[-3000:])
    # the owner follows the steps: an empty changelist, delete -k, the .uproject entry out, .p4ignore deleted, submit
    up = os.path.join(proj, "MyGame.uproject")
    n = new_change(env)
    p4(env, "-x", os.path.join(proj, "AgentKit", ".local", "untrack.txt"), "delete", "-k", "-c", n)
    p4(env, "edit", "-c", n, up)
    doc = json.loads(read(up))
    doc["Plugins"] = [x for x in doc.get("Plugins", []) if not x.get("Name", "").startswith("AgentKit")]
    with open(up, "w") as f:
        json.dump(doc, f, indent="\t")
    p4(env, "delete", "-c", n, os.path.join(proj, ".p4ignore"))
    rc_s, sub = p4(env, "submit", "-c", n)
    rc, out = setup(proj, env, ["--yes"], bundle=root, noroot=True)
    ign = read(os.path.join(proj, ".agentkit.p4ignore")).splitlines()
    flat = " ".join(out.split())
    check("3 #0 the same file run again finishes the switch (step 2: local saved)",
          rc_s == 0 and rc == 0 and "step 2 of 2" in out and answers_of(proj)[1].get("files") == "local",
          sub + out[-2500:])
    check("3 #2/#10 Perforce local: .agentkit.p4ignore lists the setup file next to the .uproject",
          "/ue_agentkit_setup.cmd" in ign and "/AgentKit/" in ign, ign)
    check("3 #4 the P4IGNORE note says where to type `p4 set` (a terminal / Command Prompt, any folder)",
          ("run this once in a %s" % ("Command Prompt (Start menu, type cmd, press Enter; any folder works)"
                                      if os.name == "nt" else "terminal (any folder works)")) in flat and
          'p4 set "P4IGNORE=' in flat, out[-2000:])


def t3_root_setup_ignored():
    """#2/#10: git and Plastic local mode list the setup file next to the .uproject, so `git status` stays clean."""
    proj, env = new_project("t3_git_root", "git")
    root = t3_root_bundle(proj)
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"], bundle=root)
    _r, status = git(proj, "status", "--porcelain", "--untracked-files=all")
    check("3 #2/#10 git local, setup run from next to the .uproject: `git status` shows nothing, the exclude block "
          "names the setup file", rc == 0 and status.strip() == "" and
          "/ue_agentkit_setup.cmd" in read(os.path.join(proj, ".git", "info", "exclude")).splitlines(),
          status + out[-1500:])
    proj, env = new_project("t3_plastic_root")
    os.makedirs(os.path.join(proj, ".plastic"))
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    check("3 #2/#10 Plastic local: the private ignore.conf names the setup file next to the .uproject",
          rc == 0 and "/ue_agentkit_setup.cmd" in read(os.path.join(proj, "ignore.conf")).splitlines(),
          read(os.path.join(proj, "ignore.conf"))[:800])


def t3_custom_shared():
    """#5/#8: local -> shared and a cancel after the submitted removal open AgentKit/custom/ for add (team notes, a
    custom role); a cancel before the removal was submitted does not add a custom file the shared setup never added."""
    proj, env = new_project("t3_custom_l2s", "p4s")
    setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    custom = os.path.join(proj, "AgentKit", "custom")
    os.makedirs(os.path.join(custom, "roles"), exist_ok=True)
    with open(os.path.join(custom, "roles", "level-designer.md"), "w") as f:
        f.write("---\nid: level-designer\nname: Level designer\n---\n# Level designer\nBuilds levels.\n")
    with open(os.path.join(custom, "notes.md"), "a") as f:
        f.write("\n- Team convention: prefix every map with L_.\n")
    setup(proj, env, ["--yes"])
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "shared"], noroot=True)
    opened = depot(env).get("opened", {})
    want = [os.path.join(custom, "notes.md"), os.path.join(custom, "README.md"),
            os.path.join(custom, "roles", "level-designer.md")]
    check("3 #8 local -> shared (Perforce): AgentKit/custom/ (notes, README, a custom role) opened for add",
          rc == 0 and all(opened.get(w, {}).get("action") == "add" for w in want),
          [(w, opened.get(w)) for w in want] + [out[-1500:]])
    # cancel after step 1's removal was submitted: custom/ comes back too
    proj, env, rc, out = t2a_shared_then_step1("t3_custom_cancel")
    n = new_change(env)
    p4(env, "-x", os.path.join(proj, "AgentKit", ".local", "untrack.txt"), "delete", "-k", "-c", n)
    p4(env, "submit", "-c", n)
    notes = os.path.join(proj, "AgentKit", "custom", "notes.md")
    check("3 #5 the removal took AgentKit/custom/notes.md out of the depot",
          depot(env)["files"].get(notes, {}).get("action") == "delete")
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "shared"], noroot=True)
    opened = depot(env).get("opened", {})
    check("3 #5 cancel after the submitted removal: AgentKit/custom/notes.md is opened for add again",
          rc == 0 and opened.get(notes, {}).get("action") == "add" and "switch to local files was cancelled" in out,
          out[-1500:])
    # cancel before the removal was submitted: a custom file the shared setup never added stays as it was
    proj, env, rc, out = t2a_shared_then_step1("t3_custom_cancel_early")
    extra = os.path.join(proj, "AgentKit", "custom", "team-links.txt")
    with open(extra, "w") as f:
        f.write("wiki: https://example.invalid/wiki\n")
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "shared"], noroot=True)
    adds = p4_calls(env, "add")
    check("3 #5 cancel before the removal was submitted: a custom file the shared setup never added stays as it was "
          "(nothing is added), says the files stay shared",
          rc == 0 and not adds and "stay shared through Perforce" in out, adds[:5] + [out[-1500:]])


def t3_step1_behind():
    """#6: AgentKit files synced here at an older revision than the head (a teammate submitted newer ones): step 1
    gets the latest first (so the delete -k can be submitted and the copies kept are the team's), names a generated
    file the team changed, and git says pull first."""
    proj, env = new_project("t3_behind", "p4s")
    setup(proj, env, SHARED_ARGS)
    p4(env, "submit")
    notes = os.path.join(proj, "AgentKit", "custom", "notes", "gameplay-engineer.md")
    director = os.path.join(proj, "AgentKit", "roles", "director.md")
    team_notes = read(notes) + "\n- Replication: always use RepNotify for health.\n"

    def bump(d):
        for path, text in ((notes, team_notes), (director, read(director) + "\nTeam addition.\n")):
            d["files"][path] = {"rev": d["files"][path]["rev"] + 1, "action": "edit"}
            d["content"][path] = text
    t2a_depot_edit(env, bump)
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"], noroot=True)
    flat = " ".join(out.split())
    sync = os.path.join(proj, "AgentKit", ".local", "sync.txt")
    listed = read(sync).splitlines()
    check("3 #6 step 1: files behind the head get a plain `p4 sync` before the delete -k",
          rc == 0 and "not at the latest revision" in flat and notes in listed and director in listed and
          ('p4 -x "%s" sync' % sync) in out and out.index("sync.txt") < out.index("delete -k"), out[-3500:])
    check("3 #6 step 1: a generated file the team changed at the head is named in the teammates step",
          "AgentKit/roles/director.md (your team changed" in flat, out[-2500:])
    p4(env, "-x", sync, "sync")
    n = new_change(env)
    p4(env, "-x", os.path.join(proj, "AgentKit", ".local", "untrack.txt"), "delete", "-k", "-c", n)
    rc_s, sub = p4(env, "submit", "-c", n)
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    check("3 #6 after the printed sync the removal can be submitted, step 2 finishes, the teammate's notes are kept",
          rc_s == 0 and rc == 0 and "step 2 of 2" in out and read(notes) == team_notes, sub + out[-1500:])
    # without the sync, the fake (like p4) refuses the submit: the sync step is what makes it work
    proj, env = new_project("t3_behind_nosync", "p4s")
    setup(proj, env, SHARED_ARGS)
    p4(env, "submit")
    director = os.path.join(proj, "AgentKit", "roles", "director.md")

    def bump_one(d):
        d["files"][director] = {"rev": d["files"][director]["rev"] + 1, "action": "edit"}
    t2a_depot_edit(env, bump_one)
    setup(proj, env, ["--yes", "--vcs-files", "local"], noroot=True)
    n = new_change(env)
    p4(env, "-x", os.path.join(proj, "AgentKit", ".local", "untrack.txt"), "delete", "-k", "-c", n)
    rc_s, sub = p4(env, "submit", "-c", n)
    check("3 #6 (the fake models p4) a delete -k of an older revision is refused at submit", rc_s != 0 and
          "must sync/resolve" in sub, sub)
    # git: pull first
    proj, env = new_project("t3_git_pull", "git")
    setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none", "--vcs-files", "shared"])
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "agentkit shared")
    rc, out = setup(proj, env, ["--yes", "--vcs-files", "local"])
    check("3 #6 git step 1 says to pull first", rc == 0 and "Pull first (so that you keep the team's latest copies), "
          "then run" in out, out[-2000:])


def t3_claude_bom():
    """#7: a committed team CLAUDE.md that starts with a UTF-8 BOM and imports @AGENTS.md: the import is seen, so the
    Claude rule carries only Claude Code's part (not the whole guide a second time)."""
    proj, env = new_project("t3_bom")
    with open(os.path.join(proj, "CLAUDE.md"), "wb") as f:
        f.write(b"\xef\xbb\xbf@AGENTS.md\n# Team Claude notes\n")
    git(proj, "init", "-q", ".")
    git(proj, "add", "-A")
    git(proj, "commit", "-qm", "init")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    rule = read(os.path.join(proj, ".claude", "rules", "agentkit-guide.md"))
    check("3 #7 a BOM before @AGENTS.md in the team CLAUDE.md: the rule has only the Claude Code part",
          rc == 0 and "Claude Code specifics" in rule and "guide for AI coding agents" not in rule and
          "`@AGENTS.md` line" in out, rule[:400] + out[-1500:])


def t3_offline_then_online(name="t3_offline", label="3 #9"):
    """#9: a shared run while Perforce is unreachable rewrites depot files (made writable, listed as unopened); the
    next online run opens them for edit (p4 add only warns for a depot file), drops a still read-only depot file from
    the list without opening it, and leaves no depot file writable and unopened; uak doctor stops warning."""
    proj, env = new_project(name, "p4s")
    setup(proj, env, SHARED_ARGS)
    p4(env, "submit")
    rc, out = setup(proj, dict(env, P4_FAKE_MODE="offline"), ["--yes", "--delegation", "strict"], noroot=True)
    machine_path = os.path.join(proj, "AgentKit", ".local", "machine.json")
    machine = json.loads(read(machine_path, "{}") or "{}")
    rewritten = list(machine.get("unopened") or [])
    # an entry left from an older run for a depot file that is unchanged (synced, read-only)
    stale = "AgentKit/tools/uak.cmd"
    stale_full = os.path.join(proj, *stale.split("/"))
    check(label + " the offline run rewrote depot files and listed them as unopened; the stale entry's file is read-only",
          rc == 0 and len(rewritten) > 3 and stale not in rewritten and os.path.isfile(stale_full) and
          not os.stat(stale_full).st_mode & 0o200, (rewritten, out[-1500:]))
    machine["unopened"] = sorted(rewritten + [stale])
    with open(machine_path, "w") as f:
        json.dump(machine, f)
    open(env["P4_FAKE_LOG"], "w").close()
    rc, out = setup(proj, env, ["--yes"], noroot=True)
    d = depot(env)
    edits = [c.split()[-1] for c in p4_calls(env, "edit")]
    loose = sorted(p for p in d["files"] if d["files"][p]["action"] != "delete" and d["have"].get(p) and
                   os.path.isfile(p) and os.stat(p).st_mode & 0o200 and p not in d["opened"])
    in_depot = [r for r in rewritten if os.path.join(proj, *r.split("/")) in d["files"]]
    left = json.loads(read(machine_path, "{}") or "{}").get("unopened")
    check(label + " online run: the rewritten depot files are opened for edit, none is left writable and unopened, the "
          "list is empty, the unchanged read-only file is not opened",
          rc == 0 and in_depot and all(d["opened"].get(os.path.join(proj, *r.split("/")), {}).get("action") == "edit"
                                       for r in in_depot) and
          not loose and left == [] and stale_full not in edits and stale_full not in d["opened"],
          (loose[:5], left, [r for r in in_depot if os.path.join(proj, *r.split("/")) not in d["opened"]][:5],
           out[-1500:]))
    check(label + " the console line counts only what was opened",
          ("Perforce: opened %d file(s) an earlier offline" % len([r for r in rewritten
                                                                  if os.path.isfile(os.path.join(proj, *r.split("/")))]))
          in out, out[-1500:])
    rc, doc = uak(proj, env, "doctor")
    check(label + " uak doctor: no offline-setup warning once they are opened", "were written while Perforce was "
          "unreachable" not in doc, doc[-1500:])


def t3_offline_then_online_deep():
    """The same with a project path of over 200 characters: p4's "can't add existing file" line is then longer than
    the first-line text setup keeps for messages, and must still be recognised (5.6 cut it and lost the edit)."""
    name = "t3_deep"
    while len(os.path.join(WORK, name)) < 210:
        name = os.path.join(name, "deep_folder_" + "x" * 40)
    check("3 #9 deep: the project path is over 200 characters", len(os.path.join(WORK, name)) > 200)
    t3_offline_then_online(name, "3 #9 deep path")


def t3_shared_first_note():
    """#14: a first setup with shared files says what gets them to the teammates (setup never submits or commits);
    a re-run does not repeat it."""
    proj, env = new_project("t3_first_p4", "p4s")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none", "--vcs-files", "shared"])
    flat = " ".join(out.split())
    check("3 #14 Perforce shared first run: opened in the default changelist, submit them when teammates should get "
          "them", rc == 0 and "AgentKit's files are shared through Perforce: setup opened them in your default "
          "changelist (it never submits). Submit them when teammates should get them." in flat, out[-1500:])
    rc, out = setup(proj, env, ["--yes"])
    check("3 #14 the note is not repeated on a re-run", rc == 0 and "should get them" not in out, out[-1000:])
    proj, env = new_project("t3_first_git", "git")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none", "--vcs-files", "shared"])
    check("3 #14 git shared first run: add and commit them", rc == 0 and "AgentKit's files are shared through git: "
          "setup does not add or commit them. Add and commit them when teammates should get them." in
          " ".join(out.split()), out[-1500:])
    proj, env = new_project("t3_first_plastic")
    os.makedirs(os.path.join(proj, ".plastic"))
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none", "--vcs-files", "shared"])
    check("3 #14 Plastic shared first run: check them in", rc == 0 and "Add and check them in when teammates should "
          "get them." in " ".join(out.split()), out[-1500:])
    proj, env = new_project("t3_first_local", "git")
    rc, out = setup(proj, env, ["--yes", "--agents", "claude", "--editor-link", "none"])
    check("3 #14 a local first run has no such note", rc == 0 and "should get them" not in out, out[-1000:])


def t3_docs():
    """Docs halves of #0, #1, #4, #11, #13, #14, #2/#10 in the release docs next to the setup file."""
    dist = testpaths.DOCS
    docs = dict((n, read(os.path.join(dist, n))) for n in ("QUICKSTART.md", "README.md", "CHANGELOG.md"))
    if not all(docs.values()):
        return
    flat = dict((n, " ".join(t.split())) for n, t in docs.items())
    want = {"QUICKSTART.md": ("go into version control once you submit them", "copy it from setup's output",
                              "`.p4ignore.txt`", "in a new, empty changelist", "the same `ue_agentkit_setup.cmd`"),
            "README.md": ("keep a copy of the new `ue_agentkit_setup.cmd` (the one you ran)", "a new, empty changelist",
                          "delete the lines under Files:", "setup cannot ask Plastic",
                          "which keeps your existing P4IGNORE entries", "once you submit or commit them",
                          "in a command prompt (any folder works)", "next to the `.uproject` too"),
            "CHANGELOG.md": ("setup cannot ask Plastic", "empty changelist", "not at the latest revision",
                             "next to the `.uproject`", "AgentKit/custom/` too", "opens for edit only")}
    missing = [(n, w) for n, ws in want.items() for w in ws if w not in flat[n]]
    gone = [(n, w) for n, ws in (("README.md", ("keep a copy of `AgentKit/setup/ue_agentkit_setup.cmd`",
                                                "Perforce and Plastic: a computer that keeps")),
                                  ("QUICKSTART.md", ("run once the line setup prints, with the quotes:",)))
            for w in ws if w in flat[n]]
    check("3 release docs carry the round 3 fixes", not missing and not gone, missing + gone)


def main():
    rc = subprocess.run([sys.executable, "-I", os.path.join(HERE, "bundle.py"), SRC, BUNDLE, "--no-record"],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    check("0 the bundle builds", rc.returncode == 0, rc.stdout.decode("utf-8", "replace")[-800:])
    if rc.returncode != 0:
        print("FAILURES: %d" % len(FAILS))
        return 1
    t0 = time.time()
    for fn in (t_question, t_p4_local, t_p4_native58, t_git_local, t_plastic_local, t_plastic_switch,
               t_shared_same_as_prev, t_update_from_prev, t_walls, t_upgrade_55, t_switch_p4, t_switch_p4_opened, t_switch_p4_depot,
               t_switch_p4_entries_remain, t_switch_p4_offline, t_p4_local_offline_rerun, t_mixed_p4,
               t_local_to_shared_p4, t_switch_git, t_switch_git_no_cli, t_uninstall_mixed_p4,
               t_versioned_team_files_git, t_versioned_team_files_p4,
               t_doctor_p4ignore, t_answers_flag,
               # review round 2, guide delivery / runtime texts / docs (B)
               t2b_guide_runtime, t2b_folder_rules, t2b_claude_settings_versioned, t2b_texts, t2b_docs,
               # review round 2, switch / version control / Windows (A)
               t2a_git_subfolder, t2a_menu_uninstall_pending, t2a_cancel_after_submit, t2a_pending_delete,
               t2a_nonascii_p4, t2a_p4_windows_encoding, t2a_case_insensitive, t2a_interrupted_share,
               t2a_step1_unsynced, t2a_team_content, t2a_unsynced_output, t2a_uninstall_keeps_manifest,
               t2a_team_guide_after_local, t2a_wrong_client, t2a_p4config_source, t2a_step2_plugin_now,
               t2a_git_teammate_shares,
               # review round 3
               t3_step1_names_setup_file, t3_root_setup_ignored, t3_custom_shared, t3_step1_behind, t3_claude_bom,
               t3_offline_then_online, t3_offline_then_online_deep, t3_shared_first_note, t3_docs):
        try:
            fn()
        except Exception as e:      # a crash in one group fails it, the others still run
            import traceback
            check("%s ran without an exception" % fn.__name__, False, "%s: %s\n%s" % (type(e).__name__, e,
                                                                                    traceback.format_exc()[-1500:]))
    print("note %d checks in %.0f s" % (len(FAILS), time.time() - t0) if False else "note took %.0f s" % (time.time() - t0))
    for entry in PREV_ENTRY:       # last, so it is easy to find (MAINTAINING.md, Start here, step 7)
        print(entry)
    if FAILS:
        print("work folder kept: %s" % WORK)
    else:
        shutil.rmtree(WORK, ignore_errors=True)
    print("FAILURES: %d" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
