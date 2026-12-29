import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { UsageSection } from "@/components/run/usage-tables";
import { step } from "@/test/fixtures";
import CASE from "@/test/usage-case.json";

// The run page's Usage section on the case `fact.core.step_usage` is tested on (`core/tests/test_step_usage.py`): the same
// rows and totals, an unreported cost shown as unknown and counted apart, never as $0.

const STEPS = CASE.steps.map((fields, at) => step({ ...fields, id: `s${String(at)}` }));
const MANIFEST: Schemas["ManifestStage"][] = [
  {
    id: "implement",
    label: "Implement",
    executor: "agent",
    place: "main_path",
    hidden_until_started: false,
  },
];

function texts(name: string): string[] {
  return within(screen.getByRole("table", { name }))
    .getAllByRole("row")
    .slice(1)
    .map((row) => row.textContent);
}

test("one row per step with usage and a total, or the totals per harness and model", () => {
  const opened: Schemas["StepOut"][] = [];
  render(
    <UsageSection
      run={{ steps: STEPS, manifest: MANIFEST }}
      onSelect={(chosen) => {
        opened.push(chosen);
      }}
    />,
  );

  expect(texts("Usage per step")).toEqual([
    "Implement1claude-code / claude-sonnet-5-512m 30s4090K5K100K15K8K$1.23",
    "Implement · fix_checks2claude-code / claude-sonnet-5-52m 00s9110K20K——1K$0.25",
    "review (cut short)1claude-code / claude-opus-5-5asked for opus1m 00s530K2K40K8K2Kunknown",
    "fix_ci1claude-code / claude-sonnet-5-5running——————unknown",
    "address1pi / openrouter · z-ai/glm-5.4asked for openrouter/auto-code1m 00s35K6K4K—1K$0.05",
    "classifier1subquadratic/subq-snap-1.310s——8K1K——<$0.01", // a script's: its model and no harness
    "classifier2subquadratic/subq-snap-1.310s——8K1K——unknown",
    "Total7 steps16m 50s57110K49K146K23K12K$1.53 + 3 unknown",
  ]);
  fireEvent.click(screen.getByRole("button", { name: "review (cut short)" }));
  expect(opened.map((chosen) => chosen.stage_id)).toEqual(["review"]);

  fireEvent.click(screen.getByRole("button", { name: "Per harness and model" }));
  expect(screen.queryByRole("table", { name: "Usage per step" })).not.toBeInTheDocument();
  expect(texts("Usage per harness and model")).toEqual([
    "claude-code / claude-sonnet-5-5314m 30s49110K25K100K15K9K$1.48 + 1 unknown",
    "claude-code / claude-opus-5-5asked for opus11m 00s530K2K40K8K2K$0.00 + 1 unknown",
    "pi / openrouter · z-ai/glm-5.4asked for openrouter/auto-code11m 00s35K6K4K—1K$0.05",
    "subquadratic/subq-snap-1.3220s——16K2K——<$0.01 + 1 unknown",
  ]);
});

test("a step several models answered shows its main one and how many others", () => {
  const answered = (model: string) => ({
    ...{ model, calls: 1, tokens_in: 10, tokens_out: 1, cost_usd: 0.01 },
    ...{ cache_read_tokens: 0, cache_write_tokens: 0 },
  });
  const served_models = ["z-ai/glm-5.4", "acme/one", "acme/two"].map(answered);
  const routed = step({ ...STEPS[6], served_models });
  render(<UsageSection run={{ steps: [routed], manifest: null }} onSelect={() => undefined} />);
  expect(texts("Usage per step")[0]).toContain(
    "pi / openrouter · z-ai/glm-5.4and 2 other models · asked for openrouter/auto-code",
  );
});

test("with one harness and model there is no per-model view", () => {
  render(
    <UsageSection
      run={{ steps: STEPS.slice(0, 2), manifest: MANIFEST }}
      onSelect={() => undefined}
    />,
  );
  expect(screen.queryByRole("group", { name: "Usage view" })).not.toBeInTheDocument();
});

test("a run with no usage yet says so", () => {
  render(<UsageSection run={{ steps: [step({})], manifest: null }} onSelect={() => undefined} />);
  expect(screen.getByText("No usage yet")).toBeInTheDocument();
});

test("a harness and model's row names the models asked for where they differ, and the harness versions", () => {
  const ran = [
    { ...STEPS[1], harness_version: "2.1.331", served_model: "claude-sonnet-5-5" }, // as asked
    { ...STEPS[3], harness_version: "2.1.340", model: "sonnet" },
    { ...STEPS[4], harness_version: null, model: "claude-opus-5-5", served_model: null }, // reported nothing
  ].map((fields) => step(fields));
  render(<UsageSection run={{ steps: ran, manifest: MANIFEST }} onSelect={() => undefined} />);

  fireEvent.click(screen.getByRole("button", { name: "Per harness and model" }));
  const [sonnet, opus] = texts("Usage per harness and model");
  expect(sonnet).toMatch(
    /^claude-code \/ claude-sonnet-5-5asked for sonnet · claude-code 2\.1\.331, 2\.1\.340\d/,
  );
  expect(opus).toMatch(/^claude-code \/ claude-opus-5-5\d/);
});
