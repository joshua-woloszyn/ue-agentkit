# UE AgentKit

Unreal Engine ready structure, rules, safety hooks, CLI tooling (`uak`), and a live desktop app / overlay window for AI coding agents.

**Current version: 10.54** (kit version, not an Unreal Engine version; checked on UE 4.26–5.8, preview support for UE 5.9)

## Overview (UE AgentKit 10.52)

Walkthrough video for **UE AgentKit 10.52** (desktop app, guided setup, local vs. shared Perforce mode, live overlay, safety rules, `uak` CLI, live editor link, and clean uninstall):

[![Watch UE AgentKit 10.52 Walkthrough](https://raw.githubusercontent.com/joshua-woloszyn/ue-agentkit/media/UE_AgentKit_10.52_Demo_thumb.png)](https://github.com/joshua-woloszyn/ue-agentkit/blob/media/UE_AgentKit_10.52_Demo.mp4)

*[Watch or download the UE AgentKit 10.52 walkthrough MP4 (3:42, 9.4 MB)](https://github.com/joshua-woloszyn/ue-agentkit/blob/media/UE_AgentKit_10.52_Demo.mp4) · [Captions (.srt)](https://github.com/joshua-woloszyn/ue-agentkit/blob/media/UE_AgentKit_10.52_Demo.srt) — hosted on the separate `media` branch so it is not included in the default download.*

## What it sets up

- **Hierarchical agent team:** a **Director** (main chat) that plans and delegates to **15 specialists** (gameplay, Blueprints, networking, UI, QA, code review, build tools, AI, world, tech art, audio, animation, rendering, read-only **Kit Doctor**, and **Housekeeper**).
- **21 AI coding agents supported:** Claude Code, Codex, GitHub Copilot, Cursor, Google Antigravity (App, IDE, `agy`), Gemini CLI, Qwen Code, Factory Droid, Goose, OpenCode, Windsurf, Cline, Roo Code, Kilo Code, Devin, Kiro, Amp, Augment, Junie, Aider, and Continue.
- **Safety hooks in 9 agents:** Claude Code, Codex, Copilot, Cursor, Gemini CLI, Google Antigravity, Qwen Code, Factory Droid, and Goose. Per-project rules (`AgentKit/custom/hooks.json` and `AgentKit/custom/hooks/*.json`) are sealed in the app folder so edits behind your back cannot loosen them.
- **Shared engine CLI (`uak`):** `build`, `test`, `check` (`headers`, `includes`, `analyze`, `assets`, `refs`), `editor` (`open|close|restart|cleanup|popups|popup`), `save`, `py`, `console`, `logs`, `impact`, `backup`, `start`, `cl`, `handoff`, `status`, `doctor`, `rules`, `tidy`, `overlay`, and more.
- **Live editor & Blueprint graph access:** Epic's native MCP on UE 5.8+, `AgentKitBridge` Python MCP plugin on UE 4.26–5.7, and opt-in C++ `AgentKitGraph` plugin for programmatic Blueprint graph layout and editing on UE 4.26–5.7.
- **Desktop app, overlay & phone companion:** Windows desktop app (`UE AgentKit.exe`) with project tabs (including multiple tabs per project for concurrent agents), drag-and-dock overlay layouts with moveable borders and saved presets, themed plan/diff windows (including separate views and side-by-side comparison for multi-option plans), Home filter & drag-to-reorder project list, Project rules editor, and optional local-network / Tailscale phone companion.

## Install

### Windows (recommended: desktop app)

1. Download [`UE_AgentKit_Setup_10.54.exe`](https://github.com/joshua-woloszyn/ue-agentkit/raw/main/releases/UE_AgentKit_Setup_10.54.exe).
2. Run it. If Windows says "Windows protected your PC", click **More info**, then **Run anyway**.
3. Open **UE AgentKit**, pick your Unreal project, and click **Set up AgentKit**.

The app installs for your user only and bundles its own Python.

### macOS / Linux (or CLI without the app)

1. Download [`ue_agentkit_setup.cmd`](https://github.com/joshua-woloszyn/ue-agentkit/raw/main/releases/ue_agentkit_setup.cmd).
2. Copy it next to your `.uproject` file.
3. Run `python3 ue_agentkit_setup.cmd` (or `--app` for the desktop window).

See [dev/QUICKSTART.md](dev/QUICKSTART.md) for the quick guide and [dev/README.md](dev/README.md) for the complete user manual.

## Updates

The app checks this repository for a newer version each time it starts (or click **...** > **Check for updates**). When one is ready, the banner offers **Update now**, which downloads and installs it. Individual projects are only updated when you click **Update AgentKit to ...** on them.

If your app is 10.3 or older, it still queries the old repository address (`ue-agentkit-`) and stays silent. Install 10.54 by hand once (step 1 above); from 10.4 onward, in-app updates work again.

## Repository layout

- `releases/` — Published user artifacts:
  - `UE_AgentKit_Setup_<version>.exe`: Windows installer for the current release.
  - `ue_agentkit_setup.cmd`: single-file setup script (any OS with Python 3).
  - `latest.json`: version, filename, size, and SHA-256 read by the app's updater.
- `dev/` — Source tree, test suite, build scripts, and release documentation:
  - `dev/tree/`: generator/app source (`src/agentkit/`) and project payload (`content/`).
  - `dev/tools/`: test suite, fake engines/projects (`fixtures/`), art builders, bundler, and Windows installer builder.
  - `dev/*.md`: full user manual (`README.md`), `QUICKSTART.md`, `CHANGELOG.md`, `MAINTAINING.md`, `HISTORY.md`, and `OPEN_BUGS.md`.
- `docs/` — Developer guides:
  - [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): system components, bundling, hook/seal security model, and plugins.
  - [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md): local dev workflow, running tests safely, and release packaging.

## Development

Read [dev/MAINTAINING.md](dev/MAINTAINING.md) and [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) before making changes. Run from the `dev/` directory in bash (on Windows: WSL) with Python 3:

Run the full test suite (scratch output is placed outside the repository automatically):

```bash
bash tools/run_tests.sh tree
```

Build a throwaway setup bundle outside the repository to test by hand:

```bash
python3 tools/bundle.py tree /tmp/ue_agentkit_setup.cmd --no-record
```

Packaging a release (`tools/package.sh`) also requires `nsis`, `gcc-mingw-w64-x86-64`, and `msitools` (see [dev/MAINTAINING.md](dev/MAINTAINING.md)).

Personal names in test fixtures and docs were replaced with placeholder names (`devuser`, `DevPC`, `Dev_Main`).
