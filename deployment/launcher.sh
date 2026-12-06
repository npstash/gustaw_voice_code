#!/usr/bin/env bash
# The launcher on the host.
#   launcher.sh <part>               the loop: git pull, image build, container run, exit code
#   launcher.sh <part> cli           one run of the command-line mode in the container (voice client)
#   launcher.sh <part> qas [args]    one run of the tests on the target machine in the container (voice client)
#   launcher.sh <part> build         build the image one time, from the current commit
#   launcher.sh <part> download      one run of the model download in the container (voice client)
# <part> is discord_bot. The Claude server is the project gustaw_claude_server, with its own update.sh.
# The loop: exit code 0 stops the launcher. Another code restarts the container after 10 seconds.
# The exit code 3 restarts the container at once.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
project="$(dirname "$here")"                       # the gustaw_voice_code folder
# The repositories maya-agent-kit, vault-gustaw_voice_code and gustaw_agent_broker: dependencies.txt.
deps="$project/components/voice_client/src/gustaw_voice_code_voice_client/dependencies.py"
maya_agent_kit="$(python3 "$deps" maya-agent-kit "$project")" || exit 1
vault="$(python3 "$deps" vault-gustaw_voice_code "$project")" || exit 1
broker="$(python3 "$deps" gustaw_agent_broker "$project")" || { echo "run setup.sh to check out the Agent Broker" >&2; exit 1; }
part="${1:?give the part: discord_bot}"
shift
mode="${1:-loop}"
[[ $# -gt 0 ]] && shift
case "$part" in
    discord_bot) service=client ;;
    *) echo "unknown part: $part" >&2; exit 2 ;;
esac
component="$project/components/$part"
data="$project/components/voice_client"   # the local files: configuration, models, logs
log="$component/.local_assets/logs/launcher.log"
mkdir -p "$(dirname "$log")" "$data/.local_assets/home"

# Write each step to the console and to the launcher log.
note() { printf '%s launcher %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$log"; }

# The settings of the host: RENDER_GID.
if [[ -f "$project/.env" ]]; then
    set -a
    . "$project/.env"
    set +a
fi
export GUSTAW_VOICE_CODE_VAULT="$vault"
export HOST_UID="$(id -u)" HOST_GID="$(id -g)"
export RENDER_GID="${RENDER_GID:-$(getent group render | cut -d: -f3)}"

compose() { docker compose --project-directory "$project" -f "$project/compose.yaml" "$@"; }

# Get the latest commit of the current branch of each repository.
# The Agent Broker clone is not pulled: the launcher only finds it.
# Another program can pull the same clones at the same time. Then one pull can fail: try again.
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

# Build the image from the committed code only.
build() {
    local context="$component/.local_assets/build" commit
    commit="$(git -C "$project" rev-parse --short=12 HEAD)"
    rm -rf "$context"
    mkdir -p "$context/workspace/projects/gustaw/gustaw_voice_code" "$context/workspace/maya" \
        "$context/workspace/projects/gustaw/gustaw_agent_broker"
    git -C "$project" archive HEAD | tar -x -C "$context/workspace/projects/gustaw/gustaw_voice_code" || return 1
    git -C "$maya_agent_kit" archive HEAD tools/auth | tar -x -C "$context/workspace/maya" || return 1
    # Only the schema file of the Agent Broker (gustaw_voice_code_voice_client.messages reads it).
    git -C "$broker" archive HEAD components/client/src/gustaw_agent_broker_client/messages.schema.json \
        | tar -x -C "$context/workspace/projects/gustaw/gustaw_agent_broker" || return 1
    # One fixed time for all files: Docker then reuses the layers of files that did not change.
    find "$context" -exec touch -h -d @0 {} +
    # The base image floats: pull its tag, then build from the digest of the pulled image.
    # The label gustaw.base.image of the image thus records the digest. BUILD_TIME runs each step again.
    local dockerfile="$component/Dockerfile" base_tag base_ref
    base_tag="$(sed -n 's/^ARG[[:space:]]\{1,\}BASE_IMAGE=//p' "$dockerfile" | head -n 1)"
    [[ -n "$base_tag" && "$base_tag" != *@* ]] || return 1
    docker pull -q "$base_tag" >/dev/null || return 1
    base_ref="$base_tag@$(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$base_tag" \
        | sed -n "s|^${base_tag%:*}@||p" | head -n 1)"
    [[ "$base_ref" == *@sha256:* ]] || return 1
    GUSTAW_VOICE_CODE_BASE_IMAGE="$base_ref" \
        GUSTAW_VOICE_CODE_BUILD_TIME="$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
        GUSTAW_VOICE_CODE_COMMIT="$commit" \
        GUSTAW_VOICE_CODE_COMMIT_DATE="$(git -C "$project" log -1 --format=%cI)" \
        GUSTAW_VOICE_CODE_COMMIT_SUBJECT="$(git -C "$project" log -1 --format=%s)" \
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
            --workdir /workspace/projects/gustaw/gustaw_voice_code/components/voice_client \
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
        3) ;;
        *) sleep 10 ;;
    esac
done
