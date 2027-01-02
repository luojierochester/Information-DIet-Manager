@echo off
setlocal
pushd "%~dp0"
if errorlevel 1 goto pushd_failed
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="

set "IDM_CONSOLE=0"
set "IDM_BOOTSTRAP_ONLY=0"
:parse_args
if "%~1"=="" goto args_done
if /i "%~1"=="--headless-check" set "IDM_CONSOLE=1"
if /i "%~1"=="--autostart" set "IDM_CONSOLE=1"
for /f "tokens=1 delims==" %%A in ("%~1") do if /i "%%A"=="--autostart" set "IDM_CONSOLE=1"
if /i "%~1"=="--help" set "IDM_CONSOLE=1"
if /i "%~1"=="-h" set "IDM_CONSOLE=1"
if /i "%~1"=="-CheckOnly" set "IDM_BOOTSTRAP_ONLY=1"
if /i "%~1"=="-NoLaunch" set "IDM_BOOTSTRAP_ONLY=1"
if /i "%~1"=="-CreateShortcut" set "IDM_BOOTSTRAP_ONLY=1"
shift
goto parse_args
:args_done

if "%IDM_BOOTSTRAP_ONLY%"=="1" goto delegate_desktop

REM 1. Standalone Portable Bundle fast-path (works without PowerShell or SystemRoot)
if "%IDM_CONSOLE%"=="1" if exist "runtime\python\python.exe" goto run_portable_console
if exist "runtime\python\pythonw.exe" goto run_portable_gui
if exist "runtime\python\python.exe" goto run_portable_console

:delegate_desktop
if not exist "Start-IDM-Desktop.bat" goto missing_desktop_bat
call "Start-IDM-Desktop.bat" --demo %*
set "IDM_RC=%ERRORLEVEL%"
popd
exit /b %IDM_RC%

:run_portable_gui
start "" "runtime\python\pythonw.exe" -s "scripts\run_desktop.py" --demo %*
set "IDM_RC=%ERRORLEVEL%"
popd
exit /b %IDM_RC%

:run_portable_console
"runtime\python\python.exe" -s "scripts\run_desktop.py" --demo %*
set "IDM_RC=%ERRORLEVEL%"
popd
exit /b %IDM_RC%

:missing_desktop_bat
echo [IDM] Start-IDM-Desktop.bat was not found in "%~dp0". >&2
popd
exit /b 1

:pushd_failed
echo [IDM] Failed to change directory to "%~dp0". >&2
exit /b 1
