import { screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { DangerZone } from "@/components/settings/danger-zone";
import { renderWithQuery } from "@/test/render";

function project(name: string): Schemas["ProjectOut"] {
  return {
    id: 1,
    name,
    home_repo: "acme/home",
    status: "active",
    path: null,
    repositories: [],
    paused: false,
    visibility: "private",
    access: "write",
    open_runs: 0,
    first_sync_requested: false,
    held: [],
  };
}

const NO_DELETE = () => undefined;

test("the factory project has no Make public row, any other project has", () => {
  const { unmount } = renderWithQuery(
    <DangerZone project={project("_factory")} onDeleted={NO_DELETE} />,
  );
  expect(screen.getByRole("button", { name: "Pause project" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Make public" })).not.toBeInTheDocument();
  unmount();

  renderWithQuery(<DangerZone project={project("acme")} onDeleted={NO_DELETE} />);
  expect(screen.getByRole("button", { name: "Make public" })).toBeInTheDocument();
});
