// The preload of the two overlay windows (resources/glow.html, resources/capsule.html):
// state in from the shell, the capsule's answers and its height out, and — on Linux — the
// glow's word that the pointer reached it, which a click-through window never sees (glow.ts).
import { contextBridge, ipcRenderer } from "electron";

type Listener = (state: unknown) => void;

function onState(listener: Listener): () => void {
  const handler = (_e: Electron.IpcRendererEvent, state: unknown) => listener(state);
  ipcRenderer.on("peacock-mythos:overlay:state", handler);
  ipcRenderer.send("peacock-mythos:overlay:ready");
  return () => ipcRenderer.off("peacock-mythos:overlay:state", handler);
}

contextBridge.exposeInMainWorld("peacock-mythosGlow", {
  onState,
  platform: process.platform,
  leak: (x: number, y: number, type: string) => ipcRenderer.send("peacock-mythos:overlay:leak", { x, y, type }),
});
contextBridge.exposeInMainWorld("peacock-mythosCapsule", {
  onState,
  act: (card: string, action: string) => ipcRenderer.send("peacock-mythos:overlay:act", { card, action }),
  resize: (height: number) => ipcRenderer.send("peacock-mythos:overlay:resize", height),
});
