# UE AgentKit

Unreal Engine ready structure, rules, hooks and more for AI coding agents, and an agent overview window for task tracking.

**Current version: 10.4**

## Install

**Windows**

1. Download [`UE_AgentKit_Setup_10.4.exe`](https://github.com/joshua-woloszyn/ue-agentkit/raw/main/releases/UE_AgentKit_Setup_10.4.exe).
2. Run it. If Windows says "Windows protected your PC", click **More info**, then **Run anyway**.
3. Open **UE AgentKit**, pick your Unreal project, and click **Set up AgentKit**.

The app installs for your user only and brings its own Python.

**macOS / Linux (or without the app)**

1. Download [`ue_agentkit_setup.cmd`](https://github.com/joshua-woloszyn/ue-agentkit/raw/main/releases/ue_agentkit_setup.cmd).
2. Put it next to your `.uproject` file.
3. Run `python3 ue_agentkit_setup.cmd`.

## Updates

The app checks this repository for a newer version each time it starts (or click **...** > **Check for updates**). When one is ready, the home screen shows **Update now**, which downloads and installs it. Your projects are only updated when you click **Update AgentKit to ...** on them.

If your app is 10.3 or older: it still looks for updates at this repository's old address and finds nothing. Install the newest version by hand once (step 1 above); from 10.4 on the app updates itself again.

## What is in `releases/`

- `UE_AgentKit_Setup_<version>.exe`: the Windows installer of the newest version.
- `ue_agentkit_setup.cmd`: the setup file for one project (any system with Python 3).
- `latest.json`: the newest version, the installer's name, size and SHA-256. The app reads this.

## Development files (`dev/`)

Everything needed to change the kit itself. Read `dev/MAINTAINING.md` first ("Start here").

- `dev/tree/`: the source (`src/` is the setup program and the app, `content/` is what goes into a project).
- `dev/tools/`: the tests, the test projects and fake engines (`fixtures/`), and the scripts that build the setup file and the Windows installer.
- `dev/*.md`: the full manual (`README.md`), `QUICKSTART.md`, `CHANGELOG.md`, the maintainer notes and the open bugs list.

Run from the `dev/` folder, in bash (on Windows: in WSL), with Python 3:

Run every test:

```bash
bash tools/run_tests.sh tree
```

Build a setup file to try by hand:

```bash
python3 tools/bundle.py tree build/ue_agentkit_setup.cmd --no-record
```

Building a release (`tools/package.sh`) also needs `nsis`, `gcc-mingw-w64-x86-64` and `msitools`; `dev/MAINTAINING.md` has the steps.

Personal names in these files (a Perforce user name, a PC name) were replaced with made-up ones (`devuser`, `DevPC`).
