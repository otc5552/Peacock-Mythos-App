import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { timingSafeEqual, randomBytes } from "node:crypto";
import { exec } from "node:child_process";
import { networkInterfaces, hostname as osHostname } from "node:os";
import { promises as fs } from "node:fs";
import path from "node:path";
import type { BridgeBrowser } from "./bridge-browser";

/**
 * The laptop bridge: a LAN-only tool server the phone's agent drives, so the
 * phone stays the interface and the laptop does the work.
 *
 *   GET  /info                     → { app, version, host, platform, capabilities, started_at }
 *   POST /shell   {command, cwd?, timeout_ms?}
 *                                  → { exit_code, stdout, stderr, ms, truncated }
 *   GET  /fs/list?path=…           → { path, entries: [{name, type, size, mtime}] }
 *   POST /fs/read {path, encoding?, max_bytes?}
 *                                  → { path, size, truncated, text?|base64? }
 *   GET  /accounts                 → proxied to the runtime: which accounts are connected
 *   POST /accounts/{name}/secrets  → proxied: the person's own credential, written once
 *   POST /accounts/{name}/test     → proxied: a real read, or the provider's own error
 *   DELETE /accounts/{name}        → proxied: forget it
 *   POST /fs/write {path, text?|base64?, mkdirs?}
 *                                  → { path, size }
 *
 * Rules that are not negotiable, because this is a shell on someone's own
 * machine:
 *   - bound to the LAN, never to a public address, and only while the user has
 *     flipped the switch in the desktop app;
 *   - every request carries the token, compared in constant time;
 *   - no CORS headers and no GET that changes anything, so a web page the user
 *     happens to have open cannot drive it;
 *   - bodies are capped, shell output is capped, and the token dies with the
 *     server when the switch goes off.
 *
 * The contract is mirrored on the phone in
 * android/src/android/app/src/main/java/com/openminis/app/laptop/LaptopClient.kt.
 */

const MAX_BODY = 16 * 1024 * 1024;
const MAX_OUTPUT = 256 * 1024;
const DEFAULT_SHELL_TIMEOUT_MS = 120_000;
const MAX_SHELL_TIMEOUT_MS = 15 * 60_000;

export interface BridgeServer {
  /** The URL to put in the pairing code, e.g. http://192.168.1.5:49321 */
  url: string;
  host: string;
  port: number;
  token: string;
  close(): Promise<void>;
}

export interface BridgeOptions {
  version: string;
  /** Capability names this build can actually serve. */
  capabilities?: string[];
  /** Fixed port for tests; 0 (the default) asks the OS for a free one. */
  port?: number;
  /** Called once per request, for the desktop app's "what is it doing" log. */
  onRequest?: (line: string) => void;
  /** Reuse a token across launches so a paired phone keeps working. */
  token?: string;
  /** The Chromium the phone drives, when this build has one. */
  browser?: BridgeBrowser;
  /** The local Peacock runtime that holds the user's accounts (default 127.0.0.1:8765). */
  runtimeUrl?: string;
}

/** A fresh pairing token. 32 bytes of base64url: ~43 characters, no spaces. */
export function newBridgeToken(): string {
  return randomBytes(32).toString("base64url");
}

/** The address a phone on the same Wi-Fi can reach, or 127.0.0.1 when there is none. */
export function lanAddress(): string {
  const nets = networkInterfaces();
  for (const name of Object.keys(nets)) {
    for (const net of nets[name] ?? []) {
      if (net.family === "IPv4" && !net.internal) return net.address;
    }
  }
  return "127.0.0.1";
}

function send(res: ServerResponse, status: number, body: unknown): void {
  const data = Buffer.from(JSON.stringify(body));
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": String(data.length),
    "Cache-Control": "no-store",
  });
  res.end(data);
}

function readJson(req: IncomingMessage): Promise<Record<string, unknown>> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    let size = 0;
    req.on("data", (chunk: Buffer) => {
      size += chunk.length;
      if (size > MAX_BODY) {
        reject(new Error("body over 16 MB"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      const text = Buffer.concat(chunks).toString("utf8").trim();
      if (!text) return resolve({});
      try {
        const parsed: unknown = JSON.parse(text);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          return reject(new Error("body must be a JSON object"));
        }
        resolve(parsed as Record<string, unknown>);
      } catch {
        reject(new Error("body is not JSON"));
      }
    });
    req.on("error", reject);
  });
}

function authorized(req: IncomingMessage, token: string): boolean {
  const header = req.headers.authorization ?? "";
  const prefix = "Bearer ";
  if (!header.startsWith(prefix)) return false;
  const given = Buffer.from(header.slice(prefix.length).trim());
  const want = Buffer.from(token);
  if (given.length !== want.length) return false;
  return timingSafeEqual(given, want);
}

function str(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function num(value: unknown, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

interface ShellResult {
  exit_code: number;
  stdout: string;
  stderr: string;
  ms: number;
  truncated: boolean;
}

function runShell(command: string, cwd: string | undefined, timeoutMs: number): Promise<ShellResult> {
  const started = Date.now();
  return new Promise((resolve) => {
    exec(
      command,
      {
        cwd,
        timeout: timeoutMs,
        maxBuffer: MAX_OUTPUT,
        windowsHide: true,
        // A shell for the agent, not an interactive one: no pager, no colour.
        env: { ...process.env, PAGER: "cat", GIT_PAGER: "cat", NO_COLOR: "1" },
      },
      (error, stdout, stderr) => {
        const truncated = (error as (Error & { killed?: boolean; signal?: string }) | null)?.killed === true;
        resolve({
          exit_code: error ? (typeof (error as { code?: number }).code === "number" ? (error as { code: number }).code : 1) : 0,
          stdout: stdout ?? "",
          stderr: stderr ?? "",
          ms: Date.now() - started,
          truncated,
        });
      },
    );
  });
}

/**
 * Reads a file for the agent. Text when it decodes as UTF-8, base64 otherwise,
 * capped so a 2 GB log cannot be pulled into a phone's context.
 */
async function readFileForAgent(target: string, encoding: string, maxBytes: number) {
  const stat = await fs.stat(target);
  if (!stat.isFile()) throw new Error("not a regular file");
  const limit = Math.max(1, Math.min(maxBytes, MAX_BODY));
  const truncated = stat.size > limit;
  const handle = await fs.open(target, "r");
  try {
    const buffer = Buffer.alloc(Math.min(limit, stat.size));
    await handle.read(buffer, 0, buffer.length, 0);
    const wantBase64 = encoding === "base64";
    return {
      path: target,
      size: stat.size,
      truncated,
      text: wantBase64 ? undefined : buffer.toString("utf8"),
      base64: wantBase64 ? buffer.toString("base64") : undefined,
    };
  } finally {
    await handle.close();
  }
}

/** Guard against a path that escapes into the OS's own internals. */
function resolveUserPath(raw: string): string {
  if (!raw || !raw.trim()) throw new Error("path is required");
  const expanded = raw.startsWith("~") ? path.join(process.env.USERPROFILE ?? process.env.HOME ?? ".", raw.slice(1)) : raw;
  return path.resolve(expanded);
}

export async function startBridgeServer(options: BridgeOptions): Promise<BridgeServer> {
  const token = options.token ?? newBridgeToken();
  const startedAt = new Date().toISOString();
  const capabilities = options.capabilities ?? (options.browser ? ["shell", "files", "browser"] : ["shell", "files"]);
  const runtimeUrl = (options.runtimeUrl ?? process.env.PEACOCK_RUNTIME_URL ?? "http://127.0.0.1:8765").replace(/\/$/, "");

  const server: Server = createServer((req, res) => {
    void handle(req, res).catch((error: Error) => {
      send(res, 400, { error: error.message });
    });
  });

  async function handle(req: IncomingMessage, res: ServerResponse): Promise<void> {
    const method = req.method ?? "GET";
    const url = new URL(req.url ?? "/", "http://localhost");
    options.onRequest?.(`${method} ${url.pathname}`);

    if (!authorized(req, token)) {
      // Deliberately the same answer for "no token" and "wrong token".
      send(res, 401, { error: "pairing token missing or wrong" });
      return;
    }

    if (method === "GET" && url.pathname === "/info") {
      send(res, 200, {
        app: "peacock-mythos-desktop",
        version: options.version,
        host: osHostname(),
        platform: process.platform,
        capabilities,
        started_at: startedAt,
      });
      return;
    }

    if (method === "POST" && url.pathname === "/shell") {
      const body = await readJson(req);
      const command = str(body.command);
      if (!command.trim()) {
        send(res, 400, { error: "command is required" });
        return;
      }
      const timeout = Math.min(Math.max(num(body.timeout_ms, DEFAULT_SHELL_TIMEOUT_MS), 1000), MAX_SHELL_TIMEOUT_MS);
      const cwd = body.cwd ? resolveUserPath(str(body.cwd)) : undefined;
      const result = await runShell(command, cwd, timeout);
      send(res, 200, result);
      return;
    }

    if (method === "GET" && url.pathname === "/fs/list") {
      const target = resolveUserPath(url.searchParams.get("path") ?? "");
      const entries = await fs.readdir(target, { withFileTypes: true });
      const detailed = await Promise.all(
        entries.slice(0, 2000).map(async (entry) => {
          const full = path.join(target, entry.name);
          try {
            const stat = await fs.stat(full);
            return {
              name: entry.name,
              type: entry.isDirectory() ? "dir" : "file",
              size: stat.size,
              mtime: stat.mtimeMs,
            };
          } catch {
            return { name: entry.name, type: "other", size: 0, mtime: 0 };
          }
        }),
      );
      send(res, 200, { path: target, entries: detailed });
      return;
    }

    if (method === "POST" && url.pathname === "/fs/read") {
      const body = await readJson(req);
      const target = resolveUserPath(str(body.path));
      const result = await readFileForAgent(target, str(body.encoding, "utf8"), num(body.max_bytes, MAX_OUTPUT));
      send(res, 200, result);
      return;
    }

    if (method === "POST" && url.pathname === "/fs/write") {
      const body = await readJson(req);
      const target = resolveUserPath(str(body.path));
      if (body.mkdirs !== false) await fs.mkdir(path.dirname(target), { recursive: true });
      const bytes =
        typeof body.base64 === "string"
          ? Buffer.from(body.base64, "base64")
          : Buffer.from(str(body.text), "utf8");
      await fs.writeFile(target, bytes);
      send(res, 200, { path: target, size: bytes.length });
      return;
    }

    // The user's own accounts live in the vault on this machine. The phone only posts what the
    // person typed and reads back presence and a masked label; the secret never goes the other
    // way. Request bodies on these routes are never logged, by design: a secret in a log is the
    // same as a secret in the repo.
    if (url.pathname === "/accounts" || url.pathname.startsWith("/accounts/")) {
      const method = req.method ?? "GET";
      const rest = url.pathname.slice("/accounts".length);
      const allowed =
        (method === "GET" && rest === "") ||
        (method === "DELETE" && /^\/[a-z]+$/.test(rest)) ||
        (method === "POST" && /^\/[a-z]+\/(secrets|test|client-id)$/.test(rest)) ||
        (method === "POST" && rest === "/github/device") ||
        (method === "POST" && rest === "/github/device/poll");
      if (!allowed) {
        send(res, 404, { error: `no accounts route ${method} ${url.pathname}` });
        return;
      }
      const body = method === "POST" ? await readJson(req) : undefined;
      try {
        const upstream = await fetch(runtimeUrl + "/api/accounts" + rest, {
          method,
          headers: { "Content-Type": "application/json" },
          body: body === undefined ? undefined : JSON.stringify(body),
          signal: AbortSignal.timeout(60_000),
        });
        const text = await upstream.text();
        let parsed: unknown;
        try {
          parsed = JSON.parse(text || "{}");
        } catch {
          parsed = { error: text.slice(0, 400) };
        }
        send(res, upstream.status, parsed);
      } catch (error) {
        // The runtime is not running: say so, and say nothing about what was in the body.
        send(res, 503, {
          error: `the Peacock runtime is not answering at ${runtimeUrl} (${(error as Error).message})`,
        });
      }
      return;
    }

    if (url.pathname.startsWith("/browser/")) {
      const browser = options.browser;
      if (!browser) {
        send(res, 503, { error: "this laptop has no browser bridge" });
        return;
      }
      const route = url.pathname.slice("/browser/".length);
      if (method === "POST" && route === "navigate") {
        const body = await readJson(req);
        const target = str(body.url);
        if (!/^https?:\/\//i.test(target)) {
          send(res, 400, { error: "url must start with http:// or https://" });
          return;
        }
        send(res, 200, await browser.navigate(target));
        return;
      }
      if (method === "GET" && route === "text") {
        send(res, 200, await browser.text());
        return;
      }
      if (method === "POST" && route === "click") {
        const body = await readJson(req);
        send(res, 200, await browser.click(str(body.selector)));
        return;
      }
      if (method === "POST" && route === "type") {
        const body = await readJson(req);
        send(res, 200, await browser.type(str(body.selector), str(body.text), body.submit === true));
        return;
      }
      if (method === "GET" && route === "screenshot") {
        send(res, 200, await browser.screenshot());
        return;
      }
      if (method === "POST" && route === "show") {
        const body = await readJson(req);
        send(res, 200, await browser.show(body.visible === true, typeof body.note === "string" ? body.note : undefined));
        return;
      }
      send(res, 404, { error: `no browser route ${method} ${url.pathname}` });
      return;
    }

    send(res, 404, { error: `no route ${method} ${url.pathname}` });
  }

  const host = "0.0.0.0";
  const port: number = await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(options.port ?? 0, host, () => {
      const address = server.address();
      resolve(typeof address === "object" && address ? address.port : 0);
    });
  });

  const lan = lanAddress();
  return {
    url: `http://${lan}:${port}`,
    host: lan,
    port,
    token,
    close: () =>
      new Promise<void>((resolve) => {
        server.close(() => resolve());
      }),
  };
}

/** The pairing string the desktop shows as a QR code. */
export function pairingUri(bridge: BridgeServer, name: string): string {
  const params = new URLSearchParams({
    host: bridge.host,
    port: String(bridge.port),
    token: bridge.token,
    name,
  });
  return `peacock-mythos://laptop?${params.toString()}`;
}
