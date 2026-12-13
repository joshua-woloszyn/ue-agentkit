"""Checks for the 5.4 review fixes in target resolution, family, text search and confirmation of `uak impact`
(review54 r1 confirmed findings 3, 5, 6, 8, 11, 12, 13, 14, 15, 16, 17, 33, 36).

Usage: python3 -I -B tools/test54_w2.py <src_tree>
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed.
Synthetic packages come from make_impact_fixtures.py; scratch projects go under work/.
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


uak = load("uak_under_test_w2", UAK)
mk = load("make_impact_fixtures", os.path.join(HERE, "make_impact_fixtures.py"))
WORK = testpaths.work_dir("test54_w2_")


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else "\n     " + str(detail)[:1500]))
    if not cond:
        FAILS.append(name)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


def project(name):
    """A copy of the template project with the impact_proj overlay (generated fresh into the work folder)."""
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
        return rc, json.loads(out), err
    except ValueError:
        return rc, {"_raw": out, "_err": err}, err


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


def target(data, index=0):
    return data["targets"][index] if "targets" in data else {"_raw": data}


def labels(t, key="linked"):
    return dict((x["path"], x.get("label", "")) for x in t.get(key, []))


def codes(t):
    return [(c["label"], c["file"], c["line"]) for c in t.get("code", [])]


# ------------------------------------------------------------------------------------------------ 3: Copy Reference
def t_copy_reference(proj):
    rc, data, err = run_json(proj, "/Game/Blueprints/BP_Hero",
                             "/Script/Engine.Blueprint'/Game/Blueprints/BP_Hero.BP_Hero'",
                             "Blueprint'/Game/Blueprints/BP_Hero.BP_Hero'",
                             "/Script/Engine.BlueprintGeneratedClass'/Game/Blueprints/BP_Hero.BP_Hero_C'",
                             "/Script/Engine.World'/Game/Maps/Arena.Arena'")
    plain = target(data, 0)
    for k, label in ((1, "UE5 Copy Reference"), (2, "UE4 Copy Reference"), (3, "UE5 class reference (_C)")):
        t = target(data, k)
        check("3: %s resolves to the asset path, same links as /Game/Blueprints/BP_Hero" % label,
              t.get("kind") == "path" and t.get("display") == "/Game/Blueprints/BP_Hero"
              and labels(t) == labels(plain) and codes(t) == codes(plain), (t.get("display"), labels(t)))
    lk = labels(target(data, 1))
    check("3: UE5 Copy Reference keeps the redirector and the map reaching it through the redirector",
          lk.get("/Game/Old/BP_OldHero", "").startswith("redirector to it")
          and lk.get("/Game/Maps/OldArena", "").startswith("via redirector at /Game/Old/BP_OldHero")
          and "/Game/Blueprints/BP_HeroChild" in lk and "/Feat/BP_FeatHero" not in lk, lk)
    t = target(data, 4)
    check("3: a World Copy Reference is the map path, not the engine class World",
          t.get("kind") == "path" and t.get("display") == "/Game/Maps/Arena" and not t.get("family")
          and "/Game/Maps/OldArena" not in labels(t), t)
    rc, data, err = run_json(proj, "Class'/Script/Engine.Character'",
                             "/Script/CoreUObject.Class'/Script/Engine.Character'")
    for k in (0, 1):
        t = target(data, k)
        check("3: a quoted class reference (%s) is the class Character" % t.get("target"),
              t.get("display") == "Character (class /Script/Engine.Character)"
              and "AMyCharacter" in t.get("family", []), t)


# ------------------------------------------------------------------------------------------------ 8, 33: engine family
def t_engine_family(proj):
    write(os.path.join(proj, "Source/MyGame/Public/MyAI.h"),
          '#pragma once\n#include "AIController.h"\n#include "MyAI.generated.h"\nUCLASS()\n'
          'class MYGAME_API AMyAI : public AAIController {\n\tGENERATED_BODY()\n};\n')
    write(os.path.join(proj, "Content/AI/BP_MyAI.uasset"),
          mk.blueprint("/Game/AI/BP_MyAI", ("/Script/MyGame", "MyAI"), "/Script/MyGame.MyAI"))
    write(os.path.join(proj, "Content/AI/BP_PlainAI.uasset"),
          mk.blueprint("/Game/AI/BP_PlainAI", ("/Script/AIModule", "AIController"), "/Script/AIModule.AIController"))
    write(os.path.join(proj, "Content/Maps/Plain.umap"), mk.world("/Game/Maps/Plain", extra=["Character"]))
    rc, data, err = run_json(proj, "ACharacter", "/Script/Engine.Character", "Character::JumpMaxCount",
                             "AAIController", "AIController", "/Script/AIModule.AIController",
                             "/Script/Engine.ActorComponent")
    want = {"/Game/Blueprints/BP_Hero", "/Game/Blueprints/BP_HeroChild", "/Feat/BP_FeatHero", "/Game/Maps/Arena"}
    t = target(data, 1)
    check("8/33: /Script/Engine.Character finds the project's C++ subclasses and their Blueprints",
          set(labels(t)) >= want and {"AMyCharacter", "AMyHero", "Character"} <= set(t.get("family", [])),
          (t.get("family"), labels(t)))
    check("8/33: /Script/Engine.Character keeps the module check (a level naming Character and /Script/Engine)",
          labels(t).get("/Game/Maps/Plain", "").startswith("instance of"), labels(t))
    check("8/33: the target line still shows the reflected name", t.get("display")
          == "Character (class /Script/Engine.Character)", t.get("display"))
    t = target(data, 2)
    check("8: Character::JumpMaxCount reaches the same Blueprint family (inherits it)",
          set(labels(t)) >= {"/Game/Blueprints/BP_Hero", "/Game/Blueprints/BP_HeroChild", "/Feat/BP_FeatHero"}
          and all(v.startswith("inherits it") for k, v in labels(t).items() if "/BP_" in k), labels(t))
    ai = ("/Game/AI/BP_MyAI", "/Game/AI/BP_PlainAI")
    for k, label in ((3, "AAIController"), (4, "AIController"), (5, "/Script/AIModule.AIController")):
        t = target(data, k)
        check("8: %s confirms both BP_MyAI (via AMyAI) and BP_PlainAI" % label,
              all(labels(t).get(p, "").startswith("Blueprint child") for p in ai), labels(t))
    check("8/33: a /Script target gets no note about a made-up class IController",
          not any("IController" in n for n in target(data, 5).get("notes", [])), target(data, 5).get("notes"))
    t = target(data, 6)
    check("33: /Script/Engine.ActorComponent shows ActorComponent (no made-up AActorComponent)",
          t.get("display") == "ActorComponent (class /Script/Engine.ActorComponent)"
          and "AActorComponent" not in t.get("family", []), t.get("family"))


# ------------------------------------------------------------------------------------------------ 5: numbered reflected
def t_numbered_reflected(proj):
    write(os.path.join(proj, "Source/MyGame/Public/AmmoHolder.h"),
          '#pragma once\n#include "AmmoHolder.generated.h"\nUENUM(BlueprintType)\nenum class EWeaponSlot : uint8\n'
          '{\n\tSlot_0,\n\tSlot_1,\n};\nUCLASS()\nclass MYGAME_API AMyAmmoHolder : public AActor {\n'
          '\tGENERATED_BODY()\n\tUPROPERTY(EditAnywhere) int32 Ammo_2 = 0;\n};\n')
    extra = ["Ammo", "IntProperty", "EWeaponSlot::Slot", "EWeaponSlot", "Weapon.Slot", "GameplayTag"]
    write(os.path.join(proj, "Content/Var/BP_Ammo.uasset"),
          mk.blueprint("/Game/Var/BP_Ammo", ("/Script/MyGame", "MyAmmoHolder"), "/Script/MyGame.MyAmmoHolder",
                       extra=extra))
    write(os.path.join(proj, "Content/Var/BP_AmmoPlain.uasset"),
          mk.blueprint("/Game/Var/BP_AmmoPlain", ("/Script/MyGame", "MyAmmoHolder"), "/Script/MyGame.MyAmmoHolder"))
    write(os.path.join(proj, "Content/Maps/AmmoMap.umap"),
          mk.world("/Game/Maps/AmmoMap", extra=["/Game/Var/BP_AmmoPlain", "BP_AmmoPlain_C", "Ammo"]))
    rc, data, err = run_json(proj, "AMyAmmoHolder::Ammo_2", "Ammo_2", "EWeaponSlot::Slot_1", "Weapon.Slot_1")
    for k, label in ((0, "AMyAmmoHolder::Ammo_2"), (1, "bare Ammo_2")):
        t = target(data, k)
        lk = labels(t)
        check("5: %s: a Blueprint naming Ammo is 'names Ammo (it or a numbered sibling; ...)', not 'inherits it'"
              % label, lk.get("/Game/Var/BP_Ammo", "").startswith("names Ammo (it or a numbered sibling"), lk)
        check("5: %s: the other child still inherits it" % label,
              lk.get("/Game/Var/BP_AmmoPlain", "").startswith("inherits it"), lk)
        check("5: %s: a map instance naming Ammo may set it" % label,
              "names Ammo (it or a numbered sibling" in lk.get("/Game/Maps/AmmoMap", ""), lk)
        check("5: %s: the [CoreRedirects] warning is given" % label,
              len(t.get("warnings", [])) == 1 and "[CoreRedirects]" in t["warnings"][0], t.get("warnings"))
    t = target(data, 2)
    check("5: EWeaponSlot::Slot_1 finds the stored EWeaponSlot::Slot as a numbered name match, with the warning",
          labels(t, "name_only").get("/Game/Var/BP_Ammo") ==
          "names the enum value EWeaponSlot::Slot (it or a numbered sibling)" and t.get("warnings"), t)
    t = target(data, 3)
    check("5: Weapon.Slot_1 finds the stored tag Weapon.Slot as a numbered name match, with the tag warning",
          labels(t, "name_only").get("/Game/Var/BP_Ammo") == "names the tag Weapon.Slot (it or a numbered sibling)"
          and t.get("warnings") and "GameplayTagRedirects" in t["warnings"][0], t)
    write(os.path.join(proj, "Source/MyGame/Public/AmmoInfo.h"),
          '#pragma once\n#include "AmmoInfo.generated.h"\nUSTRUCT(BlueprintType)\nstruct MYGAME_API FAmmoInfo\n{\n'
          '\tGENERATED_BODY()\n\tUPROPERTY(EditAnywhere) int32 Count_2 = 0;\n};\n')
    write(os.path.join(proj, "Content/Var/DA_AmmoInfo.uasset"),
          mk.package(["/Game/Var/DA_AmmoInfo", "/Script/MyGame", "AmmoInfo", "Count", "IntProperty", "None"]))
    rc, data, err = run_json(proj, "FAmmoInfo::Count_2")
    check("5: a struct member ending in _N is searched as its stored base too",
          labels(target(data), "name_only").get("/Game/Var/DA_AmmoInfo") == "names Count (it or a numbered sibling)"
          and target(data).get("warnings"), target(data))
    rc, data, err = run_json(proj, "AMyCharacter::Health")
    check("5: a member without a number is unchanged (no numbered note)",
          not any("numbered" in n for n in target(data).get("notes", [])), target(data).get("notes"))


# ------------------------------------------------------------------------------------------------ 6: renamed class
def t_renamed(proj):
    h = os.path.join(proj, "Source/MyGame/Public/MyCharacter.h")
    with open(h) as f:
        text = f.read()
    write(h, text.replace("AMyCharacter", "AMyPawn"))
    hero = os.path.join(proj, "Source/MyGame/Public/MyHero.h")
    with open(hero) as f:
        text = f.read()
    write(hero, text.replace("public AMyCharacter", "public AMyPawn"))
    write(os.path.join(proj, "Config/DefaultEngine.ini"),
          '[CoreRedirects]\n+ClassRedirects=(OldName="/Script/MyGame.MyCharacter",NewName="/Script/MyGame.MyPawn")\n'
          '+StructRedirects=(OldName="/Script/MyGame.WeaponRow",NewName="/Script/MyGame.GunRow")\n'
          '[/Script/EngineSettings.GameMapsSettings]\nGlobalDefaultGameMode=/Script/Engine.Actor\n')
    write(os.path.join(proj, "Source/MyGame/Private/Noise.cpp"),
          '#include "GameFramework/Actor.h"\n// an Actor and a MyCharacter in a comment\nint WeaponRow = 0;\n')
    rc, data, err = run_json(proj, "AMyCharacter", "FWeaponRow", "AActor")
    t = target(data, 0)
    got = set((c["label"], c["file"]) for c in t.get("code", []))
    check("6: after a class rename, impact AOldName lists the ClassRedirects line",
          ("redirect line", "Config/DefaultEngine.ini") in got, sorted(got))
    check("6: ... and the old [/Script/MyGame.MyCharacter] ini section",
          ("ini section", "Config/DefaultGame.ini") in got, sorted(got))
    check("6: ... but not the bare word MyCharacter in a comment",
          not any(c[1] == "Source/MyGame/Private/Noise.cpp" for c in got), sorted(got))
    check("6: ... and the Blueprint family is still confirmed by native parent",
          "/Game/Blueprints/BP_Hero" in labels(t), labels(t))
    t = target(data, 1)
    got = set((c["label"], c["file"]) for c in t.get("code", []))
    check("6: after a struct rename, impact FOldStruct lists the StructRedirects line (bare WeaponRow ignored)",
          ("redirect line", "Config/DefaultEngine.ini") in got
          and not any(c[1] == "Source/MyGame/Private/Noise.cpp" for c in got)
          and any("redirect lines and /Script paths name it WeaponRow" in n for n in t.get("notes", [])), (got, t))
    t = target(data, 2)
    got = set((c["label"], c["file"], c["line"]) for c in t.get("code", []))
    check("6: AActor: /Script/Engine.Actor in config counts, '#include GameFramework/Actor.h' does not",
          ("ini value", "Config/DefaultEngine.ini", 5) in got
          and not any(c[1] == "Source/MyGame/Private/Noise.cpp" for c in got), sorted(got))


# ------------------------------------------------------------------------------------------------ 11: missing target
def t_missing(proj):
    rc, out, err = run(proj, "Content/Blueprints/BP_Heroo.uasset")
    check("11: a .uasset target that does not exist is a usage error (exit 2) with a hint",
          rc == 2 and "Content file not found" in err + out and "/Game/Blueprints/BP_Heroo" in err + out,
          (rc, out[-300:], err[-300:]))
    rc, data, err = run_json(proj, "/Game/Blueprints/BP_Heroo", "/Game/Blueprints", "/Game/Blueprints/BP_Hero")
    check("11: a path that matches no package gets a note (and still runs)",
          rc == 0 and any(n.startswith("no package at /Game/Blueprints/BP_Heroo") for n in target(data, 0)["notes"]),
          target(data, 0))
    check("11: a folder path says it is a folder",
          any("is a folder, not a package" in n for n in target(data, 1)["notes"]), target(data, 1))
    check("11: an existing package path gets no such note",
          not any("no package at" in n or "is a folder" in n for n in target(data, 2)["notes"]), target(data, 2))
    os.remove(os.path.join(proj, "Content/Old/BP_OldHero.uasset"))
    rc, data, err = run_json(proj, "/Game/Old/BP_OldHero")
    check("11: a deleted asset given by path still lists what refers to it",
          "/Game/Maps/OldArena" in labels(target(data)) and any("no package at" in n for n in target(data)["notes"]),
          target(data))


# ------------------------------------------------------------------------------------------------ 12: numbered base
def t_numbered_base(proj):
    rc, data, err = run_json(proj, "/Game/Meshes/M_Cube", "Content/Meshes/M_Cube_1.uasset", "/Game/Meshes/M_Cube_1")
    t = target(data, 0)
    no = labels(t, "name_only")
    check("12: the base path of a numbered asset confirms nothing by name alone",
          not labels(t) and no.get("/Game/Meshes/SM_Box") == "references it or a numbered sibling (M_Cube_1)"
          and no.get("/Game/Meshes/M_Cube_1", "").startswith("numbered sibling (its own path is stored as "
                                                             "/Game/Meshes/M_Cube"), (labels(t), no))
    t = target(data, 1)
    check("12: a numbered Content file does not list its own stored path as something it uses",
          "/Game/Meshes/M_Cube" not in t.get("uses", []) and not any(u.startswith("/Game/Meshes/M_Cube ")
                                                                     for u in t.get("uses", [])), t.get("uses"))
    t = target(data, 2)
    check("12: the numbered target itself is unchanged (SM_Box: names /Game/Meshes/M_Cube (it or a numbered sibling))",
          labels(t, "name_only").get("/Game/Meshes/SM_Box") == "names /Game/Meshes/M_Cube (it or a numbered sibling)",
          labels(t, "name_only"))
    write(os.path.join(proj, "Content/Meshes/M_Cube.uasset"),
          mk.package(["/Game/Meshes/M_Cube", "/Script/Engine", "Material", "M_Cube", "None"]))
    rc, data, err = run_json(proj, "Content/Meshes/M_Cube.uasset", "Content/Meshes/M_Cube_1.uasset", "M_Cube")
    t = target(data, 0)
    check("12: with a real base package, its numbered sibling and SM_Box are name matches, not confirmed",
          not labels(t) and set(labels(t, "name_only")) == {"/Game/Meshes/SM_Box", "/Game/Meshes/M_Cube_1"},
          (labels(t), labels(t, "name_only")))
    check("12: ... and the numbered file lists the base as maybe its own stored path",
          "/Game/Meshes/M_Cube (or its own path, stored as this)" in target(data, 1).get("uses", []),
          target(data, 1).get("uses"))
    check("12: ... and the base package's hit on its own path is labelled as such for the numbered target",
          labels(target(data, 1), "name_only").get("/Game/Meshes/M_Cube") ==
          "its own path is /Game/Meshes/M_Cube (it may also reference it)"
          and labels(target(data, 1), "name_only").get("/Game/Meshes/SM_Box") ==
          "names /Game/Meshes/M_Cube (it or a numbered sibling)", labels(target(data, 1), "name_only"))
    t = target(data, 2)
    check("12: a bare base name of a package with numbered siblings: 'names <path> (it or a numbered sibling: ...)'",
          labels(t, "name_only").get("/Game/Meshes/SM_Box", "").startswith(
              "names /Game/Meshes/M_Cube (it or a numbered sibling: M_Cube_1)"), labels(t, "name_only"))


# ------------------------------------------------------------------------------------------------ 13: grandchild
def t_grandchild(proj):
    rc, data, err = run_json(proj, "AMyCharacter::Health", "AMyCharacter::ServerFire")
    lk = labels(target(data, 0))
    check("13: a Blueprint grandchild under a Blueprint that names the member is not told the C++ default reaches it",
          lk.get("/Game/Blueprints/BP_HeroChild", "").startswith(
              "inherits it (if its parent is BP_Hero, which names Health, it gets BP_Hero's value"), lk)
    check("13: a child with no such Blueprint parent: the C++ default reaches it unless a parent class sets it",
          lk.get("/Feat/BP_FeatHero", "").startswith(
              "inherits it (a change to the C++ default reaches it unless a parent class sets it)"), lk)
    check("13: functions keep 'inherits it (does not name it)'",
          all(v.startswith("inherits it (does not name it)") for k, v in labels(target(data, 1)).items()
              if "BP_" in k), labels(target(data, 1)))


# ------------------------------------------------------------------------------------------------ 14: shared lines
def t_shared_lines(proj):
    rc, alone, err = run_json(proj, "Ability.Fire")
    rc, both, err = run_json(proj, "Ability.Fire", "Ability.Fire.Primary")
    rc, fire, err = run_json(proj, "Fire", "Ability.Fire")
    check("14: a parent tag keeps its child tag's lines when the child tag is asked in the same run",
          codes(target(alone)) == codes(target(both, 0)) and len(codes(target(alone))) == 3
          and ("tag definition", "Source/MyGame/Private/MyCharacter.cpp", 6) in codes(target(both, 1)),
          (codes(target(alone)), codes(target(both, 0))))
    rc, fire_alone, err = run_json(proj, "Fire")
    check("14: a name inside a longer target keeps its lines too",
          codes(target(fire, 0)) == codes(target(fire_alone)) and codes(target(fire, 1)) == codes(target(alone)),
          (codes(target(fire, 0)), codes(target(fire_alone))))


# ------------------------------------------------------------------------------------------------ 15: module folders
def t_module(proj):
    write(os.path.join(proj, "Source/Runtime/Combat/Combat.Build.cs"),
          "using UnrealBuildTool;\npublic class Combat : ModuleRules { public Combat(ReadOnlyTargetRules T) : base(T)"
          " { } }\n")
    write(os.path.join(proj, "Source/Runtime/Combat/Public/DamageInfo.h"),
          '#pragma once\n#include "DamageInfo.generated.h"\nUSTRUCT(BlueprintType)\nstruct COMBAT_API FDamageInfo\n'
          '{\n\tGENERATED_BODY()\n\tUPROPERTY() float Amount = 0.f;\n};\nUCLASS()\n'
          'class COMBAT_API ACombatActor : public AActor {\n\tGENERATED_BODY()\n};\n')
    write(os.path.join(proj, "Content/Data/DA_Hit.uasset"),
          mk.package(["/Game/Data/DA_Hit", "/Script/Combat", "DamageInfo", "StructProperty", "None"]))
    write(os.path.join(proj, "Content/Maps/Fort.umap"),
          mk.world("/Game/Maps/Fort", extra=["/Script/Combat", "CombatActor"]))
    rc, data, err = run_json(proj, "FDamageInfo", "ACombatActor")
    t = target(data, 0)
    check("15: Source/<Group>/<Module>: the module comes from <Module>.Build.cs",
          t.get("declared") and t["declared"][0]["module"] == "Combat", t.get("declared"))
    check("15: ... so a package naming the struct and /Script/Combat 'uses it'",
          labels(t).get("/Game/Data/DA_Hit") == "uses it (names it and /Script/Combat)", labels(t))
    check("15: ... and a map placing the C++ actor is an instance",
          labels(target(data, 1)).get("/Game/Maps/Fort", "").startswith("instance of"), labels(target(data, 1)))
    check("15: the flat layout still gives MyGame", uak._impact_module_of("Source/MyGame/Public/X.h") == "MyGame"
          and uak._impact_module_of("Plugins/P/Source/Runtime/Mod/Public/X.h",
                                    {"plugins/p/source/runtime/mod": "Mod"}) == "Mod")


# ------------------------------------------------------------------------------------------------ 16: big text files
def t_big_text(proj):
    rows = ["Name,Value\n"] + ["Row%07d,%d\n" % (k, k) for k in range(700000)] + ["Rifle,99\n"]
    write(os.path.join(proj, "Data/Big.csv"), "".join(rows))
    size = os.path.getsize(os.path.join(proj, "Data/Big.csv"))
    rc, data, err = run_json(proj, "Rifle")
    t = target(data)
    check("16: a data file over 8 MB (%d bytes) is searched, with the right line number" % size,
          size > uak.IMPACT_TEXT_MAX and ("other use", "Data/Big.csv", len(rows)) in codes(t), codes(t))
    check("16: nothing is reported skipped, and the answer is complete",
          "over 8 MB" not in data["coverage"]["line"] and data["incomplete"] is False, data["coverage"]["line"])
    # blocks: a small block size, a UTF-16 file, CRLF lines and the line before a block
    lines = ["line %d\r\n" % k for k in range(1, 400)]
    lines[250] = "UPROPERTY()\r\n"
    lines[251] = "Rifle here\r\n"
    path = os.path.join(proj, "Data/Small16.txt")
    write(path, "".join(lines).encode("utf-16"))
    run_ = uak.ImpactRun.__new__(uak.ImpactRun)
    run_.text_cache = {}
    old = uak.IMPACT_TEXT_MAX
    try:
        uak.IMPACT_TEXT_MAX = 400
        blocks = list(run_.text_blocks("Data/Small16.txt", path))
    finally:
        uak.IMPACT_TEXT_MAX = old
    joined = "".join(b[0] for b in blocks)
    starts_ok = all(b[1] == 1 + "".join(x[0] for x in blocks[:k]).count("\n") for k, b in enumerate(blocks))
    hit = [b for b in blocks if "Rifle here" in b[0]]
    prev_ok = bool(hit) and (hit[0][0].startswith("Rifle here") and hit[0][2] == "UPROPERTY()"
                             or "UPROPERTY()\r\nRifle here" in hit[0][0])
    check("16: blocks of whole lines cover a UTF-16 file exactly, with first line numbers and the line before",
          len(blocks) > 3 and joined == "".join(lines) and starts_ok and prev_ok
          and all(b[0].endswith("\n") for b in blocks), (len(blocks), starts_ok, prev_ok))
    write(path, "x" * 1000 + "\nRifle\n")
    try:
        uak.IMPACT_TEXT_MAX = 400
        blocks = list(run_.text_blocks("Data/Small16.txt", path))
    finally:
        uak.IMPACT_TEXT_MAX = old
    check("16: a line longer than the block size is still read whole or in pieces, nothing lost",
          "".join(b[0] for b in blocks) == "x" * 1000 + "\nRifle\n"
          and blocks[-1][1] + blocks[-1][0][:blocks[-1][0].index("Rifle")].count("\n") == 2,
          [(len(b[0]), b[1]) for b in blocks])


# ------------------------------------------------------------------------------------------------ 17: skipped folders
def t_skip_dirs(proj):
    for rel in ("Content/Saved/BP_Hero2.uasset", "Content/UI/Intermediate/BP_Hero4.uasset",
                "Content/ThirdParty/Vendor/BP_Hero5.uasset", "Plugins/GameFeatures/Feat/Content/Binaries/BP_F.uasset"):
        own = "/" + ("Feat" if rel.startswith("Plugins") else "Game") + "/" + rel.split("/Content/", 1)[-1] \
            if rel.startswith("Plugins") else "/Game/" + rel[len("Content/"):]
        own = own[:-len(".uasset")]
        write(os.path.join(proj, rel), mk.blueprint(own, ("/Script/MyGame", "MyCharacter"), "/Script/MyGame.MyCharacter"))
    write(os.path.join(proj, "Content/UI/node_modules/pkg/a.json"), '{"x": "AMyCharacter"}\n')
    write(os.path.join(proj, "Saved/Config/Game.ini"), "[/Script/MyGame.MyCharacter]\nHealth=1\n")
    write(os.path.join(proj, "Intermediate/Build/X.h"), "AMyCharacter* X;\n")
    write(os.path.join(proj, "Source/ThirdParty/Lib/Y.h"), "AMyCharacter* Y;\n")
    rc, data, err = run_json(proj, "AMyCharacter")
    lk = labels(target(data))
    check("17: packages in Content folders named Saved, Intermediate, ThirdParty and Binaries are read",
          all(lk.get(p, "").startswith("Blueprint child") for p in (
              "/Game/Saved/BP_Hero2", "/Game/UI/Intermediate/BP_Hero4", "/Game/ThirdParty/Vendor/BP_Hero5",
              "/Feat/Binaries/BP_F")), lk)
    files = set(c[1] for c in codes(target(data)))
    check("17: project-level Saved, Intermediate, Source ThirdParty and node_modules anywhere are still skipped",
          not any(f.startswith(("Saved/", "Intermediate/", "Source/ThirdParty/")) or "node_modules" in f
                  for f in files) and data["coverage"]["thirdparty_skipped"] == 1, (files, data["coverage"]))


# ------------------------------------------------------------------------------------------------ 36: .cc files
def t_cc(proj):
    write(os.path.join(proj, "Source/MyGame/Private/Helper.cc"),
          '#include "MyCharacter.h"\nfloat GetHp(AMyCharacter* C) { return C->Health; }\n')
    rc, data, err = run_json(proj, "AMyCharacter::Health")
    check("36: a .cc file is searched like a .cpp file",
          ("other use", "Source/MyGame/Private/Helper.cc", 2) in codes(target(data)), codes(target(data)))
    check("36: the text extensions include every source extension",
          set(uak.IMPACT_SOURCE_EXTS) <= set(uak.IMPACT_TEXT_EXTS))


def main():
    print("uak under test: %s" % UAK)
    groups = ((t_copy_reference, "copyref"), (t_engine_family, "engine"), (t_numbered_reflected, "numbered"),
              (t_renamed, "renamed"), (t_missing, "missing"), (t_numbered_base, "base"), (t_grandchild, "grand"),
              (t_shared_lines, "shared"), (t_module, "module"), (t_big_text, "big"), (t_skip_dirs, "skip"),
              (t_cc, "cc"))
    for fn, name in groups:
        try:
            fn(project(name))
        except Exception:                     # a crashing group is one failure, the rest still run
            import traceback
            check("%s ran without an exception" % fn.__name__, False, traceback.format_exc())
    print("FAILURES: %d" % len(FAILS))
    if not FAILS:
        shutil.rmtree(WORK, ignore_errors=True)
    else:
        print("work folder kept: %s" % WORK)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
