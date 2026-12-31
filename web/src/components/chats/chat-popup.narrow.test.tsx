import { fireEvent, screen } from "@testing-library/react";
import { beforeEach, expect, test } from "vitest";

import {
  CHATS_PAGE,
  chatsIcon,
  LISTED,
  openFact,
  OTHER_RUN_PAGE,
  popup,
  pressTaskChat,
  RUN_PAGE,
  serveFact,
  TASK_PAGE,
} from "@/components/chats/chat-popup.fixtures";
import { NARROW_QUERY } from "@/lib/narrow";
import { KEY } from "@/routes/plan.fixtures";
import { stubMedia } from "@/test/media";

// A chat over a page below 1024 px (docs/spec/ui-chats.md, A chat over any page): the chat's page, full screen.

beforeEach(() => {
  stubMedia(NARROW_QUERY);
});

/** The card of a chat of acme that is ready, whatever the page. */
const READY = {
  key: KEY,
  title: LISTED.title,
  project: "acme",
  run_id: "r1",
  message_id: 1,
  state: "your_turn" as const,
  said_s_ago: 0,
  card: true,
};

const back = () => screen.findByRole("button", { name: /^Back to/ });

test("the icon opens a chat about the page full screen, and Back returns to the page", async () => {
  serveFact();
  const { path } = openFact(RUN_PAGE);
  fireEvent.click(await chatsIcon());
  expect(await screen.findByText("the failed run of #3")).toBeInTheDocument();
  expect(path()).toBe(`${CHATS_PAGE}/new`);
  expect(popup()).toBeNull();
  // in an open chat New chat has the icon's place
  expect(await screen.findByRole("button", { name: "New chat" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Chats/ })).toBeNull();

  fireEvent.click(await back());
  await expect.poll(path).toBe(RUN_PAGE);
});

test("New chat in another project's chat is in the project of the page under it", async () => {
  serveFact({ chats: [LISTED], ready: [READY] });
  const { path } = openFact(OTHER_RUN_PAGE);
  fireEvent.click(await screen.findByRole("button", { name: /^Export items as CSV/ }));
  await expect.poll(path).toBe(`${CHATS_PAGE}/${encodeURIComponent(KEY)}`);

  // off until the person's access to the chat's project is read
  await expect.poll(() => screen.queryByRole("button", { name: "New chat" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "New chat" }));
  await expect.poll(path).toBe("/projects/beta/chats/new");
  expect(await screen.findByText("the failed run of #3")).toBeInTheDocument();

  fireEvent.click(await back());
  await expect.poll(path).toBe(OTHER_RUN_PAGE);
});

test("a task's Chat opens full screen, and Back returns to the task", async () => {
  serveFact();
  const { path } = openFact(TASK_PAGE);
  fireEvent.click(await screen.findByRole("button", { name: "More actions" }));
  await pressTaskChat();
  await expect.poll(path).toMatch(`${CHATS_PAGE}/`);

  fireEvent.click(await back());
  await expect.poll(() => decodeURIComponent(path())).toBe(decodeURIComponent(TASK_PAGE));
});

test("Back from a chat opened in the list returns to the list", async () => {
  serveFact({ chats: [LISTED] });
  const { path } = openFact(CHATS_PAGE);
  fireEvent.click(await screen.findByRole("button", { name: /Export items as CSV/ }));
  await expect.poll(path).not.toBe(CHATS_PAGE);

  fireEvent.click(await back());
  await expect.poll(path).toBe(CHATS_PAGE);
});

test("a ready chat's card opens it full screen over the page", async () => {
  serveFact({ chats: [LISTED], ready: [READY] });
  const { path } = openFact(RUN_PAGE);
  fireEvent.click(await screen.findByRole("button", { name: /^Export items as CSV/ }));
  await expect.poll(path).toBe(`${CHATS_PAGE}/${encodeURIComponent(KEY)}`);

  fireEvent.click(await back());
  await expect.poll(path).toBe(RUN_PAGE);
});
