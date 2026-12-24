/**
 * The labels another field or filter already says: fact's state labels (Status), and the type, priority and complexity
 * ones. `type:epic` is not a type a task shows and `fact:factory-<name>` is not a state, so nothing else says them.
 */
const FIELD_LABEL =
  /^(fact:(ready|planned|idea|needs-human)$|priority:|complexity:|type:(?!epic$))/i;

const HUMAN_LABEL = "type:human";

/** Whether only a person can do the task (docs/spec/planning.md, Human tasks). */
export function isHumanTask(task: { labels: readonly string[] }): boolean {
  return task.labels.some((label) => label.toLowerCase() === HUMAN_LABEL);
}

/** The type a task shows and is filtered by: `human`, which is not a work type, else its work type. */
export function shownType(task: { type: string; labels: readonly string[] }): string {
  return isHumanTask(task) ? "human" : task.type;
}

/** Whether a column or another filter already says the label, so the Label filter leaves it out. */
export function isFieldLabel(label: string): boolean {
  return FIELD_LABEL.test(label);
}
