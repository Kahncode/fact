import { fireEvent, screen } from "@testing-library/react";
import { HttpResponse } from "msw";
import { useState } from "react";
import { expect, test } from "vitest";

import { OpenInbox, serve, unresolvedList } from "@/components/inbox/inbox.fixtures";
import { notification } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Home's Inbox's rows of the projects with a problem to fix.

const NO_RUNNER = {
  project: "demo",
  headline: "No runner connected",
  severity: "error" as const,
  more: 0,
  since: "2026-11-29T10:00:00Z",
};

/** Home's Inbox, then the project's own in the same session, so with what Home read still cached. */
function HomeThenProject() {
  const [home, setHome] = useState(true);
  return (
    <>
      <button
        onClick={() => {
          setHome(false);
        }}
      >
        Open the project
      </button>
      <OpenInbox key={String(home)} home={home} />
    </>
  );
}

test("Home's Inbox has a row for a project with a problem to fix, which opens it; the project's own has none", async () => {
  serve([]);
  server.use(
    http.get("/api/v1/problems-to-fix", ({ response }) => response(200).json([NO_RUNNER])),
  );
  renderWithRouter(<HomeThenProject />);

  const row = await screen.findByRole("link", { name: /No runner connected/ });
  expect(row).toHaveAttribute("href", "/projects/demo");
  expect(row).not.toHaveTextContent("more in the project");
  expect(screen.getByRole("button", { name: /^All\s*1$/ })).toBeInTheDocument();
  // under its severity's filter too, and no other
  fireEvent.click(screen.getByRole("button", { name: /^Warnings/ }));
  expect(screen.queryByRole("link", { name: /No runner connected/ })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /^Errors\s*1$/ }));
  expect(screen.getByRole("link", { name: /No runner connected/ })).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Open the project" }));
  expect(await screen.findByText("Nothing in your inbox")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /No runner connected/ })).not.toBeInTheDocument();
});

test("Home's Inbox is not empty while the problems are not read", async () => {
  serve([]);
  let answer: (() => void) | undefined;
  const answered = new Promise<void>((resolve) => (answer = resolve));
  server.use(
    http.get("/api/v1/problems-to-fix", async ({ response }) => {
      await answered;
      return response(200).json([]);
    }),
  );
  renderWithRouter(<OpenInbox home />);

  // the items are read: All counts none
  expect(await screen.findByRole("button", { name: /^All\s*0$/ })).toBeInTheDocument();
  expect(screen.getByText("Loading the inbox…")).toBeInTheDocument();
  expect(screen.queryByText("Nothing in your inbox")).not.toBeInTheDocument();

  answer?.();
  expect(await screen.findByText("Nothing in your inbox")).toBeInTheDocument();
});

test.each([
  ["nothing else open", []],
  ["an item open", [notification({ id: 1, created_at: new Date().toISOString() })]],
])("problems that could not be read are an error to try again, with %s", async (_case, items) => {
  serve([...items]);
  let fails = true;
  server.use(
    http.untyped.get("/api/v1/problems-to-fix", () =>
      fails ? new HttpResponse(null, { status: 500 }) : HttpResponse.json([NO_RUNNER]),
    ),
  );
  renderWithRouter(<OpenInbox home />);

  expect(await screen.findByText(/Could not load the projects' problems/)).toBeInTheDocument();
  if (items.length > 0) await unresolvedList();
  expect(screen.queryByText("Nothing in your inbox")).not.toBeInTheDocument();

  fails = false;
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("link", { name: /No runner connected/ })).toBeInTheDocument();
  expect(screen.queryByText(/Could not load the projects' problems/)).not.toBeInTheDocument();
});
