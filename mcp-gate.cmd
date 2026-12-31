@echo off
setlocal
if "%~1"=="" (
  python.exe -I -S -B "%~dp0manage.py" list
  echo.
  echo Usage: mcp-gate list ^| enable NAME ^| disable NAME ^| refresh NAME
  echo Auto: mcp-gate auto-on ^| auto-off ^| sync
  pause
  exit /b
)
python.exe -I -S -B "%~dp0manage.py" %*
exit /b %errorlevel%
