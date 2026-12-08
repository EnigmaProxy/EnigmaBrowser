/**
 * Browser installation, compatible with the Python SDK's on-disk records
 * (`browsers/<key>/install.json`, `browsers/default.json`).
 *
 * Sources: Chrome for Testing reference builds (default; recorded SHA-256,
 * trust-on-first-use over HTTPS) or signed EnigmaBrowser release manifests
 * (Ed25519 signature + per-archive SHA-256).
 */
import { createHash, createPublicKey, verify as cryptoVerify } from "node:crypto";
import { spawnSync } from "node:child_process";
import {
  closeSync, createReadStream, createWriteStream, existsSync, mkdirSync, mkdtempSync, openSync, readdirSync,
  readFileSync, renameSync, rmSync, statSync, symlinkSync, unlinkSync, writeFileSync, writeSync, chmodSync,
} from "node:fs";
import { basename, dirname, join, posix, resolve, sep } from "node:path";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";
import yauzl from "yauzl";
import { loadConfig, type EnigmaConfig } from "./config.js";
import { BrowserNotInstalledError, InstallError, IntegrityError, UnsupportedPlatformError } from "./errors.js";
import { browsersDir, ensureDir } from "./paths.js";
import { VERSION } from "./version.js";

export const CFT_LAST_KNOWN_GOOD =
  "https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions-with-downloads.json";
export const CFT_KNOWN_GOOD = "https://googlechromelabs.github.io/chrome-for-testing/known-good-versions-with-downloads.json";
export const EXECUTABLE_ENV = "ENIGMABROWSER_EXECUTABLE_PATH";

const CFT_EXECUTABLES: Record<string, string> = {
  win64: "chrome-win64/chrome.exe",
  win32: "chrome-win32/chrome.exe",
  linux64: "chrome-linux64/chrome",
  "mac-x64": "chrome-mac-x64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
  "mac-arm64": "chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
};

export interface Release {
  source: "chrome-for-testing" | "enigmabrowser";
  channel: string;
  version: string;
  platform: string;
  url: string;
  executable: string;
  sha256?: string;
  size?: number;
}

export interface Installation {
  source: string;
  channel: string;
  version: string;
  platform: string;
  directory: string;
  executable: string;
  url: string;
  archive_sha256: string;
  executable_sha256: string;
  installed_at: string;
  signature_verified: boolean;
  executable_path: string;
}

export type ProgressCallback = (done: number, total: number | null) => void;

export function platformKey(): string {
  const { platform, arch } = process;
  if (platform === "win32") return arch === "ia32" ? "win32" : "win64";
  if (platform === "darwin") return arch === "arm64" ? "mac-arm64" : "mac-x64";
  if (platform === "linux") {
    if (arch === "x64") return "linux64";
    throw new UnsupportedPlatformError(`no prebuilt browser is published for linux/${arch}`, {
      hint: `install a distribution Chromium and set ${EXECUTABLE_ENV}`,
    });
  }
  throw new UnsupportedPlatformError(`unsupported operating system ${platform}`);
}

// ------------------------------------------------------------------- network

export function checkUrl(url: string): void {
  const parsed = new URL(url);
  if (parsed.protocol === "https:") return;
  if (parsed.protocol === "http:" && ["127.0.0.1", "localhost", "[::1]"].includes(parsed.hostname)) return;
  throw new InstallError(`refusing to download over insecure URL ${url}; HTTPS is required`);
}

async function fetchChecked(url: string): Promise<Response> {
  checkUrl(url);
  let response: Response;
  try {
    response = await fetch(url, { headers: { "User-Agent": `EnigmaBrowser-SDK-JS/${VERSION}` }, redirect: "follow" });
  } catch (err) {
    throw new InstallError(`download failed for ${url}: ${(err as Error).message}`, { cause: err });
  }
  checkUrl(response.url || url); // redirects must stay on HTTPS
  if (!response.ok) throw new InstallError(`download failed: HTTP ${response.status} for ${url}`);
  return response;
}

async function fetchBytes(url: string): Promise<Buffer> {
  return Buffer.from(await (await fetchChecked(url)).arrayBuffer());
}

async function fetchJson<T>(url: string): Promise<T> {
  try {
    return JSON.parse((await fetchBytes(url)).toString("utf8")) as T;
  } catch (err) {
    if (err instanceof InstallError) throw err;
    throw new InstallError(`invalid JSON from ${url}`, { cause: err });
  }
}

async function download(url: string, dest: string, progress?: ProgressCallback): Promise<string> {
  const response = await fetchChecked(url);
  if (!response.body) throw new InstallError(`empty response body from ${url}`);
  const totalHeader = response.headers.get("content-length");
  const total = totalHeader ? Number(totalHeader) : null;
  const hash = createHash("sha256");
  let done = 0;
  const source = Readable.fromWeb(response.body as never);
  source.on("data", (chunk: Buffer) => {
    hash.update(chunk);
    done += chunk.length;
    progress?.(done, total);
  });
  await pipeline(source, createWriteStream(dest));
  if (total !== null && done !== total) throw new InstallError(`incomplete download: ${done} of ${total} bytes`);
  return hash.digest("hex");
}

export async function sha256File(path: string): Promise<string> {
  const hash = createHash("sha256");
  await pipeline(createReadStream(path), hash);
  return hash.digest("hex");
}

// ------------------------------------------------------------- release lookup

interface CftVersion {
  version: string;
  downloads?: { chrome?: { platform: string; url: string }[] };
}

async function cftRelease(version: string | undefined, channel: string, plat: string): Promise<Release> {
  let entry: CftVersion | undefined;
  if (version) {
    const index = await fetchJson<{ versions: CftVersion[] }>(CFT_KNOWN_GOOD);
    entry = index.versions.find((v) => v.version === version);
    if (!entry) throw new InstallError(`Chrome for Testing version ${version} not found`);
  } else {
    const index = await fetchJson<{ channels: Record<string, CftVersion> }>(CFT_LAST_KNOWN_GOOD);
    entry = index.channels[channel];
    if (!entry) throw new InstallError(`channel ${channel} not present in Chrome for Testing index`);
  }
  const item = entry.downloads?.chrome?.find((d) => d.platform === plat);
  if (!item) throw new InstallError(`no Chrome for Testing download for ${plat} in ${entry.version}`);
  return {
    source: "chrome-for-testing",
    channel: version ? "pinned" : channel,
    version: entry.version,
    platform: plat,
    url: item.url,
    executable: CFT_EXECUTABLES[plat]!,
  };
}

/** Verify an Ed25519 signature (base64) over the raw manifest bytes with a raw 32-byte public key (base64). */
export function verifyManifestSignature(manifest: Buffer, signatureB64: string, publicKeyB64: string): void {
  let ok = false;
  try {
    const raw = Buffer.from(publicKeyB64, "base64");
    if (raw.length !== 32) throw new Error("public key must be 32 bytes");
    const spki = Buffer.concat([Buffer.from("302a300506032b6570032100", "hex"), raw]);
    const key = createPublicKey({ key: spki, format: "der", type: "spki" });
    ok = cryptoVerify(null, manifest, key, Buffer.from(signatureB64.trim(), "base64"));
  } catch (err) {
    throw new IntegrityError(`malformed release public key or signature: ${(err as Error).message}`);
  }
  if (!ok) throw new IntegrityError("release manifest signature is INVALID; refusing to install");
}

function safeRelPath(rel: string): string {
  const norm = posix.normalize(rel);
  if (!rel || posix.isAbsolute(rel) || norm.startsWith("..") || norm.split("/").includes("..")) {
    throw new IntegrityError(`unsafe path in release manifest: ${rel}`);
  }
  return rel;
}

async function enigmaRelease(config: EnigmaConfig, version: string | undefined, plat: string): Promise<Release> {
  const raw = await fetchBytes(config.manifest_url!);
  const sig = (await fetchBytes(`${config.manifest_url}.sig`)).toString("ascii");
  verifyManifestSignature(raw, sig, config.manifest_public_key!);
  const manifest = JSON.parse(raw.toString("utf8"));
  if (manifest.schema !== 1 || manifest.product !== "EnigmaBrowser") throw new IntegrityError("unexpected release manifest schema");
  if (version && manifest.version !== version) throw new InstallError(`manifest offers ${manifest.version}, not ${version}`);
  const artifact = (manifest.artifacts ?? []).find((a: { platform: string }) => a.platform === plat);
  if (!artifact) throw new InstallError(`release manifest has no artifact for ${plat}`);
  if (!/^[0-9a-f]{64}$/i.test(String(artifact.sha256))) throw new IntegrityError("manifest artifact is missing a SHA-256 digest");
  return {
    source: "enigmabrowser",
    channel: String(manifest.channel ?? "stable"),
    version: String(manifest.version),
    platform: plat,
    url: String(artifact.url),
    executable: safeRelPath(String(artifact.executable)),
    sha256: String(artifact.sha256).toLowerCase(),
    size: artifact.size,
  };
}

export async function resolveRelease(
  options: { version?: string; channel?: string; config?: EnigmaConfig } = {},
): Promise<{ release: Release; signed: boolean }> {
  const config = options.config ?? loadConfig();
  const plat = platformKey();
  if (config.release_source === "enigmabrowser") return { release: await enigmaRelease(config, options.version, plat), signed: true };
  return { release: await cftRelease(options.version, options.channel ?? config.channel, plat), signed: false };
}

// ------------------------------------------------------------------ extraction

/** Extract a zip safely: rejects traversal, keeps POSIX modes and (POSIX-only) in-tree symlinks. */
export function safeExtractZip(archive: string, dest: string): Promise<void> {
  const root = resolve(dest);
  const inside = (p: string) => p === root || p.startsWith(root + sep);
  return new Promise((resolvePromise, reject) => {
    yauzl.open(archive, { lazyEntries: true, autoClose: true }, (err, zip) => {
      if (err || !zip) return reject(new IntegrityError(`invalid archive: ${err?.message ?? "cannot open"}`, { cause: err }));
      const fail = (e: unknown) => {
        zip.close();
        reject(e instanceof IntegrityError ? e : new IntegrityError(`invalid archive: ${(e as Error)?.message ?? e}`, { cause: e }));
      };
      zip.on("error", fail);
      zip.on("end", () => resolvePromise());
      zip.on("entry", (entry: yauzl.Entry) => {
        const target = resolve(root, entry.fileName);
        if (!inside(target)) return fail(new IntegrityError(`archive entry escapes destination: ${entry.fileName}`));
        const mode = (entry.externalFileAttributes >>> 16) & 0xffff;
        const isLink = (mode & 0o170000) === 0o120000;
        if (entry.fileName.endsWith("/")) {
          mkdirSync(target, { recursive: true });
          return zip.readEntry();
        }
        mkdirSync(dirname(target), { recursive: true });
        zip.openReadStream(entry, (streamErr, stream) => {
          if (streamErr || !stream) return fail(streamErr);
          if (isLink) {
            const chunks: Buffer[] = [];
            stream.on("data", (c: Buffer) => chunks.push(c));
            stream.on("end", () => {
              const linkTarget = Buffer.concat(chunks).toString("utf8");
              if (!inside(resolve(dirname(target), linkTarget))) {
                return fail(new IntegrityError(`archive symlink escapes destination: ${entry.fileName}`));
              }
              if (process.platform === "win32") return fail(new IntegrityError("archive contains symlinks (unsupported on Windows)"));
              symlinkSync(linkTarget, target);
              zip.readEntry();
            });
            return;
          }
          pipeline(stream, createWriteStream(target))
            .then(() => {
              if (process.platform !== "win32" && mode & 0o777) chmodSync(target, mode & 0o777);
              zip.readEntry();
            })
            .catch(fail);
        });
      });
      zip.readEntry();
    });
  });
}

/** Windows: allow Chromium's AppContainer-sandboxed processes to read the install (see Python SDK docs). */
export function grantSandboxAccess(directory: string): void {
  if (process.platform !== "win32") return;
  const icacls = join(process.env.SystemRoot ?? "C:\\Windows", "System32", "icacls.exe");
  const result = spawnSync(icacls, [directory, "/grant", "*S-1-15-2-1:(OI)(CI)(RX)", "*S-1-15-2-2:(OI)(CI)(RX)", "/T", "/Q"], {
    encoding: "utf8",
    windowsHide: true,
  });
  if (result.status !== 0) throw new InstallError(`could not set sandbox ACLs: ${result.stderr || result.stdout}`);
}

// ----------------------------------------------------------------------- lock

async function withLock<T>(path: string, fn: () => Promise<T>, timeoutMs = 900_000): Promise<T> {
  const deadline = Date.now() + timeoutMs;
  let fd: number | undefined;
  while (fd === undefined) {
    try {
      fd = openSync(path, "wx");
      writeSync(fd, String(process.pid));
    } catch (err) {
      if ((err as NodeJS.ErrnoException).code !== "EEXIST") throw err;
      try {
        if (Date.now() - statSync(path).mtimeMs > 1_800_000) {
          unlinkSync(path);
          continue;
        }
      } catch {
        continue;
      }
      if (Date.now() > deadline) throw new InstallError(`timed out waiting for another installation (lock: ${path})`);
      await new Promise((r) => setTimeout(r, 500));
    }
  }
  try {
    return await fn();
  } finally {
    closeSync(fd);
    rmSync(path, { force: true });
  }
}

// ---------------------------------------------------------------- installation

function loadRecord(directory: string): Installation | undefined {
  try {
    const data = JSON.parse(readFileSync(join(directory, "install.json"), "utf8"));
    return { ...data, directory, executable_path: join(directory, data.executable) };
  } catch {
    return undefined;
  }
}

function versionKey(v: string): number[] {
  return v.split(".").map((p) => (/^\d+$/.test(p) ? Number(p) : 0));
}

export function installed(): Installation[] {
  const root = browsersDir();
  if (!existsSync(root)) return [];
  return readdirSync(root, { withFileTypes: true })
    .filter((d) => d.isDirectory() && !d.name.startsWith("."))
    .map((d) => loadRecord(join(root, d.name)))
    .filter((r): r is Installation => r !== undefined)
    .sort((a, b) => {
      const ka = versionKey(a.version);
      const kb = versionKey(b.version);
      for (let i = 0; i < Math.max(ka.length, kb.length); i++) if ((ka[i] ?? 0) !== (kb[i] ?? 0)) return (kb[i] ?? 0) - (ka[i] ?? 0);
      return 0;
    });
}

export function defaultInstallation(): Installation | undefined {
  const all = installed();
  const pointer = join(browsersDir(), "default.json");
  if (existsSync(pointer)) {
    try {
      const key = JSON.parse(readFileSync(pointer, "utf8")).key;
      const match = all.find((i) => basename(i.directory) === key);
      if (match) return match;
    } catch {
      /* fall through to newest */
    }
  }
  return all[0];
}

function setDefault(inst: Installation): void {
  const key = inst.directory.split(/[\\/]/).pop()!;
  writeFileSync(join(browsersDir(), "default.json"), JSON.stringify({ key }));
}

export interface InstallOptions {
  version?: string;
  channel?: string;
  force?: boolean;
  progress?: ProgressCallback;
  config?: EnigmaConfig;
}

export async function install(options: InstallOptions = {}): Promise<Installation> {
  const config = options.config ?? loadConfig();
  const { release, signed } = await resolveRelease({ version: options.version, channel: options.channel, config });
  const root = ensureDir(browsersDir());
  const key = `${release.source}-${release.version}-${release.platform}`;
  const finalDir = join(root, key);
  const record = await withLock(join(root, ".install.lock"), async () => {
    const existing = loadRecord(finalDir);
    if (existing && !options.force && existsSync(existing.executable_path)) return existing;
    const staging = mkdtempSync(join(root, ".staging-"));
    try {
      const archive = join(staging, "archive.zip");
      const archiveSha = await download(release.url, archive, options.progress);
      if (release.sha256 && archiveSha !== release.sha256) {
        throw new IntegrityError(`archive SHA-256 mismatch: expected ${release.sha256}, got ${archiveSha}`);
      }
      if (release.size !== undefined && statSync(archive).size !== release.size) {
        throw new IntegrityError("archive size does not match the signed manifest");
      }
      const content = join(staging, "content");
      mkdirSync(content);
      await safeExtractZip(archive, content);
      rmSync(archive);
      const exe = join(content, ...release.executable.split("/"));
      if (!existsSync(exe)) throw new InstallError(`browser executable not found in archive at ${release.executable}`);
      grantSandboxAccess(content);
      const data = {
        source: release.source,
        channel: release.channel,
        version: release.version,
        platform: release.platform,
        directory: finalDir,
        executable: release.executable,
        url: release.url,
        archive_sha256: archiveSha,
        executable_sha256: await sha256File(exe),
        installed_at: new Date().toISOString().replace(/\.\d{3}Z$/, "+00:00"),
        signature_verified: signed,
      };
      rmSync(finalDir, { recursive: true, force: true });
      renameSync(content, finalDir);
      writeFileSync(join(finalDir, "install.json"), JSON.stringify({ ...data, executable_path: join(finalDir, release.executable) }, null, 2));
      return loadRecord(finalDir)!;
    } finally {
      rmSync(staging, { recursive: true, force: true });
    }
  });
  setDefault(record);
  return record;
}

export async function verifyInstallation(inst: Installation): Promise<void> {
  if (!existsSync(inst.executable_path)) throw new IntegrityError(`browser executable missing: ${inst.executable_path}`);
  const actual = await sha256File(inst.executable_path);
  if (actual !== inst.executable_sha256) {
    throw new IntegrityError(`browser executable was modified since installation (${inst.executable_path})`, {
      hint: "reinstall with `enigmabrowser install --force`",
    });
  }
}

/**
 * Locate the browser: explicit path > ENIGMABROWSER_EXECUTABLE_PATH > config > default install > auto-install.
 */
export async function resolveExecutable(
  options: { executablePath?: string; autoInstall?: boolean; config?: EnigmaConfig; progress?: ProgressCallback } = {},
): Promise<string> {
  const config = options.config ?? loadConfig();
  for (const candidate of [options.executablePath, process.env[EXECUTABLE_ENV], config.executable_path]) {
    if (candidate) {
      if (!existsSync(candidate)) throw new BrowserNotInstalledError(`browser executable not found: ${candidate}`);
      return candidate;
    }
  }
  const inst = defaultInstallation();
  if (inst && existsSync(inst.executable_path)) return inst.executable_path;
  if (!(options.autoInstall ?? config.auto_install)) {
    throw new BrowserNotInstalledError("no browser installed", { hint: "run `npx enigmabrowser-js install`" });
  }
  return (await install({ config, progress: options.progress })).executable_path;
}
