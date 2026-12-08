// Drive EnigmaBrowser with Puppeteer (needs puppeteer-core, installed by this folder's package.json).
//   node puppeteer.mjs [PROXY_URL]
import { launch } from "enigmabrowser/puppeteer";

const browser = await launch({ proxy: process.argv[2], timezoneId: "Europe/Berlin" });
try {
  const page = (await browser.pages())[0] ?? (await browser.newPage());
  await page.goto("https://example.com");
  console.log("title:", JSON.stringify(await page.title()));
  console.log("time zone:", await page.evaluate(() => Intl.DateTimeFormat().resolvedOptions().timeZone));
} finally {
  await browser.close();
}
