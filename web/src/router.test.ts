import { expect, test } from "vitest";

import { router } from "@/router";

// URLs are namespaced, never reserved (docs/spec/16-decisions.md): a path level holds fixed words or one parameter,
// never both, so a parameter's value (a project's name) can never be taken by a page of the app.

/** The levels of `paths` holding a parameter beside anything else, as `/a/b: $x, c`. */
function mixedLevels(paths: readonly string[]): string[] {
  const levels = new Map<string, Set<string>>();
  for (const path of paths) {
    const segments = path.split("/").filter(Boolean);
    segments.forEach((segment, depth) => {
      const level = `/${segments.slice(0, depth).join("/")}`;
      levels.set(level, (levels.get(level) ?? new Set()).add(segment));
    });
  }
  return [...levels]
    .filter(
      ([, children]) => children.size > 1 && [...children].some((each) => each.startsWith("$")),
    )
    .map(([level, children]) => `${level}: ${[...children].sort().join(", ")}`);
}

test("a level holding both a fixed path and a parameter is found", () => {
  expect(mixedLevels(["/projects", "/$project", "/runs/$runId", "/runs/new"])).toEqual([
    "/: $project, projects, runs",
    "/runs: $runId, new",
  ]);
  expect(
    mixedLevels(["/", "/projects", "/projects/$project", "/projects/$project/tasks/$key"]),
  ).toEqual([]);
});

test("no level of the app's routes holds both a fixed path and a parameter", () => {
  expect(mixedLevels(Object.keys(router.routesByPath))).toEqual([]);
});

test.each(["projects", "runs", "inbox", "new", "tasks", "settings"])(
  "a project named %s reaches each of its pages",
  (name) => {
    const pages: [string, string][] = [
      [`/projects/${name}`, "/projects/$project/"],
      [`/projects/${name}/inbox`, "/projects/$project/inbox"],
      [`/projects/${name}/tasks`, "/projects/$project/tasks"],
      [`/projects/${name}/tasks/gh%3Aacme%2Fapp%2312`, "/projects/$project/tasks/$key"],
      [`/projects/${name}/runs`, "/projects/$project/runs"],
      [`/projects/${name}/runs/r1`, "/projects/$project/runs/$runId"],
      [`/projects/${name}/insights`, "/projects/$project/insights"],
      [`/projects/${name}/settings`, "/projects/$project/settings"],
    ];
    for (const [path, route] of pages) {
      const matches = router.matchRoutes(path, {});
      expect(matches.at(-1)?.routeId, path).toBe(route);
      expect(matches.at(-1)?.params, path).toMatchObject({ project: name });
    }
  },
);

test("a project is not at the root, and there is no `/inbox`", () => {
  for (const path of ["/demo", "/demo/tasks", "/inbox"]) {
    expect(router.matchRoutes(path, {}).at(-1)?.routeId, path).toBe("__root__");
  }
});

test("Admin's pages are fixed words under `/admin`, Pools first", () => {
  expect(router.matchRoutes("/admin/pools", {}).at(-1)?.routeId).toBe("/admin/pools");
  expect(router.matchRoutes("/admin", {}).at(-1)?.routeId).toBe("/admin/");
});
