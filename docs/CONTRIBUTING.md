# Contributing to UE AgentKit

This guide explains the repository layout, Git workflow, how to run tests safely, and the rules that govern changes in UE AgentKit.

Before making any change, read [AGENTS.md](../AGENTS.md) (all standing maintainer rules) and [dev/MAINTAINING.md](../dev/MAINTAINING.md) (code map, test kit, and packaging reference).

## Repository layout

```text
AGENTS.md        Standing maintainer rules (plan first, Git workflow, publishing, privacy, invariants)
releases/        Published artifacts only (UE_AgentKit_Setup_<ver>.exe, ue_agentkit_setup.cmd, latest.json)
dev/
  tree/          Source code (src/agentkit/) and project templates/runtime/plugins (content/)
  tools/         Test scripts, fixtures (fake UE engines/projects/Perforce), bundler, installer builder
  README.md      Full user manual (shipped in release archives)
  QUICKSTART.md  Quick-start user guide
  CHANGELOG.md   Per-version release changelog
  MAINTAINING.md Maintainer checklist, code map, and current handoff state
  HISTORY.md     Archived maintainer notes from older releases (5.x–10.3)
  OPEN_BUGS.md   Known open bugs, rated 5 (critical) down to 1 (cosmetic)
  AGENTS.md      Release-archive agent entrypoint (< 2,000 chars, pinned in test57_handoff.py)
docs/            Developer documentation (ARCHITECTURE.md, CONTRIBUTING.md)
```

## Git workflow & review expectations

1. **Always plan first:** propose a short plan and wait for the owner's approval before editing files, unless the owner explicitly says to skip planning.
2. **Branch + Pull Request (PR):** in this git checkout, edit `dev/` directly on a new branch (e.g. `feat/<topic>`, `fix/<topic>`, `docs/<topic>`) — skip the old release-archive `_work` folder copy/extract steps — and open a PR against `main`.
3. **UI screenshots required:** for any desktop app or overlay UI change, render and share screenshots (via `Xvfb` on Linux) so the owner can review and request changes before merging.
4. **Only publish when asked:** never rebuild/push `releases/` or merge to `main` without the owner's explicit request. Pushing `releases/latest.json` triggers the live in-app auto-updater for users within ~5 minutes.
5. **Squash merge & commit hygiene:** merge PRs to `main` via **squash merge** so each release is one clean commit (`UE AgentKit <version>`). Use the owner's GitHub no-reply email (`214880322+joshua-woloszyn@users.noreply.github.com`), plain messages, and no AI or `Co-Authored-By:` lines. No git tags or GitHub Releases unless asked.

## Prerequisites

- **OS:** Linux or macOS (on Windows, use WSL bash).
- **Required for tests:** `bash`, `python3` (3.8+), `git`, `python3-tk` + `xvfb` + `xdotool` (for GUI/overlay/app tests).
- **Required for art scripts (`dev/tools/art/`):** `skia-python`, `numpy`, `pillow`, and `libegl1` on Linux.
- **Required for Windows installer (`dev/tools/build_installer.sh` / `package.sh`):** `nsis` (`makensis`), `gcc-mingw-w64-x86-64`, `msitools` (`msiextract`), `p7zip-full` (`7z`).

## Running tests

Run targeted tests while iterating on a branch. Full tests (`run_tests.sh`, 10–20 min) can wait until before merging to `main` or shipping — if any test fails, report it to the owner (rated 1–5) and never ship with a failing test.

Run tests from the repository root or from `dev/`:

```bash
# Full test suite (required before merging to main / shipping)
bash dev/tools/run_tests.sh dev/tree

# Content & template validation across all 21 agents (fast)
python3 -I -B dev/tools/validate_content.py dev/tree

# Run specific test scripts while iterating (NOT a full pass)
UAK_ONLY_TESTS="test57_handoff test56_local" bash dev/tools/run_tests.sh dev/tree

# Run a single group inside test_60.py while iterating (NOT a full pass)
UAK_60_ONLY="t_1046_antigravity_and_ephemeral" python3 -I -B dev/tools/test_60.py dev/tree
```

Notes on test hygiene:
- **Scratch directory:** `dev/tools/testpaths.py` automatically puts temporary test directories in `/tmp/uak-work-tests-<hash>` (never inside the git repo). Override with `UAK_TEST_WORK=/path/outside/repo` if needed.
- **Display isolation:** `run_tests.sh` unsets `DISPLAY` and `WAYLAND_DISPLAY` so non-GUI tests never spawn stray desktop overlay windows; GUI tests start their own `Xvfb`.
- **Previous-release comparison:** `run_tests.sh` automatically compares generated output against `releases/ue_agentkit_setup.cmd` when present. Intentional changes to generated files must be reviewed and reflected in `PREV_CHANGED` in `dev/tools/test56_local.py` when bumping a release.

## Testing setup by hand

Never write bundles or test projects inside the git repository (both `dev/tools/run_setup.sh` and `dev/tools/package.sh` refuse targets inside `.git`):

```bash
python3 dev/tools/bundle.py dev/tree /tmp/ue_agentkit_setup.cmd --no-record
bash dev/tools/run_setup.sh /tmp/ue_agentkit_setup.cmd dev/tools/fixtures/UE_5.7 /tmp/uak-manual-test --yes --agents claude
```

## Key rules and invariants

1. **Zero-dependency core:** `src/agentkit/`, `content/runtime/uak.py`, and `content/bridge_plugin/` use only the Python standard library (plus `tkinter` for GUI/overlay). Keep Python 3.8+ compatibility.
2. **Safety walls only tighten in minor releases:** Read-only roles stay read-only, subagents never delegate, and hook policy defaults never widen without explicit owner approval. Verified by `test56_local.py` (`READONLY_WALLS`, `NO_DELEGATION_WALLS`).
3. **`AGENTS.md` size cap:** Root generated `AGENTS.md` must fit within `ROOT_BUDGET` (11,700 chars; 12,000 hard cap for Devin/Windsurf). Verified across all 21 agents by `validate_content.py`.
4. **Decimal versioning (+0.01 only on push / ship / publish):** Only bump the version when pushing/shipping/publishing, using two decimal places (`10.4` -> `10.41` -> ... -> `10.49` -> `10.50` -> `10.51`; `11.00` -> `11.01`). Versions are ordered as decimal numbers. Larger minor bumps require owner request (`--owner-approved-bump`), and major bumps (`X.00`) require explicit owner approval (`--owner-approved-major`; without it, `X.99` steps to `X.991`). Never edit `dev/tools/released.txt` by hand.
5. **Privacy & placeholders:** Never commit real personal names, PC names, local paths, or Perforce usernames — always use `devuser`, `DevPC`, `Dev_Main`.
6. **Dual-copy docs & open bugs:** Keep `dev/MAINTAINING.md` identical to `dev/tree/content/kit/MAINTAINING.md`, and `dev/OPEN_BUGS.md` identical to `dev/tree/content/kit/OPEN_BUGS.md`. Update `OPEN_BUGS.md` only on merge/release.
7. **Pinned texts:** `dev/tools/test57_handoff.py` pins critical sections of `MAINTAINING.md` and `dev/AGENTS.md` in `PINNED`. Intentional edits to pinned sections require updating `PINNED` explicitly and naming the change in your report.
8. **1–5 severity & review ratings:** All bug reports and multi-file reviews must be grouped 5 (highest/critical) down to 1 (cosmetic), one line each: `[4] short title - where - what is wrong or what to do`.

## Packaging & publishing a release

Only run when the owner explicitly asks to publish a new version:

1. Bump the version (`+0.01`) in every location listed under **Where the version lives** in [dev/MAINTAINING.md](../dev/MAINTAINING.md), reset `PREV_CHANGED` / `PREV_CHANGED_FOR` in `dev/tools/test56_local.py`, and update `dev/CHANGELOG.md`, `dev/README.md`, `dev/QUICKSTART.md`, `dev/OPEN_BUGS.md` (if bugs were fixed/added), and `dev/MAINTAINING.md`.
2. From `dev/`, package into a folder **outside** the repository (this runs the full test suite automatically):
   ```bash
   mkdir -p /tmp/uak-releases
   bash tools/package.sh tree /tmp/uak-releases UE_AgentKit_v<new_version>
   ```
3. Copy `UE_AgentKit_Setup_<new_version>.exe` and `ue_agentkit_setup.cmd` into `releases/`, remove the previous `.exe`, update `releases/latest.json` (`version`, `file`, `sha256`, `size`), update root `README.md` links, and sync `dev/MAINTAINING.md` and `dev/OPEN_BUGS.md` from `dev/tree/content/kit/`. Never commit the release `.zip` archive.
4. Push the branch, open a PR against `main`, and squash-merge as one clean commit (`UE AgentKit <new_version>`) with no AI attribution lines.
