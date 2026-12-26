// The pages the theme scenarios (`themes.spec.ts`) and the width check (`widths.spec.ts`) open, each with the name of its
// screenshot. A page with a state to set up first (an open step, a halted factory) has a scenario of its own in each.

export const PAGES: readonly (readonly [url: string, name: string])[] = [
  ["/", "home"],
  ["/projects", "projects"],
  ["/projects/demo", "demo"],
  ["/projects/demo/inbox", "demo-inbox"],
  ["/projects/demo/tasks", "demo-tasks"],
  ["/projects/demo/runs", "demo-runs"],
  ["/projects/demo/settings", "demo-settings"],
  ["/new/project", "new-project"],
  ["/projects/widgets/onboarding", "widgets-onboarding"],
  ["/projects/demo/tasks/gh%3Aexample%2Fdemo%231", "demo-task"],
  ["/projects/demo/chats/gh%3Aexample%2Fdemo%231", "demo-task-plan"],
  ["/inbox", "home-inbox"],
  ["/chats", "home-chats"],
  ["/projects/demo/chats", "demo-chats"],
  ["/projects/demo/improve/benchmarks", "demo-benchmarks"],
  ["/projects/demo/improve/benchmarks/fact%3Ademo%2Fbench-1", "demo-benchmark-task"],
  ["/projects/demo/improve/experiments", "demo-experiments"],
  ["/projects/demo/improve/experiments/verify_tool", "demo-experiment"],
  ["/projects/demo/improve/scorers", "demo-scorers"],
  ["/projects/demo/improve/scorers/code_quality", "demo-scorer"],
  // `empty` has nothing in it: each tab shows its empty state
  ["/projects/empty/tasks", "empty-tasks"],
  ["/projects/empty/runs", "empty-runs"],
  ["/projects/empty/inbox", "empty-inbox"],
  ["/projects/empty/insights", "empty-insights"],
  ["/projects/empty/improve/benchmarks", "empty-benchmarks"],
];
