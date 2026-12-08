// Parse a pasted proxy string into the Add-proxy form fields. Mirrors the accepted forms of the SDKs' parse_proxy:
//   host:port · host:port:username:password (the format EnigmaProxy hands out) · scheme://[user[:pass]@]host:port
// Only used to fill the form: the password still travels to the CLI on stdin, never in argv.

export type ProxyScheme = "http" | "https" | "socks5";

export interface ParsedProxy {
  scheme: ProxyScheme;
  host: string;
  port: string;
  username: string;
  password: string;
}

const SCHEMES: Record<string, ProxyScheme> = { http: "http", https: "https", socks5: "socks5", socks5h: "socks5", socks: "socks5" };

function validPort(port: string): boolean {
  const n = Number(port);
  return /^\d+$/.test(port) && n > 0 && n < 65536;
}

function validHost(host: string): boolean {
  return host.length > 0 && !host.startsWith("-") && /^[A-Za-z0-9.:[\]-]+$/.test(host);
}

function decode(part: string): string | null {
  try {
    return decodeURIComponent(part);
  } catch {
    return null;
  }
}

/** Returns the parsed fields, or null when the text is not a proxy string. */
export function parseProxyString(input: string): ParsedProxy | null {
  const text = input.trim();
  if (!text || /\s/.test(text)) return null;

  if (text.includes("://") || text.includes("@")) {
    const match = /^(?:([A-Za-z0-9]+):\/\/)?(?:([^:@/]*)(?::([^@/]*))?@)?(\[[0-9A-Fa-f:.]+\]|[^:/@]+):(\d+)\/?$/.exec(text);
    if (!match) return null;
    const [, rawScheme = "http", rawUser = "", rawPass = "", host = "", port = ""] = match;
    const scheme = SCHEMES[rawScheme.toLowerCase()];
    const username = decode(rawUser);
    const password = decode(rawPass);
    if (!scheme || username === null || password === null || !validHost(host) || !validPort(port)) return null;
    if (password && !username) return null;
    return { scheme, host, port, username, password };
  }

  const pieces = text.split(":");
  if (pieces.length === 2 || pieces.length >= 4) {
    const [host = "", port = "", username = "", ...rest] = pieces;
    const password = rest.join(":");
    if (!validHost(host) || !validPort(port)) return null;
    if (pieces.length >= 4 && (!username || !password)) return null;
    return { scheme: "http", host, port, username, password };
  }
  return null;
}
