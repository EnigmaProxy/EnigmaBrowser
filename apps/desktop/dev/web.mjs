// `npm run dev:web` — run the Desktop Manager UI in a regular browser against the real CLI.
// Starts the development bridge and a Vite dev server that proxies /bridge/invoke to it,
// injecting the bridge token server-side so page scripts never see it.
import { fileURLToPath } from "node:url";
import { createServer } from "vite";
import { startBridge } from "./bridge.mjs";

const port = Number(process.env.EB_WEB_PORT || 5173);
const origins = [`http://localhost:${port}`, `http://127.0.0.1:${port}`];
const bridge = await startBridge({ allowedOrigins: origins });

const appRoot = fileURLToPath(new URL("..", import.meta.url));
const server = await createServer({
  root: appRoot, // independent of the directory dev:web is started from
  configFile: fileURLToPath(new URL("../vite.config.ts", import.meta.url)),
  server: {
    port,
    strictPort: true,
    host: "127.0.0.1",
    proxy: {
      "/bridge/invoke": {
        target: `http://127.0.0.1:${bridge.port}`,
        rewrite: () => "/invoke",
        headers: { "x-eb-token": bridge.token },
      },
    },
  },
});
await server.listen();
console.log(`[dev:web] Desktop Manager UI on http://127.0.0.1:${port} (bridge -> ${process.env.ENIGMABROWSER_CLI || "enigmabrowser"})`);

const shutdown = async () => {
  bridge.close();
  await server.close();
  process.exit(0);
};
process.on("SIGINT", shutdown);
process.on("SIGTERM", shutdown);
