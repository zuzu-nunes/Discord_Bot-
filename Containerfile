FROM docker.io/library/python:3.12-slim

# System packages:
#   ffmpeg          — audio/video playback (music cog + voice PCM piping)
#   build-essential — C extensions (PyNaCl, cryptography)
#   ca-certificates — HTTPS to PyPI / HuggingFace Hub
#   libgomp1        — OpenMP runtime for ctranslate2 (faster-whisper)
#   libsndfile1     — libsndfile, pulled in by some audio I/O deps
#   libespeak-ng1   — eSpeak NG, phonemizer backend used by misaki[en] (Kokoro G2P)
#   curl + unzip    — fetch the deno binary below
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        ffmpeg \
        build-essential \
        ca-certificates \
        libgomp1 \
        libsndfile1 \
        libespeak-ng1 \
        curl \
        unzip && \
    rm -rf /var/lib/apt/lists/*

# Deno — JavaScript runtime for yt-dlp's YouTube extraction. Without one,
# yt-dlp can't solve YouTube's JS signature challenges, falls back to the
# ANDROID_VR client (which YouTube intermittently 403-blocks per video), and
# warns that extraction is deprecated. yt-dlp finds it on PATH automatically.
RUN curl -fsSL -o /tmp/deno.zip \
        https://github.com/denoland/deno/releases/latest/download/deno-x86_64-unknown-linux-gnu.zip && \
    unzip -q /tmp/deno.zip -d /usr/local/bin && \
    rm /tmp/deno.zip && \
    deno --version

WORKDIR /app

COPY requirements.txt .

# Install PyTorch with CUDA 12.8 support BEFORE the rest of requirements.txt.
# silero-vad and kokoro both depend on torch; installing the CUDA wheel first
# prevents pip from pulling a CPU-only build from PyPI.
# The NVIDIA kernel driver is injected at runtime via CDI (--device nvidia.com/gpu=all);
# torch bundles the CUDA runtime libraries itself, so no CUDA base image is needed.
RUN pip install --no-cache-dir torch torchaudio \
    --index-url https://download.pytorch.org/whl/cu128

# Install all remaining dependencies (torch already satisfied above).
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Stamp the build. The image is built from a fresh checkout and ships WITHOUT
# git, so we capture the version + a one-time lines-of-code count here, at build
# time, into build_info.json. The bot reads that file at runtime (utils.build_meta)
# so !loc / !host / the Activity "About" page never walk the tree or need git.
# GIT_COMMIT/GIT_BRANCH are passed via --build-arg (see rebuild.sh / DEPLOY_GUIDE);
# if omitted they default to "unknown" but the build time + LOC are still real.
ARG GIT_COMMIT=unknown
ARG GIT_BRANCH=unknown
RUN python -m utils.build_meta --commit "$GIT_COMMIT" --branch "$GIT_BRANCH" --out /app/build_info.json

# tts_module is copied into the build context and baked into the image.
# No bind-mount needed at runtime — changes to tts_module require a rebuild.

# rvc/ is vendored Applio inference code (no fairseq; uses transformers).
# RMVPE model weights, ContentVec embedder, and voice models are NOT baked in —
# they live in the host-side /home/<you>/models/rvc/ directory and are
# volume-mounted at runtime to /app/models/rvc/:Z via the quadlet.

# Create empty placeholder so the volume mount point has a known SELinux label.
RUN mkdir -p /app/models/rvc

CMD ["python", "main.py"]
