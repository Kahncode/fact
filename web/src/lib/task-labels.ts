/**
 * The labels another field or filter already says: fact's state labels (Status), and the type, priority and complexity
 * ones. `type:epic` and `type:human` are not work types and `fact:factory-<name>` is not a state, so nothing else says them.
 */
const FIELD_LABEL =
  /^(fact:(ready|planned|idea|needs-human)$|priority:|complexity:|type:(?!(epic|human)$))/i;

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
