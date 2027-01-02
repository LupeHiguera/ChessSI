@echo off
setlocal
if defined COORD_PYTHON goto selected
if exist "%LocalAppData%\Programs\Python\Python313\python.exe" (
  set "COORD_PYTHON=%LocalAppData%\Programs\Python\Python313\python.exe"
  goto selected
)
where py.exe >nul 2>&1
if errorlevel 1 goto ubuntu
py -3 -I -B -c "import sys; sys.exit(sys.version_info[:2] < (3,10))" >nul 2>&1
if errorlevel 1 goto ubuntu
py -3 -I -B "%~dp0coord.py" %*
exit /b %ERRORLEVEL%
:selected
"%COORD_PYTHON%" -I -B "%~dp0coord.py" %*
exit /b %ERRORLEVEL%
:ubuntu
set "WSLENV=%WSLENV%:COORD_HOME/p:COORD_AGENT:COORD_SESSION"
wsl.exe -d Ubuntu --cd "%~dp0." --exec python3 -I -B coord.py %*
exit /b %ERRORLEVEL%
