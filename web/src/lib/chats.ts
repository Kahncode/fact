import { createContext } from "react";

// Chats' addresses (docs/spec/ui.md, Pages and URLs): a chat is `/projects/<project>/chats/<key>`,
// and a new one, before its first message, `/projects/<project>/chats/new`. A task key always holds a `:`, so `new` is
// never one, nor is `edit`, the project's AI edit, which has no task before it starts: the one route `chats/$key` takes
// them all, and no level holds a fixed word beside a parameter.

/** The `$key` of a new chat, before its first message. */
export const NEW_CHAT = "new";

/** The `$key` of the project's AI edit, whatever its state: its chat before its first message, else its task's. */
export const EDIT_CHAT = "edit";

// The first message an AI edit's chat opens with, prefilled (Fix with AI, the deprecation notice): it travels in the
// browser's history entry, not the address, so it survives a reload and Back and keeps a long error out of the URL.
declare module "@tanstack/react-router" {
  interface HistoryState {
    message?: string;
  }
}

/** Whether the opened chat's header names its project: on Home, whose chats are every project's. */
export const ShowProjectContext = createContext(false);

/** Whether the task key is an AI edit's (`fact:_factory/edit-<n>`): its chat is the project's AI edit. */
export function isEditKey(key: string): boolean {
  return /^fact:_factory\/edit-[1-9]\d*$/.test(key);
}

/**
 * The run and gate a gate's chat is about, from its task key (`fact:_factory/gate-<run id>.<gate id>`); none for any
 * other key.
 */
export function gateOfChatKey(key: string): { runId: string; gateId: string } | undefined {
  const found = /^fact:_factory\/gate-([A-Za-z0-9]+)\.([a-z][a-z0-9_]*-\d+)$/.exec(key);
  return found?.[1] && found[2] ? { runId: found[1], gateId: found[2] } : undefined;
}
