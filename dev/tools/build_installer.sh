#!/bin/bash
# 9.0: the UE AgentKit Windows installer (UE_AgentKit_Setup_<version>.exe), made on Linux (or anywhere these run).
#
# usage: tools/build_installer.sh SETUP_CMD OUT_EXE
#   SETUP_CMD  the built ue_agentkit_setup.cmd (tools/bundle.py): the kit, setup and the app (--app)
#   OUT_EXE    the installer to write (a new file; an existing one is never replaced)
#
# What goes in (tools/installer/installer.nsi installs it in %LOCALAPPDATA%\Programs\UE AgentKit):
#   UE AgentKit.exe   tools/installer/launcher.c, built with mingw-w64: starts runtime\pythonw.exe with the app
#   runtime\          the official Python for Windows (python.org, PYVER below) with Tk: its core, exe, lib and tcltk
#                     parts (the .msi files of python.org/ftp/python/PYVER/amd64/), checked against PYSHA below, minus
#                     what the app never uses (IDLE, the turtle demo, ensurepip, the C headers' link libraries)
#   app\              SETUP_CMD
#   app.ico           tools/installer/make_icon.py: the app's own icon
#
# Needs: makensis (NSIS 3), x86_64-w64-mingw32-gcc and -windres (mingw-w64), msiextract (msitools), python3, and
# curl the first time (the Python parts are kept in UAK_PYTHON_CACHE, ~/.cache/ue-agentkit/python-PYVER by default).
# UAK_INSTALLER_RUNTIME=<folder>: that folder is the runtime instead (the tests use a made-up one; nothing is
# downloaded). Ubuntu/Debian: apt-get install nsis gcc-mingw-w64-x86-64 msitools
set -u
export PYTHONDONTWRITEBYTECODE=1
HERE=$(cd "$(dirname "$0")" && pwd)
PYVER=3.13.17
PYSHA_core=592af28b25b8142111b3600c82792f778ffb522b12768170a205fb90e40c72e8
PYSHA_exe=985e3ce8b3f0a432fdadfa5aacac506635816c5d24a36fd6222b9e390da279d5
PYSHA_lib=7d047ae8b57857e33c3827fe77b052297e61bdab6b3fd4fecd343c3c30e3a8ff
PYSHA_tcltk=ae3e5f9dd998b36d14655cd3444d0af906c1849c60aee40994eeb1e460a3cabf

refuse() { echo "build_installer: REFUSED: $*"; echo "No installer was made."; exit 2; }
[ $# -eq 2 ] || { echo "usage: $0 SETUP_CMD OUT_EXE"; exit 2; }
SETUP="$1"; OUT="$2"
[ -f "$SETUP" ] || refuse "no such setup file: $SETUP"
SETUP="$(cd "$(dirname "$SETUP")" && pwd)/$(basename "$SETUP")"
[ -e "$OUT" ] && refuse "$OUT exists already: the installer is never replaced (pick a new name or move it away)"
OUTDIR="$(cd "$(dirname "$OUT")" 2> /dev/null && pwd)" || refuse "the folder for $OUT does not exist"
OUT="$OUTDIR/$(basename "$OUT")"
for tool in makensis x86_64-w64-mingw32-gcc x86_64-w64-mingw32-windres python3; do
  command -v "$tool" > /dev/null || refuse "$tool is not installed (apt-get install nsis gcc-mingw-w64-x86-64 msitools)"
done
for f in launcher.c launcher.rc installer.nsi make_icon.py; do
  [ -f "$HERE/installer/$f" ] || refuse "tools/installer/$f is missing"
done
VERSION=$(python3 -I -X utf8 "$SETUP" --version 2> /dev/null | sed -n 's/^UE AgentKit \([0-9.]*\)$/\1/p')
[ -n "$VERSION" ] || refuse "$SETUP does not say its version (python3 $SETUP --version)"
MAJOR="${VERSION%%.*}"; MINOR="${VERSION#*.}"

STAGE=$(mktemp -d "$OUTDIR/.uak-installer.XXXXXX") || refuse "cannot make a folder in $OUTDIR"
DONE=0
cleanup() { rm -rf "$STAGE"; [ $DONE = 1 ] || rm -f "$OUT"; }
trap cleanup EXIT
PAY="$STAGE/payload"
mkdir -p "$PAY/app" "$STAGE/build"

echo "== the Python for Windows"
if [ -n "${UAK_INSTALLER_RUNTIME:-}" ]; then
  [ -f "$UAK_INSTALLER_RUNTIME/pythonw.exe" ] || refuse "UAK_INSTALLER_RUNTIME=$UAK_INSTALLER_RUNTIME has no pythonw.exe"
  cp -a "$UAK_INSTALLER_RUNTIME" "$PAY/runtime" || exit 1
  echo "   (the given runtime: $UAK_INSTALLER_RUNTIME)"
else
  command -v msiextract > /dev/null || refuse "msiextract is not installed (apt-get install msitools)"
  CACHE="${UAK_PYTHON_CACHE:-$HOME/.cache/ue-agentkit/python-$PYVER}"
  mkdir -p "$CACHE" || refuse "cannot make $CACHE"
  for part in core exe lib tcltk; do
    msi="$CACHE/$part.msi"
    if [ ! -f "$msi" ]; then
      command -v curl > /dev/null || refuse "curl is not installed and $msi is not there"
      echo "   downloading $part.msi (python.org, Python $PYVER)"
      curl -fsSL -o "$msi.part" "https://www.python.org/ftp/python/$PYVER/amd64/$part.msi" ||
        { rm -f "$msi.part"; refuse "could not download $part.msi from www.python.org"; }
      mv "$msi.part" "$msi"
    fi
    want_var="PYSHA_$part"; want="${!want_var}"
    got=$(sha256sum "$msi" | cut -d' ' -f1)
    if [ "$got" != "$want" ]; then
      rm -f "$msi"
      refuse "$part.msi is not the file this script was made for (sha256 $got, expected $want): it was removed; run again to download it anew"
    fi
    mkdir -p "$STAGE/msi/$part"
    (cd "$STAGE/msi/$part" && msiextract "$msi" > /dev/null) || refuse "msiextract could not unpack $part.msi"
    mkdir -p "$PAY/runtime"
    cp -a "$STAGE/msi/$part/." "$PAY/runtime/" || exit 1
  done
  rm -rf "$PAY/runtime/libs" "$PAY/runtime/Lib/idlelib" "$PAY/runtime/Lib/turtledemo" "$PAY/runtime/Lib/ensurepip" \
         "$PAY/runtime/Lib/test" "$PAY/runtime/tcl/nmake"
  find "$PAY/runtime" \( -name __pycache__ -o -name '*.lib' \) -prune -exec rm -rf {} + 2> /dev/null
  for need in pythonw.exe python.exe python313.dll DLLs/_tkinter.pyd DLLs/tcl86t.dll DLLs/tk86t.dll Lib/os.py \
              Lib/tkinter/__init__.py tcl/tcl8.6/init.tcl tcl/tk8.6/tk.tcl; do
    [ -f "$PAY/runtime/$need" ] || refuse "the Python parts lack runtime/$need"
  done
  echo "   Python $PYVER with Tk: $(du -sh "$PAY/runtime" | cut -f1)"
fi

echo "== the kit"
cp "$SETUP" "$PAY/app/ue_agentkit_setup.cmd" || exit 1
python3 -I -X utf8 "$SETUP" --extract "$STAGE/kit" > /dev/null || refuse "$SETUP could not unpack its files (--extract)"
[ -f "$STAGE/kit/content/runtime/overlay.py" ] || refuse "the kit has no content/runtime/overlay.py"

echo "== the icon and UE AgentKit.exe"
python3 -I "$HERE/installer/make_icon.py" "$STAGE/kit/content/runtime/overlay.py" "$PAY/app.ico" || refuse "the icon could not be made"
cp "$HERE/installer/launcher.c" "$HERE/installer/launcher.rc" "$STAGE/build/" && cp "$PAY/app.ico" "$STAGE/build/"
MINOR_NUM=$((10#$MINOR))
printf '#define UAK_VER_COMMA %s,%s,0,0\n#define UAK_VER_TEXT "%s"\n' "$MAJOR" "$MINOR_NUM" "$VERSION" > "$STAGE/build/version.h"
(cd "$STAGE/build" && x86_64-w64-mingw32-windres launcher.rc -O coff -o launcher_res.o &&
  x86_64-w64-mingw32-gcc -municode -mwindows -O2 -s -Wall -o "UE AgentKit.exe" launcher.c launcher_res.o -luser32 -lkernel32) ||
  refuse "UE AgentKit.exe could not be built"
cp "$STAGE/build/UE AgentKit.exe" "$PAY/" || exit 1

echo "== the installer"
makensis -V2 -DVERSION="$VERSION" -DVI_VERSION="${MAJOR}.${MINOR_NUM}.0.0" -DSTAGE="$PAY" -DOUTFILE="$OUT" "$HERE/installer/installer.nsi" ||
  refuse "makensis failed"
[ -s "$OUT" ] || refuse "makensis wrote no installer"
DONE=1
echo "== UE AgentKit $VERSION installer: $OUT ($(du -h "$OUT" | cut -f1))"
