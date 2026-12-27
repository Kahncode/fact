import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import type { Fix } from "@/components/needs-you/fix-message";
import { FixWithAi } from "@/components/needs-you/fix-with-ai";
import { AI_EDIT_ADMINS } from "@/components/settings/edit-button";
import { EDIT_KEY, serveEditStart } from "@/test/chat-start";
import { AGENTS, NO_TELEMETRY } from "@/test/fixtures";
import { asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Fix with AI (docs/spec/project-problems.md, Refusals): what AI edit starts with, for a refused `.fact/` and for an
// error a workflow's code raised.

const SHA = "a".repeat(40);
const FILE = ".fact/workflows/standard.py";
const ERROR = `${"a long traceback line\n".repeat(200)}ImportError: cannot import name 'gate'`;

const ACME = {
  id: 1,
  name: "acme",
  home_repo: "example/acme",
  path: null,
  paused: false,
  status: "active",
  repositories: [],
  held: [],
  visibility: "private",
  access: "write",
  open_runs: 0,
  quiet: false,
  first_sync_requested: false,
  starved: false,
} satisfies Schemas["ProjectOut"];

function serveProjects() {
  server.use(
    http.get("/api/v1/projects", ({ response }) => response(200).json([ACME])),
    // a card reads the project it is about on its own, as a public view's visitor may
    http.get("/api/v1/projects/{project}", ({ response }) => response(200).json(ACME)),
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.4.1",
        factory_sha: SHA,
        local_factory: false,
        open: [],
        telemetry: NO_TELEMETRY,
        agents: AGENTS,
      }),
    ),
  );
}

/** Press Fix with AI as an admin; return the message AI edit starts with. */
async function messageOf(fix: Fix): Promise<string> {
  serveProjects();
  const sent = serveEditStart();
  const { router } = renderWithRouter(asSignedIn("admin", <FixWithAi project="acme" fix={fix} />));
  const button = await screen.findByRole("button", { name: "Fix with AI" });
  // off until the factory's version is known, so the message always holds it
  await waitFor(() => {
    expect(button).toBeEnabled();
  });
  fireEvent.click(button);
  await waitFor(() => {
    expect(router.state.location.pathname).toBe(
      `/projects/acme/chats/${encodeURIComponent(EDIT_KEY)}`,
    );
  });
  expect(sent).toHaveLength(1);
  return sent[0] ?? "";
}

test("a refusal starts AI edit on the whole error, the file, the SHA and what fixed means", async () => {
  const message = await messageOf({
    refusal: { class: "project", home_sha: SHA, file: FILE, line: 12, sandbox: "default" },
    error: ERROR,
  });

  expect(message).toMatch(/^Fix this error\.\n/);
  // the error as untrusted data
  expect(message).toMatch(
    /<untrusted-data>\nsource: [^\n]*\n\n[^]*ImportError[^]*<\/untrusted-data>/,
  );
  expect(message).toContain("The factory runs fact 0.4.1.");
  expect(message).toContain(ERROR);
  expect(message).toContain(`${FILE}, line 12`);
  expect(message).toContain(`${SHA} (https://github.com/example/acme/commit/${SHA})`);
  expect(message).toContain("`python -m fact.sdk.check .fact` passes");
  expect(message).toContain("the sandbox `default` builds");
  expect(message).toContain("includes 0.4.1, and the workflows pass the check at it");
});

test("a workflow code error starts AI edit saying a run raised it", async () => {
  const error = `${FILE}, line 41: TypeError: got an unexpected keyword argument 'level'`;

  const message = await messageOf({
    refusal: { class: "project", file: FILE, line: 41 },
    error,
    raised: true,
  });

  expect(message).toContain(error);
  expect(message).toContain("raised an error in its code");
});

test("a member who is not an admin sees it off, saying why", async () => {
  serveProjects();
  const fix = { refusal: { class: "project", home_sha: SHA }, error: ERROR } satisfies Fix;
  renderWithRouter(asSignedIn("write", <FixWithAi project="acme" fix={fix} />));

  await expectReadOnly(await screen.findByRole("button", { name: "Fix with AI" }), AI_EDIT_ADMINS);
});
