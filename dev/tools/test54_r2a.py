"""Checks for the 5.4 second-round review fixes in kit fault capture, `uak report`, uninstall and text (worktree r2a):
- the masked header opens a package the way the reader does (long-path prefix, shared open) (finding 1);
- a closed pipe during one large write (`uak logs --tail 3000 | head -1`) is not a kit fault (14);
- redaction of Windows error text: doubled backslashes and folder names with spaces (15);
- the project name inside CamelCase names when it ends in a capital (TLR, ProjectX) (16);
- a user name that is an ordinary word: the Director's text keeps the word, `where` stays the kit's own words (17);
- setup --uninstall keeps the kit reports and filed items in AgentKit/.backup/kit-problems-<time>/ (18);
- hosts without skills get .agents/skills, which the root AGENTS.md names (26);
- text: TITLE and TEXT in words (20, 22), MAINTAINING step 5 (19), the no-link compile step (25).

Usage: python3 -I -B tools/test54_r2a.py <src_tree>
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed.
"""
import contextlib
import errno
import glob
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(HERE)            # testpaths.py sits next to this script (appended: the standard library wins)
import testpaths  # noqa: E402
FIXTURES = testpaths.FIXTURES
SRC = testpaths.src_tree(sys.argv)
UAK = os.path.join(SRC, "content", "runtime", "uak.py")
TEMPLATE = os.path.join(FIXTURES, "proj_template")
E57 = os.path.join(FIXTURES, "UE_5.7")
FAILS = []


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


uak = load("uak_under_test_r2a", UAK)
WORK = testpaths.work_dir("test54_r2a_")


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else "\n     " + str(detail)[:1500]))
    if not cond:
        FAILS.append(name)


def project(name):
    root = os.path.join(WORK, name)
    testpaths.copy_fixture(TEMPLATE, root)
    os.makedirs(os.path.join(root, "AgentKit", ".local"), exist_ok=True)
    return root


def local(proj, name):
    return os.path.join(proj, "AgentKit", ".local", name)


def write(path, text, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, encoding="utf-8") as f:
        f.write(text)


@contextlib.contextmanager
def environ(values):
    saved = dict(os.environ)
    os.environ.update(values)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


@contextlib.contextmanager
def inproc(proj, env=None):
    """uak.main in this process with UAK_PROJECT_DIR=proj; yields (stdout, stderr) buffers."""
    with environ(dict({"UAK_PROJECT_DIR": proj, "UAK_OFFLINE": "1"}, **(env or {}))):
        uak._UPLUGIN_INDEX.clear()
        out, err = io.StringIO(), io.StringIO()
        old = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = out, err
        try:
            yield out, err
        finally:
            sys.stdout, sys.stderr = old


def uak_main(proj, *args, **kw):
    with inproc(proj, kw.get("env")) as (out, err):
        rc = uak.main(list(args))
    return rc, out.getvalue(), err.getvalue()


class Proj(object):
    def __init__(self, d, name):
        self.dir, self.name = d, name


# ------------------------------------------------------------------------------------------------ 1: masked header
def t_masked_long_path():
    real = os.path.join(WORK, "short.uasset")
    with open(real, "wb") as f:
        f.write(b"\xc1\x83\x2a\x9e" + b"\x01\x00\x00\x00" * 200)
    deep = "D:\\P4\\Studio\\Main\\Game\\Content\\Marketplace\\" + "Pack\\" * 50 + "BP_Something.uasset"
    seen = []
    old_long, old_open = uak._impact_long_path, uak._impact_open

    def long_path(p):
        seen.append(("long", p))
        return real if p == deep else p         # the prefixed path is the one that opens on Windows

    def opener(p):
        seen.append(("open", p))
        return open(p, "rb")
    uak._impact_long_path, uak._impact_open = long_path, opener
    try:
        out = uak._masked_header(deep)
    finally:
        uak._impact_long_path, uak._impact_open = old_long, old_open
    check("1 the masked header goes through the long-path prefix and the reader's shared open",
          out.startswith("c1 83 2a 9e 01 00") and ("long", deep) in seen and ("open", real) in seen, (out[:80], seen))
    check("1 a package that cannot be opened still reads '(unreadable)'",
          uak._masked_header(os.path.join(WORK, "missing.uasset")) == "(unreadable)")


# ------------------------------------------------------------------------------------------------ 14: broken pipe
def _piped(proj, args, both=False):
    env = dict(os.environ, UAK_PROJECT_DIR=proj, UAK_OFFLINE="1")
    redirect = " 2>&1" if both else ""
    p = subprocess.run(["bash", "-c", '"$0" -I -B "$1" %s%s | head -1 > /dev/null; echo "rc=${PIPESTATUS[0]}" >&2'
                        % (args, redirect), sys.executable, UAK], env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    e = p.stderr.decode("utf-8", "replace")
    m = re.search(r"rc=(\d+)", e)
    return (int(m.group(1)) if m else None), e


def t_broken_pipe_large():
    proj = project("bigpipe")
    line = "[2026.11.09-10.00.00:000][  0]LogTemp: Display: a long enough log line to fill the pipe quickly %05d"
    write(os.path.join(proj, "Saved", "Logs", "MyGame.log"), "\n".join(line % i for i in range(3000)) + "\n")
    runs = [_piped(proj, "logs --tail 3000") for _ in range(3)]
    check("14 `uak logs --tail 3000 | head -1` (one 300 KB write): exit 141, no traceback, nothing recorded",
          all(rc == 141 for rc, _e in runs) and not any("Traceback" in e or "Exception ignored" in e for _rc, e in runs)
          and not os.path.exists(local(proj, "uak-errors.jsonl")), runs)
    runs = [_piped(proj, "logs --tail 3000", both=True) for _ in range(2)]
    check("14 the same with 2>&1: exit 141 (not 120), nothing recorded",
          all(rc == 141 for rc, _e in runs) and not os.path.exists(local(proj, "uak-errors.jsonl")), runs)
    for i in range(30):
        uak_main(proj, "problems", "--add", "item %d" % i, "--kind", "bug", "--text", ("word " * 700).strip())
    rc, e = _piped(proj, "problems --show")
    check("14 `uak problems --show | head -1` on a 100 KB report: exit 141, nothing recorded",
          rc == 141 and "Traceback" not in e and not os.path.exists(local(proj, "uak-errors.jsonl")), (rc, e))
    proj2 = project("pipe_kitfault")
    old_cmd = uak.cmd_touched

    def boom(ctx, args):
        raise OSError(errno.EPIPE, "Broken pipe")    # not from a write of uak's own output
    uak.cmd_touched = boom
    try:
        try:
            uak_main(proj2, "touched")
            raised = False
        except OSError:
            raised = True
    finally:
        uak.cmd_touched = old_cmd
    check("14 an EPIPE raised by a command itself (not an output write) is still recorded as a kit fault",
          raised and os.path.isfile(local(proj2, "uak-errors.jsonl")), raised)


# ------------------------------------------------------------------------------------------------ 15-17: redaction
def t_redact_windows():
    env = {"HOME": "C:\\Users\\John Smith", "USERNAME": "jsmith", "USER": "jsmith", "COMPUTERNAME": "WS-0042",
           "UAK_OFFLINE": "1", "P4USER": "", "P4CLIENT": "", "P4PORT": ""}
    with environ(env):
        pdir = "D:\\P4\\Project Nightfall Main"
        r = uak._redactor(Proj(pdir, "NF"))
        src = pdir + "\\AgentKit\\.local\\session.json.tmp1234"
        dst = pdir + "\\Content\\Maps\\Boss Arena\\L_Boss.umap"
        msgs = [str(OSError(13, "Access is denied", src, None, dst)),
                "session.json not writable: " + str(OSError(32, "The process cannot access the file", src)),
                str(OSError(2, "No such file", "C:\\Users\\John Smith\\AppData\\Local\\Temp\\x y.txt")),
                str(OSError(2, "No such file", "E:\\Shared Drive\\Studio Stuff\\a b.txt"))]
        msgs.append(json.loads(json.dumps(msgs[0])))
        words = ["Nightfall", "Main", "Arena", "Smith", "Shared", "Drive", "Studio", "Stuff", "x y", "a b", "P4"]
        leaks = [(m, r(m, True)) for m in msgs if any(w in r(m, True) for w in words)]
        check("15 Windows error text (repr paths, doubled backslashes, spaces): no folder word leaks", not leaks, leaks)
        m0 = r(msgs[0], True)
        check("15 a quoted path under the project folder reads '<project><path>'",
              m0.count("'<project><path>'") == 2, m0)
        plain = r("see %s\\Config\\DefaultGame.ini and D:/P4/Project Nightfall Main/Source/X.cpp" % pdir)
        check("15 the native and forward-slash spellings are still replaced in the Director's text",
              "Nightfall" not in plain and plain.count("<project>") == 2, plain)
        keep = ["KeyError: 'x'", "can't open 'abc' here", "ValueError: bad value 'Game.Foo'"]
        changed = [(t, r(t, True)) for t in keep if r(t, True) != t]
        check("15 quoted text that is not an absolute path stays in machine text", not changed, changed)


def t_redact_camel():
    with environ({"UAK_OFFLINE": "1", "USERNAME": "jsmith", "USER": "jsmith", "COMPUTERNAME": "WS-0042"}):
        r = uak._redactor(Proj("/srv/x/TLR", "TLR"))
        line = "ATLRCharacter, UTLRGameInstance, TLREditor, TLRGame, TLRUI, ATLRHUD, KeyError: 'ATLRCharacter', TLR"
        out = r(line, True)
        check("16 a project name ending in a capital (TLR) is replaced inside CamelCase names", "TLR" not in out, out)
        r = uak._redactor(Proj("/srv/x/ProjectX", "ProjectX"))
        out = r("UProjectXGameInstance, AProjectXCharacter, ProjectXEditor, ProjectX")
        check("16 ProjectX: every CamelCase use is replaced", "ProjectX" not in out, out)
        r = uak._redactor(Proj("/srv/x/Max", "Max"))
        keep = "uak impact --max-seconds 45; the Maximum was MAXIMUM; maximal"
        check("16 a project called Max leaves --max-seconds, Maximum and MAXIMUM alone", r(keep) == keep, r(keep))
        r = uak._redactor(Proj("/srv/x/Game2", "Game2"))
        keep = "Gameplay tags; timeout"
        check("16 a project called Game2 leaves Gameplay alone", r(keep) == keep and "Game2Editor" not in
              r("Game2Editor"), (r(keep), r("Game2Editor")))


def t_redact_user_words():
    with environ({"UAK_OFFLINE": "1", "USERNAME": "Will", "USER": "Will", "COMPUTERNAME": "WILL-PC",
                  "P4USER": "", "P4CLIENT": "", "P4PORT": ""}):
        r = uak._redactor(Proj("/srv/x/MyGame", "MyGame"))
        t = "The hook will ask before a Perforce revert"
        check("17 an account named Will: the Director's 'the hook will ask' stays", r(t) == t, r(t))
        out = r("Will asked twice; mail will@studio.com")
        check("17 the Director's text: the name as spelled and an e-mail address are still replaced",
              out == "<user> asked twice; mail <user>@studio.com", out)
        out = r("Client 'nf_ws' can only be used from host 'will-pc'. user will has no access", True)
        check("17 machine text still replaces the name in any case", "will" not in out.lower().replace("<", " "),
              out)
    proj = project("where")
    frames = ["main:1", "cmd_test:2", "run:3"]
    write(local(proj, "uak-errors.jsonl"), json.dumps({
        "t": "2026-11-09T10:00:00", "uak": "5.4", "command": "test", "type": "KeyError", "message": "'x'",
        "frames": frames, "key": uak._error_group_key("KeyError", frames, "'x'")}) + "\n")
    write(local(proj, "hooks.log"), "2026-11-09T10:00:00 pre-tool claude: KeyError: 'y' [uak 5.4 at decide:1]\n")
    rc, show, err = uak_main(proj, "problems", "--show", env={"USERNAME": "test", "USER": "test"})
    check("17 a user named test: an error group still says 'in uak test'", "; in uak test)" in show, show[-900:])
    rc, show, err = uak_main(proj, "problems", "--show", env={"USERNAME": "claude", "USER": "claude"})
    check("17 a user named claude: a hook group still says 'in hook pre-tool claude'",
          "; in hook pre-tool claude)" in show, show[-900:])


# ------------------------------------------------------------------------------------------------ 26: skills folder
def _build(agents, link="none"):
    sys.path.insert(0, os.path.join(SRC, "src"))
    from agentkit import detect, profile, generate, adapters
    registry = adapters.load_registry()
    tpl = os.path.join(WORK, "template_copy")
    if not os.path.isdir(tpl):
        testpaths.copy_fixture(TEMPLATE, tpl)
    proj = detect.Project(os.path.join(tpl, "MyGame.uproject"), "game")
    det = detect.detect(proj, E57)
    det.vcs, det.vcs_root = "none", ""
    answers = profile.default_answers(det)
    answers.update({"editor_link": link, "editor_consent": link != "none", "agents": list(agents)})
    enabled = OrderedDict((a, registry[a]) for a in agents)
    meta = [OrderedDict([("id", a.id), ("name", a.name)]) for a in enabled.values()]
    facts = profile.build_facts(det, answers, meta)
    result = generate.build(det, answers, facts, enabled, None, strict=True)
    return dict((o.path, getattr(o, "content", "")) for o in result.outputs)


def t_skills_folder():
    try:
        cases = {"aider": _build(["aider"]), "continue": _build(["continue"]),
                 "jetbrains-ai": _build(["jetbrains-ai"]), "claude,aider": _build(["claude", "aider"]),
                 "claude": _build(["claude"])}
    except Exception as exc:  # noqa: BLE001
        import traceback
        check("26 the generator builds", False, traceback.format_exc())
        return
    bad = []
    for name, outs in cases.items():
        index = ".agents/skills/<name>/SKILL.md" in outs.get("AGENTS.md", "")
        has = ".agents/skills/uak-impact/SKILL.md" in outs and ".agents/skills/report/SKILL.md" in outs
        if index != has:
            bad.append((name, index, has))
    check("26 the root AGENTS.md names .agents/skills exactly when setup writes it (aider, continue, jetbrains-ai, "
          "claude+aider, claude)", not bad, bad)
    check("26 claude+aider: the skills are in both .claude/skills and .agents/skills; claude alone: only .claude",
          ".claude/skills/uak-impact/SKILL.md" in cases["claude,aider"] and ".agents/skills/uak-impact/SKILL.md"
          in cases["claude,aider"] and not any(p.startswith(".agents/skills/") for p in cases["claude"]))
    rendered = cases["aider"].get("AgentKit/roles/director.md", "")
    check("25 no editor link: gate step 3 says the headless compile needs PythonScriptPlugin and what to do without it",
          "PythonScriptPlugin" in rendered and "not enabled" in rendered
          and '"not compiled"' in rendered and "human to compile" in rendered,
          rendered[:200])
    bridge = _build(["claude"], link="bridge").get("AgentKit/roles/director.md", "")
    check("25 with an editor link the caveat is not there", bridge and "PythonScriptPlugin" not in bridge)


# ------------------------------------------------------------------------------------------------ 18 (+26, 20/22): setup
def _run(cwd, args, stdin=None, env=None):
    p = subprocess.run(args, cwd=cwd, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       env=dict(os.environ, UAK_OFFLINE="1", **(env or {})))
    return p.returncode, p.stdout.decode("utf-8", "replace")


def t_setup_uninstall():
    bundle = os.path.join(WORK, "setup.cmd")
    rc, out = _run(WORK, [sys.executable, "-I", os.path.join(HERE, "bundle.py"), SRC, bundle, "--no-record"])
    if rc != 0:
        check("18 the bundle builds", False, out)
        return
    proj = os.path.join(WORK, "setup_proj")
    testpaths.copy_fixture(TEMPLATE, proj)
    shutil.copy2(bundle, os.path.join(proj, "ue_agentkit_setup.cmd"))
    setup = [sys.executable, "-I", "-X", "utf8", "ue_agentkit_setup.cmd", "--engine", E57, "--yes"]
    rc, out = _run(proj, setup + ["--agents", "claude,aider", "--editor-link", "none"])
    check("18 setup with claude and aider", rc == 0, out[-1500:])
    if rc != 0:
        return
    check("26 setup with aider writes .agents/skills, which AGENTS.md names",
          os.path.isfile(os.path.join(proj, ".agents", "skills", "uak-impact", "SKILL.md"))
          and ".agents/skills/<name>/SKILL.md" in open(os.path.join(proj, "AGENTS.md"), encoding="utf-8").read())
    u = [sys.executable, "-I", "-B", os.path.join(proj, "AgentKit", "tools", "uak.py")]

    def hook(command):
        payload = json.dumps({"session_id": "s1", "tool_name": "Bash", "tool_input": {"command": command}})
        return _run(proj, u + ["hook", "pre-tool", "--agent", "claude"], stdin=payload.encode("utf-8"))[1].strip()
    words = ('AgentKit/tools/uak problems --add "Hook asked before a Perforce submit" --kind bug --text "The hook asked '
             'before a push to the remote and a Perforce revert; the human allowed both."')
    check("20/22 a filing written as the Director's text says (commands in words) passes the hook", hook(words) == "",
          hook(words))
    cmdline = 'AgentKit/tools/uak problems --add "hook asked on p4 revert" --kind bug --text "x"'
    check("20/22 a title with a tool name before its verb still asks (why TITLE is in the rule)",
          '"ask"' in hook(cmdline), hook(cmdline))
    _run(proj, u + ["problems", "--add", "first", "--kind", "bug", "--text", "one"])
    rc, out = _run(proj, u + ["problems"])
    reports = glob.glob(os.path.join(proj, "AgentKit", ".local", "problems", "kit-problems-*.md"))
    _run(proj, u + ["problems", "--add", "second, not reported", "--kind", "bug", "--text", "two"])
    frames = ["main:1", "cmd_logs:2", "text:3"]
    write(local(proj, "uak-errors.jsonl"), json.dumps({
        "t": "2026-11-09T10:00:00", "uak": "5.4", "command": "logs", "type": "KeyError", "message": "'x'",
        "frames": frames, "key": uak._error_group_key("KeyError", frames, "'x'")}) + "\n")
    rc, out = _run(proj, setup + ["--uninstall", "--yes"])     # 7.1: no terminal here, so --yes (else nothing is removed)
    kept = glob.glob(os.path.join(proj, "AgentKit", ".backup", "kit-problems-*"))
    names = sorted(os.listdir(kept[0])) if kept else []
    check("18 uninstall moves the kit report and the filed items to AgentKit/.backup/kit-problems-<time>/",
          rc == 0 and len(reports) == 1 and len(kept) == 1 and os.path.basename(reports[0]) in names
          and "kit-feedback.md" in names and not os.path.exists(os.path.join(proj, "AgentKit", ".local")),
          (rc, reports, kept, names, out[-1200:]))
    feedback = open(os.path.join(kept[0], "kit-feedback.md"), encoding="utf-8").read() if kept else ""
    check("18 the unreported filed item is in the kept kit-feedback.md", "second, not reported" in feedback, feedback)
    check("18 the closing lines name the folder and the error group that was not kept",
          "Kit problems files and filed kit problems were moved to AgentKit/.backup/kit-problems-" in out
          and "1 kit error group(s) not yet in a kit problems file were removed with AgentKit/.local/." in out,
          out[-1200:])
    check("26 uninstall removes the .agents/skills copies", not os.path.exists(os.path.join(proj, ".agents", "skills")))
    rc, out = _run(proj, setup + ["--agents", "claude", "--editor-link", "none"])
    check("18 a setup after the uninstall works and leaves the kept reports alone",
          rc == 0 and kept and sorted(os.listdir(kept[0])) == names, (rc, out[-800:]))
    proj2 = os.path.join(WORK, "setup_proj2")
    testpaths.copy_fixture(TEMPLATE, proj2)
    shutil.copy2(bundle, os.path.join(proj2, "ue_agentkit_setup.cmd"))
    rc, out = _run(proj2, setup + ["--agents", "claude", "--editor-link", "none"])
    rc, out = _run(proj2, setup + ["--uninstall", "--yes"])     # 7.1: no terminal here, so --yes (else nothing is removed)
    check("18 an uninstall with no reports says nothing about them and makes no kit-problems folder",
          rc == 0 and "Kit problems files" not in out and "kit error group" not in out
          and not glob.glob(os.path.join(proj2, "AgentKit", ".backup", "kit-problems-*")), out[-800:])


def t_uninstall_question():
    sys.path.insert(0, os.path.join(SRC, "src"))
    from agentkit import cli
    proj = project("question")
    tools = os.path.join(proj, "AgentKit", "tools")
    os.makedirs(tools)
    shutil.copy2(UAK, os.path.join(tools, "uak.py"))
    write(os.path.join(proj, "AgentKit", "project.json"), json.dumps({"project": {"name": "MyGame"}}))

    class Obj(object):
        pass
    said = []
    s = Obj()
    s.state, s.project, s.console = Obj(), Obj(), Obj()
    s.state.dir, s.project.dir = os.path.join(proj, "AgentKit"), proj
    s.console.say = said.append
    s.kit_report_waiting = lambda: cli.Session.kit_report_waiting(s)
    prompter = Obj()
    prompter.yesno = lambda q, default: False
    a = cli.Session.uninstall_question(s, prompter, "Remove?")
    quiet = list(said)
    write(local(proj, "kit-feedback.md"), "### 1. t\n- Kind: bug\n- Added: 2026-11-09T10:00:00 (kit 5.4)\n\nx\n")
    b = cli.Session.uninstall_question(s, prompter, "Remove?")
    check("18 the interactive uninstall question says 'Kit problems recorded' first only while something waits",
          a is False and b is False and not quiet and len(said) == 1 and said[0].startswith("Kit problems recorded: run")
          and "problems` first" in said[0], said)
    check("18 kit_report_counts reads the project's own rule", cli.Session.kit_report_counts(s) == (0, 1),
          cli.Session.kit_report_counts(s))


# ------------------------------------------------------------------------------------------------ text
def t_text():
    director = open(os.path.join(SRC, "content", "roles", "director.md"), encoding="utf-8").read()
    kit = director.split("## Kit problems", 1)[1].split("\n## ", 1)[0]
    check("20/22 director Kit problems: TITLE and TEXT in words, no tool name before its verb",
          "TITLE" in kit and "TEXT" in kit and "describe commands in words" in kit and "backticks" in kit
          and all(v in kit for v in ("p4", "git", "cm")) and "verb" in kit, kit[-900:])
    doctor = open(os.path.join(SRC, "content", "roles", "kit-doctor.md"), encoding="utf-8").read()
    check("20/22 kit-doctor's upstream items name commands in words, in the title too",
          "name commands in words in the title too" in doctor)
    maint = open(os.path.join(SRC, "content", "kit", "MAINTAINING.md"), encoding="utf-8").read()
    step5 = maint.split("## Kit problems from projects", 1)[1].split("\n5. ", 1)[1].split("\n6. ", 1)[0]
    check("19 MAINTAINING step 5: a missing, other-reader or damaged cache asks for a new report after two runs",
          "'none yet', 'made by a different package reader' or 'damaged or unreadable'" in step5
          and "after two `uak impact` runs" in step5 and "'impact cache' line" in step5, step5)


def main():
    for t in (t_masked_long_path, t_broken_pipe_large, t_redact_windows, t_redact_camel, t_redact_user_words,
              t_skills_folder, t_setup_uninstall, t_uninstall_question, t_text):
        try:
            t()
        except Exception:  # noqa: BLE001
            import traceback
            check("%s ran" % t.__name__, False, traceback.format_exc())
    if FAILS:
        print("work folder kept: %s" % WORK)
    else:
        shutil.rmtree(WORK, ignore_errors=True)
    print("FAILURES: %d" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
