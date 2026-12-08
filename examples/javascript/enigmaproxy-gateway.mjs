// Build an EnigmaProxy gateway proxy with targeting and a sticky session.
//   EP_USER=... EP_PASS=... node enigmaproxy-gateway.mjs [--open]
// Host, port and username syntax come from EnigmaProxy's published documentation.
// Proxies: https://enigmaproxy.net/?tracking=enigmabrowser
import { buildGatewayProxy, launch } from "enigmabrowser";

const { EP_USER, EP_PASS } = process.env;
if (!EP_USER || !EP_PASS) {
  console.error("set EP_USER and EP_PASS to your EnigmaProxy proxy credentials");
  process.exit(2);
}
const proxy = buildGatewayProxy({
  product: "residential", username: EP_USER, password: EP_PASS,
  country: "US", session: "auto", sessionMinutes: 30,
});
console.log("proxy:", proxy.toString()); // password redacted

if (process.argv.includes("--open")) {
  const browser = await launch({ proxy });
  try {
    const page = await browser.newPage();
    await page.goto("https://example.com");
    console.log("title:", await page.title());
  } finally {
    await browser.close();
  }
}
