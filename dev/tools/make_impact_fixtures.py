"""Synthetic Unreal packages for `uak impact`, and the impact_proj fixture overlay for the integration suite.

The writer builds editor-style package headers in the layouts uak's reader knows (4.26-5.5 and 5.6+), with a real
name table (int32 length, text, terminator, two uint16 hashes), an optional asset registry tail holding
NativeParentClass (Blueprints), and optional bytes after the header ("saved values"). Nothing here runs Unreal.

Usage: python3 -I -B tools/make_impact_fixtures.py [OUT_DIR]   (default: the impact_proj folder in the fixtures folder)
The output is deterministic: the same files byte for byte on every run.
"""
import os
import shutil
import struct
import sys
import zlib

TAG = b"\xc1\x83\x2a\x9e"
LFS_POINTER = (b"version https://git-lfs.github.com/spec/v1\n"
               b"oid sha256:4d7a214614ab2935c943f9e0ff69d22eadbb8f32b1258daaa5e2ca24d17e2393\nsize 12345\n")


def fstring(text):
    """An FString as the engine writes it: ANSI when every character is ASCII, else UTF-16 with a negative length."""
    try:
        data = text.encode("ascii") + b"\0"
        return struct.pack("<i", len(data)) + data
    except UnicodeEncodeError:
        data = text.encode("utf-16-le") + b"\0\0"
        return struct.pack("<i", -(len(data) // 2)) + data


def name_entry(text, hashes=True):
    crc = zlib.crc32(text.encode("utf-8")) & 0xFFFFFFFF
    return fstring(text) + (struct.pack("<I", crc) if hashes else b"")


def registry_tail(native):
    """The asset registry tags a Blueprint header ends with; NativeParentClass is the one uak reads (5.1+ spelling)."""
    value = "/Script/CoreUObject.Class'%s'" % native
    return (struct.pack("<i", 2) + fstring("NativeParentClass") + fstring(value)
            + fstring("NumReplicatedProperties") + fstring("0"))


def package(names, layout="5.4", native=None, saved=b"", header_pad=0, after_header=256, hashes=True,
            unversioned=False, flags=0, legacy=None):
    """Bytes of one package.
    layout: '4.26' (legacy -7, no UE5 version), '5.4' (legacy -8, custom versions then TotalHeaderSize) or
            '5.6' (legacy -9, saved hash and TotalHeaderSize before the custom versions).
    native: '/Script/Module.Class' written as NativeParentClass at the end of the header.
    saved: bytes written right after the header (export data), e.g. fstring('/Game/X/Y.Y').
    header_pad: zero bytes between the name table and the registry tail (moves the tail past 64 KB, etc.)."""
    lg = legacy if legacy is not None else {"4.26": -7, "5.4": -8, "5.6": -9}[layout]
    ue4 = 0 if unversioned else 522
    ue5 = 0 if unversioned else {"4.26": 0, "5.4": 1012, "5.6": 1017}[layout]
    head = TAG + struct.pack("<iii", lg, 0 if unversioned else 864, ue4)
    if lg <= -8:
        head += struct.pack("<i", ue5)
    head += struct.pack("<i", 0)                                   # licensee
    custom = struct.pack("<i", 3) + b"".join(struct.pack("<IIIIi", 0x11111111 * (k + 1), k, k, k, 10 + k)
                                             for k in range(3))
    saved_hash = layout == "5.6" and not unversioned
    if saved_hash:
        head += b"\x5a" * 20
        size_at = len(head)
        head += struct.pack("<i", 0) + custom
    else:
        head += custom
        size_at = len(head)
        head += struct.pack("<i", 0)
    head += fstring("None") + struct.pack("<I", flags)
    count_at = len(head)
    head += struct.pack("<ii", 0, 0) + b"\0" * 64                  # name count, offset, then other summary fields
    head = head.ljust(((len(head) + 63) // 64) * 64, b"\0")
    table = b"".join(name_entry(n, hashes) for n in names)
    offset = len(head)
    body = head + table + b"\0" * (128 + header_pad)
    if native:
        body += registry_tail(native) + b"\0" * 32
    header_size = len(body)
    out = bytearray(body + saved + b"\0" * after_header)
    struct.pack_into("<i", out, size_at, header_size)
    struct.pack_into("<ii", out, count_at + 0, len(names), offset)
    return bytes(out)


def blueprint(own, parent_class_path, native, extra=(), parent_bp=None, **kw):
    """A Blueprint package. parent_class_path: the class it derives from as the editor imports it, e.g.
    ('/Script/MyGame', 'MyCharacter') or for a Blueprint parent ('/Game/Blueprints/BP_Hero', 'BP_Hero_C')."""
    stem = own.rsplit("/", 1)[1]
    names = [own, "/Script/CoreUObject", "/Script/Engine", "/Script/UnrealEd", "/Script/BlueprintGraph",
             "Blueprint", "BlueprintGeneratedClass", "Class", "Default__" + stem + "_C", "EdGraph", "EventGraph",
             "None", "Object", "Package", "ParentClass", stem, stem + "_C", "SKEL_" + stem + "_C"]
    names += [parent_class_path[0], parent_class_path[1]]
    if parent_bp:
        names += [parent_bp[0], parent_bp[1]]
    names += list(extra)
    seen, uniq = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            uniq.append(n)
    return package(uniq, native=native, **kw)


def world(own, extra=(), **kw):
    names = [own, "/Script/CoreUObject", "/Script/Engine", "Level", "Model", "None", "Object", "Package",
             "PersistentLevel", "World", "WorldSettings", own.rsplit("/", 1)[1]] + list(extra)
    return package(names, **kw)


def redirector(own, target_path, target_object):
    return package([own, "/Script/CoreUObject", "/Script/Engine", "Blueprint", "None", "Object",
                    "ObjectRedirector", "Package", own.rsplit("/", 1)[1], target_path, target_object])


TEXT_FILES = {
    "Source/MyGame/Public/MyHero.h": """#pragma once
#include "MyCharacter.h"
#include "MyHero.generated.h"
UCLASS()
class MYGAME_API AMyHero : public AMyCharacter {
	GENERATED_BODY()
public:
	UPROPERTY(EditAnywhere, BlueprintReadWrite)
	int32 Armor = 5;
};
""",
    "Source/MyGame/Private/MyCharacter.cpp": """#include "MyCharacter.h"
#include "Net/UnrealNetwork.h"
#include "NativeGameplayTags.h"
#include "UObject/ConstructorHelpers.h"

UE_DEFINE_GAMEPLAY_TAG(TAG_Ability_Fire_Primary, "Ability.Fire.Primary");

void AMyCharacter::GetLifetimeReplicatedProps(TArray<FLifetimeProperty>& OutLifetimeProps) const
{
	Super::GetLifetimeReplicatedProps(OutLifetimeProps);
	DOREPLIFETIME(AMyCharacter, Health);
}

static const TCHAR* HeroClassPath = TEXT("/Game/Blueprints/BP_Hero.BP_Hero_C");
""",
    "Config/DefaultGame.ini": """[/Script/MyGame.MyCharacter]
Health=100

[CoreRedirects]
+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Stamina",NewName="/Script/MyGame.MyCharacter.Health")

[/Script/GameplayTags.GameplayTagsSettings]
+GameplayTagList=(Tag="Ability.Fire",DevComment="")
+GameplayTagRedirects=(OldTagName="Ability.Shoot",NewTagName="Ability.Fire")

[/Script/MyGame.HeroSettings]
DefaultHero="/Game/Blueprints/BP_Hero.BP_Hero_C"
""",
    "Data/Weapons.csv": """---,Damage,Mesh
Rifle,12,"/Game/Meshes/M_Cube_1.M_Cube_1"
Shotgun,40,""
""",
    "AgentKit/custom/impact-notes.md": """# Notes kept by the team

## Linked to
- BP_Hero -> AMyCharacter::Health: BP_Hero sets Health in its defaults.
""",
    "Plugins/GameFeatures/Feat/Feat.uplugin": """{
	"FileVersion": 3,
	"FriendlyName": "Feat",
	"CanContainContent": true,
	"ExplicitlyLoaded": true,
	"BuiltInInitialFeatureState": "Active"
}
""",
}

README = """# impact_proj: fixture overlay for `uak impact`

Copy this folder over a copy of fixtures/proj_template (it adds files and never replaces one there). Rebuild it with
`python3 -I -B tools/make_impact_fixtures.py`; the output is the same byte for byte every time. The packages are
synthetic editor-style headers (UE 5.4 layout) that uak's package reader parses; they are not loadable by Unreal.

The template's C++ class is AMyCharacter (module MyGame, Source/MyGame/Public/MyCharacter.h) with the replicated
property Health and the function ServerFire.

## Packages (Content/ and the Feat plugin's Content/)
- Content/Blueprints/BP_Hero.uasset: Blueprint, native parent /Script/MyGame.MyCharacter. Names Health (it sets
  Health in its defaults) and the tag Ability.Fire.Primary.
- Content/Blueprints/BP_HeroChild.uasset: Blueprint child of BP_Hero (a grandchild of AMyCharacter), native parent
  still /Script/MyGame.MyCharacter. Does not name Health, so `uak impact AMyCharacter::Health` labels it "inherits".
- Content/Maps/Arena.umap: map with an instance of BP_Hero (names /Game/Blueprints/BP_Hero and BP_Hero_C).
- Content/__ExternalActors__/Maps/Arena/0/AB/KD8RF2VZ1M0Q.uasset: an external actor of Arena holding an instance of
  BP_HeroChild that overrides Health (names BP_HeroChild_C and Health). Grouped under /Game/Maps/Arena.
- Content/Old/BP_OldHero.uasset: ObjectRedirector left by a move: /Game/Old/BP_OldHero now points to
  /Game/Blueprints/BP_Hero.
- Content/Maps/OldArena.umap: a map that still names the old path /Game/Old/BP_OldHero (reaches BP_Hero only through
  the redirector: "via redirector at /Game/Old/BP_OldHero").
- Content/Data/DT_Weapons.uasset: DataTable-like package with the rows Rifle and Shotgun (row struct WeaponRow).
- Content/Meshes/M_Cube_1.uasset: a numbered asset; its own path is stored as /Game/Meshes/M_Cube + a number.
- Content/Meshes/SM_Box.uasset: names /Game/Meshes/M_Cube (M_Cube_1 or a numbered sibling).
- Plugins/GameFeatures/Feat/Content/BP_FeatHero.uasset: Blueprint in a nested Game Feature plugin (mounted as
  /Feat), native parent /Script/MyGame.MyHero (a C++ subclass of AMyCharacter).

## Text files
- Source/MyGame/Public/MyHero.h: UCLASS AMyHero : public AMyCharacter (the C++ subclass chain).
- Source/MyGame/Private/MyCharacter.cpp: DOREPLIFETIME(AMyCharacter, Health), UE_DEFINE_GAMEPLAY_TAG for
  Ability.Fire.Primary, and the quoted path "/Game/Blueprints/BP_Hero.BP_Hero_C".
- Config/DefaultGame.ini: a config section and key for Health, a [CoreRedirects] line from Stamina to Health,
  a GameplayTagList entry, a GameplayTagRedirects line, and a quoted soft path to BP_Hero.
  The two redirect lines sit in DefaultGame.ini, which UE reads no redirects from: for Stamina and
  Ability.Shoot they read 'redirect line (wrong file: UE does not read it)'.
- Data/Weapons.csv: rows Rifle and Shotgun (a DataTable source), with a soft path to M_Cube_1.
- AgentKit/custom/impact-notes.md: a '## Linked to' note naming BP_Hero and AMyCharacter::Health.
- Plugins/GameFeatures/Feat/Feat.uplugin: the nested plugin's descriptor.

## What uak impact should find (examples)
- `uak impact AMyCharacter::Health`: declaration in MyCharacter.h; DOREPLIFETIME; ini section, ini key and redirect
  line (not from it) in DefaultGame.ini; note; linked: BP_Hero (names Health), BP_HeroChild and BP_FeatHero (inherit it), Arena
  (instance of BP_Hero), the Arena external actor (instance of BP_HeroChild, names Health). The CoreRedirects
  warning appears: the only redirect line naming Health has it as the new name (`redirect line (not from it)`).
- `uak impact AMyCharacter`: family AMyCharacter and AMyHero; Blueprint children BP_Hero, BP_HeroChild, BP_FeatHero.
- `uak impact /Game/Blueprints/BP_Hero`: BP_HeroChild and Arena reference it; BP_OldHero is a redirector to it;
  OldArena is linked via the redirector; code and config lines with the quoted path.
- `uak impact /Game/Meshes/M_Cube_1`: SM_Box as a name match "(it or a numbered sibling)"; Weapons.csv line.
- `uak impact Rifle`: DT_Weapons as a name match, Weapons.csv row, and the Find in Blueprints check line.
- `uak impact Ability.Fire`: BP_Hero names a child tag; tag definition lines; GameplayTagRedirects line (Shoot->Fire, so `redirect line (not from it)`).
"""


def build(out):
    if os.path.isdir(out):
        shutil.rmtree(out)
    files = {}
    cls = ("/Script/MyGame", "MyCharacter")
    files["Content/Blueprints/BP_Hero.uasset"] = blueprint(
        "/Game/Blueprints/BP_Hero", cls, "/Script/MyGame.MyCharacter",
        extra=["Health", "FloatProperty", "Ability.Fire.Primary", "GameplayTag", "TagName"])
    files["Content/Blueprints/BP_HeroChild.uasset"] = blueprint(
        "/Game/Blueprints/BP_HeroChild", ("/Game/Blueprints/BP_Hero", "BP_Hero_C"), "/Script/MyGame.MyCharacter")
    files["Content/Maps/Arena.umap"] = world(
        "/Game/Maps/Arena", extra=["/Game/Blueprints/BP_Hero", "BP_Hero_C", "BP_Hero_C_1"])
    files["Content/__ExternalActors__/Maps/Arena/0/AB/KD8RF2VZ1M0Q.uasset"] = package(
        ["/Game/__ExternalActors__/Maps/Arena/0/AB/KD8RF2VZ1M0Q", "/Game/Blueprints/BP_HeroChild",
         "/Game/Maps/Arena", "/Script/CoreUObject", "/Script/Engine", "BP_HeroChild_C", "Default__BP_HeroChild_C",
         "Health", "FloatProperty", "Level", "None", "Package", "PersistentLevel"])
    files["Content/Old/BP_OldHero.uasset"] = redirector("/Game/Old/BP_OldHero", "/Game/Blueprints/BP_Hero", "BP_Hero")
    files["Content/Maps/OldArena.umap"] = world(
        "/Game/Maps/OldArena", extra=["/Game/Old/BP_OldHero", "BP_OldHero_C", "BP_OldHero"])
    files["Content/Data/DT_Weapons.uasset"] = package(
        ["/Game/Data/DT_Weapons", "/Script/CoreUObject", "/Script/Engine", "/Script/MyGame", "DataTable",
         "DT_Weapons", "None", "Object", "Package", "RowStruct", "WeaponRow", "Rifle", "Shotgun", "Damage"])
    files["Content/Meshes/M_Cube_1.uasset"] = package(
        ["/Game/Meshes/M_Cube", "/Script/CoreUObject", "/Script/Engine", "Material", "M_Cube", "None", "Object",
         "Package"])
    files["Content/Meshes/SM_Box.uasset"] = package(
        ["/Game/Meshes/SM_Box", "/Game/Meshes/M_Cube", "/Script/CoreUObject", "/Script/Engine", "M_Cube",
         "Material", "None", "Object", "Package", "SM_Box", "StaticMesh"])
    files["Plugins/GameFeatures/Feat/Content/BP_FeatHero.uasset"] = blueprint(
        "/Feat/BP_FeatHero", ("/Script/MyGame", "MyHero"), "/Script/MyGame.MyHero")
    for rel, data in sorted(files.items()):
        path = os.path.join(out, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    for rel, text in sorted(TEXT_FILES.items()):
        path = os.path.join(out, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    with open(os.path.join(out, "README.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(README)
    return sorted(files) + sorted(TEXT_FILES) + ["README.md"]


def main(argv):
    here = os.path.dirname(os.path.abspath(__file__))
    fixtures = os.path.join(here, "fixtures")                 # release archive: tools/fixtures
    if not os.path.isdir(fixtures):
        fixtures = os.path.join(os.path.dirname(here), "fixtures")   # maintainer layout: fixtures next to scripts
    out = os.path.abspath(argv[0]) if argv else os.path.join(fixtures, "impact_proj")
    for rel in build(out):
        print("wrote %s" % rel)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
