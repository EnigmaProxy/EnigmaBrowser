import { createServer } from "node:http";
import { generateKeyPairSync, sign, createHash } from "node:crypto";
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { connect } from "node:net";
import { afterAll, beforeEach, describe, expect, it } from "vitest";
import yazl from "./yazl-lite.js";
import {
  buildArgs, buildGatewayProxy, buildGeneratePayload, ConfigurationError, EnigmaProxyClient, formatProxyLine, install,
  parsePackage, parseProxyLine, PROXY_LINE_FORMATS, ProviderError, type ProxyLineFormat, installed, IntegrityError, parseProxy,
  ProviderAuthError, ProxyError, Socks5Bridge, verifyInstallation, platformKey, InstallError,
  checkTargeting, findLocation, locationLabel, locationProductFor, LOCATION_PRODUCTS, parseLocations, targetingFor,
  assignedProxies, isAssignedIpProduct, packageStatus, packageToSafeJSON, socks5Port,
} from "../src/index.js";
import { checkUrl, safeExtractZip } from "../src/installer.js";
import { writePreferences, privacyPreferences, validateUserArgs } from "../src/flags.js";
import { TestProxy } from "./helpers.js";

beforeEach(() => {
  process.env.ENIGMABROWSER_HOME = mkdtempSync(join(tmpdir(), "eb-home-"));
  delete process.env.ENIGMABROWSER_EXECUTABLE_PATH;
});

describe("proxy parsing", () => {
  it.each([
    ["http://proxy.example.com:8080", ["http", "proxy.example.com", 8080, undefined, undefined]],
    ["socks5://u:p%40ss@1.2.3.4:1080", ["socks5", "1.2.3.4", 1080, "u", "p@ss"]],
    ["socks5h://u:p@host:1", ["socks5", "host", 1, "u", "p"]],
    ["https://[2001:db8::1]:443", ["https", "2001:db8::1", 443, undefined, undefined]],
    ["presi.enigmaproxy.net:5000:user-country-US:pa:ss", ["http", "presi.enigmaproxy.net", 5000, "user-country-US", "pa:ss"]],
    ["http://h:80", ["http", "h", 80, undefined, undefined]],
  ])("%s", (input, expected) => {
    const p = parseProxy(input);
    expect([p.scheme, p.host, p.port, p.username, p.password]).toEqual(expected);
  });

  it.each(["", "ftp://h:1", "http://h", "http://h:0", "http://h:1/path", "h"])("rejects %j", (bad) => {
    expect(() => parseProxy(bad)).toThrow(ProxyError);
  });

  it("matches Playwright's proxy object shape and never prints passwords", () => {
    const p = parseProxy({ server: "http://proxy.example.com:8080", username: "USERNAME", password: "PASSWORD" });
    expect(p.toPlaywright()).toEqual({ server: "http://proxy.example.com:8080", username: "USERNAME", password: "PASSWORD" });
    expect(String(p)).not.toContain("PASSWORD");
    expect(JSON.stringify(p)).not.toContain("PASSWORD");
    expect(parseProxy("socks5://u:p@h:1").requiresBridge).toBe(true);
  });
});

describe("flags", () => {
  it("blocks local DNS and non-proxied UDP with a proxy", () => {
    const args = buildArgs({ proxy: parseProxy("http://gw:1") });
    expect(args).toContain("--force-webrtc-ip-handling-policy=disable_non_proxied_udp");
    expect(args.find((a) => a.startsWith("--host-resolver-rules"))).toContain("EXCLUDE gw");
    expect(buildArgs({})).toContain("--force-webrtc-ip-handling-policy=default_public_interface_only");
  });

  it("disables background traffic, also when the caller sets --disable-features", () => {
    const args = buildArgs({});
    for (const sw of ["--disable-background-networking", "--disable-component-update", "--disable-sync"]) {
      expect(args).toContain(sw);
    }
    const merged = buildArgs({ extraArgs: ["--disable-features=Translate"] }).find((a) => a.startsWith("--disable-features="));
    expect(merged).toBe("--disable-features=Translate,OptimizationHints,NetworkTimeServiceQuerying,AimEnabled,PreconnectToSearch");
  });

  it.each(["--no-sandbox", "--disable-web-security", "--ignore-certificate-errors", "--user-data-dir=x"])("rejects %s", (arg) => {
    expect(() => validateUserArgs([arg])).toThrow(ConfigurationError);
  });

  it("merges preferences", () => {
    const dir = mkdtempSync(join(tmpdir(), "prefs-"));
    mkdirSync(join(dir, "Default"));
    writeFileSync(join(dir, "Default", "Preferences"), JSON.stringify({ profile: { name: "kept" } }));
    writePreferences(dir, privacyPreferences({ webrtcPolicy: "disable_non_proxied_udp" }));
    const prefs = JSON.parse(readFileSync(join(dir, "Default", "Preferences"), "utf8"));
    expect(prefs.profile).toEqual({ name: "kept", cookie_controls_mode: 1 });
    expect(prefs.webrtc.ip_handling_policy).toBe("disable_non_proxied_udp");
  });
});

describe("installer", () => {
  const server = createServer();
  const files = new Map<string, Buffer>();
  let base = "";
  server.on("request", (req, res) => {
    const body = files.get(req.url ?? "");
    if (!body) return void res.writeHead(404).end();
    res.writeHead(200, { "Content-Length": body.length }).end(body);
  });
  afterAll(() => new Promise<void>((r) => server.close(() => r())));

  async function release(opts: { badSig?: boolean; tamper?: boolean } = {}) {
    if (!base) {
      await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
      base = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
    }
    const zip = yazl({ "eb/enigmabrowser.exe": "MZ-fake", "eb/res/a.bin": "x".repeat(50) });
    const archive = opts.tamper ? yazl({ "eb/enigmabrowser.exe": "MZ-evil", "eb/res/a.bin": "y" }) : zip;
    files.set("/eb.zip", archive);
    const { privateKey, publicKey } = generateKeyPairSync("ed25519");
    const manifest = Buffer.from(JSON.stringify({
      schema: 1, product: "EnigmaBrowser", channel: "stable", version: "158.0.0.1-eb1",
      artifacts: [{ platform: platformKey(), url: `${base}/eb.zip`, sha256: createHash("sha256").update(zip).digest("hex"),
                    executable: "eb/enigmabrowser.exe" }],
    }));
    files.set("/manifest.json", manifest);
    const sig = sign(null, opts.badSig ? Buffer.concat([manifest, Buffer.from(" ")]) : manifest, privateKey);
    files.set("/manifest.json.sig", Buffer.from(sig.toString("base64")));
    const rawKey = publicKey.export({ format: "der", type: "spki" }).subarray(-32).toString("base64");
    return {
      release_source: "enigmabrowser" as const, channel: "Stable" as const, manifest_url: `${base}/manifest.json`,
      manifest_public_key: rawKey, executable_path: null, auto_install: true, log_level: "warning",
    };
  }

  it("installs a signed release and detects tampering", async () => {
    const inst = await install({ config: await release() });
    expect(inst.signature_verified).toBe(true);
    expect(readFileSync(inst.executable_path, "utf8")).toBe("MZ-fake");
    expect(installed()).toHaveLength(1);
    await verifyInstallation(inst);
    writeFileSync(inst.executable_path, "changed");
    await expect(verifyInstallation(inst)).rejects.toThrow(IntegrityError);
  });

  it("rejects bad signatures and hash mismatches", async () => {
    await expect(install({ config: await release({ badSig: true }) })).rejects.toThrow(/signature/);
    await expect(install({ config: await release({ tamper: true }) })).rejects.toThrow(/SHA-256/);
    expect(installed()).toHaveLength(0);
  });

  it("rejects insecure URLs and zip slip", async () => {
    expect(() => checkUrl("http://example.com/x.zip")).toThrow(InstallError);
    checkUrl("https://example.com/x.zip");
    const dir = mkdtempSync(join(tmpdir(), "zip-"));
    const evil = join(dir, "evil.zip");
    writeFileSync(evil, yazl({ "../../escape.txt": "x" }));
    await expect(safeExtractZip(evil, join(dir, "out"))).rejects.toThrow(IntegrityError);
    expect(existsSync(join(dir, "escape.txt"))).toBe(false);
  });
});

describe("socks5 bridge", () => {
  function socksGet(port: number, host: string, cmd = 1): Promise<Buffer> {
    return new Promise((resolve, reject) => {
      const s = connect(port, "127.0.0.1");
      let stage = 0;
      let data = Buffer.alloc(0);
      s.on("error", reject);
      s.on("connect", () => s.write(Buffer.from([5, 1, 0])));
      s.on("data", (chunk) => {
        data = Buffer.concat([data, chunk]);
        if (stage === 0 && data.length >= 2) {
          stage = 1;
          data = data.subarray(2);
          const name = Buffer.from(host);
          s.write(Buffer.concat([Buffer.from([5, cmd, 0, 3, name.length]), name, Buffer.from([0, 80])]));
        }
        if (stage === 1 && data.length >= 10) {
          if (data[1] !== 0) return resolve(data.subarray(0, 10));
          stage = 2;
          data = data.subarray(10);
          s.write(`GET / HTTP/1.1\r\nHost: ${host}\r\n\r\n`);
        }
      });
      s.on("end", () => resolve(data));
    });
  }

  it("relays to an authenticated upstream with remote DNS", async () => {
    const upstream = await new TestProxy("alice", "p@ss:w").start();
    const bridge = await new Socks5Bridge(parseProxy(`socks5://alice:${encodeURIComponent("p@ss:w")}@127.0.0.1:${upstream.port}`)).start();
    const body = (await socksGet(bridge.port!, "abc.enigma-probe.test")).toString();
    expect(body).toContain('"host":"abc.enigma-probe.test"');
    expect(upstream.requests[0]).toEqual({ protocol: "socks5-domain", host: "abc.enigma-probe.test", authenticated: true });
    expect((await socksGet(bridge.port!, "x.test", 3))[1]).toBe(7);
    await bridge.stop();
    await upstream.stop();
  });

  it("reports rejected credentials", async () => {
    const upstream = await new TestProxy("alice", "right").start();
    const bridge = await new Socks5Bridge(parseProxy(`socks5://alice:wrong@127.0.0.1:${upstream.port}`)).start();
    expect((await socksGet(bridge.port!, "x.enigma-probe.test"))[1]).toBe(1);
    expect(upstream.requests).toHaveLength(0);
    await bridge.stop();
    await upstream.stop();
  });
});

describe("enigmaproxy", () => {
  it("builds documented username formats", () => {
    expect(buildGatewayProxy({ product: "residential", username: "U", password: "P", country: "us", region: "Alaska", city: "Juneau" }).username)
      .toBe("U-country-US-region-alaska-city-juneau");
    expect(buildGatewayProxy({ product: "budget_residential", username: "U", password: "P", country: "US", city: "Clarksville", session: "123456789" }).username)
      .toBe("U_country-us_city-Clarksville_session-123456789");
    const isp = buildGatewayProxy({ product: "unlimited_isp", username: "U", password: "P", protocol: "socks5", session: "Ab12Cd34", sessionMinutes: 300 });
    expect([isp.username, isp.port]).toEqual(["U-session-Ab12Cd34-time-300", 31]);
    const auto = buildGatewayProxy({ product: "residential", username: "U", password: "P", session: "auto", sessionMinutes: 5 });
    expect(auto.username).toMatch(/^U-sid-[A-Za-z0-9]{12}-ttl-5m$/);
    expect(() => buildGatewayProxy({ product: "static_isp", username: "U", password: "P" })).toThrow(/assigned/);
    expect(() => buildGatewayProxy({ product: "datacenter", username: "U", password: "P", country: "us" })).toThrow(ProxyError);
  });

  it("calls only documented endpoints with bearer auth", async () => {
    const calls: { method?: string; url?: string; auth?: string; body: string }[] = [];
    // Shapes as returned by the live API (2026-12-05); values are placeholders.
    const replies: Record<string, unknown> = {
      "/api/customer/packages": [{ id: "p1", product: "isp", created_at: "2026-01-01T00:00:00.000Z", username: "pkguser", password: "pkgpass" }],
      "/api/customer/packages/p1": {
        packageId: "p1", product: "isp", planId: "plan", username: "pkguser", usedBandwidth: 1, remainingBandwidth: 3, inactive: false,
        proxyList: ["10.0.0.1:8000:ispuser:isppass"], connection: { hostname: "gw.example", port_http: 80, port_socks: 1080 },
      },
      "/api/customer/proxy": { packageId: "p1", product: "residential", proxies: ["gw.example:5000:u1:p1", "gw.example:5000:u2:p2"] },
    };
    const api = createServer((req, res) => {
      let body = "";
      req.on("data", (c) => (body += c));
      req.on("end", () => {
        calls.push({ method: req.method, url: req.url, auth: req.headers.authorization, body });
        if (req.headers.authorization !== "Bearer k") return void res.writeHead(401).end(JSON.stringify({ error: "Invalid API key" }));
        const reply = replies[req.url ?? ""];
        if (reply === undefined) return void res.writeHead(404).end(JSON.stringify({ error: "Package not found" }));
        res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify(reply));
      });
    });
    await new Promise<void>((r) => api.listen(0, "127.0.0.1", r));
    const url = `http://127.0.0.1:${(api.address() as { port: number }).port}`;
    const client = new EnigmaProxyClient("k", url);
    expect((await client.listPackages() as { id: string }[])[0]!.id).toBe("p1");
    await client.getPackage("p1");
    await client.generateProxies("p1", { country: "US", session: true, quantity: 2 });
    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual([
      "GET /api/customer/packages", "GET /api/customer/packages/p1", "POST /api/customer/proxy",
    ]);
    expect(JSON.parse(calls[2]!.body)).toEqual({ packageId: "p1", protocol: "http", format: "host:port:username:password", session: true, qty: 2, country: "us" });

    const [summary] = await client.packages();
    expect([summary!.id, summary!.detailed, summary!.password]).toEqual(["p1", false, "pkgpass"]);
    const detail = await client.package("p1");
    expect([detail.active, detail.connection?.portSocks, detail.proxies[0]!.server]).toEqual([true, 1080, "http://10.0.0.1:8000"]);
    const generated = await client.generate("p1", { quantity: 2, sessionTime: 30, session: true, fastMode: true });
    expect(generated.proxies.map((p) => p.password)).toEqual(["p1", "p2"]);
    expect(JSON.parse(calls.at(-1)!.body)).toMatchObject({ sessionTime: 30, fastMode: true });
    await expect(client.package("missing")).rejects.toThrow(/Package not found/);
    await expect(new EnigmaProxyClient("bad", url).listPackages()).rejects.toThrow(/Invalid API key/);
    await expect(new EnigmaProxyClient("bad", url).listPackages()).rejects.toThrow(ProviderAuthError);
    expect(() => new EnigmaProxyClient("k", "http://enigmaproxy.net")).toThrow(/HTTPS/);
    await new Promise<void>((r) => api.close(() => r()));
  });

  it("uses the fixed IPs of ISP packages and reports package status", async () => {
    // Shapes of live package details (2026-12-06); values are placeholders.
    const isp = {
      packageId: "isp1", product: "isp", username: "user_1", usedBandwidth: 0, remainingBandwidth: 0, inactive: false,
      startDate: "2026-12-01T12:27:57.795Z", endDate: "2026-12-31T12:27:56.000Z",
      proxyList: ["203.0.113.8:61234:user_1:pw", "203.0.113.9:61234:user_1:pw"],
      connection: { hostname: "dc.example", port_http: 61234, port_socks: 62234, format: "user_1:pw@203.0.113.8:61234" },
    };
    const ended = { packageId: "isp0", product: "isp", username: "u0", inactive: null, endDate: null, proxyList: [], connection: null };
    const resi = { packageId: "r1", product: "residential_new", username: "r", usedBandwidth: 9, remainingBandwidth: 0, proxyList: [] };
    const replies: Record<string, unknown> = {
      "/api/customer/packages": [{ id: "isp1", product: "isp" }, { id: "isp0", product: "isp" }, { id: "r1", product: "residential_new" }, { id: "gone", product: "isp" }],
      "/api/customer/packages/isp1": isp, "/api/customer/packages/isp0": ended, "/api/customer/packages/r1": resi,
      "/api/customer/proxy": { packageId: "isp1", product: "isp", proxies: ["resi.example:12321:user_1:pw"] },
    };
    const api = createServer((req, res) => {
      req.resume().on("end", () => {
        const reply = replies[req.url ?? ""];
        if (reply === undefined) return void res.writeHead(500).end(JSON.stringify({ error: "boom" }));
        res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify(reply));
      });
    });
    await new Promise<void>((r) => api.listen(0, "127.0.0.1", r));
    const client = new EnigmaProxyClient("k", `http://127.0.0.1:${(api.address() as { port: number }).port}`);
    try {
      expect([isAssignedIpProduct("isp"), isAssignedIpProduct("residential_new"), isAssignedIpProduct(null)]).toEqual([true, false, false]);
      const http = await client.assignedProxies("isp1");
      expect(http.proxies.map((p) => p.server)).toEqual(["http://203.0.113.8:61234", "http://203.0.113.9:61234"]);
      const socks = await client.assignedProxies("isp1", "socks5");
      expect(socks.proxies.map((p) => [p.server, p.username, p.password])).toEqual([
        ["socks5://203.0.113.8:62234", "user_1", "pw"], ["socks5://203.0.113.9:62234", "user_1", "pw"]]);
      await expect(client.assignedProxies("isp0")).rejects.toThrow(/no IPs assigned/);
      await expect(client.assignedProxies("r1")).rejects.toThrow(/no assigned IPs/);
      // The API answers ISP packages with gateway lines that are not the package's IPs: refused
      await expect(client.generate("isp1")).rejects.toThrow(/ISP package/);

      const rows = await client.packagesDetailed();
      expect(rows.map((r) => [r.package.id, packageStatus(r.package, new Date("2026-12-06T00:00:00Z")).state, r.error])).toEqual([
        ["isp1", "active", null], ["isp0", "expired", null], ["r1", "used_up", null], ["gone", "unknown", "EnigmaProxy API error HTTP 500: boom"]]);
      const detail = rows[0]!.package;
      expect(packageStatus(detail, new Date("2027-01-01T00:00:00Z"))).toEqual({ state: "expired", reason: "ended 2026-12-31" });
      expect(socks5Port(detail)).toBe(62234);
      expect(socks5Port(parsePackage({ ...isp, proxyList: ["203.0.113.8:1000:u:p"] }))).toBeNull();
      expect(() => assignedProxies(parsePackage({ ...isp, connection: null }), "socks5")).toThrow(/no SOCKS5 port/);
      const safe = JSON.stringify(packageToSafeJSON(detail));
      expect(safe).not.toContain("pw");
      expect(packageToSafeJSON(detail)).toMatchObject({ socks5Port: 62234 });
    } finally {
      await new Promise<void>((r) => api.close(() => r()));
    }
  });

  it("parses every generated line format the API returns", () => {
    const live: Record<ProxyLineFormat, string> = {
      "host:port:username:password": "gw.example:1337:user_country-us:secret",
      "username:password@host:port": "user_country-us:secret@gw.example:1337",
      "host:port@username:password": "gw.example:1337@user_country-us:secret",
      "username:password:host:port": "user_country-us:secret:gw.example:1337",
      "host:port:username:password:type": "gw.example:1337:user_country-us:secret:rotating",
    };
    expect(new Set(PROXY_LINE_FORMATS)).toEqual(new Set(Object.keys(live)));
    for (const [fmt, line] of Object.entries(live) as [ProxyLineFormat, string][]) {
      const p = parseProxyLine(line, fmt);
      expect([p.scheme, p.host, p.port, p.username, p.password]).toEqual(["http", "gw.example", 1337, "user_country-us", "secret"]);
      expect(formatProxyLine(p, fmt)).toBe(line);
    }
    expect(parseProxyLine("socks5://gw.example:1338:u:p").scheme).toBe("socks5");
    expect(parseProxyLine("gw.example:1:u:pa:ss").password).toBe("pa:ss");
    expect(() => parseProxyLine("garbage")).toThrow(/does not match/);
    // the format-aware parser and the Python SDK agree on the field order (see tests/test_customer_api.py)
  });

  it("validates generate options before any request", () => {
    expect(buildGeneratePayload("PKG", { protocol: "socks5", format: "username:password@host:port", quantity: 100, country: "US", city: "new_york", lifetime: "1h", http3: true }))
      .toEqual({ packageId: "PKG", protocol: "socks5", format: "username:password@host:port", qty: 100, session: false, country: "us", city: "new_york", lifetime: "1h", http3: true });
    const bad: object[] = [{ protocol: "https" }, { format: "host" }, { quantity: 0 }, { quantity: 101 }, { quantity: 1.5 }, { country: "usa" },
      { city: "a b" }, { sessionTime: 10 }, { session: true, sessionTime: 0 }, { lifetime: "1 h" }];
    for (const o of bad) expect(() => buildGeneratePayload("PKG", o as never)).toThrow(ProviderError);
    expect(() => buildGeneratePayload("../x")).toThrow(/package id/);
    const pkg = parsePackage({ packageId: "X", inactive: null, usedBandwidth: "lots", proxyList: ["bad", 5], connection: "n/a" });
    expect([pkg.active, pkg.usedBandwidth, pkg.connection, pkg.unparsedProxies]).toEqual([null, null, null, 2]);
  });

  it("allows location targeting only for Residential and Budget Residential", () => {
    expect(LOCATION_PRODUCTS).toEqual(["residential", "budget_residential"]);
    expect(locationProductFor("residential_new")).toBe("residential");
    expect(locationProductFor("budget_residential")).toBe("budget_residential");
    // packages whose product is literally "residential" (and premium/enterprise/ISP) ignore country/state/city
    for (const p of ["residential", "premium_residential", "enterprise_residential", "isp", null, undefined]) expect(locationProductFor(p)).toBeNull();
    expect(targetingFor("residential_new")).toEqual({ country: true, state: true, city: true });
    expect(targetingFor("budget_residential")).toEqual({ country: true, state: false, city: true });
    expect(targetingFor("isp")).toEqual({ country: false, state: false, city: false });
    expect(() => checkTargeting("residential_new", { country: "US", state: "new+york", city: "new+york" })).not.toThrow();
    expect(() => checkTargeting("isp", {})).not.toThrow();
    expect(() => checkTargeting("residential", { country: "US" })).toThrow(/cannot choose a location/);
    expect(() => checkTargeting("budget_residential", { country: "US", state: "alabama" })).toThrow(/state/);
  });

  it("accepts location codes as the API returns them", () => {
    for (const code of ["new+york", "district+of+columbia", "brake+(unterweser)", "burgdorf,+hanover", "ft.+pierce", "reichenbach/vogtland", "BeverlyHills", "alexandercity"]) {
      expect(buildGeneratePayload("PKG", { country: "us", state: code, city: code })).toMatchObject({ state: code, city: code });
    }
    for (const bad of ["a b", "x:y", "u@h", "+lead", "-dash", "a".repeat(65)]) expect(() => buildGeneratePayload("PKG", { country: "us", city: bad })).toThrow(ProviderError);
    expect(() => buildGeneratePayload("PKG", { city: "houston" })).toThrow(/needs a country/);
  });

  it("labels and finds locations by code or name", () => {
    const locs = parseLocations([{ code: "new+york", name: "new+york" }, { code: "DE", name: "Germany" }, { code: "alexandercity", name: "Alexander City" },
      { code: "BeverlyHills", name: "BeverlyHills" }, { name: "no code" }, "junk"]);
    expect(locs.map((l) => l.label)).toEqual(["New York", "Germany", "Alexander City", "BeverlyHills"]);
    expect(locationLabel("ft.+pierce", "ft.+pierce")).toBe("Ft. Pierce");
    expect(findLocation("New York", locs)?.code).toBe("new+york");
    expect(findLocation("germany", locs)?.code).toBe("DE");
    expect(findLocation("de", locs)?.code).toBe("DE");
    expect(findLocation("alexander city", locs)?.code).toBe("alexandercity");
    expect(findLocation("atlantis", locs)).toBeNull();
    expect(() => parseLocations({ error: "x" })).toThrow(/not a list/);
  });

  it("requests location lists with country_code and state, and caches them", async () => {
    const calls: string[] = [];
    const api = createServer((req, res) => {
      calls.push(req.url ?? "");
      if (req.headers.authorization !== "Bearer k") return void res.writeHead(401).end(JSON.stringify({ error: "Missing or invalid Authorization header" }));
      const u = new URL(req.url ?? "", "http://x");
      const reply = u.pathname.endsWith("/countries") ? [{ code: "US", name: "United States" }]
        : u.pathname.endsWith("/states") ? [{ code: "new+york", name: "new+york" }]
        : [{ code: u.searchParams.get("state") === "new+york" ? "new+york" : "houston", name: "x" }];
      res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify(reply));
    });
    await new Promise<void>((r) => api.listen(0, "127.0.0.1", r));
    const url = `http://127.0.0.1:${(api.address() as { port: number }).port}`;
    const client = new EnigmaProxyClient("k", url);
    expect((await client.countries("residential"))[0]!.code).toBe("US");
    await client.countries("residential"); // cached
    expect((await client.states("residential", "us"))[0]!.label).toBe("New York");
    expect((await client.cities("residential", "us", "new+york"))[0]!.code).toBe("new+york");
    await client.cities("budget_residential", "de");
    expect(calls).toEqual([
      "/api/customer/residential/countries",
      "/api/customer/residential/states?country_code=US",
      "/api/customer/residential/cities?country_code=US&state=new%2Byork",
      "/api/customer/budget_residential/cities?country_code=DE",
    ]);
    // validated before any request
    await expect(client.locations("countries", "isp" as never)).rejects.toThrow(/available for residential, budget_residential/);
    await expect(client.states("residential", "usa")).rejects.toThrow(/two-letter/);
    await expect(client.cities("residential", "")).rejects.toThrow(/two-letter/);
    await expect(client.cities("budget_residential", "us", "alabama")).rejects.toThrow(/no states/);
    await expect(client.states("budget_residential", "us")).rejects.toThrow(/no state targeting/);
    await expect(client.locations("states", "residential", { country: "us", state: "x" })).rejects.toThrow(/city list only/);
    expect(calls).toHaveLength(4);
    await expect(new EnigmaProxyClient("bad", url).countries("residential")).rejects.toThrow(ProviderAuthError);
    await new Promise<void>((r) => api.close(() => r()));
  });
});
