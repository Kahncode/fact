import { expect, test } from "vitest";

import { chatState, type ChatReads } from "@/lib/chat-state";

const PAUSE = { cause: "no_runner" as const };
const PR = {
  repo: "acme/app",
  number: 7,
  url: "https://github.com/acme/app/pull/7",
  state: "open" as const,
  merge_review: null,
};
const RESULTS = "fact:acme/results-experiment.always.1";

type Run = NonNullable<ChatReads["run"]>;
type Session = Exclude<ChatReads["session"], undefined>;

function run(over: Partial<Run> = {}): Run {
  return { id: "r2", task_key: "gh:acme/app#4", status: "running", outcome: null, ...over };
}
function doing(state: "thinking" | "applying" | "committing" | "waiting" | "stopping", can = true) {
  return { state, can_commit: can };
}
const says = (author_type: "agent" | "person" | "fact", run_id = "r2") => [{ run_id, author_type }];

test.each<[string, Partial<Run>, Session | undefined, ChatReads["messages"], string | undefined]>([
  ["ended", { status: "finished", outcome: "stopped" }, undefined, undefined, "draft"],
  ["planned", { status: "finished", outcome: "succeeded" }, undefined, undefined, "draft"],
  [
    "opened its .fact/ PR beside a plan",
    { status: "finished", outcome: "succeeded", prs: [PR] },
    undefined,
    undefined,
    "in_review",
  ],
  ["spoke in an earlier run alone", {}, doing("waiting"), says("agent", "r1"), "answering"],
  ["asked", {}, doing("waiting"), says("person"), "answering"],
  ["thinks by itself", {}, doing("thinking"), says("agent"), "answering"],
  ["applies", {}, doing("applying"), says("agent"), "answering"],
  ["commits", {}, doing("committing"), says("agent"), "committing_plan"],
  [
    "commits a results chat's plan",
    { task_key: RESULTS },
    "none",
    says("agent"),
    "committing_plan",
  ],
  ["left its session", {}, "none", says("agent"), "committing_plan"],
  ["stops", {}, doing("stopping"), says("agent"), "saving_draft"],
  ["may commit", {}, doing("waiting"), says("fact"), "ready_to_commit"],
  [
    "may open its .fact/ PR and writes nothing else",
    {},
    { ...doing("waiting"), output: { fact_pr: { title: "chore: a check" }, create: [] } },
    says("agent"),
    "ready_for_pr",
  ],
  [
    "commits a plan with its .fact/ PR",
    {},
    { ...doing("committing"), output: { fact_pr: {}, create: [{}] } },
    says("agent"),
    "committing_plan",
  ],
  [
    "failed its commit",
    {},
    { ...doing("waiting"), commit_error: "refused" },
    says("agent"),
    "your_turn",
  ],
  ["waits", {}, doing("waiting", false), says("agent"), "your_turn"],
  ["cannot be asked", {}, "unknown", says("agent"), "your_turn"],
  ["is not read yet", {}, undefined, says("agent"), undefined],
  ["is paused in its turn", { paused: PAUSE }, doing("thinking"), says("agent"), "paused"],
  ["is paused in its commit", { paused: PAUSE }, doing("committing"), says("agent"), "paused"],
  [
    "waits, its machine gone",
    { paused: PAUSE },
    doing("waiting", false),
    says("agent"),
    "your_turn",
  ],
  [
    "is ready, its machine gone",
    { paused: PAUSE },
    doing("waiting"),
    says("agent"),
    "ready_to_commit",
  ],
])("a chat that %s", (_what, over, session, messages, state) => {
  expect(chatState({ run: run(over), session, messages, sent: false, asks: false })).toBe(state);
});

test("a message just sent is being answered, whatever was read before it", () => {
  const read = { session: doing("waiting"), messages: says("agent"), sent: true, asks: false };
  expect(chatState({ ...read, run: run() })).toBe("answering");
});

test("a chat whose agent asks to act is the person's turn, whatever else it does", () => {
  const read = { session: doing("thinking"), messages: says("person"), sent: true, asks: true };
  expect(chatState({ ...read, run: run() })).toBe("your_turn");
  expect(chatState({ ...read, run: run({ status: "finished", outcome: "stopped" }) })).toBe(
    "your_turn",
  );
});
