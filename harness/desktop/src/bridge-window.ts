import { app, BrowserWindow, ipcMain, Tray, Menu } from "electron";
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import path from "node:path";
import os from "node:os";
import QRCode from "qrcode";
import { startBridgeServer, pairingUri, type BridgeServer } from "./bridge-server";
import { ElectronBrowser, clearBrowserData } from "./bridge-browser";

/**
 * The laptop side of the phone-first design: a bridge that runs in the
 * background, starts with Windows, and never puts a window in the user's way.
 *
 * He opens Peacock Mythos on the phone only. On the laptop this process does
 * three things: keep a LAN-only tool server up, show a single tray icon, and
 * show one setup screen the first time (with the QR the phone scans). After
 * that the window is only ever opened deliberately from the tray.
 *
 * State lives in `<userData>/bridge.json` so the token survives restarts: a
 * phone that paired once keeps working until the user turns the bridge off.
 */

interface BridgeState {
  enabled: boolean;
  token: string;
  port: number;
  pairedName?: string;
  pairedAt?: string;
}

export interface BridgeStatus {
  enabled: boolean;
  running: boolean;
  url: string | null;
  port: number | null;
  pairing: string | null;
  pairedName?: string;
  pairedAt?: string;
  startedAt?: string;
  error?: string;
}

const STATE_FILE = "bridge.json";
const DEFAULT_PORT = 0;

export class BridgeController {
  private state: BridgeState;
  private server: BridgeServer | null = null;
  private browser: ElectronBrowser | null = null;
  private lastError: string | undefined;
  private startedAt: string | undefined;
  private tray: Tray | null = null;
  private window: BrowserWindow | null = null;

  constructor(
    private readonly userDataDir: string,
    private readonly version: string,
    private readonly onRequest?: (line: string) => void,
  ) {
    this.state = this.load();
  }

  private get statePath(): string {
    return path.join(this.userDataDir, STATE_FILE);
  }

  private load(): BridgeState {
    try {
      const raw = JSON.parse(readFileSync(this.statePath, "utf8")) as Partial<BridgeState>;
      return {
        enabled: Boolean(raw.enabled),
        token: typeof raw.token === "string" && raw.token.length >= 32 ? raw.token : "",
        port: typeof raw.port === "number" ? raw.port : DEFAULT_PORT,
        pairedName: raw.pairedName,
        pairedAt: raw.pairedAt,
      };
    } catch {
      return { enabled: false, token: "", port: DEFAULT_PORT };
    }
  }

  private save(): void {
    mkdirSync(this.userDataDir, { recursive: true });
    writeFileSync(this.statePath, JSON.stringify(this.state, null, 2), { mode: 0o600 });
  }

  status(): BridgeStatus {
    return {
      enabled: this.state.enabled,
      running: this.server !== null,
      url: this.server?.url ?? null,
      port: this.server?.port ?? null,
      pairing: this.server ? pairingUri(this.server, os.hostname()) : null,
      pairedName: this.state.pairedName,
      pairedAt: this.state.pairedAt,
      startedAt: this.startedAt,
      error: this.lastError,
    };
  }

  /** Turn the bridge on. Idempotent: a second call keeps the running server. */
  async start(): Promise<BridgeStatus> {
    if (this.server) return this.status();
    try {
      this.browser = new ElectronBrowser();
      this.server = await startBridgeServer({
        version: this.version,
        token: this.state.token || undefined,
        port: this.state.port,
        onRequest: this.onRequest,
        browser: this.browser,
      });
      this.state = { ...this.state, enabled: true, token: this.server.token, port: this.server.port };
      this.save();
      this.startedAt = new Date().toISOString();
      this.lastError = undefined;
    } catch (error) {
      this.lastError = error instanceof Error ? error.message : String(error);
      this.server = null;
    }
    this.refreshTray();
    return this.status();
  }

  /** Turn it off and forget the token, which is what "disconnect" has to mean. */
  async stop(): Promise<BridgeStatus> {
    if (this.server) {
      await this.server.close();
      this.server = null;
    }
    if (this.browser) {
      await this.browser.close();
      this.browser = null;
      await clearBrowserData();
    }
    this.state = { enabled: false, token: "", port: this.state.port, pairedName: undefined, pairedAt: undefined };
    this.save();
    this.startedAt = undefined;
    this.refreshTray();
    return this.status();
  }

  /** Called by the phone's first successful request, for the "connected" line. */
  notePairing(name: string): void {
    this.state = { ...this.state, pairedName: name, pairedAt: new Date().toISOString() };
    this.save();
    this.refreshTray();
  }

  /** Start at login when the bridge is on, so it is there after a reboot. */
  applyLoginItem(): void {
    try {
      app.setLoginItemSettings({
        openAtLogin: this.state.enabled,
        args: ["--bridge"],
        ...(process.platform === "darwin" ? { openAsHidden: true } : {}),
      });
    } catch {
      // Non-fatal: the tray still works, Windows just will not start it.
    }
  }

  attachTray(icon: Electron.NativeImage): void {
    if (this.tray) return;
    this.tray = new Tray(icon);
    this.tray.setToolTip("Peacock Mythos laptop bridge");
    this.refreshTray();
    this.tray.on("double-click", () => this.openWindow());
  }

  private refreshTray(): void {
    if (!this.tray) return;
    const status = this.status();
    const line = status.running ? `Bridge on · ${status.url}` : "Bridge off";
    this.tray.setToolTip(`Peacock Mythos laptop bridge — ${line}`);
    this.tray.setContextMenu(
      Menu.buildFromTemplate([
        { label: line, enabled: false },
        ...(status.pairedName ? [{ label: `Paired with ${status.pairedName}`, enabled: false }] : []),
        { type: "separator" },
        { label: status.running ? "Show pairing code" : "Set up…", click: () => this.openWindow() },
        ...(status.running ? [{ label: "Turn off and unpair", click: () => void this.stop().then(() => this.pushToWindow()) }] : []),
        { type: "separator" },
        { label: "Quit", click: () => { app.quit(); } },
      ]),
    );
  }

  async openWindow(): Promise<BrowserWindow> {
    if (this.window && !this.window.isDestroyed()) {
      this.window.show();
      this.window.focus();
      this.pushToWindow();
      return this.window;
    }
    const win = new BrowserWindow({
      width: 560,
      height: 720,
      title: "Peacock Mythos — laptop bridge",
      autoHideMenuBar: true,
      backgroundColor: "#0b0f14",
      webPreferences: {
        contextIsolation: true,
        nodeIntegration: false,
        preload: path.join(__dirname, "bridge-preload.js"),
      },
    });
    this.window = win;
    win.on("closed", () => {
      this.window = null;
    });
    const html = await this.renderHtml();
    await win.loadURL("data:text/html;charset=utf-8," + encodeURIComponent(html));
    return win;
  }

  private async pushToWindow(): Promise<void> {
    if (!this.window || this.window.isDestroyed()) return;
    const html = await this.renderHtml();
    await this.window.loadURL("data:text/html;charset=utf-8," + encodeURIComponent(html));
  }

  private async renderHtml(): Promise<string> {
    const status = this.status();
    let qr = "";
    if (status.pairing) {
      qr = await QRCode.toDataURL(status.pairing, { margin: 1, width: 320, errorCorrectionLevel: "M" });
    }
    const esc = (value: string) => value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    const body = status.running
      ? `
      <p class="lead">امسح الكود من تطبيق بيكوك على التليفون. مش هتحتاج تفتح أي حاجة على اللاب تاني.</p>
      <p class="lead-en">Scan this with Peacock Mythos on the phone. You will not need to open anything on the laptop again.</p>
      <div class="qr"><img alt="pairing code" src="${qr}" /></div>
      <div class="addr">${esc(status.url ?? "")}</div>
      <ul class="caps">
        <li>تشغيل أوامر على اللاب — shell commands</li>
        <li>قراءة وكتابة ملفات على اللاب — read and write files</li>
        <li>متصفح حقيقي على اللاب — a real Chromium, with a desktop user agent</li>
      </ul>
      <p class="note">الباقي على التليفون. السيرفر ده شغال على الشبكة المحلية بس، ومحتاج التوكن في كل طلب.</p>
      ${status.pairedName ? `<p class="ok">متوصل بـ ${esc(status.pairedName)}</p>` : `<p class="note">لسه مستني التليفون يتوصل…</p>`}
      <button id="off">إيقاف وفصل التليفون — Turn off and unpair</button>
      `
      : `
      <p class="lead">شغّل الجسر مرة واحدة، وامسح الكود من التليفون.</p>
      <p class="lead-en">Turn the bridge on once, then scan the code from the phone.</p>
      <p class="note">It runs in the background, starts with Windows, and shows only this tray icon. Nothing is exposed outside your home network.</p>
      <button id="on">تشغيل الجسر — Turn on the bridge</button>
      ${status.error ? `<p class="err">${esc(status.error)}</p>` : ""}
      `;
    return `<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8" />
<title>Peacock Mythos — laptop bridge</title>
<style>
  :root { color-scheme: dark; }
  body { margin:0; padding:28px; background:#0b0f14; color:#e8eef6;
         font:15px/1.7 -apple-system, "Segoe UI", Tahoma, sans-serif; }
  h1 { font-size:20px; margin:0 0 6px; color:#f5d98a; }
  .sub { color:#7d8ba1; font-size:13px; margin-bottom:22px; }
  .lead { margin:0 0 4px; }
  .lead-en { color:#9aa8bd; font-size:13px; margin:0 0 18px; }
  .qr { background:#fff; padding:14px; border-radius:16px; width:320px; margin:0 auto 16px; }
  .qr img { display:block; width:320px; height:320px; }
  .addr { text-align:center; font-family:ui-monospace, Consolas, monospace; color:#8fd0c8; margin-bottom:16px; }
  .caps { padding-inline-start:18px; color:#c7d2e0; font-size:14px; }
  .note { color:#7d8ba1; font-size:13px; }
  .ok { color:#7ee2a8; }
  .err { color:#ff9a9a; }
  button { display:block; width:100%; margin-top:22px; padding:14px; font-size:16px;
           border:0; border-radius:14px; background:#2a6f63; color:#fff; cursor:pointer; }
  button:hover { background:#348576; }
</style></head><body>
<h1>بيكوك ميثوس — جسر اللاب</h1>
<div class="sub">Peacock Mythos laptop bridge · v${esc(this.version)}</div>
${body}
<script>
  const bridge = window.peacockBridge;
  document.getElementById("on")?.addEventListener("click", () => bridge?.on());
  document.getElementById("off")?.addEventListener("click", () => bridge?.off());
</script>
</body></html>`;
  }
}

/**
 * Wires the bridge into the running app: IPC for the window buttons, the tray
 * icon, and the "start with Windows" registration.
 */
export function installBridge(options: { userDataDir: string; version: string; trayIcon: Electron.NativeImage }): BridgeController {
  const controller = new BridgeController(options.userDataDir, options.version);

  ipcMain.handle("peacock-bridge:status", () => controller.status());
  ipcMain.handle("peacock-bridge:start", async () => {
    const status = await controller.start();
    controller.applyLoginItem();
    await controller.openWindow();
    return status;
  });
  ipcMain.handle("peacock-bridge:stop", async () => {
    const status = await controller.stop();
    controller.applyLoginItem();
    await controller.openWindow();
    return status;
  });

  controller.attachTray(options.trayIcon);
  return controller;
}
