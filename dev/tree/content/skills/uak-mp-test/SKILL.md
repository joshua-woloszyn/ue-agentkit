---
name: uak-mp-test
description: "Use when multiplayer behavior must be tested for real - running a local dedicated or listen server plus N clients, adding network emulation (lag, loss), correlating server and client logs, setting up multiplayer PIE, or hunting authority and replication bugs that only appear with separate processes, latency or late joiners."
requires: [multiplayer]
---
# Local multiplayer testing

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.
{% if dedicated %}
This project uses a dedicated server: test against `{{ paths.uak }} server` (dedicated) first.
{% endif %}
{% if listen %}
This project supports listen servers: also test with `--listen`, where the host is a player.
{% endif %}

## 1. {% if cpp %}Build, then start{% else %}Start{% endif %} a server and clients
```
{% if cpp %}
{{ paths.uak }} build --target editor
{% endif %}
{{ paths.uak }} server --map /Game/Maps/MyMap --port 7777 --background    # dedicated server
{{ paths.uak }} server --map /Game/Maps/MyMap --listen --background       # or: listen server (host plays)
{{ paths.uak }} clients 2 --host 127.0.0.1:7777 --net bad
{{ paths.uak }} jobs                                                      # running processes and their logs
```
- Late joiner: start one more client (`{{ paths.uak }} clients 1 --host 127.0.0.1:7777`) after the action under test.
- Close the processes when done; a leftover server keeps the port busy.
- uak warns when a dedicated Server target would need a source-built engine.

## 2. Network emulation
| `--net` | Use |
|---|---|
| `none` | baseline only; hides most timing bugs |
| `average` | typical home connection |
| `bad` | default for bug hunting |
| `terrible` | stress: heavy lag, loss and jitter |

The values are uak presets. Manual equivalents in a process console (or `-ExecCmds="..."` at launch): `NetEmulation.PktLag 150` (ms), `NetEmulation.PktLagVariance 30`, `NetEmulation.PktLoss 5` (percent), `NetEmulation.PktOrder 1`, `NetEmulation.PktDup 2`. Run every scenario at `none` and at `bad`.

## 3. Correlate server and client logs
- Each process writes its own log: `{{ paths.uak }} logs --name <NAME> --tail 300` (names are printed by `uak server`, `uak clients` and `uak jobs`).
{% if bp_only %}
- Line them up by timestamp. Tag your own `Print String` lines with where they ran so mixed excerpts stay readable: build the prefix from `Is Dedicated Server`/`Is Server` (e.g. `[SV]`, `[CL]`) and append the actor name and the value. PIE adds `Server: `/`Client N: ` by itself; separate processes do not.
{% else %}
- Line them up by timestamp. Tag your own lines with the net mode so mixed excerpts stay readable:
  `UE_LOG(LogMyGame, Log, TEXT("[NM%d] %s Health=%.1f"), (int32)GetNetMode(), *GetName(), Health);` (1 = dedicated server, 2 = listen server, 3 = client).
{% endif %}
- Engine lines worth searching in every log:
  `rg -n "Login request|Join succeeded|Network ?Failure|Travel ?Failure|Closing connection|TIMED OUT|No owning connection|LogNet: (Warning|Error)" {{ paths.project }}Saved/Logs`

| Log line or symptom | Usual cause |
|---|---|
| `No owning connection for actor X. Function Y will not be processed` | Server RPC called on an actor the client doesn't own: route it through the PlayerController, possessed Pawn or PlayerState, or set the Owner on the server |
| Client disconnected right after an RPC | {% if cpp %}A `_Validate` returned false, or reliable{% else %}Reliable{% endif %} RPC spam overflowed the buffer |
| `TIMED OUT`, network failure | Server hitch or breakpoint, or emulation set too harsh |
| Works for the host, not for clients | Logic runs only on the server, or a client depends on an OnRep that never fired |
{% if cpp %}
| Works for clients, not for the listen host | C++ OnRep functions don't run on the server; call them after setting the value |
{% else %}
| Works for clients, not for the listen host | Logic placed in a client-only branch (`Is Locally Controlled`/`Switch Has Authority` Remote) that the host never runs |
{% endif %}

## 4. Multiplayer PIE (fast iteration)
Play button dropdown > Multiplayer Options (also Editor Preferences > Level Editor > Play):
- Net Mode: {% if dedicated %}Play As Client (starts a dedicated server in the background){% else %}Play As Listen Server{% endif %}; Number of Players 2-3.
- Run Under One Process: OFF for realism. Separate processes keep separate globals, statics, subsystems and timing; ON is faster but shares memory between "machines" and hides bugs.
- Network emulation: Multiplayer Options > Enable Network Emulation (profiles such as Average and Bad).
- Ask the human before changing their editor preferences. A bug counts as fixed only when it is also gone with separate processes (section 1).

## 5. Authority checklist
Run each feature with 2+ clients, `--net bad`, and a late joiner:
{% if bp_only %}
- [ ] Gameplay state changes only on the server (`Switch Has Authority` > Authority); clients ask through Run on Server events on actors they own.
- [ ] Every player, including the late joiner, sees the same state: persistent state lives in replicated variables, not multicasts.
- [ ] The listen host behaves like remote clients.
- [ ] Cosmetics (sound, VFX, UI) run where they are seen; a dedicated server skips them (`Is Dedicated Server`).
- [ ] Input and UI only for pawns where `Is Locally Controlled` is true; no `Get Player Controller` index 0 in server logic.
- [ ] GameMode is server-only; clients read GameState and PlayerState.
- [ ] Replicated actors (`Replicates` on in Class Defaults) are spawned on the server; client-spawned actors stay local.
{% else %}
- [ ] Gameplay state changes only on the server (`HasAuthority()`); clients ask through Server RPCs on actors they own.
- [ ] Every player, including the late joiner, sees the same state: persistent state lives in replicated properties, not multicasts.
- [ ] The listen host behaves like remote clients (OnRep logic is also run on the server).
- [ ] Cosmetics (sound, VFX, UI) run where they are seen; a dedicated server skips them (`GetNetMode() != NM_DedicatedServer`).
- [ ] Input and UI only for `IsLocallyControlled()` pawns; no `GetPlayerController(0)` in server logic.
- [ ] GameMode is server-only; clients read GameState and PlayerState.
- [ ] Replicated actors are spawned on the server with `bReplicates = true`; client-spawned actors stay local.
{% endif %}
- [ ] No rubber-banding or double-applied effects under lag (movement goes through CharacterMovement or prediction, not client-side SetActorLocation).
- [ ] Disconnect and reconnect clean up (Logout, EndPlay) without errors.
- [ ] No new `LogNet` warnings or errors in any log during the scenario.

## Report back
Scenario, topology, client count, `--net` profile, expected vs actual on each machine, log excerpts with timestamps and process names, and the suspected cause (file:line if known).
