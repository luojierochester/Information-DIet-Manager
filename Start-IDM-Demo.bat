@echo off
setlocal
pushd "%~dp0"
if errorlevel 1 goto pushd_failed
if not defined SystemRoot goto missing_systemroot
set "IDM_PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%IDM_PS%" goto ps_missing
call "Start-IDM-Desktop.bat" --demo %*
set "IDM_RC=%ERRORLEVEL%"
popd
exit /b %IDM_RC%

:missing_systemroot
echo [IDM] SystemRoot environment variable is not set. >&2
popd
exit /b 1

:ps_missing
echo [IDM] Windows PowerShell was not found at "%IDM_PS%". >&2
popd
exit /b 1

:pushd_failed
echo [IDM] Failed to change directory to "%~dp0". >&2
exit /b 1
