import type { BackgroundStatus } from "@/lib/background-work";
import { relativeTo } from "@/lib/files-edited";
import { formatDuration } from "@/lib/format";
import { readEdit, wroteWhole } from "@/lib/tool-edits";
import type { Agent, ToolCall } from "@/lib/transcript";

// The one line a folded work row shows ("Worked 7s · ran 2 commands · read 3 files") and the short label of each
// tool call and subagent, from the call's tool and input. Every harness's edit tool reads as an edit (`readEdit`): one
// file edited per file it changed, a write of a whole file wrote it.

type ToolLabel = readonly [singular: string, plural: string, verb: string];

const TOOL_LABELS: Record<string, ToolLabel> = {
  Bash: ["command", "commands", "ran"],
  BashOutput: ["command output", "command outputs", "read"],
  Read: ["file", "files", "read"],
  NotebookEdit: ["notebook", "notebooks", "edited"],
  Grep: ["search", "searches", "ran"],
  Glob: ["file search", "file searches", "ran"],
  WebFetch: ["page", "pages", "fetched"],
  WebSearch: ["web search", "web searches", "ran"],
  TodoWrite: ["plan update", "plan updates", "made"],
};
const OTHER: ToolLabel = ["other tool", "other tools", "used"];
const EDITED: ToolLabel = ["file", "files", "edited"];
const WROTE: ToolLabel = ["file", "files", "wrote"];

/** What a call counts as in a folded line's summary, and how many: an edit counts each file it changed. */
function counted(call: ToolCall): [ToolLabel, number] {
  const known = TOOL_LABELS[call.name];
  if (known) return [known, 1];
  const files = readEdit(call);
  if (!files) return [OTHER, 1];
  const label = files.length > 0 && files.every(wroteWhole) ? WROTE : EDITED;
  return [label, Math.max(files.length, 1)];
}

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
    const [label, count] = counted(call);
    counts.set(label, (counts.get(label) ?? 0) + count);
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

/**
 * What the call did, in a few words: the command, the file, the pattern, the URL. An edit names its file without a
 * colon, relative to the session's folder `cwd` (`Edit src/app.py`), or how many it changed.
 */
export function callLabel(call: ToolCall, cwd?: string): string {
  const files = readEdit(call);
  if (files?.length === 1 && files[0]) return `${call.name} ${relativeTo(files[0].path, cwd)}`;
  if (files && files.length > 1) return `${call.name} ${String(files.length)} files`;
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

export type AgentStatus = BackgroundStatus;

export function agentStatus(agent: Agent): AgentStatus {
  if (agent.call?.background) return agent.call.background.status;
  if (!agent.call?.result) return "running";
  return agent.call.result.isError ? "failed" : "done";
}

export function agentSeconds(agent: Agent): number | undefined {
  const start = agent.call?.at;
  const background = agent.call?.background;
  const end = background ? background.endedAt : agent.call?.result?.at;
  return start === undefined || end === undefined ? undefined : (end - start) / 1000;
}
