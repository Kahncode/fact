import { act, fireEvent, screen, within } from "@testing-library/react";
import { sse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { AgentTurn } from "@/components/plan/agent-turn";
import { LiveTurn } from "@/components/plan/live-turn";
import { runDetail, step } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { server } from "@/test/server";

// The images of an agent's reply (docs/spec/chat-files.md): its message's files are drawn, any other is a link.

type Message = Schemas["MessageOut"];
const PICTURE = { id: "a1", name: "my chart.png", media_type: "image/png", size: 10 };
const PAGE = { id: "b2", name: "page.html", media_type: "text/html", size: 10 };
const FILES = "/api/v1/runs/r1/messages/turn%2F1/files";

function reply(fields: Partial<Message>) {
  const message: Message = {
    id: 1,
    run_id: "r1",
    key: "turn/1",
    stage_id: "plan",
    author_type: "agent",
    author: "Plan",
    source: "session",
    questions: [],
    answers: [],
    files: [],
    files_deleted: false,
    body: "",
    at: "2026-11-29T08:01:00Z",
    ...fields,
  };
  renderWithRouter(
    <ol>
      <AgentTurn message={message} run={runDetail({ id: "r1" })} project="acme" />
    </ol>,
  );
}

test("an image that is no file of its message is a link, never loaded", async () => {
  reply({
    files: [PICTURE],
    body: "![A chart](https://example.com/a.png) ![](other/b.png) [![badge](https://example.com/c.png)](https://example.com)",
  });

  const link = await screen.findByRole("link", { name: "A chart" });
  expect(link).toHaveAttribute("href", "https://example.com/a.png");
  expect(link).toHaveAttribute("target", "_blank");
  expect(link).toHaveAttribute("rel", "noreferrer");
  expect(screen.getByRole("link", { name: "other/b.png" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "badge" })).toHaveAttribute(
    "href",
    "https://example.com",
  );
  expect(document.querySelector("img, iframe")).toBeNull();
});

test("a picture opens full screen, and Escape closes it", async () => {
  reply({ files: [PICTURE], body: "See ![Runs a day](<chat-files/my chart.png>)" });

  const figure = await screen.findByRole("figure", { name: "Runs a day" });
  expect(figure.querySelector("img")).toHaveAttribute("src", `${FILES}/a1`);
  expect(figure.querySelector("img")).toHaveAttribute("alt", "Runs a day");
  fireEvent.click(screen.getByRole("button", { name: "Open Runs a day" }));
  const dialog = screen.getByRole("dialog", { name: "Runs a day" });
  expect(within(dialog).getByRole("img", { name: "Runs a day" })).toHaveAttribute(
    "src",
    `${FILES}/a1`,
  );
  expect(within(dialog).getByRole("button", { name: "Close" })).toHaveFocus();
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("a page is shut in, as a preview nobody can use and full screen", async () => {
  reply({ files: [PAGE], body: "![The new list](chat-files/page.html)" });

  const figure = await screen.findByRole("figure", { name: "The new list" });
  const preview = figure.querySelector("iframe");
  expect(preview).toHaveAttribute("src", `${FILES}/b2`);
  expect(preview).toHaveAttribute("inert");
  fireEvent.click(screen.getByRole("button", { name: "Open The new list" }));
  const full = screen.getByRole("dialog").querySelector("iframe");
  expect(full).not.toHaveAttribute("inert");
  for (const frame of [preview, full]) expect(frame).toHaveAttribute("sandbox", "allow-scripts");
});

test.each<{ state: string; fields: Partial<Message>; why: string }>([
  {
    state: "with a problem",
    fields: { files: [{ id: "b2", name: "page.html", problem: "larger than 20 MB" }] },
    why: "Not shown: larger than 20 MB",
  },
  {
    state: "deleted with its run's files",
    fields: { files: [PAGE], files_deleted: true },
    why: "File deleted",
  },
  { state: "its message does not list", fields: {}, why: "Not shown" },
])("a file $state shows its caption and why", async ({ fields, why }) => {
  reply({ ...fields, body: "![The new list](chat-files/page.html)" });

  const figure = await screen.findByRole("figure", { name: "The new list" });
  expect(figure).toHaveTextContent(why);
  expect(document.querySelector("img, iframe")).toBeNull();
});

test("a reply being written shows its files as uploading, and other images as links", async () => {
  let send: ((text: string) => void) | undefined;
  server.use(
    sse<{ output: string }>(
      `${window.location.origin}/api/v1/runs/r1/stages/plan/attempts/1/output/transcript/stream`,
      ({ client }) => {
        send = (text) => {
          client.send({ event: "output", data: JSON.stringify({ offset: text.length, text }) });
        };
      },
    ),
  );
  const running = step({
    stage_id: "plan",
    started_at: "2026-11-29T08:00:01Z",
    status: "running",
  });
  renderWithRouter(
    <ol>
      <LiveTurn
        run={runDetail({ status: "running", steps: [running] })}
        stageId="plan"
        project="acme"
      />
    </ol>,
  );
  await expect.poll(() => send).toBeDefined();
  const text = "![The new list](chat-files/page.html) ![Logo](https://example.com/a.png)";
  act(() => {
    send?.(`${JSON.stringify({ event: "text_delta", text })}\n`);
  });

  expect(await screen.findByRole("figure", { name: "The new list" })).toHaveTextContent(
    "Uploading…",
  );
  expect(screen.getByRole("link", { name: "Logo" })).toBeInTheDocument();
  expect(document.querySelector("img, iframe")).toBeNull();
});
