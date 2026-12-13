"""Checks for the 5.4 review round 3 fixes in the runtime (worktree r3rt):
- 0: a package that names a tag and its child tags: the child tags are still checked against redirect lines;
- 1: a renamed class or struct with no Blueprint children: packages that name its reflected name and a project module
  are hedged name matches (data asset, placed instance, DataTable), never confirmed and never a warning on their own;
  an engine class of that name (a Blueprint derives from it) drops the guess; a /Script/<project module>.<Name> target
  with uses and no redirect line warns;
- 2: redirect lines in an ini file over 8 MB keep their labels (owner check, child tags);
- 3: the text-budget hint says 'Run again' only when the package reads before the text search took a real share;
- 4: redirect lines in a project config file UE does not read them from: 'redirect line (wrong file: UE does not read
  it)'; plugin configs are not checked;
- 5: --json keeps the redirect lines first when it caps the code lines;
- 6: the uninstall closing line says which kept files are redacted and that AgentKit/.backup/ is no longer ignored.

Usage: python3 -I -B tools/test54_r3rt.py <src_tree>
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed.
"""
import contextlib
import importlib.util
import io
import json
import os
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
UAK = os.path.join(SRC, "content", "runtime", "uak.py")
TEMPLATE = os.path.join(FIXTURES, "proj_template")
E57 = os.path.join(FIXTURES, "UE_5.7")
FAILS = []


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


uak = load("uak_under_test_r3rt", UAK)
mk = load("make_impact_fixtures_r3rt", os.path.join(HERE, "make_impact_fixtures.py"))
WORK = testpaths.work_dir("test54_r3rt_")

ENGINE_INI = "Config/DefaultEngine.ini"
GAME_INI = "Config/DefaultGame.ini"
TAGS_INI = "Config/DefaultGameplayTags.ini"
WRONG_FILE = "redirect line (wrong file: UE does not read it)"
WRONG_SECTION = "redirect line (wrong section: UE does not read it)"
TAG_SETTINGS = "[/Script/GameplayTags.GameplayTagsSettings]\n"


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else "\n     " + str(detail)[:1500]))
    if not cond:
        FAILS.append(name)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


def read(path):
    with open(path) as f:
        return f.read()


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
            src = os.path.join(dirpath, f)
            dst = os.path.join(root, os.path.relpath(src, over))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
    return root


def run(proj, *args):
    env = dict(os.environ, UAK_PROJECT_DIR=proj)
    p = subprocess.run([sys.executable, "-I", "-B", UAK, "impact"] + list(args), cwd=proj, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def run_json(proj, *args):
    rc, out, err = run(proj, *(list(args) + ["--json"]))
    try:
        return rc, json.loads(out)
    except ValueError:
        return rc, {"_raw": out[-1500:], "_err": err[-1500:]}


def target(data, k=0):
    return data.get("targets", [{}])[k] if data.get("targets") else {}


def codes(t):
    return [(c["label"], c["file"], c["line"]) for c in t.get("code", [])]


def labels(t, key="linked"):
    return dict((x["path"], x.get("label", "")) for x in t.get(key, []))


@contextlib.contextmanager
def inproc(proj):
    old_env = os.environ.get("UAK_PROJECT_DIR")
    os.environ["UAK_PROJECT_DIR"] = proj
    uak._UPLUGIN_INDEX.clear()
    out, err = io.StringIO(), io.StringIO()
    old = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = out, err
    try:
        yield out, err
    finally:
        sys.stdout, sys.stderr = old
        if old_env is None:
            os.environ.pop("UAK_PROJECT_DIR", None)
        else:
            os.environ["UAK_PROJECT_DIR"] = old_env


# ------------------------------------------------------------------------------------------------ 0 child tags
def t_child_tags():
    proj = project("tags")
    write(os.path.join(proj, "Content", "Abilities", "GA_Fire.uasset"), mk.package(
        ["/Game/Abilities/GA_Fire", "/Script/CoreUObject", "/Script/Engine", "None", "Object", "Package", "GA_Fire",
         "GameplayTag", "TagName", "Ability.Fire", "Ability.Fire.Secondary"]))
    parent = '+GameplayTagRedirects=(OldTagName="Ability.Fire",NewTagName="Ability.Attack")\n'
    primary = '+GameplayTagRedirects=(OldTagName="Ability.Fire.Primary",NewTagName="Ability.Attack.Primary")\n'
    second = '+GameplayTagRedirects=(OldTagName="Ability.Fire.Secondary",NewTagName="Ability.Attack.Secondary")\n'
    write(os.path.join(proj, TAGS_INI), TAG_SETTINGS + parent + primary)
    rc, data = run_json(proj, "Ability.Fire")
    t = target(data)
    w = t.get("warnings", [])
    check("0: a package naming the tag and an uncovered child tag gets the child-tag warning for that child",
          ("redirect line", TAGS_INI, 2) in codes(t) and len(w) == 1 and "child tags of Ability.Fire" in w[0]
          and "ability.fire.secondary" in w[0].lower() and "primary" not in w[0].lower(), (codes(t), w))
    check("0: ... and it is still listed as naming the tag", labels(t).get("/Game/Abilities/GA_Fire") ==
          "names the tag", labels(t))
    write(os.path.join(proj, TAGS_INI), TAG_SETTINGS + parent + primary + second)
    rc, data = run_json(proj, "Ability.Fire")
    check("0: with a line for that child too: no warning", not target(data).get("warnings"), target(data))


# ------------------------------------------------------------------------------------------------ 1 renamed types
def t_renamed_types():
    proj = project("renamed")
    write(os.path.join(proj, "Content", "Data", "DA_Sword.uasset"), mk.package(
        ["/Game/Data/DA_Sword", "/Script/CoreUObject", "/Script/Engine", "/Script/MyGame", "DA_Sword", "None",
         "Object", "Package", "WeaponData", "Default__WeaponData", "Damage"]))
    write(os.path.join(proj, "Content", "Maps", "Shop.umap"), mk.world(
        "/Game/Maps/Shop", extra=["/Script/MyGame", "Pickup", "Default__Pickup", "Pickup_1"]))
    # an engine class a project Blueprint derives from, and a package naming it with the project module
    write(os.path.join(proj, "Content", "Blueprints", "BP_Mesh.uasset"), mk.blueprint(
        "/Game/Blueprints/BP_Mesh", ("/Script/Engine", "StaticMeshComponent"), "/Script/Engine.StaticMeshComponent"))
    write(os.path.join(proj, "Content", "Blueprints", "BP_UsesMesh.uasset"), mk.blueprint(
        "/Game/Blueprints/BP_UsesMesh", ("/Script/MyGame", "MyCharacter"), "/Script/MyGame.MyCharacter",
        extra=["StaticMeshComponent", "WeaponData"]))
    hedge = "names %s and /Script/MyGame (uses it, if it was this project's type)"
    for cpp, path, name in (("UWeaponData", "/Game/Data/DA_Sword", "WeaponData"),
                            ("APickup", "/Game/Maps/Shop", "Pickup"),
                            ("FWeaponRow", "/Game/Data/DT_Weapons", "WeaponRow")):
        rc, data = run_json(proj, cpp)
        t = target(data)
        got = labels(t, "name_only")
        check("1: %s (renamed, not declared): %s is a hedged name match, not confirmed" % (cpp, path),
              rc == 0 and got.get(path) == hedge % name and path not in labels(t), (got, labels(t)))
        check("1: %s: the note says how they are found, and there is no warning on that alone" % cpp,
              any(n.startswith("if %s was this project's type, its data assets, placed instances and DataTables "
                               "are found only as name matches: packages that name %s and /Script/MyGame"
                               % (cpp, name)) for n in t.get("notes", [])) and not t.get("warnings"),
              (t.get("notes"), t.get("warnings")))
    rc, out, err = run(proj, "UWeaponData")
    check("1: text shows the hedged line under name matches", "  name matches, not confirmed: 2 packages" in out
          and "    /Game/Data/DA_Sword: " + hedge % "WeaponData" in out, out)
    rc, data = run_json(proj, "UStaticMeshComponent")
    t = target(data)
    check("1: an engine class a Blueprint derives from (StaticMeshComponent): no hedged matches, no note",
          not labels(t, "name_only") and not any("this project's type" in n for n in t.get("notes", []))
          and labels(t).get("/Game/Blueprints/BP_Mesh", "").startswith("Blueprint child"), t)
    rc, data = run_json(proj, "UWeaponData", "AMyCharacter")
    check("1: a declared class keeps its usual answer", not any("this project's type" in n for n in
                                                                target(data, 1).get("notes", [])), target(data, 1))
    # /Script/<project module>.<Name>: the module is the evidence, so its uses are confirmed and warn
    rc, data = run_json(proj, "/Script/MyGame.WeaponData")
    t = target(data)
    w = t.get("warnings", [])
    check("1: /Script/MyGame.WeaponData (not declared): DA_Sword is confirmed and the redirect warning appears",
          labels(t).get("/Game/Data/DA_Sword") == "uses the class (names it and its module)" and len(w) == 1
          and w[0].startswith("packages use WeaponData (module MyGame), which this project's Source does not "
                              "declare, and no redirect line has it as the old name"), (labels(t), w))
    write(os.path.join(proj, ENGINE_INI), read(os.path.join(TEMPLATE, ENGINE_INI)) + "\n[CoreRedirects]\n"
          '+ClassRedirects=(OldName="/Script/MyGame.WeaponData",NewName="/Script/MyGame.WeaponInfo")\n'
          '+StructRedirects=(OldName="/Script/MyGame.WeaponRow",NewName="/Script/MyGame.WeaponEntry")\n')
    rc, data = run_json(proj, "/Script/MyGame.WeaponData", "/Script/MyGame.WeaponRow")
    check("1: ... with its ClassRedirects / StructRedirects line in DefaultEngine.ini: no warning",
          not target(data, 0).get("warnings") and not target(data, 1).get("warnings")
          and ("redirect line", ENGINE_INI, 8) in codes(target(data, 0)), (codes(target(data, 0)), target(data, 1)))
    rc, data = run_json(proj, "/Script/Engine.StaticMeshComponent")
    check("1: /Script/Engine.StaticMeshComponent (an engine module): no warning", not target(data).get("warnings"),
          target(data))


# ------------------------------------------------------------------------------------------------ 2 big ini
def t_big_ini():
    proj = project("bigini")
    filler = "".join('+ClassRedirects=(OldName="/Script/MyGame.Filler%06d",NewName="/Script/MyGame.F%06d")\n'
                     % (k, k) for k in range(110000))
    write(os.path.join(proj, ENGINE_INI), read(os.path.join(TEMPLATE, ENGINE_INI)) + "[CoreRedirects]\n" + filler
          + '+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Health",NewName="/Script/MyGame.MyCharacter.HP")\n'
          + "[/Script/Engine.Engine]\n"
          + '+GameplayTagRedirects=(OldTagName="Ability.Fire",NewTagName="Ability.Attack")\n'
          + '+GameplayTagRedirects=(OldTagName="Ability.Fire.Primary",NewTagName="Ability.Attack.Primary")\n')
    size = os.path.getsize(os.path.join(proj, ENGINE_INI))
    rc, data = run_json(proj, "AMyCharacter::Health", "Ability.Fire", "--max-seconds", "120")
    t0, t1 = target(data, 0), target(data, 1)
    red = [c for c in codes(t0) if c[1] == ENGINE_INI]
    check("2: big ini (%d bytes): the property redirect past 8 MB is a plain 'redirect line', no warning" % size,
          size > uak.IMPACT_TEXT_MAX and red and red[0][0] == "redirect line" and not t0.get("warnings"),
          (red, t0.get("warnings")))
    check("2: big ini: the child tag's line there covers it (no child-tag warning)", not t1.get("warnings")
          and any(c[0] == "redirect line" and c[1] == ENGINE_INI for c in codes(t1)), (codes(t1), t1.get("warnings")))


# ------------------------------------------------------------------------------------------------ 3 text hint
def t_text_hint():
    proj = project("hint")
    for k in range(6):
        write(os.path.join(proj, "Data", "Big%d.csv" % k), "".join("Health,%d\n" % n for n in range(2000)))
    with inproc(proj) as (out, err):
        uak.main(["impact", "Health", "--max-seconds", "60"])              # the cache
    real_blocks, real_read = uak.ImpactRun.text_blocks, uak.ImpactRun.read_packages

    def slow_blocks(self, rel, path):
        time.sleep(0.15)
        return real_blocks(self, rel, path)

    def slow_read(self, deadline):
        if not getattr(self, "_slowed", False):
            self._slowed = True
            time.sleep(0.5)
        return real_read(self, deadline)
    hero = os.path.join(proj, "Content", "Blueprints", "BP_Hero.uasset")
    try:
        uak.ImpactRun.text_blocks = slow_blocks
        os.utime(hero, (time.time() + 5, time.time() + 5))                # an editor save: one package read now
        with inproc(proj) as (out, err):
            uak.main(["impact", "Health", "--max-seconds", "2"])
        text = out.getvalue()
        check("3: one package read now, a cut text search: only a larger --max-seconds helps",
              "1 read now" in text and "not searched in 2 s: " in text and "only a larger --max-seconds helps" in text
              and "Run again (the packages read now" not in text, text[-900:])
        uak.ImpactRun.read_packages = slow_read
        os.utime(hero, (time.time() + 10, time.time() + 10))
        with inproc(proj) as (out, err):
            uak.main(["impact", "Health", "--max-seconds", "2"])
        text = out.getvalue()
        check("3: package reads before the text search took a real share: Run again",
              "not searched in 2 s: " in text and "Run again (the packages read now are cached" in text, text[-900:])
    finally:
        uak.ImpactRun.text_blocks, uak.ImpactRun.read_packages = real_blocks, real_read


# ------------------------------------------------------------------------------------------------ 4 wrong file
def t_wrong_file():
    ok = uak._impact_redirect_file_read
    prop = '+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Health",NewName="/Script/MyGame.MyCharacter.V")'
    tag = '+GameplayTagRedirects=(OldTagName="Ability.Old",NewTagName="Ability.New")'
    tagged = '+TaggedPropertyRedirects=(ClassName="MyCharacter",OldPropertyName="Health",NewPropertyName="V")'
    check("4 unit: CoreRedirects keys: read from the Engine files, not DefaultGame/DefaultInput/DefaultGameplayTags or "
          "Config/Tags",
          ok(prop, "Config/DefaultEngine.ini") and ok(prop, "Config/Windows/WindowsEngine.ini")
          and not ok(prop, "Config/DefaultGame.ini") and not ok(prop, "Config/DefaultInput.ini")
          and not ok(prop, "Config/Windows/WindowsGame.ini") and not ok(prop, "Config/DefaultGameplayTags.ini")
          and not ok(prop, "Config/Tags/Abilities.ini"))
    check("4 unit: GameplayTagRedirects: read from DefaultGameplayTags.ini, Config/Tags and the Engine files, not "
          "DefaultGame.ini",
          ok(tag, "Config/DefaultGameplayTags.ini") and ok(tag, "Config/Tags/Abilities.ini")
          and ok(tag, "Config/DefaultEngine.ini") and not ok(tag, "Config/DefaultGame.ini")
          and not ok(tag, "Config/DefaultInput.ini"))
    check("4 unit: plugin configs, files named after something else and plugin projects ('') are not checked",
          ok(prop, "Plugins/GameFeatures/Feat/Config/DefaultFeat.ini") and ok(prop, "Plugins/X/Config/DefaultGame.ini")
          and ok(prop, "Config/DefaultMyPlugin.ini") and ok(prop, "") and ok(tag, "Config/DefaultMyPlugin.ini"))
    check("4 unit: older keys are not file-checked", ok(tagged, "Config/DefaultGame.ini"))
    lab = uak._impact_code_label
    check("4 unit: the label, and the section check before it; no config given: not checked",
          lab(GAME_INI, prop, "", "health", ".ini", {}, "CoreRedirects", GAME_INI) == WRONG_FILE
          and lab(GAME_INI, prop, "", "health", ".ini", {}, "Other", GAME_INI) == WRONG_SECTION
          and lab(GAME_INI, prop, "", "health", ".ini", {}, "CoreRedirects") == "redirect line"
          and lab(ENGINE_INI, prop, "", "health", ".ini", {}, "CoreRedirects", ENGINE_INI) == "redirect line"
          and lab(GAME_INI, prop, "", "v", ".ini", {}, "CoreRedirects", GAME_INI) == "redirect line (not from it)")
    labs = uak.IMPACT_CODE_LABELS
    check("4 unit: the label sits with the other bracketed redirect labels",
          WRONG_FILE in labs and labs.index(WRONG_FILE) == labs.index(WRONG_SECTION) + 1
          and labs.index(WRONG_FILE) < labs.index("redirect line (not from it)"), labs)

    proj = project("wrongfile")
    game = read(os.path.join(proj, GAME_INI))
    write(os.path.join(proj, GAME_INI), game.replace("[CoreRedirects]\n", "[CoreRedirects]\n" + prop + "\n"))
    rc, data = run_json(proj, "AMyCharacter::Health")
    t = target(data)
    check("4: a Health redirect under [CoreRedirects] in DefaultGame.ini is the wrong file, and the warning stays",
          (WRONG_FILE, GAME_INI, 5) in codes(t) and len(t.get("warnings", [])) == 1, (codes(t), t.get("warnings")))
    rc, out, err = run(proj, "AMyCharacter::Health")
    check("4: text shows the label", "    %s: %s:5: +PropertyRedirects=" % (WRONG_FILE, GAME_INI) in out, out)
    rc, data = run_json(proj, "Ability.Shoot")
    check("4: the fixture's GameplayTagRedirects line in DefaultGame.ini is the wrong file, and the warning stays",
          (WRONG_FILE, GAME_INI, 10) in codes(target(data)), codes(target(data)))
    write(os.path.join(proj, GAME_INI), game)
    write(os.path.join(proj, ENGINE_INI), read(os.path.join(TEMPLATE, ENGINE_INI)) + "\n[CoreRedirects]\n" + prop
          + "\n")
    rc, data = run_json(proj, "AMyCharacter::Health")
    t = target(data)
    check("4: the same line in DefaultEngine.ini counts", ("redirect line", ENGINE_INI, 8) in codes(t)
          and not t.get("warnings"), (codes(t), t.get("warnings")))
    write(os.path.join(proj, ENGINE_INI), read(os.path.join(TEMPLATE, ENGINE_INI)))
    feat = "Plugins/GameFeatures/Feat/Config/DefaultFeat.ini"
    write(os.path.join(proj, feat), "[CoreRedirects]\n" + prop + "\n")
    rc, data = run_json(proj, "AMyCharacter::Health")
    t = target(data)
    check("4: a plugin's own config is not file-checked", ("redirect line", feat, 2) in codes(t)
          and not t.get("warnings"), (codes(t), t.get("warnings")))
    os.remove(os.path.join(proj, feat))
    # a child tag's line in the wrong file does not cover it
    write(os.path.join(proj, TAGS_INI), TAG_SETTINGS +
          '+GameplayTagRedirects=(OldTagName="Ability.Fire",NewTagName="Ability.Attack")\n')
    write(os.path.join(proj, GAME_INI), game + "\n" + TAG_SETTINGS +
          '+GameplayTagRedirects=(OldTagName="Ability.Fire.Primary",NewTagName="Ability.Attack.Primary")\n')
    rc, data = run_json(proj, "Ability.Fire")
    w = target(data).get("warnings", [])
    check("4: a child tag's line in DefaultGame.ini does not cover it", len(w) == 1 and "Ability.Fire.Primary" in w[0],
          (codes(target(data)), w))
    write(os.path.join(proj, "Config", "Tags", "Abilities.ini"), TAG_SETTINGS +
          '+GameplayTagRedirects=(OldTagName="Ability.Fire.Primary",NewTagName="Ability.Attack.Primary")\n')
    rc, data = run_json(proj, "Ability.Fire")
    check("4: ... one in Config/Tags/ does", not target(data).get("warnings"), codes(target(data)))


# ------------------------------------------------------------------------------------------------ 5 json order
def t_json_order():
    proj = project("jsonorder")
    write(os.path.join(proj, "Data", "Balance.csv"), "".join("Row%d,Health,%d\n" % (k, k) for k in range(300)))
    feat = "Plugins/GameFeatures/Feat/Config/DefaultFeat.ini"
    write(os.path.join(proj, feat), '[CoreRedirects]\n+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Health",'
                                    'NewName="/Script/MyGame.MyCharacter.HP")\n')
    rc, data = run_json(proj, "AMyCharacter::Health")
    t = target(data)
    code = t.get("code", [])
    check("5: --json keeps the plugin's redirect line, first, when the 200 cap cuts the code lines",
          len(code) == uak.IMPACT_JSON_CAP and code and code[0]["label"] == "redirect line" and code[0]["file"] == feat
          and t.get("not_listed", {}).get("code") and not t.get("warnings"),
          (codes(t)[:4], t.get("not_listed"), t.get("warnings")))
    order = [uak.IMPACT_CODE_LABELS.index(c["label"]) for c in code]
    check("5: --json code lines follow the label order of the text answer", order == sorted(order), order[:20])


# ------------------------------------------------------------------------------------------------ 6 uninstall
def _run(cwd, args):
    p = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       env=dict(os.environ, UAK_OFFLINE="1"))
    return p.returncode, p.stdout.decode("utf-8", "replace")


def t_uninstall():
    bundle = os.path.join(WORK, "setup.cmd")
    rc, out = _run(WORK, [sys.executable, "-I", os.path.join(HERE, "bundle.py"), SRC, bundle, "--no-record"])
    if rc != 0:
        check("6 the bundle builds", False, out)
        return
    for vcs in ("git", ""):
        proj = os.path.join(WORK, "setup_" + (vcs or "none"))
        testpaths.copy_fixture(TEMPLATE, proj)
        if vcs:
            subprocess.run(["git", "init", "-q", proj], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        shutil.copy2(bundle, os.path.join(proj, "ue_agentkit_setup.cmd"))
        setup = [sys.executable, "-I", "-X", "utf8", "ue_agentkit_setup.cmd", "--engine", E57, "--yes"]
        rc, out = _run(proj, setup + ["--agents", "claude", "--editor-link", "none"])
        if rc != 0:
            check("6 setup (%s)" % (vcs or "no vcs"), False, out[-1500:])
            return
        u = [sys.executable, "-I", "-B", os.path.join(proj, "AgentKit", "tools", "uak.py")]
        _run(proj, u + ["problems", "--add", "first", "--kind", "bug", "--text", "one"])
        _run(proj, u + ["problems"])
        _run(proj, u + ["problems", "--add", "second", "--kind", "bug", "--text", "two"])
        rc, out = _run(proj, setup + ["--uninstall", "--yes"])     # 7.1: no terminal here, so --yes (else nothing is removed)
        line = [x for x in out.splitlines() if x.startswith("Kit problems files and filed kit problems were moved to")]
        line = line[0] if line else ""
        check("6 (%s): the closing line keeps its start and says which files are redacted" % (vcs or "no vcs"),
              rc == 0 and line.startswith("Kit problems files and filed kit problems were moved to AgentKit/.backup/"
                                          "kit-problems-")
              and "The kit-problems-*.md files are redacted: give them to the kit maintainer, or delete them." in line
              and "kit-feedback.md is the Director's own list and is not redacted: read it and remove project, path "
                  "and user details before you pass it on, or delete it." in line, out[-1500:])
        check("6 (%s): it says AgentKit/.backup/ is no longer ignored only when there is version control"
              % (vcs or "no vcs"), ("AgentKit/.backup/ is no longer ignored by version control" in line) == bool(vcs),
              line)


def main():
    print("uak under test: %s" % UAK)
    t0 = time.time()
    for fn in (t_child_tags, t_renamed_types, t_big_ini, t_text_hint, t_wrong_file, t_json_order, t_uninstall):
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
