# Releasing to PyPI and npm

Releases are published by [`.github/workflows/release.yml`](../.github/workflows/release.yml) when a version tag is
pushed. Nothing is published from a developer machine, and the publish job waits for a maintainer to approve it.

What one release produces:

| Where | What |
| --- | --- |
| PyPI | `enigmabrowser` wheel and sdist (`pip install enigmabrowser`), with Trusted Publishing provenance |
| npm | `enigmabrowser` (`npm install enigmabrowser`), with `--provenance` |
| GitHub release | Both packages, CycloneDX SBOMs, `SHA256SUMS` and its Ed25519 signature `SHA256SUMS.sig` |

The Desktop Manager is built for Windows, macOS and Linux on every tag (workflow artifacts), but its bundles are not
attached to the release yet, because they are unsigned. A failing desktop build does not block the package release.

## One-time setup

Do these once, after the repository exists on GitHub.

### 1. GitHub `release` environment

Repository **Settings → Environments → New environment**, name it `release`, and add yourself under
**Required reviewers**. Every publish then waits for your approval.

### 2. Release signing key

```bash
python scripts/release/checksums.py keygen
```

This prints a private key once, and a public key. Store them on GitHub:

* **Repository secret** `EB_RELEASE_SIGNING_KEY` (**Settings → Secrets and variables → Actions → Secrets → New
  repository secret**): the private key. It must be a repository secret, not an environment secret, because the
  `build` job signs the checksums and that job does not use the `release` environment. Do not save it anywhere else
  unencrypted.
* **Variable** `EB_RELEASE_PUBLIC_KEY` in the `release` environment (**Settings → Environments → release →
  Environment variables**): the public key. Also publish it (for example in the README or on the website) so users
  can verify downloads.

### 3. PyPI (Trusted Publishing, no token)

Sign in at [pypi.org](https://pypi.org), enable 2FA, then **Account → Publishing → Add a new pending publisher**
(GitHub tab):

| Field | Value |
| --- | --- |
| PyPI project name | `enigmabrowser` |
| Owner | `EnigmaProxy` |
| Repository name | `EnigmaBrowser` |
| Workflow name | `release.yml` |
| Environment name | `release` |

The first successful run creates the project on PyPI and binds it to this repository.

### 4. npm

Create an account (or an `enigmaproxy` organization) at [npmjs.com](https://www.npmjs.com) and enable 2FA.
Create a **granular access token** with read and write access to packages and **Bypass two-factor authentication
(2FA)** ticked (without it npm asks the workflow for a one-time code and fails with `EOTP`), and store it as the
secret `NPM_TOKEN` in
the `release` environment. npm limits the lifetime of write tokens, so note when it expires. After the first release
you can switch the package to npm trusted publishing (**package Settings → Trusted publishing**) and delete the token.

## Every release

1. Set the same version in `packages/python/src/enigmabrowser/__init__.py` (`__version__`) and
   `packages/javascript/package.json` (`version`). The workflow refuses a tag that does not match both.
2. Make sure CI is green on `main`.
3. Tag and push:

   ```bash
   git tag v0.1.2
   git push origin v0.1.2
   ```

4. In **Actions → Release**, check the build, then approve the `publish` job.
5. Check [pypi.org/project/enigmabrowser](https://pypi.org/project/enigmabrowser/),
   [npmjs.com/package/enigmabrowser](https://www.npmjs.com/package/enigmabrowser) and the GitHub release.

A version can be published to PyPI and npm only once. If a run stops part-way (for example npm fails after PyPI
succeeded), fix the cause and use **Re-run failed jobs** on the same run: each publishing step skips what is already
published. A fix that needs a workflow change ships as a new version.

## Checking a release locally (no publishing)

```bash
python scripts/sync_shared.py --check            # LICENSE, NOTICE and shared data copied into both packages
python -m build packages/python --outdir dist
python -m twine check --strict dist/*
cd packages/javascript && npm ci && npm run build && npm pack --pack-destination ../../dist
```

Install the results into an empty virtual environment and an empty npm project before tagging.
