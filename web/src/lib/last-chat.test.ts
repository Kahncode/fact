import { beforeEach, expect, test } from "vitest";

import type { Chat } from "@/components/chats/model";
import { EDIT_CHAT, NEW_CHAT } from "@/lib/chats";
import { chatToOpen, rememberChat } from "@/lib/last-chat";

beforeEach(() => {
  localStorage.clear();
});

function chat(key: string, state: Chat["state"], hour: number): Chat {
  return {
    key,
    title: key,
    project: "demo",
    workflow: "plan",
    state,
    run_id: key,
    last_message: "",
    last_author_type: "agent",
    last_at: `2026-12-01T0${String(hour)}:00:00Z`,
    unread: false,
  };
}

const CHATS = [chat("turn", "your_turn", 1), chat("old", "draft", 2), chat("new", "answering", 3)];
const opens = (chats: Chat[], scope: string | undefined = "demo") =>
  chatToOpen(scope, chats, "all")?.key;

test("Chats opens the last chat opened there while it is listed, else the newest your turn, else the newest", () => {
  expect(opens(CHATS)).toBe("turn");
  expect(opens(CHATS.slice(1))).toBe("new");
  expect(opens([])).toBeUndefined();

  rememberChat("demo", { project: "demo", key: "old" });
  rememberChat("demo", { project: "demo", key: NEW_CHAT }); // no chat yet
  rememberChat("demo", { project: "demo", key: EDIT_CHAT });
  expect(opens(CHATS)).toBe("old");
  expect(opens(CHATS.filter(({ key }) => key !== "old"))).toBe("turn"); // settled since
  expect(chatToOpen("demo", CHATS, "your_turn")?.key).toBe("turn"); // not in the filter
  expect(chatToOpen("demo", CHATS, "history")).toBeUndefined(); // it opens none by itself
  expect(chatToOpen(undefined, CHATS, "all")?.key).toBe("turn"); // Home remembers its own
});
