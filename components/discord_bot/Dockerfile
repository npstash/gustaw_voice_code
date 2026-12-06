# Image of gustaw_voice_code.
# The build context is .local_assets/build/ of this component: the launcher fills it with
# git archive of gustaw_voice_code and of maya/tools/auth, in the layout of the workspace.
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

ARG GUSTAW_VOICE_CODE_COMMIT=unknown
ARG GUSTAW_VOICE_CODE_COMMIT_DATE=
ARG GUSTAW_VOICE_CODE_COMMIT_SUBJECT=
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH=/opt/venv/bin:$PATH

# Python, Opus for Discord voice, and the Intel GPU runtime for OpenVINO.
RUN apt-get update -q --error-on=any \
    && apt-get upgrade -y -q \
    && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates git libopus0 \
        libze1 libze-intel-gpu1 intel-opencl-icd ocl-icd-libopencl1 \
    && rm -rf /var/lib/apt/lists/*

# The model libraries first: this layer changes only when their pins change.
COPY workspace/projects/gustaw/gustaw_voice_code/components/voice_client/requirements-audio.txt /tmp/voice_client/requirements-audio.txt
COPY workspace/projects/gustaw/gustaw_voice_code/components/discord_bot/requirements-audio.txt /tmp/discord_bot/requirements-audio.txt
RUN python3 -m venv /opt/venv && pip install -r /tmp/discord_bot/requirements-audio.txt

COPY workspace /workspace
WORKDIR /workspace/projects/gustaw/gustaw_voice_code/components/discord_bot
RUN pip install -r requirements.txt -r requirements-dev.txt && python src/gustaw_voice_code_discord_bot/install_pycord.py

ENV GUSTAW_VOICE_CODE_COMMIT=${GUSTAW_VOICE_CODE_COMMIT}
ENV GUSTAW_VOICE_CODE_COMMIT_DATE="${GUSTAW_VOICE_CODE_COMMIT_DATE}" \
    GUSTAW_VOICE_CODE_COMMIT_SUBJECT="${GUSTAW_VOICE_CODE_COMMIT_SUBJECT}"
ENTRYPOINT ["python", "-m", "gustaw_voice_code_discord_bot"]
