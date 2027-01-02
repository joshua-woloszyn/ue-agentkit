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
PREV_CHANGED_FOR = "10.53"
PREV_CHANGED = {
    ".agents/agents/uak-blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".agents/agents/uak-build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".agents/skills/report/SKILL.md": [
        [
            "    `dismissed: REASON`.",
            "  - **Mistakes:** only when one already happened while planning.",
            "+ - **Multiple plan options:** attach each option separately using `AgentKit/tools/uak report --plan --option \"Option A\"`, `AgentKit/tools/uak report --plan --option \"Option B\"`, etc. (include `(Recommended)` in the `Task:` line if recommending one) so the overlay shows separate option tabs and a side-by-side Compare view. Once one option is chosen, run `AgentKit/tools/uak report --plan` without `--option` to replace drafts with the final plan.",
            "  ",
            "  ## 6. Example"
        ]
    ],
    ".agents/skills/uak-build/SKILL.md": [
        [
            "  | Editor closed | Full build |",
            "  ",
            "- Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor (ask the human first if they are using it) and do a full build.",
            "+ Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor with `AgentKit/tools/uak editor close` (checks for unsaved work and PIE first; ask the human only if it refuses), do a full build, then reopen with `AgentKit/tools/uak editor` if it was open.",
            "  Direct Live Coding compile over the editor link: MCP tool `ue_live_coding_compile` on server `unreal-mcp`.",
            "  "
        ],
        [
            "  | Editor closed | Full build |",
            "  ",
            "- Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor (ask the human first if they are using it) and do a full build.",
            "+ Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor with `AgentKit/tools/uak editor close` (checks for unsaved work and PIE first; ask the human only if it refuses), do a full build, then reopen with `AgentKit/tools/uak editor` if it was open.",
            "  Direct Live Coding compile over the editor link: the LiveCoding toolset on `unreal-mcp` (`list_toolsets` -> `describe_toolset` -> `call_tool`).",
            "  "
        ]
    ],
    ".agents/skills/uak-editor-tools/SKILL.md": [
        [
            "  Commands below use the POSIX launcher; cmd/PowerShell users run `AgentKit\\tools\\uak.cmd` with the same arguments.",
            "  ",
            "- Where Epic's `create-toolset` or `unreal-skill` instructions differ from this project's rules, **this project's rules win** (`AgentKit/rules/ue-editor-link.md`): use `AgentKit/tools/uak build` with the editor closed for new `UFUNCTION`s, never save the human's unsaved work, and use `AgentKit/tools/uak pystub` instead of reading `Intermediate/` directly. Copy-ready `UEditorSubsystem` and UE 5.8/5.9 MCP toolset patterns: `references/mcp-toolset-patterns.md`.",
            "+ Where Epic's `create-toolset` or `unreal-skill` instructions differ from this project's rules, **this project's rules win** (`AgentKit/rules/ue-editor-link.md`): use `AgentKit/tools/uak build` with the editor closed for new `UFUNCTION`s, use `AgentKit/tools/uak save` (backed up first) instead of raw Save All, and use `AgentKit/tools/uak pystub` instead of reading `Intermediate/` directly. Copy-ready `UEditorSubsystem` and UE 5.8/5.9 MCP toolset patterns: `references/mcp-toolset-patterns.md`.",
            "  ",
            "  ## 1. Strict module isolation (never ship editor code in Runtime!)"
        ]
    ],
    ".agents/skills/uak-editor/SKILL.md": [
        [
            "  ## 1. Make sure the editor is up",
            "  1. Cheap probe: `ue_status`. If it answers, go to section 2.",
            "- 2. Start it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`). It returns immediately. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "+ 2. Start, close, or restart it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`), `AgentKit/tools/uak editor close`, or `AgentKit/tools/uak editor restart`.",
            "+    - `close` and `restart` check for unsaved packages and Play In Editor first (or on Windows without live Python, send a polite window close so Unreal prompts and stays open if anything is unsaved) and never force-kill — ask the human only if they refuse.",
            "+    - Opening returns immediately. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "  3. Still unreachable: `AgentKit/tools/uak doctor` (port, plugin, reachability) and `AgentKit/tools/uak logs --tail 200 --errors`.",
            "  4. `AgentKit/tools/uak info` shows the configured link mode and port. `--no-mcp` starts an editor for a human without the link; don't use it for agent work."
        ],
        [
            "  - One transaction per logical change so the human can undo it (Ctrl+Z). If a script fails midway, earlier changes may remain applied: re-read and report the actual state.",
            "  - Use `set_editor_property` (works for editor-only properties and sends change notifications) rather than plain attribute assignment.",
            "- - Save only the assets your task changed, each one by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`). Before your first change, note what was already unsaved (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()` and `get_dirty_map_packages()`): those are the human's changes, and you do not save them.",
            "- - Never save a whole folder or \"everything\" (`save_directory`, `save_dirty_packages`, File > Save All): such a call saves every unsaved package it finds, the human's included.",
            "- - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved and what you left unsaved.",
            "- - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: `unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level()` writes every unsaved change in it, the human's too. So check first whether the level was already unsaved before you changed it (`get_dirty_map_packages()`). If it was, ask the human before you save it, and leave it unsaved until they answer; if it was not, save it and name it in your hand-back.",
            "+ - Save assets your task changed by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`).",
            "+ - **Save All (no ask needed):** run `AgentKit/tools/uak save` (or `AgentKit/tools/uak save /Game/Path/Asset ...`, or `AgentKit/tools/uak editor close --save` / `restart --save`).",
            "+   - It refuses during PIE, snapshots every existing dirty `.uasset`/`.umap` into `AgentKit/.local/backups/` first (restorable via `AgentKit/tools/uak backup --restore` even without Perforce), then saves cleanly and prints the backup stamp. Never call raw unbacked-up `save_directory`, `save_dirty_packages`, or File > Save All directly in Python.",
            "+ - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved (and any pre-save backup stamp) and what you left unsaved.",
            "+ - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: if `get_dirty_map_packages()` shows the map was already dirty before you started, save it through `AgentKit/tools/uak save` so the prior `.umap` on disk is backed up first, and name it in your hand-back.",
            "  - Long loops: `with unreal.ScopedSlowTask(len(items), \"Working\") as task:` and `task.enter_progress_frame(1)` per item; split very long jobs into several calls.",
            "  - Never edit .uasset/.umap bytes on disk. Never delete, rename or move assets without explicit human approval (renames leave redirectors to fix up)."
        ],
        [
            "  ## 1. Make sure the editor is up",
            "  1. Cheap probe: `list_toolsets`. If it answers, go to section 2.",
            "- 2. Start it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`). It returns immediately and adds the native MCP start flags. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "+ 2. Start, close, or restart it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`), `AgentKit/tools/uak editor close`, or `AgentKit/tools/uak editor restart`.",
            "+    - `close` and `restart` check for unsaved packages and Play In Editor first (or on Windows without live Python, send a polite window close so Unreal prompts and stays open if anything is unsaved) and never force-kill — ask the human only if they refuse.",
            "+    - Opening returns immediately and adds the native MCP start flags. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "  3. Still unreachable: `AgentKit/tools/uak doctor` (port, plugin, reachability) and `AgentKit/tools/uak logs --tail 200 --errors`. Editor open but the link refuses connections: it was started without its MCP server, which starts on its own only for users who turned on Auto Start Server. Ask the human to tick Editor Preferences > General > Model Context Protocol > Auto Start Server and restart the editor, or to run `ModelContextProtocol.StartServer 8613` in its console.",
            "  4. `AgentKit/tools/uak info` shows the configured link mode and port. `--no-mcp` starts an editor for a human without the link; don't use it for agent work."
        ],
        [
            "    - This kit found no tool for editor Python (`import unreal`) or console commands in stock 5.8, and `AgentKit/tools/uak py --live` / `AgentKit/tools/uak console` say so when the server offers none.",
            "    - `ProgrammaticToolset` `execute_tool_script` runs a script that calls the other tools, so it can change whatever they can; Epic's texts disagree on what else it may do, so do not count on `import unreal` there. If `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python.",
            "-   - Otherwise, for work that needs editor Python, ask the human to save and close the editor, then use `AgentKit/tools/uak py <file.py> --headless` (section 3); or ask them to switch the link to the bridge by re-running AgentKit setup. Console commands: ask the human to type them in the editor's console.",
            "+   - Otherwise, for work that needs editor Python, close the editor with `AgentKit/tools/uak editor close` (ask the human if unsaved changes block it), then use `AgentKit/tools/uak py <file.py> --headless` (section 3); or ask them to switch the link to the bridge by re-running AgentKit setup. Console commands: ask the human to type them in the editor's console.",
            "  - The plugin is experimental: names and schemas can change between engine versions. Always describe before calling.",
            "  "
        ],
        [
            "  - One transaction per logical change so the human can undo it (Ctrl+Z). If a script fails midway, earlier changes may remain applied: re-read and report the actual state.",
            "  - Use `set_editor_property` (works for editor-only properties and sends change notifications) rather than plain attribute assignment.",
            "- - Save only the assets your task changed, each one by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`); with the toolsets, `AssetTools` `save_assets` with exactly those asset paths. Before your first change, note what was already unsaved (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()` and `get_dirty_map_packages()`, or `AssetTools` `is_dirty`): those are the human's changes, and you do not save them.",
            "- - Never save a whole folder or \"everything\" (`save_directory`, `save_dirty_packages`, File > Save All): such a call saves every unsaved package it finds, the human's included.",
            "- - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved and what you left unsaved.",
            "- - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: `unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level()` writes every unsaved change in it, the human's too. So check first whether the level was already unsaved before you changed it (`get_dirty_map_packages()`). If it was, ask the human before you save it, and leave it unsaved until they answer; if it was not, save it and name it in your hand-back.",
            "+ - Save assets your task changed by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`); with the toolsets, `AssetTools` `save_assets` with those asset paths.",
            "+ - **Save All (no ask needed):** run `AgentKit/tools/uak save` (or `AgentKit/tools/uak save /Game/Path/Asset ...`, or `AgentKit/tools/uak editor close --save` / `restart --save`).",
            "+   - It refuses during PIE, snapshots every existing dirty `.uasset`/`.umap` into `AgentKit/.local/backups/` first (restorable via `AgentKit/tools/uak backup --restore` even without Perforce), then saves cleanly and prints the backup stamp. Never call raw unbacked-up `save_directory`, `save_dirty_packages`, or File > Save All directly in Python.",
            "+ - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved (and any pre-save backup stamp) and what you left unsaved.",
            "+ - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: if `get_dirty_map_packages()` shows the map was already dirty before you started, save it through `AgentKit/tools/uak save` so the prior `.umap` on disk is backed up first, and name it in your hand-back.",
            "  - Long loops: `with unreal.ScopedSlowTask(len(items), \"Working\") as task:` and `task.enter_progress_frame(1)` per item; split very long jobs into several calls.",
            "  - Never edit .uasset/.umap bytes on disk. Never delete, rename or move assets without explicit human approval (renames leave redirectors to fix up)."
        ]
    ],
    ".agents/skills/uak-editor/references/toolsets-and-python.md": [
        [
            "    - `EditorAppToolset` / `LogsToolset`: `GetSelectedActors`, `GetSelectedAssets`, `SearchCVars`; `GetLogEntries`, `SetVerbosity`.",
            "  - `ProgrammaticToolset` `execute_tool_script` runs a script that calls the other tools, so it can change whatever they can: treat it as a writer and do not count on `import unreal` there (Epic's README and UEFN page conflict).",
            "- - This kit found no editor Python or console tool in stock 5.8; if `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python. Otherwise ask the human for console commands, close the editor for `AgentKit/tools/uak py FILE --headless`, or switch to the bridge via `AgentKit/agentkit`.",
            "+ - This kit found no editor Python or console tool in stock 5.8; if `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python. Otherwise ask the human for console commands, close via `AgentKit/tools/uak editor close` (ask if unsaved) for `AgentKit/tools/uak py FILE --headless`, or switch to the bridge via `AgentKit/agentkit`.",
            "  ",
            "  ## Safe editor Python"
        ]
    ],
    ".augment/agents/uak-blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".augment/agents/uak-build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".claude/agents/uak-blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".claude/agents/uak-build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".claude/skills/report/SKILL.md": [
        [
            "    `dismissed: REASON`.",
            "  - **Mistakes:** only when one already happened while planning.",
            "+ - **Multiple plan options:** attach each option separately using `AgentKit/tools/uak report --plan --option \"Option A\"`, `AgentKit/tools/uak report --plan --option \"Option B\"`, etc. (include `(Recommended)` in the `Task:` line if recommending one) so the overlay shows separate option tabs and a side-by-side Compare view. Once one option is chosen, run `AgentKit/tools/uak report --plan` without `--option` to replace drafts with the final plan.",
            "  ",
            "  ## 6. Example"
        ]
    ],
    ".claude/skills/uak-build/SKILL.md": [
        [
            "  | Editor closed | Full build |",
            "  ",
            "- Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor (ask the human first if they are using it) and do a full build.",
            "+ Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor with `AgentKit/tools/uak editor close` (checks for unsaved work and PIE first; ask the human only if it refuses), do a full build, then reopen with `AgentKit/tools/uak editor` if it was open.",
            "  Direct Live Coding compile over the editor link: MCP tool `ue_live_coding_compile` on server `unreal-mcp`.",
            "  "
        ],
        [
            "  | Editor closed | Full build |",
            "  ",
            "- Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor (ask the human first if they are using it) and do a full build.",
            "+ Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor with `AgentKit/tools/uak editor close` (checks for unsaved work and PIE first; ask the human only if it refuses), do a full build, then reopen with `AgentKit/tools/uak editor` if it was open.",
            "  Direct Live Coding compile over the editor link: the LiveCoding toolset on `unreal-mcp` (`list_toolsets` -> `describe_toolset` -> `call_tool`).",
            "  "
        ]
    ],
    ".claude/skills/uak-editor-tools/SKILL.md": [
        [
            "  Commands below use the POSIX launcher; cmd/PowerShell users run `AgentKit\\tools\\uak.cmd` with the same arguments.",
            "  ",
            "- Where Epic's `create-toolset` or `unreal-skill` instructions differ from this project's rules, **this project's rules win** (`AgentKit/rules/ue-editor-link.md`): use `AgentKit/tools/uak build` with the editor closed for new `UFUNCTION`s, never save the human's unsaved work, and use `AgentKit/tools/uak pystub` instead of reading `Intermediate/` directly. Copy-ready `UEditorSubsystem` and UE 5.8/5.9 MCP toolset patterns: `references/mcp-toolset-patterns.md`.",
            "+ Where Epic's `create-toolset` or `unreal-skill` instructions differ from this project's rules, **this project's rules win** (`AgentKit/rules/ue-editor-link.md`): use `AgentKit/tools/uak build` with the editor closed for new `UFUNCTION`s, use `AgentKit/tools/uak save` (backed up first) instead of raw Save All, and use `AgentKit/tools/uak pystub` instead of reading `Intermediate/` directly. Copy-ready `UEditorSubsystem` and UE 5.8/5.9 MCP toolset patterns: `references/mcp-toolset-patterns.md`.",
            "  ",
            "  ## 1. Strict module isolation (never ship editor code in Runtime!)"
        ]
    ],
    ".claude/skills/uak-editor/SKILL.md": [
        [
            "  ## 1. Make sure the editor is up",
            "  1. Cheap probe: `ue_status`. If it answers, go to section 2.",
            "- 2. Start it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`). It returns immediately. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "+ 2. Start, close, or restart it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`), `AgentKit/tools/uak editor close`, or `AgentKit/tools/uak editor restart`.",
            "+    - `close` and `restart` check for unsaved packages and Play In Editor first (or on Windows without live Python, send a polite window close so Unreal prompts and stays open if anything is unsaved) and never force-kill — ask the human only if they refuse.",
            "+    - Opening returns immediately. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "  3. Still unreachable: `AgentKit/tools/uak doctor` (port, plugin, reachability) and `AgentKit/tools/uak logs --tail 200 --errors`.",
            "  4. `AgentKit/tools/uak info` shows the configured link mode and port. `--no-mcp` starts an editor for a human without the link; don't use it for agent work."
        ],
        [
            "  - One transaction per logical change so the human can undo it (Ctrl+Z). If a script fails midway, earlier changes may remain applied: re-read and report the actual state.",
            "  - Use `set_editor_property` (works for editor-only properties and sends change notifications) rather than plain attribute assignment.",
            "- - Save only the assets your task changed, each one by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`). Before your first change, note what was already unsaved (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()` and `get_dirty_map_packages()`): those are the human's changes, and you do not save them.",
            "- - Never save a whole folder or \"everything\" (`save_directory`, `save_dirty_packages`, File > Save All): such a call saves every unsaved package it finds, the human's included.",
            "- - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved and what you left unsaved.",
            "- - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: `unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level()` writes every unsaved change in it, the human's too. So check first whether the level was already unsaved before you changed it (`get_dirty_map_packages()`). If it was, ask the human before you save it, and leave it unsaved until they answer; if it was not, save it and name it in your hand-back.",
            "+ - Save assets your task changed by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`).",
            "+ - **Save All (no ask needed):** run `AgentKit/tools/uak save` (or `AgentKit/tools/uak save /Game/Path/Asset ...`, or `AgentKit/tools/uak editor close --save` / `restart --save`).",
            "+   - It refuses during PIE, snapshots every existing dirty `.uasset`/`.umap` into `AgentKit/.local/backups/` first (restorable via `AgentKit/tools/uak backup --restore` even without Perforce), then saves cleanly and prints the backup stamp. Never call raw unbacked-up `save_directory`, `save_dirty_packages`, or File > Save All directly in Python.",
            "+ - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved (and any pre-save backup stamp) and what you left unsaved.",
            "+ - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: if `get_dirty_map_packages()` shows the map was already dirty before you started, save it through `AgentKit/tools/uak save` so the prior `.umap` on disk is backed up first, and name it in your hand-back.",
            "  - Long loops: `with unreal.ScopedSlowTask(len(items), \"Working\") as task:` and `task.enter_progress_frame(1)` per item; split very long jobs into several calls.",
            "  - Never edit .uasset/.umap bytes on disk. Never delete, rename or move assets without explicit human approval (renames leave redirectors to fix up)."
        ],
        [
            "  ## 1. Make sure the editor is up",
            "  1. Cheap probe: `list_toolsets`. If it answers, go to section 2.",
            "- 2. Start it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`). It returns immediately and adds the native MCP start flags. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "+ 2. Start, close, or restart it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`), `AgentKit/tools/uak editor close`, or `AgentKit/tools/uak editor restart`.",
            "+    - `close` and `restart` check for unsaved packages and Play In Editor first (or on Windows without live Python, send a polite window close so Unreal prompts and stays open if anything is unsaved) and never force-kill — ask the human only if they refuse.",
            "+    - Opening returns immediately and adds the native MCP start flags. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "  3. Still unreachable: `AgentKit/tools/uak doctor` (port, plugin, reachability) and `AgentKit/tools/uak logs --tail 200 --errors`. Editor open but the link refuses connections: it was started without its MCP server, which starts on its own only for users who turned on Auto Start Server. Ask the human to tick Editor Preferences > General > Model Context Protocol > Auto Start Server and restart the editor, or to run `ModelContextProtocol.StartServer 8613` in its console.",
            "  4. `AgentKit/tools/uak info` shows the configured link mode and port. `--no-mcp` starts an editor for a human without the link; don't use it for agent work."
        ],
        [
            "    - This kit found no tool for editor Python (`import unreal`) or console commands in stock 5.8, and `AgentKit/tools/uak py --live` / `AgentKit/tools/uak console` say so when the server offers none.",
            "    - `ProgrammaticToolset` `execute_tool_script` runs a script that calls the other tools, so it can change whatever they can; Epic's texts disagree on what else it may do, so do not count on `import unreal` there. If `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python.",
            "-   - Otherwise, for work that needs editor Python, ask the human to save and close the editor, then use `AgentKit/tools/uak py <file.py> --headless` (section 3); or ask them to switch the link to the bridge by re-running AgentKit setup. Console commands: ask the human to type them in the editor's console.",
            "+   - Otherwise, for work that needs editor Python, close the editor with `AgentKit/tools/uak editor close` (ask the human if unsaved changes block it), then use `AgentKit/tools/uak py <file.py> --headless` (section 3); or ask them to switch the link to the bridge by re-running AgentKit setup. Console commands: ask the human to type them in the editor's console.",
            "  - The plugin is experimental: names and schemas can change between engine versions. Always describe before calling.",
            "  "
        ],
        [
            "  - One transaction per logical change so the human can undo it (Ctrl+Z). If a script fails midway, earlier changes may remain applied: re-read and report the actual state.",
            "  - Use `set_editor_property` (works for editor-only properties and sends change notifications) rather than plain attribute assignment.",
            "- - Save only the assets your task changed, each one by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`); with the toolsets, `AssetTools` `save_assets` with exactly those asset paths. Before your first change, note what was already unsaved (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()` and `get_dirty_map_packages()`, or `AssetTools` `is_dirty`): those are the human's changes, and you do not save them.",
            "- - Never save a whole folder or \"everything\" (`save_directory`, `save_dirty_packages`, File > Save All): such a call saves every unsaved package it finds, the human's included.",
            "- - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved and what you left unsaved.",
            "- - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: `unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level()` writes every unsaved change in it, the human's too. So check first whether the level was already unsaved before you changed it (`get_dirty_map_packages()`). If it was, ask the human before you save it, and leave it unsaved until they answer; if it was not, save it and name it in your hand-back.",
            "+ - Save assets your task changed by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`); with the toolsets, `AssetTools` `save_assets` with those asset paths.",
            "+ - **Save All (no ask needed):** run `AgentKit/tools/uak save` (or `AgentKit/tools/uak save /Game/Path/Asset ...`, or `AgentKit/tools/uak editor close --save` / `restart --save`).",
            "+   - It refuses during PIE, snapshots every existing dirty `.uasset`/`.umap` into `AgentKit/.local/backups/` first (restorable via `AgentKit/tools/uak backup --restore` even without Perforce), then saves cleanly and prints the backup stamp. Never call raw unbacked-up `save_directory`, `save_dirty_packages`, or File > Save All directly in Python.",
            "+ - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved (and any pre-save backup stamp) and what you left unsaved.",
            "+ - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: if `get_dirty_map_packages()` shows the map was already dirty before you started, save it through `AgentKit/tools/uak save` so the prior `.umap` on disk is backed up first, and name it in your hand-back.",
            "  - Long loops: `with unreal.ScopedSlowTask(len(items), \"Working\") as task:` and `task.enter_progress_frame(1)` per item; split very long jobs into several calls.",
            "  - Never edit .uasset/.umap bytes on disk. Never delete, rename or move assets without explicit human approval (renames leave redirectors to fix up)."
        ]
    ],
    ".claude/skills/uak-editor/references/toolsets-and-python.md": [
        [
            "    - `EditorAppToolset` / `LogsToolset`: `GetSelectedActors`, `GetSelectedAssets`, `SearchCVars`; `GetLogEntries`, `SetVerbosity`.",
            "  - `ProgrammaticToolset` `execute_tool_script` runs a script that calls the other tools, so it can change whatever they can: treat it as a writer and do not count on `import unreal` there (Epic's README and UEFN page conflict).",
            "- - This kit found no editor Python or console tool in stock 5.8; if `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python. Otherwise ask the human for console commands, close the editor for `AgentKit/tools/uak py FILE --headless`, or switch to the bridge via `AgentKit/agentkit`.",
            "+ - This kit found no editor Python or console tool in stock 5.8; if `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python. Otherwise ask the human for console commands, close via `AgentKit/tools/uak editor close` (ask if unsaved) for `AgentKit/tools/uak py FILE --headless`, or switch to the bridge via `AgentKit/agentkit`.",
            "  ",
            "  ## Safe editor Python"
        ]
    ],
    ".cline/skills/report/SKILL.md": [
        [
            "    `dismissed: REASON`.",
            "  - **Mistakes:** only when one already happened while planning.",
            "+ - **Multiple plan options:** attach each option separately using `AgentKit/tools/uak report --plan --option \"Option A\"`, `AgentKit/tools/uak report --plan --option \"Option B\"`, etc. (include `(Recommended)` in the `Task:` line if recommending one) so the overlay shows separate option tabs and a side-by-side Compare view. Once one option is chosen, run `AgentKit/tools/uak report --plan` without `--option` to replace drafts with the final plan.",
            "  ",
            "  ## 6. Example"
        ]
    ],
    ".cline/skills/uak-build/SKILL.md": [
        [
            "  | Editor closed | Full build |",
            "  ",
            "- Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor (ask the human first if they are using it) and do a full build.",
            "+ Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor with `AgentKit/tools/uak editor close` (checks for unsaved work and PIE first; ask the human only if it refuses), do a full build, then reopen with `AgentKit/tools/uak editor` if it was open.",
            "  Direct Live Coding compile over the editor link: MCP tool `ue_live_coding_compile` on server `unreal-mcp`.",
            "  "
        ],
        [
            "  | Editor closed | Full build |",
            "  ",
            "- Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor (ask the human first if they are using it) and do a full build.",
            "+ Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor with `AgentKit/tools/uak editor close` (checks for unsaved work and PIE first; ask the human only if it refuses), do a full build, then reopen with `AgentKit/tools/uak editor` if it was open.",
            "  Direct Live Coding compile over the editor link: the LiveCoding toolset on `unreal-mcp` (`list_toolsets` -> `describe_toolset` -> `call_tool`).",
            "  "
        ]
    ],
    ".cline/skills/uak-editor-tools/SKILL.md": [
        [
            "  Commands below use the POSIX launcher; cmd/PowerShell users run `AgentKit\\tools\\uak.cmd` with the same arguments.",
            "  ",
            "- Where Epic's `create-toolset` or `unreal-skill` instructions differ from this project's rules, **this project's rules win** (`AgentKit/rules/ue-editor-link.md`): use `AgentKit/tools/uak build` with the editor closed for new `UFUNCTION`s, never save the human's unsaved work, and use `AgentKit/tools/uak pystub` instead of reading `Intermediate/` directly. Copy-ready `UEditorSubsystem` and UE 5.8/5.9 MCP toolset patterns: `references/mcp-toolset-patterns.md`.",
            "+ Where Epic's `create-toolset` or `unreal-skill` instructions differ from this project's rules, **this project's rules win** (`AgentKit/rules/ue-editor-link.md`): use `AgentKit/tools/uak build` with the editor closed for new `UFUNCTION`s, use `AgentKit/tools/uak save` (backed up first) instead of raw Save All, and use `AgentKit/tools/uak pystub` instead of reading `Intermediate/` directly. Copy-ready `UEditorSubsystem` and UE 5.8/5.9 MCP toolset patterns: `references/mcp-toolset-patterns.md`.",
            "  ",
            "  ## 1. Strict module isolation (never ship editor code in Runtime!)"
        ]
    ],
    ".cline/skills/uak-editor/SKILL.md": [
        [
            "  ## 1. Make sure the editor is up",
            "  1. Cheap probe: `ue_status`. If it answers, go to section 2.",
            "- 2. Start it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`). It returns immediately. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "+ 2. Start, close, or restart it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`), `AgentKit/tools/uak editor close`, or `AgentKit/tools/uak editor restart`.",
            "+    - `close` and `restart` check for unsaved packages and Play In Editor first (or on Windows without live Python, send a polite window close so Unreal prompts and stays open if anything is unsaved) and never force-kill — ask the human only if they refuse.",
            "+    - Opening returns immediately. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "  3. Still unreachable: `AgentKit/tools/uak doctor` (port, plugin, reachability) and `AgentKit/tools/uak logs --tail 200 --errors`.",
            "  4. `AgentKit/tools/uak info` shows the configured link mode and port. `--no-mcp` starts an editor for a human without the link; don't use it for agent work."
        ],
        [
            "  - One transaction per logical change so the human can undo it (Ctrl+Z). If a script fails midway, earlier changes may remain applied: re-read and report the actual state.",
            "  - Use `set_editor_property` (works for editor-only properties and sends change notifications) rather than plain attribute assignment.",
            "- - Save only the assets your task changed, each one by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`). Before your first change, note what was already unsaved (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()` and `get_dirty_map_packages()`): those are the human's changes, and you do not save them.",
            "- - Never save a whole folder or \"everything\" (`save_directory`, `save_dirty_packages`, File > Save All): such a call saves every unsaved package it finds, the human's included.",
            "- - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved and what you left unsaved.",
            "- - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: `unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level()` writes every unsaved change in it, the human's too. So check first whether the level was already unsaved before you changed it (`get_dirty_map_packages()`). If it was, ask the human before you save it, and leave it unsaved until they answer; if it was not, save it and name it in your hand-back.",
            "+ - Save assets your task changed by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`).",
            "+ - **Save All (no ask needed):** run `AgentKit/tools/uak save` (or `AgentKit/tools/uak save /Game/Path/Asset ...`, or `AgentKit/tools/uak editor close --save` / `restart --save`).",
            "+   - It refuses during PIE, snapshots every existing dirty `.uasset`/`.umap` into `AgentKit/.local/backups/` first (restorable via `AgentKit/tools/uak backup --restore` even without Perforce), then saves cleanly and prints the backup stamp. Never call raw unbacked-up `save_directory`, `save_dirty_packages`, or File > Save All directly in Python.",
            "+ - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved (and any pre-save backup stamp) and what you left unsaved.",
            "+ - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: if `get_dirty_map_packages()` shows the map was already dirty before you started, save it through `AgentKit/tools/uak save` so the prior `.umap` on disk is backed up first, and name it in your hand-back.",
            "  - Long loops: `with unreal.ScopedSlowTask(len(items), \"Working\") as task:` and `task.enter_progress_frame(1)` per item; split very long jobs into several calls.",
            "  - Never edit .uasset/.umap bytes on disk. Never delete, rename or move assets without explicit human approval (renames leave redirectors to fix up)."
        ],
        [
            "  ## 1. Make sure the editor is up",
            "  1. Cheap probe: `list_toolsets`. If it answers, go to section 2.",
            "- 2. Start it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`). It returns immediately and adds the native MCP start flags. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "+ 2. Start, close, or restart it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`), `AgentKit/tools/uak editor close`, or `AgentKit/tools/uak editor restart`.",
            "+    - `close` and `restart` check for unsaved packages and Play In Editor first (or on Windows without live Python, send a polite window close so Unreal prompts and stays open if anything is unsaved) and never force-kill — ask the human only if they refuse.",
            "+    - Opening returns immediately and adds the native MCP start flags. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "  3. Still unreachable: `AgentKit/tools/uak doctor` (port, plugin, reachability) and `AgentKit/tools/uak logs --tail 200 --errors`. Editor open but the link refuses connections: it was started without its MCP server, which starts on its own only for users who turned on Auto Start Server. Ask the human to tick Editor Preferences > General > Model Context Protocol > Auto Start Server and restart the editor, or to run `ModelContextProtocol.StartServer 8613` in its console.",
            "  4. `AgentKit/tools/uak info` shows the configured link mode and port. `--no-mcp` starts an editor for a human without the link; don't use it for agent work."
        ],
        [
            "    - This kit found no tool for editor Python (`import unreal`) or console commands in stock 5.8, and `AgentKit/tools/uak py --live` / `AgentKit/tools/uak console` say so when the server offers none.",
            "    - `ProgrammaticToolset` `execute_tool_script` runs a script that calls the other tools, so it can change whatever they can; Epic's texts disagree on what else it may do, so do not count on `import unreal` there. If `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python.",
            "-   - Otherwise, for work that needs editor Python, ask the human to save and close the editor, then use `AgentKit/tools/uak py <file.py> --headless` (section 3); or ask them to switch the link to the bridge by re-running AgentKit setup. Console commands: ask the human to type them in the editor's console.",
            "+   - Otherwise, for work that needs editor Python, close the editor with `AgentKit/tools/uak editor close` (ask the human if unsaved changes block it), then use `AgentKit/tools/uak py <file.py> --headless` (section 3); or ask them to switch the link to the bridge by re-running AgentKit setup. Console commands: ask the human to type them in the editor's console.",
            "  - The plugin is experimental: names and schemas can change between engine versions. Always describe before calling.",
            "  "
        ],
        [
            "  - One transaction per logical change so the human can undo it (Ctrl+Z). If a script fails midway, earlier changes may remain applied: re-read and report the actual state.",
            "  - Use `set_editor_property` (works for editor-only properties and sends change notifications) rather than plain attribute assignment.",
            "- - Save only the assets your task changed, each one by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`); with the toolsets, `AssetTools` `save_assets` with exactly those asset paths. Before your first change, note what was already unsaved (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()` and `get_dirty_map_packages()`, or `AssetTools` `is_dirty`): those are the human's changes, and you do not save them.",
            "- - Never save a whole folder or \"everything\" (`save_directory`, `save_dirty_packages`, File > Save All): such a call saves every unsaved package it finds, the human's included.",
            "- - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved and what you left unsaved.",
            "- - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: `unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level()` writes every unsaved change in it, the human's too. So check first whether the level was already unsaved before you changed it (`get_dirty_map_packages()`). If it was, ask the human before you save it, and leave it unsaved until they answer; if it was not, save it and name it in your hand-back.",
            "+ - Save assets your task changed by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`); with the toolsets, `AssetTools` `save_assets` with those asset paths.",
            "+ - **Save All (no ask needed):** run `AgentKit/tools/uak save` (or `AgentKit/tools/uak save /Game/Path/Asset ...`, or `AgentKit/tools/uak editor close --save` / `restart --save`).",
            "+   - It refuses during PIE, snapshots every existing dirty `.uasset`/`.umap` into `AgentKit/.local/backups/` first (restorable via `AgentKit/tools/uak backup --restore` even without Perforce), then saves cleanly and prints the backup stamp. Never call raw unbacked-up `save_directory`, `save_dirty_packages`, or File > Save All directly in Python.",
            "+ - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved (and any pre-save backup stamp) and what you left unsaved.",
            "+ - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: if `get_dirty_map_packages()` shows the map was already dirty before you started, save it through `AgentKit/tools/uak save` so the prior `.umap` on disk is backed up first, and name it in your hand-back.",
            "  - Long loops: `with unreal.ScopedSlowTask(len(items), \"Working\") as task:` and `task.enter_progress_frame(1)` per item; split very long jobs into several calls.",
            "  - Never edit .uasset/.umap bytes on disk. Never delete, rename or move assets without explicit human approval (renames leave redirectors to fix up)."
        ]
    ],
    ".cline/skills/uak-editor/references/toolsets-and-python.md": [
        [
            "    - `EditorAppToolset` / `LogsToolset`: `GetSelectedActors`, `GetSelectedAssets`, `SearchCVars`; `GetLogEntries`, `SetVerbosity`.",
            "  - `ProgrammaticToolset` `execute_tool_script` runs a script that calls the other tools, so it can change whatever they can: treat it as a writer and do not count on `import unreal` there (Epic's README and UEFN page conflict).",
            "- - This kit found no editor Python or console tool in stock 5.8; if `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python. Otherwise ask the human for console commands, close the editor for `AgentKit/tools/uak py FILE --headless`, or switch to the bridge via `AgentKit/agentkit`.",
            "+ - This kit found no editor Python or console tool in stock 5.8; if `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python. Otherwise ask the human for console commands, close via `AgentKit/tools/uak editor close` (ask if unsaved) for `AgentKit/tools/uak py FILE --headless`, or switch to the bridge via `AgentKit/agentkit`.",
            "  ",
            "  ## Safe editor Python"
        ]
    ],
    ".codex/agents/uak-blueprint-engineer.toml": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".codex/agents/uak-build-tools-engineer.toml": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".cursor/agents/uak-blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".cursor/agents/uak-build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".devin/agents/uak-blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".devin/agents/uak-build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".factory/droids/uak-blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".factory/droids/uak-build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".gemini/agents/uak-blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".gemini/agents/uak-build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".github/agents/uak-blueprint-engineer.agent.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".github/agents/uak-build-tools-engineer.agent.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".github/agents/uak-director.agent.md": [
        [
            "  - Keep these exact headings: the overlay reads checklist items from `## Steps` and routes `## Affected (not changed)` to Affected.",
            "  - Start each `## Steps` item with the owning specialist (or `Director` for a solo step), list concrete paths, and mark new files `(new)` and removals `delete`. Put post-feedback changes under `## Revision notes`, never inside `## Steps`.",
            "+ - **Multiple plan options:** when the human asks for options, put each under its own `## Option A: <title>` (add `(Recommended)` if one is preferred), `## Option B: <title>`, ... heading with its own `### Steps` and file paths (plus a shared `## Affected (not changed)` at the bottom if common), so the overlay displays each option separately with a Compare view.",
            "  ",
            "  ## Task brief (send exactly this shape)"
        ],
        [
            "  1. **Redirect check (before build/compile):** any renamed or removed reflected name (class, struct, enum, property, function) or gameplay tag with an asset hit (before or after the change) needs a `[CoreRedirects]` or `GameplayTagRedirects` line in the same change.",
            "     - `AgentKit/tools/uak impact OLDNAME` (exact form per `uak-impact` skill) must show a plain `redirect line` with no `warning:` (`redirect line (...)`, partial/`--under` answers, and `assets: not checked` prove nothing — run unchecked targets alone; renamed parent tags also need child-tag redirects). Without it, the owning specialist adds it (or you do for solo steps). Deprecate before removal (`agent-safety`).",
            "- 2. **Build:** `AgentKit/tools/uak build` (ask human to close editor for structural changes; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "+ 2. **Build:** `AgentKit/tools/uak build` (for structural changes, close with `AgentKit/tools/uak editor close` — ask human only if unsaved work blocks it — then reopen with `AgentKit/tools/uak editor` after if it was open; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "  3. **Linked Blueprints (after step 2):** compile up to 25 confirmed Blueprint impact hits without saving:",
            "     - `ue_graph_compile` (no `save`) while open, or one `AgentKit/tools/uak py FILE --headless` run while closed."
        ],
        [
            "  **Final message to the human:**",
            "  - Attach the report via `report` skill (`AgentKit/tools/uak report`); never paste the report or file list in chat (at most one line saying it is attached).",
            "- - Summarize verification (commands + results), open risks, anything not verified, and human next actions (reopen editor, review/submit files, save assets).",
            "+ - Summarize verification (commands + results), open risks, anything not verified, and human next actions (review/submit files, save assets, or close/reopen editor if unsaved changes blocked `uak editor close`).",
            "  - If `AgentKit/tools/uak start` or `AgentKit/tools/uak doctor` printed `\"Kit problems recorded: run \\`uak problems\\` and give the file to the kit maintainer.\"`, repeat that line once at the end.",
            "  "
        ],
        [
            "  **Final message to the human:**",
            "  - Attach the report via `report` skill (`AgentKit/tools/uak report`); never paste the report or file list in chat (at most one line saying it is attached).",
            "- - Summarize verification (commands + results), open risks, anything not verified, and human next actions (reopen editor, review/submit changelist, save assets).",
            "+ - Summarize verification (commands + results), open risks, anything not verified, and human next actions (review/submit changelist, save assets, or close/reopen editor if unsaved changes blocked `uak editor close`).",
            "  - If `AgentKit/tools/uak start` or `AgentKit/tools/uak doctor` printed `\"Kit problems recorded: run \\`uak problems\\` and give the file to the kit maintainer.\"`, repeat that line once at the end.",
            "  "
        ],
        [
            "  1. **Redirect check (before build/compile):** any renamed or removed reflected name (class, struct, enum, property, function) or gameplay tag with an asset hit (before or after the change) needs a `[CoreRedirects]` or `GameplayTagRedirects` line in the same change.",
            "     - `AgentKit/tools/uak impact OLDNAME` (exact form per `uak-impact` skill) must show a plain `redirect line` with no `warning:` (`redirect line (...)`, partial/`--under` answers, and `assets: not checked` prove nothing — run unchecked targets alone; renamed parent tags also need child-tag redirects). Without it, the owning specialist adds it (or you do for solo steps). Deprecate before removal (`agent-safety`).",
            "- 2. **Build:** `AgentKit/tools/uak build` (ask human to close editor for structural changes; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "+ 2. **Build:** `AgentKit/tools/uak build` (for structural changes, close with `AgentKit/tools/uak editor close` — ask human only if unsaved work blocks it — then reopen with `AgentKit/tools/uak editor` after if it was open; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "  3. **Linked Blueprints (after step 2):** compile up to 25 confirmed Blueprint impact hits without saving:",
            "     - `BlueprintTools` `compile_blueprint` (no `save_assets`) while open, or one `AgentKit/tools/uak py FILE --headless` run while closed."
        ]
    ],
    ".junie/agents/uak-blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".junie/agents/uak-build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".kilo/agents/uak-blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".kilo/agents/uak-build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".kilo/agents/uak-director.md": [
        [
            "  - Keep these exact headings: the overlay reads checklist items from `## Steps` and routes `## Affected (not changed)` to Affected.",
            "  - Start each `## Steps` item with the owning specialist (or `Director` for a solo step), list concrete paths, and mark new files `(new)` and removals `delete`. Put post-feedback changes under `## Revision notes`, never inside `## Steps`.",
            "+ - **Multiple plan options:** when the human asks for options, put each under its own `## Option A: <title>` (add `(Recommended)` if one is preferred), `## Option B: <title>`, ... heading with its own `### Steps` and file paths (plus a shared `## Affected (not changed)` at the bottom if common), so the overlay displays each option separately with a Compare view.",
            "  ",
            "  ## Task brief (send exactly this shape)"
        ],
        [
            "  1. **Redirect check (before build/compile):** any renamed or removed reflected name (class, struct, enum, property, function) or gameplay tag with an asset hit (before or after the change) needs a `[CoreRedirects]` or `GameplayTagRedirects` line in the same change.",
            "     - `AgentKit/tools/uak impact OLDNAME` (exact form per `uak-impact` skill) must show a plain `redirect line` with no `warning:` (`redirect line (...)`, partial/`--under` answers, and `assets: not checked` prove nothing — run unchecked targets alone; renamed parent tags also need child-tag redirects). Without it, the owning specialist adds it (or you do for solo steps). Deprecate before removal (`agent-safety`).",
            "- 2. **Build:** `AgentKit/tools/uak build` (ask human to close editor for structural changes; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "+ 2. **Build:** `AgentKit/tools/uak build` (for structural changes, close with `AgentKit/tools/uak editor close` — ask human only if unsaved work blocks it — then reopen with `AgentKit/tools/uak editor` after if it was open; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "  3. **Linked Blueprints (after step 2):** compile up to 25 confirmed Blueprint impact hits without saving:",
            "     - `ue_graph_compile` (no `save`) while open, or one `AgentKit/tools/uak py FILE --headless` run while closed."
        ],
        [
            "  **Final message to the human:**",
            "  - Attach the report via `report` skill (`AgentKit/tools/uak report`); never paste the report or file list in chat (at most one line saying it is attached).",
            "- - Summarize verification (commands + results), open risks, anything not verified, and human next actions (reopen editor, review/submit files, save assets).",
            "+ - Summarize verification (commands + results), open risks, anything not verified, and human next actions (review/submit files, save assets, or close/reopen editor if unsaved changes blocked `uak editor close`).",
            "  - If `AgentKit/tools/uak start` or `AgentKit/tools/uak doctor` printed `\"Kit problems recorded: run \\`uak problems\\` and give the file to the kit maintainer.\"`, repeat that line once at the end.",
            "  "
        ],
        [
            "  **Final message to the human:**",
            "  - Attach the report via `report` skill (`AgentKit/tools/uak report`); never paste the report or file list in chat (at most one line saying it is attached).",
            "- - Summarize verification (commands + results), open risks, anything not verified, and human next actions (reopen editor, review/submit changelist, save assets).",
            "+ - Summarize verification (commands + results), open risks, anything not verified, and human next actions (review/submit changelist, save assets, or close/reopen editor if unsaved changes blocked `uak editor close`).",
            "  - If `AgentKit/tools/uak start` or `AgentKit/tools/uak doctor` printed `\"Kit problems recorded: run \\`uak problems\\` and give the file to the kit maintainer.\"`, repeat that line once at the end.",
            "  "
        ],
        [
            "  1. **Redirect check (before build/compile):** any renamed or removed reflected name (class, struct, enum, property, function) or gameplay tag with an asset hit (before or after the change) needs a `[CoreRedirects]` or `GameplayTagRedirects` line in the same change.",
            "     - `AgentKit/tools/uak impact OLDNAME` (exact form per `uak-impact` skill) must show a plain `redirect line` with no `warning:` (`redirect line (...)`, partial/`--under` answers, and `assets: not checked` prove nothing — run unchecked targets alone; renamed parent tags also need child-tag redirects). Without it, the owning specialist adds it (or you do for solo steps). Deprecate before removal (`agent-safety`).",
            "- 2. **Build:** `AgentKit/tools/uak build` (ask human to close editor for structural changes; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "+ 2. **Build:** `AgentKit/tools/uak build` (for structural changes, close with `AgentKit/tools/uak editor close` — ask human only if unsaved work blocks it — then reopen with `AgentKit/tools/uak editor` after if it was open; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "  3. **Linked Blueprints (after step 2):** compile up to 25 confirmed Blueprint impact hits without saving:",
            "     - `BlueprintTools` `compile_blueprint` (no `save_assets`) while open, or one `AgentKit/tools/uak py FILE --headless` run while closed."
        ]
    ],
    ".kiro/agents/uak-blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".kiro/agents/uak-build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".kiro/skills/report/SKILL.md": [
        [
            "    `dismissed: REASON`.",
            "  - **Mistakes:** only when one already happened while planning.",
            "+ - **Multiple plan options:** attach each option separately using `AgentKit/tools/uak report --plan --option \"Option A\"`, `AgentKit/tools/uak report --plan --option \"Option B\"`, etc. (include `(Recommended)` in the `Task:` line if recommending one) so the overlay shows separate option tabs and a side-by-side Compare view. Once one option is chosen, run `AgentKit/tools/uak report --plan` without `--option` to replace drafts with the final plan.",
            "  ",
            "  ## 6. Example"
        ]
    ],
    ".kiro/skills/uak-build/SKILL.md": [
        [
            "  | Editor closed | Full build |",
            "  ",
            "- Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor (ask the human first if they are using it) and do a full build.",
            "+ Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor with `AgentKit/tools/uak editor close` (checks for unsaved work and PIE first; ask the human only if it refuses), do a full build, then reopen with `AgentKit/tools/uak editor` if it was open.",
            "  Direct Live Coding compile over the editor link: MCP tool `ue_live_coding_compile` on server `unreal-mcp`.",
            "  "
        ],
        [
            "  | Editor closed | Full build |",
            "  ",
            "- Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor (ask the human first if they are using it) and do a full build.",
            "+ Live Coding patches the running process; reflection and layout changes are not reliably patched, even with re-instancing enabled. When unsure, close the editor with `AgentKit/tools/uak editor close` (checks for unsaved work and PIE first; ask the human only if it refuses), do a full build, then reopen with `AgentKit/tools/uak editor` if it was open.",
            "  Direct Live Coding compile over the editor link: the LiveCoding toolset on `unreal-mcp` (`list_toolsets` -> `describe_toolset` -> `call_tool`).",
            "  "
        ]
    ],
    ".kiro/skills/uak-editor-tools/SKILL.md": [
        [
            "  Commands below use the POSIX launcher; cmd/PowerShell users run `AgentKit\\tools\\uak.cmd` with the same arguments.",
            "  ",
            "- Where Epic's `create-toolset` or `unreal-skill` instructions differ from this project's rules, **this project's rules win** (`AgentKit/rules/ue-editor-link.md`): use `AgentKit/tools/uak build` with the editor closed for new `UFUNCTION`s, never save the human's unsaved work, and use `AgentKit/tools/uak pystub` instead of reading `Intermediate/` directly. Copy-ready `UEditorSubsystem` and UE 5.8/5.9 MCP toolset patterns: `references/mcp-toolset-patterns.md`.",
            "+ Where Epic's `create-toolset` or `unreal-skill` instructions differ from this project's rules, **this project's rules win** (`AgentKit/rules/ue-editor-link.md`): use `AgentKit/tools/uak build` with the editor closed for new `UFUNCTION`s, use `AgentKit/tools/uak save` (backed up first) instead of raw Save All, and use `AgentKit/tools/uak pystub` instead of reading `Intermediate/` directly. Copy-ready `UEditorSubsystem` and UE 5.8/5.9 MCP toolset patterns: `references/mcp-toolset-patterns.md`.",
            "  ",
            "  ## 1. Strict module isolation (never ship editor code in Runtime!)"
        ]
    ],
    ".kiro/skills/uak-editor/SKILL.md": [
        [
            "  ## 1. Make sure the editor is up",
            "  1. Cheap probe: `ue_status`. If it answers, go to section 2.",
            "- 2. Start it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`). It returns immediately. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "+ 2. Start, close, or restart it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`), `AgentKit/tools/uak editor close`, or `AgentKit/tools/uak editor restart`.",
            "+    - `close` and `restart` check for unsaved packages and Play In Editor first (or on Windows without live Python, send a polite window close so Unreal prompts and stays open if anything is unsaved) and never force-kill — ask the human only if they refuse.",
            "+    - Opening returns immediately. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "  3. Still unreachable: `AgentKit/tools/uak doctor` (port, plugin, reachability) and `AgentKit/tools/uak logs --tail 200 --errors`.",
            "  4. `AgentKit/tools/uak info` shows the configured link mode and port. `--no-mcp` starts an editor for a human without the link; don't use it for agent work."
        ],
        [
            "  - One transaction per logical change so the human can undo it (Ctrl+Z). If a script fails midway, earlier changes may remain applied: re-read and report the actual state.",
            "  - Use `set_editor_property` (works for editor-only properties and sends change notifications) rather than plain attribute assignment.",
            "- - Save only the assets your task changed, each one by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`). Before your first change, note what was already unsaved (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()` and `get_dirty_map_packages()`): those are the human's changes, and you do not save them.",
            "- - Never save a whole folder or \"everything\" (`save_directory`, `save_dirty_packages`, File > Save All): such a call saves every unsaved package it finds, the human's included.",
            "- - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved and what you left unsaved.",
            "- - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: `unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level()` writes every unsaved change in it, the human's too. So check first whether the level was already unsaved before you changed it (`get_dirty_map_packages()`). If it was, ask the human before you save it, and leave it unsaved until they answer; if it was not, save it and name it in your hand-back.",
            "+ - Save assets your task changed by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`).",
            "+ - **Save All (no ask needed):** run `AgentKit/tools/uak save` (or `AgentKit/tools/uak save /Game/Path/Asset ...`, or `AgentKit/tools/uak editor close --save` / `restart --save`).",
            "+   - It refuses during PIE, snapshots every existing dirty `.uasset`/`.umap` into `AgentKit/.local/backups/` first (restorable via `AgentKit/tools/uak backup --restore` even without Perforce), then saves cleanly and prints the backup stamp. Never call raw unbacked-up `save_directory`, `save_dirty_packages`, or File > Save All directly in Python.",
            "+ - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved (and any pre-save backup stamp) and what you left unsaved.",
            "+ - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: if `get_dirty_map_packages()` shows the map was already dirty before you started, save it through `AgentKit/tools/uak save` so the prior `.umap` on disk is backed up first, and name it in your hand-back.",
            "  - Long loops: `with unreal.ScopedSlowTask(len(items), \"Working\") as task:` and `task.enter_progress_frame(1)` per item; split very long jobs into several calls.",
            "  - Never edit .uasset/.umap bytes on disk. Never delete, rename or move assets without explicit human approval (renames leave redirectors to fix up)."
        ],
        [
            "  ## 1. Make sure the editor is up",
            "  1. Cheap probe: `list_toolsets`. If it answers, go to section 2.",
            "- 2. Start it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`). It returns immediately and adds the native MCP start flags. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "+ 2. Start, close, or restart it: `AgentKit/tools/uak editor` (optionally `--map /Game/Maps/MyMap`), `AgentKit/tools/uak editor close`, or `AgentKit/tools/uak editor restart`.",
            "+    - `close` and `restart` check for unsaved packages and Play In Editor first (or on Windows without live Python, send a polite window close so Unreal prompts and stays open if anything is unsaved) and never force-kill — ask the human only if they refuse.",
            "+    - Opening returns immediately and adds the native MCP start flags. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.",
            "  3. Still unreachable: `AgentKit/tools/uak doctor` (port, plugin, reachability) and `AgentKit/tools/uak logs --tail 200 --errors`. Editor open but the link refuses connections: it was started without its MCP server, which starts on its own only for users who turned on Auto Start Server. Ask the human to tick Editor Preferences > General > Model Context Protocol > Auto Start Server and restart the editor, or to run `ModelContextProtocol.StartServer 8613` in its console.",
            "  4. `AgentKit/tools/uak info` shows the configured link mode and port. `--no-mcp` starts an editor for a human without the link; don't use it for agent work."
        ],
        [
            "    - This kit found no tool for editor Python (`import unreal`) or console commands in stock 5.8, and `AgentKit/tools/uak py --live` / `AgentKit/tools/uak console` say so when the server offers none.",
            "    - `ProgrammaticToolset` `execute_tool_script` runs a script that calls the other tools, so it can change whatever they can; Epic's texts disagree on what else it may do, so do not count on `import unreal` there. If `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python.",
            "-   - Otherwise, for work that needs editor Python, ask the human to save and close the editor, then use `AgentKit/tools/uak py <file.py> --headless` (section 3); or ask them to switch the link to the bridge by re-running AgentKit setup. Console commands: ask the human to type them in the editor's console.",
            "+   - Otherwise, for work that needs editor Python, close the editor with `AgentKit/tools/uak editor close` (ask the human if unsaved changes block it), then use `AgentKit/tools/uak py <file.py> --headless` (section 3); or ask them to switch the link to the bridge by re-running AgentKit setup. Console commands: ask the human to type them in the editor's console.",
            "  - The plugin is experimental: names and schemas can change between engine versions. Always describe before calling.",
            "  "
        ],
        [
            "  - One transaction per logical change so the human can undo it (Ctrl+Z). If a script fails midway, earlier changes may remain applied: re-read and report the actual state.",
            "  - Use `set_editor_property` (works for editor-only properties and sends change notifications) rather than plain attribute assignment.",
            "- - Save only the assets your task changed, each one by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`); with the toolsets, `AssetTools` `save_assets` with exactly those asset paths. Before your first change, note what was already unsaved (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()` and `get_dirty_map_packages()`, or `AssetTools` `is_dirty`): those are the human's changes, and you do not save them.",
            "- - Never save a whole folder or \"everything\" (`save_directory`, `save_dirty_packages`, File > Save All): such a call saves every unsaved package it finds, the human's included.",
            "- - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved and what you left unsaved.",
            "- - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: `unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level()` writes every unsaved change in it, the human's too. So check first whether the level was already unsaved before you changed it (`get_dirty_map_packages()`). If it was, ask the human before you save it, and leave it unsaved until they answer; if it was not, save it and name it in your hand-back.",
            "+ - Save assets your task changed by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`); with the toolsets, `AssetTools` `save_assets` with those asset paths.",
            "+ - **Save All (no ask needed):** run `AgentKit/tools/uak save` (or `AgentKit/tools/uak save /Game/Path/Asset ...`, or `AgentKit/tools/uak editor close --save` / `restart --save`).",
            "+   - It refuses during PIE, snapshots every existing dirty `.uasset`/`.umap` into `AgentKit/.local/backups/` first (restorable via `AgentKit/tools/uak backup --restore` even without Perforce), then saves cleanly and prints the backup stamp. Never call raw unbacked-up `save_directory`, `save_dirty_packages`, or File > Save All directly in Python.",
            "+ - Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved (and any pre-save backup stamp) and what you left unsaved.",
            "+ - Level actors: `unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`. A level is saved as a whole: if `get_dirty_map_packages()` shows the map was already dirty before you started, save it through `AgentKit/tools/uak save` so the prior `.umap` on disk is backed up first, and name it in your hand-back.",
            "  - Long loops: `with unreal.ScopedSlowTask(len(items), \"Working\") as task:` and `task.enter_progress_frame(1)` per item; split very long jobs into several calls.",
            "  - Never edit .uasset/.umap bytes on disk. Never delete, rename or move assets without explicit human approval (renames leave redirectors to fix up)."
        ]
    ],
    ".kiro/skills/uak-editor/references/toolsets-and-python.md": [
        [
            "    - `EditorAppToolset` / `LogsToolset`: `GetSelectedActors`, `GetSelectedAssets`, `SearchCVars`; `GetLogEntries`, `SetVerbosity`.",
            "  - `ProgrammaticToolset` `execute_tool_script` runs a script that calls the other tools, so it can change whatever they can: treat it as a writer and do not count on `import unreal` there (Epic's README and UEFN page conflict).",
            "- - This kit found no editor Python or console tool in stock 5.8; if `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python. Otherwise ask the human for console commands, close the editor for `AgentKit/tools/uak py FILE --headless`, or switch to the bridge via `AgentKit/agentkit`.",
            "+ - This kit found no editor Python or console tool in stock 5.8; if `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python. Otherwise ask the human for console commands, close via `AgentKit/tools/uak editor close` (ask if unsaved) for `AgentKit/tools/uak py FILE --headless`, or switch to the bridge via `AgentKit/agentkit`.",
            "  ",
            "  ## Safe editor Python"
        ]
    ],
    ".opencode/agents/uak-blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".opencode/agents/uak-build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    ".opencode/agents/uak-director.md": [
        [
            "  - Keep these exact headings: the overlay reads checklist items from `## Steps` and routes `## Affected (not changed)` to Affected.",
            "  - Start each `## Steps` item with the owning specialist (or `Director` for a solo step), list concrete paths, and mark new files `(new)` and removals `delete`. Put post-feedback changes under `## Revision notes`, never inside `## Steps`.",
            "+ - **Multiple plan options:** when the human asks for options, put each under its own `## Option A: <title>` (add `(Recommended)` if one is preferred), `## Option B: <title>`, ... heading with its own `### Steps` and file paths (plus a shared `## Affected (not changed)` at the bottom if common), so the overlay displays each option separately with a Compare view.",
            "  ",
            "  ## Task brief (send exactly this shape)"
        ],
        [
            "  1. **Redirect check (before build/compile):** any renamed or removed reflected name (class, struct, enum, property, function) or gameplay tag with an asset hit (before or after the change) needs a `[CoreRedirects]` or `GameplayTagRedirects` line in the same change.",
            "     - `AgentKit/tools/uak impact OLDNAME` (exact form per `uak-impact` skill) must show a plain `redirect line` with no `warning:` (`redirect line (...)`, partial/`--under` answers, and `assets: not checked` prove nothing — run unchecked targets alone; renamed parent tags also need child-tag redirects). Without it, the owning specialist adds it (or you do for solo steps). Deprecate before removal (`agent-safety`).",
            "- 2. **Build:** `AgentKit/tools/uak build` (ask human to close editor for structural changes; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "+ 2. **Build:** `AgentKit/tools/uak build` (for structural changes, close with `AgentKit/tools/uak editor close` — ask human only if unsaved work blocks it — then reopen with `AgentKit/tools/uak editor` after if it was open; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "  3. **Linked Blueprints (after step 2):** compile up to 25 confirmed Blueprint impact hits without saving:",
            "     - `ue_graph_compile` (no `save`) while open, or one `AgentKit/tools/uak py FILE --headless` run while closed."
        ],
        [
            "  **Final message to the human:**",
            "  - Attach the report via `report` skill (`AgentKit/tools/uak report`); never paste the report or file list in chat (at most one line saying it is attached).",
            "- - Summarize verification (commands + results), open risks, anything not verified, and human next actions (reopen editor, review/submit files, save assets).",
            "+ - Summarize verification (commands + results), open risks, anything not verified, and human next actions (review/submit files, save assets, or close/reopen editor if unsaved changes blocked `uak editor close`).",
            "  - If `AgentKit/tools/uak start` or `AgentKit/tools/uak doctor` printed `\"Kit problems recorded: run \\`uak problems\\` and give the file to the kit maintainer.\"`, repeat that line once at the end.",
            "  "
        ],
        [
            "  **Final message to the human:**",
            "  - Attach the report via `report` skill (`AgentKit/tools/uak report`); never paste the report or file list in chat (at most one line saying it is attached).",
            "- - Summarize verification (commands + results), open risks, anything not verified, and human next actions (reopen editor, review/submit changelist, save assets).",
            "+ - Summarize verification (commands + results), open risks, anything not verified, and human next actions (review/submit changelist, save assets, or close/reopen editor if unsaved changes blocked `uak editor close`).",
            "  - If `AgentKit/tools/uak start` or `AgentKit/tools/uak doctor` printed `\"Kit problems recorded: run \\`uak problems\\` and give the file to the kit maintainer.\"`, repeat that line once at the end.",
            "  "
        ],
        [
            "  1. **Redirect check (before build/compile):** any renamed or removed reflected name (class, struct, enum, property, function) or gameplay tag with an asset hit (before or after the change) needs a `[CoreRedirects]` or `GameplayTagRedirects` line in the same change.",
            "     - `AgentKit/tools/uak impact OLDNAME` (exact form per `uak-impact` skill) must show a plain `redirect line` with no `warning:` (`redirect line (...)`, partial/`--under` answers, and `assets: not checked` prove nothing — run unchecked targets alone; renamed parent tags also need child-tag redirects). Without it, the owning specialist adds it (or you do for solo steps). Deprecate before removal (`agent-safety`).",
            "- 2. **Build:** `AgentKit/tools/uak build` (ask human to close editor for structural changes; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "+ 2. **Build:** `AgentKit/tools/uak build` (for structural changes, close with `AgentKit/tools/uak editor close` — ask human only if unsaved work blocks it — then reopen with `AgentKit/tools/uak editor` after if it was open; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "  3. **Linked Blueprints (after step 2):** compile up to 25 confirmed Blueprint impact hits without saving:",
            "     - `BlueprintTools` `compile_blueprint` (no `save_assets`) while open, or one `AgentKit/tools/uak py FILE --headless` run while closed."
        ]
    ],
    ".qwen/agents/uak-blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    ".qwen/agents/uak-build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    "AGENTS.md": [
        [
            "  - Autonomy: `balanced`. A \"yes\" covers one action, not a category.",
            "  - Always ask first: VCS submit/push/shelve or reverting others' work; deleting assets, maps, or source; editing engine source; writing outside the workspace (your scratch files go in `AgentKit/.local/scratch/`); adding or exposing credentials/keys.",
            "- - Also ask before: packaging/cooking; mass refactors (>10 files or public API/asset renames); editing `.uproject`/`.uplugin`/plugins. Routine task edits, builds, tests, and editor/server runs need no ask.",
            "+ - Also ask before: packaging/cooking; mass refactors (>10 files or public API/asset renames); editing `.uproject`/`.uplugin`/plugins. Routine task edits, builds, tests, `AgentKit/tools/uak save`, and editor/server runs (including `AgentKit/tools/uak editor close|restart`) need no ask.",
            "  - Backups: snapshot locally modified files before re-editing (`AgentKit/tools/uak backup <file>`, stored in `AgentKit/.local/backups/`; `--restore --task` asks first). No `.bak` copies in workspace.",
            "  - Run `AgentKit/tools/uak impact <name|file>` before renaming, removing, retyping, or changing asset/config defaults. When asking: state action, why, affected files, and undo."
        ],
        [
            "  - Test multi-process: `AgentKit/tools/uak server --background` + `AgentKit/tools/uak clients 2 --net bad`.",
            "  ",
            "- ### Engine version notes",
            "- - Target engine: 5.7.1. Use only APIs that exist in it; when unsure, grep the engine's `Engine/Source` and `Engine/Plugins` headers before writing the call.",
            "- - UE5: `UPROPERTY()` members are `TObjectPtr<T>` (raw pointers stay fine for parameters and locals); `FVector` is double (LWC), use `FVector3f` for float data; `UnrealEditor` binaries.",
            "- - `IsValid()`/`MarkAsGarbage()` replace `IsPendingKill()`/`MarkPendingKill()`; `FTSTicker` replaces `FTicker`; editor subsystems replace `EditorLevelLibrary`.",
            "- - Enhanced Input is the default (5.1+); legacy action/axis mappings are deprecated. `ANY_PACKAGE` is deprecated (later removed): use `FindFirstObject<T>()` or full paths.",
            "- - 5.5: `SetNetUpdateFrequency()` (direct access deprecated), `UGameplayAbility::GetAssetTags()`, `EAutomationTestFlags_ApplicationContextMask`, no `NonInstanced` abilities.",
            "- - Mover and Network Prediction are experimental/beta: do not adopt them unless the project already uses them.",
            "- ",
            "  ### More rules: read the file before that kind of work",
            "  - `AgentKit/rules/vcs-git.md`: Read before staging, committing, branching, writing commit/PR descriptions or resolving conflicts."
        ],
        [
            "  - `AgentKit/rules/ue-blueprint.md`: Read before creating or changing Blueprints or the C++ API they use.",
            "  - `AgentKit/rules/ue-testing.md`: Read before writing or running tests.",
            "+ - `AgentKit/rules/ue-version-notes.md`: Read before using an API you are not sure exists in this engine version.",
            "  ",
            "  ## Skills"
        ],
        [
            "  - Autonomy: `balanced`. A \"yes\" covers one action, not a category.",
            "  - Always ask first: VCS submit/push/shelve or reverting others' work; deleting assets, maps, or source; editing engine source; writing outside the workspace (your scratch files go in `AgentKit/.local/scratch/`); adding or exposing credentials/keys.",
            "- - Also ask before: packaging/cooking; mass refactors (>10 files or public API/asset renames); editing `.uproject`/`.uplugin`/plugins. Routine task edits, builds, tests, and editor/server runs need no ask.",
            "+ - Also ask before: packaging/cooking; mass refactors (>10 files or public API/asset renames); editing `.uproject`/`.uplugin`/plugins. Routine task edits, builds, tests, `AgentKit/tools/uak save`, and editor/server runs (including `AgentKit/tools/uak editor close|restart`) need no ask.",
            "  - Backups (no VCS): snapshot existing files before editing (`AgentKit/tools/uak backup <file>`, stored in `AgentKit/.local/backups/`; `--restore --task` asks first). No `.bak` copies; advise adding VCS.",
            "  - Run `AgentKit/tools/uak impact <name|file>` before renaming, removing, retyping, or changing asset/config defaults. When asking: state action, why, affected files, and undo."
        ]
    ],
    "AgentKit/roles/blueprint-engineer.md": [
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `unreal.EditorAssetLibrary.rename_asset` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ],
        [
            "     - variables and components: `BlueprintTools` `add_variable`, `ActorTools` `add_component`;",
            "     - `BlueprintTools` `compile_blueprint`, then `AssetTools` `save_assets` with the asset path.",
            "-    Work no tool covers needs editor Python: ask the human to close the editor (then `AgentKit/tools/uak py FILE --headless`) or to switch the link to the bridge by re-running AgentKit setup.",
            "+    Work no tool covers needs editor Python: close via `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses), then run `AgentKit/tools/uak py FILE --headless`, or switch the link to the bridge via AgentKit setup.",
            "  5. Graph logic (nodes, pins, wires): `BlueprintTools` `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, or `write_graph_dsl` (read `get_graph_dsl_docs` first); compile after the last edit. Comment boxes and exact positions the toolset cannot set: one `AgentKit/tools/uak py FILE --headless` script with `unreal.AgentKitGraphLibrary` once the editor is closed (`uak-graph-text` skill). If a graph change is beyond these tools (see Scripting limits below):",
            "     - prefer moving the logic into a `BlueprintCallable` C++ function;"
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  "
        ],
        [
            "  - Never move, rename or delete assets on disk or through VCS. Use `AssetTools` `move` (creates redirectors) and fix redirectors afterwards.",
            "  - One writer per asset: never modify an asset another specialist is editing in this round. Binary assets cannot be merged.",
            "- - Do not close the editor, reload maps or discard unsaved changes.",
            "+ - Never force-close the editor, reload maps, or discard unsaved changes; close/restart only via `AgentKit/tools/uak editor close|restart` (per `agent-safety`, which refuses if anything is unsaved).",
            "  - Check dirty packages (`AssetTools` `is_dirty`) and ask before touching assets the human has modified.",
            "  - Perforce: `p4 edit -c <N>` the asset (the task changelist from your brief) before modifying it; if another user holds the exclusive lock, stop and report."
        ]
    ],
    "AgentKit/roles/build-tools-engineer.md": [
        [
            "  4. Packaging (ask first, see agent-safety): `AgentKit/tools/uak package --platform Win64 --config Shipping`.",
            "  5. UAT prints its log path at the end of a run; read that log for the first `Error:`.",
            "- 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so run them with the editor closed via `AgentKit/tools/uak py FILE --headless` (ask the human to save and close it first); in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "+ 6. Python tools: this kit knows no editor Python tool on the 5.8 native link, so close the editor with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses) and run them via `AgentKit/tools/uak py FILE --headless`; in the open editor use the toolsets (`list_toolsets`, `describe_toolset`).",
            "  7. Verify the full path the change affects (build, cook, package or tool run) and record durations.",
            "  "
        ]
    ],
    "AgentKit/roles/director.md": [
        [
            "  - Keep these exact headings: the overlay reads checklist items from `## Steps` and routes `## Affected (not changed)` to Affected.",
            "  - Start each `## Steps` item with the owning specialist (or `Director` for a solo step), list concrete paths, and mark new files `(new)` and removals `delete`. Put post-feedback changes under `## Revision notes`, never inside `## Steps`.",
            "+ - **Multiple plan options:** when the human asks for options, put each under its own `## Option A: <title>` (add `(Recommended)` if one is preferred), `## Option B: <title>`, ... heading with its own `### Steps` and file paths (plus a shared `## Affected (not changed)` at the bottom if common), so the overlay displays each option separately with a Compare view.",
            "  ",
            "  ## Task brief (send exactly this shape)"
        ],
        [
            "  1. **Redirect check (before build/compile):** any renamed or removed reflected name (class, struct, enum, property, function) or gameplay tag with an asset hit (before or after the change) needs a `[CoreRedirects]` or `GameplayTagRedirects` line in the same change.",
            "     - `AgentKit/tools/uak impact OLDNAME` (exact form per `uak-impact` skill) must show a plain `redirect line` with no `warning:` (`redirect line (...)`, partial/`--under` answers, and `assets: not checked` prove nothing — run unchecked targets alone; renamed parent tags also need child-tag redirects). Without it, the owning specialist adds it (or you do for solo steps). Deprecate before removal (`agent-safety`).",
            "- 2. **Build:** `AgentKit/tools/uak build` (ask human to close editor for structural changes; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "+ 2. **Build:** `AgentKit/tools/uak build` (for structural changes, close with `AgentKit/tools/uak editor close` — ask human only if unsaved work blocks it — then reopen with `AgentKit/tools/uak editor` after if it was open; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "  3. **Linked Blueprints (after step 2):** compile up to 25 confirmed Blueprint impact hits without saving:",
            "     - `ue_graph_compile` (no `save`) while open, or one `AgentKit/tools/uak py FILE --headless` run while closed."
        ],
        [
            "  **Final message to the human:**",
            "  - Attach the report via `report` skill (`AgentKit/tools/uak report`); never paste the report or file list in chat (at most one line saying it is attached).",
            "- - Summarize verification (commands + results), open risks, anything not verified, and human next actions (reopen editor, review/submit files, save assets).",
            "+ - Summarize verification (commands + results), open risks, anything not verified, and human next actions (review/submit files, save assets, or close/reopen editor if unsaved changes blocked `uak editor close`).",
            "  - If `AgentKit/tools/uak start` or `AgentKit/tools/uak doctor` printed `\"Kit problems recorded: run \\`uak problems\\` and give the file to the kit maintainer.\"`, repeat that line once at the end.",
            "  "
        ],
        [
            "  **Final message to the human:**",
            "  - Attach the report via `report` skill (`AgentKit/tools/uak report`); never paste the report or file list in chat (at most one line saying it is attached).",
            "- - Summarize verification (commands + results), open risks, anything not verified, and human next actions (reopen editor, review/submit changelist, save assets).",
            "+ - Summarize verification (commands + results), open risks, anything not verified, and human next actions (review/submit changelist, save assets, or close/reopen editor if unsaved changes blocked `uak editor close`).",
            "  - If `AgentKit/tools/uak start` or `AgentKit/tools/uak doctor` printed `\"Kit problems recorded: run \\`uak problems\\` and give the file to the kit maintainer.\"`, repeat that line once at the end.",
            "  "
        ],
        [
            "  1. **Redirect check (before build/compile):** any renamed or removed reflected name (class, struct, enum, property, function) or gameplay tag with an asset hit (before or after the change) needs a `[CoreRedirects]` or `GameplayTagRedirects` line in the same change.",
            "     - `AgentKit/tools/uak impact OLDNAME` (exact form per `uak-impact` skill) must show a plain `redirect line` with no `warning:` (`redirect line (...)`, partial/`--under` answers, and `assets: not checked` prove nothing — run unchecked targets alone; renamed parent tags also need child-tag redirects). Without it, the owning specialist adds it (or you do for solo steps). Deprecate before removal (`agent-safety`).",
            "- 2. **Build:** `AgentKit/tools/uak build` (ask human to close editor for structural changes; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "+ 2. **Build:** `AgentKit/tools/uak build` (for structural changes, close with `AgentKit/tools/uak editor close` — ask human only if unsaved work blocks it — then reopen with `AgentKit/tools/uak editor` after if it was open; never `--force`; use `--background` + `AgentKit/tools/uak jobs` for long builds). Run `AgentKit/tools/uak check` (`headers`, `includes`, `analyze`, `assets`, `refs`) as needed.",
            "  3. **Linked Blueprints (after step 2):** compile up to 25 confirmed Blueprint impact hits without saving:",
            "     - `BlueprintTools` `compile_blueprint` (no `save_assets`) while open, or one `AgentKit/tools/uak py FILE --headless` run while closed."
        ]
    ],
    "AgentKit/rules/agent-safety.md": [
        [
            "  - Autonomy: `balanced`. A \"yes\" covers one action, not a category.",
            "  - Always ask first: VCS submit/push/shelve or reverting others' work; deleting assets, maps, or source; editing engine source; writing outside the workspace (your scratch files go in `AgentKit/.local/scratch/`); adding or exposing credentials/keys.",
            "- - Also ask before: packaging/cooking; mass refactors (>10 files or public API/asset renames); editing `.uproject`/`.uplugin`/plugins. Routine task edits, builds, tests, and editor/server runs need no ask.",
            "+ - Also ask before: packaging/cooking; mass refactors (>10 files or public API/asset renames); editing `.uproject`/`.uplugin`/plugins. Routine task edits, builds, tests, `AgentKit/tools/uak save`, and editor/server runs (including `AgentKit/tools/uak editor close|restart`) need no ask.",
            "  - Backups: snapshot locally modified files before re-editing (`AgentKit/tools/uak backup <file>`, stored in `AgentKit/.local/backups/`; `--restore --task` asks first). No `.bak` copies in workspace.",
            "  - Run `AgentKit/tools/uak impact <name|file>` before renaming, removing, retyping, or changing asset/config defaults. When asking: state action, why, affected files, and undo."
        ],
        [
            "  - Autonomy: `balanced`. A \"yes\" covers one action, not a category.",
            "  - Always ask first: VCS submit/push/shelve or reverting others' work; deleting assets, maps, or source; editing engine source; writing outside the workspace (your scratch files go in `AgentKit/.local/scratch/`); adding or exposing credentials/keys.",
            "- - Also ask before: packaging/cooking; mass refactors (>10 files or public API/asset renames); editing `.uproject`/`.uplugin`/plugins. Routine task edits, builds, tests, and editor/server runs need no ask.",
            "+ - Also ask before: packaging/cooking; mass refactors (>10 files or public API/asset renames); editing `.uproject`/`.uplugin`/plugins. Routine task edits, builds, tests, `AgentKit/tools/uak save`, and editor/server runs (including `AgentKit/tools/uak editor close|restart`) need no ask.",
            "  - Backups (no VCS): snapshot existing files before editing (`AgentKit/tools/uak backup <file>`, stored in `AgentKit/.local/backups/`; `--restore --task` asks first). No `.bak` copies; advise adding VCS.",
            "  - Run `AgentKit/tools/uak impact <name|file>` before renaming, removing, retyping, or changing asset/config defaults. When asking: state action, why, affected files, and undo."
        ]
    ],
    "AgentKit/rules/reporting.md": [
        [
            "  - Present every plan (in chat and in plan mode) in the fixed Plan format from `AgentKit/roles/director.md` (`# Plan:`, `## Goal`, `## Steps`, `## Affected (not changed)`, `## Verification`, optional `## Risks and decisions`): each numbered step under `## Steps` names the owning specialist and concrete project or `/Game/...` paths, with `(new)` for new files and `delete` for removals. Put changes in a revised plan under `## Revision notes`, never inside `## Steps`.",
            "  - A plan mode allows no command before the owner's yes, so `AgentKit/tools/uak report --plan` cannot run first. In Claude Code's plan mode the hooks make the planned report and live checklist from the plan using those exact headings when you hand it over for approval: attach none. In another agent's, attach the planned report right after the yes, before any change.",
            "+ - **Multiple plan options:** when the owner asks for multiple plan options, use `## Option A: <title>`, `## Option B: <title>`, ... in plan mode (hooks split them automatically), or outside plan mode attach each option separately with `AgentKit/tools/uak report --plan --option \"Option A\"`, `--option \"Option B\"`, etc. Once the owner picks an option, attach the final single plan with `AgentKit/tools/uak report --plan` (no `--option`).",
            "  ",
            "  ### What the report contains, in order"
        ]
    ],
    "AgentKit/rules/ue-build.md": [
        [
            "  - Build only with `AgentKit/tools/uak build` (`--target editor|game|server|client`, `--config`, `--platform`). With the editor open it uses Live Coding.",
            "  - Live Coding: `.cpp` function bodies only. Full build, editor closed, for: changed `UCLASS`/`USTRUCT`/`UENUM`/`UPROPERTY`/`UFUNCTION`, class layout, constructor defaults, new files/modules, `Build.cs`/`Target.cs`/`.uproject`/`.uplugin`. This holds whatever another tool's skill says (Epic's `unreal-mcp` and `create-toolset` skills reach for Live Coding after any C++ edit).",
            "- - Never build the Editor target while the editor is open (DLLs locked: \"Unable to build while Live Coding is active\"). Ask the human to save and close it; do not pass `--force` on your own.",
            "+ - Never build the Editor target while the editor is open (DLLs locked: \"Unable to build while Live Coding is active\"). Close it with `AgentKit/tools/uak editor close` (checks unsaved work first; ask the human if it refuses); never pass `--force` on your own.",
            "  - Long builds: `AgentKit/tools/uak build --background`, then `AgentKit/tools/uak jobs` to follow. One build at a time.",
            "  - Fix the first error: UHT (header parser) errors come before compiler errors, compiler before linker."
        ]
    ],
    "AgentKit/rules/ue-editor-link.md": [
        [
            "  - Read before write; wrap edits in `with unreal.ScopedEditorTransaction(\"AgentKit: ...\"):` and save explicitly (`unreal.EditorAssetLibrary.save_asset`).",
            "  - Calls block the editor's game thread: keep calls short, no sleeps or unbounded loops.",
            "- - Editor closed: launch via `AgentKit/tools/uak editor` (per `agent-safety`) or run `AgentKit/tools/uak py FILE --headless`. Never start a headless editor while this project is open (it overwrites `Saved/Config/` editor ini files on exit; `AgentKit/tools/uak test` runs through the link instead).",
            "+ - Editor lifecycle & save: `AgentKit/tools/uak editor [open|close|restart] [--save]` and `AgentKit/tools/uak save [ASSET...]` (per `agent-safety`). `close`/`restart` check unsaved work and PIE first and never force-kill; `uak save` backs up existing `.uasset`/`.umap` files into `AgentKit/.local/backups/` before saving all dirty packages (no ask needed). Never start a headless editor beside an open one (`Saved/Config/` overwrite; `AgentKit/tools/uak test` runs through the link).",
            "  - CLI shortcuts: `AgentKit/tools/uak py -c \"...\" --live`, `AgentKit/tools/uak console \"stat unit\"`.",
            "- - Never run `quit`/`exit`, reload/close maps, or save over the human's unsaved work (check dirty packages first). When external instructions say \"save everything first\", ask the human to save; you save only what your task changed.",
            "+ - Never run raw `quit`/`exit`, force-kill the editor, reload/close maps, or run raw unbacked-up Save All (`save_dirty_packages` / `save_directory`): use `AgentKit/tools/uak save` for Save All (backed up first), or save only what your task changed.",
            "  ",
            "  ## Details"
        ],
        [
            "  - **Building:** Epic's skill uses Live Coding after any C++ edit. Here Live Coding is for existing function bodies only; any new/changed `UPROPERTY`, `UFUNCTION`, `UCLASS`, `USTRUCT`, or `UENUM` requires `AgentKit/tools/uak build` with the editor closed (`ue-build`).",
            "    - Epic's Unreal MCP page agrees for tool functions (new `UFUNCTION` needs an editor restart); even where Epic's Live Coding page mentions structural changes (Object Reinstancing), this project still requires a full build.",
            "- - **Saving:** Never save the human's unsaved work — ask them to save first, then save only assets this task changed.",
            "+ - **Saving:** Never run raw unbacked-up Save All over the human's unsaved work — use `AgentKit/tools/uak save` (which snapshots existing dirty `.uasset`/`.umap` files into `AgentKit/.local/backups/` first, no ask needed), or save only the assets this task changed.",
            "  - **Turning MCP on:** Do not edit `.uproject` (`ModelContextProtocol`, `AllToolsets`) or `Saved/` ini files; AgentKit setup manages activation and `AgentKit/tools/uak doctor` reports state.",
            "    - `Saved/` is never edited by agents."
        ],
        [
            "  - Read before write (`get_properties` before `set_properties`); save explicitly (`AssetTools` `save_assets`).",
            "  - Calls block the editor's game thread: keep calls short, no sleeps or unbounded loops.",
            "- - Editor closed: launch via `AgentKit/tools/uak editor` (per `agent-safety`) or run `AgentKit/tools/uak py FILE --headless`. Never start a headless editor while this project is open (it overwrites `Saved/Config/` editor ini files on exit; `AgentKit/tools/uak test` runs through the link instead).",
            "- - Editor Python when no tool fits: ask the human to close the editor for `AgentKit/tools/uak py FILE --headless`, or switch to the bridge via setup.",
            "- - Never run `quit`/`exit`, reload/close maps, or save over the human's unsaved work (check dirty packages first). When external instructions say \"save everything first\", ask the human to save; you save only what your task changed.",
            "+ - Editor lifecycle & save: `AgentKit/tools/uak editor [open|close|restart] [--save]` and `AgentKit/tools/uak save [ASSET...]` (per `agent-safety`). `close`/`restart` check unsaved work and PIE first and never force-kill; `uak save` backs up existing `.uasset`/`.umap` files into `AgentKit/.local/backups/` before saving all dirty packages (no ask needed). Never start a headless editor beside an open one (`Saved/Config/` overwrite; `AgentKit/tools/uak test` runs through the link).",
            "+ - Editor Python when no tool fits: close via `AgentKit/tools/uak editor close` (ask human if unsaved), then `AgentKit/tools/uak py FILE --headless`, or switch to bridge via setup.",
            "+ - Never run raw `quit`/`exit`, force-kill the editor, reload/close maps, or run raw unbacked-up Save All (`save_dirty_packages` / `save_directory`): use `AgentKit/tools/uak save` for Save All (backed up first), or save only what your task changed.",
            "  ",
            "  ## Details"
        ],
        [
            "  - **Building:** Epic's skill uses Live Coding after any C++ edit. Here Live Coding is for existing function bodies only; any new/changed `UPROPERTY`, `UFUNCTION`, `UCLASS`, `USTRUCT`, or `UENUM` requires `AgentKit/tools/uak build` with the editor closed (`ue-build`).",
            "    - Epic's Unreal MCP page agrees for tool functions (new `UFUNCTION` needs an editor restart); even where Epic's Live Coding page mentions structural changes (Object Reinstancing), this project still requires a full build.",
            "- - **Saving:** Never save the human's unsaved work — ask them to save first, then save only assets this task changed.",
            "+ - **Saving:** Never run raw unbacked-up Save All over the human's unsaved work — use `AgentKit/tools/uak save` (which snapshots existing dirty `.uasset`/`.umap` files into `AgentKit/.local/backups/` first, no ask needed), or save only the assets this task changed.",
            "  - **Turning MCP on:** Do not edit `.uproject` (`ModelContextProtocol`, `AllToolsets`) or `Saved/` ini files; AgentKit setup manages activation and `AgentKit/tools/uak doctor` reports state.",
            "    - Setup enables individual toolsets, not `AllToolsets`. Adding `AllToolsets` is the human's choice; `Saved/` is never edited by agents."
        ]
    ],
    "AgentKit/tools/overlay.py": [
        [
            "          self.last = 0.0",
            "          self.plan = []              # the agent's own step list: [{\"id\", \"text\", \"status\"}], in its order",
            "+         self.plan_options = []      # multiple plan options: [{\"label\", \"title\", \"recommended\", \"steps\", \"report\"}]",
            "+         self.plan_opt_sel = 0       # index of the currently selected plan option in plan_options",
            "          self.now_by = {}            # actor key -> the latest work line of each specialist/helper running right now",
            "          self.task_started = 0.0     # when the task began (the timer)"
        ],
        [
            "      # what belongs to one task; everything else (the roles, the history) goes on from task to task",
            "      PER_TASK = (\"current\", \"say\", \"task\", \"steps\", \"step_keys\", \"worked\", \"ephemeral\", \"actor_meta\", \"static_note\",",
            "-                 \"files\", \"build\", \"tests\", \"finished\", \"last\", \"plan\", \"task_started\", \"list_ts\", \"list_body\",",
            "-                 \"list_planned\", \"list_passed\", \"hint\", \"session\", \"own_start\", \"provisional\", \"asked\")",
            "+                 \"files\", \"build\", \"tests\", \"finished\", \"last\", \"plan\", \"plan_options\", \"plan_opt_sel\", \"task_started\",",
            "+                 \"list_ts\", \"list_body\", \"list_planned\", \"list_passed\", \"hint\", \"session\", \"own_start\", \"provisional\",",
            "+                 \"asked\")",
            "  ",
            "      def base_role(self, key):"
        ],
        [
            "              elif key == \"plan\":",
            "                  value = [dict(x) for x in value]",
            "+             elif key == \"plan_options\":",
            "+                 value = [dict(x, steps=[dict(s) for s in x.get(\"steps\", ())]) for x in value]",
            "              elif isinstance(value, (list, set, dict)):",
            "                  value = type(value)(value)"
        ],
        [
            "          self.build, self.tests = self.build or prev.build, self.tests or prev.tests",
            "          self.plan = self.plan or [dict(x) for x in prev.plan]",
            "+         if not self.plan_options and getattr(prev, \"plan_options\", None):",
            "+             self.plan_options = [dict(x, steps=[dict(s) for s in x.get(\"steps\", ())]) for x in prev.plan_options]",
            "+             self.plan_opt_sel = getattr(prev, \"plan_opt_sel\", 0)",
            "          if not self.list_ts or self.list_passed:",
            "              self.list_ts, self.list_body = prev.list_ts, prev.list_body"
        ],
        [
            "                  \"ch\": sum(1 for x in self.files.values() if x[\"edit\"]),",
            "                  \"tests\": bool(self.tests.get(\"ok\")) if self.tests else None,",
            "-                 \"list\": bool(self.list_ts and self.list_body), \"ph\": self.phase()}",
            "+                 \"list\": bool(self.list_ts and (self.list_body or self.plan_options)), \"ph\": self.phase()}",
            "  ",
            "      def news(self):"
        ],
        [
            "                      break",
            "              if self.list_planned:",
            "-                 self._report_steps(e.get(\"steps\"), who)     # 7.99",
            "+                 if isinstance(e.get(\"plan_options\"), list) and e[\"plan_options\"]:",
            "+                     self._set_plan_options(e[\"plan_options\"], who)",
            "+                     sel_opt = self.active_plan_option()",
            "+                     if sel_opt and sel_opt.get(\"report\"):",
            "+                         self.list_body = (\"report\", sel_opt[\"report\"])",
            "+                 elif isinstance(e.get(\"option\"), str) and e[\"option\"].strip():",
            "+                     self._merge_plan_option(",
            "+                         e[\"option\"].strip(), str(e.get(\"option_title\") or e[\"option\"]).strip(),",
            "+                         bool(e.get(\"recommended\")), e.get(\"steps\"),",
            "+                         e.get(\"report\") if isinstance(e.get(\"report\"), str) else \"\", who)",
            "+                     sel_opt = self.active_plan_option()",
            "+                     if sel_opt and sel_opt.get(\"report\"):",
            "+                         self.list_body = (\"report\", sel_opt[\"report\"])",
            "+                 else:",
            "+                     self.plan_options, self.plan_opt_sel = [], 0",
            "+                     self._report_steps(e.get(\"steps\"), who)     # 7.99",
            "+             else:",
            "+                 self.plan_options, self.plan_opt_sel = [], 0",
            "              # 7.6: a new plan made at a word on the plan: it joins the planning group (the newest plan is its plan)",
            "              prev = self._open_before() if self.list_planned and self.provisional else None"
        ],
        [
            "          if kind == \"approved\":      # 7.99: the human said yes to the plan; the line carries its steps",
            "              self.approved_at = ts",
            "-             if isinstance(e.get(\"todos\"), list):",
            "+             if isinstance(e.get(\"plan_options\"), list) and e[\"plan_options\"]:",
            "+                 self._set_plan_options(e[\"plan_options\"], who)",
            "+             elif isinstance(e.get(\"todos\"), list):",
            "+                 self.plan_options, self.plan_opt_sel = [], 0",
            "                  self._todos(e, who)",
            "              return"
        ],
        [
            "          if actor_key != DIRECTOR:",
            "              self.now_by[actor_key] = {\"ts\": ts, \"who\": who, \"kind\": kind, \"what\": what, \"why\": why}",
            "-         if isinstance(e.get(\"todos\"), list):        # the whole list at once (TodoWrite)",
            "+         if isinstance(e.get(\"plan_options\"), list) and e[\"plan_options\"]:",
            "+             self._set_plan_options(e[\"plan_options\"], who)",
            "+         elif isinstance(e.get(\"todos\"), list):        # the whole list at once (TodoWrite)",
            "              self._todos(e, who)",
            "          if is_static and not ephemeral and who not in self.roles:"
        ],
        [
            "          self.plan_prev = [] if carry else (unfinished or ([] if self.plan else self.plan_prev))",
            "          self.plan = [dict(p) for p in self.plan if p.get(\"src\") in BORROWED] if carry else []",
            "+         if carry:",
            "+             self.plan_options = [dict(o, steps=[dict(s) for s in o.get(\"steps\", ())]) for o in self.plan_options]",
            "+         else:",
            "+             self.plan_options, self.plan_opt_sel = [], 0",
            "  ",
            "      def _borrowed(self):"
        ],
        [
            "          report's. The agent's own list takes their place; a helper's never does.\"\"\"",
            "          return bool(self.plan) and all(p.get(\"src\") in BORROWED for p in self.plan)",
            "+ ",
            "+     def _norm_plan_options(self, raw_opts):",
            "+         out = []",
            "+         for idx, o in enumerate(raw_opts[:8]):",
            "+             if not isinstance(o, dict):",
            "+                 continue",
            "+             label = str(o.get(\"label\") or (\"Option %d\" % (idx + 1))).strip()[:24]",
            "+             title = str(o.get(\"title\") or label).strip()[:120]",
            "+             raw_steps = o.get(\"steps\") if isinstance(o.get(\"steps\"), list) else []",
            "+             steps = []",
            "+             for si, st in enumerate(raw_steps[:40]):",
            "+                 if isinstance(st, dict):",
            "+                     txt = str(st.get(\"text\") or \"\").strip()",
            "+                     status = str(st.get(\"status\") or \"pending\")",
            "+                 else:",
            "+                     txt = str(st or \"\").strip()",
            "+                     status = \"pending\"",
            "+                 if txt:",
            "+                     steps.append({\"id\": \"opt%d_%d\" % (idx, si), \"text\": txt, \"status\": status, \"src\": \"plan\"})",
            "+             rep = o.get(\"report\") if isinstance(o.get(\"report\"), str) and o[\"report\"].strip() else (",
            "+                 o.get(\"body\") if isinstance(o.get(\"body\"), str) and o[\"body\"].strip() else \"\")",
            "+             if steps or rep:",
            "+                 out.append({\"label\": label, \"title\": title, \"recommended\": bool(o.get(\"recommended\")),",
            "+                             \"steps\": steps, \"report\": rep})",
            "+         return out",
            "+ ",
            "+     def _sync_plan_from_option(self, who=DIRECTOR):",
            "+         if who != DIRECTOR or not self.plan_options:",
            "+             return",
            "+         if self.plan and not self._borrowed():",
            "+             return",
            "+         sel = max(0, min(len(self.plan_options) - 1, int(self.plan_opt_sel)))",
            "+         self.plan_opt_sel = sel",
            "+         steps = self.plan_options[sel].get(\"steps\") or []",
            "+         if steps:",
            "+             self.plan = [dict(s) for s in steps]",
            "+ ",
            "+     def _set_plan_options(self, raw_opts, who=DIRECTOR):",
            "+         if who != DIRECTOR:",
            "+             return",
            "+         prev_label = \"\"",
            "+         if self.plan_options and 0 <= self.plan_opt_sel < len(self.plan_options):",
            "+             prev_label = str(self.plan_options[self.plan_opt_sel].get(\"label\") or \"\").lower()",
            "+         prev_reports = dict((str(o.get(\"label\") or \"\").lower(), o.get(\"report\") or \"\") for o in self.plan_options)",
            "+         norm = self._norm_plan_options(raw_opts)",
            "+         if not norm:",
            "+             return",
            "+         # Keep existing option report bodies when a lightweight tool event updates only option steps/titles.",
            "+         for o in norm:",
            "+             if not o[\"report\"] and prev_reports.get(o[\"label\"].lower()):",
            "+                 o[\"report\"] = prev_reports[o[\"label\"].lower()]",
            "+         self.plan_options = norm",
            "+         keep_i = next((i for i, o in enumerate(norm) if o[\"label\"].lower() == prev_label), None)",
            "+         if keep_i is not None:",
            "+             self.plan_opt_sel = keep_i",
            "+         else:",
            "+             rec_i = next((i for i, o in enumerate(norm) if o.get(\"recommended\")), 0)",
            "+             self.plan_opt_sel = rec_i",
            "+         self._sync_plan_from_option(who)",
            "+ ",
            "+     def _merge_plan_option(self, label, title, recommended, raw_steps, report, who=DIRECTOR):",
            "+         if who != DIRECTOR or not label:",
            "+             return",
            "+         item_list = self._norm_plan_options([{\"label\": label, \"title\": title or label, \"recommended\": recommended,",
            "+                                               \"steps\": raw_steps or [], \"report\": report or \"\"}])",
            "+         if not item_list:",
            "+             return",
            "+         entry = item_list[0]",
            "+         opts = [dict(o, steps=[dict(s) for s in o.get(\"steps\", ())]) for o in self.plan_options]",
            "+         idx = next((i for i, o in enumerate(opts) if o[\"label\"].lower() == entry[\"label\"].lower()), None)",
            "+         if idx is not None:",
            "+             if not entry[\"report\"] and opts[idx].get(\"report\"):",
            "+                 entry[\"report\"] = opts[idx][\"report\"]",
            "+             opts[idx] = entry",
            "+         elif len(opts) < 8:",
            "+             opts.append(entry)",
            "+         else:",
            "+             opts[-1] = entry",
            "+         self.plan_options = opts",
            "+         if len(opts) == 1:",
            "+             self.plan_opt_sel = 0",
            "+         elif entry.get(\"recommended\") and not any(o.get(\"recommended\") for i, o in enumerate(opts)",
            "+                                                   if i != (idx if idx is not None else len(opts) - 1)):",
            "+             self.plan_opt_sel = idx if idx is not None else len(opts) - 1",
            "+         self.plan_opt_sel = max(0, min(len(opts) - 1, self.plan_opt_sel))",
            "+         self._sync_plan_from_option(who)",
            "+ ",
            "+     def active_plan_options(self):",
            "+         \"\"\"Return multiple plan options for the PLAN box only while the plan is still draft/borrowed (2+ options).\"\"\"",
            "+         opts = getattr(self, \"plan_options\", None) or []",
            "+         if len(opts) < 2:",
            "+             return []",
            "+         if self.plan and not self._borrowed():",
            "+             return []",
            "+         return opts",
            "+ ",
            "+     def active_plan_option(self):",
            "+         opts = getattr(self, \"plan_options\", None) or []",
            "+         if not opts:",
            "+             return None",
            "+         sel = max(0, min(len(opts) - 1, int(getattr(self, \"plan_opt_sel\", 0))))",
            "+         return opts[sel]",
            "+ ",
            "+     def select_plan_option(self, index):",
            "+         opts = getattr(self, \"plan_options\", None) or []",
            "+         if not opts:",
            "+             return",
            "+         sel = max(0, min(len(opts) - 1, int(index)))",
            "+         self.plan_opt_sel = sel",
            "+         opt = opts[sel]",
            "+         if opt.get(\"report\"):",
            "+             self.list_body = (\"report\", opt[\"report\"])",
            "+         if not self.plan or self._borrowed():",
            "+             steps = opt.get(\"steps\") or []",
            "+             self.plan = [dict(s) for s in steps]",
            "  ",
            "      def _report_steps(self, steps, who):"
        ],
        [
            "              body = planned.get(\"report\")",
            "              self.list_body = (\"report\", body) if isinstance(body, str) and body.strip() else None",
            "+             if isinstance(planned.get(\"plan_options\"), list) and planned[\"plan_options\"]:",
            "+                 self._set_plan_options(planned[\"plan_options\"], DIRECTOR)",
            "+                 sel_opt = self.active_plan_option()",
            "+                 if sel_opt and sel_opt.get(\"report\"):",
            "+                     self.list_body = (\"report\", sel_opt[\"report\"])",
            "          if e.get(\"begins\"):",
            "              self.plan_prev = unfinished",
            "              if plan:",
            "                  self.plan = plan",
            "-             elif planned and not unfinished:",
            "+             elif planned and not unfinished and not self.plan:",
            "                  self._report_steps(planned.get(\"steps\"), DIRECTOR)",
            "          else:"
        ],
        [
            "          if any(p.get(\"status\") != \"completed\" for p in donor.plan):",
            "              feed.plan = [dict(p) for p in donor.plan]",
            "+         if getattr(donor, \"plan_options\", None):",
            "+             feed.plan_options = [dict(o, steps=[dict(s) for s in o.get(\"steps\", ())]) for o in donor.plan_options]",
            "+             feed.plan_opt_sel = getattr(donor, \"plan_opt_sel\", 0)",
            "          feed.plan_names.update(donor.plan_names)",
            "          feed.plan_prev = [dict(p) for p in donor.plan_prev]"
        ],
        [
            "          # the last touched-files list an agent sent (6.6): its blocks, the icon's place in the top bar, its window",
            "          self.list_doc, self.list_key, self.list_checked, self.list_file = None, None, 0.0, None",
            "+         self.list_compare = False",
            "+         self.list_tab_bar, self.list_tab_sep, self.list_body_host = None, None, None",
            "+         self.list_single_frame, self.list_cmp_frame, self.list_cmp_rules, self.list_cmp_bars = None, None, [], []",
            "          self.list_new, self.list_zone, self.list_win, self.list_text = 0.0, None, None, None",
            "          self.list_clicked, self.list_rules, self.list_note = 0.0, [], None"
        ],
        [
            "              self.toggle_list()",
            "              return",
            "+         if not moved and zone.startswith(\"planopt:\"):      # multi-option plan tabs and Compare chip in PLAN box",
            "+             arg = zone.split(\":\", 1)[1]",
            "+             if arg == \"cmp\":",
            "+                 self.open_list_compare()",
            "+             else:",
            "+                 try:",
            "+                     self.select_plan_option(int(arg))",
            "+                 except ValueError:",
            "+                     pass",
            "+             return",
            "          if not moved and zone.startswith(\"task:\"):",
            "              if zone in self.targets:"
        ],
        [
            "  ",
            "      # -- the touched-files list --------------------------------------------------------------------------------------",
            "+     @staticmethod",
            "+     def _blocks_file_count(blocks):",
            "+         count, counting = 0, True",
            "+         for b in blocks or ():",
            "+             if b[\"t\"] == \"h\":",
            "+                 counting = not b[\"text\"].lower().startswith(\"affected\")",
            "+             elif b[\"t\"] == \"file\" and counting:",
            "+                 count += 1",
            "+         return count",
            "+ ",
            "+     def _parse_option_blocks(self, opt, ts):",
            "+         rep = opt.get(\"report\") or opt.get(\"body\") or \"\"",
            "+         if isinstance(rep, str) and rep.strip():",
            "+             parsed = parse_list({\"ts\": ts, \"format\": \"report\", \"body\": rep})",
            "+             if parsed and parsed.get(\"blocks\"):",
            "+                 return parsed[\"blocks\"]",
            "+         blocks = []",
            "+         title = str(opt.get(\"title\") or opt.get(\"label\") or \"\").strip()",
            "+         if title:",
            "+             blocks.append({\"t\": \"meta\", \"text\": \"Task: %s \\u00b7 plan, nothing changed yet\" % title})",
            "+         steps = opt.get(\"steps\") or []",
            "+         if steps:",
            "+             blocks.append({\"t\": \"h\", \"text\": \"What I will do and why\"})",
            "+             for st in steps:",
            "+                 txt = st.get(\"text\") if isinstance(st, dict) else str(st)",
            "+                 if txt and str(txt).strip():",
            "+                     blocks.append({\"t\": \"step\", \"text\": str(txt).strip()})",
            "+         return blocks",
            "+ ",
            "      def sync_list(self):",
            "          \"\"\"Take in the touched-files list of the task on view. A task's list is in its own `list` line of the log."
        ],
        [
            "          key = doc = None",
            "          dsess = getattr(df, \"session\", \"\") or \"\"",
            "-         if df.list_ts and df.list_body:",
            "-             key = (\"line\", dsess, df.task_started, df.list_ts)",
            "-             doc = {\"ts\": df.list_ts, \"format\": df.list_body[0], \"body\": df.list_body[1]}",
            "-         elif df.list_ts and df is self.feed and self.demo is None and self.local:",
            "+         df_opts = getattr(df, \"plan_options\", None) or []",
            "+         sel_i = max(0, min(len(df_opts) - 1, int(getattr(df, \"plan_opt_sel\", 0)))) if df_opts else 0",
            "+         file_doc = None",
            "+         need_file = (not df.list_body or (df.list_planned and df_opts and any(not o.get(\"report\") for o in df_opts)))",
            "+         if df.list_ts and need_file and df is self.feed and self.demo is None and self.local:",
            "              now = time.time()",
            "              if self.list_file is None or self.list_file[0] != df.list_ts or now - self.list_checked > 2.0:"
        ],
        [
            "                  same = False",
            "              if same:",
            "-                 key, doc = (\"file\", dsess, df.task_started, df.list_ts), got",
            "+                 file_doc = got",
            "+         raw_opts = []",
            "+         if df.list_planned:",
            "+             if len(df_opts) >= 2:",
            "+                 fmap = {}",
            "+                 if isinstance(file_doc, dict) and isinstance(file_doc.get(\"options\"), list):",
            "+                     for fo in file_doc[\"options\"]:",
            "+                         if isinstance(fo, dict) and fo.get(\"label\"):",
            "+                             fmap[str(fo[\"label\"]).lower()] = fo",
            "+                 for o in df_opts:",
            "+                     fo = fmap.get(str(o.get(\"label\") or \"\").lower())",
            "+                     rep = o.get(\"report\") or (fo.get(\"body\") if fo else \"\") or \"\"",
            "+                     raw_opts.append({\"label\": o[\"label\"], \"title\": o.get(\"title\") or o[\"label\"],",
            "+                                      \"recommended\": bool(o.get(\"recommended\")), \"steps\": o.get(\"steps\") or [],",
            "+                                      \"report\": rep})",
            "+             elif isinstance(file_doc, dict) and isinstance(file_doc.get(\"options\"), list) and \\",
            "+                     len(file_doc[\"options\"]) >= 2:",
            "+                 raw_opts = [o for o in file_doc[\"options\"] if isinstance(o, dict)]",
            "+         elif len(df_opts) >= 2 and getattr(df, \"active_plan_options\", lambda: [])():",
            "+             # Lightweight plan-mode options (before planned-report arrives) still populate the popup/tabs.",
            "+             raw_opts = list(df_opts)",
            "+         if len(raw_opts) >= 2:",
            "+             ts_val = df.list_ts or getattr(df, \"last\", 0.0) or time.time()",
            "+             sel_i = max(0, min(len(raw_opts) - 1, sel_i))",
            "+             opt_sig = tuple((str(o.get(\"label\") or \"\"), len(o.get(\"report\") or o.get(\"body\") or \"\"),",
            "+                              len(o.get(\"steps\") or ())) for o in raw_opts)",
            "+             key = (\"opts\", dsess, df.task_started, ts_val, sel_i, opt_sig)",
            "+         elif df.list_ts and df.list_body:",
            "+             key = (\"line\", dsess, df.task_started, df.list_ts)",
            "+             doc = {\"ts\": df.list_ts, \"format\": df.list_body[0], \"body\": df.list_body[1]}",
            "+         elif file_doc is not None:",
            "+             key, doc = (\"file\", dsess, df.task_started, df.list_ts), file_doc",
            "          if key == self.list_key:",
            "              return",
            "          self.list_key = key",
            "-         self.list_doc = parse_list(doc) if doc else None",
            "+         if len(raw_opts) >= 2:",
            "+             ts_val = df.list_ts or getattr(df, \"last\", 0.0) or time.time()",
            "+             parsed_opts = []",
            "+             for o in raw_opts:",
            "+                 blocks = self._parse_option_blocks(o, ts_val)",
            "+                 parsed_opts.append({",
            "+                     \"label\": str(o.get(\"label\") or \"Option\"),",
            "+                     \"title\": str(o.get(\"title\") or o.get(\"label\") or \"Option\"),",
            "+                     \"recommended\": bool(o.get(\"recommended\")),",
            "+                     \"steps\": list(o.get(\"steps\") or []),",
            "+                     \"blocks\": blocks,",
            "+                     \"files_count\": self._blocks_file_count(blocks),",
            "+                     \"ts\": ts_val,",
            "+                 })",
            "+             sel_i = max(0, min(len(parsed_opts) - 1, sel_i))",
            "+             self.list_doc = {\"ts\": ts_val, \"planned\": True, \"blocks\": parsed_opts[sel_i][\"blocks\"],",
            "+                              \"options\": parsed_opts, \"selected\": sel_i}",
            "+         else:",
            "+             self.list_doc = parse_list(doc) if doc else None",
            "+             if self.list_doc:",
            "+                 self.list_doc[\"planned\"] = bool(df.list_planned)   # 7.5: the plan's preview of what will change",
            "          if self.list_doc:",
            "-             self.list_doc[\"planned\"] = bool(df.list_planned)       # 7.5: the plan's preview of what will change",
            "              # news gets a blinking frame for a moment; a list that was there when the window opened does not",
            "              fresh = df is self.feed and time.time() - self.started > 3 and self.now() - self.list_doc[\"ts\"] < 20"
        ],
        [
            "          elif self.list_win is not None:",
            "              self.close_list()               # the task on view has no list: no window for another task's",
            "+ ",
            "+     def select_plan_option(self, index):",
            "+         \"\"\"Switch the active plan option on the viewed task, updating PLAN box, file count, and open popup.\"\"\"",
            "+         df = self.viewed()",
            "+         if hasattr(df, \"select_plan_option\"):",
            "+             df.select_plan_option(index)",
            "+         self.list_compare = False",
            "+         self.sync_list()",
            "+         if self.list_win is not None and self.list_doc:",
            "+             self._list_title()",
            "+             self.fill_list()",
            "+         self.redraw()",
            "+ ",
            "+     def _set_list_compare(self, on):",
            "+         self.list_compare = bool(on)",
            "+         if self.list_win is not None and self.list_doc:",
            "+             self._list_title()",
            "+             self.fill_list()",
            "+ ",
            "+     def open_list_compare(self):",
            "+         \"\"\"Open (or switch) the planned report popup directly to the side-by-side Compare view.\"\"\"",
            "+         self.sync_list()",
            "+         if not self.list_doc:",
            "+             return",
            "+         opts = self.list_doc.get(\"options\") or []",
            "+         self.list_compare = len(opts) >= 2",
            "+         if self.list_win is not None:",
            "+             self._list_title()",
            "+             self.fill_list()",
            "+             try:",
            "+                 self.list_win.lift()",
            "+             except self.tk.TclError:",
            "+                 pass",
            "+         else:",
            "+             self.open_list()",
            "  ",
            "      def _list_title(self):"
        ],
        [
            "          \"\"\"What the list on view is, in the window's words (7.6: the owner calls the touched-files list \"the",
            "          report\"; the plan's is \"the planned report\").\"\"\"",
            "-         return \"Planned report\" if self.list_doc and self.list_doc.get(\"planned\") else \"Report\"",
            "+         doc = self.list_doc",
            "+         if doc and doc.get(\"planned\"):",
            "+             opts = doc.get(\"options\") or []",
            "+             if len(opts) >= 2:",
            "+                 if getattr(self, \"list_compare\", False):",
            "+                     return \"Compare plan options (%d)\" % len(opts)",
            "+                 sel = max(0, min(len(opts) - 1, int(doc.get(\"selected\", 0))))",
            "+                 return \"Planned report - %s\" % opts[sel][\"label\"]",
            "+             return \"Planned report\"",
            "+         return \"Report\"",
            "  ",
            "      def planned_count(self):"
        ],
        [
            "          if not doc or not doc.get(\"planned\"):",
            "              return None",
            "-         count, counting = 0, True",
            "-         for b in doc[\"blocks\"]:",
            "-             if b[\"t\"] == \"h\":",
            "-                 counting = not b[\"text\"].lower().startswith(\"affected\")",
            "-             elif b[\"t\"] == \"file\" and counting:",
            "-                 count += 1",
            "-         return count",
            "+         return self._blocks_file_count(doc[\"blocks\"])",
            "  ",
            "      def toggle_list(self):"
        ],
        [
            "  ",
            "      def close_list(self):",
            "-         win, self.list_win, self.list_text, self.list_rules, self.list_note = self.list_win, None, None, [], None",
            "+         win = self.list_win",
            "+         self.list_win, self.list_text, self.list_rules, self.list_note = None, None, [], None",
            "+         self.list_tab_bar, self.list_tab_sep, self.list_body_host = None, None, None",
            "+         self.list_single_frame, self.list_cmp_frame, self.list_cmp_rules, self.list_cmp_bars = None, None, [], []",
            "+         self.list_compare = False",
            "          if win is not None:",
            "              try:"
        ],
        [
            "              pass",
            "  ",
            "-     def open_list(self):",
            "-         \"\"\"The list in a window of its own beside the overlay: themed like the main overlay, it can be moved,",
            "-         resized, scrolled and closed (its close button, Esc, or a second click on the icon).\"\"\"",
            "-         tk = self.tk",
            "-         if not self.list_doc:",
            "-             return",
            "-         if self.list_win is not None:",
            "-             try:",
            "-                 self.list_win.lift()",
            "-                 return",
            "-             except tk.TclError:",
            "-                 self.list_win = None",
            "-         k = max(1.0, min(1.6, self.scale()))",
            "-         w, h = int(560 * k), int(600 * k)",
            "-         sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()",
            "-         w, h = min(w, sw - 40), min(h, sh - 120)",
            "-         # beside the overlay: left of it, else right of it; where neither side has the room, narrower on the wider",
            "-         # side, and only then in the middle of the screen",
            "-         left, right = self.geo[0] - 14, sw - (self.geo[0] + self.geo[2] + 14)",
            "-         if left >= w:",
            "-             x = left - w",
            "-         elif right >= w:",
            "-             x = sw - right",
            "-         elif max(left, right) >= 340 * k:",
            "-             w = int(max(left, right))",
            "-             x = left - w if left >= right else sw - right",
            "-         else:",
            "-             x = max(0, (sw - w) // 2)",
            "-         y = max(0, min(self.geo[1], sh - h - 70))",
            "-         win, box = self._make_popup(self.list_words(), w, h, x, y, int(300 * k), int(200 * k), self.close_list, k=k)",
            "-         note = tk.Label(box, bg=PANEL, fg=DIM, anchor=\"w\", padx=int(14 * k), pady=int(5 * k),",
            "-                         font=self.font(11 * k), text=\"\")",
            "-         note.pack(side=\"bottom\", fill=\"x\")",
            "-         text = tk.Text(box, wrap=\"word\", bg=BG, fg=TEXT, bd=0, highlightthickness=0, padx=int(16 * k),",
            "-                        pady=int(12 * k), cursor=\"arrow\", insertwidth=0, selectbackground=\"#2f4a6b\",",
            "-                        selectforeground=TEXT, inactiveselectbackground=\"#2f4a6b\", font=self.font(13 * k),",
            "-                        exportselection=False)",
            "-         bar = _DarkScroll(tk, box, text.yview, orient=\"vertical\", bg=BG, k=k)",
            "-         text.configure(yscrollcommand=bar.set)",
            "-         bar.pack(side=\"right\", fill=\"y\")",
            "-         text.pack(side=\"left\", fill=\"both\", expand=True)",
            "-         if hasattr(win, \"_popup_grip\"):",
            "-             try:",
            "-                 win.tk.call(\"raise\", str(win._popup_grip))",
            "-             except tk.TclError:",
            "-                 pass",
            "-         mono = self.tkfont.Font(family=self._mono(), size=-max(7, int(12 * k)))",
            "-         self._list_mono = mono",
            "-         self._list_bar = bar",
            "+     def _configure_list_tags(self, text, k, mono):",
            "          for tag, opts in (",
            "                  (\"sent\", dict(font=self.font(11 * k), foreground=FAINT, spacing3=int(4 * k))),"
        ],
        [
            "              text.tag_configure(\"st_\" + key, foreground=color)",
            "          text.tag_raise(\"dot\")           # the dot keeps its yellow inside the legend's line too",
            "-         text.tag_bind(\"path\", \"<Button-1>\", self._list_path)",
            "-         text.tag_bind(\"path\", \"<Enter>\", lambda e: text.configure(cursor=\"hand2\"))",
            "-         text.tag_bind(\"path\", \"<Leave>\", lambda e: text.configure(cursor=\"arrow\"))",
            "-         text.bind(\"<Button-1>\", lambda e: text.focus_set(), add=\"+\")",
            "+         text.tag_bind(\"path\", \"<Button-1>\", lambda e, w=text: self._list_path(e, w))",
            "+         text.tag_bind(\"path\", \"<Enter>\", lambda e, w=text: w.configure(cursor=\"hand2\"))",
            "+         text.tag_bind(\"path\", \"<Leave>\", lambda e, w=text: w.configure(cursor=\"arrow\"))",
            "+         text.bind(\"<Button-1>\", lambda e, w=text: w.focus_set(), add=\"+\")",
            "+ ",
            "+     def open_list(self):",
            "+         \"\"\"The list in a window of its own beside the overlay: themed like the main overlay, it can be moved,",
            "+         resized, scrolled and closed (its close button, Esc, or a second click on the icon).\"\"\"",
            "+         tk = self.tk",
            "+         if not self.list_doc:",
            "+             return",
            "+         if self.list_win is not None:",
            "+             try:",
            "+                 self.list_win.lift()",
            "+                 return",
            "+             except tk.TclError:",
            "+                 self.list_win = None",
            "+         k = max(1.0, min(1.6, self.scale()))",
            "+         opts = self.list_doc.get(\"options\") or []",
            "+         sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()",
            "+         want_w = int(max(780, 340 * min(len(opts), 3)) * k) if (self.list_compare and len(opts) >= 2) else int(560 * k)",
            "+         w, h = min(want_w, sw - 40), min(int(600 * k), sh - 120)",
            "+         # beside the overlay: left of it, else right of it; where neither side has the room, narrower on the wider",
            "+         # side, and only then in the middle of the screen",
            "+         left, right = self.geo[0] - 14, sw - (self.geo[0] + self.geo[2] + 14)",
            "+         if left >= w:",
            "+             x = left - w",
            "+         elif right >= w:",
            "+             x = sw - right",
            "+         elif max(left, right) >= 340 * k:",
            "+             w = int(max(left, right))",
            "+             x = left - w if left >= right else sw - right",
            "+         else:",
            "+             x = max(0, (sw - w) // 2)",
            "+         y = max(0, min(self.geo[1], sh - h - 70))",
            "+         win, box = self._make_popup(self.list_words(), w, h, x, y, int(300 * k), int(200 * k), self.close_list, k=k)",
            "+         tab_bar = tk.Frame(box, bg=PANEL, bd=0, highlightthickness=0)",
            "+         tab_sep = tk.Frame(box, bg=LINE, height=1, bd=0, highlightthickness=0)",
            "+         note = tk.Label(box, bg=PANEL, fg=DIM, anchor=\"w\", padx=int(14 * k), pady=int(5 * k),",
            "+                         font=self.font(11 * k), text=\"\")",
            "+         note.pack(side=\"bottom\", fill=\"x\")",
            "+         body_host = tk.Frame(box, bg=BG, bd=0, highlightthickness=0)",
            "+         body_host.pack(side=\"top\", fill=\"both\", expand=True)",
            "+         single_frame = tk.Frame(body_host, bg=BG, bd=0, highlightthickness=0)",
            "+         single_frame.pack(fill=\"both\", expand=True)",
            "+         text = tk.Text(single_frame, wrap=\"word\", bg=BG, fg=TEXT, bd=0, highlightthickness=0, padx=int(16 * k),",
            "+                        pady=int(12 * k), cursor=\"arrow\", insertwidth=0, selectbackground=\"#2f4a6b\",",
            "+                        selectforeground=TEXT, inactiveselectbackground=\"#2f4a6b\", font=self.font(13 * k),",
            "+                        exportselection=False)",
            "+         bar = _DarkScroll(tk, single_frame, text.yview, orient=\"vertical\", bg=BG, k=k)",
            "+         text.configure(yscrollcommand=bar.set)",
            "+         bar.pack(side=\"right\", fill=\"y\")",
            "+         text.pack(side=\"left\", fill=\"both\", expand=True)",
            "+         if hasattr(win, \"_popup_grip\"):",
            "+             try:",
            "+                 win.tk.call(\"raise\", str(win._popup_grip))",
            "+             except tk.TclError:",
            "+                 pass",
            "+         mono = self.tkfont.Font(family=self._mono(), size=-max(7, int(12 * k)))",
            "+         self._list_mono = mono",
            "+         self._list_bar = bar",
            "+         self._list_k = k",
            "+         self._configure_list_tags(text, k, mono)",
            "          text.bind(\"<Configure>\", self._list_resized)",
            "          win.bind(\"<Escape>\", lambda e: self.close_list())",
            "          win.protocol(\"WM_DELETE_WINDOW\", self.close_list)",
            "          self.list_win, self.list_text, self.list_note = win, text, note",
            "+         self.list_tab_bar, self.list_tab_sep, self.list_body_host = tab_bar, tab_sep, body_host",
            "+         self.list_single_frame, self.list_cmp_frame = single_frame, None",
            "+         self.list_cmp_rules, self.list_cmp_bars = [], []",
            "          self._list_title()",
            "          self.fill_list()"
        ],
        [
            "      def _list_resized(self, e=None):",
            "          text = self.list_text",
            "-         if text is None:",
            "-             return",
            "-         width = max(40, text.winfo_width() - 2 * int(text.cget(\"padx\")) - 4)",
            "-         for rule in self.list_rules:",
            "+         if text is not None:",
            "+             width = max(40, text.winfo_width() - 2 * int(text.cget(\"padx\")) - 4)",
            "+             for rule in self.list_rules:",
            "+                 try:",
            "+                     rule.configure(width=width)",
            "+                 except self.tk.TclError:",
            "+                     pass",
            "+         for w_txt, rules in getattr(self, \"list_cmp_rules\", ()):",
            "              try:",
            "-                 rule.configure(width=width)",
            "+                 cw = max(40, w_txt.winfo_width() - 2 * int(w_txt.cget(\"padx\")) - 4)",
            "+                 for rule in rules:",
            "+                     rule.configure(width=cw)",
            "              except self.tk.TclError:",
            "                  pass",
            "  ",
            "-     def _list_path(self, e):",
            "+     def _list_path(self, e, text=None):",
            "          \"\"\"A click on a path selects all of it and copies it, ready to paste into the editor.\"\"\"",
            "-         text = self.list_text",
            "+         text = text or self.list_text",
            "          if text is None:",
            "              return"
        ],
        [
            "              pass",
            "  ",
            "-     def fill_list(self):",
            "-         \"\"\"Write the list into its window: the same parts in the same order as the visual in the chat.\"\"\"",
            "-         text, doc = self.list_text, self.list_doc",
            "-         if text is None or not doc:",
            "-             return",
            "+     def _render_report_blocks(self, text, blocks, rules_out, ts=0.0, planned=True, show_sent=True):",
            "          tk = self.tk",
            "          text.configure(state=\"normal\")",
            "          text.delete(\"1.0\", \"end\")",
            "-         self.list_rules = []",
            "  ",
            "          def rule():",
            "              line = tk.Frame(text, height=1, bg=LINE, width=40)",
            "-             self.list_rules.append(line)",
            "+             rules_out.append(line)",
            "              text.window_create(\"end\", window=line, align=\"center\")",
            "              text.insert(\"end\", \"\\n\", (\"rule\",))",
            "  ",
            "-         try:",
            "-             dts = _safe_ts(doc.get(\"ts\"), 0.0)",
            "-             when = time.localtime(dts) if dts > 0 else None",
            "-         except (OSError, OverflowError, ValueError, TypeError):",
            "-             when = None",
            "-         if when:",
            "-             day = \"today\" if time.strftime(\"%Y%m%d\", when) == time.strftime(\"%Y%m%d\") else \\",
            "-                 time.strftime(\"%d %b\" if when.tm_year == time.localtime().tm_year else \"%d %b %Y\", when)",
            "-             text.insert(\"end\", \"%s %s at %s\\n\" % (\"Planned report, sent\" if doc.get(\"planned\") else \"Report, sent\", day,",
            "-                                                   time.strftime(\"%H:%M\", when)), (\"sent\",))",
            "+         if show_sent:",
            "+             try:",
            "+                 dts = _safe_ts(ts, 0.0)",
            "+                 when = time.localtime(dts) if dts > 0 else None",
            "+             except (OSError, OverflowError, ValueError, TypeError):",
            "+                 when = None",
            "+             if when:",
            "+                 day = \"today\" if time.strftime(\"%Y%m%d\", when) == time.strftime(\"%Y%m%d\") else \\",
            "+                     time.strftime(\"%d %b\" if when.tm_year == time.localtime().tm_year else \"%d %b %Y\", when)",
            "+                 text.insert(\"end\", \"%s %s at %s\\n\" % (\"Planned report, sent\" if planned else \"Report, sent\", day,",
            "+                                                       time.strftime(\"%H:%M\", when)), (\"sent\",))",
            "          step = 0",
            "-         for b in doc[\"blocks\"]:",
            "+         for b in blocks:",
            "              kind = b[\"t\"]",
            "              if kind != \"step\":"
        ],
        [
            "                  text.insert(\"end\", b[\"text\"] + \"\\n\", (\"plain\",))",
            "          text.configure(state=\"disabled\")",
            "+ ",
            "+     def _list_build_tabs(self, opts, sel):",
            "+         tk = self.tk",
            "+         tab_bar, tab_sep, host = self.list_tab_bar, self.list_tab_sep, self.list_body_host",
            "+         if tab_bar is None or host is None:",
            "+             return",
            "+         for child in list(tab_bar.winfo_children()):",
            "+             try:",
            "+                 child.destroy()",
            "+             except tk.TclError:",
            "+                 pass",
            "+         if len(opts) < 2:",
            "+             tab_bar.pack_forget()",
            "+             if tab_sep is not None:",
            "+                 tab_sep.pack_forget()",
            "+             return",
            "+         k = getattr(self, \"_list_k\", 1.0)",
            "+         f_tab = self.font(11 * k, True)",
            "+         f_norm = self.font(11 * k)",
            "+         comparing = bool(getattr(self, \"list_compare\", False))",
            "+         # Compare all toggle pinned on the right so it stays reachable even with many options.",
            "+         cmp_btn = tk.Label(tab_bar, text=\"Compare all\", padx=int(10 * k), pady=int(6 * k), cursor=\"hand2\",",
            "+                            font=f_tab if comparing else f_norm,",
            "+                            bg=mix(ACCENT, PANEL, 0.72) if comparing else CARD,",
            "+                            fg=TEXT if comparing else DIM,",
            "+                            highlightthickness=1, highlightbackground=ACCENT if comparing else LINE)",
            "+         cmp_btn.pack(side=\"right\", padx=(int(6 * k), int(10 * k)), pady=int(6 * k))",
            "+         cmp_btn.bind(\"<Button-1>\", lambda e: self._set_list_compare(not self.list_compare))",
            "+         if not comparing:",
            "+             cmp_btn.bind(\"<Enter>\", lambda e, w=cmp_btn: w.configure(bg=CARD_HI, fg=TEXT))",
            "+             cmp_btn.bind(\"<Leave>\", lambda e, w=cmp_btn: w.configure(bg=CARD, fg=DIM))",
            "+         left_wrap = tk.Frame(tab_bar, bg=PANEL, bd=0, highlightthickness=0)",
            "+         left_wrap.pack(side=\"left\", fill=\"x\", expand=True, padx=(int(10 * k), 0), pady=int(6 * k))",
            "+         for i, opt in enumerate(opts):",
            "+             active = (not comparing) and i == sel",
            "+             txt = opt[\"label\"] + (\" \\u2605\" if opt.get(\"recommended\") else \"\")",
            "+             btn = tk.Label(left_wrap, text=txt, padx=int(10 * k), pady=int(6 * k), cursor=\"hand2\",",
            "+                            font=f_tab if active else f_norm,",
            "+                            bg=mix(ACCENT, PANEL, 0.72) if active else CARD,",
            "+                            fg=TEXT if active else DIM,",
            "+                            highlightthickness=1, highlightbackground=ACCENT if active else LINE)",
            "+             btn.pack(side=\"left\", padx=(0, int(6 * k)))",
            "+             btn.bind(\"<Button-1>\", lambda e, idx=i: self.select_plan_option(idx))",
            "+             if not active:",
            "+                 btn.bind(\"<Enter>\", lambda e, w=btn: w.configure(bg=CARD_HI, fg=TEXT))",
            "+                 btn.bind(\"<Leave>\", lambda e, w=btn: w.configure(bg=CARD, fg=DIM))",
            "+         if not tab_bar.winfo_manager():",
            "+             tab_bar.pack(side=\"top\", fill=\"x\", before=host)",
            "+             if tab_sep is not None:",
            "+                 tab_sep.pack(side=\"top\", fill=\"x\", before=host)",
            "+ ",
            "+     def _list_show_compare(self, opts, ts):",
            "+         tk = self.tk",
            "+         host = self.list_body_host",
            "+         if host is None:",
            "+             return",
            "+         k = getattr(self, \"_list_k\", 1.0)",
            "+         mono = getattr(self, \"_list_mono\", None) or self.tkfont.Font(family=self._mono(), size=-max(7, int(12 * k)))",
            "+         if self.list_single_frame is not None:",
            "+             self.list_single_frame.pack_forget()",
            "+         if self.list_cmp_frame is not None:",
            "+             try:",
            "+                 self.list_cmp_frame.destroy()",
            "+             except tk.TclError:",
            "+                 pass",
            "+         # Widen popup comfortably for side-by-side compare if currently narrow.",
            "+         try:",
            "+             sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()",
            "+             cur_w = self.list_win.winfo_width()",
            "+             cols_n = min(len(opts), 3) if len(opts) <= 3 else 2",
            "+             want_w = min(int(max(760, 340 * cols_n) * k), sw - 40)",
            "+             if cur_w > 1 and cur_w < want_w:",
            "+                 cur_h = max(self.list_win.winfo_height(), int(560 * k))",
            "+                 cur_x = max(10, min(self.list_win.winfo_x(), sw - want_w - 10))",
            "+                 cur_y = max(10, min(self.list_win.winfo_y(), sh - cur_h - 40))",
            "+                 self.list_win.geometry(\"%dx%d+%d+%d\" % (want_w, cur_h, cur_x, cur_y))",
            "+         except tk.TclError:",
            "+             pass",
            "+         cmp_frame = tk.Frame(host, bg=BG, bd=0, highlightthickness=0)",
            "+         cmp_frame.pack(fill=\"both\", expand=True, padx=int(8 * k), pady=int(8 * k))",
            "+         self.list_cmp_frame = cmp_frame",
            "+         self.list_cmp_rules = []",
            "+         self.list_cmp_bars = []",
            "+         cols = len(opts) if len(opts) <= 3 else 2",
            "+         rows = (len(opts) + cols - 1) // cols",
            "+         for ci in range(cols):",
            "+             cmp_frame.grid_columnconfigure(ci, weight=1, uniform=\"cmp_col\")",
            "+         for ri in range(rows):",
            "+             cmp_frame.grid_rowconfigure(ri, weight=1, uniform=\"cmp_row\")",
            "+         pad = int(4 * k)",
            "+         for i, opt in enumerate(opts):",
            "+             r, c_idx = divmod(i, cols)",
            "+             card = tk.Frame(cmp_frame, bg=BG, highlightthickness=1,",
            "+                             highlightbackground=ACCENT if opt.get(\"recommended\") else LINE)",
            "+             card.grid(row=r, column=c_idx, sticky=\"nsew\", padx=pad, pady=pad)",
            "+             hdr = tk.Frame(card, bg=PANEL, bd=0, highlightthickness=0)",
            "+             hdr.pack(side=\"top\", fill=\"x\")",
            "+             top_row = tk.Frame(hdr, bg=PANEL, bd=0, highlightthickness=0)",
            "+             top_row.pack(side=\"top\", fill=\"x\", padx=int(10 * k), pady=(int(8 * k), int(2 * k)))",
            "+             tk.Label(top_row, text=opt[\"label\"], bg=PANEL, fg=TEXT, font=self.font(12 * k, True),",
            "+                      anchor=\"w\").pack(side=\"left\")",
            "+             if opt.get(\"recommended\"):",
            "+                 tk.Label(top_row, text=\"Recommended\", bg=mix(KIND_COLORS[\"test\"], PANEL, 0.72),",
            "+                          fg=KIND_COLORS[\"test\"], font=self.font(9 * k, True),",
            "+                          padx=int(6 * k), pady=int(1 * k)).pack(side=\"left\", padx=(int(6 * k), 0))",
            "+             n_steps = len(opt.get(\"steps\") or ())",
            "+             n_files = int(opt.get(\"files_count\") or 0)",
            "+             summary = \"%d step%s \\u00b7 %d file%s\" % (n_steps, \"\" if n_steps == 1 else \"s\",",
            "+                                                     n_files, \"\" if n_files == 1 else \"s\")",
            "+             tk.Label(top_row, text=summary, bg=PANEL, fg=DIM, font=self.font(10 * k), anchor=\"e\").pack(side=\"right\")",
            "+             title_txt = opt.get(\"title\") or opt[\"label\"]",
            "+             if opt.get(\"recommended\"):",
            "+                 title_txt = re.sub(r\"\\s*\\(?\\brecommended\\b\\)?\\s*\", \" \", title_txt, flags=re.I).strip(\" :-\\u2013\\u2014\")",
            "+             title_txt = re.sub(r\"^\" + re.escape(opt[\"label\"]) + r\"\\s*[:.\\-\\u2013\\u2014]\\s*\", \"\", title_txt,",
            "+                                flags=re.I).strip()",
            "+             if title_txt and title_txt.lower() != opt[\"label\"].lower():",
            "+                 tk.Label(hdr, text=title_txt, bg=PANEL, fg=DIM, font=self.font(10 * k), anchor=\"w\", justify=\"left\",",
            "+                          wraplength=int(290 * k)).pack(side=\"top\", fill=\"x\", padx=int(10 * k), pady=(0, int(6 * k)))",
            "+             else:",
            "+                 tk.Frame(hdr, bg=PANEL, height=int(4 * k)).pack(side=\"top\", fill=\"x\")",
            "+             tk.Frame(card, bg=LINE, height=1, bd=0, highlightthickness=0).pack(side=\"top\", fill=\"x\")",
            "+             body_box = tk.Frame(card, bg=BG, bd=0, highlightthickness=0)",
            "+             body_box.pack(side=\"top\", fill=\"both\", expand=True)",
            "+             txt = tk.Text(body_box, wrap=\"word\", bg=BG, fg=TEXT, bd=0, highlightthickness=0, padx=int(10 * k),",
            "+                           pady=int(8 * k), cursor=\"arrow\", insertwidth=0, selectbackground=\"#2f4a6b\",",
            "+                           selectforeground=TEXT, inactiveselectbackground=\"#2f4a6b\", font=self.font(12 * k),",
            "+                           exportselection=False)",
            "+             sb = _DarkScroll(tk, body_box, txt.yview, orient=\"vertical\", bg=BG, k=k)",
            "+             txt.configure(yscrollcommand=sb.set)",
            "+             sb.pack(side=\"right\", fill=\"y\")",
            "+             txt.pack(side=\"left\", fill=\"both\", expand=True)",
            "+             self._configure_list_tags(txt, max(0.88, k * 0.92), mono)",
            "+             col_rules = []",
            "+             # Omit redundant first meta line in compare columns since the card header already shows the option title.",
            "+             col_blocks = [b for bi, b in enumerate(opt.get(\"blocks\") or ()) if not (bi == 0 and b.get(\"t\") == \"meta\")]",
            "+             self._render_report_blocks(txt, col_blocks, col_rules, ts=ts, planned=True, show_sent=False)",
            "+             self.list_cmp_rules.append((txt, col_rules))",
            "+             self.list_cmp_bars.append(sb)",
            "+             txt.bind(\"<Configure>\", self._list_resized)",
            "          if self.list_note is not None:",
            "-             self.list_note.configure(text=\"Click a path to copy it.  Esc closes this window.\", fg=DIM)",
            "+             self.list_note.configure(",
            "+                 text=\"Comparing %d plan options separately. Click a path to copy it.  Esc closes this window.\"",
            "+                 % len(opts), fg=DIM)",
            "+         self._list_resized()",
            "+ ",
            "+     def fill_list(self):",
            "+         \"\"\"Write the list into its window: the same parts in the same order as the visual in the chat.\"\"\"",
            "+         text, doc = self.list_text, self.list_doc",
            "+         if text is None or not doc:",
            "+             return",
            "+         opts = doc.get(\"options\") or []",
            "+         sel = max(0, min(len(opts) - 1, int(doc.get(\"selected\", 0)))) if opts else 0",
            "+         if len(opts) < 2:",
            "+             self.list_compare = False",
            "+         self._list_build_tabs(opts, sel)",
            "+         if self.list_compare and len(opts) >= 2:",
            "+             self._list_show_compare(opts, doc.get(\"ts\", 0.0))",
            "+             return",
            "+         if self.list_cmp_frame is not None:",
            "+             try:",
            "+                 self.list_cmp_frame.destroy()",
            "+             except self.tk.TclError:",
            "+                 pass",
            "+             self.list_cmp_frame = None",
            "+             self.list_cmp_rules = []",
            "+             self.list_cmp_bars = []",
            "+         if self.list_single_frame is not None and not self.list_single_frame.winfo_manager():",
            "+             self.list_single_frame.pack(fill=\"both\", expand=True)",
            "+         self.list_rules = []",
            "+         self._render_report_blocks(text, doc[\"blocks\"], self.list_rules, ts=doc.get(\"ts\", 0.0),",
            "+                                    planned=bool(doc.get(\"planned\")), show_sent=True)",
            "+         if self.list_note is not None:",
            "+             if len(opts) >= 2:",
            "+                 self.list_note.configure(",
            "+                     text=\"Viewing %s (%d of %d options). Use the tabs above or Compare all.  Click a path to copy it.\"",
            "+                     % (opts[sel][\"label\"], sel + 1, len(opts)), fg=DIM)",
            "+             else:",
            "+                 self.list_note.configure(text=\"Click a path to copy it.  Esc closes this window.\", fg=DIM)",
            "          self._list_resized()",
            "  "
        ],
        [
            "          plan = self.df.plan if self.shown(\"plan\") else []",
            "          planned = self.planned_count() if self.shown(\"plan\") else None",
            "+         plan_opts = self.df.active_plan_options() if (self.shown(\"plan\") and hasattr(self.df, \"active_plan_options\")) else []",
            "+         opt_h = 22 * s if (len(plan_opts) >= 2 and \"plan\" not in folded and room >= 44 * s) else 0",
            "          plan_rows = 0",
            "          if plan and \"plan\" not in folded:",
            "-             most = (room - 21 * s) // row_h",
            "+             most = (room - 21 * s - opt_h) // row_h",
            "              if visible:",
            "-                 most = min(most, max(1, (room * 0.42 - 21 * s) // row_h))",
            "+                 most = min(most, max(1, (room * 0.42 - 21 * s - opt_h) // row_h))",
            "              plan_rows = int(max(0, min(len(plan), 5, most)))",
            "          # 7.98: a list with no room for a row (a short window) keeps its heading, \"3 of 7 done\", and the whole list",
            "          # under the pointer; until 7.97 the whole box went away unless it was folded",
            "-         head_only = not plan_rows and (bool(plan) or planned is not None)",
            "+         head_only = not plan_rows and (bool(plan) or planned is not None or len(plan_opts) >= 2)",
            "          if plan_rows or (head_only and room >= 24 * s):",
            "-             self._plan(12 * s, y, W - 24 * s, plan_rows, row_h, s, t)",
            "-             used = 21 * s + (plan_rows * row_h + 6 * s if plan_rows else 2 * s)",
            "+             self._plan(12 * s, y, W - 24 * s, plan_rows, row_h, s, t, opt_h=opt_h)",
            "+             used = 21 * s + opt_h + (plan_rows * row_h + 6 * s if plan_rows else 2 * s)",
            "              y += used",
            "              room -= used"
        ],
        [
            "          return True",
            "  ",
            "-     def _plan(self, x, y, w, rows, row_h, s, t):",
            "-         \"\"\"The agent's own step list as a checklist: a count and its bar, then the steps around the one in work.\"\"\"",
            "+     def _plan(self, x, y, w, rows, row_h, s, t, opt_h=0):",
            "+         \"\"\"The agent's own step list as a checklist: a count and its bar, optional multi-plan option tabs, then the",
            "+         steps around the one in work.\"\"\"",
            "          c = self.bc",
            "          plan = self.df.plan",
            "          done = self.df.plan_done()",
            "-         self._help(x - 4 * s, y - 2 * s, x + w + 4 * s, y + 21 * s + rows * row_h + 4 * s, \"plan\")",
            "+         opts = self.df.active_plan_options() if hasattr(self.df, \"active_plan_options\") else []",
            "+         multi = len(opts) >= 2",
            "+         sel_opt = max(0, min(len(opts) - 1, int(getattr(self.df, \"plan_opt_sel\", 0)))) if multi else 0",
            "+         self._help(x - 4 * s, y - 2 * s, x + w + 4 * s, y + 21 * s + opt_h + rows * row_h + 4 * s, \"plan\")",
            "          green = KIND_COLORS[\"test\"]",
            "          self._section(x, y, \"PLAN\", s, green, key=\"plan\")",
            "          f9 = self.font(9 * s)",
            "          right = x + w",
            "-         if plan:",
            "+         if multi:",
            "+             words = \"%d options\" % len(opts)",
            "+             c.create_text(right, y + 7 * s, anchor=\"e\", text=words, fill=ACCENT, font=f9)",
            "+             right -= f9.measure(words) + 12 * s",
            "+         elif plan:",
            "              words = \"%d of %d done\" % (done, len(plan))",
            "              c.create_text(right, y + 7 * s, anchor=\"e\", text=words, fill=green if done == len(plan) else DIM, font=f9)"
        ],
        [
            "          # the bar beside the heading",
            "          bx0, bx1 = x + 48 * s, right",
            "-         if not plan or not rows and \"plan\" not in getattr(self, \"folded\", ()):",
            "-             bx1 = bx0                       # no steps (only the plan's preview): no bar",
            "+         if multi or not plan or (not rows and \"plan\" not in getattr(self, \"folded\", ())):",
            "+             bx1 = bx0                       # no steps (only the plan's preview) or choosing among options: no bar",
            "          if bx1 - bx0 > 30 * s:",
            "              bw = max(3, 4 * s)"
        ],
        [
            "                  _line(c, bx0, y + 7 * s, bx0 + (bx1 - bx0) * done / float(len(plan)), y + 7 * s,",
            "                                fill=green, width=bw, capstyle=\"round\")",
            "+         if multi and opt_h:",
            "+             # Clickable pill tabs for each plan option + Compare chip on the right.",
            "+             ty0, ty1 = y + 18 * s, y + 36 * s",
            "+             tcy = (ty0 + ty1) / 2.0",
            "+             f_tb, f_tn = self.font(9 * s, True), self.font(9 * s)",
            "+             cmp_lbl = \"Compare\"",
            "+             cmp_w = f_tn.measure(cmp_lbl) + 12 * s",
            "+             cmp_x0, cmp_x1 = x + w - cmp_w, x + w",
            "+             cmp_lit = self.lit((\"planopt\", \"cmp\"))",
            "+             rrect(c, cmp_x0, ty0, cmp_x1, ty1, 5 * s, fill=CARD_HI if cmp_lit else CARD,",
            "+                   outline=ACCENT if cmp_lit else LINE, width=max(1, s))",
            "+             c.create_text((cmp_x0 + cmp_x1) / 2.0, tcy, text=cmp_lbl, fill=TEXT if cmp_lit else DIM, font=f_tn)",
            "+             self.zones.append((cmp_x0, ty0 - 1 * s, cmp_x1, ty1 + 1 * s, \"planopt:cmp\"))",
            "+             self.hover_rects.append((cmp_x0, ty0 - 1 * s, cmp_x1, ty1 + 1 * s, (\"planopt\", \"cmp\")))",
            "+             self.tips.append((cmp_x0, ty0 - 1 * s, cmp_x1, ty1 + 1 * s, \"planopt:cmp\",",
            "+                               \"Open all %d plan options side by side to compare them.\" % len(opts)))",
            "+             doc_opts = (self.list_doc.get(\"options\") or []) if self.list_doc else []",
            "+             px = x - 2 * s",
            "+             max_x = cmp_x0 - 6 * s",
            "+             for i, opt in enumerate(opts):",
            "+                 active = i == sel_opt",
            "+                 lbl = opt[\"label\"] + (\" \\u2605\" if opt.get(\"recommended\") else \"\")",
            "+                 ft = f_tb if active else f_tn",
            "+                 pw = ft.measure(lbl) + 12 * s",
            "+                 rem = len(opts) - i",
            "+                 reserve = (f_tn.measure(\"+%d\" % rem) + 14 * s) if i < len(opts) - 1 else 0",
            "+                 if px + pw + reserve > max_x and i > 0:",
            "+                     more_lbl = \"+%d\" % rem",
            "+                     mw = f_tn.measure(more_lbl) + 10 * s",
            "+                     if px + mw <= max_x + 2 * s:",
            "+                         rrect(c, px, ty0, px + mw, ty1, 5 * s, fill=CARD, outline=LINE, width=max(1, s))",
            "+                         c.create_text(px + mw / 2.0, tcy, text=more_lbl, fill=DIM, font=f_tn)",
            "+                         self.zones.append((px, ty0 - 1 * s, px + mw, ty1 + 1 * s, \"planopt:cmp\"))",
            "+                         self.hover_rects.append((px, ty0 - 1 * s, px + mw, ty1 + 1 * s, (\"planopt\", \"cmp\")))",
            "+                     break",
            "+                 if px + pw > max_x:",
            "+                     pw = max(36 * s, max_x - px)",
            "+                     lbl = self.fit(lbl, ft, pw - 10 * s)",
            "+                 lit = self.lit((\"planopt\", i))",
            "+                 fill = mix(ACCENT, CARD, 0.72) if active else (CARD_HI if lit else CARD)",
            "+                 out_col = ACCENT if active else (mix(LINE, TEXT, 0.18) if lit else LINE)",
            "+                 fg = TEXT if (active or lit) else DIM",
            "+                 rrect(c, px, ty0, px + pw, ty1, 5 * s, fill=fill, outline=out_col, width=max(1, s))",
            "+                 c.create_text(px + pw / 2.0, tcy, text=lbl, fill=fg, font=ft)",
            "+                 self.zones.append((px, ty0 - 1 * s, px + pw, ty1 + 1 * s, \"planopt:%d\" % i))",
            "+                 self.hover_rects.append((px, ty0 - 1 * s, px + pw, ty1 + 1 * s, (\"planopt\", i)))",
            "+                 n_st = len(opt.get(\"steps\") or ())",
            "+                 tip = opt.get(\"title\") or opt[\"label\"]",
            "+                 if i < len(doc_opts):",
            "+                     nf = int(doc_opts[i].get(\"files_count\") or 0)",
            "+                     tip += \"\\n%d step%s · %d file%s planned\" % (n_st, \"\" if n_st == 1 else \"s\",",
            "+                                                                nf, \"\" if nf == 1 else \"s\")",
            "+                 elif n_st:",
            "+                     tip += \"\\n%d step%s\" % (n_st, \"\" if n_st == 1 else \"s\")",
            "+                 self.tips.append((px, ty0 - 1 * s, px + pw, ty1 + 1 * s, \"planopt:%d\" % i, tip))",
            "+                 px += pw + 4 * s",
            "          if plan and rows < len(plan):",
            "              # 7.98: some steps are not on view (folded, a short window, more than five): the whole list under the"
        ],
        [
            "                  whole += \"\\n+%d more\" % (len(plan) - 30)",
            "              if rows:",
            "-                 self.tips.append((x - 4 * s, y + 17 * s, x + w, y + 21 * s + rows * row_h, \"planall\", whole))",
            "+                 self.tips.append((x - 4 * s, y + 17 * s + opt_h, x + w, y + 21 * s + opt_h + rows * row_h,",
            "+                                   \"planall\", whole))",
            "              else:                           # the heading alone: its click still opens or folds the box",
            "                  shut = \"plan\" in getattr(self, \"folded\", ())"
        ],
        [
            "          first_open = next((i for i, p in enumerate(plan) if p[\"status\"] != \"completed\"), len(plan))",
            "          start = max(0, min(first_open - 1, len(plan) - rows))",
            "-         yy = y + 19 * s",
            "+         yy = y + 19 * s + opt_h",
            "          self._card(c, x - 4 * s, yy - 2 * s, x + w, yy + rows * row_h + 2 * s, 7 * s)",
            "          f = self.font(10 * s)"
        ]
    ],
    "AgentKit/tools/uak_main.py": [
        [
            "          \"arg_names\": (),",
            "      },",
            "+     \"save_assets\": {",
            "+         \"direct\": (\"save_assets\",),",
            "+         \"regex\": r\"^save_?assets?$\",",
            "+         \"toolset_hint\": r\"asset\",",
            "+         \"arg_names\": (\"asset_paths\", \"paths\", \"assets\", \"asset_path\", \"path\"),",
            "+     },",
            "  }",
            "  "
        ],
        [
            "                 \"script that calls other tools; whether it can do more is not confirmed, so do not count on \"",
            "                 \"`import unreal` there. Do asset, actor and Blueprint work with the toolsets instead (list_toolsets, \"",
            "-                \"then the describe tool, then call_tool). For work that needs editor Python, ask the human to save \"",
            "-                \"and close the editor, then run `uak py FILE --headless`; or \" + SWITCH_TO_BRIDGE + \".\"),",
            "+                \"then the describe tool, then call_tool). For work that needs editor Python, close the editor with \"",
            "+                \"`uak editor close` (it refuses if anything is unsaved; if so, ask the human to save and close it), \"",
            "+                \"then run `uak py FILE --headless`; or \" + SWITCH_TO_BRIDGE + \".\"),",
            "      \"console\": (\"This editor's MCP server offered uak no console-command tool. UE 5.9 lists a Console toolset; on \"",
            "                  \"UE 5.8 this kit found only EditorAppToolset's SearchCVars, which reads CVar values, and \""
        ],
        [
            "      if key is None:",
            "          key = list(props)[0] if len(props) == 1 else names[0]",
            "-     args = {key: value}",
            "+     prop_type = (props.get(key) or {}).get(\"type\") if isinstance(props.get(key), dict) else None",
            "+     val = value",
            "+     if kind == \"save_assets\":",
            "+         if isinstance(value, (list, tuple)):",
            "+             val = value[0] if (prop_type == \"string\" and len(value) == 1) else list(value)",
            "+         elif prop_type == \"array\":",
            "+             val = [value]",
            "+     args = {key: val}",
            "      if kind == \"python\" and (\"mode\" in lower or spec[\"tool\"] == \"ue_run_python\"):",
            "          args[lower.get(\"mode\", \"mode\")] = \"exec\""
        ],
        [
            "                      return EXIT_FAIL",
            "                  OUT.info(\"Note: Live Coding cannot apply header/reflection changes (new UPROPERTY/UFUNCTION/\"",
            "-                          \"UCLASS); close the editor and run a full build for those.\")",
            "+                          \"UCLASS); close the editor (`uak editor close`) and run a full build for those.\")",
            "                  if not ok:",
            "                      OUT.error(\"Live Coding compile failed (see the Live Coding console or `uak logs --errors`)\")"
        ],
        [
            "      OUT.error(\"refusing a full editor build while the editor is running (its DLLs are loaded and Live \"",
            "                \"Coding owns the build).\")",
            "-     OUT.info(\"Options: press Ctrl+Alt+F11 in the editor for Live Coding; close the editor and re-run \"",
            "-              \"`uak build`; or pass --force to build anyway.\")",
            "+     OUT.info(\"Options: press Ctrl+Alt+F11 in the editor for Live Coding; close the editor (`uak editor close`, \"",
            "+              \"which checks for unsaved work first) and re-run `uak build`; or pass --force to build anyway.\")",
            "      if getattr(a, \"json\", False):",
            "          OUT.result({\"ok\": False, \"mode\": \"live_coding\", \"exit_code\": EXIT_USAGE,"
        ],
        [
            "                         EXIT_USAGE,",
            "                         hint=\"Run the tests in the open editor (Session Frontend > Automation, or the console: \"",
            "-                             \"Automation RunTests <filter>), ask the human to save and close the editor, or pass \"",
            "-                             \"--headless to run a second, isolated editor instance anyway.\")",
            "+                             \"Automation RunTests <filter>), close the editor (`uak editor close`, or ask the human \"",
            "+                             \"if anything is unsaved), or pass --headless to run a second, isolated editor instance \"",
            "+                             \"anyway.\")",
            "      pending = None if a.force else live_coding_pending(p)",
            "      if pending:"
        ],
        [
            "          raise UakError(\"Live Coding compiled changes that the module DLLs on disk lack (%s); a headless run loads \"",
            "                         \"those DLLs, so it would test the old code\" % pending, EXIT_USAGE,",
            "-                        hint=\"To test the current code, %ssave your work, close the editor and run `uak build` (a full \"",
            "-                             \"build), then `uak test`. --force runs the old binaries anyway.\"",
            "+                        hint=\"To test the current code, %sclose the editor (`uak editor close`, or ask the human if \"",
            "+                             \"unsaved) and run `uak build` (a full build), then `uak test`. --force runs the old \"",
            "+                             \"binaries anyway.\"",
            "                              % live.get(p.editor_link, \"\"))",
            "      filt = (a.filter or \"\").strip() or (\"Project.+%s.\" % p.name)"
        ],
        [
            "                      \"call_tool on the AutomationTestToolset (DiscoverTests, then ListTests {nameFilter, tagFilter, \"",
            "                      \"limit}, then RunTests {testNames} or RunTestsByFilter {filterExpression}, then GetTestResults); \"",
            "-                     \"or ask the human to save and close the editor; or pass --headless to run a second, isolated \"",
            "-                     \"editor instance anyway.\")",
            "+                     \"or close the editor (`uak editor close`, or ask the human if unsaved); or pass --headless to run \"",
            "+                     \"a second, isolated editor instance anyway.\")",
            "  ",
            "  "
        ],
        [
            "              raise UakError(\"the editor has this project open, and `uak check %s` compiles the editor's code \"",
            "                             \"(UnrealBuildTool refuses that while Live Coding is on)\" % kind, EXIT_USAGE,",
            "-                            hint=\"Ask the human to save and close the editor, then run it again; `uak check \"",
            "+                            hint=\"Close the editor (`uak editor close`, which checks for unsaved work first; if \"",
            "+                                 \"refused, ask the human to save and close it), then run it again; `uak check \"",
            "                                  \"headers` works while the editor is open. --force tries anyway.\")",
            "      _check_started(p, kind)"
        ],
        [
            "          raise UakError(\"the editor has this project open%s, so uak does not start a headless editor beside it (a \"",
            "                         \"second instance loads the same packages and rewrites the user's Saved/Config on exit)\" % who,",
            "-                        EXIT_USAGE, hint=\"%s, ask the human to save and close the editor, or pass --force to run a \"",
            "-                                         \"second, isolated editor instance anyway.\" % what)",
            "+                        EXIT_USAGE, hint=\"%s, close the editor (`uak editor close`, or ask the human if unsaved), or \"",
            "+                                         \"pass --force to run a second, isolated editor instance anyway.\" % what)",
            "  ",
            "  "
        ],
        [
            "  ",
            "  ",
            "- def cmd_editor(ctx, a):",
            "+ _EDITOR_CLOSE_MARKER = \"__UAK_EDITOR_CLOSE__:\"",
            "+ ",
            "+ _EDITOR_SAFE_CLOSE_PY = \"\"\"import json, unreal",
            "+ ",
            "+ def _pkg_names(items):",
            "+     out = []",
            "+     for item in (items or []):",
            "+         name = \"\"",
            "+         for fn in (\"get_path_name\", \"get_name\"):",
            "+             if hasattr(item, fn):",
            "+                 try:",
            "+                     name = str(getattr(item, fn)())",
            "+                     if name:",
            "+                         break",
            "+                 except Exception:",
            "+                     pass",
            "+         out.append(name or str(item))",
            "+     return out",
            "+ ",
            "+ pie = None",
            "+ sub_le = None",
            "+ if hasattr(unreal, \"get_editor_subsystem\") and hasattr(unreal, \"LevelEditorSubsystem\"):",
            "+     try:",
            "+         sub_le = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)",
            "+     except Exception:",
            "+         sub_le = None",
            "+ if sub_le is not None and hasattr(sub_le, \"is_in_play_in_editor\"):",
            "+     try:",
            "+         pie = bool(sub_le.is_in_play_in_editor())",
            "+     except Exception:",
            "+         pie = None",
            "+ if pie is None and hasattr(unreal, \"EditorLevelLibrary\") and hasattr(unreal.EditorLevelLibrary, \"get_pie_worlds\"):",
            "+     try:",
            "+         pie = len(unreal.EditorLevelLibrary.get_pie_worlds(False) or []) > 0",
            "+     except Exception:",
            "+         pie = None",
            "+ if pie is None:",
            "+     _ues = None",
            "+     if hasattr(unreal, \"get_editor_subsystem\") and hasattr(unreal, \"UnrealEditorSubsystem\"):",
            "+         try:",
            "+             _ues = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)",
            "+         except Exception:",
            "+             _ues = None",
            "+     for _owner in (_ues, getattr(unreal, \"EditorLevelLibrary\", None)):",
            "+         if _owner is not None and hasattr(_owner, \"get_game_world\"):",
            "+             try:",
            "+                 pie = _owner.get_game_world() is not None",
            "+                 break",
            "+             except Exception:",
            "+                 pass",
            "+ ",
            "+ current_map = \"\"",
            "+ world = None",
            "+ if hasattr(unreal, \"get_editor_subsystem\") and hasattr(unreal, \"UnrealEditorSubsystem\"):",
            "+     try:",
            "+         _ues2 = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)",
            "+         if _ues2 is not None and hasattr(_ues2, \"get_editor_world\"):",
            "+             world = _ues2.get_editor_world()",
            "+     except Exception:",
            "+         world = None",
            "+ if world is None and hasattr(unreal, \"EditorLevelLibrary\") and hasattr(unreal.EditorLevelLibrary, \"get_editor_world\"):",
            "+     try:",
            "+         world = unreal.EditorLevelLibrary.get_editor_world()",
            "+     except Exception:",
            "+         world = None",
            "+ if world is not None:",
            "+     try:",
            "+         _pkg = str(world.get_path_name()).split(\".\", 1)[0]",
            "+         if _pkg.startswith(\"/\") and not _pkg.startswith((\"/Temp/\", \"/Engine/Transient\")):",
            "+             current_map = _pkg",
            "+     except Exception:",
            "+         pass",
            "+ ",
            "+ _utils = getattr(unreal, \"EditorLoadingAndSavingUtils\", None)",
            "+ if _utils is None or not hasattr(_utils, \"get_dirty_content_packages\") or not hasattr(_utils, \"get_dirty_map_packages\"):",
            "+     _out = {\"ok\": False, \"reason\": \"dirty_api_missing\", \"map\": current_map}",
            "+ else:",
            "+     try:",
            "+         _dirty_content = _pkg_names(_utils.get_dirty_content_packages())",
            "+         _dirty_maps = _pkg_names(_utils.get_dirty_map_packages())",
            "+     except Exception as _exc:",
            "+         _out = {\"ok\": False, \"reason\": \"dirty_check_error\", \"error\": str(_exc), \"map\": current_map}",
            "+     else:",
            "+         if pie:",
            "+             _out = {\"ok\": False, \"reason\": \"pie_running\", \"pie_running\": True,",
            "+                     \"dirty_content\": _dirty_content, \"dirty_maps\": _dirty_maps, \"map\": current_map}",
            "+         elif _dirty_content or _dirty_maps:",
            "+             _out = {\"ok\": False, \"reason\": \"dirty\", \"pie_running\": False,",
            "+                     \"dirty_content\": _dirty_content, \"dirty_maps\": _dirty_maps, \"map\": current_map}",
            "+         else:",
            "+             _quitted = False",
            "+             _syslib = getattr(unreal, \"SystemLibrary\", None)",
            "+             try:",
            "+                 if _syslib is not None and hasattr(_syslib, \"quit_editor\"):",
            "+                     _syslib.quit_editor()",
            "+                     _quitted = True",
            "+                 elif _syslib is not None and hasattr(_syslib, \"execute_console_command\") and world is not None:",
            "+                     _syslib.execute_console_command(world, \"QUIT_EDITOR\")",
            "+                     _quitted = True",
            "+             except Exception as _qexc:",
            "+                 _out = {\"ok\": False, \"reason\": \"quit_error\", \"error\": str(_qexc), \"map\": current_map}",
            "+             else:",
            "+                 _out = {\"ok\": True, \"reason\": \"clean\", \"quitted\": _quitted, \"pie_running\": False,",
            "+                         \"dirty_content\": [], \"dirty_maps\": [], \"map\": current_map}",
            "+ ",
            "+ _line = \"__UAK_EDITOR_CLOSE__:\" + json.dumps(_out)",
            "+ print(_line)",
            "+ _line",
            "+ \"\"\"",
            "+ ",
            "+ ",
            "+ def _parse_editor_close_output(text):",
            "+     \"\"\"Parse the JSON payload emitted by _EDITOR_SAFE_CLOSE_PY, or None.\"\"\"",
            "+     if not text:",
            "+         return None",
            "+     for line in reversed(str(text).splitlines()):",
            "+         idx = line.find(_EDITOR_CLOSE_MARKER)",
            "+         if idx >= 0:",
            "+             raw = line[idx + len(_EDITOR_CLOSE_MARKER):].strip()",
            "+             try:",
            "+                 data = json.loads(raw)",
            "+                 if isinstance(data, dict):",
            "+                     return data",
            "+             except ValueError:",
            "+                 pass",
            "+     return None",
            "+ ",
            "+ ",
            "+ def _format_dirty_packages(dirty_maps, dirty_content, limit=12):",
            "+     items = [(\"map \" + m) for m in (dirty_maps or [])] + list(dirty_content or [])",
            "+     if len(items) <= limit:",
            "+         return \", \".join(items)",
            "+     return \"%s ... and %d more\" % (\", \".join(items[:limit]), len(items) - limit)",
            "+ ",
            "+ ",
            "+ def _win_close_editor_window(pid, project_name=\"\"):",
            "+     \"\"\"Windows only: post polite WM_CLOSE (same as clicking X) to the main editor window of `pid`.",
            "+     Never force-kills; refuses if the window is already disabled by a modal dialog.",
            "+     Returns (status, hwnd) where status is 'sent', 'dialog_open', 'no_window', 'post_failed', or 'unsupported'.\"\"\"",
            "+     if not IS_WINDOWS:",
            "+         return \"unsupported\", None",
            "+     try:",
            "+         import ctypes",
            "+         from ctypes import wintypes",
            "+         u32 = ctypes.WinDLL(\"user32\", use_last_error=True)",
            "+         enum_cb_t = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)",
            "+         u32.EnumWindows.argtypes = [enum_cb_t, ctypes.c_void_p]",
            "+         u32.EnumWindows.restype = ctypes.c_int",
            "+         u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]",
            "+         u32.GetWindowThreadProcessId.restype = wintypes.DWORD",
            "+         u32.IsWindowVisible.argtypes = [ctypes.c_void_p]",
            "+         u32.IsWindowVisible.restype = ctypes.c_int",
            "+         u32.IsWindowEnabled.argtypes = [ctypes.c_void_p]",
            "+         u32.IsWindowEnabled.restype = ctypes.c_int",
            "+         u32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]",
            "+         u32.GetWindow.restype = ctypes.c_void_p",
            "+         u32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]",
            "+         u32.GetWindowTextLengthW.restype = ctypes.c_int",
            "+         u32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]",
            "+         u32.GetWindowTextW.restype = ctypes.c_int",
            "+         u32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]",
            "+         u32.PostMessageW.restype = ctypes.c_int",
            "+ ",
            "+         target = int(pid)",
            "+         candidates = []",
            "+ ",
            "+         def _cb(hwnd, _lparam):",
            "+             wpid = wintypes.DWORD(0)",
            "+             u32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))",
            "+             if wpid.value != target:",
            "+                 return 1",
            "+             if not u32.IsWindowVisible(hwnd):",
            "+                 return 1",
            "+             if u32.GetWindow(hwnd, 4):  # GW_OWNER: skip owned dialogs/popups",
            "+                 return 1",
            "+             n = u32.GetWindowTextLengthW(hwnd)",
            "+             title = \"\"",
            "+             if n > 0:",
            "+                 buf = ctypes.create_unicode_buffer(n + 1)",
            "+                 u32.GetWindowTextW(hwnd, buf, n + 1)",
            "+                 title = buf.value",
            "+             candidates.append((hwnd, title, bool(u32.IsWindowEnabled(hwnd))))",
            "+             return 1",
            "+ ",
            "+         cb = enum_cb_t(_cb)",
            "+         u32.EnumWindows(cb, 0)",
            "+         if not candidates:",
            "+             return \"no_window\", None",
            "+         proj_low = (project_name or \"\").lower()",
            "+ ",
            "+         def _score(item):",
            "+             _h, title, _en = item",
            "+             low = title.lower()",
            "+             hit = 2 if (\"unreal editor\" in low or (proj_low and proj_low in low)) else (1 if low else 0)",
            "+             return (hit, len(title))",
            "+ ",
            "+         hwnd, _title, enabled = max(candidates, key=_score)",
            "+         if not enabled:",
            "+             return \"dialog_open\", hwnd",
            "+         if not u32.PostMessageW(hwnd, 0x0010, 0, 0):  # WM_CLOSE",
            "+             return \"post_failed\", hwnd",
            "+         return \"sent\", hwnd",
            "+     except Exception:",
            "+         return \"post_failed\", None",
            "+ ",
            "+ ",
            "+ def _win_hwnd_dialog_blocked(hwnd):",
            "+     \"\"\"Windows only: True when `hwnd` is still visible yet disabled (e.g. Unreal's Save Content modal dialog).\"\"\"",
            "+     if not IS_WINDOWS or not hwnd:",
            "+         return False",
            "+     try:",
            "+         import ctypes",
            "+         u32 = ctypes.WinDLL(\"user32\", use_last_error=True)",
            "+         u32.IsWindow.argtypes = [ctypes.c_void_p]",
            "+         u32.IsWindow.restype = ctypes.c_int",
            "+         u32.IsWindowVisible.argtypes = [ctypes.c_void_p]",
            "+         u32.IsWindowVisible.restype = ctypes.c_int",
            "+         u32.IsWindowEnabled.argtypes = [ctypes.c_void_p]",
            "+         u32.IsWindowEnabled.restype = ctypes.c_int",
            "+         return bool(u32.IsWindow(hwnd) and u32.IsWindowVisible(hwnd) and not u32.IsWindowEnabled(hwnd))",
            "+     except Exception:",
            "+         return False",
            "+ ",
            "+ ",
            "+ def _wait_editor_exit(pids, timeout, main_hwnd=None, poll=0.5, dialog_grace=6.0):",
            "+     \"\"\"Wait until all `pids` exit cleanly (never force-kills). Returns 'closed', 'dialog_open', or 'timeout'.\"\"\"",
            "+     if not pids:",
            "+         return \"closed\"",
            "+     deadline = time.time() + max(0.1, float(timeout))",
            "+     dialog_since = None",
            "+     while True:",
            "+         if not any(pid_alive(pid) for pid in pids):",
            "+             time.sleep(min(0.5, float(poll)))",
            "+             return \"closed\"",
            "+         if main_hwnd is not None:",
            "+             if _win_hwnd_dialog_blocked(main_hwnd):",
            "+                 if dialog_since is None:",
            "+                     dialog_since = time.time()",
            "+                 elif time.time() - dialog_since >= dialog_grace:",
            "+                     return \"dialog_open\"",
            "+             else:",
            "+                 dialog_since = None",
            "+         if time.time() >= deadline:",
            "+             return \"timeout\"",
            "+         time.sleep(poll)",
            "+ ",
            "+ ",
            "+ _EDITOR_SAVE_MARKER = \"__UAK_EDITOR_SAVE__:\"",
            "+ ",
            "+ _EDITOR_DIRTY_INSPECT_PY = \"\"\"import json, unreal",
            "+ ",
            "+ def _pkg_names(items):",
            "+     out = []",
            "+     for item in (items or []):",
            "+         name = \"\"",
            "+         for fn in (\"get_path_name\", \"get_name\"):",
            "+             if hasattr(item, fn):",
            "+                 try:",
            "+                     name = str(getattr(item, fn)())",
            "+                     if name:",
            "+                         break",
            "+                 except Exception:",
            "+                     pass",
            "+         if name:",
            "+             out.append(name.split(\".\", 1)[0])",
            "+     return out",
            "+ ",
            "+ pie = None",
            "+ sub_le = None",
            "+ if hasattr(unreal, \"get_editor_subsystem\") and hasattr(unreal, \"LevelEditorSubsystem\"):",
            "+     try:",
            "+         sub_le = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)",
            "+     except Exception:",
            "+         sub_le = None",
            "+ if sub_le is not None and hasattr(sub_le, \"is_in_play_in_editor\"):",
            "+     try:",
            "+         pie = bool(sub_le.is_in_play_in_editor())",
            "+     except Exception:",
            "+         pie = None",
            "+ if pie is None and hasattr(unreal, \"EditorLevelLibrary\") and hasattr(unreal.EditorLevelLibrary, \"get_pie_worlds\"):",
            "+     try:",
            "+         pie = len(unreal.EditorLevelLibrary.get_pie_worlds(False) or []) > 0",
            "+     except Exception:",
            "+         pie = None",
            "+ if pie is None:",
            "+     _ues = None",
            "+     if hasattr(unreal, \"get_editor_subsystem\") and hasattr(unreal, \"UnrealEditorSubsystem\"):",
            "+         try:",
            "+             _ues = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)",
            "+         except Exception:",
            "+             _ues = None",
            "+     for _owner in (_ues, getattr(unreal, \"EditorLevelLibrary\", None)):",
            "+         if _owner is not None and hasattr(_owner, \"get_game_world\"):",
            "+             try:",
            "+                 pie = _owner.get_game_world() is not None",
            "+                 break",
            "+             except Exception:",
            "+                 pass",
            "+ ",
            "+ _utils = getattr(unreal, \"EditorLoadingAndSavingUtils\", None)",
            "+ if _utils is None or not hasattr(_utils, \"get_dirty_content_packages\") or not hasattr(_utils, \"get_dirty_map_packages\"):",
            "+     _out = {\"ok\": False, \"reason\": \"dirty_api_missing\", \"pie_running\": bool(pie)}",
            "+ else:",
            "+     try:",
            "+         _dc = _pkg_names(_utils.get_dirty_content_packages())",
            "+         _dm_all = _pkg_names(_utils.get_dirty_map_packages())",
            "+     except Exception as _exc:",
            "+         _out = {\"ok\": False, \"reason\": \"dirty_check_error\", \"error\": str(_exc), \"pie_running\": bool(pie)}",
            "+     else:",
            "+         _dm, _trans = [], []",
            "+         for _m in _dm_all:",
            "+             if _m.startswith((\"/Temp/\", \"/Engine/Transient\")):",
            "+                 _trans.append(_m)",
            "+             else:",
            "+                 _dm.append(_m)",
            "+         _out = {\"ok\": True, \"pie_running\": bool(pie), \"dirty_content\": _dc,",
            "+                 \"dirty_maps\": _dm, \"transient_maps\": _trans}",
            "+ ",
            "+ _line = \"__UAK_EDITOR_SAVE__:\" + json.dumps(_out)",
            "+ print(_line)",
            "+ _line",
            "+ \"\"\"",
            "+ ",
            "+ ",
            "+ def _editor_save_packages_py(targets, save_all=True):",
            "+     \"\"\"Build editor Python code that re-checks PIE, saves only `targets` (already backed up), and verifies dirty state.\"\"\"",
            "+     return (",
            "+         \"import json, unreal\\n\"",
            "+         \"_TARGETS = \" + json.dumps(list(targets)) + \"\\n\"",
            "+         \"_SAVE_ALL = \" + (\"True\" if save_all else \"False\") + \"\\n\"",
            "+         \"def _pkg_name(item):\\n\"",
            "+         \"    for fn in ('get_path_name', 'get_name'):\\n\"",
            "+         \"        if hasattr(item, fn):\\n\"",
            "+         \"            try:\\n\"",
            "+         \"                v = str(getattr(item, fn)())\\n\"",
            "+         \"                if v:\\n\"",
            "+         \"                    return v.split('.', 1)[0]\\n\"",
            "+         \"            except Exception:\\n\"",
            "+         \"                pass\\n\"",
            "+         \"    return str(item).split('.', 1)[0]\\n\"",
            "+         \"pie = False\\n\"",
            "+         \"if hasattr(unreal, 'get_editor_subsystem') and hasattr(unreal, 'LevelEditorSubsystem'):\\n\"",
            "+         \"    try:\\n\"",
            "+         \"        _le = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)\\n\"",
            "+         \"        if _le is not None and hasattr(_le, 'is_in_play_in_editor'):\\n\"",
            "+         \"            pie = bool(_le.is_in_play_in_editor())\\n\"",
            "+         \"    except Exception:\\n\"",
            "+         \"        pass\\n\"",
            "+         \"if not pie and hasattr(unreal, 'EditorLevelLibrary') and hasattr(unreal.EditorLevelLibrary, 'get_pie_worlds'):\\n\"",
            "+         \"    try:\\n\"",
            "+         \"        pie = len(unreal.EditorLevelLibrary.get_pie_worlds(False) or []) > 0\\n\"",
            "+         \"    except Exception:\\n\"",
            "+         \"        pass\\n\"",
            "+         \"if pie:\\n\"",
            "+         \"    _out = {'ok': False, 'reason': 'pie_running', 'saved': [], 'still_dirty': list(_TARGETS)}\\n\"",
            "+         \"else:\\n\"",
            "+         \"    _utils = getattr(unreal, 'EditorLoadingAndSavingUtils', None)\\n\"",
            "+         \"    _eal = getattr(unreal, 'EditorAssetLibrary', None)\\n\"",
            "+         \"    _wanted = set(_TARGETS)\\n\"",
            "+         \"    _all_pkgs = []\\n\"",
            "+         \"    if _utils is not None:\\n\"",
            "+         \"        if hasattr(_utils, 'get_dirty_map_packages'):\\n\"",
            "+         \"            _all_pkgs.extend(_utils.get_dirty_map_packages() or [])\\n\"",
            "+         \"        if hasattr(_utils, 'get_dirty_content_packages'):\\n\"",
            "+         \"            _all_pkgs.extend(_utils.get_dirty_content_packages() or [])\\n\"",
            "+         \"    _by_name = {}\\n\"",
            "+         \"    for _p in _all_pkgs:\\n\"",
            "+         \"        _by_name[_pkg_name(_p)] = _p\\n\"",
            "+         \"    _failed = []\\n\"",
            "+         \"    try:\\n\"",
            "+         \"        if _SAVE_ALL:\\n\"",
            "+         \"            _matched = [_by_name[t] for t in _TARGETS if t in _by_name]\\n\"",
            "+         \"            if _matched and _utils is not None and hasattr(_utils, 'save_packages'):\\n\"",
            "+         \"                _utils.save_packages(_matched, True)\\n\"",
            "+         \"            elif _matched and _utils is not None and hasattr(_utils, 'save_dirty_packages'):\\n\"",
            "+         \"                _cur_real = set(k for k in _by_name if not k.startswith(('/Temp/', '/Engine/Transient')))\\n\"",
            "+         \"                if _cur_real - _wanted:\\n\"",
            "+         \"                    _out = {'ok': False, 'reason': 'changed_during_backup', 'saved': [], 'still_dirty': sorted(_cur_real)}\\n\"",
            "+         \"                    _line = '__UAK_EDITOR_SAVE__:' + json.dumps(_out)\\n\"",
            "+         \"                    print(_line)\\n\"",
            "+         \"                    raise SystemExit(0)\\n\"",
            "+         \"                _utils.save_dirty_packages(True, True)\\n\"",
            "+         \"            elif _matched and _eal is not None and hasattr(_eal, 'save_asset'):\\n\"",
            "+         \"                for t in _TARGETS:\\n\"",
            "+         \"                    if not _eal.save_asset(t, only_if_is_dirty=True):\\n\"",
            "+         \"                        _failed.append(t)\\n\"",
            "+         \"        else:\\n\"",
            "+         \"            for t in _TARGETS:\\n\"",
            "+         \"                if t in _by_name and _utils is not None and hasattr(_utils, 'save_packages'):\\n\"",
            "+         \"                    if not _utils.save_packages([_by_name[t]], False):\\n\"",
            "+         \"                        _failed.append(t)\\n\"",
            "+         \"                elif _eal is not None and hasattr(_eal, 'save_asset'):\\n\"",
            "+         \"                    if not _eal.save_asset(t, only_if_is_dirty=False):\\n\"",
            "+         \"                        _failed.append(t)\\n\"",
            "+         \"                else:\\n\"",
            "+         \"                    _failed.append(t)\\n\"",
            "+         \"        _rem = set()\\n\"",
            "+         \"        if _utils is not None:\\n\"",
            "+         \"            if hasattr(_utils, 'get_dirty_map_packages'):\\n\"",
            "+         \"                _rem.update(_pkg_name(x) for x in (_utils.get_dirty_map_packages() or []))\\n\"",
            "+         \"            if hasattr(_utils, 'get_dirty_content_packages'):\\n\"",
            "+         \"                _rem.update(_pkg_name(x) for x in (_utils.get_dirty_content_packages() or []))\\n\"",
            "+         \"        _still = [t for t in _TARGETS if t in _rem or t in _failed]\\n\"",
            "+         \"        _saved = [t for t in _TARGETS if t not in _still]\\n\"",
            "+         \"        _out = {'ok': not _still, 'reason': 'saved' if not _still else 'partial', 'saved': _saved, 'still_dirty': _still}\\n\"",
            "+         \"    except SystemExit:\\n\"",
            "+         \"        _out = _out\\n\"",
            "+         \"    except Exception as _exc:\\n\"",
            "+         \"        _out = {'ok': False, 'reason': 'save_error', 'error': str(_exc), 'saved': [], 'still_dirty': list(_TARGETS)}\\n\"",
            "+         \"_line = '__UAK_EDITOR_SAVE__:' + json.dumps(_out)\\n\"",
            "+         \"print(_line)\\n\"",
            "+         \"_line\\n\"",
            "+     )",
            "+ ",
            "+ ",
            "+ def _parse_editor_save_output(text):",
            "+     \"\"\"Parse the JSON payload emitted by _EDITOR_DIRTY_INSPECT_PY / _editor_save_packages_py, or None.\"\"\"",
            "+     if not text:",
            "+         return None",
            "+     for line in reversed(str(text).splitlines()):",
            "+         idx = line.find(_EDITOR_SAVE_MARKER)",
            "+         if idx >= 0:",
            "+             raw = line[idx + len(_EDITOR_SAVE_MARKER):].strip()",
            "+             try:",
            "+                 data = json.loads(raw)",
            "+                 if isinstance(data, dict):",
            "+                     return data",
            "+             except ValueError:",
            "+                 pass",
            "+     return None",
            "+ ",
            "+ ",
            "+ def _norm_asset_pkg(path):",
            "+     \"\"\"Normalize an Unreal asset/package path to '/Mount/Path' (dropping any '.ObjectName' suffix).\"\"\"",
            "+     p = str(path or \"\").strip().replace(\"\\\\\", \"/\")",
            "+     if not p:",
            "+         return \"\"",
            "+     if not p.startswith(\"/\"):",
            "+         p = \"/\" + p",
            "+     p = p.split(\".\", 1)[0]",
            "+     while \"//\" in p:",
            "+         p = p.replace(\"//\", \"/\")",
            "+     return p.rstrip(\"/\")",
            "+ ",
            "+ ",
            "+ def _resolve_package_disk_file(project, pkg_path):",
            "+     \"\"\"Resolve a UE package path ('/Game/...' or '/PluginName/...') to its existing .uasset/.umap file inside",
            "+     `project.dir`, or None if it is transient, does not exist on disk yet, or points outside the project.\"\"\"",
            "+     pkg = _norm_asset_pkg(pkg_path)",
            "+     if not pkg or pkg.startswith((\"/Temp/\", \"/Engine/\", \"/Script/\")):",
            "+         return None",
            "+     parts = [x for x in pkg.split(\"/\") if x]",
            "+     if len(parts) < 2 or any(seg in (\".\", \"..\") for seg in parts):",
            "+         return None",
            "+     mount, rest = parts[0], parts[1:]",
            "+     if mount.lower() == \"game\":",
            "+         base = os.path.join(project.dir, \"Content\")",
            "+     else:",
            "+         plugins = find_uplugins(os.path.join(project.dir, \"Plugins\"))",
            "+         uplugin = next((vp[1] if isinstance(vp, tuple) else vp for kp, vp in plugins.items()",
            "+                         if kp.lower() == mount.lower()), None)",
            "+         if not uplugin:",
            "+             return None",
            "+         base = os.path.join(os.path.dirname(uplugin), \"Content\")",
            "+     proj_real = os.path.normcase(os.path.realpath(project.dir))",
            "+     for ext in (\".uasset\", \".umap\"):",
            "+         cand = os.path.join(base, *rest) + ext",
            "+         if os.path.isfile(cand):",
            "+             cand_real = os.path.normcase(os.path.realpath(cand))",
            "+             if cand_real == proj_real or cand_real.startswith(proj_real + os.sep):",
            "+                 return cand",
            "+     return None",
            "+ ",
            "+ ",
            "+ def _editor_save(ctx, a, p, assets=()):",
            "+     \"\"\"Back up existing dirty .uasset/.umap files into AgentKit/.local/backups/ and save unsaved work in the live",
            "+     Unreal Editor. Returns (exit_code, result_dict).\"\"\"",
            "+     timeout = getattr(a, \"timeout\", None)",
            "+     if timeout is not None and timeout <= 0:",
            "+         raise UakError(\"--timeout must be a positive number of seconds\", EXIT_USAGE)",
            "+     st = editor_state(p)",
            "+     if not st.running:",
            "+         raise UakError(\"the editor is not running for this project, so there is nothing open to save\", EXIT_USAGE,",
            "+                        hint=\"Start the editor with `uak editor` first.\")",
            "+     if p.editor_link == \"none\":",
            "+         raise UakError(\"no editor link is configured (editor.link is 'none' in AgentKit/project.json), so uak cannot \"",
            "+                        \"save assets inside the running editor\", EXIT_USAGE,",
            "+                        hint=\"Save in the editor (Ctrl+Shift+S), or re-run AgentKit setup to enable an editor link.\")",
            "+     explicit = [_norm_asset_pkg(x) for x in (assets or ()) if _norm_asset_pkg(x)]",
            "+     if OUT.dry_run:",
            "+         what = (\", \".join(explicit)) if explicit else \"all dirty assets and maps\"",
            "+         OUT.info(\"[dry-run] Would snapshot existing dirty files into AgentKit/.local/backups/ and save %s.\" % what)",
            "+         return EXIT_OK, {\"ok\": True, \"dry_run\": True, \"mode\": \"explicit\" if explicit else \"all\",",
            "+                          \"targets\": explicit, \"saved\": [], \"backups\": [], \"exit_code\": EXIT_OK}",
            "+ ",
            "+     call_timeout = timeout or 120",
            "+     client = McpClient(p.editor_url, timeout=call_timeout, handshake_timeout=5.0)",
            "+     try:",
            "+         py_spec = resolve_editor_tool(client, \"python\")",
            "+         if py_spec is not None:",
            "+             # 1. Inspect PIE + dirty packages (read-only)",
            "+             res1 = invoke_editor_tool(client, py_spec, editor_tool_args(py_spec, \"python\", _EDITOR_DIRTY_INSPECT_PY),",
            "+                                       timeout=min(30, call_timeout))",
            "+             text1 = unwrap_return_value(tool_result_text(res1))",
            "+             info1 = _parse_editor_save_output(text1)",
            "+             if res1.get(\"isError\") or info1 is None:",
            "+                 raise UakError(\"could not inspect unsaved changes in the editor (%s)\"",
            "+                                % (_plain(text1, 200) or \"no response\"), EXIT_FAIL,",
            "+                                hint=\"Check `uak logs --errors` or save in the editor.\")",
            "+             if info1.get(\"pie_running\"):",
            "+                 raise UakError(\"Play In Editor is active; refusing to save while PIE is running\", EXIT_USAGE,",
            "+                                hint=\"Stop Play In Editor first, then run `uak save`.\")",
            "+             if not info1.get(\"ok\"):",
            "+                 detail = info1.get(\"error\") or info1.get(\"reason\") or \"unknown\"",
            "+                 raise UakError(\"could not list unsaved packages in this editor (%s)\" % detail, EXIT_FAIL,",
            "+                                hint=\"Save in the editor (Ctrl+Shift+S).\")",
            "+             transient_maps = list(info1.get(\"transient_maps\") or [])",
            "+             if explicit:",
            "+                 targets = explicit",
            "+                 save_all = False",
            "+             else:",
            "+                 targets = list(info1.get(\"dirty_maps\") or []) + list(info1.get(\"dirty_content\") or [])",
            "+                 save_all = True",
            "+                 if not targets:",
            "+                     if transient_maps:",
            "+                         raise UakError(\"only transient/untitled map(s) have unsaved changes (%s); save them in the \"",
            "+                                        \"editor to choose a file name\" % \", \".join(transient_maps), EXIT_USAGE,",
            "+                                        hint=\"Use File > Save Current Level As in the editor.\")",
            "+                     OUT.info(\"No unsaved changes in the editor.\")",
            "+                     return EXIT_OK, {\"ok\": True, \"already_clean\": True, \"mode\": \"all\", \"saved\": [],",
            "+                                      \"still_dirty\": [], \"transient_maps\": [], \"backup_stamp\": None, \"backups\": [],",
            "+                                      \"new_assets\": [], \"exit_code\": EXIT_OK}",
            "+ ",
            "+             # 2. Snapshot every existing target .uasset/.umap file on disk BEFORE Unreal writes over it",
            "+             to_backup, new_assets = [], []",
            "+             for pkg in targets:",
            "+                 disk = _resolve_package_disk_file(p, pkg)",
            "+                 if disk:",
            "+                     to_backup.append(disk)",
            "+                 else:",
            "+                     new_assets.append(pkg)",
            "+             stamp, backups, _keep = _backup_snapshot_files(p, to_backup, note=\"before uak save\")",
            "+             if stamp:",
            "+                 OUT.info(\"Backed up %d existing file(s) before saving (stamp %s; restore with `uak backup --restore <file> --stamp %s`).\"",
            "+                          % (len(backups), stamp, stamp))",
            "+ ",
            "+             # 3. Save only the backed-up/known targets and verify remaining dirty state",
            "+             save_py = _editor_save_packages_py(targets, save_all=save_all)",
            "+             res2 = invoke_editor_tool(client, py_spec, editor_tool_args(py_spec, \"python\", save_py),",
            "+                                       timeout=call_timeout)",
            "+             text2 = unwrap_return_value(tool_result_text(res2))",
            "+             info2 = _parse_editor_save_output(text2)",
            "+             if res2.get(\"isError\") or info2 is None:",
            "+                 raise UakError(\"editor save failed (%s)%s\"",
            "+                                % (_plain(text2, 200) or \"no response\",",
            "+                                   (\"; pre-save backups kept under stamp %s\" % stamp) if stamp else \"\"),",
            "+                                EXIT_FAIL)",
            "+             if info2.get(\"reason\") == \"pie_running\":",
            "+                 raise UakError(\"Play In Editor started before saving; aborted without saving\", EXIT_USAGE)",
            "+             if info2.get(\"reason\") == \"changed_during_backup\":",
            "+                 raise UakError(\"new unsaved changes appeared while taking pre-save backups; re-run `uak save` so \"",
            "+                                \"every dirty file is backed up first\", EXIT_USAGE)",
            "+             saved = list(info2.get(\"saved\") or [])",
            "+             still_dirty = list(info2.get(\"still_dirty\") or [])",
            "+             ok = bool(info2.get(\"ok\")) and not still_dirty",
            "+             out = {\"ok\": ok, \"already_clean\": False, \"mode\": \"all\" if save_all else \"explicit\",",
            "+                    \"saved\": saved, \"still_dirty\": still_dirty, \"transient_maps\": transient_maps,",
            "+                    \"backup_stamp\": stamp, \"backups\": backups, \"new_assets\": new_assets,",
            "+                    \"exit_code\": EXIT_OK if ok else EXIT_FAIL}",
            "+             if transient_maps:",
            "+                 OUT.warn(\"Skipped unsaved transient/untitled map(s) with no filename yet: %s\"",
            "+                          % \", \".join(transient_maps))",
            "+             if not ok:",
            "+                 err_extra = info2.get(\"error\") or \"\"",
            "+                 why = (\", \".join(still_dirty[:10]) + (\" ...\" if len(still_dirty) > 10 else \"\")) if still_dirty else err_extra",
            "+                 raise UakError(\"some packages could not be saved (%s)%s\"",
            "+                                % (why or \"unknown error\",",
            "+                                   (\"; pre-save backups kept under stamp %s\" % stamp) if stamp else \"\"),",
            "+                                EXIT_FAIL,",
            "+                                hint=\"Check if files are read-only / not checked out in Perforce, or check `uak logs --errors`.\")",
            "+             OUT.info(\"Saved %d package(s)%s.\" % (len(saved), (\" (pre-save backup stamp: %s)\" % stamp) if stamp else \"\"))",
            "+             return EXIT_OK, out",
            "+ ",
            "+         # No live Python tool (e.g. stock UE 5.8 native MCP)",
            "+         if not explicit:",
            "+             raise UakError(\"this editor link (%s) exposes no live editor Python tool, so `uak save` cannot list, \"",
            "+                            \"back up, and save all unsaved packages automatically\" % p.editor_link, EXIT_USAGE,",
            "+                            hint=\"Pass explicit asset paths (`uak save /Game/Path/Asset`), switch to AgentKitBridge \"",
            "+                                 \"or UE 5.9 (`PythonScriptingTools`), or press Ctrl+Shift+S in the editor.\")",
            "+         save_spec = resolve_editor_tool(client, \"save_assets\")",
            "+         if save_spec is None:",
            "+             raise UakError(\"the editor MCP server at %s exposes no `save_assets` or Python tool\" % p.editor_url,",
            "+                            EXIT_ENV, hint=\"Save in the editor (Ctrl+Shift+S), or switch to AgentKitBridge.\")",
            "+         to_backup, new_assets = [], []",
            "+         for pkg in explicit:",
            "+             disk = _resolve_package_disk_file(p, pkg)",
            "+             if disk:",
            "+                 to_backup.append(disk)",
            "+             else:",
            "+                 new_assets.append(pkg)",
            "+         stamp, backups, _keep = _backup_snapshot_files(p, to_backup, note=\"before uak save\")",
            "+         if stamp:",
            "+             OUT.info(\"Backed up %d existing file(s) before saving (stamp %s).\" % (len(backups), stamp))",
            "+         props = (save_spec.get(\"schema\") or {}).get(\"properties\") or {}",
            "+         arg_sample = editor_tool_args(save_spec, \"save_assets\", explicit)",
            "+         first_key = next(iter(arg_sample), \"\")",
            "+         single_str = isinstance(props.get(first_key), dict) and props[first_key].get(\"type\") == \"string\"",
            "+         if single_str and len(explicit) > 1:",
            "+             for pkg in explicit:",
            "+                 r = invoke_editor_tool(client, save_spec, editor_tool_args(save_spec, \"save_assets\", [pkg]),",
            "+                                        timeout=call_timeout)",
            "+                 if r.get(\"isError\"):",
            "+                     raise UakError(\"failed to save %s: %s\" % (pkg, _plain(tool_result_text(r), 200)), EXIT_FAIL)",
            "+         else:",
            "+             r = invoke_editor_tool(client, save_spec, arg_sample, timeout=call_timeout)",
            "+             if r.get(\"isError\"):",
            "+                 raise UakError(\"failed to save assets: %s\" % _plain(tool_result_text(r), 200), EXIT_FAIL)",
            "+         OUT.info(\"Saved %d asset(s) via %s%s.\" % (len(explicit), describe_spec(save_spec),",
            "+                                                   (\" (pre-save backup stamp: %s)\" % stamp) if stamp else \"\"))",
            "+         return EXIT_OK, {\"ok\": True, \"already_clean\": False, \"mode\": \"explicit\", \"saved\": explicit,",
            "+                          \"still_dirty\": [], \"transient_maps\": [], \"backup_stamp\": stamp, \"backups\": backups,",
            "+                          \"new_assets\": new_assets, \"exit_code\": EXIT_OK}",
            "+     except McpTimeout:",
            "+         raise UakError(\"editor MCP timed out while saving (a modal dialog or busy editor may be blocking it)\",",
            "+                        EXIT_USAGE, hint=\"Check the editor window and retry.\")",
            "+     except McpUnreachable as exc:",
            "+         raise UakError(exc.message, EXIT_ENV, hint=exc.hint or mcp_unreachable_hint(p))",
            "+     except McpError as exc:",
            "+         raise UakError(\"editor MCP error while saving: %s\" % exc.message, EXIT_FAIL)",
            "+     finally:",
            "+         client.close()",
            "+ ",
            "+ ",
            "+ def cmd_save(ctx, a):",
            "      p = ctx.project()",
            "-     _require_game(p, \"editor\")",
            "+     _require_game(p, \"save\")",
            "+     code, info = _editor_save(ctx, a, p, assets=getattr(a, \"assets\", None) or ())",
            "+     if a.json:",
            "+         OUT.result(info)",
            "+     return code",
            "+ ",
            "+ ",
            "+ def _editor_close(ctx, a, p, quiet_if_closed=False):",
            "+     \"\"\"Close this project's running Unreal Editor only when no unsaved work or PIE is active. Never force-kills.\"\"\"",
            "+     if getattr(a, \"timeout\", None) is not None and a.timeout <= 0:",
            "+         raise UakError(\"--timeout must be a positive number of seconds\", EXIT_USAGE)",
            "+     st = editor_state(p)",
            "+     if not st.running:",
            "+         if not quiet_if_closed:",
            "+             OUT.info(\"The editor is not running for this project.\")",
            "+         return EXIT_OK, {\"ok\": True, \"action\": \"close\", \"already_closed\": True, \"closed\": False,",
            "+                          \"map\": \"\", \"exit_code\": EXIT_OK}",
            "+     if OUT.dry_run:",
            "+         save_note = \"back up and save all unsaved work, then \" if getattr(a, \"save\", False) else \"\"",
            "+         OUT.info(\"[dry-run] Would %scheck for unsaved changes and close the editor cleanly (pid %s).\"",
            "+                  % (save_note, \", \".join(str(x) for x in st.pids) or \"?\"))",
            "+         return EXIT_OK, {\"ok\": True, \"action\": \"close\", \"dry_run\": True, \"closed\": False,",
            "+                          \"pids\": list(st.pids), \"map\": \"\", \"exit_code\": EXIT_OK}",
            "+     if not st.certain:",
            "+         raise UakError(\"an editor process is running (pid %s), but uak could not read its command line to confirm \"",
            "+                        \"it belongs to this project, so it will not close it\"",
            "+                        % \", \".join(str(x) for x in st.pids), EXIT_USAGE,",
            "+                        hint=\"Ask the human to save and close the editor.\")",
            "+     if len(st.pids) > 1:",
            "+         raise UakError(\"more than one editor process is running for this project (pids %s), so uak will not close \"",
            "+                        \"them automatically\" % \", \".join(str(x) for x in st.pids), EXIT_USAGE,",
            "+                        hint=\"Ask the human to save and close the editors.\")",
            "+ ",
            "+     save_info = None",
            "+     if getattr(a, \"save\", False):",
            "+         _sc, save_info = _editor_save(ctx, a, p, assets=())",
            "+ ",
            "+     # 1. If a live editor Python tool is reachable (Bridge or UE 5.9 PythonScriptingTools), atomically check PIE and",
            "+     #    dirty packages on the game thread before closing.",
            "+     py_spec_found = False",
            "+     if p.editor_link in (\"bridge\", \"native\"):",
            "+         client = McpClient(p.editor_url, timeout=15, handshake_timeout=5.0)",
            "+         try:",
            "+             spec = resolve_editor_tool(client, \"python\")",
            "+             if spec is not None:",
            "+                 py_spec_found = True",
            "+                 res = invoke_editor_tool(client, spec, editor_tool_args(spec, \"python\", _EDITOR_SAFE_CLOSE_PY),",
            "+                                          timeout=15)",
            "+                 text = unwrap_return_value(tool_result_text(res))",
            "+                 parsed = _parse_editor_close_output(text)",
            "+                 if res.get(\"isError\") or parsed is None:",
            "+                     raise UakError(\"could not verify unsaved changes in the editor (%s)\"",
            "+                                    % (_plain(text, 200) or \"no response\"), EXIT_USAGE,",
            "+                                    hint=\"Ask the human to save and close the editor.\")",
            "+                 reason = parsed.get(\"reason\") or \"\"",
            "+                 if reason == \"pie_running\":",
            "+                     raise UakError(\"Play In Editor is active, so uak did not close the editor\", EXIT_USAGE,",
            "+                                    hint=\"Stop Play In Editor (or ask the human to stop PIE, save, and close the editor).\")",
            "+                 if reason == \"dirty\":",
            "+                     listed = _format_dirty_packages(parsed.get(\"dirty_maps\"), parsed.get(\"dirty_content\"))",
            "+                     raise UakError(\"refusing to close the editor because there are unsaved changes: %s\" % listed,",
            "+                                    EXIT_USAGE,",
            "+                                    hint=\"Run `uak save` (backs up existing files first) or `uak editor close --save`, \"",
            "+                                         \"or ask the human to save/discard those changes.\")",
            "+                 if reason != \"clean\":",
            "+                     detail = parsed.get(\"error\") or reason or \"unknown\"",
            "+                     raise UakError(\"could not verify unsaved packages in this editor (%s), so uak did not close it\"",
            "+                                    % detail, EXIT_USAGE,",
            "+                                    hint=\"Ask the human to save and close the editor.\")",
            "+                 saved_map = parsed.get(\"map\") or \"\"",
            "+                 method = \"python_quit\" if parsed.get(\"quitted\") else \"\"",
            "+                 hwnd = None",
            "+                 if not parsed.get(\"quitted\"):",
            "+                     if IS_WINDOWS and st.pids:",
            "+                         wstat, hwnd = _win_close_editor_window(st.pids[0], p.name)",
            "+                         if wstat != \"sent\":",
            "+                             raise UakError(\"verified no unsaved changes, but could not send window close (%s)\" % wstat,",
            "+                                            EXIT_USAGE, hint=\"Ask the human to close the editor.\")",
            "+                         method = \"wm_close\"",
            "+                     else:",
            "+                         raise UakError(\"verified no unsaved changes, but this editor exposed no way to exit cleanly\",",
            "+                                        EXIT_USAGE, hint=\"Ask the human to close the editor.\")",
            "+                 wait_timeout = a.timeout or 30",
            "+                 OUT.info(\"No unsaved changes detected; waiting for the editor (pid %s) to exit cleanly ...\"",
            "+                          % (\", \".join(str(x) for x in st.pids) or \"?\"))",
            "+                 outcome = _wait_editor_exit(st.pids, wait_timeout, main_hwnd=hwnd)",
            "+                 if outcome != \"closed\":",
            "+                     raise UakError(\"the editor did not exit within %ds (it may have an open dialog or background task); \"",
            "+                                    \"left running\" % wait_timeout, EXIT_TIMEOUT,",
            "+                                    hint=\"Ask the human to close the editor.\")",
            "+                 OUT.info(\"Editor closed cleanly.\")",
            "+                 res_doc = {\"ok\": True, \"action\": \"close\", \"already_closed\": False, \"closed\": True,",
            "+                            \"method\": method, \"pids\": list(st.pids), \"map\": saved_map, \"exit_code\": EXIT_OK}",
            "+                 if save_info is not None:",
            "+                     res_doc[\"save\"] = save_info",
            "+                 return EXIT_OK, res_doc",
            "+         except McpTimeout:",
            "+             raise UakError(\"editor MCP timed out while checking for unsaved changes (a modal dialog or busy editor \"",
            "+                            \"may be blocking it)\", EXIT_USAGE,",
            "+                            hint=\"Ask the human to finish any open dialog, save, and close the editor.\")",
            "+         except McpUnreachable:",
            "+             if py_spec_found:",
            "+                 raise UakError(\"editor MCP disconnected while checking for unsaved changes\", EXIT_ENV,",
            "+                                hint=\"Check the editor state (`uak info`) or ask the human to check the editor.\")",
            "+             # MCP server is not listening: fall through to polite Windows WM_CLOSE fallback below",
            "+         except McpError as exc:",
            "+             raise UakError(\"editor MCP error while checking for unsaved changes: %s\" % exc.message, EXIT_USAGE,",
            "+                            hint=\"Ask the human to save and close the editor.\")",
            "+         finally:",
            "+             client.close()",
            "+ ",
            "+     # 2. No live editor Python tool available (UE 5.8 native MCP, no link, or MCP server not started).",
            "+     #    On Windows, polite WM_CLOSE triggers Unreal's own Save Content prompt and stays open if anything is unsaved.",
            "+     #    On macOS/Linux, SIGTERM can skip the save prompt, so refuse safely instead.",
            "+     if not IS_WINDOWS:",
            "+         raise UakError(\"cannot verify unsaved changes without a live editor Python tool on this platform, so uak will \"",
            "+                        \"not close the editor\", EXIT_USAGE,",
            "+                        hint=\"Ask the human to save and close the editor (or use AgentKitBridge / UE 5.9 \"",
            "+                             \"PythonScriptingTools).\")",
            "+     if not st.pids:",
            "+         raise UakError(\"cannot send a polite window close without a confirmed editor PID\", EXIT_USAGE,",
            "+                        hint=\"Ask the human to save and close the editor.\")",
            "+     OUT.info(\"No live editor Python tool available; sending a polite window close to pid %d (Unreal will prompt and \"",
            "+              \"stay open if anything is unsaved) ...\" % st.pids[0])",
            "+     wstat, hwnd = _win_close_editor_window(st.pids[0], p.name)",
            "+     if wstat == \"dialog_open\":",
            "+         raise UakError(\"the editor appears to have a modal dialog open, so uak did not close it\", EXIT_USAGE,",
            "+                        hint=\"Ask the human to finish the dialog, save, and close the editor.\")",
            "+     if wstat != \"sent\":",
            "+         raise UakError(\"could not find the main Unreal Editor window for pid %d (%s)\" % (st.pids[0], wstat),",
            "+                        EXIT_USAGE, hint=\"Ask the human to save and close the editor.\")",
            "+     wait_timeout = a.timeout or 20",
            "+     outcome = _wait_editor_exit(st.pids, wait_timeout, main_hwnd=hwnd)",
            "+     if outcome == \"closed\":",
            "+         OUT.info(\"Editor closed cleanly.\")",
            "+         res_doc = {\"ok\": True, \"action\": \"close\", \"already_closed\": False, \"closed\": True,",
            "+                    \"method\": \"wm_close\", \"pids\": list(st.pids), \"map\": \"\", \"exit_code\": EXIT_OK}",
            "+         if save_info is not None:",
            "+             res_doc[\"save\"] = save_info",
            "+         return EXIT_OK, res_doc",
            "+     if outcome == \"dialog_open\":",
            "+         raise UakError(\"the editor stayed open with a dialog (likely unsaved changes waiting for 'Save Content'); \"",
            "+                        \"left running\", EXIT_USAGE,",
            "+                        hint=\"Ask the human to save (or discard) their changes and close the editor.\")",
            "+     raise UakError(\"the editor did not close within %ds (it likely has unsaved changes or an open dialog); \"",
            "+                    \"left running\" % wait_timeout, EXIT_USAGE,",
            "+                    hint=\"Ask the human to save and close the editor.\")",
            "+ ",
            "+ ",
            "+ def _editor_launch(ctx, a, p, map_override=None, action=\"open\", close_info=None):",
            "      e = ctx.engine()",
            "-     st = editor_state(p)",
            "-     if st.running and st.certain and not OUT.dry_run:",
            "-         OUT.info(\"The editor is already running for this project (pid %s).\" % \", \".join(str(x) for x in st.pids))",
            "-         if p.editor_link != \"none\":",
            "-             OUT.info(\"Editor MCP: %s\" % p.editor_url)",
            "-         if p.editor_link == \"native\":",
            "-             OUT.info(\"If it does not answer, this editor's MCP server is not running on that port: ask the human to \"",
            "-                      \"run `ModelContextProtocol.StartServer %d` in the editor's console, or to check %s (Auto Start \"",
            "-                      \"Server on, Server Port Number %d) and restart the editor.\"",
            "-                      % (p.editor_port, mcp_settings_place(project_engine_version(p)), p.editor_port))",
            "-         if a.json:",
            "-             OUT.result({\"ok\": True, \"already_running\": True, \"pids\": list(st.pids),",
            "-                         \"editor_link\": p.editor_link, \"editor_url\": p.editor_url, \"exit_code\": EXIT_OK})",
            "-         return EXIT_OK",
            "+     if action == \"open\":",
            "+         st = editor_state(p)",
            "+         if st.running and st.certain and not OUT.dry_run:",
            "+             OUT.info(\"The editor is already running for this project (pid %s).\" % \", \".join(str(x) for x in st.pids))",
            "+             if p.editor_link != \"none\":",
            "+                 OUT.info(\"Editor MCP: %s\" % p.editor_url)",
            "+             if p.editor_link == \"native\":",
            "+                 OUT.info(\"If it does not answer, this editor's MCP server is not running on that port: ask the human to \"",
            "+                          \"run `ModelContextProtocol.StartServer %d` in the editor's console, or to check %s (Auto Start \"",
            "+                          \"Server on, Server Port Number %d) and restart the editor.\"",
            "+                          % (p.editor_port, mcp_settings_place(project_engine_version(p)), p.editor_port))",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"already_running\": True, \"pids\": list(st.pids),",
            "+                             \"editor_link\": p.editor_link, \"editor_url\": p.editor_url, \"exit_code\": EXIT_OK})",
            "+             return EXIT_OK",
            "      editor = e.require(e.editor(), \"Editor binary\")",
            "      cmd = [editor, p.uproject]",
            "-     m = map_arg(p, a.map)",
            "+     m = map_arg(p, map_override if map_override is not None else a.map)",
            "      if m:",
            "          cmd.append(m)"
        ],
        [
            "          OUT.info(\"Editor MCP (%s) will listen on %s once loading finishes.\" % (p.editor_link, p.editor_url))",
            "      if a.json:",
            "-         OUT.result({\"ok\": True, \"already_running\": False, \"pid\": pid, \"dry_run\": OUT.dry_run,",
            "-                     \"editor_link\": p.editor_link, \"editor_url\": p.editor_url if not a.no_mcp else None,",
            "-                     \"command\": cmd, \"exit_code\": EXIT_OK})",
            "+         doc = {\"ok\": True, \"already_running\": False, \"pid\": pid, \"dry_run\": OUT.dry_run,",
            "+                \"editor_link\": p.editor_link, \"editor_url\": p.editor_url if not a.no_mcp else None,",
            "+                \"command\": cmd, \"exit_code\": EXIT_OK}",
            "+         if action != \"open\":",
            "+             doc[\"action\"] = action",
            "+             doc[\"closed\"] = bool((close_info or {}).get(\"closed\"))",
            "+             doc[\"close_method\"] = (close_info or {}).get(\"method\", \"\")",
            "+             doc[\"map\"] = m or \"\"",
            "+             if (close_info or {}).get(\"save\") is not None:",
            "+                 doc[\"save\"] = close_info[\"save\"]",
            "+         OUT.result(doc)",
            "      return EXIT_OK",
            "+ ",
            "+ ",
            "+ def cmd_editor(ctx, a):",
            "+     p = ctx.project()",
            "+     _require_game(p, \"editor\")",
            "+     action = getattr(a, \"action\", None) or \"open\"",
            "+     if action == \"open\" and getattr(a, \"save\", False):",
            "+         raise UakError(\"--save only applies to `uak editor close` or `uak editor restart`\", EXIT_USAGE)",
            "+     if action == \"close\":",
            "+         code, info = _editor_close(ctx, a, p)",
            "+         if a.json:",
            "+             OUT.result(info)",
            "+         return code",
            "+     if action == \"restart\":",
            "+         code, close_info = _editor_close(ctx, a, p, quiet_if_closed=True)",
            "+         if code != EXIT_OK:",
            "+             return code",
            "+         target_map = a.map or close_info.get(\"map\") or None",
            "+         return _editor_launch(ctx, a, p, map_override=target_map, action=\"restart\", close_info=close_info)",
            "+     return _editor_launch(ctx, a, p, action=\"open\")",
            "  ",
            "  "
        ],
        [
            "          raise UakError(\"the editor has this project open%s, so uak does not start a headless editor beside it (a \"",
            "                         \"second instance loads the same packages and rewrites the user's Saved/Config on exit)\" % who,",
            "-                        EXIT_USAGE, hint=\"%sask the human to save and close the editor, or pass --force to run a \"",
            "-                                         \"second, isolated editor instance anyway.\" % live)",
            "+                        EXIT_USAGE, hint=\"%sclose the editor (`uak editor close`, or ask the human if unsaved), or \"",
            "+                                         \"pass --force to run a second, isolated editor instance anyway.\" % live)",
            "      e = ctx.engine()",
            "      editor_cmd = e.require(e.editor(cmd=True), \"Editor (Cmd) binary\")"
        ],
        [
            "              raise UakError(\"the editor has this project open and there is no editor link, so `uak py` cannot run \"",
            "                             \"live and must not start a headless editor beside the open one\", EXIT_USAGE,",
            "-                            hint=\"Ask the human to save and close the editor, then run `uak py FILE --headless`; or \"",
            "-                                 \"re-run AgentKit setup to add an editor link.\")",
            "+                            hint=\"Close the editor (`uak editor close`, or ask the human if unsaved), then run \"",
            "+                                 \"`uak py FILE --headless`; or re-run AgentKit setup to add an editor link.\")",
            "          if running and p.editor_link == \"native\":",
            "              # Epic's MCP has a tool for editor Python on UE 5.9 (execute_python) and none this kit knows of on UE"
        ],
        [
            "                             hint=\"Pass --live to try the editor's own Python tool (UE 5.9: `execute_python`; UE \"",
            "                                  \"5.8: none that this kit knows of; uak asks the editor what it has and says so when \"",
            "-                                 \"there is none), or ask the human to save and close the editor, then run \"",
            "-                                 \"`uak py FILE --headless`.\")",
            "+                                 \"there is none), or close the editor (`uak editor close`, or ask the human if \"",
            "+                                 \"unsaved), then run `uak py FILE --headless`.\")",
            "          mode = \"live\" if running else \"headless\"",
            "          OUT.info(\"(py: using %s mode)\" % mode)"
        ],
        [
            "                             \"by itself\" % (\"the native link (Epic's MCP) may have no tool for editor Python\"",
            "                                            if p.editor_link == \"native\" else \"there is no editor link\"), EXIT_USAGE,",
            "-                            hint=\"Ask the human to save and close the editor, then run `uak graph-selftest --headless`.\"",
            "+                            hint=\"Close the editor (`uak editor close`, or ask the human if unsaved), then run \"",
            "+                                 \"`uak graph-selftest --headless`.\"",
            "                             + (\" On UE 5.9 `uak graph-selftest --live` can try the editor's own `execute_python` tool.\"",
            "                                if p.editor_link == \"native\" else \"\"))"
        ],
        [
            "                                 hint=\"BuildCookRun also builds the editor target, which UBT refuses while the editor's \"",
            "                                      \"Live Coding is active, and the cook would not see changes Live Coding patched \"",
            "-                                     \"into the open editor. Save your work, close the editor, then re-run `uak \"",
            "-                                     \"package`; --force packages anyway.%s\" % maybe)",
            "+                                     \"into the open editor. Close the editor (`uak editor close`, or ask the human to \"",
            "+                                     \"save and close it), then re-run `uak package`; --force packages anyway.%s\" % maybe)",
            "              OUT.warn(\"--force: packaging although the editor is running\")",
            "      e.require(e.uat_script(), \"RunUAT\")"
        ],
        [
            "  EPIC_SKILLS_RULE = (\"Where Epic's skills and this project's rules differ, the project's rules win (they know this \"",
            "                      \"project's engine, version control and setup): a full build with the editor closed after a new or \"",
            "-                     \"changed UPROPERTY, UFUNCTION or UCLASS (not Live Coding); never save the human's unsaved work; \"",
            "-                     \"no .uproject or Saved/ ini edit to turn MCP on (setup did that)\")",
            "+                     \"changed UPROPERTY, UFUNCTION or UCLASS (not Live Coding); save all only via `uak save` (backs up \"",
            "+                     \"existing files first, never raw Save All); no .uproject or Saved/ ini edit to turn MCP on (setup \"",
            "+                     \"did that)\")",
            "  ",
            "  "
        ],
        [
            "          raise UakError(\"give the files to snapshot: uak backup <file> [<file>...]\", EXIT_USAGE,",
            "                         hint=\"Snapshot a checked-out file you or the human already changed before changing it again.\")",
            "+     return _backup_take(p, a)",
            "+ ",
            "+ ",
            "+ def _backup_snapshot_files(p, files, note=\"\", keep=None):",
            "+     \"\"\"Snapshot existing project files into a single new timestamped backup folder and append them to index.jsonl.",
            "+     Returns (stamp, done, keep). Raises UakError if any file is missing, outside the project, or cannot be copied.\"\"\"",
            "+     root = backups_root(p)",
            "      resolved_files = []",
            "-     for f in a.files:",
            "+     seen = set()",
            "+     for f in files:",
            "          rel, full = _backup_rel(p, f)",
            "+         key = norm_for_compare(rel)",
            "+         if key in seen:",
            "+             continue",
            "+         seen.add(key)",
            "          if not os.path.isfile(full):",
            "              raise UakError(\"not a file: %s\" % f, EXIT_USAGE)",
            "          resolved_files.append((f, rel, full))",
            "+     keep_n = keep if keep is not None else _backups_keep()",
            "+     if not resolved_files:",
            "+         return None, [], keep_n",
            "      stamp = _new_stamp(root)",
            "      done = []",
            "-     for f, rel, full in resolved_files:",
            "+     for _f, rel, full in resolved_files:",
            "          try:",
            "-             size = _backup_io_retry(lambda: os.path.getsize(full))",
            "+             size = _backup_io_retry(lambda f_src=full: os.path.getsize(f_src))",
            "          except (OSError, IOError) as exc:",
            "              if not done:"
        ],
        [
            "              copied = False",
            "              try:",
            "-                 _backup_io_retry(lambda: ensure_dir(os.path.dirname(dest)))",
            "+                 _backup_io_retry(lambda d=dest: ensure_dir(os.path.dirname(d)))",
            "                  # copyfile: a read-only (checked-in) source gives a writable copy",
            "-                 _backup_io_retry(lambda: shutil.copyfile(full, dest))",
            "+                 _backup_io_retry(lambda f_src=full, d=dest: shutil.copyfile(f_src, d))",
            "                  copied = True",
            "                  fmode = _backup_posix_mode(full)"
        ],
        [
            "                      except OSError:",
            "                          pass",
            "-                 digest = _backup_io_retry(lambda: _file_sha256(dest))",
            "+                 digest = _backup_io_retry(lambda d=dest: _file_sha256(d))",
            "                  rec = {\"t\": iso_now(), \"ts\": round(time.time(), 3), \"stamp\": stamp, \"rel\": rel,",
            "                         \"source\": full, \"dest\": dest, \"dest_rel\": dest_rel, \"size\": size, \"sha256\": digest}",
            "                  if fmode is not None:",
            "                      rec[\"mode\"] = fmode",
            "+                 if note:",
            "+                     rec[\"note\"] = note",
            "                  line = json.dumps(rec, sort_keys=True) + \"\\n\"",
            "-                 def _append_idx():",
            "+                 def _append_idx(ln=line):",
            "                      with open(_backup_index(p), \"a\", encoding=\"utf-8\") as idx:",
            "-                         idx.write(line)",
            "+                         idx.write(ln)",
            "                  _backup_io_retry(_append_idx)",
            "              except (OSError, IOError) as exc:"
        ],
        [
            "                                      \"permissions, then retry.\")",
            "          done.append({\"file\": rel, \"snapshot\": dest, \"size\": size})",
            "-     keep = _backups_keep(a)",
            "      if not OUT.dry_run:",
            "-         _prune_backups(p, keep, keep_stamp=stamp)",
            "+         _prune_backups(p, keep_n, keep_stamp=stamp)",
            "+     return stamp, done, keep_n",
            "+ ",
            "+ ",
            "+ def _backup_take(p, a):",
            "+     stamp, done, keep = _backup_snapshot_files(p, a.files, keep=_backups_keep(a))",
            "      if a.json:",
            "          OUT.result({\"ok\": True, \"stamp\": stamp, \"snapshots\": done, \"keep\": keep})"
        ],
        [
            "                  raise UakError(\"%s is a binary asset and the editor has this project open: restoring it on disk \"",
            "                                 \"under the editor corrupts its view of the package\" % rel, EXIT_USAGE,",
            "-                                hint=\"Ask the human to save and close the editor (or to revert the asset in the \"",
            "-                                     \"editor), then restore; --force overrides.\")",
            "+                                hint=\"Close the editor (`uak editor close`, or ask the human to save and close it / \"",
            "+                                     \"revert the asset in the editor), then restore; --force overrides.\")",
            "          # the mode bits, not os.access: Perforce marks unopened files read-only, and an administrator account could",
            "          # write through that bit, which is exactly what must not happen"
        ],
        [
            "          if kind in (\"report\", \"list\"):",
            "              if e.get(\"planned\"):",
            "-                 st[\"planned\"] = dict((k, e[k]) for k in (\"ts\", \"steps\", \"report\", \"agent\") if k in e)",
            "+                 if isinstance(e.get(\"plan_options\"), list) and e[\"plan_options\"]:",
            "+                     st[\"planned\"] = dict((k, e[k]) for k in (\"ts\", \"steps\", \"report\", \"agent\", \"plan_options\")",
            "+                                          if k in e)",
            "+                 elif isinstance(e.get(\"option\"), str) and e[\"option\"].strip():",
            "+                     prev_p = st[\"planned\"] if isinstance(st.get(\"planned\"), dict) else {}",
            "+                     opts = [dict(o) for o in (prev_p.get(\"plan_options\") if isinstance(prev_p.get(\"plan_options\"), list)",
            "+                                               else []) if isinstance(o, dict)]",
            "+                     lbl = e[\"option\"].strip()",
            "+                     item = {\"label\": lbl, \"title\": str(e.get(\"option_title\") or lbl),",
            "+                             \"recommended\": bool(e.get(\"recommended\")),",
            "+                             \"steps\": list(e[\"steps\"]) if isinstance(e.get(\"steps\"), list) else []}",
            "+                     if isinstance(e.get(\"report\"), str) and e[\"report\"].strip():",
            "+                         item[\"report\"] = e[\"report\"]",
            "+                     idx = next((i for i, o in enumerate(opts) if str(o.get(\"label\") or \"\").lower() == lbl.lower()),",
            "+                                None)",
            "+                     if idx is not None:",
            "+                         opts[idx] = item",
            "+                     elif len(opts) < 8:",
            "+                         opts.append(item)",
            "+                     st[\"planned\"] = dict((k, e[k]) for k in (\"ts\", \"steps\", \"report\", \"agent\") if k in e)",
            "+                     st[\"planned\"][\"plan_options\"] = opts",
            "+                 else:",
            "+                     st[\"planned\"] = dict((k, e[k]) for k in (\"ts\", \"steps\", \"report\", \"agent\") if k in e)",
            "              else:",
            "                  st[\"planned\"], st[\"plan\"] = None, []"
        ],
        [
            "  _UAK_PLAIN = {",
            "      \"build\": (\"build\", \"Building the project\"), \"test\": (\"test\", \"Running tests\"),",
            "-     \"editor\": (\"editor\", \"Starting the Unreal editor\"), \"py\": (\"editor\", \"Running a script in the Unreal editor\"),",
            "+     \"editor\": (\"editor\", \"Starting the Unreal editor\"), \"save\": (\"editor\", \"Saving Unreal assets\"),",
            "+     \"py\": (\"editor\", \"Running a script in the Unreal editor\"),",
            "      \"console\": (\"editor\", \"Sending a command to the Unreal editor\"),",
            "      \"graph-selftest\": (\"editor\", \"Checking the Blueprint tools\"), \"doctor\": (\"shell\", \"Checking the setup\"),"
        ],
        [
            "                  kind = \"shell\"",
            "                  what = \"Undoing the task\" if \"--task\" in args else \"Restoring a backup copy\"",
            "+             elif sub == \"editor\":",
            "+                 ed_act = next((x.lower() for x in args[args.index(sub) + 1:] if not x.startswith(\"-\")), \"open\")",
            "+                 kind = \"editor\"",
            "+                 what = {\"close\": \"Closing the Unreal editor\",",
            "+                         \"restart\": \"Restarting the Unreal editor\"}.get(ed_act, \"Starting the Unreal editor\")",
            "              else:",
            "                  kind, what = _UAK_PLAIN.get(sub, (\"shell\", \"Checking the project's state\"))"
        ],
        [
            "              plan_p = next((p for p in review if isinstance(p, str) and is_agent_plan_file(p)), \"\")",
            "              if plan_p:",
            "-                 steps = plan_steps(plan_text({\"path\": plan_p}), project.dir)",
            "-                 if steps:",
            "+                 if _attach_plan_todos(out, plan_text({\"path\": plan_p}), project.dir):",
            "                      out[\"what\"] = \"Waiting for you to approve the plan\"",
            "-                     out[\"todos\"] = [{\"text\": _plain(s, 90), \"status\": \"pending\"} for s in steps[:40]]",
            "-                     out[\"from_plan\"] = True",
            "              return out",
            "          return {\"kind\": \"think\", \"what\": _plain(msg, 80) if msg.strip() else \"Updating you\", \"detail\": \"\"}",
            "      if low == \"exitplanmode\":",
            "          out = {\"kind\": \"wait\", \"what\": \"Waiting for you to approve the plan\", \"detail\": \"\"}",
            "-         steps = plan_steps(plan_text(inp), project.dir)",
            "-         if steps:       # 7.9: the plan's steps in the window's PLAN box until the agent makes its own list",
            "-             out[\"todos\"] = [{\"text\": _plain(s, 90), \"status\": \"pending\"} for s in steps[:40]]",
            "-             out[\"from_plan\"] = True",
            "+         _attach_plan_todos(out, plan_text(inp), project.dir)",
            "          return out",
            "      if low in (\"skill\", \"lookup_skill\", \"lookup_skills\", \"get_skill_resources\"):"
        ],
        [
            "          raw_plan = next((inp[k] for k in (\"Content\", \"CodeContent\", \"content\", \"plan\")",
            "                           if isinstance(inp.get(k), str) and \"\\n\" in inp[k]), \"\")",
            "-         steps = plan_steps(raw_plan, project.dir) if raw_plan else []",
            "-         if steps:",
            "-             out[\"todos\"] = [{\"text\": _plain(s, 90), \"status\": \"pending\"} for s in steps[:40]]",
            "-             out[\"from_plan\"] = True",
            "+         if raw_plan:",
            "+             _attach_plan_todos(out, raw_plan, project.dir)",
            "          return out",
            "      if call.format == \"antigravity\" and call.kind == \"edit\" and call.paths and \\"
        ],
        [
            "  ",
            "  ",
            "+ _PLAN_OPT_HEAD_RX = re.compile(",
            "+     r\"^(?:\\*\\*)?(option|plan|approach|proposal|alternative)\\s+([A-Za-z]|\\d+)\"",
            "+     r\"(?:\\s*(?:[:.\\-\\u2013\\u2014]|\\*\\*)?\\s*(.*))?$\",",
            "+     re.I,",
            "+ )",
            "+ _PLAN_OPT_BOLD_RX = re.compile(",
            "+     r\"^\\s{0,3}\\*\\*(option|plan|approach|proposal|alternative)\\s+([A-Za-z]|\\d+)(?:\\s*[:.\\-\\u2013\\u2014]?\\s*([^*]+))?\\*\\*\\s*:?\\s*$\",",
            "+     re.I,",
            "+ )",
            "+ PLAN_OPTIONS_MAX = 8",
            "+ ",
            "+ ",
            "+ def _opt_label_title(word, ident, rest, raw_head):",
            "+     tag = word[:1].upper() + word[1:].lower()",
            "+     key = ident.upper() if ident.isalpha() else ident",
            "+     label = _plain(\"%s %s\" % (tag, key), 24)",
            "+     title = _plain(raw_head.replace(\"**\", \"\").replace(\"__\", \"\").replace(\"`\", \"\").strip(\" :-\\u2013\\u2014\"), 120) or label",
            "+     rec = bool(re.search(r\"\\brecommended\\b\", raw_head, re.I))",
            "+     return label, title, rec",
            "+ ",
            "+ ",
            "+ def plan_options(text, project_dir=\"\", task=\"\"):",
            "+     \"\"\"Split a multi-option Markdown plan (e.g. `## Option A: ...` / `## Option B: ...`, `## Plan 1: ...` /",
            "+     `## Plan 2: ...`, `## Approach A: ...`) into separate option dicts, each with its own label, title, recommended",
            "+     flag, steps, and planned report. Returns [] for a normal single-plan document so single plans behave unchanged.\"\"\"",
            "+     lines = str(text or \"\").splitlines()",
            "+     if not lines:",
            "+         return []",
            "+     # Pass 1: look for Markdown headings (#..####) matching _PLAN_OPT_HEAD_RX outside _PLAN_SKIP_RX sections.",
            "+     stack = []",
            "+     by_level = {}",
            "+     all_heads = []  # (line_idx, level, head_text, under_skip)",
            "+     for idx, line in enumerate(lines):",
            "+         m = _PLAN_HEAD_RX.match(line)",
            "+         if not m:",
            "+             continue",
            "+         level, head = len(m.group(1)), m.group(2).strip()",
            "+         while stack and stack[-1][0] >= level:",
            "+             stack.pop()",
            "+         above = any(_PLAN_SKIP_RX.search(t) for _l, t in stack)",
            "+         all_heads.append((idx, level, head, above))",
            "+         if not above:",
            "+             om = _PLAN_OPT_HEAD_RX.match(head.replace(\"`\", \"\"))",
            "+             if om:",
            "+                 by_level.setdefault(level, []).append((idx, om, head))",
            "+         stack.append((level, head))",
            "+     opt_level = next((lv for lv in sorted(by_level) if len(by_level[lv]) >= 2), None)",
            "+     raw_blocks = []",
            "+     shared_aside = []",
            "+     if opt_level is not None:",
            "+         opt_starts = by_level[opt_level]",
            "+         opt_idx_set = set(x[0] for x in opt_starts)",
            "+         # Collect shared top-level Affected/Not-changed sections outside option blocks.",
            "+         top_heads = [(idx, lv, hd) for idx, lv, hd, _ab in all_heads if lv <= opt_level]",
            "+         for pos, (h_idx, lv, hd) in enumerate(top_heads):",
            "+             end = top_heads[pos + 1][0] if pos + 1 < len(top_heads) else len(lines)",
            "+             if h_idx not in opt_idx_set and _PLAN_ASIDE_RX.search(hd):",
            "+                 shared_aside.append(\"\\n\".join(lines[h_idx:end]))",
            "+         for pos, (h_idx, om, hd) in enumerate(opt_starts):",
            "+             # Stop at the next heading at level <= opt_level (another option or a shared trailing section).",
            "+             end = next((x[0] for x in all_heads if x[0] > h_idx and x[1] <= opt_level), len(lines))",
            "+             label, title, rec = _opt_label_title(om.group(1), om.group(2), om.group(3) or \"\", hd)",
            "+             raw_blocks.append((label, title, rec, \"\\n\".join(lines[h_idx + 1:end])))",
            "+     else:",
            "+         # Pass 2 fallback: standalone bold option headers (`**Option A: ...**`) when no Markdown # option headings exist.",
            "+         bold_starts = []",
            "+         for idx, line in enumerate(lines):",
            "+             bm = _PLAN_OPT_BOLD_RX.match(line)",
            "+             if bm:",
            "+                 bold_starts.append((idx, bm, line.strip().strip(\"*\").strip()))",
            "+         if len(bold_starts) >= 2:",
            "+             for pos, (h_idx, bm, hd) in enumerate(bold_starts):",
            "+                 end = bold_starts[pos + 1][0] if pos + 1 < len(bold_starts) else len(lines)",
            "+                 label, title, rec = _opt_label_title(bm.group(1), bm.group(2), bm.group(3) or \"\", hd)",
            "+                 raw_blocks.append((label, title, rec, \"\\n\".join(lines[h_idx + 1:end])))",
            "+     if len(raw_blocks) < 2:",
            "+         return []",
            "+     shared_text = (\"\\n\\n\" + \"\\n\\n\".join(shared_aside)) if shared_aside else \"\"",
            "+     out = []",
            "+     seen_labels = set()",
            "+     for label, title, rec, body_md in raw_blocks[:PLAN_OPTIONS_MAX]:",
            "+         base = label",
            "+         n = 2",
            "+         while label.lower() in seen_labels:",
            "+             label = _plain(\"%s (%d)\" % (base, n), 24)",
            "+             n += 1",
            "+         seen_labels.add(label.lower())",
            "+         steps = plan_steps(body_md, project_dir)",
            "+         has_aside = any(_PLAN_ASIDE_RX.search(x) for x in body_md.splitlines() if _PLAN_HEAD_RX.match(x))",
            "+         full_md = \"# %s\\n%s%s\" % (title, body_md, \"\" if has_aside else shared_text)",
            "+         report_body = plan_to_report(full_md, project_dir, task=title)",
            "+         if not steps and not report_body:",
            "+             continue",
            "+         out.append({",
            "+             \"label\": label,",
            "+             \"title\": title,",
            "+             \"recommended\": rec,",
            "+             \"steps\": [_plain(s, 90) for s in steps[:40]],",
            "+             \"report\": report_body,",
            "+         })",
            "+     return out if len(out) >= 2 else []",
            "+ ",
            "+ ",
            "+ def _default_option_index(options):",
            "+     for i, opt in enumerate(options):",
            "+         if opt.get(\"recommended\"):",
            "+             return i",
            "+     return 0",
            "+ ",
            "+ ",
            "+ def _attach_plan_todos(out, raw_plan, project_dir):",
            "+     \"\"\"Attach plan steps (and compact plan_options metadata when 2+ options exist) onto a tool activity event.\"\"\"",
            "+     if not raw_plan:",
            "+         return False",
            "+     opts = plan_options(raw_plan, project_dir)",
            "+     if opts:",
            "+         di = _default_option_index(opts)",
            "+         out[\"plan_options\"] = [",
            "+             {\"label\": o[\"label\"], \"title\": o[\"title\"], \"recommended\": bool(o.get(\"recommended\")),",
            "+              \"steps\": list(o.get(\"steps\") or [])}",
            "+             for o in opts",
            "+         ]",
            "+         if not out.get(\"detail\"):",
            "+             out[\"detail\"] = \"%d plan options\" % len(opts)",
            "+         steps = opts[di].get(\"steps\") or []",
            "+         if steps:",
            "+             out[\"todos\"] = [{\"text\": _plain(s, 90), \"status\": \"pending\"} for s in steps[:40]]",
            "+             out[\"from_plan\"] = True",
            "+         return True",
            "+     steps = plan_steps(raw_plan, project_dir)",
            "+     if steps:",
            "+         out[\"todos\"] = [{\"text\": _plain(s, 90), \"status\": \"pending\"} for s in steps[:40]]",
            "+         out[\"from_plan\"] = True",
            "+         return True",
            "+     return False",
            "+ ",
            "+ ",
            "+ def attach_plan_options(project, options, agent=\"\", session=\"\", dedupe=False):",
            "+     \"\"\"Store multiple plan options separately in planned-report.json and emit one activity line carrying them.\"\"\"",
            "+     if not options:",
            "+         return 0.0",
            "+     ensure_dir(project.local_dir)",
            "+     if not session:",
            "+         sid = os.environ.get(SESSION_ENV, \"\") or _infer_session(project)",
            "+         if sid and re.match(r\"^[A-Za-z0-9_.:-]{1,100}$\", sid):",
            "+             session = sid",
            "+     norm = []",
            "+     for o in options[:PLAN_OPTIONS_MAX]:",
            "+         body = str(o.get(\"report\") or o.get(\"body\") or \"\")",
            "+         steps = [_plain(s, 90) for s in (o.get(\"steps\") or report_steps(body))[:40] if str(s).strip()]",
            "+         norm.append({",
            "+             \"label\": _plain(o.get(\"label\") or (\"Option %d\" % (len(norm) + 1)), 24),",
            "+             \"title\": _plain(o.get(\"title\") or o.get(\"label\") or \"\", 120),",
            "+             \"recommended\": bool(o.get(\"recommended\")),",
            "+             \"steps\": steps,",
            "+             \"body\": body,",
            "+         })",
            "+     if not norm:",
            "+         return 0.0",
            "+     path = os.path.join(project.local_dir, PLANNED_REPORT_FILE_NAME)",
            "+     if dedupe:",
            "+         try:",
            "+             doc = read_json(path)",
            "+             if isinstance(doc, dict) and doc.get(\"session\") == session and doc.get(\"options\") == norm:",
            "+                 return float(doc.get(\"ts\") or 0.0)",
            "+         except (OSError, IOError, ValueError, TypeError, AttributeError):",
            "+             pass",
            "+     ts = round(time.time(), 2)",
            "+     di = _default_option_index(norm)",
            "+     task_started = load_session(project).get(\"task_started\") or \"\"",
            "+     write_json_atomic(path, {",
            "+         \"ts\": ts, \"format\": \"report\", \"body\": norm[di][\"body\"], \"agent\": agent, \"session\": session,",
            "+         \"task_started\": task_started, \"planned\": True, \"options\": norm,",
            "+     })",
            "+     inline_ok = sum(len(o[\"body\"]) for o in norm) <= REPORT_INLINE * 2",
            "+     ev_opts = []",
            "+     for o in norm:",
            "+         item = {\"label\": o[\"label\"], \"title\": o[\"title\"], \"recommended\": o[\"recommended\"], \"steps\": o[\"steps\"]}",
            "+         if inline_ok and o[\"body\"]:",
            "+             item[\"report\"] = o[\"body\"]",
            "+         ev_opts.append(item)",
            "+     line = {\"kind\": \"report\", \"ts\": ts, \"planned\": True, \"agent\": agent, \"session\": session, \"plan_options\": ev_opts}",
            "+     if norm[di][\"steps\"]:",
            "+         line[\"steps\"] = norm[di][\"steps\"]",
            "+     if inline_ok and norm[di][\"body\"] and len(norm[di][\"body\"]) <= REPORT_INLINE:",
            "+         line[\"report\"] = norm[di][\"body\"]",
            "+     append_activity(project, line)",
            "+     return ts",
            "+ ",
            "+ ",
            "  def plan_approved(project, call):",
            "      \"\"\"7.99: the human said yes to the plan (ExitPlanMode's PostToolUse; its answer carries the plan: docs, hooks,"
        ],
        [
            "          resp = resp if isinstance(resp, dict) else {}",
            "          text = plan_text(resp) or plan_text(call.input)",
            "+         task_name = load_session(project).get(\"task_name\") or \"\"",
            "+         opts = plan_options(text, project.dir, task_name) if text else []",
            "+         line = {\"kind\": \"approved\", \"what\": \"The plan was approved\", \"agent\": call.agent, \"session\": call.session}",
            "+         if opts:",
            "+             di = _default_option_index(opts)",
            "+             line[\"plan_options\"] = [",
            "+                 {\"label\": o[\"label\"], \"title\": o[\"title\"], \"recommended\": bool(o.get(\"recommended\")),",
            "+                  \"steps\": list(o.get(\"steps\") or [])}",
            "+                 for o in opts",
            "+             ]",
            "+             if opts[di].get(\"steps\"):",
            "+                 line[\"todos\"] = [{\"text\": _plain(x, 90), \"status\": \"pending\"} for x in opts[di][\"steps\"][:40]]",
            "+                 line[\"from_plan\"] = True",
            "+             attach_plan_options(project, opts, agent=call.agent, session=call.session, dedupe=True)",
            "+             append_activity(project, line)",
            "+             return",
            "          steps = plan_steps(text, project.dir) if text else []",
            "-         line = {\"kind\": \"approved\", \"what\": \"The plan was approved\", \"agent\": call.agent, \"session\": call.session}",
            "          if steps:",
            "              line[\"todos\"] = [{\"text\": _plain(x, 90), \"status\": \"pending\"} for x in steps[:40]]",
            "              line[\"from_plan\"] = True",
            "-         body = plan_to_report(text, project.dir, load_session(project).get(\"task_name\") or \"\") if text else \"\"",
            "+         body = plan_to_report(text, project.dir, task_name) if text else \"\"",
            "          try:",
            "              doc = read_json(os.path.join(project.local_dir, PLANNED_REPORT_FILE_NAME))",
            "-             same = isinstance(doc, dict) and doc.get(\"body\") == body and doc.get(\"session\") == call.session",
            "+             same = isinstance(doc, dict) and doc.get(\"body\") == body and doc.get(\"session\") == call.session and \\",
            "+                 not doc.get(\"options\")",
            "          except (OSError, IOError, ValueError, TypeError, AttributeError):",
            "              same = False"
        ],
        [
            "          if not overlay_on(project):",
            "              return",
            "-         body = plan_to_report(plan_text(call.input), project.dir, load_session(project).get(\"task_name\") or \"\")",
            "+         raw = plan_text(call.input)",
            "+         task_name = load_session(project).get(\"task_name\") or \"\"",
            "+         opts = plan_options(raw, project.dir, task_name) if raw else []",
            "+         if opts:",
            "+             attach_plan_options(project, opts, agent=call.agent, session=call.session, dedupe=dedupe)",
            "+             return",
            "+         body = plan_to_report(raw, project.dir, task_name)",
            "          if body:",
            "              same = False"
        ],
        [
            "                  try:",
            "                      doc = read_json(os.path.join(project.local_dir, PLANNED_REPORT_FILE_NAME))",
            "-                     same = isinstance(doc, dict) and doc.get(\"body\") == body and doc.get(\"session\") == call.session",
            "+                     same = isinstance(doc, dict) and doc.get(\"body\") == body and doc.get(\"session\") == call.session and \\",
            "+                         not doc.get(\"options\")",
            "                  except (OSError, IOError, ValueError, TypeError, AttributeError):",
            "                      same = False"
        ],
        [
            "  ",
            "  ",
            "- def attach_report(project, body, planned=False, agent=\"\", session=\"\"):",
            "-     \"\"\"Keep the report (or the planned report) for the task and tell the overlay: its file, and a `report` line.\"\"\"",
            "+ def _report_title(body, fallback=\"\"):",
            "+     first = str(body or \"\").split(\"\\n\", 1)[0].strip()",
            "+     m = re.match(r\"(?i)^task:\\s*([^|]+)\", first)",
            "+     return _plain(m.group(1), 120) if m and m.group(1).strip() else _plain(fallback, 120)",
            "+ ",
            "+ ",
            "+ def attach_report(project, body, planned=False, agent=\"\", session=\"\", option=None):",
            "+     \"\"\"Keep the report (or the planned report) for the task and tell the overlay: its file, and a `report` line.",
            "+     With planned=True and option set, stores/updates that named plan option separately without overwriting others.\"\"\"",
            "      ensure_dir(project.local_dir)",
            "      ts = round(time.time(), 2)"
        ],
        [
            "          if sid and re.match(r\"^[A-Za-z0-9_.:-]{1,100}$\", sid):",
            "              session = sid",
            "+     task_started = load_session(project).get(\"task_started\") or \"\"",
            "+     opt_label = _plain(option, 24) if (planned and option) else \"\"",
            "+     if opt_label:",
            "+         path = os.path.join(project.local_dir, PLANNED_REPORT_FILE_NAME)",
            "+         prev = load_json_or(path, None)",
            "+         fin = load_json_or(os.path.join(project.local_dir, REPORT_FILE_NAME), None)",
            "+         fin_ts = float(fin.get(\"ts\") or 0.0) if isinstance(fin, dict) else 0.0",
            "+         options = []",
            "+         if isinstance(prev, dict) and prev.get(\"session\") == session and \\",
            "+                 (prev.get(\"task_started\") or \"\") == task_started and float(prev.get(\"ts\") or 0.0) >= fin_ts and \\",
            "+                 isinstance(prev.get(\"options\"), list):",
            "+             options = [dict(o) for o in prev[\"options\"] if isinstance(o, dict) and o.get(\"label\")]",
            "+         first_line = body.split(\"\\n\", 1)[0]",
            "+         title = _report_title(body, opt_label)",
            "+         rec = bool(re.search(r\"\\brecommended\\b\", first_line + \" \" + opt_label, re.I))",
            "+         steps = report_steps(body)",
            "+         entry = {\"label\": opt_label, \"title\": title, \"recommended\": rec, \"steps\": steps, \"body\": body}",
            "+         idx = next((i for i, o in enumerate(options) if str(o.get(\"label\") or \"\").lower() == opt_label.lower()), None)",
            "+         if idx is not None:",
            "+             options[idx] = entry",
            "+         elif len(options) < PLAN_OPTIONS_MAX:",
            "+             options.append(entry)",
            "+         else:",
            "+             options[-1] = entry",
            "+         write_json_atomic(path, {",
            "+             \"ts\": ts, \"format\": \"report\", \"body\": body, \"agent\": agent, \"session\": session,",
            "+             \"task_started\": task_started, \"planned\": True, \"options\": options,",
            "+         })",
            "+         line = {\"kind\": \"report\", \"ts\": ts, \"planned\": True, \"agent\": agent, \"session\": session,",
            "+                 \"option\": opt_label, \"option_title\": title, \"recommended\": rec}",
            "+         if steps:",
            "+             line[\"steps\"] = steps",
            "+         if len(body) <= REPORT_INLINE:",
            "+             line[\"report\"] = body",
            "+         append_activity(project, line)",
            "+         return ts",
            "      write_json_atomic(os.path.join(project.local_dir, PLANNED_REPORT_FILE_NAME if planned else REPORT_FILE_NAME),",
            "                        {\"ts\": ts, \"format\": \"report\", \"body\": body, \"agent\": agent, \"session\": session,",
            "-                        \"planned\": bool(planned)})",
            "+                        \"task_started\": task_started, \"planned\": bool(planned)})",
            "      line = {\"kind\": \"report\", \"ts\": ts, \"agent\": agent, \"session\": session}",
            "      if planned:"
        ],
        [
            "  def cmd_report(ctx, a):",
            "      \"\"\"7.8: the report of the task (the `report` skill), attached to the task in the overlay window, never written into",
            "-     the chat: `uak report` reads it from stdin or --file (`--plan`: the planned report); `--facts` prints what it is",
            "-     built from; `--show` prints the last one.\"\"\"",
            "+     the chat: `uak report` reads it from stdin or --file (`--plan`: the planned report, `--option`: one plan option);",
            "+     `--facts` prints what it is built from; `--show` prints the last one.\"\"\"",
            "      p = ctx.project()",
            "+     opt = _plain(getattr(a, \"option\", None) or \"\", 24)",
            "+     if opt and not a.plan:",
            "+         raise UakError(\"--option is only used with --plan\", EXIT_USAGE)",
            "      if a.facts:",
            "          return report_facts(ctx, p, as_json=bool(a.json))",
            "      if a.show:",
            "          doc = load_json_or(os.path.join(p.local_dir, PLANNED_REPORT_FILE_NAME if a.plan else REPORT_FILE_NAME), None)",
            "-         if not isinstance(doc, dict) or not isinstance(doc.get(\"body\"), str):",
            "+         if not isinstance(doc, dict) or not (isinstance(doc.get(\"body\"), str) or isinstance(doc.get(\"options\"), list)):",
            "              if a.json:",
            "-                 OUT.result({\"ok\": True, \"plan\": bool(a.plan), \"present\": False, \"body\": None})",
            "+                 OUT.result({\"ok\": True, \"plan\": bool(a.plan), \"present\": False, \"body\": None,",
            "+                             \"option\": opt or None, \"options\": []})",
            "              else:",
            "                  OUT.text(\"No %s attached yet.\" % (\"planned report\" if a.plan else \"report\"))",
            "              return EXIT_OK",
            "+         opts = [o for o in (doc.get(\"options\") if isinstance(doc.get(\"options\"), list) else []) if isinstance(o, dict)]",
            "+         if opt:",
            "+             hit = next((o for o in opts if str(o.get(\"label\") or \"\").lower() == opt.lower()), None)",
            "+             if not hit:",
            "+                 if a.json:",
            "+                     OUT.result({\"ok\": True, \"plan\": True, \"present\": False, \"option\": opt, \"body\": None,",
            "+                                 \"options\": [o.get(\"label\") for o in opts]})",
            "+                 else:",
            "+                     OUT.text(\"No planned report option named %r.\" % opt)",
            "+                 return EXIT_OK",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"plan\": True, \"present\": True, \"option\": hit.get(\"label\"),",
            "+                             \"title\": hit.get(\"title\"), \"recommended\": bool(hit.get(\"recommended\")),",
            "+                             \"body\": hit.get(\"body\"), \"steps\": hit.get(\"steps\") or [],",
            "+                             \"time\": doc.get(\"time\"), \"session\": doc.get(\"session\")})",
            "+             else:",
            "+                 OUT.text(hit.get(\"body\") or \"\")",
            "+             return EXIT_OK",
            "          if a.json:",
            "-             OUT.result({\"ok\": True, \"plan\": bool(a.plan), \"present\": True, \"body\": doc[\"body\"],",
            "-                         \"time\": doc.get(\"time\"), \"session\": doc.get(\"session\")})",
            "+             OUT.result({\"ok\": True, \"plan\": bool(a.plan), \"present\": True, \"body\": doc.get(\"body\"),",
            "+                         \"options\": opts, \"time\": doc.get(\"time\"), \"session\": doc.get(\"session\")})",
            "+         elif opts:",
            "+             parts = []",
            "+             for o in opts:",
            "+                 hdr = \"=== %s%s ===\" % (o.get(\"label\") or \"Option\", \" (Recommended)\" if o.get(\"recommended\") else \"\")",
            "+                 parts.append(hdr + \"\\n\" + str(o.get(\"body\") or \"\").strip())",
            "+             OUT.text(\"\\n\\n\".join(parts))",
            "          else:",
            "              OUT.text(doc[\"body\"])",
            "          return EXIT_OK",
            "      body = _read_report_input(a)",
            "-     what = \"planned report\" if a.plan else \"report\"",
            "+     what = (\"planned report (%s)\" % opt) if opt else (\"planned report\" if a.plan else \"report\")",
            "      if not body:",
            "          raise UakError(\"the %s is empty: nothing was attached\" % what, EXIT_USAGE)"
        ],
        [
            "      if OUT.dry_run:",
            "          if a.json:",
            "-             OUT.result({\"ok\": True, \"dry_run\": True, \"plan\": bool(a.plan), \"lines\": body.count(\"\\n\") + 1})",
            "+             OUT.result({\"ok\": True, \"dry_run\": True, \"plan\": bool(a.plan), \"option\": opt or None,",
            "+                         \"lines\": body.count(\"\\n\") + 1})",
            "          else:",
            "              OUT.text(\"would attach the %s (%d lines) to the task in the overlay window\" % (what, body.count(\"\\n\") + 1))",
            "          return EXIT_OK",
            "-     attach_report(p, body, planned=a.plan, session=os.environ.get(SESSION_ENV, \"\"))",
            "+     attach_report(p, body, planned=a.plan, session=os.environ.get(SESSION_ENV, \"\"), option=opt or None)",
            "      if a.json:",
            "-         OUT.result({\"ok\": True, \"plan\": bool(a.plan), \"attached\": True, \"lines\": body.count(\"\\n\") + 1,",
            "-                     \"overlay_on\": bool(overlay_on(p))})",
            "+         OUT.result({\"ok\": True, \"plan\": bool(a.plan), \"option\": opt or None, \"attached\": True,",
            "+                     \"lines\": body.count(\"\\n\") + 1, \"overlay_on\": bool(overlay_on(p))})",
            "          return EXIT_OK",
            "      OUT.text(\"The %s is attached to the task in the overlay window. Do not repeat it in the chat.\" % what)"
        ],
        [
            "                                                else \"\")",
            "          elif e[\"kind\"] in (\"list\", \"report\"):       # 7.8: \"report\" (attached with `uak report`); \"list\" until 7.7",
            "-             text = (\"Sending the planned report\" if e.get(\"planned\") else \"Sending the report\") if e.get(\"mark\") else \\",
            "-                 (\"Attached the planned report\" if e.get(\"planned\") else \"Attached the report\")",
            "+             if e.get(\"planned\") and isinstance(e.get(\"plan_options\"), list) and len(e[\"plan_options\"]) >= 2:",
            "+                 text = \"Attached %d plan options\" % len(e[\"plan_options\"])",
            "+             elif e.get(\"planned\") and e.get(\"option\"):",
            "+                 text = \"Attached planned report (%s)\" % e[\"option\"]",
            "+             else:",
            "+                 text = (\"Sending the planned report\" if e.get(\"planned\") else \"Sending the report\") if e.get(\"mark\") else \\",
            "+                     (\"Attached the planned report\" if e.get(\"planned\") else \"Attached the report\")",
            "          else:",
            "              text = \"%s%s\" % (e.get(\"what\", e[\"kind\"]), (\"  [%s]\" % e[\"detail\"]) if e.get(\"detail\") else \"\")"
        ],
        [
            "      p.add_argument(\"--timeout\", type=int, default=None, help=\"seconds\")",
            "  ",
            "-     p = add(\"editor\", cmd_editor, \"launch the editor detached\")",
            "+     p = add(\"editor\", cmd_editor, \"open, close or restart the editor (close/restart check for unsaved work first)\")",
            "+     p.add_argument(\"action\", nargs=\"?\", default=\"open\", choices=(\"open\", \"close\", \"restart\"),",
            "+                    help=\"open (default), close (only when nothing is unsaved), or restart\")",
            "      p.add_argument(\"--map\", default=None)",
            "      p.add_argument(\"--no-mcp\", action=\"store_true\", help=\"do not start the native MCP server\")",
            "+     p.add_argument(\"--save\", action=\"store_true\",",
            "+                    help=\"close/restart: back up and save unsaved editor assets/maps first (`uak save`)\")",
            "+     p.add_argument(\"--timeout\", type=int, default=None,",
            "+                    help=\"seconds to wait for the editor to close cleanly (default 30, or 20 for window close)\")",
            "+ ",
            "+     p = add(\"save\", cmd_save, \"back up existing dirty .uasset/.umap files and save unsaved changes in the live editor\")",
            "+     p.add_argument(\"assets\", nargs=\"*\", metavar=\"ASSET\",",
            "+                    help=\"optional /Game/... asset paths to save (omit to save all dirty assets and maps)\")",
            "+     p.add_argument(\"--timeout\", type=int, default=None, help=argparse.SUPPRESS)",
            "  ",
            "      p = add(\"py\", cmd_py, \"run Python in the editor (--live via MCP) or headless (-run=pythonscript)\")"
        ],
        [
            "                                    \"window (its text on stdin or --file), never in the chat\")",
            "      p.add_argument(\"--plan\", action=\"store_true\", help=\"the planned report (with a plan, before anything changes)\")",
            "+     p.add_argument(\"--option\", default=None, metavar=\"LABEL\",",
            "+                    help=\"with --plan: attach or show one named plan option separately (e.g. 'Option A')\")",
            "      p.add_argument(\"--file\", default=None, metavar=\"PATH\", help=\"read the report from this file instead of stdin\")",
            "      p.add_argument(\"--facts\", action=\"store_true\","
        ]
    ],
    "CLAUDE.md": [
        [
            "  - Folder rules for `Source/` and `Config/` live in `.claude/rules/` and load when you touch matching files.",
            "  - Live editor: MCP server `unreal-mcp` in `.mcp.json` (http://127.0.0.1:8613/mcp). Approve it the first time Claude Code asks.",
            "- - Epic's Unreal skills for Claude Code (`unreal-mcp`, `create-toolset`, `unreal-skill`), when that plugin is installed: where they and this project's rules differ, this project's rules win (they know this project's engine, version control and setup). In short: a new or changed `UPROPERTY`, `UFUNCTION` or `UCLASS` needs `AgentKit/tools/uak build` with the editor closed, not Live Coding; never save the human's unsaved work; no `.uproject` or `Saved/` ini edit to turn MCP on; search the Python stub with `AgentKit/tools/uak pystub PATTERN`. Here `unreal-mcp` is AgentKitBridge with `ue_*` tools, not Epic's server. More: `AgentKit/rules/ue-editor-link.md`, \"Next to Epic's own skills\".",
            "+ - Epic's Unreal skills for Claude Code (`unreal-mcp`, `create-toolset`, `unreal-skill`), when that plugin is installed: where they and this project's rules differ, this project's rules win (they know this project's engine, version control and setup). In short: a new or changed `UPROPERTY`, `UFUNCTION` or `UCLASS` needs `AgentKit/tools/uak build` with the editor closed, not Live Coding; save all only via `AgentKit/tools/uak save` (backs up existing files first, never raw Save All); no `.uproject` or `Saved/` ini edit to turn MCP on; search the Python stub with `AgentKit/tools/uak pystub PATTERN`. Here `unreal-mcp` is AgentKitBridge with `ue_*` tools, not Epic's server. More: `AgentKit/rules/ue-editor-link.md`, \"Next to Epic's own skills\".",
            "  - `.claude/settings.json` denies reads of build products and edits to binary assets. Keep it that way.",
            "  - Hooks in `.claude/settings.json` run `AgentKit/tools/uak hook` before and after Edit/Write/Bash/PowerShell/Monitor and before every MCP tool call: they deny edits to binary assets, build products, `Saved/`, engine files and AgentKit's generated files, ask before VCS submit/push/revert and before a change to the MCP servers (`.mcp.json`, Epic's MCP proxy, `claude mcp add`), and log touched files (`AgentKit/tools/uak touched`). Read-only roles (code reviewer, Kit Doctor) are also denied edits, the tools of the editor's MCP server under any name (AgentKitBridge's read-only tools stay open) and shell commands that change files. A denied call is final: do not route around it with another tool."
        ],
        [
            "  - Folder rules for `Source/` and `Config/` live in `.claude/rules/` and load when you touch matching files.",
            "  - Live editor: MCP server `unreal-mcp` in `.mcp.json` (http://127.0.0.1:8613/mcp). Approve it the first time Claude Code asks.",
            "- - Epic's Unreal skills for Claude Code (`unreal-mcp`, `create-toolset`, `unreal-skill`), when that plugin is installed: where they and this project's rules differ, this project's rules win (they know this project's engine, version control and setup). In short: a new or changed `UPROPERTY`, `UFUNCTION` or `UCLASS` needs `AgentKit/tools/uak build` with the editor closed, not Live Coding; never save the human's unsaved work; no `.uproject` or `Saved/` ini edit to turn MCP on; search the Python stub with `AgentKit/tools/uak pystub PATTERN`. More: `AgentKit/rules/ue-editor-link.md`, \"Next to Epic's own skills\".",
            "+ - Epic's Unreal skills for Claude Code (`unreal-mcp`, `create-toolset`, `unreal-skill`), when that plugin is installed: where they and this project's rules differ, this project's rules win (they know this project's engine, version control and setup). In short: a new or changed `UPROPERTY`, `UFUNCTION` or `UCLASS` needs `AgentKit/tools/uak build` with the editor closed, not Live Coding; save all only via `AgentKit/tools/uak save` (backs up existing files first, never raw Save All); no `.uproject` or `Saved/` ini edit to turn MCP on; search the Python stub with `AgentKit/tools/uak pystub PATTERN`. More: `AgentKit/rules/ue-editor-link.md`, \"Next to Epic's own skills\".",
            "  - `.claude/settings.json` denies reads of build products and edits to binary assets. Keep it that way.",
            "  - Hooks in `.claude/settings.json` run `AgentKit/tools/uak hook` before and after Edit/Write/Bash/PowerShell/Monitor and before every MCP tool call: they deny edits to binary assets, build products, `Saved/`, engine files and AgentKit's generated files, ask before VCS submit/push/revert and before a change to the MCP servers (`.mcp.json`, Epic's MCP proxy, `claude mcp add`), and log touched files (`AgentKit/tools/uak touched`). Read-only roles (code reviewer, Kit Doctor) are also denied edits, the tools of the editor's MCP server under any name (`unreal-mcp`, `unreal-mcp-proxy` or another) and shell commands that change files. A denied call is final: do not route around it with another tool."
        ]
    ]
}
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
    # 6.0 / 10.46: Antigravity hands a custom agent the workspace's MCP servers apart from `tools`; inheritMcp false
    # stops it. Active Antigravity tool names: read_file + run_command (hooks keep shell read-only).
    ".agents/agents": [("tools", "only", ["read_file", "run_command"]), ("inheritMcp", "is", "false")],
    ".devin/agents": [("allowed-tools", "only", ["read", "grep", "glob"])],
    ".opencode/agents": [("permission", "has", ["edit: deny", "bash: deny", "task: deny"])],
    ".kilo/agents": [("permission", "has", ["edit: deny", "bash: deny", "task: deny"])],
    ".kiro/agents": [("tools", "only", ["read"]), ("excludedTools", "has", ["subagent"])],
    ".junie/agents": [("tools", "only", ["Read", "Glob", "Grep"])],
    ".factory/droids": [("tools", "is", "read-only")],
    ".augment/agents": [("disabled_tools", "has", ["edit", "write", "bash"])],
    ".qwen/agents": [("tools", "only", ["read_file", "grep_search", "glob"])],
}
NO_DELEGATION_WALLS = {
    ".claude/agents": [("disallowedTools", "has", ["Agent", "Task"])],
    ".github/agents": [("agents", "is", "[]")],
    ".opencode/agents": [("permission", "has", ["task: deny"])],
    ".kilo/agents": [("permission", "has", ["task: deny"])],
    ".kiro/agents": [("excludedTools", "has", ["subagent"])],
    # 6.0 / 10.46: Antigravity's `tools` line is an allowlist of active tools; nothing that starts or steers another
    # agent (invoke_subagent, define_subagent, manage_subagents) is listed.
    ".agents/agents": [("tools", "only", ["read_file", "write_file", "edit_file", "run_command", "manage_task"])],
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
    sys.path.insert(0, os.path.join(SRC, "src"))
    try:
        from agentkit import adapters as _adapters
        reg_dirs = sorted(set((a.get("agents") or {}).get("dir") for a in _adapters.load_registry().values()
                              if (a.get("agents") or {}).get("dir")))
    finally:
        sys.path.remove(os.path.join(SRC, "src"))
    uncovered = [d for d in reg_dirs if d not in READONLY_WALLS and d not in PROMPT_ONLY_AGENT_DIRS]
    check("4 walls: every adapter with an agents.dir is checked in READONLY_WALLS or PROMPT_ONLY_AGENT_DIRS",
          not uncovered, uncovered)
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
          "PreToolUse" in (local.get("hooks") or {}) and "Edit(/.claude/settings.local.json)" in deny and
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
