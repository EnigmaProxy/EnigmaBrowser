// Keep cookies and storage between runs. Run twice to see the counter increase.
//   node persistent.mjs ./my-profile [PROXY_URL]
import { launchPersistentContext } from "enigmabrowser";

const [userDataDir, proxy] = process.argv.slice(2);
if (!userDataDir) {
  console.error("usage: node persistent.mjs PROFILE_DIR [PROXY_URL]");
  process.exit(2);
}
const ctx = await launchPersistentContext({ userDataDir, proxy, locale: "en-US", timezoneId: "America/New_York" });
try {
  const page = ctx.pages()[0] ?? (await ctx.newPage());
  await page.goto("https://example.com");
  const visits = Number((await page.evaluate(() => localStorage.getItem("eb-example-visits"))) ?? 0) + 1;
  await page.evaluate((v) => localStorage.setItem("eb-example-visits", String(v)), visits);
  console.log(`visit number ${visits} for this profile`);
  console.log("time zone:", await page.evaluate(() => Intl.DateTimeFormat().resolvedOptions().timeZone));
} finally {
  await ctx.close();
}
