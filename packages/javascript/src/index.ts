/**
 * EnigmaBrowser by EnigmaProxy — privacy-focused Chromium automation for Node.js.
 * https://enigmaproxy.net/?tracking=enigmabrowser
 */
export { VERSION } from "./version.js";
export { launch, launchPersistentContext, planLaunch } from "./launcher.js";
export type { EnigmaBrowser, EnigmaPersistentContext, EnigmaLaunchOptions, EnigmaPersistentOptions, EnigmaInfo } from "./launcher.js";
export {
  install,
  installed,
  defaultInstallation,
  resolveExecutable,
  resolveRelease,
  verifyInstallation,
  verifyManifestSignature,
  platformKey,
} from "./installer.js";
export type { Installation, Release, InstallOptions, ProgressCallback } from "./installer.js";
export { ProxyConfig, parseProxy } from "./proxy.js";
export type { ProxyInput, ProxyOptions, ProxyScheme } from "./proxy.js";
export { Socks5Bridge } from "./bridge.js";
export { buildArgs, privacyPreferences, WEBRTC_POLICIES } from "./flags.js";
export type { WebRtcPolicy } from "./flags.js";
export {
  buildGatewayProxy, EnigmaProxyClient, ProviderError, ProviderAuthError, products as enigmaProxyProducts, REFERRAL_URL,
  buildGeneratePayload, parseProxyLine, formatProxyLine, parsePackage, parsePackages, packageToSafeJSON,
  PROXY_LINE_FORMATS, DEFAULT_PROXY_LINE_FORMAT,
  LOCATION_PRODUCTS, locationProductFor, targetingFor, checkTargeting, parseLocations, locationLabel, findLocation,
  ASSIGNED_IP_PRODUCTS, isAssignedIpProduct, packageStatus, socks5Port, assignedProxies,
} from "./enigmaproxy.js";
export type {
  GatewayOptions, EnigmaProduct, GenerateOptions, ProxyLineFormat, CustomerPackage, PackageConnection, GeneratedProxies,
  Location, LocationKind, LocationProduct, LocationTargeting, PackageState,
} from "./enigmaproxy.js";
export { loadConfig } from "./config.js";
export type { EnigmaConfig } from "./config.js";
export { home } from "./paths.js";
export * from "./errors.js";

/** Ensure a browser is installed (useful in Docker builds / CI). Returns the executable path. */
export async function ensureBrowser(): Promise<string> {
  const { resolveExecutable } = await import("./installer.js");
  return resolveExecutable({ autoInstall: true });
}
