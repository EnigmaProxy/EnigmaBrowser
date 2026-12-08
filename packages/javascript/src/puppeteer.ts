/**
 * Puppeteer support: `import { launch } from "enigmabrowser/puppeteer"`.
 * Requires the optional peer dependency `puppeteer-core`.
 */
import { LaunchError } from "./errors.js";
import { BACKGROUND_TRAFFIC_FEATURES } from "./flags.js";
import { planLaunch, type EnigmaLaunchOptions, type EnigmaInfo } from "./launcher.js";
import type { Browser, LaunchOptions } from "puppeteer-core";

export interface PuppeteerLaunchOptions extends Omit<EnigmaLaunchOptions, "playwright"> {
  userDataDir?: string;
  puppeteer?: Omit<LaunchOptions, "executablePath" | "args" | "headless" | "userDataDir">;
}

export type EnigmaPuppeteerBrowser = Browser & { readonly enigma: EnigmaInfo };

export async function launch(options: PuppeteerLaunchOptions = {}): Promise<EnigmaPuppeteerBrowser> {
  let puppeteer: typeof import("puppeteer-core");
  try {
    puppeteer = await import("puppeteer-core");
  } catch (err) {
    throw new LaunchError("puppeteer-core is not installed (npm install puppeteer-core)", { cause: err });
  }
  const plan = await planLaunch(options);
  const args = [...plan.info.args, `--disable-features=${BACKGROUND_TRAFFIC_FEATURES.join(",")}`];
  if (plan.playwrightProxy) {
    args.push(`--proxy-server=${plan.playwrightProxy.server}`);
    if (plan.playwrightProxy.bypass) args.push(`--proxy-bypass-list=${plan.playwrightProxy.bypass}`);
  }
  if (plan.contextDefaults.locale) args.push(`--lang=${plan.contextDefaults.locale}`);
  let browser: Browser;
  try {
    browser = await (puppeteer.default ?? puppeteer).launch({
      ...options.puppeteer,
      executablePath: plan.info.executablePath,
      headless: options.headless ?? true,
      args,
      userDataDir: options.userDataDir,
      defaultViewport: plan.contextDefaults.viewport === undefined ? undefined : plan.contextDefaults.viewport,
      timeout: options.timeout ?? 30_000,
    });
  } catch (err) {
    await plan.info.bridge?.stop();
    throw new LaunchError(`failed to launch browser: ${(err as Error).message}`, { cause: err });
  }
  browser.once("disconnected", () => void plan.info.bridge?.stop());
  const { username, password } = plan.playwrightProxy ?? {};
  const tz = plan.contextDefaults.timezoneId;
  if (username !== undefined || tz) {
    // HTTP proxy credentials and timezone are per-page in Puppeteer.
    const configure = async (page: import("puppeteer-core").Page | null) => {
      if (!page) return;
      if (username !== undefined) await page.authenticate({ username, password: password ?? "" });
      if (tz) await page.emulateTimezone(tz);
    };
    for (const page of await browser.pages()) await configure(page);
    browser.on("targetcreated", async (target) => {
      if (target.type() === "page") await configure(await target.page()).catch(() => undefined);
    });
  }
  Object.defineProperty(browser, "enigma", { value: plan.info, enumerable: false });
  return browser as EnigmaPuppeteerBrowser;
}
