import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { startBridgeServer, pairingUri, newBridgeToken } from "../out/bridge-server.js";

async function call(bridge, method, route, body, token = bridge.token) {
  const response = await fetch(`http://127.0.0.1:${bridge.port}${route}`, {
    method,
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  return { status: response.status, body: await response.json() };
}

test("the bridge refuses anything without the token", async () => {
  const bridge = await startBridgeServer({ version: "test", port: 0 });
  try {
    const none = await call(bridge, "GET", "/info", null, null);
    const wrong = await call(bridge, "GET", "/info", null, "not-the-token");
    assert.equal(none.status, 401);
    assert.equal(wrong.status, 401);
    // The two answers must be indistinguishable, or the token can be probed.
    assert.deepEqual(none.body, wrong.body);
  } finally {
    await bridge.close();
  }
});

test("info reports what the phone may do", async () => {
  const bridge = await startBridgeServer({ version: "1.2.3", port: 0 });
  try {
    const { status, body } = await call(bridge, "GET", "/info");
    assert.equal(status, 200);
    assert.equal(body.app, "peacock-mythos-desktop");
    assert.equal(body.version, "1.2.3");
    assert.deepEqual(body.capabilities, ["shell", "files"]);
  } finally {
    await bridge.close();
  }
});

test("shell runs on the laptop and returns its output", async () => {
  const bridge = await startBridgeServer({ version: "test", port: 0 });
  try {
    const { status, body } = await call(bridge, "POST", "/shell", { command: "echo bridge-ok" });
    assert.equal(status, 200);
    assert.equal(body.exit_code, 0);
    assert.match(body.stdout, /bridge-ok/);
  } finally {
    await bridge.close();
  }
});

test("a failing command comes back as an exit code, not an exception", async () => {
  const bridge = await startBridgeServer({ version: "test", port: 0 });
  try {
    const { body } = await call(bridge, "POST", "/shell", { command: "exit 3" });
    assert.equal(body.exit_code, 3);
  } finally {
    await bridge.close();
  }
});

test("files written by the phone read back byte for byte", async () => {
  const dir = await mkdtemp(path.join(tmpdir(), "bridge-"));
  const bridge = await startBridgeServer({ version: "test", port: 0 });
  try {
    const target = path.join(dir, "nested", "note.txt");
    const wrote = await call(bridge, "POST", "/fs/write", { path: target, text: "مرحبا بالعالم" });
    assert.equal(wrote.status, 200);
    const read = await call(bridge, "POST", "/fs/read", { path: target });
    assert.equal(read.body.text, "مرحبا بالعالم");
    assert.equal(read.body.truncated, false);
    const listed = await call(bridge, "GET", `/fs/list?path=${encodeURIComponent(path.dirname(target))}`);
    assert.deepEqual(listed.body.entries.map((entry) => entry.name), ["note.txt"]);
  } finally {
    await bridge.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("a huge read is capped and says so", async () => {
  const dir = await mkdtemp(path.join(tmpdir(), "bridge-"));
  const bridge = await startBridgeServer({ version: "test", port: 0 });
  try {
    const target = path.join(dir, "big.txt");
    await call(bridge, "POST", "/fs/write", { path: target, text: "x".repeat(5000) });
    const read = await call(bridge, "POST", "/fs/read", { path: target, max_bytes: 1000 });
    assert.equal(read.body.size, 5000);
    assert.equal(read.body.truncated, true);
    assert.equal(read.body.text.length, 1000);
  } finally {
    await bridge.close();
    await rm(dir, { recursive: true, force: true });
  }
});

test("the pairing string carries exactly what the phone needs", async () => {
  const bridge = await startBridgeServer({ version: "test", port: 0 });
  try {
    const uri = pairingUri(bridge, "DESKTOP-1");
    assert.ok(uri.startsWith("peacock-mythos://laptop?"));
    const params = new URLSearchParams(uri.split("?")[1]);
    assert.equal(params.get("port"), String(bridge.port));
    assert.equal(params.get("token"), bridge.token);
    assert.equal(params.get("name"), "DESKTOP-1");
    assert.ok(params.get("host"));
  } finally {
    await bridge.close();
  }
});

test("tokens are long, random and url-safe", () => {
  const a = newBridgeToken();
  const b = newBridgeToken();
  assert.notEqual(a, b);
  assert.ok(a.length >= 40);
  assert.match(a, /^[A-Za-z0-9_-]+$/);
});

function fakeBrowser() {
  const calls = [];
  let url = "about:blank";
  return {
    calls,
    async navigate(target) { calls.push(["navigate", target]); url = target; return { url: target, title: "Example" }; },
    async text() { calls.push(["text"]); return { url, title: "Example", text: "hello from the laptop" }; },
    async click(selector) { calls.push(["click", selector]); return { url, title: "Example" }; },
    async type(selector, value, submit) { calls.push(["type", selector, value, submit]); return { url, title: "Example" }; },
    async screenshot() { calls.push(["screenshot"]); return { base64: "aGk=", mime: "image/png", width: 1280, height: 900 }; },
    async show(visible, note) { calls.push(["show", visible, note]); return { visible }; },
    async close() { calls.push(["close"]); },
  };
}

test("the browser routes are behind the same token and the same server", async () => {
  const browser = fakeBrowser();
  const bridge = await startBridgeServer({ version: "test", port: 0, browser });
  try {
    const info = await call(bridge, "GET", "/info");
    assert.deepEqual(info.body.capabilities, ["shell", "files", "browser"]);
    const anonymous = await call(bridge, "POST", "/browser/navigate", { url: "https://example.com" }, null);
    assert.equal(anonymous.status, 401);
    assert.equal(browser.calls.length, 0);
    const navigated = await call(bridge, "POST", "/browser/navigate", { url: "https://example.com" });
    assert.equal(navigated.status, 200);
    const text = await call(bridge, "GET", "/browser/text");
    assert.match(text.body.text, /hello from the laptop/);
    await call(bridge, "POST", "/browser/click", { selector: "#go" });
    await call(bridge, "POST", "/browser/type", { selector: "#q", text: "peacock", submit: true });
    const shot = await call(bridge, "GET", "/browser/screenshot");
    assert.equal(shot.body.mime, "image/png");
    const shown = await call(bridge, "POST", "/browser/show", { visible: true, note: "log in" });
    assert.equal(shown.body.visible, true);
    assert.deepEqual(browser.calls.at(-1), ["show", true, "log in"]);
  } finally {
    await bridge.close();
  }
});

test("a non-http url is refused before it reaches the browser", async () => {
  const browser = fakeBrowser();
  const bridge = await startBridgeServer({ version: "test", port: 0, browser });
  try {
    const bad = await call(bridge, "POST", "/browser/navigate", { url: "file:///etc/passwd" });
    assert.equal(bad.status, 400);
    assert.equal(browser.calls.length, 0);
  } finally {
    await bridge.close();
  }
});

test("without a browser the route says so instead of pretending", async () => {
  const bridge = await startBridgeServer({ version: "test", port: 0 });
  try {
    const response = await call(bridge, "GET", "/browser/text");
    assert.equal(response.status, 503);
    assert.match(response.body.error, /no browser bridge/);
  } finally {
    await bridge.close();
  }
});

// ---- accounts: the phone posts a secret, the laptop keeps it ------------------------------

test("accounts are proxied to the local runtime, and the body is not logged", async () => {
  const { createServer } = await import("node:http");
  const seen = [];
  const runtime = createServer((req, res) => {
    seen.push({ method: req.method, url: req.url, auth: req.headers.authorization });
    res.setHeader("Content-Type", "application/json");
    if (req.method === "GET") {
      res.end(JSON.stringify({ connections: [{ name: "gmail", present: true, label: "so***@gmail.com" }] }));
      return;
    }
    res.end(JSON.stringify({ ok: true, detail: "read the inbox" }));
  });
  await new Promise((resolve) => runtime.listen(0, "127.0.0.1", resolve));
  const port = runtime.address().port;
  const logged = [];
  const bridge = await startBridgeServer({
    version: "test",
    port: 0,
    runtimeUrl: `http://127.0.0.1:${port}`,
    onRequest: (line) => logged.push(line),
  });
  try {
    const status = await call(bridge, "GET", "/accounts");
    assert.equal(status.status, 200);
    assert.equal(status.body.connections[0].name, "gmail");

    const saved = await call(bridge, "POST", "/accounts/gmail/secrets", {
      GMAIL_ADDRESS: "someone@gmail.com",
      GMAIL_PASSWORD: "abcd efgh ijkl mnop",
    });
    assert.equal(saved.status, 200);
    assert.equal(saved.body.ok, true);

    // the secret went to the runtime, and nowhere into the log
    assert.ok(seen.some((r) => r.url === "/api/accounts/gmail/secrets"));
    assert.ok(!logged.join("\n").includes("abcd efgh ijkl mnop"));
    assert.ok(!JSON.stringify(logged).includes("someone@gmail.com"));

    const forgotten = await call(bridge, "DELETE", "/accounts/github");
    assert.equal(forgotten.status, 200);
    assert.ok(seen.some((r) => r.method === "DELETE" && r.url === "/api/accounts/github"));
  } finally {
    await bridge.close();
    await new Promise((resolve) => runtime.close(resolve));
  }
});

test("an accounts route that does not exist is refused", async () => {
  const bridge = await startBridgeServer({ version: "test", port: 0 });
  try {
    const { status } = await call(bridge, "POST", "/accounts/gmail/anything", {});
    assert.equal(status, 404);
  } finally {
    await bridge.close();
  }
});

test("when the runtime is down the bridge says so and not what was typed", async () => {
  const bridge = await startBridgeServer({
    version: "test",
    port: 0,
    runtimeUrl: "http://127.0.0.1:9", // nothing listens here
  });
  try {
    const { status, body } = await call(bridge, "POST", "/accounts/github/secrets", {
      GITHUB_TOKEN: "ghp_do_not_leak_me",
    });
    assert.equal(status, 503);
    assert.match(body.error, /runtime is not answering/);
    assert.ok(!JSON.stringify(body).includes("ghp_do_not_leak_me"));
  } finally {
    await bridge.close();
  }
});
