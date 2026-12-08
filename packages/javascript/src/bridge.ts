/**
 * Local SOCKS5 bridge: unauthenticated SOCKS5 on 127.0.0.1 -> authenticated SOCKS5 upstream (RFC 1929).
 * Hostnames are forwarded unresolved; UDP ASSOCIATE and BIND are refused. See the Python SDK for details.
 */
import { createServer, connect, type Server, type Socket } from "node:net";
import { ProxyConfig } from "./proxy.js";
import { ProxyError } from "./errors.js";

const REP = { SUCCEEDED: 0, GENERAL_FAILURE: 1, HOST_UNREACHABLE: 4, COMMAND_NOT_SUPPORTED: 7, ADDRESS_NOT_SUPPORTED: 8 };

/** Buffered reader over a socket for exact-length protocol reads. */
class Reader {
  private buffer = Buffer.alloc(0);
  private waiters: (() => void)[] = [];
  private ended = false;

  constructor(private readonly socket: Socket) {
    socket.on("data", this.onData);
    socket.on("end", () => this.finish());
    socket.on("close", () => this.finish());
    socket.on("error", () => this.finish());
  }

  private onData = (chunk: Buffer) => {
    this.buffer = Buffer.concat([this.buffer, chunk]);
    this.wake();
  };

  private finish() {
    this.ended = true;
    this.wake();
  }

  private wake() {
    const waiters = this.waiters;
    this.waiters = [];
    waiters.forEach((w) => w());
  }

  async read(n: number): Promise<Buffer> {
    while (this.buffer.length < n) {
      if (this.ended) throw new Error("connection closed during handshake");
      await new Promise<void>((r) => this.waiters.push(r));
    }
    const out = this.buffer.subarray(0, n);
    this.buffer = this.buffer.subarray(n);
    return out;
  }

  /** Stop buffering and hand any leftover bytes back for piping. */
  detach(): Buffer {
    this.socket.off("data", this.onData);
    const rest = this.buffer;
    this.buffer = Buffer.alloc(0);
    return rest;
  }
}

class HandshakeError extends Error {
  constructor(readonly reply: number, message: string) {
    super(message);
  }
}

async function readAddress(reader: Reader, atyp: number): Promise<Buffer> {
  if (atyp === 1) return Buffer.concat([Buffer.from([atyp]), await reader.read(6)]);
  if (atyp === 4) return Buffer.concat([Buffer.from([atyp]), await reader.read(18)]);
  if (atyp === 3) {
    const len = await reader.read(1);
    return Buffer.concat([Buffer.from([atyp]), len, await reader.read(len[0]! + 2)]);
  }
  throw new HandshakeError(REP.ADDRESS_NOT_SUPPORTED, `unsupported address type ${atyp}`);
}

function failureReply(code: number): Buffer {
  return Buffer.from([5, code, 0, 1, 0, 0, 0, 0, 0, 0]);
}

export class Socks5Bridge {
  private server?: Server;
  private sockets = new Set<Socket>();
  port?: number;
  connectionsTotal = 0;

  constructor(readonly upstream: ProxyConfig, readonly host = "127.0.0.1", readonly connectTimeoutMs = 20_000) {
    if (upstream.scheme !== "socks5") throw new ProxyError("Socks5Bridge requires a socks5 upstream proxy");
  }

  get localProxy(): ProxyConfig {
    if (this.port === undefined) throw new ProxyError("bridge is not running");
    return new ProxyConfig("socks5", this.host, this.port);
  }

  async start(): Promise<this> {
    if (this.server) return this;
    const server = createServer((socket) => void this.handle(socket));
    await new Promise<void>((resolve, reject) => {
      server.once("error", reject);
      server.listen(0, this.host, () => resolve());
    });
    this.server = server;
    const address = server.address();
    if (!address || typeof address === "string") throw new ProxyError("bridge failed to bind");
    this.port = address.port;
    return this;
  }

  async stop(): Promise<void> {
    const server = this.server;
    if (!server) return;
    this.server = undefined;
    for (const s of this.sockets) s.destroy();
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }

  private track(socket: Socket) {
    this.sockets.add(socket);
    socket.on("close", () => this.sockets.delete(socket));
    socket.on("error", () => socket.destroy());
  }

  private async handle(client: Socket): Promise<void> {
    this.track(client);
    this.connectionsTotal++;
    const reader = new Reader(client);
    let upstream: Socket | undefined;
    try {
      const [ver, nmethods] = await reader.read(2);
      if (ver !== 5) return void client.destroy();
      const methods = await reader.read(nmethods!);
      if (!methods.includes(0)) {
        client.end(Buffer.from([5, 0xff]));
        return;
      }
      client.write(Buffer.from([5, 0]));
      const [v2, cmd, , atyp] = await reader.read(4);
      if (v2 !== 5) return void client.destroy();
      let bound: Buffer;
      try {
        const address = await readAddress(reader, atyp!);
        if (cmd !== 1) throw new HandshakeError(REP.COMMAND_NOT_SUPPORTED, `SOCKS command ${cmd} refused (CONNECT only)`);
        ({ socket: upstream, bound } = await this.openUpstream(address));
      } catch (err) {
        const code = err instanceof HandshakeError ? err.reply : REP.GENERAL_FAILURE;
        client.end(failureReply(code));
        return;
      }
      client.write(Buffer.concat([Buffer.from([5, 0, 0]), bound]));
      const rest = reader.detach();
      if (rest.length) upstream.write(rest);
      client.pipe(upstream);
      upstream.pipe(client);
    } catch {
      client.destroy();
      upstream?.destroy();
    }
  }

  private openUpstream(address: Buffer): Promise<{ socket: Socket; bound: Buffer }> {
    const up = this.upstream;
    return new Promise((resolve, reject) => {
      const socket = connect({ host: up.host, port: up.port });
      this.track(socket);
      const timer = setTimeout(() => {
        socket.destroy();
        reject(new HandshakeError(REP.HOST_UNREACHABLE, "upstream proxy timed out"));
      }, this.connectTimeoutMs);
      socket.once("error", (err) => {
        clearTimeout(timer);
        reject(new HandshakeError(REP.GENERAL_FAILURE, `cannot reach upstream proxy: ${err.message}`));
      });
      socket.once("connect", async () => {
        const reader = new Reader(socket);
        try {
          socket.write(Buffer.from([5, 1, 2]));
          const [ver, method] = await reader.read(2);
          if (ver !== 5 || method !== 2) throw new HandshakeError(REP.GENERAL_FAILURE, "upstream did not accept username/password auth");
          const user = Buffer.from(up.username ?? "");
          const pass = Buffer.from(up.password ?? "");
          socket.write(Buffer.concat([Buffer.from([1, user.length]), user, Buffer.from([pass.length]), pass]));
          const [, status] = await reader.read(2);
          if (status !== 0) throw new HandshakeError(REP.GENERAL_FAILURE, "upstream proxy rejected the credentials");
          socket.write(Buffer.concat([Buffer.from([5, 1, 0]), address]));
          const [, rep, , atyp] = await reader.read(4);
          const bound = await readAddress(reader, atyp!);
          if (rep !== REP.SUCCEEDED) throw new HandshakeError(rep!, `upstream refused the destination (reply ${rep})`);
          const rest = reader.detach();
          clearTimeout(timer);
          if (rest.length) socket.unshift(rest);
          resolve({ socket, bound });
        } catch (err) {
          clearTimeout(timer);
          socket.destroy();
          reject(err);
        }
      });
    });
  }
}
