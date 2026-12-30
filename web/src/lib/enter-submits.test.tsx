import { fireEvent, screen } from "@testing-library/react";
import { useState } from "react";
import { expect, test, vi } from "vitest";

import { Composer } from "@/components/plan/composer";
import { useAttachments } from "@/components/plan/use-attachments";
import { DropForm } from "@/components/tasks/drop-task";
import { NextRunInstructions } from "@/components/tasks/next-run-instructions";
import { NARROW_QUERY } from "@/lib/narrow";
import { stubMedia } from "@/test/media";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Enter in every field of several lines it submits (docs/spec/ui-chats.md, The composer): it follows the pointer, never
// the window's width.

const TOUCH = "(pointer: coarse)";
const nothing = () => undefined;

function ChatComposer({ onSubmit }: { onSubmit: () => void }) {
  const [text, setText] = useState("Leave them out");
  const attached = useAttachments("acme");
  return (
    <Composer
      value={text}
      attached={attached}
      max={1000}
      onChange={setText}
      onSend={onSubmit}
      canSend
      sending={false}
      sendPrimary
      placeholder=""
      discard={null}
      pause={null}
      after={null}
    />
  );
}

function DropReason({ onSubmit }: { onSubmit: () => void }) {
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/drop", ({ response }) => {
      onSubmit();
      return response.untyped(new Response(null, { status: 409 }));
    }),
  );
  return <DropForm project="acme" taskKey="gh:acme/app#1" onDone={nothing} onCancel={nothing} />;
}

function Instructions({ onSubmit }: { onSubmit: () => void }) {
  return <NextRunInstructions value="" max={1000} onChange={nothing} onEnter={onSubmit} />;
}

const FIELDS = [
  { field: "the composer", Field: ChatComposer },
  { field: "the drop's reason", Field: DropReason },
  { field: "the next run's instructions", Field: Instructions },
];

/** Presses a key in the field; whether the field took it, so no new line. */
const press = (box: HTMLElement, key: object) => !fireEvent.keyDown(box, { key: "Enter", ...key });

test.each(FIELDS)("on a touch screen Enter in $field is a new line", async ({ Field }) => {
  stubMedia(TOUCH);
  const submitted = vi.fn();
  renderWithRouter(<Field onSubmit={submitted} />);

  expect(press(await screen.findByRole("textbox"), {})).toBe(false);
  expect(submitted).not.toHaveBeenCalled();
});

test.each(FIELDS)(
  "with a mouse Enter in $field submits in a narrow window too, Shift+Enter and a composed one do not",
  async ({ Field }) => {
    stubMedia(NARROW_QUERY);
    const submitted = vi.fn();
    renderWithRouter(<Field onSubmit={submitted} />);
    const box = await screen.findByRole("textbox");

    expect(press(box, { shiftKey: true })).toBe(false);
    expect(press(box, { isComposing: true })).toBe(false);
    expect(submitted).not.toHaveBeenCalled();
    expect(press(box, {})).toBe(true);
    await expect.poll(() => submitted.mock.calls.length).toBe(1);
  },
);
