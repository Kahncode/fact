import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { Conversation } from "@/components/plan/conversation";
import { PlanningChat } from "@/routes/plan";
import { KEY, QUESTIONS, SENT, SESSION, serve } from "@/routes/plan.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The files a person attaches to a message (docs/spec/chat-files.md, What a person attaches), from the composer to the
// conversation.

const PICTURE = new File(["pixels"], "list.png", { type: "image/png" });
const NOTES = new File(["a,b"], "items.csv", { type: "text/csv" });
const DOWNLOADS = "/api/v1/runs/r1/messages/m9/files";

/** Serve the chat and its uploads, each stored under its name once `held` settles; what was sent and deleted. */
async function openChat(session: Schemas["SessionStatus"] = SESSION, held = Promise.resolve()) {
  serve(session);
  const sent: Schemas["MessageIn"][] = [];
  const deleted: string[] = [];
  server.use(
    http.untyped.post("/api/v1/projects/acme/chat/files", async ({ request }) => {
      const name = new URL(request.url).searchParams.get("name") ?? "";
      const media_type = request.headers.get("content-type");
      const { byteLength: size } = await request.arrayBuffer();
      await held;
      if (name.endsWith(".exe")) return HttpResponse.json({ detail: "disk full" }, { status: 507 });
      return HttpResponse.json({ id: `id-${name}`, name, media_type, size }, { status: 201 });
    }),
    http.untyped.delete("/api/v1/projects/acme/chat/files/:id", ({ params }) => {
      deleted.push(String(params.id));
      return new HttpResponse(null, { status: 204 });
    }),
    http.post("/api/v1/runs/{run_id}/session/messages", async ({ request, response }) => {
      sent.push(await request.json());
      return response(200).json(SENT);
    }),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);
  const field = await screen.findByRole("textbox", { name: "Message" });
  return { field, sent, deleted };
}

const send = () => screen.getByRole("button", { name: "Send" });
const attachedNames = () =>
  screen.queryAllByRole("button", { name: /^Remove / }).map((each) => each.ariaLabel);

/** Attach `files` through the picker the button opens. */
function pick(...files: File[]) {
  const input = document.querySelector("input[type=file]");
  if (!input) throw new Error("no picker");
  fireEvent.change(input, { target: { files } });
}

const holding = (files: File[], text = "") => ({ types: ["Files"], files, getData: () => text });

test("files picked, pasted and dropped go with the message, which may be files alone", async () => {
  const { field, sent, deleted } = await openChat();
  pick(PICTURE);
  fireEvent.paste(field, { clipboardData: holding([NOTES]) });
  const dropped = new File(["x"], "page.html", { type: "text/html" });
  // the browser would open the file in the page's place
  expect(fireEvent.drop(field, { dataTransfer: holding([dropped]) })).toBe(false);
  // a spreadsheet's cells come with a picture of them: they paste as text
  expect(fireEvent.paste(field, { clipboardData: holding([PICTURE], "a\tb") })).toBe(true);

  const list = screen.getByRole("list", { name: "Attached files" });
  expect(within(list).getByRole("img", { name: "list.png" })).toBeInTheDocument();
  expect(attachedNames()).toEqual(["Remove list.png", "Remove items.csv", "Remove page.html"]);
  await waitFor(() => {
    expect(send()).toBeEnabled();
  });
  fireEvent.click(screen.getByRole("button", { name: "Remove items.csv" }));
  fireEvent.click(send());

  expect(await screen.findByLabelText("Sending: list.png, page.html")).toBeInTheDocument();
  expect(attachedNames()).toEqual([]);
  await waitFor(() => {
    expect(sent).toEqual([
      { text: "", answers: [], choice: null, files: ["id-list.png", "id-page.html"] },
    ]);
    expect(deleted).toEqual(["id-items.csv"]);
  });
});

test("Send, and an option that would answer, wait for the uploads", async () => {
  let store: () => void = () => undefined;
  const held = new Promise<void>((resolve) => {
    store = resolve;
  });
  const { sent } = await openChat({ ...SESSION, questions: QUESTIONS.slice(0, 1) }, held);
  const option = await screen.findByRole("button", { name: /^No/ });
  pick(NOTES);
  expect(screen.getByRole("meter", { name: "Uploading items.csv" })).toBeInTheDocument();
  expect(send()).toBeDisabled();
  expect(option).toBeDisabled();

  store();
  await waitFor(() => {
    expect(option).toBeEnabled();
  });
  expect(send()).toBeEnabled();
  fireEvent.click(option);
  await waitFor(() => {
    expect(sent).toMatchObject([{ answers: [{ chosen: ["No"] }], files: ["id-items.csv"] }]);
  });
});

test("a file alone answers the only question left open", async () => {
  const { sent } = await openChat({ ...SESSION, questions: QUESTIONS.slice(2) });
  await screen.findByRole("group", { name: "The agent asks" });
  expect(send()).toBeDisabled(); // nothing to show, nothing to send
  pick(PICTURE);
  await waitFor(() => {
    expect(send()).toBeEnabled();
  });
  fireEvent.click(send());

  await waitFor(() => {
    expect(sent).toMatchObject([{ answers: [{ chosen: [], words: "" }], files: ["id-list.png"] }]);
  });
});

test("a file that is refused says why, and the others stay", async () => {
  await openChat();
  const huge = new File(["x"], "movie.mov");
  Object.defineProperty(huge, "size", { value: 20 * 1024 * 1024 + 1 });
  pick(huge, NOTES, new File(["x"], "setup.exe"));

  expect(await screen.findByText(/setup\.exe .*disk full/)).toHaveRole("alert");
  expect(screen.getByText(/movie\.mov .*20 MB/)).toHaveRole("alert");
  expect(attachedNames()).toEqual(["Remove items.csv"]);

  pick(...Array.from({ length: 10 }, (_, n) => new File(["x"], `${String(n)}.txt`)));
  expect(screen.getByRole("alert")).toHaveTextContent(/9\.txt .*at most 10 files/);
  expect(attachedNames()).toHaveLength(10);
});

test("a refused message is back in the composer with its text and its files", async () => {
  const { field } = await openChat();
  server.use(
    http.untyped.post("/api/v1/runs/:runId/session/messages", () =>
      HttpResponse.json({ detail: "the step is committing" }, { status: 409 }),
    ),
  );
  pick(NOTES);
  fireEvent.change(field, { target: { value: "As in this file" } });
  await waitFor(() => {
    expect(send()).toBeEnabled();
  });
  fireEvent.click(send());
  expect(attachedNames()).toEqual([]);

  expect(await screen.findByRole("alert")).toHaveTextContent("the step is committing");
  expect(field).toHaveValue("As in this file");
  expect(attachedNames()).toEqual(["Remove items.csv"]);
  expect(send()).toBeEnabled(); // uploaded still
});

function said(fields: Partial<Schemas["MessageOut"]>) {
  const message: Schemas["MessageOut"] = {
    id: 9,
    run_id: "r1",
    key: "m9",
    stage_id: "plan",
    author_type: "person",
    author: "ada",
    source: "session",
    questions: [],
    answers: [],
    body: "Like these",
    files: [
      { id: "a", name: "list.png", media_type: "image/png", size: 2048 },
      { id: "b", name: "page.html", media_type: "text/html", size: 812 },
      { id: "c", name: "logo.svg", media_type: "image/svg+xml", size: 3_565_158 },
    ],
    files_deleted: false,
    at: "2026-11-29T08:01:00Z",
    ...fields,
  };
  renderWithRouter(
    <Conversation
      project="acme"
      run={undefined}
      session={undefined}
      opening={{ body: "Like these", author: "ada" }}
      messages={[message]}
    />,
  );
}

test("a sent picture opens full screen, and a person's HTML or SVG is only a download", async () => {
  said({});

  fireEvent.click(await screen.findByRole("button", { name: "Open list.png" }));
  const full = within(screen.getByRole("dialog", { name: "list.png" })).getByRole("img");
  expect(full).toHaveAttribute("src", `${DOWNLOADS}/a`);
  for (const [name, id] of [
    ["page.html 812 B", "b"],
    ["logo.svg 3.4 MB", "c"],
  ] as const) {
    const link = screen.getByRole("link", { name });
    expect(link).toHaveAttribute("href", `${DOWNLOADS}/${id}`);
    expect(link).toHaveAttribute("download");
  }
  expect(document.querySelector("iframe")).toBeNull();
  for (const image of document.querySelectorAll("img"))
    expect(image).toHaveAttribute("src", `${DOWNLOADS}/a`);
  expect(screen.getAllByText("Like these")).toHaveLength(1); // the task's body too, said once
});

test("files deleted with their run say so", async () => {
  said({ files_deleted: true });

  expect(await screen.findByRole("figure", { name: "list.png" })).toHaveTextContent("File deleted");
  expect(document.querySelector("img, iframe, a")).toBeNull();
});
