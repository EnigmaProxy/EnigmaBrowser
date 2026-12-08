/** On-disk layout shared with the Python SDK and the Desktop Manager. */
import { mkdirSync, chmodSync } from "node:fs";
import { homedir } from "node:os";
import { join, resolve } from "node:path";

export const HOME_ENV = "ENIGMABROWSER_HOME";

export function home(): string {
  const override = process.env[HOME_ENV];
  if (override) return resolve(override);
  if (process.platform === "win32") {
    const base = process.env.LOCALAPPDATA || join(homedir(), "AppData", "Local");
    return join(base, "EnigmaBrowser");
  }
  if (process.platform === "darwin") return join(homedir(), "Library", "Application Support", "EnigmaBrowser");
  const base = process.env.XDG_DATA_HOME || join(homedir(), ".local", "share");
  return join(base, "enigmabrowser");
}

export function ensureDir(path: string): string {
  mkdirSync(path, { recursive: true });
  if (process.platform !== "win32") {
    try {
      chmodSync(path, 0o700);
    } catch {
      /* not our directory; leave permissions unchanged */
    }
  }
  return path;
}

export const browsersDir = (): string => join(home(), "browsers");
export const tempProfilesDir = (): string => join(home(), "tmp-profiles");
export const configPath = (): string => join(home(), "config.json");
