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

/** The Label filter's choices: the labels the tasks carry that no other filter covers, and the one picked. */
export function labelChoices(
  tasks: readonly { labels: readonly string[] }[],
  picked: string | undefined,
): string[] {
  const labels = new Set(
    tasks.flatMap((task) => task.labels).filter((label) => !FIELD_LABEL.test(label)),
  );
  if (picked) labels.add(picked);
  return [...labels].sort();
}
