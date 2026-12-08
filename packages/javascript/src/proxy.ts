/**
 * Proxy parsing and validation. Accepts the same forms as the Python SDK:
 * URL (`http|https|socks5://user:pass@host:port`), provider colon form
 * (`host:port[:user:pass]`) and Playwright-style objects.
 */
import { isIPv6 } from "node:net";
import { ProxyError } from "./errors.js";

export type ProxyScheme = "http" | "https" | "socks5";

export interface ProxyOptions {
  server: string;
  username?: string;
  password?: string;
  bypass?: string;
}

export type ProxyInput = string | ProxyOptions | ProxyConfig;

const HOST_RE = /^[A-Za-z0-9.\-_]+$/;
const SCHEME_ALIASES: Record<string, ProxyScheme> = { socks5h: "socks5", socks: "socks5" };

export class ProxyConfig {
  constructor(
    readonly scheme: ProxyScheme,
    readonly host: string,
    readonly port: number,
    readonly username?: string,
    readonly password?: string,
    readonly bypass?: string,
  ) {
    if (!["http", "https", "socks5"].includes(scheme)) throw new ProxyError(`unsupported proxy scheme ${scheme}`);
    if (!host || (!isIPv6(host) && (host.length > 253 || !HOST_RE.test(host)))) {
      throw new ProxyError(`invalid proxy host ${JSON.stringify(host)}`);
    }
    if (!Number.isInteger(port) || port < 1 || port > 65535) throw new ProxyError(`invalid proxy port ${port}`);
    if (password !== undefined && username === undefined) throw new ProxyError("proxy password given without a username");
    for (const v of [username, password]) {
      if (v !== undefined && /[\r\n\0]/.test(v)) throw new ProxyError("proxy credentials must not contain control characters");
    }
    if (scheme === "socks5" && username !== undefined) {
      if (Buffer.byteLength(username) > 255 || Buffer.byteLength(password ?? "") > 255) {
        throw new ProxyError("SOCKS5 credentials are limited to 255 bytes each (RFC 1929)");
      }
    }
  }

  get hostForUrl(): string {
    return isIPv6(this.host) ? `[${this.host}]` : this.host;
  }

  /** Server URL without credentials (safe to log). */
  get server(): string {
    return `${this.scheme}://${this.hostForUrl}:${this.port}`;
  }

  get hasAuth(): boolean {
    return this.username !== undefined;
  }

  /** Chromium cannot authenticate to SOCKS5 proxies; such proxies go through the local bridge. */
  get requiresBridge(): boolean {
    return this.scheme === "socks5" && this.hasAuth;
  }

  redacted(): string {
    return this.hasAuth ? `${this.scheme}://${encodeURIComponent(this.username!)}:***@${this.hostForUrl}:${this.port}` : this.server;
  }

  toPlaywright(): ProxyOptions {
    const out: ProxyOptions = { server: this.server };
    if (this.username !== undefined) {
      out.username = this.username;
      out.password = this.password ?? "";
    }
    if (this.bypass) out.bypass = this.bypass;
    return out;
  }

  toJSON(): Record<string, unknown> {
    return { scheme: this.scheme, host: this.host, port: this.port, username: this.username, bypass: this.bypass };
  }

  /** Never print the password. */
  toString(): string {
    return this.redacted();
  }
}

function parsePort(raw: string): number {
  if (!/^\d+$/.test(raw)) throw new ProxyError(`invalid proxy port ${JSON.stringify(raw)}`);
  return Number(raw);
}

function parseUrl(value: string): ProxyConfig {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new ProxyError(`invalid proxy URL ${JSON.stringify(value.replace(/\/\/[^@]*@/, "//***@"))}`);
  }
  const rawScheme = url.protocol.replace(/:$/, "").toLowerCase();
  const scheme = (SCHEME_ALIASES[rawScheme] ?? rawScheme) as ProxyScheme;
  if ((url.pathname && url.pathname !== "/") || url.search || url.hash) {
    throw new ProxyError("proxy URL must not contain a path, query or fragment");
  }
  // WHATWG URL drops default ports for special schemes; require an explicit port in the source text.
  const explicitPort = url.port || (/:(\d+)\/?$/.exec(value)?.[1] ?? "");
  if (!explicitPort) throw new ProxyError("proxy URL must include an explicit port");
  const host = url.hostname.replace(/^\[|\]$/g, "");
  const username = url.username ? decodeURIComponent(url.username) : undefined;
  const password = url.password ? decodeURIComponent(url.password) : undefined;
  return new ProxyConfig(scheme, host, parsePort(explicitPort), username, password);
}

function parseColon(value: string): ProxyConfig {
  const parts = value.split(":");
  if (parts.length === 2) return new ProxyConfig("http", parts[0]!, parsePort(parts[1]!));
  if (parts.length >= 4) {
    return new ProxyConfig("http", parts[0]!, parsePort(parts[1]!), parts[2]!, parts.slice(3).join(":"));
  }
  throw new ProxyError("expected host:port or host:port:username:password");
}

export function parseProxy(value: ProxyInput): ProxyConfig {
  if (value instanceof ProxyConfig) return value;
  if (typeof value === "object" && value !== null) {
    if (typeof value.server !== "string" || !value.server) throw new ProxyError("proxy object requires a 'server' string");
    const base = parseProxy(value.server);
    const username = value.username !== undefined ? value.username || undefined : base.username;
    const password = username === undefined ? undefined : value.password ?? base.password;
    return new ProxyConfig(base.scheme, base.host, base.port, username, password, value.bypass || undefined);
  }
  if (typeof value !== "string") throw new ProxyError("unsupported proxy value");
  const text = value.trim();
  if (!text) throw new ProxyError("proxy value is empty");
  if (/\s/.test(text)) throw new ProxyError("proxy value must not contain whitespace");
  if (text.includes("://")) return parseUrl(text);
  if (text.startsWith("[") || text.includes("@")) return parseUrl(`http://${text}`);
  return parseColon(text);
}
