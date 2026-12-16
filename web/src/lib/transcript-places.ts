import type { Agent, Item, ToolCall } from "@/lib/transcript";
import { callLabel } from "@/lib/work-summary";

// Places in a transcript to jump to (docs/spec/11-ui-and-notifications.md, Step output): its errors, for the `N errors
// ‹ ›` stepper, and the rows matching a search. Both come from fact's transcript events alone, so they read the same
// for every harness. A place names the subagents to open, the row in that agent's pane, and the folded line and the
// tool call to open there; the places run in reading order, a subagent's at its line in its parent.

export interface Place {
  /** The subagents to open, outermost first, to show the agent holding it. */
  path: string[];
  /** Its row in that agent's pane: an item, or `items.length` for the row after them (what a subagent returned, the
   * step's end). */
  index: number;
  /** The folded line to open, by item key. */
  work?: string | undefined;
  /** The tool call to open in it. */
  call?: string | undefined;
}

/** A tool call whose result is an error, or whose background work failed. */
export function failed(call: ToolCall): boolean {
  return call.result?.isError === true || call.background?.status === "failed";
}

function* walk(
  agent: Agent,
  path: string[],
  visit: (item: Item, place: Place) => Iterable<Place>,
  after: (agent: Agent, place: Place) => Iterable<Place>,
): Generator<Place> {
  for (const [index, item] of agent.items.entries()) {
    yield* visit(item, { path, index });
    if (item.itemType === "subagent")
      yield* walk(item.agent, [...path, item.agent.id], visit, after);
  }
  yield* after(agent, { path, index: agent.items.length });
}

/**
 * Every error in the step's session and its subagents: a failed tool call (a subagent's failed return at what it
 * returned, in its pane), an `error` notice, and, when `failedEnd`, the step's own failure after the main transcript.
 */
export function transcriptErrors(root: Agent, failedEnd = false): Place[] {
  const places = walk(
    root,
    [],
    function* (item, place) {
      if (item.itemType === "notice" && item.notice.severity === "error") yield place;
      if (item.itemType === "work")
        for (const call of item.calls)
          if (failed(call)) yield { ...place, work: item.key, call: call.id };
    },
    function* (agent, place) {
      if (agent === root ? failedEnd : agent.call?.result?.isError) yield place;
    },
  );
  return [...places];
}

function holds(text: string | undefined, needle: string): boolean {
  return text?.toLowerCase().includes(needle) === true;
}

function callMatches(call: ToolCall, needle: string): boolean {
  return (
    holds(callLabel(call), needle) ||
    holds(JSON.stringify(call.input, null, 2), needle) ||
    holds(call.result?.text, needle)
  );
}

/**
 * The places holding `needle` (lower case): an agent's or the user's message, a tool call (its label, input or
 * result), a notice, what a subagent returned, in every subagent too.
 */
export function searchTranscript(root: Agent, needle: string): Place[] {
  if (!needle) return [];
  const places = walk(
    root,
    [],
    function* (item, place) {
      switch (item.itemType) {
        case "text":
          if (holds(item.text, needle)) yield place;
          break;
        case "notice":
          if (holds(item.notice.text, needle) || holds(item.notice.nativeType, needle)) yield place;
          break;
        case "work":
          for (const call of item.calls)
            if (callMatches(call, needle)) yield { ...place, work: item.key, call: call.id };
          break;
        case "subagent":
          break;
      }
    },
    function* (agent, place) {
      // a background agent's call returned at its start: no row shows that
      if (agent.call?.result && !agent.call.background && holds(agent.call.result.text, needle))
        yield place;
    },
  );
  return [...places];
}
