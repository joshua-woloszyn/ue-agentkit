---
id: vcs-plastic
title: Plastic SCM (Unity Version Control)
description: "Read before modifying, adding, moving or checking in files in this Plastic/Unity Version Control workspace: cm commands, locks, ignore rules and branches."
requires: [plastic]
placement: root
all_roles: true
applies_to: ["**"]
---
## Essentials
- CLI is `cm`. Start with `cm status` to see pending changes (yours and the human's) and the current branch.
- Lockable binaries (`.uasset`, `.umap`, per the server's lock rules) need `cm checkout <file>` (`cm co`) before editing; if the lock is held elsewhere, stop and report who holds it.
- New files: `cm add <path>`. Moves/renames of source files: `cm move`; assets are renamed in the editor so redirectors are created.
- Never `cm checkin` (`cm ci`), `cm switch`, `cm update` or delete files without the human's confirmation; updating while the editor is open swaps assets under it.
- Never `cm undo` changes you did not make in this task.
- Ignore rules live in `ignore.conf` at the workspace root: `Binaries`, `Intermediate`, `Saved`, `DerivedDataCache`, `.vs`, `*.sln`. Never add generated folders.
- Checkin comments (`-c="..."`): `[Area] Summary` + why + how verified.

<!-- details -->
## Details
### At task start
- `cm checkconnection` confirms the server is reachable and your credentials are valid. If it fails or reports an authentication problem, stop and ask the human to log in again (agents cannot); do not retry in a loop.

### Typical sequence
1. `cm status` (pending changes, branch); `cm wi` for workspace info if unsure which workspace you are in.
2. `cm co <asset>` for lockable files before saving them; plain text files can be edited directly and show up as changed.
3. `cm add` new files; `cm status --added --changed` to review.
4. `cm diff <file>` for text changes; binaries are described by asset path and change.
5. Hand over: list the pending changes for the human to check in (or check in only when explicitly asked).

### Locks and branches
- Lock rules are configured on the server (`lock.conf`); locks are typically per branch. Locked files stay locked until checkin or `cm undo` of the checkout.
- Branch-per-task is common: create or switch branches only when asked. Merges of binary assets cannot be resolved automatically; report conflicts to the human.
{% if ue5 %}
- World Partition maps store actors in `__ExternalActors__`; each touched actor is its own file to check out or add.
{% endif %}

{% if vcs_local %}
### AgentKit's files
- They are local to this computer (the setup's choice): never `cm add`, check out or check them in. A private `ignore.conf` at the workspace root lists them when setup could write one.

{% endif %}
### Partial workspaces (Gluon)
- Artists often use Gluon (partial) workspaces; `cm partial` commands apply there. Do not convert a workspace between full and partial.

### Unreal integration
- The editor's Plastic SCM / Unity Version Control source control provider can check out assets on save when enabled; otherwise check out before saving through the editor link.
