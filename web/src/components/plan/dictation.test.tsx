import { fireEvent, screen } from "@testing-library/react";
import { useState } from "react";
import { expect, onTestFinished, test, vi } from "vitest";

import { Composer } from "@/components/plan/composer";
import type { Attachments } from "@/components/plan/use-attachments";
import { NARROW_QUERY } from "@/lib/narrow";
import { NewPlanningChat } from "@/routes/plan-new";
import { STARTED } from "@/routes/plan.fixtures";
import { stubMedia } from "@/test/media";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";
import { recogniser, stubSpeech } from "@/test/speech";

// Dictation (docs/spec/ui-chats.md, Dictation), in the composer every chat has.

const NO_FILES: Attachments = {
  files: [],
  sent: [],
  refused: [],
  ready: true,
  add: () => undefined,
  remove: () => undefined,
  take: () => [],
  uploading: false,
  putBack: () => undefined,
};

function Field({ onSend }: { onSend: (text: string) => void }) {
  const [value, setValue] = useState("Add an export");
  return (
    <Composer
      value={value}
      attached={NO_FILES}
      max={1_000}
      onChange={setValue}
      onSend={onSend}
      canSend
      sending={false}
      sendPrimary
      placeholder="Message the planner…"
    />
  );
}

async function show() {
  const onSend = vi.fn<(text: string) => void>();
  const view = renderWithRouter(<Field onSend={onSend} />);
  const field = await screen.findByRole("textbox", { name: "Message" });
  return { ...view, field, onSend };
}

const button = (name: string) => screen.queryByRole("button", { name });
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

test.each(["SpeechRecognition", "webkitSpeechRecognition"])(
  "Dictate is there with %s",
  async (name) => {
    stubSpeech(name);
    await show();
    expect(button("Dictate")).toBeInTheDocument();
  },
);

test("Dictate is absent in a browser without speech recognition", async () => {
  await show();
  expect(button("Dictate")).toBeNull();
});

test.each([
  { window: "wide", media: [], stop: "Stop" },
  { window: "narrow", media: [NARROW_QUERY], stop: "Stop dictating" },
])(
  "words show as spoken, and Stop keeps them without sending, on a $window window",
  async ({ media, stop }) => {
    stubMedia(...media);
    stubSpeech();
    const { field, onSend } = await show();

    press("Dictate");
    expect(button("Send")).toBeNull();
    expect(screen.getByRole("status", { name: "Dictating" })).toHaveTextContent("0:00");
    recogniser().say("as a");
    expect(field).toHaveValue("Add an export as a");
    recogniser().say("as a CSV", " file");
    expect(field).toHaveValue("Add an export as a CSV file");
    fireEvent.keyDown(field, { key: "Enter" });

    press(stop);
    expect(recogniser().stop).toHaveBeenCalled();
    recogniser().say("as a CSV file."); // its last words arrive after Stop
    recogniser().end();
    expect(field).toHaveValue("Add an export as a CSV file.");
    expect(field).not.toHaveAttribute("readonly");
    expect(button("Send")).toBeEnabled();
    expect(onSend).not.toHaveBeenCalled();
  },
);

test("the time counts while it listens, until the browser stops by itself", async () => {
  stubSpeech();
  await show();
  vi.useFakeTimers();
  try {
    press("Dictate");
    await vi.advanceTimersByTimeAsync(72_000);
    expect(screen.getByRole("status", { name: "Dictating" })).toHaveTextContent("1:12");
  } finally {
    vi.useRealTimers();
  }
  recogniser().end();
  expect(button("Dictate")).toBeInTheDocument();
  expect(button("Send")).toBeInTheDocument();
});

test("a refused microphone is said in one line, and the composer is as before", async () => {
  stubSpeech();
  const { field } = await show();
  press("Dictate");

  recogniser().fail("not-allowed");

  expect(screen.getByRole("alert")).toHaveTextContent("microphone was refused");
  expect(field).toHaveValue("Add an export");
  expect(button("Dictate")).toBeInTheDocument();
  expect(button("Send")).toBeEnabled();
});

test("no late word comes back to a field sent after Stop", async () => {
  stubSpeech();
  const { field, onSend } = await show();
  press("Dictate");
  recogniser().say("please");
  press("Stop");

  press("Send");

  expect(onSend).toHaveBeenCalledWith("Add an export please");
  expect(recogniser().abort).toHaveBeenCalled();
  recogniser().say("please, now");
  expect(field).toHaveValue("Add an export please");
});

test.each(["leaves the page", "goes to another chat"])(
  "the recogniser stops when the person %s",
  async (leaving) => {
    stubSpeech();
    const { router, unmount } = await show();
    press("Dictate");

    if (leaving === "leaves the page") unmount();
    else await router.navigate({ to: "/projects/$project/runs", params: { project: "acme" } });

    await expect.poll(() => recogniser().abort.mock.calls.length).toBe(1);
  },
);

test("what is dictated in a new chat reaches the API with Send alone", async () => {
  stubSpeech();
  const sent: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/chat-choices", ({ response }) =>
      response(200).json({ started: false }),
    ),
    http.post("/api/v1/projects/{project}/chat/prepare", ({ response }) =>
      response(200).json({ prepared: false }),
    ),
    http.post("/api/v1/projects/{project}/planning-sessions", async ({ request, response }) => {
      sent.push((await request.json()).message);
      return response(201).json({ key: "fact:acme/plan-7", run: STARTED });
    }),
  );
  const bodies: Promise<string>[] = [];
  const record = ({ request }: { request: Request }) => {
    bodies.push(request.clone().text());
  };
  server.events.on("request:start", record);
  onTestFinished(() => {
    server.events.removeListener("request:start", record);
  });
  renderWithRouter(<NewPlanningChat project="acme" />);

  fireEvent.click(await screen.findByRole("button", { name: "Dictate" }));
  recogniser().say("Add an export");
  press("Stop");
  recogniser().end();

  expect((await Promise.all(bodies)).join()).not.toContain("Add an export");
  press("Send");
  await expect.poll(() => sent).toEqual(["Add an export"]);
});
