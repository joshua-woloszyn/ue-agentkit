---
name: uak-profile
description: "Use when investigating performance or memory - low FPS, hitches, slow ticks, render or GPU bottlenecks, high memory or leaks, slow loading, or network bandwidth in multiplayer - with stat commands, Unreal Insights traces, the CSV profiler and memreport, and when naming your own code in a trace (C++ trace scopes, Blueprint named events) so a change can be measured before and after."
---
# Profile {{ project.name }} ({{ engine.label }})

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

## 0. Ground rules
- Measure before and after every change: same map, camera path, build config and machine.
- Use Development or Test builds, standalone (`-game`) or packaged. PIE and Debug builds distort the numbers. Uncap the frame rate: `r.VSync 0`, `t.MaxFPS 0`.
- Agents can't watch the screen: prefer outputs written to disk (CSV, memreport, logs). Hand `.utrace` files to the human for Unreal Insights, or ask them to export the timers you need.
- Engine root: `{{ paths.uak }} info`. `<EditorBinary>` below = `<EngineRoot>/Engine/Binaries/Win64/{% if ue4 %}UE4Editor.exe{% else %}UnrealEditor.exe{% endif %}`.

## 1. Quick look: stat commands
Type them in the game/editor console{% if bridge %}, or send them with `{{ paths.uak }} console "stat unit"` over the editor link{% elif native_mcp, engine>=5.9 %} (or via the editor's console toolset when listed; otherwise ask the human){% elif native_mcp %} (ask the human: the 5.8 native editor link has no console tool){% endif %}.
- `stat unit`: Frame, Game (game thread), Draw (render thread), GPU{% if ue5 %}, RHIT{% endif %} in ms. Whichever is close to Frame is the bottleneck.
- Then narrow down: `stat game` (ticks), `stat gpu`, `stat scenerendering` (draw calls, primitives), `stat anim`, `stat streaming`, `stat memory`{% if multiplayer %}, `stat net`{% endif %}; `stat unitgraph` to see hitches; `stat none` clears.

## 2. Unreal Insights trace (CPU/GPU timing)
Launch standalone with tracing:
```
"<EditorBinary>" "<abs path>/{{ project.uproject }}" /Game/Maps/MyMap -game -trace=cpu,gpu,frame,bookmark,log -statnamedevents -tracehost=127.0.0.1
```
- `-tracehost=127.0.0.1` streams to the local trace store (start `<EngineRoot>/Engine/Binaries/Win64/UnrealInsights.exe` first if nothing is listening). `-tracefile=<path>.utrace` writes a file instead on versions that support it.
- Already running: {% if ue5 %}`trace.start cpu,gpu,frame,bookmark,log`, reproduce, `trace.stop` (if `trace.start` is unknown in your build, use `trace.file` or `trace.send 127.0.0.1`){% else %}`trace.send 127.0.0.1 cpu,frame,bookmark,log` (or `trace.file`), reproduce, `trace.stop`{% endif %}.
- Memory: a separate capture with `-trace=memory` added (high overhead; older engines may need `memalloc,callstack,module`), then Memory Insights.
- Packaged Development/Test builds accept the same flags.
{% if bp_only %}
- Blueprint functions and events appear by name in the CPU track when named events are on (`-statnamedevents` above, or `stat namedevents` in a running session){% if ue4 %}; check the trace, older engines may show less{% endif %}. Wrap expensive work in its own function so it gets its own row.
{% if engine>=5.5 %}
- Mark moments in the timeline from Blueprint: `Execute Console Command` with `Trace.Bookmark WaveStart` (one word).
{% endif %}
- Native trace scopes (`TRACE_CPUPROFILER_EVENT_SCOPE`) need C++{% if !modules, !targets, !plugin_project %}, which converts this Blueprint-only project{% endif %}: the human's approval.

{% else %}
- Name your own code in the trace (`#include "ProfilingDebugging/CpuProfilerTrace.h"`):
```cpp
void UMyInventory::Rebuild()
{
    TRACE_CPUPROFILER_EVENT_SCOPE(UMyInventory_Rebuild);
    // ... work ...
}
// mark moments in the timeline:
TRACE_BOOKMARK(TEXT("Wave %d start"), WaveIndex);
```

{% endif %}
## 3. CSV profiler (numbers an agent can read)
- Console: `csvprofile start`, play the scenario, `csvprofile stop` -> `{{ paths.project }}Saved/Profiling/CSV/*.csv` (packaged builds write to their own Saved folder).
- One row per frame; columns such as FrameTime, GameThreadTime, RenderThreadTime and GPUTime (names vary by version). Compute average, p95 and max of FrameTime with a short Python script and compare runs.

## 4. Memory
- `memreport -full` (console{% if bridge %}, or `{{ paths.uak }} console "memreport -full"`{% endif %}) writes `{{ paths.project }}Saved/Profiling/MemReports/<timestamp>/*.memreport`, a text file: object counts and sizes per class, textures, RHI and pool memory. Take one before and one after the scenario and diff the top entries.
- `obj list class=Texture2D` lists instances of one class; counts that keep growing between reports point to leaks.
- LLM (Low Level Memory tracker): launch with `-llm`, then `stat llm` or `stat llmfull`.
{% if multiplayer %}

## 5. Network profiling
- Networking Insights: add `-trace=net,cpu,frame,log -NetTrace=1` to the server and to one client (`-NetTrace` sets the detail level; 1 is usually enough). `{{ paths.uak }} server` and `clients` take no extra flags, so start traced processes by hand:
  - server: `"<EditorBinary>" "<abs path>/{{ project.uproject }}" /Game/Maps/MyMap -server -log -trace=net,cpu,frame,log -NetTrace=1 -tracehost=127.0.0.1`
  - client: `"<EditorBinary>" "<abs path>/{{ project.uproject }}" 127.0.0.1:7777 -game -log -trace=net,cpu,frame,log -NetTrace=1 -tracehost=127.0.0.1`
- In the Networking Insights view, check bits per actor, property and RPC per packet. Usual suspects: properties that change every frame, large RPC payloads, reliable RPC spam, too many relevant actors (NetCullDistanceSquared, NetUpdateFrequency, dormancy).
- `stat net` shows live ping, packet loss and bytes in/out per second.
{% endif %}

## Report back
Scenario, build config, before/after numbers (ms or MB, averages and worst case), the bottleneck (game thread, render thread, GPU, memory{% if multiplayer %}, network{% endif %}), the change made and its measured effect.
