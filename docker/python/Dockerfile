# EnigmaBrowser — Python SDK + CLI image (headless automation, diagnostics).
# Build from the repository root:
#   docker build -f docker/python/Dockerfile -t enigmabrowser/python .
# Run with Chromium's sandbox ENABLED (required; see docker/README.md):
#   docker run --rm --security-opt seccomp=docker/seccomp/chromium.json --ipc=host enigmabrowser/python doctor
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    ENIGMABROWSER_HOME=/home/eb/.local/share/enigmabrowser

COPY packages/python /tmp/enigmabrowser
# Install the SDK, then the shared libraries Chromium needs (Playwright knows the exact
# Debian package list), then drop build inputs and apt lists.
RUN pip install /tmp/enigmabrowser \
 && python -m playwright install-deps chromium \
 && rm -rf /tmp/enigmabrowser /var/lib/apt/lists/*

RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin eb
USER eb
WORKDIR /home/eb

# Download and verify the browser runtime at build time so containers start offline.
RUN enigmabrowser install

ENTRYPOINT ["enigmabrowser"]
CMD ["version"]
