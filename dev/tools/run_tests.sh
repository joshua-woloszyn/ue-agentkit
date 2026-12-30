#!/bin/bash
# Run every UE AgentKit test and print one summary line per test, then a final PASS or FAIL line.
#
# usage: tools/run_tests.sh [TREE]
#   TREE  the kit's source tree (src/ and content/). Without it the tests use the tree inside the setup file
#         (UAK_SETUP, default: ue_agentkit_setup.cmd in the release folder), extracted into the scratch folder.
#
# What it does: builds a setup file from TREE into the scratch folder (never into the release folder, and never
# touching tools/released.txt), checks that it extracts and rebuilds byte for byte, then runs validate_content.py,
# every test*.py and integration_test.sh against it. Logs go to the scratch folder's logs/ folder. When everything
# passes, the scratch folder is emptied; when something fails, it is kept and its path is printed.
#
# Optional environment variables (see testpaths.py for the full list):
#   UAK_TEST_WORK      scratch folder (default: work-tests/ next to the tools folder, or a short folder of its own in
#                      the system temp folder when that path is over 100 characters or has a space, a quote or another
#                      special character); a folder the tests did not make and that is not empty is refused, and so is
#                      a path with such a character
#   UAK_OLD_RELEASES   folder holding UE_AgentKit_v5.1/, v5.2/, v5.4/, v5.5/ (each with ue_agentkit_setup.cmd)
#   UAK_PREV_RELEASE   the previous release's ue_agentkit_setup.cmd (5.6 or newer), for the same-files and update
#                      checks; default in the release archive: ue_agentkit_setup.cmd in the folder that holds tools/
#                      (the release you started from)
#   UAK_REAL_PACKAGES  folder with real editor packages (uasset-rs/, uassetapi/)
#   UAK_KEEP_WORK=1    keep the scratch folder even when everything passes
#   UAK_ONLY_TESTS     "validate_content test57_handoff ...": run only these tests (after the build check), for a quick
#                      look; the last line then says it was not a full run (tools/package.sh refuses it)
# A check that needs one that is not set prints a SKIP line; SKIP is not a failure. One that is set to a path that
# does not exist is a FAIL: nothing runs until it is fixed or unset.
# A tools folder whose path has a space, a quote or another special character (a work folder in "C:\Users\Your Name",
# for example) works: the shell tests cannot use such a path, so this script copies tools/ (scripts and fixtures) into
# the scratch folder, which is then a short folder in the system temp folder, and runs the copy.
set -u
export PYTHONDONTWRITEBYTECODE=1          # no __pycache__ folders in the release folder
unset DISPLAY WAYLAND_DISPLAY             # non-GUI hook tests must not spawn detached overlay windows; GUI tests launch Xvfb
HERE=$(cd "$(dirname "$0")" && pwd)
if [ -d "$HERE/fixtures" ]; then
  ARCHIVE=1; FIX="$HERE/fixtures"; RELEASE="$(cd "$HERE/.." && pwd)"                  # release archive: tools/fixtures
else
  ARCHIVE=0; FIX="$(cd "$HERE/.." && pwd)/fixtures"; RELEASE="$(cd "$HERE/.." && pwd)/dist"   # maintainer layout
fi
PY="python3"
command -v "$PY" > /dev/null 2>&1 || { echo "run_tests: python3 is not on PATH (the tests need Python 3)"; exit 2; }

# ---- settings: a path that is set but does not exist is a mistake (FAIL), not a reason to skip; relative paths are
# made absolute here, because the tests run in other folders
bad=""
abspath() { "$PY" -I -c 'import os,sys;print(os.path.abspath(sys.argv[1]))' "$1"; }
for v in UAK_PREV_RELEASE UAK_OLD_RELEASES UAK_REAL_PACKAGES UAK_DOCS $(env | sed -n 's/^\(UAK_OLD_[0-9][0-9]*_[0-9][0-9]*\)=.*/\1/p'); do
  val="${!v:-}"
  [ -n "$val" ] || continue
  case "$v" in UAK_PREV_RELEASE|UAK_OLD_[0-9]*) [ -f "$val" ] ;; *) [ -d "$val" ] ;; esac || { bad="$bad $v=$val"; continue; }
  export "$v=$(abspath "$val")"
done
if [ -n "$bad" ]; then
  echo "FAIL settings:$bad does not exist. Fix the path or unset it (an unset one only skips the checks that need it)."
  exit 2
fi
DEFAULT_SETUP="$RELEASE/ue_agentkit_setup.cmd"
if [ ! -f "$DEFAULT_SETUP" ] && [ $ARCHIVE = 1 ] && [ -f "$RELEASE/../releases/ue_agentkit_setup.cmd" ]; then
  DEFAULT_SETUP="$(abspath "$RELEASE/../releases/ue_agentkit_setup.cmd")"
fi
if [ -z "${UAK_PREV_RELEASE:-}" ] && [ $ARCHIVE = 1 ] && [ -f "$DEFAULT_SETUP" ]; then
  export UAK_PREV_RELEASE="$DEFAULT_SETUP"     # release archive or GitHub dev/ layout: the published release
fi

# a path the shell tests can use as it is: no space, quote or other special character (integration_test.sh pastes
# paths into shell commands)
safe_path() { case "$1" in *[!A-Za-z0-9._/+@:,=~-]*) return 1 ;; esac; return 0; }

# ---- the scratch folder: new, empty, or made by the tests before (it holds the marker file)
WROOT=${UAK_TEST_WORK:-$("$PY" -I -B "$HERE/testpaths.py" --default-work)}
# an empty name, or a folder that cannot be listed or entered, stops the run before anything is written or deleted
[ -n "$WROOT" ] || { echo "run_tests: no scratch folder: $HERE/testpaths.py printed none (is it there?). Set UAK_TEST_WORK."; exit 2; }
safe_path "$WROOT" || { echo "run_tests: the scratch folder '$WROOT' has a space, a quote or another special character in its path: set UAK_TEST_WORK to a folder whose path has only letters, digits and . _ - / (or unset it)"; exit 2; }
MADE_ROOT=${UAK_MADE_ROOT:-0}
if [ -d "$WROOT" ]; then
  listing=$(ls -A "$WROOT") || { echo "run_tests: cannot list $WROOT: set UAK_TEST_WORK to a folder you can read"; exit 2; }
  if [ -n "$listing" ] && [ ! -f "$WROOT/.uak-test-work" ]; then
    echo "run_tests: $WROOT is not empty and was not made by the tests: set UAK_TEST_WORK to an empty or new folder"; exit 2
  fi
else
  MADE_ROOT=1
fi
mkdir -p "$WROOT" || exit 2
W0="$WROOT"; WROOT="$(cd "$W0" && pwd)" && [ -n "$WROOT" ] && [ "$WROOT" != / ] || { echo "run_tests: cannot enter the scratch folder $W0: set UAK_TEST_WORK to a folder you can use"; exit 2; }
echo "Scratch folder of the UE AgentKit tests: safe to delete." > "$WROOT/.uak-test-work" || { echo "run_tests: cannot write in $WROOT"; exit 2; }

# ---- a tools folder the shell tests cannot use as it is: run a copy of it from the scratch folder
if [ -z "${UAK_TOOLS_COPY:-}" ] && { ! safe_path "$HERE" || ! safe_path "$FIX"; }; then
  if [ -n "${1:-}" ]; then
    T="$(cd "$1" 2> /dev/null && pwd)" || { echo "run_tests: no such folder: $1"; exit 2; }; set -- "$T"
  elif [ -z "${UAK_TREE:-}" ]; then
    export UAK_SETUP="$(abspath "${UAK_SETUP:-$DEFAULT_SETUP}")"
  fi
  C="$WROOT/tools"
  rm -rf "$C" && mkdir -p "$C/fixtures" && cp "$HERE"/*.py "$HERE"/*.sh "$HERE"/*.txt "$C/" && cp -R "$FIX/." "$C/fixtures/" || { echo "run_tests: cannot copy the tools into $C"; exit 2; }
  [ -d "$HERE/art" ] && { cp -R "$HERE/art" "$C/" || { echo "run_tests: cannot copy art/ into $C"; exit 2; }; }
  [ -d "$HERE/installer" ] && { cp -R "$HERE/installer" "$C/" || { echo "run_tests: cannot copy installer/ into $C"; exit 2; }; }
  [ -d "$HERE/runtime_src" ] && { cp -R "$HERE/runtime_src" "$C/" || { echo "run_tests: cannot copy runtime_src/ into $C"; exit 2; }; }
  echo "The tools folder's path has a space, a quote or another special character, which the shell tests cannot use:"
  echo "running a copy of it from the scratch folder ($C)."
  export UAK_TEST_WORK="$WROOT" UAK_TOOLS_COPY=1 UAK_MADE_ROOT=$MADE_ROOT UAK_DOCS="$(abspath "${UAK_DOCS:-$RELEASE}")"
  exec bash "$C/run_tests.sh" "$@"
fi
for d in tree build logs it; do rm -rf "$WROOT/$d"; done
mkdir -p "$WROOT/build" "$WROOT/logs"
export UAK_TEST_WORK="$WROOT"
LOGS="$WROOT/logs"

# fixtures lose their executable bits, and their empty folders, when the archive is unpacked by some tools (git drops
# empty folders too): put them back
chmod +x "$FIX/fakebin/p4" "$FIX"/UE_5.*/Engine/Binaries/Linux/* 2> /dev/null
mkdir -p "$FIX/proj_template/Content" "$FIX/proj_template/Source/MyGame/Private" "$FIX/UE_5.7/Engine/Binaries/Win64"

# ---- the source tree
if [ -n "${1:-}" ]; then
  TREE="$(cd "$1" 2> /dev/null && pwd)" || { echo "run_tests: no such folder: $1"; exit 2; }
elif [ -n "${UAK_TREE:-}" ]; then
  TREE="$(cd "$UAK_TREE" && pwd)" || exit 2
else
  SETUP="${UAK_SETUP:-$DEFAULT_SETUP}"
  [ -f "$SETUP" ] || { echo "run_tests: no source tree given and no setup file at $SETUP"; exit 2; }
  echo "Extracting the source tree from $SETUP"
  ( cd "$WROOT" && "$PY" -I -X utf8 "$SETUP" --extract "$WROOT/tree" > "$LOGS/extract.log" 2>&1 ) || { cat "$LOGS/extract.log"; exit 2; }
  TREE="$WROOT/tree"
fi
[ -f "$TREE/src/agentkit/__init__.py" ] || { echo "run_tests: $TREE has no src/agentkit/: not a kit source tree"; exit 2; }
find "$TREE" -name __pycache__ -prune -exec rm -rf {} + 2> /dev/null
VERSION=$(sed -n 's/^VERSION = "\([^"]*\)".*/\1/p' "$TREE/src/agentkit/__init__.py")
echo "Testing UE AgentKit $VERSION from $TREE"
echo "Scratch folder: $WROOT"
echo "Previous release (for the same-files check): ${UAK_PREV_RELEASE:-not set, that check is skipped}"
echo

failed=""; nfail=0; nskip=0; ntests=0
line() { printf '%-5s %-22s %s\n' "$1" "$2" "$3"; }
# summarise one test log: ok/PASS lines, FAIL lines, SKIP lines
summary() {
  local log=$1 ok fl sk
  ok=$(grep -c -E '^(ok |PASS )' "$log"); fl=$(grep -c -E '^FAIL ' "$log"); sk=$(grep -c -E '^SKIP ' "$log")
  echo "$ok $fl $sk"
}
ONLY=" ${UAK_ONLY_TESTS:-} "
run() {   # run NAME COMMAND...: the command's output goes to logs/NAME.log
  local name=$1; shift
  if [ "$ONLY" != "  " ] && [ "$name" != build ]; then case "$ONLY" in *" $name "*) ;; *) return 0 ;; esac; fi
  local t0=$(date +%s) rc
  "$@" > "$LOGS/$name.log" 2>&1; rc=$?
  local dt=$(( $(date +%s) - t0 ))
  read -r ok fl sk <<< "$(summary "$LOGS/$name.log")"
  ntests=$((ntests+1)); nskip=$((nskip+sk))
  if [ $rc = 0 ] && [ "$fl" = 0 ]; then
    line PASS "$name" "$ok ok, $sk skipped, ${dt}s"
  else
    [ "$fl" = 0 ] && fl="exit code $rc," || fl="$fl failed,"
    line FAIL "$name" "$fl $ok ok, $sk skipped, ${dt}s (log: $LOGS/$name.log)"
    failed="$failed $name"; nfail=$((nfail+1))
  fi
}

# ---- build and round trip
BUNDLE="$WROOT/build/ue_agentkit_setup.cmd"
build_check() {
  if [ -d "$HERE/runtime_src" ] && [ -f "$HERE/build_uak.py" ] && [ -z "${UAK_SETUP:-}" ]; then
    "$PY" -I "$HERE/build_uak.py" --tree "$TREE" --src "$HERE/runtime_src" --check || return 1
  fi
  "$PY" -I "$HERE/bundle.py" "$TREE" "$BUNDLE" --no-record || return 1
  echo "PASS  bundle builds"
  rm -rf "$WROOT/build/rt" && mkdir -p "$WROOT/build/rt"
  ( cd "$WROOT/build/rt" && "$PY" -I -X utf8 "$BUNDLE" --extract tree > /dev/null ) || { echo "FAIL  extract"; return 1; }
  "$PY" -I "$HERE/bundle.py" "$WROOT/build/rt/tree" "$WROOT/build/rt/rebuilt.cmd" --no-record > /dev/null || { echo "FAIL  rebuild"; return 1; }
  cmp -s "$BUNDLE" "$WROOT/build/rt/rebuilt.cmd" && echo "PASS  extract and rebuild give the same file" || { echo "FAIL  extract and rebuild differ"; return 1; }
  # --extract never writes into a folder that exists and is not empty (it may hold unfinished work)
  echo "unfinished work" > "$WROOT/build/rt/tree/content/kit/MAINTAINING.md"
  if ( cd "$WROOT/build/rt" && "$PY" -I -X utf8 "$BUNDLE" --extract tree > "$WROOT/build/rt/again.log" 2>&1 ); then
    echo "FAIL  --extract wrote into a folder that is not empty"; return 1;
  fi
  grep -q "^unfinished work$" "$WROOT/build/rt/tree/content/kit/MAINTAINING.md" && grep -q "not empty" "$WROOT/build/rt/again.log" &&
    echo "PASS  --extract refuses a folder that is not empty and changes nothing in it" || { echo "FAIL  --extract into a folder that is not empty"; cat "$WROOT/build/rt/again.log"; return 1; }
  mkdir "$WROOT/build/rt/empty" && ( cd "$WROOT/build/rt" && "$PY" -I -X utf8 "$BUNDLE" --extract empty > /dev/null ) &&
    test -f "$WROOT/build/rt/empty/src/agentkit/__init__.py" && echo "PASS  --extract fills an empty folder" || { echo "FAIL  --extract into an empty folder"; return 1; }
  "$PY" -c 'import sys;b=open(sys.argv[1],"rb").read();sys.exit(0 if b.count(b"\r\n")==b.count(b"\n") else 1)' "$BUNDLE" && echo "PASS  CRLF line ends (cmd needs them)" || { echo "FAIL  not all line ends are CRLF"; return 1; }
  v=$( cd "$WROOT/build" && "$PY" -I -X utf8 "$BUNDLE" --version )
  [ "$v" = "UE AgentKit $VERSION" ] && echo "PASS  --version says $v" || { echo "FAIL  --version says '$v', the tree says $VERSION"; return 1; }
  rm -rf "$WROOT/build/rt"
}
run build build_check
[ -f "$BUNDLE" ] || { echo; echo "FAIL: the setup file did not build (log: $LOGS/build.log)"; exit 1; }

# ---- content, unit and fixture tests (one at a time: test54_final can flake under heavy load)
run validate_content "$PY" -I -B "$HERE/validate_content.py" "$TREE"
run lint_agent_files "$PY" -I -B "$HERE/lint_agent_files.py" "$TREE"
for t in test_graph_screenshot test_impact test54_w1 test54_w2 test54_w3 test54_w4 test54_r2a test54_r2b test54_r2c \
         test54_final test54_r3rt test54_r3tx test54_r4 test55_fill test56_local test57_handoff test_hooks58 \
         test_60 test_90_app; do
  run "$t" "$PY" -I -B "$HERE/$t.py" "$TREE"
done
# ---- end-to-end suite against the built setup file
run integration bash "$HERE/integration_test.sh" "$BUNDLE"

echo
if [ $nskip != 0 ]; then
  echo "Skipped checks (not failures; each names what it needs):"
  cat "$LOGS"/*.log | sed -n 's/^SKIP  *//p' | sort -u | sed 's/^/  /'
  echo
fi
if [ $nfail = 0 ]; then
  if [ "$ONLY" != "  " ] || [ -n "${UAK_60_ONLY:-}" ]; then
    echo "PASSED (only:${ONLY%% }${UAK_60_ONLY:+ UAK_60_ONLY=$UAK_60_ONLY}; NOT a full run): $ntests tests, $nskip checks skipped"
  else echo "ALL PASSED: $ntests tests, $nskip checks skipped"; fi
  if [ "${UAK_KEEP_WORK:-}" != 1 ]; then
    find "$WROOT" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
    [ $MADE_ROOT = 1 ] && rmdir "$WROOT" 2> /dev/null
  fi
  exit 0
fi
echo "FAILED: $nfail of $ntests tests failed:$failed"
echo "Logs and test projects are kept in $WROOT"
echo "(it can take several hundred MB: delete that folder when you no longer need its logs; it is safe to delete)"
exit 1
