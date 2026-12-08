// Open a page in an ephemeral EnigmaBrowser and print its title.
//   node basic.mjs [URL] [PROXY_URL]
import { launch } from "enigmabrowser";

const [url = "https://example.com", proxy] = process.argv.slice(2);
const browser = await launch({ proxy });
try {
  const page = await browser.newPage();
  await page.goto(url);
  console.log("title:", JSON.stringify(await page.title()));
  console.log("browser:", browser.version());
} finally {
  await browser.close();
}
