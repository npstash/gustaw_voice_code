#!/usr/bin/env bash
# Launcher of the voice client (DESIGN.md, sections 6.1, 7.6 and 9.4).
#   run.sh                      on the host: the launcher loop (git pull, image build, container run)
#   run.sh cli                  on the host: the command-line mode in the container (UI-04)
#   run.sh qas [pytest args]    on the host: the tests on the target machine in the container
#   run.sh build                on the host: build the image one time
#   run.sh download             on the host: only the model download, in the container
#   run.sh test [pytest args]   in a venv: install the dev requirements and run the tests (CI)
set -uo pipefail
dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$dir"

venv() {
    local py=python3.12
    command -v "$py" >/dev/null 2>&1 || py=python3
    [[ -x .venv/bin/python ]] || "$py" -m venv .venv || return 1
    # The bytecode caches of each Python of the runtime go into .local_assets/ (rule tests-and-ci).
    .venv/bin/python -c 'import pathlib, sys, sysconfig; pathlib.Path(sysconfig.get_paths()["purelib"], "local-assets-pycache.pth").write_text(f"import sys; sys.pycache_prefix = {sys.argv[1]!r}\n")' "$dir/.local_assets/pycache" || return 1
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
exec "$dir/../../deployment/launcher.sh" discord_voice_code "$@"
