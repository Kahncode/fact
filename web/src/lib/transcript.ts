// An agent step's transcript (fact's transcript events, one per line of `events.jsonl`: the harness protocol's
// `message`, `text_delta`, `tool_call`, `tool_result`, `usage`, `session` and `progress`; docs/spec/09-runners-and-harnesses.md,
// Harnesses) as what the Step output view shows (docs/spec/11-ui-and-notifications.md, Pages, refined: Step output):
// the session's messages in full, the tool activity between two messages folded into one work row, and the usage it
// reported last. Every harness writes the same events, so every session shows the same way; the harness's own output
// is the raw transcript, a download for debugging. `session` and `progress` show nothing here (progress is the log's).
// A `text_delta` grows the agent's message being written until that `message` arrives and replaces it in
// place, under the same key; the stored file keeps no deltas, only a step followed live sends them.

export type TranscriptEvent = Record<string, unknown>;

export interface ToolCall {
  id: string;
  name: string;
  input: Record<string, unknown>;
  at: number | undefined;
  result?: { text: string; isError: boolean; at: number | undefined };
}

/** The session's usage so far, as its last `usage` event reported it. */
export interface SessionUsage {
  tokensIn: number;
  tokensOut: number;
  costUsd: number | undefined;
  turns: number | undefined;
  /** Cut short before the harness's final report. */
  partial: boolean;
}

/** A step's answer, as its Output tab shows it (`@/lib/step-answer`). */
export interface Answer {
  isError: boolean;
  /** The step's outcome, shown when the answer has no status of its own. */
  outcome: string;
  text: string;
  structured: Record<string, unknown> | undefined;
  costUsd: number | undefined;
  tokensIn: number;
  tokensOut: number;
  turns: number | undefined;
  durationMs: number | undefined;
}

export type Item =
  | { itemType: "text"; key: string; role: "agent" | "user"; text: string }
  | { itemType: "work"; key: string; calls: ToolCall[] }
  | { itemType: "subagent"; key: string; agent: Agent };

export interface Agent {
  /** The tool call that started it; "" for the step's own session. */
  id: string;
  name: string;
  task: string;
  call: ToolCall | undefined;
  items: Item[];
  /** The step's session only: the usage it reported last, and the folder it ran in when known. */
  usage?: SessionUsage | undefined;
  cwd?: string | undefined;
}

function record(value: unknown): Record<string, unknown> | undefined {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : undefined;
}

function str(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

function num(value: unknown): number | undefined {
  return typeof value === "number" ? value : undefined;
}

function time(event: TranscriptEvent): number | undefined {
  const at = str(event.at);
  const parsed = at ? Date.parse(at) : NaN;
  return Number.isNaN(parsed) ? undefined : parsed;
}

/** One line of the events file as an event, or undefined for a blank or broken line. */
export function parseEvent(line: string): TranscriptEvent | undefined {
  if (!line.trim()) return undefined;
  try {
    return record(JSON.parse(line));
  } catch {
    return undefined;
  }
}

function toUsage(usage: Record<string, unknown>): SessionUsage {
  return {
    tokensIn: num(usage.tokens_in) ?? 0,
    tokensOut: num(usage.tokens_out) ?? 0,
    costUsd: num(usage.cost_usd),
    turns: num(usage.turns),
    partial: usage.partial === true,
  };
}

class Builder {
  readonly main: Agent = { id: "", name: "Main", task: "", call: undefined, items: [] };
  private readonly calls = new Map<string, ToolCall>();
  private open: ToolCall[] | undefined; // the work row still taking calls
  private growing: (Item & { itemType: "text" }) | undefined; // the agent's message its deltas are writing
  private keys = 0;

  add(event: TranscriptEvent) {
    switch (event.event) {
      case "message":
        this.text(event.role === "user" ? "user" : "agent", str(event.text) ?? "");
        break;
      case "text_delta":
        this.delta(str(event.text) ?? "");
        break;
      case "tool_call":
        this.toolCall(event);
        break;
      case "tool_result":
        this.toolResult(event);
        break;
      case "usage": {
        const usage = record(event.usage);
        if (usage) this.main.usage = toUsage(usage);
        break;
      }
    }
  }

  private key() {
    return String(this.keys++);
  }

  private text(role: "agent" | "user", text: string) {
    const growing = this.growing;
    this.growing = undefined;
    if (growing && role === "agent") {
      // the whole message replaces its deltas, in place
      const index = this.main.items.indexOf(growing);
      if (text.trim()) this.main.items[index] = { itemType: "text", key: growing.key, role, text };
      else this.main.items.splice(index, 1);
      return;
    }
    if (!text.trim()) return;
    this.open = undefined;
    this.main.items.push({ itemType: "text", key: this.key(), role, text });
  }

  private delta(text: string) {
    if (this.growing) {
      const grown = { ...this.growing, text: this.growing.text + text };
      this.main.items[this.main.items.indexOf(this.growing)] = grown;
      this.growing = grown;
      return;
    }
    if (!text) return;
    this.open = undefined;
    this.growing = { itemType: "text", key: this.key(), role: "agent", text };
    this.main.items.push(this.growing);
  }

  private toolCall(event: TranscriptEvent) {
    this.growing = undefined; // a session cut short in its text keeps what it wrote
    const id = str(event.id);
    const call: ToolCall = {
      id: id === undefined || id === "" ? this.key() : id,
      name: str(event.name) ?? "tool",
      input: record(event.input) ?? {},
      at: time(event),
    };
    this.calls.set(call.id, call);
    if (this.open) this.open.push(call);
    else {
      this.open = [call];
      this.main.items.push({ itemType: "work", key: this.key(), calls: this.open });
    }
  }

  private toolResult(event: TranscriptEvent) {
    const call = this.calls.get(str(event.id) ?? "");
    if (call)
      call.result = {
        text: str(event.output) ?? "",
        isError: event.is_error === true,
        at: time(event),
      };
  }
}

/** The step's session from its transcript's events in order (the first `count`). */
export function buildTranscript(events: readonly TranscriptEvent[], count = events.length): Agent {
  const builder = new Builder();
  for (let i = 0; i < count; i++) {
    const event = events[i];
    if (event) builder.add(event);
  }
  return builder.main;
}
