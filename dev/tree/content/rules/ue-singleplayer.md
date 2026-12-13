---
id: ue-singleplayer
title: Single-player gameplay
description: "Read before working on save games, pausing, time dilation, level transitions or persistent state in a single-player game."
requires: [singleplayer]
placement: root
all_roles: true
applies_to: ["Source/**", "Plugins/**/Source/**"]
---
## Essentials
- No netcode: do not add RPCs, replicated properties or server targets{% if undecided %} (but keep the code MP-safe, see below){% endif %}.
{% if bp_only %}
- Saves: a `SaveGame` Blueprint with plain variables; {% if ue5 %}`Async Save Game to Slot`/`Async Load Game from Slot` (sync nodes only on loading screens){% else %}`Save Game to Slot` at checkpoints or loading screens, not mid-action{% endif %}. Store a save version and migrate old data.
- Never save object references: save IDs, soft object paths, GUIDs or names and resolve them on load.
- State that must survive `Open Level` lives in the GameInstance Blueprint; actors and GameMode are destroyed on travel.
- Pause with `Set Game Paused`; actors that must keep running enable `Tick Even when Paused`; input that works in pause menus needs {% if engine>=5.1 %}`Trigger when Paused` on its Input Action{% else %}`Execute when Paused` on the input event{% endif %}.
- Slow motion with `Set Global Time Dilation`; per actor `Custom Time Dilation`. UI animations and real-time timers use real/unpaused time.
{% else %}
- Saves: a `USaveGame` subclass with `UPROPERTY()` fields; `UGameplayStatics::AsyncSaveGameToSlot`/`AsyncLoadGameFromSlot` (sync versions only on loading screens). Store a save version and migrate old data.
- Never save UObject pointers: save IDs, `FSoftObjectPath`s, GUIDs or `FName`s and resolve them on load.
- State that must survive `OpenLevel` lives in `UGameInstance` or a `UGameInstanceSubsystem`; actors and GameMode are destroyed on travel.
- Pause with `UGameplayStatics::SetGamePaused`; things that must keep running set `SetTickableWhenPaused(true)`; input that works in pause menus needs {% if engine>=5.1 %}`bTriggerWhenPaused` on its Input Action{% else %}`bExecuteWhenPaused` on the binding{% endif %}.
- Slow motion with `UGameplayStatics::SetGlobalTimeDilation`; per actor `CustomTimeDilation`. UI animations and real-time timers use real/unpaused time.
{% endif %}
{% if !local_coop %}
- Single local player only: the player is still reached via the owning controller, not hard-coded index 0 lookups in reusable code.
{% endif %}

<!-- details -->
## Details
### Save games
{% if bp_only %}
- Slots: `Save Game to Slot` (slot name, user index); check `Does Save Game Exist` first; saves go to `Saved/SaveGames/` on desktop (platform-specific elsewhere).
- Actor state: give actors a stable ID (a Guid variable or their name in a persistent level), copy the state you need into a struct per actor in the SaveGame Blueprint (a map from ID to struct), and apply it back on load.
{% else %}
- Slots: `SaveGameToSlot(Save, SlotName, UserIndex)`; check `DoesSaveGameExist` first; saves go to `Saved/SaveGames/` on desktop (platform-specific elsewhere).
- Actor state: give actors a stable ID (`FGuid` property or name in a persistent level), mark fields `UPROPERTY(SaveGame)`, serialize with an `FMemoryWriter` wrapped by `FObjectAndNameAsStringProxyArchive` with `ArIsSaveGame = true`, restore with the matching reader.
{% endif %}
- Write async and avoid saving every frame; autosave on checkpoints and before travel.
- Version every save: an {% if bp_only %}integer `SaveVersion` variable{% else %}`int32 SaveVersion`{% endif %}; on load, upgrade old versions step by step.
- {% if cpp %}Platform saves (consoles) go through `ISaveGameSystem`; keep{% else %}Keep{% endif %} slot names short and ASCII.

### Pausing
{% if bp_only %}
- `Set Game Paused` stops world time, ticking actors and timers. Actors or components that must run (pause menu logic, camera effects) enable `Tick Even when Paused` (Class Defaults or `Set Tickable When Paused`).
- Do not pause through time dilation: it is clamped to a small minimum, so the world keeps advancing. Use `Set Game Paused`.
{% else %}
- `SetGamePaused(true)` stops world time, ticking actors and timers. Components or actors that must run (pause menu logic, camera effects) need `bTickEvenWhenPaused`/`SetTickableWhenPaused(true)`.
- Do not pause through time dilation: it is clamped to a small minimum, so the world keeps advancing. Use `SetGamePaused`.
{% endif %}
- Widgets keep working while paused; set the input mode to UI for menus and restore it on resume.

### Time dilation
- Global dilation scales world delta time, timers and animation; audio pitch is not changed automatically.
- Use {% if bp_only %}`Get Game Time in Seconds` for gameplay time, `Get Unpaused Time Seconds`/`Get Real Time Seconds`{% else %}`GetWorld()->GetTimeSeconds()` for gameplay time, `GetUnpausedTimeSeconds()`/`GetRealTimeSeconds()`{% endif %} for UI and real-time effects.
- Clamp extreme values; physics stability drops at very low or high dilation.

### Level flow
- {% if bp_only %}`Open Level (by Name)`{% else %}`UGameplayStatics::OpenLevel`{% endif %} resets the world; use level streaming{% if ue5 %} or World Partition{% endif %} for seamless areas.
- Loading screens: show UI before travel and use async loading; {% if bp_only %}a screen that survives the map load itself needs `MoviePlayer` code or a loading-screen plugin (C++: the human's approval){% else %}`MoviePlayer`-based screens survive map loads{% endif %}.
{% if undecided %}

### MP-safe mode (game mode is undecided)
Keep code ready for multiplayer without paying for netcode now:
- Rules in GameMode, shared match state in GameState, per-player state in PlayerState, input and UI in PlayerController. Exactly as the framework intends.
- Change gameplay state through functions that could later run on the server; keep cosmetics (VFX, SFX, UI) separate from state changes.
{% if bp_only %}
- No hidden global state: shared state lives in GameMode, GameState, PlayerState or the GameInstance.
- No `Get Player Controller`/`Get Player Pawn` with index 0 in reusable graphs; use the owning controller.
{% else %}
- No static singletons, global UObject pointers or `GEngine`-level game state; use subsystems.
- No `GetPlayerController(this, 0)`/`GetPlayerPawn(this, 0)` in reusable code; use the owning controller.
{% endif %}
- UI and cosmetic code never read GameMode (it does not exist on clients).
- Avoid gameplay that depends on frame-exact local timing; prefer events and timers.
{% endif %}
