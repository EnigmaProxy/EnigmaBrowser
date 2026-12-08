// Package status in the EnigmaProxy page: expired and used-up packages are hidden by default, and ISP packages
// (fixed IPs, spec/enigmaproxy/gateways.json api.assigned_ips) are opened through `enigmaproxy proxies`.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { buildArgv } from "../shared/argv.mjs";
import { timeUntil } from "../src/lib/format.ts";
import { isRetired, splitPackages, STATUS_LABEL, STATUS_TONE } from "../src/lib/packages.ts";

const here = dirname(fileURLToPath(import.meta.url));
const spec = JSON.parse(readFileSync(join(here, "..", "..", "..", "spec", "enigmaproxy", "gateways.json"), "utf8"));
const commands = JSON.parse(readFileSync(join(here, "..", "commands.json"), "utf8")).commands;

const pkg = (id, status, extra = {}) => ({ id, product: "isp", created_at: null, username: null, has_password: true, status, ...extra });

describe("package status", () => {
  it("hides expired and used-up packages, keeps active and unknown ones", () => {
    const list = [pkg("A", "active"), pkg("E", "expired"), pkg("U", "used_up"), pkg("K", "unknown"), pkg("F", "unknown", { details_error: "boom" }), pkg("N", undefined)];
    const { current, retired } = splitPackages(list);
    expect(current.map((p) => p.id)).toEqual(["A", "K", "F", "N"]);
    expect(retired.map((p) => p.id)).toEqual(["E", "U"]);
    expect(list.filter(isRetired).length).toBe(2);
    expect(Object.keys(STATUS_LABEL).sort()).toEqual(Object.keys(STATUS_TONE).sort());
  });

  it("shows the time left until a plan ends", () => {
    const now = Date.parse("2026-12-06T12:00:00Z");
    expect(timeUntil("2026-12-31T12:27:56.000Z", now)).toBe("in 25 d");
    expect(timeUntil("2026-12-06T17:00:00Z", now)).toBe("in 5 h");
    expect(timeUntil("2026-12-06T12:10:00Z", now)).toBe("in 10 min");
    expect(timeUntil("2026-12-01T00:00:00Z", now)).toBe("ended");
    expect(timeUntil(null, now)).toBe("—");
  });
});

describe("IPC for packages and ISP proxies", () => {
  it("loads package details and an ISP package's fixed IPs", () => {
    expect(buildArgv(commands["enigmaproxy.packages"], { details: true }).argv).toEqual(["enigmaproxy", "packages", "--details", "--json"]);
    expect(buildArgv(commands["enigmaproxy.packages"], {}).argv).toEqual(["enigmaproxy", "packages", "--json"]);
    expect(buildArgv(commands["enigmaproxy.package_proxies"], { id: "RPCIX2Q8", protocol: "socks5", show_passwords: true }).argv)
      .toEqual(["enigmaproxy", "proxies", "--package", "RPCIX2Q8", "--protocol", "socks5", "--show-passwords", "--json"]);
    expect(() => buildArgv(commands["enigmaproxy.package_proxies"], { id: "--x", protocol: "http" })).toThrow();
    expect(commands["enigmaproxy.package_proxies"].params.protocol.values).toEqual(spec.api.generate.protocols);
    expect(spec.api.assigned_ips.package_products).toEqual(["isp"]);
  });
});
