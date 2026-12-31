import { invoke } from "@tauri-apps/api/core";
import { DRAFT_PREFIX } from "./drafts";

/** The same limit as the command, checked before sending the picture. */
export const PASTE_LIMIT_MB = 40;
const STORED_NAME = /pasted-[\w-]+\.\w+/g;

export function clipboardImage(data: DataTransfer | null): File | null {
  const files = Array.from(data?.files || []);
  return files.find((file) => file.type.startsWith("image/") && file.type !== "image/svg+xml") || null;
}

/** The app keeps the picture in its own folder and returns where, because the engine reads files. */
export async function storePastedImage(file: File): Promise<string> {
  return invoke<string>("store_pasted_image", new Uint8Array(await file.arrayBuffer()));
}

/** Names of the pasted pictures that the drafts still need. */
export function picturesInDrafts(): string[] {
  const names = new Set<string>();
  for (let index = 0; index < window.localStorage.length; index += 1) {
    const key = window.localStorage.key(index);
    if (key?.startsWith(DRAFT_PREFIX)) (window.localStorage.getItem(key)?.match(STORED_NAME) || []).forEach((name) => names.add(name));
  }
  return [...names];
}

/** Without the list of drafts nothing is deleted. The app itself never deletes recent pictures. */
export async function cleanPastedImages(): Promise<void> {
  try { await invoke("clean_pasted_images", { keep: picturesInDrafts() }); } catch { /* It is tried again the next time. */ }
}
