# UE AgentKit

Unreal Engine ready structure, rules, hooks and more for AI coding agents, and an agent overview window for task tracking.

**Current version: 10.1**

## Install

**Windows**

1. Download [`UE_AgentKit_Setup_10.1.exe`](https://github.com/joshua-woloszyn/ue-agentkit-/raw/main/releases/UE_AgentKit_Setup_10.1.exe).
2. Run it. If Windows says "Windows protected your PC", click **More info**, then **Run anyway**.
3. Open **UE AgentKit**, pick your Unreal project, and click **Set up AgentKit**.

The app installs for your user only and brings its own Python.

**macOS / Linux (or without the app)**

1. Download [`ue_agentkit_setup.cmd`](https://github.com/joshua-woloszyn/ue-agentkit-/raw/main/releases/ue_agentkit_setup.cmd).
2. Put it next to your `.uproject` file.
3. Run `python3 ue_agentkit_setup.cmd`.

## Updates

The app checks this repository for a newer version once a day (or click **...** > **Check for updates**). When one is ready, the home screen shows **Update now**, which downloads and installs it. Your projects are only updated when you click **Update AgentKit to ...** on them.

## What is in `releases/`

- `UE_AgentKit_Setup_<version>.exe`: the Windows installer of the newest version.
- `ue_agentkit_setup.cmd`: the setup file for one project (any system with Python 3).
- `latest.json`: the newest version, the installer's name, size and SHA-256. The app reads this.
