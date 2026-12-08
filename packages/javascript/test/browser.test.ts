/** Integration tests with a real browser. Set ENIGMABROWSER_TEST_EXECUTABLE to run them. */
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { ConfigurationError, LaunchError, launch, launchPersistentContext } from "../src/index.js";
import { startSite, testBrowser, TestProxy } from "./helpers.js";

const executable = testBrowser();
const suite = executable ? describe : describe.skip;

suite("browser integration", () => {
  let site: Awaited<ReturnType<typeof startSite>>;
  beforeAll(async () => {
    site = await startSite();
  });
  afterAll(() => new Promise<void>((r) => site.server.close(() => r())));
  beforeEach(() => {
    process.env.ENIGMABROWSER_HOME = mkdtempSync(join(tmpdir(), "eb-home-"));
    process.env.ENIGMABROWSER_EXECUTABLE_PATH = executable;
  });

  it("launches with context defaults (README example shape)", async () => {
    const browser = await launch({ headless: true, locale: "fr-FR", timezoneId: "Asia/Tokyo" });
    const page = await browser.newPage();
    await page.goto(site.url("/"));
    expect(await page.title()).toBe("probe");
    expect(await page.evaluate(() => Intl.DateTimeFormat().resolvedOptions().timeZone)).toBe("Asia/Tokyo");
    expect(await page.evaluate(() => navigator.language)).toBe("fr-FR");
    expect(browser.enigma.args).toContain("--force-webrtc-ip-handling-policy=default_public_interface_only");
    await browser.close();
  });

  it("refuses insecure switches", async () => {
    await expect(launch({ args: ["--no-sandbox"] })).rejects.toThrow(ConfigurationError);
    await expect(launch({ playwright: { chromiumSandbox: false } })).rejects.toThrow(LaunchError);
  });

  it("routes authenticated HTTP and SOCKS5 proxies with remote DNS", async () => {
    const http = await new TestProxy("u", "secret").start();
    const b1 = await launch({ proxy: { server: `http://127.0.0.1:${http.port}`, username: "u", password: "secret" } });
    const p1 = await b1.newPage();
    await p1.goto("http://js-http.enigma-probe.test/");
    expect(await p1.textContent("body")).toContain("js-http.enigma-probe.test");
    await b1.close();

    const socks = await new TestProxy("su", "sp").start();
    const b2 = await launch({ proxy: `socks5://su:sp@127.0.0.1:${socks.port}` });
    expect(b2.enigma.bridge).toBeDefined();
    const p2 = await b2.newPage();
    await p2.goto("http://js-socks.enigma-probe.test/");
    expect(await p2.textContent("body")).toContain("js-socks.enigma-probe.test");
    await b2.close();
    expect(socks.requests.find((r) => r.host === "js-socks.enigma-probe.test")).toEqual({
      protocol: "socks5-domain", host: "js-socks.enigma-probe.test", authenticated: true,
    });
    await http.stop();
    await socks.stop();
  });

  it("persistent contexts write privacy prefs; temporary ones are removed", async () => {
    const dir = mkdtempSync(join(tmpdir(), "eb-profile-"));
    const ctx = await launchPersistentContext({ userDataDir: dir, timezoneId: "Europe/Berlin" });
    const page = ctx.pages()[0] ?? (await ctx.newPage());
    await page.goto(site.url("/"));
    expect(await page.evaluate(() => Intl.DateTimeFormat().resolvedOptions().timeZone)).toBe("Europe/Berlin");
    await ctx.close();
    const prefs = JSON.parse(readFileSync(join(dir, "Default", "Preferences"), "utf8"));
    expect(prefs.profile.cookie_controls_mode).toBe(1);

    const temp = await launchPersistentContext();
    const tempDir = temp.enigma.userDataDir!;
    expect(existsSync(tempDir)).toBe(true);
    await temp.close();
    expect(existsSync(tempDir)).toBe(false);
  });

  it("makes no background requests to hosts the page did not ask for (Playwright and Puppeteer)", async () => {
    // Every request goes through the proxy, which records the destination host. After a short idle
    // period the only host seen must be the one the page navigated to: no component updates, network
    // time queries, search preconnects or other browser-initiated traffic.
    const { launch: launchPuppeteer } = await import("../src/puppeteer.js");
    const idle = () => new Promise((r) => setTimeout(r, 6000));
    for (const driver of ["playwright", "puppeteer"] as const) {
      const proxy = await new TestProxy().start();
      const server = `http://127.0.0.1:${proxy.port}`;
      const browser = driver === "playwright" ? await launch({ proxy: server }) : await launchPuppeteer({ proxy: server });
      try {
        const page = await browser.newPage();
        await page.goto(`http://${driver}.enigma-probe.test/`);
        await idle();
      } finally {
        await browser.close();
        await proxy.stop();
      }
      const hosts = [...new Set(proxy.requests.map((r) => r.host))].sort();
      expect({ driver, hosts }).toEqual({ driver, hosts: [`${driver}.enigma-probe.test`] });
    }
  }, 60_000);

  it("supports Puppeteer", async () => {
    const { launch: launchPuppeteer } = await import("../src/puppeteer.js");
    const browser = await launchPuppeteer({ timezoneId: "America/Chicago" });
    const page = await browser.newPage();
    await page.goto(site.url("/"));
    expect(await page.title()).toBe("probe");
    expect(await page.evaluate(() => Intl.DateTimeFormat().resolvedOptions().timeZone)).toBe("America/Chicago");
    await browser.close();
  });
});
