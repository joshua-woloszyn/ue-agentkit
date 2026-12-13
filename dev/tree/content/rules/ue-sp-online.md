---
id: ue-sp-online
title: Single-player with online features
description: "Read before adding leaderboards, achievements, stats or cloud saves to a single-player game: online services without replication."
requires: [sp_online]
placement: root
all_roles: true
applies_to: ["Source/**", "Plugins/**/Source/**", "Config/DefaultEngine.ini"]
---
## Essentials
- Online features talk to a platform service; the game itself is single-player: no replication, RPCs, sessions or server targets.
{% if bp_only %}
- Backend: `{{ net.backend }}`. Blueprint uses the Online Subsystem v1 nodes{% if engine>=5.1 %}; Online Services has none{% endif %}.
- Gate every feature on a logged-in user (Steam: the running client; others: `Show External Login UI`); the game must run fully offline.
- All nodes are async: handle On Success and On Failure, never block gameplay waiting on the service.
{% else %}
- Backend: `{{ net.backend }}`. Follow the API the project already uses: OSSv1 (`IOnlineSubsystem::Get()`){% if engine>=5.1 %} or Online Services (`UE::Online::GetServices()`){% endif %}.
- Log in first (`AutoLogin`/`Login`) and gate every feature on a logged-in user; the game must run fully offline.
- All calls are async: bind the completion delegate, check the result, never block gameplay waiting on the service.
{% endif %}
- Achievement, stat and leaderboard IDs must match the platform portal exactly; keep them in one config or DataTable and never invent IDs.
- Cloud saves: write locally first, then upload; resolve conflicts by save version/timestamp and ask the player when unsure.
- Never print, log or commit keys or client secrets; config that needs them goes to the human.
- Steam features do not initialize in PIE: test in standalone with the Steam client running.

<!-- details -->
## Details
{% if bp_only %}
### Blueprint nodes
- Achievements: `Cache Achievements` (and `Cache Achievement Descriptions`) once after login, then {% if engine>=5.5 %}`Write Progress`{% else %}`Write Achievement Progress`{% endif %} (Progress 0-100); read back with `Get Cached Achievement Progress`.
- Leaderboards: `Write Leaderboard Integer` (Stat Name, value); read with `Read Leaderboard Integer`.
- Stats, cloud files and title files have no Blueprint nodes: they need a plugin or C++{% if !modules, !targets, !plugin_project %}, and either converts this project to C++{% endif %} (the human's approval). Until then keep saves local (Steam Auto-Cloud needs no code, see below).
- These nodes are the only path in this Blueprint-only project: keep all writes in one place (e.g. the GameInstance) instead of scattered graphs.
{% else %}
### OSSv1 interfaces
- Achievements: `IOnlineAchievementsPtr` - `QueryAchievements` once after login, then `WriteAchievements` with an `FOnlineAchievementsWrite` (progress 0-100).
- Leaderboards: `IOnlineLeaderboardsPtr` - `WriteLeaderboards(SessionName, PlayerId, WriteObject)` + `FlushLeaderboards`; read with `ReadLeaderboards`/`ReadLeaderboardsAroundRank` where supported.
- Stats: `IOnlineStatsPtr` (`UpdateStats`, `QueryStats`) on backends that implement it.
- Cloud files: `IOnlineUserCloudPtr` - `EnumerateUserFiles`, `ReadUserFile`, `WriteUserFile`; title files via `IOnlineTitleFilePtr`.
- Blueprint nodes (achievement write/query proxies) exist for designers; keep one C++ path as the source of truth.
{% endif %}

{% if engine>=5.1, cpp %}
### Online Services interfaces
- `GetAchievementsInterface()`, `GetLeaderboardsInterface()`, `GetStatsInterface()`, `GetUserFileInterface()`, `GetTitleFileInterface()`; results arrive via `.OnComplete(...)` on the returned async handle.
- Availability differs per backend; check the interface pointer before use.
{% endif %}

### Offline and failure handling
- Queue achievement and stat writes while offline and flush after login; make them idempotent.
- Leaderboard submission failures must not lose the local best score.
- Show platform UI (overlays) only through the platform interfaces; never assume an overlay exists.

### Cloud save conflicts
- Keep a monotonic save version plus timestamp in the save header.
- On conflict show both (time, progress) and let the player choose; never silently overwrite the newer save.
- Steam Auto-Cloud can sync save folders without code (configured in Steamworks); do not combine it with manual cloud writes for the same files.

### Testing
- Null subsystem stubs most of these interfaces; test real behaviour in standalone or packaged builds against a dev/sandbox environment.
- Reset test achievements and stats through the platform's dev tools, never by shipping debug code.
