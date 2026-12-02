// An agent step's transcript (Claude Code's `stream-json`, one message per line of `transcript.jsonl`) as what the
// Step output view shows (docs/spec/11-ui-and-notifications.md, Pages, refined: Step output): per agent, its
// messages in full, the tool activity between two messages folded into one work row, each subagent one line, and
// the final answer (shown in its own tab). A subagent's messages carry the id of the tool call that started it
// (`parent_tool_use_id`), so agents nest to any depth.

export type Message = Record<string, unknown>;

export interface ToolCall {
  id: string;
  name: string;
  input: Record<string, unknown>;
  at: number | undefined;
  result?: { text: string; isError: boolean; at: number | undefined };
}

export interface Answer {
  isError: boolean;
  subtype: string;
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
  /** The step's session only: its final answer, and the folder it ran in (the workspace). */
  answer?: Answer | undefined;
  cwd?: string | undefined;
}

export const SUBAGENT_TOOLS = new Set(["Agent", "Task"]);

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

function time(message: Message): number | undefined {
  const at = str(message.timestamp);
  const parsed = at ? Date.parse(at) : NaN;
  return Number.isNaN(parsed) ? undefined : parsed;
}

/** One transcript line as a message, or undefined for a blank or broken line. */
export function parseMessage(line: string): Message | undefined {
  if (!line.trim()) return undefined;
  try {
    return record(JSON.parse(line));
  } catch {
    return undefined;
  }
}

function resultText(content: unknown): string {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content
    .map((block) => {
      const part = record(block);
      return part?.type === "text" ? (str(part.text) ?? "") : "";
    })
    .filter(Boolean)
    .join("\n");
}

function tokens(result: Message): [number, number] {
  const models = record(result.modelUsage);
  const perModel = models ? Object.values(models).map(record) : [];
  const counts = perModel.length
    ? perModel.map((m) => [
        (num(m?.inputTokens) ?? 0) +
          (num(m?.cacheReadInputTokens) ?? 0) +
          (num(m?.cacheCreationInputTokens) ?? 0),
        num(m?.outputTokens) ?? 0,
      ])
    : [
        [
          (num(record(result.usage)?.input_tokens) ?? 0) +
            (num(record(result.usage)?.cache_read_input_tokens) ?? 0) +
            (num(record(result.usage)?.cache_creation_input_tokens) ?? 0),
          num(record(result.usage)?.output_tokens) ?? 0,
        ],
      ];
  return counts.reduce<[number, number]>((sum, [i = 0, o = 0]) => [sum[0] + i, sum[1] + o], [0, 0]);
}

function toAnswer(result: Message): Answer {
  const [tokensIn, tokensOut] = tokens(result);
  const errors = Array.isArray(result.errors) ? result.errors.map(String).join("\n") : "";
  return {
    isError: result.is_error === true,
    subtype: str(result.subtype) ?? "unknown",
    text: str(result.result) ?? errors,
    structured: record(result.structured_output),
    costUsd: num(result.total_cost_usd),
    tokensIn,
    tokensOut,
    turns: num(result.num_turns),
    durationMs: num(result.duration_ms),
  };
}

class Builder {
  readonly main: Agent = { id: "", name: "Main", task: "", call: undefined, items: [] };
  private readonly agents = new Map<string, Agent>([["", this.main]]);
  private readonly calls = new Map<string, ToolCall>();
  private readonly open = new Map<Agent, ToolCall[]>(); // each agent's work row still taking calls
  private answer: Message | undefined;
  private keys = 0;

  add(message: Message) {
    const agent = this.agent(str(message.parent_tool_use_id) ?? "");
    if (message.type === "system" && message.subtype === "init" && agent === this.main)
      this.main.cwd ??= str(message.cwd);
    else if (message.type === "assistant") this.assistant(agent, message);
    else if (message.type === "user") this.user(agent, message);
    else if (message.type === "result" && agent === this.main) {
      // a session woken again ends each part with a result: keep the last one with an answer, else the last
      if (record(message.structured_output) || !record(this.answer?.structured_output))
        this.answer = message;
    }
  }

  build(): Agent {
    if (this.answer) this.main.answer = toAnswer(this.answer);
    return this.main;
  }

  private key() {
    return String(this.keys++);
  }

  private agent(id: string): Agent {
    let agent = this.agents.get(id);
    if (!agent) {
      agent = { id, name: "Subagent", task: "", call: this.calls.get(id), items: [] };
      this.agents.set(id, agent);
    }
    return agent;
  }

  private text(agent: Agent, role: "agent" | "user", text: string) {
    if (!text.trim()) return;
    this.open.delete(agent);
    agent.items.push({ itemType: "text", key: this.key(), role, text });
  }

  private assistant(agent: Agent, message: Message) {
    const content = record(message.message)?.content;
    for (const block of Array.isArray(content) ? content : []) {
      const part = record(block);
      if (part?.type === "text") this.text(agent, "agent", str(part.text) ?? "");
      else if (part?.type === "tool_use") this.toolUse(agent, part, time(message));
    }
  }

  private toolUse(agent: Agent, part: Record<string, unknown>, at: number | undefined) {
    const call: ToolCall = {
      id: str(part.id) ?? this.key(),
      name: str(part.name) ?? "tool",
      input: record(part.input) ?? {},
      at,
    };
    this.calls.set(call.id, call);
    if (SUBAGENT_TOOLS.has(call.name)) {
      const sub = this.agent(call.id);
      sub.call = call;
      sub.name = str(call.input.subagent_type) ?? "Subagent";
      sub.task = str(call.input.description) ?? str(call.input.prompt)?.split("\n")[0] ?? "";
      this.open.delete(agent);
      agent.items.push({ itemType: "subagent", key: this.key(), agent: sub });
      return;
    }
    const row = this.open.get(agent);
    if (row) row.push(call);
    else {
      const calls = [call];
      this.open.set(agent, calls);
      agent.items.push({ itemType: "work", key: this.key(), calls });
    }
  }

  private user(agent: Agent, message: Message) {
    const content = record(message.message)?.content;
    if (typeof content === "string") {
      this.text(agent, "user", content);
      return;
    }
    for (const block of Array.isArray(content) ? content : []) {
      const part = record(block);
      if (part?.type === "text") this.text(agent, "user", str(part.text) ?? "");
      else if (part?.type === "tool_result") {
        const call = this.calls.get(str(part.tool_use_id) ?? "");
        if (call) {
          const text = resultText(part.content);
          call.result = { text, isError: part.is_error === true, at: time(message) };
        }
      }
    }
  }
}

/** The step's session with its subagents, from its transcript's messages in order. */
export function buildTranscript(messages: readonly Message[], count = messages.length): Agent {
  const builder = new Builder();
  for (let i = 0; i < count; i++) {
    const message = messages[i];
    if (message) builder.add(message);
  }
  return builder.build();
}
