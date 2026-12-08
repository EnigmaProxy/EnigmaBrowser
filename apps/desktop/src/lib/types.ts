// Shapes of the JSON documents printed by the `enigmabrowser` CLI (`--json`).

export interface Viewport { width: number; height: number }

export interface ProfileSettings {
  headless: boolean;
  locale: string | null;
  timezone_id: string | null;
  viewport: Viewport | null;
  webrtc_policy: WebRtcPolicy;
  block_third_party_cookies: boolean;
  do_not_track: boolean;
  permissions: string[];
  args: string[];
  start_url: string | null;
  match_proxy_location: boolean;
  /** null = the app default; "chrome-for-testing"; or an installed browser id ("edge", "brave", ...). */
  browser: string | null;
}

/** `enigmabrowser proxy locate --json`: where a proxy exits and the matching settings. */
export interface ExitLocation {
  ip: string;
  country_code: string;
  country: string | null;
  region: string | null;
  city: string | null;
  latitude: number | null;
  longitude: number | null;
  time_zones: string[];
  languages: string[];
  locale: string | null;
  timezone_id: string | null;
  notes: string[];
  endpoint: string;
}

export type WebRtcPolicy =
  | "auto" | "default" | "default_public_and_private_interfaces" | "default_public_interface_only" | "disable_non_proxied_udp";

export interface Profile {
  id: string;
  name: string;
  folder: string;
  tags: string[];
  notes: string;
  proxy_id: string | null;
  settings: ProfileSettings;
  created_at: string;
  updated_at: string;
  last_launched_at: string | null;
  running?: boolean;
}

export interface ProxyRecord {
  id: string;
  name: string;
  scheme: "http" | "https" | "socks5";
  host: string;
  port: number;
  server: string;
  username: string | null;
  has_password: boolean;
  provider: string | null;
  provider_meta: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ProcessUsage { pid: number; processes: number; rss_bytes: number; cpu_seconds: number }

export interface Session {
  profile_id: string;
  name: string;
  run_id: string;
  started_at: string;
  headless: boolean;
  owner_pid: number;
  browser_pid: number | null;
  usage: ProcessUsage | null;
}

export interface ActivityEntry {
  id: number;
  ts: string;
  level: "debug" | "info" | "warning" | "error";
  category: string;
  message: string;
  profile_id: string | null;
  source: string;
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
  default?: boolean;
}

/** A Chromium-based browser installed on this computer (`browsers system`). */
export interface SystemBrowser {
  id: string;
  name: string;
  path: string;
  version: string | null;
  notes: string[];
  in_use: boolean;
}

/** The browser launches use: an installed one, any other path, or the managed runtime. */
export interface ActiveBrowser {
  kind: "system" | "custom" | "managed";
  source: "environment" | "config" | "default";
  path: string;
  exists: boolean;
  id: string | null;
  name: string | null;
  version: string | null;
}

export interface VersionInfo {
  sdk: string;
  home: string;
  browser: Installation | null;
  executable_override: string | null;
  active_browser: ActiveBrowser | null;
  playwright: string | null;
}

export type CheckStatus = "pass" | "fail" | "warn" | "skip" | "error";

export interface CheckResult {
  id: string;
  title: string;
  status: CheckStatus;
  summary: string;
  data: Record<string, unknown>;
  duration_ms: number;
  external: boolean;
}

export interface DiagnosticsReport {
  started_at: string;
  environment: Record<string, unknown>;
  ok: boolean;
  results: CheckResult[];
}

/** A Customer API package as the CLI prints it (credentials removed). Detail fields come from `enigmaproxy.package`. */
/** An entry of the EnigmaProxy locations lists (`enigmaproxy locations --json`). */
export interface Location {
  /** The value to send as country/state/city. */
  code: string;
  name: string;
  /** Readable name ("new+york" -> "New York"). */
  label: string;
}

export interface CustomerPackage {
  id: string;
  product: string | null;
  created_at: string | null;
  username: string | null;
  has_password: boolean;
  /** ISP: fixed IPs listed in the package; used as they are, never generated. */
  assigned_ips?: boolean;
  /** From the package details; "unknown" for a plain list entry. */
  status?: "active" | "expired" | "used_up" | "unknown";
  status_reason?: string | null;
  /** Set when `packages --details` could not load this package's details. */
  details_error?: string;
  plan_id?: string | null;
  used_bandwidth?: number | null;
  remaining_bandwidth?: number | null;
  bandwidth_used_fraction?: number | null;
  active?: boolean | null;
  start_date?: string | null;
  end_date?: string | null;
  proxies?: string[];
  unparsed_proxies?: number;
  /** SOCKS5 port of the assigned IPs (ISP), when the API reports one. */
  socks5_port?: number | null;
  connection?: { hostname: string | null; port_http: number | null; port_socks: number | null } | null;
}

export interface GeneratedProxies {
  package_id: string | null;
  product: string | null;
  format: string;
  count: number;
  /** Proxy URLs; passwords are "***" unless show_passwords was set. */
  proxies: string[];
  saved: string[];
}

export interface AppConfig {
  release_source: string;
  channel: "Stable" | "Beta" | "Dev" | "Canary";
  manifest_url: string | null;
  manifest_public_key: string | null;
  executable_path: string | null;
  auto_install: boolean;
  log_level: string;
  diagnostics: { ip_endpoints: string[]; ipv4_probe: string; ipv6_probe: string; stun_servers: string[] };
}

export interface StopResult { profile_id: string; action: "stopped" | "not_running"; graceful?: boolean; terminated_processes?: number }
export interface CleanupEntry { run_id: string; action: string; browser_pid: number | null; terminated_processes: number }
export interface UpdateResult { version: string; updated: boolean; removed: string[] }
export interface ProfileExport { format: string; version: number; profile: Record<string, unknown>; proxy: Record<string, unknown> | null }
