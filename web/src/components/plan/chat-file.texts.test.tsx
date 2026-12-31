import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, test, vi } from "vitest";

import { FILES, PICTURE, reply, turn } from "@/components/plan/chat-file.fixtures";
import { PersonFiles } from "@/components/plan/person-files";
import { renderInBrowser, renderWithRouter } from "@/test/render";
import { stubScrolling } from "@/test/scrolling";
import { server } from "@/test/server";

// The texts and the other files of a chat (docs/spec/chat-files.md), and what opens full screen.

const SCRIPT = { id: "c3", name: "count.py", media_type: "text/plain", size: 90 };
const LINES = Array.from({ length: 14 }, (_, index) => `line ${String(index + 1)}`);

function scriptIs(text: string) {
  server.use(http.get(`${window.location.origin}${FILES}/c3`, () => HttpResponse.text(text)));
}

test("a text shows its first lines, and full screen the whole of it", async () => {
  const scroll = stubScrolling();
  scriptIs(`${LINES.join("\n")}\n`);
  const writeText = vi.fn(() => Promise.resolve());
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  reply({ files: [SCRIPT], body: "![count.py](chat-files/count.py)" });

  const figure = await screen.findByRole("figure", { name: /^count\.py/ });
  scroll();
  await waitFor(() => {
    expect(figure).toHaveTextContent("line 10");
  });
  expect(figure).not.toHaveTextContent("line 11");
  expect(figure).toHaveAccessibleName("count.py · 14 lines");
  expect(within(figure).getByRole("button", { name: "Copy count.py" })).toBeInTheDocument();

  fireEvent.click(within(figure).getByRole("button", { name: "Full screen: count.py" }));
  const full = screen.getByRole("dialog", { name: "count.py" });
  await waitFor(() => {
    expect(full).toHaveTextContent("line 14");
  });
  expect(within(full).getByRole("button", { name: "Back to chat" })).toBeInTheDocument();
  expect(within(full).getByRole("link", { name: "Download" })).toHaveAttribute(
    "href",
    `${FILES}/c3`,
  );
  fireEvent.click(within(full).getByRole("button", { name: "Copy" }));
  expect(writeText).toHaveBeenCalledWith(`${LINES.join("\n")}\n`);
});

test("a long text says its size, as only its start is read", async () => {
  const scroll = stubScrolling();
  scriptIs("0123456789abcde\n".repeat(192 * 1024)); // 3 MB
  reply({ files: [{ ...SCRIPT, size: 3 * 1024 * 1024 }], body: "![Runs](chat-files/count.py)" });

  await screen.findByRole("figure", { name: /count\.py/ });
  scroll();
  expect(await screen.findByRole("figure", { name: "Runs · count.py · 3 MB" })).toHaveTextContent(
    "0123456789abcde",
  );
});

test("any other file is its name and size, with Download", async () => {
  const archive = { id: "d4", name: "runs.zip", media_type: "application/octet-stream" };
  reply({ files: [{ ...archive, size: 49_152 }], body: "![runs.zip](chat-files/runs.zip)" });

  expect(await screen.findByRole("figure", { name: "runs.zip" })).toHaveTextContent("48 KB");
  const download = screen.getByRole("link", { name: "Download runs.zip" });
  expect(download).toHaveAttribute("href", `${FILES}/d4`);
  expect(download).toHaveAttribute("download", "runs.zip");
});

test("a reply's code block opens full screen", async () => {
  reply({ body: "```py\nprint(1)\n```" });

  fireEvent.click(await screen.findByRole("button", { name: "Full screen: code" }));
  expect(screen.getByRole("dialog", { name: "Code" })).toHaveTextContent("print(1)");
});

test("Back closes the full-screen view and stays on the same chat", async () => {
  const { router, history } = renderInBrowser(
    turn({ files: [PICTURE], body: "![Runs a day](<chat-files/my chart.png>)" }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Full screen: Runs a day" }));
  await waitFor(() => {
    expect(window.history.state).toHaveProperty("covers", 1);
  });

  window.history.back();

  await waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  expect(router.state.location.pathname).toBe("/page");
  expect(screen.getByRole("figure", { name: "Runs a day" })).toBeInTheDocument();
  history.destroy();
});

test("a person's text shows as text, their HTML included, and any other file downloads", async () => {
  const scroll = stubScrolling();
  server.use(http.get(`${window.location.origin}/files/:id`, () => HttpResponse.text("<b>Hi</b>")));
  renderWithRouter(
    <PersonFiles
      files={[
        { id: "e5", name: "page.html", media_type: "text/plain", size: 9 },
        { id: "f6", name: "notes.pdf", media_type: "application/pdf", size: 9 },
      ]}
      addressOf={(file) => `/files/${file.id}`}
      deleted={false}
    />,
  );

  const figure = await screen.findByRole("figure", { name: /^page\.html/ });
  scroll();
  await waitFor(() => {
    expect(figure).toHaveTextContent("<b>Hi</b>");
  });
  expect(document.querySelector("iframe")).toBeNull();
  expect(screen.getByRole("button", { name: "Full screen: page.html" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /notes\.pdf/ })).toHaveAttribute("download", "notes.pdf");
});
