@echo off
setlocal
set "PY=python.exe"
if exist "%~dp0runtime-3.14.11\python.exe" set "PY=%~dp0runtime-3.14.11\python.exe"
if "%~1"=="" (
  "%PY%" -I -S -B "%~dp0manage.py" list
  echo.
  echo Usage: mcp-gate list ^| enable NAME ^| disable NAME ^| refresh NAME
  echo Auto: mcp-gate auto-on ^| auto-off ^| sync
  echo Removal: mcp-gate restore
  pause
  exit /b
)
"%PY%" -I -S -B "%~dp0manage.py" %*
exit /b %errorlevel%
