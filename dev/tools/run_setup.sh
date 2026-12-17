#!/bin/bash
# Run a setup file on a fresh copy of the fake project, to try a change by hand.
# usage: tools/run_setup.sh <bundle.cmd> <engine_root> <outdir> [extra setup args...]
#   engine_root  a fake engine from the fixtures, e.g. tools/fixtures/UE_5.7 or tools/fixtures/UE_5.8
#   outdir       a new folder, an empty one, or one this script made before (it holds .uak-run-setup; it is emptied
#                first). Anything else is refused: a file, a link (also written as "link/"), a folder with other files
#                in it or that cannot be listed, an empty name.
# example: tools/run_setup.sh build/ue_agentkit_setup.cmd tools/fixtures/UE_5.7 /some/new/folder --yes --agents claude
set -u
if [ $# -lt 3 ]; then echo "usage: $0 <bundle.cmd> <engine_root> <outdir> [extra setup args...]"; exit 2; fi
refuse() { echo "run_setup: REFUSED: $*. Nothing was changed."; exit 2; }
HERE=$(cd "$(dirname "$0")" && pwd)
if [ -d "$HERE/fixtures" ]; then FIX="$HERE/fixtures"; else FIX="$(cd "$HERE/.." && pwd)/fixtures"; fi
[ -f "$1" ] || refuse "no such setup file: $1"
BUNDLE="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
[ -d "$2" ] || refuse "no such engine folder: $2"
ENGINE="$(cd "$2" && pwd)"; OUT="$3"; shift 3
[ -n "$OUT" ] || refuse "the output folder is an empty name"
# the name without trailing slashes or /. ("lnk/" and "lnk/." name the link's target; the link itself is refused)
BARE="$OUT"
while :; do case "$BARE" in */) BARE="${BARE%/}" ;; */.) BARE="${BARE%/.}" ;; *) break ;; esac; [ -n "$BARE" ] || break; done
if [ -L "$OUT" ] || { [ -n "$BARE" ] && [ -L "$BARE" ]; } || { [ -e "$OUT" ] && [ ! -d "$OUT" ]; }; then
  refuse "$OUT exists and is not a plain folder (a file or a link): pick a new folder"
fi
# Refuse an output folder inside a git checkout (setup would detect that repo and write agent/hook files to its root).
PROBE="$BARE"
case "$PROBE" in /*) ;; *) PROBE="$(pwd -P)/$PROBE" ;; esac
while [ ! -d "$PROBE" ] && [ "$PROBE" != "/" ]; do PROBE="$(dirname "$PROBE")"; done
PROBE="$(cd -P "$PROBE" 2>/dev/null && pwd -P)" || PROBE="/"
CHECK_GIT="$PROBE"
while :; do
  if [ -e "$CHECK_GIT/.git" ]; then
    refuse "$OUT sits inside a git repository ($CHECK_GIT): pick a folder outside the repo (for example /tmp/uak-try) so test files never land at the repo root"
  fi
  [ "$CHECK_GIT" = "/" ] && break
  CHECK_GIT="$(dirname "$CHECK_GIT")"
done
if [ -d "$OUT" ]; then
  LISTING=$(ls -A "$OUT") || refuse "cannot list $OUT: pick a new folder"
  if [ -n "$LISTING" ]; then
    [ -f "$OUT/.uak-run-setup" ] || refuse "$OUT is not empty and was not made by this script: pick a new folder"
    find "$OUT" -mindepth 1 -maxdepth 1 -exec rm -rf {} + || exit 1      # a folder this script made before
  fi
fi
mkdir -p "$OUT" || exit 1
OUT="$(cd "$OUT" && pwd)" || exit 1
echo "Made by tools/run_setup.sh (a copy of the fake project): safe to delete." > "$OUT/.uak-run-setup" || exit 1
cp -R "$FIX/proj_template/." "$OUT/" || exit 1
# the fixtures hold MyGame.uproject.fixture (so setup's search for other projects never finds it in the archive)
find "$OUT" -name '*.uproject.fixture' -exec sh -c 'mv "$1" "${1%.fixture}"' _ {} \; || exit 1
cp "$BUNDLE" "$OUT/ue_agentkit_setup.cmd" || exit 1
cd "$OUT" && python3 -I -X utf8 ue_agentkit_setup.cmd --engine "$ENGINE" "$@"
