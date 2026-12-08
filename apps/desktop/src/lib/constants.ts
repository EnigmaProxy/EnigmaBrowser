export const REFERRAL_URL = "https://enigmaproxy.net/?tracking=enigmabrowser";

export const WEBRTC_POLICIES = [
  { value: "auto", label: "Automatic (recommended)", hint: "Proxy set: only proxied UDP. No proxy: public interface only." },
  { value: "disable_non_proxied_udp", label: "Disable non-proxied UDP", hint: "Strictest: WebRTC only over the proxy." },
  { value: "default_public_interface_only", label: "Public interface only", hint: "Never exposes local network addresses." },
  { value: "default_public_and_private_interfaces", label: "Public and private interfaces", hint: "Exposes local addresses." },
  { value: "default", label: "Chromium default", hint: "Exposes all interfaces." },
] as const;

export const PERMISSIONS = [
  "geolocation", "notifications", "camera", "microphone", "clipboard-read", "clipboard-write", "midi", "midi-sysex",
  "background-sync", "ambient-light-sensor", "accelerometer", "gyroscope", "magnetometer", "accessibility-events",
  "payment-handler", "storage-access", "local-fonts",
] as const;

/** Display names for a profile's `browser` setting (mirrors enigmabrowser.system_browsers.NAMES). */
export const BROWSER_NAMES: Record<string, string> = {
  "chrome-for-testing": "Chrome for Testing", chrome: "Google Chrome", "chrome-beta": "Google Chrome Beta",
  "chrome-dev": "Google Chrome Dev", "chrome-canary": "Google Chrome Canary", edge: "Microsoft Edge",
  "edge-beta": "Microsoft Edge Beta", "edge-dev": "Microsoft Edge Dev", "edge-canary": "Microsoft Edge Canary",
  brave: "Brave", "brave-beta": "Brave Beta", "brave-nightly": "Brave Nightly", chromium: "Chromium", vivaldi: "Vivaldi",
};
