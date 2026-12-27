// What a task's labels mean (docs/spec/task-tracker.md, Labels), read whatever their case, as the API reads them. Every
// other file asks here, and never compares a label itself.

export const READY_LABEL = "fact:ready";
export const PLANNED_LABEL = "fact:planned";
export const HUMAN_LABEL = "type:human";
export const EPIC_LABEL = "type:epic";

/**
 * The labels another field, column or filter already says: fact's state labels (Status), and the type, priority and
 * complexity ones. `type:epic` is not a type a task shows and `fact:factory-<name>` is not a state, so nothing else
 * says them.
 */
const FIELD_LABEL =
  /^(fact:(ready|planned|idea|needs-human)$|priority:|complexity:|type:(?!epic$))/i;

interface Labeled {
  labels: readonly string[];
}

function carries(task: Labeled, name: string): boolean {
  return task.labels.some((label) => label.toLowerCase() === name);
}

/**
 * Whether the task is a human task (docs/spec/planning.md, Human tasks): only a person does it, fact never runs it nor
 * marks it ready, and Done on its card closes it.
 */
export function isHumanTask(task: Labeled): boolean {
  return carries(task, HUMAN_LABEL);
}

/** Whether the task is marked ready; a human task never is, whatever it carries. */
export function isMarkedReady(task: Labeled): boolean {
  return carries(task, READY_LABEL) && !isHumanTask(task);
}

/** Whether the task carries `fact:planned`: on a scheduled task, a person switched it off. */
export function isMarkedPlanned(task: Labeled): boolean {
  return carries(task, PLANNED_LABEL);
}

/** The type a task shows and is filtered by: `human`, which is not a work type, else its work type. */
export function shownType(task: Labeled & { type: string }): string {
  return isHumanTask(task) ? "human" : task.type;
}

/** The labels nothing else on a page says: what its lists of labels and the Label filter show. */
export function otherLabels(labels: readonly string[]): string[] {
  return labels.filter((label) => !FIELD_LABEL.test(label));
}
