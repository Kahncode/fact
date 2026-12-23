import { expect, test } from "vitest";

import { fixPrompt, setupPrompt } from "@/components/onboarding/setup-prompt";

// The prompt is the product: it names the project, its pool, the factory's fact version and the `fact-check` command at
// it, so the person's agent writes for the fact this factory runs (docs/spec/onboarding.md, The prompt).

const CHECK =
  "uvx --python 3.15 --from 'fact-sdk @ git+https://github.com/Kahncode/fact@abc123#subdirectory=sdk' fact-check .fact";
const FACTS = {
  project: "widgets",
  home: "acme/widgets",
  default_branch: "trunk",
  task_source: "github" as const,
  runner_pool: "default",
  fact_version: "0.28.0",
  docs_url: "https://app.sofact.dev/docs/agents/0.28.0-3f9c1b7a2e/",
  check_command: CHECK,
  starter_files: [
    { path: ".fact/project.yaml", content: "name: widgets\nrunner_pool: default\n" },
    { path: ".fact/repo.yaml", content: "test: []\n" },
  ],
};

test.each([
  ["setup", setupPrompt(FACTS)],
  ["fix", fixPrompt(FACTS, "fact range ~0.1 excludes 0.28.0")],
])("the %s prompt names the project, its pool, the factory version and its check", (_, prompt) => {
  expect(prompt).toContain("`widgets`");
  expect(prompt).toContain("runner pool `default`");
  expect(prompt).toContain("fact 0.28.0");
  expect(prompt).toContain(`${FACTS.docs_url}config.md`);
  expect(prompt).toContain(CHECK);
  expect(prompt).toContain("name: widgets\nrunner_pool: default");
  expect(prompt).toContain("pull request on `trunk`");
});

test("the fix prompt says what fact found wrong", () => {
  expect(fixPrompt(FACTS, "fact range ~0.1 excludes 0.28.0")).toContain(
    "fact range ~0.1 excludes 0.28.0",
  );
});
