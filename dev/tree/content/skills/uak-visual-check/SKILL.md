---
name: uak-visual-check
description: "Use when visually verifying UE levels, UMG, materials, lighting, or VFX in the live editor or PIE."
requires: [editor_link]
roles: [qa-engineer, ui-engineer, tech-artist, world-builder, blueprint-engineer]
---
# Visual verification and PIE playtest loop ({{ engine.label }})

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

Headless `-nullrhi` runs cannot render viewports or screenshots. Visual verification requires the live editor link (`{{ paths.uak }} editor` if not already running; check `uak-editor` first).

## 1. Prepare a clean capture target
- Put temporary captures under `{{ paths.agentkit }}.local/scratch/visual/` (machine-local, never in version control{% if hooks %}; the hooks{{ hooks_scope }} keep agents out of `Saved/`{% endif %}). Never save capture images inside `Content/`.
- Confirm the intended map is loaded before capturing (the editor may open on an untitled map). If switching maps would discard the human's unsaved level changes (`get_dirty_map_packages()`), stop and ask the human to save first.
- If you edited Niagara systems or MetaSound sources, save those assets before starting PIE.

## 2. Capture viewport or PIE output
{% if native_mcp %}
1. Discover live visual/capture and PIE tools first: call `list_toolsets`, then `{{ mcp_describe }}` on any scene-capture, viewport, screenshot, or PIE/play toolset listed (for example scene-capture toolsets on UE 5.9, or `SceneTools` / `EditorAppToolset` on UE 5.8). Never guess tool names or argument schemas.
2. Position the editor camera or spawn a temporary `SceneCapture2D` / camera view only if the toolset supports it, or capture the active viewport / PIE frame directly to `{{ paths.agentkit }}.local/scratch/visual/<name>.png`.
{% if engine>=5.9 %}
3. If `PythonScriptingTools` (`execute_python`) is listed and no dedicated capture tool fits, use the editor Python capture path below (keep calls short and never leave PIE running).
{% else %}
3. If stock 5.8 native toolsets expose no screenshot or PIE tool, do not fake a capture: tell the human which map, camera position or widget to open and what to check, or ask whether they want the AgentKitBridge link enabled.
{% endif %}
{% endif %}
{% if !native_mcp %}
1. Save a short capture script to `{{ paths.agentkit }}.local/scratch/capture_view.py` and run it via `{{ paths.uak }} py {{ paths.agentkit }}.local/scratch/capture_view.py --live` (or `ue_run_python`):
{% elif engine>=5.9 %}
### Editor Python capture fallback (UE 5.9 `execute_python`)
Run a short script via `execute_python` (or `{{ paths.uak }} py {{ paths.agentkit }}.local/scratch/capture_view.py --live`):
{% endif %}
{% if !native_mcp %}
```python
import os
import unreal

proj_dir = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
out_dir = os.path.join(proj_dir, "{{ paths.agentkit }}.local", "scratch", "visual")
os.makedirs(out_dir, exist_ok=True)
out_file = os.path.join(out_dir, "check_viewport.png")

{% if ue5 %}
# Position viewport camera if desired:
ues = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
# ues.set_level_viewport_camera_info(unreal.Vector(0, -400, 150), unreal.Rotator(-10, 90, 0))
{% else %}
# Position viewport camera if desired (UE4):
# unreal.EditorLevelLibrary.set_level_viewport_camera_info(unreal.Vector(0, -400, 150), unreal.Rotator(-10, 90, 0))
{% endif %}
task = unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, out_file)
print("capture requested:", out_file, "valid:", task is not None)
```
2. For PIE checks (UI layout, runtime spawns, VFX playback):
{% if ue5 %}
   - Start PIE with `les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem); les.editor_play_simulate()` (or ask the human to press Play for player-controller input PIE if needed).
   - Take the capture in a separate short call once PIE has rendered a frame (never sleep in a game-thread Python call).
   - Always stop PIE cleanly before any further asset edit: `les.editor_request_end_play()` and verify `not les.is_in_play_in_editor()`.
{% else %}
   - On UE4, ask the human to start/stop PIE (or use `unreal.EditorLevelLibrary.editor_play_simulate()` where available; never sleep in a game-thread Python call) and confirm PIE has stopped before any further asset edit.
{% endif %}
{% elif engine>=5.9 %}
```python
import os
import unreal

proj_dir = unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir())
out_dir = os.path.join(proj_dir, "{{ paths.agentkit }}.local", "scratch", "visual")
os.makedirs(out_dir, exist_ok=True)
out_file = os.path.join(out_dir, "check_viewport.png")

ues = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
# ues.set_level_viewport_camera_info(unreal.Vector(0, -400, 150), unreal.Rotator(-10, 90, 0))
task = unreal.AutomationLibrary.take_high_res_screenshot(1280, 720, out_file)
print("capture requested:", out_file, "valid:", task is not None)
```
- For PIE checks, start via `les = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem); les.editor_play_simulate()`, capture in a separate short call once a frame renders (never sleep on the game thread), and stop with `les.editor_request_end_play()` (`not les.is_in_play_in_editor()`) before any asset edit.
{% endif %}

## 3. Inspect the rendered image
Open the saved PNG directly (if your agent host supports image viewing) and check against the task's acceptance criteria:
- **UI / UMG:** overlapping text or widgets, clipped labels, broken DPI/anchoring, wrong Z-order, hidden focus highlights.
- **Materials & lighting:** default grey checkerboard / WorldGridMaterial, blown-out or pitch-black exposure, missing textures, unintended Lumen noise or harsh emissive bloom.
- **Geometry & VFX:** wrong scale/orientation, z-fighting, floating/clipped actors, Niagara emitters visibly clipping or disappearing due to missing fixed GPU bounds.
- Check `{{ paths.uak }} logs --errors` right after PIE to confirm no `Accessed None`, missing asset, or shader compile error occurred during the visual pass.

## 4. Clean up and report honestly
1. Confirm PIE is stopped (`not is_in_play_in_editor()`) and remove any temporary capture actors you placed (if not undone via `ScopedEditorTransaction`).
2. Delete temporary PNGs under `{{ paths.agentkit }}.local/scratch/visual/` once inspected unless the human asked to keep them.
3. In your hand-back, separate:
   - **Observed directly:** exact map/camera/widget captured, what the image confirmed, and log status (`{{ paths.uak }} logs --errors`).
   - **Still needs human eyes:** motion smoothness, feel/responsiveness, audio mix, interactive gamepad/mouse flow, or anything a still frame cannot prove.
