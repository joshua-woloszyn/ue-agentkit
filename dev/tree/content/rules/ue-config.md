---
id: ue-config
title: Config (.ini) files
description: "Read before editing any .ini: the config hierarchy, +/-/!/. array syntax, platform overrides, CVars, and files you must never edit."
placement: config
applies_to: ["Config/**", "Plugins/**/Config/**"]
---
## Essentials
- Edit committed `Config/Default<Category>.ini` (Engine, Game, Input, Editor, GameplayTags, ...). Never edit `Saved/Config/` (per-user, regenerated) or engine `Base*.ini`.
- Layering: engine `Base*.ini` -> project `Default*.ini` -> platform `Config/<Platform>/<Platform><Category>.ini` -> `Saved/Config` user layer. Later layers win.
- Sections are `[/Script/<Module>.<Class>]` for {% if cpp %}`UCLASS(config=...)` + `UPROPERTY(Config)` properties{% else %}the engine or plugin class that owns the settings{% endif %}.
- Arrays: `+Key=V` appends if absent, `.Key=V` appends even if duplicate, `-Key=V` removes an exact match (same text, spacing included), `!Key=ClearArray` empties it. Avoid a plain `Key=V` on array properties.
- Platform folders are `Windows`, `Mac`, `Linux`, `Android`, `IOS` (not `Win64`).
- CVars: `[SystemSettings]` in `DefaultEngine.ini`; renderer settings under `[/Script/Engine.RendererSettings]`; device-specific values in `DefaultDeviceProfiles.ini`.
- The editor's Project Settings write these same files. If the editor is open, your edit can be overwritten: change it via Project Settings (editor link) or with the editor closed.
- Keep existing encoding, BOM and line endings; edit with minimal diffs and do not reorder sections.
- Renames of reflected types go in `[CoreRedirects]` in `DefaultEngine.ini`.
- No secrets (online-service client secrets, keys) in config edits; ask the human.

<!-- details -->
## Details
### Full load order (simplified)
1. `Engine/Config/Base.ini`, `Engine/Config/Base<Category>.ini`
2. `Engine/Config/<Platform>/Base<Platform><Category>.ini`
3. `<Project>/Config/Default<Category>.ini`
4. `Engine/Config/<Platform>/<Platform><Category>.ini`
5. `<Project>/Config/<Platform>/<Platform><Category>.ini`
6. `<Project>/Saved/Config/<PlatformName>/<Category>.ini` (generated, per user)
Plugins add `Plugins/<Plugin>/Config/Default<Plugin>.ini` (and can extend other categories).

### Syntax examples
```ini
[/Script/EngineSettings.GameMapsSettings]
GameDefaultMap=/Game/Maps/L_Main.L_Main

[/Script/Engine.Engine]
+ActiveGameNameRedirects=(OldGameName="/Script/OldGame",NewGameName="/Script/NewGame")

[CoreRedirects]
+ClassRedirects=(OldName="/Script/MyGame.OldPickup",NewName="/Script/MyGame.Pickup")
+PropertyRedirects=(OldName="/Script/MyGame.Pickup.Amt",NewName="/Script/MyGame.Pickup.Amount")

[SystemSettings]
r.Shadow.MaxResolution=2048
```
- Struct values use `(Field=Value,Other="Text")`; object and class references use full paths.
- Comments start with `;`. Copy section names exactly from existing files or the class's module path.

{% if cpp %}
### Code side
- `UCLASS(config=Game, defaultconfig)` marks settings that belong in `Default*.ini`; persist programmatic changes there with {% if ue5 %}`TryUpdateDefaultConfigFile()` (replaces `UpdateDefaultConfigFile()` since 5.0){% else %}`UpdateDefaultConfigFile()`{% endif %}.
- `UDeveloperSettings` subclasses appear in Project Settings automatically and read `Config` properties.
- Read at runtime with `GetDefault<UMySettings>()`; do not cache values that hot-reload in the editor.
{% endif %}

### Per-user and editor files
- `DefaultEditorPerProjectUserSettings.ini` holds committed defaults for per-user editor settings; the live copy is in `Saved/Config/`.
- `DefaultEditor.ini` is editor-only; never put runtime settings there.

### Verification
{% if bridge %}
- In a running editor: `{{ paths.uak }} console "r.Shadow.MaxResolution"` prints a CVar's current value and where it was set.
{% elif native_mcp %}
- In a running editor: the `SearchCVars` tool (EditorToolset's `EditorAppToolset`) returns a CVar's current value; typing the CVar name in the editor's console also shows where it was set.
{% else %}
- In a running editor, typing a CVar name in the console (e.g. `r.Shadow.MaxResolution`) prints its current value and where it was set.
{% endif %}
- After editing, confirm no duplicate sections or broken struct parentheses, then run the affected feature or `{{ paths.uak }} test`.
