# Image of the voice client.
# The build context is .local_assets/build/ of this component: the launcher fills it with
# git archive of voice_code and of maya/tools/auth, in the layout of the workspace.
# The digest pins the base image, and APT_SNAPSHOT pins the apt packages to a snapshot of the Ubuntu archive.
# Fixes of OS packages: set APT_SNAPSHOT to a newer time in UTC. A new base image: set its digest. Commit, then deploy.
ARG BASE_IMAGE=ubuntu:26.04@sha256:d66b366dac61b575bee2aef07e9c26e8070096fbe84a3d4d3eb0da069b5d76db
FROM ${BASE_IMAGE}
ARG BASE_IMAGE
LABEL gustaw.base.image=${BASE_IMAGE}

ARG APT_SNAPSHOT=20261128T000000Z

ARG VOICE_CODE_COMMIT=unknown
ARG VOICE_CODE_COMMIT_DATE=
ARG VOICE_CODE_COMMIT_SUBJECT=
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH=/opt/venv/bin:$PATH

# Python, Opus for Discord voice, and the Intel GPU runtime for OpenVINO.
# ca-certificates from the live archive first: apt needs it for the HTTPS snapshot. Then the snapshot is an apt setting:
# with the option --snapshot on one command only, apt installs from the live archive. A failed snapshot stops the build.
RUN apt-get update -q \
    && apt-get install -y -q --no-install-recommends ca-certificates \
    && printf 'APT::Snapshot "%s";\n' "$APT_SNAPSHOT" > /etc/apt/apt.conf.d/90-snapshot \
    && apt-get update -q --error-on=any \
    && apt-get upgrade -y -q \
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
