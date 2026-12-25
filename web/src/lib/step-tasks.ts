import type { Schemas } from "@/api/client";

// The tasks a step filed: an Apply (a planning run's, a report's) or the follow-ups step records the keys it created
// and edited in the step's `outputs.tasks`.

export interface StepTaskKeys {
  created: string[];
  edited: string[];
}

function keys(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((key): key is string => typeof key === "string") : [];
}

/** The keys a step created and edited, from its `outputs.tasks`; none when it recorded none. */
export function stepTasks(step: Schemas["StepOut"]): StepTaskKeys {
  const tasks = step.outputs?.tasks as { created?: unknown; edited?: unknown } | undefined;
  if (!tasks || typeof tasks !== "object") return { created: [], edited: [] };
  return { created: keys(tasks.created), edited: keys(tasks.edited) };
}

/** How many tasks a step filed. */
export function stepTaskCount(step: Schemas["StepOut"]): number {
  const { created, edited } = stepTasks(step);
  return created.length + edited.length;
}
