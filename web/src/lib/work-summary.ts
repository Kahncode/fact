import { formatDuration } from "@/lib/format";
import type { Agent, ToolCall } from "@/lib/transcript";

// The one line a folded work row shows ("Worked 7s · ran 2 commands · read 3 files") and the short label of each
// tool call and subagent, from the call's tool and input.

type ToolLabel = readonly [singular: string, plural: string, verb: string];

const TOOL_LABELS: Record<string, ToolLabel> = {
  Bash: ["command", "commands", "ran"],
  BashOutput: ["command output", "command outputs", "read"],
  Read: ["file", "files", "read"],
  Edit: ["file", "files", "edited"],
  MultiEdit: ["file", "files", "edited"],
  Write: ["file", "files", "wrote"],
  NotebookEdit: ["notebook", "notebooks", "edited"],
  Grep: ["search", "searches", "ran"],
  Glob: ["file search", "file searches", "ran"],
  WebFetch: ["page", "pages", "fetched"],
  WebSearch: ["web search", "web searches", "ran"],
  TodoWrite: ["plan update", "plan updates", "made"],
};
const OTHER: ToolLabel = ["other tool", "other tools", "used"];

function plural(count: number, [singular, many, verb]: ToolLabel): string {
  return `${verb} ${String(count)} ${count === 1 ? singular : many}`;
}

/** Seconds from the first call to the last result, or undefined without timestamps. */
export function workSeconds(calls: readonly ToolCall[]): number | undefined {
  const starts = calls.map((call) => call.at).filter((at) => at !== undefined);
  const ends = calls.map((call) => call.result?.at ?? call.at).filter((at) => at !== undefined);
  if (starts.length === 0 || ends.length === 0) return undefined;
  return (Math.max(...ends) - Math.min(...starts)) / 1000;
}

export function workSummary(calls: readonly ToolCall[]): string {
  const counts = new Map<ToolLabel, number>();
  for (const call of calls) {
    const label = TOOL_LABELS[call.name] ?? OTHER;
    counts.set(label, (counts.get(label) ?? 0) + 1);
  }
  const parts = [...counts].map(([label, count]) => plural(count, label));
  const pending = calls.some((call) => !call.result);
  const seconds = workSeconds(calls);
  const head = pending
    ? "Working"
    : seconds === undefined
      ? "Worked"
      : `Worked ${formatDuration(seconds)}`;
  return [head, ...parts].join(" · ");
}

function first(input: Record<string, unknown>, keys: readonly string[]): string | undefined {
  for (const key of keys) {
    const value = input[key];
    if (typeof value === "string" && value) return value;
  }
  return undefined;
}

/** What the call did, in a few words: the command, the file, the pattern, the URL. */
export function callLabel(call: ToolCall): string {
  const detail = first(call.input, [
    "description",
    "command",
    "file_path",
    "notebook_path",
    "pattern",
    "url",
    "query",
  ]);
  return detail ? `${call.name}: ${detail}` : call.name;
}

export type AgentStatus = "running" | "failed" | "done";

export function agentStatus(agent: Agent): AgentStatus {
  if (!agent.call?.result) return "running";
  return agent.call.result.isError ? "failed" : "done";
}

export function agentSeconds(agent: Agent): number | undefined {
  const start = agent.call?.at;
  const end = agent.call?.result?.at;
  return start === undefined || end === undefined ? undefined : (end - start) / 1000;
}
