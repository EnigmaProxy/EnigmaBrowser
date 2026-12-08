/**
 * EnigmaProxy integration (https://enigmaproxy.net/?tracking=enigmabrowser).
 *
 * Gateway builder: implements the published username targeting syntax
 * (spec/enigmaproxy/gateways.json). Customer API: only the documented endpoints.
 * listPackages/getPackage/generateProxies return the JSON as received; packages/package/generate
 * return typed views read from the fields the live API returned (the schemas are not documented).
 * ISP packages have fixed IPs: assignedProxies returns them and generate refuses them.
 */
import { randomInt } from "node:crypto";
import spec from "./data/gateways.json" with { type: "json" };
import { EnigmaBrowserError, ProxyError } from "./errors.js";
import { ProxyConfig, type ProxyScheme } from "./proxy.js";
import { VERSION } from "./version.js";

export class ProviderError extends EnigmaBrowserError {
  override readonly code: string = "provider_error";
}
export class ProviderAuthError extends ProviderError {
  override readonly code = "provider_auth_error";
}

export type EnigmaProduct = keyof typeof spec.products;

export interface GatewayOptions {
  product: EnigmaProduct;
  username: string;
  password: string;
  protocol?: "http" | "socks5";
  country?: string;
  region?: string;
  city?: string;
  /** Sticky session id; "auto" generates one in the documented format. */
  session?: string;
  sessionMinutes?: number;
}

interface FieldRule {
  key: string;
  case?: "upper" | "lower" | "preserve";
}
interface SessionRule {
  key: string;
  charset: "digits" | "alnum";
  length: number;
}
interface TtlRule {
  key: string;
  suffix: string;
  max_minutes: number | null;
}
interface Targeting {
  separator: string;
  key_value_separator: string;
  country?: FieldRule;
  region?: FieldRule;
  city?: FieldRule;
  session?: SessionRule;
  session_ttl?: TtlRule;
}
interface Product {
  label: string;
  host: string | null;
  ports: Partial<Record<"http" | "socks5", number>>;
  assigned?: boolean;
  targeting: Targeting | null;
}

// Same charset as the locations endpoints' codes (e.g. "new+york"); ':' and '@' would break the username.
const VALUE_RE = /^[A-Za-z0-9][A-Za-z0-9_.+(),/-]{0,63}$/;

export const REFERRAL_URL = "https://enigmaproxy.net/?tracking=enigmabrowser";

export function products(): Record<string, Product> {
  return spec.products as unknown as Record<string, Product>;
}

function sessionId(rule: SessionRule): string {
  const alphabet = rule.charset === "digits" ? "0123456789" : "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
  return Array.from({ length: rule.length }, () => alphabet[randomInt(alphabet.length)]).join("");
}

export function buildGatewayProxy(o: GatewayOptions): ProxyConfig {
  const prod = products()[o.product];
  if (!prod) throw new ProxyError(`unknown EnigmaProxy product ${o.product}`);
  if (prod.assigned || !prod.targeting) {
    throw new ProxyError(`${prod.label} proxies use the host/port assigned to your order`, {
      hint: "copy the HOST:PORT:USERNAME:PASSWORD line from your EnigmaProxy dashboard",
    });
  }
  const protocol = o.protocol ?? "http";
  const port = prod.ports[protocol];
  if (!port) throw new ProxyError(`${prod.label} does not document a ${protocol} port`);
  if (!o.username || !o.password) throw new ProxyError("gateway username and password are required");
  const t = prod.targeting;
  const segments: string[] = [];
  const add = (name: "country" | "region" | "city", value?: string) => {
    if (!value) return;
    const rule = t[name];
    if (!rule) throw new ProxyError(`${prod.label} does not support ${name} targeting`);
    if (!VALUE_RE.test(value)) throw new ProxyError(`invalid ${name} value ${JSON.stringify(value)}: use a code from the locations lists`);
    const v = rule.case === "upper" ? value.toUpperCase() : rule.case === "lower" ? value.toLowerCase() : value;
    segments.push(`${rule.key}${t.key_value_separator}${v}`);
  };
  if ((o.region || o.city) && !o.country && t.country) throw new ProxyError("region/city targeting requires a country");
  add("country", o.country);
  add("region", o.region);
  add("city", o.city);
  if (o.session !== undefined || o.sessionMinutes !== undefined) {
    const rule = t.session;
    if (!rule) throw new ProxyError(`${prod.label} does not support sticky sessions`);
    const sid = !o.session || o.session === "auto" ? sessionId(rule) : o.session;
    const valid = rule.charset === "digits" ? /^\d+$/.test(sid) : /^[A-Za-z0-9]+$/.test(sid);
    if (sid.length !== rule.length || !valid) throw new ProxyError(`session id must be ${rule.length} ${rule.charset} characters`);
    segments.push(`${rule.key}${t.key_value_separator}${sid}`);
    if (o.sessionMinutes !== undefined) {
      const ttl = t.session_ttl;
      if (!ttl) throw new ProxyError(`${prod.label} does not document a session lifetime parameter`);
      if (o.sessionMinutes < 1 || (ttl.max_minutes && o.sessionMinutes > ttl.max_minutes)) {
        throw new ProxyError(`session lifetime must be between 1 and ${ttl.max_minutes ?? "the plan limit"} minutes`);
      }
      segments.push(`${ttl.key}${t.key_value_separator}${Math.floor(o.sessionMinutes)}${ttl.suffix}`);
    }
  }
  return new ProxyConfig(protocol as ProxyScheme, prod.host!, port, [o.username, ...segments].join(t.separator), o.password);
}

// ------------------------------------------------------------------ Customer API

const generateSpec = spec.api.generate;
const COUNTRY_RE = /^[A-Za-z]{2}$/;
// Location codes as the locations endpoints return them ("new+york", "brake+(unterweser)", "BeverlyHills").
const LOCATION_RE = /^[A-Za-z0-9][A-Za-z0-9_.+(),/-]{0,63}$/;
const LIFETIME_RE = /^[A-Za-z0-9]{1,16}$/;
const PACKAGE_ID_RE = /^[A-Za-z0-9_-]{1,128}$/;

/** Line formats the API can generate (its own validation list). */
export type ProxyLineFormat =
  | "host:port:username:password"
  | "username:password@host:port"
  | "host:port@username:password"
  | "username:password:host:port"
  | "host:port:username:password:type";

export const PROXY_LINE_FORMATS = generateSpec.formats as ProxyLineFormat[];
export const DEFAULT_PROXY_LINE_FORMAT: ProxyLineFormat = "host:port:username:password";

export interface GenerateOptions {
  protocol?: "http" | "socks5";
  format?: ProxyLineFormat;
  /** 1-100. */
  quantity?: number;
  country?: string;
  state?: string;
  city?: string;
  session?: boolean;
  /** Sticky session length in minutes (sent as sessionTime); needs session: true. */
  sessionTime?: number;
  /** Sent as is; the effect is not documented. */
  lifetime?: string;
  fastMode?: boolean;
  /** Sent as is; the effect is not documented. */
  http3?: boolean;
}

/** Validate options and build the POST /api/customer/proxy body. Throws before any request is made. */
export function buildGeneratePayload(packageId: string, o: GenerateOptions = {}): Record<string, unknown> {
  if (!PACKAGE_ID_RE.test(packageId)) throw new ProviderError(`invalid package id ${JSON.stringify(packageId)}`);
  const protocol = o.protocol ?? "http";
  if (!generateSpec.protocols.includes(protocol)) throw new ProviderError(`protocol must be one of ${generateSpec.protocols.join(", ")}`);
  const format = o.format ?? DEFAULT_PROXY_LINE_FORMAT;
  if (!PROXY_LINE_FORMATS.includes(format)) throw new ProviderError(`format must be one of: ${PROXY_LINE_FORMATS.join("; ")}`);
  const qty = o.quantity ?? 1;
  const { min, max } = generateSpec.qty;
  if (!Number.isInteger(qty) || qty < min || qty > max) throw new ProviderError(`quantity must be between ${min} and ${max}`);
  const body: Record<string, unknown> = { packageId, protocol, format, qty, session: Boolean(o.session) };
  if (o.country !== undefined) {
    if (!COUNTRY_RE.test(o.country)) throw new ProviderError("country must be a two-letter ISO code");
    body.country = o.country.toLowerCase();
  }
  for (const name of ["state", "city"] as const) {
    const value = o[name];
    if (value === undefined) continue;
    if (o.country === undefined) throw new ProviderError(`${name} targeting needs a country`);
    if (!LOCATION_RE.test(value)) throw new ProviderError(`invalid ${name} ${JSON.stringify(value)}: use a code from the locations lists`);
    body[name] = value;
  }
  if (o.sessionTime !== undefined) {
    if (!o.session) throw new ProviderError("sessionTime needs session: true");
    if (!Number.isInteger(o.sessionTime) || o.sessionTime < 1 || o.sessionTime > 1440) throw new ProviderError("sessionTime must be between 1 and 1440 minutes");
    body.sessionTime = o.sessionTime;
  }
  if (o.lifetime !== undefined) {
    if (!LIFETIME_RE.test(o.lifetime)) throw new ProviderError("lifetime must be 1-16 letters or digits");
    body.lifetime = o.lifetime;
  }
  if (o.fastMode) body.fastMode = true;
  if (o.http3) body.http3 = true;
  return body;
}

function splitOnce(text: string, sep: string, fromRight = false): [string, string] {
  const i = fromRight ? text.lastIndexOf(sep) : text.indexOf(sep);
  if (i < 0) throw new ProviderError("separator missing");
  return [text.slice(0, i), text.slice(i + sep.length)];
}

/** Parse one generated line in the given format. A `socks5://` prefix (used by the API for SOCKS5) sets the scheme. */
export function parseProxyLine(line: string, format: ProxyLineFormat = DEFAULT_PROXY_LINE_FORMAT, protocol: ProxyScheme = "http"): ProxyConfig {
  let text = line.trim();
  let scheme: ProxyScheme = protocol;
  const prefix = /^(https?|socks5h?):\/\//i.exec(text);
  if (prefix) {
    const p = prefix[1]!.toLowerCase();
    scheme = (p.startsWith("socks") ? "socks5" : p) as ProxyScheme;
    text = text.slice(prefix[0].length);
  }
  try {
    let host: string, port: string, username: string, password: string;
    switch (format) {
      case "host:port:username:password":
      case "host:port:username:password:type": {
        const parts = text.split(":");
        if (parts.length < 4) throw new ProviderError("too few fields");
        [host, port, username] = parts as [string, string, string];
        const rest = parts.slice(3);
        password = (format.endsWith(":type") ? rest.slice(0, -1) : rest).join(":");
        if (format.endsWith(":type") && rest.length < 2) throw new ProviderError("type missing");
        break;
      }
      case "username:password@host:port": {
        const [creds, hostport] = splitOnce(text, "@", true);
        [username, password] = splitOnce(creds, ":");
        [host, port] = splitOnce(hostport, ":", true);
        break;
      }
      case "host:port@username:password": {
        const [hostport, creds] = splitOnce(text, "@");
        [host, port] = splitOnce(hostport, ":", true);
        [username, password] = splitOnce(creds, ":");
        break;
      }
      case "username:password:host:port": {
        const [rest, p] = splitOnce(text, ":", true);
        const [creds, h] = splitOnce(rest, ":", true);
        [username, password] = splitOnce(creds, ":");
        host = h;
        port = p;
        break;
      }
      default:
        throw new ProviderError(`unknown proxy format ${JSON.stringify(format)}`);
    }
    if (!/^\d+$/.test(port)) throw new ProviderError("bad port");
    return new ProxyConfig(scheme, host, Number(port), username || undefined, password || undefined);
  } catch (err) {
    if (err instanceof ProviderError && err.message.startsWith("unknown proxy format")) throw err;
    throw new ProviderError(`generated proxy line does not match format ${JSON.stringify(format)}`, { cause: err });
  }
}

/** The inverse of parseProxyLine (used by tests). */
export function formatProxyLine(proxy: ProxyConfig, format: ProxyLineFormat = DEFAULT_PROXY_LINE_FORMAT, kind = "rotating"): string {
  const { host: h, port: p } = proxy;
  const u = proxy.username ?? "";
  const pw = proxy.password ?? "";
  const lines: Record<ProxyLineFormat, string> = {
    "host:port:username:password": `${h}:${p}:${u}:${pw}`,
    "username:password@host:port": `${u}:${pw}@${h}:${p}`,
    "host:port@username:password": `${h}:${p}@${u}:${pw}`,
    "username:password:host:port": `${u}:${pw}:${h}:${p}`,
    "host:port:username:password:type": `${h}:${p}:${u}:${pw}:${kind}`,
  };
  const line = lines[format];
  if (line === undefined) throw new ProviderError(`unknown proxy format ${JSON.stringify(format)}`);
  return (proxy.scheme === "socks5" ? "socks5://" : "") + line;
}

export interface PackageConnection {
  hostname: string | null;
  portHttp: number | null;
  portSocks: number | null;
}

/**
 * A customer package, read from the fields the live API returned (the schema is not documented).
 * List entries fill the summary fields; getPackage also fills the details (`detailed: true`).
 * `password` and `proxies` carry credentials: use toSafeJSON() for output.
 */
export interface CustomerPackage {
  id: string;
  product: string | null;
  createdAt: string | null;
  username: string | null;
  password: string | null;
  detailed: boolean;
  planId: string | null;
  usedBandwidth: number | null;
  remainingBandwidth: number | null;
  /** null when the API does not report it. */
  active: boolean | null;
  startDate: string | null;
  endDate: string | null;
  proxies: ProxyConfig[];
  unparsedProxies: number;
  connection: PackageConnection | null;
  raw: unknown;
}

const str = (v: unknown): string | null => (typeof v === "string" && v !== "") || typeof v === "number" ? String(v) : null;
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const int = (v: unknown): number | null => (Number.isInteger(v) ? (v as number) : null);

export function parsePackage(data: unknown): CustomerPackage {
  if (!data || typeof data !== "object" || Array.isArray(data)) throw new ProviderError("unexpected package object in the API response");
  const d = data as Record<string, unknown>;
  const id = str(d.packageId) ?? str(d.id);
  if (id === null) throw new ProviderError("package object without an id in the API response");
  const proxies: ProxyConfig[] = [];
  let unparsed = 0;
  if (Array.isArray(d.proxyList)) {
    for (const line of d.proxyList) {
      try {
        if (typeof line !== "string") throw new ProviderError("not a line");
        proxies.push(parseProxyLine(line));
      } catch {
        unparsed += 1;
      }
    }
  }
  const c = d.connection && typeof d.connection === "object" ? (d.connection as Record<string, unknown>) : null;
  return {
    id, product: str(d.product), createdAt: str(d.createdAt) ?? str(d.created_at), username: str(d.username),
    password: str(d.password), detailed: "packageId" in d, planId: str(d.planId),
    usedBandwidth: num(d.usedBandwidth), remainingBandwidth: num(d.remainingBandwidth),
    active: typeof d.inactive === "boolean" ? !d.inactive : null,
    startDate: str(d.startDate), endDate: str(d.endDate), proxies, unparsedProxies: unparsed,
    connection: c ? { hostname: str(c.hostname), portHttp: int(c.port_http), portSocks: int(c.port_socks) } : null,
    raw: data,
  };
}

export function parsePackages(payload: unknown): CustomerPackage[] {
  const list = payload && typeof payload === "object" && !Array.isArray(payload) ? (payload as { packages?: unknown }).packages : payload;
  if (!Array.isArray(list)) throw new ProviderError("the packages response is not a list");
  return list.map(parsePackage);
}

/** A package without credentials, safe to print or log. */
export function packageToSafeJSON(p: CustomerPackage): Record<string, unknown> {
  const out: Record<string, unknown> = { id: p.id, product: p.product, createdAt: p.createdAt, username: p.username, hasPassword: p.password !== null };
  if (p.detailed) {
    Object.assign(out, {
      planId: p.planId, usedBandwidth: p.usedBandwidth, remainingBandwidth: p.remainingBandwidth, active: p.active,
      status: packageStatus(p).state, statusReason: packageStatus(p).reason, socks5Port: socks5Port(p),
      startDate: p.startDate, endDate: p.endDate, proxies: p.proxies.map((x) => x.redacted()), unparsedProxies: p.unparsedProxies,
      connection: p.connection,
    });
  }
  return out;
}

// ------------------------------------------------------------------ status and assigned IPs (ISP)

/** Package products with fixed IPs listed in the package itself (ISP); they are never generated. */
export const ASSIGNED_IP_PRODUCTS: readonly string[] = spec.api.assigned_ips.package_products;

export function isAssignedIpProduct(packageProduct: string | null | undefined): boolean {
  return !!packageProduct && ASSIGNED_IP_PRODUCTS.includes(packageProduct);
}

export type PackageState = "active" | "expired" | "used_up" | "unknown";

/**
 * State of a package from its details: expired when the API marks it inactive, its end date has passed, or (ISP)
 * no IP is assigned any more; used_up for a bandwidth package with nothing left; unknown without details.
 */
export function packageStatus(p: CustomerPackage, now: Date = new Date()): { state: PackageState; reason: string | null } {
  if (!p.detailed) return { state: "unknown", reason: "package details not loaded" };
  if (p.active === false) return { state: "expired", reason: "marked inactive by EnigmaProxy" };
  const end = p.endDate ? Date.parse(p.endDate) : NaN;
  if (Number.isFinite(end) && end <= now.getTime()) return { state: "expired", reason: `ended ${new Date(end).toISOString().slice(0, 10)}` };
  const assigned = isAssignedIpProduct(p.product);
  if (assigned && p.proxies.length === 0 && p.unparsedProxies === 0) return { state: "expired", reason: "no IPs assigned" };
  if (!assigned && p.remainingBandwidth !== null && p.remainingBandwidth <= 0) return { state: "used_up", reason: "no bandwidth left" };
  return { state: "active", reason: null };
}

/** SOCKS5 port of an ISP package's IPs, when the API reports one next to the HTTP port of its proxy list. */
export function socks5Port(p: CustomerPackage): number | null {
  const c = p.connection;
  if (!isAssignedIpProduct(p.product) || !c || c.portSocks === null || c.portHttp === null) return null;
  return p.proxies.every((x) => x.port === c.portHttp) ? c.portSocks : null;
}

/** The fixed IPs of an ISP package (from its details) as proxies for HTTP, or SOCKS5 on the reported port. */
export function assignedProxies(p: CustomerPackage, protocol: "http" | "socks5" = "http"): ProxyConfig[] {
  if (!isAssignedIpProduct(p.product)) {
    throw new ProviderError(`package ${p.id} (${p.product ?? "unknown product"}) has no assigned IPs`, { hint: "generate proxies from it instead" });
  }
  if (!p.detailed) throw new ProviderError(`package ${p.id}: load the package details first`);
  if (p.proxies.length === 0) {
    throw new ProviderError(`package ${p.id} has no IPs assigned`, { hint: "the plan has probably ended; renew it on enigmaproxy.net" });
  }
  let port: number | null = null;
  if (protocol === "socks5") {
    port = socks5Port(p);
    if (port === null) throw new ProviderError(`the API reports no SOCKS5 port for package ${p.id}`, { hint: "use HTTP" });
  }
  return p.proxies.map((x) => new ProxyConfig(protocol, x.host, port ?? x.port, x.username, x.password));
}

export interface GeneratedProxies {
  packageId: string;
  product: string | null;
  format: ProxyLineFormat;
  proxies: ProxyConfig[];
  raw: unknown;
}

// ------------------------------------------------------------------ locations

const locationSpec = spec.api.locations;
export type LocationProduct = "residential" | "budget_residential";
export type LocationKind = "countries" | "states" | "cities";
export const LOCATION_PRODUCTS = locationSpec.products as LocationProduct[];

export interface LocationTargeting {
  country: boolean;
  state: boolean;
  city: boolean;
}

/**
 * The locations product for a package's product ("residential_new" -> "residential"), or null when the package cannot
 * choose a location (EnigmaProxy ignores country/state/city for it).
 */
export function locationProductFor(packageProduct: string | null | undefined): LocationProduct | null {
  return ((locationSpec.package_products as Record<string, string>)[packageProduct ?? ""] as LocationProduct | undefined) ?? null;
}

export function targetingFor(packageProduct: string | null | undefined): LocationTargeting {
  const product = locationProductFor(packageProduct);
  return product ? { ...(locationSpec.targeting as Record<LocationProduct, LocationTargeting>)[product] } : { country: false, state: false, city: false };
}

/** Throws if the options ask for targeting the package's product cannot do. */
export function checkTargeting(packageProduct: string | null | undefined, o: Pick<GenerateOptions, "country" | "state" | "city">): void {
  const wanted = (["country", "state", "city"] as const).filter((k) => o[k]);
  if (!wanted.length) return;
  const support = targetingFor(packageProduct);
  if (!support.country && !support.state && !support.city) {
    throw new ProviderError(`${packageProduct ?? "this"} packages cannot choose a location; EnigmaProxy ignores ${wanted.join(", ")}`, {
      hint: "location targeting works with Residential and Budget Residential packages only",
    });
  }
  const unsupported = wanted.filter((k) => !support[k]);
  if (unsupported.length) throw new ProviderError(`this package does not support ${unsupported.join(" or ")} targeting`);
}

export interface Location {
  /** The value to send as country/state/city. */
  code: string;
  name: string;
  /** Readable name: Residential names are the code ("new+york"), shown as "New York". */
  label: string;
}

export function locationLabel(code: string, name: string): string {
  if (name !== code) return name;
  const text = name.replace(/\+/g, " ");
  return text === text.toLowerCase() ? text.split(" ").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ") : text;
}

export function parseLocations(payload: unknown): Location[] {
  if (!Array.isArray(payload)) throw new ProviderError("the locations response is not a list");
  const out: Location[] = [];
  for (const item of payload) {
    if (!item || typeof item !== "object") continue;
    const { code, name } = item as { code?: unknown; name?: unknown };
    if (typeof code !== "string" || !code) continue;
    const n = typeof name === "string" && name ? name : code;
    out.push({ code, name: n, label: locationLabel(code, n) });
  }
  return out;
}

const norm = (text: string) => text.replace(/[\s+_-]+/g, " ").trim().toLowerCase();

/** Find a location by code or name ("new york" -> "new+york", "Germany" -> "DE"); null when nothing matches. */
export function findLocation(value: string, locations: Location[]): Location | null {
  const wanted = value.trim();
  const exact = locations.find((l) => l.code.toLowerCase() === wanted.toLowerCase());
  if (exact) return exact;
  const n = norm(wanted);
  return locations.find((l) => [l.code, l.name, l.label].some((t) => norm(t) === n)) ?? null;
}

function validateLocationQuery(product: string, kind: string, country?: string, state?: string): void {
  if (!LOCATION_PRODUCTS.includes(product as LocationProduct)) {
    throw new ProviderError(`locations are available for ${LOCATION_PRODUCTS.join(", ")}, not ${JSON.stringify(product)}`);
  }
  if (!["countries", "states", "cities"].includes(kind)) throw new ProviderError(`unknown location list ${JSON.stringify(kind)}`);
  if (kind === "states" && !(locationSpec.targeting as Record<string, LocationTargeting>)[product]!.state) {
    throw new ProviderError("Budget Residential has no state targeting", { hint: "list its cities by country instead" });
  }
  if (kind !== "countries" && (!country || !COUNTRY_RE.test(country))) throw new ProviderError(`${kind} need a two-letter country code`);
  if (state !== undefined) {
    if (kind !== "cities") throw new ProviderError("state filters the city list only");
    if (!(locationSpec.targeting as Record<string, LocationTargeting>)[product]!.state) throw new ProviderError("Budget Residential has no states; list its cities by country");
    if (!LOCATION_RE.test(state)) throw new ProviderError(`invalid state ${JSON.stringify(state)}`);
  }
}

const LOCATION_TTL_MS = 15 * 60 * 1000;

/** Client for the documented EnigmaProxy Customer API. */
export class EnigmaProxyClient {
  readonly baseUrl: string;
  private readonly locationCache = new Map<string, { at: number; value: Location[] }>();

  constructor(private readonly apiKey: string = process.env.ENIGMAPROXY_API_KEY ?? "", baseUrl: string = spec.api.base_url) {
    const url = new URL(baseUrl);
    if (url.protocol !== "https:" && !["127.0.0.1", "localhost"].includes(url.hostname)) {
      throw new ProviderError("the EnigmaProxy API base URL must use HTTPS");
    }
    this.baseUrl = baseUrl.replace(/\/$/, "");
  }

  private async request(method: "GET" | "POST", path: string, body?: unknown): Promise<unknown> {
    if (!this.apiKey) {
      throw new ProviderAuthError("no EnigmaProxy API key configured", {
        hint: "create one at https://enigmaproxy.net/dashboard/customer-api and set ENIGMAPROXY_API_KEY",
      });
    }
    const headers: Record<string, string> = {
      Authorization: `Bearer ${this.apiKey}`,
      Accept: "application/json",
      "User-Agent": `EnigmaBrowser-JS/${VERSION}`,
    };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    let response: Response;
    try {
      response = await fetch(this.baseUrl + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    } catch (err) {
      throw new ProviderError(`cannot reach the EnigmaProxy API: ${(err as Error).message}`, { cause: err });
    }
    const text = await response.text();
    if (response.status === 401 || response.status === 403) {
      const message = errorMessage(text);
      throw new ProviderAuthError(`EnigmaProxy API rejected the API key (HTTP ${response.status}${message ? `: ${message}` : ""})`, {
        hint: "check the key at https://enigmaproxy.net/dashboard/customer-api",
      });
    }
    if (!response.ok) {
      throw new ProviderError(`EnigmaProxy API error HTTP ${response.status}: ${errorMessage(text) || "no details"}`, { details: { status: response.status } });
    }
    if (!text) return null;
    try {
      return JSON.parse(text);
    } catch {
      return text;
    }
  }

  /** Raw JSON as the API returns it (contains credentials). */
  listPackages(): Promise<unknown> {
    return this.request("GET", "/api/customer/packages");
  }

  /** Raw JSON as the API returns it (contains credentials). */
  getPackage(packageId: string): Promise<unknown> {
    if (!PACKAGE_ID_RE.test(packageId)) throw new ProviderError(`invalid package id ${JSON.stringify(packageId)}`);
    return this.request("GET", `/api/customer/packages/${encodeURIComponent(packageId)}`);
  }

  /** Raw JSON as the API returns it. Options are validated before the request. */
  generateProxies(packageId: string, o: GenerateOptions = {}): Promise<unknown> {
    return this.request("POST", "/api/customer/proxy", buildGeneratePayload(packageId, o));
  }

  async packages(): Promise<CustomerPackage[]> {
    return parsePackages(await this.listPackages());
  }

  async package(packageId: string): Promise<CustomerPackage> {
    return parsePackage(await this.getPackage(packageId));
  }

  /**
   * Every package with its details (status, end date, assigned IPs). A package whose details fail keeps its list
   * entry and carries the error, instead of failing the whole list; an authentication error still throws.
   */
  async packagesDetailed(concurrency = 6): Promise<{ package: CustomerPackage; error: string | null }[]> {
    const list = await this.packages();
    const out: { package: CustomerPackage; error: string | null }[] = new Array(list.length);
    let next = 0;
    const worker = async () => {
      while (next < list.length) {
        const i = next++;
        const summary = list[i]!;
        try {
          out[i] = { package: await this.package(summary.id), error: null };
        } catch (err) {
          if (err instanceof ProviderAuthError) throw err;
          out[i] = { package: summary, error: (err as Error).message };
        }
      }
    };
    await Promise.all(Array.from({ length: Math.max(1, Math.min(concurrency, list.length)) }, worker));
    return out;
  }

  /** The fixed IPs of an ISP package, for HTTP or SOCKS5 (same IPs, the SOCKS5 port the API reports). */
  async assignedProxies(packageId: string, protocol: "http" | "socks5" = "http"): Promise<GeneratedProxies> {
    const p = await this.package(packageId);
    return { packageId: p.id, product: p.product, format: DEFAULT_PROXY_LINE_FORMAT, proxies: assignedProxies(p, protocol), raw: null };
  }

  /** Countries, states or cities a Residential or Budget Residential package can target. Cached for 15 minutes. */
  async locations(kind: LocationKind, product: LocationProduct, o: { country?: string; state?: string } = {}): Promise<Location[]> {
    validateLocationQuery(product, kind, o.country, o.state);
    const query = new URLSearchParams();
    if (o.country) query.set("country_code", o.country.toUpperCase());
    if (o.state) query.set("state", o.state);
    // URLSearchParams writes "+" as %2B and spaces as "+", which the API reads the same way as the codes it returns.
    const qs = query.toString();
    const path = `/api/customer/${encodeURIComponent(product)}/${kind}${qs ? `?${qs}` : ""}`;
    const hit = this.locationCache.get(path);
    if (hit && Date.now() - hit.at < LOCATION_TTL_MS) return [...hit.value];
    const value = parseLocations(await this.request("GET", path));
    this.locationCache.set(path, { at: Date.now(), value });
    return [...value];
  }

  countries(product: LocationProduct): Promise<Location[]> {
    return this.locations("countries", product);
  }

  states(product: LocationProduct, country: string): Promise<Location[]> {
    return this.locations("states", product, { country });
  }

  cities(product: LocationProduct, country: string, state?: string): Promise<Location[]> {
    return this.locations("cities", product, { country, state });
  }

  async generate(packageId: string, o: GenerateOptions = {}): Promise<GeneratedProxies> {
    const raw = await this.generateProxies(packageId, o);
    const meta = raw && typeof raw === "object" && !Array.isArray(raw) ? (raw as Record<string, unknown>) : {};
    if (isAssignedIpProduct(str(meta.product))) {
      // The API answers ISP packages with resi.enigmaproxy.net gateway lines that are not the package's IPs.
      throw new ProviderError(`package ${str(meta.packageId) ?? packageId} is an ISP package: it has fixed IPs, and the generate endpoint does not return them`, {
        hint: "use client.assignedProxies(packageId) instead",
      });
    }
    const lines = Array.isArray(meta.proxies) ? meta.proxies : raw;
    if (!Array.isArray(lines) || !lines.every((x) => typeof x === "string")) {
      throw new ProviderError("the generate response does not contain a list of proxies");
    }
    const format = o.format ?? DEFAULT_PROXY_LINE_FORMAT;
    const proxies = (lines as string[]).filter((l) => l.trim()).map((l) => parseProxyLine(l, format, o.protocol ?? "http"));
    return { packageId: str(meta.packageId) ?? packageId, product: str(meta.product), format, proxies, raw };
  }
}

/** The API's error text: {"error": "...", "details": {field: [messages]}}, or the start of the body. */
function errorMessage(body: string): string {
  let data: unknown;
  try {
    data = JSON.parse(body);
  } catch {
    return body.trim().slice(0, 300);
  }
  if (!data || typeof data !== "object" || typeof (data as { error?: unknown }).error !== "string") return body.trim().slice(0, 300);
  const { error, details } = data as { error: string; details?: unknown };
  let message = error;
  if (details && typeof details === "object" && !Array.isArray(details)) {
    const parts = Object.entries(details).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join("; ") : String(v)}`);
    if (parts.length) message += ` (${parts.join(", ")})`;
  }
  return message.slice(0, 500);
}
