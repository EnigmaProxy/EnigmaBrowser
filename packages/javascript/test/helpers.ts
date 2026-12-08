/** Test-only servers: a loopback SOCKS5/HTTP proxy that answers *.enigma-probe.test itself, and an echo site. */
import { createServer as createHttpServer, type Server as HttpServer } from "node:http";
import { createServer, type Server, type Socket } from "node:net";
import { existsSync } from "node:fs";


export interface SeenRequest {
  protocol: string;
  host: string;
  authenticated: boolean;
}

function probeResponse(host: string, protocol: string): Buffer {
  const body = JSON.stringify({ probe: "enigma-test-proxy", host, protocol });
  return Buffer.from(`HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: ${Buffer.byteLength(body)}\r\n\r\n${body}`);
}

export class TestProxy {
  readonly requests: SeenRequest[] = [];
  private server?: Server;
  port = 0;

  constructor(readonly username?: string, readonly password?: string) {}

  async start(): Promise<this> {
    this.server = createServer((socket) => this.handle(socket));
    await new Promise<void>((r) => this.server!.listen(0, "127.0.0.1", r));
    this.port = (this.server.address() as { port: number }).port;
    return this;
  }

  async stop(): Promise<void> {
    await new Promise<void>((r) => this.server?.close(() => r()) ?? r());
  }

  private handle(socket: Socket): void {
    let buf = Buffer.alloc(0);
    let stage: "greet" | "auth" | "request" | "http" | "probe" = "greet";
    let authenticated = false;
    socket.on("error", () => socket.destroy());
    socket.on("data", (chunk) => {
      buf = Buffer.concat([buf, chunk]);
      for (;;) {
        if (stage === "greet") {
          if (buf.length < 1) return;
          if (buf[0] !== 5) {
            stage = "http";
            continue;
          }
          if (buf.length < 2 || buf.length < 2 + buf[1]!) return;
          const methods = buf.subarray(2, 2 + buf[1]!);
          buf = buf.subarray(2 + buf[1]!);
          if (this.username !== undefined) {
            if (!methods.includes(2)) return void socket.end(Buffer.from([5, 0xff]));
            socket.write(Buffer.from([5, 2]));
            stage = "auth";
          } else {
            socket.write(Buffer.from([5, 0]));
            stage = "request";
          }
        } else if (stage === "auth") {
          if (buf.length < 2) return;
          const ulen = buf[1]!;
          if (buf.length < 3 + ulen) return;
          const plen = buf[2 + ulen]!;
          if (buf.length < 3 + ulen + plen) return;
          const user = buf.subarray(2, 2 + ulen).toString();
          const pass = buf.subarray(3 + ulen, 3 + ulen + plen).toString();
          buf = buf.subarray(3 + ulen + plen);
          if (user !== this.username || pass !== this.password) return void socket.end(Buffer.from([1, 1]));
          authenticated = true;
          socket.write(Buffer.from([1, 0]));
          stage = "request";
        } else if (stage === "request") {
          if (buf.length < 5) return;
          const cmd = buf[1]!;
          if (buf[3] !== 3) return void socket.end(Buffer.from([5, 8, 0, 1, 0, 0, 0, 0, 0, 0]));
          const len = buf[4]!;
          if (buf.length < 5 + len + 2) return;
          const host = buf.subarray(5, 5 + len).toString();
          buf = buf.subarray(7 + len);
          if (cmd !== 1) return void socket.end(Buffer.from([5, 7, 0, 1, 0, 0, 0, 0, 0, 0]));
          this.requests.push({ protocol: "socks5-domain", host, authenticated });
          socket.write(Buffer.from([5, 0, 0, 1, 127, 0, 0, 1, 0, 0]));
          stage = "probe";
          (socket as Socket & { probeHost?: string }).probeHost = host;
        } else if (stage === "probe") {
          if (!buf.includes("\r\n\r\n")) return;
          socket.end(probeResponse((socket as Socket & { probeHost?: string }).probeHost!, "socks5"));
          return;
        } else {
          const text = buf.toString("latin1");
          const end = text.indexOf("\r\n\r\n");
          if (end < 0) return;
          const [line, ...headers] = text.slice(0, end).split("\r\n");
          const target = line!.split(" ")[1]!;
          const auth = headers.find((h) => h.toLowerCase().startsWith("proxy-authorization:"));
          const expected = this.username !== undefined ? `Basic ${Buffer.from(`${this.username}:${this.password}`).toString("base64")}` : undefined;
          if (expected && auth?.split(":").slice(1).join(":").trim() !== expected) {
            return void socket.end("HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm=\"t\"\r\nContent-Length: 0\r\n\r\n");
          }
          const host = new URL(target).hostname;
          this.requests.push({ protocol: "http", host, authenticated: Boolean(expected) });
          socket.end(probeResponse(host, "http"));
          return;
        }
      }
    });
  }
}

export async function startSite(): Promise<{ server: HttpServer; url: (p: string) => string }> {
  const server = createHttpServer((req, res) => {
    if (req.url === "/echo") {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ headers: req.headers }));
    } else {
      res.writeHead(200, { "Content-Type": "text/html" });
      res.end("<!doctype html><title>probe</title><p>ok</p>");
    }
  });
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
  const port = (server.address() as { port: number }).port;
  return { server, url: (p: string) => `http://127.0.0.1:${port}${p}` };
}

/** Browser for integration tests: ENIGMABROWSER_TEST_EXECUTABLE, else the repo dev home install. */
export function testBrowser(): string | undefined {
  const explicit = process.env.ENIGMABROWSER_TEST_EXECUTABLE;
  if (explicit && existsSync(explicit)) return explicit;
  return undefined;
}

