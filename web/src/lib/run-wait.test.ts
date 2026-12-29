import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { apiDate, formatDateTime } from "@/lib/format";
import { pauseText, pauseWords } from "@/lib/run-wait";

const UNTIL = "2026-12-30T03:01:00Z";
const AT = formatDateTime(apiDate(UNTIL));

const POOL = { until: null, pool: "atlas/linux", machine_id: null };

test.each<[Schemas["RunPause"], string]>([
  [
    { ...POOL, cause: "usage_reserve", until: UNTIL },
    `Until ${AT}: pool linux reached its usage reserve`,
  ],
  [{ ...POOL, cause: "person" }, "Until a person resumes pool linux"],
  [{ ...POOL, cause: "misconfigured" }, "Until pool linux is fixed and resumed"],
  [
    { ...POOL, cause: "daily_budget", until: UNTIL, pool: null },
    `Until ${AT}: the daily budget is spent`,
  ],
  [{ ...POOL, cause: "no_runner", pool: null }, "No runner is connected"],
  [
    { ...POOL, cause: "runner_disconnected", machine_id: "build-01" },
    "Runner build-01 is disconnected",
  ],
])("what paused a run reads as its cause and its end: $cause", (pause, words) => {
  expect(pauseText(pause)).toBe(words);
  expect(pauseWords(pause)).toBe(words.charAt(0).toLowerCase() + words.slice(1));
});
