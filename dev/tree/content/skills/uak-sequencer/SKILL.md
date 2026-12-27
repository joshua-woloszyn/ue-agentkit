---
name: uak-sequencer
description: "Use when creating, wiring or rendering UE5 Level Sequences and cinematics: ULevelSequence/ALevelSequenceActor/ULevelSequencePlayer playback, Possessable vs Spawnable runtime bindings, Cine Cameras and Camera Cuts, Control Rig/audio/event tracks, Movie Render Graph (MRG) batch rendering, and avoiding Sequencer/UMG/PIE pitfalls."
requires: ["features:sequencer"]
roles: [tech-artist, world-builder, gameplay-engineer]
---
# Sequencer and Movie Render Graph (MRG)

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

{% if cpp %}Add `"LevelSequence"`, `"MovieScene"`, and `"MovieSceneTracks"` to `Build.cs` for runtime playback (and `"MovieRenderPipelineCore"` for MRG automation in Editor modules).{% endif %}

## 1. Runtime Level Sequence playback (`ULevelSequencePlayer`)
- Play sequences via {% if cpp %}`ULevelSequencePlayer::CreateLevelSequencePlayer(World, LevelSequence, PlaybackSettings, OutSequenceActor)`{% else %}`Create Level Sequence Player`{% endif %}, storing the returned `ULevelSequencePlayer*` and `ALevelSequenceActor*` in `UPROPERTY()` references for the duration of playback so GC does not collect them mid-cutscene!
- **Clean gameplay handoff:**
  1. Disable or restrict player movement/input cleanly when a non-interactive cutscene starts (and avoid hard-locking if skipped!).
  2. Bind `Player->OnFinished` and `Player->OnStop` to restore player camera (`SetViewTargetWithBlend`), restore input mode, unhide HUD, and release temporary bindings — **every exit path (natural finish, skip, abort, `EndPlay`) must restore player control**.
{% if multiplayer %}
- **Multiplayer:** keep `bReplicatePlayback = true` on `ALevelSequenceActor` when all clients must watch a synchronized sequence, and guard dedicated-server cosmetic-only tracks (camera cuts, audio, VFX).
{% endif %}

## 2. Possessables, Spawnables, Cine Cameras and Tracks
- **Possessables vs. Spawnables:**
  - Use **Spawnables** for self-contained cutscene-only actors/props (owned by the sequence, spawned on play, destroyed on finish).
  - Use **Possessables** with **Binding Tags** (`ALevelSequenceActor::SetBindingByTag(Tag, Actors, bAllowBindingsFromAsset=false)`) to dynamically bind runtime-spawned player characters or NPCs without fragile per-map actor GUIDs!
- **Cine Cameras (`ACineCameraActor`) & Camera Cuts:** drive cinematic lenses (focal length, aperture, manual/actor focus tracking) on a `ACineCameraActor` bound to the **Camera Cut Track** (`UMovieSceneCameraCutTrack`); always set `When Finished = Restore State` on gameplay-interrupting tracks unless the state should persist after the sequence ends.
- **Control Rig, Audio & Event Tracks:** bind Control Rig tracks on the bound skeletal mesh; for **Event Tracks**, call clean `BlueprintCallable` functions on the bound actor or `ULevelSequenceDirector` (verify null safety when scrubbing in editor where GameMode/PlayerController do not exist!).

## 3. Movie Render Graph (MRG) & headless batch rendering
{% if engine>=5.4 %}
- Prefer **Movie Render Graph (`UMovieGraphConfig`, `UMovieGraphPipeline`)** (UE 5.4+) over legacy Movie Render Queue (`UMoviePipelineQueue`) for composable render passes, anti-aliasing, console variable overrides, and burn-ins; verify exact MRG Python/C++ APIs in `<EngineRoot>/Engine/Plugins/MovieScene/MovieRenderPipeline` via `uak-api-check`.
{% else %}
- Use Movie Render Queue (`UMoviePipelineQueue`, `UMoviePipelineExecutorBase`) and verify exact classes in `<EngineRoot>/Engine/Plugins/MovieScene/MovieRenderPipeline` (`uak-api-check`).
{% endif %}
- **Headless batch rendering (editor closed!):** run `UnrealEditor-Cmd <Project>.uproject <MapPath> -game -MoviePipelineLocalExecutorClass=/Script/MovieRenderPipelineCore.MoviePipelinePythonHostExecutor ... -RenderOffscreen -unattended -nopause -nosplash` (requires a real GPU — never `-nullrhi`, which produces blank frames). Write render outputs outside `Content/` (e.g. `{{ paths.agentkit }}.local/scratch/renders/` or a human-chosen output folder).

## 4. Common pitfalls (avoid!)
- **UMG Widget Animations:** Unreal's `SequencerTools` editor Python API operates on Level Sequences and does **not** cover UMG `UWidgetAnimation` timelines — edit widget animations through UMG/C++ (`PlayAnimation`), not `SequencerTools`.
- **Save before PIE:** save newly edited Level Sequences and bound map actors/Blueprints before running PIE or headless MRG jobs so bindings resolve cleanly.
- **Dedicated server / auto-play:** verify `bAutoPlay` actors do not hijack cameras or spam warnings on dedicated servers or in automated tests.

## 5. Verification
- Compile touched Blueprints/directors and run `{{ paths.uak }} check refs` on the Level Sequence (`LS_`) to verify zero broken possessable/asset references.
- Verify playback start, skip, and `OnFinished` camera/input restoration in PIE or functional test (`{{ paths.uak }} test`), check `{{ paths.uak }} logs --errors` for `LogLevelSequence` / `LogMovieScene` warnings, and inspect key rendered frames via `uak-visual-check` (handing timing/cinematography review to the human).
