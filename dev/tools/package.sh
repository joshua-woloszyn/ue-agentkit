#!/bin/bash
# Test, build and package a UE AgentKit release into a NEW folder and zip. It never replaces or deletes a release
# folder or zip (it does rewrite tools/released.txt and remove __pycache__ folders from the tree).
#
# usage: tools/package.sh TREE OUT_DIR NAME      (or set UAK_TREE, UAK_OUT, UAK_NAME instead)
#   TREE     the kit's source tree (src/ and content/), with the new version in every place MAINTAINING.md lists
#   OUT_DIR  the folder the release goes into: it gets OUT_DIR/NAME/ and OUT_DIR/NAME.zip, which must not exist yet
#   NAME     exactly UE_AgentKit_v<the tree's version>, e.g. UE_AgentKit_v<new version>
# example, run in your work folder (a copy of the last release folder): bash tools/package.sh tree .. UE_AgentKit_v<new version>
#
# It refuses, before it runs anything:
#   - when NAME is not exactly UE_AgentKit_v<the tree's version>, or that version breaks the versioning rule
#     (6.10, 6.20: a version never ends in 0 after the point; MAINTAINING.md, Versioning);
#   - when OUT_DIR already holds a release of that version, under that name or with anything added to it
#     (UE_AgentKit_v5.8_fix, UE_AgentKit_v5.8.zip, ...): a released version is never shipped a second time. To
#     rebuild a version that was never sent, the owner moves the old build out of OUT_DIR first;
#   - when OUT_DIR/NAME is, holds, or is inside the folder that holds tools/ (your work folder), the tools folder,
#     TREE, or the docs folder (real paths are compared: relative paths, trailing slashes and links make no
#     difference);
#   - when the previous release is not known (see UAK_PREV_RELEASE), BUNDLE_FLAGS holds anything but
#     --owner-approved-major or --owner-approved-bump, or UAK_ONLY_TESTS is set (a release runs every test).
# Optional environment variables:
#   UAK_DOCS          the folder holding the release docs to ship (README.md, CHANGELOG.md, QUICKSTART.md,
#                     NOTES_RESOLVED.md, AGENTS.md, CLAUDE.md); default: the folder that holds tools/ (release archive)
#                     or dist/ next to the scripts' folder (maintainer layout)
#   UAK_PREV_RELEASE  the previous release's ue_agentkit_setup.cmd, for the checks that projects get the same files as
#                     before (apart from version strings and PREV_CHANGED) and that its projects update cleanly;
#                     default in the release archive: the setup file in the folder that holds tools/, which is the
#                     previous release until you ship. Packaging refuses when it is not set or the file does not exist.
#   BUNDLE_FLAGS      only --owner-approved-major (X.00) or --owner-approved-bump (larger minor bump), when owner asked
#   and every variable tools/run_tests.sh reads (UAK_OLD_RELEASES, UAK_REAL_PACKAGES, ...).
#
# Steps: the refusals above; run every test (tools/run_tests.sh TREE); build the setup file for real (this is the only
# step that writes tools/released.txt); check the version in its --version, its header and released.txt; copy the
# setup file, the docs, MAINTAINING.md and OPEN_BUGS.md (from the tree) and tools/ (scripts and fixtures, no __pycache__) into a new
# folder; zip it. Everything is made under a temporary name in OUT_DIR and gets its real name only at the end, so a
# failed run leaves no release behind.
set -u
export PYTHONDONTWRITEBYTECODE=1
HERE=$(cd "$(dirname "$0")" && pwd)
WORKDIR=$(cd "$HERE/.." && pwd)                 # the folder that holds tools/ (your work folder)
if [ -d "$HERE/fixtures" ]; then
  ARCHIVE=1; FIX="$HERE/fixtures"; DOCS="${UAK_DOCS:-$WORKDIR}"
else
  ARCHIVE=0; FIX="$WORKDIR/fixtures"; DOCS="${UAK_DOCS:-$WORKDIR/dist}"
fi
TREE="${1:-${UAK_TREE:-}}"; OUT="${2:-${UAK_OUT:-}}"; NAME="${3:-${UAK_NAME:-}}"
if [ -z "$TREE" ] || [ -z "$OUT" ] || [ -z "$NAME" ]; then
  echo "usage: $0 TREE OUT_DIR NAME   (e.g. $0 tree .. UE_AgentKit_v<new version>, NAME exactly UE_AgentKit_v and the tree's version)"; exit 2
fi
refuse() { echo "package: REFUSED: $*"; echo "Nothing was built, changed or deleted."; exit 2; }
[ -f "$TREE/src/agentkit/__init__.py" ] || refuse "$TREE is not a kit source tree (no src/agentkit/__init__.py)"
[ -d "$OUT" ] || refuse "the output folder $OUT does not exist (make it first, or use .. for the folder above your work folder)"
VERSION=$(sed -n 's/^VERSION = "\([^"]*\)".*/\1/p' "$TREE/src/agentkit/__init__.py")
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+$ ]] || refuse "the tree's VERSION ('$VERSION') is not MAJOR.MINOR"
# the versioning rule (MAINTAINING.md, Versioning): two decimal places (+0.01 per merge to main: 10.41, 10.50,
# 11.00, 11.01), or .991+ after .99 when a major bump has not been approved yet
[[ "$VERSION" =~ ^[0-9]+\.([0-9]{2}|99+[1-9])$ ]] || refuse "the tree's VERSION ('$VERSION') breaks the versioning rule: use two decimal places (e.g. 10.41, 10.50, 11.00; after X.99 comes X.991 without a major bump) (MAINTAINING.md, Versioning)"
[ "$NAME" = "UE_AgentKit_v$VERSION" ] || refuse "NAME must be exactly UE_AgentKit_v$VERSION, the tree's version (got '$NAME')"
case "${BUNDLE_FLAGS:-}" in ""|--owner-approved-major|--owner-approved-bump) ;; *) refuse "BUNDLE_FLAGS may only be --owner-approved-major or --owner-approved-bump (got '$BUNDLE_FLAGS'): a release is always a real, recorded build" ;; esac
[ -z "${UAK_ONLY_TESTS:-}" ] || refuse "UAK_ONLY_TESTS is set: a release runs every test (unset it)"
[ -z "${UAK_60_ONLY:-}" ] || refuse "UAK_60_ONLY is set: a release runs every test (unset it)"
# 9.0: a release ships the Windows installer of the UE AgentKit app (tools/build_installer.sh): its tools must be here
# before the tests run, not after
INSTALLER=0
if [ "${VERSION%%.*}" -ge 9 ]; then
  INSTALLER=1
  for tool in makensis x86_64-w64-mingw32-gcc x86_64-w64-mingw32-windres msiextract; do
    command -v "$tool" > /dev/null || refuse "$tool is not installed: a 9.x release ships the Windows installer (apt-get install nsis gcc-mingw-w64-x86-64 msitools)"
  done
fi
# the real folder OUT names (links and .. resolved the same way for the checks and for the release itself)
OUTREAL="$(cd -P "$OUT" && pwd -P)" || refuse "cannot open the output folder $OUT"

# real paths, compared as text: is DEST one of the protected folders, inside one, or does it hold one? Is this
# version already in OUT, under any name (the work folder itself aside)?
python3 -I - "$OUTREAL" "$NAME" "$WORKDIR" "$HERE" "$TREE" "$DOCS" <<'EOF' || exit 2
import os, re, sys
out, name = sys.argv[1], sys.argv[2]
dest = os.path.join(out, name)
work = os.path.realpath(sys.argv[3])
same_version = sorted(n for n in os.listdir(out) if re.match(re.escape(name) + r"($|[^0-9])", n) and
                      os.path.realpath(os.path.join(out, n)) != work)
if same_version:
    print("package: REFUSED: %s already holds %s: version %s is already built there. A released version is never "
          "shipped again: bump the version (MAINTAINING.md, Start here). Only when the owner wants a version that was "
          "never sent rebuilt, they move the old build out of that folder first." % (out, ", ".join(same_version),
                                                                                     name[len("UE_AgentKit_v"):]))
    print("Nothing was built, changed or deleted.")
    sys.exit(2)
cur = os.path.realpath(out)
while True:
    if os.path.exists(os.path.join(cur, ".git")):
        print("package: REFUSED: %s sits inside a git repository (%s). Package into a folder outside the repository "
              "(for example /tmp/ue-agentkit-out) so release archives are never written into git." % (dest, cur))
        print("Nothing was built, changed or deleted.")
        sys.exit(2)
    parent = os.path.dirname(cur)
    if parent == cur:
        break
    cur = parent
labels = ("the folder that holds tools/ (your work folder)", "the tools folder", "the source tree", "the docs folder")
for label, path in zip(labels, sys.argv[3:]):
    real = os.path.realpath(path)
    same = os.path.normcase(dest) == os.path.normcase(real)
    inside = os.path.normcase(dest).startswith(os.path.normcase(real.rstrip(os.sep) + os.sep))
    holds = os.path.normcase(real).startswith(os.path.normcase(dest.rstrip(os.sep) + os.sep))
    if same or inside or holds:
        how = "is" if same else ("is inside" if inside else "holds")
        print("package: REFUSED: %s %s %s (%s). Package into a new folder next to your work folder, e.g. "
              "'tools/package.sh tree .. %s' run in the work folder." % (dest, how, label, real, name))
        print("Nothing was built, changed or deleted.")
        sys.exit(2)
EOF
DEST="$OUTREAL/$NAME"; ZIP="$DEST.zip"
for p in "$DEST" "$ZIP"; do
  if [ -e "$p" ] || [ -L "$p" ]; then
    refuse "$p already exists. package.sh never replaces or deletes a release: give the new release a new name (the new version), or move the old one away yourself"
  fi
done
for f in README.md CHANGELOG.md QUICKSTART.md NOTES_RESOLVED.md AGENTS.md CLAUDE.md; do
  [ -f "$DOCS/$f" ] || refuse "$DOCS/$f is missing (set UAK_DOCS to the folder with the release docs)"
done
if [ -n "$(find "$FIX" -name '*.uproject' 2> /dev/null)" ]; then
  refuse "the fixtures hold a .uproject file; ship it as <name>.uproject.fixture (setup would find it as another project)"
fi
# the previous release: the same-files check must run before a release ships
if [ -z "${UAK_PREV_RELEASE:-}" ] && [ $ARCHIVE = 1 ]; then
  if [ -f "$WORKDIR/ue_agentkit_setup.cmd" ]; then
    UAK_PREV_RELEASE="$WORKDIR/ue_agentkit_setup.cmd"
  elif [ -f "$WORKDIR/../releases/ue_agentkit_setup.cmd" ]; then
    UAK_PREV_RELEASE="$WORKDIR/../releases/ue_agentkit_setup.cmd"
  fi
fi
[ -n "${UAK_PREV_RELEASE:-}" ] || refuse "UAK_PREV_RELEASE is not set: set it to the previous release's ue_agentkit_setup.cmd (the check that projects get the same files as before must run before a release ships)"
[ -f "$UAK_PREV_RELEASE" ] || refuse "UAK_PREV_RELEASE=$UAK_PREV_RELEASE does not exist"
UAK_PREV_RELEASE="$(cd "$(dirname "$UAK_PREV_RELEASE")" && pwd)/$(basename "$UAK_PREV_RELEASE")"
export UAK_PREV_RELEASE UAK_REQUIRE_PREV=1        # UAK_REQUIRE_PREV: test56 fails, never skips, that comparison

echo "== UE AgentKit $VERSION from $TREE"
echo "== new release: $DEST (and $NAME.zip)"
echo "== previous release for the same-files check: $UAK_PREV_RELEASE"
find "$TREE" -name __pycache__ -prune -exec rm -rf {} + 2> /dev/null

echo "== tests"
bash "$HERE/run_tests.sh" "$TREE" || { echo "TESTS FAILED: nothing was packaged"; exit 1; }

# everything is made under a temporary name and renamed at the end; on failure only that is removed
STAGE=$(mktemp -d "$(dirname "$DEST")/.$NAME.packaging.XXXXXX") || { echo "package: cannot make a folder in $OUT"; exit 1; }
chmod "$(printf '%o' $(( 0777 & ~0$(umask) )))" "$STAGE"     # mktemp makes it private; a release folder is not
DONE=0
cleanup() { [ $DONE = 1 ] || { rm -rf "$STAGE"; rm -f "$STAGE.zip"; echo "package: FAILED: nothing was packaged"; }; }
trap cleanup EXIT
mkdir -p "$STAGE/tools/fixtures"
echo "== build (writes tools/released.txt)"
python3 -I "$HERE/bundle.py" "$TREE" "$STAGE/ue_agentkit_setup.cmd" ${BUNDLE_FLAGS:-} || { echo "BUILD FAILED"; exit 1; }
v=$( cd "$STAGE" && python3 -I -X utf8 ue_agentkit_setup.cmd --version )
[ "$v" = "UE AgentKit $VERSION" ] || { echo "package: the setup file says '$v', the tree says $VERSION"; exit 1; }
grep -q "^# UE AgentKit $VERSION - single-file setup" "$STAGE/ue_agentkit_setup.cmd" || { echo "package: the setup file's header does not say $VERSION"; exit 1; }
[ "$(cat "$HERE/released.txt" 2> /dev/null)" = "$VERSION" ] || { echo "package: tools/released.txt does not say $VERSION after the build"; exit 1; }
echo "$v"

if [ $INSTALLER = 1 ]; then
  echo "== the Windows installer (tools/build_installer.sh)"
  [ -f "$HERE/build_installer.sh" ] || { echo "package: tools/build_installer.sh is missing"; exit 1; }
  bash "$HERE/build_installer.sh" "$STAGE/ue_agentkit_setup.cmd" "$STAGE/UE_AgentKit_Setup_$VERSION.exe" ||
    { echo "INSTALLER FAILED"; exit 1; }
fi

echo "== copy"
for f in README.md CHANGELOG.md QUICKSTART.md NOTES_RESOLVED.md AGENTS.md CLAUDE.md; do cp "$DOCS/$f" "$STAGE/" || exit 1; done
cp "$TREE/content/kit/MAINTAINING.md" "$TREE/content/kit/OPEN_BUGS.md" "$STAGE/" || exit 1
for f in "$HERE"/*.py "$HERE"/*.sh "$HERE"/header.txt "$HERE"/tail.txt "$HERE"/released.txt; do cp "$f" "$STAGE/tools/" || exit 1; done
# 7.3: the source of the overlay's pictures (tools/art/build_art.py and the drawing it runs)
mkdir -p "$STAGE/tools/art" && for f in "$HERE"/art/*.py; do cp "$f" "$STAGE/tools/art/" || exit 1; done
# 9.0: the installer's sources (UE AgentKit.exe, the NSIS script, the icon maker)
if [ -d "$HERE/installer" ]; then
  mkdir -p "$STAGE/tools/installer" && for f in "$HERE"/installer/*; do cp "$f" "$STAGE/tools/installer/" || exit 1; done
fi
# source slices of content/runtime/uak.py (built by tools/build_uak.py)
if [ -d "$HERE/runtime_src" ]; then
  mkdir -p "$STAGE/tools/runtime_src" && for f in "$HERE"/runtime_src/*; do cp "$f" "$STAGE/tools/runtime_src/" || exit 1; done
fi
cp -R "$FIX/." "$STAGE/tools/fixtures/" || exit 1
find "$STAGE" \( -name __pycache__ -o -name '*.pyc' -o -name .uak-test-work \) -prune -exec rm -rf {} + 2> /dev/null
chmod +x "$STAGE"/tools/*.sh "$STAGE/tools/fixtures/fakebin/p4" "$STAGE"/tools/fixtures/UE_5.*/Engine/Binaries/Linux/* 2> /dev/null

echo "== zip"
python3 -I - "$STAGE" "$NAME" "$STAGE.zip" <<'EOF' || { echo "ZIP FAILED"; exit 1; }
import os, sys, zipfile
stage, name, target = sys.argv[1], sys.argv[2], sys.argv[3]
with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
    for d, dirs, files in os.walk(stage):
        dirs.sort()
        rel = os.path.relpath(d, stage).replace(os.sep, "/")
        arc = name if rel == "." else name + "/" + rel
        z.write(d, arc + "/")                       # folders too: the fixtures have empty ones
        for f in sorted(files):
            z.write(os.path.join(d, f), arc + "/" + f)  # keeps the Unix file modes
EOF
# the real names, only now (and only if nothing took them meanwhile)
if [ -e "$DEST" ] || [ -e "$ZIP" ]; then echo "package: $DEST or its zip appeared while packaging"; exit 1; fi
mv "$STAGE.zip" "$ZIP" || exit 1
mv "$STAGE" "$DEST" || { mv "$ZIP" "$STAGE.zip"; exit 1; }
DONE=1
ls -la "$ZIP"; ls -la "$DEST" "$DEST/tools"
echo "== packaged UE AgentKit $VERSION: $DEST and $ZIP"
