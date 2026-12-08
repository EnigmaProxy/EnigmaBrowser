// The SDK also ships a CommonJS build.
//   node commonjs.cjs
const { launch, VERSION } = require("enigmabrowser");

(async () => {
  const browser = await launch();
  try {
    const page = await browser.newPage();
    await page.setContent("<title>hello from CommonJS</title>");
    console.log(`enigmabrowser ${VERSION}:`, await page.title());
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
