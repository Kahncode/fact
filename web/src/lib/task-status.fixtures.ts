import type { Schemas } from "@/api/client";
import { task } from "@/test/fixtures";

export type Task = Schemas["TaskOut"];
type Run = NonNullable<Task["last_run"]>;

export const PR = {
  repo: "acme/app",
  number: 252,
  url: "https://github.com/acme/app/pull/252",
  merge_review: null,
};

export function run(fields: Partial<Run>): Run {
  return {
    id: "r1",
    status: "running",
    outcome: null,
    created_at: "2026-11-29T09:00:00Z",
    ...fields,
  };
}

export const SCHEDULE = {
  cron: "0 3 * * *",
  next_fire: "2026-11-30T03:00:00Z",
  next_fire_from: "cron",
  file: ".fact/schedules/nightly.yaml",
  file_url: "https://github.com/acme/app/blob/HEAD/.fact/schedules/nightly.yaml",
} satisfies Task["schedule"];

export const held = (fields: Partial<Task>) => task({ queue: "held", position: null, ...fields });
export const ended = (outcome: Schemas["RunOutcome"], fields: Partial<Run> = {}) =>
  run({ status: "finished", outcome, ...fields });
