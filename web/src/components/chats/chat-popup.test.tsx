import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import {
  CHATS_PAGE,
  chatsIcon,
  field,
  LIST_PAGE,
  LISTED,
  openFact,
  openPopupFromIcon,
  OTHER_LIST_PAGE,
  popup,
  press,
  pressTaskChat,
  RUN_PAGE,
  serveFact,
  TASK_PAGE,
  type,
} from "@/components/chats/chat-popup.fixtures";
import { openPopup } from "@/lib/chat-popup";
import { KEY } from "@/routes/plan.fixtures";

// A chat over any page, from 1024 px (docs/spec/ui-chats.md, A chat over any page).

const DROP = "Do not tell the agent about this page";

test("over a run's page the icon opens a new chat about that run, which its first message starts", async () => {
  const { started } = serveFact();
  openFact(RUN_PAGE);
  const chat = within(await openPopupFromIcon());
  expect(await chat.findByText("the failed run of #3")).toBeInTheDocument();

  await expect.poll(field).toHaveFocus();
  type("Why did it fail?");
  press("Send");

  await expect
    .poll(() => started)
    .toMatchObject([{ message: "Why did it fail?", about: { subject: "run", ref: "r9" } }]);
  // what it is about is set from then on, and links to it
  expect(await chat.findByRole("link", { name: "the failed run of #3" })).toHaveAttribute(
    "href",
    RUN_PAGE,
  );
  expect(chat.queryByRole("button", { name: DROP })).toBeNull();
});

test("× keeps the page from the agent", async () => {
  const { started } = serveFact();
  openFact(RUN_PAGE);
  const chat = within(await openPopupFromIcon());
  fireEvent.click(await chat.findByRole("button", { name: DROP }));
  expect(chat.queryByText(/^About/)).toBeNull();

  type("Something else");
  press("Send");

  await expect.poll(() => started).toMatchObject([{ message: "Something else", about: null }]);
});

test("a page about nothing gives none", async () => {
  serveFact();
  openFact(LIST_PAGE);
  const chat = within(await openPopupFromIcon());
  expect(chat.queryByText(/^About/)).toBeNull();
});

test("another page keeps the chat, its text and what it is about; New chat is about that page", async () => {
  serveFact();
  const { goTo } = openFact(RUN_PAGE);
  const chat = within(await openPopupFromIcon());
  await chat.findByText("the failed run of #3");
  type("Why did");
  const before = field();

  await goTo(TASK_PAGE);
  expect(field()).toBe(before); // never mounted again
  expect(before).toHaveValue("Why did");
  expect(chat.getByText("the failed run of #3")).toBeInTheDocument();

  press("New chat");
  expect(await chat.findByText("#3 Export items")).toBeInTheDocument();
});

test("New chat starts one in the project of the page, also from an unsent chat of another", async () => {
  serveFact();
  const { goTo } = openFact(LIST_PAGE);
  const chat = within(await openPopupFromIcon());
  const newChat = (name = "New chat") => chat.getByRole("button", { name });
  expect(newChat()).toBeDisabled(); // it is that new chat already

  await goTo("/"); // of no project, so it asks which
  await expect.poll(() => newChat()).toBeEnabled();

  await goTo(OTHER_LIST_PAGE);
  await expect.poll(() => newChat("New chat in beta")).toBeEnabled();
  press("New chat in beta");
  expect(await chat.findByText("What should beta do?")).toBeInTheDocument();
  expect(newChat()).toBeDisabled();
});

test("closed and opened again, and after a reload, it is the same chat", async () => {
  serveFact({ chats: [LISTED] });
  openPopup({ project: "acme", key: KEY });
  const first = openFact(RUN_PAGE);
  expect(await screen.findByRole("dialog", { name: LISTED.title })).toBeInTheDocument();
  await within(await screen.findByRole("dialog")).findByRole("textbox", { name: "Message" });
  type("Archived too");

  press("Close");
  expect(popup()).toBeNull();
  expect(await chatsIcon()).toHaveFocus();
  await openPopupFromIcon();
  expect(popup()).toHaveAccessibleName(LISTED.title);
  expect(field()).toHaveValue("Archived too");

  first.unmount();
  openFact(TASK_PAGE);
  expect(await screen.findByRole("dialog", { name: LISTED.title })).toBeInTheDocument();
});

test("a chat settled since gives way to a new one", async () => {
  serveFact({ chats: [] }); // no list holds it any more
  openPopup({ project: "acme", key: KEY, begun: true });
  openFact(RUN_PAGE);
  await screen.findByRole("dialog", { name: LISTED.title });
  press("Close");

  await openPopupFromIcon();

  expect(await screen.findByRole("dialog", { name: "New chat" })).toBeInTheDocument();
  expect(await screen.findByText("the failed run of #3")).toBeInTheDocument();
});

test("it hides on the Chats pages and comes back on the next page", async () => {
  serveFact();
  const { goTo } = openFact(RUN_PAGE);
  await openPopupFromIcon();
  type("Why did");

  await goTo(CHATS_PAGE);
  expect(popup()).toBeNull();
  // there the icon opens Home's Chats
  const icon = within(screen.getByRole("banner")).getAllByRole("link", { name: "Chats" });
  expect(icon.map((link) => link.getAttribute("href"))).toContain("/chats");

  await goTo(TASK_PAGE);
  expect(field()).toHaveValue("Why did");
});

test("its title lists the recent chats, which it opens in place", async () => {
  serveFact({ chats: [LISTED] });
  openFact(RUN_PAGE);
  const chat = within(await openPopupFromIcon());
  press(/^New chat.*acme/);
  fireEvent.click(await chat.findByRole("menuitem", { name: /^Export items as CSV/ }));
  expect(await screen.findByRole("dialog", { name: LISTED.title })).toBeInTheDocument();
});

test("a task's Chat opens the task's chat over its page", async () => {
  serveFact();
  const { path } = openFact(TASK_PAGE);
  await pressTaskChat();
  expect(await screen.findByRole("dialog")).toBeInTheDocument();
  expect(decodeURIComponent(path())).toBe(decodeURIComponent(TASK_PAGE));
});

test("the chat it shows is in view: no card, and the API is told so none is notified", async () => {
  const reply = {
    key: KEY,
    title: LISTED.title,
    project: "acme",
    run_id: "r1",
    message_id: 1,
    state: "your_turn" as const,
    said_s_ago: 0,
    card: true,
  };
  const other = { ...reply, key: "fact:acme/plan-2", title: "Another", run_id: "r2" };
  const { inView } = serveFact({ chats: [LISTED], ready: [reply, other] });
  openPopup({ project: "acme", key: KEY });
  openFact(RUN_PAGE);

  await screen.findByRole("dialog", { name: LISTED.title });
  await expect.poll(() => inView.at(-1)).toBe("r1");
  expect(await screen.findByRole("button", { name: "Dismiss Another" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: `Dismiss ${LISTED.title}` })).toBeNull();

  press("Close");
  await expect.poll(() => inView.at(-1)).toBeNull();
});
