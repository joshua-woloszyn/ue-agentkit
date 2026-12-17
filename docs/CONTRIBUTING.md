# Contributing to UE AgentKit

This guide explains the repository layout, how to run tests safely, and the rules that govern changes in UE AgentKit.

Before making any change, also read [dev/MAINTAINING.md](../dev/MAINTAINING.md) — it is the authoritative maintainer reference checked by the automated test suite.

## Repository layout

```text
releases/        Published artifacts only (UE_AgentKit_Setup_<ver>.exe, ue_agentkit_setup.cmd, latest.json)
dev/
  tree/          Source code (src/agentkit/) and project templates/runtime/plugins (content/)
  tools/         Test scripts, fixtures (fake UE engines/projects/Perforce), bundler, installer builder
  README.md      Full user manual (shipped in release archives)
  QUICKSTART.md  Quick-start user guide
  CHANGELOG.md   Per-version release changelog
  MAINTAINING.md Maintainer checklist, rules, code map, and current handoff state
  HISTORY.md     Archived maintainer notes from older releases (5.x–10.3)
  OPEN_BUGS.md   Known open bugs, rated 5 (critical) down to 1 (cosmetic)
  AGENTS.md      Release-archive agent entrypoint (< 2,000 chars, pinned in test57_handoff.py)
docs/            Developer documentation (ARCHITECTURE.md, CONTRIBUTING.md)
```

## Prerequisites

- **OS:** Linux or macOS (on Windows, use WSL bash).
- **Required for tests:** `bash`, `python3` (3.8+), `git`, `python3-tk` + `xvfb` + `xdotool` (for GUI/overlay/app tests).
- **Required for art scripts (`dev/tools/art/`):** `skia-python`, `numpy`, `pillow`, and `libegl1` on Linux.
- **Required for Windows installer (`dev/tools/build_installer.sh` / `package.sh`):** `nsis` (`makensis`), `gcc-mingw-w64-x86-64`, `msitools` (`msiextract`), `p7zip-full` (`7z`).

## Running tests

Run tests from the repository root or from `dev/`:

```bash
# Full test suite (recommended before every commit)
bash dev/tools/run_tests.sh dev/tree

# Content & template validation across all 21 agents (fast)
python3 -I -B dev/tools/validate_content.py dev/tree

# Run specific test scripts while iterating (NOT a full pass)
UAK_ONLY_TESTS="test57_handoff test56_local" bash dev/tools/run_tests.sh dev/tree

# Run a single group inside test_60.py while iterating (NOT a full pass)
UAK_60_ONLY="t_104_audit_fixes" python3 -I -B dev/tools/test_60.py dev/tree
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
4. **Decimal versioning (+0.01 on every merge to `main`):** Every merge to `main` bumps the version by `+0.01` using two decimal places (`10.4` -> `10.41` -> ... -> `10.49` -> `10.50` -> `10.51`; `11.00` -> `11.01`). Versions are ordered as decimal numbers. Larger minor bumps require owner request (`--owner-approved-bump`), and major bumps (`X.00`) require explicit owner approval (`--owner-approved-major`; without it, `X.99` steps to `X.991`). Never edit `dev/tools/released.txt` by hand.
5. **Dual-copy docs:** `dev/MAINTAINING.md` and `dev/tree/content/kit/MAINTAINING.md` (and `dev/OPEN_BUGS.md` and `dev/tree/content/kit/OPEN_BUGS.md`) must stay identical.
6. **Pinned texts:** `dev/tools/test57_handoff.py` pins critical sections of `MAINTAINING.md` and `dev/AGENTS.md` in `PINNED`. Intentional edits to pinned sections require updating `PINNED` explicitly.
7. **1–5 severity & review ratings:** All bug reports and multi-file reviews must be grouped 5 (highest/critical) down to 1 (cosmetic), one line each: `[4] short title - where - what is wrong or what to do`.

## Packaging & publishing a release

When the owner asks to ship a new version:

1. Bump the version in every location listed under **Where the version lives** in [dev/MAINTAINING.md](../dev/MAINTAINING.md), reset `PREV_CHANGED` / `PREV_CHANGED_FOR` in `dev/tools/test56_local.py`, and update `dev/CHANGELOG.md`, `dev/README.md`, `dev/QUICKSTART.md`, and `dev/MAINTAINING.md`.
2. From `dev/`, package into a folder **outside** the repository:
   ```bash
   mkdir -p /tmp/uak-releases
   bash tools/package.sh tree /tmp/uak-releases UE_AgentKit_v<new_version>
   ```
3. Copy `UE_AgentKit_Setup_<new_version>.exe` and `ue_agentkit_setup.cmd` into `releases/`, remove the previous `.exe`, update `releases/latest.json` (`version`, `file`, `sha256`, `size`), update root `README.md` links, and sync `dev/MAINTAINING.md` and `dev/OPEN_BUGS.md` from `dev/tree/content/kit/`. Never commit the release `.zip` archive.
