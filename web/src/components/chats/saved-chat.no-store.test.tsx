import { screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { OpenChat } from "@/components/chats/open-chat";
import { claimSavedChats, leaveSavedChats } from "@/lib/chat-store";
import { KEY, serve } from "@/routes/plan.fixtures";
import { renderWithRouter } from "@/test/render";

// A browser whose IndexedDB cannot be used: a chat loads as if nothing was ever saved.

afterEach(() => {
  leaveSavedChats();
  vi.unstubAllGlobals();
});

const refusing = {
  open: () => {
    throw new DOMException("No storage here", "SecurityError");
  },
};

test.each([
  ["missing", undefined],
  ["refused", refusing],
  ["never answering", { open: () => ({}) }],
])("with IndexedDB %s, a chat loads from the API", async (_, broken) => {
  if (broken) vi.stubGlobal("indexedDB", broken); // jsdom has none
  claimSavedChats("7");
  serve();

  renderWithRouter(<OpenChat project="acme" chatKey={KEY} showProject={false} />);

  expect(await screen.findByText(/Archived items too/)).toBeVisible();
});
