import { expect, test } from "vitest";

import { homeTarget, projectTarget } from "@/lib/switch-project";

const at = (pathname: string, search: Record<string, unknown> = {}) => ({ pathname, search });

const HOME = "/projects/$project";
const TASKS = "/projects/$project/tasks";
const RUNS = "/projects/$project/runs";
const CHATS = "/projects/$project/chats";
const IMPROVE = "/projects/$project/improve";

// one row or more per row of the table in docs/spec/ui.md, Switching project; the current project is `a`
test.each([
  // a tab, or a view of Tasks or Improve: the same one
  ["/projects/a", {}, HOME, {}],
  ["/projects/a/inbox", {}, "/projects/$project/inbox", {}],
  ["/projects/a/chats", { filter: "history", q: "login" }, CHATS, { filter: "history" }],
  ["/projects/a/tasks", { view: "finished" }, TASKS, { view: "finished" }],
  [
    "/projects/a/tasks",
    {
      view: "all",
      closed: true,
      state: "done",
      type: "bug",
      complexity: "complex",
      priority: "high",
      sort: "cost",
      text: "login",
      label: "x",
    },
    TASKS,
    {
      view: "all",
      closed: true,
      state: "done",
      type: "bug",
      complexity: "complex",
      priority: "high",
      sort: "cost",
    },
  ],
  [
    "/projects/a/runs",
    { outcome: "failed", workflow: "standard", version: 2, stage: "checks", page: 3 },
    RUNS,
    { outcome: "failed", workflow: ["standard"], stage: "checks" },
  ],
  ["/projects/a/improve", {}, `${IMPROVE}/benchmarks`, {}],
  ["/projects/a/improve/benchmarks", {}, `${IMPROVE}/benchmarks`, {}],
  ["/projects/a/improve/comparisons", {}, `${IMPROVE}/comparisons`, {}],
  ["/projects/a/improve/experiments", {}, `${IMPROVE}/experiments`, {}],
  ["/projects/a/improve/scorers", {}, `${IMPROVE}/scorers`, {}],
  // a task, a run, an inbox item, a chat: its list
  ["/projects/a/tasks/gh%3Aacme%2Fapp%2312", {}, TASKS, {}],
  ["/projects/a/runs/r1", { step: "s1" }, RUNS, {}],
  ["/projects/a/inbox", { item: 4 }, "/projects/$project/inbox", {}],
  [
    "/projects/a/chats/gh%3Aacme%2Fapp%2312",
    { filter: "your_turn" },
    CHATS,
    { filter: "your_turn" },
  ],
  ["/projects/a/chats/edit", {}, CHATS, {}],
  // a workflow's insights
  [
    "/projects/a/insights",
    { range: "7d", workflow: "standard", version: 2, stage: "implement" },
    "/projects/$project/insights",
    { range: "7d", workflow: "standard", stage: "implement" },
  ],
  // a benchmark task, a comparison, a new comparison, an experiment: its list
  ["/projects/a/improve/benchmarks/gh%3A1", {}, `${IMPROVE}/benchmarks`, {}],
  ["/projects/a/improve/comparisons/3", {}, `${IMPROVE}/comparisons`, {}],
  ["/projects/a/improve/new-comparison", {}, `${IMPROVE}/comparisons`, {}],
  ["/projects/a/improve/experiments/faster", {}, `${IMPROVE}/experiments`, {}],
  // settings (`ProjectLayout` opens Home for who is not an admin there)
  ["/projects/a/settings", {}, "/projects/$project/settings", {}],
  // outside a project, or the setup
  ["/inbox", { item: 4 }, "/projects/$project/inbox", {}],
  ["/chats", { filter: "history", q: "x", project: "a", key: "k" }, CHATS, { filter: "history" }],
  ["/", {}, HOME, {}],
  ["/admin/danger-zone", {}, HOME, {}],
  ["/projects/a/onboarding", {}, HOME, {}],
])("switching from %s %o opens %s", (pathname, search, to, kept) => {
  const current = pathname.startsWith("/projects/") ? "a" : undefined;
  expect(projectTarget(at(pathname, search), current)).toEqual({ to, params: {}, search: kept });
});

test("a new chat stays a new chat, and a scorer keeps its name, score and order", () => {
  expect(projectTarget(at("/projects/a/chats/new"), "a")).toEqual({
    to: "/projects/$project/chats/$key",
    params: { key: "new" },
    search: {},
  });
  const scorer = at("/projects/a/improve/scorers/ci%20fixes", { score: "s", order: "lowest" });
  expect(projectTarget(scorer, "a")).toEqual({
    to: "/projects/$project/improve/scorers/$name",
    params: { name: "ci fixes" },
    search: { score: "s", order: "lowest" },
  });
});

test.each([
  ["/projects/projects/runs", "projects", RUNS],
  ["/projects/inbox/tasks", "inbox", TASKS],
  ["/projects", "projects", HOME], // the Projects page, not the project `projects`
  ["/inbox", undefined, "/projects/$project/inbox"], // Home's inbox, not the project `inbox`
])("a project named as a namespace resolves: %s", (pathname, current, to) => {
  expect(projectTarget(at(pathname), current).to).toBe(to);
});

test.each([
  ["/projects/a/inbox", "a", {}, "/inbox", {}],
  ["/projects/a/chats", "a", {}, "/chats", {}],
  ["/projects/a/chats/new", "a", { filter: "your_turn" }, "/chats", { filter: "your_turn" }],
  ["/projects/a/runs", "a", {}, "/", {}],
  ["/inbox", undefined, {}, "/", {}],
  ["/chats", undefined, {}, "/", {}],
])("picking Home from %s opens %s", (pathname, current, search, to, kept) => {
  expect(homeTarget(at(pathname, search), current)).toEqual({ to, search: kept });
});
