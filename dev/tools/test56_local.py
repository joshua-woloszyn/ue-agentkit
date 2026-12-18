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
PREV_CHANGED_FOR = "10.46"
PREV_CHANGED = {
    ".agents/agents/uak-blueprint-engineer.md": [
        [
            "  description: Use to create or change Blueprint assets (classes, defaults, components, variables, data-only BPs, widgets wiring) through the live editor link, and to design the Blueprint/C++ boundary.",
            "  model: inherit",
            "- tools: [view_file, grep_search, find_by_name, list_dir, write_to_file, replace_file_content, multi_replace_file_content, run_command, manage_task]",
            "+ subagent: true",
            "+ mainAgent: false",
            "+ tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---",
            "  "
        ]
    ],
    ".agents/agents/uak-build-tools-engineer.md": [
        [
            "  description: \"Use for build and pipeline work: UBT/UAT failures, packaging and cooking, CI scripts, commandlets, editor utility widgets/blueprints and Python editor scripting or automation.\"",
            "  model: inherit",
            "- tools: [view_file, grep_search, find_by_name, list_dir, write_to_file, replace_file_content, multi_replace_file_content, run_command, manage_task]",
            "+ subagent: true",
            "+ mainAgent: false",
            "+ tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---",
            "  "
        ]
    ],
    ".agents/agents/uak-code-reviewer.md": [
        [
            "  description: \"Use for an independent read-only review of a change set before the final gate: Epic coding standard, GC safety, Blueprint hygiene, threading, replication safety, performance smells and engine-version correctness.\"",
            "  model: inherit",
            "- tools: [view_file, grep_search]",
            "+ subagent: true",
            "+ mainAgent: false",
            "+ tools: [read_file, run_command]",
            "  inheritMcp: false",
            "  ---"
        ]
    ],
    ".agents/agents/uak-gameplay-engineer.md": [
        [
            "  description: \"Use for gameplay features and gameplay bugs: game mode/state, player controller/state, pawns and characters, actor components, interactions, damage, timers, subsystems, gameplay data assets and the C++ API designers call.\"",
            "  model: inherit",
            "- tools: [view_file, grep_search, find_by_name, list_dir, write_to_file, replace_file_content, multi_replace_file_content, run_command, manage_task]",
            "+ subagent: true",
            "+ mainAgent: false",
            "+ tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---",
            "  "
        ]
    ],
    ".agents/agents/uak-housekeeper.md": [
        [
            "  description: \"Use when the human asks to clean up notes, memory or scratch files: merges repeated project notes, removes out-of-date lines, shortens agent memory, deletes old scratch files and setup's .agentkit-new copies, only what the human chose. Never touches the game's files.\"",
            "  model: inherit",
            "- tools: [view_file, grep_search, find_by_name, list_dir, write_to_file, replace_file_content, multi_replace_file_content, run_command, manage_task]",
            "+ subagent: true",
            "+ mainAgent: false",
            "+ tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---",
            "  "
        ],
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".agents/agents/uak-kit-doctor.md": [
        [
            "  description: \"Use when agents misbehave or the setup looks broken: a rule seems ignored, a specialist is missing or edits what it should not, the editor link, hooks or version control fail, generated files drifted. Read-only: diagnoses the AgentKit setup from inside the session and reports exact fixes.\"",
            "  model: inherit",
            "- tools: [view_file, grep_search]",
            "+ subagent: true",
            "+ mainAgent: false",
            "+ tools: [read_file, run_command]",
            "  inheritMcp: false",
            "  ---"
        ],
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".agents/agents/uak-network-engineer.md": [
        [
            "  description: \"Use for multiplayer: replication, RPCs, ownership/authority bugs, client prediction, Iris/push model/ReplicationGraph, sessions and online services (EOS/Steam), dedicated server builds and multi-client testing.\"",
            "  model: inherit",
            "- tools: [view_file, grep_search, find_by_name, list_dir, write_to_file, replace_file_content, multi_replace_file_content, run_command, manage_task]",
            "+ subagent: true",
            "+ mainAgent: false",
            "+ tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---",
            "  "
        ]
    ],
    ".agents/agents/uak-qa-engineer.md": [
        [
            "  description: \"Use to reproduce bugs, write repro steps, triage logs and crashes, and write or run automated tests: automation/spec tests, CQTest, functional tests and Gauntlet.\"",
            "  model: inherit",
            "- tools: [view_file, grep_search, find_by_name, list_dir, write_to_file, replace_file_content, multi_replace_file_content, run_command, manage_task]",
            "+ subagent: true",
            "+ mainAgent: false",
            "+ tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---",
            "  "
        ]
    ],
    ".agents/agents/uak-systems-engineer.md": [
        [
            "  description: \"Use for engine-level C++: modules, plugins, Build.cs/Target.cs, core architecture, async loading, memory and GC safety, threading, and performance profiling with Unreal Insights.\"",
            "  model: inherit",
            "- tools: [view_file, grep_search, find_by_name, list_dir, write_to_file, replace_file_content, multi_replace_file_content, run_command, manage_task]",
            "+ subagent: true",
            "+ mainAgent: false",
            "+ tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---",
            "  "
        ]
    ],
    ".agents/agents/uak-ui-engineer.md": [
        [
            "  description: \"Use for user interface work: UMG widgets, HUD, menus, CommonUI layers and buttons, MVVM viewmodels, focus and gamepad navigation, input routing between game and UI, and Enhanced Input mappings and rebinding.\"",
            "  model: inherit",
            "- tools: [view_file, grep_search, find_by_name, list_dir, write_to_file, replace_file_content, multi_replace_file_content, run_command, manage_task]",
            "+ subagent: true",
            "+ mainAgent: false",
            "+ tools: [read_file, write_file, edit_file, run_command, manage_task]",
            "  ---",
            "  "
        ]
    ],
    ".agents/skills/report/SKILL.md": [
        [
            "  ## 2. Gather the facts first",
            "  Before writing, check the workspace yourself; a specialist's hand-back alone is not enough.",
            "- - `AgentKit/tools/uak report --facts`: the task (its name and start), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "+ - `AgentKit/tools/uak report --facts`: the task (its name and start), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Google Antigravity and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "    Never clear the hooks' log to start a task: `AgentKit/tools/uak touched --clear` deletes it, and the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code ask the human first.",
            "    Hooks are set up only in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code here: what was done in another agent (the other 12 agents set up here) is not"
        ],
        [
            "  ## 2. Gather the facts first",
            "  Before writing, check the workspace yourself; a specialist's hand-back alone is not enough.",
            "- - `AgentKit/tools/uak report --facts`: the task (its name and start, its task changelist), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "+ - `AgentKit/tools/uak report --facts`: the task (its name and start, its task changelist), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Google Antigravity and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "    Never clear the hooks' log to start a task: `AgentKit/tools/uak touched --clear` deletes it, and the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code ask the human first.",
            "    Hooks are set up only in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code here: what was done in another agent (the other 12 agents set up here) is not"
        ]
    ],
    ".augment/agents/uak-housekeeper.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".augment/agents/uak-kit-doctor.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".claude/agents/uak-housekeeper.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".claude/agents/uak-kit-doctor.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".claude/settings.json": [
        [
            "              \"timeout\": 10,",
            "              \"async\": true",
            "+           }",
            "+         ]",
            "+       },",
            "+       {",
            "+         \"matcher\": \"Agent|Task|SendMessage\",",
            "+         \"hooks\": [",
            "+           {",
            "+             \"type\": \"command\",",
            "+             \"command\": \"sh \\\"${CLAUDE_PROJECT_DIR}/AgentKit/tools/uak\\\" hook pre-tool --agent claude\",",
            "+             \"timeout\": 20",
            "            }",
            "          ]"
        ]
    ],
    ".claude/skills/report/SKILL.md": [
        [
            "  ## 2. Gather the facts first",
            "  Before writing, check the workspace yourself; a specialist's hand-back alone is not enough.",
            "- - `AgentKit/tools/uak report --facts`: the task (its name and start), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "+ - `AgentKit/tools/uak report --facts`: the task (its name and start), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Google Antigravity and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "    Never clear the hooks' log to start a task: `AgentKit/tools/uak touched --clear` deletes it, and the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code ask the human first.",
            "    Hooks are set up only in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code here: what was done in another agent (the other 12 agents set up here) is not"
        ],
        [
            "  ## 2. Gather the facts first",
            "  Before writing, check the workspace yourself; a specialist's hand-back alone is not enough.",
            "- - `AgentKit/tools/uak report --facts`: the task (its name and start, its task changelist), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "+ - `AgentKit/tools/uak report --facts`: the task (its name and start, its task changelist), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Google Antigravity and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "    Never clear the hooks' log to start a task: `AgentKit/tools/uak touched --clear` deletes it, and the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code ask the human first.",
            "    Hooks are set up only in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code here: what was done in another agent (the other 12 agents set up here) is not"
        ]
    ],
    ".cline/skills/report/SKILL.md": [
        [
            "  ## 2. Gather the facts first",
            "  Before writing, check the workspace yourself; a specialist's hand-back alone is not enough.",
            "- - `AgentKit/tools/uak report --facts`: the task (its name and start), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "+ - `AgentKit/tools/uak report --facts`: the task (its name and start), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Google Antigravity and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "    Never clear the hooks' log to start a task: `AgentKit/tools/uak touched --clear` deletes it, and the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code ask the human first.",
            "    Hooks are set up only in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code here: what was done in another agent (the other 12 agents set up here) is not"
        ],
        [
            "  ## 2. Gather the facts first",
            "  Before writing, check the workspace yourself; a specialist's hand-back alone is not enough.",
            "- - `AgentKit/tools/uak report --facts`: the task (its name and start, its task changelist), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "+ - `AgentKit/tools/uak report --facts`: the task (its name and start, its task changelist), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Google Antigravity and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "    Never clear the hooks' log to start a task: `AgentKit/tools/uak touched --clear` deletes it, and the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code ask the human first.",
            "    Hooks are set up only in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code here: what was done in another agent (the other 12 agents set up here) is not"
        ]
    ],
    ".codex/agents/uak-housekeeper.toml": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".codex/agents/uak-kit-doctor.toml": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".cursor/agents/uak-housekeeper.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".cursor/agents/uak-kit-doctor.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".devin/agents/uak-housekeeper.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".devin/agents/uak-kit-doctor.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".factory/droids/uak-housekeeper.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".factory/droids/uak-kit-doctor.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".gemini/agents/uak-housekeeper.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".gemini/agents/uak-kit-doctor.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".github/agents/uak-director.agent.md": [
        [
            "  - When the kit itself misbehaves (a rule was ignored, a specialist is missing or edits what it should not, the editor link, hooks or version control fail), brief `kit-doctor` for a read-only diagnosis instead of guessing.",
            "  - When the human asks to clean up or tidy the notes, memory or scratch files, follow the `uak-cleanup` skill: you ask the human what and how, `housekeeper` cleans.",
            "+ ",
            "+ ## Spawning extra (ad-hoc) agents",
            "+ Separate from delegation, this project's `spawn_agents` setting is `ask` (change in setup `--spawn-agents` or the app's Project rules page):",
            "+ - **At user's request:** use the installed AgentKit specialists for normal work. Only create or spawn extra ad-hoc agents (such as parallel adversarial reviewers or focused audits) when the human asks for them (hooks will ask to confirm).",
            "+ - Every ad-hoc or created agent follows the same project safety rules (`never-touch`, `ask-first`, binary assets, VCS, kit files). Never name a custom agent `uak-*`, and keep reviewers/auditors read-only (`enable_write_tools: false`).",
            "+ - When spawning ad-hoc or parallel subagents (for example multiple adversarial reviewers), give each one a clear 1–3 word `Role` / `description` (such as `\"Adversarial Review\"`, `\"Netcode Review\"`, `\"Anim Audit\"`) so the overlay shows a clean, scannable badge name.",
            "  ",
            "  ## Before you brief: what else the plan touches"
        ]
    ],
    ".github/agents/uak-housekeeper.agent.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".github/agents/uak-kit-doctor.agent.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".junie/agents/uak-housekeeper.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".junie/agents/uak-kit-doctor.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".kilo/agents/uak-director.md": [
        [
            "  - When the kit itself misbehaves (a rule was ignored, a specialist is missing or edits what it should not, the editor link, hooks or version control fail), brief `kit-doctor` for a read-only diagnosis instead of guessing.",
            "  - When the human asks to clean up or tidy the notes, memory or scratch files, follow the `uak-cleanup` skill: you ask the human what and how, `housekeeper` cleans.",
            "+ ",
            "+ ## Spawning extra (ad-hoc) agents",
            "+ Separate from delegation, this project's `spawn_agents` setting is `ask` (change in setup `--spawn-agents` or the app's Project rules page):",
            "+ - **At user's request:** use the installed AgentKit specialists for normal work. Only create or spawn extra ad-hoc agents (such as parallel adversarial reviewers or focused audits) when the human asks for them (hooks will ask to confirm).",
            "+ - Every ad-hoc or created agent follows the same project safety rules (`never-touch`, `ask-first`, binary assets, VCS, kit files). Never name a custom agent `uak-*`, and keep reviewers/auditors read-only (`enable_write_tools: false`).",
            "+ - When spawning ad-hoc or parallel subagents (for example multiple adversarial reviewers), give each one a clear 1–3 word `Role` / `description` (such as `\"Adversarial Review\"`, `\"Netcode Review\"`, `\"Anim Audit\"`) so the overlay shows a clean, scannable badge name.",
            "  ",
            "  ## Before you brief: what else the plan touches"
        ]
    ],
    ".kilo/agents/uak-housekeeper.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".kilo/agents/uak-kit-doctor.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".kiro/agents/uak-housekeeper.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".kiro/agents/uak-kit-doctor.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".kiro/skills/report/SKILL.md": [
        [
            "  ## 2. Gather the facts first",
            "  Before writing, check the workspace yourself; a specialist's hand-back alone is not enough.",
            "- - `AgentKit/tools/uak report --facts`: the task (its name and start), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "+ - `AgentKit/tools/uak report --facts`: the task (its name and start), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Google Antigravity and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "    Never clear the hooks' log to start a task: `AgentKit/tools/uak touched --clear` deletes it, and the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code ask the human first.",
            "    Hooks are set up only in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code here: what was done in another agent (the other 12 agents set up here) is not"
        ],
        [
            "  ## 2. Gather the facts first",
            "  Before writing, check the workspace yourself; a specialist's hand-back alone is not enough.",
            "- - `AgentKit/tools/uak report --facts`: the task (its name and start, its task changelist), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "+ - `AgentKit/tools/uak report --facts`: the task (its name and start, its task changelist), the time since it started, how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Google Antigravity and Qwen Code see a specialist start, so only the runs there are counted), and the files the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code logged in this task (every file edit and version-control command, grouped by file, with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code); for the other agents the log says what changed, not who, when and what). The header takes the time and the runs from it.",
            "    Never clear the hooks' log to start a task: `AgentKit/tools/uak touched --clear` deletes it, and the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code ask the human first.",
            "    Hooks are set up only in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code here: what was done in another agent (the other 12 agents set up here) is not"
        ]
    ],
    ".opencode/agents/uak-director.md": [
        [
            "  - When the kit itself misbehaves (a rule was ignored, a specialist is missing or edits what it should not, the editor link, hooks or version control fail), brief `kit-doctor` for a read-only diagnosis instead of guessing.",
            "  - When the human asks to clean up or tidy the notes, memory or scratch files, follow the `uak-cleanup` skill: you ask the human what and how, `housekeeper` cleans.",
            "+ ",
            "+ ## Spawning extra (ad-hoc) agents",
            "+ Separate from delegation, this project's `spawn_agents` setting is `ask` (change in setup `--spawn-agents` or the app's Project rules page):",
            "+ - **At user's request:** use the installed AgentKit specialists for normal work. Only create or spawn extra ad-hoc agents (such as parallel adversarial reviewers or focused audits) when the human asks for them (hooks will ask to confirm).",
            "+ - Every ad-hoc or created agent follows the same project safety rules (`never-touch`, `ask-first`, binary assets, VCS, kit files). Never name a custom agent `uak-*`, and keep reviewers/auditors read-only (`enable_write_tools: false`).",
            "+ - When spawning ad-hoc or parallel subagents (for example multiple adversarial reviewers), give each one a clear 1–3 word `Role` / `description` (such as `\"Adversarial Review\"`, `\"Netcode Review\"`, `\"Anim Audit\"`) so the overlay shows a clean, scannable badge name.",
            "  ",
            "  ## Before you brief: what else the plan touches"
        ]
    ],
    ".opencode/agents/uak-housekeeper.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".opencode/agents/uak-kit-doctor.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    ".qwen/agents/uak-housekeeper.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    ".qwen/agents/uak-kit-doctor.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    "AgentKit/README.md": [
        [
            "  Re-runs follow the project: a setting you left at what setup detected (code language, editor link) follows a change in the project, new feature areas are added, and anything you chose yourself is kept. An editor link you allowed setup to configure is kept too; when detection prefers another one (for example native MCP after an engine upgrade), Regenerate offers the switch and asks for consent first. Setup lists each such change.",
            "  ",
            "- For non-interactive use: `agentkit --yes`, `--add-agent cursor`, `--remove-agent codex`, `--delegation strict`, `--no-hooks`, `--bridge-activation uplugin`, `--vcs-files local|shared`, `--offline`, `--dry-run`, `--diff`, `--doctor`, `--uninstall`.",
            "+ For non-interactive use: `agentkit --yes`, `--add-agent cursor`, `--remove-agent codex`, `--delegation strict`, `--spawn-agents ask|never|always`, `--no-hooks`, `--bridge-activation uplugin`, `--vcs-files local|shared`, `--offline`, `--dry-run`, `--diff`, `--doctor`, `--uninstall`.",
            "  ",
            "  ## Settings that shape how agents behave",
            "  - **Delegation** (`delegation` in `project.json`): `strict` (what a new setup starts with) means the Director never changes project files and every change goes to a specialist named in the plan (the routing table is in `roles/director.md`); `flexible` lets the Director do small single-domain work itself. Change it with `agentkit --delegation flexible` or `--delegation strict`.",
            "- - **Hooks** (`hooks`): this kit has tool hooks for nine agents (Claude Code, Codex, Cursor, Gemini CLI, GitHub Copilot, Antigravity, Qwen Code, Factory Droid, Goose); every other agent has none. In this project, with hooks: Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code; without: the other 12 agents set up here (nothing blocks a wrong call there, and the rule text is the only wall). For those nine, setup installs entries that run `tools/uak hook`. They deny edits to binary assets, build products, `Saved/`, engine files and AgentKit's generated files; ask the human before VCS submit/push/revert, recursive deletes and bulk deletes (`find -delete`, `xargs rm`, a pipe into `Remove-Item`); and record every file edit and VCS command in `.local/touched.jsonl`, which `tools/uak touched` prints and the report uses as ground truth (`tools/uak report --facts`). When a turn or session ends (and before Claude Code, Codex, Qwen Code, Factory Droid or Copilot compacts a conversation) they rewrite the handoff note `.local/handoff.md`; after Claude Code compacts a session, the session-start hook gives the agent `tools/digest.md` and the task's state again. A denied call never widens what an agent may do: hooks only narrow it. Claude Code, Copilot, Codex and Qwen Code tell the hook which agent made a call (Cursor, Gemini CLI, Antigravity, Factory Droid and Goose do not), so there the log says who edited what and strict delegation is enforced at the tool level; on Claude Code a read-only role (code reviewer, Kit Doctor) is also denied edits, the tools of the editor's MCP server whatever that server is called (`unreal-mcp`, Epic's proxy `unreal-mcp-proxy`, another name; AgentKitBridge's read-only tools stay open) and shell commands that change files (Bash, PowerShell and Monitor; the check reads the command text, so it is a seatbelt, not a lock; it needs Claude Code 2.1.69 or newer), and a change to the agents' MCP servers (`.mcp.json` and the like, Epic's proxy installer, `claude mcp add`) needs your yes. Hosts without a real \"ask\" decision (Cursor, Gemini CLI, Codex, Goose) get a deny that tells the agent to get your yes in chat and then re-run the command with `UAK_HUMAN_OK=1 ` in front, which the log records. Gemini CLI points out new hook lines once, then runs them; Codex and Qwen Code run them after you approve them; Antigravity loads them only in a folder you trust. A hook line that fails does not block in Antigravity or Goose, and on Windows most likely not in Gemini CLI: the agent goes on without hooks. On Windows, Gemini CLI runs hooks in PowerShell, Antigravity through cmd.exe, and Factory Droid/Goose need `sh` (Git for Windows): with local files (or no version control) setup writes native lines for Claude, Gemini, Antigravity and Qwen, while a shared `sh` line does not run in PowerShell/cmd.exe (setup and `tools/uak doctor` warn). The policy lives in `tools/uak_main.py` (`HookPolicy`, run via `tools/uak.py`); other hosts can be added through a custom adapter's `hooks` key. Claude Code, Gemini CLI, Qwen Code, Factory Droid and Goose read their hook settings only in the folder they are started in (and Codex does on Windows), so their hooks and deny rules load only when the agent starts in the folder agents are opened in: a session started elsewhere has no hooks, and its start lacks the line `UE AgentKit ... hooks are active` (`tools/uak doctor`, line `hooks folder`). That line is the proof for every agent with hooks but Goose, which cannot show it: `tools/uak doctor` (line `hooks seen`) shows when each agent's hooks last announced a session start on this computer.",
            "+ - **Spawning extra agents** (`spawn_agents` in `project.json`): separate from delegation, controls whether the Director may create or spawn extra ad-hoc agents beyond the installed specialists (`never`: not allowed, `ask`: at user's request [default], `always`: allowed freely). Every created agent still follows the same project safety rules and read-only walls. Change it with `agentkit --spawn-agents never|ask|always` or in the UE AgentKit desktop app (**More > Project rules**).",
            "+ - **Hooks** (`hooks`): this kit has tool hooks for nine agents (Claude Code, Codex, Cursor, Gemini CLI, GitHub Copilot, Antigravity, Qwen Code, Factory Droid, Goose); every other agent has none. In this project, with hooks: Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code; without: the other 12 agents set up here (nothing blocks a wrong call there, and the rule text is the only wall). For those nine, setup installs entries that run `tools/uak hook`. They deny edits to binary assets, build products, `Saved/`, engine files and AgentKit's generated files; ask the human before VCS submit/push/revert, recursive deletes and bulk deletes (`find -delete`, `xargs rm`, a pipe into `Remove-Item`); and record every file edit and VCS command in `.local/touched.jsonl`, which `tools/uak touched` prints and the report uses as ground truth (`tools/uak report --facts`). When a turn or session ends (and before Claude Code, Codex, Qwen Code, Factory Droid or Copilot compacts a conversation) they rewrite the handoff note `.local/handoff.md`; after Claude Code compacts a session, the session-start hook gives the agent `tools/digest.md` and the task's state again. A denied call never widens what an agent may do: hooks only narrow it. Claude Code, Copilot, Codex, Qwen Code and Antigravity (App 2.38+ / CLI 1.5.22+) tell the hook which agent made a call (Cursor, Gemini CLI, Factory Droid and Goose do not), so there the log says who edited what and strict delegation is enforced at the tool level; on Claude Code and Antigravity a read-only role (code reviewer, Kit Doctor) is also denied edits, the tools of the editor's MCP server whatever that server is called (`unreal-mcp`, Epic's proxy `unreal-mcp-proxy`, another name; AgentKitBridge's read-only tools stay open) and shell commands that change files (the check reads the command text, so it is a seatbelt, not a lock; on Claude Code it needs 2.1.69 or newer), and a change to the agents' MCP servers (`.mcp.json` and the like, Epic's proxy installer, `claude mcp add`, `agy mcp add`) needs your yes. Hosts without a real \"ask\" decision (Cursor, Gemini CLI, Codex, Goose) get a deny that tells the agent to get your yes in chat and then re-run the command with `UAK_HUMAN_OK=1 ` in front, which the log records. Gemini CLI points out new hook lines once, then runs them; Codex and Qwen Code run them after you approve them; Antigravity loads them only in a folder you trust. A hook line that fails does not block in Antigravity or Goose, and on Windows most likely not in Gemini CLI: the agent goes on without hooks. On Windows, Gemini CLI runs hooks in PowerShell, Antigravity through cmd.exe, and Factory Droid/Goose need `sh` (Git for Windows): with local files (or no version control) setup writes native lines for Claude, Gemini, Antigravity and Qwen, while a shared `sh` line does not run in PowerShell/cmd.exe (setup and `tools/uak doctor` warn). The policy lives in `tools/uak_main.py` (`HookPolicy`, run via `tools/uak.py`); other hosts can be added through a custom adapter's `hooks` key. Claude Code, Gemini CLI, Qwen Code, Factory Droid and Goose read their hook settings only in the folder they are started in (and Codex does on Windows), so their hooks and deny rules load only when the agent starts in the folder agents are opened in: a session started elsewhere has no hooks, and its start lacks the line `UE AgentKit ... hooks are active` (`tools/uak doctor`, line `hooks folder`). That line is the proof for every agent with hooks but Goose, which cannot show it: `tools/uak doctor` (line `hooks seen`) shows when each agent's hooks last announced a session start on this computer.",
            "  - **Project rules** (`custom/hooks/` and `custom/hooks.json`): each of the 15 built-in safety checks has its own switch file under `custom/hooks/<rule>.json`, and `custom/hooks.json` holds your extra deny/ask/allow path and command lists. Edit them in the UE AgentKit desktop app (**More > Project rules**), or edit the JSON files by hand and run `tools/uak rules --accept` (an unaccepted edit cannot loosen a rule against the accepted copy; `tools/uak rules` shows what is active). Agents cannot edit these files.",
            "  - **Autonomy** (`autonomy`): what needs the human's yes (see `rules/agent-safety.md`)."
        ],
        [
            "  Re-runs follow the project: a setting you left at what setup detected (code language, editor link) follows a change in the project, new feature areas are added, and anything you chose yourself is kept. An editor link you allowed setup to configure is kept too; when detection prefers another one (for example native MCP after an engine upgrade), Regenerate offers the switch and asks for consent first. Setup lists each such change.",
            "  ",
            "- For non-interactive use: `agentkit --yes`, `--add-agent cursor`, `--remove-agent codex`, `--delegation strict`, `--no-hooks`, `--bridge-activation uplugin`, `--vcs-files local|shared`, `--offline`, `--dry-run`, `--diff`, `--doctor`, `--uninstall`.",
            "+ For non-interactive use: `agentkit --yes`, `--add-agent cursor`, `--remove-agent codex`, `--delegation strict`, `--spawn-agents ask|never|always`, `--no-hooks`, `--bridge-activation uplugin`, `--vcs-files local|shared`, `--offline`, `--dry-run`, `--diff`, `--doctor`, `--uninstall`.",
            "  ",
            "  ## Settings that shape how agents behave",
            "  - **Delegation** (`delegation` in `project.json`): `strict` (what a new setup starts with) means the Director never changes project files and every change goes to a specialist named in the plan (the routing table is in `roles/director.md`); `flexible` lets the Director do small single-domain work itself. Change it with `agentkit --delegation flexible` or `--delegation strict`.",
            "- - **Hooks** (`hooks`): this kit has tool hooks for nine agents (Claude Code, Codex, Cursor, Gemini CLI, GitHub Copilot, Antigravity, Qwen Code, Factory Droid, Goose); every other agent has none. In this project, with hooks: Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code; without: the other 12 agents set up here (nothing blocks a wrong call there, and the rule text is the only wall). For those nine, setup installs entries that run `tools/uak hook`. They deny edits to binary assets, build products, `Saved/`, engine files and AgentKit's generated files; ask the human before VCS submit/push/revert, recursive deletes and bulk deletes (`find -delete`, `xargs rm`, a pipe into `Remove-Item`); and record every file edit and VCS command in `.local/touched.jsonl`, which `tools/uak touched` prints and the report uses as ground truth (`tools/uak report --facts`). When a turn or session ends (and before Claude Code, Codex, Qwen Code, Factory Droid or Copilot compacts a conversation) they rewrite the handoff note `.local/handoff.md`; after Claude Code compacts a session, the session-start hook gives the agent `tools/digest.md` and the task's state again. A denied call never widens what an agent may do: hooks only narrow it. Claude Code, Copilot, Codex and Qwen Code tell the hook which agent made a call (Cursor, Gemini CLI, Antigravity, Factory Droid and Goose do not), so there the log says who edited what and strict delegation is enforced at the tool level; on Claude Code a read-only role (code reviewer, Kit Doctor) is also denied edits, the tools of the editor's MCP server whatever that server is called (`unreal-mcp`, Epic's proxy `unreal-mcp-proxy`, another name) and shell commands that change files (Bash, PowerShell and Monitor; the check reads the command text, so it is a seatbelt, not a lock; it needs Claude Code 2.1.69 or newer), and a change to the agents' MCP servers (`.mcp.json` and the like, Epic's proxy installer, `claude mcp add`) needs your yes. Hosts without a real \"ask\" decision (Cursor, Gemini CLI, Codex, Goose) get a deny that tells the agent to get your yes in chat and then re-run the command with `UAK_HUMAN_OK=1 ` in front, which the log records. Gemini CLI points out new hook lines once, then runs them; Codex and Qwen Code run them after you approve them; Antigravity loads them only in a folder you trust. A hook line that fails does not block in Antigravity or Goose, and on Windows most likely not in Gemini CLI: the agent goes on without hooks. On Windows, Gemini CLI runs hooks in PowerShell, Antigravity through cmd.exe, and Factory Droid/Goose need `sh` (Git for Windows): with local files (or no version control) setup writes native lines for Claude, Gemini, Antigravity and Qwen, while a shared `sh` line does not run in PowerShell/cmd.exe (setup and `tools/uak doctor` warn). The policy lives in `tools/uak_main.py` (`HookPolicy`, run via `tools/uak.py`); other hosts can be added through a custom adapter's `hooks` key. Claude Code, Gemini CLI, Qwen Code, Factory Droid and Goose read their hook settings only in the folder they are started in (and Codex does on Windows), so their hooks and deny rules load only when the agent starts in the folder agents are opened in: a session started elsewhere has no hooks, and its start lacks the line `UE AgentKit ... hooks are active` (`tools/uak doctor`, line `hooks folder`). That line is the proof for every agent with hooks but Goose, which cannot show it: `tools/uak doctor` (line `hooks seen`) shows when each agent's hooks last announced a session start on this computer.",
            "+ - **Spawning extra agents** (`spawn_agents` in `project.json`): separate from delegation, controls whether the Director may create or spawn extra ad-hoc agents beyond the installed specialists (`never`: not allowed, `ask`: at user's request [default], `always`: allowed freely). Every created agent still follows the same project safety rules and read-only walls. Change it with `agentkit --spawn-agents never|ask|always` or in the UE AgentKit desktop app (**More > Project rules**).",
            "+ - **Hooks** (`hooks`): this kit has tool hooks for nine agents (Claude Code, Codex, Cursor, Gemini CLI, GitHub Copilot, Antigravity, Qwen Code, Factory Droid, Goose); every other agent has none. In this project, with hooks: Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code; without: the other 12 agents set up here (nothing blocks a wrong call there, and the rule text is the only wall). For those nine, setup installs entries that run `tools/uak hook`. They deny edits to binary assets, build products, `Saved/`, engine files and AgentKit's generated files; ask the human before VCS submit/push/revert, recursive deletes and bulk deletes (`find -delete`, `xargs rm`, a pipe into `Remove-Item`); and record every file edit and VCS command in `.local/touched.jsonl`, which `tools/uak touched` prints and the report uses as ground truth (`tools/uak report --facts`). When a turn or session ends (and before Claude Code, Codex, Qwen Code, Factory Droid or Copilot compacts a conversation) they rewrite the handoff note `.local/handoff.md`; after Claude Code compacts a session, the session-start hook gives the agent `tools/digest.md` and the task's state again. A denied call never widens what an agent may do: hooks only narrow it. Claude Code, Copilot, Codex, Qwen Code and Antigravity (App 2.38+ / CLI 1.5.22+) tell the hook which agent made a call (Cursor, Gemini CLI, Factory Droid and Goose do not), so there the log says who edited what and strict delegation is enforced at the tool level; on Claude Code and Antigravity a read-only role (code reviewer, Kit Doctor) is also denied edits, the tools of the editor's MCP server whatever that server is called (`unreal-mcp`, Epic's proxy `unreal-mcp-proxy`, another name) and shell commands that change files (the check reads the command text, so it is a seatbelt, not a lock; on Claude Code it needs 2.1.69 or newer), and a change to the agents' MCP servers (`.mcp.json` and the like, Epic's proxy installer, `claude mcp add`, `agy mcp add`) needs your yes. Hosts without a real \"ask\" decision (Cursor, Gemini CLI, Codex, Goose) get a deny that tells the agent to get your yes in chat and then re-run the command with `UAK_HUMAN_OK=1 ` in front, which the log records. Gemini CLI points out new hook lines once, then runs them; Codex and Qwen Code run them after you approve them; Antigravity loads them only in a folder you trust. A hook line that fails does not block in Antigravity or Goose, and on Windows most likely not in Gemini CLI: the agent goes on without hooks. On Windows, Gemini CLI runs hooks in PowerShell, Antigravity through cmd.exe, and Factory Droid/Goose need `sh` (Git for Windows): with local files (or no version control) setup writes native lines for Claude, Gemini, Antigravity and Qwen, while a shared `sh` line does not run in PowerShell/cmd.exe (setup and `tools/uak doctor` warn). The policy lives in `tools/uak_main.py` (`HookPolicy`, run via `tools/uak.py`); other hosts can be added through a custom adapter's `hooks` key. Claude Code, Gemini CLI, Qwen Code, Factory Droid and Goose read their hook settings only in the folder they are started in (and Codex does on Windows), so their hooks and deny rules load only when the agent starts in the folder agents are opened in: a session started elsewhere has no hooks, and its start lacks the line `UE AgentKit ... hooks are active` (`tools/uak doctor`, line `hooks folder`). That line is the proof for every agent with hooks but Goose, which cannot show it: `tools/uak doctor` (line `hooks seen`) shows when each agent's hooks last announced a session start on this computer.",
            "  - **Project rules** (`custom/hooks/` and `custom/hooks.json`): each of the 15 built-in safety checks has its own switch file under `custom/hooks/<rule>.json`, and `custom/hooks.json` holds your extra deny/ask/allow path and command lists. Edit them in the UE AgentKit desktop app (**More > Project rules**), or edit the JSON files by hand and run `tools/uak rules --accept` (an unaccepted edit cannot loosen a rule against the accepted copy; `tools/uak rules` shows what is active). Agents cannot edit these files.",
            "  - **Autonomy** (`autonomy`): what needs the human's yes (see `rules/agent-safety.md`)."
        ]
    ],
    "AgentKit/custom/README.md": [
        [
            "  - Language and game mode: `lang` (cpp/hybrid/bp), `game.mode`.",
            "  - Networking: `net.topology`, `net.backend`.",
            "- - Lists and settings: `features`, `vcs`, `editor.link`, `autonomy`, `delegation` (flexible/strict), `hooks`, `bridge_activation`, `platforms`.",
            "- - Condition words: `multiplayer`, `singleplayer`, `dedicated`, `cpp`, `blueprints`, `bp_only`, `native_mcp`, `bridge`, `editor_link`, `perforce`, `git`, `plugin_project`, `source_engine`, `installed_engine`, `client_targets`, `ue4`, `ue5`, `delegation_strict`, `hooks`.",
            "+ - Lists and settings: `features`, `vcs`, `editor.link`, `autonomy`, `delegation` (flexible/strict), `spawn_agents` (never/ask/always), `hooks`, `bridge_activation`, `platforms`.",
            "+ - Condition words: `multiplayer`, `singleplayer`, `dedicated`, `cpp`, `blueprints`, `bp_only`, `native_mcp`, `bridge`, `editor_link`, `perforce`, `git`, `plugin_project`, `source_engine`, `installed_engine`, `client_targets`, `ue4`, `ue5`, `delegation_strict`, `spawn_agents_never`, `spawn_agents_ask`, `spawn_agents_always`, `hooks`.",
            "  - Paths: `paths.project`, `paths.agentkit`, `paths.uak`, `paths.uak_cmd`, `paths.touched` (the hooks' touched-files log).",
            "  - Hooks, per agent: your rules, roles and skills are read by every enabled agent, and only some agents have hooks. `hooks` is true when at least one enabled agent has them. In a sentence about hooks, write `{{ hooks_scope }}` right after the word \"hooks\": it is empty when every enabled agent has hooks, and \" in <the agents' names>\" otherwise (\"the hooks in Claude Code and Cursor ask first\"). `hooks_some` is true in that mixed case; `hooks_hosts` names the agents with hooks, `hooks_none_label` the ones without. Keep such sentences short in a rule's Essentials: they go into the root `AGENTS.md`, which has a size limit."
        ]
    ],
    "AgentKit/roles/director.md": [
        [
            "  - When the kit itself misbehaves (a rule was ignored, a specialist is missing or edits what it should not, the editor link, hooks or version control fail), brief `kit-doctor` for a read-only diagnosis instead of guessing.",
            "  - When the human asks to clean up or tidy the notes, memory or scratch files, follow the `uak-cleanup` skill: you ask the human what and how, `housekeeper` cleans.",
            "+ ",
            "+ ## Spawning extra (ad-hoc) agents",
            "+ Separate from delegation, this project's `spawn_agents` setting is `ask` (change in setup `--spawn-agents` or the app's Project rules page):",
            "+ - **At user's request:** use the installed AgentKit specialists for normal work. Only create or spawn extra ad-hoc agents (such as parallel adversarial reviewers or focused audits) when the human asks for them (hooks will ask to confirm).",
            "+ - Every ad-hoc or created agent follows the same project safety rules (`never-touch`, `ask-first`, binary assets, VCS, kit files). Never name a custom agent `uak-*`, and keep reviewers/auditors read-only (`enable_write_tools: false`).",
            "+ - When spawning ad-hoc or parallel subagents (for example multiple adversarial reviewers), give each one a clear 1–3 word `Role` / `description` (such as `\"Adversarial Review\"`, `\"Netcode Review\"`, `\"Anim Audit\"`) so the overlay shows a clean, scannable badge name.",
            "  ",
            "  ## Before you brief: what else the plan touches"
        ]
    ],
    "AgentKit/roles/housekeeper.md": [
        [
            "  - `AgentKit/.local/scratch/` (throw-away scripts and files).",
            "  - `*.agentkit-new` files: setup's newer copy next to a file the human changed. You only delete one when the human chose to keep their own file.",
            "- - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code).",
            "+ - Nothing else. You never change the game's files (`Source/`, `Content/`, `Config/`, `Plugins/`, the `.uproject`), AgentKit's generated files (`roles/`, `rules/`, `tools/`, agent files, `AGENTS.md`), `custom/roles/`, `custom/rules/`, `custom/skills/`, `custom/overrides/`, `custom/adapters/`, `custom/hooks/` or `custom/hooks.json`, and you never use the editor. The hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code hold you to this list where the host tells them who ran (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code).",
            "  ",
            "  ## How you work"
        ]
    ],
    "AgentKit/roles/kit-doctor.md": [
        [
            "  1. Health check: `AgentKit/tools/uak doctor --json` and `AgentKit/tools/uak info --json`, then `AgentKit/tools/uak problems --show` (kit errors uak recorded and items already filed for the kit maintainer; it writes nothing). Note the engine (version, root, build kind), the toolchain, whether the editor link answers, the plugin state (AgentKitBridge, PythonScriptPlugin, ModelContextProtocol), hooks installed, delegation mode, VCS login state, `.agentkit-new` conflicts, whether the last setup ran offline, crashes nobody has looked at yet, and the AgentKitGraph plugin's compile and self-test state (never run `AgentKit/tools/uak graph-selftest` yourself: it creates and deletes an asset; ask the Director). Quote failing lines as printed.",
            "  2. Structure, under `AgentKit/`:",
            "-    - `project.json`: the setup answers (agents, delegation, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "+    - `project.json`: the setup answers (agents, delegation, `spawn_agents`, hooks, editor link, autonomy, `roles_disable`). Compare them with what the human expects; a \"missing\" specialist is often a disabled or `requires`-filtered role, not a bug.",
            "     - `manifest.json`: every generated file, block and key. Compare a few entries against disk: a missing file, a missing block marker, content that differs from the recorded hash.",
            "     - `tools/digest.md` exists: the short rules reminder that the session-start hook gives after Claude Code compacts a session, and that agents re-read when they notice a summarized conversation. If it is missing, the fix is to re-run setup, which writes it."
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called, except the editor link's read-only tools that list names (`mcp__unreal-mcp__ue_status` and the like); and the editor link's writer tools in `disallowedTools` (`mcp__unreal-mcp__ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`); Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ],
        [
            "  3. Hierarchy walls. Open the agent files of each enabled agent (`.claude/agents/uak-*.md`, `.codex/agents/*.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the other paths `manifest.json` lists):",
            "     - every specialist carries the \"Do not delegate\" guard in its body, and where the agent has a tool field for it, delegation is turned off (Claude: `disallowedTools` includes `Agent, Task`);",
            "-    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `view_file` and `grep_search`, with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "+    - read-only roles (code-reviewer, kit-doctor) have no write tools (Claude: `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop` in `disallowedTools`; a `tools` list of reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`), so no MCP server gives them a tool, whatever it is called; and `mcp__unreal-mcp__call_tool`, the whole `mcp__unreal-mcp` server and `mcp__*` (every MCP tool) in `disallowedTools`; Cursor: `readonly: true`; Antigravity: `tools` holds only `read_file` and `run_command` (no write/edit/delegation tools), with `inheritMcp: false` so no MCP server reaches them; Copilot: `tools` holds only read and search);",
            "     - the Director is the only one that delegates.",
            "  4. Rules reach:"
        ]
    ],
    "AgentKit/rules/agent-safety.md": [
        [
            "  ### Scratch files",
            "  - Scripts, exports and notes you make for yourself (a check script, a comparison, a dump of a graph) go in `AgentKit/.local/scratch/`: it is inside the project, never in version control, and writing there needs nobody's yes. Make the folder when it is not there.",
            "- - Anywhere else outside the workspace (the system's temp folder, your home folder, another project) waits for the human's yes (the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code ask), and the work stands still until they answer, which can take hours. Claude Code's own scratch folder (in the temp folder), its plans and auto memory are fine too: the hooks know them.",
            "+ - Anywhere else outside the workspace (the system's temp folder, your home folder, another project) waits for the human's yes (the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code ask), and the work stands still until they answer, which can take hours. Claude Code's own scratch folder (in the temp folder), its plans and auto memory are fine too: the hooks know them. Antigravity's own conversation `brain/` artifacts folder is fine too: the hooks know it.",
            "  - Read-only roles write no files at all, scratch files included: they read, run read-only commands and report.",
            "  "
        ]
    ],
    "AgentKit/rules/reporting.md": [
        [
            "  ",
            "  ### What the report contains, in order",
            "- - **Header:** the task name, plus its git branch (or \"no branch\"), and \"finished\" when the task is done. Then the time the task took and how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor and Qwen Code count the runs), from `AgentKit/tools/uak report --facts` (the task starts with `AgentKit/tools/uak start`).",
            "+ - **Header:** the task name, plus its git branch (or \"no branch\"), and \"finished\" when the task is done. Then the time the task took and how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Google Antigravity and Qwen Code count the runs), from `AgentKit/tools/uak report --facts` (the task starts with `AgentKit/tools/uak start`).",
            "  - **\"What I did and why\":** one short plain line per major group of actions, each starting with who did it (the specialist, for example `blueprint-engineer`, or `Director`). In the planned report, who will do it.",
            "  - **Project files:** what builds or ships the product. For this project: `Content/`, `Config/`, `Source/`, `Plugins/` (except `AgentKit/` and `Plugins/AgentKitBridge/`) and `MyGame.uproject`."
        ],
        [
            "  ",
            "  ### Keeping it true",
            "- - The ground truth is the hook-written log that `AgentKit/tools/uak report --facts` shows: the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code append every file edit and version-control command to `AgentKit/.local/touched.jsonl`, grouped by file with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code); for the other agents the log says what changed, not who, when and what. It shows only this task, the entries since `AgentKit/tools/uak start`. Compare it with the version-control state (`git status`) and with each specialist's hand-back.",
            "+ - The ground truth is the hook-written log that `AgentKit/tools/uak report --facts` shows: the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code append every file edit and version-control command to `AgentKit/.local/touched.jsonl`, grouped by file with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code); for the other agents the log says what changed, not who, when and what. It shows only this task, the entries since `AgentKit/tools/uak start`. Compare it with the version-control state (`git status`) and with each specialist's hand-back.",
            "  - Hooks are set up only in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code here. What was done in another agent (the other 12 agents set up here) is not in that log: for it, compare each hand-back with the version-control state and file timestamps, and say in the report that the log does not cover it.",
            "  - Files a specialist's hand-back left out still go in the report. \"Touched\" covers anything a tool did to a file even without a content change."
        ],
        [
            "  ",
            "  ### What the report contains, in order",
            "- - **Header:** the task name, plus its task changelist number from `AgentKit/tools/uak cl` (or \"no changelist\"), and \"finished\" when the task is done. Then the time the task took and how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor and Qwen Code count the runs), from `AgentKit/tools/uak report --facts` (the task starts with `AgentKit/tools/uak start`).",
            "+ - **Header:** the task name, plus its task changelist number from `AgentKit/tools/uak cl` (or \"no changelist\"), and \"finished\" when the task is done. Then the time the task took and how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Google Antigravity and Qwen Code count the runs), from `AgentKit/tools/uak report --facts` (the task starts with `AgentKit/tools/uak start`).",
            "  - **\"What I did and why\":** one short plain line per major group of actions, each starting with who did it (the specialist, for example `blueprint-engineer`, or `Director`). In the planned report, who will do it.",
            "  - **Project files:** what builds or ships the product. For this project: `Content/`, `Config/`, `Source/`, `Plugins/` (except `AgentKit/` and `Plugins/AgentKitBridge/`) and `MyGame.uproject`."
        ],
        [
            "  ",
            "  ### Keeping it true",
            "- - The ground truth is the hook-written log that `AgentKit/tools/uak report --facts` shows: the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code append every file edit and version-control command to `AgentKit/.local/touched.jsonl`, grouped by file with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code); for the other agents the log says what changed, not who, when and what. It shows only this task, the entries since `AgentKit/tools/uak start`. Compare it with the version-control state (`p4 opened`) and with each specialist's hand-back.",
            "+ - The ground truth is the hook-written log that `AgentKit/tools/uak report --facts` shows: the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code append every file edit and version-control command to `AgentKit/.local/touched.jsonl`, grouped by file with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code); for the other agents the log says what changed, not who, when and what. It shows only this task, the entries since `AgentKit/tools/uak start`. Compare it with the version-control state (`p4 opened`) and with each specialist's hand-back.",
            "  - Hooks are set up only in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code here. What was done in another agent (the other 12 agents set up here) is not in that log: for it, compare each hand-back with the version-control state and file timestamps, and say in the report that the log does not cover it.",
            "  - Files a specialist's hand-back left out still go in the report. \"Touched\" covers anything a tool did to a file even without a content change, such as a changelist move."
        ],
        [
            "  ",
            "  ### What the report contains, in order",
            "- - **Header:** the task name, plus its \"no version control\", and \"finished\" when the task is done. Then the time the task took and how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor and Qwen Code count the runs), from `AgentKit/tools/uak report --facts` (the task starts with `AgentKit/tools/uak start`).",
            "+ - **Header:** the task name, plus its \"no version control\", and \"finished\" when the task is done. Then the time the task took and how many times each specialist ran (only the hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Google Antigravity and Qwen Code count the runs), from `AgentKit/tools/uak report --facts` (the task starts with `AgentKit/tools/uak start`).",
            "  - **\"What I did and why\":** one short plain line per major group of actions, each starting with who did it (the specialist, for example `blueprint-engineer`, or `Director`). In the planned report, who will do it.",
            "  - **Project files:** what builds or ships the product. For this project: `Content/`, `Config/`, `Source/`, `Plugins/` (except `AgentKit/` and `Plugins/AgentKitBridge/`) and `MyGame.uproject`."
        ],
        [
            "  ",
            "  ### Keeping it true",
            "- - The ground truth is the hook-written log that `AgentKit/tools/uak report --facts` shows: the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code append every file edit and version-control command to `AgentKit/.local/touched.jsonl`, grouped by file with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot and Qwen Code); for the other agents the log says what changed, not who, when and what. It shows only this task, the entries since `AgentKit/tools/uak start`. Compare it with the version-control state (file timestamps, since no version control was detected) and with each specialist's hand-back.",
            "+ - The ground truth is the hook-written log that `AgentKit/tools/uak report --facts` shows: the tool hooks in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code append every file edit and version-control command to `AgentKit/.local/touched.jsonl`, grouped by file with who did it where the host tells them (Claude Code, OpenAI Codex, GitHub Copilot, Google Antigravity and Qwen Code); for the other agents the log says what changed, not who, when and what. It shows only this task, the entries since `AgentKit/tools/uak start`. Compare it with the version-control state (file timestamps, since no version control was detected) and with each specialist's hand-back.",
            "  - Hooks are set up only in Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Factory Droid, Goose and Qwen Code here. What was done in another agent (the other 12 agents set up here) is not in that log: for it, compare each hand-back with the version-control state and file timestamps, and say in the report that the log does not cover it.",
            "  - Files a specialist's hand-back left out still go in the report. \"Touched\" covers anything a tool did to a file even without a content change."
        ]
    ],
    "AgentKit/tools/overlay.py": [
        [
            "      except (OSError, ValueError, TypeError):",
            "          pass",
            "- SAME_WHY = u\"\\u25bc\"          # 7.7: in place of a why that is the same as the one of the row under it",
            "+ SAME_WHY = u\"\\u25b2\"          # 10.46: in place of a why that is the same as the one of the row above it",
            "  YOU = \"you\"                 # 7.6: who the human's own words are by, as a row of a group that goes on",
            "  WORK_GAP = 3 * 3600.0       # 7.6: words this long after the last news of unfinished work begin a group of their own"
        ],
        [
            "              \"along the task is. \\\"Files planned\\\" opens the planned report: which files the plan will change, \"",
            "              \"before anything changes.\",",
            "-     \"actions\": \"Every action of this task, newest at the top: who did it, what, and why (\\u25bc: the same why as \"",
            "-                \"the row below). Scroll with the mouse wheel. Why: a full trail of what happened, in plain words.\",",
            "+     \"actions\": \"Every action of this task, newest at the top: who did it, what, and why (\\u25b2: the same why as \"",
            "+                \"the row above; hover to read it). Scroll with the mouse wheel. Why: a full trail of what happened, in plain words.\",",
            "      \"team\": \"The Director on top and the specialists below. A lit badge is working now; a moving line shows work \"",
            "              \"handed over. Why: you see who is busy.\","
        ],
        [
            "      n = int(f.get(\"edit\") or 0)",
            "      how = (\"changed %d times\" % n if n > 1 else \"changed\") if n else \"read, not changed\"",
            "-     return \"%s\\n%s, last by %s%s\" % (path, how, role_label(f.get(\"who\")),",
            "+     who = f.get(\"label\") or role_label(f.get(\"who\"))",
            "+     return \"%s\\n%s, last by %s%s\" % (path, how, who,",
            "                                      \"\\nClick to see what changed and why.\" if n else \"\")",
            "  "
        ],
        [
            "          name = str(rec.get(\"path\") or \"\").rsplit(\"/\", 1)[-1]",
            "          lines = [ln for ln in rec.get(\"lines\") or [] if isinstance(ln, list) and len(ln) == 4]",
            "-         out.append({\"ts\": ts, \"who\": who, \"what\": near[0][3] if near else \"Editing %s\" % name,",
            "+         out.append({\"ts\": ts, \"who\": who, \"label\": str(rec.get(\"label\") or \"\"),",
            "+                     \"what\": near[0][3] if near else \"Editing %s\" % name,",
            "                      \"why\": (near[0][4] if near else \"\") or \"\", \"lines\": lines, \"cut\": int(rec.get(\"cut\") or 0),",
            "                      \"note\": str(rec.get(\"note\") or \"\"),"
        ],
        [
            "          # that was current for that agent when the action came (\"\" when there was none): the tooltip of the row",
            "          self.steps = []",
            "-         self.whys = {}              # 7.1: who (None: a line without a name) -> (ts, why) of its latest status line",
            "-         self.active = {}            # who -> ts of the specialists that are running",
            "-         self.worked = set()         # everyone who did something in this task",
            "-         self.files = {}             # relative path -> {\"edit\": n, \"read\": n, \"ts\": t, \"who\": who}",
            "+         self.step_keys = []         # 10.46: parallel actor key per step (keeps steps 5-tuple & UUID-free)",
            "+         self.whys = {}              # 7.1: actor key (None: a line without a name) -> (ts, why) of latest status line",
            "+         self.active = {}            # actor key -> ts of the specialists/helpers that are running",
            "+         self.worked = set()         # actor keys that did something in this task",
            "+         self.ephemeral = {}         # 10.46: actor key -> {\"who\", \"label\", \"started\", \"stopped\"} (capped at 24)",
            "+         self.actor_meta = {}        # 10.46: actor key -> {\"who\", \"label\"} for display/color lookup (capped at 64)",
            "+         self.static_note = {}       # 10.46: static uak-* role -> custom Role note for hover tooltip",
            "+         self.files = {}             # relative path -> {\"edit\": n, \"read\": n, \"ts\": t, \"who\": who, \"label\": ...}",
            "          self.build = None           # {\"ok\": bool, \"errors\": n, \"ts\": t}",
            "          self.tests = None           # {\"passed\": n, \"failed\": n, \"ts\": t, \"names\": the tests that failed}"
        ],
        [
            "          self.last = 0.0",
            "          self.plan = []              # the agent's own step list: [{\"id\", \"text\", \"status\"}], in its order",
            "-         self.now_by = {}            # who -> the latest work line of each specialist that runs right now",
            "+         self.now_by = {}            # actor key -> the latest work line of each specialist/helper running right now",
            "          self.task_started = 0.0     # when the task began (the timer)",
            "          self.list_ts = 0.0          # when an agent sent this task's touched-files list"
        ],
        [
            "  ",
            "      # what belongs to one task; everything else (the roles, the history) goes on from task to task",
            "-     PER_TASK = (\"current\", \"say\", \"task\", \"steps\", \"worked\", \"files\", \"build\", \"tests\", \"finished\", \"last\", \"plan\",",
            "-                 \"task_started\", \"list_ts\", \"list_body\", \"list_planned\", \"list_passed\", \"hint\", \"session\",",
            "-                 \"own_start\", \"provisional\", \"asked\")",
            "+     PER_TASK = (\"current\", \"say\", \"task\", \"steps\", \"step_keys\", \"worked\", \"ephemeral\", \"actor_meta\", \"static_note\",",
            "+                 \"files\", \"build\", \"tests\", \"finished\", \"last\", \"plan\", \"task_started\", \"list_ts\", \"list_body\",",
            "+                 \"list_planned\", \"list_passed\", \"hint\", \"session\", \"own_start\", \"provisional\", \"asked\")",
            "+ ",
            "+     def base_role(self, key):",
            "+         \"\"\"Base role id for an actor key (resolves ephemeral instance IDs to their underlying role, never a UUID).\"\"\"",
            "+         if not key:",
            "+             return DIRECTOR",
            "+         meta = self.ephemeral.get(key) or self.actor_meta.get(key)",
            "+         if isinstance(meta, dict) and meta.get(\"who\"):",
            "+             return str(meta[\"who\"])",
            "+         return str(key)",
            "+ ",
            "+     def actor_label(self, key):",
            "+         \"\"\"Human-readable display name for an actor key (prefers short custom label, else role_label of base role).\"\"\"",
            "+         if not key:",
            "+             return \"Director\"",
            "+         meta = self.ephemeral.get(key) or self.actor_meta.get(key)",
            "+         if isinstance(meta, dict) and meta.get(\"label\"):",
            "+             return str(meta[\"label\"])",
            "+         return role_label(self.base_role(key))",
            "+ ",
            "+     def actor_short(self, key):",
            "+         \"\"\"Compact label for a TEAM badge (1-3 words for ephemeral helpers, role_short for static roles).\"\"\"",
            "+         if not key:",
            "+             return \"Director\"",
            "+         meta = self.ephemeral.get(key) or self.actor_meta.get(key)",
            "+         if isinstance(meta, dict) and meta.get(\"label\"):",
            "+             return str(meta[\"label\"])",
            "+         return role_short(self.base_role(key))",
            "+ ",
            "+     def _note_actor(self, key, who, label, ephemeral, ts, running=None):",
            "+         \"\"\"Track actor metadata and upsert ephemeral badge state (bounded to prevent unbounded growth).\"\"\"",
            "+         if key != who or label:",
            "+             prev_m = self.actor_meta.get(key) if isinstance(self.actor_meta.get(key), dict) else {}",
            "+             self.actor_meta[key] = {\"who\": who, \"label\": label or prev_m.get(\"label\") or \"\"}",
            "+             if len(self.actor_meta) > 64:",
            "+                 drop = next((k for k in self.actor_meta if k not in self.active and k not in self.ephemeral), None)",
            "+                 if drop is not None:",
            "+                     self.actor_meta.pop(drop, None)",
            "+         if ephemeral:",
            "+             prev = self.ephemeral.get(key) if isinstance(self.ephemeral.get(key), dict) else None",
            "+             lbl = label or (prev.get(\"label\") if prev else \"\") or role_label(who)",
            "+             started = prev[\"started\"] if prev else ts",
            "+             stopped = 0.0 if running is True else (ts if running is False else (prev[\"stopped\"] if prev else 0.0))",
            "+             self.ephemeral[key] = {\"who\": who, \"label\": lbl, \"started\": started, \"stopped\": stopped}",
            "+             while len(self.ephemeral) > 24:",
            "+                 stopped_keys = [k for k, v in self.ephemeral.items() if k != key and k not in self.active]",
            "+                 victim = min(stopped_keys, key=lambda k: self.ephemeral[k].get(\"stopped\") or self.ephemeral[k].get(\"started\", 0)) \\",
            "+                     if stopped_keys else next((k for k in self.ephemeral if k != key), None)",
            "+                 if victim is None:",
            "+                     break",
            "+                 self.ephemeral.pop(victim, None)",
            "+ ",
            "+     def _prune_stopped_ephemeral(self):",
            "+         \"\"\"Drop finished ephemeral helpers at the start of a new user turn while keeping still-running ones.\"\"\"",
            "+         for k in [k for k in self.ephemeral if k not in self.active]:",
            "+             self.ephemeral.pop(k, None)",
            "+             self.worked.discard(k)",
            "+ ",
            "+     def step_key_list(self):",
            "+         \"\"\"Return step_keys aligned to len(self.steps) (defensive against legacy snapshots).\"\"\"",
            "+         n = len(self.steps)",
            "+         keys = list(getattr(self, \"step_keys\", ()))",
            "+         if len(keys) < n:",
            "+             keys.extend(st[1] for st in self.steps[len(keys):])",
            "+         elif len(keys) > n:",
            "+             keys = keys[-n:]",
            "+         return keys",
            "  ",
            "      def snapshot(self):"
        ],
        [
            "          for key in self.PER_TASK:",
            "              value = getattr(self, key)",
            "-             if key == \"files\":",
            "+             if key in (\"files\", \"ephemeral\", \"actor_meta\"):",
            "                  value = dict((k, dict(v)) for k, v in value.items())",
            "              elif key == \"plan\":"
        ],
        [
            "          prev = self.history.pop()",
            "          rows = [(self.task_started, YOU, \"say\", self.task, \"\")] if self.task and self.asked else []",
            "+         prev_keys = prev.step_key_list()",
            "+         cur_keys = self.step_key_list()",
            "          self.steps = (prev.steps + rows + self.steps)[-STEPS_MAX:]",
            "+         self.step_keys = (prev_keys + ([YOU] if rows else []) + cur_keys)[-STEPS_MAX:]",
            "          files = dict((k, dict(v)) for k, v in prev.files.items())",
            "          for path, f in self.files.items():"
        ],
        [
            "                  if f[\"ts\"] >= g[\"ts\"]:",
            "                      g[\"ts\"], g[\"who\"] = f[\"ts\"], f[\"who\"]",
            "+                     if f.get(\"label\"):",
            "+                         g[\"label\"] = f[\"label\"]",
            "          self.files = files",
            "          self.worked = set(prev.worked) | self.worked",
            "+         merged_eph = dict((k, dict(v)) for k, v in getattr(prev, \"ephemeral\", {}).items())",
            "+         merged_eph.update(self.ephemeral)",
            "+         self.ephemeral = merged_eph",
            "+         merged_meta = dict((k, dict(v)) for k, v in getattr(prev, \"actor_meta\", {}).items())",
            "+         merged_meta.update(self.actor_meta)",
            "+         self.actor_meta = merged_meta",
            "+         merged_notes = dict(getattr(prev, \"static_note\", {}))",
            "+         merged_notes.update(self.static_note)",
            "+         self.static_note = merged_notes",
            "          self.build, self.tests = self.build or prev.build, self.tests or prev.tests",
            "          self.plan = self.plan or [dict(x) for x in prev.plan]"
        ],
        [
            "          if prev is not None and (prev.planning() or prev.own_start) and self.task:",
            "              self.steps.insert(0, (self.task_started, YOU, \"say\", self.task, \"\"))",
            "+             self.step_keys = [YOU] + self.step_key_list()[:-1] if len(self.steps) > len(self.step_keys) else \\",
            "+                 [YOU] + list(self.step_keys)",
            "              self.task = prev.title()",
            "          self.provisional = False"
        ],
        [
            "              elif st[0] > cut:",
            "                  break",
            "-         moved = [st for st in self.steps if st[0] > cut]",
            "+         pairs = list(zip(self.steps, self.step_key_list()))",
            "+         moved_pairs = [(st, k) for st, k in pairs if st[0] > cut]",
            "+         kept_pairs = [(st, k) for st, k in pairs if st[0] <= cut]",
            "+         moved = [st for st, _k in moved_pairs]",
            "+         moved_keys = [k for _st, k in moved_pairs]",
            "          files = dict((k, dict(v)) for k, v in self.files.items() if v[\"ts\"] > cut)",
            "-         self.steps = [st for st in self.steps if st[0] <= cut]",
            "+         self.steps = [st for st, _k in kept_pairs]",
            "+         self.step_keys = [k for _st, k in kept_pairs]",
            "          self.files = dict((k, v) for k, v in self.files.items() if v[\"ts\"] <= cut)",
            "          if not self.finished:",
            "              self.finished = max([cut] + [st[0] for st in self.steps])",
            "          title, plan, say, whys, current = self.title(), [dict(x) for x in self.plan], self.say, self.whys, self.current",
            "+         eph_keep = dict((k, dict(v)) for k, v in self.ephemeral.items() if k in moved_keys or k in self.active)",
            "+         meta_keep = dict((k, dict(v)) for k, v in self.actor_meta.items() if k in moved_keys or k in self.active)",
            "          self._new_task()                # the plan's group goes to the history; its planned report goes on",
            "          self.task, self.task_started = title, moved[0][0] if moved else ts",
            "-         self.steps, self.files, self.plan, self.say, self.whys = moved, files, plan, say, dict(whys)",
            "-         self.worked = set(st[1] for st in moved if st[1] != YOU)",
            "+         self.steps, self.step_keys, self.files, self.plan, self.say, self.whys = \\",
            "+             moved, moved_keys, files, plan, say, dict(whys)",
            "+         self.worked = set(k for st, k in moved_pairs if st[1] != YOU) | set(self.active)",
            "+         self.ephemeral.update(eph_keep)",
            "+         self.actor_meta.update(meta_keep)",
            "          self.current, self.finished = current, 0.0",
            "  "
        ],
        [
            "          \"\"\"7.6: the human's words at ts0 went on with the work, but the agent began a new task with them (`uak",
            "          start`): the group ends before them, and they begin the next group with what came after.\"\"\"",
            "-         moved = [st for st in self.steps if st[0] >= ts0]",
            "-         words = moved[0][3] if moved and moved[0][1] == YOU else \"\"",
            "+         pairs = list(zip(self.steps, self.step_key_list()))",
            "+         moved_pairs = [(st, k) for st, k in pairs if st[0] >= ts0]",
            "+         kept_pairs = [(st, k) for st, k in pairs if st[0] < ts0]",
            "+         words = moved_pairs[0][0][3] if moved_pairs and moved_pairs[0][0][1] == YOU else \"\"",
            "          if words:",
            "-             moved = moved[1:]",
            "+             moved_pairs = moved_pairs[1:]",
            "          files = dict((k, dict(v)) for k, v in self.files.items() if v[\"ts\"] >= ts0)",
            "-         self.steps = [st for st in self.steps if st[0] < ts0]",
            "+         self.steps = [st for st, _k in kept_pairs]",
            "+         self.step_keys = [k for _st, k in kept_pairs]",
            "          current = self.current",
            "          self._new_task()",
            "          self.task, self.task_started, self.asked, self.current = words, ts0, True, current",
            "-         self.steps, self.files = moved, files",
            "+         self.steps = [st for st, _k in moved_pairs]",
            "+         self.step_keys = [k for _st, k in moved_pairs]",
            "+         self.files = files",
            "          self.finished = 0.0",
            "  "
        ],
        [
            "      def working(self, now):",
            "          \"\"\"True while the task is being worked on, as far as the window can tell.\"\"\"",
            "-         return bool(self.task or self.steps or self.current) and not self.finished and not self.quiet(now)",
            "+         return bool(self.task or self.steps or self.current or self.active) and not self.finished and not self.quiet(now)",
            "  ",
            "      def elsewhere(self):"
        ],
        [
            "          return []                   # one feed is one session (Board has more)",
            "  ",
            "-     def why_for(self, who, ts):",
            "+     def why_for(self, who, ts, key=None):",
            "          \"\"\"7.1: the why an action of `who` at `ts` belongs to: the why of that agent's own latest status line in",
            "          this task. A line without a name is the Director's, and a specialist's when it came no more than 30",
            "          seconds before the action (the headline reads it the same way, see view). \"\" when there is none.\"\"\"",
            "-         own, anon = self.whys.get(who), self.whys.get(None)",
            "+         own = (self.whys.get(key) if key else None) or self.whys.get(who)",
            "+         anon = self.whys.get(None)",
            "          if anon and (who == DIRECTOR or ts - anon[0] <= 30) and (not own or anon[0] >= own[0]):",
            "              own = anon"
        ],
        [
            "          if who in (\"main\", \"unknown\", \"\"):",
            "              who = DIRECTOR",
            "+         aid = str(e.get(\"id\") or \"\").strip()[:64]",
            "+         label = str(e.get(\"label\") or \"\").strip()[:40]",
            "+         explicit_eph = bool(e.get(\"ephemeral\"))",
            "+         is_static = who != DIRECTOR and (who in self.roles or who.lower().startswith(\"uak-\"))",
            "+         ephemeral = bool(who != DIRECTOR and (explicit_eph or (aid and aid in self.ephemeral) or not is_static))",
            "+         actor_key = (aid or who) if ephemeral else who",
            "          self.last = max(self.last, ts)",
            "          if e.get(\"agent\") in REPORTING_AGENTS:",
            "              self.reports_seen = True        # 7.6: its work ends with a report, also before the first one is seen",
            "+         if kind == \"session\":",
            "+             self._prune_stopped_ephemeral()",
            "+             return",
            "          if kind in (\"prompt\", \"start\"):",
            "              text = str(e.get(\"what\") or \"\").strip()"
        ],
        [
            "                  if self.reports_seen and self.has_work() and not self.reported() and \\",
            "                          ts - max(self.news(), self.finished) < WORK_GAP:",
            "+                     self._prune_stopped_ephemeral()",
            "                      self.steps.append((ts, YOU, \"say\", text, \"\"))",
            "+                     self.step_keys.append(YOU)",
            "                      del self.steps[:-STEPS_MAX]",
            "+                     del self.step_keys[:-STEPS_MAX]",
            "                      self.cont, self.finished = ts, 0.0",
            "-                     self.current = {\"ts\": ts, \"who\": DIRECTOR, \"kind\": \"think\", \"what\": \"Reading your request\",",
            "-                                     \"detail\": \"\", \"first\": True}",
            "+                     self.current = {\"ts\": ts, \"who\": DIRECTOR, \"key\": DIRECTOR, \"kind\": \"think\",",
            "+                                     \"what\": \"Reading your request\", \"detail\": \"\", \"first\": True}",
            "                      return",
            "              leaving_open = bool(self.task or self.steps) and not self.has_work() and not self.reported()"
        ],
        [
            "              self.task, self.task_started, self.asked = text, ts, kind == \"prompt\"",
            "              self.finished = 0.0",
            "-             self.current = {\"ts\": ts, \"who\": DIRECTOR, \"kind\": \"think\", \"what\": \"Reading your request\", \"detail\": \"\",",
            "-                             \"first\": True}",
            "+             self.current = {\"ts\": ts, \"who\": DIRECTOR, \"key\": DIRECTOR, \"kind\": \"think\",",
            "+                             \"what\": \"Reading your request\", \"detail\": \"\", \"first\": True}",
            "              return",
            "          if kind == \"say\":",
            "              self._next_turn(ts)",
            "-             self.say = {\"ts\": ts, \"who\": who if e.get(\"who\") else None, \"what\": str(e.get(\"what\") or \"\"),",
            "-                         \"why\": str(e.get(\"why\") or \"\")}",
            "+             if ephemeral:",
            "+                 self._note_actor(actor_key, who, label, True, ts, running=True)",
            "+                 self.active[actor_key] = ts",
            "+             elif is_static and label:",
            "+                 self.static_note[who] = label",
            "+             self.say = {\"ts\": ts, \"who\": who if e.get(\"who\") else None,",
            "+                         \"key\": actor_key if (e.get(\"who\") or aid) else None,",
            "+                         \"what\": str(e.get(\"what\") or \"\"), \"why\": str(e.get(\"why\") or \"\")}",
            "              self.hint = self.hint or self.say[\"what\"]",
            "              self.finished = 0.0",
            "              self.task_started = self.task_started or ts",
            "-             self.worked.add(who)",
            "-             if who != DIRECTOR and who not in self.roles:",
            "+             self.worked.add(actor_key)",
            "+             if is_static and not ephemeral and who not in self.roles:",
            "                  self.roles.append(who)",
            "              # 7.1: every action of this agent from here to its next status line belongs to this line's why",
            "-             self.whys[who if e.get(\"who\") else None] = (ts, self.say[\"why\"])",
            "+             self.whys[actor_key if (e.get(\"who\") or aid) else None] = (ts, self.say[\"why\"])",
            "              # the agent's own words are a row of the task's history too (6.8): in an agent without hook lines they",
            "              # are all there is",
            "-             if self.say[\"what\"] and (not self.steps or self.steps[-1][1:4] != (who, \"say\", self.say[\"what\"])):",
            "+             last_k = self.step_keys[-1] if self.step_keys else (self.steps[-1][1] if self.steps else \"\")",
            "+             if self.say[\"what\"] and (not self.steps or self.steps[-1][1:4] != (who, \"say\", self.say[\"what\"]) or",
            "+                                      last_k != actor_key):",
            "                  self.steps.append((ts, who, \"say\", self.say[\"what\"], self.say[\"why\"]))",
            "+                 self.step_keys.append(actor_key)",
            "                  del self.steps[:-STEPS_MAX]",
            "+                 del self.step_keys[:-STEPS_MAX]",
            "              elif self.say[\"what\"] and self.say[\"why\"]:",
            "                  self.steps[-1] = self.steps[-1][:4] + (self.say[\"why\"],)       # the same words again, with a why",
            "              return",
            "          if kind == \"sub-start\":",
            "-             self.active[who] = ts",
            "-             self.worked.add(who)",
            "-             if who not in self.roles and who != DIRECTOR:",
            "-                 self.roles.append(who)",
            "+             self.finished = 0.0",
            "+             # Parallel same-role promotion: move single-instance static slot into per-instance ephemeral entry",
            "+             if ephemeral and aid and who in self.active and who != actor_key:",
            "+                 prev_ts = self.active.pop(who)",
            "+                 prev_now = self.now_by.pop(who, None)",
            "+                 if prev_now is not None:",
            "+                     self.now_by[actor_key] = prev_now",
            "+                 self._note_actor(actor_key, who, label, True, prev_ts, running=True)",
            "+             else:",
            "+                 self._note_actor(actor_key, who, label, ephemeral, ts, running=True)",
            "+             self.active[actor_key] = ts",
            "+             self.worked.add(actor_key)",
            "+             if is_static and not ephemeral:",
            "+                 if who not in self.roles:",
            "+                     self.roles.append(who)",
            "+                 if label:",
            "+                     self.static_note[who] = label",
            "              return",
            "          if kind == \"sub-stop\":",
            "-             self.active.pop(who, None)",
            "-             self.now_by.pop(who, None)",
            "+             stop_key = aid if (aid and (aid in self.ephemeral or aid in self.active)) else actor_key",
            "+             self.active.pop(stop_key, None)",
            "+             self.now_by.pop(stop_key, None)",
            "+             if stop_key in self.ephemeral:",
            "+                 self.ephemeral[stop_key][\"stopped\"] = ts",
            "+             elif ephemeral and stop_key != DIRECTOR:",
            "+                 self._note_actor(stop_key, who, label, True, ts, running=False)",
            "+             return",
            "+         if kind == \"sub-stop-all\":",
            "+             for k in list(self.active):",
            "+                 if k in self.ephemeral:",
            "+                     self.ephemeral[k][\"stopped\"] = ts",
            "+             self.active.clear()",
            "+             self.now_by.clear()",
            "              return",
            "          if kind in (\"list\", \"report\"):  # the report of this task (7.5: or the planned report). 7.8: \"report\","
        ],
        [
            "              return",
            "          if kind == \"after\":         # the call that was asked about has run: the question is answered",
            "+             w = getattr(self, \"waiting\", None)",
            "+             if w and (aid or e.get(\"who\")):",
            "+                 if (w.get(\"key\") or w.get(\"who\")) != actor_key:",
            "+                     return          # another subagent finished a tool; keep this wait open",
            "              self.waiting = None",
            "              if self.current and self.current[\"kind\"] == \"wait\":"
        ],
        [
            "              self.finished = ts",
            "              self.pending = None",
            "+             for k in list(self.ephemeral):",
            "+                 if not self.ephemeral[k].get(\"stopped\"):",
            "+                     self.ephemeral[k][\"stopped\"] = ts",
            "              self.active.clear()",
            "              self.now_by.clear()"
        ],
        [
            "          self.finished = 0.0",
            "          self.task_started = self.task_started or ts     # 6.9: a task no line announced began with its first action",
            "+         if ephemeral:",
            "+             # Also re-activates a previously stopped subagent if woken directly by the user",
            "+             self._note_actor(actor_key, who, label, True, ts, running=True)",
            "+             self.active[actor_key] = ts",
            "+         elif is_static and label:",
            "+             self.static_note[who] = label",
            "          what = str(e.get(\"what\") or KIND_WORDS.get(kind, kind))",
            "-         self.current = {\"ts\": ts, \"who\": who, \"kind\": kind, \"what\": what, \"detail\": str(e.get(\"detail\") or \"\"),",
            "-                         \"target\": str(e.get(\"target\") or \"\")}",
            "-         self._keep_waiting(e, kind, who, ts)",
            "-         self.worked.add(who)",
            "-         why = self.why_for(who, ts)",
            "-         if who != DIRECTOR:",
            "-             self.now_by[who] = {\"ts\": ts, \"kind\": kind, \"what\": what, \"why\": why}",
            "+         self.current = {\"ts\": ts, \"who\": who, \"key\": actor_key, \"kind\": kind, \"what\": what,",
            "+                         \"detail\": str(e.get(\"detail\") or \"\"), \"target\": str(e.get(\"target\") or \"\")}",
            "+         self._keep_waiting(e, kind, who, ts, actor_key)",
            "+         self.worked.add(actor_key)",
            "+         why = self.why_for(who, ts, key=actor_key)",
            "+         if actor_key != DIRECTOR:",
            "+             self.now_by[actor_key] = {\"ts\": ts, \"who\": who, \"kind\": kind, \"what\": what, \"why\": why}",
            "          if isinstance(e.get(\"todos\"), list):        # the whole list at once (TodoWrite)",
            "              self._todos(e, who)",
            "-         if who != DIRECTOR and who not in self.roles:",
            "+         if is_static and not ephemeral and who not in self.roles:",
            "              self.roles.append(who)",
            "          if kind == \"delegate\" and e.get(\"target\"):",
            "              target = str(e[\"target\"])",
            "-             if target not in self.roles and target != DIRECTOR:",
            "+             if target not in self.roles and target != DIRECTOR and target.lower().startswith(\"uak-\"):",
            "                  self.roles.append(target)",
            "-         if not self.steps or self.steps[-1][1:4] != (who, kind, what):",
            "+         last_k = self.step_keys[-1] if self.step_keys else (self.steps[-1][1] if self.steps else \"\")",
            "+         if not self.steps or self.steps[-1][1:4] != (who, kind, what) or last_k != actor_key:",
            "              self.steps.append((ts, who, kind, what, why))",
            "+             self.step_keys.append(actor_key)",
            "              del self.steps[:-STEPS_MAX]",
            "+             del self.step_keys[:-STEPS_MAX]",
            "          files = e.get(\"files\")",
            "          for item in files if isinstance(files, (list, tuple)) else []:"
        ],
        [
            "              f[mode] += 1",
            "              f[\"ts\"], f[\"who\"] = ts, who",
            "+             if label:",
            "+                 f[\"label\"] = label",
            "+             elif ephemeral:",
            "+                 f[\"label\"] = self.actor_label(actor_key)",
            "+             else:",
            "+                 f.pop(\"label\", None)",
            "  ",
            "-     def _keep_waiting(self, e, kind, who, ts):",
            "+     def _keep_waiting(self, e, kind, who, ts, actor_key=None):",
            "          \"\"\"7.91: a question to the human stays the headline until it is over: the agent that asked does something",
            "          else (another tool, or the same one later than WAIT_GRACE), the call it asked about has run (\"after\"), the",
            "          turn ends or a new request comes. The work of other agents meanwhile goes into the actions, not over it.\"\"\"",
            "+         key = actor_key or who",
            "          tool = str(e.get(\"tool\") or \"\")",
            "          if kind == \"wait\":",
            "-             self.waiting = {\"ts\": ts, \"who\": who, \"tool\": tool, \"what\": self.current[\"what\"],",
            "+             self.waiting = {\"ts\": ts, \"who\": who, \"key\": key, \"tool\": tool, \"what\": self.current[\"what\"],",
            "                              \"detail\": self.current[\"detail\"]}",
            "              return"
        ],
        [
            "          if not w:",
            "              return",
            "-         if who == w[\"who\"] and ((tool and w[\"tool\"] and tool != w[\"tool\"]) or ts - w[\"ts\"] > WAIT_GRACE):",
            "+         if key == (w.get(\"key\") or w[\"who\"]) and ((tool and w[\"tool\"] and tool != w[\"tool\"]) or ts - w[\"ts\"] > WAIT_GRACE):",
            "              self.waiting = None",
            "              return",
            "-         self.current = {\"ts\": w[\"ts\"], \"who\": w[\"who\"], \"kind\": \"wait\", \"what\": w[\"what\"], \"detail\": w[\"detail\"],",
            "-                         \"target\": \"\"}",
            "+         self.current = {\"ts\": w[\"ts\"], \"who\": w[\"who\"], \"key\": w.get(\"key\") or w[\"who\"], \"kind\": \"wait\",",
            "+                         \"what\": w[\"what\"], \"detail\": w[\"detail\"], \"target\": \"\"}",
            "  ",
            "      def _next_turn(self, ts):"
        ],
        [
            "          # not from a group that did the work already: the plan was that group's",
            "          keep = self.list_planned and self.list_ts and not self.list_passed and not self.has_work()",
            "-         if self.steps or self.task:         # the task that ends here goes to the history, whole",
            "+         if self.steps or self.task:         # the task that ends here goes to the history, whole (with its ephemeral team)",
            "              self.history.append(self.snapshot())",
            "              del self.history[:-HISTORY_MAX]",
            "-         self.steps, self.files, self.worked, self.build, self.tests, self.say = [], {}, set(), None, None, None",
            "-         self.now_by, self.whys = {}, {}     # 7.1: a status line's why counts for its own task only",
            "+         self.steps, self.step_keys, self.files, self.build, self.tests, self.say = [], [], {}, None, None, None",
            "+         # 10.46: keep only still-running background subagents across the new prompt boundary",
            "+         self.ephemeral = dict((k, dict(v)) for k, v in self.ephemeral.items() if k in self.active)",
            "+         self.actor_meta = dict((k, dict(v)) for k, v in self.actor_meta.items() if k in self.active)",
            "+         self.static_note = dict((k, v) for k, v in self.static_note.items() if k in self.active)",
            "+         self.worked = set(self.active)",
            "+         self.now_by = dict((k, v) for k, v in self.now_by.items() if k in self.active)",
            "+         self.whys = {}                      # 7.1: a status line's why counts for its own task only",
            "          if keep:",
            "              self.list_passed = True"
        ],
        [
            "  ",
            "      def others_at_work(self, headline_who):",
            "-         \"\"\"The specialists that run now beside the one in the headline: [(who, its latest line)], oldest first.\"\"\"",
            "+         \"\"\"The specialists/helpers that run now beside the one in the headline: [(actor_key, its latest line)], oldest first.\"\"\"",
            "          return sorted(((w, line) for w, line in self.now_by.items() if w in self.active and w != headline_who),",
            "                        key=lambda item: self.active.get(item[0], 0))"
        ],
        [
            "      # -- what to show ---------------------------------------------------------------------------------------------",
            "      def view(self, now=None):",
            "-         \"\"\"The headline block: {\"kind\", \"who\", \"what\", \"sub\", \"why\"} for this moment.\"\"\"",
            "+         \"\"\"The headline block: {\"kind\", \"who\", \"key\", \"what\", \"sub\", \"why\"} for this moment.\"\"\"",
            "          now = now or time.time()",
            "          cur = self.current",
            "          if self.frozen:             # a task of the history: how it ended",
            "              took = max(0, self.finished - self.task_started)",
            "-             return {\"kind\": \"done\", \"who\": DIRECTOR, \"what\": self.title() or \"A task without a name\",",
            "+             return {\"kind\": \"done\", \"who\": DIRECTOR, \"key\": DIRECTOR, \"what\": self.title() or \"A task without a name\",",
            "                      \"sub\": \"%s %s, after %s\" % (\"Finished\" if self.closed else \"Ended\", stamp(self.finished, now),",
            "                                                  clock(took)),",
            "                      \"why\": \"\", \"since\": self.finished}",
            "          if self.finished and (not cur or self.finished >= cur[\"ts\"]):",
            "-             return {\"kind\": \"done\" if now - self.finished < 30 else \"idle\", \"who\": DIRECTOR,",
            "+             return {\"kind\": \"done\" if now - self.finished < 30 else \"idle\", \"who\": DIRECTOR, \"key\": DIRECTOR,",
            "                      \"what\": \"Finished\" if now - self.finished < 30 else \"Waiting for your next request\",",
            "                      \"sub\": short(self.task, 90) if self.task else \"\", \"why\": \"\", \"since\": self.finished}"
        ],
        [
            "              # silence for longer than the work explains: say so, and say what the last sign of life was",
            "              last = cur[\"what\"] if (cur and (not say or cur[\"ts\"] >= say[\"ts\"])) else (say[\"what\"] if say else \"\")",
            "-             return {\"kind\": \"quiet\", \"who\": cur[\"who\"] if cur else DIRECTOR,",
            "+             cwho = cur[\"who\"] if cur else DIRECTOR",
            "+             ckey = (cur.get(\"key\") or cwho) if cur else DIRECTOR",
            "+             return {\"kind\": \"quiet\", \"who\": cwho, \"key\": ckey,",
            "                      \"what\": \"No news since %s\" % stamp(self.news(), now), \"sub\": (\"Last: \" + last) if last else \"\",",
            "                      \"why\": (\"for: \" + self.task) if self.task else \"\", \"since\": self.news()}"
        ],
        [
            "              if say and say[\"what\"]:",
            "                  # only the agent's own words so far (an agent without hook lines, or the very start of a task)",
            "-                 return {\"kind\": \"think\", \"who\": say[\"who\"] or DIRECTOR, \"what\": say[\"what\"], \"sub\": \"\",",
            "+                 swho = say[\"who\"] or DIRECTOR",
            "+                 skey = say.get(\"key\") or swho",
            "+                 return {\"kind\": \"think\", \"who\": swho, \"key\": skey, \"what\": say[\"what\"], \"sub\": \"\",",
            "                          \"why\": say[\"why\"] or ((\"for: \" + self.task) if self.task else \"\"), \"since\": say[\"ts\"]}",
            "-             return {\"kind\": \"idle\", \"who\": DIRECTOR, \"what\": \"No agent is working\", \"sub\": \"\", \"why\": \"\", \"since\": now}",
            "+             return {\"kind\": \"idle\", \"who\": DIRECTOR, \"key\": DIRECTOR, \"what\": \"No agent is working\", \"sub\": \"\",",
            "+                     \"why\": \"\", \"since\": now}",
            "          kind = cur[\"kind\"]",
            "          if now - self.news() > IDLE_AFTER and kind != \"wait\":",
            "              kind = \"think\"",
            "          what, sub, why = cur[\"what\"], cur[\"detail\"], \"\"",
            "+         cur_key = cur.get(\"key\") or cur[\"who\"]",
            "+         say_key = say.get(\"key\") if say else None",
            "          # an agent's own line counts for its own work only, and never hides a question, a stop or a hand-off",
            "-         mine = bool(say) and say[\"who\"] in (None, cur[\"who\"]) and (say[\"who\"] is not None or cur[\"who\"] == DIRECTOR",
            "-                                                                    or say[\"ts\"] >= cur[\"ts\"] - 30)",
            "+         if say and say_key and cur_key and say_key != cur_key and say[\"who\"] is not None:",
            "+             mine = False",
            "+         else:",
            "+             mine = bool(say) and (say[\"who\"] in (None, cur[\"who\"]) or (say_key and say_key == cur_key)) and \\",
            "+                 (say[\"who\"] is not None or cur[\"who\"] == DIRECTOR or say[\"ts\"] >= cur[\"ts\"] - 30)",
            "          if mine and say[\"what\"] and now - say[\"ts\"] < SAY_FRESH and kind not in (\"wait\", \"blocked\", \"delegate\"):",
            "              sub = cur[\"what\"] if cur[\"what\"] != say[\"what\"] else cur[\"detail\"]"
        ],
        [
            "          elif self.task:",
            "              why = \"for: \" + self.task",
            "-         return {\"kind\": kind, \"who\": cur[\"who\"], \"what\": what, \"sub\": sub, \"why\": why, \"since\": cur[\"ts\"]}",
            "+         return {\"kind\": kind, \"who\": cur[\"who\"], \"key\": cur_key, \"what\": what, \"sub\": sub, \"why\": why,",
            "+                 \"since\": cur[\"ts\"]}",
            "  ",
            "  "
        ],
        [
            "          sid = str(sid).strip() if isinstance(sid, (str, int)) and not isinstance(sid, bool) else \"\"",
            "          who = str(e.get(\"who\") or \"\")",
            "-         helper = who not in (\"\", DIRECTOR, \"main\", \"unknown\")",
            "+         aid = str(e.get(\"id\") or \"\").strip()[:64]",
            "+         helper = who not in (\"\", DIRECTOR, \"main\", \"unknown\") or bool(aid)",
            "          if sid in self.feeds and sid:",
            "              return self.feeds[sid]"
        ],
        [
            "          if helper:",
            "              for feed in self.feeds.values():",
            "-                 if who in feed.active:",
            "+                 if (aid and aid in feed.active) or (who and who in feed.active) or \\",
            "+                         (who and any(feed.base_role(k) == who for k in feed.active)):",
            "                      return feed",
            "          return self._front or (self.feeds[\"\"] if \"\" in self.feeds else self._new(\"\"))"
        ],
        [
            "                  len(blocks), \"\" if len(blocks) == 1 else \"s\", added, \"\" if added == 1 else \"s\", removed), (\"sum\",))",
            "          for b in blocks:",
            "-             text.insert(\"end\", role_label(b[\"who\"]), (\"who\",))",
            "+             text.insert(\"end\", b.get(\"label\") or role_label(b[\"who\"]), (\"who\",))",
            "              text.insert(\"end\", \"   \" + time.strftime(\"%H:%M:%S\", time.localtime(b[\"ts\"])) + \"\\n\", (\"when\",))",
            "              text.insert(\"end\", \"What: %s\\n\" % b[\"what\"], (\"what\",))"
        ],
        [
            "      # -- drawing ----------------------------------------------------------------------------------------------------",
            "      def role_color(self, who):",
            "-         if who in (DIRECTOR, YOU):          # 7.6: the human's own words in a group that goes on",
            "+         df = getattr(self, \"df\", None)",
            "+         base = df.base_role(who) if (df is not None and hasattr(df, \"base_role\")) else (who or DIRECTOR)",
            "+         if base in (DIRECTOR, YOU):         # 7.6: the human's own words in a group that goes on",
            "              return TEXT",
            "-         if who not in self.colors:",
            "+         if base not in self.colors:",
            "              order = self.feed.roles",
            "-             i = order.index(who) if who in order else len(self.colors)",
            "-             self.colors[who] = ROLE_COLORS[i % len(ROLE_COLORS)]",
            "-         return self.colors[who]",
            "+             i = order.index(base) if base in order else len(self.colors)",
            "+             self.colors[base] = ROLE_COLORS[i % len(ROLE_COLORS)]",
            "+         return self.colors[base]",
            "  ",
            "      def fit(self, text, font, width):"
        ],
        [
            "          end = self._top_buttons(W, s)[0][1] - 4 * s - ((f_small.measure(timer) + 18 * s) if timer else 0)",
            "          who = v[\"who\"] if busy or kind == \"wait\" else \"\"",
            "+         wkey = (v.get(\"key\") or who) if who else \"\"",
            "+         wname = df.actor_label(wkey) if wkey else \"\"",
            "          what = \" \".join(str(v[\"what\"] or KIND_WORDS.get(kind, kind)).split())",
            "          why = \" \".join(str(v.get(\"why\") or \"\").split())",
            "          if who:",
            "-             name = role_label(who)",
            "-             c.create_text(x, hh / 2, anchor=\"w\", text=name, fill=self.role_color(who), font=f_name)",
            "-             x += f_name.measure(name) + 6 * s",
            "+             c.create_text(x, hh / 2, anchor=\"w\", text=wname, fill=self.role_color(wkey), font=f_name)",
            "+             x += f_name.measure(wname) + 6 * s",
            "          room = max(0, end - x)",
            "          why_text = (why if why.startswith(\"for: \") else \"why: \" + why) if why else \"\""
        ],
        [
            "          self._help(24 * s, 0, end, hh, \"bar\")",
            "          self.tips.append((24 * s, 0, end, hh, \"barline\", \"\\n\".join(",
            "-             x for x in ((role_label(who) + \": \" if who else \"\") + what, why_text) if x)))",
            "+             x for x in ((wname + \": \" if wname else \"\") + what, why_text) if x)))",
            "          if timer:",
            "              tx0 = end + 6 * s"
        ],
        [
            "          self._help(W - 64 * s, top, W - 8 * s, top + 14 * s, \"since\")",
            "          who = v[\"who\"]",
            "-         wcol = self.role_color(who)",
            "-         role_text = (\"EARLIER TASK\" if df.frozen else \"ANOTHER SESSION: \" + role_label(who).upper()) \\",
            "-             if past else role_label(who).upper()",
            "+         wkey = v.get(\"key\") or who",
            "+         wcol = self.role_color(wkey)",
            "+         wname = df.actor_label(wkey)",
            "+         role_text = (\"EARLIER TASK\" if df.frozen else \"ANOTHER SESSION: \" + wname.upper()) \\",
            "+             if past else wname.upper()",
            "          self._chip(c, tx, top + 7 * s, role_text, HIST_COLOR if past else wcol, self.font(9 * s, True), s)",
            "          since = ago(now - v[\"since\"]) if v.get(\"since\") else \"\""
        ],
        [
            "          self._section(x0 + 8 * s, y0 + 5 * s, \"ACTIONS\", s, col if not past else HIST_COLOR, key=\"steps\",",
            "                        drag_end=x1 - 8 * s)",
            "-         others = df.others_at_work(v[\"who\"]) if kind != \"quiet\" else []",
            "+         head_key = v.get(\"key\") or v[\"who\"]",
            "+         others = df.others_at_work(head_key) if kind != \"quiet\" else []",
            "          yy = y0 + 23 * s",
            "          n = int(max(0, (y1 - yy - 4 * s) // row_h))"
        ],
        [
            "          pad_r = 14 * s",
            "  ",
            "-         def row(ry, rwho, rkind, rwhat, rwhy, when, key, pulse=False, same_why=False):",
            "+         def row(ry, rwho, rkind, rwhat, rwhy, when, key, pulse=False, same_why=False, rkey=None):",
            "              \"\"\"One row: the kind's sign, who, what, and the why right after it.\"\"\"",
            "              if self.lit(key):"
        ],
        [
            "              self.hover_rects.append((x0 + 2 * s, ry, x1 - 12 * s, ry + row_h, key))",
            "              scol = KIND_COLORS.get(rkind, DIM)",
            "-             rcol = self.role_color(rwho)",
            "+             disp_key = rkey or rwho",
            "+             rcol = self.role_color(disp_key)",
            "              ix = x0 + 6 * s",
            "              if pulse:"
        ],
        [
            "              elif not self._small_sign(c, rkind, ix, ry + 1 * s, row_h - 2 * s):",
            "                  mini_icon(c, rkind, ix, ry + 1 * s, row_h - 2 * s, scol)",
            "-             name = role_label(rwho)",
            "+             name = df.actor_label(disp_key)",
            "              nx = ix + 20 * s",
            "              c.create_text(nx, ry + row_h / 2, anchor=\"w\", text=name, fill=rcol, font=f_name)"
        ],
        [
            "              keep = max(36 * s, f_time.measure(when) + 18 * s) if when else 14 * s",
            "              room_w = max(12 * s, x1 - pad_r - keep - x)",
            "-             why = (SAME_WHY if same_why else \"why: \" + \" \".join(str(rwhy).split())) if rwhy else \"\"",
            "+             full_why = \" \".join(str(rwhy).split()) if rwhy else \"\"",
            "+             why = (SAME_WHY if same_why else \"why: \" + full_why) if full_why else \"\"",
            "              rf, wf = f_row, f_why",
            "              k, fits = self._fit_k(room_w, [(rwhat or \"\", 10 * s, False), (why, 10 * s, True)], 9 * s)"
        ],
        [
            "                  c.create_text(x, ry + row_h / 2, anchor=\"w\", text=self.fit(rwhat, rf, room_w), fill=TEXT,",
            "                                font=rf)",
            "+             if same_why and full_why:",
            "+                 # 10.46: hovering a ▲ row shows the full shared reason without scrolling back up",
            "+                 self.tips.append((x0 + 2 * s, ry, x1 - 12 * s, ry + row_h, key, \"why: \" + full_why))",
            "              if when and x1 - x0 > 120 * s:",
            "                  c.create_text(x1 - pad_r, ry + row_h / 2, anchor=\"e\", fill=FAINT, font=f_time, text=when)",
            "  ",
            "          rem = n",
            "-         for owho, line in others[:max(0, rem - 1) if rem > 1 else rem]:",
            "+         for okey, line in others[:max(0, rem - 1) if rem > 1 else rem]:",
            "+             owho = line.get(\"who\") or df.base_role(okey)",
            "              row(yy, owho, line.get(\"kind\", \"think\"), line[\"what\"], line.get(\"why\"),",
            "-                 ago(now - line[\"ts\"]) if self.shown(\"timers\") else \"\", (\"at work\", owho, line[\"what\"]), pulse=True)",
            "+                 ago(now - line[\"ts\"]) if self.shown(\"timers\") else \"\", (\"at work\", okey, line[\"what\"]),",
            "+                 pulse=True, rkey=okey)",
            "              yy += row_h",
            "              rem -= 1",
            "-         above = set((w, line[\"what\"]) for w, line in others)",
            "+         above = set((k, line[\"what\"]) for k, line in others)",
            "          in_headline = bool(df.current and df.steps and not past and kind not in (\"done\", \"idle\", \"quiet\") and",
            "                             df.steps[-1][3] in (v[\"what\"], v[\"sub\"]))",
            "-         acts = [st for st in (df.steps[:-1] if in_headline else df.steps) if (st[1], st[3]) not in above]",
            "+         pairs = list(zip(df.steps, df.step_key_list()))",
            "+         if in_headline:",
            "+             pairs = pairs[:-1]",
            "+         acts = [(st, sk) for st, sk in pairs if (sk, st[3]) not in above and (st[1], st[3]) not in above]",
            "          off = self.scrolled(\"steps\", (df.task_started, past), len(acts), rem) if rem else 0",
            "          steps = acts[max(0, len(acts) - rem - off):len(acts) - off] if rem else []"
        ],
        [
            "          self._help(x0, y0, x1, y1, \"actions\")",
            "          shown_rows = list(reversed(steps))",
            "-         for i, (ts, swho, skind, swhat, swhy) in enumerate(shown_rows):",
            "+         for i, ((ts, swho, skind, swhat, swhy), skey) in enumerate(shown_rows):",
            "              when = (stamp(ts, now) if past else ago(now - ts)) if self.shown(\"timers\") else \"\"",
            "-             below = shown_rows[i + 1][4] if i + 1 < len(shown_rows) else \"\"",
            "-             row(yy, swho, skind, swhat, swhy, when, (\"step\", ts, swho, swhat),",
            "-                 same_why=bool(swhy) and \" \".join(str(swhy).split()) == \" \".join(str(below or \"\").split()))",
            "+             above_why = shown_rows[i - 1][0][4] if i > 0 else \"\"",
            "+             row(yy, swho, skind, swhat, swhy, when, (\"step\", ts, skey, swhat),",
            "+                 same_why=bool(swhy) and i > 0 and \" \".join(str(swhy).split()) == \" \".join(str(above_why or \"\").split()),",
            "+                 rkey=skey)",
            "              yy += row_h",
            "          if rem:"
        ],
        [
            "                  self._section(hx, hy, label, s, KIND_COLORS[\"delegate\"], key=\"team\")",
            "                  active = set() if v[\"kind\"] in (\"quiet\", \"idle\", \"done\") else set(self.df.active)",
            "+                 wkey = v.get(\"key\") or v[\"who\"]",
            "                  if v[\"who\"] != DIRECTOR and v[\"kind\"] not in (\"idle\", \"done\", \"quiet\"):",
            "-                     active.add(v[\"who\"])",
            "-                 words = \", \".join(role_label(n) for n in sorted(active)) + \" at work\" if active else \"\"",
            "+                     active.add(wkey)",
            "+                 words = \", \".join(self.df.actor_label(n) for n in sorted(active, key=lambda k: self.df.actor_label(k).lower())) + \" at work\" if active else \"\"",
            "              else:",
            "                  label = \"FILES\""
        ],
        [
            "  ",
            "      def _team(self, x, y, w, h, s, t, v):",
            "-         \"\"\"The Director on top, the specialists below as round badges (7.5: without initials, the owner's wish; the",
            "-         names stand under them); whoever works glows, with work travelling along its line.\"\"\"",
            "+         \"\"\"The Director on top, optional ephemeral/parallel helpers right below, and the static specialists below as",
            "+         round badges (7.5: without initials, the owner's wish; the names stand under them); whoever works glows,",
            "+         with work travelling along its line.\"\"\"",
            "          c = self.bc",
            "+         df = self.df",
            "          f = self.font(9 * s)",
            "          self._help(x - 8 * s, y - 5 * s, x + w + 12 * s, y + h + 9 * s, \"team\")"
        ],
        [
            "          # nobody is lit while the window has no news (6.8): whoever ran when the agent was interrupted stopped too",
            "          resting = v[\"kind\"] in (\"idle\", \"done\", \"quiet\")",
            "-         active = set() if v[\"kind\"] == \"quiet\" else set(self.df.active)",
            "+         active = set() if v[\"kind\"] == \"quiet\" else set(df.active)",
            "+         wkey = v.get(\"key\") or v[\"who\"]",
            "          if v[\"who\"] != DIRECTOR and not resting:",
            "-             active.add(v[\"who\"])",
            "+             active.add(wkey)",
            "          if active:",
            "+             names = [df.actor_label(n) for n in sorted(active, key=lambda k: df.actor_label(k).lower())]",
            "              c.create_text(x + w, y + 7 * s, anchor=\"e\", fill=DIM, font=f,",
            "-                           text=self.fit(\", \".join(role_label(n) for n in sorted(active)) + \" at work\", f, w - 50 * s))",
            "+                           text=self.fit(\", \".join(names) + \" at work\", f, w - 50 * s))",
            "          director_on = not active and not resting",
            "          dx, dy = x + w / 2, y + 26 * s",
            "          r = 8 * s",
            "-         # every specialist gets a badge, however many there are (custom roles and helpers the hooks saw included):",
            "-         # rows with names while they fit, then smaller dots without names; what still does not fit is counted",
            "-         # the team is the project's, also for a task of the history (its file knows only who worked on it)",
            "+         ephemeral = dict(getattr(df, \"ephemeral\", {}) or {})",
            "+         eph_keys = sorted(ephemeral.keys(), key=lambda k: (",
            "+             0 if k in active else 1,",
            "+             ephemeral[k].get(\"started\", 0.0) if k in active else -(ephemeral[k].get(\"stopped\") or ephemeral[k].get(\"started\", 0.0)),",
            "+             k))",
            "+         # Static roster: project's configured specialists (never ephemeral instance keys)",
            "          roles = list(self.feed.roles)",
            "-         for who in sorted(self.df.worked):",
            "-             if who != DIRECTOR and who not in roles:",
            "+         for who in sorted(df.worked):",
            "+             if who != DIRECTOR and who not in roles and who not in ephemeral:",
            "                  roles.append(who)",
            "          n = len(roles)",
            "          top = y + 44 * s",
            "+ ",
            "+         # 10.46: when ad-hoc or parallel ephemeral helpers exist, place them in a compact row directly below Director",
            "+         # (above the static specialists) so comets travel straight from Director without crossing static nodes.",
            "+         eph_spots, eph_hidden, eph_more_at, eph_er, eph_fs = {}, [], None, 6.0 * s, 8 * s",
            "+         eph_cell_w = w",
            "+         if eph_keys:",
            "+             eph_top = y + 39 * s",
            "+             avail_all = max(16 * s, y + h - eph_top)",
            "+             tight = bool(n) and avail_all < 56 * s",
            "+             eph_er = (4.5 if tight else 5.8) * s",
            "+             eph_fs = (7.5 if tight else 8.0) * s",
            "+             eph_need = (2 * eph_er + (12 if tight else 14) * s)",
            "+             eph_need = min(eph_need, avail_all - (18 * s if n and avail_all > 34 * s else 0))",
            "+             min_cw = (40 if len(eph_keys) <= 4 else 32) * s",
            "+             eph_fit = max(1, int(w // min_cw))",
            "+             if len(eph_keys) > eph_fit:",
            "+                 keep_e = max(1, eph_fit - 1)",
            "+                 eph_shown, eph_hidden = eph_keys[:keep_e], eph_keys[keep_e:]",
            "+                 eph_slots = eph_shown + [None]",
            "+             else:",
            "+                 eph_slots = list(eph_keys)",
            "+             eph_cell_w = w / float(max(1, len(eph_slots)))",
            "+             epy = eph_top + eph_er + 2 * s",
            "+             for i, ek in enumerate(eph_slots):",
            "+                 epx = x + w * (i + 0.5) / float(len(eph_slots))",
            "+                 if ek is None:",
            "+                     eph_more_at = (epx, epy)",
            "+                 else:",
            "+                     eph_spots[ek] = (epx, epy)",
            "+             if n and eph_top + eph_need + 4 * s < y + h - 8 * s:",
            "+                 div_y = eph_top + eph_need + 1 * s",
            "+                 _line(c, x + 6 * s, div_y, x + w - 6 * s, div_y, fill=mix(LINE, CARD, 0.35), width=max(1, 0.8 * s))",
            "+                 top = div_y + 3 * s",
            "+             else:",
            "+                 top = min(y + h, eph_top + eph_need + 2 * s)",
            "+ ",
            "          room = max(12 * s, y + h - top)",
            "          # 7.95, the owner: \"some of these sub-agents sometimes lose their labels\". Rows with names were laid out"
        ],
        [
            "          layouts = [(r * 0.95, 9 * s, 40 * s, 2 * r * 0.95 + 14 * s), (6 * s, 8 * s, 34 * s, 24 * s)]",
            "          for rr, fs, cell_w, need in layouts:",
            "-             per_row = max(1, min(n, max(3, int(w // cell_w)))) if n else 1",
            "+             per_row = max(1, min(n, max(1, int(w // cell_w)))) if n else 1",
            "              rows_n = -(-n // per_row) if n else 0",
            "              if not rows_n or rows_n * need <= room + 0.5 * s:"
        ],
        [
            "              fit_rows = int((room + 0.5 * s) // need)",
            "              keep = max(1, per_row * fit_rows - 1)",
            "-             roles.sort(key=lambda who: (who not in active, who not in self.df.worked))   # stable: else the team's order",
            "+             roles.sort(key=lambda who: (who not in active, who not in df.worked))   # stable: else the team's order",
            "              roles, hidden = roles[:keep], roles[keep:]",
            "              more = \"+%d more\" % len(hidden)"
        ],
        [
            "                  keep = max(1, per_row * fit_rows - 2)",
            "                  # whoever works or worked stays in the picture",
            "-                 roles.sort(key=lambda who: (who not in active, who not in self.df.worked))",
            "+                 roles.sort(key=lambda who: (who not in active, who not in df.worked))",
            "                  roles, hidden = roles[:keep], roles[keep:]",
            "                  rows_n = fit_rows"
        ],
        [
            "          for ri, row in enumerate(rows):",
            "              for i, who in enumerate(row):",
            "-                 py = (y + h * 0.72 - 8 * s) if (named and rows_n == 1) else (top + row_h * ri + rr + 2 * s)",
            "+                 if named and rows_n == 1 and not eph_keys:",
            "+                     py = y + h * 0.72 - 8 * s",
            "+                 else:",
            "+                     py = top + row_h * ri + rr + 2 * s",
            "                  if who is None:",
            "                      more_at = (x + w * (i + 0.5) / len(row), py)"
        ],
        [
            "                  c.create_text(x + w, y + h - 4 * s, anchor=\"e\", text=\"+%d more\" % len(hidden), fill=FAINT, font=f)",
            "                  self.tips.append((x + w - 60 * s, y + h - 12 * s, x + w, y + h + 4 * s, (\"team\", \"more\"), tip))",
            "+         if eph_hidden and eph_more_at:",
            "+             enames = [df.actor_label(k) for k in eph_hidden]",
            "+             etip = \"More helpers: \" + \", \".join(enames[:20]) + (\" and %d more\" % (len(enames) - 20)",
            "+                                                                 if len(enames) > 20 else \"\")",
            "+             fm = self.font(eph_fs)",
            "+             em_txt = \"+%d more\" % len(eph_hidden)",
            "+             c.create_text(eph_more_at[0], eph_more_at[1], anchor=\"center\", text=em_txt, fill=DIM, font=fm)",
            "+             half = fm.measure(em_txt) / 2.0 + 2 * s",
            "+             self.tips.append((eph_more_at[0] - half, eph_more_at[1] - 7 * s, eph_more_at[0] + half,",
            "+                               eph_more_at[1] + 7 * s, (\"team\", \"eph_more\"), etip))",
            "  ",
            "-         def curve(px, py):",
            "+         def curve(px, py, rad):",
            "              \"\"\"The line from the Director down to a badge: one soft S (a cubic curve, drawn as a polyline).\"\"\"",
            "-             my = (dy + r + py - rr) / 2.0",
            "-             return [(dx, dy + r), (dx, my), (px, my), (px, py - rr)]",
            "+             my = (dy + r + py - rad) / 2.0",
            "+             return [(dx, dy + r), (dx, my), (px, my), (px, py - rad)]",
            "  ",
            "          def samples(pts, n=14):"
        ],
        [
            "              return (q ** 3 * p0[0] + 3 * q * q * u * p1[0] + 3 * q * u * u * p2[0] + u ** 3 * p3[0],",
            "                      q ** 3 * p0[1] + 3 * q * q * u * p1[1] + 3 * q * u * u * p2[1] + u ** 3 * p3[1])",
            "-         for who, (px, py) in spots.items():",
            "-             on = who in active",
            "-             pts = curve(px, py)",
            "-             col = self.role_color(who)",
            "+ ",
            "+         def draw_link(px, py, rad, col, on):",
            "+             pts = curve(px, py, rad)",
            "              _line(c, *_flat(samples(pts)), fill=mix(col, CARD, 0.25) if on else LINE,",
            "-                           width=max(1, (1.8 if on else 1) * s), capstyle=\"round\", joinstyle=\"round\")",
            "+                   width=max(1, (1.8 if on else 1) * s), capstyle=\"round\", joinstyle=\"round\")",
            "              if on:",
            "                  def comet(cc, tt, pts=pts, col=col):",
            "                      u = (tt * 0.75) % 1.0",
            "-                     for k, (back, rad, mixk) in enumerate(((0.08, 2.6, 0.55), (0.04, 2.2, 0.3), (0.0, 2.0, 0.0))):",
            "+                     for k, (back, rad_c, mixk) in enumerate(((0.08, 2.6, 0.55), (0.04, 2.2, 0.3), (0.0, 2.0, 0.0))):",
            "                          uu = max(0.0, u - back)",
            "                          fade = math.sin(math.pi * uu)",
            "                          qx, qy = along(pts, uu)",
            "-                         g = rad * s * (0.6 + 0.4 * fade)",
            "+                         g = rad_c * s * (0.6 + 0.4 * fade)",
            "                          _oval(cc, qx - g, qy - g, qx + g, qy + g, outline=\"\",",
            "-                                        fill=mix(mix(col, CARD, mixk), CARD, 1 - fade))",
            "+                               fill=mix(mix(col, CARD, mixk), CARD, 1 - fade))",
            "                  self.moving(c, comet)",
            "+ ",
            "+         for who, (px, py) in spots.items():",
            "+             draw_link(px, py, rr, self.role_color(who), who in active)",
            "+         for ek, (epx, epy) in eph_spots.items():",
            "+             draw_link(epx, epy, eph_er, self.role_color(ek), ek in active)",
            "          # the Director",
            "          if director_on:"
        ],
        [
            "                        outline=TEXT, width=max(1, 1.4 * s))",
            "          c.create_text(dx + r + 5 * s, dy, anchor=\"w\", text=\"Director\", fill=TEXT if director_on else DIM, font=f)",
            "+         # Ephemeral helper badges (double-ringed to distinguish ad-hoc/parallel helpers from static roles)",
            "+         fn_e = self.font(eph_fs)",
            "+         for ek, (epx, epy) in eph_spots.items():",
            "+             col = self.role_color(ek)",
            "+             on = ek in active",
            "+             if on:",
            "+                 self.moving(c, lambda cc, tt, px=epx, py=epy, col=col, er=eph_er: _oval(cc,",
            "+                     px - er - (2.4 + 2.2 * wave(tt, 4)) * s, py - er - (2.4 + 2.2 * wave(tt, 4)) * s,",
            "+                     px + er + (2.4 + 2.2 * wave(tt, 4)) * s, py + er + (2.4 + 2.2 * wave(tt, 4)) * s,",
            "+                     outline=mix(col, CARD, 0.25 + 0.65 * wave(tt, 4)), width=max(1, 1.1 * s)))",
            "+             # Subtle outer halo ring marks an ephemeral/ad-hoc badge",
            "+             _oval(c, epx - eph_er - 1.8 * s, epy - eph_er - 1.8 * s,",
            "+                   epx + eph_er + 1.8 * s, epy + eph_er + 1.8 * s,",
            "+                   fill=\"\", outline=mix(col, CARD, 0.45 if on else 0.72), width=max(1, 0.9 * s))",
            "+             _oval(c, epx - eph_er, epy - eph_er, epx + eph_er, epy + eph_er,",
            "+                   fill=col if on else mix(col, CARD, 0.78),",
            "+                   outline=col if on else mix(col, LINE, 0.4), width=max(1, 1.2 * s))",
            "+             lbl_y = epy + eph_er + 6.5 * s",
            "+             bottom = epy + eph_er + 2 * s",
            "+             if lbl_y + 4 * s <= y + h:",
            "+                 c.create_text(epx, lbl_y, anchor=\"center\",",
            "+                               text=self.fit(df.actor_short(ek), fn_e, max(16 * s, eph_cell_w - 3 * s)),",
            "+                               fill=col if on else DIM, font=fn_e)",
            "+                 bottom = lbl_y + 5 * s",
            "+             lbl = df.actor_label(ek)",
            "+             base_lbl = role_label(df.base_role(ek))",
            "+             head = (\"%s (%s)\" % (lbl, base_lbl)) if base_lbl and base_lbl.lower() != lbl.lower() else lbl",
            "+             self.tips.append((epx - max(eph_er, 10 * s), epy - eph_er - 2 * s,",
            "+                               epx + max(eph_er, 10 * s), bottom, (\"team\", \"eph\", ek),",
            "+                               \"%s: %s\" % (head, \"working now\" if on else \"finished this turn\")))",
            "+         # Static specialist badges",
            "+         static_notes = getattr(df, \"static_note\", {}) or {}",
            "          for who, (px, py) in spots.items():",
            "              col = self.role_color(who)",
            "-             on, did = who in active, who in self.df.worked",
            "+             on, did = who in active, who in df.worked",
            "              if on:",
            "                  self.moving(c, lambda cc, tt, px=px, py=py, col=col: _oval(cc,"
        ],
        [
            "                                font=fn)",
            "                  bottom = py + rr + 13 * s",
            "-             # 7.95: under the pointer, who it is and what it did in this task",
            "+             # 7.95: under the pointer, who it is and what it did in this task (plus custom Role note if given)",
            "+             note = static_notes.get(who)",
            "+             base_name = role_label(who)",
            "+             head = (\"%s (%s)\" % (base_name, note)) if (note and note.lower() != base_name.lower()) else base_name",
            "              self.tips.append((px - max(rr, 10 * s), py - rr - 2 * s, px + max(rr, 10 * s), bottom, (\"team\", who),",
            "-                               \"%s: %s\" % (role_label(who), \"working now\" if on else",
            "+                               \"%s: %s\" % (head, \"working now\" if on else",
            "                                            \"worked on this task\" if did else \"not in this task yet\")))",
            "  "
        ]
    ],
    "AgentKit/tools/uak_main.py": [
        [
            "  ",
            "  ",
            "+ def _git_worktree_main(path):",
            "+     \"\"\"10.46: if `path` sits inside a linked git worktree (a `.git` file pointing into `<main>/.git/worktrees/<name>`),",
            "+     return `(worktree_root, main_repo_root)` as real paths; else `(None, None)`. Pure file read, no subprocess.\"\"\"",
            "+     try:",
            "+         cur = os.path.realpath(os.path.abspath(path))",
            "+     except OSError:",
            "+         return None, None",
            "+     if not os.path.isdir(cur):",
            "+         cur = os.path.dirname(cur)",
            "+     for _ in range(40):",
            "+         dotgit = os.path.join(cur, \".git\")",
            "+         if os.path.isdir(dotgit):",
            "+             return None, None           # already in the main repo",
            "+         if os.path.isfile(dotgit):",
            "+             try:",
            "+                 line = read_text(dotgit).splitlines()[0].strip()",
            "+             except (OSError, IOError, IndexError):",
            "+                 return None, None",
            "+             if not line.lower().startswith(\"gitdir:\"):",
            "+                 return None, None",
            "+             gd = line.split(\":\", 1)[1].strip()",
            "+             if not os.path.isabs(gd):",
            "+                 gd = os.path.join(cur, gd)",
            "+             gd = os.path.realpath(os.path.normpath(gd))",
            "+             common = os.path.join(gd, \"commondir\")",
            "+             main_git = \"\"",
            "+             if os.path.isfile(common):",
            "+                 try:",
            "+                     c = read_text(common).strip()",
            "+                     main_git = os.path.realpath(os.path.normpath(c if os.path.isabs(c) else os.path.join(gd, c)))",
            "+                 except (OSError, IOError):",
            "+                     main_git = \"\"",
            "+             if not main_git and os.path.basename(os.path.dirname(gd)).lower() == \"worktrees\":",
            "+                 main_git = os.path.dirname(os.path.dirname(gd))",
            "+             if main_git and os.path.isdir(main_git):",
            "+                 main_root = os.path.dirname(main_git)",
            "+                 if os.path.isdir(main_root) and os.path.normcase(main_root) != os.path.normcase(cur):",
            "+                     return cur, main_root",
            "+             return None, None",
            "+         parent = os.path.dirname(cur)",
            "+         if parent == cur:",
            "+             return None, None",
            "+         cur = parent",
            "+     return None, None",
            "+ ",
            "+ ",
            "  class Project(object):",
            "      def __init__(self, project_dir):",
            "          self.dir = os.path.abspath(project_dir)",
            "          self.agentkit_dir = os.path.join(self.dir, \"AgentKit\")",
            "-         self.local_dir = os.path.join(self.agentkit_dir, \".local\")",
            "+         # 10.46: when invoked inside a linked git worktree (e.g. Antigravity Workspace: \"branch\"/\"share\"), resolve back",
            "+         # to the main repo's project folder so the accepted rules seal, machine.json (engine root), and .local state stay shared",
            "+         self.worktree_root, self.main_repo_root = _git_worktree_main(self.dir)",
            "+         self.main_dir = self.dir",
            "+         if self.worktree_root and self.main_repo_root:",
            "+             try:",
            "+                 rel_wt = os.path.relpath(os.path.realpath(self.dir), self.worktree_root)",
            "+                 cand = os.path.normpath(os.path.join(self.main_repo_root, rel_wt))",
            "+                 if os.path.isdir(cand):",
            "+                     self.main_dir = os.path.abspath(cand)",
            "+             except ValueError:",
            "+                 pass",
            "+         main_local = os.path.join(self.main_dir, \"AgentKit\", \".local\")",
            "+         if self.main_dir != self.dir and os.path.isdir(os.path.join(self.main_dir, \"AgentKit\")):",
            "+             self.local_dir = main_local",
            "+         else:",
            "+             self.local_dir = os.path.join(self.agentkit_dir, \".local\")",
            "          self.config_path = os.path.join(self.agentkit_dir, \"project.json\")",
            "+         if not os.path.isfile(self.config_path) and self.main_dir != self.dir:",
            "+             alt_cfg = os.path.join(self.main_dir, \"AgentKit\", \"project.json\")",
            "+             if os.path.isfile(alt_cfg):",
            "+                 self.config_path = alt_cfg",
            "          self.machine_path = os.path.join(self.local_dir, \"machine.json\")",
            "          self.config = {}"
        ],
        [
            "  ",
            "  def _doctor_kit(checks, p):",
            "-     \"\"\"The kit's own state: delegation, hooks, touched log, offline setups, conflicts, version control login.\"\"\"",
            "+     \"\"\"The kit's own state: delegation, spawn_agents, hooks, touched log, offline setups, conflicts, version control login.\"\"\"",
            "      delegation = str(cfg_get(p.config, \"delegation\") or \"flexible\")",
            "      _check(checks, \"delegation\", \"info\", \"%s (change it: re-run AgentKit setup, Customize more)\" % delegation)",
            "+     spawn_agents = str(cfg_get(p.config, \"spawn_agents\") or \"ask\")",
            "+     _check(checks, \"spawn agents\", \"info\",",
            "+            \"%s (change it: --spawn-agents never|ask|always or Project rules in the app)\" % spawn_agents)",
            "      _doctor_overlay(checks, p)",
            "      _doctor_rules(checks, p)"
        ],
        [
            "      if not want_hooks and not any(a in set(x for x, _path, _k in _hook_settings_files(p)) for a in agents):",
            "          _check(checks, \"hooks\", \"info\", \"off in project.json; turning them on would change nothing here: this kit \"",
            "-                                         \"has hooks only for Claude Code, Cursor, GitHub Copilot, Gemini CLI and \"",
            "-                                         \"Antigravity, and none of them is in this project's agent list (%s)\"",
            "+                                         \"has hooks only for Claude Code, Codex, Cursor, GitHub Copilot, Gemini CLI, \"",
            "+                                         \"Antigravity, Qwen Code, Factory Droid and Goose, and none of them is in this \"",
            "+                                         \"project's agent list (%s)\"",
            "                 % (\", \".join(agents) or \"none\"))",
            "      elif not want_hooks:"
        ],
        [
            "                        (\"goose\", (\".agents/plugins/ue-agentkit/hooks/hooks.json\",)))",
            "  START_FOLDER_NAMES = {\"claude\": \"Claude Code\", \"gemini\": \"Gemini CLI\", \"qwen\": \"Qwen Code\",",
            "-                       \"factory\": \"Factory Droid\", \"goose\": \"Goose\"}",
            "+                       \"factory\": \"Factory Droid\", \"goose\": \"Goose\", \"antigravity\": \"Antigravity\"}",
            "  HOOKS_ACTIVE_LINE = \"UE AgentKit %s hooks are active\" % UAK_VERSION",
            "  "
        ],
        [
            "      Names that folder (and the project folder's own copy when the .uproject is in a subfolder of it), warns when that",
            "      copy is missing, and says when the hooks last announced a session start.\"\"\"",
            "-     hosts = [(a, files) for a, files in START_FOLDER_HOSTS if any(f.startswith(a + \" \") for f in found)]",
            "+     entries = list(START_FOLDER_HOSTS)",
            "+     ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, \"workspace\") or \".\")))",
            "+     if project_vcs_kind(p) != \"git\" and not os.path.exists(os.path.join(ws, \".git\")) and \\",
            "+             not os.path.exists(os.path.join(ws, \".jj\")):",
            "+         entries.append((\"antigravity\", (\".agents/hooks.json\",)))",
            "+     hosts = [(a, files) for a, files in entries if any(f.startswith(a + \" \") for f in found)]",
            "      if not hosts:",
            "          return",
            "-     ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, \"workspace\") or \".\")))",
            "      pdir = os.path.normpath(p.dir)",
            "      names = \" and \".join(START_FOLDER_NAMES[a] for a, _f in hosts)"
        ],
        [
            "                         \"the folder agents are opened in (%s)\"",
            "                         % (rel, \", \".join(\"`%s`\" % e[\"name\"] for e in extra), ws))",
            "+     if \"antigravity\" in agents:",
            "+         gpath = os.path.join(os.path.expanduser(\"~\"), \".gemini\", \"config\", \"mcp_config.json\")",
            "+         gservers = mcp_file_servers(gpath, \"json\", (\"mcpServers\",)) if os.path.isfile(gpath) else None",
            "+         gentries = editor_mcp_entries(gservers, port if link != \"none\" else None) if gservers else []",
            "+         if gentries:",
            "+             _check(checks, \"MCP config\", \"info\",",
            "+                    \"~/.gemini/config/mcp_config.json also has %s for the editor: Antigravity loads global MCP servers \"",
            "+                    \"in every project\" % \", \".join(\"`%s`\" % e[\"name\"] for e in gentries))",
            "  ",
            "  "
        ],
        [
            "      \"antigravity\": {",
            "          \"tools\": {\"write_to_file\": \"edit\", \"replace_file_content\": \"edit\", \"multi_replace_file_content\": \"edit\",",
            "-                   \"edit_file\": \"edit\", \"write_file\": \"edit\", \"run_command\": \"shell\", \"view_file\": \"read\",",
            "+                   \"edit_file\": \"edit\", \"write_file\": \"edit\", \"create_file\": \"edit\", \"delete_file\": \"edit\",",
            "+                   \"move_file\": \"edit\", \"run_command\": \"shell\", \"send_command_input\": \"shell\", \"view_file\": \"read\",",
            "                    \"read_file\": \"read\", \"list_dir\": \"read\", \"find_by_name\": \"read\", \"grep_search\": \"read\",",
            "                    \"search_web\": \"read\", \"read_url_content\": \"read\"},",
            "          \"call_key\": \"toolCall\", \"tool_key\": \"name\", \"input_key\": \"args\", \"response_key\": None,",
            "-         \"path_keys\": (\"TargetFile\", \"Path\", \"AbsolutePath\", \"FilePath\", \"path\", \"file_path\"),",
            "+         \"path_keys\": (\"TargetFile\", \"Path\", \"AbsolutePath\", \"FilePath\", \"path\", \"file_path\", \"Destination\", \"Source\"),",
            "          \"command_key\": \"CommandLine\", \"command_cwd_key\": \"Cwd\",",
            "          \"subagent_keys\": (), \"who_keys\": (), \"session_key\": \"conversationId\", \"cwd_key\": \"cwd\",",
            "          \"cwd_list_key\": \"workspacePaths\", \"format\": \"antigravity\", \"native_ask\": True,",
            "+         \"prompt_key\": \"lastUserInput\", \"attribution\": True,",
            "      },",
            "      # 9.9, the owner chose \"Safety hooks for more agents\": four hosts whose hooks hand over Claude Code's payload"
        ],
        [
            "      if agent in (\"gemini\", \"antigravity\") and tool.startswith(\"mcp_\") and tool not in ANTIGRAVITY_MCP_TOOLS:",
            "          rest = tool[len(\"mcp_\"):]",
            "-         candidates = ([named] if named else []) + [EDITOR_PROXY_SERVER, EDITOR_SERVER]",
            "+         candidates = ([named] if named else []) + [EDITOR_PROXY_SERVER, EDITOR_SERVER,",
            "+                                                    EDITOR_PROXY_SERVER.replace(\"-\", \"_\"),",
            "+                                                    EDITOR_SERVER.replace(\"-\", \"_\")]",
            "          for spelled in candidates:",
            "              if rest.lower().startswith(spelled.lower() + \"_\"):",
            "                  return spelled, rest[len(spelled) + 1:]",
            "+         m_ed = re.match(r\"^([A-Za-z0-9_.-]*unreal[_-]mcp(?:[_-][A-Za-z0-9.-]+)*?)_(ue_[A-Za-z0-9_]+|call_tool|describe_toolsets?|list_toolsets|.+)$\", rest, re.I)",
            "+         if m_ed:",
            "+             return named or m_ed.group(1), m_ed.group(2)",
            "+         m_ue = re.match(r\"^([A-Za-z0-9_.-]+)_(ue_[A-Za-z0-9_]+|call_tool|describe_toolsets?|list_toolsets)$\", rest, re.I)",
            "+         if m_ue:",
            "+             return named or m_ue.group(1), m_ue.group(2)",
            "          server, sep, name = rest.partition(\"_\")",
            "          if sep and server and name:"
        ],
        [
            "                  if isinstance(edit, dict) and isinstance(edit.get(\"file_path\"), str):",
            "                      self.paths.append(edit[\"file_path\"])",
            "-         # one of the host's own file tools whose file comes under a name this table does not hold (Google documents",
            "-         # no argument names for Antigravity's edit_file and write_file): every text argument whose name holds \"file\"",
            "-         # or \"path\"; path_unknown says that none was found",
            "+         # one of the host's own file tools whose file comes under a name this table does not hold (or an unlisted",
            "+         # Antigravity file/move/delete tool): every text argument whose name holds \"file\", \"path\", \"dest\", \"target\",",
            "+         # or \"source\"; path_unknown says that none was found",
            "          self.path_unknown = False",
            "-         if self.kind == \"edit\" and not self.paths and self.tool in spec[\"tools\"]:",
            "+         if self.kind == \"edit\" and not self.paths and (self.tool in spec[\"tools\"] or agent == \"antigravity\"):",
            "              for key, value in sorted(self.input.items()):",
            "-                 if isinstance(value, str) and value.strip() and re.search(r\"file|path\", str(key), re.I) and \\",
            "+                 if isinstance(value, str) and value.strip() and \\",
            "+                         re.search(r\"file|path|dest|target|source\", str(key), re.I) and \\",
            "                          \"\\n\" not in value and len(value) < 1024:",
            "                      self.paths.append(value.strip())"
        ],
        [
            "          self.subagent = any(self.payload.get(k) for k in spec[\"subagent_keys\"])",
            "          self.knows_subagent = bool(spec[\"subagent_keys\"])",
            "+         self.conversation_id = str(self.payload.get(\"conversationId\") or \"\").strip()",
            "+         self.root_conversation_id = str(self.payload.get(\"rootConversationId\") or \"\").strip()",
            "+         self.agent_id = str(self.payload.get(\"agent_id\") or \"\").strip()",
            "+         self.child_id = \"\"",
            "+         if agent == \"antigravity\" and self.root_conversation_id:",
            "+             # 10.46: Antigravity App 2.38+ / CLI 1.5.22+ send both conversationId and rootConversationId on every",
            "+             # hook call (equal in the Director, distinct in every subagent).",
            "+             self.knows_subagent = True",
            "+             if self.conversation_id and self.conversation_id != self.root_conversation_id:",
            "+                 self.subagent = True",
            "+                 self.child_id = self.conversation_id",
            "+         self.actor_id = self.child_id or self.agent_id",
            "+         self.actor_label = \"\"",
            "+         self.actor_ephemeral = False",
            "+         self.subagent_readonly = False",
            "+         self.subagent_defined_write = False",
            "          self.who = \"\"",
            "          for key in spec[\"who_keys\"]:"
        ],
        [
            "          self.native_ask = bool(spec.get(\"native_ask\"))",
            "          self.answer = spec.get(\"answer\") or spec[\"format\"]      # 9.9: the shape of the answer (Claude's, Goose's ...)",
            "-         raw_session = (self.payload.get(\"rootConversationId\") if agent == \"antigravity\" else None) or \\",
            "+         raw_session = (self.root_conversation_id if agent == \"antigravity\" else None) or \\",
            "              self.payload.get(spec[\"session_key\"])",
            "-         self.session = str(raw_session or \"\")[:16]",
            "+         raw_s = str(raw_session or \"\").strip()",
            "+         if \"/\" in raw_s:",
            "+             raw_s = raw_s.rsplit(\"/\", 1)[-1] or raw_s",
            "+         self.session = raw_s[:16]",
            "          cwd = self.payload.get(spec[\"cwd_key\"])",
            "          if not cwd and spec.get(\"cwd_list_key\"):        # Antigravity before agy 1.5.4: only workspacePaths"
        ],
        [
            "  ",
            "  ",
            "+ _ORCHESTRATION_TOOLS = frozenset((",
            "+     \"define_subagent\", \"invoke_subagent\", \"start_subagent\", \"send_message\", \"manage_subagents\",",
            "+     \"swarm\", \"schedule\", \"run_workflow\", \"create_trigger\", \"update_trigger\", \"delete_trigger\",",
            "+     \"agent\", \"task\", \"sendmessage\", \"generate_image\", \"manage_task\", \"update_steps\", \"update_focus\",",
            "+     \"ask_question\", \"notify_user\",",
            "+ ))",
            "+ ",
            "+ ",
            "  def _guess_tool_kind(tool, tool_input, spec):",
            "      name = (tool or \"\").lower()",
            "+     if name in _ORCHESTRATION_TOOLS:",
            "+         return \"other\"",
            "      if any(k in tool_input for k in (spec[\"command_key\"],)) and re.search(r\"shell|bash|command|exec|terminal\", name):",
            "          return \"shell\""
        ],
        [
            "  MCP_SERVERS_CHANGE = \"a change to the agent's MCP servers\"",
            "  _AGENT_CLIS = frozenset((\"claude\", \"claude-code\", \"codex\", \"gemini\", \"gemini-cli\", \"cursor-agent\", \"copilot\",",
            "-                          \"opencode\", \"amp\", \"agy\", \"droid\", \"kiro-cli\", \"kiro\", \"auggie\", \"goose\", \"cline\", \"qwen\"))",
            "+                          \"opencode\", \"amp\", \"agy\", \"antigravity\", \"droid\", \"kiro-cli\", \"kiro\", \"auggie\", \"goose\",",
            "+                          \"cline\", \"qwen\"))",
            "  _PACKAGE_RUNNERS = frozenset((\"npx\", \"bunx\", \"pnpx\", \"pnpm\", \"yarn\", \"npm\", \"bun\", \"uvx\", \"pipx\"))",
            "- _MCP_CHANGE_RX = _rx(r\"^(?:add\\S*|remove|rm|import\\S*)$\", re.I)",
            "+ _MCP_CHANGE_RX = _rx(r\"^(?:add\\S*|remove|rm|import\\S*|enable|disable)$\", re.I)",
            "  # commands whose words are text, a search pattern or a message, never a program to run",
            "  _TEXT_COMMANDS = frozenset((\"git\", \"p4\", \"cm\", \"man\", \"help\", \"get-help\", \"type\", \"write-error\", \"write-warning\","
        ],
        [
            "                     # touched-list.json and planned-list.json `uak hook` copied from the chat",
            "                     \"report.json\", \"planned-report.json\", \"touched-list.json\", \"planned-list.json\",",
            "-                    # 9.9-10.43: Qwen subagent role attribution, unreadable-patch bounce counter, rules-diff marker,",
            "-                    # last-test pass record (`uak test --last`), and shell-to-session attribution map",
            "-                    \"subagent-names.jsonl\", \"patch-bounces.json\", \"rules-diff.json\", \"last-test.json\",",
            "-                    \"shell-sessions.json\")",
            "+                     # 9.9-10.46: subagent role attribution & state, unreadable-patch bounce counter, rules-diff marker,",
            "+                     # last-test pass record (`uak test --last`), and shell-to-session attribution map",
            "+                     \"subagent-names.jsonl\", \"subagents.json\", \"subagents.lock\", \"patch-bounces.json\",",
            "+                     \"rules-diff.json\", \"last-test.json\", \"shell-sessions.json\")",
            "  # 6.8: the program's compiled form, kept by AgentKit/tools/uak.py (uak_start.py) as uak-code-<python>.bin: whoever",
            "  # writes it decides what every hook does, like python.txt"
        ],
        [
            "  ",
            "  def hook_rules_dir(project):",
            "-     return os.path.join(project.agentkit_dir, \"custom\", HOOK_RULES_DIR)",
            "+     p = os.path.join(project.agentkit_dir, \"custom\", HOOK_RULES_DIR)",
            "+     main_dir = getattr(project, \"main_dir\", project.dir)",
            "+     if not os.path.isdir(p) and main_dir != project.dir:",
            "+         alt = os.path.join(main_dir, \"AgentKit\", \"custom\", HOOK_RULES_DIR)",
            "+         if os.path.isdir(alt):",
            "+             return alt",
            "+     return p",
            "  ",
            "  "
        ],
        [
            "  ",
            "  def custom_rules_path(project):",
            "-     return os.path.join(project.agentkit_dir, \"custom\", CUSTOM_RULES_FILE)",
            "+     p = os.path.join(project.agentkit_dir, \"custom\", CUSTOM_RULES_FILE)",
            "+     main_dir = getattr(project, \"main_dir\", project.dir)",
            "+     if not os.path.isfile(p) and main_dir != project.dir:",
            "+         alt = os.path.join(main_dir, \"AgentKit\", \"custom\", CUSTOM_RULES_FILE)",
            "+         if os.path.isfile(alt):",
            "+             return alt",
            "+     return p",
            "  ",
            "  "
        ],
        [
            "      \"\"\"(the accepted copy {\"off\": set of rule ids, \"lists\": {...}} or None when there is none, problem). A copy that",
            "      is there and cannot be read counts as \"everything on, no list of its own\" and is named as a problem.\"\"\"",
            "-     full = seal_path(project.dir)",
            "+     base = getattr(project, \"main_dir\", project.dir)",
            "+     full = seal_path(base)",
            "+     if not os.path.isfile(full) and base != project.dir:",
            "+         full = seal_path(project.dir)",
            "      if not os.path.isfile(full):",
            "          return None, \"\""
        ],
        [
            "      \"\"\"Keep `states` ({rule: on}) and `lists` as the accepted copy (`uak rules --accept`; the app writes the same",
            "      file through hookrules.py).\"\"\"",
            "-     full = seal_path(project.dir)",
            "+     base = getattr(project, \"main_dir\", project.dir)",
            "+     full = seal_path(base)",
            "      ensure_dir(os.path.dirname(full))",
            "-     write_json_atomic(full, {\"v\": SEAL_VERSION, \"project\": project.dir, \"t\": iso_now(),",
            "+     write_json_atomic(full, {\"v\": SEAL_VERSION, \"project\": base, \"t\": iso_now(),",
            "                               \"off\": sorted(r for r in HOOK_RULE_IDS if not states.get(r, True)),",
            "                               \"lists\": dict((k, list(lists.get(k) or [])) for k in CUSTOM_RULE_LISTS)})"
        ],
        [
            "          self.autonomy = str(cfg_get(project.config, \"autonomy\") or \"balanced\").lower()",
            "          self.delegation = str(cfg_get(project.config, \"delegation\") or \"flexible\").lower()",
            "+         sa = str(cfg_get(project.config, \"spawn_agents\") or \"ask\").strip().lower()",
            "+         self.spawn_agents = sa if sa in (\"never\", \"ask\", \"always\") else \"ask\"",
            "+         self.specialist_roles = self._load_specialist_roles(project)",
            "          ws = cfg_get(project.config, \"workspace\") or \".\"",
            "          self.workspace = os.path.normcase(os.path.realpath(os.path.join(project.dir, str(ws))))",
            "          self.vcs_kind = project_vcs_kind(project)",
            "+         self._wt_cache = {}",
            "+         self.main_repo_root = self._find_git_root(getattr(project, \"main_dir\", project.dir))",
            "          self._editor_servers = None",
            "          self._editor_ports = set()"
        ],
        [
            "              self.delegation = \"flexible\"",
            "  ",
            "+     @staticmethod",
            "+     def _load_specialist_roles(project):",
            "+         \"\"\"Installed uak-<id> specialist names (lowercase) from project.json roles.specialists, falling back to",
            "+         AgentKit/roles/*.md (excluding director). Empty set when neither exists (old/minimal test fixtures).\"\"\"",
            "+         listed = cfg_get(project.config, \"roles.specialists\")",
            "+         if isinstance(listed, list) and listed:",
            "+             out = set()",
            "+             for r in listed:",
            "+                 s = str(r or \"\").strip().lower()",
            "+                 if s and s != \"director\":",
            "+                     out.add(s if s.startswith(SPECIALIST_PREFIX) else SPECIALIST_PREFIX + s)",
            "+             if out:",
            "+                 return frozenset(out)",
            "+         rdir = os.path.join(project.agentkit_dir, \"roles\")",
            "+         if not os.path.isdir(rdir) and getattr(project, \"main_dir\", project.dir) != project.dir:",
            "+             rdir = os.path.join(project.main_dir, \"AgentKit\", \"roles\")",
            "+         out = set()",
            "+         try:",
            "+             for name in os.listdir(rdir):",
            "+                 if name.lower().endswith(\".md\"):",
            "+                     rid = name[:-3].strip().lower()",
            "+                     if rid and rid != \"director\":",
            "+                         out.add(rid if rid.startswith(SPECIALIST_PREFIX) else SPECIALIST_PREFIX + rid)",
            "+         except (OSError, IOError):",
            "+             pass",
            "+         return frozenset(out)",
            "+ ",
            "+     @staticmethod",
            "+     def _find_git_root(folder):",
            "+         try:",
            "+             cur = os.path.realpath(os.path.abspath(folder))",
            "+         except OSError:",
            "+             return \"\"",
            "+         for _ in range(40):",
            "+             if os.path.isdir(os.path.join(cur, \".git\")):",
            "+                 return os.path.normcase(cur)",
            "+             parent = os.path.dirname(cur)",
            "+             if parent == cur:",
            "+                 return \"\"",
            "+             cur = parent",
            "+         return \"\"",
            "+ ",
            "+     def is_installed_specialist(self, name):",
            "+         \"\"\"True when `name` is an installed AgentKit specialist (`uak-*` in roles.specialists / AgentKit/roles/).\"\"\"",
            "+         low = str(name or \"\").strip().lower()",
            "+         if not low or not low.startswith(SPECIALIST_PREFIX):",
            "+             return False",
            "+         if self.specialist_roles:",
            "+             return low in self.specialist_roles",
            "+         return True",
            "+ ",
            "      def on(self, rule):",
            "          \"\"\"True unless the owner switched this stock rule off (AgentKit/custom/hooks/<rule>.json, and accepted).\"\"\""
        ],
        [
            "      def hooks_stand_on(self, full):",
            "          \"\"\"\"\" or what `full` is, for the files the hooks themselves stand on: AgentKit's own program (every hook",
            "-         runs from AgentKit/tools/), the Python it starts with, and the agent programs' hook settings. 10.3: an",
            "-         edit tool or a command the hook can read never got at them; one line it could NOT read did (`python -c",
            "-         \"open('AgentKit/tools/uak_main.py', 'w')\"` leaves a hook that checks nothing), and that makes every other",
            "-         wall worth nothing. Each under the switch of its stock rule (Kit files, Agent hook settings).\"\"\"",
            "+         runs from AgentKit/tools/), the Python it starts with, subagent role records, and the agent programs' hook",
            "+         settings. 10.3: an edit tool or a command the hook can read never got at them; one line it could NOT read did",
            "+         (`python -c \"open('AgentKit/tools/uak_main.py', 'w')\"` leaves a hook that checks nothing), and that makes",
            "+         every other wall worth nothing. Each under the switch of its stock rule (Kit files, Agent hook settings).\"\"\"",
            "          inside = self._under(full, self.project_dir)",
            "-         if inside and self.on(\"kit-files\"):",
            "+         if inside:",
            "              parts = [x.lower() for x in self.rel(full).split(\"/\")]",
            "-             if parts[:2] == [\"agentkit\", \"tools\"]:",
            "-                 return \"part of AgentKit's own program, which every hook runs from\"",
            "-             if parts in ([\"agentkit\", \"agentkit\"], [\"agentkit\", \"agentkit.cmd\"]) or (",
            "-                     len(parts) == 1 and parts[0].startswith(\"ue_agentkit_setup\") and parts[0].endswith(\".cmd\")):",
            "-                 return \"an AgentKit setup launcher that the human runs directly\"",
            "-             if parts[:2] == [\"agentkit\", \".local\"] and len(parts) == 3 and (",
            "-                     parts[2] == \"python.txt\" or parts[2].startswith(KIT_CODE_PREFIX)):",
            "-                 return \"what AgentKit's hooks start with\"",
            "+             if parts[:2] == [\"agentkit\", \".local\"] and len(parts) == 3 and parts[2] in (",
            "+                     \"subagent-names.jsonl\", \"subagents.json\", \"subagents.lock\"):",
            "+                 return \"AgentKit's subagent role record, which strict delegation and read-only walls depend on\"",
            "+             if self.on(\"kit-files\"):",
            "+                 if parts[:2] == [\"agentkit\", \"tools\"]:",
            "+                     return \"part of AgentKit's own program, which every hook runs from\"",
            "+                 if parts in ([\"agentkit\", \"agentkit\"], [\"agentkit\", \"agentkit.cmd\"]) or (",
            "+                         len(parts) == 1 and parts[0].startswith(\"ue_agentkit_setup\") and parts[0].endswith(\".cmd\")):",
            "+                     return \"an AgentKit setup launcher that the human runs directly\"",
            "+                 if parts[:2] == [\"agentkit\", \".local\"] and len(parts) == 3 and (",
            "+                         parts[2] == \"python.txt\" or parts[2].startswith(KIT_CODE_PREFIX) or",
            "+                         parts[2] in (\"shell-sessions.json\", \"touched.jsonl\", \"activity.jsonl\", \"session.json\",",
            "+                                      \"changes.jsonl\", \"changes.1.jsonl\")):",
            "+                     return \"what AgentKit's hooks stand on\"",
            "          if self.on(\"agent-hook-settings\"):",
            "              hook_files = [x.lower() for x in HOOK_CONFIG_FILES]"
        ],
        [
            "          if not call.mcp_server:",
            "              return False",
            "-         return editor_server_name(call.mcp_server) or _server_key(call.mcp_server) in self.editor_servers(call.cwd)",
            "+         servers = self.editor_servers(call.cwd)",
            "+         if editor_server_name(call.mcp_server) or _server_key(call.mcp_server) in servers:",
            "+             return True",
            "+         # 10.46: eager Antigravity/Gemini MCP tools (`mcp_<server>_<tool>`) where `<server>` contains `_`",
            "+         low_tool = str(call.tool or \"\").lower()",
            "+         if call.format in (\"gemini\", \"antigravity\") and low_tool.startswith(\"mcp_\"):",
            "+             rest = low_tool[len(\"mcp_\"):]",
            "+             for srv in servers:",
            "+                 if rest.startswith(srv + \"_\") or rest.startswith(srv.replace(\"-\", \"_\") + \"_\"):",
            "+                     return True",
            "+         return False",
            "  ",
            "      def user_editor_servers(self, call):",
            "-         \"\"\"{server name as hosts spell it: why} of the MCP servers that Claude Code's own config file connects to the",
            "-         editor. `claude mcp add` writes there unless told otherwise (~/.claude.json: `mcpServers` at the top for the",
            "-         user scope, `projects[<folder>].mcpServers` for the local scope of one folder), so such a server is in no",
            "-         project file. Read only where the answer matters (strict delegation, a read-only role), once per hook run;",
            "+         \"\"\"{server name as hosts spell it: why} of the MCP servers that Claude Code's or Antigravity's global user",
            "+         config connects to the editor (~/.claude.json or ~/.gemini/config/mcp_config.json). Read once per hook run;",
            "          a file that is missing, too big or unreadable counts as empty.\"\"\"",
            "          if self._user_servers is None:"
        ],
        [
            "                                               \"config (~/.claude.json)\")",
            "                              self._editor_ports.update(entry[\"ports\"])",
            "+             if call.format == \"antigravity\":",
            "+                 gpath = os.path.join(os.path.expanduser(\"~\"), \".gemini\", \"config\", \"mcp_config.json\")",
            "+                 try:",
            "+                     if os.path.isfile(gpath) and os.path.getsize(gpath) <= 16 * 1024 * 1024:",
            "+                         gservers = mcp_file_servers(gpath, \"json\", (\"mcpServers\",))",
            "+                         for entry in editor_mcp_entries(gservers, port) if gservers else []:",
            "+                             found.setdefault(_server_key(entry[\"name\"]), entry[\"why\"] + \" in Antigravity's global \"",
            "+                                              \"config (~/.gemini/config/mcp_config.json)\")",
            "+                             self._editor_ports.update(entry[\"ports\"])",
            "+                 except (OSError, IOError, ValueError, RecursionError, MemoryError):",
            "+                     pass",
            "              self._user_servers = found",
            "          return self._user_servers"
        ],
        [
            "          \"\"\"True for a call to an MCP server that no project file names as the editor's, when it still looks like",
            "          the editor's: its tool is one of AgentKitBridge's or shaped like Epic's (editor_like_call), or Claude Code's",
            "-         own config points the server at the editor (user_editor_servers). Weaker evidence than is_editor_call: it",
            "-         only ever tightens a decision.\"\"\"",
            "+         or Antigravity's global config points the server at the editor (user_editor_servers).\"\"\"",
            "          if not call.mcp_server:",
            "              return False",
            "-         return editor_like_call(call) or _server_key(call.mcp_server) in self.user_editor_servers(call)",
            "+         user_srvs = self.user_editor_servers(call)",
            "+         if editor_like_call(call) or _server_key(call.mcp_server) in user_srvs:",
            "+             return True",
            "+         low_tool = str(call.tool or \"\").lower()",
            "+         if call.format in (\"gemini\", \"antigravity\") and low_tool.startswith(\"mcp_\"):",
            "+             rest = low_tool[len(\"mcp_\"):]",
            "+             for srv in user_srvs:",
            "+                 if rest.startswith(srv + \"_\") or rest.startswith(srv.replace(\"-\", \"_\") + \"_\"):",
            "+                     return True",
            "+         return False",
            "  ",
            "      def own_data_dirs(self, call):"
        ],
        [
            "                      out.append(plans)",
            "          elif call.format == \"antigravity\":",
            "-             data = [r for name in (\"antigravity\", \"antigravity-cli\", \"antigravity-ide\")",
            "+             data = [r for name in (\"antigravity\", \"antigravity-cli\", \"antigravity-ide\", \"jetski\")",
            "                      for r in roots(\".gemini\", name)]",
            "-             out = [os.path.join(r, \"brain\") for r in data]",
            "+             out = [os.path.join(r, \"brain\") for r in data] + [os.path.join(r, \"*\", \"brain\") for r in roots(\".gemini\")]",
            "              own = call.payload.get(\"artifactDirectoryPath\")",
            "              if isinstance(own, str) and own.strip():",
            "                  own = os.path.normcase(os.path.realpath(os.path.expanduser(own.strip())))",
            "-                 if any(self._under(own, r) and own != r for r in data):",
            "+                 gemini_roots = roots(\".gemini\")",
            "+                 if any(self._under(own, r) and own != r for r in data) or (",
            "+                         any(self._under(own, r) and own != r for r in gemini_roots) and",
            "+                         \"brain\" in own.replace(\"\\\\\", \"/\").lower().split(\"/\")):",
            "                      out.append(own)",
            "          elif call.format == \"claude\":"
        ],
        [
            "  ",
            "      # -- paths --------------------------------------------------------------------------------------------------",
            "+     def _remap_worktree(self, full):",
            "+         \"\"\"10.46: if `full` sits inside a linked git worktree of this project's main repository (for example an",
            "+         Antigravity subagent spawned with Workspace: \"branch\"/\"share\"), map it onto its equivalent path inside the",
            "+         main repository so never-touch, ask-first, rules_guard, kit-files, and strict-delegation still apply.\"\"\"",
            "+         if not self.main_repo_root or self._under(full, self.project_dir) or self._under(full, self.workspace):",
            "+             return full",
            "+         parent = full if os.path.isdir(full) else os.path.dirname(full)",
            "+         key = os.path.normcase(parent)",
            "+         if key not in self._wt_cache:",
            "+             self._wt_cache[key] = _git_worktree_main(parent)",
            "+         wt_root, main_root = self._wt_cache[key]",
            "+         if wt_root and main_root and os.path.normcase(main_root) == self.main_repo_root:",
            "+             try:",
            "+                 rel = os.path.relpath(full, wt_root)",
            "+                 return os.path.realpath(os.path.normpath(os.path.join(main_root, rel)))",
            "+             except ValueError:",
            "+                 pass",
            "+         return full",
            "+ ",
            "      def _abs(self, path, cwd):",
            "          if not os.path.isabs(path):"
        ],
        [
            "              base = cwd if cwd and (os.path.isdir(cwd) or os.path.isabs(cwd)) else self.p.dir",
            "              path = os.path.join(base, path)",
            "-         return os.path.realpath(os.path.normpath(path))",
            "+         full = os.path.realpath(os.path.normpath(path))",
            "+         return self._remap_worktree(full)",
            "  ",
            "      def _under(self, full, root):"
        ],
        [
            "      def _kit_files(self):",
            "          \"\"\"Every file agents must not change by name, lower case with / separators: the whole files setup generated",
            "-         outside AgentKit/ and the generated files inside it (not AgentKit/custom/, not AgentKit/.local/).\"\"\"",
            "+         outside AgentKit/, the generated files inside it, and the protected hook state files under AgentKit/.local/.\"\"\"",
            "          if self._kit_all is None:",
            "              kit_on = self.on(\"kit-files\")",
            "              names = dict((x.lower(), x) for x in kit_whole_files(self.p)) if kit_on else {}",
            "              kit = os.path.normcase(os.path.realpath(self.p.agentkit_dir))",
            "+             local = os.path.normcase(os.path.realpath(self.p.local_dir))",
            "              mine = os.path.join(kit, \"custom\", CUSTOM_RULES_FILE)      # 10.2: the rules themselves, switch or not",
            "              if os.path.isfile(mine):",
            "                  names[mine.lower()] = mine",
            "+             # 10.46: subagent identity/state files stay protected unconditionally (even if kit-files is off)",
            "+             for fname in (\"subagent-names.jsonl\", \"subagents.json\", \"subagents.lock\"):",
            "+                 full = os.path.join(local, fname)",
            "+                 names[full.lower()] = full",
            "+             if kit_on:",
            "+                 for fname in KIT_LOCAL_FILES:",
            "+                     full = os.path.join(local, fname)",
            "+                     names[full.lower()] = full",
            "              try:",
            "                  switches = os.path.join(kit, \"custom\", HOOK_RULES_DIR)"
        ],
        [
            "  ",
            "      def _strict(self, call, paths):",
            "-         \"\"\"Strict delegation: only a uak-* specialist subagent changes project files. (deny, reason) or None. Hosts",
            "-         that do not mark subagent calls (knows_subagent False) cannot be gated; the rule text covers them.\"\"\"",
            "+         \"\"\"Strict delegation: only an installed uak-* specialist subagent changes project files. (deny, reason) or None.",
            "+         Hosts that do not mark subagent calls (knows_subagent False) cannot be gated; the rule text covers them.\"\"\"",
            "          if self.delegation != \"strict\" or not call.knows_subagent:",
            "              return None",
            "-         if call.subagent and call.who and call.who.startswith(SPECIALIST_PREFIX):",
            "+         if call.subagent and self.is_installed_specialist(call.role or call.who):",
            "              return None",
            "          if call.subagent and getattr(call, \"subagent_unknown\", False):",
            "-             return None             # 9.9: the host does not say which subagent this is (Qwen Code): not gated",
            "+             return None             # 9.9: the host does not say which subagent this is (Qwen Code / spawn race)",
            "          hit = [self.rel(self._abs(x, call.cwd)) for x in paths if self.is_project_file(x, call.cwd)]",
            "          if not hit:"
        ],
        [
            "      def _strict_gates(self, call):",
            "          \"\"\"True when strict delegation applies to this call: the project is strict, the host says who calls, and the",
            "-         caller is not a uak-* specialist (so: the Director, or a helper that is none).\"\"\"",
            "+         caller is not an installed uak-* specialist (so: the Director, or a helper that is none).\"\"\"",
            "          if self.delegation != \"strict\" or not call.knows_subagent:",
            "              return False",
            "          if call.subagent and getattr(call, \"subagent_unknown\", False):",
            "              return False            # 9.9: an unnamed run of a host that names subagents only at their start",
            "-         return not (call.subagent and call.who and call.who.startswith(SPECIALIST_PREFIX))",
            "+         return not (call.subagent and self.is_installed_specialist(call.role or call.who))",
            "  ",
            "      def editor_call_effect(self, call):"
        ],
        [
            "  ",
            "      def readonly_role(self, call):",
            "-         \"\"\"The read-only role making this call, or \"\". Two records count, and either one makes the role read-only:",
            "-         the list setup keeps in AgentKit/project.json (\"roles.readonly\": every role it made read-only, custom ones",
            "-         included; agents cannot edit that file), and the role's agent file in this workspace (Claude:",
            "-         .claude/agents/<name>.md, where setup takes the Write tool away from a read-only role). So a role stays",
            "-         read-only when its agent file was changed, and a built-in role the owner made writable (`readonly: false` in",
            "-         AgentKit/custom/roles/, then setup) is writable. A project.json without the list (written before 6.0): the",
            "-         agent file decides, and the built-in names (READONLY_ROLE_IDS) when it cannot be read.\"\"\"",
            "+         \"\"\"The read-only role making this call, or \"\". Three records count:",
            "+         1) An ad-hoc subagent created without write tools (`subagent_readonly`, e.g. `define_subagent` with",
            "+            `enable_write_tools=false`) or Antigravity's built-in `research` subagent;",
            "+         2) The list setup keeps in AgentKit/project.json (\"roles.readonly\": every role it made read-only, custom ones",
            "+            included; agents cannot edit that file);",
            "+         3) The role's agent file in this workspace (Claude: .claude/agents/<name>.md, where setup takes the Write tool",
            "+            away from a read-only role).\"\"\"",
            "+         if getattr(call, \"subagent_readonly\", False):",
            "+             return call.who or call.actor_label or \"subagent\"",
            "+         if call.subagent and str(call.who or \"\").strip().lower() == \"research\":",
            "+             return \"research\"",
            "          name = call.role",
            "          if not name:"
        ],
        [
            "              # bridge's read-only tool names on such a server is asked about below, like any unknown server",
            "              tool = call.mcp_tool or call.editor_tool",
            "-             if tool in READONLY_EDITOR_TOOLS and known:",
            "+             if tool in READONLY_EDITOR_TOOLS and known and not call.subagent_readonly:",
            "                  return \"allow\", \"\"",
            "-             if tool not in READONLY_EDITOR_TOOLS:",
            "+             if tool not in READONLY_EDITOR_TOOLS or call.subagent_readonly:",
            "                  # the bridge's read-only tools are named only where the bridge is this project's editor link",
            "                  may = (\"of the editor link it may call only AgentKitBridge's read-only tools (%s)\""
        ],
        [
            "          return verdict",
            "  ",
            "+     def _decide_orchestration(self, call):",
            "+         \"\"\"10.46: rules for agent creation, invocation, scheduling, and cross-agent messaging:",
            "+         - Subagents, read-only roles, and Housekeeper cannot spawn, define, schedule, or kill other agents, and may",
            "+           only send messages back to their parent/Director (never peer specialists).",
            "+         - define_subagent may never claim the reserved `uak-*` prefix (blocks strict-delegation impersonation).",
            "+         - Non-roster subagent creation/invocation, swarms, schedules, and workflows follow `spawn_agents`",
            "+           (`never` / `ask` / `always`), separate from `delegation` (installed `uak-*` specialists always remain",
            "+           callable by the Director).",
            "+         - Branched/shared workspaces (`Workspace: \"branch\"|\"share\"` or Claude `isolation: \"worktree\"`) always ask.\"\"\"",
            "+         low = str(call.tool or \"\").lower()",
            "+         inp = call.input if isinstance(call.input, dict) else {}",
            "+         ro = self.readonly_role(call) if self.on(\"role-limits\") else \"\"",
            "+         hk = call.role if (call.role and call.role[len(SPECIALIST_PREFIX):] == HOUSEKEEPER_ROLE_ID and",
            "+                            self.on(\"role-limits\")) else \"\"",
            "+         is_child = bool(call.subagent)",
            "+ ",
            "+         if low in (\"send_message\", \"sendmessage\"):",
            "+             if is_child or ro or hk:",
            "+                 rec = str(inp.get(\"Recipient\") or inp.get(\"recipient\") or inp.get(\"to\") or \"\").strip()",
            "+                 rec_tail = rec.rsplit(\"/\", 1)[-1] if \"/\" in rec else rec",
            "+                 allowed_parents = set()",
            "+                 for pid in (call.root_conversation_id, getattr(call, \"parent_id\", \"\")):",
            "+                     pid = str(pid or \"\").strip()",
            "+                     if pid:",
            "+                         allowed_parents.add(pid.lower())",
            "+                         if \"/\" in pid:",
            "+                             allowed_parents.add(pid.rsplit(\"/\", 1)[-1].lower())",
            "+                 allowed_parents.update((\"director\", \"coordinator\", \"parent\"))",
            "+                 if not rec or (rec.lower() not in allowed_parents and rec_tail.lower() not in allowed_parents):",
            "+                     who = ro or hk or call.who or \"this subagent\"",
            "+                     return \"deny\", (\"%s may only report back to the Director, not message other specialists or \"",
            "+                                     \"subagents (`%s`). Return your findings to the Director instead (agent-safety).\"",
            "+                                     % (who, rec or \"unknown recipient\"))",
            "+             return None",
            "+ ",
            "+         if low == \"manage_subagents\":",
            "+             action = str(inp.get(\"Action\") or inp.get(\"action\") or \"\").strip().lower()",
            "+             if action in (\"kill\", \"kill_all\") and (is_child or ro or hk):",
            "+                 who = ro or hk or call.who or \"this subagent\"",
            "+                 return \"deny\", (\"%s cannot stop or kill subagents (%s): only the Director manages subagents \"",
            "+                                 \"(agent-safety).\" % (who, action))",
            "+             return None",
            "+ ",
            "+         if low == \"swarm\":",
            "+             action = str(inp.get(\"action\") or inp.get(\"Action\") or \"\").strip().lower()",
            "+             if action in (\"status\", \"models\"):",
            "+                 return None",
            "+             if is_child or ro or hk:",
            "+                 who = ro or hk or call.who or \"this subagent\"",
            "+                 return \"deny\", (\"%s cannot spawn or manage swarm agents (%s): report back to the Director instead \"",
            "+                                 \"(agent-safety).\" % (who, action or \"swarm\"))",
            "+             if action == \"add\":",
            "+                 decisions = []",
            "+                 ws_mode = str(inp.get(\"workspace\") or inp.get(\"Workspace\") or \"\").strip().lower()",
            "+                 if ws_mode in (\"branch\", \"share\"):",
            "+                     decisions.append((\"ask\", \"swarm(add) asks for an isolated workspace (workspace=%s), which creates \"",
            "+                                              \"a separate working copy/branch of the repository: the human decides \"",
            "+                                              \"(agent-safety).\" % ws_mode))",
            "+                 if self.spawn_agents == \"never\":",
            "+                     decisions.append((\"deny\", \"Spawning extra agents is set to Not allowed in this project: agents \"",
            "+                                               \"cannot add swarm workers. Change \\\"Spawning extra agents\\\" on the \"",
            "+                                               \"Project rules page of the UE AgentKit app or run setup with \"",
            "+                                               \"--spawn-agents.\"))",
            "+                 elif self.spawn_agents == \"ask\":",
            "+                     decisions.append((\"ask\", \"Spawning extra agents is set to At user's request: add swarm worker \"",
            "+                                              \"`%s`? The human decides.\" % (inp.get(\"name\") or \"worker\")))",
            "+                 best = self._strongest(decisions)",
            "+                 return best if best[0] else None",
            "+             return None",
            "+ ",
            "+         if low in (\"schedule\", \"create_trigger\", \"run_workflow\"):",
            "+             if is_child or ro or hk:",
            "+                 who = ro or hk or call.who or \"this subagent\"",
            "+                 return \"deny\", (\"%s cannot schedule tasks or run workflows (%s): report back to the Director instead \"",
            "+                                 \"(agent-safety).\" % (who, call.tool))",
            "+             if self.spawn_agents == \"never\":",
            "+                 return \"deny\", (\"Spawning extra agents is set to Not allowed in this project: agents cannot call %s. \"",
            "+                                 \"Change \\\"Spawning extra agents\\\" on the Project rules page of the UE AgentKit app \"",
            "+                                 \"or run setup with --spawn-agents.\" % call.tool)",
            "+             if self.spawn_agents == \"ask\":",
            "+                 return \"ask\", (\"Spawning extra agents is set to At user's request: allow %s? The human decides.\"",
            "+                                % call.tool)",
            "+             return None",
            "+ ",
            "+         if low == \"define_subagent\":",
            "+             if is_child or ro or hk:",
            "+                 who = ro or hk or call.who or \"this subagent\"",
            "+                 return \"deny\", (\"%s cannot define new subagents: only the Director can. Report back to the Director \"",
            "+                                 \"instead (agent-safety).\" % who)",
            "+             name = str(inp.get(\"name\") or inp.get(\"Name\") or \"\").strip()",
            "+             if name.lower().startswith(SPECIALIST_PREFIX):",
            "+                 return \"deny\", (\"define_subagent cannot create `%s`: the `uak-*` prefix is reserved for installed \"",
            "+                                 \"AgentKit specialists so custom agents cannot impersonate them (agent-safety).\" % name)",
            "+             if self.spawn_agents == \"never\":",
            "+                 return \"deny\", (\"Spawning extra agents is set to Not allowed in this project: agents cannot call \"",
            "+                                 \"define_subagent (`%s`). Use an installed uak-* specialist or change \\\"Spawning \"",
            "+                                 \"extra agents\\\" on the Project rules page of the UE AgentKit app.\" % (name or \"custom\"))",
            "+             if self.spawn_agents == \"ask\":",
            "+                 caps = []",
            "+                 if inp.get(\"enable_write_tools\") is True:",
            "+                     caps.append(\"write tools\")",
            "+                 if inp.get(\"enable_mcp_tools\") is True:",
            "+                     caps.append(\"MCP tools\")",
            "+                 if inp.get(\"enable_subagent_tools\") is True:",
            "+                     caps.append(\"subagent tools\")",
            "+                 cap_text = \", \".join(caps) if caps else \"read-only\"",
            "+                 return \"ask\", (\"Spawning extra agents is set to At user's request: define custom subagent `%s` (%s)? \"",
            "+                                \"The human decides.\" % (name or \"custom\", cap_text))",
            "+             return None",
            "+ ",
            "+         if low in (\"invoke_subagent\", \"start_subagent\"):",
            "+             if is_child or ro or hk:",
            "+                 who = ro or hk or call.who or \"this subagent\"",
            "+                 return \"deny\", (\"%s cannot spawn other subagents (%s): only the Director delegates work. Report back \"",
            "+                                 \"to the Director instead (agent-safety).\" % (who, call.tool))",
            "+             subs = inp.get(\"Subagents\") if isinstance(inp.get(\"Subagents\"), list) and inp.get(\"Subagents\") else [inp]",
            "+             decisions = []",
            "+             for sub in subs:",
            "+                 if not isinstance(sub, dict):",
            "+                     continue",
            "+                 tname = str(sub.get(\"TypeName\") or sub.get(\"type_name\") or sub.get(\"subagent_type\") or",
            "+                             sub.get(\"name\") or \"\").strip()",
            "+                 role_lbl = str(sub.get(\"Role\") or sub.get(\"role\") or \"\").strip()",
            "+                 ws_mode = str(sub.get(\"Workspace\") or sub.get(\"workspace\") or \"\").strip().lower()",
            "+                 if ws_mode in (\"branch\", \"share\"):",
            "+                     decisions.append((\"ask\", \"%s asks for an isolated workspace (Workspace=%s for %s), which creates \"",
            "+                                              \"a separate working copy/branch of the repository: the human decides \"",
            "+                                              \"(agent-safety).\" % (call.tool, ws_mode, role_lbl or tname or \"subagent\")))",
            "+                 if not self.is_installed_specialist(tname):",
            "+                     shown = (\"%s (%s)\" % (tname or \"subagent\", role_lbl)) if role_lbl else (tname or \"subagent\")",
            "+                     if self.spawn_agents == \"never\":",
            "+                         decisions.append((\"deny\", \"Spawning extra agents is set to Not allowed in this project: \"",
            "+                                                   \"cannot invoke non-roster subagent %s. Use an installed uak-* \"",
            "+                                                   \"specialist or change \\\"Spawning extra agents\\\" on the Project \"",
            "+                                                   \"rules page of the UE AgentKit app.\" % shown))",
            "+                     elif self.spawn_agents == \"ask\":",
            "+                         decisions.append((\"ask\", \"Spawning extra agents is set to At user's request: invoke \"",
            "+                                                  \"non-roster subagent %s? The human decides.\" % shown))",
            "+             best = self._strongest(decisions)",
            "+             return best if best[0] else None",
            "+ ",
            "+         if low in (\"agent\", \"task\"):",
            "+             if is_child or ro or hk:",
            "+                 who = ro or hk or call.who or \"this subagent\"",
            "+                 return \"deny\", (\"%s cannot spawn other agents (%s): only the Director delegates work. Report back to \"",
            "+                                 \"the Director instead (agent-safety).\" % (who, call.tool))",
            "+             tname = str(inp.get(\"subagent_type\") or inp.get(\"agent_type\") or \"\").strip()",
            "+             iso = str(inp.get(\"isolation\") or \"\").strip().lower()",
            "+             decisions = []",
            "+             if iso == \"worktree\":",
            "+                 decisions.append((\"ask\", \"%s asks for an isolated git worktree (isolation=worktree for %s): the human \"",
            "+                                          \"decides (agent-safety).\" % (call.tool, tname or \"subagent\")))",
            "+             if not self.is_installed_specialist(tname):",
            "+                 shown = tname or str(inp.get(\"description\") or \"\").strip()[:50] or \"general helper\"",
            "+                 if self.spawn_agents == \"never\":",
            "+                     decisions.append((\"deny\", \"Spawning extra agents is set to Not allowed in this project: cannot \"",
            "+                                               \"start non-roster agent %s. Use an installed uak-* specialist or change \"",
            "+                                               \"\\\"Spawning extra agents\\\" on the Project rules page of the UE AgentKit \"",
            "+                                               \"app.\" % shown))",
            "+                 elif self.spawn_agents == \"ask\":",
            "+                     decisions.append((\"ask\", \"Spawning extra agents is set to At user's request: start non-roster \"",
            "+                                              \"agent %s? The human decides.\" % shown))",
            "+             best = self._strongest(decisions)",
            "+             return best if best[0] else None",
            "+ ",
            "+         return None",
            "+ ",
            "      def _decide_stock(self, call):",
            "          self._own_dirs = self.own_data_dirs(call)",
            "+         orch = self._decide_orchestration(call)",
            "+         if orch:",
            "+             return orch",
            "          role = self.readonly_role(call) if self.on(\"role-limits\") else None",
            "          if role:"
        ],
        [
            "              docs = [claude_settings_doc(user)] + docs",
            "              named = [\"%s (your own Claude Code settings, which count for every project)\" % user] + named",
            "+         elif agent == \"antigravity\":",
            "+             gpath = os.path.join(os.path.expanduser(\"~\"), \".gemini\", \"config\", \"hooks.json\")",
            "+             if os.path.isfile(gpath):",
            "+                 docs = [_hooks_doc(gpath)] + docs",
            "+                 named = [\"%s (your global Antigravity hooks file)\" % gpath] + named",
            "          off = hooks_switched_off(agent, docs)",
            "          at = hooks_switch_at(agent, docs) if off else -1"
        ],
        [
            "  # the tools Claude Code's blocking pre-tool hook sees itself (adapters.py: its matcher). The background \"activity\"",
            "  # hook leaves them to it, so one call is one line.",
            "- _CLAUDE_SYNC_TOOLS = frozenset((\"edit\", \"write\", \"notebookedit\", \"bash\", \"powershell\", \"monitor\"))",
            "+ _CLAUDE_SYNC_TOOLS = frozenset((\"edit\", \"write\", \"notebookedit\", \"bash\", \"powershell\", \"monitor\",",
            "+                                 \"agent\", \"task\", \"sendmessage\"))",
            "  ",
            "  "
        ],
        [
            "  ",
            "  ",
            "+ def _norm_actor_id(value):",
            "+     \"\"\"Normalize a subagent conversation/agent ID to a safe short identifier (no slashes, max 64 chars).\"\"\"",
            "+     s = str(value or \"\").strip()",
            "+     if not s:",
            "+         return \"\"",
            "+     if \"/\" in s:",
            "+         s = s.rsplit(\"/\", 1)[-1] or s",
            "+     s = re.sub(r\"[^A-Za-z0-9_.:-]\", \"\", s)",
            "+     return s[:64]",
            "+ ",
            "+ ",
            "+ def _short_subagent_label(text, fallback=\"\"):",
            "+     \"\"\"Short 1-3 word display label for an ephemeral or parallel subagent (max 32 chars).\"\"\"",
            "+     raw = \" \".join(str(text or \"\").replace(\"_\", \" \").split()).strip()",
            "+     if not raw:",
            "+         raw = \" \".join(str(fallback or \"\").replace(\"_\", \" \").replace(\"-\", \" \").split()).strip()",
            "+         if raw.lower().startswith(\"uak \"):",
            "+             raw = raw[4:].strip()",
            "+     if not raw:",
            "+         return \"\"",
            "+     words = raw.split()",
            "+     if len(raw) > 32:",
            "+         cand = \" \".join(words[:3])",
            "+         raw = cand if len(cand) <= 32 else _plain(cand, 32)",
            "+     return raw[:32]",
            "+ ",
            "+ ",
            "  def _note_shell_session(project, call):",
            "-     \"\"\"10.43: remember which session just invoked a `uak` shell command so non-Claude hosts (Antigravity, Cursor,",
            "-     Codex, Copilot, Gemini, Qwen, Factory, Goose) attribute `uak now`, `uak report`, `uak start`, `uak build`, and",
            "-     `uak test` lines to the right session when multiple agents work in one project. Best effort.\"\"\"",
            "+     \"\"\"10.43: remember which session (and display-only subagent actor) just invoked a `uak` shell command so non-Claude",
            "+     hosts attribute `uak now`, `uak report`, `uak start`, `uak build`, and `uak test` lines to the right session and",
            "+     subagent instance when multiple agents work in one project. Best effort; never used for policy/security.\"\"\"",
            "      sid = str(getattr(call, \"session\", \"\") or \"\")",
            "      cmd = str(getattr(call, \"command\", \"\") or \"\")"
        ],
        [
            "              items = []",
            "          items = [x for x in items if isinstance(x, dict) and now - float(x.get(\"ts\") or 0) <= 45.0]",
            "-         items.append({\"ts\": now, \"session\": sid, \"cmd\": cmd[:400]})",
            "+         rec = {\"ts\": now, \"session\": sid, \"cmd\": cmd[:400]}",
            "+         aid = _norm_actor_id(getattr(call, \"actor_id\", \"\"))",
            "+         if aid:",
            "+             rec[\"id\"] = aid",
            "+         who = _activity_who(call)",
            "+         if who:",
            "+             rec[\"who\"] = who",
            "+         lbl = str(getattr(call, \"actor_label\", \"\") or \"\").strip()",
            "+         if lbl:",
            "+             rec[\"label\"] = lbl[:40]",
            "+         if getattr(call, \"actor_ephemeral\", False):",
            "+             rec[\"ephemeral\"] = True",
            "+         items.append(rec)",
            "          write_json_atomic(path, items[-24:])",
            "      except (OSError, IOError, ValueError, TypeError):"
        ],
        [
            "  ",
            "  ",
            "- def _infer_session(project):",
            "-     \"\"\"Recover the calling agent session for a `uak` CLI command when UAK_SESSION is not in the environment.\"\"\"",
            "+ def _infer_shell_entry(project):",
            "+     \"\"\"Recover the matching shell-sessions.json entry for a `uak` CLI command, or None.\"\"\"",
            "      if project is None:",
            "-         return \"\"",
            "+         return None",
            "      argv = list(sys.argv[1:])",
            "      sub = next((x for x in argv if x and not x.startswith(\"-\")), \"\")",
            "      if not sub or sub == \"hook\":",
            "-         return \"\"",
            "+         return None",
            "      try:",
            "          path = os.path.join(project.local_dir, SHELL_SESSIONS_NAME)",
            "          items = load_json_or(path, [])",
            "          if not isinstance(items, list) or not items:",
            "-             return \"\"",
            "+             return None",
            "          now = time.time()",
            "          sub_rx = re.compile(r\"(?:^|[^A-Za-z0-9_-])\" + re.escape(sub) + r\"(?:$|[^A-Za-z0-9_-])\")",
            "          args = [x for x in argv if x != sub and not x.startswith(\"-\") and len(x) >= 2]",
            "-         best, best_score = \"\", (-1, -1.0)",
            "+         best, best_score = None, (-1, -1.0)",
            "          for item in items:",
            "              if not isinstance(item, dict):"
        ],
        [
            "              score = (hits, ts)",
            "              if score > best_score:",
            "-                 best, best_score = sid, score",
            "+                 best, best_score = item, score",
            "          return best",
            "      except (OSError, IOError, ValueError, TypeError):",
            "-         return \"\"",
            "+         return None",
            "+ ",
            "+ ",
            "+ def _infer_session(project):",
            "+     \"\"\"Recover the calling agent session for a `uak` CLI command when UAK_SESSION is not in the environment.\"\"\"",
            "+     hit = _infer_shell_entry(project)",
            "+     return str(hit.get(\"session\") or \"\") if isinstance(hit, dict) else \"\"",
            "  ",
            "  "
        ],
        [
            "          return \"\"",
            "  ",
            "-     if low in (\"toolsearch\", \"readnotifications\", \"tasklist\", \"taskget\", \"taskoutput\", \"listmcpresources\"):",
            "+     if low in (\"toolsearch\", \"readnotifications\", \"tasklist\", \"taskget\", \"taskoutput\", \"listmcpresources\",",
            "+                \"list_resources\"):",
            "          return None",
            "+     if low == \"manage_subagents\":",
            "+         action = str(inp.get(\"Action\") or inp.get(\"action\") or \"\").strip().lower()",
            "+         if action in (\"\", \"list\"):",
            "+             return None",
            "+         return {\"kind\": \"delegate\",",
            "+                 \"what\": \"Stopping subagents\" if action == \"kill_all\" else \"Stopping a subagent\",",
            "+                 \"detail\": \"\"}",
            "+     if low == \"manage_task\" and call.kind != \"shell\":",
            "+         action = str(inp.get(\"Action\") or inp.get(\"action\") or \"\").strip().lower()",
            "+         if action in (\"\", \"list\", \"status\"):",
            "+             return None",
            "+         return {\"kind\": \"shell\", \"what\": \"Stopping a background command\", \"detail\": \"\"}",
            "+     if low in (\"invoke_subagent\", \"start_subagent\"):",
            "+         subs = inp.get(\"Subagents\") if isinstance(inp.get(\"Subagents\"), list) and inp.get(\"Subagents\") else [inp]",
            "+         subs = [s for s in subs if isinstance(s, dict)]",
            "+         if len(subs) > 1:",
            "+             labels = [_short_subagent_label(s.get(\"Role\") or s.get(\"role\"),",
            "+                                             s.get(\"TypeName\") or s.get(\"type_name\") or \"\") for s in subs]",
            "+             labels = [x for x in labels if x]",
            "+             return {\"kind\": \"delegate\", \"what\": \"Handing work to %d helpers\" % len(subs),",
            "+                     \"detail\": _plain(\", \".join(labels), 80), \"target\": \"\"}",
            "+         sub = subs[0] if subs else {}",
            "+         target = str(sub.get(\"TypeName\") or sub.get(\"type_name\") or sub.get(\"subagent_type\") or",
            "+                      sub.get(\"name\") or \"\").strip()",
            "+         role_lbl = str(sub.get(\"Role\") or sub.get(\"role\") or \"\").strip()",
            "+         if target.lower().startswith(\"uak-\"):",
            "+             what = \"Handing work to %s\" % role_plain(target)",
            "+         else:",
            "+             lbl = _short_subagent_label(role_lbl, target)",
            "+             what = (\"Handing work to %s\" % lbl) if lbl else \"Handing work to a helper\"",
            "+         return {\"kind\": \"delegate\", \"what\": what,",
            "+                 \"detail\": _plain(role_lbl or str(sub.get(\"Prompt\") or sub.get(\"prompt\") or \"\"), 80),",
            "+                 \"target\": target if target.lower().startswith(\"uak-\") else \"\"}",
            "+     if low == \"define_subagent\":",
            "+         name = str(inp.get(\"name\") or inp.get(\"Name\") or \"\").strip()",
            "+         return {\"kind\": \"delegate\", \"what\": \"Defining helper %s\" % (_short_subagent_label(name, \"agent\") or \"agent\"),",
            "+                 \"detail\": _plain(text(\"description\", \"Description\"), 80)}",
            "+     if low in (\"send_message\", \"sendmessage\"):",
            "+         return {\"kind\": \"delegate\",",
            "+                 \"what\": \"Reporting back to the Director\" if call.subagent else \"Messaging a subagent\",",
            "+                 \"detail\": _plain(text(\"Message\", \"message\", \"Recipient\", \"recipient\"), 80)}",
            "+     if low == \"update_focus\":",
            "+         focus = text(\"focus\", \"Focus\")",
            "+         return {\"kind\": \"think\", \"what\": _plain(focus, 80), \"detail\": \"\"} if focus else None",
            "+     if low in (\"schedule\", \"create_trigger\", \"run_workflow\"):",
            "+         return {\"kind\": \"delegate\",",
            "+                 \"what\": \"Running a workflow\" if low == \"run_workflow\" else \"Scheduling a task\",",
            "+                 \"detail\": _plain(text(\"prompt\", \"workflow\", \"name\"), 70)}",
            "+     if low == \"generate_image\":",
            "+         return {\"kind\": \"plan\", \"what\": \"Generating an image\", \"detail\": _plain(text(\"ImageName\", \"Prompt\"), 70)}",
            "+     if low == \"read_resource\":",
            "+         return {\"kind\": \"read\", \"what\": \"Reading a resource\", \"detail\": _plain(text(\"uri\", \"Uri\", \"name\"), 70)}",
            "      if low in (\"agent\", \"task\"):",
            "          target = text(\"subagent_type\", \"agent_type\")"
        ],
        [
            "      if low in _TODO_TOOLS:",
            "          step = \"\"",
            "-         todos = next((inp[k] for k in (\"todos\", \"todoList\", \"plan\") if isinstance(inp.get(k), list)), None)",
            "+         todos = next((inp[k] for k in (\"todos\", \"todoList\", \"plan\", \"steps\") if isinstance(inp.get(k), list)), None)",
            "          if low == \"manage_todo_list\" and str(inp.get(\"operation\") or \"write\").lower() == \"read\":",
            "              todos = None                    # Copilot reading its list back changes nothing"
        ],
        [
            "              first = inp[\"question\"]",
            "          return {\"kind\": \"wait\", \"what\": \"Asking you a question\", \"detail\": _plain(first, 90)}",
            "-     if low == \"notify_user\" and (inp.get(\"BlockedOnUser\") is True or inp.get(\"blocked_on_user\") is True):",
            "+     if low == \"notify_user\":",
            "          msg = str(inp.get(\"Message\") or inp.get(\"message\") or \"\")",
            "-         return {\"kind\": \"wait\", \"what\": \"Waiting for your answer\", \"detail\": _plain(msg, 90)}",
            "+         if inp.get(\"BlockedOnUser\") is True or inp.get(\"blocked_on_user\") is True:",
            "+             return {\"kind\": \"wait\", \"what\": \"Waiting for your answer\", \"detail\": _plain(msg, 90)}",
            "+         return {\"kind\": \"think\", \"what\": _plain(msg, 80) if msg.strip() else \"Updating you\", \"detail\": \"\"}",
            "      if low == \"exitplanmode\":",
            "          out = {\"kind\": \"wait\", \"what\": \"Waiting for you to approve the plan\", \"detail\": \"\"}"
        ],
        [
            "      if low == \"skill\":",
            "          return {\"kind\": \"read\", \"what\": \"Opening a how-to guide\", \"detail\": _plain(text(\"skill\", \"name\"), 60)}",
            "-     if low in (\"webfetch\", \"websearch\") or re.search(r\"web_?(?:fetch|search)|browser|google\", low):",
            "-         where = text(\"query\", \"url\", \"prompt\")",
            "+     if low in (\"webfetch\", \"websearch\", \"search_web\", \"read_url_content\") or \\",
            "+             re.search(r\"web_?(?:fetch|search)|search_?web|read_url|browser|google\", low):",
            "+         where = text(\"query\", \"Query\", \"url\", \"Url\", \"prompt\")",
            "+         if not where and isinstance(inp.get(\"queries\"), list) and inp[\"queries\"]:",
            "+             where = str(inp[\"queries\"][0] or \"\")",
            "+         if not where and isinstance(inp.get(\"urls\"), list) and inp[\"urls\"]:",
            "+             where = str(inp[\"urls\"][0] or \"\")",
            "          m = re.match(r\"^https?://([^/]+)\", where)",
            "          return {\"kind\": \"web\", \"what\": \"Looking something up online\", \"detail\": _plain(m.group(1) if m else where, 70)}"
        ],
        [
            "          paths = [rel(x) for x in call.paths[:6]]",
            "          name = _file_name(paths[0]) if paths else \"a file\"",
            "-         verb = \"Writing\" if low in (\"write\", \"create\", \"write_file\", \"write_to_file\") else \"Editing\"",
            "+         verb = \"Writing\" if low in (\"write\", \"create\", \"create_file\", \"write_file\", \"write_to_file\") else \"Editing\"",
            "          return {\"kind\": \"edit\", \"what\": \"%s %s\" % (verb, name) if len(paths) < 2 else \"%s %d files\" % (verb, len(paths)),",
            "                  \"detail\": paths[0] if paths else \"\", \"files\": [{\"path\": x, \"mode\": \"edit\"} for x in paths]}"
        ],
        [
            "  def _activity_who(call):",
            "      who = _who(call)",
            "-     return \"\" if who in (\"director\", \"unknown\", \"subagent\", \"\") else who",
            "+     return \"\" if who in (\"director\", \"unknown\", \"\") else who",
            "  ",
            "  "
        ],
        [
            "                  jobs.setdefault(full(\"\"), []).append((\"whole\", val, is_append))",
            "                  break",
            "+     meta = _actor_meta(call)",
            "      out = []",
            "      patch = getattr(call, \"patch_text\", \"\") if not jobs else \"\""
        ],
        [
            "          except ValueError:",
            "              rel = path.replace(\"\\\\\", \"/\")",
            "-         rec = {\"ts\": ts, \"session\": call.session, \"who\": _activity_who(call), \"path\": rel, \"tool\": call.tool,",
            "-                \"lines\": lines[:CHANGE_MAX_LINES], \"cut\": max(0, len(lines) - CHANGE_MAX_LINES), \"note\": \"\"}",
            "+         rec = dict({\"ts\": ts, \"session\": call.session, \"who\": _activity_who(call), \"path\": rel, \"tool\": call.tool,",
            "+                     \"lines\": lines[:CHANGE_MAX_LINES], \"cut\": max(0, len(lines) - CHANGE_MAX_LINES), \"note\": \"\"},",
            "+                    **meta)",
            "          out.append(rec)",
            "      for path, todo in jobs.items():"
        ],
        [
            "          except ValueError:",
            "              rel = path.replace(\"\\\\\", \"/\")",
            "-         rec = {\"ts\": ts, \"session\": call.session, \"who\": _activity_who(call), \"path\": rel, \"tool\": call.tool,",
            "-                \"lines\": [], \"cut\": 0, \"note\": \"\"}",
            "+         rec = dict({\"ts\": ts, \"session\": call.session, \"who\": _activity_who(call), \"path\": rel, \"tool\": call.tool,",
            "+                     \"lines\": [], \"cut\": 0, \"note\": \"\"}, **meta)",
            "          if rel.lower().endswith(_CHANGE_NOT_TEXT):",
            "              rec[\"note\"] = \"not a text file: its changes cannot be shown\""
        ],
        [
            "          rec[\"lines\"] = lines",
            "          out.append(rec)",
            "+     return out",
            "+ ",
            "+ ",
            "+ def _actor_meta(call):",
            "+     \"\"\"Display-only subagent identity fields for activity.jsonl / changes.jsonl (empty for the Director).\"\"\"",
            "+     out = {}",
            "+     aid = _norm_actor_id(getattr(call, \"actor_id\", \"\"))",
            "+     if aid:",
            "+         out[\"id\"] = aid",
            "+     lbl = str(getattr(call, \"actor_label\", \"\") or \"\").strip()",
            "+     if lbl:",
            "+         out[\"label\"] = lbl[:40]",
            "+     if getattr(call, \"actor_ephemeral\", False):",
            "+         out[\"ephemeral\"] = True",
            "      return out",
            "  "
        ],
        [
            "          if d is None:",
            "              return",
            "-         entry = {\"agent\": call.agent, \"who\": _activity_who(call), \"session\": call.session}",
            "+         entry = dict({\"agent\": call.agent, \"who\": _activity_who(call), \"session\": call.session}, **_actor_meta(call))",
            "          if call.tool:",
            "              entry[\"tool\"] = call.tool       # 7.91: the window tells a question's own call from the next one"
        ],
        [
            "      # (9.9: Goose hands the prompt over as \"message\")",
            "      prompt = str(call.payload.get(call.spec.get(\"prompt_key\") or \"prompt\") or \"\").strip()",
            "-     if not prompt or _activity_who(call) or program_notice(prompt):",
            "+     if not prompt or call.subagent or _activity_who(call) or program_notice(prompt):",
            "          return",
            "      line = {\"kind\": \"prompt\", \"what\": _plain(prompt.splitlines()[0], 160), \"agent\": call.agent,"
        ],
        [
            "          pass",
            "      words = _plain(str(call.payload.get(\"message\") or \"\"), 110)",
            "-     append_activity(project, {\"kind\": \"wait\", \"agent\": call.agent, \"who\": _activity_who(call),",
            "-                               \"session\": call.session, \"notice\": True,",
            "-                               \"what\": \"Waiting for your yes\" if kind == \"permission_prompt\" else",
            "-                               \"Waiting for your answer\", \"detail\": words})",
            "+     append_activity(project, dict({\"kind\": \"wait\", \"agent\": call.agent, \"who\": _activity_who(call),",
            "+                                    \"session\": call.session, \"notice\": True,",
            "+                                    \"what\": \"Waiting for your yes\" if kind == \"permission_prompt\" else",
            "+                                    \"Waiting for your answer\", \"detail\": words}, **_actor_meta(call)))",
            "  ",
            "  "
        ],
        [
            "                                        \"text\": _plain(subject, 90), \"agent\": call.agent, \"session\": call.session,",
            "                                        \"who\": _activity_who(call)})",
            "-         elif low == \"exitplanmode\" and not _activity_who(call):",
            "+         elif low == \"exitplanmode\" and not call.subagent and not _activity_who(call):",
            "              plan_approved(project, call)",
            "          return",
            "      if name not in (\"\", \"PreToolUse\") or not call.tool:",
            "          return",
            "-     if low == \"exitplanmode\" and not _activity_who(call):",
            "+     if low == \"exitplanmode\" and not call.subagent and not _activity_who(call):",
            "          plan_report(project, call)          # 7.9: before the line that waits for the yes",
            "      if low == \"taskupdate\":                 # a step of that list changes its state: no headline of its own"
        ],
        [
            "  # changed project file. When the agent asks for the yes (ExitPlanMode), Claude Code hands the hooks the plan's text and",
            "  # its file (\"plan\", \"planFilePath\"; code.claude.com/docs/en/hooks, ExitPlanMode): the planned report is made from it.",
            "- _AGENT_PLAN_RX = re.compile(r\"(?i)[\\\\/]\\.claude[\\\\/]plans[\\\\/][^\\\\/]+$|[\\\\/]\\.gemini[\\\\/]tmp[\\\\/].+[\\\\/]plans[\\\\/][^\\\\/]+$\")",
            "+ _AGENT_PLAN_RX = re.compile(",
            "+     r\"(?i)[\\\\/]\\.claude[\\\\/]plans[\\\\/][^\\\\/]+$|\"",
            "+     r\"[\\\\/]\\.gemini[\\\\/]tmp[\\\\/].+[\\\\/]plans[\\\\/][^\\\\/]+$|\"",
            "+     r\"[\\\\/]\\.gemini[\\\\/][^\\\\/]+[\\\\/]brain[\\\\/].+[\\\\/]implementation_plan\\.md$\")",
            "  _PLAN_TOPS = frozenset((\"source\", \"content\", \"config\", \"plugins\", \"tools\", \"scripts\", \"docs\", \"build\", \"agentkit\",",
            "                          \"game\", \"script\", \"programs\", \"platforms\"))"
        ],
        [
            "  def is_agent_plan_file(path):",
            "      \"\"\"7.9: a file in an agent's own plan folder (Claude Code: ~/.claude/plans/, also below CLAUDE_CONFIG_DIR; Gemini",
            "-     CLI: ~/.gemini/tmp/<project>/<session>/plans/), not a file of the project.\"\"\"",
            "+     CLI: ~/.gemini/tmp/<project>/<session>/plans/; Antigravity: ~/.gemini/*/brain/.../implementation_plan.md), not a",
            "+     file of the project.\"\"\"",
            "      path = str(path or \"\")",
            "      if _AGENT_PLAN_RX.search(path):"
        ],
        [
            "  # 7.98: the step-list tools of the agents with hook lines: Claude Code (TodoWrite, TaskCreate, TaskUpdate), Gemini CLI",
            "  # (write_todos: todos [{description, status}]), GitHub Copilot (manage_todo_list: operation, todoList [{id, title,",
            "- # status \"not-started\" | \"in-progress\" | \"completed\"}]), Cursor (todo_write: merge, todos [{id, content, status}]) and",
            "- # Codex's update_plan (plan [{step, status}]), which no hook sees today",
            "+ # status \"not-started\" | \"in-progress\" | \"completed\"}]), Cursor (todo_write: merge, todos [{id, content, status}]),",
            "+ # Antigravity (update_steps: steps [{title, status}]), and Codex's update_plan (plan [{step, status}]).",
            "  _TODO_TOOLS = (\"todowrite\", \"taskcreate\", \"taskupdate\", \"enterplanmode\", \"write_todos\", \"todo_write\",",
            "-                \"manage_todo_list\", \"update_plan\")",
            "+                \"manage_todo_list\", \"update_plan\", \"update_steps\")",
            "  ",
            "  "
        ],
        [
            "  ",
            "  def _todo_status(value):",
            "-     \"\"\"A step's state in the window's words: pending, in_progress, completed (cancelled counts as completed).\"\"\"",
            "+     \"\"\"A step's state in the window's words: pending, in_progress, completed (cancelled/skipped count as completed).\"\"\"",
            "      low = str(value or \"pending\").strip().lower().replace(\"-\", \"_\").replace(\" \", \"_\")",
            "-     if low in (\"completed\", \"complete\", \"done\", \"cancelled\", \"canceled\"):",
            "+     if low in (\"completed\", \"complete\", \"done\", \"cancelled\", \"canceled\", \"skipped\"):",
            "          return \"completed\"",
            "      return \"in_progress\" if low in (\"in_progress\", \"inprogress\", \"active\", \"doing\") else \"pending\""
        ],
        [
            "          except ValueError:",
            "              continue",
            "-         if not isinstance(e, dict) or e.get(\"kind\") in (\"after\", \"sub-start\", \"sub-stop\", None):",
            "+         if not isinstance(e, dict) or e.get(\"kind\") in (\"after\", \"sub-start\", \"sub-stop\", \"sub-stop-all\", None):",
            "              continue",
            "-         who = role_plain(e.get(\"who\"))[4:].capitalize() if e.get(\"who\") else \"Director\"",
            "+         lbl = str(e.get(\"label\") or \"\").strip()",
            "+         who = lbl if lbl else (role_plain(e.get(\"who\"))[4:].capitalize() if e.get(\"who\") else \"Director\")",
            "          when = time.strftime(\"%H:%M:%S\", time.localtime(float(e.get(\"ts\") or 0)))",
            "          if e[\"kind\"] == \"say\":"
        ],
        [
            "  ",
            "  def cmd_now(ctx, a):",
            "-     \"\"\"The agent's own status line for the overlay: what it is doing and why, in plain words.\"\"\"",
            "+     \"\"\"The agent's own status line for the overlay: what it is doing and why, in plain words. Display-only: never",
            "+     writes to subagents.json or changes hook policy identity.\"\"\"",
            "      p = ctx.project()",
            "      what = _plain(\" \".join(a.what), 120)"
        ],
        [
            "          raise UakError('say what you are doing in a few plain words: uak now \"Adding a key check to the door\" '",
            "                         '--why \"the door must stay shut without the red key\"', EXIT_USAGE)",
            "+     inferred = _infer_shell_entry(p) or {}",
            "+     ephemeral = bool(getattr(a, \"ephemeral\", False) or inferred.get(\"ephemeral\"))",
            "      who = str(a.who or os.environ.get(\"UAK_ROLE\") or \"\").strip()",
            "-     if who and not who.lower().startswith(\"uak-\"):",
            "-         who = \"uak-\" + who.lower()",
            "+     if who:",
            "+         if not ephemeral and not who.lower().startswith(\"uak-\"):",
            "+             who = \"uak-\" + who.lower()",
            "+     elif inferred.get(\"who\"):",
            "+         who = str(inferred.get(\"who\") or \"\").strip()",
            "+     aid = _norm_actor_id(getattr(a, \"id\", \"\") or inferred.get(\"id\") or \"\")",
            "+     label = _plain(getattr(a, \"label\", \"\") or inferred.get(\"label\") or \"\", 40)",
            "      if not OUT.dry_run:",
            "-         append_activity(p, {\"kind\": \"say\", \"what\": what, \"why\": _plain(a.why, 160), \"who\": who})",
            "+         entry = {\"kind\": \"say\", \"what\": what, \"why\": _plain(a.why, 160), \"who\": who}",
            "+         if aid:",
            "+             entry[\"id\"] = aid",
            "+         if label:",
            "+             entry[\"label\"] = label",
            "+         if ephemeral:",
            "+             entry[\"ephemeral\"] = True",
            "+         append_activity(p, entry)",
            "      OUT.result({\"ok\": True, \"what\": what, \"why\": _plain(a.why, 160)}) if a.json else OUT.text(\"noted\")",
            "      return EXIT_OK"
        ],
        [
            "  SUBAGENT_NAMES_FILE = \"subagent-names.jsonl\"",
            "  SUBAGENT_NAMES_MAX = 256 * 1024     # the file is cut back to its newest lines past this size",
            "+ SUBAGENTS_STATE_FILE = \"subagents.json\"",
            "+ SUBAGENTS_LOCK_FILE = \"subagents.lock\"",
            "+ _SUBAGENT_CONV_RX = _rx(r'\"conversationId\"\\s*:\\s*\"([^\"\\r\\n]{4,240})\"')",
            "+ ",
            "+ ",
            "+ class _SubagentsLock(object):",
            "+     \"\"\"Cross-platform file lock around AgentKit/.local/subagents.json (best effort; never raises or deadlocks).\"\"\"",
            "+ ",
            "+     def __init__(self, project, timeout=1.5):",
            "+         self.path = os.path.join(project.local_dir, SUBAGENTS_LOCK_FILE)",
            "+         self.timeout = timeout",
            "+         self.fp = None",
            "+ ",
            "+     def __enter__(self):",
            "+         try:",
            "+             ensure_dir(os.path.dirname(self.path))",
            "+             self.fp = open(self.path, \"a+\")",
            "+             deadline = time.time() + self.timeout",
            "+             while True:",
            "+                 try:",
            "+                     if IS_WINDOWS:",
            "+                         import msvcrt",
            "+                         self.fp.seek(0)",
            "+                         msvcrt.locking(self.fp.fileno(), msvcrt.LK_NBLCK, 1)",
            "+                     else:",
            "+                         import fcntl",
            "+                         fcntl.flock(self.fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)",
            "+                     return self",
            "+                 except (OSError, IOError):",
            "+                     if time.time() >= deadline:",
            "+                         return self",
            "+                     time.sleep(0.025)",
            "+         except (OSError, IOError):",
            "+             self.fp = None",
            "+             return self",
            "+ ",
            "+     def __exit__(self, _et, _ev, _tb):",
            "+         if self.fp is not None:",
            "+             try:",
            "+                 if IS_WINDOWS:",
            "+                     import msvcrt",
            "+                     self.fp.seek(0)",
            "+                     msvcrt.locking(self.fp.fileno(), msvcrt.LK_UNLCK, 1)",
            "+                 else:",
            "+                     import fcntl",
            "+                     fcntl.flock(self.fp.fileno(), fcntl.LOCK_UN)",
            "+             except (OSError, IOError):",
            "+                 pass",
            "+             try:",
            "+                 self.fp.close()",
            "+             except (OSError, IOError):",
            "+                 pass",
            "+             self.fp = None",
            "+ ",
            "+ ",
            "+ def _subagents_empty():",
            "+     return {\"defined\": {}, \"children\": {}, \"turns\": {}, \"claude_pending\": []}",
            "+ ",
            "+ ",
            "+ def _read_subagents(project):",
            "+     \"\"\"Read AgentKit/.local/subagents.json with brief Windows retry; returns normalized dict.\"\"\"",
            "+     path = os.path.join(project.local_dir, SUBAGENTS_STATE_FILE)",
            "+     for attempt in range(4):",
            "+         try:",
            "+             doc = load_json_or(path, None)",
            "+             if isinstance(doc, dict):",
            "+                 base = _subagents_empty()",
            "+                 for k in base:",
            "+                     if isinstance(doc.get(k), type(base[k])):",
            "+                         base[k] = doc[k]",
            "+                 return base",
            "+             return _subagents_empty()",
            "+         except (OSError, IOError):",
            "+             if attempt < 3:",
            "+                 time.sleep(0.02)",
            "+     return _subagents_empty()",
            "+ ",
            "+ ",
            "+ def _update_subagents(project, fn):",
            "+     \"\"\"Mutate AgentKit/.local/subagents.json under file lock; fn(doc) -> (changed, result).\"\"\"",
            "+     path = os.path.join(project.local_dir, SUBAGENTS_STATE_FILE)",
            "+     with _SubagentsLock(project):",
            "+         doc = _read_subagents(project)",
            "+         now = time.time()",
            "+         cutoff = now - 48 * 3600.0",
            "+         # Prune stale records to keep file small and fast",
            "+         children = doc[\"children\"]",
            "+         if len(children) > 160:",
            "+             keep = sorted(children.items(), key=lambda kv: float((kv[1] or {}).get(\"ts\") or 0))[-120:]",
            "+             doc[\"children\"] = dict((k, v) for k, v in keep if isinstance(v, dict) and",
            "+                                    (v.get(\"active\") or float(v.get(\"ts\") or 0) >= cutoff))",
            "+         defined = doc[\"defined\"]",
            "+         if len(defined) > 60:",
            "+             keep = sorted(defined.items(), key=lambda kv: float((kv[1] or {}).get(\"ts\") or 0))[-40:]",
            "+             doc[\"defined\"] = dict(keep)",
            "+         turns = doc[\"turns\"]",
            "+         if len(turns) > 40:",
            "+             keep = sorted(turns.items(), key=lambda kv: float((kv[1] or {}).get(\"ts\") or 0))[-30:]",
            "+             doc[\"turns\"] = dict(keep)",
            "+         doc[\"claude_pending\"] = [x for x in doc[\"claude_pending\"]",
            "+                                  if isinstance(x, dict) and now - float(x.get(\"ts\") or 0) <= 120.0][-40:]",
            "+         changed, result = fn(doc)",
            "+         if changed:",
            "+             ensure_dir(project.local_dir)",
            "+             for attempt in range(5):",
            "+                 try:",
            "+                     write_json_atomic(path, doc)",
            "+                     break",
            "+                 except (OSError, IOError):",
            "+                     if attempt < 4:",
            "+                         time.sleep(0.025)",
            "+         return result",
            "+ ",
            "+ ",
            "+ def _find_child(doc, cid):",
            "+     \"\"\"Look up a subagent record by raw or normalized conversation/agent id.\"\"\"",
            "+     children = doc.get(\"children\") if isinstance(doc, dict) else None",
            "+     if not isinstance(children, dict) or not cid:",
            "+         return None",
            "+     norm = _norm_actor_id(cid)",
            "+     rec = children.get(norm) or children.get(str(cid).strip())",
            "+     return rec if isinstance(rec, dict) else None",
            "+ ",
            "+ ",
            "+ def _is_installed_role(project, name):",
            "+     \"\"\"True when `name` is an installed AgentKit uak-* specialist for this project.\"\"\"",
            "+     low = str(name or \"\").strip().lower()",
            "+     if not low or not low.startswith(SPECIALIST_PREFIX):",
            "+         return False",
            "+     installed = HookPolicy._load_specialist_roles(project)",
            "+     return (low in installed) if installed else bool(re.match(r\"^uak-[a-z0-9][a-z0-9-]*$\", low))",
            "+ ",
            "+ ",
            "+ def _register_child_in_doc(project, doc, cid, root_id, parent_id, tname, role_lbl, now):",
            "+     \"\"\"Insert/update one subagent entry in doc['children']; returns (rec, promoted_list).\"\"\"",
            "+     key = _norm_actor_id(cid)",
            "+     if not key:",
            "+         return None, []",
            "+     tname_clean = str(tname or \"\").strip()",
            "+     is_static = _is_installed_role(project, tname_clean)",
            "+     who = tname_clean.lower() if is_static else (tname_clean or \"subagent\")",
            "+     short_role = _short_subagent_label(role_lbl, \"\" if is_static else who)",
            "+     children = doc[\"children\"]",
            "+     # Check whether another active sibling in the same session already runs this same static specialist",
            "+     same_active = [k for k, v in children.items()",
            "+                    if k != key and isinstance(v, dict) and v.get(\"active\") and",
            "+                    v.get(\"session\") == root_id and v.get(\"who\") == who]",
            "+     promoted = []",
            "+     if is_static and not same_active:",
            "+         ephemeral = False",
            "+         label = _short_subagent_label(role_lbl) if role_lbl else \"\"",
            "+     elif is_static and same_active:",
            "+         ephemeral = True",
            "+         # Promote already-running static sibling(s) to ephemeral badges so parallel instances are distinct",
            "+         for idx, sk in enumerate(same_active, 1):",
            "+             sv = children[sk]",
            "+             if not sv.get(\"ephemeral\"):",
            "+                 sv[\"ephemeral\"] = True",
            "+                 if not sv.get(\"label\"):",
            "+                     sv[\"label\"] = _short_subagent_label(\"%s #%d\" % (role_plain(who)[4:].capitalize(), idx))",
            "+                 promoted.append(dict(sv, id=sk))",
            "+         used_labels = set((children[sk].get(\"label\") or \"\").lower() for sk in same_active)",
            "+         cand = _short_subagent_label(role_lbl) if role_lbl else \"\"",
            "+         if not cand or cand.lower() in used_labels:",
            "+             cand = _short_subagent_label(\"%s #%d\" % (role_plain(who)[4:].capitalize(), len(same_active) + 1))",
            "+         label = cand",
            "+     else:",
            "+         ephemeral = True",
            "+         label = short_role or _short_subagent_label(who, \"Helper\")",
            "+     defined = doc[\"defined\"].get(tname_clean) or doc[\"defined\"].get(tname_clean.lower()) or {}",
            "+     readonly = False",
            "+     defined_write = False",
            "+     if tname_clean.lower() == \"research\":",
            "+         readonly = True",
            "+     elif isinstance(defined, dict) and defined:",
            "+         if defined.get(\"enable_write_tools\") is True:",
            "+             defined_write = True",
            "+         else:",
            "+             readonly = True",
            "+     prev = children.get(key) if isinstance(children.get(key), dict) else {}",
            "+     rec = {",
            "+         \"session\": root_id,",
            "+         \"parent\": _norm_actor_id(parent_id) or root_id,",
            "+         \"who\": who,",
            "+         \"label\": label,",
            "+         \"ephemeral\": ephemeral,",
            "+         \"readonly\": readonly,",
            "+         \"defined_write\": defined_write,",
            "+         \"active\": True,",
            "+         \"started_logged\": bool(prev.get(\"started_logged\")),",
            "+         \"ts\": now,",
            "+     }",
            "+     children[key] = rec",
            "+     return dict(rec, id=key), promoted",
            "+ ",
            "+ ",
            "+ def _extract_subagent_ids(payload, call):",
            "+     \"\"\"Extract newly spawned subagent conversationIds in Subagents[] order from PostToolUse payload (result first,",
            "+     bounded 128 KB transcript tail fallback for older Antigravity builds).\"\"\"",
            "+     def scan(text):",
            "+         seen, out = set(), []",
            "+         for m in _SUBAGENT_CONV_RX.finditer(text or \"\"):",
            "+             cid = m.group(1).strip()",
            "+             if cid and cid not in seen:",
            "+                 seen.add(cid)",
            "+                 out.append(cid)",
            "+         return out",
            "+ ",
            "+     def walk(obj, seen, out):",
            "+         if isinstance(obj, dict):",
            "+             for k in (\"conversationIds\", \"conversation_ids\"):",
            "+                 arr = obj.get(k)",
            "+                 if isinstance(arr, list):",
            "+                     for item in arr:",
            "+                         if isinstance(item, str) and item.strip() and item.strip() not in seen:",
            "+                             seen.add(item.strip())",
            "+                             out.append(item.strip())",
            "+             for k in (\"conversationId\", \"conversation_id\"):",
            "+                 v = obj.get(k)",
            "+                 if isinstance(v, str) and v.strip() and v.strip() not in seen:",
            "+                     seen.add(v.strip())",
            "+                     out.append(v.strip())",
            "+             for v in obj.values():",
            "+                 if isinstance(v, (dict, list)):",
            "+                     walk(v, seen, out)",
            "+         elif isinstance(obj, list):",
            "+             for item in obj:",
            "+                 if isinstance(item, (dict, list)):",
            "+                     walk(item, seen, out)",
            "+ ",
            "+     for key in (\"result\", \"tool_response\", \"output\"):",
            "+         val = payload.get(key)",
            "+         if isinstance(val, str) and val.strip():",
            "+             try:",
            "+                 parsed = json.loads(val)",
            "+             except (TypeError, ValueError):",
            "+                 parsed = None",
            "+             if isinstance(parsed, (dict, list)):",
            "+                 seen, out = set(), []",
            "+                 walk(parsed, seen, out)",
            "+                 if out:",
            "+                     return out",
            "+             ids = scan(val)",
            "+             if ids:",
            "+                 return ids",
            "+         elif isinstance(val, (dict, list)):",
            "+             seen, out = set(), []",
            "+             walk(val, seen, out)",
            "+             if out:",
            "+                 return out",
            "+             try:",
            "+                 ids = scan(json.dumps(val))",
            "+                 if ids:",
            "+                     return ids",
            "+             except (TypeError, ValueError):",
            "+                 pass",
            "+     # Fallback: bounded 128 KB tail scan of transcriptPath (never read unbounded logs inside a hook)",
            "+     tpath = str(payload.get(\"transcriptPath\") or \"\").strip()",
            "+     if tpath:",
            "+         cands = []",
            "+         if os.path.basename(tpath) == \"transcript.jsonl\":",
            "+             full_t = os.path.join(os.path.dirname(tpath), \"transcript_full.jsonl\")",
            "+             if os.path.isfile(full_t):",
            "+                 cands.append(full_t)",
            "+         if os.path.isfile(tpath):",
            "+             cands.append(tpath)",
            "+         node = payload.get(\"toolCall\") if isinstance(payload.get(\"toolCall\"), dict) else {}",
            "+         tc_id = str(node.get(\"id\") or \"\").strip()",
            "+         for path in cands:",
            "+             try:",
            "+                 with open(path, \"rb\") as f:",
            "+                     f.seek(0, os.SEEK_END)",
            "+                     start = max(0, f.tell() - 131072)",
            "+                     f.seek(start)",
            "+                     lines = f.read().decode(\"utf-8\", \"replace\").splitlines()[1 if start else 0:]",
            "+                 for line in reversed(lines):",
            "+                     if \"conversationId\" not in line:",
            "+                         continue",
            "+                     if tc_id and tc_id not in line and \"invoke_subagent\" not in line:",
            "+                         continue",
            "+                     ids = scan(line)",
            "+                     if ids:",
            "+                         return ids",
            "+             except (OSError, IOError):",
            "+                 continue",
            "+     return []",
            "+ ",
            "+ ",
            "+ def _record_defined_subagent(project, call):",
            "+     \"\"\"Record a permitted define_subagent call in subagents.json so later invoke_subagent inherits its write flag.\"\"\"",
            "+     if str(call.tool or \"\").lower() != \"define_subagent\":",
            "+         return",
            "+     inp = call.input if isinstance(call.input, dict) else {}",
            "+     name = str(inp.get(\"name\") or inp.get(\"Name\") or \"\").strip()",
            "+     if not name or name.lower().startswith(SPECIALIST_PREFIX):",
            "+         return",
            "+     def _mut(doc):",
            "+         doc[\"defined\"][name] = {",
            "+             \"enable_write_tools\": bool(inp.get(\"enable_write_tools\") is True),",
            "+             \"enable_mcp_tools\": bool(inp.get(\"enable_mcp_tools\") is True),",
            "+             \"ts\": round(time.time(), 2),",
            "+         }",
            "+         return True, None",
            "+     try:",
            "+         _update_subagents(project, _mut)",
            "+     except Exception as exc:  # noqa: BLE001",
            "+         hooks_log(project, \"define_subagent state not kept: %s: %s\" % (type(exc).__name__, exc))",
            "+ ",
            "+ ",
            "+ def _record_claude_pending(project, call):",
            "+     \"\"\"Record a permitted Claude Agent/Task call so SubagentStart can attach its short description label.\"\"\"",
            "+     if call.format != \"claude\" or str(call.tool or \"\").lower() not in (\"agent\", \"task\"):",
            "+         return",
            "+     inp = call.input if isinstance(call.input, dict) else {}",
            "+     who = str(inp.get(\"subagent_type\") or inp.get(\"agent_type\") or \"\").strip()",
            "+     desc = str(inp.get(\"description\") or \"\").strip()",
            "+     label = _short_subagent_label(desc, \"\" if _is_installed_role(project, who) else who)",
            "+     def _mut(doc):",
            "+         doc[\"claude_pending\"].append({",
            "+             \"session\": call.session,",
            "+             \"who\": who,",
            "+             \"label\": label,",
            "+             \"ts\": round(time.time(), 2),",
            "+         })",
            "+         return True, None",
            "+     try:",
            "+         _update_subagents(project, _mut)",
            "+     except Exception as exc:  # noqa: BLE001",
            "+         hooks_log(project, \"claude pending subagent not kept: %s: %s\" % (type(exc).__name__, exc))",
            "+ ",
            "+ ",
            "+ def _maybe_antigravity_prompt(project, call):",
            "+     \"\"\"10.46: detect new Antigravity user prompt boundaries from lastUserInput inside existing PreToolUse/Stop hooks",
            "+     without adding a blocking PreInvocation hook.\"\"\"",
            "+     if call.format != \"antigravity\" or call.subagent or not overlay_on(project):",
            "+         return",
            "+     prompt = str(call.payload.get(\"lastUserInput\") or \"\").strip()",
            "+     if not prompt or program_notice(prompt):",
            "+         return",
            "+     sid = call.session",
            "+     if not sid:",
            "+         return",
            "+     def _mut(doc):",
            "+         turn = doc[\"turns\"].get(sid) if isinstance(doc[\"turns\"].get(sid), dict) else {}",
            "+         clipped = prompt[:500]",
            "+         if clipped != turn.get(\"last_prompt\") or turn.get(\"idle\"):",
            "+             doc[\"turns\"][sid] = {\"last_prompt\": clipped, \"idle\": False, \"ts\": round(time.time(), 2)}",
            "+             return True, True",
            "+         return False, False",
            "+     try:",
            "+         if _update_subagents(project, _mut):",
            "+             line = {\"kind\": \"prompt\", \"what\": _plain(prompt.splitlines()[0], 160), \"agent\": call.agent, \"session\": sid}",
            "+             if prompt.startswith(\"/\"):",
            "+                 line[\"soft\"] = True",
            "+             append_activity(project, line)",
            "+     except Exception as exc:  # noqa: BLE001",
            "+         hooks_log(project, \"antigravity prompt not kept: %s: %s\" % (type(exc).__name__, exc))",
            "+ ",
            "+ ",
            "+ def _emit_sub_event(project, kind, rec, agent, session):",
            "+     \"\"\"Write a sub-start or sub-stop activity line with base who + optional id/label/ephemeral.\"\"\"",
            "+     if not overlay_on(project) or not isinstance(rec, dict):",
            "+         return",
            "+     entry = {\"kind\": kind, \"who\": rec.get(\"who\") or \"subagent\", \"agent\": agent, \"session\": session}",
            "+     aid = _norm_actor_id(rec.get(\"id\") or \"\")",
            "+     if aid:",
            "+         entry[\"id\"] = aid",
            "+     lbl = str(rec.get(\"label\") or \"\").strip()",
            "+     if lbl:",
            "+         entry[\"label\"] = lbl[:40]",
            "+     if rec.get(\"ephemeral\"):",
            "+         entry[\"ephemeral\"] = True",
            "+     append_activity(project, entry)",
            "+ ",
            "+ ",
            "+ def _post_tool_subagents(project, call):",
            "+     \"\"\"10.46: correlate Antigravity invoke_subagent, send_message, and manage_subagents PostToolUse events.\"\"\"",
            "+     low = str(call.tool or \"\").lower()",
            "+     inp = call.input if isinstance(call.input, dict) else {}",
            "+     if low in (\"invoke_subagent\", \"start_subagent\"):",
            "+         subs = inp.get(\"Subagents\") if isinstance(inp.get(\"Subagents\"), list) and inp.get(\"Subagents\") else [inp]",
            "+         subs = [s for s in subs if isinstance(s, dict)]",
            "+         ids = _extract_subagent_ids(call.payload, call)",
            "+         if not subs or not ids:",
            "+             return",
            "+         pairs = list(zip(ids, subs))",
            "+         parent_id = call.conversation_id or call.session",
            "+         root_id = call.session",
            "+         now = round(time.time(), 2)",
            "+         def _mut(doc):",
            "+             created, promoted = [], []",
            "+             for cid, sub in pairs:",
            "+                 tname = str(sub.get(\"TypeName\") or sub.get(\"type_name\") or sub.get(\"subagent_type\") or",
            "+                             sub.get(\"name\") or \"\").strip()",
            "+                 role_lbl = str(sub.get(\"Role\") or sub.get(\"role\") or \"\").strip()",
            "+                 rec, prom = _register_child_in_doc(project, doc, cid, root_id, parent_id, tname, role_lbl, now)",
            "+                 if rec:",
            "+                     key = rec[\"id\"]",
            "+                     need_log = not doc[\"children\"][key].get(\"started_logged\")",
            "+                     doc[\"children\"][key][\"started_logged\"] = True",
            "+                     created.append((rec, need_log))",
            "+                 promoted.extend(prom)",
            "+             return bool(created or promoted), (created, promoted)",
            "+         created, promoted = _update_subagents(project, _mut)",
            "+         if created:",
            "+             session = load_session(project)",
            "+             if not session.get(\"task_started\"):",
            "+                 _start_task_clock(session)",
            "+                 save_session(project, session)",
            "+         for prom in promoted:",
            "+             _emit_sub_event(project, \"sub-start\", prom, call.agent, call.session)",
            "+         for rec, need_log in created:",
            "+             if need_log and rec.get(\"who\"):",
            "+                 append_touched(project, {\"t\": iso_now(), \"event\": \"subagent-start\", \"agent\": call.agent,",
            "+                                          \"who\": rec[\"who\"], \"session\": call.session})",
            "+             _emit_sub_event(project, \"sub-start\", rec, call.agent, call.session)",
            "+     elif low in (\"send_message\", \"sendmessage\") and not call.subagent:",
            "+         rec_id = _norm_actor_id(inp.get(\"Recipient\") or inp.get(\"recipient\") or \"\")",
            "+         if not rec_id:",
            "+             return",
            "+         def _mut(doc):",
            "+             ch = doc[\"children\"].get(rec_id)",
            "+             if isinstance(ch, dict):",
            "+                 ch[\"active\"] = True",
            "+                 ch[\"ts\"] = round(time.time(), 2)",
            "+                 return True, dict(ch, id=rec_id)",
            "+             return False, None",
            "+         woken = _update_subagents(project, _mut)",
            "+         if woken:",
            "+             _emit_sub_event(project, \"sub-start\", woken, call.agent, call.session)",
            "+     elif low == \"manage_subagents\":",
            "+         action = str(inp.get(\"Action\") or inp.get(\"action\") or \"\").strip().lower()",
            "+         if action not in (\"kill\", \"kill_all\"):",
            "+             return",
            "+         target_ids = [_norm_actor_id(x) for x in (inp.get(\"ConversationIds\") or []) if _norm_actor_id(x)] \\",
            "+             if isinstance(inp.get(\"ConversationIds\"), list) else []",
            "+         def _mut(doc):",
            "+             children = doc[\"children\"]",
            "+             stopped = []",
            "+             if action == \"kill_all\":",
            "+                 for k, v in children.items():",
            "+                     if isinstance(v, dict) and v.get(\"active\") and v.get(\"session\") == call.session:",
            "+                         v[\"active\"] = False",
            "+                         stopped.append(dict(v, id=k))",
            "+             else:",
            "+                 victims = set(target_ids)",
            "+                 # Cascade to all descendants via parent link",
            "+                 growing = True",
            "+                 while growing:",
            "+                     growing = False",
            "+                     for k, v in children.items():",
            "+                         if k not in victims and isinstance(v, dict) and v.get(\"parent\") in victims:",
            "+                             victims.add(k)",
            "+                             growing = True",
            "+                 for k in sorted(victims):",
            "+                     v = children.get(k)",
            "+                     if isinstance(v, dict) and v.get(\"active\"):",
            "+                         v[\"active\"] = False",
            "+                         stopped.append(dict(v, id=k))",
            "+             return bool(stopped), stopped",
            "+         stopped = _update_subagents(project, _mut)",
            "+         for rec in stopped:",
            "+             _emit_sub_event(project, \"sub-stop\", rec, call.agent, call.session)",
            "+             if rec.get(\"who\"):",
            "+                 append_touched(project, {\"t\": iso_now(), \"event\": \"subagent-stop\", \"agent\": call.agent,",
            "+                                          \"who\": rec[\"who\"], \"session\": call.session})",
            "  ",
            "  "
        ],
        [
            "  ",
            "  def name_subagent(project, call):",
            "-     \"\"\"9.9: Qwen Code names a subagent (agent_type) only in its SubagentStart event; the tool calls of that run carry",
            "-     its agent_id alone. The name is written down when the run starts (one line each in",
            "-     AgentKit/.local/subagent-names.jsonl: lines are only added, so runs that start together lose none) and looked",
            "-     up for every later call. A uak-* name makes the call that specialist's (its role's limits apply, and the window",
            "-     shows who did it); any other name (a general helper, a fork of the main session) stays that name, and strict",
            "-     delegation refuses its edits as it does any subagent's that is no specialist. Only a run whose start was never",
            "-     seen stays unnamed and is not held to strict delegation (`subagent_unknown`): the hook cannot tell a specialist",
            "-     from a helper there, and refusing would stop the specialists. Never raises.\"\"\"",
            "-     if call.spec.get(\"subagent_names\") != \"start-event\":",
            "-         return",
            "+     \"\"\"Resolve subagent identity across hosts (never raises):",
            "+     - Qwen Code (`subagent_names == \"start-event\"`): tracks agent_id -> agent_type in subagent-names.jsonl.",
            "+     - Antigravity (`call.child_id`): resolves child conversationId from subagents.json (populated by",
            "+       PostToolUse(invoke_subagent)), setting role (installed uak-* only), label, ephemeral, readonly, parent_id.",
            "+     - Claude Code (`call.agent_id`): tracks per-instance labels and parallel-same-role promotion in subagents.json.\"\"\"",
            "      try:",
            "+         if call.format == \"antigravity\" and call.child_id:",
            "+             doc = _read_subagents(project)",
            "+             rec = _find_child(doc, call.child_id)",
            "+             call.actor_id = _norm_actor_id(call.child_id)",
            "+             if rec:",
            "+                 who = str(rec.get(\"who\") or \"\").strip()",
            "+                 call.who = who",
            "+                 if _is_installed_role(project, who):",
            "+                     call.role = who.lower()",
            "+                 call.actor_label = str(rec.get(\"label\") or \"\").strip()",
            "+                 call.actor_ephemeral = bool(rec.get(\"ephemeral\"))",
            "+                 call.subagent_readonly = bool(rec.get(\"readonly\"))",
            "+                 call.subagent_defined_write = bool(rec.get(\"defined_write\"))",
            "+                 call.parent_id = str(rec.get(\"parent\") or call.root_conversation_id or \"\")",
            "+             else:",
            "+                 call.who = \"\"",
            "+                 call.actor_ephemeral = True",
            "+                 call.parent_id = call.root_conversation_id",
            "+             return",
            "+ ",
            "+         if call.format == \"claude\" and call.agent_id:",
            "+             aid = _norm_actor_id(call.agent_id)",
            "+             call.actor_id = aid",
            "+             if call.event == \"subagent-start\":",
            "+                 who = str(call.who or \"\").strip()",
            "+                 now = round(time.time(), 2)",
            "+                 def _mut(doc):",
            "+                     pend = doc[\"claude_pending\"]",
            "+                     matched_label = \"\"",
            "+                     matched_any = False",
            "+                     for idx, item in enumerate(pend):",
            "+                         if item.get(\"session\") == call.session and (",
            "+                                 (who and item.get(\"who\") == who) or (not who and not item.get(\"who\"))):",
            "+                             matched_label = str(item.get(\"label\") or \"\")",
            "+                             matched_any = True",
            "+                             pend.pop(idx)",
            "+                             break",
            "+                     if not who and not matched_any:",
            "+                         return False, (None, [])",
            "+                     rec, prom = _register_child_in_doc(project, doc, aid, call.session, call.session,",
            "+                                                        who or \"subagent\", matched_label, now)",
            "+                     if rec:",
            "+                         doc[\"children\"][rec[\"id\"]][\"started_logged\"] = True",
            "+                     return bool(rec or prom), (rec, prom)",
            "+                 rec, prom = _update_subagents(project, _mut)",
            "+                 if rec:",
            "+                     call.who = rec[\"who\"]",
            "+                     if _is_installed_role(project, call.who):",
            "+                         call.role = call.who.lower()",
            "+                     call.actor_label = rec[\"label\"]",
            "+                     call.actor_ephemeral = bool(rec[\"ephemeral\"])",
            "+                 call._promoted = prom",
            "+                 return",
            "+             doc = _read_subagents(project)",
            "+             rec = _find_child(doc, aid)",
            "+             if rec:",
            "+                 if not call.who:",
            "+                     call.who = str(rec.get(\"who\") or \"\")",
            "+                 call.actor_label = str(rec.get(\"label\") or \"\")",
            "+                 call.actor_ephemeral = bool(rec.get(\"ephemeral\"))",
            "+                 call.parent_id = str(rec.get(\"parent\") or call.session or \"\")",
            "+             if call.event == \"subagent-stop\" and rec:",
            "+                 def _stop(d):",
            "+                     ch = d[\"children\"].get(aid)",
            "+                     if isinstance(ch, dict) and ch.get(\"active\"):",
            "+                         ch[\"active\"] = False",
            "+                         return True, None",
            "+                     return False, None",
            "+                 _update_subagents(project, _stop)",
            "+             return",
            "+ ",
            "+         if call.spec.get(\"subagent_names\") != \"start-event\":",
            "+             return",
            "          run = call.payload.get(\"agent_id\")",
            "          if not isinstance(run, str) or not run.strip():"
        ],
        [
            "                  path = os.path.join(project.local_dir, SUBAGENT_NAMES_FILE)",
            "                  ensure_dir(project.local_dir)",
            "-                 try:",
            "-                     if os.path.getsize(path) > 2 * SUBAGENT_NAMES_MAX:",
            "-                         with open(path, \"rb\") as f:",
            "-                             f.seek(-SUBAGENT_NAMES_MAX, os.SEEK_END)",
            "-                             keep = f.read().split(b\"\\n\", 1)[-1]",
            "-                         tmp = \"%s.tmp.%d.%d\" % (path, os.getpid(), threading.get_ident())",
            "-                         with open(tmp, \"wb\") as f:",
            "-                             f.write(keep)",
            "-                         os.replace(tmp, path)",
            "-                 except (OSError, IOError):",
            "-                     pass",
            "-                 with open(path, \"a\", encoding=\"utf-8\") as f:",
            "-                     f.write(json.dumps({\"t\": iso_now(), \"session\": call.session, \"id\": run,",
            "-                                         \"name\": name.strip()[:100]}) + \"\\n\")",
            "+                 with _SubagentsLock(project):",
            "+                     try:",
            "+                         if os.path.getsize(path) > 2 * SUBAGENT_NAMES_MAX:",
            "+                             with open(path, \"rb\") as f:",
            "+                                 f.seek(-SUBAGENT_NAMES_MAX, os.SEEK_END)",
            "+                                 keep = f.read().split(b\"\\n\", 1)[-1]",
            "+                             tmp = \"%s.tmp.%d.%d\" % (path, os.getpid(), threading.get_ident())",
            "+                             with open(tmp, \"wb\") as f:",
            "+                                 f.write(keep)",
            "+                             os.replace(tmp, path)",
            "+                     except (OSError, IOError):",
            "+                         pass",
            "+                     with open(path, \"a\", encoding=\"utf-8\") as f:",
            "+                         f.write(json.dumps({\"t\": iso_now(), \"session\": call.session, \"id\": run,",
            "+                                             \"name\": name.strip()[:100]}) + \"\\n\")",
            "              return",
            "          if call.event not in (\"pre-tool\", \"post-tool\") or call.role:"
        ],
        [
            "          # newer settings file meets an older uak",
            "          sys.stderr.write(\"uak hook: unknown event %r ignored (known: %s)\\n\" % (event, \", \".join(HOOK_EVENTS)))",
            "+         if (HOOK_AGENTS.get(a.agent) or {}).get(\"format\") in EMPTY_JSON_FORMATS:",
            "+             print(\"{}\")",
            "          return EXIT_OK",
            "      try:"
        ],
        [
            "      except UakError as err:",
            "          sys.stderr.write(\"uak hook: %s\\n\" % err.message)",
            "-         return EXIT_OK          # fail open: the hook is misplaced, the agent keeps working",
            "+         if a.agent == \"antigravity\":",
            "+             _hook_failed_answer(a.agent, event, err.message)",
            "+         elif (HOOK_AGENTS.get(a.agent) or {}).get(\"format\") in EMPTY_JSON_FORMATS:",
            "+             print(\"{}\")",
            "+         return EXIT_OK          # fail open for other hosts when misplaced; Antigravity still receives valid JSON",
            "      answered = False",
            "      try:"
        ],
        [
            "              return EXIT_OK",
            "          call = HookCall(a.agent, event, payload, cursor_event=a.cursor_event)",
            "-         name_subagent(p, call)          # 9.9: a host that names a subagent only when it starts (Qwen Code)",
            "+         name_subagent(p, call)",
            "          if event == \"activity\":         # 6.3, the overlay: a background hook, never an answer",
            "              activity_event(p, call)"
        ],
        [
            "          if event in (\"prompt\", \"reply\"):    # 7.7, the overlay: never a decision",
            "              try:",
            "-                 if overlay_on(p) and not _activity_who(call) and event == \"prompt\":",
            "+                 if overlay_on(p) and not call.subagent and not _activity_who(call) and event == \"prompt\":",
            "                      prompt_line(p, call)        # 7.8: \"reply\" (the final text) is no news: the report is not in it",
            "              except Exception as exc:  # noqa: BLE001 - the overlay is never worth a held-up request"
        ],
        [
            "              return EXIT_OK",
            "          if event == \"session-start\":",
            "+             if call.subagent:",
            "+                 # 10.46: child SessionStart (e.g. Antigravity subagent) must never inject Director instructions,",
            "+                 # open/focus the overlay, clobber session.json, or emit a main \"session\" restart line.",
            "+                 if call.format == \"antigravity\" and call.actor_id:",
            "+                     def _mark_started(doc):",
            "+                         ch = doc[\"children\"].get(call.actor_id)",
            "+                         if isinstance(ch, dict) and not ch.get(\"started_logged\"):",
            "+                             ch[\"started_logged\"] = True",
            "+                             ch[\"active\"] = True",
            "+                             return True, dict(ch, id=call.actor_id)",
            "+                         return False, None",
            "+                     started_rec = _update_subagents(p, _mark_started)",
            "+                     if started_rec:",
            "+                         if started_rec.get(\"who\"):",
            "+                             append_touched(p, {\"t\": iso_now(), \"event\": \"subagent-start\", \"agent\": call.agent,",
            "+                                                \"who\": started_rec[\"who\"], \"session\": call.session})",
            "+                         _emit_sub_event(p, \"sub-start\", started_rec, call.agent, call.session)",
            "+                 if call.format in EMPTY_JSON_FORMATS:",
            "+                     print(\"{}\")",
            "+                 return EXIT_OK",
            "              session = load_session(p)",
            "              try:"
        ],
        [
            "                  # 7.99: the window learns of a new session at once, and of one that \"clear\" began (a /clear, or the",
            "                  # plan's approval that clears the context): that one takes over the plan of the session before it",
            "-                 if call.session and not _activity_who(call):",
            "+                 if call.session and not call.subagent and not _activity_who(call):",
            "                      append_activity(p, {\"kind\": \"session\", \"source\": str(call.payload.get(\"source\") or \"\"),",
            "                                          \"agent\": call.agent, \"session\": call.session})"
        ],
        [
            "              return EXIT_OK",
            "          if event in HANDOFF_EVENTS:",
            "+             if call.subagent:",
            "+                 # 10.46: child Stop/SessionEnd marks ONLY this child stopped on Antigravity (which has no SubagentStop",
            "+                 # event); hosts with SubagentStop handle sub-stop there. Never overwrites handoff.md or emits main stop.",
            "+                 if event in (\"stop\", \"session-end\") and call.format == \"antigravity\":",
            "+                     aid = _norm_actor_id(call.actor_id)",
            "+                     stopped_rec = None",
            "+                     if aid:",
            "+                         def _mark_stopped(doc):",
            "+                             ch = doc[\"children\"].get(aid)",
            "+                             if isinstance(ch, dict):",
            "+                                 ch[\"active\"] = False",
            "+                                 return True, dict(ch, id=aid)",
            "+                             return False, None",
            "+                         stopped_rec = _update_subagents(p, _mark_stopped)",
            "+                     if not stopped_rec:",
            "+                         stopped_rec = {\"id\": aid, \"who\": _activity_who(call) or \"subagent\",",
            "+                                        \"label\": call.actor_label, \"ephemeral\": call.actor_ephemeral}",
            "+                     if call.who:",
            "+                         append_touched(p, {\"t\": iso_now(), \"event\": \"subagent-stop\", \"agent\": call.agent,",
            "+                                            \"who\": call.who, \"session\": call.session})",
            "+                     _emit_sub_event(p, \"sub-stop\", stopped_rec, call.agent, call.session)",
            "+                 if call.format in EMPTY_JSON_FORMATS:",
            "+                     print(\"{}\")",
            "+                 return EXIT_OK",
            "+             if event == \"stop\" and call.format == \"antigravity\":",
            "+                 _maybe_antigravity_prompt(p, call)",
            "+                 if call.payload.get(\"fullyIdle\") is False:",
            "+                     # Background subagents are still running: keep the task active in the overlay",
            "+                     print(\"{}\")",
            "+                     return EXIT_OK",
            "+                 if call.session:",
            "+                     def _mark_turn_idle(doc):",
            "+                         turn = doc[\"turns\"].get(call.session) if isinstance(doc[\"turns\"].get(call.session), dict) else {}",
            "+                         turn[\"idle\"] = True",
            "+                         turn[\"ts\"] = round(time.time(), 2)",
            "+                         doc[\"turns\"][call.session] = turn",
            "+                         for v in doc[\"children\"].values():",
            "+                             if isinstance(v, dict) and v.get(\"session\") == call.session and v.get(\"active\"):",
            "+                                 v[\"active\"] = False",
            "+                         return True, None",
            "+                     _update_subagents(p, _mark_turn_idle)",
            "              try:",
            "                  write_handoff(p, \"%s hook (%s)\" % (event, call.agent))",
            "              except (OSError, IOError, ValueError) as exc:",
            "                  hooks_log(p, \"handoff not written: %s\" % exc)",
            "-             if overlay_on(p) and event in (\"stop\", \"session-end\") and not _activity_who(call):",
            "+             if overlay_on(p) and event in (\"stop\", \"session-end\") and not call.subagent and not _activity_who(call):",
            "                  append_activity(p, {\"kind\": \"stop\" if event == \"stop\" else \"idle\", \"agent\": call.agent,",
            "                                      \"session\": call.session})"
        ],
        [
            "                                 \"session\": call.session})",
            "              if overlay_on(p):",
            "-                 append_activity(p, {\"kind\": \"sub-start\" if event == \"subagent-start\" else \"sub-stop\",",
            "-                                     \"who\": call.who, \"agent\": call.agent, \"session\": call.session})",
            "+                 for prom in getattr(call, \"_promoted\", ()):",
            "+                     _emit_sub_event(p, \"sub-start\", prom, call.agent, call.session)",
            "+                 append_activity(p, dict({\"kind\": \"sub-start\" if event == \"subagent-start\" else \"sub-stop\",",
            "+                                          \"who\": call.who, \"agent\": call.agent, \"session\": call.session},",
            "+                                         **_actor_meta(call)))",
            "              if call.format in EMPTY_JSON_FORMATS:",
            "                  print(\"{}\")",
            "              return EXIT_OK",
            "-         policy = HookPolicy(p)",
            "          if event == \"pre-tool\":",
            "              limit = hook_time_limit()"
        ],
        [
            "              stop = hook_deadline(limit, late)",
            "              try:",
            "+                 policy = HookPolicy(p)",
            "                  decision, reason = policy.decide(call)",
            "              finally:"
        ],
        [
            "              answered = True",
            "              sys.stdout.flush()",
            "+             if decision != \"deny\":",
            "+                 _record_defined_subagent(p, call)",
            "+                 _record_claude_pending(p, call)",
            "              if overlay_on(p):",
            "+                 _maybe_antigravity_prompt(p, call)",
            "                  if call.kind == \"shell\" and decision != \"deny\":",
            "                      _note_shell_session(p, call)"
        ],
        [
            "                      hooks_log(p, \"touched log not writable: %s\" % exc)",
            "              return EXIT_OK",
            "+         policy = HookPolicy(p)",
            "          # 10.3: the rule files changed and the human has not accepted it (a command the hook could not read, a",
            "          # project-wide replace, a branch switch): said once per change, in the log, the touched-files log and the"
        ],
        [
            "              last = _last_log_line(activity_path(p), session=call.session or None)",
            "              if isinstance(last, dict) and last.get(\"kind\") == \"wait\":",
            "-                 append_activity(p, {\"kind\": \"after\", \"agent\": call.agent, \"session\": call.session})",
            "+                 last_actor = str(last.get(\"id\") or last.get(\"who\") or \"\")",
            "+                 my_actor = _norm_actor_id(call.actor_id) or _activity_who(call)",
            "+                 if last_actor == my_actor:",
            "+                     append_activity(p, dict({\"kind\": \"after\", \"agent\": call.agent, \"session\": call.session},",
            "+                                             **({\"who\": _activity_who(call)} if _activity_who(call) else {}),",
            "+                                             **({\"id\": _norm_actor_id(call.actor_id)} if _norm_actor_id(call.actor_id)",
            "+                                                else {})))",
            "          if failed:",
            "              pass",
            "-         elif call.kind == \"edit\" and call.paths:",
            "-             append_touched(p, {\"t\": iso_now(), \"event\": \"post-tool\", \"agent\": call.agent, \"who\": _who(call),",
            "-                                \"tool\": call.tool, \"kind\": \"edit\",",
            "-                                \"paths\": [policy.rel(policy._abs(x, call.cwd)) for x in call.paths],",
            "-                                \"session\": call.session})",
            "-         elif call.kind == \"shell\" and call.command and _VCS_LOG_RX.search(call.command):",
            "-             append_touched(p, {\"t\": iso_now(), \"event\": \"post-tool\", \"agent\": call.agent, \"who\": _who(call),",
            "-                                \"tool\": call.tool, \"kind\": \"vcs\", \"command\": call.command[:300],",
            "-                                \"session\": call.session})",
            "+         else:",
            "+             if call.format == \"antigravity\":",
            "+                 try:",
            "+                     _post_tool_subagents(p, call)",
            "+                 except Exception as exc:  # noqa: BLE001 - never worth a failed hook",
            "+                     hooks_log(p, \"subagent post-tool not kept: %s: %s\" % (type(exc).__name__, exc))",
            "+             if call.kind == \"edit\" and call.paths:",
            "+                 append_touched(p, {\"t\": iso_now(), \"event\": \"post-tool\", \"agent\": call.agent, \"who\": _who(call),",
            "+                                    \"tool\": call.tool, \"kind\": \"edit\",",
            "+                                    \"paths\": [policy.rel(policy._abs(x, call.cwd)) for x in call.paths],",
            "+                                    \"session\": call.session})",
            "+             elif call.kind == \"shell\" and call.command and _VCS_LOG_RX.search(call.command):",
            "+                 append_touched(p, {\"t\": iso_now(), \"event\": \"post-tool\", \"agent\": call.agent, \"who\": _who(call),",
            "+                                    \"tool\": call.tool, \"kind\": \"vcs\", \"command\": call.command[:300],",
            "+                                    \"session\": call.session})",
            "          if call.format in EMPTY_JSON_FORMATS:",
            "              print(\"{}\")"
        ],
        [
            "      p.add_argument(\"--why\", default=\"\", help=\"why, up to 12 plain words\")",
            "      p.add_argument(\"--who\", default=\"\", help=\"your role id when you are a specialist (uak-gameplay-engineer)\")",
            "+     p.add_argument(\"--label\", default=\"\", help=\"short display label for an ad-hoc/parallel helper (overlay only)\")",
            "+     p.add_argument(\"--id\", default=\"\", help=\"instance id for a parallel helper (overlay only)\")",
            "+     p.add_argument(\"--ephemeral\", action=\"store_true\", help=\"mark this status line as an ad-hoc helper (overlay only)\")",
            "  ",
            "      p = add(\"overlay\", cmd_overlay, \"the always-on-top window that shows what the agents are doing and why\")"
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
