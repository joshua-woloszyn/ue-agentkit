---
name: uak-map
description: "Use when the human asks to build, fill, refresh or rebuild the impact map (the cache of package headers that `uak impact` reads): the one command that fills it ahead of time, how long to let it run, when to run it again and what to tell the human."
---
# Fill the impact map: `uak impact --fill`

`uak impact` keeps what it read from each `.uasset` and `.umap` in the impact map, `{{ paths.agentkit }}.local/impact-cache.json.gz`, and on each lookup reads only new or changed packages. On a large project lookups say `incomplete:` until the map is full; `--fill` fills it ahead of time.

1. Run `{{ paths.uak }} impact --fill` (cmd/PowerShell: `{{ paths.uak_cmd }} impact --fill`) with the longest command timeout your tool allows{% if agents:claude %} (Claude Code: 600000 ms){% endif %}, or in the background. It stops itself after 8 minutes and saves what it read every minute, so a run cut short keeps nearly all of it.
2. Its answer is the line that starts with `impact map` (lines that start with `uak impact --fill:` are progress). While the answer ends with `Run the same command again to continue.`, run it again: each run goes on where the last one stopped.
3. Tell the human the answer in one or two sentences, with what any further line (busy, cloud-only, not a package, folders not listed) says to do.

## Options & safety
- `--rebuild` reads every package again: only when the human asks to start over. A rebuild cut short is continued without `--rebuild`, as its line says.
- `--under /Game/Folder` fills one folder only.
- It can run with the editor open. It starts no editor and changes no project file; it writes only the map (never edit or delete that file).

## Verification
- Confirm the final `impact map` line no longer ends with `Run the same command again to continue.`
- Report total packages cached plus any skipped/cloud-only or folder warnings to the human.
