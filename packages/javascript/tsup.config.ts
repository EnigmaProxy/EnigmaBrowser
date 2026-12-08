import { defineConfig } from "tsup";

export default defineConfig([
  {
    entry: { index: "src/index.ts", puppeteer: "src/puppeteer.ts" },
    format: ["esm", "cjs"],
    dts: true,
    sourcemap: true,
    clean: true,
    target: "node18",
    external: ["playwright-core", "puppeteer-core", "yauzl"],
  },
  {
    entry: { cli: "src/cli.ts" },
    format: ["esm"],
    target: "node18",
    external: ["playwright-core", "yauzl"],
  },
]);
