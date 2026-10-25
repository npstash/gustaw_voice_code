@echo off
rem Launcher of the Claude server (SRS.md, section 3; DESIGN.md, section 7.6).
rem   run.bat                      run the server in a loop
rem   run.bat test [pytest args]   install the dev requirements and run the tests
rem The loop: get the latest commit of the current branch, update the venv, start the server, then read the exit code:
rem 0 stops the launcher, 3 restarts at once, another code restarts after 10 seconds.
setlocal EnableExtensions
rem The loop runs from a copy of this file, so that git pull can change run.bat safely.
set "HERE=%~dp0"
if /i "%~1"=="__loop" set "HERE=%~2"
cd /d "%HERE%"
set "LOG=%HERE%.local_assets\logs\launcher.log"
if not exist "%HERE%.local_assets\logs" mkdir "%HERE%.local_assets\logs"

if not "%~1"=="" if /i not "%~1"=="__loop" if /i not "%~1"=="test" (
    echo usage: run.bat [test [pytest args]] 1>&2
    exit /b 2
)
call :findpython || exit /b 1

if /i "%~1"=="test" (
    call :venv || exit /b 1
    .venv\Scripts\python.exe -m pip install --quiet -r requirements-dev.txt || exit /b 1
    .venv\Scripts\python.exe -m pytest tests %2 %3 %4 %5 %6 %7 %8 %9
    exit /b %errorlevel%
)

if /i not "%~1"=="__loop" (
    if not exist .local_assets\launcher mkdir .local_assets\launcher
    copy /y "%~f0" .local_assets\launcher\run.bat >nul
    call .local_assets\launcher\run.bat __loop "%HERE%" & exit /b
)
call :note the launcher log is %LOG%; the server log is %HERE%.local_assets\logs\server.log
:loop
call :pull
if errorlevel 1 (
    call :note git pull failed; the current code starts
) else (
    for /f "delims=" %%r in ('git rev-parse --show-toplevel') do git -C "%%r" submodule update --init >>"%LOG%" 2>&1
)
for /f %%c in ('git rev-parse --short HEAD') do call :note the code is at commit %%c
call :note update of the venv
call :venv >>"%LOG%" 2>&1
if errorlevel 1 (
    call :note the venv update failed; see the launcher log; retry in 10 seconds
    ping -n 11 127.0.0.1 >nul
    goto loop
)
call :note the server starts
.venv\Scripts\python.exe -m claude_code_server
set "CODE=%errorlevel%"
call :note the server ended with exit code %CODE%
if "%CODE%"=="0" exit /b 0
if "%CODE%"=="3" goto loop
ping -n 11 127.0.0.1 >nul
goto loop

:pull
rem The server and the bot share the clone. When both restart together, one git pull can fail.
rem Try again after a wait that differs between the two launchers.
set "TRIES=0"
:pull_again
set /a TRIES+=1
git pull --ff-only >>"%LOG%" 2>&1
if not errorlevel 1 exit /b 0
if %TRIES% geq 3 exit /b 1
call :note git pull failed; try again in 3 seconds
ping -n 4 127.0.0.1 >nul
goto pull_again

:note
echo %date% %time% launcher %*
>>"%LOG%" echo %date% %time% launcher %*
exit /b 0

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

:venv
if not exist .venv\Scripts\python.exe (
    %PY% -m venv .venv || exit /b 1
)
fc /b requirements.txt .venv\requirements.txt >nul 2>&1 && fc /b ..\common\pyproject.toml .venv\common-pyproject.toml >nul 2>&1
if not errorlevel 1 exit /b 0
.venv\Scripts\python.exe -m pip install --quiet --upgrade pip || exit /b 1
.venv\Scripts\python.exe -m pip install --quiet -r requirements.txt || exit /b 1
copy /y requirements.txt .venv\requirements.txt >nul
copy /y ..\common\pyproject.toml .venv\common-pyproject.toml >nul
exit /b 0
