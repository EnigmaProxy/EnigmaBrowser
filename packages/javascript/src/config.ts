/** Read-only access to the shared `config.json` (written by the CLI / Desktop Manager). */
import { existsSync, readFileSync } from "node:fs";
import { configPath } from "./paths.js";
import { ConfigurationError } from "./errors.js";

export interface EnigmaConfig {
  release_source: "chrome-for-testing" | "enigmabrowser";
  channel: "Stable" | "Beta" | "Dev" | "Canary";
  manifest_url: string | null;
  manifest_public_key: string | null;
  executable_path: string | null;
  auto_install: boolean;
  log_level: string;
}

export const DEFAULT_CONFIG: EnigmaConfig = {
  release_source: "chrome-for-testing",
  channel: "Stable",
  manifest_url: null,
  manifest_public_key: null,
  executable_path: null,
  auto_install: true,
  log_level: "warning",
};

export function loadConfig(path: string = configPath()): EnigmaConfig {
  if (!existsSync(path)) return { ...DEFAULT_CONFIG };
  let raw: unknown;
  try {
    raw = JSON.parse(readFileSync(path, "utf8"));
  } catch (err) {
    throw new ConfigurationError(`cannot read configuration file ${path}: ${(err as Error).message}`);
  }
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) {
    throw new ConfigurationError(`configuration file ${path} must contain a JSON object`);
  }
  const cfg = { ...DEFAULT_CONFIG, ...(raw as Partial<EnigmaConfig>) };
  if (!["chrome-for-testing", "enigmabrowser"].includes(cfg.release_source)) {
    throw new ConfigurationError(`invalid release_source ${JSON.stringify(cfg.release_source)}`);
  }
  if (cfg.release_source === "enigmabrowser" && !(cfg.manifest_url && cfg.manifest_public_key)) {
    throw new ConfigurationError("release_source 'enigmabrowser' requires manifest_url and manifest_public_key");
  }
  return cfg;
}
