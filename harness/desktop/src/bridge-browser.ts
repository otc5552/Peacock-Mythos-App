import { BrowserWindow, session as electronSession } from "electron";
import path from "node:path";

/**
 * A real Chromium the phone can drive, on the laptop, behind the bridge's
 * token. This is the piece he actually asked for: the phone's own WebView is
 * a phone browser, and half the web refuses it. Here the page is loaded by
 * Electron on the laptop, with a desktop user agent and a real cookie jar.
 *
 * The window is hidden by default. It is shown only when the page needs a
 * human — a login, a code, a captcha — and `handOff` puts it in front of the
 * user with a line telling them what to do. When they are done, `resume`
 * hides it again and the agent carries on with the session they created.
 *
 * What it cannot do, and the phone must say so rather than pretend:
 *   - it is not a stealth browser; sites that block automation can still block it
 *   - it has no extensions, no PDF plugin and no downloads UI
 *   - it cannot answer a captcha for him, only show it to him
 */

export interface BridgeBrowser {
  navigate(url: string): Promise<{ url: string; title: string }>;
  text(): Promise<{ url: string; title: string; text: string }>;
  click(selector: string): Promise<{ url: string; title: string }>;
  type(selector: string, value: string, submit: boolean): Promise<{ url: string; title: string }>;
  screenshot(): Promise<{ base64: string; mime: string; width: number; height: number }>;
  /** Put the page in front of the user for a login or a code; true = now visible. */
  show(visible: boolean, note?: string): Promise<{ visible: boolean }>;
  close(): Promise<void>;
}

const PARTITION = "persist:peacock-bridge";
const DESKTOP_UA =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36";
const MAX_TEXT = 200_000;

export class ElectronBrowser implements BridgeBrowser {
  private win: BrowserWindow | null = null;
  private note: string | null = null;

  private async ensure(): Promise<BrowserWindow> {
    if (this.win && !this.win.isDestroyed()) return this.win;
    const win = new BrowserWindow({
      width: 1280,
      height: 900,
      show: false,
      title: "Peacock Mythos — browser",
      autoHideMenuBar: true,
      webPreferences: {
        partition: PARTITION,
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
      },
    });
    win.webContents.setUserAgent(DESKTOP_UA);
    // A window the user closes by hand just means "the agent's browser is gone";
    // the next call opens a fresh one instead of failing forever.
    win.on("closed", () => {
      this.win = null;
    });
    this.win = win;
    return win;
  }

  private async settle(win: BrowserWindow, waitMs = 1_500): Promise<void> {
    // Give the page a moment past dom-ready so SPA routes finish rendering.
    await new Promise((resolve) => setTimeout(resolve, waitMs));
    void win;
  }

  private async where(win: BrowserWindow): Promise<{ url: string; title: string }> {
    return { url: win.webContents.getURL(), title: win.webContents.getTitle() };
  }

  async navigate(url: string): Promise<{ url: string; title: string }> {
    const win = await this.ensure();
    await win.loadURL(url, { userAgent: DESKTOP_UA });
    await this.settle(win);
    return this.where(win);
  }

  async text(): Promise<{ url: string; title: string; text: string }> {
    const win = await this.ensure();
    const body: string = await win.webContents.executeJavaScript(
      "document.body ? document.body.innerText : ''",
      true,
    );
    const where = await this.where(win);
    return { ...where, text: String(body ?? "").slice(0, MAX_TEXT) };
  }

  async click(selector: string): Promise<{ url: string; title: string }> {
    const win = await this.ensure();
    const clicked: boolean = await win.webContents.executeJavaScript(
      `(() => { const el = document.querySelector(${JSON.stringify(selector)});
        if (!el) return false; el.scrollIntoView({block:'center'}); el.click(); return true; })()`,
      true,
    );
    if (!clicked) throw new Error(`nothing on the page matches ${selector}`);
    await this.settle(win, 1_000);
    return this.where(win);
  }

  async type(selector: string, value: string, submit: boolean): Promise<{ url: string; title: string }> {
    const win = await this.ensure();
    const typed: boolean = await win.webContents.executeJavaScript(
      `(() => { const el = document.querySelector(${JSON.stringify(selector)});
        if (!el) return false; el.focus();
        if ('value' in el) { el.value = ${JSON.stringify(value)}; }
        else { el.textContent = ${JSON.stringify(value)}; }
        el.dispatchEvent(new Event('input', {bubbles:true}));
        el.dispatchEvent(new Event('change', {bubbles:true}));
        return true; })()`,
      true,
    );
    if (!typed) throw new Error(`nothing on the page matches ${selector}`);
    if (submit) {
      await win.webContents.executeJavaScript(
        `(() => { const el = document.querySelector(${JSON.stringify(selector)});
          if (el && el.form && el.form.requestSubmit) { el.form.requestSubmit(); return true; }
          return false; })()`,
        true,
      );
      await this.settle(win, 1_500);
    }
    return this.where(win);
  }

  async screenshot(): Promise<{ base64: string; mime: string; width: number; height: number }> {
    const win = await this.ensure();
    const image = await win.webContents.capturePage();
    const size = image.getSize();
    return { base64: image.toPNG().toString("base64"), mime: "image/png", width: size.width, height: size.height };
  }

  async show(visible: boolean, note?: string): Promise<{ visible: boolean }> {
    const win = await this.ensure();
    this.note = note ?? null;
    if (visible) {
      win.setTitle(note ? `Peacock Mythos — ${note}` : "Peacock Mythos — browser");
      win.show();
      win.focus();
    } else {
      win.hide();
    }
    return { visible: win.isVisible() };
  }

  async close(): Promise<void> {
    if (this.win && !this.win.isDestroyed()) this.win.destroy();
    this.win = null;
  }
}

/** Clears the bridge browser's cookies; used when the user unpairs. */
export async function clearBrowserData(): Promise<void> {
  await electronSession.fromPartition(PARTITION).clearStorageData();
}

export const browserDownloadsDir = (userData: string) => path.join(userData, "bridge-downloads");
