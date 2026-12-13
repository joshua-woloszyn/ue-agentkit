---
id: ue-online-services
title: Online services and sessions
description: "Read before touching login, sessions, lobbies, presence, EOS or Steam integration: OSSv1 vs Online Services, async patterns, CommonUser and anti-cheat."
requires: [multiplayer, "net.backend=eos|steam|custom"]
placement: root
applies_to: ["Source/**", "Plugins/**/Source/**", "Config/DefaultEngine.ini"]
---
## Essentials
{% if bp_only %}
- Backend `{{ net.backend }}`. Blueprint reaches Online Subsystem v1 (`[OnlineSubsystem]`) through the Online nodes{% if engine>=5.1 %}; Online Services has none{% endif %}.
{% if net.backend=steam %}
- Steam: `OnlineSubsystemSteam`. It does not initialize in PIE: test standalone with the Steam client running.
{% elif net.backend=eos %}
- EOS: `OnlineSubsystemEOS`. Local logins use the EOS Dev Auth Tool (`developer` credentials).
{% endif %}
- Sessions: `Create Session` (also starts it) -> `Open Level` with `listen` in Options; clients `Find Sessions` -> `Join Session` (travels on success); `Destroy Session` on leave. Handle On Failure on every node.
- Login, custom session settings, presence and friends have no nodes beyond `Show External Login UI`: a plugin (`CommonUser`) or C++ needs the human's approval.
- Identify players by the PlayerState's `Get Unique Net Id`, not display names.
{% else %}
- Backend `{{ net.backend }}`. Use the API the project already uses: Online Subsystem v1 (`[OnlineSubsystem]`, `IOnlineSubsystem::Get()`){% if engine>=5.1 %} or Online Services (`[OnlineServices]`, `UE::Online::GetServices()`){% endif %}. Never mix both in one feature.
{% if net.backend=steam %}
- Steam: OSSv1 `OnlineSubsystemSteam` (no first-party Online Services Steam plugin). Steam does not initialize in PIE: test standalone with the Steam client running.
{% elif net.backend=eos %}
- EOS: `OnlineSubsystemEOS` (OSSv1) or `OnlineServicesEOS`/`OnlineServicesEOSGS`. Local logins use the EOS Dev Auth Tool (`developer` credentials).
{% endif %}
- Every call is async: bind the completion delegate first, check the result, remove the handle, handle failure (offline, logged out, timeout).
- Sessions: login -> `CreateSession(NAME_GameSession)` -> `StartSession`; client `FindSessions` -> `JoinSession` -> `GetResolvedConnectString` -> `ClientTravel`; `DestroySession` on leave.
- Replicate identity as `FUniqueNetIdRepl` (`APlayerState::GetUniqueId()`), not display names.
- If Lyra's `CommonUser` plugin is in the project, use it for login and sessions.
{% endif %}
- Never print, log or commit credentials (EOS client secret, Steam Web API keys); ask the human.
- Anti-cheat (EOS Anti-Cheat, VAC) needs packaged builds and portal setup; it never replaces server validation.

<!-- details -->
## Details
{% if bp_only %}
### Blueprint online nodes
- Session nodes (category Online > Session): `Create Session` (Public Connections, Use LAN{% if engine>=5.5 %}, Use Lobbies If Available{% endif %}; it advertises, uses presence and allows join in progress), `Find Sessions` (results: `Get Server Name`, `Get Current Players`, `Get Max Players`, `Get Ping in Ms`), `Join Session`, `Destroy Session`. Each takes the local PlayerController and has On Success/On Failure.
- They always use the default game session and have no custom keys or search filters. Matchmaking data, lobbies, presence, friends and invites need a plugin (`CommonUser`, Advanced Sessions) or C++: the human's approval{% if !modules, !targets, !plugin_project %}, since a code plugin converts this project to C++{% endif %}.
- `Show External Login UI` and `Logout` are the only identity nodes; Steam logs in through the running Steam client.
{% else %}
### OSSv1 essentials
- Interfaces: `Online::GetSessionInterface(World)`, `GetIdentityInterface()`, `GetFriendsInterface()`, `GetPresenceInterface()`; `IOnlineSubsystem::Get(STEAM_SUBSYSTEM)` for a specific one.
- Delegates: `Sessions->AddOnCreateSessionCompleteDelegate_Handle(...)` then `ClearOnCreateSessionCompleteDelegate_Handle(Handle)` when done.
- Settings: `FOnlineSessionSettings` (`NumPublicConnections`, `bShouldAdvertise`, `bUsesPresence`, `bAllowJoinInProgress`, `bIsLANMatch`{% if ue5 %}, `bUseLobbiesIfAvailable`{% endif %}); custom keys via `Settings.Set(FName, Value, EOnlineDataAdvertisementType::ViaOnlineServiceAndPing)`.
- Identity: `Login(LocalUserNum, FOnlineAccountCredentials)` or `AutoLogin`; `GetUniquePlayerId(LocalUserNum)`.
{% endif %}
- Config shape:
```ini
[OnlineSubsystem]
DefaultPlatformService=Steam
[OnlineSubsystemSteam]
bEnabled=true
SteamDevAppId=480
```
  The Steam/EOS net driver definitions differ per engine version; copy them from Epic's docs for {{ engine.label }} rather than from memory.

{% if engine>=5.1, cpp %}
### Online Services (OSSv2)
- `IOnlineServicesPtr Services = UE::Online::GetServices();` then `Services->GetAuthInterface()`, `GetSessionsInterface()`, `GetLobbiesInterface()`, `GetPresenceInterface()`.
- Calls return a `TOnlineAsyncOpHandle`; attach `.OnComplete(this, &ThisClass::Handler)` and check `Result.IsOk()`.
- Selected by `DefaultServices=` under `[OnlineServices]` in `DefaultEngine.ini`. Plugins (recent engines): `OnlineServicesEOS`, `OnlineServicesEOSGS`, `OnlineServicesNull`, `OnlineServicesOSSAdapter` (wraps an OSSv1 subsystem).
{% endif %}

### Sessions and travel
{% if bp_only %}
- The listen host runs `Create Session`, then `Open Level` with `listen` in Options.{% if dedicated %} A dedicated server has no local PlayerController, so the session nodes cannot register it: that needs C++ or a plugin (the human's approval).{% endif %}
- `Join Session` resolves the connect string and travels by itself; do not call `Open Level` after it.
- Always `Destroy Session` before creating a new one; "session already exists" errors usually mean a missing `Destroy Session`.
{% else %}
- The host creates the session before or while opening the listen map (`?listen`) or the dedicated server registers it at startup{% if dedicated %} (server-side login/credentials per backend){% endif %}.
- Clients join, resolve the connect string and `ClientTravel(Url, TRAVEL_Absolute)`.
- Register players (`RegisterPlayers`) where the backend tracks session membership; unregister on logout.
- Always destroy stale sessions before creating a new one with the same name; "session already exists" errors usually mean a missing `DestroySession`.
{% endif %}

### Testing
- Null backend for local iteration: `DefaultPlatformService=Null`{% if engine>=5.1, cpp %} or `OnlineServicesNull`{% endif %}; LAN matches with {% if bp_only %}Use LAN{% else %}`bIsLANMatch`{% endif %}.
- Real backends: standalone or packaged clients, separate machines or accounts per player; Steam needs `steam_appid.txt`/`SteamDevAppId` in development.
- Log categories: `LogOnline`, `LogOnlineSession`, `LogOnlineIdentity`{% if net.backend=eos %}, `LogEOS`, `LogEOSSDK`{% endif %}.

### Anti-cheat notes
- Client anti-cheat detects tampering; it does not make client data trustworthy. Keep authority and validation on the server.
- EOS Anti-Cheat requires the bootstrapper and protected client builds; plan it in packaging, not in editor code.
