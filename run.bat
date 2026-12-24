@echo off
REM ======================================================================
REM  Pushkaralu Crowd Digital Twin - one-click start on Windows (company PC friendly)
REM
REM  * Everything goes into a private virtual environment (.venv in this folder).
REM    Nothing is installed system-wide, no admin rights are needed.
REM  * Node.js is NOT needed: the web application ships prebuilt in frontend\dist.
REM  * Needs Python 3.11, 3.12 or 3.13 ("Install for me only" needs no admin).
REM  * First run downloads the Python packages (~500 MB) and the person-detection
REM    model (36 MB); later runs start in seconds and work offline.
REM  * Offline PC: put the wheel files in a folder "wheels" next to this file
REM    (see README, "Offline install") and run this file - pip then uses only that folder.
REM ======================================================================
setlocal EnableExtensions
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

REM ---- find Python: PK_PYTHON, a Python313 / Python312 / Python311 folder next to or inside this folder, "py", then "python"
set "PY="
if defined PK_PYTHON if exist "%PK_PYTHON%" set "PY="%PK_PYTHON%""
for %%V in (313 312 311) do (
  if not defined PY if exist "%~dp0..\Python%%V\python.exe" set "PY="%~dp0..\Python%%V\python.exe""
  if not defined PY if exist "%~dp0Python%%V\python.exe" set "PY="%~dp0Python%%V\python.exe""
)
if defined PY goto :checkpy
for %%V in (3.13 3.12 3.11) do (
  if not defined PY (py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V")
)
if not defined PY (
  where python >nul 2>&1 && set "PY=python"
)
if not defined PY goto :nopy

:checkpy
%PY% -c "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] <= (3, 13) else 1)" >nul 2>&1 || goto :nopy
echo == Using Python: %PY%
for /f "delims=" %%v in ('%PY% -c "import sys; print(sys.version.split()[0])"') do echo    version %%v

REM ---- private virtual environment (no Activate.ps1 needed: we call .venv\Scripts\python directly)
if not exist ".venv\Scripts\python.exe" (
  echo == Creating the virtual environment .venv  ^(first run only^)
  %PY% -m venv .venv || goto :err
)
set "VPY=.venv\Scripts\python.exe"

REM ---- packages: only when requirements changed since the last successful install
fc /b backend\requirements.txt .venv\pk_requirements.txt >nul 2>&1
if not errorlevel 1 goto :pkgok
echo == Installing Python packages into .venv  ^(first run: a few minutes^)
if exist "wheels\*.whl" (
  echo    using the local folder "wheels" ^(offline install^)
  "%VPY%" -m pip install --no-index --find-links wheels -r backend\requirements.txt || goto :piperr
) else (
  "%VPY%" -m pip install --upgrade pip >nul 2>&1
  "%VPY%" -m pip install -r backend\requirements.txt || goto :piperr
)
copy /y backend\requirements.txt .venv\pk_requirements.txt >nul
:pkgok

REM ---- person-detection model for uploaded videos (optional; fetched again on the first upload if this fails)
if not exist "var\models\yolox_s.onnx" (
  if exist "models\yolox_s.onnx" (
    if not exist "var\models" mkdir "var\models"
    copy /y "models\yolox_s.onnx" "var\models\yolox_s.onnx" >nul
  ) else (
    echo == Downloading the person-detection model ^(36 MB, YOLOX-S, Apache-2.0^)
    pushd backend
    "..\%VPY%" -c "from app.ops.video_va import ensure_model; print('   ', ensure_model())" || echo    ^(model download failed - video upload will retry; or put yolox_s.onnx in a folder "models" here^)
    popd
  )
)

REM ---- web application (prebuilt; only rebuilt when missing and Node.js is present)
if not exist "frontend\dist\index.html" (
  where npm >nul 2>&1 || (echo frontend\dist is missing and Node.js is not installed - download the full ZIP again. & goto :err)
  echo == Building the web application
  pushd frontend
  call npm install --no-audit --no-fund || (popd & goto :err)
  call npm run build || (popd & goto :err)
  popd
)
if not exist ".env" if exist ".env.example" copy ".env.example" ".env" >nul

REM ---- an older copy still running would keep the port and show the OLD version
set "PORT=8000"
:portcheck
netstat -ano | findstr /R /C:":%PORT% .*LISTENING" >nul
if errorlevel 1 goto :portfree
echo.
echo  !! Port %PORT% is already in use - most likely an OLDER Pushkaralu window is still running.
echo     Close that black window ^(or press Ctrl+C in it^) so you do not look at the old version.
set /a PORT+=1
if %PORT% LSS 8010 goto :portcheck
:portfree

echo.
echo == Pushkaralu Digital Twin is starting on http://localhost:%PORT%   ^(API docs: /docs^)
echo    Keep this window open; Ctrl+C or closing it stops the twin.
echo    The data folder data\sites is scanned at start-up - wait for "Application startup complete".
REM ---- department data folder: D:\pushkaralu on the project VM, else this folder's pushkaralu_data
if not defined PK_DATA_FOLDER if exist "D:\pushkaralu\" set "PK_DATA_FOLDER=D:\pushkaralu"
if not defined PK_DATA_FOLDER set "PK_DATA_FOLDER=%~dp0pushkaralu_data"
echo    Department data folder: %PK_DATA_FOLDER%
REM ---- PK_HOST=0.0.0.0 lets other machines (e.g. the Pro model webhook) reach this server
if not defined PK_HOST set "PK_HOST=127.0.0.1"
start "" /b cmd /c "timeout /t 8 /nobreak >nul & start http://localhost:%PORT%"
cd backend
"..\%VPY%" -m uvicorn app.main:app --host %PK_HOST% --port %PORT%
goto :eof

:nopy
echo.
echo Python 3.11, 3.12 or 3.13 was not found.
echo  * Install it from https://www.python.org/downloads/  - choose "Install for me only" ^(no admin^)
echo    and tick "Add python.exe to PATH"; or use your company software portal / Microsoft Store;
echo  * or copy a Python installation folder as Python313 next to this file ^(e.g. from a colleague^);
echo  * or set PK_PYTHON=C:\path\to\python.exe in this window and run run.bat again.
echo Python 3.14 is not supported yet ^(the pedestrian simulator has no 3.14 package^).
goto :err

:piperr
echo.
echo Package download failed. On a company network you usually need the proxy, in this window:
echo    set HTTPS_PROXY=http://your-proxy:8080
echo    set HTTP_PROXY=http://your-proxy:8080
echo and run run.bat again. SSL / certificate errors: ask IT for the pip index or certificate, e.g.
echo    .venv\Scripts\python -m pip config set global.cert C:\path\to\company-ca.pem
echo No internet at all: use the offline "wheels" folder ^(README, "Offline install"^).
:err
echo.
echo Setup failed - see the message above.
pause
exit /b 1
