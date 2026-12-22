# UE AgentKit release folder

This folder is a UE AgentKit release. To use the kit, see QUICKSTART.md. To change the kit itself, read
MAINTAINING.md first and follow its "Start here" checklist.

- Using the kit: only `ue_agentkit_setup.cmd` goes into a project, next to its `.uproject`. Nothing else is needed.
- Changing the kit: work in a copy of the newest release folder, never in a shipped one; tests are in `tools/`.
  An earlier session may have left work in a `_work` folder: Start here step 2 finds it or makes the copy, so follow
  it before you copy anything.
- Workflow: ALWAYS plan first unless asked otherwise; only publish when owner asks; bump +0.01 only on push/ship/publish.

Bugs: rate every bug 1-5 and, in every reply that lists bugs (reviews and questions too), list them highest first,
one line each: `[5] short title - where - what goes wrong for the person using the kit`
- 5 Critical: breaks what the kit is for, or does harm: setup or uak cannot run, the owner's files are lost or
  overwritten, files are submitted, committed or changed in version control without the owner asking, agents get
  rules that make them damage the project, a security hole.
- 4 Serious: a main feature fails or gives wrong results in a common case, with no easy way around it.
- 3 Nuisance: the kit still does its job, but the bug gets in the way: an extra manual step, a wrong or confusing
  message, a workaround needed.
- 2 Minor: a small inconvenience in a rare case, easy to work around.
- 1 Cosmetic: wording, typos, formatting or layout only; the behaviour is right.

Unsure between two? Pick the higher one and say why. Release summary: fixed and still open lists ("none known" if empty).

Multi-file checks/reviews: group ALL suggestions (actions, bugs, other) 5 first down to 1 (MAINTAINING.md).

If read inside a game project (`.uproject`), this was copied there by mistake: ignore it and delete these lines.
