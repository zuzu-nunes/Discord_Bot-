# Use Python 3.12 slim image (bot uses X | Y union types requiring 3.10+)
FROM python:3.12-slim

# Install FFmpeg for the music cog AND build tools for Python C-extensions
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
    ffmpeg \
    build-essential \
    python3-dev \
    libffi-dev && \
    rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Install Python dependencies first (layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code
COPY . .

# Stamp the build (version + lines of code) into build_info.json — the image
# ships without git, so the bot reads this file at runtime. See Containerfile /
# utils.build_meta. GIT_COMMIT/GIT_BRANCH default to "unknown" if not passed via
# --build-arg; build time + LOC are always real.
ARG GIT_COMMIT=unknown
ARG GIT_BRANCH=unknown
RUN python -m utils.build_meta --commit "$GIT_COMMIT" --branch "$GIT_BRANCH" --out /app/build_info.json

# Run the bot
CMD ["python", "main.py"]