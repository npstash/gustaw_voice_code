@echo off
rem Launcher of the voice client (DESIGN.md, sections 12.6, 12.7 and 19.1).
rem   run.bat                      run the bot in a loop
rem   run.bat cli                  the command-line mode: commands from standard input
rem   run.bat test [pytest args]   install the dev requirements and run the tests
rem The loop: get the latest main, update the venv, start the bot, then read the exit code:
rem 0 stops the launcher, 3 restarts at once, another code restarts after 10 seconds.
setlocal EnableExtensions
cd /d "%~dp0"
set "LOG=%~dp0.local_assets\logs\launcher.log"
if not exist "%~dp0.local_assets\logs" mkdir "%~dp0.local_assets\logs"

if not "%~1"=="" if /i not "%~1"=="test" if /i not "%~1"=="cli" (
    echo usage: run.bat [cli ^| test [pytest args]] 1>&2
    exit /b 2
)
call :findpython || exit /b 1

if /i "%~1"=="test" (
    call :venv || exit /b 1
    .venv\Scripts\python.exe -m pip install --quiet -r requirements-dev.txt || exit /b 1
    .venv\Scripts\python.exe -m pytest tests %2 %3 %4 %5 %6 %7 %8 %9
    exit /b %errorlevel%
)
if /i "%~1"=="cli" (
    call :venv || exit /b 1
    .venv\Scripts\python.exe -m discord_voice_code cli
    exit /b %errorlevel%
)

call :note the launcher log is %LOG%; the bot log is %~dp0.local_assets\logs\voice_client.log
:loop
git pull --ff-only >>"%LOG%" 2>&1
if errorlevel 1 (
    call :note git pull failed; the current code starts
) else (
    for /f "delims=" %%r in ('git rev-parse --show-toplevel') do git -C "%%r" submodule update --init >>"%LOG%" 2>&1
)
call :note update of the venv; the first time this takes several minutes
call :venv_audio >>"%LOG%" 2>&1
if errorlevel 1 (
    call :note the venv update failed; see the launcher log; retry in 10 seconds
    ping -n 11 127.0.0.1 >nul
    goto loop
)
call :note the bot starts
.venv\Scripts\python.exe -m discord_voice_code
set "CODE=%errorlevel%"
call :note the bot ended with exit code %CODE%
if "%CODE%"=="0" exit /b 0
if "%CODE%"=="3" goto loop
ping -n 11 127.0.0.1 >nul
goto loop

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

:venv_audio
call :venv || exit /b 1
fc /b requirements-audio.txt .venv\requirements-audio.txt >nul 2>&1
if errorlevel 1 (
    .venv\Scripts\python.exe -m pip install --quiet -r requirements-audio.txt || exit /b 1
    copy /y requirements-audio.txt .venv\requirements-audio.txt >nul
)
.venv\Scripts\python.exe src\discord_voice_code\install_pycord.py || exit /b 1
exit /b 0
