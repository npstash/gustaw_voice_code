#!/usr/bin/env bash
# Launcher of the voice client (DESIGN.md, sections 12.6, 12.7 and 19.1).
#   run.sh                      run the bot in a loop
#   run.sh cli                  the command-line mode: commands from standard input
#   run.sh test [pytest args]   install the dev requirements and run the tests
# The loop: get the latest main, update the venv, start the bot, then read the exit code:
# 0 stops the launcher, 3 restarts at once, another code restarts after 10 seconds.
set -uo pipefail
dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$dir"
log="$dir/.local_assets/logs/launcher.log"
mkdir -p "$(dirname "$log")"

note() { printf '%s launcher %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$log"; }

venv() {
    local py=python3.12
    command -v "$py" >/dev/null 2>&1 || py=python3
    [[ -x .venv/bin/python ]] || "$py" -m venv .venv || return 1
    if ! cmp -s requirements.txt .venv/requirements.txt 2>/dev/null \
        || ! cmp -s ../common/pyproject.toml .venv/common-pyproject.toml 2>/dev/null; then
        .venv/bin/python -m pip install --quiet --upgrade pip || return 1
        .venv/bin/python -m pip install --quiet -r requirements.txt || return 1
        cp requirements.txt .venv/requirements.txt
        cp ../common/pyproject.toml .venv/common-pyproject.toml
    fi
}

venv_audio() {
    venv || return 1
    if ! cmp -s requirements-audio.txt .venv/requirements-audio.txt 2>/dev/null; then
        .venv/bin/python -m pip install --quiet -r requirements-audio.txt || return 1
        cp requirements-audio.txt .venv/requirements-audio.txt
    fi
    .venv/bin/python src/discord_voice_code/install_pycord.py || return 1
}

case "${1:-}" in
    test)
        shift
        set -e
        venv
        .venv/bin/python -m pip install --quiet -r requirements-dev.txt
        exec .venv/bin/python -m pytest tests "$@"
        ;;
    cli)
        venv || exit 1
        exec .venv/bin/python -m discord_voice_code cli
        ;;
esac

while true; do
    if ! out=$(git pull --ff-only 2>&1 && git -C "$(git rev-parse --show-toplevel)" submodule update --init 2>&1); then
        note "git pull failed; the current code starts: $out"
    fi
    if ! venv_audio >>"$log" 2>&1; then
        note "the venv update failed; retry in 10 seconds"
        sleep 10
        continue
    fi
    .venv/bin/python -m discord_voice_code
    code=$?
    note "the bot ended with exit code $code"
    case $code in
        0) exit 0 ;;
        3) ;;
        *) sleep 10 ;;
    esac
done
