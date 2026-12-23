import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { Inbox } from "@/components/inbox/inbox";
import { needOf } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { AI_EDIT_ADMINS } from "@/components/settings/edit-button";
import { notification, AGENTS, NO_TELEMETRY } from "@/test/fixtures";
import { asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A refused version's card, by its class (docs/spec/project-problems.md, Refusals), from the project it is
// about; and Home's inbox, which shows the factory's own problems under Factory.

const SHA = "a".repeat(40);

const FILE = ".fact/workflows/standard.py";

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
  first_sync_requested: false,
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
        open: [],
        telemetry: NO_TELEMETRY,
        agents: AGENTS,
      }),
    ),
  );
}

function refused(refusal: Schemas["Refusal"], fields: Partial<Schemas["NotificationOut"]> = {}) {
  return notification({
    notification_type: "error",
    run_id: null,
    task_key: null,
    title: "refused",
    body: "the error, whole",
    dedupe_key: `version_refused:acme:${SHA}:`,
    refusal,
    ...fields,
  });
}

function show(item: Schemas["NotificationOut"], project?: string) {
  serveProjects();
  renderWithRouter(<NeedsYou need={needOf(item)} project={project} />);
  return screen.findByRole("region", { name: "Needs you" });
}

const ERROR = `${"a long traceback line\n".repeat(200)}ImportError: cannot import name 'gate'`;

test("a project refusal leads with Fix with AI: AI edit opens with the whole error, file, SHA and what fixed means", async () => {
  serveProjects();
  const item = refused(
    {
      class: "project",
      worker: "control",
      home_sha: SHA,
      file: ".fact/workflows/standard.py",
      line: 12,
      sandbox: "default",
    },
    { body: ERROR },
  );
  const { router } = renderWithRouter(<NeedsYou need={needOf(item)} project="acme" />);
  const card = await screen.findByRole("region", { name: "Needs you" });
  const fix = await within(card).findByRole("button", { name: "Fix with AI" });
  // the first action, before Open <file>
  expect(within(card).getAllByRole("button")[0]).toBe(fix);
  // off until the factory's version is known, so the message always holds it
  await waitFor(() => {
    expect(fix).toBeEnabled();
  });
  fireEvent.click(fix);
  await waitFor(() => {
    expect(router.state.location.pathname).toBe("/projects/acme/chats/edit");
  });
  const message = router.state.location.state.message ?? "";
  expect(message).toContain("The factory runs fact 0.4.1.");
  expect(message).toContain(ERROR);
  expect(message).toContain(".fact/workflows/standard.py, line 12");
  expect(message).toContain(`${SHA} (https://github.com/example/acme/commit/${SHA})`);
  expect(message).toContain("`python -m fact.sdk.check .fact` passes");
  expect(message).toContain("the sandbox `default` builds");
  expect(message).toContain("includes 0.4.1, and the workflows pass the check at it");
});

test("a pool paused by a workflow code error offers Fix with AI, with its file and line, beside Resume", async () => {
  serveProjects();
  const error = `${FILE}, line 41: TypeError: got an unexpected keyword argument 'level'`;
  const item = refused(
    { class: "project", worker: "runner", file: FILE, line: 41 },
    {
      notification_type: "pool_paused",
      body: error,
      dedupe_key: "pool_paused:acme:acme/docker:pool_misconfigured",
    },
  );
  const { router } = renderWithRouter(
    asSignedIn("admin", <NeedsYou need={needOf(item)} project="acme" />),
  );
  const card = await screen.findByRole("region", { name: "Needs you" });
  expect(card).toHaveTextContent("Fix the workflow's code, then resume the pool.");
  expect(within(card).getByRole("button", { name: "Resume" })).toBeEnabled();
  const fix = await within(card).findByRole("button", { name: "Fix with AI" });
  await waitFor(() => {
    expect(fix).toBeEnabled();
  });
  fireEvent.click(fix);
  await waitFor(() => {
    expect(router.state.location.state.message).toContain(error);
  });
  expect(router.state.location.state.message).toContain("raised an error in its code");
});

test("a member who is not an admin sees Fix with AI off, saying why", async () => {
  serveProjects();
  const item = refused({ class: "project", worker: "control", home_sha: SHA });
  renderWithRouter(asSignedIn("write", <NeedsYou need={needOf(item)} project="acme" />));
  const card = await screen.findByRole("region", { name: "Needs you" });
  await expectReadOnly(
    await within(card).findByRole("button", { name: "Fix with AI" }),
    AI_EDIT_ADMINS,
  );
});

test("a project refusal leads to its file at its line at the refused SHA, at the refused SHA", async () => {
  const card = await show(
    refused({
      class: "project",
      worker: "control",
      home_sha: SHA,
      file: ".fact/workflows/standard.py",
      line: 12,
    }),
    "acme",
  );
  const open = await within(card).findByRole("link", {
    name: /Open \.fact\/workflows\/standard\.py/,
  });
  expect(card).toHaveTextContent(
    "Needs you. Fix `.fact/` in example/acme. This ends once a fixed version loads.",
  );
  expect(open).toHaveAttribute(
    "href",
    `https://github.com/example/acme/blob/${SHA}/.fact/workflows/standard.py#L12`,
  );
});

test("a project refusal with no file known opens the .fact/ folder at the refused SHA", async () => {
  const card = await show(refused({ class: "project", worker: "control", home_sha: SHA }), "acme");
  expect(await within(card).findByRole("link", { name: /Open \.fact\// })).toHaveAttribute(
    "href",
    `https://github.com/example/acme/tree/${SHA}/.fact`,
  );
});

test("an access refusal leads to the project's Settings", async () => {
  const card = await show(refused({ class: "access", worker: "control" }), "acme");
  expect(within(card).getByRole("link", { name: "Check access" })).toHaveAttribute(
    "href",
    "/projects/acme/settings",
  );
});

test("a missing pool is the factory's: no project fixes it, both fixes, and the project's config as a second link", async () => {
  const item = refused(
    {
      class: "factory",
      worker: "control",
      home_sha: SHA,
      file: ".fact/project.yaml",
      project: "acme",
    },
    { project_id: null, dedupe_key: "factory_refused:pool:gpu" },
  );
  const card = await show(item);
  expect(card).toHaveTextContent(
    "Runner pool `gpu` is not in the factory's settings. It is in the factory: no change in a project fixes it.",
  );
  expect(card).toHaveTextContent(
    "Whoever runs the factory fixes it: provide runner pool `gpu` in the factory's settings, or name one the factory has in the project's `.fact/project.yaml`.",
  );
  expect(
    await within(card).findByRole("link", { name: /Open \.fact\/project\.yaml/ }),
  ).toHaveAttribute("href", `https://github.com/example/acme/blob/${SHA}/.fact/project.yaml`);
  expect(within(card).getByRole("link", { name: "Open Pools" })).toHaveAttribute(
    "href",
    "/admin/pools",
  );
});

test("a machine refusal names the runner and its pool, gives the fix on it, and links to Admin's Pools", async () => {
  const item = refused(
    { class: "machine", worker: "runner", machine_id: "kryopc", pool: "docker" },
    { project_id: null, dedupe_key: "machine_refused:runner:kryopc:docker" },
  );
  const card = await show(item);
  expect(card).toHaveTextContent(
    "Runner `kryopc` of pool `docker`: Docker is not available. It is in the factory: no change in a project fixes it.",
  );
  expect(card).toHaveTextContent("on that machine: start Docker Desktop on `kryopc`.");
  expect(within(card).getByRole("link", { name: "Open Pools" })).toHaveAttribute(
    "href",
    "/admin/pools",
  );
});

test("a control worker's machine refusal gives the fix on worker `control`, never a host", async () => {
  const item = refused(
    { class: "machine", worker: "control" },
    { project_id: null, dedupe_key: "machine_refused:control:docker" },
  );
  const card = await show(item);
  expect(card).toHaveTextContent("on that machine: start Docker Desktop on worker `control`.");
});

test("a refusal sent before refusals had a class keeps the card that opens what to fix", async () => {
  const card = await show(
    refused(null as unknown as Schemas["Refusal"], { link: "https://example.com/fix" }),
    "acme",
  );
  expect(within(card).getByRole("link", { name: /Open what to fix/ })).toHaveAttribute(
    "href",
    "https://example.com/fix",
  );
});

test("Home's inbox lists the factory's own problems under Factory, apart from the projects' items", async () => {
  serveProjects();
  const machine = refused(
    { class: "machine", worker: "control" },
    {
      id: 2,
      project_id: null,
      title: "Worker `control`: Docker is not available",
      dedupe_key: "machine_refused:control:docker",
    },
  );
  const gate = notification({ id: 1, title: "acme waits", created_at: "2026-11-29T08:00:00Z" });
  server.use(
    http.get("/api/v1/notifications", ({ request, response }) => {
      const open = new URL(request.url).searchParams.get("resolved") !== "true";
      const items = open ? [machine, gate] : [];
      return response(200).json({ items, count: items.length });
    }),
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([])),
  );
  renderWithRouter(<Inbox selected={undefined} onSelect={() => undefined} />);

  const factory = await screen.findByRole("list", { name: "Factory items" });
  expect(within(factory).getByRole("button")).toHaveTextContent(
    "Worker `control`: Docker is not available",
  );
  expect(
    within(screen.getByRole("region", { name: "Factory" })).getByRole("heading"),
  ).toHaveTextContent("Factory");
  expect(screen.getByRole("list", { name: "Items" })).not.toHaveTextContent("Docker");
});
