@echo off
setlocal
pushd "%~dp0"
if errorlevel 1 goto pushd_failed
if not defined SystemRoot set "SystemRoot=C:\Windows"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="

set "IDM_DIST_INDEX=frontend\dist\index.html"
if defined IDM_FRONTEND_DIST set "IDM_DIST_INDEX=%IDM_FRONTEND_DIST%\index.html"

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

if "%IDM_BOOTSTRAP_ONLY%"=="1" goto run_bootstrap

REM 1. Standalone Portable Bundle (zero system Python or Node required)
if "%IDM_CONSOLE%"=="1" if exist "runtime\python\python.exe" goto run_portable_console
if exist "runtime\python\pythonw.exe" goto run_portable_gui
if exist "runtime\python\python.exe" goto run_portable_console

REM 2. Existing healthy local .venv (console mode or instant GUI launch with compiled frontend assets)
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -s -c "import fastapi, uvicorn, pydantic, python_multipart" >nul 2>nul
    if not errorlevel 1 (
        if "%IDM_CONSOLE%"=="1" goto run_venv_console
        if exist ".venv\Scripts\pythonw.exe" if exist "%IDM_DIST_INDEX%" goto run_venv_gui
    )
)

REM 3. First-run turnkey bootstrapper (creates .venv from SHA-256 locks, builds UI if needed, self-checks & launches)
:run_bootstrap
set "IDM_PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%IDM_PS%" goto ps_missing
"%IDM_PS%" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "scripts\windows_bootstrap.ps1" %*
set "IDM_RC=%ERRORLEVEL%"
popd
exit /b %IDM_RC%

:run_portable_gui
start "" "runtime\python\pythonw.exe" -s "scripts\run_desktop.py" %*
set "IDM_RC=%ERRORLEVEL%"
popd
exit /b %IDM_RC%

:run_portable_console
"runtime\python\python.exe" -s "scripts\run_desktop.py" %*
set "IDM_RC=%ERRORLEVEL%"
popd
exit /b %IDM_RC%

:run_venv_gui
start "" ".venv\Scripts\pythonw.exe" -s "scripts\run_desktop.py" %*
set "IDM_RC=%ERRORLEVEL%"
popd
exit /b %IDM_RC%

:run_venv_console
".venv\Scripts\python.exe" -s "scripts\run_desktop.py" %*
set "IDM_RC=%ERRORLEVEL%"
popd
exit /b %IDM_RC%

:ps_missing
echo [IDM] Windows PowerShell was not found at "%IDM_PS%". >&2
popd
exit /b 1

:pushd_failed
echo [IDM] Failed to change directory to "%~dp0". >&2
exit /b 1
