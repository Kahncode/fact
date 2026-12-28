import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { CHATS, KEY, openChat, RUN, serve, WAITING } from "@/routes/edit.fixtures";
import { runDetail } from "@/test/fixtures";
import { openMore } from "@/test/more-actions";

// What an AI edit's field holds before anything is sent: the default message, or what a button asked of an edit already
// going (docs/spec/planning-sessions.md, Starting).

const FINISHED = runDetail({ ...RUN, status: "finished", outcome: "stopped" });
const field = () => screen.findByRole("textbox", { name: "Message" });

test.each([
  ["not started", { state: "none" }],
  ["discarded", { state: "ended", key: KEY, run_id: "r1" }],
] as const)(
  "an AI edit %s holds its default message, and nothing starts before Send",
  async (_state, edit) => {
    const calls = serve(edit, WAITING, { ...RUN, status: "finished", outcome: "stopped" });
    const router = openChat();

    const field = await screen.findByRole("textbox", { name: "Message" });
    expect(field).toHaveValue("What is out of date in `.fact/`?");
    expect(calls).toEqual([]);
    fireEvent.change(field, { target: { value: "Move the range" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => {
      expect(calls).toEqual(['start "Move the range"']);
    });
    await expect.poll(() => router.state.location.pathname).toBe(CHATS + encodeURIComponent(KEY));
  },
);

test("a draft opens at its own chat, the handed message prefilled there", async () => {
  serve(
    { state: "draft", key: KEY, run_id: "r1" },
    WAITING,
    runDetail({ ...RUN, status: "finished", outcome: "stopped" }),
  );
  const router = openChat({ message: "Fix the import error" });

  await waitFor(() => {
    expect(router.state.location.pathname).toBe(CHATS + encodeURIComponent(KEY));
  });
  expect(await screen.findByRole("textbox", { name: "Message" })).toHaveValue(
    "Fix the import error",
  );
});

test("discarding the draft on its page puts the default message in the field", async () => {
  const calls = serve({ state: "draft", key: KEY, run_id: "r1" }, WAITING, FINISHED);
  openChat();

  expect(await field()).toHaveValue("");
  fireEvent.click((await openMore()).getByRole("button", { name: "Discard draft" }));
  const confirm = screen.getByRole("dialog", { name: "Discard this draft?" });
  fireEvent.click(within(confirm).getByRole("button", { name: "Discard draft" }));

  await waitFor(async () => {
    expect(await field()).toHaveValue("What is out of date in `.fact/`?");
  });
  expect(calls).toEqual(["discard"]);
});

test("a running edit's field holds the handed message until it is sent, then forgets it", async () => {
  const calls = serve({ state: "running", key: KEY, run_id: "r1" });
  const router = openChat({ message: "Fix this error." });

  await waitFor(async () => {
    expect(await field()).toHaveValue("Fix this error.");
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
  });
  expect(calls).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  await waitFor(() => {
    expect(calls).toEqual(['send "Fix this error."']);
  });
  expect(await field()).toHaveValue("");
  // a reload, or the end of the run, would read it from there
  await expect.poll(() => router.state.location.state.message).toBeUndefined();
});

test("a message handed over on the edit's own page goes after what is typed", async () => {
  serve({ state: "running", key: KEY, run_id: "r1" });
  const router = openChat();

  fireEvent.change(await field(), { target: { value: "Raise the range" } });
  await act(() =>
    router.navigate({
      to: CHATS + encodeURIComponent(KEY),
      state: { message: "Fix this error." },
    }),
  );

  expect(await field()).toHaveValue("Raise the range\nFix this error.");
});

test("a draft resumed with the handed message starts its new run with an empty field", async () => {
  const calls = serve({ state: "draft", key: KEY, run_id: "r1" }, WAITING, FINISHED);
  const router = openChat({ message: "Fix this error." });

  await waitFor(async () => {
    expect(await field()).toHaveValue("Fix this error.");
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  await waitFor(() => {
    expect(calls).toEqual(['start "Fix this error."']);
  });
  await expect.poll(() => router.state.location.state.message).toBeUndefined();
  await waitFor(async () => {
    expect(await field()).toHaveValue("");
  });
});
