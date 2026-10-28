# Image of the voice client (DESIGN.md, section 9.5).
# The build context is .local_assets/build/ of this component: the launcher fills it with
# git archive of voice_code and of shared/tools/auth, in the layout of the workspace.
FROM ubuntu:26.04

ARG VOICE_CODE_COMMIT=unknown
ARG VOICE_CODE_COMMIT_DATE=
ARG VOICE_CODE_COMMIT_SUBJECT=
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH=/opt/venv/bin:$PATH

# Python, Opus for Discord voice, and the Intel GPU runtime for OpenVINO (DESIGN.md, section 9.3).
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates git libopus0 \
        libze1 libze-intel-gpu1 intel-opencl-icd ocl-icd-libopencl1 \
    && rm -rf /var/lib/apt/lists/*

# The model libraries first: this layer changes only when their pins change.
COPY workspace/projects/voice_code/components/discord_voice_code/requirements-audio.txt /tmp/requirements-audio.txt
RUN python3 -m venv /opt/venv && pip install -r /tmp/requirements-audio.txt

COPY workspace /workspace
WORKDIR /workspace/projects/voice_code/components/discord_voice_code
RUN pip install -r requirements.txt -r requirements-dev.txt && python src/discord_voice_code/install_pycord.py

ENV VOICE_CODE_COMMIT=${VOICE_CODE_COMMIT}
ENV VOICE_CODE_COMMIT_DATE="${VOICE_CODE_COMMIT_DATE}" \
    VOICE_CODE_COMMIT_SUBJECT="${VOICE_CODE_COMMIT_SUBJECT}"
ENTRYPOINT ["python", "-m", "discord_voice_code"]
