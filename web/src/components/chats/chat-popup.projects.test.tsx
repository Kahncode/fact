import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import {
  CHATS_PAGE,
  field,
  LIST_PAGE,
  LISTED,
  openFact,
  openPopupFromIcon,
  OTHER_LIST_PAGE,
  popup,
  press,
  RUN_PAGE,
  serveFact,
  type,
} from "@/components/chats/chat-popup.fixtures";
import type { Chat } from "@/components/chats/model";
import { openPopup } from "@/lib/chat-popup";
import { KEY } from "@/routes/plan.fixtures";
import { http, server } from "@/test/server";

// A chat over the pages of several projects, and what was typed in each (docs/spec/ui-chats.md, A chat over any page).

/** Serve the project's chats only once `answer` is called. */
function holdChats() {
  let answer: (chats: Chat[]) => void = () => undefined;
  const answered = new Promise<Chat[]>((resolve) => {
    answer = resolve;
  });
  server.use(
    http.get("/api/v1/projects/{project}/chats", async ({ response }) =>
      response(200).json(await answered),
    ),
  );
  return (chats: Chat[]) => {
    answer(chats);
  };
}

test("an open chat follows into another project; the icon there opens that project's", async () => {
  serveFact({ chats: [LISTED] });
  openPopup({ project: "acme", key: KEY });
  const { goTo } = openFact(LIST_PAGE);
  await screen.findByRole("dialog", { name: LISTED.title });

  await goTo(OTHER_LIST_PAGE);
  expect(popup()).toHaveAccessibleName(LISTED.title);

  press("Close");
  await openPopupFromIcon();
  expect(await screen.findByText("What should beta do?")).toBeInTheDocument();

  press("Close");
  await goTo(LIST_PAGE);
  await openPopupFromIcon();
  expect(popup()).toHaveAccessibleName(LISTED.title);
});

test("outside a project the icon closes the chat that followed, then goes to Home's Chats", async () => {
  serveFact();
  const { goTo, path } = openFact(RUN_PAGE);
  await openPopupFromIcon();
  await goTo("/");
  const icon = () =>
    screen.getAllByRole("link", { name: /^Chats/ }).filter((link) => link.id !== "");

  icon().forEach((link) => fireEvent.click(link));
  expect(popup()).toBeNull();
  expect(path()).toBe("/");

  icon().forEach((link) => fireEvent.click(link));
  await expect.poll(path).toBe("/chats");
});

test("the icon opens the last chat before the API says whether it is settled, and keeps one typed in", async () => {
  serveFact({ chats: [LISTED] });
  openPopup({ project: "acme", key: KEY, begun: true });
  openFact(RUN_PAGE);
  await screen.findByRole("dialog", { name: LISTED.title });
  await expect.poll(() => popup()?.querySelector("textarea")).toBeEnabled();
  press("Close");
  const answer = holdChats();

  await openPopupFromIcon();
  expect(popup()).toHaveAccessibleName(LISTED.title);
  await expect.poll(field).toHaveFocus();
  type("One more thing");

  answer([]); // settled since
  await expect.poll(() => within(screen.getByRole("dialog")).queryByText("Your turn")).toBeNull();
  expect(field()).toHaveValue("One more thing");
});

test("the recent chats are the page's project's first, with room for three of the others", async () => {
  const chat = (project: string, at: number): Chat => ({
    ...LISTED,
    project,
    key: `fact:${project}/plan-${String(at)}`,
    title: `${project} ${String(at)}`,
    last_at: `2026-11-29T08:0${String(at)}:00Z`,
  });
  const own = [1, 2, 3, 4, 5, 6].map((at) => chat("acme", at));
  const others = [5, 6, 7, 8].map((at) => chat("beta", at)); // the newest of all
  serveFact({ chats: [...own, ...others] });
  openFact(LIST_PAGE);
  const shown = within(await openPopupFromIcon());
  press(/^New chat.*acme/);

  await shown.findByRole("menuitem", { name: /^acme 6/ });
  const titles = shown
    .getAllByRole("menuitem")
    .map((item) => /^\w+ \d/.exec(item.textContent)?.[0]);
  expect(titles).toEqual([
    ...["acme 6", "acme 5", "acme 4", "acme 3", "acme 2"],
    ...["beta 8", "beta 7", "beta 6"],
    undefined, // All chats
  ]);
});

test("what was typed is kept for each chat, on its page and after a reload, until it is sent", async () => {
  const { started } = serveFact({ chats: [LISTED] });
  const first = openFact(LIST_PAGE);
  await openPopupFromIcon();
  type("A new idea");

  press(/^New chat.*acme/);
  fireEvent.click(await screen.findByRole("menuitem", { name: /^Export items as CSV/ }));
  await screen.findByRole("dialog", { name: LISTED.title });
  await expect.poll(() => popup()?.querySelector("textarea")).toHaveValue("");

  await first.goTo(`${CHATS_PAGE}/new`);
  expect(await screen.findByRole("textbox", { name: "Message" })).toHaveValue("A new idea");

  first.unmount();
  openFact(LIST_PAGE);
  await screen.findByRole("dialog", { name: LISTED.title });
  press("New chat");
  await expect.poll(field).toHaveValue("A new idea");

  press("Send");
  await expect.poll(() => started).toMatchObject([{ message: "A new idea" }]);
  await expect.poll(() => popup()).not.toHaveAccessibleName("New chat");
  press("New chat");
  await expect.poll(() => popup()).toHaveAccessibleName("New chat");
  expect(field()).toHaveValue("");
});
