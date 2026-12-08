/** Chromium switch and preference hardening (mirrors the Python SDK; see docs/reference/browser-flags.md). */
import { mkdirSync, readFileSync, renameSync, writeFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import { randomBytes } from "node:crypto";
import { ConfigurationError } from "./errors.js";
import type { ProxyConfig } from "./proxy.js";

export const WEBRTC_POLICIES = [
  "default",
  "default_public_and_private_interfaces",
  "default_public_interface_only",
  "disable_non_proxied_udp",
] as const;
export type WebRtcPolicy = (typeof WEBRTC_POLICIES)[number];

const INSECURE_SWITCHES = new Set([
  "--no-sandbox",
  "--disable-setuid-sandbox",
  "--disable-web-security",
  "--ignore-certificate-errors",
  "--ignore-certificate-errors-spki-list",
  "--allow-running-insecure-content",
  "--disable-site-isolation-trials",
  "--remote-debugging-address",
  "--remote-allow-origins",
  "--user-data-dir",
]);

export const BASE_PRIVACY_ARGS = [
  "--no-pings",
  "--disable-domain-reliability",
  "--no-first-run",
  "--no-default-browser-check",
  // No browser-initiated background traffic (see docs/reference/browser-flags.md).
  "--disable-background-networking",
  "--disable-component-update",
  "--disable-sync",
];

/**
 * Chromium features that contact Google services on startup even with the switches above. Playwright
 * disables these itself; Puppeteer does not, so the Puppeteer launcher passes them (Puppeteer merges
 * --disable-features values, Playwright does not, so they are not added to the Playwright launch).
 */
export const BACKGROUND_TRAFFIC_FEATURES = [
  "OptimizationHints", // optimization guide downloads
  "NetworkTimeServiceQuerying", // clients2.google.com/time queries
  "AimEnabled", // AI Mode eligibility requests to www.google.com
  "PreconnectToSearch", // preconnects to the default search engine
];

export function resolveWebRtcPolicy(policy: "auto" | WebRtcPolicy, proxy: ProxyConfig | undefined): WebRtcPolicy {
  if (policy === "auto") return proxy ? "disable_non_proxied_udp" : "default_public_interface_only";
  if (!(WEBRTC_POLICIES as readonly string[]).includes(policy)) {
    throw new ConfigurationError(`invalid webrtcPolicy ${JSON.stringify(policy)}`);
  }
  return policy;
}

export function validateUserArgs(args: readonly string[], allowInsecure = false): string[] {
  return args.map((arg) => {
    if (typeof arg !== "string" || !arg.startsWith("--")) {
      throw new ConfigurationError(`browser arguments must be '--switch[=value]' strings, got ${JSON.stringify(arg)}`);
    }
    const name = arg.split("=", 1)[0]!.trim().toLowerCase();
    if (name === "--user-data-dir") throw new ConfigurationError("use userDataDir instead of passing --user-data-dir");
    if (INSECURE_SWITCHES.has(name) && !allowInsecure) {
      throw new ConfigurationError(`${name} disables a browser security control and is rejected by default`, {
        hint: "pass allowInsecureArgs: true only for isolated, trusted test environments",
      });
    }
    return arg;
  });
}

export interface BuildArgsOptions {
  proxy?: ProxyConfig;
  webrtcPolicy?: "auto" | WebRtcPolicy;
  blockLocalDns?: boolean;
  extraArgs?: readonly string[];
  allowInsecureArgs?: boolean;
}

export function buildArgs(options: BuildArgsOptions): string[] {
  const { proxy } = options;
  const args = [...BASE_PRIVACY_ARGS];
  args.push(`--force-webrtc-ip-handling-policy=${resolveWebRtcPolicy(options.webrtcPolicy ?? "auto", proxy)}`);
  const blockDns = options.blockLocalDns ?? proxy !== undefined;
  if (blockDns) {
    if (!proxy) throw new ConfigurationError("blockLocalDns requires a proxy (all name resolution would fail)");
    const excludes = [...new Set([proxy.host, "localhost", "127.0.0.1", "[::1]"])].sort();
    args.push(`--host-resolver-rules=MAP * ~NOTFOUND , ${excludes.map((h) => `EXCLUDE ${h}`).join(" , ")}`);
  }
  args.push(...validateUserArgs(options.extraArgs ?? [], options.allowInsecureArgs).map(withBackgroundFeatures));
  return args;
}

/**
 * A caller's own --disable-features replaces earlier values of the switch, so the background-traffic
 * features are merged into it to keep them disabled.
 */
function withBackgroundFeatures(arg: string): string {
  if (!arg.toLowerCase().startsWith("--disable-features=")) return arg;
  const features = arg.slice("--disable-features=".length).split(",").map((f) => f.trim()).filter(Boolean);
  return `--disable-features=${[...new Set([...features, ...BACKGROUND_TRAFFIC_FEATURES])].join(",")}`;
}

export function privacyPreferences(opts: { blockThirdPartyCookies?: boolean; doNotTrack?: boolean; webrtcPolicy?: WebRtcPolicy }) {
  const prefs: Record<string, unknown> = {
    profile: { cookie_controls_mode: opts.blockThirdPartyCookies === false ? 0 : 1 },
    enable_do_not_track: opts.doNotTrack !== false,
    credentials_enable_service: false,
  };
  if (opts.webrtcPolicy) prefs.webrtc = { ip_handling_policy: opts.webrtcPolicy };
  return prefs;
}

function deepMerge(base: Record<string, unknown>, update: Record<string, unknown>): Record<string, unknown> {
  for (const [key, value] of Object.entries(update)) {
    const current = base[key];
    if (value && typeof value === "object" && !Array.isArray(value) && current && typeof current === "object" && !Array.isArray(current)) {
      deepMerge(current as Record<string, unknown>, value as Record<string, unknown>);
    } else {
      base[key] = value;
    }
  }
  return base;
}

/** Merge prefs into `<userDataDir>/Default/Preferences` atomically. */
export function writePreferences(userDataDir: string, prefs: Record<string, unknown>): string {
  const dir = join(userDataDir, "Default");
  mkdirSync(dir, { recursive: true });
  const file = join(dir, "Preferences");
  let current: Record<string, unknown> = {};
  if (existsSync(file)) {
    try {
      const parsed = JSON.parse(readFileSync(file, "utf8"));
      if (parsed && typeof parsed === "object") current = parsed;
    } catch {
      current = {};
    }
  }
  const tmp = join(dir, `.prefs-${randomBytes(6).toString("hex")}`);
  writeFileSync(tmp, JSON.stringify(deepMerge(current, prefs)));
  renameSync(tmp, file);
  return file;
}
