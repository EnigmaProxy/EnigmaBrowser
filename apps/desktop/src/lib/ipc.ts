// Transport to the backend. In the Tauri app commands go through the Rust core
// (src-tauri), which validates them against commands.json and runs the bundled CLI.
// In `npm run dev:web` they go to the development bridge (dev/bridge.mjs) which
// enforces the same contract. There is no other path to the system.
import type {
  ActivityEntry, AppConfig, CleanupEntry, CustomerPackage, DiagnosticsReport, ExitLocation, GeneratedProxies, Installation, Location, Profile, ProfileExport,
  ProxyRecord, Session, StopResult, SystemBrowser, UpdateResult, VersionInfo,
} from "./types";

export interface CommandResults {
  "version": VersionInfo;
  "profiles.list": Profile[];
  "profiles.status": Session[];
  "profiles.show": Profile & { user_data_dir: string; running: boolean };
  "profiles.create": Profile;
  "profiles.update": Profile;
  "profiles.duplicate": string;
  "profiles.delete": string;
  "profiles.export": string;
  "profiles.export_json": ProfileExport;
  "profiles.import": string;
  "profiles.import_json": string;
  "profiles.stop": StopResult;
  "proxies.list": ProxyRecord[];
  "proxies.add": string;
  "proxies.import": { saved: string[]; profiles: string[] };
  "proxies.remove": string;
  "proxies.test": DiagnosticsReport;
  "proxies.locate": ExitLocation;
  "enigmaproxy.capabilities": Record<string, boolean>;
  "enigmaproxy.packages": CustomerPackage[];
  "enigmaproxy.package": CustomerPackage;
  "enigmaproxy.package_proxies": GeneratedProxies;
  "enigmaproxy.locations": Location[];
  "enigmaproxy.generate": GeneratedProxies;
  "enigmaproxy.set_api_key": string;
  "enigmaproxy.has_api_key": string;
  "enigmaproxy.delete_api_key": string;
  "activity.list": ActivityEntry[];
  "config.list": AppConfig;
  "config.set": string;
  "browsers.list": Installation[];
  "browsers.update": UpdateResult;
  "browsers.system": SystemBrowser[];
  "browsers.use": string;
  "browsers.use_system": string;
  "browsers.uninstall": string;
  "doctor": DiagnosticsReport;
  "cleanup": CleanupEntry[];
}

export type CommandName = keyof CommandResults;
export type Params = Record<string, string | number | boolean | string[] | undefined>;

export class BackendError extends Error {}

export const isTauri = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

function clean(params: Params): Record<string, unknown> {
  return Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined));
}

async function viaBridge(body: unknown): Promise<unknown> {
  let response: Response;
  try {
    response = await fetch("/bridge/invoke", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch (err) {
    throw new BackendError(`backend unreachable: ${(err as Error).message}`);
  }
  if (!response.ok) throw new BackendError(`backend rejected the request (HTTP ${response.status})`);
  const reply = (await response.json()) as { ok: boolean; data?: unknown; error?: string };
  if (!reply.ok) throw new BackendError(reply.error ?? "unknown error");
  return reply.data;
}

async function viaTauri(command: string, args: Record<string, unknown>): Promise<unknown> {
  const { invoke } = await import("@tauri-apps/api/core");
  try {
    return await invoke(command, args);
  } catch (err) {
    throw new BackendError(typeof err === "string" ? err : (err as Error).message);
  }
}

/** Run a whitelisted command and return its parsed output. */
export async function run<K extends CommandName>(name: K, params: Params = {}): Promise<CommandResults[K]> {
  const p = clean(params);
  const data = isTauri ? await viaTauri("run_command", { name, params: p }) : await viaBridge({ kind: "run", name, params: p });
  return data as CommandResults[K];
}

/** Launch a profile in its own long-running process; resolves once the browser is up. */
export async function launchProfile(params: { name: string; cdp_port?: number; url?: string }): Promise<{ pid: number }> {
  const p = clean(params);
  const data = isTauri
    ? await viaTauri("spawn_command", { name: "profiles.launch", params: p })
    : await viaBridge({ kind: "spawn", name: "profiles.launch", params: p });
  return data as { pid: number };
}

/** Ask the user for a save location (Tauri) — returns null in the web dev build. */
export async function pickSavePath(defaultName: string): Promise<string | null> {
  if (!isTauri) return null;
  const { save } = await import("@tauri-apps/plugin-dialog");
  return await save({ defaultPath: defaultName, filters: [{ name: "EnigmaBrowser profile", extensions: ["json"] }] });
}

const EXTERNAL_ALLOWED = [/^https:\/\/enigmaproxy\.net(\/|$)/, /^https:\/\/github\.com\//];

/** Open an allow-listed URL in the system browser. */
export async function openExternal(url: string): Promise<void> {
  if (!EXTERNAL_ALLOWED.some((re) => re.test(url))) throw new BackendError("link not allowed");
  if (isTauri) {
    const { openUrl } = await import("@tauri-apps/plugin-opener");
    await openUrl(url);
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}
