@echo off
rem Launcher of the voice client (DESIGN.md, sections 6.1, 7.6 and 9.4).
rem   run.bat                      run the bot in a loop
rem   run.bat cli                  the command-line mode: commands from standard input
rem   run.bat test [pytest args]   install the dev requirements and run the tests
rem   run.bat native               build whisper.cpp and llama.cpp from source, without AVX (CPU N4100)
rem The loop: get the latest commit of the current branch, update the venv, start the bot, then read the exit code:
rem 0 stops the launcher, 3 restarts at once, another code restarts after 10 seconds.
setlocal EnableExtensions
rem The loop runs from a copy of this file, so that git pull can change run.bat safely.
set "HERE=%~dp0"
if /i "%~1"=="__loop" set "HERE=%~2"
cd /d "%HERE%"
set "LOG=%HERE%.local_assets\logs\launcher.log"
if not exist "%HERE%.local_assets\logs" mkdir "%HERE%.local_assets\logs"

if not "%~1"=="" if /i not "%~1"=="__loop" if /i not "%~1"=="test" if /i not "%~1"=="cli" if /i not "%~1"=="native" (
    echo usage: run.bat [cli ^| native ^| test [pytest args]] 1>&2
    exit /b 2
)
call :findpython || exit /b 1

if /i "%~1"=="test" (
    call :venv || exit /b 1
    .venv\Scripts\python.exe -m pip install --quiet -r requirements-dev.txt || exit /b 1
    .venv\Scripts\python.exe -m pytest tests %2 %3 %4 %5 %6 %7 %8 %9
    exit /b %errorlevel%
)
if /i "%~1"=="native" (
    call :venv_audio || exit /b 1
    call :native
    exit /b %errorlevel%
)
if /i "%~1"=="cli" (
    call :venv || exit /b 1
    .venv\Scripts\python.exe -m discord_voice_code cli
    exit /b %errorlevel%
)

if /i not "%~1"=="__loop" (
    if not exist .local_assets\launcher mkdir .local_assets\launcher
    copy /y "%~f0" .local_assets\launcher\run.bat >nul
    call .local_assets\launcher\run.bat __loop "%HERE%" & exit /b
)
call :note the launcher log is %LOG%; the bot log is %HERE%.local_assets\logs\voice_client.log
:loop
call :pull
if errorlevel 1 (
    call :note git pull failed; the current code starts
) else (
    for /f "delims=" %%r in ('git rev-parse --show-toplevel') do git -C "%%r" submodule update --init >>"%LOG%" 2>&1
)
for /f %%c in ('git rev-parse --short HEAD') do call :note the code is at commit %%c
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

:pull
rem The server and the bot share the clone. When both restart together, one git pull can fail.
rem Try again after a wait that differs between the two launchers.
set "TRIES=0"
:pull_again
set /a TRIES+=1
git pull --ff-only >>"%LOG%" 2>&1
if not errorlevel 1 exit /b 0
if %TRIES% geq 3 exit /b 1
call :note git pull failed; try again in 7 seconds
ping -n 8 127.0.0.1 >nul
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

:venv_audio
call :venv || exit /b 1
fc /b requirements-audio.txt .venv\requirements-audio.txt >nul 2>&1
if errorlevel 1 (
    .venv\Scripts\python.exe -m pip install --quiet -r requirements-audio.txt || exit /b 1
    copy /y requirements-audio.txt .venv\requirements-audio.txt >nul
)
.venv\Scripts\python.exe src\discord_voice_code\install_pycord.py || exit /b 1
call :celeron
exit /b 0

:native
rem The prebuilt wheels use AVX. The N4100 has no AVX, so they stop with an illegal instruction.
rem Build both libraries for SSE 4.2 only. This needs the Microsoft C++ Build Tools (INSTRUCTIONS.md, section 2.4).
rem The versions are the pins of requirements-audio.txt. The wheels go to .local_assets\wheels.
rem To keep them for other installations, copy them to ..\..\deployment\celeron and commit them.
set "GGML_NATIVE=OFF"
set "GGML_AVX=OFF"
set "GGML_AVX2=OFF"
set "GGML_AVX512=OFF"
set "GGML_FMA=OFF"
set "GGML_F16C=OFF"
set "CMAKE_ARGS=-DGGML_NATIVE=OFF -DGGML_AVX=OFF -DGGML_AVX2=OFF -DGGML_AVX512=OFF -DGGML_FMA=OFF -DGGML_F16C=OFF"
if not exist .local_assets\wheels mkdir .local_assets\wheels
for /f "tokens=1,2 delims==" %%a in ('findstr /b /i "pywhispercpp== llama-cpp-python==" requirements-audio.txt') do (
    echo Build of %%a %%b from source; this takes a long time on the N4100
    .venv\Scripts\python.exe -m pip wheel --no-deps --no-cache-dir --no-binary %%a -w .local_assets\wheels "%%a==%%b" || exit /b 1
    .venv\Scripts\python.exe -m pip install --force-reinstall --no-deps --no-index --find-links .local_assets\wheels "%%a==%%b" || exit /b 1
)
echo Native builds are complete. The wheels are in %HERE%.local_assets\wheels
exit /b 0

:celeron
rem Install the wheels for the Celeron N4100 (no AVX) from ..\..\deployment\celeron, if the repository has them.
rem Do it again only when the list of wheels changes. A wheel for another Python version or pin is not used.
if not exist ..\..\deployment\celeron\*.whl exit /b 0
dir /b ..\..\deployment\celeron\*.whl > .venv\celeron-now.txt
fc /b .venv\celeron-now.txt .venv\celeron.txt >nul 2>&1
if not errorlevel 1 exit /b 0
for /f "tokens=1,2 delims==" %%a in ('findstr /b /i "pywhispercpp== llama-cpp-python==" requirements-audio.txt') do (
    .venv\Scripts\python.exe -m pip install --quiet --force-reinstall --no-deps --no-index --find-links ..\..\deployment\celeron "%%a==%%b"
    if errorlevel 1 echo No Celeron wheel of %%a %%b for this Python; the PyPI wheel stays
)
copy /y .venv\celeron-now.txt .venv\celeron.txt >nul
exit /b 0
