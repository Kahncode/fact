import { useQuery } from "@tanstack/react-query";

// A text of a chat's message (docs/spec/chat-files.md): the conversation reads its start alone, since a log may be
// 20 MB; it is read whole full screen, and to copy it.

/** What the conversation reads of a text: most are shorter, and then their lines are counted. */
const START_BYTES = 256 * 1024;

export interface TextStart {
  text: string;
  /** `text` is all of it. */
  whole: boolean;
}

/** A text's lines; the break that ends the last one starts no other. */
export function textLines(text: string): string[] {
  const lines = text.split("\n");
  if (lines.at(-1) === "") lines.pop();
  return lines;
}

async function read(address: string, signal?: AbortSignal): Promise<Response> {
  const response = await fetch(address, signal ? { signal } : {});
  if (!response.ok) throw new Error(`reading the file failed: ${String(response.status)}`);
  return response;
}

async function readStart(address: string, signal: AbortSignal): Promise<TextStart> {
  const reader = (await read(address, signal)).body?.getReader();
  if (!reader) return { text: "", whole: true };
  const decoder = new TextDecoder();
  let text = "";
  for (let size = 0; size < START_BYTES;) {
    const { done, value } = await reader.read();
    if (done) return { text: text + decoder.decode(), whole: true };
    size += value.byteLength;
    text += decoder.decode(value, { stream: true });
  }
  await reader.cancel(); // the rest is not sent
  return { text, whole: false };
}

export async function readWhole(address: string, signal?: AbortSignal): Promise<string> {
  return (await read(address, signal)).text();
}

/** The start of the text at `address`, which never changes, once `enabled`. */
export function useTextStart(address: string, enabled: boolean) {
  return useQuery({
    queryKey: ["chat-text-start", address],
    queryFn: ({ signal }) => readStart(address, signal),
    staleTime: Infinity,
    enabled,
  });
}

export function useWholeText(address: string) {
  return useQuery({
    queryKey: ["chat-text", address],
    queryFn: ({ signal }) => readWhole(address, signal),
    staleTime: Infinity,
  });
}
