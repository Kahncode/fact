import { expect, test } from "vitest";

import { nextSetup, setupsOf, startSetups, withoutSetup } from "@/lib/comparison-setups";

// The setups of New comparison's form: where they start, and the reference as they change.

const POOLS = ["demo/studio", "demo/cloud"];
const on = (variant: string, pool: string) => ({ variant, pool: `demo/${pool}` });

test("an experiment's setups all start on the first pool, the default the reference", () => {
  expect(startSetups(["tool"], POOLS)).toEqual({
    rows: [on("default", "studio"), on("tool", "studio")],
    reference: 0,
  });
});

test("Add setup stays on the first pool while a variant is left there", () => {
  const [first] = startSetups(["tool"], POOLS).rows;
  const rows = first ? [first] : [];
  expect(nextSetup({ rows, reference: 0 }, ["tool"], POOLS)).toEqual(on("tool", "studio"));
  expect(nextSetup(startSetups(["tool"], POOLS), ["tool"], POOLS)).toEqual(on("default", "cloud"));
});

test("the reference follows its setup when another is removed, and moves when it is removed", () => {
  const rows = [on("sonnet", "studio"), on("haiku", "studio"), on("default", "studio")];
  expect(withoutSetup({ rows, reference: 1 }, 0).reference).toBe(0);
  expect(withoutSetup({ rows, reference: 0 }, 0).reference).toBe(1); // the default
});

test("Compare again keeps the reference, less the setups on a pool that is gone", () => {
  const setups = [
    { ...on("default", "gone"), name: "default on gone" },
    { ...on("default", "studio"), name: "default on studio" },
    { ...on("tool", "studio"), name: "tool on studio" },
  ];
  expect(setupsOf({ setups, reference: "tool on studio" }, ["tool"], POOLS)).toEqual({
    rows: [on("default", "studio"), on("tool", "studio")],
    reference: 1,
  });
});
