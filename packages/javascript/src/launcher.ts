/**
 * Launch APIs. They return genuine Playwright `Browser` / `BrowserContext`
 * objects (full Playwright interoperability) with EnigmaBrowser defaults
 * applied; resources EnigmaBrowser owns (SOCKS5 bridge, temporary profile)
 * are released when the browser disconnects / the context closes.
 */
import { mkdtempSync, mkdirSync, rmSync } from "node:fs";
import { rm } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium, type Browser, type BrowserContext, type BrowserContextOptions, type LaunchOptions } from "playwright-core";
import { Socks5Bridge } from "./bridge.js";
import { ConfigurationError, EnigmaBrowserError, LaunchError } from "./errors.js";
import { buildArgs, privacyPreferences, resolveWebRtcPolicy, writePreferences, type WebRtcPolicy } from "./flags.js";
import { resolveExecutable } from "./installer.js";
import { ensureDir, tempProfilesDir } from "./paths.js";
import { ProxyConfig, parseProxy, type ProxyInput } from "./proxy.js";

const LOCALE_RE = /^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$/;
const TZ_RE = /^(UTC|GMT|[A-Za-z]+(?:\/[A-Za-z0-9_+-]+){1,2})$/;

export interface EnigmaLaunchOptions {
  headless?: boolean;
  proxy?: ProxyInput;
  executablePath?: string;
  args?: string[];
  /** Default locale for new contexts, e.g. "en-US". */
  locale?: string;
  /** Default IANA timezone for new contexts, e.g. "Europe/Berlin". */
  timezoneId?: string;
  viewport?: { width: number; height: number } | null;
  permissions?: string[];
  /** WebRTC IP handling. "auto": disable_non_proxied_udp with a proxy, default_public_interface_only without. */
  webrtcPolicy?: "auto" | WebRtcPolicy;
  /** Map all hostnames to NOTFOUND locally so DNS only happens at the proxy. Default: true when a proxy is set. */
  blockLocalDns?: boolean;
  autoInstall?: boolean;
  timeout?: number;
  /** Allow switches that disable security controls (sandbox, web security, cert checks). */
  allowInsecureArgs?: boolean;
  /** Extra Playwright launch options. */
  playwright?: Omit<LaunchOptions, "executablePath" | "args" | "proxy" | "headless">;
}

export interface EnigmaPersistentOptions extends EnigmaLaunchOptions {
  /** Profile directory. Omit for a temporary profile deleted on close. */
  userDataDir?: string;
  blockThirdPartyCookies?: boolean;
  doNotTrack?: boolean;
  context?: Omit<BrowserContextOptions, "proxy">;
}

export interface EnigmaInfo {
  executablePath: string;
  proxy?: ProxyConfig;
  args: string[];
  webrtcPolicy: WebRtcPolicy;
  bridge?: Socks5Bridge;
  userDataDir?: string;
}

export type EnigmaBrowser = Browser & { readonly enigma: EnigmaInfo };
export type EnigmaPersistentContext = BrowserContext & { readonly enigma: EnigmaInfo };

interface Plan {
  info: EnigmaInfo;
  playwrightProxy?: ReturnType<ProxyConfig["toPlaywright"]>;
  contextDefaults: BrowserContextOptions;
}

function contextDefaults(o: EnigmaLaunchOptions): BrowserContextOptions {
  const defaults: BrowserContextOptions = {};
  if (o.locale !== undefined) {
    if (!LOCALE_RE.test(o.locale)) throw new ConfigurationError(`invalid locale ${JSON.stringify(o.locale)}`);
    defaults.locale = o.locale;
  }
  if (o.timezoneId !== undefined) {
    if (!TZ_RE.test(o.timezoneId)) throw new ConfigurationError(`invalid timezone ${JSON.stringify(o.timezoneId)}`);
    defaults.timezoneId = o.timezoneId;
  }
  if (o.viewport !== undefined) {
    if (o.viewport && (o.viewport.width < 200 || o.viewport.height < 200 || o.viewport.width > 10000 || o.viewport.height > 10000)) {
      throw new ConfigurationError("viewport dimensions must be between 200 and 10000 pixels");
    }
    defaults.viewport = o.viewport;
  }
  if (o.permissions?.length) defaults.permissions = o.permissions;
  return defaults;
}

/** Resolve executable, proxy (starting the SOCKS5 bridge when needed) and switches. */
export async function planLaunch(o: EnigmaLaunchOptions): Promise<Plan> {
  const defaults = contextDefaults(o);
  const upstream = o.proxy ? parseProxy(o.proxy) : undefined;
  const executablePath = await resolveExecutable({ executablePath: o.executablePath, autoInstall: o.autoInstall });
  let bridge: Socks5Bridge | undefined;
  let effective = upstream;
  if (upstream?.requiresBridge) {
    bridge = await new Socks5Bridge(upstream).start();
    effective = new ProxyConfig("socks5", bridge.host, bridge.port!, undefined, undefined, upstream.bypass);
  }
  try {
    const webrtcPolicy = resolveWebRtcPolicy(o.webrtcPolicy ?? "auto", effective);
    const args = buildArgs({
      proxy: effective,
      webrtcPolicy,
      blockLocalDns: o.blockLocalDns,
      extraArgs: o.args,
      allowInsecureArgs: o.allowInsecureArgs,
    });
    return {
      info: { executablePath, proxy: upstream, args, webrtcPolicy, bridge },
      playwrightProxy: effective?.toPlaywright(),
      contextDefaults: defaults,
    };
  } catch (err) {
    await bridge?.stop();
    throw err;
  }
}

function checkSandbox(o: EnigmaLaunchOptions): void {
  if (o.playwright?.chromiumSandbox === false && !o.allowInsecureArgs) {
    throw new LaunchError("disabling the Chromium sandbox requires allowInsecureArgs: true");
  }
}

function wrapLaunchError(err: unknown, executablePath: string): EnigmaBrowserError {
  if (err instanceof EnigmaBrowserError) return err;
  const message = (err as Error)?.message?.split("\n")[0] ?? String(err);
  return new LaunchError(`failed to launch browser: ${message}`, { details: { executablePath }, cause: err });
}

/** Launch a browser with ephemeral contexts. */
export async function launch(options: EnigmaLaunchOptions = {}): Promise<EnigmaBrowser> {
  checkSandbox(options);
  const plan = await planLaunch(options);
  let browser: Browser;
  try {
    browser = await chromium.launch({
      chromiumSandbox: true,
      ...options.playwright,
      executablePath: plan.info.executablePath,
      headless: options.headless ?? true,
      args: plan.info.args,
      proxy: plan.playwrightProxy,
      timeout: options.timeout ?? 30_000,
    });
  } catch (err) {
    await plan.info.bridge?.stop();
    throw wrapLaunchError(err, plan.info.executablePath);
  }
  browser.once("disconnected", () => void plan.info.bridge?.stop());
  const newContext = browser.newContext.bind(browser);
  const newPage = browser.newPage.bind(browser);
  browser.newContext = (opts?: BrowserContextOptions) => newContext({ ...plan.contextDefaults, ...opts });
  browser.newPage = (opts?: BrowserContextOptions) => newPage({ ...plan.contextDefaults, ...opts });
  Object.defineProperty(browser, "enigma", { value: plan.info, enumerable: false });
  return browser as EnigmaBrowser;
}

/** Launch a browser with a persistent (or temporary) profile directory. */
export async function launchPersistentContext(options: EnigmaPersistentOptions = {}): Promise<EnigmaPersistentContext> {
  checkSandbox(options);
  let tempDir: string | undefined;
  let userDataDir: string;
  if (options.userDataDir) {
    userDataDir = resolve(options.userDataDir);
    mkdirSync(userDataDir, { recursive: true });
  } else {
    tempDir = userDataDir = mkdtempSync(`${ensureDir(tempProfilesDir())}/profile-`);
  }
  const cleanupTemp = () => {
    if (tempDir) rmSync(tempDir, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 });
  };
  let plan: Plan;
  try {
    plan = await planLaunch(options);
  } catch (err) {
    cleanupTemp();
    throw err;
  }
  plan.info.userDataDir = userDataDir;
  writePreferences(
    userDataDir,
    privacyPreferences({
      blockThirdPartyCookies: options.blockThirdPartyCookies,
      doNotTrack: options.doNotTrack,
      webrtcPolicy: plan.info.webrtcPolicy,
    }),
  );
  let context: BrowserContext;
  try {
    context = await chromium.launchPersistentContext(userDataDir, {
      chromiumSandbox: true,
      ...options.playwright,
      ...plan.contextDefaults,
      ...options.context,
      executablePath: plan.info.executablePath,
      headless: options.headless ?? true,
      args: plan.info.args,
      proxy: plan.playwrightProxy,
      timeout: options.timeout ?? 30_000,
    });
  } catch (err) {
    await plan.info.bridge?.stop();
    cleanupTemp();
    throw wrapLaunchError(err, plan.info.executablePath);
  }
  const close = context.close.bind(context);
  let released: Promise<void> | undefined;
  // Runs after the browser process has exited (Playwright resolves close() then), or when the
  // context closes on its own (window closed / crash). Chromium may still flush files briefly,
  // so temporary-profile removal retries and never throws from an event handler.
  const release = () =>
    (released ??= (async () => {
      await plan.info.bridge?.stop();
      if (tempDir) {
        await rm(tempDir, { recursive: true, force: true, maxRetries: 20, retryDelay: 250 }).catch((err) => {
          process.emitWarning(`EnigmaBrowser: could not remove temporary profile ${tempDir}: ${(err as Error).message}`);
        });
      }
    })());
  context.once("close", () => {
    setTimeout(() => void release(), 500).unref();
  });
  context.close = async (opts?: { reason?: string }) => {
    await close(opts);
    await release();
  };
  Object.defineProperty(context, "enigma", { value: plan.info, enumerable: false });
  return context as EnigmaPersistentContext;
}
