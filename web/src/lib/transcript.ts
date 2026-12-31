// An agent step's transcript (fact's transcript events, one per line of `events.jsonl`: the harness protocol's
// `message`, `text_delta`, `tool_call`, `tool_result`, `usage`, `session`, `progress` and `notice`;
// docs/spec/harnesses.md, Harnesses) as what the Step output view shows (docs/spec/ui-runs.md, Step output: Step
// output): the session's messages in full, the tool activity between two messages folded into one work row, and the
// usage it reported last. Every harness writes the same events, so every session shows the same way; the harness's own
// output is the raw transcript, a download for debugging. `session` and `progress` show nothing here (progress is the
// log's). A `text_delta` grows the agent's message being written until that `message` arrives and replaces it in
// place, under the same key; the stored file keeps no deltas, only a step followed live sends them.
// A subagent's `message`, `tool_call` and `tool_result` name the tool call it runs under (`parent_id`): the first one
// turns that call into a `subagent` item in its agent's items, its own transcript nested to any depth. The `session`
// event's `cwd` is the workspace root, which Files edited shows paths relative to. A `notice` (something that happened
// to the session: a compaction, a rate limit, a retry, a background task, a native line not understood yet) is a row of
// its own in its agent's items, between the work rows.

import { linkTasks, noteTask, type BackgroundTask } from "@/lib/background-work";
import { toNotice, type Notice } from "@/lib/transcript-notices";

export type TranscriptEvent = Record<string, unknown>;

export interface ToolCall {
  id: string;
  name: string;
  input: Record<string, unknown>;
  at: number | undefined;
  result?: { text: string; isError: boolean; at: number | undefined };
  /** The task it started in the background: its result came at once, the task says how it goes. */
  background?: BackgroundTask;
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
  /** Why a step that recorded no answer failed, when it says. */
  error?: string | undefined;
  costUsd: number | undefined;
  tokensIn: number;
  tokensOut: number;
  turns: number | undefined;
  durationMs: number | undefined;
}

export type Item =
  | { itemType: "text"; key: string; role: "agent" | "user"; text: string }
  | { itemType: "notice"; key: string; notice: Notice }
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
  /** The step's session only: the work started in the background, in order. */
  tasks?: BackgroundTask[];
  /** The step's session only: it ended a part and says nothing until something wakes it. */
  idle?: boolean;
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
  private readonly agents = new Map<string, Agent>([["", this.main]]);
  private readonly calls = new Map<string, { call: ToolCall; agent: Agent }>();
  private readonly open = new Map<Agent, ToolCall[]>(); // each agent's work row still taking calls
  private growing: (Item & { itemType: "text" }) | undefined; // the main agent's message its deltas are writing
  private readonly tasks = new Map<string, BackgroundTask>();
  private keys = 0;

  /** The session as read so far; `ended`: its step ended, so nothing it left running is heard of again. */
  session(ended: boolean): Agent {
    const calls = new Map([...this.calls].map(([id, { call }]) => [id, call]));
    this.main.tasks = linkTasks(this.tasks.values(), calls, this.agents, ended);
    return this.main;
  }

  add(event: TranscriptEvent) {
    if (event.event === "progress") this.main.idle = true;
    else if (event.event !== "notice" && event.event !== "usage") this.main.idle = false;
    switch (event.event) {
      case "session":
        this.main.cwd ??= str(event.cwd);
        break;
      case "message": {
        const role = event.role === "user" ? "user" : "agent";
        const agent = this.agent(event);
        if (agent === this.main) this.text(role, str(event.text) ?? "");
        else this.push(agent, role, str(event.text) ?? "");
        break;
      }
      case "text_delta":
        this.delta(str(event.text) ?? "");
        break;
      case "tool_call":
        this.toolCall(event);
        break;
      case "tool_result":
        this.toolResult(event);
        break;
      case "notice": {
        const agent = this.agent(event);
        this.open.delete(agent); // the tool activity after it folds into a row of its own
        const notice = toNotice(event);
        if (notice.backgroundTask) noteTask(this.tasks, notice.backgroundTask, time(event));
        agent.items.push({ itemType: "notice", key: this.key(), notice });
        break;
      }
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

  /** The agent an event belongs to: the subagent its `parent_id` names, made on its first event. */
  private agent(event: TranscriptEvent): Agent {
    const id = str(event.parent_id) ?? "";
    let agent = this.agents.get(id);
    if (agent) return agent;
    const parent = this.calls.get(id);
    const input = parent?.call.input ?? {};
    agent = {
      id,
      name: str(input.subagent_type) ?? "Subagent",
      task: str(input.description) ?? str(input.prompt)?.split("\n")[0] ?? "",
      call: parent?.call,
      items: [],
    };
    this.agents.set(id, agent);
    const item: Item = { itemType: "subagent", key: this.key(), agent };
    if (parent) this.nest(parent.agent, parent.call, item);
    else {
      this.open.delete(this.main);
      this.main.items.push(item);
    }
    return agent;
  }

  /** Put `item` in place of `call` in its work row, the calls after it in a row of their own. */
  private nest(owner: Agent, call: ToolCall, item: Item) {
    const index = owner.items.findIndex(
      (row) => row.itemType === "work" && row.calls.includes(call),
    );
    const row = owner.items[index];
    if (row?.itemType !== "work") {
      owner.items.push(item);
      return;
    }
    const at = row.calls.indexOf(call);
    const after = row.calls.splice(at);
    after.shift();
    const replaced: Item[] = [item];
    if (after.length) replaced.push({ itemType: "work", key: this.key(), calls: after });
    owner.items.splice(row.calls.length ? index + 1 : index, row.calls.length ? 0 : 1, ...replaced);
    if (this.open.get(owner) === row.calls) {
      if (after.length) this.open.set(owner, after);
      else this.open.delete(owner);
    }
  }

  /** A whole message of a subagent (deltas are the main agent's alone). */
  private push(agent: Agent, role: "agent" | "user", text: string) {
    if (!text.trim()) return;
    this.open.delete(agent);
    agent.items.push({ itemType: "text", key: this.key(), role, text });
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
    this.push(this.main, role, text);
  }

  private delta(text: string) {
    if (this.growing) {
      const grown = { ...this.growing, text: this.growing.text + text };
      this.main.items[this.main.items.indexOf(this.growing)] = grown;
      this.growing = grown;
      return;
    }
    if (!text) return;
    this.open.delete(this.main);
    this.growing = { itemType: "text", key: this.key(), role: "agent", text };
    this.main.items.push(this.growing);
  }

  private toolCall(event: TranscriptEvent) {
    const agent = this.agent(event);
    if (agent === this.main) this.growing = undefined; // a session cut short in its text keeps what it wrote
    const id = str(event.id);
    const call: ToolCall = {
      id: id === undefined || id === "" ? this.key() : id,
      name: str(event.name) ?? "tool",
      input: record(event.input) ?? {},
      at: time(event),
    };
    this.calls.set(call.id, { call, agent });
    const row = this.open.get(agent);
    if (row) row.push(call);
    else {
      const calls = [call];
      this.open.set(agent, calls);
      agent.items.push({ itemType: "work", key: this.key(), calls });
    }
  }

  private toolResult(event: TranscriptEvent) {
    const call = this.calls.get(str(event.id) ?? "")?.call;
    if (call)
      call.result = {
        text: str(event.output) ?? "",
        isError: event.is_error === true,
        at: time(event),
      };
  }
}

/** The step's session from its transcript's events in order (the first `count`). */
export function buildTranscript(
  events: readonly TranscriptEvent[],
  count = events.length,
  ended = false,
): Agent {
  const builder = new Builder();
  for (let i = 0; i < count; i++) {
    const event = events[i];
    if (event) builder.add(event);
  }
  return builder.session(ended);
}
