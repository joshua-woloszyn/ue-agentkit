# impact_proj: fixture overlay for `uak impact`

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
