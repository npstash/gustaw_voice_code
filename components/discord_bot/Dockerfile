# Image of gustaw_voice_code: the components discord_bot and voice_client in one process.
# The build context is .local_assets/build/ of the project: update.sh fills it with git archive of this project
# into opt/gustaw_voice_code/, and with the client library of the Agent Broker into opt/gustaw_agent_broker/.
# The image holds no secret, no vault and no part of maya-agent-kit. A host mounts the socket folder /run/gustaw
# of vaultkeeper (compose.override.yaml of the host).
# The base image floats: ARG BASE_IMAGE names it by tag. The build script pulls the tag and gives
# BASE_IMAGE with the digest of the pulled image, so the label gustaw.base.image records the digest.
# Each build upgrades the apt packages from the live Ubuntu archive. For fixes of OS packages, deploy again.
ARG BASE_IMAGE=ubuntu:26.04
FROM ${BASE_IMAGE}
ARG BASE_IMAGE
LABEL gustaw.base.image=${BASE_IMAGE}
# The build script sets BUILD_TIME at each build: each later step runs again, and apt upgrades the packages.
ARG BUILD_TIME=unknown
LABEL gustaw.build.time=${BUILD_TIME}

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH=/opt/venv/bin:$PATH

# Python 3.14 in a venv, and Opus for Discord voice. The voice client uses no GPU.
# The archive server can fail to deliver a file: apt retries each download.
RUN printf 'Acquire::Retries "10";\nAcquire::http::Timeout "120";\nAcquire::https::Timeout "120";\n' > /etc/apt/apt.conf.d/80-retries \
    && apt-get update -q --error-on=any \
    && apt-get upgrade -y -q \
    && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates git libopus0 \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/venv

# The audio and model libraries first: this layer changes only when their pins change.
COPY opt/gustaw_voice_code/components/voice_client/requirements-audio.txt /tmp/voice_client/requirements-audio.txt
COPY opt/gustaw_voice_code/components/discord_bot/requirements-audio.txt /tmp/discord_bot/requirements-audio.txt
RUN pip install -r /tmp/discord_bot/requirements-audio.txt

COPY opt /opt
WORKDIR /opt/gustaw_voice_code/components/discord_bot
# requirements.txt has the editable installs of the client library of the Agent Broker, of voice_client and of this
# component. The components find config/ from their source folders, so they must stay editable installs.
# pytest stays for run.sh qas: the tests on the target machine run in this image.
RUN pip install -r requirements.txt pytest==9.1.1 \
    && python src/gustaw_voice_code_discord_bot/install_pycord.py --work /tmp/pycord \
    && rm -rf /tmp/pycord /tmp/voice_client /tmp/discord_bot

# compose.yaml sets the user of the container and its HOME, a tmpfs.

# Declared here, not at the top: each RUN after an ARG depends on its value, and a new commit would rebuild each layer.
ARG GUSTAW_VOICE_CODE_COMMIT=unknown
ARG GUSTAW_VOICE_CODE_COMMIT_DATE=
ARG GUSTAW_VOICE_CODE_COMMIT_SUBJECT=
ENV GUSTAW_VOICE_CODE_COMMIT=${GUSTAW_VOICE_CODE_COMMIT}
ENV GUSTAW_VOICE_CODE_COMMIT_DATE="${GUSTAW_VOICE_CODE_COMMIT_DATE}" \
    GUSTAW_VOICE_CODE_COMMIT_SUBJECT="${GUSTAW_VOICE_CODE_COMMIT_SUBJECT}"
ENTRYPOINT ["python", "-m", "gustaw_voice_code_discord_bot"]
