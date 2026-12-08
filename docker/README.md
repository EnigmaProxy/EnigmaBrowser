# Docker images

| Image | Dockerfile | Contents |
| --- | --- | --- |
| `enigmabrowser/python` | [`python/Dockerfile`](python/Dockerfile) | Python 3.12, the `enigmabrowser` SDK and CLI, Chromium's system libraries, and the browser runtime (downloaded over HTTPS at build time). Runs as the non-root user `eb`. |
| `enigmabrowser/node` | [`node/Dockerfile`](node/Dockerfile) | Node 22, the `enigmabrowser` npm package (global), Chromium's system libraries, and the browser runtime. Runs as the non-root user `node`. |

Build from the repository root:

```bash
docker build -f docker/python/Dockerfile -t enigmabrowser/python .
docker build -f docker/node/Dockerfile   -t enigmabrowser/node .
```

## Running with the Chromium sandbox enabled

EnigmaBrowser never disables Chromium's sandbox. The sandbox needs the `clone`, `unshare` and `setns` system calls
with namespace flags, which Docker's default seccomp profile blocks. Run containers with the included profile instead
of `--no-sandbox` or `--privileged`:

```bash
docker run --rm \
  --security-opt seccomp=docker/seccomp/chromium.json \
  --ipc=host \
  enigmabrowser/python doctor
```

* `docker/seccomp/chromium.json` is Docker's default profile plus the namespace system calls Chromium's sandbox uses.
  It is taken from the Playwright project (`utils/docker/seccomp_profile.json`, Apache-2.0, © Microsoft Corporation),
  unmodified, retrieved 2026-12-04.
* `--ipc=host` (or a large `--shm-size`, for example `--shm-size=1g`) avoids Chromium crashes caused by Docker's
  64 MB `/dev/shm` default.
* Kubernetes: set `securityContext.seccompProfile` to a `Localhost` profile with the same content.

## Running a script

```bash
docker run --rm --security-opt seccomp=docker/seccomp/chromium.json --ipc=host \
  -v "$PWD:/work" -w /work enigmabrowser/python python script.py
```

## Credentials in containers

Containers usually have no OS credential store, and EnigmaBrowser never falls back to plaintext files, so
`enigmabrowser proxy add … --ask-password` fails with a clear error. In containers:

* pass proxy URLs with credentials directly to `launch(proxy=…)` from your secret manager or environment;
* set `ENIGMAPROXY_API_KEY` for the EnigmaProxy account API (it is read from the environment and never written to
  disk).

## Verification status

These Dockerfiles have **not been built yet**: Docker was not available in the environment where they were written.
CI builds both images and runs `enigmabrowser doctor` inside the Python image (see `.github/workflows/docker.yml`).
