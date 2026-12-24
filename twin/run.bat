@echo off
REM Pushkaralu Digital Twin - one-click start on Windows.
REM Everything is installed into a private virtual environment (backend\.venv); nothing is installed system-wide
REM and no admin rights are needed. Requires Python 3.11 - 3.13. Node.js is NOT needed: the web portal ships prebuilt
REM in frontend\dist (Node is only used if that folder is missing).
setlocal
cd /d "%~dp0"

REM ---- find Python: PDT_PYTHON, a Python313 folder next to (or inside) this folder, the "py" launcher, then "python"
set "PY="
if defined PDT_PYTHON if exist "%PDT_PYTHON%" set "PY="%PDT_PYTHON%""
if not defined PY if exist "%~dp0..\Python313\python.exe" set "PY="%~dp0..\Python313\python.exe""
if not defined PY if exist "%~dp0Python313\python.exe" set "PY="%~dp0Python313\python.exe""
if defined PY goto :havepy
where py >nul 2>&1 && (py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1 && set "PY=py -3")
if not defined PY (
  where python >nul 2>&1 && (python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1 && set "PY=python")
)
if not defined PY (
  echo Python 3.11 or newer was not found.
  echo Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"; "Install for me only" needs no admin^)
  echo or from the Microsoft Store / your company software portal, then run this file again.
  goto :err
)

:havepy
echo == Using Python: %PY%

REM ---- private virtual environment
if not exist backend\.venv\Scripts\python.exe (
  echo == Creating virtual environment backend\.venv  ^(first run only^)
  %PY% -m venv backend\.venv || goto :err
  backend\.venv\Scripts\python -m pip install --upgrade pip || goto :err
)
echo == Checking Python packages in the virtual environment ^(first run downloads ~150 MB^)
backend\.venv\Scripts\python -m pip install -q -r backend\requirements.txt || goto :piperr

REM ---- web portal (prebuilt; only rebuilt when missing and Node.js is present)
if not exist frontend\dist\index.html (
  where npm >nul 2>&1 || (echo frontend\dist is missing and Node.js is not installed - download the full ZIP again. & goto :err)
  echo == Building web portal
  pushd frontend
  call npm install --no-audit --no-fund || (popd & goto :err)
  call npm run build || (popd & goto :err)
  popd
)

REM ---- a twin from an older download still running would keep port 8000 and the browser would show the OLD map
set "PORT=8000"
:portcheck
netstat -ano | findstr /R /C:":%PORT% .*LISTENING" >nul
if errorlevel 1 goto :portfree
echo.
echo  !! Port %PORT% is already in use - most likely an OLDER Pushkaralu Twin window is still running.
echo     Close that black window ^(or press Ctrl+C in it^) so you do not look at the old version.
set /a PORT+=1
if %PORT% LSS 8010 goto :portcheck
:portfree

echo.
echo == Pushkaralu Digital Twin is starting on http://localhost:%PORT%  ^(keep this window open; Ctrl+C to stop^)
echo    Login: operator / pushkaralu123  ^(other users in README^). The top bar shows REAL MAP BASE for the OSM-based twin.
echo    First start builds the twin on the real map ^(about 1 minute^) - wait for "Application startup complete".
REM ---- data: the department folder D:\pushkaralu is read as it is (videos, camera lists, SHP / KMZ / KML, Excel);
REM      set PDT_INBOX to use another folder. Without D:\pushkaralu the portal's own pushkaralu_data folder is used.
if not defined PDT_INBOX if exist "D:\pushkaralu\" set "PDT_INBOX=D:\pushkaralu"
if not defined PDT_INBOX set "PDT_INBOX=%~dp0pushkaralu_data"
echo    Data folder: %PDT_INBOX%  ^(read on start and watched - new files load by themselves; see Data ^> Data Folders^)
start "" http://localhost:%PORT%
cd backend
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%
goto :eof

:piperr
echo.
echo Package download failed. On a company network you usually need the proxy, e.g. in this window:
echo    set HTTPS_PROXY=http://your-proxy:8080
echo    set HTTP_PROXY=http://your-proxy:8080
echo and run run.bat again. If SSL errors appear, ask IT for the pip index / certificate settings.
:err
echo.
echo Setup failed - see the message above.
pause
exit /b 1
