"""Checks for the 5.4 third-round text fixes (worktree r3tx):
- an --under answer covers only its folder, `incomplete:` line or not (finding 7);
- OLDNAME in its most exact form, a bare member name is no proof, /Script/<Module>.<OldName> for a renamed class or
  struct, hits from before the change still count (8, 1);
- a target marked `assets: not checked` proves nothing at the gate (9);
- the reviewer's Blocker test matches the gate: no `warning:`, a line per child tag (10);
- the timeout is --max-seconds plus 2 minutes (11); the time budget follows the answer's own hint line (12);
- the touched-files list has an `impact partial:` line (13); MAINTAINING step 5 reads only this kit's items (19);
- the release docs: README title, command list, upgrade note; CHANGELOG labels, gate, More rules, first runs (14-18);
- the runtime still prints what the text names (labels, hint lines), and the forms the text recommends work on the
  fixture: Class::Member against an unrelated redirect, /Script/<Module>.<OldName> after a class rename.

Usage: python3 -I -B tools/test54_r3tx.py <src_tree>
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed.
"""
import importlib.util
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
DIST = testpaths.DOCS
FAILS = []


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mk = load("make_impact_fixtures_r3tx", os.path.join(HERE, "make_impact_fixtures.py"))
WORK = testpaths.work_dir("test54_r3tx_")


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else "\n     " + str(detail)[:1500]))
    if not cond:
        FAILS.append(name)


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def src(*parts):
    return read(SRC, "content", *parts)


def flat(text):
    return re.sub(r"\s+", " ", text)


# ------------------------------------------------------------------------------------------------ text sources
def t_skill():
    s = src("skills", "uak-impact", "SKILL.md")
    read_part = s.split("## Read the answer", 1)[1].split("\n## ", 1)[0]
    first = [l for l in read_part.splitlines() if l.startswith("- A first line")][0]
    check("7 skill: any --under answer is partial (it covers only its folder)",
          "and so does any `--under` answer (it covers only its folder)" in first
          and '"none found by name" never means "no asset hit"' in first, first)
    check("12 skill: for the time budget, do what the `not reached` or `not searched` line says",
          "For the time budget, do what the text answer's `not reached` or `not searched` line says" in first
          and "run the same command again" not in first, first)
    check("12 skill: targets it did not check still go in separate calls",
          "give targets it did not check in separate calls" in first, first)
    run = s.split("## Run it", 1)[1].split("\n## ", 1)[0]
    check("11 skill: timeout of N seconds plus 2 minutes (3 minutes by default), no fixed 3-minute timeout",
          "give the command a timeout of N seconds plus 2 minutes (3 minutes by default)" in run
          and "3-minute timeout" not in s, run)
    ren = s.split("## Renames and removals", 1)[1].split("\n## ", 1)[0]
    last = [l for l in ren.splitlines() if l.startswith("- After you add a redirect")][0]
    check("8 skill: OLDNAME in its most exact form (Class::OldMember, EEnum::OldValue)",
          "OLDNAME is the old name in its most exact form: `Class::OldMember` (`EEnum::OldValue`)" in last, last)
    check("1 skill: a class or struct is /Script/<Module>.<OldName>, prefix dropped as in the redirect line",
          "`/Script/<Module>.<OldName>` for a class or struct (prefix dropped, as in the redirect line)" in last, last)
    check("8 skill: a bare member name proves nothing", "A bare member name proves nothing" in last, last)
    check("9 skill: a target marked `assets: not checked` proves nothing either: run it alone",
          "nor does a target marked `assets: not checked` (run it alone)" in last, last)
    check("1 skill: asset hits from before the change still count",
          "Asset hits from before the change still count." in last, last)
    check("skill keeps the plain-redirect and no-warning test",
          "lists it as a plain `redirect line` and shows no `warning:`" in last, last)


def _num_step(section, n):
    m = re.search(r"(?ms)^%d\. .*?(?=\n\d+\. |\n## |\Z)" % n, section)
    return m.group(0) if m else ""


def t_director():
    d = src("roles", "director.md")
    brief = d.split("## Before you brief", 1)[1].split("\n## ", 1)[0]
    step1 = _num_step(brief, 1)
    check("7 director: an --under answer is partial too, neither counts as 'no asset hit'",
          "and so is any `--under` answer (it covers only its folder): neither counts as \"no asset hit\"" in step1,
          step1)
    check("12 director: the time budget follows the answer's `not reached` or `not searched` line",
          "For the time budget, do what the answer's `not reached` or `not searched` line says" in step1
          and "run the same command again first" not in step1, step1)
    check("11 director: no fixed 3-minute timeout, the skill has the timeout",
          "3-minute" not in d and "the labels and the timeout)" in step1, step1)
    check("13 director: what was not read goes into the Affected group as `impact partial:`",
          "put what the line says was not read in the Affected group (`impact partial:`)" in step1, step1)
    gate = d.split("## Final verification gate", 1)[1].split("\n## ", 1)[0]
    g1 = _num_step(gate, 1)
    check("1 director gate: an asset hit before or after the change counts",
          "has any asset hit, before or after the change," in g1, g1)
    check("8 director gate: OLDNAME in its most exact form, from the skill",
          "`{{ paths.uak }} impact OLDNAME` (its most exact form, `uak-impact` skill)" in g1, g1)
    check("7 director gate: a partial or --under answer is no proof of 'no asset hit'",
          "a partial or `--under` answer is no proof of \"no asset hit\"" in g1, g1)
    check("9 director gate: a target marked `assets: not checked` proves nothing: run it alone",
          "a target marked `assets: not checked` proves nothing: run it alone" in g1, g1)
    check("director gate keeps: plain redirect line, no warning, child tags",
          "must list that line as a plain `redirect line` and show no `warning:`" in g1
          and "a renamed parent tag needs a line for each child tag that assets name" in g1, g1)


def t_reviewer():
    r = src("roles", "code-reviewer.md")
    step4 = _num_step(r, 4)
    check("10 reviewer: the Blocker test needs a plain redirect line and no `warning:` (as the gate)",
          "lists it as a plain `redirect line` and shows no `warning:`" in step4, step4)
    check("10 reviewer: a renamed parent tag needs a line for each child tag that assets name",
          "a renamed parent tag needs a line for each child tag that assets name" in step4, step4)
    check("8 reviewer: `impact OLDNAME` in its most exact form",
          "(`impact OLDNAME`, in its most exact form," in step4, step4)
    check("1 reviewer: asset hits before or after the change", "with asset hits (before or after the change)" in step4,
          step4)


def t_lists():
    t = src("skills", "report", "SKILL.md")        # 7.8: the report skill (touched-files-list until 7.7)
    aff = t.split("- **Affected:**", 1)[1].split("\n- **", 1)[0]
    check("13 the report: a partial answer ends the Affected group with `impact partial: WHAT WAS NOT READ`",
          "impact partial: WHAT WAS NOT READ" in aff and "a partial answer" in flat(aff), aff)
    rep = src("rules", "reporting.md")
    ess, det = rep.split("<!-- details -->", 1)
    check("13 reporting details name the partial line; the essentials do not change",
          '"impact partial: ..."' in det and "impact partial" not in ess)
    m = src("kit", "MAINTAINING.md")
    step5 = m.split("## Kit problems from projects", 1)[1].split("\n5. ", 1)[1].split("\n6. ", 1)[0]
    f5 = flat(step5)
    check("19 MAINTAINING step 5: only time-budget items filed under the report's kit (after a damage) point to the save",
          "time-budget items filed under the report's kit (their `(kit X)` matches its `Kit:` line)" in f5
          and "for a damaged cache, after its write time" in f5
          and "Older items say nothing about the save" in f5, step5)
    check("19 MAINTAINING step 5 keeps the r2 sentences",
          "'none yet', 'made by a different package reader' or 'damaged or unreadable'" in step5
          and "after two `uak impact` runs" in step5 and "'impact cache' line" in step5)
    check("15 MAINTAINING lists the README title among the version places",
          "The `README.md` title, the `QUICKSTART.md` footer and the `CHANGELOG.md` entry" in m)


# ------------------------------------------------------------------------------------------------ rendered
def _build(agents, link="none", vcs="none"):
    sys.path.insert(0, os.path.join(SRC, "src"))
    from agentkit import detect, profile, generate, adapters
    registry = adapters.load_registry()
    tpl = os.path.join(WORK, "template_copy")
    if not os.path.isdir(tpl):
        testpaths.copy_fixture(TEMPLATE, tpl)
    proj = detect.Project(os.path.join(tpl, "MyGame.uproject"), "game")
    det = detect.detect(proj, E57)
    det.vcs, det.vcs_root = vcs, (tpl if vcs != "none" else "")
    answers = profile.default_answers(det)
    answers.update({"editor_link": link, "editor_consent": link != "none", "agents": list(agents)})
    enabled = OrderedDict((a, registry[a]) for a in agents)
    meta = [OrderedDict([("id", a.id), ("name", a.name)]) for a in enabled.values()]
    facts = profile.build_facts(det, answers, meta)
    result = generate.build(det, answers, facts, enabled, None, strict=True)
    return dict((o.path, getattr(o, "content", "")) for o in result.outputs)


def t_rendered():
    try:
        outs = _build(["claude"], link="bridge")
    except Exception:  # noqa: BLE001
        import traceback
        check("the generator builds", False, traceback.format_exc())
        return
    skill = outs.get(".claude/skills/uak-impact/SKILL.md", "")
    director = outs.get("AgentKit/roles/director.md", "")
    reviewer = outs.get(".claude/agents/uak-code-reviewer.md", "")
    tfl = outs.get(".claude/skills/report/SKILL.md", "")
    check("rendered skill: OLDNAME line with the uak path filled in",
          "AgentKit/tools/uak impact OLDNAME` lists it as a plain `redirect line`" in skill
          and "`/Script/<Module>.<OldName>`" in skill and "{%" not in skill and "{{" not in skill)
    check("rendered director: gate and brief step with the new wording, no template left",
          "AgentKit/tools/uak impact OLDNAME` (its most exact form, `uak-impact` skill)" in director
          and "`impact partial:`" in director and "{%" not in director and "{{" not in director)
    check("rendered reviewer: the Blocker test names `warning:` and child tags",
          "shows no `warning:`" in reviewer and "each child tag that assets name" in reviewer)
    check("rendered report skill: the partial line", "impact partial: WHAT WAS NOT READ" in tfl)


# ------------------------------------------------------------------------------------------------ runtime agreement
def t_runtime_labels():
    u = read(UAK)
    check("12 the runtime prints the 'not reached in' and 'not searched in' hint lines the text names",
          '"not reached in %.0f s: %s.' in u and u.count('"not searched in %.0f s: %d text files.') >= 1)
    check("9 the runtime marks an unchecked target 'assets: not checked (time budget)'",
          '"  assets: not checked (time budget)"' in u)


def project(name):
    root = os.path.join(WORK, name)
    testpaths.copy_fixture(TEMPLATE, root)
    over = os.path.join(WORK, "_overlay")
    if not os.path.isdir(over):
        mk.build(over)
    for dirpath, _, files in os.walk(over):
        for f in files:
            if f == "README.md" and dirpath == over:
                continue
            s = os.path.join(dirpath, f)
            d = os.path.join(root, os.path.relpath(s, over))
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copy2(s, d)
    os.makedirs(os.path.join(root, "AgentKit", ".local"), exist_ok=True)
    return root


def impact(proj, *args):
    env = dict(os.environ, UAK_PROJECT_DIR=proj, UAK_OFFLINE="1")
    p = subprocess.run([sys.executable, "-I", "-B", UAK, "impact"] + list(args), cwd=proj, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    return p.returncode, p.stdout


def edit(path, old, new):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert old in text, (path, old)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace(old, new))


def add_ini(proj, line, section="[CoreRedirects]"):
    """Append a redirect to DefaultEngine.ini (UE reads [CoreRedirects] from the Engine files only)."""
    with open(os.path.join(proj, "Config", "DefaultEngine.ini"), "a", encoding="utf-8") as f:
        f.write("\n" + section + "\n" + line + "\n")


def plain(out):
    return [l for l in out.splitlines() if l.strip().startswith("redirect line:")]


def t_forms():
    # the scope is shown on an --under answer, which the text calls partial
    proj = project("under")
    rc, out = impact(proj, "Ability.Fire", "--under", "/Game/Maps")
    check("7 an --under answer names its folder on the coverage line",
          rc == 0 and "packages under /Game/Maps (" in out, out[-600:])

    # a property renamed, an unrelated class's redirect from a member of the same name: Class::Member is the proof
    proj = project("member")
    for rel in ("Source/MyGame/Public/MyCharacter.h", "Source/MyGame/Private/MyCharacter.cpp"):
        path = os.path.join(proj, rel)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(re.sub(r"\bHealth\b", "HitPoints", text))
    add_ini(proj, '+PropertyRedirects=(OldName="/Script/MyGame.Pickup.Health",NewName="/Script/MyGame.Pickup.Amount")')
    rc, out = impact(proj, "AMyCharacter::Health")
    check("8 Class::OldMember labels an unrelated class's redirect 'not from it' and warns",
          rc == 0 and "redirect line (not from it): Config/DefaultEngine.ini" in out and "Pickup.Health" in out
          and not any("Pickup.Health" in l for l in plain(out)) and "  warning: " in out, out[:1500])

    # a class renamed: /Script/<Module>.<OldName> finds its Blueprints and labels the redirect lines
    proj = project("klass")
    for rel in ("Source/MyGame/Public/MyCharacter.h", "Source/MyGame/Public/MyHero.h",
                "Source/MyGame/Private/MyCharacter.cpp"):
        path = os.path.join(proj, rel)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace("AMyCharacter", "AMyPawn"))
    rc, out = impact(proj, "/Script/MyGame.MyCharacter")
    check("1 /Script/MyGame.MyCharacter after the rename lists the Blueprint children, with no plain redirect line",
          rc == 0 and "/Game/Blueprints/BP_Hero: Blueprint child" in out and not plain(out), out[:1500])
    ini = os.path.join(proj, "Config", "DefaultEngine.ini")
    with open(ini, encoding="utf-8") as f:
        base = f.read()
    add_ini(proj, '+ClassRedirects=(OldName="/Script/MyGame.AMyCharacter",NewName="/Script/MyGame.AMyPawn")')
    rc, out = impact(proj, "/Script/MyGame.MyCharacter")
    check("1 /Script/MyGame.MyCharacter: a redirect written with the C++ prefix is no plain redirect line",
          rc == 0 and not plain(out), out[:1500])
    with open(ini, "w", encoding="utf-8") as f:
        f.write(base)
    add_ini(proj, '+ClassRedirects=(OldName="/Script/MyGame.MyCharacter",NewName="/Script/MyGame.MyPawn")')
    rc, out = impact(proj, "/Script/MyGame.MyCharacter")
    check("1 /Script/MyGame.MyCharacter: the right ClassRedirects line is a plain redirect line",
          rc == 0 and any("ClassRedirects" in l for l in plain(out)), out[:1500])


# ------------------------------------------------------------------------------------------------ release docs
def t_docs():
    version = re.search(r'VERSION = "([\d.]+)"', read(SRC, "src", "agentkit", "__init__.py")).group(1)
    readme, changelog, quick = read(DIST, "README.md"), read(DIST, "CHANGELOG.md"), read(DIST, "QUICKSTART.md")
    check("15 README title is the current version", readme.splitlines()[0] == "# UE AgentKit %s" % version,
          readme.splitlines()[0])
    check("QUICKSTART footer is the current version", "*Version %s*" % version in quick)
    row = [l for l in readme.splitlines() if l.startswith("| `AgentKit/tools/uak`")][0]
    listed = re.findall(r"`([a-z-]+)`", row.split("|")[2])
    u = read(UAK)
    missing = [c for c in listed if not re.search(r"\badd\(\s*\"%s\"," % re.escape(c), u)]
    check("15 README command list has impact and report, and every listed command exists in uak",
          "impact" in listed and "report" in listed and not missing, (listed, missing))
    up = readme.split("## Upgrade from", 1)[1].split("\n## ", 1)[0]
    # 7.1: 6.9 changed the plugin's C++ again, so "from 5.2 on no rebuild" was no longer true (bug check of 7.0)
    check("14 README upgrade: the full rebuild is for a project coming from 5.1 or earlier, and again for one "
          "coming from 6.8 or earlier (6.9 changed the plugin); from 6.9 on no rebuild",
          "Coming from 5.1 or earlier with the AgentKitGraph plugin" in up
          and "coming from 6.8 or earlier with the plugin, rebuild it the same way" in up
          and "From 6.9 or later no rebuild is needed" in up
          and "an upgrade from 5.2 or later needs no rebuild" not in up
          and "If you use the AgentKitGraph plugin, close the editor" not in up, up)
    check("18 README upgrade: filling the impact cache may take several runs, each saying incomplete:",
          "may take several runs, each answer saying `incomplete:`, until it holds every package" in up
          and "reads every asset once" not in up, up)
    sec = changelog.split("## 5.4\n", 1)[1].split("\n## ", 1)[0]      # the 5.4 entry (later versions come first)
    check("18 CHANGELOG: no 'only the first run reads every package'; several runs may say incomplete:",
          "only the first run on a big project reads every package" not in sec
          and "filling it may take several runs, each answer saying `incomplete:`" in sec)
    check("16 CHANGELOG: bracketed redirect labels and the gate's plain line, no warning, child tags",
          "is a `redirect line (...)`, and the brackets say why" in sec
          and "lists as a plain `redirect line` with no `warning:`" in sec
          and "a renamed parent tag needs a line for each child tag that assets name" in sec
          and "labels `redirect line` (a `redirect line (not from it)` does not count" not in sec)
    check("16 CHANGELOG: the warning covers child tags and classes Source no longer declares",
          "(or its child tags), or derive from a class that Source no longer declares" in sec)
    check("17 CHANGELOG: the More rules sentence is general",
          "In some setups, some rule summaries move under \"More rules\"" in sec
          and "Blueprint-only single-player setups" not in sec)
    check("14 CHANGELOG and README agree that the plugins' code did not change",
          "Neither plugin's code changed: no rebuild is needed after this update" in sec)


def t_p4_submit_format():
    p4_rule = src("rules", "vcs-perforce.md")
    ess, det = p4_rule.split("<!-- details -->", 1)
    check("p4 submit format: vcs-perforce description mentions changelist descriptions",
          "changelist descriptions" in p4_rule.splitlines()[3], p4_rule.splitlines()[:6])
    check("p4 submit format: Essentials summarizes format and no-agent/no-user rule",
          "Submission description format below" in ess and "`What:`" in ess and "`How verified:`" in ess
          and "plain `- ` dashes" in ess and "never mention agents, AgentKit, roles or the user" in ess, ess)
    check("p4 submit format: Details replaces old Stacking fix example and defines Submission description",
          "### Submission description" in det and "[Inventory] Stacking fix" not in det
          and "Never run `p4 submit` without explicit confirmation" in det, det[:1200])
    sub = det.split("### Submission description", 1)[1].split("\n### ", 1)[0]
    ex_match = re.search(r"```text\n(.*?)\n```", sub, re.S)
    ex = ex_match.group(1) if ex_match else ""
    check("p4 submit format: example has summary, What:, How verified:, plain dashes, no agent/owner mentions",
          bool(ex) and "\nWhat:\n  - " in ex and "\nHow verified:\n  - " in ex and "•" not in ex
          and not re.search(r"\b(agent|agents|agentkit|uak|director|human|owner|claude|codex|cursor|antigravity)\b",
                            ex, re.I)
          and "as requested" not in ex.lower(), ex)

    outs_p4 = _build(["claude"], link="bridge", vcs="perforce")
    r_p4 = outs_p4.get("AgentKit/rules/vcs-perforce.md", "")
    r_dir = outs_p4.get("AgentKit/roles/director.md", "")
    r_task = outs_p4.get(".claude/skills/uak-task/SKILL.md", "")
    r_dig = outs_p4.get("AgentKit/tools/digest.md", "")
    r_guide = outs_p4.get("AGENTS.md", "")
    check("p4 submit format: rendered vcs-perforce.md has full format and no leftover templates",
          "### Submission description" in r_p4 and "AgentKit/.local/change.txt" in r_p4
          and "{{" not in r_p4 and "{%" not in r_p4)
    check("p4 submit format: rendered director, uak-task and digest point to vcs-perforce.md format",
          "Submission description format in `AgentKit/rules/vcs-perforce.md`" in r_dir
          and "AgentKit/rules/vcs-perforce.md` (\"Submission description\"" in r_task
          and "Format its hand-over description per `AgentKit/rules/vcs-perforce.md`" in r_dig
          and all("{{" not in t and "{%" not in t for t in (r_dir, r_task, r_dig)))
    check("p4 submit format: Perforce AGENTS.md stays within ROOT_BUDGET with expanded specialists",
          len(r_guide.encode("utf-8")) <= 11700 and "- `uak-gameplay-engineer`: " in r_guide
          and ("changelist descriptions in this Perforce workspace." in r_guide
               or "Changelist descriptions follow the Submission description format" in r_guide),
          (len(r_guide.encode("utf-8")), [l for l in r_guide.splitlines() if "perforce" in l.lower() or "changelist" in l.lower()]))

    outs_none = _build(["claude"], link="bridge", vcs="none")
    check("p4 submit format: non-Perforce director and digest omit Perforce changelist description lines",
          "Submission description format" not in outs_none.get("AgentKit/roles/director.md", "")
          and "hand-over description" not in outs_none.get("AgentKit/tools/digest.md", ""))

    u_src = read(UAK)
    check("p4 submit format: uak.py no longer embeds AgentKit/agents placeholder in changelists",
          "UE AgentKit task changelist" not in u_src and '["AgentKit task"]' not in u_src)
    uak_mod = load("uak_p4_submit_test", UAK)
    tpl = "Change:\tnew\n\nClient:\tws\n\nDescription:\n\t<enter>\n\nFiles:\n\t//depot/A.h\t# edit\n"
    spec_named = uak_mod._changelist_spec(tpl, "Player key rebinding")
    spec_blank = uak_mod._changelist_spec(tpl, "   ")
    check("p4 submit format: _changelist_spec writes clean descriptions with no AgentKit/agent text",
          "\tPlayer key rebinding" in spec_named and "\tPending changes" in spec_blank
          and "Files:" not in spec_named
          and not re.search(r"agentkit|agent", spec_named + spec_blank, re.I),
          (spec_named, spec_blank))


def t_vcs_and_plan_formats():
    forbid = re.compile(r"\b(agent|agents|agentkit|uak|director|human|owner|claude|codex|cursor|antigravity)\b", re.I)

    # ---- git commit & PR descriptions ----
    git_rule = src("rules", "vcs-git.md")
    g_ess, g_det = git_rule.split("<!-- details -->", 1)
    check("git format: vcs-git description mentions commit/PR descriptions",
          "commit/PR descriptions" in git_rule.splitlines()[3], git_rule.splitlines()[:6])
    check("git format: Essentials summarizes format and no-agent/no-user/no-attribution rule",
          "`What:`" in g_ess and "`How verified:`" in g_ess and "plain `- ` dashes" in g_ess
          and "never mention agents, AgentKit, roles, the user or AI attribution footers" in g_ess, g_ess)
    check("git format: Details defines Commit description and Pull request description with local commit file",
          "### Commit description" in g_det and "### Pull request description" in g_det
          and "git commit -F {{ paths.agentkit }}.local/commit.txt" in g_det
          and "Co-Authored-By:" in g_det and "Never run `git commit` or `git push` without explicit confirmation" in g_det,
          g_det[:1500])
    g_commit_sec = g_det.split("### Commit description", 1)[1].split("\n### ", 1)[0]
    g_pr_sec = g_det.split("### Pull request description", 1)[1].split("\n### ", 1)[0]
    g_ex = (re.search(r"```text\n(.*?)\n```", g_commit_sec, re.S) or [None, ""])[1]
    g_pr = (re.search(r"```markdown\n(.*?)\n```", g_pr_sec, re.S) or [None, ""])[1]
    check("git format: commit example has subject, blank line, What:, How verified:, plain dashes, no agent/owner/attribution",
          bool(g_ex) and "\n\nWhat:\n  - " in g_ex and "\nHow verified:\n  - " in g_ex and "•" not in g_ex
          and not forbid.search(g_ex) and "as requested" not in g_ex.lower() and "co-authored-by" not in g_ex.lower(),
          g_ex)
    check("git format: PR example has Summary, What, How verified, Notes for reviewers, no agent/owner/attribution",
          bool(g_pr) and "## Summary\n" in g_pr and "\n## What\n- " in g_pr and "\n## How verified\n- " in g_pr
          and "\n## Notes for reviewers\n- " in g_pr and not forbid.search(g_pr)
          and "as requested" not in g_pr.lower() and "co-authored-by" not in g_pr.lower(), g_pr)

    outs_git = _build(["claude"], link="bridge", vcs="git")
    rg_rule = outs_git.get("AgentKit/rules/vcs-git.md", "")
    rg_dir = outs_git.get("AgentKit/roles/director.md", "")
    rg_dig = outs_git.get("AgentKit/tools/digest.md", "")
    rg_guide = outs_git.get("AGENTS.md", "")
    check("git format: rendered vcs-git, director and digest carry commit/PR format and no leftover templates",
          "### Commit description" in rg_rule and "AgentKit/.local/commit.txt" in rg_rule
          and "Commit description and Pull request description formats in `AgentKit/rules/vcs-git.md`" in rg_dir
          and "Format commit messages and pull request descriptions per `AgentKit/rules/vcs-git.md`" in rg_dig
          and all("{{" not in t and "{%" not in t for t in (rg_rule, rg_dir, rg_dig)))
    check("git format: git AGENTS.md stays within ROOT_BUDGET with expanded specialists",
          len(rg_guide.encode("utf-8")) <= 11700 and "- `uak-gameplay-engineer`: " in rg_guide,
          len(rg_guide.encode("utf-8")))

    # ---- Plastic SCM checkin comments ----
    pl_rule = src("rules", "vcs-plastic.md")
    p_ess, p_det = pl_rule.split("<!-- details -->", 1)
    check("plastic format: vcs-plastic description mentions checkin comments",
          "checkin comments" in pl_rule.splitlines()[3], pl_rule.splitlines()[:6])
    check("plastic format: Essentials summarizes Checkin description format and no-agent/no-user rule",
          "Checkin description format below" in p_ess and "`What:`" in p_ess and "`How verified:`" in p_ess
          and "plain `- ` dashes" in p_ess and "never mention agents, AgentKit, roles or the user" in p_ess, p_ess)
    check("plastic format: Details defines Checkin description with -commentsfile and cm mergerequest",
          "### Checkin description" in p_det
          and "cm checkin <paths> -commentsfile={{ paths.agentkit }}.local/checkin.txt" in p_det
          and "cm mergerequest" in p_det
          and "Never run `cm checkin` without explicit confirmation" in p_det, p_det[:1500])
    p_sec = p_det.split("### Checkin description", 1)[1].split("\n### ", 1)[0]
    p_ex = (re.search(r"```text\n(.*?)\n```", p_sec, re.S) or [None, ""])[1]
    check("plastic format: checkin example has summary, What:, How verified:, plain dashes, no agent/owner mentions",
          bool(p_ex) and "\nWhat:\n  - " in p_ex and "\nHow verified:\n  - " in p_ex and "•" not in p_ex
          and not forbid.search(p_ex) and "as requested" not in p_ex.lower(), p_ex)

    outs_pl = _build(["claude"], link="bridge", vcs="plastic")
    rp_rule = outs_pl.get("AgentKit/rules/vcs-plastic.md", "")
    rp_dir = outs_pl.get("AgentKit/roles/director.md", "")
    rp_dig = outs_pl.get("AgentKit/tools/digest.md", "")
    rp_guide = outs_pl.get("AGENTS.md", "")
    check("plastic format: rendered vcs-plastic, director and digest carry Checkin description format",
          "### Checkin description" in rp_rule and "AgentKit/.local/checkin.txt" in rp_rule
          and "Checkin description format in `AgentKit/rules/vcs-plastic.md`" in rp_dir
          and "Format checkin comments and merge requests per `AgentKit/rules/vcs-plastic.md`" in rp_dig
          and all("{{" not in t and "{%" not in t for t in (rp_rule, rp_dir, rp_dig)))
    check("plastic format: Plastic AGENTS.md stays within ROOT_BUDGET with expanded specialists",
          len(rp_guide.encode("utf-8")) <= 11700 and "- `uak-gameplay-engineer`: " in rp_guide,
          len(rp_guide.encode("utf-8")))

    outs_none = _build(["claude"], link="bridge", vcs="none")
    check("vcs formats: no-VCS director and digest omit git and Plastic format lines",
          "Commit description" not in outs_none.get("AgentKit/roles/director.md", "")
          and "Checkin description" not in outs_none.get("AgentKit/roles/director.md", "")
          and "commit messages" not in outs_none.get("AgentKit/tools/digest.md", "")
          and "checkin comments" not in outs_none.get("AgentKit/tools/digest.md", ""))

    # ---- Plan format (director.md + reporting.md + live uak.py parser) ----
    d_src = src("roles", "director.md")
    rep_src = src("rules", "reporting.md")
    check("plan format: director.md defines Plan format with exact overlay-compatible headings",
          "## Plan format (for the human's approval)" in d_src
          and all(h in d_src for h in ("# Plan:", "## Goal", "## Steps", "## Affected (not changed)",
                                       "## Verification", "## Risks and decisions", "## Revision notes")),
          d_src[:2000])
    check("plan format: reporting.md references Plan format in details without bloating Essentials",
          "fixed Plan format from `{{ paths.agentkit }}roles/director.md`" in rep_src.split("<!-- details -->", 1)[1]
          and "## Revision notes" in rep_src.split("<!-- details -->", 1)[1])
    check("plan format: rendered director and reporting carry Plan format with no leftover templates",
          "## Plan format (for the human's approval)" in rg_dir
          and "fixed Plan format from `AgentKit/roles/director.md`" in outs_git.get("AgentKit/rules/reporting.md", ""))

    uak_mod = load("uak_plan_format_test", UAK)
    sample_plan = (
        "# Plan: Player key rebinding\n\n"
        "## Goal\n"
        "Let players rebind keyboard and mouse controls in both menus.\n\n"
        "## Steps\n"
        "1. `gameplay-engineer`: Add keybind library - `Source/MyGame/Public/KeybindLib.h` (new), "
        "`Source/MyGame/Private/KeybindLib.cpp` (new).\n"
        "2. `build-tools-engineer`: Enable Enhanced Input user settings - `Config/DefaultInput.ini`.\n"
        "3. `code-reviewer`: Independent read-only review before the final gate.\n\n"
        "## Affected (not changed)\n"
        "- `/Game/UI/WBP_HUD` - references keybind library; compile at the gate.\n\n"
        "## Verification\n"
        "- 1. Run full build and MyGame.Keybinds.* tests.\n\n"
        "## Risks and decisions\n"
        "- Editor must be closed before building the new UCLASS.\n\n"
        "## Revision notes\n"
        "- Moved HUD hint update to step 2.\n"
    )
    steps = uak_mod.plan_steps(sample_plan, "/proj")
    report = uak_mod.plan_to_report(sample_plan, "/proj", "Player key rebinding")
    check("plan format: uak.py plan_steps extracts only the numbered steps under ## Steps",
          len(steps) == 3 and "gameplay-engineer" in steps[0] and "build-tools-engineer" in steps[1]
          and "code-reviewer" in steps[2]
          and not any("Revision" in s or "HUD hint" in s or "Editor must be closed" in s or "Run full build" in s
                      for s in steps), steps)
    check("plan format: uak.py plan_to_report marks (new) as will create, edits as will edit, and routes Affected",
          "will create | Source/MyGame/Public/KeybindLib.h" in report
          and "will edit | Config/DefaultInput.ini" in report
          and "Affected (not changed, checked)\nchecked | /Game/UI/WBP_HUD" in report, report)


def main():
    for t in (t_skill, t_director, t_reviewer, t_lists, t_rendered, t_runtime_labels, t_forms, t_docs,
              t_p4_submit_format, t_vcs_and_plan_formats):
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
