---
name: uak-audio
description: "Use when building or debugging Unreal audio with MetaSounds, Quartz, Submixes and Audio Modulation: preventing MetaSound pin-type crash bugs, save-before-PIE, UAudioComponent pooling and lifetime, attenuation and concurrency voice budgets, submix effects, and quantized Quartz triggering."
requires: ["features:metasounds"]
roles: [tech-artist, world-builder, gameplay-engineer]
---
# Audio: MetaSounds, Quartz, Submixes and Audio Modulation

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

{% if cpp %}Add `"MetasoundEngine"` and `"AudioMixer"` (plus `"AudioModulation"` when using Control Buses) to `Build.cs` when calling MetaSound/Audio C++ APIs.{% endif %}

## 1. MetaSound crash guards (pin types & save-before-PIE)
- **Exact pin & parameter types (critical live-editor crash guard):** MetaSound graphs strictly separate `Audio`, `Float`, `Int32`, `Bool`, `String`, `Trigger`, `Time`, and `WaveAsset` pins. Connecting a scalar (`Float`) pin directly to an `Audio` buffer pin (or vice versa without an explicit converter node), or calling the wrong typed setter (`SetFloatParameter` on an `Int32`/`Trigger` input), can crash the live editor or silently drop sound! Always verify the input's exact declared type on the `MS_` asset before wiring or scripting parameters.
- **Save before PIE:** explicitly save modified MetaSound Sources (`MS_`) and MetaSound Patches before starting PIE so live compilation does not crash the audio thread.
- **Trigger parameters vs. continuous parameters:** use `Trigger` inputs (`SetTriggerParameter(TEXT("OnImpact"))`) for discrete events and `Float`/`Bool` inputs for continuous modulation; always keep an `OnFinished` trigger wired on one-shot MetaSound Sources so voices terminate cleanly instead of leaking active channels forever!

## 2. `UAudioComponent` pooling, lifetime, attenuation and concurrency
- **One-shots vs. persistent loops:**
  - Fire-and-forget spatial one-shots: {% if cpp %}`UGameplayStatics::PlaySoundAtLocation` or `SpawnSoundAttached` (`bAutoDestroy = true`){% else %}`Play Sound at Location` / `Spawn Sound Attached` (`Auto Destroy = true`){% endif %}.
  - Looping or dynamically modulated sounds (engine hum, wind, charge-up): keep a cached `UPROPERTY()` `UAudioComponent` (created once or attached), start/stop via `Play()` / `FadeOut()` / `Stop()`, and always stop/clean up in `EndPlay`.
- **Attenuation (`USoundAttenuation`, `ATT_`):** assign explicit falloff distances, spatialization, and occlusion settings to every 3D gameplay sound so distant sounds virtualize or cull cleanly.
- **Concurrency (`USoundConcurrency`):** put rapid-fire sounds (footsteps, gunfire, impacts, UI ticks) in a Concurrency group with explicit `MaxCount` and resolution rule (`StopOldest`, `StopQuietest`, or `PreventNew`) so voice counts stay bounded under chaotic gameplay.

## 3. Submixes, Audio Modulation and Quartz
- **Submixes (`USoundSubmix`):** route sounds through clean category submixes (`Master -> SFX / Music / VO / UI`) for volume sliders, side-chain ducking, and shared reverb/EQ sends (never apply expensive per-voice DSP effects when a shared submix effect works).
- **Audio Modulation (`AudioModulation` plugin):** use `USoundControlBus` + `USoundControlBusMix` to drive dynamic mix states (low-health muffle, underwater filter, pause ducking) cleanly without mutating individual assets.
- **Quartz (`UQuartzSubsystem` / `UQuartzClockHandle`):** for beat/bar-synchronized music layers, rhythmic abilities, or weapon cadences, create and start a named Quartz clock on `UQuartzSubsystem`, then schedule playback via `PlayQuantized` (`FQuartzQuantizationBoundary`) instead of frame-jittered gameplay timers.

## 4. Verification
- Live/PIE debug console:
  - `stat Audio` (active voice count, audio render thread ms);
  - `au.Debug.Sounds 1` (lists active playing sounds, attenuation distances, and silent/virtualized voices — confirm one-shot MetaSounds disappear after finishing!);
  - `au.Debug.SoundMixes 1` / `au.Debug.Submixes 1`.
- Check `{{ paths.uak }} logs --errors` (and `rg -n "LogMetaSound|LogAudio" {{ paths.project }}Saved/Logs/{{ project.name }}.log`) for missing `OnFinished`, parameter type mismatches, or voice starvation warnings.
- Ask the human to verify audible playback, mix balance, and spatial attenuation in PIE (agents cannot hear audio).
