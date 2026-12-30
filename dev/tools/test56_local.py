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
PREV_CHANGED_FOR = "10.52"
PREV_CHANGED = {
    ".agents/hooks.json": [
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; sh \\\"$d/AgentKit/tools/uak\\\" hook pre-tool --agent antigravity\",",
            "+             \"command\": \"d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || { printf '{}\\\\n'; exit 0; }; exec sh \\\"$d/AgentKit/tools/uak\\\" hook pre-tool --agent antigravity\",",
            "              \"timeout\": 20",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; sh \\\"$d/AgentKit/tools/uak\\\" hook post-tool --agent antigravity\",",
            "+             \"command\": \"d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || { printf '{}\\\\n'; exit 0; }; exec sh \\\"$d/AgentKit/tools/uak\\\" hook post-tool --agent antigravity\",",
            "              \"timeout\": 20",
            "            }"
        ],
        [
            "        {",
            "          \"type\": \"command\",",
            "-         \"command\": \"d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; sh \\\"$d/AgentKit/tools/uak\\\" hook session-start --agent antigravity\",",
            "+         \"command\": \"d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || { printf '{}\\\\n'; exit 0; }; exec sh \\\"$d/AgentKit/tools/uak\\\" hook session-start --agent antigravity\",",
            "          \"timeout\": 30",
            "        }"
        ],
        [
            "        {",
            "          \"type\": \"command\",",
            "-         \"command\": \"d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; sh \\\"$d/AgentKit/tools/uak\\\" hook stop --agent antigravity\",",
            "+         \"command\": \"d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || { printf '{}\\\\n'; exit 0; }; exec sh \\\"$d/AgentKit/tools/uak\\\" hook stop --agent antigravity\",",
            "          \"timeout\": 10",
            "        }"
        ],
        [
            "        {",
            "          \"type\": \"command\",",
            "-         \"command\": \"d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; sh \\\"$d/AgentKit/tools/uak\\\" hook prompt --agent antigravity\",",
            "+         \"command\": \"d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || { printf '{}\\\\n'; exit 0; }; exec sh \\\"$d/AgentKit/tools/uak\\\" hook prompt --agent antigravity\",",
            "          \"timeout\": 10",
            "        }"
        ]
    ],
    ".claude/settings.json": [
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${CLAUDE_PROJECT_DIR}/AgentKit/tools/uak\\\" hook pre-tool --agent claude\",",
            "+             \"command\": \"d=\\\"${CLAUDE_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook pre-tool --agent claude\",",
            "              \"timeout\": 20",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${CLAUDE_PROJECT_DIR}/AgentKit/tools/uak\\\" hook activity --agent claude\",",
            "+             \"command\": \"d=\\\"${CLAUDE_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook activity --agent claude\",",
            "              \"timeout\": 10,",
            "              \"async\": true"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${CLAUDE_PROJECT_DIR}/AgentKit/tools/uak\\\" hook post-tool --agent claude\",",
            "+             \"command\": \"d=\\\"${CLAUDE_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook post-tool --agent claude\",",
            "              \"timeout\": 20",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${CLAUDE_PROJECT_DIR}/AgentKit/tools/uak\\\" hook session-start --agent claude\",",
            "+             \"command\": \"d=\\\"${CLAUDE_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook session-start --agent claude\",",
            "              \"timeout\": 30",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${CLAUDE_PROJECT_DIR}/AgentKit/tools/uak\\\" hook subagent-start --agent claude\",",
            "+             \"command\": \"d=\\\"${CLAUDE_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook subagent-start --agent claude\",",
            "              \"timeout\": 10",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${CLAUDE_PROJECT_DIR}/AgentKit/tools/uak\\\" hook subagent-stop --agent claude\",",
            "+             \"command\": \"d=\\\"${CLAUDE_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook subagent-stop --agent claude\",",
            "              \"timeout\": 10",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${CLAUDE_PROJECT_DIR}/AgentKit/tools/uak\\\" hook stop --agent claude\",",
            "+             \"command\": \"d=\\\"${CLAUDE_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook stop --agent claude\",",
            "              \"timeout\": 10",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${CLAUDE_PROJECT_DIR}/AgentKit/tools/uak\\\" hook session-end --agent claude\",",
            "+             \"command\": \"d=\\\"${CLAUDE_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook session-end --agent claude\",",
            "              \"timeout\": 10",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${CLAUDE_PROJECT_DIR}/AgentKit/tools/uak\\\" hook pre-compact --agent claude\",",
            "+             \"command\": \"d=\\\"${CLAUDE_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook pre-compact --agent claude\",",
            "              \"timeout\": 10",
            "            }"
        ]
    ],
    ".cursor/hooks.json": [
        [
            "      \"preToolUse\": [",
            "        {",
            "-         \"command\": \"sh \\\"$CURSOR_PROJECT_DIR/AgentKit/tools/uak\\\" hook pre-tool --agent cursor --cursor-event preToolUse\",",
            "+         \"command\": \"d=\\\"${CURSOR_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook pre-tool --agent cursor --cursor-event preToolUse\",",
            "          \"timeout\": 20,",
            "          \"failClosed\": false"
        ],
        [
            "      \"afterFileEdit\": [",
            "        {",
            "-         \"command\": \"sh \\\"$CURSOR_PROJECT_DIR/AgentKit/tools/uak\\\" hook post-tool --agent cursor --cursor-event afterFileEdit\",",
            "+         \"command\": \"d=\\\"${CURSOR_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook post-tool --agent cursor --cursor-event afterFileEdit\",",
            "          \"timeout\": 20,",
            "          \"failClosed\": false"
        ],
        [
            "      \"afterShellExecution\": [",
            "        {",
            "-         \"command\": \"sh \\\"$CURSOR_PROJECT_DIR/AgentKit/tools/uak\\\" hook post-tool --agent cursor --cursor-event afterShellExecution\",",
            "+         \"command\": \"d=\\\"${CURSOR_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook post-tool --agent cursor --cursor-event afterShellExecution\",",
            "          \"timeout\": 20,",
            "          \"failClosed\": false"
        ],
        [
            "      \"sessionStart\": [",
            "        {",
            "-         \"command\": \"sh \\\"$CURSOR_PROJECT_DIR/AgentKit/tools/uak\\\" hook session-start --agent cursor --cursor-event sessionStart\",",
            "+         \"command\": \"d=\\\"${CURSOR_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook session-start --agent cursor --cursor-event sessionStart\",",
            "          \"timeout\": 30,",
            "          \"failClosed\": false"
        ],
        [
            "      \"subagentStart\": [",
            "        {",
            "-         \"command\": \"sh \\\"$CURSOR_PROJECT_DIR/AgentKit/tools/uak\\\" hook subagent-start --agent cursor --cursor-event subagentStart\",",
            "+         \"command\": \"d=\\\"${CURSOR_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook subagent-start --agent cursor --cursor-event subagentStart\",",
            "          \"timeout\": 10,",
            "          \"failClosed\": false"
        ],
        [
            "      \"subagentStop\": [",
            "        {",
            "-         \"command\": \"sh \\\"$CURSOR_PROJECT_DIR/AgentKit/tools/uak\\\" hook subagent-stop --agent cursor --cursor-event subagentStop\",",
            "+         \"command\": \"d=\\\"${CURSOR_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook subagent-stop --agent cursor --cursor-event subagentStop\",",
            "          \"timeout\": 10,",
            "          \"failClosed\": false"
        ],
        [
            "      \"stop\": [",
            "        {",
            "-         \"command\": \"sh \\\"$CURSOR_PROJECT_DIR/AgentKit/tools/uak\\\" hook stop --agent cursor --cursor-event stop\",",
            "+         \"command\": \"d=\\\"${CURSOR_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook stop --agent cursor --cursor-event stop\",",
            "          \"timeout\": 10,",
            "          \"failClosed\": false"
        ],
        [
            "      \"sessionEnd\": [",
            "        {",
            "-         \"command\": \"sh \\\"$CURSOR_PROJECT_DIR/AgentKit/tools/uak\\\" hook session-end --agent cursor --cursor-event sessionEnd\",",
            "+         \"command\": \"d=\\\"${CURSOR_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook session-end --agent cursor --cursor-event sessionEnd\",",
            "          \"timeout\": 10,",
            "          \"failClosed\": false"
        ],
        [
            "      \"beforeSubmitPrompt\": [",
            "        {",
            "-         \"command\": \"sh \\\"$CURSOR_PROJECT_DIR/AgentKit/tools/uak\\\" hook prompt --agent cursor --cursor-event beforeSubmitPrompt\",",
            "+         \"command\": \"d=\\\"${CURSOR_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || { printf '{\\\"continue\\\": true}\\\\n'; exit 0; }; exec sh \\\"$d/AgentKit/tools/uak\\\" hook prompt --agent cursor --cursor-event beforeSubmitPrompt\",",
            "          \"timeout\": 10,",
            "          \"failClosed\": false"
        ]
    ],
    ".factory/hooks.json": [
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${FACTORY_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook pre-tool --agent factory\",",
            "+             \"command\": \"d=\\\"${FACTORY_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook pre-tool --agent factory\",",
            "              \"timeout\": 20",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${FACTORY_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook post-tool --agent factory\",",
            "+             \"command\": \"d=\\\"${FACTORY_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook post-tool --agent factory\",",
            "              \"timeout\": 20",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${FACTORY_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook session-start --agent factory\",",
            "+             \"command\": \"d=\\\"${FACTORY_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook session-start --agent factory\",",
            "              \"timeout\": 30",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${FACTORY_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook stop --agent factory\",",
            "+             \"command\": \"d=\\\"${FACTORY_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook stop --agent factory\",",
            "              \"timeout\": 10",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${FACTORY_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook session-end --agent factory\",",
            "+             \"command\": \"d=\\\"${FACTORY_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook session-end --agent factory\",",
            "              \"timeout\": 10",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${FACTORY_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook pre-compact --agent factory\",",
            "+             \"command\": \"d=\\\"${FACTORY_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook pre-compact --agent factory\",",
            "              \"timeout\": 10",
            "            }"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${FACTORY_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook prompt --agent factory\",",
            "+             \"command\": \"d=\\\"${FACTORY_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook prompt --agent factory\",",
            "              \"timeout\": 10",
            "            }"
        ]
    ],
    ".gemini/settings.json": [
        [
            "              \"name\": \"uak-agentkit-pre-tool\",",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${GEMINI_PROJECT_DIR}/AgentKit/tools/uak\\\" hook pre-tool --agent gemini\",",
            "+             \"command\": \"d=\\\"${GEMINI_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || { printf '{}\\\\n'; exit 0; }; exec sh \\\"$d/AgentKit/tools/uak\\\" hook pre-tool --agent gemini\",",
            "              \"timeout\": 20000,",
            "              \"description\": \"UE AgentKit agent-safety hook (pre-tool)\""
        ],
        [
            "              \"name\": \"uak-agentkit-post-tool\",",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${GEMINI_PROJECT_DIR}/AgentKit/tools/uak\\\" hook post-tool --agent gemini\",",
            "+             \"command\": \"d=\\\"${GEMINI_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || { printf '{}\\\\n'; exit 0; }; exec sh \\\"$d/AgentKit/tools/uak\\\" hook post-tool --agent gemini\",",
            "              \"timeout\": 20000,",
            "              \"description\": \"UE AgentKit agent-safety hook (post-tool)\""
        ],
        [
            "              \"name\": \"uak-agentkit-session-end\",",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${GEMINI_PROJECT_DIR}/AgentKit/tools/uak\\\" hook session-end --agent gemini\",",
            "+             \"command\": \"d=\\\"${GEMINI_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || { printf '{}\\\\n'; exit 0; }; exec sh \\\"$d/AgentKit/tools/uak\\\" hook session-end --agent gemini\",",
            "              \"timeout\": 10000,",
            "              \"description\": \"UE AgentKit agent-safety hook (session-end)\""
        ],
        [
            "              \"name\": \"uak-agentkit-session-start\",",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${GEMINI_PROJECT_DIR}/AgentKit/tools/uak\\\" hook session-start --agent gemini\",",
            "+             \"command\": \"d=\\\"${GEMINI_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || { printf '{}\\\\n'; exit 0; }; exec sh \\\"$d/AgentKit/tools/uak\\\" hook session-start --agent gemini\",",
            "              \"timeout\": 30000,",
            "              \"description\": \"UE AgentKit agent-safety hook (session-start)\""
        ],
        [
            "              \"name\": \"uak-agentkit-prompt\",",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${GEMINI_PROJECT_DIR}/AgentKit/tools/uak\\\" hook prompt --agent gemini\",",
            "+             \"command\": \"d=\\\"${GEMINI_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || { printf '{}\\\\n'; exit 0; }; exec sh \\\"$d/AgentKit/tools/uak\\\" hook prompt --agent gemini\",",
            "              \"timeout\": 10000,",
            "              \"description\": \"UE AgentKit agent-safety hook (prompt)\""
        ],
        [
            "              \"name\": \"uak-agentkit-stop\",",
            "              \"type\": \"command\",",
            "-             \"command\": \"sh \\\"${GEMINI_PROJECT_DIR}/AgentKit/tools/uak\\\" hook stop --agent gemini\",",
            "+             \"command\": \"d=\\\"${GEMINI_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || { printf '{}\\\\n'; exit 0; }; exec sh \\\"$d/AgentKit/tools/uak\\\" hook stop --agent gemini\",",
            "              \"timeout\": 10000,",
            "              \"description\": \"UE AgentKit agent-safety hook (stop)\""
        ]
    ],
    ".qwen/settings.json": [
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${QWEN_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook pre-tool --agent qwen\",",
            "+             \"command\": \"d=\\\"${QWEN_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook pre-tool --agent qwen\",",
            "              \"shell\": \"bash\",",
            "              \"timeout\": 20"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${QWEN_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook post-tool --agent qwen\",",
            "+             \"command\": \"d=\\\"${QWEN_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook post-tool --agent qwen\",",
            "              \"shell\": \"bash\",",
            "              \"timeout\": 20"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${QWEN_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook session-start --agent qwen\",",
            "+             \"command\": \"d=\\\"${QWEN_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook session-start --agent qwen\",",
            "              \"shell\": \"bash\",",
            "              \"timeout\": 30"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${QWEN_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook subagent-start --agent qwen\",",
            "+             \"command\": \"d=\\\"${QWEN_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook subagent-start --agent qwen\",",
            "              \"shell\": \"bash\",",
            "              \"timeout\": 10"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${QWEN_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook subagent-stop --agent qwen\",",
            "+             \"command\": \"d=\\\"${QWEN_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook subagent-stop --agent qwen\",",
            "              \"shell\": \"bash\",",
            "              \"timeout\": 10"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${QWEN_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook stop --agent qwen\",",
            "+             \"command\": \"d=\\\"${QWEN_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook stop --agent qwen\",",
            "              \"shell\": \"bash\",",
            "              \"timeout\": 10"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${QWEN_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook session-end --agent qwen\",",
            "+             \"command\": \"d=\\\"${QWEN_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook session-end --agent qwen\",",
            "              \"shell\": \"bash\",",
            "              \"timeout\": 10"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${QWEN_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook pre-compact --agent qwen\",",
            "+             \"command\": \"d=\\\"${QWEN_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook pre-compact --agent qwen\",",
            "              \"shell\": \"bash\",",
            "              \"timeout\": 10"
        ],
        [
            "            {",
            "              \"type\": \"command\",",
            "-             \"command\": \"f=\\\"${QWEN_PROJECT_DIR}/AgentKit/tools/uak\\\"; [ -f \\\"$f\\\" ] || exit 0; exec sh \\\"$f\\\" hook prompt --agent qwen\",",
            "+             \"command\": \"d=\\\"${QWEN_PROJECT_DIR}\\\"; [ -n \\\"$d\\\" ] || d=\\\"$PWD\\\"; case \\\"$d\\\" in [A-Za-z]:\\\\\\\\*|\\\\\\\\\\\\\\\\*) d=\\\"$(cygpath -u \\\"$d\\\" 2>/dev/null || printf '%s' \\\"$d\\\" | tr '\\\\\\\\' '/')\\\" ;; esac; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; if [ ! -f \\\"$d/AgentKit/tools/uak\\\" ]; then d=\\\"$PWD\\\"; while [ ! -f \\\"$d/AgentKit/tools/uak\\\" ] && [ \\\"$d\\\" != \\\"${d%/*}\\\" ]; do d=\\\"${d%/*}\\\"; done; fi; [ -f \\\"$d/AgentKit/tools/uak\\\" ] || exit 0; exec sh \\\"$d/AgentKit/tools/uak\\\" hook prompt --agent qwen\",",
            "              \"shell\": \"bash\",",
            "              \"timeout\": 10"
        ]
    ],
    "AgentKit/tools/overlay.py": [
        [
            "  import threading",
            "  import time",
            "+ import uuid",
            "  import zlib",
            "  "
        ],
        [
            "      except (OSError, ValueError, TypeError):",
            "          pass",
            "+ ",
            "+ ",
            "+ WAIT_SETTLE_AFTER = 30.0",
            "+ _LIVE_OVERLAY_IDS = set()",
            "+ ",
            "+ ",
            "+ def _safe_ts(raw, fallback=None):",
            "+     \"\"\"Sanitize a timestamp from activity/report JSON against NaN, Inf, negative, or overflow values.\"\"\"",
            "+     try:",
            "+         v = float(raw)",
            "+     except (TypeError, ValueError):",
            "+         v = 0.0",
            "+     if not math.isfinite(v) or v <= 0.0 or v > 4102444800.0:",
            "+         return time.time() if fallback is None else float(fallback)",
            "+     return v",
            "+ ",
            "+ ",
            "+ def _overlay_pid_alive(pid):",
            "+     \"\"\"Zero-subprocess PID liveness check for pruning stale standalone overlay registry entries.\"\"\"",
            "+     if isinstance(pid, bool):",
            "+         return False",
            "+     try:",
            "+         n = int(pid)",
            "+     except (TypeError, ValueError):",
            "+         return False",
            "+     if n <= 0:",
            "+         return False",
            "+     if os.name == \"nt\":",
            "+         try:",
            "+             import ctypes",
            "+             k32 = ctypes.WinDLL(\"kernel32\", use_last_error=True)",
            "+             k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]",
            "+             k32.OpenProcess.restype = ctypes.c_void_p",
            "+             k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]",
            "+             k32.GetExitCodeProcess.restype = ctypes.c_int",
            "+             k32.CloseHandle.argtypes = [ctypes.c_void_p]",
            "+             k32.CloseHandle.restype = ctypes.c_int",
            "+             h = k32.OpenProcess(0x1000, 0, n)",
            "+             if not h:",
            "+                 return ctypes.get_last_error() == 5",
            "+             try:",
            "+                 code = ctypes.c_uint32(0)",
            "+                 if k32.GetExitCodeProcess(h, ctypes.byref(code)):",
            "+                     return code.value == 259",
            "+                 return True",
            "+             finally:",
            "+                 k32.CloseHandle(h)",
            "+         except Exception:  # noqa: BLE001",
            "+             return False",
            "+     try:",
            "+         os.kill(n, 0)",
            "+     except PermissionError:",
            "+         return True",
            "+     except OSError:",
            "+         return False",
            "+     if sys.platform.startswith(\"linux\") and os.path.exists(\"/proc/self/stat\"):",
            "+         try:",
            "+             with open(\"/proc/%d/stat\" % n, encoding=\"utf-8\", errors=\"replace\") as f:",
            "+                 stat_txt = f.read()",
            "+             rp = stat_txt.rfind(\")\")",
            "+             if rp >= 0:",
            "+                 fields = stat_txt[rp + 1:].split()",
            "+                 if fields and fields[0] in (\"Z\", \"X\", \"x\"):",
            "+                     return False",
            "+         except FileNotFoundError:",
            "+             return False",
            "+         except OSError:",
            "+             pass",
            "+     return True",
            "+ ",
            "+ ",
            "+ class _OverlayFileLock(object):",
            "+     \"\"\"Self-contained binary file lock for overlay-windows.json (never unlinks lockfile).\"\"\"",
            "+ ",
            "+     def __init__(self, path, timeout=2.0):",
            "+         self.path, self.timeout = path, float(timeout)",
            "+         self.f = None",
            "+         self.locked = False",
            "+ ",
            "+     def __enter__(self):",
            "+         try:",
            "+             os.makedirs(os.path.dirname(self.path), exist_ok=True)",
            "+             self.f = open(self.path, \"a+b\")",
            "+             self.f.seek(0, os.SEEK_END)",
            "+             if self.f.tell() == 0:",
            "+                 self.f.write(b\"0\")",
            "+                 self.f.flush()",
            "+         except OSError:",
            "+             self.f = None",
            "+             return self",
            "+         deadline = time.time() + self.timeout",
            "+         while True:",
            "+             try:",
            "+                 if os.name == \"nt\":",
            "+                     import msvcrt",
            "+                     self.f.seek(0)",
            "+                     msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)",
            "+                 else:",
            "+                     import fcntl",
            "+                     fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)",
            "+                 self.locked = True",
            "+                 return self",
            "+             except OSError:",
            "+                 if time.time() >= deadline:",
            "+                     return self",
            "+                 time.sleep(0.02)",
            "+ ",
            "+     def __exit__(self, *_a):",
            "+         if self.f is not None:",
            "+             if self.locked:",
            "+                 try:",
            "+                     if os.name == \"nt\":",
            "+                         import msvcrt",
            "+                         self.f.seek(0)",
            "+                         msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)",
            "+                     else:",
            "+                         import fcntl",
            "+                         fcntl.flock(self.f.fileno(), fcntl.LOCK_UN)",
            "+                 except OSError:",
            "+                     pass",
            "+                 self.locked = False",
            "+             try:",
            "+                 self.f.close()",
            "+             except OSError:",
            "+                 pass",
            "+             self.f = None",
            "+ ",
            "+ ",
            "+ def _overlay_windows_path():",
            "+     return os.path.join(os.path.dirname(_shared_settings_path()), \"overlay-windows.json\")",
            "+ ",
            "+ ",
            "+ def _overlay_registry_update(fn):",
            "+     \"\"\"Under file lock, load & prune live standalone windows, invoke fn(windows), and atomically replace.\"\"\"",
            "+     path = _overlay_windows_path()",
            "+     try:",
            "+         with _OverlayFileLock(path + \".lock\"):",
            "+             doc = {}",
            "+             try:",
            "+                 with open(path, encoding=\"utf-8\") as f:",
            "+                     raw = json.load(f)",
            "+                 if isinstance(raw, dict) and isinstance(raw.get(\"windows\"), dict):",
            "+                     doc = raw[\"windows\"]",
            "+             except (OSError, ValueError, TypeError):",
            "+                 doc = {}",
            "+             me = os.getpid()",
            "+             live = {}",
            "+             for iid, rec in doc.items():",
            "+                 if not isinstance(rec, dict):",
            "+                     continue",
            "+                 pid = rec.get(\"pid\")",
            "+                 if pid == me:",
            "+                     if iid not in _LIVE_OVERLAY_IDS:",
            "+                         continue",
            "+                 elif not _overlay_pid_alive(pid):",
            "+                     continue",
            "+                 try:",
            "+                     live[str(iid)] = {",
            "+                         \"pid\": int(pid), \"local\": str(rec.get(\"local\") or \"\"),",
            "+                         \"x\": int(rec[\"x\"]), \"y\": int(rec[\"y\"]),",
            "+                         \"w\": int(rec.get(\"w\") or 0), \"h\": int(rec.get(\"h\") or 0),",
            "+                     }",
            "+                 except (KeyError, TypeError, ValueError):",
            "+                     continue",
            "+             result = fn(live)",
            "+             os.makedirs(os.path.dirname(path), exist_ok=True)",
            "+             tmp = \"%s.tmp.%d.%s\" % (path, me, uuid.uuid4().hex[:6])",
            "+             with open(tmp, \"w\", encoding=\"utf-8\") as f:",
            "+                 json.dump({\"windows\": live}, f, indent=1)",
            "+             os.replace(tmp, path)",
            "+             return result",
            "+     except (OSError, ValueError, TypeError):",
            "+         return None",
            "  SAME_WHY = u\"\\u25b2\"          # 10.46: in place of a why that is the same as the one of the row above it",
            "  YOU = \"you\"                 # 7.6: who the human's own words are by, as a row of a group that goes on"
        ],
        [
            "  def clock(seconds):",
            "      \"\"\"A length of time as a clock: 0:07, 12:05, 1:02:30.\"\"\"",
            "+     if not isinstance(seconds, (int, float)) or not math.isfinite(seconds):",
            "+         return \"0:00\"",
            "      seconds = max(0, int(seconds))",
            "      if seconds < 3600:"
        ],
        [
            "  ",
            "  def ago(seconds):",
            "+     if not isinstance(seconds, (int, float)) or not math.isfinite(seconds):",
            "+         return \"\"",
            "      seconds = max(0, int(seconds))",
            "      if seconds < 5:"
        ],
        [
            "              return",
            "          kind = str(e.get(\"kind\") or \"\")",
            "-         try:",
            "-             ts = float(e.get(\"ts\") or 0) or time.time()",
            "-         except (TypeError, ValueError):",
            "-             ts = time.time()",
            "+         ts = _safe_ts(e.get(\"ts\"))",
            "          who = str(e.get(\"who\") or DIRECTOR)",
            "          if who in (\"main\", \"unknown\", \"\"):"
        ],
        [
            "          clears the context starts a new session; Claude Code's docs do not say which lines come then). Until 7.98",
            "          the plan stayed behind with the old session. The PLAN box, the step words and the planned report go over.\"\"\"",
            "-         try:",
            "-             ts = float(e.get(\"ts\") or 0) or time.time()",
            "-         except (TypeError, ValueError):",
            "-             ts = time.time()",
            "+         ts = _safe_ts(e.get(\"ts\"))",
            "          donors = [f for f in self.feeds.values() if f is not feed]",
            "          if not donors:"
        ],
        [
            "          if saved and not self.on_screen(saved[2], saved[3], saved[0]):",
            "              saved = None        # where it was is not on any screen now (a monitor that is gone): start over",
            "+         self._win_id = None",
            "+         self._local_seen = bool(self.local and os.path.isdir(self.local))",
            "+         self._local_missing = 0",
            "+         self._last_anim = 0.0",
            "+         self._wait_settled = False",
            "+         self._resting_draw = False",
            "+         self._past_draw = False",
            "          if saved:",
            "              w, h, x, y = saved"
        ],
        [
            "                  w, h = fit_size(w, h, box[2] - box[0], box[3] - box[1])",
            "              x, y = (40, 40) if frozen else (0, 0) if self.embedded else self.corner(w, h)",
            "-         self.geo = [x, y, max(self.MIN_W, w), self._bar_h(h) if self.view == \"bar\" else max(self.MIN_H, h)]",
            "+         gw, gh = max(self.MIN_W, w), (self._bar_h(h) if self.view == \"bar\" else max(self.MIN_H, h))",
            "+         if not self.embedded and not demo and frozen is None:",
            "+             if not saved:",
            "+                 x, y = self._offset_standalone(x, y, gw, gh, box or self.screen_box(x, y, gw, gh))",
            "+             else:",
            "+                 self._register_window(x, y, gw, gh)",
            "+         self.geo = [x, y, gw, gh]",
            "          self.c = tk.Canvas(host.frame if self.embedded else root, bg=BG, highlightthickness=0, bd=0)",
            "          self.c.pack(fill=\"both\", expand=True)"
        ],
        [
            "              root.bind(\"<Map>\", self._mapped, add=\"+\")",
            "              root.bind(\"<Unmap>\", self._unmapped, add=\"+\")      # 8.2: minimized by a click on its taskbar button",
            "+             root.bind(\"<Destroy>\", lambda e: self._unregister_window() if getattr(e, \"widget\", None) is self.root",
            "+                       else None, add=\"+\")",
            "              root.protocol(\"WM_DELETE_WINDOW\", self.close)",
            "          except tk.TclError:"
        ],
        [
            "              return (0, 0, r.winfo_screenwidth(), r.winfo_screenheight())",
            "  ",
            "+     def _ensure_win_id(self):",
            "+         if not getattr(self, \"_win_id\", None):",
            "+             self._win_id = \"%d-%s\" % (os.getpid(), uuid.uuid4().hex[:10])",
            "+         _LIVE_OVERLAY_IDS.add(self._win_id)",
            "+         return self._win_id",
            "+ ",
            "+     def _offset_standalone(self, x, y, w, h, box):",
            "+         \"\"\"Cascade a new standalone overlay up-left when another live project overlay already occupies (x, y).\"\"\"",
            "+         iid = self._ensure_win_id()",
            "+         d = getattr(self, \"dpi\", 1.0) or 1.0",
            "+         step = max(20, int(round(36 * d)))",
            "+         tol = max(12, step // 2)",
            "+         norm_local = os.path.normcase(os.path.abspath(self.local)) if self.local else \"\"",
            "+ ",
            "+         def pick(live):",
            "+             cx, cy = int(x), int(y)",
            "+             others = [rec for k, rec in live.items() if k != iid]",
            "+             for _ in range(12):",
            "+                 if not any(abs(o[\"x\"] - cx) < tol and abs(o[\"y\"] - cy) < tol for o in others):",
            "+                     break",
            "+                 nx, ny = fit_place(cx - step, cy - step, w, h, box)",
            "+                 if (nx, ny) == (cx, cy):",
            "+                     break",
            "+                 cx, cy = nx, ny",
            "+             live[iid] = {\"pid\": os.getpid(), \"local\": norm_local, \"x\": cx, \"y\": cy, \"w\": int(w), \"h\": int(h)}",
            "+             return cx, cy",
            "+ ",
            "+         res = _overlay_registry_update(pick)",
            "+         return res if res is not None else (int(x), int(y))",
            "+ ",
            "+     def _register_window(self, x, y, w, h):",
            "+         iid = self._ensure_win_id()",
            "+         norm_local = os.path.normcase(os.path.abspath(self.local)) if self.local else \"\"",
            "+ ",
            "+         def put(live):",
            "+             live[iid] = {\"pid\": os.getpid(), \"local\": norm_local, \"x\": int(x), \"y\": int(y), \"w\": int(w), \"h\": int(h)}",
            "+ ",
            "+         _overlay_registry_update(put)",
            "+ ",
            "+     def _update_window_pos(self):",
            "+         if getattr(self, \"embedded\", False) or getattr(self, \"demo\", False) or getattr(self, \"frozen\", None) is not None:",
            "+             return",
            "+         if not getattr(self, \"_win_id\", None):",
            "+             return",
            "+         x, y, w, h = self.geo",
            "+         self._register_window(x, y, w, h)",
            "+ ",
            "+     def _unregister_window(self):",
            "+         iid = getattr(self, \"_win_id\", None)",
            "+         if not iid:",
            "+             return",
            "+         self._win_id = None",
            "+         _LIVE_OVERLAY_IDS.discard(iid)",
            "+         _overlay_registry_update(lambda live: live.pop(iid, None))",
            "+ ",
            "      def to_corner(self):",
            "          \"\"\"Back to the first place (the menu, and `uak overlay --reset` for a window nobody can see).\"\"\""
        ],
        [
            "          self.place()",
            "          self._save_state()",
            "+         self._update_window_pos()",
            "  ",
            "      def shown(self, section):"
        ],
        [
            "              self._sync_zoom()",
            "              self._save_state()",
            "+             self._update_window_pos()",
            "  ",
            "      def toggle_view(self):"
        ],
        [
            "              self.host.close_tab(self)       # 9.0: the tab closes, the app stays",
            "              return",
            "+         self._unregister_window()",
            "          if getattr(self, \"button\", None) is not None:   # 8.1: the taskbar button's badge, bar and style",
            "              self.button.destroy()"
        ],
        [
            "              self.through.close()",
            "          self.root.destroy()",
            "+ ",
            "+     def _wait_state(self, now, lv=None, others=None):",
            "+         \"\"\"(wait_pulse, wait_settled) for waiting/blocked overlays with no non-waiting work.",
            "+         First WAIT_SETTLE_AFTER (30s): wait_pulse=True (throttled pulse). After 30s: wait_settled=True (static).\"\"\"",
            "+         v = self.feed.view(now) if lv is None else lv",
            "+         kind = v[\"kind\"]",
            "+         others_w = self.others_waiting(now) if others is None else others",
            "+         if kind not in (\"wait\", \"blocked\", \"idle\", \"done\", \"quiet\"):",
            "+             return False, False",
            "+         if kind in (\"wait\", \"blocked\"):",
            "+             head_key = v.get(\"key\") or v.get(\"who\")",
            "+             if hasattr(self.feed, \"others_at_work\"):",
            "+                 for _ok, oline in self.feed.others_at_work(head_key):",
            "+                     if oline.get(\"kind\") not in (\"wait\", \"blocked\"):",
            "+                         return False, False",
            "+             since = float(v.get(\"since\") or 0.0)",
            "+             age = (now - since) if since > 0 else 0.0",
            "+             if age >= WAIT_SETTLE_AFTER:",
            "+                 if any(now - float(f.view(now).get(\"since\") or 0.0) < WAIT_SETTLE_AFTER for f in others_w):",
            "+                     return True, False",
            "+                 return False, True",
            "+             return True, False",
            "+         if others_w:",
            "+             if any(now - float(f.view(now).get(\"since\") or 0.0) < WAIT_SETTLE_AFTER for f in others_w):",
            "+                 return True, False",
            "+             return False, True",
            "+         return False, False",
            "  ",
            "      def ask_status(self, busy):"
        ],
        [
            "          if getattr(self, \"tab_closed\", False):",
            "              return                  # 9.0: a tab of the app that was closed: no more rounds",
            "-         fading, busy, away, moving = False, False, False, False",
            "+         fading, busy, away, moving, wait_pulse = False, False, False, False, False",
            "          try:",
            "+             if not getattr(self, \"embedded\", False) and not getattr(self, \"demo\", None) and \\",
            "+                     getattr(self, \"frozen\", None) is None and getattr(self, \"local\", None):",
            "+                 if os.path.isdir(self.local):",
            "+                     self._local_seen = True",
            "+                     self._local_missing = 0",
            "+                 elif getattr(self, \"_local_seen\", False):",
            "+                     self._local_missing = getattr(self, \"_local_missing\", 0) + 1",
            "+                     if self._local_missing >= 3:",
            "+                         self.close()",
            "+                         return",
            "              self._feed()",
            "              self._replay_tick()"
        ],
        [
            "                  away = self.minimized",
            "              now = self.now()",
            "-             asks_else = bool(self.others_waiting(now))      # 7.1: another session waits for the human's yes",
            "+             others_w = self.others_waiting(now)",
            "+             asks_else = bool(others_w)      # 7.1: another session waits for the human's yes",
            "              if away:",
            "                  # 7.1: in the taskbar or dock there is nothing to draw: the news is read, the taskbar's name kept"
        ],
        [
            "              else:",
            "                  fading = self.hover()",
            "-                 busy = self.feed.view(now)[\"kind\"] not in (\"idle\", \"quiet\")",
            "+                 lv = self.feed.view(now)",
            "+                 wait_pulse, wait_settled = self._wait_state(now, lv=lv, others=others_w)",
            "+                 busy = lv[\"kind\"] not in (\"idle\", \"done\", \"quiet\") and not wait_settled",
            "                  # 6.9: an idle window draws once a second (its timers), not four times: drawing is most of what it",
            "                  # costs, and that grew with a long history. A click, the wheel and news still draw at once (redraw).",
            "                  blinking = bool(self.list_new and time.time() - self.list_new < 12) or bool(self.clearing) or \\",
            "-                     self.archive.reading or self.page or asks_else",
            "+                     self.archive.reading or self.page or (asks_else and not wait_settled)",
            "                  # 7.2: while an agent works the whole window is drawn twice a second (its timers and rows) and",
            "                  # only the parts that move in between (animate), smoothly; the idle window as before"
        ],
        [
            "                                                                   else 10.0))",
            "                  changed = (self.geo[2], self.geo[3]) != getattr(self, \"_drawn_size\", None) or \\",
            "-                     self.status != getattr(self, \"_drawn_status\", None)",
            "+                     self.status != getattr(self, \"_drawn_status\", None) or \\",
            "+                     wait_settled != getattr(self, \"_wait_settled\", False)",
            "                  if time.time() - self.drawn >= every or changed or self._news_since_draw():",
            "                      self.draw()",
            "                      self.drawn = time.time()",
            "+                     self._last_anim = self.drawn",
            "                  elif getattr(self, \"anims\", None) and self.frozen is None:",
            "-                     self.animate()",
            "+                     if not wait_pulse or time.time() - getattr(self, \"_last_anim\", 0.0) >= 0.35:",
            "+                         self.animate()",
            "+                         self._last_anim = time.time()",
            "                  moving = bool(getattr(self, \"anims\", None)) and self.frozen is None",
            "                  self._tip_update()"
        ],
        [
            "              # 7.98: up to 20 steps a second; 8.1: and while scrubbing",
            "              playing = bool(getattr(self, \"rp\", None) and (self.rp.get(\"playing\") or self.rp.get(\"scrub\")))",
            "-             self.root.after(250 if away else (33 if (fading or playing) else (int(1000 / FPS_MOVING) if moving else",
            "-                                                                    (66 if busy else (90 if self.fade else 250)))),",
            "-                             self.tick)",
            "+             delay = (250 if away else",
            "+                      (33 if (fading or playing) else",
            "+                       ((90 if self.fade else 350) if (wait_pulse and moving) else",
            "+                        (int(1000 / FPS_MOVING) if moving else",
            "+                         (66 if busy else (90 if self.fade else 250))))))",
            "+             self.root.after(delay, self.tick)",
            "          except self.tk.TclError:",
            "              pass"
        ],
        [
            "          for b in blocks:",
            "              text.insert(\"end\", b.get(\"label\") or role_label(b[\"who\"]), (\"who\",))",
            "-             text.insert(\"end\", \"   \" + time.strftime(\"%H:%M:%S\", time.localtime(b[\"ts\"])) + \"\\n\", (\"when\",))",
            "+             try:",
            "+                 bts = _safe_ts(b.get(\"ts\"), 0.0)",
            "+                 bt = time.strftime(\"%H:%M:%S\", time.localtime(bts)) if bts > 0 else \"--:--:--\"",
            "+             except (OSError, OverflowError, ValueError, TypeError):",
            "+                 bt = \"--:--:--\"",
            "+             text.insert(\"end\", \"   \" + bt + \"\\n\", (\"when\",))",
            "              text.insert(\"end\", \"What: %s\\n\" % b[\"what\"], (\"what\",))",
            "              why = \" \".join(str(b[\"why\"]).split())"
        ],
        [
            "              text.insert(\"end\", \"\\n\", (\"rule\",))",
            "  ",
            "-         when = time.localtime(doc[\"ts\"]) if doc[\"ts\"] else None",
            "+         try:",
            "+             dts = _safe_ts(doc.get(\"ts\"), 0.0)",
            "+             when = time.localtime(dts) if dts > 0 else None",
            "+         except (OSError, OverflowError, ValueError, TypeError):",
            "+             when = None",
            "          if when:",
            "              day = \"today\" if time.strftime(\"%Y%m%d\", when) == time.strftime(\"%Y%m%d\") else \\"
        ],
        [
            "          self.zones, self.tips, self.targets = [], [], {}",
            "          self.helps = []",
            "+         others_w = self.others_waiting(now)",
            "+         _wp, wait_settled = self._wait_state(now, lv=lv, others=others_w)",
            "+         self._wait_settled = wait_settled",
            "+         self._past_draw = past",
            "+         self._resting_draw = lv[\"kind\"] in (\"idle\", \"done\", \"quiet\") or wait_settled or past",
            "          # the frame: a hairline; while an agent waits for the human (or a rule stopped it) it glows in that colour",
            "          acol = col",
            "-         if not alert and self.others_waiting(now):",
            "+         if not alert and others_w:",
            "              # 7.1: another session waits for the human's yes: the amber frame, whatever the session in front does",
            "              alert, acol = True, KIND_COLORS[\"wait\"]"
        ],
        [
            "              _rect(cv, 0, 0, W - 1, H - 1, outline=LINE, width=1)",
            "              if alert:",
            "-                 self.moving(cv, lambda c, tt: c.create_rectangle(0, 0, W - 1, H - 1, width=2,",
            "-                                                                  outline=mix(LINE, acol, 0.35 + 0.65 * wave(tt, 4))))",
            "+                 if wait_settled:",
            "+                     _rect(cv, 0, 0, W - 1, H - 1, outline=acol, width=2)",
            "+                 else:",
            "+                     self.moving(cv, lambda c, tt: c.create_rectangle(0, 0, W - 1, H - 1, width=2,",
            "+                                                                      outline=mix(LINE, acol, 0.35 + 0.65 * wave(tt, 4))))",
            "          if self.view == \"bar\":",
            "              # 7.8: the bar view: the top bar alone, with who is at work, what and why"
        ],
        [
            "              _rect(c, 1, 1, W - 2, hh - 1, fill=PANEL, outline=\"\")",
            "          _line(c, 1, hh - 1, W - 1, hh - 1, fill=LINE)",
            "-         busy = lv[\"kind\"] not in (\"idle\", \"done\", \"quiet\")",
            "+         busy = lv[\"kind\"] not in (\"idle\", \"done\", \"quiet\") and not wait_settled",
            "          tab = self.embedded",
            "          # 9.1, the owner: \"make the top bar collapse to be a part of the tabs bar\": in a tab of the app its left part"
        ],
        [
            "              _rect(c, 1, 1, W - 2, hh - 1, fill=PANEL, outline=\"\")",
            "          kind = v[\"kind\"]",
            "-         busy = kind not in (\"idle\", \"done\", \"quiet\")",
            "+         busy = kind not in (\"idle\", \"done\", \"quiet\") and not getattr(self, \"_wait_settled\", False)",
            "          ox, r = 13 * s, 4 * s",
            "          if busy:"
        ],
        [
            "              isz = max(34 * s, H - top - 6 * s)",
            "          ix0 = 12 * s",
            "-         moves = kind not in (\"idle\", \"done\", \"quiet\") and not past",
            "+         moves = kind not in (\"idle\", \"done\", \"quiet\") and not past and not getattr(self, \"_wait_settled\", False)",
            "          if not self._art_tile(c, kind, ix0, top, isz, t, moves):    # 7.3: the pre-rendered animation",
            "              self._icon_72(c, kind, ix0, top, isz, t, moves, col, s)         # where it cannot be shown: 7.2's"
        ],
        [
            "              row(yy, owho, line.get(\"kind\", \"think\"), line[\"what\"], line.get(\"why\"),",
            "                  ago(now - line[\"ts\"]) if self.shown(\"timers\") else \"\", (\"at work\", okey, line[\"what\"]),",
            "-                 pulse=True, rkey=okey)",
            "+                 pulse=not getattr(self, \"_wait_settled\", False), rkey=okey)",
            "              yy += row_h",
            "              rem -= 1"
        ],
        [
            "                   outline=\"\")",
            "              dx = px + 9 * s",
            "-             if col == red:",
            "+             if col == red and not getattr(self, \"_resting_draw\", False):",
            "                  self.moving(c, lambda cc, tt, dx=dx, col=col: _oval(cc,",
            "                      dx - 3 * s, cy - 3 * s, dx + 3 * s, cy + 3 * s, fill=mix(col, BG, 0.75 * (1 - wave(tt, 6))),"
        ],
        [
            "                  rrect(c, bx, cy - b / 2, bx + b, cy + b / 2, 3 * s, fill=mix(TEXT, CARD, 0.88), outline=TEXT,",
            "                        width=max(1, s))",
            "-                 self.moving(c, lambda cc, tt, bx=bx, cy=cy, b=b: _oval(cc,",
            "-                     bx + b / 2 - b * (0.18 + 0.1 * wave(tt, 5)), cy - b * (0.18 + 0.1 * wave(tt, 5)),",
            "-                     bx + b / 2 + b * (0.18 + 0.1 * wave(tt, 5)), cy + b * (0.18 + 0.1 * wave(tt, 5)),",
            "-                     fill=TEXT, outline=\"\"))",
            "+                 if getattr(self, \"_resting_draw\", False):",
            "+                     _oval(c, bx + b / 2 - b * 0.22, cy - b * 0.22, bx + b / 2 + b * 0.22, cy + b * 0.22,",
            "+                           fill=TEXT, outline=\"\")",
            "+                 else:",
            "+                     self.moving(c, lambda cc, tt, bx=bx, cy=cy, b=b: _oval(cc,",
            "+                         bx + b / 2 - b * (0.18 + 0.1 * wave(tt, 5)), cy - b * (0.18 + 0.1 * wave(tt, 5)),",
            "+                         bx + b / 2 + b * (0.18 + 0.1 * wave(tt, 5)), cy + b * (0.18 + 0.1 * wave(tt, 5)),",
            "+                         fill=TEXT, outline=\"\"))",
            "                  col = TEXT",
            "              else:"
        ],
        [
            "                      q ** 3 * p0[1] + 3 * q * q * u * p1[1] + 3 * q * u * u * p2[1] + u ** 3 * p3[1])",
            "  ",
            "+         still = resting or getattr(self, \"_wait_settled\", False) or getattr(self, \"_past_draw\", False)",
            "+ ",
            "          def draw_link(px, py, rad, col, on):",
            "              pts = curve(px, py, rad)",
            "              _line(c, *_flat(samples(pts)), fill=mix(col, CARD, 0.25) if on else LINE,",
            "                    width=max(1, (1.8 if on else 1) * s), capstyle=\"round\", joinstyle=\"round\")",
            "-             if on:",
            "+             if on and not still:",
            "                  def comet(cc, tt, pts=pts, col=col):",
            "                      u = (tt * 0.75) % 1.0"
        ],
        [
            "              draw_link(epx, epy, eph_er, self.role_color(ek), ek in active)",
            "          # the Director",
            "-         if director_on:",
            "+         if director_on and not still:",
            "              self.moving(c, lambda cc, tt: _oval(cc,",
            "                  dx - r - (2 + 2.5 * wave(tt, 4)) * s, dy - r - (2 + 2.5 * wave(tt, 4)) * s,"
        ],
        [
            "              col = self.role_color(ek)",
            "              on = ek in active",
            "-             if on:",
            "+             if on and not still:",
            "                  self.moving(c, lambda cc, tt, px=epx, py=epy, col=col, er=eph_er: _oval(cc,",
            "                      px - er - (2.4 + 2.2 * wave(tt, 4)) * s, py - er - (2.4 + 2.2 * wave(tt, 4)) * s,"
        ],
        [
            "              col = self.role_color(who)",
            "              on, did = who in active, who in df.worked",
            "-             if on:",
            "+             if on and not still:",
            "                  self.moving(c, lambda cc, tt, px=px, py=py, col=col: _oval(cc,",
            "                      px - rr - (2 + 2.5 * wave(tt, 4)) * s, py - rr - (2 + 2.5 * wave(tt, 4)) * s,"
        ],
        [
            "                          rrect(c, px, yy, px + sq, yy + sq, 2.2 * s, fill=mix(col, CARD, 0.85), outline=col,",
            "                                width=max(1, s))",
            "-                     if now - f[\"ts\"] < 2.5:",
            "+                     if now - f[\"ts\"] < 2.5 and not getattr(self, \"_resting_draw\", False):",
            "                          # a file that was just touched flashes",
            "                          self.moving(c, lambda cc, tt, px=px, yy=yy: rrect("
        ]
    ],
    "AgentKit/tools/uak_main.py": [
        [
            "  import hashlib",
            "  import json",
            "+ import math",
            "  import os",
            "  import re"
        ],
        [
            "  ",
            "  def run_foreground(cmd, cwd=None, env=None):",
            "-     \"\"\"Run with inherited stdio; returns the child's exit status (0 in dry-run).\"\"\"",
            "+     \"\"\"Run with inherited stdio (or stdout routed to stderr in --json mode); returns the child's exit status (0 in dry-run).\"\"\"",
            "      announce(cmd)",
            "      if OUT.dry_run:",
            "          return 0",
            "+     if not OUT.json_mode:",
            "+         try:",
            "+             proc = _popen(cmd, cwd=cwd, env=env)",
            "+         except OSError as e:",
            "+             raise UakError(\"could not start %s: %s\" % (cmd[0], e), EXIT_ENV)",
            "+         try:",
            "+             return proc.wait()",
            "+         except KeyboardInterrupt:",
            "+             try:",
            "+                 proc.wait(timeout=10)",
            "+             except Exception:",
            "+                 kill_tree(proc)",
            "+             raise",
            "+     import codecs",
            "+     import io",
            "+     err = sys.stderr",
            "+     use_pipe = False",
            "+     stdout_target = subprocess.DEVNULL",
            "+     if err is not None:",
            "+         try:",
            "+             err.fileno()",
            "+             stdout_target = err",
            "+         except (io.UnsupportedOperation, AttributeError, ValueError, OSError):",
            "+             if hasattr(err, \"write\"):",
            "+                 stdout_target = subprocess.PIPE",
            "+                 use_pipe = True",
            "      try:",
            "-         proc = _popen(cmd, cwd=cwd, env=env)",
            "+         proc = _popen(cmd, cwd=cwd, env=env, stdout=stdout_target,",
            "+                       stderr=subprocess.STDOUT if use_pipe else stdout_target)",
            "      except OSError as e:",
            "          raise UakError(\"could not start %s: %s\" % (cmd[0], e), EXIT_ENV)",
            "      try:",
            "+         if use_pipe:",
            "+             dec = codecs.getincrementaldecoder(\"utf-8\")(\"replace\")",
            "+             while True:",
            "+                 chunk = proc.stdout.read(4096)",
            "+                 if not chunk:",
            "+                     break",
            "+                 text = dec.decode(chunk)",
            "+                 if text:",
            "+                     try:",
            "+                         err.write(text)",
            "+                     except (OSError, IOError, ValueError):",
            "+                         pass",
            "+             tail = dec.decode(b\"\", final=True)",
            "+             if tail:",
            "+                 try:",
            "+                     err.write(tail)",
            "+                 except (OSError, IOError, ValueError):",
            "+                     pass",
            "          return proc.wait()",
            "      except KeyboardInterrupt:",
            "-         try:",
            "-             proc.wait(timeout=10)",
            "-         except Exception:",
            "-             kill_tree(proc)",
            "+         kill_tree(proc)",
            "          raise",
            "+     finally:",
            "+         if use_pipe and proc.stdout is not None:",
            "+             try:",
            "+                 proc.stdout.close()",
            "+             except OSError:",
            "+                 pass",
            "  ",
            "  "
        ],
        [
            "  ",
            "  def pid_alive(pid):",
            "-     if not pid:",
            "+     if isinstance(pid, bool) or pid is None:",
            "+         return False",
            "+     try:",
            "+         n = int(pid)",
            "+     except (TypeError, ValueError):",
            "+         return False",
            "+     if n <= 0:",
            "          return False",
            "      if IS_WINDOWS:",
            "-         rc, out = capture([\"tasklist\", \"/FI\", \"PID eq %d\" % int(pid), \"/FO\", \"CSV\", \"/NH\"])",
            "-         return rc == 0 and ('\"%d\"' % int(pid)) in out",
            "+         try:",
            "+             import ctypes",
            "+             k32 = ctypes.WinDLL(\"kernel32\", use_last_error=True)",
            "+             k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]",
            "+             k32.OpenProcess.restype = ctypes.c_void_p",
            "+             k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]",
            "+             k32.GetExitCodeProcess.restype = ctypes.c_int",
            "+             k32.CloseHandle.argtypes = [ctypes.c_void_p]",
            "+             k32.CloseHandle.restype = ctypes.c_int",
            "+             h = k32.OpenProcess(0x1000, 0, n)       # PROCESS_QUERY_LIMITED_INFORMATION",
            "+             if not h:",
            "+                 return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED => alive",
            "+             try:",
            "+                 code = ctypes.c_uint32(0)",
            "+                 if not k32.GetExitCodeProcess(h, ctypes.byref(code)):",
            "+                     return True",
            "+                 return code.value == 259            # STILL_ACTIVE",
            "+             finally:",
            "+                 k32.CloseHandle(h)",
            "+         except Exception:",
            "+             return False",
            "      try:",
            "-         os.kill(int(pid), 0)",
            "-         return True",
            "+         os.kill(n, 0)",
            "      except OSError as e:",
            "          return e.errno == errno.EPERM",
            "+     if sys.platform.startswith(\"linux\"):",
            "+         try:",
            "+             with open(\"/proc/%d/stat\" % n, \"r\", encoding=\"utf-8\", errors=\"replace\") as f:",
            "+                 stat_txt = f.read()",
            "+             rp = stat_txt.rfind(\")\")",
            "+             if rp >= 0:",
            "+                 rest = stat_txt[rp + 1:].lstrip()",
            "+                 if rest and rest[0] in (\"Z\", \"X\"):",
            "+                     return False",
            "+         except FileNotFoundError:",
            "+             if os.path.exists(\"/proc/self/stat\"):",
            "+                 return False",
            "+         except OSError:",
            "+             return True",
            "+     elif sys.platform == \"darwin\":",
            "+         try:",
            "+             p = subprocess.run([\"ps\", \"-o\", \"stat=\", \"-p\", str(n)], stdout=subprocess.PIPE,",
            "+                                stderr=subprocess.DEVNULL, timeout=3)",
            "+             st = (p.stdout or b\"\").decode(\"utf-8\", \"replace\").strip()",
            "+             if st and st[0] == \"Z\":",
            "+                 return False",
            "+         except (OSError, subprocess.SubprocessError):",
            "+             return True",
            "+     return True",
            "+ ",
            "+ ",
            "+ class _LocalLock(object):",
            "+     \"\"\"Cross-platform binary advisory file lock under AgentKit/.local/ (never unlinks the lockfile).\"\"\"",
            "+ ",
            "+     def __init__(self, path, timeout=10.0, best_effort=False):",
            "+         self.path = path",
            "+         self.timeout = float(timeout)",
            "+         self.best_effort = bool(best_effort)",
            "+         self.fp = None",
            "+         self.locked = False",
            "+ ",
            "+     def __enter__(self):",
            "+         try:",
            "+             ensure_dir(os.path.dirname(self.path))",
            "+             self.fp = open(self.path, \"a+b\")",
            "+             self.fp.seek(0, os.SEEK_END)",
            "+             if self.fp.tell() == 0:",
            "+                 self.fp.write(b\"\\0\")",
            "+                 self.fp.flush()",
            "+         except (OSError, IOError):",
            "+             self.fp = None",
            "+             if self.best_effort:",
            "+                 return self",
            "+             raise",
            "+         deadline = time.time() + self.timeout",
            "+         step = 0",
            "+         while True:",
            "+             try:",
            "+                 if IS_WINDOWS:",
            "+                     import msvcrt",
            "+                     self.fp.seek(0)",
            "+                     msvcrt.locking(self.fp.fileno(), msvcrt.LK_NBLCK, 1)",
            "+                 else:",
            "+                     import fcntl",
            "+                     fcntl.flock(self.fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)",
            "+                 self.locked = True",
            "+                 return self",
            "+             except (OSError, IOError):",
            "+                 if time.time() >= deadline:",
            "+                     try:",
            "+                         self.fp.close()",
            "+                     except (OSError, IOError):",
            "+                         pass",
            "+                     self.fp = None",
            "+                     if self.best_effort:",
            "+                         return self",
            "+                     raise UakError(\"timed out waiting for lock %s\" % self.path, EXIT_ENV)",
            "+                 step += 1",
            "+                 time.sleep(0.01 + ((os.getpid() + step) % 4) * 0.004)",
            "+ ",
            "+     def __exit__(self, _et, _ev, _tb):",
            "+         if self.fp is not None:",
            "+             if self.locked:",
            "+                 try:",
            "+                     if IS_WINDOWS:",
            "+                         import msvcrt",
            "+                         self.fp.seek(0)",
            "+                         msvcrt.locking(self.fp.fileno(), msvcrt.LK_UNLCK, 1)",
            "+                     else:",
            "+                         import fcntl",
            "+                         fcntl.flock(self.fp.fileno(), fcntl.LOCK_UN)",
            "+                 except (OSError, IOError):",
            "+                     pass",
            "+                 self.locked = False",
            "+             try:",
            "+                 self.fp.close()",
            "+             except (OSError, IOError):",
            "+                 pass",
            "+             self.fp = None",
            "+ ",
            "+ ",
            "+ LOCAL_TEST_REPORTS_KEEP = 20",
            "+ LOCAL_LOGS_KEEP = 40",
            "+ LOCAL_JOBS_KEEP = 40",
            "+ LOCAL_PRUNE_MIN_AGE = 12 * 3600",
            "+ ",
            "+ ",
            "+ def _dir_max_mtime(path):",
            "+     try:",
            "+         best = os.path.getmtime(path)",
            "+     except OSError:",
            "+         return 0.0",
            "+     try:",
            "+         for name in os.listdir(path):",
            "+             try:",
            "+                 mt = os.path.getmtime(os.path.join(path, name))",
            "+                 if mt > best:",
            "+                     best = mt",
            "+             except OSError:",
            "+                 pass",
            "+     except OSError:",
            "+         pass",
            "+     return best",
            "+ ",
            "+ ",
            "+ def _prune_test_reports(project, keep=LOCAL_TEST_REPORTS_KEEP, min_age=LOCAL_PRUNE_MIN_AGE):",
            "+     if OUT.dry_run:",
            "+         return",
            "+     try:",
            "+         root = os.path.join(project.local_dir, \"test-reports\")",
            "+         if not os.path.isdir(root):",
            "+             return",
            "+         keep_paths = set()",
            "+         last = load_json_or(os.path.join(project.local_dir, \"last-test.json\"), None)",
            "+         if isinstance(last, dict) and last.get(\"report_dir\"):",
            "+             keep_paths.add(os.path.normcase(os.path.realpath(str(last[\"report_dir\"]))))",
            "+         now = time.time()",
            "+         dirs = []",
            "+         for name in os.listdir(root):",
            "+             full = os.path.join(root, name)",
            "+             if os.path.isdir(full):",
            "+                 dirs.append((_dir_max_mtime(full), full))",
            "+         dirs.sort(key=lambda kv: (kv[0], kv[1]))",
            "+         if len(dirs) <= keep:",
            "+             return",
            "+         for mt, full in dirs[:-keep]:",
            "+             if os.path.normcase(os.path.realpath(full)) in keep_paths:",
            "+                 continue",
            "+             if now - mt < min_age:",
            "+                 continue",
            "+             shutil.rmtree(full, ignore_errors=True)",
            "+     except (OSError, IOError):",
            "+         pass",
            "+ ",
            "+ ",
            "+ def _prune_local_logs(project, keep=LOCAL_LOGS_KEEP, min_age=LOCAL_PRUNE_MIN_AGE):",
            "+     if OUT.dry_run:",
            "+         return",
            "+     try:",
            "+         root = os.path.join(project.local_dir, \"logs\")",
            "+         if not os.path.isdir(root):",
            "+             return",
            "+         now = time.time()",
            "+         files = []",
            "+         for name in os.listdir(root):",
            "+             full = os.path.join(root, name)",
            "+             if os.path.isfile(full):",
            "+                 try:",
            "+                     files.append((os.path.getmtime(full), full))",
            "+                 except OSError:",
            "+                     pass",
            "+         files.sort(key=lambda kv: (kv[0], kv[1]))",
            "+         if len(files) <= keep:",
            "+             return",
            "+         for mt, full in files[:-keep]:",
            "+             if now - mt < min_age:",
            "+                 continue",
            "+             try:",
            "+                 os.remove(full)",
            "+             except OSError:",
            "+                 pass",
            "+     except (OSError, IOError):",
            "+         pass",
            "+ ",
            "+ ",
            "+ def _prune_local_tmp(project, min_age=LOCAL_PRUNE_MIN_AGE):",
            "+     if OUT.dry_run:",
            "+         return",
            "+     try:",
            "+         root = os.path.join(project.local_dir, \"tmp\")",
            "+         if not os.path.isdir(root):",
            "+             return",
            "+         now = time.time()",
            "+         for name in os.listdir(root):",
            "+             if not (name.startswith(\"uak_\") and name.endswith(\".py\")):",
            "+                 continue",
            "+             full = os.path.join(root, name)",
            "+             if os.path.isfile(full):",
            "+                 try:",
            "+                     if now - os.path.getmtime(full) >= min_age:",
            "+                         os.remove(full)",
            "+                 except OSError:",
            "+                     pass",
            "+     except (OSError, IOError):",
            "+         pass",
            "+ ",
            "+ ",
            "+ def _prune_local_jobs(project, keep=LOCAL_JOBS_KEEP, min_age=LOCAL_PRUNE_MIN_AGE):",
            "+     if OUT.dry_run:",
            "+         return",
            "+     try:",
            "+         root = os.path.join(project.local_dir, \"jobs\")",
            "+         if not os.path.isdir(root):",
            "+             return",
            "+         now = time.time()",
            "+         candidates = []",
            "+         for path in glob_in(root, \"*.json\"):",
            "+             info = load_json_or(path, None)",
            "+             if not isinstance(info, dict):",
            "+                 continue",
            "+             st = info.get(\"status\")",
            "+             if st in (\"starting\", \"running\", \"orphaned\"):",
            "+                 continue",
            "+             if pid_alive(info.get(\"runner_pid\")) or pid_alive(info.get(\"pid\")):",
            "+                 continue",
            "+             log_p = path[:-5] + \".log\"",
            "+             mt = 0.0",
            "+             for fp in (path, log_p):",
            "+                 try:",
            "+                     if os.path.exists(fp):",
            "+                         mt = max(mt, os.path.getmtime(fp))",
            "+                 except OSError:",
            "+                     pass",
            "+             candidates.append((mt, path, log_p))",
            "+         candidates.sort(key=lambda t: (t[0], t[1]))",
            "+         if len(candidates) <= keep:",
            "+             return",
            "+         for mt, jp, lp in candidates[:-keep]:",
            "+             if now - mt < min_age:",
            "+                 continue",
            "+             for fp in (jp, lp):",
            "+                 try:",
            "+                     if os.path.exists(fp):",
            "+                         os.remove(fp)",
            "+                 except OSError:",
            "+                     pass",
            "+     except (OSError, IOError):",
            "+         pass",
            "+ ",
            "+ ",
            "+ def _prune_local_scratch(project):",
            "+     if OUT.dry_run:",
            "+         return",
            "+     _prune_test_reports(project)",
            "+     _prune_local_logs(project)",
            "+     _prune_local_tmp(project)",
            "+     _prune_local_jobs(project)",
            "  ",
            "  "
        ],
        [
            "      runner = [sys.executable, \"-X\", \"utf8\", entry_script(), \"_job\", status]",
            "      spawn_detached(runner, cwd=cwd, hidden_console=True, quiet=True)",
            "+     _prune_local_jobs(project)",
            "      return jid",
            "  "
        ],
        [
            "          if not isinstance(info, dict) or \"id\" not in info:",
            "              continue",
            "-         info[\"_mtime\"] = os.path.getmtime(path)",
            "-         if info.get(\"status\") in (\"starting\", \"running\"):",
            "-             if not pid_alive(info.get(\"runner_pid\")) and not pid_alive(info.get(\"pid\")):",
            "-                 if time.time() - info[\"_mtime\"] > 30:",
            "-                     info[\"status\"] = \"lost\"",
            "+         try:",
            "+             mtime = os.path.getmtime(path)",
            "+         except OSError:",
            "+             continue",
            "+         info[\"_mtime\"] = mtime",
            "+         st = info.get(\"status\")",
            "+         if st in (\"starting\", \"running\", \"orphaned\"):",
            "+             rpid = info.get(\"runner_pid\")",
            "+             cpid = info.get(\"pid\")",
            "+             runner_up = pid_alive(rpid)",
            "+             child_up = pid_alive(cpid)",
            "+             if not runner_up and child_up:",
            "+                 info[\"status\"] = \"orphaned\"",
            "+             elif not runner_up and not child_up:",
            "+                 need_grace = (st == \"starting\" and not rpid)",
            "+                 if not need_grace or (time.time() - mtime > 30):",
            "+                     # Re-read before marking lost: job_runner writes final status atomically before exiting.",
            "+                     fresh = load_json_or(path, None)",
            "+                     if isinstance(fresh, dict) and fresh.get(\"status\") not in (\"starting\", \"running\", \"orphaned\"):",
            "+                         fresh[\"_mtime\"] = mtime",
            "+                         info = fresh",
            "+                     else:",
            "+                         if isinstance(fresh, dict) and \"id\" in fresh:",
            "+                             fresh[\"_mtime\"] = mtime",
            "+                             info = fresh",
            "+                         info[\"status\"] = \"lost\"",
            "+                         if not info.get(\"finished\"):",
            "+                             info[\"finished\"] = iso_now()",
            "+                         if not OUT.dry_run:",
            "+                             try:",
            "+                                 clean = dict((k, v) for k, v in info.items() if not str(k).startswith(\"_\"))",
            "+                                 write_json_atomic(path, clean)",
            "+                             except (OSError, IOError):",
            "+                                 pass",
            "          jobs.append(info)",
            "      jobs.sort(key=lambda j: j[\"_mtime\"])"
        ],
        [
            "      if rc != 0:",
            "          OUT.error(\"BuildPlugin failed (exit code %s)\" % rc)",
            "+         if getattr(a, \"json\", False):",
            "+             OUT.result({\"ok\": False, \"kind\": \"plugin\", \"plugin\": p.name, \"platform\": plat,",
            "+                         \"package_dir\": package_dir, \"dry_run\": OUT.dry_run, \"exit_code\": EXIT_FAIL,",
            "+                         \"tool_exit_code\": rc})",
            "          return EXIT_FAIL",
            "+     if getattr(a, \"json\", False):",
            "+         OUT.result({\"ok\": True, \"kind\": \"plugin\", \"plugin\": p.name, \"platform\": plat,",
            "+                     \"package_dir\": package_dir, \"dry_run\": OUT.dry_run, \"exit_code\": EXIT_OK})",
            "      return EXIT_OK",
            "  "
        ],
        [
            "                           \"ue_live_coding_compile\" if p.editor_link == \"bridge\"",
            "                           else \"call_tool LiveCodingToolset.LiveCodingToolset.CompileLiveCoding\")",
            "+             if getattr(a, \"json\", False):",
            "+                 OUT.result({\"ok\": True, \"mode\": \"live_coding\", \"editor_link\": p.editor_link,",
            "+                             \"dry_run\": True, \"exit_code\": EXIT_OK})",
            "              return EXIT_OK",
            "          client = McpClient(p.editor_url, timeout=900)"
        ],
        [
            "                      OUT.info(\"Live Coding compile requested; waiting for LogLiveCoding results ...\")",
            "                      ok, text = wait_live_coding_log(client, 900, marker)",
            "-                 if text:",
            "+                 if text and not getattr(a, \"json\", False):",
            "                      OUT.text(text)",
            "                  if ok is None:",
            "                      OUT.warn(\"could not determine the Live Coding result; check `uak logs --errors`\")",
            "+                     if getattr(a, \"json\", False):",
            "+                         OUT.result({\"ok\": False, \"mode\": \"live_coding\", \"output\": text, \"exit_code\": EXIT_FAIL,",
            "+                                     \"error\": \"could not determine the Live Coding result\"})",
            "                      return EXIT_FAIL",
            "                  OUT.info(\"Note: Live Coding cannot apply header/reflection changes (new UPROPERTY/UFUNCTION/\""
        ],
        [
            "                  if not ok:",
            "                      OUT.error(\"Live Coding compile failed (see the Live Coding console or `uak logs --errors`)\")",
            "+                     if getattr(a, \"json\", False):",
            "+                         OUT.result({\"ok\": False, \"mode\": \"live_coding\", \"output\": text, \"exit_code\": EXIT_FAIL})",
            "                      return EXIT_FAIL",
            "                  OUT.info(\"Live Coding compile succeeded.\")",
            "+                 if getattr(a, \"json\", False):",
            "+                     OUT.result({\"ok\": True, \"mode\": \"live_coding\", \"output\": text, \"exit_code\": EXIT_OK})",
            "                  return EXIT_OK",
            "          except McpUnreachable as e:"
        ],
        [
            "      OUT.info(\"Options: press Ctrl+Alt+F11 in the editor for Live Coding; close the editor and re-run \"",
            "               \"`uak build`; or pass --force to build anyway.\")",
            "+     if getattr(a, \"json\", False):",
            "+         OUT.result({\"ok\": False, \"mode\": \"live_coding\", \"exit_code\": EXIT_USAGE,",
            "+                     \"error\": \"refusing a full editor build while the editor is running\"})",
            "      return EXIT_USAGE",
            "  "
        ],
        [
            "          if not plugins or ttype != \"editor\":",
            "              OUT.info(\"Blueprint-only project (no Source/*.Target.cs): nothing to compile.\")",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"skipped\": True, \"reason\": \"Blueprint-only project\", \"exit_code\": EXIT_OK})",
            "              return EXIT_OK",
            "          # the editor target of the engine itself, built for this project: that compiles the project's code plugins"
        ],
        [
            "      cmds = ([base + [\"-Clean\"]] if a.clean else []) + [base]",
            "      if a.background:",
            "-         start_job(p, \"build\", cmds, p.dir)",
            "+         jid = start_job(p, \"build\", cmds, p.dir)",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"background\": True, \"job_id\": jid, \"target\": tname, \"platform\": plat,",
            "+                         \"config\": config, \"dry_run\": OUT.dry_run, \"exit_code\": EXIT_OK})",
            "          return EXIT_OK",
            "      for cmd in cmds:"
        ],
        [
            "          if rc != 0:",
            "              OUT.error(\"build of %s failed (exit code %s)\" % (tname, rc))",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": False, \"target\": tname, \"platform\": plat, \"config\": config,",
            "+                             \"dry_run\": OUT.dry_run, \"exit_code\": EXIT_FAIL, \"tool_exit_code\": rc})",
            "              return EXIT_FAIL",
            "      if not OUT.dry_run:",
            "          OUT.info(\"Build of %s %s %s succeeded.\" % (tname, plat, config))",
            "+     if a.json:",
            "+         OUT.result({\"ok\": True, \"target\": tname, \"platform\": plat, \"config\": config,",
            "+                     \"dry_run\": OUT.dry_run, \"exit_code\": EXIT_OK})",
            "      return EXIT_OK",
            "  "
        ],
        [
            "      cmd.append(\"-rocket\" if e.installed else \"-engine\")",
            "      rc = run_foreground(cmd, cwd=p.dir)",
            "-     return EXIT_OK if rc == 0 else EXIT_FAIL",
            "+     code = EXIT_OK if rc == 0 else EXIT_FAIL",
            "+     if a.json:",
            "+         OUT.result({\"ok\": code == EXIT_OK, \"dry_run\": OUT.dry_run, \"command\": cmd, \"exit_code\": code,",
            "+                     \"tool_exit_code\": rc})",
            "+     return code",
            "  ",
            "  "
        ],
        [
            "                      \"and run `doctor`.\")",
            "          raise UakError(\"UBT GenerateClangDatabase failed (exit code %s)\" % rc, EXIT_FAIL, hint)",
            "+     out = os.path.join(p.dir, \"compile_commands.json\")",
            "      if not OUT.dry_run:",
            "-         out = os.path.join(p.dir, \"compile_commands.json\")",
            "          engine_copy = os.path.join(e.root, \"compile_commands.json\")",
            "          if (not os.path.isfile(out) or os.path.getmtime(out) < started) and os.path.isfile(engine_copy) \\"
        ],
        [
            "              shutil.copyfile(engine_copy, out)  # older UBT ignores -OutputDir",
            "          OUT.info(\"Wrote %s\" % out)",
            "+     if a.json:",
            "+         OUT.result({\"ok\": True, \"dry_run\": OUT.dry_run, \"target\": tname, \"platform\": plat,",
            "+                     \"config\": a.config or \"Development\", \"output\": out, \"exit_code\": EXIT_OK})",
            "      return EXIT_OK",
            "  "
        ],
        [
            "      rc, timed_out = run_logged(cmd, log_path, cwd=p.dir, echo=_test_echo, timeout=timeout)",
            "      if OUT.dry_run:",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"dry_run\": True, \"mode\": \"headless\", \"filter\": filt,",
            "+                         \"report_dir\": report_dir, \"log\": log_path, \"command\": cmd, \"exit_code\": EXIT_OK})",
            "          return EXIT_OK",
            "      result = {\"filter\": filt, \"report_dir\": report_dir, \"log\": log_path, \"editor_exit_code\": rc,"
        ],
        [
            "      result[\"reason\"] = reason",
            "      result[\"result_file\"] = keep_test_result(p, result, \"headless\")",
            "+     _prune_test_reports(p)",
            "      if summary:",
            "          note_result(p, \"test\", passed=summary[\"succeeded\"], failed=summary[\"failed\"], ok=code == EXIT_OK,"
        ],
        [
            "      rc, timed_out = run_logged(cmd, log_path, cwd=p.dir, timeout=timeout, echo=echo)",
            "      if OUT.dry_run:",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"dry_run\": True, \"kind\": kind, \"command\": cmd, \"log\": log_path, \"exit_code\": EXIT_OK})",
            "          return EXIT_OK",
            "      try:"
        ],
        [
            "      rc, timed_out = run_logged(cmd, log_path, cwd=p.dir, timeout=timeout, echo=lambda line: False)",
            "      if OUT.dry_run:",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"dry_run\": True, \"kind\": \"assets\", \"command\": cmd, \"log\": log_path, \"exit_code\": EXIT_OK})",
            "          return EXIT_OK",
            "      lines, unread = [], None"
        ],
        [
            "      if live:",
            "          text, is_error, _spec, _res = _live_tool_run(ctx, a, \"python\", code_text, \"Python\")",
            "+         if OUT.dry_run:",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"dry_run\": True, \"kind\": \"refs\", \"mode\": \"live\", \"root\": root,",
            "+                             \"exit_code\": EXIT_OK})",
            "+             return EXIT_OK",
            "          # the report file is the proof (the link does not always hand back what the script printed)",
            "          if is_error or not os.path.isfile(out_file):"
        ],
        [
            "                               command=\"check refs\")",
            "          if OUT.dry_run:",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"dry_run\": True, \"kind\": \"refs\", \"mode\": \"headless\", \"root\": root,",
            "+                             \"log\": r[\"log\"], \"exit_code\": EXIT_OK})",
            "              return EXIT_OK",
            "          doc[\"log\"] = r[\"log\"]"
        ],
        [
            "                       \"Server on, Server Port Number %d) and restart the editor.\"",
            "                       % (p.editor_port, mcp_settings_place(project_engine_version(p)), p.editor_port))",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"already_running\": True, \"pids\": list(st.pids),",
            "+                         \"editor_link\": p.editor_link, \"editor_url\": p.editor_url, \"exit_code\": EXIT_OK})",
            "          return EXIT_OK",
            "      editor = e.require(e.editor(), \"Editor binary\")"
        ],
        [
            "      if p.editor_link != \"none\" and not a.no_mcp:",
            "          OUT.info(\"Editor MCP (%s) will listen on %s once loading finishes.\" % (p.editor_link, p.editor_url))",
            "+     if a.json:",
            "+         OUT.result({\"ok\": True, \"already_running\": False, \"pid\": pid, \"dry_run\": OUT.dry_run,",
            "+                     \"editor_link\": p.editor_link, \"editor_url\": p.editor_url if not a.no_mcp else None,",
            "+                     \"command\": cmd, \"exit_code\": EXIT_OK})",
            "      return EXIT_OK",
            "  "
        ],
        [
            "      r = _py_headless_run(ctx, a, code_text)",
            "      if OUT.dry_run:",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"dry_run\": True, \"mode\": \"headless\", \"log\": r[\"log\"], \"exit_code\": EXIT_OK})",
            "          return EXIT_OK",
            "      code = r[\"code\"]"
        ],
        [
            "      editor_cmd = e.require(e.editor(cmd=True), \"Editor (Cmd) binary\")",
            "      warn_live_coding_pending(p, \"headless Python\")",
            "+     created_tmp = False",
            "      if getattr(a, \"file\", None):",
            "          script = norm_user_path(a.file)"
        ],
        [
            "              with open(script, \"w\", encoding=\"utf-8\") as f:",
            "                  f.write(code_text)",
            "-     plugins = p.plugins(e.root)",
            "-     if not plugins.is_enabled(\"PythonScriptPlugin\"):",
            "-         OUT.warn(\"PythonScriptPlugin %s; -run=pythonscript will fail\"",
            "-                  % _python_plugin_gap(plugins, os.path.basename(p.uproject)))",
            "-     # Forward slashes: UE's ExecutePythonScript commandlet treats \\t/\\r/\\n in -script= as escape sequences on Windows",
            "-     script_arg = script.replace(\"\\\\\", \"/\")",
            "-     cmd = [editor_cmd, p.uproject, \"-run=pythonscript\", \"-script=\" + script_arg, \"-unattended\", \"-nopause\",",
            "-            \"-nosplash\", \"-nullrhi\", \"-nosound\"]",
            "-     if TEST_USERDIR_ISOLATION and not getattr(a, \"shared_saved\", False):",
            "-         userdir = _isolated_userdir(p)",
            "-         if not OUT.dry_run:",
            "-             ensure_dir(userdir)",
            "-         cmd.append(\"-UserDir=\" + userdir)",
            "-     log_path = _new_log_path(os.path.join(p.local_dir, \"logs\"), log_name, make=not OUT.dry_run)",
            "-     lines = []",
            "-     show = echo if echo is not None else (lambda line: not a.json)",
            "+             created_tmp = True",
            "+     try:",
            "+         plugins = p.plugins(e.root)",
            "+         if not plugins.is_enabled(\"PythonScriptPlugin\"):",
            "+             OUT.warn(\"PythonScriptPlugin %s; -run=pythonscript will fail\"",
            "+                      % _python_plugin_gap(plugins, os.path.basename(p.uproject)))",
            "+         # Forward slashes: UE's ExecutePythonScript commandlet treats \\t/\\r/\\n in -script= as escape sequences on Windows",
            "+         script_arg = script.replace(\"\\\\\", \"/\")",
            "+         cmd = [editor_cmd, p.uproject, \"-run=pythonscript\", \"-script=\" + script_arg, \"-unattended\", \"-nopause\",",
            "+                \"-nosplash\", \"-nullrhi\", \"-nosound\"]",
            "+         if TEST_USERDIR_ISOLATION and not getattr(a, \"shared_saved\", False):",
            "+             userdir = _isolated_userdir(p)",
            "+             if not OUT.dry_run:",
            "+                 ensure_dir(userdir)",
            "+             cmd.append(\"-UserDir=\" + userdir)",
            "+         log_path = _new_log_path(os.path.join(p.local_dir, \"logs\"), log_name, make=not OUT.dry_run)",
            "+         lines = []",
            "+         show = echo if echo is not None else (lambda line: not a.json)",
            "  ",
            "-     def collect(line):",
            "-         if \"LogPython\" in line or \"Traceback\" in line or \": Error:\" in line or \"Fatal\" in line:",
            "-             lines.append(line)",
            "-             return bool(show(line))",
            "-         return False",
            "+         def collect(line):",
            "+             if \"LogPython\" in line or \"Traceback\" in line or \": Error:\" in line or \"Fatal\" in line:",
            "+                 lines.append(line)",
            "+                 return bool(show(line))",
            "+             return False",
            "  ",
            "-     rc, timed_out = run_logged(cmd, log_path, cwd=p.dir, echo=collect, timeout=a.timeout or 1800)",
            "-     py_error = any(\"LogPython: Error\" in l or \"Traceback\" in l for l in lines)",
            "-     code = EXIT_TIMEOUT if timed_out else (EXIT_FAIL if rc != 0 or py_error else EXIT_OK)",
            "-     return {\"code\": code, \"rc\": rc, \"timed_out\": timed_out, \"py_error\": py_error, \"log\": log_path, \"lines\": lines}",
            "+         rc, timed_out = run_logged(cmd, log_path, cwd=p.dir, echo=collect, timeout=a.timeout or 1800)",
            "+         py_error = any(\"LogPython: Error\" in l or \"Traceback\" in l for l in lines)",
            "+         code = EXIT_TIMEOUT if timed_out else (EXIT_FAIL if rc != 0 or py_error else EXIT_OK)",
            "+         return {\"code\": code, \"rc\": rc, \"timed_out\": timed_out, \"py_error\": py_error, \"log\": log_path, \"lines\": lines}",
            "+     finally:",
            "+         if created_tmp:",
            "+             try:",
            "+                 if os.path.exists(script):",
            "+                     os.remove(script)",
            "+             except OSError:",
            "+                 pass",
            "+         _prune_local_tmp(p)",
            "+         _prune_local_logs(p)",
            "  ",
            "  "
        ],
        [
            "      text, is_error, spec, res = _live_tool_run(ctx, a, kind, value, label)",
            "      if res is None:",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"dry_run\": True, \"mode\": \"live\", \"kind\": kind, \"exit_code\": EXIT_OK})",
            "          return EXIT_OK              # dry run",
            "      if a.json:"
        ],
        [
            "          text, is_error, _spec, res = _live_tool_run(ctx, a, \"python\", code, \"Python\")",
            "          if res is None:",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"dry_run\": True, \"mode\": \"live\", \"asset\": asset, \"exit_code\": EXIT_OK})",
            "              return EXIT_OK",
            "          lines = (text or \"\").splitlines()"
        ],
        [
            "          r = _py_headless_run(ctx, a, code, log_name=\"graph-selftest\", echo=quiet, command=\"graph-selftest --headless\")",
            "          if OUT.dry_run:",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"dry_run\": True, \"mode\": \"headless\", \"asset\": asset, \"log\": r[\"log\"],",
            "+                             \"exit_code\": EXIT_OK})",
            "              return EXIT_OK",
            "          lines = list(r[\"lines\"])"
        ],
        [
            "          timed_out = mode == \"headless\" and r[\"timed_out\"]",
            "          why = \"timed out\" if timed_out else \"the self-test script printed no report\"",
            "-         session = load_session(p)",
            "-         session[\"graph_selftest\"] = {\"version\": UAK_VERSION, \"ok\": False, \"time\": iso_now(), \"mode\": mode,",
            "-                                      \"failed\": [\"no report (%s)\" % (\"timed out\" if timed_out else \"editor exit code %s\"",
            "-                                                                    % editor_rc)],",
            "-                                      \"engine\": str(p.machine.get(\"engine_version\") or \"\")}",
            "-         save_session(p, session)",
            "+         fail_rec = {\"version\": UAK_VERSION, \"ok\": False, \"time\": iso_now(), \"mode\": mode,",
            "+                     \"failed\": [\"no report (%s)\" % (\"timed out\" if timed_out else \"editor exit code %s\" % editor_rc)],",
            "+                     \"engine\": str(p.machine.get(\"engine_version\") or \"\")}",
            "+         _update_session(p, lambda s: (s.__setitem__(\"graph_selftest\", fail_rec), True)[1])",
            "          detail = {\"ok\": False, \"mode\": mode, \"asset\": asset, \"log\": log, \"editor_exit_code\": editor_rc,",
            "                    \"error\": why}"
        ],
        [
            "      record = {\"version\": UAK_VERSION, \"ok\": ok, \"time\": iso_now(), \"mode\": mode, \"failed\": failed,",
            "                \"skipped\": skipped, \"engine\": str(p.machine.get(\"engine_version\") or \"\")}",
            "-     session = load_session(p)",
            "-     session[\"graph_selftest\"] = record",
            "-     save_session(p, session)",
            "+     _update_session(p, lambda s: (s.__setitem__(\"graph_selftest\", record), True)[1])",
            "      if a.json:",
            "          OUT.result({\"ok\": ok, \"mode\": mode, \"asset\": asset, \"log\": log, \"steps\": steps, \"failed\": failed,"
        ],
        [
            "      OUT.info(\"Starting a local %s server on port %d\" % (\"listen\" if a.listen else \"dedicated\", port))",
            "      if a.background:",
            "-         start_job(p, \"server\", [cmd], p.dir)",
            "+         jid = start_job(p, \"server\", [cmd], p.dir)",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"background\": True, \"job_id\": jid, \"port\": port, \"listen\": bool(a.listen),",
            "+                         \"dry_run\": OUT.dry_run, \"command\": cmd, \"exit_code\": EXIT_OK})",
            "          return EXIT_OK",
            "      rc = run_foreground(cmd, cwd=p.dir)",
            "-     return EXIT_OK if rc == 0 else EXIT_FAIL",
            "+     code = EXIT_OK if rc == 0 else EXIT_FAIL",
            "+     if a.json:",
            "+         OUT.result({\"ok\": code == EXIT_OK, \"background\": False, \"port\": port, \"listen\": bool(a.listen),",
            "+                     \"dry_run\": OUT.dry_run, \"command\": cmd, \"exit_code\": code, \"tool_exit_code\": rc})",
            "+     return code",
            "  ",
            "  "
        ],
        [
            "      port = int(port_s) if port_s.isdigit() else 7777",
            "      net_args = net_emulation_args(e, p, a.net)",
            "+     server_job = None",
            "      if a.map:",
            "          local = hostname in (\"127.0.0.1\", \"localhost\", \"0.0.0.0\", \"\")",
            "          if local and (OUT.dry_run or not udp_port_in_use(port)):",
            "              OUT.info(\"No server on port %d: starting a dedicated server on %s first\" % (port, a.map))",
            "-             start_job(p, \"server\", [_server_cmd(ctx, port, map_arg(p, a.map), False)], p.dir)",
            "+             server_job = start_job(p, \"server\", [_server_cmd(ctx, port, map_arg(p, a.map), False)], p.dir)",
            "              if not OUT.dry_run:",
            "                  for _ in range(240):"
        ],
        [
            "      warn_live_coding_pending(p, \"each client\")",
            "      pids = []",
            "+     cmds = []",
            "      for i in range(n):",
            "          col, row = i % 2, i // 2"
        ],
        [
            "          cmd = [editor, p.uproject, host, \"-game\", \"-windowed\", \"-ResX=960\", \"-ResY=540\",",
            "                 \"-WinX=%d\" % (col * 960), \"-WinY=%d\" % (40 + row * 580), \"-log\", \"-abslog=\" + abslog] + net_args",
            "+         cmds.append(cmd)",
            "          pid = spawn_detached(cmd, cwd=p.dir)",
            "          if pid:"
        ],
        [
            "                   % (n, \", \".join(str(x) for x in pids), host,",
            "                      (\" with net emulation '%s'\" % a.net) if net_args else \"\", p.name))",
            "+     if a.json:",
            "+         OUT.result({\"ok\": True, \"count\": n, \"host\": host, \"pids\": pids, \"server_job\": server_job,",
            "+                     \"dry_run\": OUT.dry_run, \"commands\": cmds, \"exit_code\": EXIT_OK})",
            "      return EXIT_OK",
            "  "
        ],
        [
            "      if rc != 0:",
            "          OUT.error(\"BuildCookRun failed (exit code %s)\" % rc)",
            "+         if a.json:",
            "+             OUT.result({\"ok\": False, \"platform\": plat, \"config\": config, \"archive\": archive,",
            "+                         \"dry_run\": OUT.dry_run, \"exit_code\": EXIT_FAIL, \"tool_exit_code\": rc})",
            "          return EXIT_FAIL",
            "      if not OUT.dry_run:",
            "          OUT.info(\"Packaged to %s\" % archive)",
            "+     if a.json:",
            "+         OUT.result({\"ok\": True, \"platform\": plat, \"config\": config, \"archive\": archive,",
            "+                     \"dry_run\": OUT.dry_run, \"exit_code\": EXIT_OK})",
            "      return EXIT_OK",
            "  "
        ],
        [
            "                             % (CUSTOM_RULES_FILE, bad), EXIT_FAIL)",
            "          full = write_seal(p, rules[\"file_states\"], rules[\"file_lists\"])",
            "-         OUT.text(\"Accepted: the rule files of this project as they are now.\")",
            "-         OUT.text(\"The copy is kept in %s\" % full)",
            "+         if not a.json:",
            "+             OUT.text(\"Accepted: the rule files of this project as they are now.\")",
            "+             OUT.text(\"The copy is kept in %s\" % full)",
            "          rules = effective_rules(p)",
            "      off = [r for r in HOOK_RULE_IDS if not rules[\"states\"].get(r, True)]",
            "-     doc = {\"off\": off, \"lists\": rules[\"lists\"], \"accepted_copy\": rules[\"sealed\"], \"not_accepted\": rules[\"diff\"],",
            "-            \"problems\": rules[\"problems\"]}",
            "+     doc = {\"ok\": True, \"off\": off, \"lists\": rules[\"lists\"], \"accepted_copy\": rules[\"sealed\"],",
            "+            \"not_accepted\": rules[\"diff\"], \"problems\": rules[\"problems\"]}",
            "+     if a.accept:",
            "+         doc[\"accepted\"] = True",
            "      if a.json:",
            "          OUT.result(doc)"
        ],
        [
            "          _doctor_mcp_clients(checks, p)          # an agent's MCP file may still hold an entry for the editor",
            "          _doctor_readonly_mcp(checks, p)",
            "+         _doctor_readonly_editor_mcp(checks, p)",
            "          return",
            "      client = McpClient(p.editor_url, timeout=3)"
        ],
        [
            "      _doctor_mcp_clients(checks, p)",
            "      _doctor_readonly_mcp(checks, p)",
            "+     _doctor_readonly_editor_mcp(checks, p)",
            "  ",
            "  "
        ],
        [
            "              out.append((rel, plain))",
            "      return out",
            "+ ",
            "+ ",
            "+ def _manifest_kept_file(p, ws, rel):",
            "+     \"\"\"True when AgentKit/manifest.json shows `rel` was kept as the owner's own modified copy (even if no",
            "+     .agentkit-new file sits beside it because setup skipped writing a duplicate copy).\"\"\"",
            "+     mpath = os.path.join(p.agentkit_dir, \"manifest.json\")",
            "+     doc = load_json_or(mpath, {}) or {}",
            "+     entries = doc.get(\"entries\") if isinstance(doc, dict) else None",
            "+     if not isinstance(entries, list):",
            "+         return False",
            "+     ent = next((e for e in entries if isinstance(e, dict) and e.get(\"kind\") == \"file\" and",
            "+                 (e.get(\"path\") == rel or str(e.get(\"path\") or \"\").endswith(\"/\" + rel))), None)",
            "+     if not ent:",
            "+         return False",
            "+     if ent.get(\"conflict\"):",
            "+         return True",
            "+     want = ent.get(\"sha\")",
            "+     if not want:",
            "+         return True",
            "+     try:",
            "+         text = read_text(os.path.join(ws, *rel.split(\"/\"))).replace(\"\\r\\n\", \"\\n\").replace(\"\\r\", \"\\n\")",
            "+     except (OSError, IOError, ValueError):",
            "+         return False",
            "+     return hashlib.sha256(text.encode(\"utf-8\")).hexdigest()[:len(want)] != want",
            "  ",
            "  "
        ],
        [
            "              missing = readonly_mcp_missing_files(ws, a, name)",
            "              for rel, plain in missing:",
            "-                 # 6.2: \"your own copy\" only when setup really kept the owner's file (it then wrote X.agentkit-new",
            "-                 # next to it). Else setup has not run since the server came into the MCP file, or setup's notes",
            "-                 # said why it did not give it: the copy advice would point at a file that is not there.",
            "+                 # 6.2 / 10.52: \"your own copy\" when setup kept the owner's file (with X.agentkit-new beside it, or",
            "+                 # recorded as modified/conflicting in manifest.json when AgentKit's output did not change again).",
            "                  if os.path.isfile(os.path.join(ws, *(rel + \".agentkit-new\").split(\"/\"))):",
            "                      bad.append((\"`%s`: %s's file for %s (%s) is your own copy and does not give it, so %s gets \""
        ],
        [
            "                                  \"Copy what changed from %s.agentkit-new into %s (setup writes that copy when it \"",
            "                                  \"keeps yours), then run setup again.\" % (rel, rel)))",
            "+                 elif _manifest_kept_file(p, ws, rel):",
            "+                     bad.append((\"`%s`: %s's file for %s (%s) is your own copy and does not give it, so %s gets \"",
            "+                                 \"nothing from it\" % (name, plain, READONLY_MCP_AGENT_NAMES[a], rel, plain),",
            "+                                 \"Add the server to %s yourself or run setup with --overwrite (setup keeps a backup \"",
            "+                                 \"of yours), then run setup again.\" % rel))",
            "                  else:",
            "                      waiting = True"
        ],
        [
            "      for detail, hint in bad:",
            "          _check(checks, \"read-only MCP\", \"warn\", detail, hint)",
            "+ ",
            "+ ",
            "+ _READONLY_EDITOR_MCP_AGENTS = (",
            "+     (\"claude\", \"Claude Code\", \".claude/agents/%s.md\", \"tools\"),",
            "+     (\"copilot\", \"GitHub Copilot\", \".github/agents/%s.agent.md\", \"tools\"),",
            "+     (\"gemini\", \"Gemini CLI\", \".gemini/agents/%s.md\", \"tools\"),",
            "+     (\"devin\", \"Devin\", \".devin/agents/%s.md\", \"allowed-tools\"),",
            "+     (\"kiro\", \"Kiro\", \".kiro/agents/%s.md\", \"tools\"),",
            "+ )",
            "+ ",
            "+ ",
            "+ def _frontmatter_field_values(text, field):",
            "+     \"\"\"Extract raw string tokens from a single YAML frontmatter key (inline CSV, inline list, or block list).\"\"\"",
            "+     lines = text.splitlines()",
            "+     if not lines or lines[0].strip() != \"---\":",
            "+         return []",
            "+     fm = []",
            "+     for line in lines[1:]:",
            "+         if line.strip() == \"---\":",
            "+             break",
            "+         fm.append(line)",
            "+     out = []",
            "+     in_list = False",
            "+     prefix = field + \":\"",
            "+     for line in fm:",
            "+         s = line.strip()",
            "+         if in_list:",
            "+             if s.startswith(\"- \"):",
            "+                 out.append(s[2:].strip().strip(\"'\\\"\"))",
            "+                 continue",
            "+             if line and not line[0].isspace():",
            "+                 in_list = False",
            "+             else:",
            "+                 continue",
            "+         if line.startswith(prefix):",
            "+             val = line[len(prefix):].strip()",
            "+             if not val:",
            "+                 in_list = True",
            "+             elif val.startswith(\"[\") and val.endswith(\"]\"):",
            "+                 for item in val[1:-1].split(\",\"):",
            "+                     t = item.strip().strip(\"'\\\"\")",
            "+                     if t:",
            "+                         out.append(t)",
            "+             else:",
            "+                 for item in val.split(\",\"):",
            "+                     t = item.strip().strip(\"'\\\"\")",
            "+                     if t:",
            "+                         out.append(t)",
            "+     return out",
            "+ ",
            "+ ",
            "+ def _doctor_readonly_editor_mcp(checks, p):",
            "+     \"\"\"Report opt-in --readonly-editor-mcp status and verify allowlist role files match (silent when off).\"\"\"",
            "+     if not cfg_get(p.config, \"readonly_editor_mcp\"):",
            "+         return",
            "+     if p.editor_link == \"none\":",
            "+         _check(checks, \"read-only editor MCP\", \"warn\",",
            "+                \"--readonly-editor-mcp is on, but this project has no editor link\",",
            "+                \"Enable a native or bridge editor link in setup, or turn it off with --no-readonly-editor-mcp.\")",
            "+         return",
            "+     ws = os.path.normpath(os.path.join(p.dir, str(cfg_get(p.config, \"workspace\") or \".\")))",
            "+     agents = _enabled_agents(p)",
            "+     want_tool = \"list_toolsets\" if p.editor_link == \"native\" else \"ue_status\"",
            "+     bad_tool = \"call_tool\" if p.editor_link == \"native\" else \"ue_run_python\"",
            "+     takers, bad = [], []",
            "+     for aid, label, pat, field in _READONLY_EDITOR_MCP_AGENTS:",
            "+         if aid not in agents:",
            "+             continue",
            "+         ok_any = False",
            "+         for role, plain in READONLY_MCP_ROLE_NAMES:",
            "+             rel = pat % role",
            "+             full = os.path.join(ws, *rel.split(\"/\"))",
            "+             if not os.path.isfile(full):",
            "+                 continue",
            "+             try:",
            "+                 text = read_text(full)",
            "+             except (OSError, IOError, ValueError):",
            "+                 continue",
            "+             vals = _frontmatter_field_values(text, field)",
            "+             if any(v.endswith(bad_tool) for v in vals):",
            "+                 bad.append((\"%s's file for %s (%s) lists `%s` in `%s` (unsafe for a read-only role)\"",
            "+                             % (plain, label, rel, bad_tool, field),",
            "+                             \"Run setup again (AgentKit/agentkit --yes --overwrite) to restore the read-only tool list.\"))",
            "+             elif any(v.endswith(want_tool) for v in vals):",
            "+                 ok_any = True",
            "+             else:",
            "+                 bad.append((\"%s's file for %s (%s) does not list `%s` yet\" % (plain, label, rel, want_tool),",
            "+                             \"Run setup again (AgentKit/agentkit --yes) or copy changes from %s.agentkit-new.\" % rel))",
            "+         if ok_any:",
            "+             takers.append(label)",
            "+     what = (\"Epic's read-only discovery tools only (call_tool stays denied)\" if p.editor_link == \"native\"",
            "+             else \"AgentKitBridge's read-only tools\")",
            "+     if takers:",
            "+         _check(checks, \"read-only editor MCP\", \"info\",",
            "+                \"--readonly-editor-mcp is on (%s): granted on %s\" % (what, \", \".join(takers)))",
            "+     else:",
            "+         _check(checks, \"read-only editor MCP\", \"warn\",",
            "+                \"--readonly-editor-mcp is on (%s), but no enabled agent role file grants those tools yet\" % what,",
            "+                \"Run setup again (AgentKit/agentkit --yes) or use Claude Code, Copilot, Gemini CLI, Devin or Kiro.\")",
            "+     for detail, hint in bad:",
            "+         _check(checks, \"read-only editor MCP\", \"warn\", detail, hint)",
            "  ",
            "  "
        ],
        [
            "  ",
            "  ",
            "- _STAMP_DIR_RX = _rx(r\"^\\d{8}-\\d{6}(?:-\\d+)?(?:-before-undo)?$\")      # a snapshot folder `uak backup` made",
            "+ _STAMP_DIR_RX = _rx(r\"^(\\d{8}-\\d{6})(?:-(\\d+))?(?:-before-undo(?:-(\\d+))?)?$\")  # a snapshot folder `uak backup` made",
            "+ _LEGACY_BACKUP_DEST_RX = _rx(r\"(?:^|/)agentkit/\\.local/backups/([^/]+/.+)$\", re.I)",
            "+ ",
            "+ ",
            "+ def _backup_entry_sort_key(e):",
            "+     ts = e.get(\"ts\")",
            "+     if isinstance(ts, (int, float)) and not isinstance(ts, bool):",
            "+         num = float(ts)",
            "+     else:",
            "+         parsed = _parse_iso(e.get(\"t\"))",
            "+         num = float(parsed) if parsed is not None else 0.0",
            "+     return (num, str(e.get(\"t\", \"\")))",
            "+ ",
            "+ ",
            "+ def _resolve_backup_dest(project, entry):",
            "+     \"\"\"Resolve a snapshot file's path inside AgentKit/.local/backups/ (supports portable dest_rel and moved legacy entries).",
            "+     Returns the resolved path strictly under backups_root(project), or None if tampered/external.\"\"\"",
            "+     if not isinstance(entry, dict):",
            "+         return None",
            "+     root = os.path.realpath(backups_root(project))",
            "+     root_prefix = os.path.normcase(root) + os.sep",
            "+ ",
            "+     def _safe_under(rel_posix):",
            "+         if not isinstance(rel_posix, str) or not rel_posix:",
            "+             return None",
            "+         norm = rel_posix.replace(\"\\\\\", \"/\")",
            "+         if norm.startswith(\"/\") or re.match(r\"^[A-Za-z]:\", norm):",
            "+             return None",
            "+         parts = [seg for seg in norm.split(\"/\") if seg]",
            "+         if len(parts) < 2 or any(seg in (\".\", \"..\") for seg in parts):",
            "+             return None",
            "+         cand = os.path.join(root, *parts)",
            "+         try:",
            "+             real = os.path.realpath(cand)",
            "+         except (TypeError, ValueError, OSError):",
            "+             return None",
            "+         if not os.path.normcase(real).startswith(root_prefix):",
            "+             return None",
            "+         return cand",
            "+ ",
            "+     if \"dest_rel\" in entry:",
            "+         # Never fall back to absolute dest if dest_rel was explicitly present and tampered.",
            "+         return _safe_under(entry.get(\"dest_rel\"))",
            "+     raw = str(entry.get(\"dest\") or \"\")",
            "+     if not raw:",
            "+         return None",
            "+     try:",
            "+         real_raw = os.path.realpath(raw)",
            "+         if os.path.normcase(real_raw).startswith(root_prefix):",
            "+             return raw",
            "+     except (TypeError, ValueError, OSError):",
            "+         pass",
            "+     m = _LEGACY_BACKUP_DEST_RX.search(raw.replace(\"\\\\\", \"/\"))",
            "+     if not m:",
            "+         return None",
            "+     cand = _safe_under(m.group(1))",
            "+     return cand if (cand and os.path.isfile(cand)) else None",
            "  ",
            "  "
        ],
        [
            "      \"\"\"Why a snapshot must not be put back, or \"\": its copy is not in the snapshot folder, or its bytes changed since",
            "      `uak backup` took it (6.9: a snapshot an agent edited would otherwise go back over the file by a restore).\"\"\"",
            "-     dest = str(snap.get(\"dest\") or \"\")",
            "+     dest = _resolve_backup_dest(project, snap)",
            "      root = os.path.realpath(backups_root(project))",
            "      if not dest or not os.path.normcase(os.path.realpath(dest)).startswith(os.path.normcase(root) + os.sep):"
        ],
        [
            "  ",
            "  ",
            "- def _backup_atomic_copy(src, dst):",
            "+ def _backup_posix_mode(path):",
            "+     if IS_WINDOWS:",
            "+         return None",
            "+     try:",
            "+         return stat.S_IMODE(os.stat(path).st_mode) & 0o777",
            "+     except OSError:",
            "+         return None",
            "+ ",
            "+ ",
            "+ def _backup_atomic_copy(src, dst, mode=None):",
            "      \"\"\"Copy `src` onto `dst` via a short temp file in dst's folder so a locked target is never half-written.\"\"\"",
            "      folder = os.path.dirname(dst) or \".\""
        ],
        [
            "              try:",
            "                  shutil.copymode(dst, tmp)",
            "+             except OSError:",
            "+                 pass",
            "+         elif not IS_WINDOWS and isinstance(mode, int) and not isinstance(mode, bool):",
            "+             try:",
            "+                 os.chmod(tmp, (mode & 0o777) | stat.S_IRUSR | stat.S_IWUSR)",
            "              except OSError:",
            "                  pass"
        ],
        [
            "          except ValueError:",
            "              continue",
            "-         if isinstance(obj, dict) and os.path.isfile(obj.get(\"dest\", \"\")):",
            "+         if not isinstance(obj, dict):",
            "+             continue",
            "+         resolved = _resolve_backup_dest(project, obj)",
            "+         raw = str(obj.get(\"dest\") or \"\")",
            "+         # Retain forged external files too so _snapshot_problem() explicitly refuses them instead of skipping silently.",
            "+         if (resolved and os.path.isfile(resolved)) or (raw and os.path.isfile(raw)):",
            "              out.append(obj)",
            "      return out"
        ],
        [
            "  ",
            "  ",
            "- def _prune_backups(project, keep=BACKUPS_KEEP):",
            "+ def _stamp_order_key(root, name):",
            "+     m = _STAMP_DIR_RX.match(name)",
            "+     try:",
            "+         mt = os.path.getmtime(os.path.join(root, name))",
            "+     except OSError:",
            "+         mt = 0.0",
            "+     if not m:",
            "+         return (mt, name, 0, 0, 0)",
            "+     base, n1, n2 = m.group(1), m.group(2), m.group(3)",
            "+     return (mt, base, int(n1 or 1), 1 if \"-before-undo\" in name else 0, int(n2 or 0))",
            "+ ",
            "+ ",
            "+ def _prune_backups(project, keep=BACKUPS_KEEP, keep_stamp=None):",
            "      \"\"\"Keep the newest `keep` snapshot folders, and every folder of the current task when it started in the last two",
            "      weeks (`uak backup --restore --task` needs each file's first snapshot of the task, however many came after).\"\"\"",
            "      root = backups_root(project)",
            "      try:",
            "-         stamps = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))) if os.path.isdir(root) else []",
            "+         stamps = [d for d in os.listdir(root)",
            "+                   if os.path.isdir(os.path.join(root, d)) and _STAMP_DIR_RX.match(d)] if os.path.isdir(root) else []",
            "      except OSError:",
            "          return",
            "-     since = str(load_session(project).get(\"task_started\") or \"\")",
            "-     started = _parse_iso(since)",
            "+     stamps.sort(key=lambda d: _stamp_order_key(root, d))",
            "+     sess = load_session(project)",
            "+     started_ts = sess.get(\"task_started_ts\")",
            "+     if not isinstance(started_ts, (int, float)) or isinstance(started_ts, bool):",
            "+         started_ts = _parse_iso(str(sess.get(\"task_started\") or \"\"))",
            "      # a task older than two weeks (nobody ran `uak start` since) protects nothing: the folder must not grow forever",
            "-     recent = started is not None and time.time() - started < 14 * 86400",
            "-     task_floor = since[:19].replace(\"-\", \"\").replace(\":\", \"\").replace(\"T\", \"-\") if recent else \"\"",
            "+     recent = started_ts is not None and time.time() - float(started_ts) < 14 * 86400",
            "      for old in stamps[:-keep] if len(stamps) > keep else []:",
            "-         if task_floor and old[:15] >= task_floor:",
            "+         if keep_stamp and old == keep_stamp:",
            "              continue",
            "+         if recent:",
            "+             try:",
            "+                 if _dir_max_mtime(os.path.join(root, old)) >= float(started_ts):",
            "+                     continue",
            "+             except OSError:",
            "+                 pass",
            "          shutil.rmtree(os.path.join(root, old), ignore_errors=True)",
            "  "
        ],
        [
            "              wanted = [_backup_rel(p, f) for f in a.files]",
            "              entries = [e for e in entries if any(_snapshot_of(e, rel, full) for rel, full in wanted)]",
            "-         entries.sort(key=lambda e: e.get(\"t\", \"\"), reverse=True)",
            "+         entries.sort(key=_backup_entry_sort_key, reverse=True)",
            "          if a.json:",
            "              OUT.result({\"root\": root, \"snapshots\": entries})"
        ],
        [
            "          raise UakError(\"give the files to snapshot: uak backup <file> [<file>...]\", EXIT_USAGE,",
            "                         hint=\"Snapshot a checked-out file you or the human already changed before changing it again.\")",
            "-     stamp = _new_stamp(root)",
            "-     done = []",
            "+     resolved_files = []",
            "      for f in a.files:",
            "          rel, full = _backup_rel(p, f)",
            "          if not os.path.isfile(full):",
            "              raise UakError(\"not a file: %s\" % f, EXIT_USAGE)",
            "+         resolved_files.append((f, rel, full))",
            "+     stamp = _new_stamp(root)",
            "+     done = []",
            "+     for f, rel, full in resolved_files:",
            "          try:",
            "              size = _backup_io_retry(lambda: os.path.getsize(full))"
        ],
        [
            "          if size > BACKUP_WARN_MB * 1024 * 1024:",
            "              OUT.warn(\"%s is %d MB; the snapshot takes as much disk\" % (rel, size // (1024 * 1024)))",
            "+         dest_rel = \"%s/%s\" % (stamp, rel)",
            "          dest = os.path.join(root, stamp, *rel.split(\"/\"))",
            "          announce([\"copy\", full, dest])"
        ],
        [
            "                  _backup_io_retry(lambda: shutil.copyfile(full, dest))",
            "                  copied = True",
            "+                 fmode = _backup_posix_mode(full)",
            "+                 if fmode is not None:",
            "+                     try:",
            "+                         os.chmod(dest, (fmode & 0o777) | stat.S_IRUSR | stat.S_IWUSR)",
            "+                     except OSError:",
            "+                         pass",
            "                  digest = _backup_io_retry(lambda: _file_sha256(dest))",
            "-                 line = json.dumps({\"t\": iso_now(), \"ts\": round(time.time(), 3), \"stamp\": stamp, \"rel\": rel,",
            "-                                    \"source\": full, \"dest\": dest, \"size\": size, \"sha256\": digest},",
            "-                                   sort_keys=True) + \"\\n\"",
            "+                 rec = {\"t\": iso_now(), \"ts\": round(time.time(), 3), \"stamp\": stamp, \"rel\": rel,",
            "+                        \"source\": full, \"dest\": dest, \"dest_rel\": dest_rel, \"size\": size, \"sha256\": digest}",
            "+                 if fmode is not None:",
            "+                     rec[\"mode\"] = fmode",
            "+                 line = json.dumps(rec, sort_keys=True) + \"\\n\"",
            "                  def _append_idx():",
            "                      with open(_backup_index(p), \"a\", encoding=\"utf-8\") as idx:"
        ],
        [
            "      keep = _backups_keep(a)",
            "      if not OUT.dry_run:",
            "-         _prune_backups(p, keep)",
            "+         _prune_backups(p, keep, keep_stamp=stamp)",
            "      if a.json:",
            "          OUT.result({\"ok\": True, \"stamp\": stamp, \"snapshots\": done, \"keep\": keep})"
        ],
        [
            "      # counted as the task's first snapshot of its file)",
            "      for e in sorted((e for e in _read_backup_index_raw(p) if in_task(e) and e.get(\"note\") != \"before task undo\"),",
            "-                     key=lambda e: (e.get(\"t\", \"\"), e.get(\"ts\") or 0)):",
            "+                     key=_backup_entry_sort_key):",
            "          earliest.setdefault(e[\"rel\"], e)",
            "      outside_source = {rel: e[\"source\"] for rel, e in earliest.items() if rel.startswith(\"_outside_/\") and e.get(\"source\")}"
        ],
        [
            "                                                   snap.get(\"stamp\"))))",
            "              continue",
            "-         if not os.path.isfile(snap.get(\"dest\", \"\")):",
            "+         snap_dest = _resolve_backup_dest(p, snap)",
            "+         raw_dest = str(snap.get(\"dest\") or \"\")",
            "+         if not (snap_dest and os.path.isfile(snap_dest)) and not (raw_dest and os.path.isfile(raw_dest)):",
            "              name = _shell_quote(snap[\"source\"] if rel.startswith(\"_outside_/\") and snap.get(\"source\") else rel)",
            "              refused.append((rel, \"its first snapshot of this task was pruned (--keep): pick a later one with \""
        ],
        [
            "              refused.append((rel, \"read-only, not opened in version control (Perforce: `p4 edit` it first)\"))",
            "              continue",
            "-         plan.append((rel, full, snap))",
            "+         plan.append((rel, full, snap, snap_dest))",
            "      task_name = session.get(\"task_name\") or \"\"",
            "      if not a.json:",
            "          OUT.text(\"Undoing task %s (started %s)%s.\" % (\"'%s'\" % task_name if task_name else \"(no name)\", since,",
            "                                                        \"; dry run, nothing changes\" if OUT.dry_run else \"\"))",
            "-         started = _parse_iso(since)",
            "+         started = since_ts if isinstance(since_ts, (int, float)) and not isinstance(since_ts, bool) else _parse_iso(since)",
            "          if not task_name or (started is not None and time.time() - started > 86400):",
            "              OUT.text(\"Check that this is the task you mean: %s. A task begins with `uak start`.\""
        ],
        [
            "          safety_written = 0",
            "          try:",
            "-             for rel, full, _snap in plan:",
            "+             for rel, full, _snap, _sdest in plan:",
            "                  if not os.path.isfile(full):",
            "                      continue",
            "+                 dest_rel = \"%s/%s\" % (safety, rel)",
            "                  dest = os.path.join(root, safety, *rel.split(\"/\"))",
            "                  _backup_io_retry(lambda d=dest: ensure_dir(os.path.dirname(d)))",
            "                  _backup_io_retry(lambda f_src=full, d=dest: shutil.copyfile(f_src, d))",
            "+                 fmode = _backup_posix_mode(full)",
            "+                 if fmode is not None:",
            "+                     try:",
            "+                         os.chmod(dest, (fmode & 0o777) | stat.S_IRUSR | stat.S_IWUSR)",
            "+                     except OSError:",
            "+                         pass",
            "                  fsize = _backup_io_retry(lambda f_src=full: os.path.getsize(f_src))",
            "                  digest = _backup_io_retry(lambda d=dest: _file_sha256(d))",
            "-                 line = json.dumps({\"t\": iso_now(), \"ts\": round(time.time(), 3), \"stamp\": safety, \"rel\": rel,",
            "-                                    \"source\": full, \"dest\": dest, \"size\": fsize, \"sha256\": digest,",
            "-                                    \"note\": \"before task undo\"}, sort_keys=True) + \"\\n\"",
            "+                 rec = {\"t\": iso_now(), \"ts\": round(time.time(), 3), \"stamp\": safety, \"rel\": rel,",
            "+                        \"source\": full, \"dest\": dest, \"dest_rel\": dest_rel, \"size\": fsize, \"sha256\": digest,",
            "+                        \"note\": \"before task undo\"}",
            "+                 if fmode is not None:",
            "+                     rec[\"mode\"] = fmode",
            "+                 line = json.dumps(rec, sort_keys=True) + \"\\n\"",
            "                  def _append_safety(ln=line):",
            "                      with open(_backup_index(p), \"a\", encoding=\"utf-8\") as idx:"
        ],
        [
            "                                  \"permissions, then retry.\")",
            "      restored = []",
            "-     for rel, full, snap in plan:",
            "-         announce([\"copy\", snap[\"dest\"], full])",
            "+     for rel, full, snap, snap_dest in plan:",
            "+         announce([\"copy\", snap_dest, full])",
            "          if not OUT.dry_run:",
            "              try:",
            "-                 _backup_atomic_copy(snap[\"dest\"], full)",
            "+                 _backup_atomic_copy(snap_dest, full, mode=snap.get(\"mode\"))",
            "              except (OSError, IOError) as exc:",
            "                  refused.append((rel, \"could not be written (%s); the current version is in %s\" % (exc, safety)))"
        ],
        [
            "              except (OSError, IOError):",
            "                  pass",
            "-         restored.append({\"file\": rel, \"from\": snap[\"dest\"], \"stamp\": snap.get(\"stamp\")})",
            "+         restored.append({\"file\": rel, \"from\": snap_dest, \"stamp\": snap.get(\"stamp\")})",
            "      data = {\"ok\": not refused, \"task\": task_name, \"task_started\": since, \"restored\": restored,",
            "              \"hooks\": hooks_log_exists, \"safety_snapshot\": safety,"
        ],
        [
            "              raise UakError(\"no snapshot of %s%s\" % (rel, \" at stamp %s\" % a.stamp if a.stamp else \"\"), EXIT_USAGE,",
            "                             hint=\"uak backup --list %s\" % f)",
            "-         snap = sorted(cands, key=lambda e: e.get(\"t\", \"\"))[-1]",
            "+         snap = sorted(cands, key=_backup_entry_sort_key)[-1]",
            "          problem = _snapshot_problem(p, snap)",
            "          if problem:",
            "              raise UakError(\"cannot restore %s from snapshot %s: %s\" % (rel, snap.get(\"stamp\"), problem), EXIT_FAIL,",
            "                             hint=\"uak backup --list %s shows the other snapshots of it\" % f)",
            "+         snap_dest = _resolve_backup_dest(p, snap)",
            "          ext = os.path.splitext(full)[1].lower()",
            "          if ext in BINARY_ASSET_EXTS and not a.force:"
        ],
        [
            "              raise UakError(\"%s is read-only (not opened in version control); uak never clears the read-only bit\"",
            "                             % rel, EXIT_USAGE, hint=\"Open it first (Perforce: `p4 edit`), then restore.\")",
            "-         announce([\"copy\", snap[\"dest\"], full])",
            "+         announce([\"copy\", snap_dest, full])",
            "          if not OUT.dry_run:",
            "              try:",
            "-                 _backup_atomic_copy(snap[\"dest\"], full)",
            "+                 _backup_atomic_copy(snap_dest, full, mode=snap.get(\"mode\"))",
            "              except (OSError, IOError) as exc:",
            "                  raise UakError(\"cannot restore %s: %s\" % (rel, exc), EXIT_ENV,"
        ],
        [
            "              except (OSError, IOError):",
            "                  pass",
            "-         restored.append({\"file\": rel, \"from\": snap[\"dest\"], \"stamp\": snap.get(\"stamp\")})",
            "+         restored.append({\"file\": rel, \"from\": snap_dest, \"stamp\": snap.get(\"stamp\")})",
            "      if a.json:",
            "          OUT.result({\"ok\": True, \"restored\": restored})"
        ],
        [
            "  # ---------------------------------------------------------------------------",
            "  SESSION_FILE_NAME = \"session.json\"",
            "+ SESSION_LOCK_FILE = \"session.lock\"",
            "+ HANDOFF_LOCK_FILE = \"handoff.lock\"",
            "+ PROBLEMS_LOCK_FILE = \"problems.lock\"",
            "  # lines the engine writes when it dies (not ensures, and not a compiler's \"fatal error C1083\" that Live Coding copies",
            "  # into the editor log)"
        ],
        [
            "      except (OSError, IOError) as exc:",
            "          hooks_log(project, \"session.json not writable: %s\" % exc)",
            "+ ",
            "+ ",
            "+ def _update_session(project, mutator, timeout=10.0, best_effort=False):",
            "+     \"\"\"Atomic locked read-modify-write of AgentKit/.local/session.json (microsecond lock scope only).",
            "+     `mutator(session)` mutates session in place and returns truthy to write (or False to skip write).",
            "+     Returns the resulting session dict.\"\"\"",
            "+     if OUT.dry_run:",
            "+         session = load_session(project)",
            "+         mutator(session)",
            "+         return session",
            "+     lock_path = os.path.join(project.local_dir, SESSION_LOCK_FILE)",
            "+     try:",
            "+         with _LocalLock(lock_path, timeout=timeout, best_effort=best_effort):",
            "+             session = load_session(project)",
            "+             changed = mutator(session)",
            "+             if changed:",
            "+                 save_session(project, session)",
            "+             return session",
            "+     except (OSError, IOError) as exc:",
            "+         hooks_log(project, \"session.lock not writable: %s\" % exc)",
            "+         session = load_session(project)",
            "+         mutator(session)",
            "+         return session",
            "  ",
            "  "
        ],
        [
            "      \"\"\"Store the crash baseline the first time anything checks (a day back), so the window stops sliding on hosts",
            "      without hooks. Returns the session dict.\"\"\"",
            "-     session = load_session(project) if session is None else session",
            "-     if \"crash_baseline\" not in session:",
            "-         session[\"crash_baseline\"] = time.time() - _CRASH_FRESH_SECONDS",
            "-         save_session(project, session)",
            "-     return session",
            "+     if session is not None and \"crash_baseline\" in session:",
            "+         return session",
            "+     def _mut(s):",
            "+         if \"crash_baseline\" in s:",
            "+             return False",
            "+         s[\"crash_baseline\"] = time.time() - _CRASH_FRESH_SECONDS",
            "+         return True",
            "+     updated = _update_session(project, _mut)",
            "+     if session is not None and \"crash_baseline\" not in session and \"crash_baseline\" in updated:",
            "+         session[\"crash_baseline\"] = updated[\"crash_baseline\"]",
            "+     return updated if session is None else session",
            "  ",
            "  "
        ],
        [
            "      \"\"\"Remember what was announced: the baseline moves to the newest crash folder seen, the folder names stay in a",
            "      short list, and the log's fatal line is remembered by its key. Each crash is announced once.\"\"\"",
            "-     session = load_session(project) if session is None else session",
            "-     baseline = _crash_baseline(session)",
            "-     seen = [k for k in (session.get(\"crashes_seen\") or []) if isinstance(k, str)]",
            "-     for item in found or []:",
            "-         if item[\"kind\"] == \"crash\":",
            "-             baseline = max(baseline, float(item.get(\"mtime\") or 0))",
            "-             if item[\"key\"] not in seen:",
            "-                 seen.append(item[\"key\"])",
            "-         else:",
            "-             session[\"log_fatal_seen\"] = item[\"key\"]",
            "-     if \"crash_baseline\" in session and not found:",
            "-         return",
            "-     session[\"crash_baseline\"] = baseline",
            "-     session[\"crashes_seen\"] = seen[-_CRASH_SEEN_KEEP:]",
            "-     save_session(project, session)",
            "+     def _mut(s):",
            "+         if \"crash_baseline\" in s and not found:",
            "+             return False",
            "+         baseline = _crash_baseline(s)",
            "+         seen = [k for k in (s.get(\"crashes_seen\") or []) if isinstance(k, str)]",
            "+         for item in found or []:",
            "+             if item[\"kind\"] == \"crash\":",
            "+                 baseline = max(baseline, float(item.get(\"mtime\") or 0))",
            "+                 if item[\"key\"] not in seen:",
            "+                     seen.append(item[\"key\"])",
            "+             else:",
            "+                 s[\"log_fatal_seen\"] = item[\"key\"]",
            "+         s[\"crash_baseline\"] = baseline",
            "+         s[\"crashes_seen\"] = seen[-_CRASH_SEEN_KEEP:]",
            "+         return True",
            "+     updated = _update_session(project, _mut)",
            "+     if session is not None:",
            "+         for k in (\"crash_baseline\", \"crashes_seen\", \"log_fatal_seen\"):",
            "+             if k in updated:",
            "+                 session[k] = updated[k]",
            "  ",
            "  "
        ],
        [
            "                      # last-test pass record (`uak test --last`), and shell-to-session attribution map",
            "                      \"subagent-names.jsonl\", \"subagents.json\", \"subagents.lock\", \"patch-bounces.json\",",
            "-                     \"rules-diff.json\", \"last-test.json\", \"shell-sessions.json\")",
            "+                     \"rules-diff.json\", \"last-test.json\", \"shell-sessions.json\",",
            "+                     \"session.lock\", \"handoff.lock\", \"problems.lock\")",
            "  # 6.8: the program's compiled form, kept by AgentKit/tools/uak.py (uak_start.py) as uak-code-<python>.bin: whoever",
            "  # writes it decides what every hook does, like python.txt"
        ],
        [
            "  def hook_rule_states(project):",
            "      \"\"\"({rule id: on}, [problems]) from the switch FILES. Off only when a readable file says so (\"on\": false);",
            "-     anything else (no file, a file that is not JSON, no \"on\") leaves the rule on. What counts for the hook is",
            "-     effective_rules (the files and the accepted copy together).\"\"\"",
            "+     anything else (no file, a file that is not JSON, no \"on\", or ambiguous case-variant files) leaves the rule on.",
            "+     What counts for the hook is effective_rules (the files and the accepted copy together).\"\"\"",
            "      states, problems = {}, []",
            "      folder = hook_rules_dir(project)",
            "+     by_rule = {}",
            "+     listed = False",
            "+     try:",
            "+         for name in sorted(os.listdir(folder)):",
            "+             if name.lower().endswith(\".json\"):",
            "+                 by_rule.setdefault(name[:-5].lower(), []).append(name)",
            "+         listed = True",
            "+     except (OSError, IOError):",
            "+         pass",
            "      for rule in HOOK_RULE_IDS:",
            "          states[rule] = True",
            "-         full = os.path.join(folder, rule + \".json\")",
            "-         if not os.path.isfile(full):",
            "+         matches = by_rule.get(rule) or []",
            "+         if len(matches) > 1:",
            "+             problems.append(\"AgentKit/custom/%s has more than one file for %s (%s): the rule stays on\" % (",
            "+                 HOOK_RULES_DIR, rule, \", \".join(matches)))",
            "+             continue",
            "+         if len(matches) == 1:",
            "+             full = os.path.join(folder, matches[0])",
            "+             shown = matches[0]",
            "+         elif not listed:",
            "+             full = os.path.join(folder, rule + \".json\")",
            "+             shown = rule + \".json\"",
            "+             if not os.path.isfile(full):",
            "+                 continue",
            "+         else:",
            "              continue",
            "          try:",
            "              doc = _rule_json(full)",
            "          except (OSError, IOError, ValueError) as exc:",
            "-             problems.append(\"AgentKit/custom/%s/%s.json cannot be read (%s): the rule stays on\" % (",
            "-                 HOOK_RULES_DIR, rule, str(exc)[:80]))",
            "+             problems.append(\"AgentKit/custom/%s/%s cannot be read (%s): the rule stays on\" % (",
            "+                 HOOK_RULES_DIR, shown, str(exc)[:80]))",
            "              continue",
            "          value = doc.get(\"on\") if isinstance(doc, dict) else None"
        ],
        [
            "              states[rule] = False",
            "          elif value is not True and not (isinstance(value, str) and value.strip().lower() in (\"on\", \"yes\", \"true\")):",
            "-             problems.append('AgentKit/custom/%s/%s.json has no \"on\": true or \"on\": false: the rule stays on' % (",
            "-                 HOOK_RULES_DIR, rule))",
            "-     try:",
            "-         for name in sorted(os.listdir(folder)):",
            "-             if name.lower().endswith(\".json\") and name[:-5].lower() not in HOOK_RULE_IDS:",
            "+             problems.append('AgentKit/custom/%s/%s has no \"on\": true or \"on\": false: the rule stays on' % (",
            "+                 HOOK_RULES_DIR, shown))",
            "+     for key in sorted(by_rule):",
            "+         if key not in HOOK_RULE_IDS:",
            "+             for name in by_rule[key]:",
            "                  problems.append(\"AgentKit/custom/%s/%s is not a rule this AgentKit knows: it does nothing\" % (",
            "                      HOOK_RULES_DIR, name))",
            "-     except (OSError, IOError):",
            "-         pass",
            "      return states, problems",
            "  "
        ],
        [
            "          return self._editor_servers",
            "  ",
            "+     def _resolve_editor_mcp(self, call):",
            "+         \"\"\"Resolve (server, real_tool, source) for an MCP call reaching the Unreal editor.",
            "+         Handles single-underscore hosts (gemini/antigravity) where server names containing '_' (for example 'ue_get' ->",
            "+         'mcp_ue_get_update_all') were split at the first '_' by mcp_tool_parts(). Matches BOTH project editor_servers",
            "+         and user_editor_servers sorted longest-prefix-first and slices real_tool from original-case call.tool so",
            "+         CamelCase is preserved for _TOOL_WORDS_RX. source is 'editor', 'project', 'name', 'user', or ''.\"\"\"",
            "+         if call.kind == \"editor\":",
            "+             return (call.mcp_server or EDITOR_SERVER, call.editor_tool or call.mcp_tool or call.tool, \"editor\")",
            "+         if not call.mcp_server:",
            "+             return (\"\", \"\", \"\")",
            "+         proj_srvs = self.editor_servers(call.cwd)",
            "+         user_srvs = self.user_editor_servers(call)",
            "+         raw_tool = str(call.tool or \"\")",
            "+         low_tool = raw_tool.lower()",
            "+         if call.format in (\"gemini\", \"antigravity\") and low_tool.startswith(\"mcp_\"):",
            "+             raw_rest = raw_tool[4:]",
            "+             low_rest = raw_rest.lower()",
            "+             cands = []",
            "+             for src, srvs in ((\"project\", proj_srvs), (\"user\", user_srvs)):",
            "+                 for srv in srvs:",
            "+                     cands.append((srv, srv, src))",
            "+                     alt = srv.replace(\"-\", \"_\")",
            "+                     if alt != srv:",
            "+                         cands.append((alt, srv, src))",
            "+             for known_prefix in (\"unreal-mcp-proxy\", \"unreal_mcp_proxy\", \"unreal-mcp\", \"unreal_mcp\"):",
            "+                 cands.append((known_prefix, known_prefix, \"name\"))",
            "+             order = {\"project\": 0, \"user\": 1, \"name\": 2}",
            "+             cands.sort(key=lambda item: (-len(item[0]), order[item[2]], item[0]))",
            "+             for prefix, srv, src in cands:",
            "+                 if prefix and low_rest.startswith(prefix + \"_\") and len(raw_rest) > len(prefix) + 1:",
            "+                     return (srv, raw_rest[len(prefix) + 1:], src)",
            "+         key = _server_key(call.mcp_server)",
            "+         tool = call.mcp_tool or call.editor_tool or call.tool",
            "+         if key in proj_srvs:",
            "+             return (call.mcp_server, tool, \"project\")",
            "+         if editor_server_name(call.mcp_server):",
            "+             return (call.mcp_server, tool, \"name\")",
            "+         if key in user_srvs:",
            "+             return (call.mcp_server, tool, \"user\")",
            "+         return (\"\", \"\", \"\")",
            "+ ",
            "      def is_editor_call(self, call):",
            "          \"\"\"True when the call goes to the Unreal editor's MCP server, whatever the server is named.\"\"\"",
            "-         if call.kind == \"editor\":",
            "-             return True",
            "-         if not call.mcp_server:",
            "-             return False",
            "-         servers = self.editor_servers(call.cwd)",
            "-         if editor_server_name(call.mcp_server) or _server_key(call.mcp_server) in servers:",
            "-             return True",
            "-         # 10.46: eager Antigravity/Gemini MCP tools (`mcp_<server>_<tool>`) where `<server>` contains `_`",
            "-         low_tool = str(call.tool or \"\").lower()",
            "-         if call.format in (\"gemini\", \"antigravity\") and low_tool.startswith(\"mcp_\"):",
            "-             rest = low_tool[len(\"mcp_\"):]",
            "-             for srv in servers:",
            "-                 if rest.startswith(srv + \"_\") or rest.startswith(srv.replace(\"-\", \"_\") + \"_\"):",
            "-                     return True",
            "-         return False",
            "+         _srv, _tool, src = self._resolve_editor_mcp(call)",
            "+         return src in (\"editor\", \"project\", \"name\")",
            "  ",
            "      def user_editor_servers(self, call):"
        ],
        [
            "          if not call.mcp_server:",
            "              return False",
            "-         user_srvs = self.user_editor_servers(call)",
            "-         if editor_like_call(call) or _server_key(call.mcp_server) in user_srvs:",
            "-             return True",
            "-         low_tool = str(call.tool or \"\").lower()",
            "-         if call.format in (\"gemini\", \"antigravity\") and low_tool.startswith(\"mcp_\"):",
            "-             rest = low_tool[len(\"mcp_\"):]",
            "-             for srv in user_srvs:",
            "-                 if rest.startswith(srv + \"_\") or rest.startswith(srv.replace(\"-\", \"_\") + \"_\"):",
            "-                     return True",
            "-         return False",
            "+         _srv, _tool, src = self._resolve_editor_mcp(call)",
            "+         return src == \"user\" or editor_like_call(call)",
            "  ",
            "      def own_data_dirs(self, call):"
        ],
        [
            "          (a script or console command whose text names a change) or \"unknown\" (the hook cannot tell). label names the",
            "          tool as the reason shows it.\"\"\"",
            "-         tool = call.mcp_tool or call.editor_tool or call.tool",
            "-         label = \"%s (MCP server %s)\" % (tool, call.mcp_server) if call.mcp_server else tool",
            "+         srv, real_tool, _src = self._resolve_editor_mcp(call)",
            "+         tool = real_tool or call.mcp_tool or call.editor_tool or call.tool",
            "+         srv_name = srv or call.mcp_server",
            "+         label = \"%s (MCP server %s)\" % (tool, srv_name) if srv_name else tool",
            "          if tool in READONLY_EDITOR_TOOLS or tool in EDITOR_META_READ_TOOLS:",
            "              return \"read\", label"
        ],
        [
            "          if known or self.maybe_editor_call(call):",
            "              # a server that only looks like the editor's (maybe_editor_call) is denied the same way; one of the",
            "-             # bridge's read-only tool names on such a server is asked about below, like any unknown server",
            "-             tool = call.mcp_tool or call.editor_tool",
            "+             # bridge's read-only tool names (or opt-in native discovery tool) on such a server is asked about below,",
            "+             # like any unknown server",
            "+             srv, real_tool, _src = self._resolve_editor_mcp(call)",
            "+             tool = real_tool or call.mcp_tool or call.editor_tool",
            "+             srv_name = srv or call.mcp_server or EDITOR_SERVER",
            "+             meta_on = self.p.editor_link == \"native\" and bool(cfg_get(self.p.config, \"readonly_editor_mcp\"))",
            "              if tool in READONLY_EDITOR_TOOLS and known and not call.subagent_readonly:",
            "                  return \"allow\", \"\"",
            "-             if tool not in READONLY_EDITOR_TOOLS or call.subagent_readonly:",
            "+             if meta_on and tool in EDITOR_META_READ_TOOLS and known and not call.subagent_readonly:",
            "+                 return \"allow\", \"\"",
            "+             if (tool not in READONLY_EDITOR_TOOLS and not (meta_on and tool in EDITOR_META_READ_TOOLS)) or \\",
            "+                     call.subagent_readonly:",
            "                  # the bridge's read-only tools are named only where the bridge is this project's editor link",
            "-                 may = (\"of the editor link it may call only AgentKitBridge's read-only tools (%s)\"",
            "-                        % \", \".join(READONLY_EDITOR_TOOLS)) if self.p.editor_link == \"bridge\" else \\",
            "-                     \"it has no editor tools in this project\"",
            "+                 if self.p.editor_link == \"bridge\":",
            "+                     may = (\"of the editor link it may call only AgentKitBridge's read-only tools (%s)\"",
            "+                            % \", \".join(READONLY_EDITOR_TOOLS))",
            "+                 elif meta_on:",
            "+                     may = (\"of the editor link it may call only Epic's read-only discovery tools (%s); call_tool is \"",
            "+                            \"denied\" % \", \".join(EDITOR_META_READ_TOOLS))",
            "+                 else:",
            "+                     may = \"it has no editor tools in this project\"",
            "                  return \"deny\", (\"%s: %s; %s of the MCP server %s can change the editor or the project.%s\"",
            "-                                 % (who, may, tool or call.tool, call.mcp_server or EDITOR_SERVER, tail))",
            "+                                 % (who, may, tool or call.tool, srv_name, tail))",
            "          if call.mcp_server:",
            "              # 6.1: a server the owner allowed for the read-only roles at setup, while its entry is not the editor's"
        ],
        [
            "      if os.path.normcase(here) == os.path.normcase(ws):",
            "          return \"\"",
            "-     return (\"This session was started in %s, not in %s, the folder AgentKit was set up for: paths in AGENTS.md and \"",
            "-             \"the rules are written from %s.\" % (here, ws, ws))",
            "+     proj_real = os.path.realpath(project.dir)",
            "+     ws_nc = os.path.normcase(ws).rstrip(os.sep)",
            "+     proj_nc = os.path.normcase(proj_real).rstrip(os.sep)",
            "+     here_nc = os.path.normcase(here).rstrip(os.sep)",
            "+     inside_ws = here_nc == ws_nc or here_nc.startswith(ws_nc + os.sep)",
            "+     inside_proj = here_nc == proj_nc or here_nc.startswith(proj_nc + os.sep)",
            "+     extra = \"\"",
            "+     if not inside_ws and not inside_proj:",
            "+         eng = project.engine_root_hint()",
            "+         if eng and os.path.isdir(eng):",
            "+             eng_nc = os.path.normcase(os.path.realpath(eng)).rstrip(os.sep)",
            "+             if here_nc == eng_nc or here_nc.startswith(eng_nc + os.sep):",
            "+                 extra = (\" (inside the Unreal Engine folder; e.g. launched from the editor or Unreal Assistant \"",
            "+                          \"panel - run project commands from %s)\" % ws)",
            "+     return (\"This session was started in %s, not in %s, the folder AgentKit was set up for%s: paths in AGENTS.md \"",
            "+             \"and the rules are written from %s.\" % (here, ws, extra, ws))",
            "  ",
            "  "
        ],
        [
            "  ",
            "  ",
            "- def report_facts(ctx, project):",
            "+ def report_facts(ctx, project, as_json=False):",
            "      \"\"\"`uak report --facts`: what the report is built from, in one place: the task (name, start, changelist), its",
            "      time and runs, the files the hooks logged in it, and the version-control command to compare with.\"\"\"",
            "      session = load_session(project)",
            "      name = session.get(\"task_name\") or \"\"",
            "+     vcs = cfg_get(project.config, \"vcs\") or \"\"",
            "+     vcs_hint = {",
            "+         \"perforce\": \"`p4 opened` (files opened in Perforce)\", \"plastic\": \"`cm status` (files checked out in Plastic)\",",
            "+         \"git\": \"`git status --short` (files modified or staged in git)\"}.get(",
            "+         vcs, \"no version control: compare file timestamps\")",
            "+     if as_json:",
            "+         since = session.get(\"task_started\")",
            "+         entries = read_touched(project)",
            "+         if since:",
            "+             entries = [e for e in entries if str(e.get(\"t\", \"\")) >= since]",
            "+         lost = touched_dropped(entries)",
            "+         entries = [e for e in entries if e.get(\"event\") != \"trimmed\"]",
            "+         summary = touched_summary(project, entries, since=since)",
            "+         summary[\"dropped_lines\"] = lost",
            "+         files = {}",
            "+         commands, blocked = [], []",
            "+         for e in entries:",
            "+             if e.get(\"event\") == \"pre-tool\":",
            "+                 blocked.append(e)",
            "+             elif str(e.get(\"event\", \"\")).startswith(\"subagent\"):",
            "+                 continue",
            "+             elif e.get(\"kind\") == \"vcs\":",
            "+                 commands.append(e)",
            "+             else:",
            "+                 for rel in e.get(\"paths\") or []:",
            "+                     info = files.setdefault(rel, {\"path\": rel, \"count\": 0, \"who\": [], \"tools\": [],",
            "+                                                   \"first\": e.get(\"t\"), \"last\": e.get(\"t\")})",
            "+                     info[\"count\"] += 1",
            "+                     info[\"last\"] = e.get(\"t\")",
            "+                     for key, value in ((\"who\", e.get(\"who\")), (\"tools\", e.get(\"tool\"))):",
            "+                         if value and value not in info[key]:",
            "+                             info[key].append(value)",
            "+         OUT.result({\"ok\": True, \"task_name\": name or None, \"task_started\": since,",
            "+                     \"task_cl\": session.get(\"task_cl\"), \"summary\": summary,",
            "+                     \"files\": sorted(files.values(), key=lambda x: x[\"path\"]),",
            "+                     \"vcs_commands\": commands, \"blocked\": blocked, \"vcs\": vcs or None, \"vcs_compare\": vcs_hint})",
            "+         return EXIT_OK",
            "      OUT.text(\"Task: %s (started %s)\" % (name or \"no name: `uak start \\\"<task name>\\\"` names it\",",
            "                                          session.get(\"task_started\") or \"unknown\"))"
        ],
        [
            "      OUT.text(\"Files the hooks logged in this task (agents without hooks are not in it):\")",
            "      cmd_touched(ctx, argparse.Namespace(**dict(vars(args), summary=False)))",
            "-     vcs = cfg_get(project.config, \"vcs\") or \"\"",
            "      OUT.text(\"\")",
            "-     OUT.text(\"Compare with version control: %s\" % {",
            "-         \"perforce\": \"`p4 opened` (files opened in Perforce)\", \"plastic\": \"`cm status` (files checked out in Plastic)\",",
            "-         \"git\": \"`git status --short` (files modified or staged in git)\"}.get(",
            "-         vcs, \"no version control: compare file timestamps\"))",
            "+     OUT.text(\"Compare with version control: %s\" % vcs_hint)",
            "      return EXIT_OK",
            "  "
        ],
        [
            "      p = ctx.project()",
            "      if a.facts:",
            "-         return report_facts(ctx, p)",
            "+         return report_facts(ctx, p, as_json=bool(a.json))",
            "      if a.show:",
            "          doc = load_json_or(os.path.join(p.local_dir, PLANNED_REPORT_FILE_NAME if a.plan else REPORT_FILE_NAME), None)",
            "          if not isinstance(doc, dict) or not isinstance(doc.get(\"body\"), str):",
            "-             OUT.text(\"No %s attached yet.\" % (\"planned report\" if a.plan else \"report\"))",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"plan\": bool(a.plan), \"present\": False, \"body\": None})",
            "+             else:",
            "+                 OUT.text(\"No %s attached yet.\" % (\"planned report\" if a.plan else \"report\"))",
            "              return EXIT_OK",
            "-         OUT.text(doc[\"body\"])",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"plan\": bool(a.plan), \"present\": True, \"body\": doc[\"body\"],",
            "+                         \"time\": doc.get(\"time\"), \"session\": doc.get(\"session\")})",
            "+         else:",
            "+             OUT.text(doc[\"body\"])",
            "          return EXIT_OK",
            "      body = _read_report_input(a)"
        ],
        [
            "                         \"nothing was attached\" % what, EXIT_USAGE)",
            "      if OUT.dry_run:",
            "-         OUT.text(\"would attach the %s (%d lines) to the task in the overlay window\" % (what, body.count(\"\\n\") + 1))",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"dry_run\": True, \"plan\": bool(a.plan), \"lines\": body.count(\"\\n\") + 1})",
            "+         else:",
            "+             OUT.text(\"would attach the %s (%d lines) to the task in the overlay window\" % (what, body.count(\"\\n\") + 1))",
            "          return EXIT_OK",
            "      attach_report(p, body, planned=a.plan, session=os.environ.get(SESSION_ENV, \"\"))",
            "+     if a.json:",
            "+         OUT.result({\"ok\": True, \"plan\": bool(a.plan), \"attached\": True, \"lines\": body.count(\"\\n\") + 1,",
            "+                     \"overlay_on\": bool(overlay_on(p))})",
            "+         return EXIT_OK",
            "      OUT.text(\"The %s is attached to the task in the overlay window. Do not repeat it in the chat.\" % what)",
            "      if not overlay_on(p):"
        ],
        [
            "          lbl = str(e.get(\"label\") or \"\").strip()",
            "          who = lbl if lbl else (role_plain(e.get(\"who\"))[4:].capitalize() if e.get(\"who\") else \"Director\")",
            "-         when = time.strftime(\"%H:%M:%S\", time.localtime(float(e.get(\"ts\") or 0)))",
            "+         try:",
            "+             raw_ts = float(e.get(\"ts\") or 0)",
            "+             if not math.isfinite(raw_ts) or raw_ts < 0 or raw_ts > 4102444800.0:",
            "+                 when = \"--:--:--\"",
            "+             else:",
            "+                 when = time.strftime(\"%H:%M:%S\", time.localtime(raw_ts))",
            "+         except (TypeError, ValueError, OSError, OverflowError):",
            "+             when = \"--:--:--\"",
            "          if e[\"kind\"] == \"say\":",
            "              text = \"%s%s\" % (e.get(\"what\", \"\"), (\"  (why: %s)\" % e[\"why\"]) if e.get(\"why\") else \"\")"
        ],
        [
            "      if a.reset:",
            "          # the window is somewhere it cannot be seen or reached (a screen that is gone): back to its first place",
            "+         running = overlay_running(p)",
            "          if not OUT.dry_run:",
            "              ensure_dir(p.local_dir)",
            "-             if overlay_running(p):",
            "+             if running:",
            "                  _write_small(os.path.join(p.local_dir, \"overlay.stop\"), \"reset\\n\")",
            "              else:"
        ],
        [
            "                      write_json_atomic(os.path.join(p.local_dir, \"overlay.json\"), doc)",
            "          OUT.info(\"The overlay window moves back to the lower right corner of your main screen%s.\"",
            "-                  % (\"\" if overlay_running(p) else \" the next time it opens\"))",
            "+                  % (\"\" if running else \" the next time it opens\"))",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"action\": \"reset\", \"running\": running, \"dry_run\": OUT.dry_run})",
            "          return EXIT_OK",
            "      if a.delete_task is not None:"
        ],
        [
            "          return _overlay_history(p, a)",
            "      if a.stop:",
            "+         running = overlay_running(p)",
            "          if not OUT.dry_run:",
            "              ensure_dir(p.local_dir)",
            "              _write_small(os.path.join(p.local_dir, \"overlay.stop\"), \"stop\\n\")",
            "-         OUT.info(\"The overlay window closes within a second.\" if overlay_running(p) else",
            "+         OUT.info(\"The overlay window closes within a second.\" if running else",
            "                   \"No overlay window of this project is open.\")",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"action\": \"stop\", \"was_running\": running, \"dry_run\": OUT.dry_run})",
            "          return EXIT_OK",
            "      if a.text:"
        ],
        [
            "              OUT.info(\"The overlay window of this project is open already (close it with `uak overlay --stop`, then \"",
            "                       \"start the demo).\")",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"action\": \"already_running\", \"demo\": True, \"dry_run\": OUT.dry_run})",
            "              return EXIT_OK",
            "          # 7.1: the window may be minimized, or behind other windows: it watches for this file and comes back",
            "          if OUT.dry_run:",
            "              OUT.info(\"The overlay window of this project is open already. Would ask it to come to the front.\")",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"action\": \"show\", \"already_running\": True, \"dry_run\": True})",
            "              return EXIT_OK",
            "          ensure_dir(p.local_dir)"
        ],
        [
            "          OUT.info(\"The overlay window of this project is open already. It comes to the front within a second, also \"",
            "                   \"when it was minimized.\")",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"action\": \"show\", \"already_running\": True, \"dry_run\": False})",
            "          return EXIT_OK",
            "      if OUT.dry_run:",
            "          OUT.info(\"Would start the overlay window.\")",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"action\": \"start\", \"demo\": bool(a.demo), \"dry_run\": True})",
            "          return EXIT_OK",
            "      started, why = overlay_launch(p, fresh=True, extra=[\"--demo\"] if a.demo else [])"
        ],
        [
            "          OUT.info(\"The UE AgentKit app shows this project's overlay as a tab (it opens if it was not open). \"",
            "                   \"`uak overlay --stop` closes the tab.\")",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"action\": \"start\", \"host\": \"app\", \"demo\": bool(a.demo)})",
            "          return EXIT_OK",
            "      OUT.info(\"Overlay window started%s. Drag it anywhere, resize it at its lower right corner, double-click for the \"",
            "               \"small view, right-click for the menu. The \\\"-\\\" button in its top bar minimizes it (`uak overlay` \"",
            "               \"brings it back). `uak overlay --stop` closes it.\" % (\" (demo)\" if a.demo else \"\"))",
            "+     if a.json:",
            "+         OUT.result({\"ok\": True, \"action\": \"start\", \"host\": \"standalone\", \"demo\": bool(a.demo)})",
            "      return EXIT_OK",
            "  "
        ],
        [
            "      if OUT.dry_run:",
            "          OUT.info(\"Would delete %s (%d lines).\" % (what, would[\"lines\"]))",
            "+         if a.json:",
            "+             OUT.result(dict(would, ok=True, dry_run=True, deleted=False))",
            "          return EXIT_OK",
            "      if not would[\"lines\"]:",
            "          OUT.info(\"Nothing to delete: no lines of %s.\" % what)",
            "+         if a.json:",
            "+             OUT.result(dict(would, ok=True, deleted=False))",
            "          return EXIT_OK",
            "      if not a.yes:",
            "          if not sys.stdin or not sys.stdin.isatty():",
            "              raise UakError(\"deleting %s needs a yes: add --yes.\" % what, EXIT_USAGE)",
            "-         sys.stdout.write(\"Delete %s? It cannot be brought back. Type yes: \" % what)",
            "-         sys.stdout.flush()",
            "+         prompt_out = sys.stderr if a.json else sys.stdout",
            "+         prompt_out.write(\"Delete %s? It cannot be brought back. Type yes: \" % what)",
            "+         prompt_out.flush()",
            "          if sys.stdin.readline().strip().lower() not in (\"y\", \"yes\"):",
            "              OUT.info(\"Nothing deleted.\")",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"deleted\": False, \"cancelled\": True})",
            "              return EXIT_OK",
            "      done = delete_task(p, a.delete_task or \"\", t0, t1)"
        ],
        [
            "          note = \"Would delete %s: %d file%s, %s.\" if OUT.dry_run else \"Nothing to delete (%s): %d file%s, %s.\"",
            "          OUT.info(note % (what, would[\"files\"], \"\" if would[\"files\"] == 1 else \"s\", _size_words(would[\"bytes\"])))",
            "+         if a.json:",
            "+             OUT.result(dict(would, ok=True, dry_run=OUT.dry_run, deleted=False))",
            "          return EXIT_OK",
            "      if not a.yes:",
            "          if not sys.stdin or not sys.stdin.isatty():",
            "              raise UakError(\"deleting %s (%s) needs a yes: add --yes.\" % (what, _size_words(would[\"bytes\"])), EXIT_USAGE)",
            "-         sys.stdout.write(\"Delete %s (%s)? It cannot be brought back. Type yes: \" % (what, _size_words(would[\"bytes\"])))",
            "-         sys.stdout.flush()",
            "+         prompt_out = sys.stderr if a.json else sys.stdout",
            "+         prompt_out.write(\"Delete %s (%s)? It cannot be brought back. Type yes: \" % (what, _size_words(would[\"bytes\"])))",
            "+         prompt_out.flush()",
            "          if sys.stdin.readline().strip().lower() not in (\"y\", \"yes\"):",
            "              OUT.info(\"Nothing deleted.\")",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"deleted\": False, \"cancelled\": True})",
            "              return EXIT_OK",
            "      done = clear_history(p, cutoff)"
        ],
        [
            "  ",
            "  ",
            "- class _SubagentsLock(object):",
            "+ class _SubagentsLock(_LocalLock):",
            "      \"\"\"Cross-platform file lock around AgentKit/.local/subagents.json (best effort; never raises or deadlocks).\"\"\"",
            "  ",
            "      def __init__(self, project, timeout=1.5):",
            "-         self.path = os.path.join(project.local_dir, SUBAGENTS_LOCK_FILE)",
            "-         self.timeout = timeout",
            "-         self.fp = None",
            "- ",
            "-     def __enter__(self):",
            "-         try:",
            "-             ensure_dir(os.path.dirname(self.path))",
            "-             self.fp = open(self.path, \"a+\")",
            "-             deadline = time.time() + self.timeout",
            "-             while True:",
            "-                 try:",
            "-                     if IS_WINDOWS:",
            "-                         import msvcrt",
            "-                         self.fp.seek(0)",
            "-                         msvcrt.locking(self.fp.fileno(), msvcrt.LK_NBLCK, 1)",
            "-                     else:",
            "-                         import fcntl",
            "-                         fcntl.flock(self.fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)",
            "-                     return self",
            "-                 except (OSError, IOError):",
            "-                     if time.time() >= deadline:",
            "-                         return self",
            "-                     time.sleep(0.025)",
            "-         except (OSError, IOError):",
            "-             self.fp = None",
            "-             return self",
            "- ",
            "-     def __exit__(self, _et, _ev, _tb):",
            "-         if self.fp is not None:",
            "-             try:",
            "-                 if IS_WINDOWS:",
            "-                     import msvcrt",
            "-                     self.fp.seek(0)",
            "-                     msvcrt.locking(self.fp.fileno(), msvcrt.LK_UNLCK, 1)",
            "-                 else:",
            "-                     import fcntl",
            "-                     fcntl.flock(self.fp.fileno(), fcntl.LOCK_UN)",
            "-             except (OSError, IOError):",
            "-                 pass",
            "-             try:",
            "-                 self.fp.close()",
            "-             except (OSError, IOError):",
            "-                 pass",
            "-             self.fp = None",
            "+         super(_SubagentsLock, self).__init__(os.path.join(project.local_dir, SUBAGENTS_LOCK_FILE),",
            "+                                              timeout=timeout, best_effort=True)",
            "  ",
            "  "
        ],
        [
            "          created, promoted = _update_subagents(project, _mut)",
            "          if created:",
            "-             session = load_session(project)",
            "-             if not session.get(\"task_started\"):",
            "-                 _start_task_clock(session)",
            "-                 save_session(project, session)",
            "+             def _ensure_clock(s):",
            "+                 if s.get(\"task_started\"):",
            "+                     return False",
            "+                 _start_task_clock(s)",
            "+                 return True",
            "+             _update_session(project, _ensure_clock, timeout=1.5, best_effort=True)",
            "          for prom in promoted:",
            "              _emit_sub_event(project, \"sub-start\", prom, call.agent, call.session)"
        ],
        [
            "              # crashes stay new (here, in `uak info` and in `uak doctor`) until `uak logs --crash` shows them",
            "              now = iso_now()",
            "-             session[\"started\"] = now",
            "-             session[\"start_cwd\"] = call.cwd or \"\"       # `uak doctor` shows where the hooks last saw a session start",
            "-             seen = session.get(\"hooks_seen\") if isinstance(session.get(\"hooks_seen\"), dict) else {}",
            "-             seen[str(call.agent)] = {\"t\": now, \"cwd\": call.cwd or \"\"}     # per agent: the proof its hooks run here",
            "-             session[\"hooks_seen\"] = seen",
            "-             if not session.get(\"task_started\"):",
            "-                 _start_task_clock(session)",
            "-             session.setdefault(\"crash_baseline\", time.time() - _CRASH_FRESH_SECONDS)",
            "-             session[\"host\"] = call.agent",
            "-             save_session(p, session)",
            "+ ",
            "+             def _session_start_mut(s):",
            "+                 s[\"started\"] = now",
            "+                 s[\"start_cwd\"] = call.cwd or \"\"       # `uak doctor` shows where the hooks last saw a session start",
            "+                 seen = s.get(\"hooks_seen\") if isinstance(s.get(\"hooks_seen\"), dict) else {}",
            "+                 seen[str(call.agent)] = {\"t\": now, \"cwd\": call.cwd or \"\"}     # per agent: the proof its hooks run here",
            "+                 s[\"hooks_seen\"] = seen",
            "+                 if not s.get(\"task_started\"):",
            "+                     _start_task_clock(s)",
            "+                 s.setdefault(\"crash_baseline\", time.time() - _CRASH_FRESH_SECONDS)",
            "+                 s[\"host\"] = call.agent",
            "+                 return True",
            "+ ",
            "+             _update_session(p, _session_start_mut, timeout=1.5, best_effort=True)",
            "              if overlay_on(p):           # 6.3: the overlay window comes with every session",
            "                  try:"
        ],
        [
            "                      print(\"{}\")",
            "                  return EXIT_OK",
            "-             session = load_session(p)",
            "-             if not session.get(\"task_started\"):",
            "-                 _start_task_clock(session)",
            "-                 save_session(p, session)",
            "+             def _sub_clock(s):",
            "+                 if s.get(\"task_started\"):",
            "+                     return False",
            "+                 _start_task_clock(s)",
            "+                 return True",
            "+             _update_session(p, _sub_clock, timeout=1.5, best_effort=True)",
            "              append_touched(p, {\"t\": iso_now(), \"event\": event, \"agent\": call.agent, \"who\": call.who,",
            "                                 \"session\": call.session})"
        ],
        [
            "          if os.path.isfile(path) and not OUT.dry_run:",
            "              os.remove(path)",
            "-         session = load_session(p)",
            "-         _start_task_clock(session)",
            "-         session.pop(\"task_cl\", None)",
            "-         session.pop(\"task_name\", None)",
            "-         save_session(p, session)",
            "+         def _reset_task(s):",
            "+             _start_task_clock(s)",
            "+             s.pop(\"task_cl\", None)",
            "+             s.pop(\"task_name\", None)",
            "+             return True",
            "+         session = _update_session(p, _reset_task)",
            "          OUT.info(\"touched-files log cleared (%s); task timer restarted at %s\" % (path, session[\"task_started\"]))",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"action\": \"clear\", \"log\": path, \"task_started\": session.get(\"task_started\"),",
            "+                         \"dry_run\": OUT.dry_run})",
            "          return EXIT_OK",
            "      if a.new_task:",
            "-         session = load_session(p)",
            "-         _start_task_clock(session)",
            "-         session.pop(\"task_cl\", None)",
            "-         session.pop(\"task_name\", None)",
            "-         save_session(p, session)",
            "+         def _new_task(s):",
            "+             _start_task_clock(s)",
            "+             s.pop(\"task_cl\", None)",
            "+             s.pop(\"task_name\", None)",
            "+             return True",
            "+         session = _update_session(p, _new_task)",
            "          OUT.info(\"new task started at %s (the log is kept; `uak touched` now lists only this task, --all every task)\"",
            "                   % session[\"task_started\"])",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"action\": \"new_task\", \"log\": path, \"task_started\": session.get(\"task_started\"),",
            "+                         \"dry_run\": OUT.dry_run})",
            "          return EXIT_OK",
            "      since = a.since"
        ],
        [
            "          raise UakError(\"p4 change -i failed: %s%s\"",
            "                         % ((err.strip() or out.strip())[:300], _p4_workspace_context(project, template)), EXIT_ENV)",
            "-     session = load_session(project)",
            "-     session[\"task_cl\"] = {\"number\": m.group(1), \"description\": description.strip(), \"created\": iso_now()}",
            "-     save_session(project, session)",
            "+     cl_rec = {\"number\": m.group(1), \"description\": description.strip(), \"created\": iso_now()}",
            "+     _update_session(project, lambda s: (s.__setitem__(\"task_cl\", cl_rec), True)[1])",
            "      return m.group(1)",
            "  "
        ],
        [
            "              OUT.warn(\"the task changelist %s is %s; it is no longer used\" % (",
            "                  current[\"number\"], \"submitted\" if status == \"submitted\" else \"gone (deleted or never existed)\"))",
            "-             session.pop(\"task_cl\", None)",
            "-             save_session(p, session)",
            "+             def _drop_cl(s, num=current[\"number\"]):",
            "+                 if isinstance(s.get(\"task_cl\"), dict) and s[\"task_cl\"].get(\"number\") == num:",
            "+                     s.pop(\"task_cl\", None)",
            "+                     return True",
            "+                 return False",
            "+             _update_session(p, _drop_cl)",
            "              current = None",
            "      local = project_vcs_files(p) == \"local\""
        ],
        [
            "          announce([\"p4\"] + cmd)",
            "          if OUT.dry_run:",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"dry_run\": True, \"changelist\": current[\"number\"], \"files\": files})",
            "              return EXIT_OK",
            "          rc, out, err = _p4(p, cmd)"
        ],
        [
            "          if OUT.dry_run:",
            "              announce([\"p4\", \"change\", \"-i\", \"(description: %s)\" % description])",
            "+             if a.json:",
            "+                 OUT.result({\"ok\": True, \"dry_run\": True, \"description\": description, \"created\": False})",
            "              return EXIT_OK",
            "          number = create_task_changelist(p, description)"
        ],
        [
            "  def write_handoff(project, source, fast=False):",
            "      \"\"\"(Re)write AgentKit/.local/handoff.md from the session state and the touched-files log. Returns the data.\"\"\"",
            "-     d = handoff_data(project, fast=fast)",
            "      if OUT.dry_run:",
            "-         return d",
            "+         return handoff_data(project, fast=fast)",
            "      ensure_dir(project.local_dir)",
            "      path = handoff_path(project)",
            "-     tmp = \"%s.tmp%d\" % (path, os.getpid())",
            "-     retries = 4 if fast else 20",
            "-     try:",
            "-         with open(tmp, \"w\", encoding=\"utf-8\") as f:",
            "-             f.write(_handoff_markdown(d, source))",
            "-         for attempt in range(retries):      # Windows: another process may hold the note open for a moment",
            "-             try:",
            "-                 os.replace(tmp, path)",
            "-                 break",
            "-             except OSError:",
            "-                 if attempt == retries - 1:",
            "-                     raise",
            "-                 time.sleep(0.05)",
            "-     finally:",
            "-         if os.path.exists(tmp):",
            "-             try:",
            "-                 os.remove(tmp)",
            "-             except OSError:",
            "-                 pass",
            "+     lock_path = os.path.join(project.local_dir, HANDOFF_LOCK_FILE)",
            "+     with _LocalLock(lock_path, timeout=(0.3 if fast else 2.0), best_effort=True):",
            "+         d = handoff_data(project, fast=fast)",
            "+         tmp = \"%s.tmp%d.%s\" % (path, os.getpid(), uuid.uuid4().hex[:8])",
            "+         retries = 4 if fast else 20",
            "+         try:",
            "+             with open(tmp, \"w\", encoding=\"utf-8\") as f:",
            "+                 f.write(_handoff_markdown(d, source))",
            "+             for attempt in range(retries):      # Windows: another process may hold the note open for a moment",
            "+                 try:",
            "+                     os.replace(tmp, path)",
            "+                     break",
            "+                 except OSError:",
            "+                     if attempt == retries - 1:",
            "+                         raise",
            "+                     time.sleep(0.05)",
            "+         finally:",
            "+             if os.path.exists(tmp):",
            "+                 try:",
            "+                     os.remove(tmp)",
            "+                 except OSError:",
            "+                     pass",
            "      return d",
            "  "
        ],
        [
            "  def cmd_handoff(ctx, a):",
            "      p = ctx.project()",
            "-     session = load_session(p)",
            "-     items = _open_items(session)",
            "-     changed = False",
            "-     if a.clear_open:",
            "-         items, changed = [], True",
            "-     for n in a.done or []:",
            "-         if n < 1 or n > len(items):",
            "-             raise UakError(\"there is no open item %d (there are %d)\" % (n, len(items)), EXIT_USAGE)",
            "-     if a.done:",
            "-         items = [it for i, it in enumerate(items, 1) if i not in set(a.done)]",
            "-         changed = True",
            "+     open_text = None",
            "      if a.open:",
            "-         text = \" \".join(a.open.split())",
            "-         if not text:",
            "+         open_text = \" \".join(a.open.split())",
            "+         if not open_text:",
            "              raise UakError(\"--open needs the text of the item\", EXIT_USAGE)",
            "-         items.append({\"t\": iso_now(), \"text\": text[:500]})",
            "-         changed = True",
            "-     if changed and not OUT.dry_run:",
            "-         session[\"open_items\"] = items",
            "-         save_session(p, session)",
            "+     mutating = bool(a.clear_open or a.done or a.open)",
            "+     if mutating:",
            "+         result_items = []",
            "+ ",
            "+         def _mut_open(s):",
            "+             cur = _open_items(s)",
            "+             if a.clear_open:",
            "+                 cur = []",
            "+             for n in a.done or []:",
            "+                 if n < 1 or n > len(cur):",
            "+                     raise UakError(\"there is no open item %d (there are %d)\" % (n, len(cur)), EXIT_USAGE)",
            "+             if a.done:",
            "+                 cur = [it for i, it in enumerate(cur, 1) if i not in set(a.done)]",
            "+             if open_text is not None:",
            "+                 cur.append({\"t\": iso_now(), \"text\": open_text[:500]})",
            "+             s[\"open_items\"] = cur",
            "+             result_items[:] = cur",
            "+             return True",
            "+ ",
            "+         _update_session(p, _mut_open)",
            "+         items = result_items",
            "+     else:",
            "+         items = _open_items(load_session(p))",
            "      try:",
            "          d = write_handoff(p, \"uak handoff\")"
        ],
        [
            "      if not name:",
            "          raise UakError('give the task a short name: uak start \"fix weapon damage\"', EXIT_USAGE)",
            "-     session = load_session(p)",
            "-     previous = handoff_line(p, session)",
            "-     earlier = session.get(\"previous_task_cls\") if isinstance(session.get(\"previous_task_cls\"), list) else []",
            "-     previous_cls = []",
            "-     for c in [session.get(\"task_cl\"), session.get(\"previous_task_cl\")] + earlier:",
            "-         if isinstance(c, dict) and c.get(\"number\") and c[\"number\"] not in [x[\"number\"] for x in previous_cls]:",
            "-             previous_cls.append(c)",
            "+     previous_holder = [\"\"]",
            "+     prev_cls_holder = [[]]",
            "+ ",
            "+     def _start_mut(s):",
            "+         previous_holder[0] = handoff_line(p, s)",
            "+         earlier = s.get(\"previous_task_cls\") if isinstance(s.get(\"previous_task_cls\"), list) else []",
            "+         prev_cls = []",
            "+         for c in [s.get(\"task_cl\"), s.get(\"previous_task_cl\")] + earlier:",
            "+             if isinstance(c, dict) and c.get(\"number\") and c[\"number\"] not in [x[\"number\"] for x in prev_cls]:",
            "+                 prev_cls.append(c)",
            "+         prev_cls_holder[0] = prev_cls",
            "+         if OUT.dry_run:",
            "+             return False",
            "+         _start_task_clock(s)",
            "+         s[\"task_name\"] = name",
            "+         s.pop(\"task_cl\", None)",
            "+         # kept until a start that reaches Perforce has looked at it (an expired login or --no-cl must not leak it)",
            "+         s.pop(\"previous_task_cl\", None)",
            "+         if prev_cls:",
            "+             s[\"previous_task_cls\"] = prev_cls[:20]",
            "+         return True",
            "+ ",
            "+     session = _update_session(p, _start_mut)",
            "+     previous = previous_holder[0]",
            "+     previous_cls = prev_cls_holder[0]",
            "      if not OUT.dry_run:",
            "-         _start_task_clock(session)",
            "-         session[\"task_name\"] = name",
            "          if overlay_on(p):",
            "              append_activity(p, {\"kind\": \"start\", \"what\": _plain(name, 160)})",
            "-         session.pop(\"task_cl\", None)",
            "-         # kept until a start that reaches Perforce has looked at it (an expired login or --no-cl must not leak it)",
            "-         session.pop(\"previous_task_cl\", None)",
            "-         if previous_cls:",
            "-             session[\"previous_task_cls\"] = previous_cls[:20]",
            "-         save_session(p, session)",
            "+         _prune_local_scratch(p)",
            "      data = {\"task\": name, \"started\": session.get(\"task_started\") if not OUT.dry_run else None,",
            "              \"vcs\": project_vcs_kind(p)}"
        ],
        [
            "                  if not known:",
            "                      unresolved.append(cl)       # p4 could not tell: look again at the next start",
            "-             session = load_session(p)",
            "-             session.pop(\"previous_task_cl\", None)",
            "-             if unresolved:",
            "-                 session[\"previous_task_cls\"] = unresolved",
            "-             else:",
            "-                 session.pop(\"previous_task_cls\", None)",
            "-             save_session(p, session)",
            "+             def _save_prev_cls(s):",
            "+                 s.pop(\"previous_task_cl\", None)",
            "+                 if unresolved:",
            "+                     s[\"previous_task_cls\"] = unresolved",
            "+                 else:",
            "+                     s.pop(\"previous_task_cls\", None)",
            "+                 return True",
            "+             _update_session(p, _save_prev_cls)",
            "          if state == \"ok\" and a.no_cl and not OUT.dry_run:",
            "              out.append(\"Perforce login valid; no task changelist (--no-cl).\")"
        ],
        [
            "  ",
            "  ",
            "- def _report_markdown(project, ctx, probe=None):",
            "+ def _report_markdown(project, ctx, probe=None, checks=None, checks_err=None):",
            "      redact = _redactor(project)",
            "      state = _report_state(project)"
        ],
        [
            "          lines.append(\"None.\")",
            "      lines += [\"\", \"## Health (uak doctor)\"]",
            "-     try:",
            "-         checks = doctor_checks(ctx)",
            "+     if checks_err is not None:",
            "+         lines.append(\"- doctor could not run: %s\" % redact(checks_err))",
            "+     elif checks is not None:",
            "          lines += [\"- %s: %s\" % (c[\"name\"], c[\"status\"]) for c in checks]",
            "-     except Exception as exc:  # noqa: BLE001 - the report must still be written",
            "-         lines.append(\"- doctor could not run: %s\" % redact(type(exc).__name__))",
            "+     else:",
            "+         try:",
            "+             checks = doctor_checks(ctx)",
            "+             lines += [\"- %s: %s\" % (c[\"name\"], c[\"status\"]) for c in checks]",
            "+         except Exception as exc:  # noqa: BLE001 - the report must still be written",
            "+             lines.append(\"- doctor could not run: %s\" % redact(type(exc).__name__))",
            "      rec = load_session(project).get(\"graph_selftest\")",
            "      lines += [\"\", \"## Graph plugin self-test\","
        ],
        [
            "                         EXIT_USAGE, hint='uak problems --add \"short title\" --kind missed-link --text \"what happened, why\"')",
            "      p = ctx.project()",
            "+     lock_path = os.path.join(p.local_dir, PROBLEMS_LOCK_FILE)",
            "      if a.add is not None:",
            "          title = \" \".join(str(a.add).split())"
        ],
        [
            "          if a.kind not in REPORT_KINDS:",
            "              raise UakError(\"--kind must be one of %s\" % \", \".join(REPORT_KINDS), EXIT_USAGE)",
            "-         # above every number in the file and every number already reported, even after the file was emptied",
            "-         number = max([n for n, _t, _x in _feedback_items(p)] + [int(_report_state(p).get(\"last_item\") or 0)]) + 1",
            "          path = os.path.join(p.local_dir, FEEDBACK_FILE)",
            "-         if not OUT.dry_run:",
            "-             ensure_dir(p.local_dir)",
            "-             with open(path, \"a\", encoding=\"utf-8\") as f:",
            "-                 f.write(\"### %d. %s\\n- Kind: %s\\n- Added: %s (kit %s)\\n\\n%s\\n\\n\" % (",
            "-                     number, title, a.kind, iso_now(), UAK_VERSION, _no_headings(text[:4000])))",
            "-         OUT.text(\"Filed item %d for the next kit problems file: %s\" % (number, title))",
            "+         if OUT.dry_run:",
            "+             number = max([n for n, _t, _x in _feedback_items(p)] + [int(_report_state(p).get(\"last_item\") or 0)]) + 1",
            "+         else:",
            "+             with _LocalLock(lock_path, timeout=10.0):",
            "+                 # above every number in the file and every number already reported, even after the file was emptied",
            "+                 number = max([n for n, _t, _x in _feedback_items(p)] +",
            "+                              [int(_report_state(p).get(\"last_item\") or 0)]) + 1",
            "+                 ensure_dir(p.local_dir)",
            "+                 with open(path, \"a\", encoding=\"utf-8\") as f:",
            "+                     f.write(\"### %d. %s\\n- Kind: %s\\n- Added: %s (kit %s)\\n\\n%s\\n\\n\" % (",
            "+                         number, title, a.kind, iso_now(), UAK_VERSION, _no_headings(text[:4000])))",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"added\": True, \"dry_run\": OUT.dry_run, \"number\": number,",
            "+                         \"title\": title, \"kind\": a.kind, \"file\": path})",
            "+         else:",
            "+             OUT.text(\"Filed item %d for the next kit problems file: %s\" % (number, title))",
            "          return EXIT_OK",
            "+     # Run slow probe and doctor checks OUTSIDE problems.lock (also avoids nesting problems.lock -> session.lock).",
            "      probe = None if a.show else report_scan_probe(p)",
            "-     text, items, groups = _report_markdown(p, ctx, probe)",
            "+     checks, checks_err = None, None",
            "+     try:",
            "+         checks = doctor_checks(ctx)",
            "+     except Exception as exc:  # noqa: BLE001 - the report must still be written",
            "+         checks_err = type(exc).__name__",
            "      if a.show or OUT.dry_run:",
            "-         OUT.text(text.rstrip())",
            "+         text, items, groups = _report_markdown(p, ctx, probe, checks=checks, checks_err=checks_err)",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"written\": False, \"dry_run\": OUT.dry_run, \"show\": bool(a.show),",
            "+                         \"items\": len(items), \"error_groups\": len(groups), \"markdown\": text.rstrip()})",
            "+         else:",
            "+             OUT.text(text.rstrip())",
            "          return EXIT_OK",
            "-     out_dir = os.path.join(p.local_dir, \"problems\")",
            "-     ensure_dir(out_dir)",
            "-     base = os.path.join(out_dir, \"kit-problems-%s\" % time.strftime(\"%Y%m%d\"))",
            "-     path, n = base + \".md\", 2",
            "-     while os.path.exists(path):",
            "-         path = \"%s-%d.md\" % (base, n)",
            "-         n += 1",
            "-     with open(path, \"w\", encoding=\"utf-8\") as f:",
            "-         f.write(text)",
            "-     state = _report_state(p)",
            "-     state[\"groups\"] = sorted(set(state.get(\"groups\") or []) | set(groups))",
            "-     state[\"last_item\"] = max([int(state.get(\"last_item\") or 0)] + [it[0] for it in items])",
            "-     state[\"stamp\"] = iso_now()",
            "-     write_json_atomic(os.path.join(p.local_dir, REPORT_STATE_FILE), state)",
            "+     with _LocalLock(lock_path, timeout=10.0):",
            "+         text, items, groups = _report_markdown(p, ctx, probe, checks=checks, checks_err=checks_err)",
            "+         out_dir = os.path.join(p.local_dir, \"problems\")",
            "+         ensure_dir(out_dir)",
            "+         base = os.path.join(out_dir, \"kit-problems-%s\" % time.strftime(\"%Y%m%d\"))",
            "+         path, n = base + \".md\", 2",
            "+         while os.path.exists(path):",
            "+             path = \"%s-%d.md\" % (base, n)",
            "+             n += 1",
            "+         with open(path, \"w\", encoding=\"utf-8\") as f:",
            "+             f.write(text)",
            "+         state = _report_state(p)",
            "+         state[\"groups\"] = sorted(set(state.get(\"groups\") or []) | set(groups))",
            "+         state[\"last_item\"] = max([int(state.get(\"last_item\") or 0)] + [it[0] for it in items])",
            "+         state[\"stamp\"] = iso_now()",
            "+         write_json_atomic(os.path.join(p.local_dir, REPORT_STATE_FILE), state)",
            "+         left = unreported_counts(p)[0]",
            "+     if a.json:",
            "+         OUT.result({\"ok\": True, \"written\": True, \"file\": path, \"items\": len(items),",
            "+                     \"error_groups\": len(groups), \"remaining_error_groups\": left})",
            "+         return EXIT_OK",
            "      OUT.text(\"Kit problems written: %s\" % path)",
            "      OUT.text(\"Read the items at the top, then give the file to the kit maintainer (the session that updates \"",
            "               \"AgentKit). It holds %d new item(s) and %d new error group(s).\" % (len(items), len(groups)))",
            "-     left = unreported_counts(p)[0]",
            "      if left:",
            "          OUT.text(\"%d more error group(s) did not fit: run `uak problems` again after you pass this one on.\" % left)"
        ],
        [
            "      if OUT.dry_run:",
            "          OUT.info(\"(dry run: would search %s)\" % path)",
            "+         if a.json:",
            "+             OUT.result({\"ok\": True, \"dry_run\": True, \"file\": path, \"pattern\": a.pattern})",
            "          return EXIT_OK",
            "      if not os.path.isfile(path):"
        ],
        [
            "  ",
            "  ",
            "- def build_parser():",
            "+ def _argv_wants_json(argv):",
            "+     \"\"\"True when `argv` requests --json output for a non-hook command (and not -h/--help/--version).\"\"\"",
            "+     args = list(argv or ())",
            "+     if any(tok in (\"-h\", \"--help\", \"--version\") for tok in args):",
            "+         return False",
            "+     if \"--json\" not in args:",
            "+         return False",
            "+     sub = None",
            "+     for tok in args:",
            "+         if tok == \"--\":",
            "+             break",
            "+         if not tok.startswith(\"-\"):",
            "+             sub = tok",
            "+             break",
            "+     return sub != \"hook\"",
            "+ ",
            "+ ",
            "+ class _UakParser(argparse.ArgumentParser):",
            "+     def __init__(self, *args, **kwargs):",
            "+         self._json_errors = bool(kwargs.pop(\"json_errors\", False))",
            "+         argparse.ArgumentParser.__init__(self, *args, **kwargs)",
            "+ ",
            "+     def error(self, message):",
            "+         if self._json_errors:",
            "+             sys.stderr.write(\"%s: error: %s\\n\" % (self.prog, message))",
            "+             print(json.dumps({\"ok\": False, \"error\": message, \"exit_code\": EXIT_USAGE}, indent=2, sort_keys=True))",
            "+             self.exit(EXIT_USAGE)",
            "+         argparse.ArgumentParser.error(self, message)",
            "+ ",
            "+ ",
            "+ def build_parser(json_errors=False):",
            "      # allow_abbrev=False: `--rest --tas` must not mean `--restore --task`, which the hooks' ask rules would miss",
            "-     ap = argparse.ArgumentParser(prog=\"uak\", description=\"UE AgentKit: build, test and run this Unreal project.\",",
            "-                                  allow_abbrev=False)",
            "+     ap = _UakParser(prog=\"uak\", description=\"UE AgentKit: build, test and run this Unreal project.\",",
            "+                     allow_abbrev=False, json_errors=json_errors)",
            "      ap.add_argument(\"--version\", action=\"version\", version=\"uak %s\" % UAK_VERSION)",
            "      _common(ap, False)",
            "-     sp = ap.add_subparsers(dest=\"command\", metavar=\"COMMAND\")",
            "+     sp = ap.add_subparsers(dest=\"command\", metavar=\"COMMAND\", parser_class=_UakParser)",
            "  ",
            "      def add(name, func, help_text):",
            "-         p = sp.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)",
            "+         p = sp.add_parser(name, help=help_text, description=help_text, allow_abbrev=False,",
            "+                           json_errors=json_errors and name != \"hook\")",
            "          _common(p, True)",
            "          p.set_defaults(func=func)"
        ],
        [
            "      if argv and argv[0] == \"_job\":",
            "          return job_runner(argv[1] if len(argv) > 1 else \"\")",
            "-     parser = build_parser()",
            "+     parser = build_parser(json_errors=_argv_wants_json(argv))",
            "      args = parser.parse_args(argv)",
            "      OUT.dry_run = bool(getattr(args, \"dry_run\", False)) or os.environ.get(\"UAK_DRY_RUN\", \"\") not in (\"\", \"0\")",
            "      OUT.json_mode = bool(getattr(args, \"json\", False)) or getattr(args, \"command\", None) == \"mcp-proxy\"",
            "      if not getattr(args, \"command\", None):",
            "-         parser.print_help()",
            "+         if getattr(args, \"json\", False):",
            "+             OUT.result({\"ok\": False, \"error\": \"no command given\", \"exit_code\": EXIT_USAGE})",
            "+         else:",
            "+             parser.print_help()",
            "          return EXIT_USAGE",
            "      ctx = Context(args)"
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
