import { contextBridge, ipcRenderer } from "electron";

/**
 * The bridge window's only door into the app: three calls, no Node, no
 * arbitrary IPC. The setup screen is a plain data-URL page, so this is what
 * makes its buttons do anything.
 */
contextBridge.exposeInMainWorld("peacockBridge", {
  status: () => ipcRenderer.invoke("peacock-bridge:status"),
  on: () => ipcRenderer.invoke("peacock-bridge:start"),
  off: () => ipcRenderer.invoke("peacock-bridge:stop"),
});
