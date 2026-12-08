# EnigmaBrowser — Node.js SDK image.
# Build from the repository root:
#   docker build -f docker/node/Dockerfile -t enigmabrowser/node .
# Run with Chromium's sandbox ENABLED (see docker/README.md):
#   docker run --rm --security-opt seccomp=docker/seccomp/chromium.json --ipc=host -v "$PWD:/work" enigmabrowser/node node /work/script.mjs
FROM node:22-bookworm-slim AS build
WORKDIR /src
COPY packages/javascript/package.json packages/javascript/package-lock.json ./
RUN npm ci
COPY packages/javascript/ ./
RUN npm run build && npm pack && mv enigmabrowser-*.tgz /enigmabrowser.tgz

FROM node:22-bookworm-slim
ENV ENIGMABROWSER_HOME=/home/node/.local/share/enigmabrowser \
    NODE_PATH=/usr/local/lib/node_modules
COPY --from=build /enigmabrowser.tgz /tmp/enigmabrowser.tgz
# Install the SDK globally, then Chromium's shared libraries via playwright-core.
RUN npm install --global /tmp/enigmabrowser.tgz \
 && node /usr/local/lib/node_modules/enigmabrowser/node_modules/playwright-core/cli.js install-deps chromium \
 && rm -rf /tmp/enigmabrowser.tgz /var/lib/apt/lists/* /root/.npm

USER node
WORKDIR /home/node
RUN enigmabrowser-js install
CMD ["enigmabrowser-js", "version"]
