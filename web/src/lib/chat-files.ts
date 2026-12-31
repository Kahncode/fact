import { createContext } from "react";

import type { Schemas } from "@/api/client";

// The files of a chat's messages (docs/spec/chat-files.md): a person's message lists what they attached; an agent's reply places each as a markdown image,
// `![caption](chat-files/<name>)`, and its message lists what became of it.

export type ChatFile = Schemas["ChatFile"];
type Shown = Pick<Schemas["MessageOut"], "run_id" | "key" | "files" | "files_deleted">;

/** The reply `Markdown` shows: its recorded message, or `streaming` while it is written. None: the text is no reply. */
export const ReplyContext = createContext<Shown | "streaming" | undefined>(undefined);

/** Whether what is shown is a link's own text, where another link cannot go. */
export const InLinkContext = createContext(false);

export const PAGE = "text/html";
export const TEXT = "text/plain";
const PICTURES = new Set(["image/png", "image/jpeg", "image/gif", "image/webp"]);

/** Whether a file is drawn as a picture whoever gave it: never an SVG, which can hold a script. */
export function isPicture(mediaType: string | null | undefined): boolean {
  return PICTURES.has(mediaType ?? "");
}

const FOLDER = "chat-files/";

/** The name of the chat's file an image's address says, percent-decoded; undefined for any other address. */
export function chatFileName(address: string): string | undefined {
  if (!address.startsWith(FOLDER)) return undefined;
  const name = address.slice(FOLDER.length);
  try {
    return decodeURIComponent(name);
  } catch {
    return name; // a `%` that encodes nothing
  }
}

/** Where a file of a message is read. */
export function chatFileAddress(message: Shown, file: ChatFile): string {
  const [run, key, id] = [message.run_id, message.key, file.id].map(encodeURIComponent);
  return `/api/v1/runs/${run ?? ""}/messages/${key ?? ""}/files/${id ?? ""}`;
}
