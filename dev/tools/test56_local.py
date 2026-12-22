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
PREV_CHANGED_FOR = "10.48"
PREV_CHANGED = {
    ".agents/agents/uak-blueprint-engineer.md": [
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  model: inherit",
            "  subagent: true",
            "  mainAgent: false",
            "+ inheritMcp: true",
            "  tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  model: inherit",
            "  subagent: true",
            "  mainAgent: false",
            "+ inheritMcp: true",
            "  tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".agents/agents/uak-build-tools-engineer.md": [
        [
            "  subagent: true",
            "  mainAgent: false",
            "+ inheritMcp: true",
            "  tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---"
        ]
    ],
    ".agents/agents/uak-code-reviewer.md": [
        [
            "  subagent: true",
            "  mainAgent: false",
            "+ inheritMcp: false",
            "  tools: [read_file, run_command]",
            "- inheritMcp: false",
            "  ---",
            "  "
        ]
    ],
    ".agents/agents/uak-gameplay-engineer.md": [
        [
            "  subagent: true",
            "  mainAgent: false",
            "+ inheritMcp: true",
            "  tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---"
        ]
    ],
    ".agents/agents/uak-housekeeper.md": [
        [
            "  subagent: true",
            "  mainAgent: false",
            "+ inheritMcp: false",
            "  tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---"
        ]
    ],
    ".agents/agents/uak-kit-doctor.md": [
        [
            "  subagent: true",
            "  mainAgent: false",
            "+ inheritMcp: false",
            "  tools: [read_file, run_command]",
            "- inheritMcp: false",
            "  ---",
            "  "
        ]
    ],
    ".agents/agents/uak-network-engineer.md": [
        [
            "  subagent: true",
            "  mainAgent: false",
            "+ inheritMcp: true",
            "  tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---"
        ]
    ],
    ".agents/agents/uak-qa-engineer.md": [
        [
            "  subagent: true",
            "  mainAgent: false",
            "+ inheritMcp: true",
            "  tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---"
        ]
    ],
    ".agents/agents/uak-systems-engineer.md": [
        [
            "  subagent: true",
            "  mainAgent: false",
            "+ inheritMcp: true",
            "  tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---"
        ]
    ],
    ".agents/agents/uak-ui-engineer.md": [
        [
            "  subagent: true",
            "  mainAgent: false",
            "+ inheritMcp: true",
            "  tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---"
        ]
    ],
    ".augment/agents/uak-blueprint-engineer.md": [
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".claude/agents/uak-blueprint-engineer.md": [
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  skills: [uak-editor, uak-asset-audit, uak-test, uak-logs, uak-graph-explain, uak-graph-text, uak-impact]",
            "  disallowedTools: Agent, Task"
        ],
        [
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".codex/agents/uak-blueprint-engineer.toml": [
        [
            "  name = \"uak-blueprint-engineer\"",
            "- description = \"Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.\"",
            "+ description = \"Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.\"",
            "  developer_instructions = '''",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  name = \"uak-blueprint-engineer\"",
            "- description = \"Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.\"",
            "+ description = \"Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.\"",
            "  developer_instructions = '''",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".cursor/agents/uak-blueprint-engineer.md": [
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  model: inherit",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  model: inherit",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".devin/agents/uak-blueprint-engineer.md": [
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".factory/droids/uak-blueprint-engineer.md": [
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  model: inherit",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  model: inherit",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".gemini/agents/uak-blueprint-engineer.md": [
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  timeout_mins: 120",
            "  max_turns: 100"
        ],
        [
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".github/agents/uak-blueprint-engineer.agent.md": [
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  agents: []",
            "  include-custom-instructions: true"
        ],
        [
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".github/agents/uak-director.agent.md": [
        [
            "  - When the kit itself misbehaves (a rule was ignored, a specialist is missing or edits what it should not, the editor link, hooks or version control fail), brief `kit-doctor` for a read-only diagnosis instead of guessing.",
            "  - When the human asks to clean up or tidy the notes, memory or scratch files, follow the `uak-cleanup` skill: you ask the human what and how, `housekeeper` cleans.",
            "+ - When delegating Blueprint inspection or auditing (instead of reading a quick answer yourself), brief `blueprint-engineer` rather than defining a new ad-hoc inspector subagent.",
            "  ",
            "  ## Spawning extra (ad-hoc) agents"
        ],
        [
            "  | Specialist | Delegate when | Mode |",
            "  |---|---|---|",
            "- | `blueprint-engineer` | Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary. | edits |",
            "+ | `blueprint-engineer` | Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary. | edits |",
            "  | `build-tools-engineer` | Use for build and pipeline work: UBT/UAT failures, packaging and cooking, CI scripts, commandlets, editor utility widgets/blueprints and Python editor scripting or automation. | edits |",
            "  | `code-reviewer` | Use for an independent read-only review of a change set before the final gate: Epic coding standard, GC safety, Blueprint hygiene, threading, replication safety, performance smells and engine-version correctness. | read-only |"
        ]
    ],
    ".junie/agents/uak-blueprint-engineer.md": [
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".kilo/agents/uak-blueprint-engineer.md": [
        [
            "  ---",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  mode: subagent",
            "  permission: {task: deny}"
        ],
        [
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".kilo/agents/uak-director.md": [
        [
            "  - When the kit itself misbehaves (a rule was ignored, a specialist is missing or edits what it should not, the editor link, hooks or version control fail), brief `kit-doctor` for a read-only diagnosis instead of guessing.",
            "  - When the human asks to clean up or tidy the notes, memory or scratch files, follow the `uak-cleanup` skill: you ask the human what and how, `housekeeper` cleans.",
            "+ - When delegating Blueprint inspection or auditing (instead of reading a quick answer yourself), brief `blueprint-engineer` rather than defining a new ad-hoc inspector subagent.",
            "  ",
            "  ## Spawning extra (ad-hoc) agents"
        ],
        [
            "  | Specialist | Delegate when | Mode |",
            "  |---|---|---|",
            "- | `blueprint-engineer` | Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary. | edits |",
            "+ | `blueprint-engineer` | Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary. | edits |",
            "  | `build-tools-engineer` | Use for build and pipeline work: UBT/UAT failures, packaging and cooking, CI scripts, commandlets, editor utility widgets/blueprints and Python editor scripting or automation. | edits |",
            "  | `code-reviewer` | Use for an independent read-only review of a change set before the final gate: Epic coding standard, GC safety, Blueprint hygiene, threading, replication safety, performance smells and engine-version correctness. | read-only |"
        ]
    ],
    ".kiro/agents/uak-blueprint-engineer.md": [
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  tools: [\"*\"]",
            "  excludedTools: [subagent]"
        ],
        [
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".opencode/agents/uak-blueprint-engineer.md": [
        [
            "  ---",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  mode: subagent",
            "  permission: {task: deny}"
        ],
        [
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    ".opencode/agents/uak-director.md": [
        [
            "  - When the kit itself misbehaves (a rule was ignored, a specialist is missing or edits what it should not, the editor link, hooks or version control fail), brief `kit-doctor` for a read-only diagnosis instead of guessing.",
            "  - When the human asks to clean up or tidy the notes, memory or scratch files, follow the `uak-cleanup` skill: you ask the human what and how, `housekeeper` cleans.",
            "+ - When delegating Blueprint inspection or auditing (instead of reading a quick answer yourself), brief `blueprint-engineer` rather than defining a new ad-hoc inspector subagent.",
            "  ",
            "  ## Spawning extra (ad-hoc) agents"
        ],
        [
            "  | Specialist | Delegate when | Mode |",
            "  |---|---|---|",
            "- | `blueprint-engineer` | Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary. | edits |",
            "+ | `blueprint-engineer` | Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary. | edits |",
            "  | `build-tools-engineer` | Use for build and pipeline work: UBT/UAT failures, packaging and cooking, CI scripts, commandlets, editor utility widgets/blueprints and Python editor scripting or automation. | edits |",
            "  | `code-reviewer` | Use for an independent read-only review of a change set before the final gate: Epic coding standard, GC safety, Blueprint hygiene, threading, replication safety, performance smells and engine-version correctness. | read-only |"
        ]
    ],
    ".qwen/agents/uak-blueprint-engineer.md": [
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  ---",
            "  name: uak-blueprint-engineer",
            "- description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ description: Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  ---",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    "AGENTS.md": [
        [
            "  **Delegation is flexible:** the Director may do small single-domain work itself (first read that area's `AgentKit/custom/notes/<role>.md`) and must say so in its report; multi-area work goes to specialists.",
            "  Specialists are subagents named `uak-<role>`. If your tool cannot run subagents, adopt a specialist from its playbook, `AgentKit/roles/<role>.md`, then return to the Director role.",
            "- - `uak-blueprint-engineer`: Use to create or change Blueprint assets through the live editor link, and to design the Blueprint/C++ boundary",
            "+ - `uak-blueprint-engineer`: Use to inspect, audit, create or edit Blueprint assets via the live editor link and design the BP/C++ boundary",
            "  - `uak-build-tools-engineer`: Use for build and pipeline work",
            "  - `uak-code-reviewer`: Use for an independent read-only review of a change set before the final gate"
        ]
    ],
    "AgentKit/roles/blueprint-engineer.md": [
        [
            "  # Blueprint Engineer (`uak-blueprint-engineer`)",
            "  ",
            "- > Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ > Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.7 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  2. Editor not running: launch it with `AgentKit/tools/uak editor` (respect agent-safety) and retry. Never fall back to editing files.",
            "  3. Inspect before changing:",
            "-    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`;",
            "-    read the parent C++ class if there is one.",
            "+    `ue_find_assets` (`class_name=\"Blueprint\"`, `name_contains`) and `ue_asset_info`, plus `ue_graph_list` / `ue_graph_nodes` / `ue_graph_export` for graph logic;",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through editor Python inside a transaction (`with unreal.ScopedEditorTransaction(\"AgentKit: <what>\"):`), for example:",
            "     - `bp = unreal.EditorAssetLibrary.load_asset(path)`"
        ],
        [
            "  ",
            "  ## Hand back to the Director",
            "+ - For read-only inspect/audit briefs: assets inspected (full `/Game/...` path) and findings (confirm no assets were modified).",
            "  - Assets changed (full `/Game/...` path + what changed: defaults, components, variables, functions), and C++ files if any.",
            "  - How verified: compile result, saved status, tests run and results."
        ],
        [
            "  # Blueprint Engineer (`uak-blueprint-engineer`)",
            "  ",
            "- > Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "+ > Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary.",
            "  ",
            "  ## Mission",
            "- Author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "+ Inspect, audit, author and maintain MyGame's Blueprints on UE 5.8 exclusively through the editor link (`unreal-mcp`), and keep the Blueprint/C++ boundary clean: C++ for systems and heavy logic, Blueprints for content wiring, tuning and presentation.",
            "  ",
            "  You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back."
        ],
        [
            "  3. Inspect before changing:",
            "     `AssetTools` `find_assets` (`name`, `asset_type`), `ObjectTools` `get_properties`, `BlueprintTools` `list_variables` / `list_functions`;",
            "-    read the parent C++ class if there is one.",
            "+    read the parent C++ class if there is one. For a read-only inspect or audit brief, stop after Step 3 and report your findings; do not edit, compile or save any asset.",
            "  4. Change through EditorToolset's tools (`describe_toolset` gives exact names and arguments), for example:",
            "     - class defaults: `ObjectTools` `set_properties` on the Blueprint (`values` as JSON, e.g. `{\"MaxHealth\": 150.0}`), then `get_properties` to confirm;"
        ]
    ],
    "AgentKit/roles/director.md": [
        [
            "  - When the kit itself misbehaves (a rule was ignored, a specialist is missing or edits what it should not, the editor link, hooks or version control fail), brief `kit-doctor` for a read-only diagnosis instead of guessing.",
            "  - When the human asks to clean up or tidy the notes, memory or scratch files, follow the `uak-cleanup` skill: you ask the human what and how, `housekeeper` cleans.",
            "+ - When delegating Blueprint inspection or auditing (instead of reading a quick answer yourself), brief `blueprint-engineer` rather than defining a new ad-hoc inspector subagent.",
            "  ",
            "  ## Spawning extra (ad-hoc) agents"
        ],
        [
            "  | Specialist | Delegate when | Mode |",
            "  |---|---|---|",
            "- | `blueprint-engineer` | Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary. | edits |",
            "+ | `blueprint-engineer` | Use to inspect, audit, create or edit Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) via the live editor link and design the BP/C++ boundary. | edits |",
            "  | `build-tools-engineer` | Use for build and pipeline work: UBT/UAT failures, packaging and cooking, CI scripts, commandlets, editor utility widgets/blueprints and Python editor scripting or automation. | edits |",
            "  | `code-reviewer` | Use for an independent read-only review of a change set before the final gate: Epic coding standard, GC safety, Blueprint hygiene, threading, replication safety, performance smells and engine-version correctness. | read-only |"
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
    ".opencode/agents": [("permission", "has", ["edit: deny", "task: deny"])],
    ".kilo/agents": [("permission", "has", ["edit: deny", "task: deny"])],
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
