# Image of the Claude server (DESIGN.md, section 9.5).
# The build context is .local_assets/build/ of this component, in the layout of the workspace.
# The launcher fills it with git archive of voice_code and of maya/tools/auth.
# It also adds the schema file of the Agent Broker.
FROM ubuntu:26.04

ARG VOICE_CODE_COMMIT=unknown
ARG VOICE_CODE_COMMIT_DATE=
ARG VOICE_CODE_COMMIT_SUBJECT=
ARG EXTRA_APT_PACKAGES=""
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH=/opt/venv/bin:$PATH

# Python, and the tools of Claude Code: its Bash tool runs in this container (DESIGN.md, section 9.3).
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-venv python3-pip ca-certificates git \
        nodejs npm build-essential curl ripgrep jq ${EXTRA_APT_PACKAGES} \
    && rm -rf /var/lib/apt/lists/*

COPY workspace/projects/voice_code/components/claude_code_server/requirements.txt /tmp/requirements-server.txt
COPY workspace/projects/voice_code/components/common /workspace/projects/voice_code/components/common
RUN python3 -m venv /opt/venv \
    && grep -v '^-e ' /tmp/requirements-server.txt > /tmp/pins.txt \
    && pip install -r /tmp/pins.txt /workspace/projects/voice_code/components/common

COPY workspace /workspace
WORKDIR /workspace/projects/voice_code/components/claude_code_server
RUN pip install -r requirements.txt -r requirements-dev.txt

ENV VOICE_CODE_COMMIT=${VOICE_CODE_COMMIT}
ENV VOICE_CODE_COMMIT_DATE="${VOICE_CODE_COMMIT_DATE}" \
    VOICE_CODE_COMMIT_SUBJECT="${VOICE_CODE_COMMIT_SUBJECT}"
ENTRYPOINT ["python", "-m", "claude_code_server"]
