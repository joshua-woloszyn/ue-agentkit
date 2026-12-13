---
id: ue-local-coop
title: Local co-op and split-screen
description: "Read before touching player creation, split-screen, per-player UI, input device assignment or per-player saves in a local multiplayer game."
requires: [local_coop]
placement: root
all_roles: true
applies_to: ["Source/**", "Plugins/**/Source/**", "Config/DefaultEngine.ini"]
---
## Essentials
- Local co-op is one process with one authority: no RPCs, replication or server targets.
{% if bp_only %}
- Each local player has its own PlayerController, HUD and camera. Add players with `Create Local Player`, remove with `Remove Local Player`.
- Never use `Get Player Controller`/`Get Player Pawn` with index 0 in gameplay graphs: use the owning controller, or loop `Get Num Local Player Controllers` with `Get Player Controller` by index.
- Per-player UI: `Create Widget` with Owning Player set + `Add to Player Screen`; `Add to Viewport` only for shared full-screen UI.
{% if engine>=5.1 %}
- Input: Enhanced Input per local player (`Enhanced Input Local Player Subsystem` from that PlayerController, `Add Mapping Context`); devices map to players through the Input Device library nodes.
{% else %}
- Input: each PlayerController receives its own Controller Id; handle input in the PlayerController or possessed Pawn, never in a level Blueprint.
{% endif %}
{% else %}
- Each local player has a `ULocalPlayer`, its own PlayerController, HUD, camera and `ULocalPlayerSubsystem`s. Add players with `UGameplayStatics::CreatePlayer(World, ControllerId, true)` (or `UGameInstance::CreateLocalPlayer`).
- Never use `GetPlayerController(this, 0)`/`GetPlayerPawn(this, 0)` in gameplay code: use the owning controller, or iterate `GetWorld()->GetPlayerControllerIterator()`.
- Per-player UI: `CreateWidget(OwningPlayerController, Class)` + `AddToPlayerScreen()`; `AddToViewport()` only for shared full-screen UI.
{% if engine>=5.1 %}
- Input: Enhanced Input per local player (`ULocalPlayer::GetSubsystem<UEnhancedInputLocalPlayerSubsystem>()`); device-to-player mapping goes through `IPlatformInputDeviceMapper`.
{% else %}
- Input: each PlayerController receives its own `ControllerId`; bind input per controller, never globally.
{% endif %}
{% endif %}
- Split-screen settings live in Project Settings > Maps & Modes > Local Multiplayer (`bUseSplitscreen`, layouts, "Skip Assigning Gamepad to Player 1" for keyboard + gamepad setups).
- Rendering cost scales with player count: budget for N views (shadows, post process, screen percentage).
- Save data per local user (`UserIndex`/platform user), not one shared slot.

<!-- details -->
## Details
### Player lifecycle
- Joining: create the local player on a "press start" input from an unassigned device; remove with {% if bp_only %}`Remove Local Player`{% else %}`UGameplayStatics::RemovePlayer` or `UGameInstance::RemoveLocalPlayer`{% endif %}.
- The first player exists at startup; extra players spawn pawns through the normal GameMode flow (`PostLogin`, `HandleStartingNewPlayer`), so game rules see every player the same way.
- Per-player state belongs in PlayerState{% if bp_only %} or the PlayerController, never in the GameInstance or level Blueprint{% else %} or local player subsystems, never in static data{% endif %}.

### Split-screen
- {% if bp_only %}The game viewport splits the screen; `Set Force Disable Splitscreen`{% else %}`UGameViewportClient` splits the viewport; `SetForceDisableSplitscreen(true)`{% endif %} for shared-camera sections or cutscenes.
- Shared-camera games: keep one view target and disable split-screen instead of stacking cameras.
- HUD scale: anchors and DPI scaling per sub-viewport; test 2, 3 and 4 player layouts.
- Audio: listeners per player; positional audio picks the closest listener, so mix important cues as 2D.

### Input devices
{% if engine>=5.1 %}
{% if bp_only %}
- Platform users and input devices: `Get Player Controller From Input Device`, `Get All Connected Input Devices`, `Get Input Device Connection State`; pause or reassign when a pad disconnects.
{% else %}
- Platform users and input devices are mapped by `IPlatformInputDeviceMapper`; listen for device connection changes and reassign or pause when a pad disconnects.
{% endif %}
- Mapping contexts are added per local player; the same `UInputMappingContext` asset can be shared.
{% endif %}
- Keyboard + gamepad: decide whether the keyboard is player 1 (then offset gamepads) or its own player.
- Menus: CommonUI or focus handling per player (each local player owns its own focus path).

### What not to add
- No replication flags, RPCs, {% if bp_only %}`Switch Has Authority`{% else %}`HasAuthority()`{% endif %} branches or dedicated-server code paths unless the game mode changes to online multiplayer.
- No online sessions; local co-op needs no OnlineSubsystem.
