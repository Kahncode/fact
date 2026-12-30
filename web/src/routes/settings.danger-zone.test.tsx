import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { SettingsPage } from "@/routes/settings";
import { NO_DELETE, serve, type State } from "@/routes/settings.fixtures";
import { renderWithRouter } from "@/test/render";

test("the danger zone pauses the project, then resumes it", async () => {
  const state = { paused: false, calls: [] as string[] };
  serve(state);
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  fireEvent.click(await screen.findByRole("button", { name: "Pause project" }));
  fireEvent.click(await screen.findByRole("button", { name: "Resume project" }));

  expect(await screen.findByRole("button", { name: "Pause project" })).toBeInTheDocument();
  expect(state.calls).toEqual(["pause", "resume"]);
});

test("with no open run, typing the project's name enables Delete, which deletes it and leaves", async () => {
  const state: State = { paused: false, calls: [] };
  serve(state);
  const onDeleted = vi.fn();
  renderWithRouter(<SettingsPage project="acme" onDeleted={onDeleted} />);

  fireEvent.click(await screen.findByRole("button", { name: "Delete project" }));
  const dialog = screen.getByRole("dialog", { name: "Delete acme" });
  expect(
    await within(dialog).findByText(/12 runs .* and 2 tasks, its costs \(\$42\.50\)/),
  ).toBeInTheDocument();
  expect(within(dialog).getByText(/Nothing on GitHub changes/)).toBeInTheDocument();
  const confirm = within(dialog).getByRole("button", { name: "Delete project" });
  const name = within(dialog).getByRole("textbox", { name: "Type acme to confirm" });
  fireEvent.change(name, { target: { value: "acm" } });
  expect(confirm).toBeDisabled();
  fireEvent.change(name, { target: { value: "acme" } });
  fireEvent.click(confirm);

  await waitFor(() => {
    expect(onDeleted).toHaveBeenCalledWith("acme");
  });
  expect(state.calls).toEqual(["delete acme"]);
});

test("with open runs, the delete row pauses the project, then offers a disabled Delete", async () => {
  const state: State = { paused: false, openRuns: 2, calls: [] };
  serve(state);
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  const row = await screen.findByRole("group", { name: "Delete this project" });
  expect(
    within(row).getByText(
      "A project with a run in progress cannot be deleted. Wait for it, stop it, or pause the project.",
    ),
  ).toBeInTheDocument();
  fireEvent.click(within(row).getByRole("button", { name: "Pause project" }));

  expect(await within(row).findByRole("button", { name: "Delete project" })).toBeDisabled();
  expect(
    within(row).getByText(
      "A project with a run in progress cannot be deleted. Wait for it, stop it, or pause the project.",
    ),
  ).toBeInTheDocument();
  expect(state.calls).toEqual(["pause"]);
});

test("Make public says what becomes readable, needs the name typed, then the row offers Make private", async () => {
  const state: State = { paused: false, calls: [] };
  serve(state);
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  fireEvent.click(await screen.findByRole("button", { name: "Make public" }));
  const dialog = screen.getByRole("dialog", { name: "Make acme public" });
  expect(within(dialog).getByText(/can then see all of acme, read only/)).toBeInTheDocument();
  expect(within(dialog).getByText(/scrubber is best-effort/)).toBeInTheDocument();
  expect(within(dialog).getByText(/cannot recall what was already seen/)).toBeInTheDocument();
  const confirm = within(dialog).getByRole("button", { name: "Make public" });
  const name = within(dialog).getByRole("textbox", { name: "Type acme to confirm" });
  fireEvent.change(name, { target: { value: "acm" } });
  expect(confirm).toBeDisabled();
  fireEvent.change(name, { target: { value: "acme" } });
  fireEvent.click(confirm);

  const row = await screen.findByRole("group", { name: "This project is public" });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  fireEvent.click(within(row).getByRole("button", { name: "Make private" }));

  expect(await screen.findByRole("button", { name: "Make public" })).toBeInTheDocument();
  expect(state.calls).toEqual(["public", "private"]);
});

test("a refused Make public shows the repositories that are not public in the dialog", async () => {
  const state: State = { paused: false, privateRepos: ["acme/home", "acme/api"], calls: [] };
  serve(state);
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  fireEvent.click(await screen.findByRole("button", { name: "Make public" }));
  const dialog = screen.getByRole("dialog", { name: "Make acme public" });
  fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "acme" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Make public" }));

  expect(await within(dialog).findByText(/acme\/home, acme\/api/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Make private" })).not.toBeInTheDocument();
});
