@echo off
rem Launcher of the project common.
rem   run.bat test [pytest args]   install the dev requirements and run the tests
rem   run.bat cert [args]          make a new server key pair (DESIGN.md, section 12.1)
setlocal EnableExtensions
cd /d "%~dp0"
call :findpython || exit /b 1
if not exist .venv\Scripts\python.exe (
    %PY% -m venv .venv || exit /b 1
)
fc /b requirements.txt .venv\requirements.txt >nul 2>&1 && fc /b pyproject.toml .venv\pyproject.toml >nul 2>&1
if errorlevel 1 (
    .venv\Scripts\python.exe -m pip install --quiet --upgrade pip
    .venv\Scripts\python.exe -m pip install --quiet -r requirements.txt || exit /b 1
    copy /y requirements.txt .venv\requirements.txt >nul
    copy /y pyproject.toml .venv\pyproject.toml >nul
)
if /i "%~1"=="test" (
    .venv\Scripts\python.exe -m pip install --quiet -r requirements-dev.txt || exit /b 1
    .venv\Scripts\python.exe -m pytest tests %2 %3 %4 %5 %6 %7 %8 %9
    exit /b %errorlevel%
)
if /i "%~1"=="cert" (
    .venv\Scripts\python.exe -m voice_code_common.certtool %2 %3 %4 %5 %6 %7 %8 %9
    exit /b %errorlevel%
)
echo usage: run.bat test ^| cert [--vault-home DIR] [--entry NAME] [--days N] 1>&2
exit /b 2

:findpython
rem Use Python 3.12 or later: the py launcher if it exists, else python on the PATH.
set "PY="
for %%c in ("py -3.12" "py -3" "python") do if not defined PY call :trypython %%~c
if defined PY exit /b 0
echo error: Python 3.12 or later was not found. Install it: winget install -e --id Python.Python.3.12 1>&2
exit /b 1

:trypython
%* -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1 && set "PY=%*"
exit /b 0
