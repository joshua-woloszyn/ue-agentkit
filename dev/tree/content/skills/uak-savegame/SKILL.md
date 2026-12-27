---
name: uak-savegame
description: "Use when implementing or auditing SaveGame slots, actor/profile serialization, or schema migrations across game patches: USaveGame, AsyncSaveGameToSlot/AsyncLoadGameFromSlot, SaveGame UPROPERTY serialization with FObjectAndNameAsStringProxyArchive, FCustomVersion schema upgrades, banning raw UObject* refs in saves, and round-trip automation tests."
roles: [gameplay-engineer, systems-engineer]
---
# SaveGame, serialization and schema versioning

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

High-level single-player save conventions live in `{{ paths.agentkit }}rules/ue-singleplayer.md`; this skill gives the full implementation, versioning, and verification procedure (for both single-player saves and multiplayer player profiles/settings). Copy-ready archive, `FCustomVersion`, and round-trip test templates: `references/savegame-patterns.md`.

## 1. Design the save data cleanly
- **Never serialize raw `UObject*` / `AActor*` pointers:** pointers break across restarts, level reloads, and cooks. Save stable identifiers instead: `FGuid`, `FPrimaryAssetId`, `FSoftObjectPath`, `FGameplayTag`, or `FName` + plain value structs.
- Keep `USaveGame` lightweight and plain-data (primitives, `FString`, `FName`, `FGameplayTag`, `FTransform`, `TArray`/`TMap` of `USTRUCT`s, `TArray<uint8>` binary payloads).
- Keep slot names short, ASCII, and free of path characters (`Slot_0`, `Profile_Settings`). Never write directly to `Saved/SaveGames/` via raw file I/O when `UGameplayStatics` / `ISaveGameSystem` handles platform storage (consoles/cloud saves).

## 2. Async save/load without races or hitches
- Use {% if cpp %}`UGameplayStatics::AsyncSaveGameToSlot` and `AsyncLoadGameFromSlot`{% else %}`Async Save Game to Slot` and `Async Load Game from Slot`{% endif %} during gameplay; synchronous `SaveGameToSlot` / `LoadGameFromSlot` is only acceptable on dedicated loading/exit screens.
- **Prevent overlapping writes:** if a second save request arrives while an async save is in flight on the same slot, queue/coalesce one pending save and flush it on completion (never fire concurrent `AsyncSaveGameToSlot` calls to the same slot).
- {% if cpp %}Always capture a `TWeakObjectPtr` (or use `FAsyncSaveGameToSlotDelegate::CreateUObject`) in async callbacks and check `IsValid()` before touching game objects.{% endif %}
- **Crash-safe slot backup (optional for critical saves):** keep a rotating backup slot (`Slot_0_Bak`) or copy previous valid slot before overwriting so a mid-write power loss leaves a recoverable save.

{% if cpp %}
## 3. Actor serialization (`UPROPERTY(SaveGame)`) and `FCustomVersion` migrations
1. Mark serializable actor/component properties `UPROPERTY(SaveGame)` and give each persistent world actor a stable `FGuid` (or level-unique `FName`).
2. Serialize into `TArray<uint8>` using `FMemoryWriter` wrapped in `FObjectAndNameAsStringProxyArchive` with `Ar.ArIsSaveGame = true;`, then call `Actor->Serialize(Ar)` (restoring with `FMemoryReader` + the same proxy archive).
3. **Schema versioning across game patches:**
   - Keep an explicit `UPROPERTY() int32 SaveVersion = CurrentVersion;` on `USaveGame` AND (for custom binary `Serialize(FArchive& Ar)` payloads) register a project `FCustomVersion` via `FCustomVersionRegistration` + `Ar.UsingCustomVersion(...)` + `Ar.CustomVer(...)`.
   - Write an idempotent `MigrateFromVersion(int32 LoadedVersion)` step chain (`v1 -> v2 -> v3`) that handles defaults for newly added fields and renames/splits cleanly; **never** silently discard an older save unless explicitly approved.
{% else %}
## 3. Schema versioning (Blueprint)
- Store an integer `SaveVersion` variable on your `SaveGame` Blueprint.
- On load, compare `SaveVersion` against `CurrentSaveVersion` and run a step-by-step migration function (`v1 -> v2 -> v3`) before applying loaded state to the world, then update `SaveVersion` on the next save.
{% endif %}

## 4. Verification
- {% if cpp %}Write a round-trip automation test (`uak-test`): construct a populated `USaveGame` (and serialized actor byte blob), save/serialize to memory or a temporary test slot, load back into a fresh object, assert every field matches, test loading a frozen older-version fixture (`SaveVersion = 1`) migrates cleanly, and delete any temporary test slot afterward (`UGameplayStatics::DeleteGameInSlot`). Run `{{ paths.uak }} build` and `{{ paths.uak }} test` (confirm >0 tests ran).{% else %}Create a functional test verifying save -> reload restores all expected variables and migrates an older `SaveVersion` cleanly; compile Blueprints and run `{{ paths.uak }} test`.{% endif %}
- Check `{{ paths.uak }} logs --errors` for serialization or missing-slot warnings.
