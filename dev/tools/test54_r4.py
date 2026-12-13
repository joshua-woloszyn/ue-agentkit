"""Checks for the 5.4 review round 4 fixes in the runtime (worktree r4):
- 0: a type target (/Script/<Module>.<Name>, a hedged A/U/F name, a declared class): only a ClassRedirects or
  StructRedirects line (EnumRedirects for an enum) whose OldName is the bare reflected name or exactly
  /Script/<module>.<Name> in the type's module is a plain 'redirect line'; a member path of the same name, another
  module or another key is not, and the warnings stay;
- 1: GameplayTagRedirects: the tag settings section only in a GameplayTags file (or Config/Tags/), [/Script/Engine.Engine]
  only in an Engine file; the child-tag warning agrees with the label;
- 2: a member target: a redirect line from another /Script module, from a subclass only, or of another kind
  (FunctionRedirects for a property) is not a plain 'redirect line'; the declaring class and its parents are; unknown
  module or kind is not checked;
- 3: a child tag's own line in the parent tag's answer: 'redirect line (child tag: ...)' after the section and file
  checks, which still apply;
- 4: `uak report --kind/--text` without --add exits 2 and writes nothing.

Usage: python3 -I -B tools/test54_r4.py <src_tree>
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed.
"""
import importlib.util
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
FAILS = []


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


uak = load("uak_under_test_r4", UAK)
mk = load("make_impact_fixtures_r4", os.path.join(HERE, "make_impact_fixtures.py"))
WORK = testpaths.work_dir("test54_r4_")

ENGINE_INI = "Config/DefaultEngine.ini"
GAME_INI = "Config/DefaultGame.ini"
TAGS_INI = "Config/DefaultGameplayTags.ini"
TAG_SETTINGS = "[/Script/GameplayTags.GameplayTagsSettings]\n"
PLAIN = "redirect line"
NOT_FROM = "redirect line (not from it)"
WRONG_FILE = "redirect line (wrong file: UE does not read it)"
WRONG_SECTION = "redirect line (wrong section: UE does not read it)"
OTHER_MODULE = "redirect line (other module: UE does not match it)"
SUBCLASS = "redirect line (subclass only: UE does not apply it to the class itself)"
WRONG_KIND = "redirect line (wrong kind: UE does not match it)"
CHILD = "redirect line (child tag: the child-tag warning checks it)"
PREFIX = "redirect line (C++ prefix: UE does not match it)"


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
    env = dict(os.environ, UAK_PROJECT_DIR=proj, UAK_OFFLINE="1")
    p = subprocess.run([sys.executable, "-I", "-B", UAK] + list(args), cwd=proj, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def impact(proj, *targets):
    rc, out, err = run(proj, *(["impact"] + list(targets) + ["--json"]))
    try:
        return json.loads(out).get("targets", [])
    except ValueError:
        return [{"_raw": out[-1500:], "_err": err[-1500:]}]


def codes(t):
    return [(c["label"], c["file"], c["line"]) for c in t.get("code", [])]


def engine_ini(proj, lines, section="[CoreRedirects]"):
    """DefaultEngine.ini: the template's text, then the section and lines (line numbers from 8 on)."""
    write(os.path.join(proj, ENGINE_INI), read(os.path.join(TEMPLATE, ENGINE_INI)) + "\n%s\n%s\n" % (
        section, "\n".join(lines)))


def label_of(t, rel, n):
    got = [c[0] for c in codes(t) if c[1] == rel and c[2] == n]
    return got[0] if got else None


# ------------------------------------------------------------------------------------------------ 0 type targets
def t_type_targets():
    proj = project("types")
    # UInventoryComponent renamed to UBagComponent; AMyCharacter's member InventoryComponent renamed to BagComponent
    write(os.path.join(proj, "Source", "MyGame", "Public", "BagComponent.h"),
          '#pragma once\n#include "Components/ActorComponent.h"\n#include "BagComponent.generated.h"\nUCLASS()\n'
          'class MYGAME_API UBagComponent : public UActorComponent {\n\tGENERATED_BODY()\n};\n')
    header = os.path.join(proj, "Source", "MyGame", "Public", "MyCharacter.h")
    write(header, read(header).replace("\tUFUNCTION(Server", "\tUPROPERTY() UBagComponent* BagComponent;\n"
                                                         "\tUFUNCTION(Server"))
    write(os.path.join(proj, "Content", "Blueprints", "BP_Guard.uasset"), mk.blueprint(
        "/Game/Blueprints/BP_Guard", ("/Script/MyGame", "MyCharacter"), "/Script/MyGame.MyCharacter",
        extra=["InventoryComponent", "ObjectProperty"]))
    write(os.path.join(proj, "Content", "Maps", "Town.umap"), mk.world(
        "/Game/Maps/Town", extra=["/Script/MyGame", "InventoryComponent"]))
    write(os.path.join(proj, "Content", "Maps", "Field.umap"), mk.world(
        "/Game/Maps/Field", extra=["/Script/MyGame", "MyOldPickup"]))
    r3 = "packages use InventoryComponent (module MyGame), which this project's Source does not declare"

    engine_ini(proj, [])
    t = impact(proj, "/Script/MyGame.InventoryComponent")[0]
    check("0: no redirect line: /Script/MyGame.InventoryComponent warns (round-3 warning)",
          any(w.startswith(r3) for w in t.get("warnings", [])), (codes(t), t.get("warnings")))

    prop = '+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.InventoryComponent",' \
           'NewName="/Script/MyGame.MyCharacter.BagComponent")'
    engine_ini(proj, [prop])
    t, hedged, member, cls = impact(proj, "/Script/MyGame.InventoryComponent", "UInventoryComponent",
                                    "AMyCharacter::InventoryComponent", "AMyCharacter")
    check("0 repro: a PropertyRedirects line from MyCharacter.InventoryComponent is 'not from it' for "
          "/Script/MyGame.InventoryComponent, and the warning stays",
          label_of(t, ENGINE_INI, 8) == NOT_FROM and any(w.startswith(r3) for w in t.get("warnings", [])),
          (codes(t), t.get("warnings")))
    check("0: ... and for the hedged UInventoryComponent", label_of(hedged, ENGINE_INI, 8) == NOT_FROM, codes(hedged))
    check("0 control: ... while for AMyCharacter::InventoryComponent it is a plain 'redirect line' (no warning)",
          label_of(member, ENGINE_INI, 8) == PLAIN and not member.get("warnings"),
          (codes(member), member.get("warnings")))
    check("0: ... and for the class AMyCharacter it is no redirect (not from it)",
          label_of(cls, ENGINE_INI, 8) in (None, NOT_FROM), codes(cls))

    for line, name in (('+ClassRedirects=(OldName="/Script/MyGame.InventoryComponent",'
                        'NewName="/Script/MyGame.BagComponent")', "/Script/MyGame.InventoryComponent"),
                       ('+ClassRedirects=(OldName="InventoryComponent",NewName="/Script/MyGame.BagComponent")',
                        "bare InventoryComponent")):
        engine_ini(proj, [line])
        t, hedged = impact(proj, "/Script/MyGame.InventoryComponent", "UInventoryComponent")
        check("0 control: a ClassRedirects line from %s stays a plain 'redirect line', no warning" % name,
              label_of(t, ENGINE_INI, 8) == PLAIN and not t.get("warnings")
              and label_of(hedged, ENGINE_INI, 8) == PLAIN and not hedged.get("warnings"),
              (codes(t), t.get("warnings"), codes(hedged), hedged.get("warnings")))
    engine_ini(proj, ['+StructRedirects=(OldName="/Script/MyGame.InventoryComponent",'
                      'NewName="/Script/MyGame.BagComponent")'])
    t = impact(proj, "/Script/MyGame.InventoryComponent")[0]
    check("0 control: a StructRedirects line from it counts too (class or struct: not known which)",
          label_of(t, ENGINE_INI, 8) == PLAIN and not t.get("warnings"), codes(t))
    engine_ini(proj, ['+PropertyRedirects=(OldName="InventoryComponent",NewName="BagComponent")'])
    t, hedged = impact(proj, "/Script/MyGame.InventoryComponent", "UInventoryComponent")
    check("0: a PropertyRedirects line from the bare name is the wrong kind for the class, and the warning stays",
          label_of(t, ENGINE_INI, 8) == WRONG_KIND and label_of(hedged, ENGINE_INI, 8) == WRONG_KIND
          and any(w.startswith(r3) for w in t.get("warnings", [])), (codes(t), codes(hedged), t.get("warnings")))
    engine_ini(proj, ['+ClassRedirects=(OldName="/Script/MyGame.UInventoryComponent",'
                      'NewName="/Script/MyGame.BagComponent")'])
    hedged = impact(proj, "UInventoryComponent")[0]
    check("0: the hedged UInventoryComponent: a /Script/MyGame.UInventoryComponent line keeps the C++ prefix label",
          label_of(hedged, ENGINE_INI, 8) == PREFIX, codes(hedged))

    # the wrong module (the project name is not the module name)
    r3p = "packages use MyOldPickup (module MyGame), which this project's Source does not declare"
    engine_ini(proj, ['+ClassRedirects=(OldName="/Script/MyProject.MyOldPickup",NewName="/Script/MyGame.MyPickup")'])
    t = impact(proj, "/Script/MyGame.MyOldPickup")[0]
    check("0 repro: a ClassRedirects line from /Script/MyProject.MyOldPickup is another module for "
          "/Script/MyGame.MyOldPickup, and the warning stays",
          label_of(t, ENGINE_INI, 8) == OTHER_MODULE and any(w.startswith(r3p) for w in t.get("warnings", [])),
          (codes(t), t.get("warnings")))
    rc, out, err = run(proj, "impact", "/Script/MyGame.MyOldPickup")
    check("0: text shows the label", "    %s: %s:8: +ClassRedirects=" % (OTHER_MODULE, ENGINE_INI) in out, out)
    engine_ini(proj, ['+ClassRedirects=(OldName="/Script/MyGame.MyOldPickup",NewName="/Script/MyGame.MyPickup")'])
    t = impact(proj, "/Script/MyGame.MyOldPickup")[0]
    check("0 control: /Script/MyGame.MyOldPickup stays a plain 'redirect line', no warning",
          label_of(t, ENGINE_INI, 8) == PLAIN and not t.get("warnings"), (codes(t), t.get("warnings")))
    engine_ini(proj, ['+ClassRedirects=(OldName="MyOldPickup",NewName="/Script/MyGame.MyPickup")'])
    t = impact(proj, "/Script/MyGame.MyOldPickup")[0]
    check("0 control: the bare MyOldPickup stays a plain 'redirect line', no warning",
          label_of(t, ENGINE_INI, 8) == PLAIN and not t.get("warnings"), (codes(t), t.get("warnings")))
    engine_ini(proj, ['+ClassRedirects=(OldName="MyGame.MyOldPickup",NewName="/Script/MyGame.MyPickup")',
                      '+ClassRedirects=(OldName="/Script/MyGame.Sub.MyOldPickup",NewName="/Script/MyGame.MyPickup")'])
    t = impact(proj, "/Script/MyGame.MyOldPickup")[0]
    check("0: an OldName without /Script/ or with an extra segment is not from it",
          label_of(t, ENGINE_INI, 8) == NOT_FROM and label_of(t, ENGINE_INI, 9) == NOT_FROM and t.get("warnings"),
          codes(t))

    # a declared class: the same rule
    for line, want in (('+ClassRedirects=(OldName="/Script/MyGame.MyCharacter",NewName="/Script/MyGame.MyPawn")',
                        PLAIN),
                       ('+ClassRedirects=(OldName="/Script/Engine.MyCharacter",NewName="/Script/MyGame.MyPawn")',
                        OTHER_MODULE),
                       ('+PropertyRedirects=(OldName="MyCharacter",NewName="MyPawn")', WRONG_KIND),
                       ('+EnumRedirects=(OldName="/Script/MyGame.MyCharacter",NewName="/Script/MyGame.MyPawn")',
                        WRONG_KIND)):
        engine_ini(proj, [line])
        t = impact(proj, "AMyCharacter")[0]
        check("0: declared class AMyCharacter: %s -> %s" % (line.split("(")[0] + " " + line.split('"')[1], want),
              label_of(t, ENGINE_INI, 8) == want and bool(t.get("warnings")) == (want != PLAIN),
              (codes(t), t.get("warnings")))


# ------------------------------------------------------------------------------------------------ 1 tag file pairs
def t_tag_files():
    ok = uak._impact_redirect_file_read
    tag = '+GameplayTagRedirects=(OldTagName="Ability.Old",NewTagName="Ability.New")'
    settings, engine = "/Script/GameplayTags.GameplayTagsSettings", "/Script/Engine.Engine"
    check("1 unit: the tag settings section in an Engine file, [/Script/Engine.Engine] in a GameplayTags file or "
          "Config/Tags: not read",
          not ok(tag, ENGINE_INI, settings) and not ok(tag, TAGS_INI, engine)
          and not ok(tag, "Config/Windows/WindowsEngine.ini", settings)
          and not ok(tag, "Config/Tags/Abilities.ini", engine))
    check("1 unit: the right pairs are read; no section given: not paired",
          ok(tag, TAGS_INI, settings) and ok(tag, ENGINE_INI, engine) and ok(tag, "Config/Tags/Abilities.ini", settings)
          and ok(tag, "Config/Windows/WindowsGameplayTags.ini", settings) and ok(tag, ENGINE_INI)
          and ok(tag, TAGS_INI) and ok(tag, "Config/DefaultMyPlugin.ini", engine)
          and ok(tag, "Plugins/X/Config/DefaultEngine.ini", settings))
    lab = uak._impact_code_label
    check("1 unit: the label passes the section to the file check",
          lab(ENGINE_INI, tag, "", "ability.old", ".ini", {}, settings, ENGINE_INI) == WRONG_FILE
          and lab(TAGS_INI, tag, "", "ability.old", ".ini", {}, engine, TAGS_INI) == WRONG_FILE
          and lab(TAGS_INI, tag, "", "ability.old", ".ini", {}, settings, TAGS_INI) == PLAIN
          and lab(ENGINE_INI, tag, "", "ability.old", ".ini", {}, engine, ENGINE_INI) == PLAIN)

    proj = project("tagfiles")
    line = '+GameplayTagRedirects=(OldTagName="Ability.Fire.Primary",NewTagName="Ability.Fire.Main")'
    warn = "packages name Ability.Fire.Primary and no redirect line has it as the old name"
    engine_ini(proj, [line], TAG_SETTINGS.strip())
    t = impact(proj, "Ability.Fire.Primary")[0]
    check("1 repro: the tag settings section in DefaultEngine.ini: wrong file, and the warning stays",
          label_of(t, ENGINE_INI, 8) == WRONG_FILE and any(w.startswith(warn) for w in t.get("warnings", [])),
          (codes(t), t.get("warnings")))
    engine_ini(proj, [])
    write(os.path.join(proj, TAGS_INI), "[/Script/Engine.Engine]\n" + line + "\n")
    t = impact(proj, "Ability.Fire.Primary")[0]
    check("1 repro: [/Script/Engine.Engine] in DefaultGameplayTags.ini: wrong file, and the warning stays",
          label_of(t, TAGS_INI, 2) == WRONG_FILE and any(w.startswith(warn) for w in t.get("warnings", [])),
          (codes(t), t.get("warnings")))
    write(os.path.join(proj, TAGS_INI), TAG_SETTINGS + line + "\n")
    t = impact(proj, "Ability.Fire.Primary")[0]
    check("1 control: the tag settings section in DefaultGameplayTags.ini counts",
          label_of(t, TAGS_INI, 2) == PLAIN and not t.get("warnings"), (codes(t), t.get("warnings")))
    os.remove(os.path.join(proj, TAGS_INI))
    engine_ini(proj, [line], "[/Script/Engine.Engine]")
    t = impact(proj, "Ability.Fire.Primary")[0]
    check("1 control: [/Script/Engine.Engine] in DefaultEngine.ini (the old place) counts",
          label_of(t, ENGINE_INI, 8) == PLAIN and not t.get("warnings"), (codes(t), t.get("warnings")))
    # the child-tag warning agrees with the label
    engine_ini(proj, ['+GameplayTagRedirects=(OldTagName="Ability.Fire.Primary",NewTagName="Ability.Attack.Primary")'],
               TAG_SETTINGS.strip())
    write(os.path.join(proj, TAGS_INI), TAG_SETTINGS
          + '+GameplayTagRedirects=(OldTagName="Ability.Fire",NewTagName="Ability.Attack")\n')
    t = impact(proj, "Ability.Fire")[0]
    w = t.get("warnings", [])
    check("1: the child tag's line under the tag settings section in DefaultEngine.ini: wrong file in the parent's "
          "answer too, and the child-tag warning names it",
          label_of(t, ENGINE_INI, 8) == WRONG_FILE and label_of(t, TAGS_INI, 2) == PLAIN and len(w) == 1
          and "child tags of Ability.Fire (Ability.Fire.Primary)" in w[0], (codes(t), w))


# ------------------------------------------------------------------------------------------------ 2 member targets
def t_member_targets():
    proj = project("members")
    warn = "packages name AMyCharacter::Health and no redirect line has it as the old name"
    cases = (('+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Health",NewName="/Script/MyGame.MyCharacter.Vitality")',
              PLAIN, "the declaring class"),
             ('+PropertyRedirects=(OldName="MyCharacter.Health",NewName="MyCharacter.Vitality")', PLAIN, "no package"),
             ('+PropertyRedirects=(OldName="Health",NewName="Vitality")', PLAIN, "the bare member"),
             ('+PropertyRedirects=(OldName="/Script/Engine.Character.Health",NewName="/Script/Engine.Character.Vitality")',
              PLAIN, "its engine parent (UE walks up the class chain)"),
             ('+PropertyRedirects=(OldName="/Script/Engine.MyCharacter.Health",NewName="/Script/MyGame.MyCharacter.Vitality")',
              OTHER_MODULE, "another module"),
             ('+PropertyRedirects=(OldName="/Script/MyGame.MyHero.Health",NewName="/Script/MyGame.MyHero.Vitality")',
              SUBCLASS, "the subclass MyHero only"),
             ('+FunctionRedirects=(OldName="/Script/MyGame.MyCharacter.Health",NewName="/Script/MyGame.MyCharacter.Vitality")',
              WRONG_KIND, "FunctionRedirects for a property"),
             ('+TaggedPropertyRedirects=(ClassName="MyHero",OldPropertyName="Health",NewPropertyName="Vitality")',
              SUBCLASS, "TaggedPropertyRedirects for the subclass"))
    header = os.path.join(proj, "Source", "MyGame", "Public", "MyCharacter.h")
    before = read(header)
    for renamed in (False, True):
        write(header, before.replace("float Health;", "float Vitality;") if renamed else before)
        when = "after the rename" if renamed else "before the rename"
        for line, want, what in cases:
            engine_ini(proj, [line])
            t = impact(proj, "AMyCharacter::Health")[0]
            got = label_of(t, ENGINE_INI, 8)
            check("2 (%s): AMyCharacter::Health, a line from %s -> %s" % (when, what, want),
                  got == want and any(w.startswith(warn) for w in t.get("warnings", [])) == (want != PLAIN),
                  (codes(t), t.get("warnings")))
    write(header, before)
    engine_ini(proj, ['+PropertyRedirects=(OldName="/Script/MyGame.MyHero.Health",NewName="/Script/MyGame.MyHero.V")',
                      '+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Health",NewName="/Script/MyGame.MyCharacter.V")'])
    hero = impact(proj, "AMyHero::Health")[0]
    check("2: AMyHero::Health (declared in its parent): lines from MyHero and from its parent MyCharacter both count",
          label_of(hero, ENGINE_INI, 8) == PLAIN and label_of(hero, ENGINE_INI, 9) == PLAIN, codes(hero))
    rc, out, err = run(proj, "impact", "AMyCharacter::Health")
    check("2: text shows the subclass label", "    %s: %s:8: +PropertyRedirects=" % (SUBCLASS, ENGINE_INI) in out, out)
    # a function: PropertyRedirects is the wrong kind, FunctionRedirects counts
    engine_ini(proj, ['+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.ServerFire",NewName="ServerShoot")',
                      '+FunctionRedirects=(OldName="/Script/MyGame.MyCharacter.ServerFire",NewName="ServerShoot")'])
    t = impact(proj, "AMyCharacter::ServerFire")[0]
    check("2: a function: PropertyRedirects is the wrong kind, FunctionRedirects counts",
          label_of(t, ENGINE_INI, 8) == WRONG_KIND and label_of(t, ENGINE_INI, 9) == PLAIN, codes(t))
    # unknown kind (an undeclared member, NewName not declared either) or unknown module: not checked
    engine_ini(proj, ['+FunctionRedirects=(OldName="/Script/MyGame.MyCharacter.Stamina",NewName="/Script/MyGame.MyCharacter.Endurance")',
                      '+PropertyRedirects=(OldName="/Script/AnyModule.Character.JumpMaxCount",NewName="X.Y")'])
    stamina, jump = impact(proj, "AMyCharacter::Stamina", "ACharacter::JumpMaxCount")
    check("2 control: the member's kind not known (Stamina, Endurance not declared): the key is not checked",
          label_of(stamina, ENGINE_INI, 8) == PLAIN, codes(stamina))
    check("2 control: the type's module not known (ACharacter, an engine class): the module is not checked",
          label_of(jump, ENGINE_INI, 9) == PLAIN, codes(jump))
    engine_ini(proj, ['+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.JumpMaxCount",NewName="X.Y")'])
    jump = impact(proj, "ACharacter::JumpMaxCount")[0]
    check("2: ACharacter::JumpMaxCount: a line from the project subclass MyCharacter is subclass only",
          label_of(jump, ENGINE_INI, 8) == SUBCLASS, codes(jump))

    # a class in a plugin module (the Game Feature plugin's FeatRuntime)
    feat = os.path.join(proj, "Plugins", "GameFeatures", "Feat")
    write(os.path.join(feat, "Source", "FeatRuntime", "FeatRuntime.Build.cs"),
          "using UnrealBuildTool;\npublic class FeatRuntime : ModuleRules { public FeatRuntime(ReadOnlyTargetRules T) "
          ": base(T) {} }\n")
    pawn_h = os.path.join(feat, "Source", "FeatRuntime", "Public", "FeatPawn.h")
    pawn = ('#pragma once\n#include "GameFramework/Pawn.h"\n#include "FeatPawn.generated.h"\nUCLASS()\n'
            'class FEATRUNTIME_API AFeatPawn : public APawn {\n\tGENERATED_BODY()\n\tUPROPERTY(EditAnywhere) float '
            'MoveSpeed;\n};\n')
    write(pawn_h, pawn)
    write(os.path.join(feat, "Content", "BP_FeatPawn.uasset"), mk.blueprint(
        "/Feat/BP_FeatPawn", ("/Script/FeatRuntime", "FeatPawn"), "/Script/FeatRuntime.FeatPawn",
        extra=["MoveSpeed", "FloatProperty"]))
    fwarn = "packages name AFeatPawn::MoveSpeed and no redirect line has it as the old name"
    for renamed in (False, True):
        write(pawn_h, pawn.replace("MoveSpeed", "WalkSpeed") if renamed else pawn)
        when = "after the rename" if renamed else "before the rename"
        engine_ini(proj, ['+PropertyRedirects=(OldName="/Script/MyGame.FeatPawn.MoveSpeed",'
                          'NewName="/Script/MyGame.FeatPawn.WalkSpeed")'])
        t, s = impact(proj, "AFeatPawn::MoveSpeed", "/Script/FeatRuntime.FeatPawn.MoveSpeed")
        check("2 repro (%s): AFeatPawn::MoveSpeed (module FeatRuntime), a line from /Script/MyGame.FeatPawn.MoveSpeed "
              "-> other module, and the warning stays" % when,
              label_of(t, ENGINE_INI, 8) == OTHER_MODULE and any(w.startswith(fwarn) for w in t.get("warnings", []))
              and label_of(s, ENGINE_INI, 8) == OTHER_MODULE, (codes(t), t.get("warnings"), codes(s)))
        engine_ini(proj, ['+PropertyRedirects=(OldName="/Script/FeatRuntime.FeatPawn.MoveSpeed",'
                          'NewName="/Script/FeatRuntime.FeatPawn.WalkSpeed")'])
        t = impact(proj, "AFeatPawn::MoveSpeed")[0]
        check("2 control (%s): ... a line from /Script/FeatRuntime.FeatPawn.MoveSpeed counts" % when,
              label_of(t, ENGINE_INI, 8) == PLAIN and not t.get("warnings"), (codes(t), t.get("warnings")))
    # the class itself renamed (AFeatPawn -> AFeatWalker): /Script/FeatRuntime.FeatPawn and the hedged AFeatPawn
    write(pawn_h, pawn.replace("AFeatPawn", "AFeatWalker"))
    engine_ini(proj, ['+ClassRedirects=(OldName="/Script/MyGame.FeatPawn",NewName="/Script/FeatRuntime.FeatWalker")'])
    s, hedged = impact(proj, "/Script/FeatRuntime.FeatPawn", "AFeatPawn")
    check("2: renamed class /Script/FeatRuntime.FeatPawn, a ClassRedirects line from /Script/MyGame.FeatPawn -> other "
          "module, and the warning stays",
          label_of(s, ENGINE_INI, 8) == OTHER_MODULE and any("FeatPawn (module FeatRuntime)" in w
                                                             for w in s.get("warnings", [])),
          (codes(s), s.get("warnings")))
    check("2: ... the hedged AFeatPawn knows the module from its Blueprint child's native parent",
          label_of(hedged, ENGINE_INI, 8) == OTHER_MODULE and any("FeatPawn (module FeatRuntime)" in w
                                                                  for w in hedged.get("warnings", [])),
          (codes(hedged), hedged.get("warnings")))
    engine_ini(proj, ['+ClassRedirects=(OldName="/Script/FeatRuntime.FeatPawn",NewName="/Script/FeatRuntime.FeatWalker")'])
    s, hedged = impact(proj, "/Script/FeatRuntime.FeatPawn", "AFeatPawn")
    check("2 control: a ClassRedirects line from /Script/FeatRuntime.FeatPawn counts for both",
          label_of(s, ENGINE_INI, 8) == PLAIN and not s.get("warnings") and label_of(hedged, ENGINE_INI, 8) == PLAIN
          and not hedged.get("warnings"), (codes(s), s.get("warnings"), codes(hedged), hedged.get("warnings")))


# ------------------------------------------------------------------------------------------------ 3 child tag label
def t_child_label():
    proj = project("childlabel")
    parent = '+GameplayTagRedirects=(OldTagName="Ability.Fire",NewTagName="Ability.Attack")\n'
    child = '+GameplayTagRedirects=(OldTagName="Ability.Fire.Primary",NewTagName="Ability.Attack.Primary")\n'
    write(os.path.join(proj, TAGS_INI), TAG_SETTINGS + parent + child)
    t = impact(proj, "Ability.Fire")[0]
    check("3: both lines in DefaultGameplayTags.ini: the parent's is plain, the child's reads 'child tag', no warning",
          label_of(t, TAGS_INI, 2) == PLAIN and label_of(t, TAGS_INI, 3) == CHILD and not t.get("warnings"),
          (codes(t), t.get("warnings")))
    check("3: the old tag Ability.Shoot (Fire is its new name) stays 'not from it'",
          label_of(t, GAME_INI, 9) == NOT_FROM, codes(t))
    rc, out, err = run(proj, "impact", "Ability.Fire")
    check("3: text shows the child tag label", "    %s: %s:3: +GameplayTagRedirects=" % (CHILD, TAGS_INI) in out, out)
    child_t = impact(proj, "Ability.Fire.Primary")[0]
    check("3: the child tag's own answer lists its line as plain", label_of(child_t, TAGS_INI, 3) == PLAIN,
          codes(child_t))
    write(os.path.join(proj, TAGS_INI), TAG_SETTINGS + parent)
    write(os.path.join(proj, GAME_INI), read(os.path.join(proj, GAME_INI)) + "\n" + TAG_SETTINGS + child)
    t = impact(proj, "Ability.Fire")[0]
    n = len(read(os.path.join(proj, GAME_INI)).splitlines())
    w = t.get("warnings", [])
    check("3: the child's line in DefaultGame.ini reads 'wrong file' in the parent's answer, with the child-tag "
          "warning", label_of(t, GAME_INI, n) == WRONG_FILE and len(w) == 1 and "Ability.Fire.Primary" in w[0],
          (codes(t), w))
    write(os.path.join(proj, TAGS_INI), TAG_SETTINGS + parent + "[CoreRedirects]\n" + child)
    shutil.copy2(os.path.join(WORK, "_overlay", "Config", "DefaultGame.ini"), os.path.join(proj, GAME_INI))
    t = impact(proj, "Ability.Fire")[0]
    check("3: the child's line in the wrong section reads 'wrong section'", label_of(t, TAGS_INI, 4) == WRONG_SECTION
          and t.get("warnings"), (codes(t), t.get("warnings")))
    write(os.path.join(proj, TAGS_INI), TAG_SETTINGS + parent
          + '+GameplayTagRedirects=(OldTagName="Cooldown.Ability.Fire.X",NewTagName="Cooldown.Y")\n')
    t = impact(proj, "Ability.Fire")[0]
    check("3: a tag that only contains it (Cooldown.Ability.Fire.X) is still 'not from it'",
          label_of(t, TAGS_INI, 3) == NOT_FROM, codes(t))
    check("3: label order: the child tag label sits after the wrong-file label",
          uak.IMPACT_CODE_LABELS.index(CHILD) == uak.IMPACT_CODE_LABELS.index(WRONG_FILE) + 1
          and all(x in uak.IMPACT_CODE_LABELS for x in (OTHER_MODULE, SUBCLASS, WRONG_KIND)))


# ------------------------------------------------------------------------------------------------ 4 report usage
def t_report_usage():
    proj = os.path.join(WORK, "report")
    testpaths.copy_fixture(TEMPLATE, proj)
    local = os.path.join(proj, "AgentKit", ".local")
    rc, out, err = run(proj, "problems", "--add", "first", "--kind", "bug", "--text", "one")
    check("4 control: --add with --kind and --text files the item", rc == 0 and "Filed item 1" in out, out + err)

    def snapshot():
        found = {}
        for dirpath, _, files in os.walk(local):
            for f in files:
                path = os.path.join(dirpath, f)
                found[os.path.relpath(path, local)] = read(path)
        return found
    before = snapshot()
    for args in (["--kind", "missed-link", "--text", "A compile error named an asset impact did not list"],
                 ["--kind", "bug"], ["--text", "lost text"], ["--show", "--text", "x"]):
        rc, out, err = run(proj, "problems", *args)
        check("4: uak problems %s (no --add) exits 2 and writes nothing" % " ".join(args),
              rc == 2 and "--kind and --text go with --add TITLE" in err and snapshot() == before,
              (rc, out, err, sorted(snapshot())))
    rc, out, err = run(proj, "problems")
    check("4 control: plain `uak problems` still writes the file", rc == 0 and "Kit problems written" in out
          and any(k.startswith("problems") for k in snapshot()), out + err)


# ------------------------------------------------------------------------------------------------ types moved to another module
def t_module_move():
    proj = project("move")
    core = os.path.join(proj, "Source", "MyCore")
    write(os.path.join(core, "MyCore.Build.cs"), "using UnrealBuildTool;\npublic class MyCore : ModuleRules { "
          "public MyCore(ReadOnlyTargetRules T) : base(T) { } }\n")
    write(os.path.join(core, "Public", "Foo.h"), '#pragma once\n#include "Foo.generated.h"\nUCLASS()\n'
          'class MYCORE_API AFoo : public AActor\n{\n\tGENERATED_BODY()\n\tUPROPERTY(EditAnywhere) float Speed;\n};\n'
          'USTRUCT()\nstruct MYCORE_API FLootRow\n{\n\tGENERATED_BODY()\n};\n'
          'UENUM()\nenum class EWeaponKind : uint8\n{\n\tRifle,\n\tShotgun\n};\n')
    write(os.path.join(proj, "Content", "Blueprints", "BP_Foo.uasset"),
          mk.blueprint("/Game/Blueprints/BP_Foo", ("/Script/MyGame", "Foo"), "/Script/MyGame.Foo",
                       extra=("Speed", "FloatProperty", "LootRow", "EWeaponKind")))
    right = ['+ClassRedirects=(OldName="/Script/MyGame.Foo",NewName="/Script/MyCore.Foo")',
             '+StructRedirects=(OldName="/Script/MyGame.LootRow",NewName="/Script/MyCore.LootRow")',
             '+EnumRedirects=(OldName="/Script/MyGame.EWeaponKind",NewName="/Script/MyCore.EWeaponKind")']
    engine_ini(proj, right)
    for target, n in (("/Script/MyGame.Foo", 8), ("AFoo", 8), ("/Script/MyGame.LootRow", 9), ("FLootRow", 9),
                      ("/Script/MyGame.EWeaponKind", 10), ("EWeaponKind", 10)):
        got = impact(proj, target)[0]
        check("module move: %s: the move redirect is a plain redirect line" % target,
              label_of(got, ENGINE_INI, n) == "redirect line" and not got.get("warnings"),
              (codes(got), got.get("warnings"), got.get("_raw")))
    engine_ini(proj, ['+ClassRedirects=(OldName="/Script/MyCore.Foo",NewName="/Script/MyCore.Foo")'])
    got = impact(proj, "/Script/MyGame.Foo")[0]
    check("module move: a line from the new module does not count for the old path /Script/MyGame.Foo",
          label_of(got, ENGINE_INI, 8) not in (None, "redirect line"), codes(got))
    engine_ini(proj, ['+ClassRedirects=(OldName="/Script/Engine.Foo",NewName="/Script/Engine.Bar")'])
    got = impact(proj, "AFoo")[0]
    check("module move: another module's line that does not move into this type still reads other module",
          label_of(got, ENGINE_INI, 8) == "redirect line (other module: UE does not match it)", codes(got))


def main():
    print("uak under test: %s" % UAK)
    t0 = time.time()
    for fn in (t_type_targets, t_tag_files, t_member_targets, t_child_label, t_report_usage, t_module_move):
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
