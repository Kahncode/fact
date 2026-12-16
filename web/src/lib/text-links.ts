import { splitTaskKeys, type TextPart } from "@/lib/task-key";

// What plain text links to: the web addresses written in it, and the task keys between them (`splitTaskKeys`).

/** A piece of text: plain, a task key, or a web address as written. */
export type LinkPart = TextPart | { url: string };

const URL_PATTERN = /\bhttps?:\/\/[^\s<>"`]+/gi;
const CLOSERS: Record<string, string> = { ")": "(", "]": "[", "}": "{" };

const count = (text: string, char: string) => text.split(char).length - 1;

/** The address without what ends the sentence around it: punctuation, and a bracket it did not open. */
function trimmed(url: string): string {
  let end = url.length;
  for (; end > 0; end -= 1) {
    const last = url.charAt(end - 1);
    if (/[.,;:!?'*]/.test(last)) continue;
    const opener = CLOSERS[last];
    const address = url.slice(0, end);
    if (opener && count(address, last) > count(address, opener)) continue;
    break;
  }
  return url.slice(0, end);
}

/** `text` split around its `http(s)` addresses and task keys; a key inside an address is part of the address. */
export function splitLinks(text: string, repo?: string): LinkPart[] {
  const parts: LinkPart[] = [];
  let last = 0;
  for (const match of text.matchAll(URL_PATTERN)) {
    const url = trimmed(match[0]);
    if (!URL.canParse(url)) continue;
    parts.push(...splitTaskKeys(text.slice(last, match.index), repo), { url });
    last = match.index + url.length;
  }
  parts.push(...splitTaskKeys(text.slice(last), repo));
  return parts;
}
