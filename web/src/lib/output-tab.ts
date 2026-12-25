/** A tab of a step's output, from what the step received to what it gave. */
export type OutputTab =
  "prompt" | "inputs" | "instructions" | "transcript" | "log" | "files" | "tasks" | "answer";

/** The tabs whose flag is on, in order. */
export function shownTabs(flags: [OutputTab, unknown][]): OutputTab[] {
  return flags.filter(([, on]) => Boolean(on)).map(([tab]) => tab);
}
