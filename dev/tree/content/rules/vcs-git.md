---
id: vcs-git
title: Git and Git LFS
description: "Read before staging, committing, branching or resolving conflicts: LFS for binary assets, file locking, ignore rules and destructive commands to avoid."
requires: [git]
placement: root
all_roles: true
applies_to: ["**"]
---
## Essentials
- Binary assets (`.uasset`, `.umap`, source art, audio) belong in Git LFS via `.gitattributes` (e.g. `*.uasset filter=lfs diff=lfs merge=lfs -text`). Check with `git lfs ls-files` before committing new binaries.
- If `.gitattributes` marks binaries `lockable`, they are read-only until `git lfs lock <path>`; lock before editing, and never `git lfs unlock --force` someone else's lock.
- Never commit `Binaries/`, `Intermediate/`, `Saved/`, `DerivedDataCache/`, `.vs/`, generated `*.sln`; fix `.gitignore` instead of force-adding.
- Commit or push only when the human asks (agent-safety). Never `git push --force`, `git reset --hard`, `git clean -fdx` (deletes untracked assets and local config) or `git checkout -- .` over work you did not make.
- Binary assets cannot be merged: on conflict, do not pick a side yourself; report the file and both commits to the human.
- Stage explicitly (`git add <paths>`), not `git add -A`, so stray editor files stay out.
- Keep line endings as configured (`.gitattributes`/`core.autocrlf`); do not renormalize the repo.
- Commit messages: `Area: imperative summary` + why + how verified.

<!-- details -->
## Details
### At task start
- Check remote access once: `git fetch --dry-run` (or `git ls-remote origin`). An authentication error means a credential or token has expired; stop and ask the human to sign in again (agents cannot).

### Before committing
1. `git status` and `git diff --staged`: only files from your task.
2. New binaries are LFS pointers (`git lfs status`); a multi-MB blob in a normal commit bloats history forever.
3. Build and tests passed (`{{ paths.uak }} build`, `{{ paths.uak }} test`).

### Typical .gitattributes lines
```
*.uasset filter=lfs diff=lfs merge=lfs -text lockable
*.umap   filter=lfs diff=lfs merge=lfs -text lockable
*.fbx    filter=lfs diff=lfs merge=lfs -text
*.wav    filter=lfs diff=lfs merge=lfs -text
```
Changing `.gitattributes` affects the whole team: propose, do not apply, unless asked.

### Typical ignores
`Binaries/`, `Intermediate/`, `Saved/`, `DerivedDataCache/`, `Plugins/*/Binaries/`, `Plugins/*/Intermediate/`, `.vs/`, `.idea/`, `*.sln`, `compile_commands.json` (if generated locally).
{% if vcs_local %}

AgentKit's files are local to this computer (the setup's choice): `.git/info/exclude` lists them. Never `git add -f` or commit them.
{% endif %}

### World Partition
{% if ue5 %}
World Partition maps save each actor as its own file under `__ExternalActors__`; one map edit can touch many LFS files. Commit them together with the map.
{% else %}
Not applicable on UE4 (no one-file-per-actor maps).
{% endif %}

### Branches and history
- Work on the current branch unless told otherwise; never rewrite published history (`rebase` of pushed commits, `commit --amend` after push).
- Large asset changes on long-lived branches cause unmergeable conflicts: keep binary edits on one branch at a time.
