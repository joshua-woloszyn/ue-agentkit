"""Checks for the 5.4 review round 2 fixes in `uak impact` (worktree r2b): target resolution, labels, the redirect
rule and the incomplete marks.
- 0/12: an unparsed Blueprint with no native parent marks only answers with a class target incomplete, and says what
  may be missing;
- 2: a redirect line counts only in the section UE reads it from ([CoreRedirects]; GameplayTagRedirects in the tag
  settings section), also in an ini file read in blocks;
- 3: a redirect that names the C++ spelling (AMyCharacter, FPickup) is labelled so and does not count;
- 4: struct members and enum values need their own type on the old side;
- 5: a parent tag's redirect does not cover the child tags that packages name;
- 6: an interface target searches its I-class name;
- 7: /Script/Module.Class.Member is read as Class::Member;
- 8/23: --under a folder or map that does not exist exits 2; a map file or object path means the map; an existing
  folder without packages gets a note;
- 9: Class::Member for a member the class does not declare: parent's member, or a note;
- 10: an instance of a Blueprint that names the member (or whose parent does) says so;
- 13: a class rename without a redirect warns;
- 21: Copy Reference text whose quotes the shell removed.

Usage: python3 -I -B tools/test54_r2b.py <src_tree>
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


uak = load("uak_under_test_r2b", UAK)
mk = load("make_impact_fixtures_r2b", os.path.join(HERE, "make_impact_fixtures.py"))
WORK = testpaths.work_dir("test54_r2b_")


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


def labels(t, key="linked"):
    return dict((x["path"], x.get("label", "")) for x in t.get(key, []))


def codes(t):
    return [(c["label"], c["file"], c["line"]) for c in t.get("code", [])]


def code_labels(t, file_part):
    return [c["label"] for c in t.get("code", []) if file_part in c["file"]]


ENGINE_INI = "Config/DefaultEngine.ini"
GAME_INI = "Config/DefaultGame.ini"
WRONG = "redirect line (wrong section: UE does not read it)"
PREFIX = "redirect line (C++ prefix: UE does not match it)"
NOT_FROM = "redirect line (not from it)"
WRONG_FILE = "redirect line (wrong file: UE does not read it)"


def set_engine_ini(proj, text):
    """DefaultEngine.ini: the template's lines (ending in [/Script/Engine.Engine]) plus text."""
    path = os.path.join(proj, ENGINE_INI)
    base = os.path.join(TEMPLATE, ENGINE_INI)
    write(path, read(base).rstrip("\n") + "\n" + text)


# ------------------------------------------------------------------------------------------------ 0/12 unparsed
def t_unparsed():
    proj = project("unparsed")
    write(os.path.join(proj, "Content", "Odd", "BP_OddNoParent.uasset"),
          mk.blueprint("/Game/Odd/BP_OddNoParent", ("/Script/MyGame", "MyCharacter"), None, legacy=-13))
    for args in (("Ability.Fire", "/Game/Meshes/M_Cube_1"), ("Rifle",), ("/Game/Blueprints/BP_Hero",)):
        rc, data = run_json(proj, *args)
        line = data.get("coverage", {}).get("line", "")
        check("0/12: %s: an unparsed Blueprint with no native parent does not mark the answer incomplete"
              % " ".join(args), rc == 0 and data.get("incomplete") is False and "unparsed Blueprint" not in line,
              line)
    rc, data = run_json(proj, "AMyCharacter::Health")
    line = data.get("coverage", {}).get("line", "")
    check("0/12: a class-family target keeps the mark and says what may be missing",
          data.get("incomplete") is True and "incomplete: 1 unparsed Blueprint with no native parent found: if it "
          "derives from AMyCharacter, it and its placed instances are not listed." in line, line)
    rc, data = run_json(proj, "Ability.Fire", "AMyCharacter")
    check("0/12: a run that mixes a tag and a class target keeps the mark (the class target needs it)",
          data.get("incomplete") is True and "derives from AMyCharacter" in data["coverage"]["line"],
          data.get("coverage"))
    write(os.path.join(proj, "Content", "Odd", "BP_OddNoParent2.uasset"),
          mk.blueprint("/Game/Odd/BP_OddNoParent2", ("/Script/MyGame", "MyCharacter"), None, legacy=-13))
    rc, out, err = run(proj, "AMyCharacter")
    check("0/12: two of them: plural wording on the first line",
          out.startswith("incomplete: 2 unparsed Blueprints with no native parent found: those that derive from "
                         "AMyCharacter, and their placed instances, are not listed."), out[:300])


# ------------------------------------------------------------------------------------------------ 2 sections
def t_sections():
    lab = uak._impact_code_label
    prop = '+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Health",NewName="/Script/MyGame.MyCharacter.V")'
    tag = '+GameplayTagRedirects=(OldTagName="Ability.Old",NewTagName="Ability.New")'
    tagged = '+TaggedPropertyRedirects=(ClassName="MyCharacter",OldPropertyName="Health",NewPropertyName="V")'
    check("2 unit: CoreRedirects key under [CoreRedirects] (any case) counts",
          lab(ENGINE_INI, prop, "", "health", ".ini", {}, "CoreRedirects") == "redirect line"
          and lab(ENGINE_INI, prop, "", "health", ".ini", {}, "coreredirects") == "redirect line")
    check("2 unit: CoreRedirects key elsewhere or before any section is the wrong section",
          lab(ENGINE_INI, prop, "", "health", ".ini", {}, "/Script/Engine.Engine") == WRONG
          and lab(ENGINE_INI, prop, "", "health", ".ini", {}, "") == WRONG)
    check("2 unit: no section given (None): not checked", lab(ENGINE_INI, prop, "", "health", ".ini", {}) ==
          "redirect line")
    check("2 unit: GameplayTagRedirects in the tag settings (or [/Script/Engine.Engine]) counts, not elsewhere",
          lab(GAME_INI, tag, "", "ability.old", ".ini", {}, "/Script/GameplayTags.GameplayTagsSettings")
          == "redirect line" and lab(GAME_INI, tag, "", "ability.old", ".ini", {}, "/Script/Engine.Engine")
          == "redirect line" and lab(GAME_INI, tag, "", "ability.old", ".ini", {}, "CoreRedirects") == WRONG)
    check("2 unit: older keys (TaggedPropertyRedirects) are not section-checked",
          lab(ENGINE_INI, tagged, "", "health", ".ini", {}, "CoreRedirects") == "redirect line")
    check("2 unit: the new name stays 'not from it' in any section",
          lab(ENGINE_INI, prop, "", "v", ".ini", {}, "CoreRedirects") == NOT_FROM
          and lab(ENGINE_INI, prop, "", "v", ".ini", {}, "Other") == NOT_FROM)
    check("2 unit: the new labels are listed", WRONG in uak.IMPACT_CODE_LABELS and PREFIX in uak.IMPACT_CODE_LABELS)

    proj = project("sections")
    set_engine_ini(proj, prop + "\n")                   # appended at the end: under [/Script/Engine.Engine]
    rc, data = run_json(proj, "AMyCharacter::Health")
    t = target(data)
    check("2: a property redirect appended under [/Script/Engine.Engine] is the wrong section, and the warning stays",
          (WRONG, ENGINE_INI, 6) in codes(t) and len(t.get("warnings", [])) == 1, (codes(t), t.get("warnings")))
    rc, out, err = run(proj, "AMyCharacter::Health")
    check("2: text shows the label", "    %s: %s:6: +PropertyRedirects=" % (WRONG, ENGINE_INI) in out, out)
    set_engine_ini(proj, "[CoreRedirects]\n" + prop + "\n")
    rc, data = run_json(proj, "AMyCharacter::Health")
    t = target(data)
    check("2: the same line under [CoreRedirects] counts", ("redirect line", ENGINE_INI, 7) in codes(t)
          and not t["warnings"], (codes(t), t["warnings"]))
    write(os.path.join(proj, ENGINE_INI), prop + "\n" + read(os.path.join(TEMPLATE, ENGINE_INI)))
    rc, data = run_json(proj, "AMyCharacter::Health")
    check("2: a redirect line before any section is the wrong section", (WRONG, ENGINE_INI, 1) in codes(target(data))
          and target(data)["warnings"], codes(target(data)))
    # another class's line in the wrong section is 'not from it' (the class check comes first)
    set_engine_ini(proj, '+PropertyRedirects=(OldName="/Script/MyGame.Pickup.Health",NewName="X.Y")\n')
    rc, data = run_json(proj, "AMyCharacter::Health")
    check("2: another class's redirect in the wrong section reads 'not from it'",
          (NOT_FROM, ENGINE_INI, 6) in codes(target(data)), codes(target(data)))
    # tags: in a tags ini a line under the tag settings counts and one under [CoreRedirects] is not read; the
    # shipped line is under the tag settings but in DefaultGame.ini, the wrong file
    tags_ini = "Config/DefaultGameplayTags.ini"
    write(os.path.join(proj, tags_ini), "[/Script/GameplayTags.GameplayTagsSettings]\n"
          '+GameplayTagRedirects=(OldTagName="Ability.Shoot",NewTagName="Ability.Fire")\n[CoreRedirects]\n' + tag + "\n")
    rc, data = run_json(proj, "Ability.Shoot", "Ability.Old")
    check("2: tags: a GameplayTagRedirects line under the tag settings counts; one under [CoreRedirects] does not",
          ("redirect line", tags_ini, 2) in codes(target(data, 0)) and (WRONG_FILE, GAME_INI, 9) in
          codes(target(data, 0)) and code_labels(target(data, 1), tags_ini) == [WRONG],
          (codes(target(data, 0)), codes(target(data, 1))))
    os.remove(os.path.join(proj, tags_ini))
    # an ini file over 8 MB is read in blocks: the section carries over
    filler = "".join("; filler line %07d for a big ini file\n" % k for k in range(240000))
    write(os.path.join(proj, "Config/DefaultBig.ini"), "[CoreRedirects]\n" + filler +
          '+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Mana",NewName="/Script/MyGame.MyCharacter.MP")\n'
          + "[/Script/Engine.Engine]\n" + filler +
          '+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Rage",NewName="/Script/MyGame.MyCharacter.RP")\n')
    size = os.path.getsize(os.path.join(proj, "Config/DefaultBig.ini"))
    rc, data = run_json(proj, "Mana", "Rage")
    check("2: big ini (%d bytes, read in blocks): the section carries over from earlier blocks" % size,
          size > uak.IMPACT_TEXT_MAX and code_labels(target(data, 0), "DefaultBig") == ["redirect line"]
          and code_labels(target(data, 1), "DefaultBig") == [WRONG],
          (codes(target(data, 0)), codes(target(data, 1))))
    os.remove(os.path.join(proj, "Config/DefaultBig.ini"))


# ------------------------------------------------------------------------------------------------ 3 C++ prefix
PICKUP_H = """#pragma once
#include "Pickup.generated.h"
USTRUCT(BlueprintType)
struct MYGAME_API FPickup
{
	GENERATED_BODY()
	UPROPERTY(EditAnywhere) float %s = 0.f;
};
UENUM(BlueprintType)
enum class EWeaponType : uint8 { Carbine, Pistol };
UENUM(BlueprintType)
enum class EAmmoType : uint8 { Rifle, Shell };
"""


def rename_character(proj):
    for rel in ("Source/MyGame/Public/MyCharacter.h", "Source/MyGame/Public/MyHero.h"):
        path = os.path.join(proj, rel)
        write(path, read(path).replace("AMyCharacter", "AMyChar"))


def t_prefix():
    own = uak._impact_redirect_owner
    proj = project("prefix")
    rename_character(proj)
    set_engine_ini(proj, "[CoreRedirects]\n"
                   '+ClassRedirects=(OldName="/Script/MyGame.AMyCharacter",NewName="/Script/MyGame.MyChar")\n'
                   '+PropertyRedirects=(OldName="/Script/MyGame.AMyCharacter.Health",'
                   'NewName="/Script/MyGame.MyChar.Health")\n')
    rc, data = run_json(proj, "AMyCharacter", "AMyCharacter::Health")
    t0, t1 = target(data, 0), target(data, 1)
    check("3: class renamed, ClassRedirects with OldName .../AMyCharacter: labelled C++ prefix, warning given",
          (PREFIX, ENGINE_INI, 7) in codes(t0) and not any(c[0] == "redirect line" for c in codes(t0))
          and len(t0.get("warnings", [])) == 1, (codes(t0), t0.get("warnings")))
    check("3: ... and the member's PropertyRedirects from AMyCharacter.Health: C++ prefix, warning given",
          (PREFIX, ENGINE_INI, 8) in codes(t1) and len(t1.get("warnings", [])) == 1, (codes(t1), t1.get("warnings")))
    rc, out, err = run(proj, "AMyCharacter")
    check("3: text shows the label", "    %s: %s:7: +ClassRedirects=" % (PREFIX, ENGINE_INI) in out, out)
    set_engine_ini(proj, "[CoreRedirects]\n"
                   '+ClassRedirects=(OldName="/Script/MyGame.MyCharacter",NewName="/Script/MyGame.MyChar")\n'
                   '+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Health",'
                   'NewName="/Script/MyGame.MyChar.Health")\n')
    rc, data = run_json(proj, "AMyCharacter", "AMyCharacter::Health")
    check("3: the reflected spelling counts for both, no warnings",
          ("redirect line", ENGINE_INI, 7) in codes(target(data, 0)) and not target(data, 0)["warnings"]
          and ("redirect line", ENGINE_INI, 8) in codes(target(data, 1)) and not target(data, 1)["warnings"],
          (codes(target(data, 0)), codes(target(data, 1))))
    # a declared struct and its member, the class still declared
    proj = project("prefix2")
    write(os.path.join(proj, "Source/MyGame/Public/Pickup.h"), PICKUP_H % "Health")
    write(os.path.join(proj, "Content/Data/DT_Pickups.uasset"),
          mk.package(["/Game/Data/DT_Pickups", "/Script/MyGame", "DataTable", "Pickup", "Health", "None"]))
    set_engine_ini(proj, "[CoreRedirects]\n"
                   '+StructRedirects=(OldName="/Script/MyGame.FPickup",NewName="/Script/MyGame.Loot")\n'
                   '+PropertyRedirects=(OldName="/Script/MyGame.FPickup.Health",NewName="/Script/MyGame.Pickup.HP")\n'
                   '+PropertyRedirects=(OldName="/Script/MyGame.AMyCharacter.Health",'
                   'NewName="/Script/MyGame.MyCharacter.HP")\n')
    rc, data = run_json(proj, "FPickup", "FPickup::Health", "AMyCharacter::Health")
    check("3: StructRedirects from .../FPickup: C++ prefix", code_labels(target(data, 0), "DefaultEngine")[:1]
          == [PREFIX], codes(target(data, 0)))
    check("3: PropertyRedirects from FPickup.Health: C++ prefix for FPickup::Health (warning stays)",
          (PREFIX, ENGINE_INI, 8) in codes(target(data, 1)) and target(data, 1).get("warnings"),
          (codes(target(data, 1)), target(data, 1).get("warnings")))
    check("3: PropertyRedirects from AMyCharacter.Health (class still declared): C++ prefix, warning stays",
          (PREFIX, ENGINE_INI, 9) in codes(target(data, 2)) and target(data, 2).get("warnings"),
          (codes(target(data, 2)), target(data, 2).get("warnings")))
    cls = '+ClassRedirects=(OldName="/Script/AIModule.AIController",NewName="/Script/AIModule.X")'
    check("3 unit: an ambiguous name (AIController) keeps both spellings: the reflected one is the old side",
          own(cls, "aicontroller") == ["aimodule"])


# ------------------------------------------------------------------------------------------------ 4 owners
def t_owners():
    own = uak._impact_redirect_owner
    bare = '+EnumRedirects=(OldName="/Script/MyGame.EAmmoType",ValueChanges=(("Rifle","Carbine")))'
    check("4 unit: a bare ValueChanges value is owned by the line's enum", own(bare, "rifle") == ["eammotype"],
          own(bare, "rifle"))
    check("4 unit: a short OldName enum too", own('+EnumRedirects=(OldName="EWeaponType",ValueChanges=(("Rifle",'
                                                  '"Carbine")))', "rifle") == ["eweapontype"])
    proj = project("owners")
    write(os.path.join(proj, "Source/MyGame/Public/Pickup.h"), PICKUP_H % "HP")      # Health renamed to HP
    write(os.path.join(proj, "Content/Data/DT_Pickups.uasset"),
          mk.package(["/Game/Data/DT_Pickups", "/Script/MyGame", "DataTable", "Pickup", "Health", "None"]))
    write(os.path.join(proj, "Content/Data/BP_Gun.uasset"),
          mk.package(["/Game/Data/BP_Gun", "/Script/MyGame", "EWeaponType", "EWeaponType::Rifle", "None"]))

    def go(lines, *targets):
        set_engine_ini(proj, "[CoreRedirects]\n" + "\n".join(lines) + "\n")
        return run_json(proj, *targets)[1]
    data = go(['+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Health",NewName="/Script/MyGame.M.HP")'],
              "FPickup::Health")
    t = target(data)
    check("4: struct member renamed: another class's redirect of Health is 'not from it' and the warning stays",
          (NOT_FROM, ENGINE_INI, 7) in codes(t) and t.get("warnings"), (codes(t), t.get("warnings")))
    for line in ('+PropertyRedirects=(OldName="/Script/MyGame.Pickup.Health",NewName="/Script/MyGame.Pickup.HP")',
                 '+PropertyRedirects=(OldName="Pickup.Health",NewName="Pickup.HP")',
                 '+PropertyRedirects=(OldName="Health",NewName="HP")'):
        t = target(go([line], "FPickup::Health"))
        check("4: the struct's own redirect counts: %s" % line[19:60], ("redirect line", ENGINE_INI, 7) in codes(t)
              and not t["warnings"], (codes(t), t["warnings"]))
    for line in ('+EnumRedirects=(OldName="/Script/MyGame.EAmmoType",ValueChanges=(("Rifle","Carbine")))',
                 '+EnumRedirects=(OldName="/Script/MyGame.EAmmoType",ValueChanges=(("EAmmoType::Rifle",'
                 '"EAmmoType::Carbine")))'):
        t = target(go([line], "EWeaponType::Rifle"))
        check("4: another enum's ValueChanges is 'not from it' for EWeaponType::Rifle (%s form)"
              % ("full" if "::" in line else "bare"), (NOT_FROM, ENGINE_INI, 7) in codes(t) and t.get("warnings"),
              (codes(t), t.get("warnings")))
    for line in ('+EnumRedirects=(OldName="/Script/MyGame.EWeaponType",ValueChanges=(("Rifle","Carbine")))',
                 '+EnumRedirects=(OldName="EWeaponType",ValueChanges=(("EWeaponType::Rifle","EWeaponType::Carbine")))'):
        t = target(go([line], "EWeaponType::Rifle"))
        check("4: the enum's own ValueChanges counts (%s)" % ("full" if "::Rifle" in line else "bare"),
              ("redirect line", ENGINE_INI, 7) in codes(t) and not t["warnings"], (codes(t), t["warnings"]))


# ------------------------------------------------------------------------------------------------ 5 child tags
def t_child_tags():
    proj = project("tags")
    path = os.path.join(proj, "Config", "DefaultGameplayTags.ini")    # UE reads no redirects from DefaultGame.ini
    base = ""
    settings = "[/Script/GameplayTags.GameplayTagsSettings]\n"
    parent = '+GameplayTagRedirects=(OldTagName="Ability.Fire",NewTagName="Ability.Attack")\n'
    child = '+GameplayTagRedirects=(OldTagName="Ability.Fire.Primary",NewTagName="Ability.Attack.Primary")\n'
    write(path, base + "\n" + settings + parent)
    rc, data = run_json(proj, "Ability.Fire")
    t = target(data)
    check("5: a parent tag's redirect counts for the tag but not for the child tags packages name",
          any(c[0] == "redirect line" for c in codes(t)) and len(t.get("warnings", [])) == 1
          and "child tags of Ability.Fire (Ability.Fire.Primary)" in t["warnings"][0]
          and "GameplayTagRedirects" in t["warnings"][0], (codes(t), t.get("warnings")))
    write(path, base + "\n" + settings + parent + child)
    rc, data = run_json(proj, "Ability.Fire")
    check("5: with the child's own line too: no warning", not target(data)["warnings"], target(data)["warnings"])
    write(path, base + "\n" + settings + parent + "[CoreRedirects]\n" + child)
    rc, data = run_json(proj, "Ability.Fire")
    check("5: the child's line in the wrong section does not cover it", len(target(data)["warnings"]) == 1,
          (codes(target(data)), target(data)["warnings"]))
    write(path, base)
    rc, data = run_json(proj, "Ability.Fire")
    t = target(data)
    check("5: no redirect at all, only a child tag in packages: one warning, for the child tags",
          len(t["warnings"]) == 1 and "child tags" in t["warnings"][0], t["warnings"])
    rc, data = run_json(proj, "Ability.Fire.Primary")
    check("5: the child tag itself still gets the usual warning", len(target(data)["warnings"]) == 1
          and "packages name Ability.Fire.Primary" in target(data)["warnings"][0], target(data)["warnings"])


# ------------------------------------------------------------------------------------------------ 6 interface
def t_interface():
    proj = project("iface")
    write(os.path.join(proj, "Source/MyGame/Public/Interactable.h"),
          '#pragma once\n#include "UObject/Interface.h"\n#include "Interactable.generated.h"\n'
          'UINTERFACE(MinimalAPI)\nclass UInteractable : public UInterface { GENERATED_BODY() };\n'
          'class MYGAME_API IInteractable {\n\tGENERATED_BODY()\npublic:\n'
          '\tUFUNCTION(BlueprintNativeEvent) void Interact();\n};\n')
    write(os.path.join(proj, "Source/MyGame/Private/Door.h"),
          '#pragma once\n#include "Interactable.h"\nclass ADoor : public AActor, public IInteractable {\n};\n')
    write(os.path.join(proj, "Source/MyGame/Private/Use.cpp"),
          '#include "Door.h"\nvoid Use(AActor* A) { IInteractable::Execute_Interact(A); }\n'
          'TScriptInterface<IInteractable> Ptr;\n')
    rc, data = run_json(proj, "IInteractable", "Source/MyGame/Public/Interactable.h", "--all")
    t = target(data)
    got = codes(t)
    check("6: the implementer, Execute_ and TScriptInterface lines are found",
          ("other use", "Source/MyGame/Private/Door.h", 3) in got
          and ("other use", "Source/MyGame/Private/Use.cpp", 2) in got
          and ("other use", "Source/MyGame/Private/Use.cpp", 3) in got, got)
    check("6: the I-class declaration is a 'declaration'",
          ("declaration", "Source/MyGame/Public/Interactable.h", 6) in got, got)
    sub = [x for x in data.get("targets", []) if x.get("display", "").startswith("Interactable (interface")
           and x.get("from")]
    check("6: the header target's interface name gets the same lines",
          sub and ("other use", "Source/MyGame/Private/Door.h", 3) in codes(sub[0]), [x.get("display") for x in
                                                                                     data.get("targets", [])])
    set_engine_ini(proj, "[CoreRedirects]\n"
                   '+ClassRedirects=(OldName="/Script/MyGame.IInteractable",NewName="/Script/MyGame.Usable")\n')
    rc, data = run_json(proj, "Interactable")
    check("6/3: a ClassRedirects line from the I-class name is C++ prefix", (PREFIX, ENGINE_INI, 7) in
          codes(target(data)), codes(target(data)))


# ------------------------------------------------------------------------------------------------ 7 /Script member
def t_script_member():
    proj = project("scriptmember")
    for given in ("/Script/MyGame.MyCharacter.Stamina", "/Script/MyGame.MyCharacter:Stamina"):
        rc, data = run_json(proj, given)
        t = target(data)
        check("7: %s is the member target MyCharacter::Stamina" % given,
              t.get("kind") == "member" and t.get("display") == "Stamina (member of MyCharacter)"
              and any("read as MyCharacter::Stamina" in n for n in t.get("notes", [])), t)
        check("7: ... and the shipped Stamina->Health line is its redirect line, in the wrong file (DefaultGame.ini)",
              (WRONG_FILE, GAME_INI, 5) in codes(t) and not t.get("warnings"), (codes(t), t.get("warnings")))
    rc, data = run_json(proj, "/Script/MyGame.MyCharacter.Health")
    t = target(data)
    check("7: /Script/MyGame.MyCharacter.Health finds the Blueprint that names Health",
          labels(t).get("/Game/Blueprints/BP_Hero", "").startswith("names Health"), labels(t))
    rc, data = run_json(proj, "/Script/Engine.Character.JumpMaxCount")
    t = target(data)
    check("7: an engine class member keeps the module (the family of Character)",
          t.get("kind") == "member" and "/Game/Blueprints/BP_Hero" in labels(t), (t.get("kind"), labels(t)))
    rc, data = run_json(proj, "/Script/Engine.Character")
    check("7: /Script/Module.Class is still a class target", target(data).get("display") ==
          "Character (class /Script/Engine.Character)", target(data).get("display"))
    rc, out, err = run(proj, "/Script/MyGame.A.B.C")
    check("7: a longer /Script path exits 2", rc == 2 and "Class::Member" in err, (rc, err[-300:]))


# ------------------------------------------------------------------------------------------------ 8/23 --under
def t_under():
    proj = project("under")
    run_json(proj, "AMyCharacter::Health")                           # warm cache
    for under in ("/Game/Mpas", "Content/Mpas", "/Game/Maps/Nope"):
        rc, out, err = run(proj, "AMyCharacter::Health", "--under", under)
        check("8/23: --under %s (no such folder) exits 2 and says so" % under,
              rc == 2 and "no such folder or map" in err and out == "", (rc, out[-300:], err[-300:]))
    rc, out, err = run(proj, "AMyCharacter::Health", "--under", "/Game/Mpas")
    check("8/23: the hint names the close folder", "Did you mean /Game/Maps?" in err, err)
    rc, out, err = run(proj, "Ability.Fire", "--under", "/Game/Bluprints")
    check("8/23: a tag target with a mistyped --under also exits 2", rc == 2, (rc, err[-300:]))
    rc, ref = run_json(proj, "AMyCharacter::Health", "--under", "/Game/Maps/Arena")
    for under in ("Content/Maps/Arena.umap", "/Game/Maps/Arena.umap", "/Game/Maps/Arena.Arena"):
        rc, data = run_json(proj, "AMyCharacter::Health", "--under", under)
        check("8/23: --under %s means the map (same rows as /Game/Maps/Arena)" % under,
              rc == 0 and data["coverage"]["under"] == "/Game/Maps/Arena" and data["coverage"]["packages"] == 2
              and labels(target(data)) == labels(target(ref)), (rc, data.get("coverage"), labels(target(data))))
    os.makedirs(os.path.join(proj, "Content", "Empty"))
    rc, data = run_json(proj, "AMyCharacter::Health", "--under", "/Game/Empty")
    check("8/23: an existing folder with no packages: exit 0, with a note on the target",
          rc == 0 and any(n.startswith("no packages under /Game/Empty") for n in target(data).get("notes", [])),
          (rc, target(data).get("notes")))
    rc, out, err = run(proj, "AMyCharacter::Health", "--under", "/Game/Maps")
    check("8/23: a folder with packages is unchanged", rc == 0 and "no packages under" not in out, out[-400:])


# ------------------------------------------------------------------------------------------------ 9 undeclared member
def t_undeclared_member():
    proj = project("member")
    rc, data = run_json(proj, "AMyCharacter::Helth")
    t = target(data)
    check("9: AMyCharacter::Helth: a note that the class declares no such member, suggesting Health",
          any("AMyCharacter declares no UPROPERTY or UFUNCTION Helth" in n and "did you mean Health?" in n
              for n in t.get("notes", [])), t.get("notes"))
    rc, data = run_json(proj, "AMyHero::Health")
    t = target(data)
    check("9: AMyHero::Health: the member comes from the parent AMyCharacter (declared line and a note)",
          t.get("declared") and t["declared"][0]["file"] == "Source/MyGame/Public/MyCharacter.h"
          and any("Health is declared in AMyCharacter, a parent of AMyHero" in n for n in t.get("notes", [])),
          (t.get("declared"), t.get("notes")))
    write(os.path.join(proj, "Source/MyGame/Public/Pickup.h"), PICKUP_H % "Amount")
    rc, data = run_json(proj, "AMyCharacter::Amount", "EWeaponType::Rifle", "AMyCharacter::Health")
    check("9: a member another type declares: the note names it",
          any("FPickup declares one: give FPickup::Amount" in n for n in target(data, 0).get("notes", [])),
          target(data, 0).get("notes"))
    check("9: no such note for an enum value or a declared member",
          not any("declares no" in n for n in target(data, 1).get("notes", []) + target(data, 2).get("notes", [])),
          (target(data, 1).get("notes"), target(data, 2).get("notes")))


# ------------------------------------------------------------------------------------------------ 10 instances
def t_instances():
    proj = project("inst")
    rc, data = run_json(proj, "AMyCharacter::Health", "AMyCharacter::ServerFire")
    arena = labels(target(data, 0)).get("/Game/Maps/Arena", "")
    check("10: an instance of BP_Hero (which names Health) says it may get BP_Hero's value",
          arena.startswith("instance of BP_Hero (inherits it; BP_Hero names Health, so if BP_Hero sets it, the "
                           "instance gets that value, not the C++ default)"), arena)
    check("10: functions keep the plain '(inherits it)'",
          labels(target(data, 1)).get("/Game/Maps/Arena") == "instance of BP_Hero (inherits it)",
          labels(target(data, 1)))
    write(os.path.join(proj, "Content/Maps/Arena2.umap"),
          mk.world("/Game/Maps/Arena2", extra=["/Game/Blueprints/BP_HeroChild", "BP_HeroChild_C"]))
    rc, data = run_json(proj, "AMyCharacter::Health")
    a2 = labels(target(data)).get("/Game/Maps/Arena2", "")
    check("10: an instance of BP_HeroChild (whose parent BP_Hero names Health) says so",
          a2.startswith("instance of BP_HeroChild (inherits it; if BP_HeroChild's parent is BP_Hero, which names "
                        "Health, the instance gets that value"), a2)
    rc, data = run_json(proj, "AMyCharacter::Health", "--under", "/Game/Maps")
    lk = labels(target(data))
    check("10: under --under /Game/Maps (BP_Hero outside, from the cache) the labels are the same",
          lk.get("/Game/Maps/Arena") == arena and lk.get("/Game/Maps/Arena2") == a2, lk)


# ------------------------------------------------------------------------------------------------ 13 renamed class
def t_renamed_class():
    proj = project("renamed")
    rename_character(proj)
    rc, data = run_json(proj, "AMyCharacter", "AActor")
    t = target(data, 0)
    check("13: class renamed without a redirect: impact AOldName warns (Blueprints derive from MyCharacter)",
          len(t.get("warnings", [])) == 1 and "Blueprints derive from MyCharacter (module MyGame)" in t["warnings"][0]
          and "[CoreRedirects]" in t["warnings"][0], t.get("warnings"))
    check("13: an engine class (AActor) gets no such warning", not target(data, 1).get("warnings"),
          target(data, 1).get("warnings"))
    rc, out, err = run(proj, "AMyCharacter")
    check("13: the summary of a header target shows it too", "warning: Blueprints derive from MyCharacter" in out,
          out[-900:])
    set_engine_ini(proj, "[CoreRedirects]\n"
                   '+ClassRedirects=(OldName="/Script/MyGame.MyCharacter",NewName="/Script/MyGame.MyChar")\n')
    rc, data = run_json(proj, "AMyCharacter")
    check("13: with the ClassRedirects line: no warning", not target(data)["warnings"], (codes(target(data)),
                                                                                        target(data)["warnings"]))
    set_engine_ini(proj, '+ClassRedirects=(OldName="/Script/MyGame.MyCharacter",NewName="/Script/MyGame.MyChar")\n')
    rc, data = run_json(proj, "AMyCharacter")
    check("13/2: the same line in the wrong section: the warning stays", target(data)["warnings"]
          and (WRONG, ENGINE_INI, 6) in codes(target(data)), (codes(target(data)), target(data)["warnings"]))


# ------------------------------------------------------------------------------------------------ 21 Copy Reference
def t_copy_reference():
    proj = project("copyref")
    rc, ref = run_json(proj, "/Game/Blueprints/BP_Hero")
    for given in ("/Script/Engine.Blueprint/Game/Blueprints/BP_Hero.BP_Hero",
                  "/Script/Engine.Blueprint'/Game/Blueprints/BP_Hero.BP_Hero'",
                  "/Script/Engine.BlueprintGeneratedClass/Game/Blueprints/BP_Hero.BP_Hero_C"):
        rc, data = run_json(proj, given)
        t = target(data)
        check("21: %s gives the same answer as /Game/Blueprints/BP_Hero" % given,
              rc == 0 and t.get("display") == "/Game/Blueprints/BP_Hero" and labels(t) == labels(target(ref))
              and codes(t) == codes(target(ref)) and labels(t), (rc, t.get("display"), labels(t)))
    rc, out, err = run(proj, "/Script/Engine.Foo-Bar")
    check("21: a /Script path whose class part is not a name exits 2 and says to quote", rc == 2
          and "double quotes" in err, (rc, err[-300:]))


def main():
    print("uak under test: %s" % UAK)
    t0 = time.time()
    for fn in (t_unparsed, t_sections, t_prefix, t_owners, t_child_tags, t_interface, t_script_member, t_under,
               t_undeclared_member, t_instances, t_renamed_class, t_copy_reference):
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
