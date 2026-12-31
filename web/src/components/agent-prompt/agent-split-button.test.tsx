import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { NewChatButton, NewChatPicker } from "@/components/chats/new-chat";
import { FixWithAi } from "@/components/needs-you/fix-with-ai";
import { CHAT_PLACE_KEY } from "@/lib/chat-place";
import { AGENTS, NO_TELEMETRY, projectProblem } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Every button that starts a chat, in fact or with the person's agent (docs/spec/ui-chats.md, In fact or with your
// agent): one choice for all of them, remembered in the browser, and the prompt while fact cannot run the chat.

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
  access: "admin",
  open_runs: 0,
  quiet: false,
  first_sync_requested: false,
} satisfies Schemas["ProjectOut"];
const NO_RUNNER = projectProblem({
  case: "no_runner",
  severity: "error",
  title: "No runner connected",
  detail: "",
  reason: "",
});
const FIX = { refusal: undefined, error: "gate() is deprecated: use Gate" };

function serve({ problems = [] as Schemas["ProjectProblem"][] } = {}) {
  server.use(
    http.get("/api/v1/projects", ({ response }) => response(200).json([ACME])),
    http.get("/api/v1/projects/{project}", ({ response }) => response(200).json(ACME)),
    http.get("/api/v1/projects/{project}/problems", ({ response }) => response(200).json(problems)),
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.29.1",
        factory_sha: "a".repeat(40),
        local_factory: false,
        open: [],
        telemetry: NO_TELEMETRY,
        agents: AGENTS,
      }),
    ),
  );
}

const openMenu = async () => {
  fireEvent.click(await screen.findByRole("button", { name: "Where this chat runs" }));
  return within(screen.getByRole("menu", { name: "Where this chat runs" }));
};

beforeEach(() => {
  localStorage.clear();
});

test("a chat starts in fact until With your agent is picked, which every chat button then follows", async () => {
  serve();
  const first = renderWithRouter(<NewChatButton project="acme" />);
  fireEvent.click(await screen.findByRole("button", { name: "New chat" }));
  await waitFor(() => {
    expect(first.router.state.location.pathname).toBe("/projects/acme/chats/new");
  });

  const menu = await openMenu();
  expect(menu.getByRole("menuitemradio", { name: /^In fact/ })).toBeChecked();
  fireEvent.click(menu.getByRole("menuitemradio", { name: /^With your agent/ }));
  expect(await screen.findByLabelText("The prompt")).toHaveTextContent("example/acme");
  first.unmount();

  // after a reload, another chat's button
  const { router } = renderWithRouter(<FixWithAi project="acme" fix={FIX} />);
  fireEvent.click(await screen.findByRole("button", { name: "Fix with AI with your agent" }));
  const dialog = await screen.findByRole("dialog", { name: "Fix with AI with your agent" });
  expect(await within(dialog).findByLabelText("The prompt")).toHaveTextContent(FIX.error);
  expect(router.state.location.pathname).toBe("/");
});

test("with no runner connected Fix with AI gives the prompt, In fact off with why, until one connects", async () => {
  serve({ problems: [NO_RUNNER] });
  const { client } = renderWithRouter(<FixWithAi project="acme" fix={FIX} />);
  const button = await screen.findByRole("button", { name: "Fix with AI with your agent" });
  const inFact = (await openMenu()).getByRole("menuitemradio", { name: /^In fact/ });
  expect(inFact).toBeDisabled();
  expect(inFact).toHaveTextContent("No runner of the project is connected.");
  fireEvent.click(button);
  expect(await screen.findByLabelText("The prompt")).toBeInTheDocument();
  expect(localStorage.getItem(CHAT_PLACE_KEY)).toBeNull();

  serve();
  await client.invalidateQueries();
  expect(await screen.findByRole("button", { name: "Fix with AI" })).toBeEnabled();
});

test.each([
  ["error", "Fix with AI with your agent", "New chat with your agent"],
  ["warning", "Fix with AI", "New chat"], // the previous version still runs
] as const)(
  "a refused version that is an %s decides whether fact can run a chat",
  async (severity, ...names) => {
    serve({ problems: [{ ...NO_RUNNER, case: "config_refused", severity }] });
    renderWithRouter(
      <>
        <FixWithAi project="acme" fix={FIX} />
        <NewChatButton project="acme" />
      </>,
    );
    for (const name of names)
      expect(await screen.findByRole("button", { name })).toBeInTheDocument();
    const [menu] = screen.getAllByRole("button", { name: "Where this chat runs" });
    if (menu) fireEvent.click(menu);
    const inFact = screen.getByRole("menuitemradio", { name: /^In fact/ });
    if (severity === "warning") expect(inFact).toBeEnabled();
    else {
      expect(inFact).toBeDisabled();
      expect(inFact).toHaveTextContent("fact can run no version of the project.");
    }
  },
);

test("Home's New chat gives the prompt of a picked project with no runner, saying why", async () => {
  serve({ problems: [NO_RUNNER] });
  const { router } = renderWithRouter(<NewChatPicker />);
  fireEvent.click(await screen.findByRole("button", { name: "New chat" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: "acme" }));
  const dialog = await screen.findByRole("dialog", { name: "New chat with your agent" });
  expect(dialog).toHaveTextContent("No runner of the project is connected.");
  expect(router.state.location.pathname).toBe("/");
});
