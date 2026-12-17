; UE AgentKit installer (9.0). Built by tools/build_installer.sh with makensis (NSIS 3), on Linux or Windows:
;   makensis -DVERSION=9.0 -DSTAGE=<folder with "UE AgentKit.exe", app\, runtime\, app.ico> -DOUTFILE=<installer.exe>
; Installs for this Windows user only (no administrator question): %LOCALAPPDATA%\Programs\UE AgentKit, a Start menu
; and a desktop shortcut, and an entry in Settings > Apps (Installed apps) to remove it. Unsigned: Windows SmartScreen
; may say "Windows protected your PC" (More info, Run anyway), as for any program without a paid certificate.
Unicode true
SetCompressor /SOLID lzma
RequestExecutionLevel user
!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "LogicLib.nsh"

!ifndef VERSION
  !error "VERSION is not set (makensis -DVERSION=9.0 ...)"
!endif
!ifndef STAGE
  !error "STAGE is not set (makensis -DSTAGE=<folder> ...)"
!endif
!ifndef OUTFILE
  !define OUTFILE "UE_AgentKit_Setup_${VERSION}.exe"
!endif

!define APP "UE AgentKit"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\UEAgentKit"
!define APPHOME "$LOCALAPPDATA\UE AgentKit"

Name "${APP} ${VERSION}"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\${APP}"
InstallDirRegKey HKCU "${UNINST_KEY}" "InstallLocation"
BrandingText "${APP} ${VERSION}"
!ifndef VI_VERSION
  !define VI_VERSION "${VERSION}.0.0"
!endif
VIProductVersion "${VI_VERSION}"
VIAddVersionKey "ProductName" "${APP}"
VIAddVersionKey "FileDescription" "${APP} ${VERSION} installer"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "UE AgentKit"

!define MUI_ICON "${STAGE}\app.ico"
!define MUI_UNICON "${STAGE}\app.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "Install ${APP} ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "${APP} finds your Unreal projects, sets up AgentKit in them, and shows what the AI agents are doing, one tab per project.$\r$\n$\r$\nIt installs for you only (no administrator rights needed) and brings its own Python, so nothing else has to be installed.$\r$\n$\r$\nClick Next to continue."
!define MUI_FINISHPAGE_RUN "$INSTDIR\${APP}.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Start ${APP} now"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

; a running app holds its files: it is asked to close (a request file it reads within a second) and given time to
!macro CloseApp
  CreateDirectory "${APPHOME}\requests"
  FileOpen $0 "${APPHOME}\requests\0-installer-quit.json" w
  FileWrite $0 '{"quit": true}'
  FileClose $0
  Sleep 2500
  ; 9.4: no app ran: the request must not wait for the next app (it closed the app a moment after its next start)
  Delete "${APPHOME}\requests\0-installer-quit.json"
!macroend

Section "Install"
  ; Refuse to wipe unrelated user folders named "runtime" or "app" if $INSTDIR is not already a UE AgentKit install.
  ${IfNot} ${FileExists} "$INSTDIR\${APP}.exe"
    ${AndIfNot} ${FileExists} "$INSTDIR\Uninstall ${APP}.exe"
    ${If} ${FileExists} "$INSTDIR\runtime\*.*"
    ${OrIf} ${FileExists} "$INSTDIR\app\*.*"
      MessageBox MB_OK|MB_ICONSTOP "The chosen folder ($INSTDIR) already has a 'runtime' or 'app' folder that does not belong to ${APP}.$\r$\n$\r$\nChoose an empty folder or the default ${APP} folder so your files are not deleted."
      Abort
    ${EndIf}
  ${EndIf}
  !insertmacro CloseApp
  SetOutPath "$INSTDIR"
  ; an older version's Python and kit go first: a file it had and this one has not must not stay behind
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\app"
  File "${STAGE}\${APP}.exe"
  File "${STAGE}\app.ico"
  File /r "${STAGE}\runtime"
  File /r "${STAGE}\app"
  WriteUninstaller "$INSTDIR\Uninstall ${APP}.exe"
  CreateShortcut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\${APP}.exe" "" "$INSTDIR\${APP}.exe" 0
  CreateShortcut "$DESKTOP\${APP}.lnk" "$INSTDIR\${APP}.exe" "" "$INSTDIR\${APP}.exe" 0
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "UE AgentKit"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\${APP}.exe,0"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall ${APP}.exe"'
  WriteRegStr HKCU "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall ${APP}.exe" /S'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINST_KEY}" "EstimatedSize" "$0"
  ; 9.6: installed without its pages (/S: the app's "Update now"): the app starts again by itself
  IfSilent 0 +2
    Exec '"$INSTDIR\${APP}.exe"'
SectionEnd

Section "Uninstall"
  !insertmacro CloseApp
  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "$DESKTOP\${APP}.lnk"
  ; Only remove runtime/ and app/ when $INSTDIR looks like our own install folder.
  ${If} ${FileExists} "$INSTDIR\${APP}.exe"
  ${OrIf} ${FileExists} "$INSTDIR\Uninstall ${APP}.exe"
    RMDir /r "$INSTDIR\runtime"
    RMDir /r "$INSTDIR\app"
  ${EndIf}
  Delete "$INSTDIR\${APP}.exe"
  Delete "$INSTDIR\app.ico"
  Delete "$INSTDIR\Uninstall ${APP}.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINST_KEY}"
  ; the projects' `uak` asks the app for their overlay while app.json names it: without the app, each project's own
  ; window again. The settings (the folders you added) stay, for a later install; the overlay code the app wrote too.
  Delete "${APPHOME}\app.json"
  RMDir /r "${APPHOME}\runtime"
SectionEnd
