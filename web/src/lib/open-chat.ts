import type { Schemas } from "@/api/client";
import type { ResultsChat } from "@/api/results-chat-queries";
import type { ChatWord } from "@/lib/chat-state";
import type { FileChange } from "@/lib/plan-changes";
import { isAnswered, isDiscarded, isEnded } from "@/lib/planning-draft";
import { hasPlan, taskCount, type Applied, type Proposal } from "@/lib/proposal";
import { endedInRuns } from "@/lib/results-chat";

// The one model of an open chat (docs/spec/ui-chats.md, Chats, What goes where): what it is about and what it holds.
// Everything its page shows follows from it, never from the button that opened it: the panel and its tabs (`panelOf`),
// the commit's words and why it is off (`commitOf`, `lib/chat-commit`), and how it ended (`endedWord`).

type Run = Schemas["RunDetail"];

/** The PR of a chat's `.fact/` change. */
export interface ChatPr {
  repo: string;
  number: number;
  url: string;
  state: Schemas["ChangeSetState"];
}

/** The PR the run's commit opened, as its change set has it. */
export function prOf(run: Run | undefined): ChatPr | undefined {
  const [pr] = run?.prs ?? [];
  return pr?.state ? { ...pr, state: pr.state } : undefined;
}

/** What a chat is about. A new chat is about nothing in particular. */
export type ChatAbout =
  | { subject: "nothing" }
  | { subject: "task"; taskKey: string }
  | { subject: "gate"; gate: Schemas["GateChat"] }
  | { subject: "results"; results: ResultsChat };

/**
 * What the chat is to end in while it holds nothing yet: its commit then shows, off (Commit plan). One about
 * something that waits for an answer (a gate, a held task, results) has no commit before it holds something to commit.
 */
export type ChatEnds = "plan" | "answer";

/** What the chat holds, from its session or, once its run ended, from what the run recorded. */
export interface ChatHolds {
  proposal: Proposal | undefined;
  /** What its commit wrote already. */
  written: Applied | undefined;
  /** The files its work branch changes: the spec's and backlog's, and those of `.fact/`, which open as a PR. */
  spec: FileChange[];
  fact: FileChange[];
  /** Its work branch changes a file, also one only an earlier run of a resumed draft recorded (`changed_file`). */
  changed: boolean;
  /** It proposes an answer (to a gate, a held task) or an ending of a chat on results. */
  answer: boolean;
  /** The agent asked something nobody answered yet. */
  asks: boolean;
}

export interface OpenChat extends ChatHolds {
  about: ChatAbout;
  ends: ChatEnds;
}

/** The files of a session's changes: `.fact/` apart, which never lands with the spec. */
export function splitChanges(
  changes: readonly FileChange[],
  proposal: Proposal | undefined,
  written: Applied | undefined,
): Pick<ChatHolds, "spec" | "fact"> {
  const inFact = (change: FileChange) => change.path.startsWith(".fact/");
  // the plan was written and its PR not opened: what is left is the `.fact/` change, whatever the last checkpoint listed
  const landed =
    written !== undefined &&
    proposal?.fact_pr !== undefined &&
    !proposal.commit_title &&
    taskCount(proposal) === 0;
  return {
    spec: landed ? [] : changes.filter((change) => !inFact(change)),
    fact: changes.filter(inFact),
  };
}

/** Whether the chat has a plan to commit: a task to write, or a spec change. */
export function holdsPlan({ proposal, spec }: Pick<ChatHolds, "proposal" | "spec">): boolean {
  return hasPlan(proposal, spec.length);
}

/** Whether its answer is sent by itself: with a plan the commit gives it, and a `.fact/` change is committed first. */
export function answersAlone(chat: Omit<ChatHolds, "answer" | "asks">): boolean {
  return !holdsPlan(chat) && chat.fact.length === 0;
}

/** Whether it holds nothing to write or send, so that End chat may end it (`fact.api.chat_ends`). */
export function holdsNothing(chat: ChatHolds): boolean {
  const { proposal, answer, changed } = chat;
  return answersAlone(chat) && !changed && !answer && !proposal?.fact_pr && !proposal?.ending;
}

export type PanelTab = "spec" | "tasks" | "fact";

export interface ChatPanelShape {
  /** What the panel is called, and the narrow window's switch to it. */
  name: "Plan" | "Changes" | "Answer";
  /** How many things it holds, on that switch: the tasks a plan writes, the files of a `.fact/` change alone. */
  count: number | undefined;
  /** Its tabs, each with its count; none when it holds one thing. */
  tabs: { id: PanelTab; label: string; count: number }[];
  /** The tab it opens on. */
  opens: PanelTab;
}

function writtenCount(written: Applied | undefined): number {
  if (!written) return 0;
  return Object.keys(written.created).length + written.edited.length + written.closed.length;
}

/**
 * The chat's panel; none before it holds something to show, nor once its `ended` run's draft was discarded: that draft
 * stays on the run as history only.
 */
export function panelOf(chat: ChatHolds, ended: Run | undefined): ChatPanelShape | undefined {
  if (isDiscarded(ended)) return undefined;
  const { proposal, written, spec, fact } = chat;
  const tasks = taskCount(proposal) || writtenCount(written);
  if (holdsPlan(chat) || tasks > 0) {
    return {
      name: "Plan",
      count: tasks || undefined,
      tabs: [
        { id: "spec", label: "Spec", count: spec.length },
        { id: "tasks", label: "Tasks", count: tasks },
        ...(fact.length > 0 ? [{ id: "fact" as const, label: ".fact/", count: fact.length }] : []),
      ],
      opens: tasks > 0 ? "tasks" : "spec",
    };
  }
  if (fact.length > 0) return { name: "Changes", count: fact.length, tabs: [], opens: "fact" };
  return chat.answer ? { name: "Answer", count: undefined, tabs: [], opens: "tasks" } : undefined;
}

/** How the chat was settled, in its header; none while it goes on, waits as a draft or has its PR in review. */
export function endedWord(
  run: Run | undefined,
  { about, written, pr }: Pick<OpenChat, "about" | "written"> & { pr: ChatPr | undefined },
): ChatWord | undefined {
  if (run?.status !== "finished") return undefined;
  if (isDiscarded(run)) return { status: "queued", word: "Discarded" };
  if (isAnswered(run)) return { status: "passed", word: "Answered" };
  if (isEnded(run)) return { status: "passed", word: "Ended" };
  const { results } = about.subject === "results" ? about : {};
  if (results && endedInRuns(results)) return { status: "passed", word: "Answered" };
  if (pr?.state === "open") return undefined;
  // before the outcome: a run after the one that opened the PR may have ended as a draft
  if (pr && !written)
    return pr.state === "merged"
      ? { status: "passed", word: "Merged" }
      : { status: "queued", word: "Closed" };
  if (run.outcome !== "succeeded") return undefined;
  const answered = !written && about.subject === "gate";
  return { status: "passed", word: answered ? "Answered" : "Committed" };
}
