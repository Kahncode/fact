import { failed } from "@/lib/transcript-places";
import type { Agent, Item, Notice, ToolCall } from "@/lib/transcript";

// A chat's turn from its step's transcript (docs/spec/11-ui-and-notifications.md, Planning view): what the agent did,
// folded into one line above its reply, apart from the reply itself and from the warnings, which are never folded.

/** The harness's own call for the turn's structured answer: not work the agent did. */
const ANSWER_TOOL = "StructuredOutput";

export interface TurnWork {
  /** What the fold holds, in order: the calls, the subagents, the routine notices, the words between them. */
  items: Item[];
  /** Its session's tool calls, and its subagents' starts. */
  calls: ToolCall[];
  agents: Agent[];
  failures: number;
  /** The warnings and errors of its session, the last of each notice type. */
  warnings: Notice[];
  /** The text after its last call: the reply, being written while the turn runs. */
  reply: string | undefined;
}

function isWarning(item: Item): boolean {
  return item.itemType === "notice" && item.notice.severity !== "info";
}

/** The session's items that are work: no prompt, no structured answer. */
function worked(items: readonly Item[]): Item[] {
  const kept: Item[] = [];
  for (const item of items) {
    if (item.itemType === "text" && item.role === "user") continue;
    if (item.itemType !== "work") {
      kept.push(item);
      continue;
    }
    const calls = item.calls.filter((call) => call.name !== ANSWER_TOOL);
    if (calls.length > 0) kept.push({ ...item, calls });
  }
  return kept;
}

export function turnWork(session: Agent): TurnWork {
  const all = worked(session.items);
  const warnings = new Map(
    all.flatMap((item) =>
      item.itemType === "notice" && isWarning(item)
        ? [[item.notice.noticeType, item.notice] as const]
        : [],
    ),
  );
  const shown = all.filter((item) => !isWarning(item));
  const last = shown.findLast((item) => item.itemType !== "notice");
  const reply = last?.itemType === "text" ? last : undefined;
  const items = shown.filter((item) => item !== reply);
  const calls = items.flatMap((item) => (item.itemType === "work" ? item.calls : []));
  return {
    items,
    calls,
    agents: items.flatMap((item) => (item.itemType === "subagent" ? [item.agent] : [])),
    failures: calls.filter(failed).length,
    warnings: [...warnings.values()],
    reply: reply?.text,
  };
}
