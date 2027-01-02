import type { Schemas } from "@/api/client";

// The tasks a step filed: a proposal's writes (a planning run's commit, a report's) or the follow-ups step records the keys it created,
// edited and closed in the step's `outputs.tasks`.

export interface StepTaskKeys {
  created: string[];
  edited: string[];
  closed: string[];
}

function keys(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((key): key is string => typeof key === "string") : [];
}

/** The keys a step created, edited and closed, from its `outputs.tasks`; none when it recorded none. */
export function stepTasks(step: Schemas["StepOut"]): StepTaskKeys {
  const tasks = step.outputs?.tasks as
    { created?: unknown; edited?: unknown; closed?: unknown } | undefined;
  if (!tasks || typeof tasks !== "object") return { created: [], edited: [], closed: [] };
  return { created: keys(tasks.created), edited: keys(tasks.edited), closed: keys(tasks.closed) };
}

/** How many tasks a step wrote. */
export function stepTaskCount(step: Schemas["StepOut"]): number {
  const { created, edited, closed } = stepTasks(step);
  return created.length + edited.length + closed.length;
}
