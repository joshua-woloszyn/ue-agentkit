@echo off
rem UE AgentKit: launcher for the shared uak CLI (cmd.exe and PowerShell).
rem Finds a working Python, then runs: "%PY%" -X utf8 "%~dp0uak.py" %*
rem No labels or goto on purpose: this file must keep working if git checks it out with LF endings.
setlocal EnableExtensions DisableDelayedExpansion
set "UAK_PY="
set "UAK_RUN="
rem 1. AgentKit\.local\python.txt (one line, written by AgentKit setup)
if exist "%~dp0..\.local\python.txt" set /p UAK_PY=<"%~dp0..\.local\python.txt"
if defined UAK_PY if not exist "%UAK_PY%" set "UAK_PY="
rem 2. UAK_PYTHON
if not defined UAK_PY if defined UAK_PYTHON set "UAK_PY=%UAK_PYTHON%"
rem 3. the py launcher
rem    (a path cmd's code page cannot spell, from a folder name with letters such as e-acute, names no file here:
rem    the launcher itself is run then)
set "UAK_FOUND="
if not defined UAK_PY for /f "delims=" %%i in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "UAK_FOUND=%%i"
if defined UAK_FOUND if exist "%UAK_FOUND%" set "UAK_PY=%UAK_FOUND%"
if defined UAK_FOUND if not exist "%UAK_FOUND%" set "UAK_RUN=py"
set "UAK_FOUND="
rem 4. a python on PATH that really runs (the Windows Store stub prints nothing and fails)
if not defined UAK_PY if not defined UAK_RUN for /f "delims=" %%i in ('python -c "import sys;print(sys.executable)" 2^>nul') do set "UAK_FOUND=%%i"
if defined UAK_FOUND if exist "%UAK_FOUND%" set "UAK_PY=%UAK_FOUND%"
if defined UAK_FOUND if not exist "%UAK_FOUND%" set "UAK_RUN=python"
set "UAK_FOUND="
rem 5. the Python bundled with an installed Unreal Engine (the last match wins)
if not defined UAK_PY if not defined UAK_RUN for /d %%d in ("%ProgramFiles%\Epic Games\UE_*") do if exist "%%~d\Engine\Binaries\ThirdParty\Python3\Win64\python.exe" set "UAK_PY=%%~d\Engine\Binaries\ThirdParty\Python3\Win64\python.exe"
if not defined UAK_PY if not defined UAK_RUN (
  1>&2 echo uak: no working Python found. Re-run AgentKit setup, or set UAK_PYTHON to a python.exe ^(3.7 or newer^).
  exit /b 9009
)
if defined UAK_PY "%UAK_PY%" -X utf8 "%~dp0uak.py" %*
if defined UAK_PY exit /b %ERRORLEVEL%
if "%UAK_RUN%"=="py" py -3 -X utf8 "%~dp0uak.py" %*
if "%UAK_RUN%"=="py" exit /b %ERRORLEVEL%
python -X utf8 "%~dp0uak.py" %*
exit /b %ERRORLEVEL%
