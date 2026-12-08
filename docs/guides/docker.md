# Docker

Two images are defined in [`docker/`](../../docker):

* `enigmabrowser/python`: the Python SDK and CLI;
* `enigmabrowser/node`: the Node.js SDK.

Both include the browser runtime, which is downloaded over HTTPS at build time, and both run as a non-root
user. [docker/README.md](../../docker/README.md) has the full build and run instructions.

> **Not yet built.** Docker was not available where these images were written. The `docker.yml` workflow builds both
> images and runs `enigmabrowser doctor` inside the Python image, but it has not run yet. See
> [PROJECT_STATUS.md](../../PROJECT_STATUS.md).

## Quick reference

```bash
docker build -f docker/python/Dockerfile -t enigmabrowser/python .

# Chromium's sandbox stays ENABLED: use the bundled seccomp profile, never --no-sandbox or --privileged.
docker run --rm --security-opt seccomp=docker/seccomp/chromium.json --ipc=host enigmabrowser/python doctor

docker run --rm --security-opt seccomp=docker/seccomp/chromium.json --ipc=host \
  -e ENIGMAPROXY_API_KEY -v "$PWD:/work" -w /work enigmabrowser/python python script.py
```

## Why the seccomp profile

Chromium's sandbox creates user, PID and network namespaces. Docker's default seccomp profile blocks the `clone`,
`unshare` and `setns` calls needed for that, so the browser fails with "No usable sandbox!". Many guides suggest
`--no-sandbox`. EnigmaBrowser refuses that switch by default, because it removes the main defence against a
compromised renderer. `docker/seccomp/chromium.json` is Docker's default profile plus exactly those system calls. It is
Playwright's published profile, unmodified.

## Secrets in containers

Containers usually have no OS credential store, and EnigmaBrowser never falls back to plaintext files:

* pass proxy credentials to `launch(proxy=...)` from your secret manager or environment;
* set `ENIGMAPROXY_API_KEY` for the EnigmaProxy account API.

`enigmabrowser proxy add --ask-password` and `config set-secret` fail with `SecretStoreError` (exit code 8) when no
credential store is available. That is intended.

## Persisting profiles

Mount a volume at the data directory (`/home/eb/.local/share/enigmabrowser` in the Python image, or set
`ENIGMABROWSER_HOME`). The browser runtime is installed into the image's data directory at build time. If you mount
over that path, run `enigmabrowser install` once inside the volume.
