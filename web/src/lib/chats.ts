import { createContext } from "react";

// Chats' addresses (docs/spec/11-ui-and-notifications.md, Pages and URLs): a chat is `/projects/<project>/chats/<key>`,
// and a new one, before its first message, `/projects/<project>/chats/new`. A task key always holds a `:`, so `new` is
// never one: the one route `chats/$key` takes both, and no level holds a fixed word beside a parameter.

/** The `$key` of a new chat, before its first message. */
export const NEW_CHAT = "new";

/** Whether the opened chat's header names its project: on Home, whose chats are every project's. */
export const ShowProjectContext = createContext(false);

/** Whether the task key is an AI edit's (`fact:_factory/edit-<n>`): its chat is the project's AI edit. */
export function isEditKey(key: string): boolean {
  return /^fact:_factory\/edit-[1-9]\d*$/.test(key);
}
