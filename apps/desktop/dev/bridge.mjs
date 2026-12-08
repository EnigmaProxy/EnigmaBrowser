// DEVELOPMENT-ONLY bridge so the Desktop Manager UI can run in a normal browser
// (`npm run dev:web`) against the REAL `enigmabrowser` CLI. It implements the same
// commands.json contract as the Tauri backend (src-tauri/src/commands.rs).
// It is never bundled into release builds.
//
// Security: listens on 127.0.0.1 only; every request must carry the per-run random
// token (added server-side by the Vite proxy, never exposed to page scripts) and an
// Origin header matching the dev server, which blocks cross-site requests (CSRF).
import { spawn } from "node:child_process";
import { randomBytes, timingSafeEqual } from "node:crypto";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createInterface } from "node:readline";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { buildArgv, CommandError } from "../shared/argv.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const spec = JSON.parse(readFileSync(join(here, "..", "commands.json"), "utf8"));

/**
 * Start the bridge. Returns { port, token, close }.
 * @param {{ cli?: string, port?: number, allowedOrigins: string[] }} options
 */
export function startBridge({ cli = process.env.ENIGMABROWSER_CLI || "enigmabrowser", port = 0, allowedOrigins }) {
  const token = randomBytes(24).toString("hex");

  // --- persistent rpc sidecar for fast commands ------------------------------
  let rpc;
  let nextId = 1;
  const pending = new Map();
  function ensureRpc() {
    if (rpc && rpc.exitCode === null && !rpc.killed) return rpc;
    rpc = spawn(cli, ["rpc"], { stdio: ["pipe", "pipe", "inherit"], windowsHide: true });
    rpc.on("error", (err) => {
      for (const [, p] of pending) p.reject(new Error(`cannot start ${cli}: ${err.message}`));
      pending.clear();
    });
    rpc.on("exit", () => {
      for (const [, p] of pending) p.reject(new Error("CLI sidecar exited"));
      pending.clear();
    });
    createInterface({ input: rpc.stdout }).on("line", (line) => {
      let msg;
      try {
        msg = JSON.parse(line);
      } catch {
        console.error(`[dev-bridge] unexpected sidecar output: ${line}`);
        return;
      }
      pending.get(msg.id)?.resolve(msg);
      pending.delete(msg.id);
    });
    return rpc;
  }
  function callRpc(argv, stdin) {
    const id = nextId++;
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject });
      ensureRpc().stdin.write(JSON.stringify({ id, argv, stdin }) + "\n");
    });
  }
  function callProcess(argv, stdin) {
    return new Promise((resolve, reject) => {
      const child = spawn(cli, argv, { stdio: ["pipe", "pipe", "pipe"], windowsHide: true });
      let stdout = "";
      let stderr = "";
      child.stdout.on("data", (d) => (stdout += d));
      child.stderr.on("data", (d) => (stderr += d));
      child.on("error", (err) => reject(new Error(`cannot start ${cli}: ${err.message}`)));
      child.on("close", (code) => resolve({ code, stdout, stderr }));
      child.stdin.end(stdin ?? "");
    });
  }

  // --- launched profiles (long-running CLI processes) -------------------------
  const children = new Set();
  function spawnLaunch(argv) {
    const child = spawn(cli, argv, { stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
    children.add(child);
    let stderr = "";
    child.stderr.on("data", (d) => (stderr += d));
    return new Promise((resolve, reject) => {
      let settled = false;
      createInterface({ input: child.stdout }).on("line", (line) => {
        if (!settled && line.startsWith("Browser running")) {
          settled = true;
          resolve({ pid: child.pid });
        }
      });
      child.on("error", (err) => {
        settled = true;
        reject(new Error(`cannot start ${cli}: ${err.message}`));
      });
      child.on("close", (code) => {
        children.delete(child);
        if (!settled) {
          settled = true;
          reject(new CommandError(stderr.trim() || `launch exited with code ${code}`));
        }
      });
    });
  }

  async function handle(body) {
    if (!body || typeof body.name !== "string") throw new CommandError("malformed request");
    if (body.kind === "spawn") {
      const command = Object.hasOwn(spec.spawn, body.name) ? spec.spawn[body.name] : undefined;
      if (!command) throw new CommandError(`unknown command ${body.name}`);
      const { argv } = buildArgv(command, body.params ?? {});
      return await spawnLaunch(argv);
    }
    const command = Object.hasOwn(spec.commands, body.name) ? spec.commands[body.name] : undefined;
    if (!command) throw new CommandError(`unknown command ${body.name}`);
    const { argv, stdin } = buildArgv(command, body.params ?? {});
    const result = command.mode === "process" ? await callProcess(argv, stdin) : await callRpc(argv, stdin);
    const allowed = [0, ...(command.allow_nonzero ?? [])];
    if (!allowed.includes(result.code)) {
      const message = (result.stderr || result.stdout).trim().replace(/^error: /, "");
      throw new CommandError(message || `command failed with code ${result.code}`);
    }
    if (command.output !== "json") return result.stdout.trim();
    return result.stdout.trim() ? JSON.parse(result.stdout) : null;
  }

  const server = createServer((req, res) => {
    const supplied = Buffer.from(String(req.headers["x-eb-token"] ?? ""));
    const expected = Buffer.from(token);
    const origin = String(req.headers.origin ?? "");
    const authorized = supplied.length === expected.length && timingSafeEqual(supplied, expected);
    if (req.method !== "POST" || req.url !== "/invoke" || !authorized || !allowedOrigins.includes(origin)
        || !String(req.headers["content-type"] ?? "").startsWith("application/json")) {
      res.writeHead(403).end();
      return;
    }
    let raw = "";
    req.setEncoding("utf8");
    req.on("data", (c) => {
      raw += c;
      if (raw.length > 1_000_000) req.destroy();
    });
    req.on("end", async () => {
      let reply;
      try {
        reply = { ok: true, data: await handle(JSON.parse(raw)) };
      } catch (err) {
        reply = { ok: false, error: err instanceof Error ? err.message : String(err) };
      }
      res.writeHead(200, { "Content-Type": "application/json", "Cache-Control": "no-store" }).end(JSON.stringify(reply));
    });
  });

  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, "127.0.0.1", () => {
      resolve({
        port: server.address().port,
        token,
        close() {
          server.close();
          rpc?.kill();
          // Launched browsers are independent sessions; they keep running and can be
          // stopped from the UI or with `enigmabrowser profiles stop`.
        },
      });
    });
  });
}
