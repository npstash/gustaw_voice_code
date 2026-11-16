#!/usr/bin/env bash
# The launcher on the host (DESIGN.md, sections 7.6 and 9.5; SRS.md, REQ-071 to REQ-075).
#   launcher.sh <part>               the loop: git pull, image build, container run, exit code
#   launcher.sh <part> cli           one run of the command-line mode in the container (voice client)
#   launcher.sh <part> qas [args]    one run of the tests on the target machine in the container (voice client)
#   launcher.sh <part> build         build the image one time, from the current commit
#   launcher.sh <part> download      one run of the model download in the container (voice client)
# <part> is claude_code_server or discord_voice_code.
# The loop: exit code 0 stops the launcher. Another code restarts the container after 10 seconds.
# Only the voice client has the exit code 3: it restarts at once. The Claude server has no such exit code.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
project="$(dirname "$here")"                       # the voice_code folder
# The repositories maya-agent-kit, vault-voice_code and gustaw_agent_broker: dependencies.txt (rule submodule-dependencies of maya-agent-kit).
deps="$project/components/common/src/voice_code_common/dependencies.py"
maya_agent_kit="$(python3 "$deps" maya-agent-kit "$project")" || exit 1
vault="$(python3 "$deps" vault-voice_code "$project")" || exit 1
broker="$(python3 "$deps" gustaw_agent_broker "$project")" || { echo "run setup.sh to check out the Agent Broker" >&2; exit 1; }
part="${1:?give the part: claude_code_server or discord_voice_code}"
shift
mode="${1:-loop}"
[[ $# -gt 0 ]] && shift
case "$part" in
    claude_code_server) service=server ;;
    discord_voice_code) service=client ;;
    *) echo "unknown part: $part" >&2; exit 2 ;;
esac
component="$project/components/$part"
log="$component/.local_assets/logs/launcher.log"
mkdir -p "$(dirname "$log")" "$component/.local_assets/home"

# Write each step to the console and to the launcher log (SRS.md, REQ-075).
note() { printf '%s launcher %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$log"; }

# The settings of the host (DESIGN.md, section 8.5): RENDER_GID, EXTRA_APT_PACKAGES.
if [[ -f "$project/.env" ]]; then
    set -a
    # shellcheck disable=SC1091
    . "$project/.env"
    set +a
fi
export VOICE_CODE_VAULT="$vault"
# Make the host folder of the workspaces as this user. Else Docker makes it as root (compose.yaml).
[[ "$service" == server ]] && mkdir -p "$project/../../../claude-code"
export HOST_UID="$(id -u)" HOST_GID="$(id -g)"
export RENDER_GID="${RENDER_GID:-$(getent group render | cut -d: -f3)}"

compose() { docker compose --project-directory "$project" -f "$project/compose.yaml" "$@"; }

# Get the latest commit of the current branch of each repository (REQ-071).
# The Agent Broker clone is not pulled: the launcher only finds it (decision A5).
# Both launchers use the same clones. When both restart together, one pull can fail: try again.
pull() {
    local repo i ok=0
    for repo in "$project" "$maya_agent_kit" "$vault"; do
        for i in 1 2 3; do
            if git -C "$repo" pull --ff-only --quiet 2>&1; then ok=$((ok + 1)); break; fi
            [[ $i -lt 3 ]] && sleep $((RANDOM % 5 + 2))
        done
    done
    [[ $ok -eq 3 ]]
}

# Build the image from the committed code only (DESIGN.md, section 9.5).
build() {
    local context="$component/.local_assets/build" commit
    commit="$(git -C "$project" rev-parse --short=12 HEAD)"
    rm -rf "$context"
    mkdir -p "$context/workspace/projects/voice_code" "$context/workspace/maya" \
        "$context/workspace/projects/gustaw/gustaw_agent_broker"
    git -C "$project" archive HEAD | tar -x -C "$context/workspace/projects/voice_code" || return 1
    git -C "$maya_agent_kit" archive HEAD tools/auth | tar -x -C "$context/workspace/maya" || return 1
    # Only the schema file of the Agent Broker (voice_code_common.messages reads it).
    git -C "$broker" archive HEAD components/client/src/agent_broker_client/messages.schema.json \
        | tar -x -C "$context/workspace/projects/gustaw/gustaw_agent_broker" || return 1
    # One fixed time for all files: Docker then reuses the layers of files that did not change.
    find "$context" -exec touch -h -d @0 {} +
    VOICE_CODE_COMMIT="$commit" \
        VOICE_CODE_COMMIT_DATE="$(git -C "$project" log -1 --format=%cI)" \
        VOICE_CODE_COMMIT_SUBJECT="$(git -C "$project" log -1 --format=%s)" \
        compose build "$service"
}

case "$mode" in
    build)
        build 2>&1 | tee -a "$log"
        exit "${PIPESTATUS[0]}" ;;
    download)
        exec docker compose --project-directory "$project" -f "$project/compose.yaml" run --rm "$service" download ;;
    cli)
        exec docker compose --project-directory "$project" -f "$project/compose.yaml" run --rm "$service" cli ;;
    qas)
        exec docker compose --project-directory "$project" -f "$project/compose.yaml" run --rm \
            --entrypoint python "$service" -m pytest -m target -p no:cacheprovider tests "$@" ;;
    loop) ;;
    *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac

while true; do
    if ! out=$(pull 2>&1); then
        note "git pull failed; the current code is used: $out"
    fi
    note "the code is at commit $(git -C "$project" rev-parse --short HEAD)"
    if ! build >>"$log" 2>&1; then
        note "the image build failed (details in the launcher log); the last image starts"
    fi
    compose run --rm "$service"
    code=$?
    note "the $service ended with exit code $code"
    case $code in
        0) exit 0 ;;
        3) [[ "$service" == client ]] || sleep 10 ;;
        *) sleep 10 ;;
    esac
done
