// The Add-proxy paste field must read proxy strings the way the SDKs do; accepted inputs are cross-checked
// against the Python SDK's parse_proxy when the dev virtual environment is present.
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { parseProxyString } from "../src/lib/proxyString.ts";

const repo = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const python = process.env.EB_PYTHON
  ?? [join(repo, "packages/python/.venv/Scripts/python.exe"), join(repo, "packages/python/.venv/bin/python")].find(existsSync);

const ACCEPTED = {
  "gw.example.net:1337:acct_country-us:s3cret": { scheme: "http", host: "gw.example.net", port: "1337", username: "acct_country-us", password: "s3cret" },
  "gw.example.net:1337:user:pa:ss": { scheme: "http", host: "gw.example.net", port: "1337", username: "user", password: "pa:ss" },
  "10.0.0.1:8080": { scheme: "http", host: "10.0.0.1", port: "8080", username: "", password: "" },
  "socks5://u:p%40ss@proxy.example.com:1080": { scheme: "socks5", host: "proxy.example.com", port: "1080", username: "u", password: "p@ss" },
  "socks5h://proxy.example.com:1080": { scheme: "socks5", host: "proxy.example.com", port: "1080", username: "", password: "" },
  "https://user@proxy.example.com:443/": { scheme: "https", host: "proxy.example.com", port: "443", username: "user", password: "" },
  "user:pw@proxy.example.com:8080": { scheme: "http", host: "proxy.example.com", port: "8080", username: "user", password: "pw" },
  "  http://[2001:db8::1]:3128  ": { scheme: "http", host: "[2001:db8::1]", port: "3128", username: "", password: "" },
};

const REJECTED = ["", "proxy.example.com", "proxy.example.com:0", "proxy.example.com:99999", "host:80:user",
  "host:80:user:", "ftp://proxy.example.com:21", "http://proxy.example.com", "http://proxy.example.com:80/path",
  "http://:pw@proxy.example.com:80", "-x:80", "proxy example.com:80", "http://%E0%A4%A@proxy.example.com:80"];

describe("parseProxyString", () => {
  it.each(Object.entries(ACCEPTED))("accepts %s", (input, expected) => {
    expect(parseProxyString(input)).toEqual(expected);
  });

  it.each(REJECTED)("rejects %j", (input) => {
    expect(parseProxyString(input)).toBeNull();
  });

  it.skipIf(!python)("agrees with the Python SDK on every accepted input", () => {
    const script = `import json,sys
from enigmabrowser.proxy import parse_proxy
out = []
for s in json.load(sys.stdin):
    c = parse_proxy(s)
    out.append({"scheme": c.scheme, "host": c.host, "port": str(c.port), "username": c.username or "", "password": c.password or ""})
print(json.dumps(out))`;
    const inputs = Object.keys(ACCEPTED);
    const run = spawnSync(python, ["-c", script], { input: JSON.stringify(inputs), encoding: "utf8" });
    expect(run.status, run.stderr).toBe(0);
    const fromPython = JSON.parse(run.stdout);
    inputs.forEach((input, i) => {
      const ours = parseProxyString(input);
      // Python reports IPv6 hosts without brackets; the form keeps them because the URL needs them.
      expect({ ...ours, host: ours.host.replace(/^\[(.*)\]$/, "$1") }, input).toEqual(fromPython[i]);
    });
  });
});
