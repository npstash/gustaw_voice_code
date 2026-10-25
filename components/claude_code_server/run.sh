#!/usr/bin/env bash
# Launcher of the Claude server (SRS.md, section 3; DESIGN.md, section 7.6).
#   run.sh                      run the server in a loop
#   run.sh test [pytest args]   install the dev requirements and run the tests
# The loop: get the latest commit of the current branch, update the venv, start the server, then read the exit code:
# 0 stops the launcher, 3 restarts at once, another code restarts after 10 seconds.
set -uo pipefail
dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$dir"
log="$dir/.local_assets/logs/launcher.log"
mkdir -p "$(dirname "$log")"

# Write each step to the console and to the launcher log (SRS.md, REQ-075).
note() { printf '%s launcher %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$log"; }

# The server and the bot share the clone. When both restart together, one git pull can fail.
# Try again after a wait that differs between the two launchers.
pull() {
    local i
    for i in 1 2 3; do
        git pull --ff-only 2>&1 && return 0
        [ "$i" -lt 3 ] && sleep 3
    done
    return 1
}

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

if [[ "${1:-}" == "test" ]]; then
    shift
    set -e
    venv
    .venv/bin/python -m pip install --quiet -r requirements-dev.txt
    exec .venv/bin/python -m pytest tests "$@"
fi

while true; do
    if ! out=$(pull && git -C "$(git rev-parse --show-toplevel)" submodule update --init 2>&1); then
        note "git pull failed; the current code starts: $out"
    fi
    note "the code is at commit $(git rev-parse --short HEAD)"
    if ! venv >>"$log" 2>&1; then
        note "the venv update failed; retry in 10 seconds"
        sleep 10
        continue
    fi
    .venv/bin/python -m claude_code_server
    code=$?
    note "the server ended with exit code $code"
    case $code in
        0) exit 0 ;;
        3) ;;
        *) sleep 10 ;;
    esac
done
