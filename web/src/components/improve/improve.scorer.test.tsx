import { fireEvent, screen, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { PROJECT, SCORERS, serveImprove } from "@/components/improve/improve.fixtures";
import { ScorerView } from "@/components/improve/scorer-page";
import { serveScorer } from "@/components/improve/scorer.fixtures";
import { ScorersView } from "@/components/improve/scorers-view";
import { HELD } from "@/components/tasks/task-detail.fixtures";
import { NARROW_QUERY } from "@/lib/narrow";
import type { ScorerSearch } from "@/lib/scorer-search";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A scorer's page (docs/spec/experiments.md, The Improve tab): one of its scores over the weeks and the runs it scored,
// and its Needs you card while its task is held.

afterEach(() => {
  vi.unstubAllGlobals();
});

/** The page with its search held as the URL would. */
function Scorer({ name, initial = {} }: { name: string; initial?: ScorerSearch }) {
  const [search, setSearch] = useState(initial);
  return <ScorerView project={PROJECT} name={name} search={search} onSearchChange={setSearch} />;
}

test("a scorer's page shows its score's weeks, and its scored runs with why, in the order asked", async () => {
  serveImprove();
  const asked = serveScorer();
  renderWithRouter(<Scorer name="code_quality" />);

  const runs = await screen.findByRole("table", { name: "Scored runs" });
  expect(
    await screen.findByRole("img", { name: "Code quality, oldest first: 0.7, 0.81" }),
  ).toBeVisible();
  expect(screen.getByRole("heading", { name: /^Scored runs\s*2$/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Score: / })).toBeNull(); // one score: nothing to pick
  const [, first] = within(runs).getAllByRole("row");
  if (!first) throw new Error("no scored run");
  const row = within(first);
  expect(row.getByText("One helper repeated in two files.")).toBeInTheDocument();
  expect(row.getByRole("link", { name: "Retry flaky checks once" })).toHaveAttribute(
    "href",
    "/projects/demo/runs/run-a",
  );
  expect(row.getByRole("link", { name: "#214" })).toHaveAttribute(
    "href",
    `/projects/demo/tasks/${encodeURIComponent("gh:example/demo#214")}`,
  );

  fireEvent.click(screen.getByRole("button", { name: "Lowest" }));
  await expect.poll(() => asked.at(-1)).toBe("code_quality lowest");
});

test("a scorer with several scores shows the one picked, and no Why without a note", async () => {
  serveImprove();
  const asked = serveScorer({ note: null });
  renderWithRouter(<Scorer name="diff_shape" initial={{ score: "files", order: "highest" }} />);

  await screen.findByRole("table", { name: "Scored runs" });
  expect(asked).toEqual(["files highest"]);
  expect(screen.queryByRole("columnheader", { name: "Why" })).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Score: Files" }));
  fireEvent.click(screen.getByRole("menuitemradio", { name: "Diff lines" }));
  await expect.poll(() => asked.at(-1)).toBe("diff_lines highest");
});

test("an unknown scorer says there is none", async () => {
  serveImprove();
  renderWithRouter(<Scorer name="nobody" />);

  expect(await screen.findByText("There is no such scorer")).toBeInTheDocument();
});

test("a held scorer needs you in the list and on its page until its card's Reschedule releases it", async () => {
  serveImprove();
  serveScorer();
  const key = "fact:demo/scorer-code_quality";
  let held = true;
  const scorers = () => SCORERS.map((each) => ({ ...each, held: held && each.task_key === key }));
  const needs: Schemas["TaskNeeds"] = {
    notification_id: 7,
    run_id: "scoring-3",
    notification_type: "task_held",
    title: `${key} is held: the last 3 runs failed in a row`,
    held_reason: "the last 3 runs failed in a row",
    body: "",
    task_key: key,
    link: null,
    gate_id: null,
    human_need: "instruction",
  };
  server.use(
    http.get("/api/v1/projects/{project}/scorers", ({ response }) => response(200).json(scorers())),
    http.get("/api/v1/projects/{project}/scorers/{name}", ({ params, response }) => {
      const found = scorers().find((each) => each.name === params.name);
      if (!found) throw new Error(`no scorer ${params.name}`);
      return response(200).json(found);
    }),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({
        ...HELD,
        key,
        url: null,
        state: held ? "needs_human" : "planned",
        task_hold: held ? "needs_human" : null,
        hold: null,
        needs: held ? needs : null,
      }),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) =>
      response(200).json(runDetail({ id: "scoring-3", task_key: key })),
    ),
    http.post("/api/v1/projects/{project}/tasks/{key}/release", ({ params, response }) => {
      expect(params.key).toBe(key);
      held = false;
      return response(200).json({ ...HELD, key, state: "planned" });
    }),
  );
  renderWithRouter(
    <>
      <ScorersView project={PROJECT} />
      <Scorer name="code_quality" />
    </>,
  );

  const list = await screen.findByRole("table", { name: "Scorers" });
  expect(within(list).getAllByText("Needs you")).toHaveLength(1);
  const card = await screen.findByRole("region", { name: "Needs you" });
  expect(card).toHaveTextContent("The last 3 runs failed in a row.");
  fireEvent.click(within(card).getByRole("button", { name: "Reschedule" }));

  await expect.poll(() => screen.queryByRole("region", { name: "Needs you" })).toBeNull();
  await expect.poll(() => within(list).queryByText("Needs you")).toBeNull();
});

test.each([
  { layout: "desktop", narrow: false },
  { layout: "narrow", narrow: true },
])("a click on a scorer's row opens it, one on its open menu does not ($layout)", async (each) => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: each.narrow && query === NARROW_QUERY,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
  serveImprove();
  renderWithRouter(<ScorersView project={PROJECT} />);
  const link = await screen.findByRole("link", { name: "code_quality" });
  const row = link.closest<HTMLElement>("tr, li");
  if (!row) throw new Error("no row");
  const followed = vi.fn();
  link.addEventListener("click", followed);

  fireEvent.click(within(row).getByRole("button", { name: "Score past runs" }));
  fireEvent.click(screen.getByText("Score the runs that ended in"));
  if (each.narrow) {
    const backdrop = screen.getByRole("dialog").parentElement;
    if (!backdrop) throw new Error("no backdrop");
    fireEvent.click(backdrop);
    expect(screen.queryByRole("dialog")).toBeNull();
  }
  expect(followed).not.toHaveBeenCalled();

  fireEvent.click(row);
  expect(followed).toHaveBeenCalledOnce();
});
