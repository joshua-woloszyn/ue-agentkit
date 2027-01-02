# UE AgentKit Design Document

This document says what UE AgentKit is for, what each feature is meant to do, and why it is built the way it is.

It describes version 10.54. Numbers in brackets, such as (6.4), name the kit version where a choice was made. The
details of each are in [dev/CHANGELOG.md](../dev/CHANGELOG.md).

**Where a reason was never written down, this document says "Reason not recorded".** Nothing here is a guess. Those
gaps are listed in [Reasons still to fill in](#reasons-still-to-fill-in).

Other documents cover other questions:

| Question | Document |
|---|---|
| How do I use it? | [dev/QUICKSTART.md](../dev/QUICKSTART.md), then [dev/README.md](../dev/README.md) |
| How do the parts fit together in code? | [ARCHITECTURE.md](ARCHITECTURE.md) |
| How do I change the kit? | [CONTRIBUTING.md](CONTRIBUTING.md) and [dev/MAINTAINING.md](../dev/MAINTAINING.md) |
| What is broken right now? | [dev/OPEN_BUGS.md](../dev/OPEN_BUGS.md) |

## Purpose

UE AgentKit prepares an Unreal Engine project so AI coding agents can work in it safely and usefully.

An AI agent opened in a plain Unreal project has these problems, and the kit's features are aimed at them:

- It can damage files. Assets (`.uasset`) and maps (`.umap`) are binary, so a text edit breaks them.
- It does not know how to build, test or read the logs of this project.
- It cannot see or change what is open in the Unreal editor.
- It forgets the rules when a chat gets long, and it starts each new chat knowing nothing.
- It is hard for a person to see what it is doing and why.

**Who it is for:** people who make Unreal projects with AI agents, alone or in a team. The kit is not an AI itself: you
bring your own agent program.

This section is drawn from what the features do. What first started the project was never written down (see
[Reasons still to fill in](#reasons-still-to-fill-in)).

## Core principles

These hold for every feature. When a new idea breaks one of them, the idea changes, not the principle. The full list
is under "Rules that must not break" in [dev/MAINTAINING.md](../dev/MAINTAINING.md).

1. **Ask unless it is known to be harmless (7.1).** A command the kit does not know is put to the person. Harmless
   commands are added to a list one by one, never the other way round. The cost is more questions, which 7.94 cut down
   again.
2. **Safety only gets tighter.** A small release never lets agents do more than before. Loosening needs the owner's
   word.
3. **Your files stay yours.** Setup never overwrites a file you changed. In `AgentKit/custom/` it only adds starter
   files that are missing. It never changes or deletes what is there.
4. **Nothing is published without you.** Setup never submits, commits or pushes. Agents must ask first.
5. **Say what is true.** A text may not claim that hooks protect you where they might not run. A check that did not
   finish is never shown as passed.
6. **Nothing extra to install.** The core uses only what comes with Python.
7. **Old projects must update cleanly.** A project set up by the last release updates without conflicts.
8. **Assets change only through the Unreal editor.** Agents must never write `.uasset` or `.umap` files directly.
9. **The kit collects nothing about you or your projects.** A hosted link for the phone companion was not built (10.0),
   because someone has to run and pay for the server, and your projects' activity would pass through it.

## How the pieces work together

```text
  You
   |  ask for something
   v
  Director (your main chat) ---- briefs ----> Specialists (gameplay, UI, QA, ...)
   |                                              |
   |            every action they take            |
   +----------------------+-----------------------+
                          v
              Safety hooks: allow, ask you, or refuse
                          |
          +---------------+----------------+
          v               v                v
    Project files    uak command      Unreal editor
                     (build, test)    (editor link)
                          |
                          v
         Activity log ---> Overlay window ---> Phone (optional)
```

Setup writes all of this into the project once. The desktop app runs setup, shows the overlay and keeps itself up to
date.

Hooks exist in nine of the 21 agents. In the others, the written rules are the only protection the kit gives.

---

## 1. Setup, project updates and uninstall

**What it is.** One file, `ue_agentkit_setup.cmd`, that you put next to your `.uproject` and run. The desktop app runs
the same setup for you.

**What it is meant to do.**
- Look at the project by itself: engine version, C++ or Blueprints, multiplayer, version control, installed agents.
- Ask a few questions, with a recommended answer already picked.
- Write only the files this project needs.
- Update or remove all of it later without harming your work.

**Why it is built this way.**
- **It runs with the Python that comes with Unreal,** so there is nothing to install. The same file is a Windows
  script and a Python program.
- **Looking at the project changes nothing.** Detection only reads.
- **It writes its list of files before it writes the files.** If setup is stopped halfway, it still knows which files
  are its own.
- **It keeps a file you changed** and puts its new version next to it as `<file>.agentkit-new`. You decide what to do
  with it.
- **It asks before changing the `.uproject` or config files,** because your whole team shares those.
- **It has a window (7.92).** The owner asked for one in place of the command window.
- Why everything is packed in one file: Reason not recorded.

**Limits.**
- Each project is updated by hand, with one click or one run. Updating the app does not update the projects.
- Uninstall also removes the overlay's task history. It is a record of past tasks, not your work.
- Uninstall leaves the `uak backup` snapshots in `AgentKit/.local/backups/`, because one can be the only copy of work
  that was never submitted. The folder can be large, and you delete it yourself.
- Subversion is not supported.

## 2. The agent team

**What it is.** A **Director** (your main chat) and up to 14 **specialists**:

| In every project (you can switch them off) | Only when the project needs it |
|---|---|
| Gameplay, Build and Tools, QA, Code Reviewer, Kit Doctor, Housekeeper | Systems (C++), Blueprint, Network, GAS (abilities), AI, UI, Technical Artist, World Builder |

**What it is meant to do.** The Director plans, hands out the work and checks the result. Each specialist does one kind
of work and has its own instructions. Each change is made by the role that knows that area.

**Why it is built this way.**
- **Only the Director hands out work.** Specialists are told never to pass work on, and where the agent program has a
  switch for it, it is set. Reason not recorded.
- **Delegation is strict by default (6.4).** The Director used to do everything itself (found in 4.2). Under strict, it
  changes no project file at all. The price: small jobs take longer and use more of your AI allowance. In return, the
  right role makes each change, and the report says who did it. You can choose *flexible* instead.
- **Two roles can only read:** the Code Reviewer and the Kit Doctor. The Kit Doctor cannot change the setup it checks,
  so you can trust what it reports (7.96).
- **Extra agents need your request (10.46).** Agents can now make new helpers on the fly. This setting is separate from
  delegation: *Not allowed*, *At user's request* (default) or *Always*.
- **How much an agent may do alone is a setting:** *ask*, *balanced* (default) or *autonomous*. Why there are these
  three: Reason not recorded.

**Limits.**
- An agent program that cannot run helper agents plays the roles one after another from their instruction files.
- Strict delegation is only enforced where the hook can tell which agent made a call. Elsewhere it is a written rule.

## 3. Rules, skills and notes

**What it is.**
- **Rules** (22): what to do and not do, for example in C++, Blueprints, networking or Perforce.
- **Skills** (44): step-by-step instructions for one job, such as building, testing or saving games.
- **Notes:** what you and the agents learned about this project. They are in `AgentKit/custom/`.

**What it is meant to do.** Give an agent the right knowledge at the right time, and keep what was learned for the next
chat.

**Why it is built this way.**
- **The main guide (`AGENTS.md`) has a hard size limit** of 11,700 characters. Devin and Windsurf cut off anything after
  12,000. So it holds only the key points, and points to the full rules.
- **Skills and rules are only added when the project uses that part of Unreal.** A single-player game gets no
  networking rules. This keeps what the agent reads short.
- **Rules come back after a long chat is shortened (5.3).** Agents lose the rules when a chat is summarized. In Claude
  Code a short reminder is put back automatically.
- **Your own additions are kept apart** in `AgentKit/custom/`, so an update never overwrites them.
- **Three folders there are yours alone (7.1):** `roles`, `overrides` and `adapters`. A file in them could switch the
  safety checks off, so agents must ask, and setup uses a new one only after you said yes.
- **Every text file follows fixed standards (10.51),** checked automatically. This stops files from growing too long,
  drifting apart or breaking an agent's limits. See
  [dev/AGENT_FILE_STANDARDS.md](../dev/AGENT_FILE_STANDARDS.md).

**Limits.**
- A rule is text. It cannot stop an action. Only a hook, or a limit in the agent program itself, can do that.
- With local files (see [feature 11](#11-version-control-and-backups)), your teammates do not get your notes.

## 4. Support for 21 AI agents

**What it is.** One setup that works for 21 agent programs, among them Claude Code, Codex, GitHub Copilot, Cursor,
Gemini CLI and Google Antigravity. `ue_agentkit_setup.cmd --list-agents` shows them all.

**What it is meant to do.** Give every agent the same team, rules and skills, each in that program's own file format.

**Why it is built this way.**
- **It should not depend on one AI company.** The owner asked for the kit to work with any agent and be ready for future
  ones (4.3).
- **Each agent is described as data, not as code.** You can add a new agent with one JSON file in
  `AgentKit/custom/adapters/`, without changing the kit.
- **The text tells each agent the truth about itself (6.0).** Agents without hooks used to be told that hooks protect
  them. Now the text names which agents have hooks.
- **Nothing is written on a guess (9.9).** OpenCode, Kilo Code, Amp and Cline have no hooks, because their documentation
  could not be read where the kit is built.

**Limits.**
- Not every agent can do everything:

| What the agent program supports | Agents |
|---|---|
| Specialists as real helper agents | 15 of 21 |
| Safety hooks | 9 of 21 |

- Agent programs change often. Most support was written from their documentation, not tried in the program itself.

## 5. Safety hooks and your project rules

**What it is.** A check that runs before an agent's action. It allows the action, asks you, or refuses it. It runs in
nine agents: Claude Code, Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Qwen Code, Factory Droid and
Goose.

There are 15 built-in checks, each with an on/off switch, and four lists of your own: never touch, ask me first, never
run, and ask before running.

**What it is meant to do.** Catch the mistakes that do real harm: broken assets, deleted files, lost work, or something
published without your yes.

**Why it is built this way.**
- **A written rule cannot stop anything.** In an agent without hooks, the kit cannot block a wrong action. The owner
  asked for hooks (4.3).
- **Each risky action has its own reason to be checked.** They are listed under "Why these are gated" in
  [the agent safety rule](../dev/tree/content/rules/agent-safety.md).
- **One program decides for all nine agents (4.3).** Each agent sends its calls in a different form. They are turned
  into one form first, so a fix helps every agent.
- **You can change the checks per project (10.2).** The owner asked for this, so the limits are not fixed for everyone.
  The cost: you can also switch off a check you need.
- **Your rules are kept in two places (10.3).** A review found ways for an agent to edit the rule files. Now the app
  keeps its own copy outside the project, and the **stricter** of the two counts. Changing only the project's files can
  make the rules tighter, never looser. The cost: if you loosen a rule by hand, you must accept it once.
- **Fewer needless questions (7.94).** One session asked 45 questions, none of which blocked anything, and cost about
  six hours of waiting. So agents got a scratch folder where they may write without asking.
- **A patch (a change written as text) that the hook cannot read goes back to the agent first (10.1).** You are asked
  only if that fails twice.
- **If the hook itself breaks, work goes on.** A bug in the kit must never lock an agent out. Where the agent program
  can ask, you are asked instead.
- **It has to be fast,** because it runs before every action. The kit keeps a ready-to-run copy of its program, which
  cut a check from about 0.25 to 0.07 seconds on the test computer (6.8).

**Limits.**
- **It is a seatbelt, not a lock.** The hook reads the text of a command. An agent that hides what it does, or runs its
  own script, can get past it. It could even change the app's copy of your rules that way.
- **Hooks can be off without a word,** for example when the agent was started in another folder. Look for the line
  "UE AgentKit ... hooks are active" when a session starts. Goose does not show that line.
- Codex and Goose cannot show a question from a hook. They refuse the action and ask you in the chat.
- "Never touch" stops changes, not reading.
- A switch turns off the check, not the written rule. An agent may still ask you.

## 6. The `uak` command line

**What it is.** One command, `uak`, for the jobs around an Unreal project: build, test, check, open the editor, read
logs, package, back up and more. Agents use it, and so can you. `uak --help` lists everything.

**What it is meant to do.** Give every agent the same safe way to do a job, so it does not have to work out Unreal's own
long commands.

**Why it is built this way.**
- **`uak test` does not start a second editor next to an open one (4.3)** unless you tell it to. That used to overwrite
  your editor settings.
- **Results are saved as files (9.9).** A reviewer can check "the tests pass" against the real result. A run that broke
  off is saved as "did not finish", never as passed.
- **`uak impact` shows what else a change touches (5.4).** Unreal links many things by name, and the file being changed
  does not show those links.
- **`uak handoff` keeps a note and `uak start` reads it back (5.3),** so you do not have to explain everything again in
  the next session.
- **Closing the editor is careful (10.53).** It closes only when nothing is unsaved, or lets Unreal ask you. `uak save`
  makes a backup first.

**Limits.**
- Live Python in the editor does not work with every engine version. `uak doctor` says what works in your project.
- A full build needs the editor closed when the structure of a class changed.

## 7. Live editor link and Blueprint tools

**What it is.** The connection that lets an agent work in the open Unreal editor. Which one you get depends on the
engine:

| Engine | Link |
|---|---|
| UE 5.8 and newer | Epic's own built-in server |
| UE 4.26 to 5.7 | **AgentKitBridge**, a plugin that comes with the kit |
| UE 4.26 to 5.7, optional extra | **AgentKitGraph**, a plugin to read and change Blueprint graphs |

**What it is meant to do.** Let agents look at and change assets, levels and Blueprints the only safe way: through the
editor itself.

**Why it is built this way.**
- **Use Epic's version where there is one.** The bridge fills the gap for older engines.
- **Setup looks for the feature, not the version number.** It checks whether the engine really has Epic's plugin.
- **The bridge is written in Python only,** so there is nothing to compile.
- **The bridge runs only on computers where setup was run.** If it is shared through version control, it stays idle for
  teammates who do not use the kit.
- **AgentKitGraph has to be C++ (5.1).** Unreal's Python cannot place Blueprint nodes. But copy and paste in the editor
  can carry a whole graph as text, and the plugin uses that.
- **AgentKitGraph is a choice.** Your computer has to compile it. Setup suggests it for C++ projects only. Without it,
  the agent writes the graph as text for you to paste.
- **Blueprint graphs must be readable (5.0).** They run left to right, with few crossing wires, and comment boxes that
  say why. The owner asked for this.

**Limits.**
- Epic's server has no login. While the editor is open, any program on your computer can use it.
- UE 5.9 is a preview. What the kit says about it comes from Epic's documentation only.
- After an update that changes AgentKitGraph, you must close the editor and build once.

## 8. Overlay window

**What it is.** A small window that stays on top and shows, in plain words, what the agents are doing and why. It also
shows the plan, the actions, the team, the files, the last build and test, and the report for each finished task.

**What it is meant to do.** Let you follow the work at a glance without reading the chat, and make sure you notice when
an agent waits for your yes.

**Why it is built this way.**
- **It uses no AI, so it costs nothing to run (6.3).** It shows what the hooks record, plus one short line the agent
  writes at each step.
- **It only reads.** The one thing it can change is the history, when you choose to delete it.
- **Reports are in the window, not in the chat (7.8).** The owner asked for this. The cost: you have to open the
  overlay, or run `uak report --show`, to read them.
- **The history is kept until you delete it (6.8).** Before that, old tasks were cut off when the log got long.
- **The moving pictures are drawn ahead of time (7.3),** so they run smoothly. The price is about 15 MB in each project.
- **Status is on the normal taskbar button (8.1).** Windows does not let programs write text on the taskbar, so an
  earlier status strip was dropped.

**Limits.**
- It needs a Python with its window toolkit (tkinter). The desktop app brings one. Otherwise `uak overlay --text` shows
  the same lines as text.
- Agents without hooks show only what they write themselves.
- It can show a file's changed lines only for edits made with an agent's edit tools, not for changes made by a command
  or the editor.

## 9. Desktop app

**What it is.** A Windows program, `UE AgentKit.exe`. It finds your Unreal projects, sets up or updates the kit in them,
and shows each project's overlay as a tab.

**What it is meant to do.** Let you do everything without a command window.

**Why it is built this way.**
- **The owner asked for a real application (9.0)** with a project list, and one window with tabs instead of a separate
  window for each project.
- **It finds projects from Unreal's own list of recent projects,** so you rarely have to search for a folder.
- **It does not replace the single setup file.** Teammates without the app can still use that, and get the overlay as a
  window of its own.
- **Updating the app and updating a project are two steps.** Your projects change only when you click.
- **It writes a log (9.4),** because an early version closed by itself and left no trace of why.

**Limits.**
- There is no installer for Mac or Linux.
- Built and tested on Linux with a virtual screen.

## 10. Phone companion

**What it is.** An experimental page that shows your open project tabs on your phone.

**What it is meant to do.** Let you check on the agents when you are not at your PC.

**Why it is built this way.**
- **It is a web page, not an App Store app (10.0).** A real iPhone app needs a Mac and a paid Apple developer account.
- **It can only show.** Nothing can be changed from the phone.
- **It is off until you switch it on,** and it shows nothing without the secret code from the QR code.
- **Tailscale is recommended away from home.** It links your own devices privately, so your PC is not opened to the
  internet.

**Limits.**
- On your home network it is not encrypted. Do not use it on public Wi-Fi without Tailscale.
- The PC must be on, with the app running.
- Not tried on a real iPhone.

## 11. Version control and backups

**What it is.** Support for Perforce, git and Plastic, and a snapshot command for files that are not submitted yet.

Setup asks where the kit's own files should live:

| Choice | What it means |
|---|---|
| **On this computer only** (recommended) | Nothing to check out, submit or clash over. Your notes stay with you too. |
| **Shared** | The whole team gets the same files through version control. |

**What it is meant to do.** Keep the kit out of your team's way, and never lose work.

**Why it is built this way.**
- **Local is the default (5.6).** In this mode the kit never changes a file that is in version control. It asks version
  control which files those are and never guesses.
- **Switching from shared to local takes two runs (5.6).** The first changes nothing and prints the steps for you and
  your teammates. The second checks that they were done.
- **Agents must ask before they submit or push.** Your team's work depends on it, and you decide what goes in.
- **Snapshots exist because version control protects only submitted work (4.3).** A file you changed but did not submit
  has no copy anywhere. `uak backup` makes one.
- **Commit and changelist texts never mention AI or the kit (10.41, 10.42).** They are written for your team.

**Limits.**
- The whole team should choose the same mode.
- Plastic cannot be asked which files it holds, so setup asks you.

## 12. Health checks and cleanup

**What it is.**

| Tool | What it does | Changes files? |
|---|---|---|
| `uak status` | One screen: is everything all right? | No |
| `uak doctor` | The full check of the setup | No |
| Kit Doctor | A specialist that finds out why the kit misbehaves | No |
| `uak tidy` | Shows what could be cleaned up | No |
| Housekeeper, through `/uak-cleanup` | Cleans notes, memory and scratch files | Only what you picked |
| `uak problems` | Writes a report for whoever maintains the kit | Only its own report |

**What it is meant to do.** Show you when something is wrong, and keep the notes short enough to be useful.

**Why it is built this way.**
- **Checking and cleaning are two different roles (7.96).** The owner asked whether the Kit Doctor should also clean up.
  It stayed read-only, so you can trust what it reports.
- **You choose what gets cleaned.** The main chat asks you, because in Claude Code a helper agent cannot show you a
  question. Files are backed up first.
- **It reminds you at most once a week (7.97),** so it does not nag.
- **Problem reports leave out private details (5.4).** Read the file before you send it.

**Limits.**
- In agents without hooks, the limits on the Housekeeper are only written rules.
- `uak doctor` cannot see every way an agent program can switch its hooks off.

## 13. Installer and app updates

**What it is.** A Windows installer, and an app that can update itself from this repository's `releases/` folder.

**What it is meant to do.** One download, then no more downloads by hand.

**Why it is built this way.**
- **It brings its own Python (9.0),** so nothing else has to be installed. The cost: an installer of about 23 MB.
- **It installs for your user only (9.0),** so Windows does not ask for an administrator.
- **Updates are plain files in the repository (9.7).** Nobody has to make a release page by hand. The cost: about 43 MB
  of release files in the repository.
- **The download is checked before it runs (9.6).** Its checksum must be the one the release names.
- **Nothing about you is sent (9.6).** The app only reads one small file.
- **The version is read as a decimal number (7.0).** 7.10 would mean 7.1, so after 7.9 came 7.91. Each release now goes
  up by 0.01.

**Limits.**
- Windows shows a warning on the first install, because the installer has no paid certificate.
- **Pushing `releases/latest.json` to `main` makes the update available to every user's app within about five minutes.**
  Only publish when the owner asks.

---

## Tested and not tested

The automatic tests run on Linux with stand-ins: a fake engine, a fake editor, a fake Perforce and made-up agent calls.

| Part | Automatic tests | In real use |
|---|---|---|
| Setup, updates, uninstall | Yes | Problems reported by the owner were fixed (4.3, 7.92) |
| Hooks | Yes, with made-up calls | Problems reported from real projects were fixed (10.47, 10.49) |
| Build, test and editor link | Only with stand-ins | Problems from Windows, Perforce and UE 5.8 were fixed (10.49) |
| Windows app and overlay | Only on a virtual Linux screen | Problems reported by the owner were fixed (8.3, 9.4) |
| UE 5.9 | Only with stand-ins | Not known |
| Phone companion | Only in a desktop browser | Not known |
| Mac | No | Not known |

"Checked on UE 4.26 to 5.8" means compared with Epic's documentation and run against stand-ins. It does not mean that
the tests started a real Unreal editor. The full list is under "Known limits" in
[dev/MAINTAINING.md](../dev/MAINTAINING.md).

## Reasons still to fill in

The written history starts at version 4.3, with notes on 4.2. These reasons are not in it. Only the owner can fill them
in:

1. What started the project, what was the first problem it had to solve, and who is it for?
2. Why a Director with specialists, and not one agent that does everything?
3. Why may specialists not pass work on to each other?
4. Why is everything packed in one setup file?
5. Why are there three levels of freedom (ask, balanced, autonomous)?
6. Why is UE 4.26 the oldest supported version?

## Word list

| Word | Meaning |
|---|---|
| **Agent** | An AI program that can read and change files, such as Claude Code or Cursor |
| **Asset** | A file made in the Unreal editor, such as a Blueprint, a map or a material |
| **Blueprint** | Unreal's way to program by connecting boxes (nodes) with wires |
| **Changelist** | In Perforce, a group of files that are submitted together |
| **Delegation** | The Director handing a piece of work to a specialist |
| **Director** | The main chat, which plans the work and hands it out |
| **Editor link** | The connection between an agent and the open Unreal editor |
| **Hook** | A check that runs before or after an agent's action |
| **MCP** | A standard way for agents to use tools in other programs, such as the Unreal editor |
| **Overlay** | The small window that shows what the agents are doing |
| **Role** | The job description of the Director or a specialist |
| **Rule** | A text that tells agents what to do and not do |
| **Seal** | The app's own copy of your project rules, kept outside the project |
| **Skill** | Step-by-step instructions for one kind of job |
| **Snapshot** | A backup copy of a file, made by `uak backup` |
| **Specialist** | A helper agent for one kind of work |
| **Version control** | A system that keeps every version of your files: Perforce, git or Plastic |

## Keeping this document current

Update it in the same change when:

- a feature is added, removed or works differently;
- a default changes;
- a big decision is made: write the reason and what it costs in that feature's section.

Small fixes do not belong here. They go in [dev/CHANGELOG.md](../dev/CHANGELOG.md). Write the reason down while it is
still known. If nobody knows it, write "Reason not recorded".
