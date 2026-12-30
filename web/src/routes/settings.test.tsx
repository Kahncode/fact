import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { AI_EDIT_ADMINS } from "@/components/settings/edit-button";
import { SettingsPage } from "@/routes/settings";
import { NO_DELETE, serve, type State } from "@/routes/settings.fixtures";
import { asReader, asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";

test("the header says the settings are code and edits them; the sections start with what an admin operates", async () => {
  serve({ paused: false, calls: [] });
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  expect(
    await screen.findByRole("link", { name: "Edit .fact/project.yaml on GitHub" }),
  ).toHaveAttribute("href", "https://github.com/acme/home/edit/trunk/.fact/project.yaml");
  expect(screen.getByRole("button", { name: "AI edit" })).toBeEnabled();
  expect(screen.getByText(/Most settings are code/)).toHaveTextContent(
    "in the .fact/ folder of acme/home",
  );
  const order = screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent);
  expect(order).toEqual(["Runners", "Repositories", "Workflows", "Danger zone"]);
});

test("each workflow says whose it is and opens its file where it is kept", async () => {
  serve({ paused: false, calls: [] });
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  const own = await screen.findByRole("listitem", { name: "standard" });
  expect(own).toHaveTextContent("Your own · a person merges");
  expect(within(own).getByRole("link")).toHaveAttribute(
    "href",
    "https://github.com/acme/home/blob/trunk/.fact/workflows/standard.yaml",
  );
  const stock = screen.getByRole("listitem", { name: "chat" });
  expect(stock).toHaveTextContent("fact's stock workflow");
  expect(within(stock).getByRole("link")).toHaveAttribute(
    "href",
    "https://github.com/acme/fact/blob/c79323c/.fact/workflows/chat.yaml",
  );
});

test("AI edit starts the project's edit with its default message and opens its chat", async () => {
  const state: State = { paused: false, calls: [] };
  serve(state);
  const { router } = renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  fireEvent.click(await screen.findByRole("button", { name: "AI edit" }));
  await waitFor(() => {
    expect(router.state.location.pathname).toBe("/projects/acme/chats/fact%3Aacme%2Fedit-1");
  });
  expect(state.calls).toEqual(['edit "What is out of date in `.fact/`?"']);
});

test("while an edit's PR is open the header says so, and AI edit opens it, sending nothing", async () => {
  const pr = {
    repo: "acme/home",
    number: 12,
    url: "https://github.com/acme/home/pull/12",
    state: "open" as const,
  };
  const state: State = { paused: false, calls: [], edit: { state: "open_pr", key: "k", pr } };
  serve(state);
  const { router } = renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  expect(await screen.findByRole("link", { name: "Edit in review: PR #12" })).toHaveAttribute(
    "href",
    pr.url,
  );
  fireEvent.click(screen.getByRole("button", { name: "AI edit" }));
  await expect.poll(() => router.state.location.pathname).toBe("/projects/acme/chats/k");
  expect(state.calls).toEqual([]);
});

test("a draft edit shows beside AI edit; a member sees AI edit off, saying why", async () => {
  serve({ paused: false, calls: [], edit: { state: "draft", key: "k", run_id: "r1" } });
  renderWithRouter(asSignedIn("write", <SettingsPage project="acme" onDeleted={NO_DELETE} />));

  expect(await screen.findByRole("link", { name: "Draft edit" })).toHaveAttribute(
    "href",
    "/projects/acme/chats/edit",
  );
  await expectReadOnly(screen.getByRole("button", { name: "AI edit" }), AI_EDIT_ADMINS);
});

test.each([
  ["under", { budget_usd: "20", spent_usd: "5", held: false }, "$5.00 of $20.00", "25"],
  ["reached", { budget_usd: "20", spent_usd: "21.5", held: true }, "Reached", "100"],
])("a daily budget %s shows its spend and how much is used", async (_, spend, words, used) => {
  serve({ paused: false, calls: [], spend });
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  const budget = await screen.findByRole("region", { name: "Daily budget" });
  expect(budget).toHaveTextContent(words);
  expect(within(budget).getByRole("meter")).toHaveAttribute("aria-valuenow", used);
});

test("without a daily budget the spend shows alone", async () => {
  serve({ paused: false, calls: [], spend: { budget_usd: null, spent_usd: "5", held: false } });
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  const budget = await screen.findByRole("region", { name: "Daily budget" });
  expect(budget).toHaveTextContent("$5.00 spent today");
  expect(within(budget).queryByRole("meter")).not.toBeInTheDocument();
});

test("a project admin sees the Runners section, with a card per pool; a member and a public visitor do not", async () => {
  serve({ paused: false, calls: [] });
  const admin = renderWithRouter(
    asSignedIn("admin", <SettingsPage project="acme" onDeleted={NO_DELETE} />),
  );

  const runners = await screen.findByRole("region", { name: "Runners" });
  expect(await within(runners).findByRole("region", { name: "Pool docker" })).toBeInTheDocument();
  admin.unmount();

  for (const ui of [
    asSignedIn("write", <SettingsPage project="acme" onDeleted={NO_DELETE} />),
    asReader(<SettingsPage project="acme" onDeleted={NO_DELETE} />),
  ]) {
    const shown = renderWithRouter(ui);
    expect(await screen.findByRole("region", { name: "Workflows" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Runners" })).not.toBeInTheDocument();
    shown.unmount();
  }
});
