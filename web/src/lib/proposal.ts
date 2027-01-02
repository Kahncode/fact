// A planning proposal as the planning view shows and edits it (docs/spec/planning-sessions.md, Proposal and commit):
// the session's current `output`, stored as the run's `proposal` output (`fact.core.proposal.Proposal`, JSON data the
// schema leaves untyped), the tasks to create named by `ref`, the edits to existing tasks and the tasks to close by key, and what becomes of
// the session's own tracker task (`subject`). The person's edits replace the whole output
// (`PUT /runs/{id}/session/output`), so every change here returns a new proposal.

import { asGateAnswer, type GateAnswer } from "@/lib/gate-answer";

export interface ProposedTask {
  ref: string;
  title: string;
  body?: string;
  acceptance_criteria?: string[];
  labels?: string[];
  priority?: string | null;
  parent?: string | null;
  depends_on?: string[];
  ready?: boolean;
  /** An idea not planned yet (`fact:idea`, no status); never with `ready`. */
  idea?: boolean;
  /** A human task, a step only a person can take (`type:human`, `fact:needs-human`); never ready nor an idea. */
  human?: boolean;
}

export interface TaskEdit {
  key: string;
  title?: string | null;
  body?: string | null;
  acceptance_criteria?: string[] | null;
  add_labels?: string[];
  remove_labels?: string[];
  priority?: string | null;
  parent?: string | null;
  depends_on?: string[];
  ready?: boolean | null;
}

/** An existing task to close, and why (`fact.core.plan_closes.TaskClose`): not planned (`drop`) or completed (`done`). */
export interface TaskClose {
  key: string;
  action: "drop" | "done";
  reason: string;
}

/**
 * What a commit does with the tracker task the session is on (`fact.core.plan_subjects.SubjectFate`;
 * docs/spec/planning-sessions.md, A plan): nothing, gives the answer, makes it wait for the tasks created, updates it,
 * or replaces it.
 */
export type SubjectFate = "stays" | "goes_on" | "waits" | "updated" | "replaced";

const SUBJECTS: readonly SubjectFate[] = ["stays", "goes_on", "waits", "updated", "replaced"];

/** An answer to a held task, as its card gives it. */
export type AnswerAction = "reschedule" | "done" | "drop";

/** The answer the chat proposes for its task (`fact.core.plan_subjects.TaskAnswer`). */
export interface TaskAnswer {
  action: AnswerAction;
  instructions: string;
}

export interface Proposal {
  create: ProposedTask[];
  edit: TaskEdit[];
  close: TaskClose[];
  subject?: SubjectFate | null;
  /** The answer for the task: alone, the person sends it; with a plan, it goes with `goes_on` or `waits`. */
  answer?: TaskAnswer | null;
  /** The subject of the commit that lands the spec, the agent's, and its body: what was decided, one line each. */
  commit_title?: string | null;
  decisions?: string[];
  /** A gate's chat's: the answer to its gate, alone or with a plan that `goes_on`. */
  gate_answer?: GateAnswer | null;
  /** The title and description of the PR its `.fact/` change opens as, and the ending of a chat on results it proposes: kept as they are. */
  fact_pr?: unknown;
  ending?: unknown;
  /** The agent offers to end the chat, which has nothing to write or send. */
  end_chat?: boolean;
}

/** What a commit (or an Apply) wrote (`ApplyResult`, the run's `tasks` output): each created task's key by ref, the keys edited and closed. */
export interface Applied {
  created: Record<string, string>;
  edited: string[];
  closed: string[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The session's output as a proposal; none when it holds none (or is not one). */
export function asProposal(output: unknown): Proposal | undefined {
  if (!isRecord(output)) return undefined;
  const create = Array.isArray(output.create) ? (output.create as ProposedTask[]) : [];
  const edit = Array.isArray(output.edit) ? (output.edit as TaskEdit[]) : [];
  const close = Array.isArray(output.close) ? (output.close as TaskClose[]) : [];
  const subject = SUBJECTS.find((fate) => fate === output.subject);
  const title = typeof output.commit_title === "string" ? output.commit_title : undefined;
  const answer = asAnswer(output.answer);
  const decisions = Array.isArray(output.decisions) ? (output.decisions as string[]) : [];
  const gateAnswer = asGateAnswer(output.gate_answer);
  // an edit sends the whole proposal back: what becomes of the session's task, its answer and the commit's text go with it
  return {
    create,
    edit,
    close,
    ...(subject && { subject }),
    ...(answer && { answer }),
    ...(title && { commit_title: title }),
    ...(decisions.length > 0 && { decisions }),
    ...(gateAnswer && { gate_answer: gateAnswer }),
    ...(isRecord(output.fact_pr) && { fact_pr: output.fact_pr }),
    ...(isRecord(output.ending) && { ending: output.ending }),
    ...(output.end_chat === true && { end_chat: true }),
  };
}

/** The title of the PR a chat's `.fact/` change opens as: its proposal's `fact_pr`, or a results chat's whole output. */
export function prTitleOf(output: unknown): string | undefined {
  if (!isRecord(output)) return undefined;
  const { title } = isRecord(output.fact_pr) ? output.fact_pr : output;
  return typeof title === "string" ? title : undefined;
}

function asAnswer(value: unknown): TaskAnswer | undefined {
  if (!isRecord(value)) return undefined;
  const { action, instructions } = value;
  if (action !== "reschedule" && action !== "done" && action !== "drop") return undefined;
  return { action, instructions: typeof instructions === "string" ? instructions : "" };
}

/** How many tasks the proposal writes: created, edited and closed. */
export function taskCount(proposal: Proposal | undefined): number {
  return proposal ? proposal.create.length + proposal.edit.length + proposal.close.length : 0;
}

/** Whether there is a plan to commit: a task to write, or a spec change. */
export function hasPlan(proposal: Proposal | undefined, specFiles: number): boolean {
  return specFiles > 0 || taskCount(proposal) > 0;
}

/** Whether the plan only updates the chat's own task. */
function onlyUpdates(proposal: Proposal | undefined, taskKey: string, specFiles: number): boolean {
  if (!proposal || specFiles > 0 || proposal.edit.length === 0) return false;
  if (proposal.create.length > 0 || proposal.close.length > 0) return false;
  return proposal.subject === "updated" && proposal.edit.every((edit) => edit.key === taskKey);
}

/** What the commit button says it writes (docs/spec/ui-chats.md, What the commit button says); `taskKey`: the chat's. */
export function commitLabel(
  proposal: Proposal | undefined,
  taskKey: string,
  specFiles: number,
): string {
  if (onlyUpdates(proposal, taskKey, specFiles)) return "Update task";
  const tasks = taskCount(proposal);
  if (tasks > 0) return `Commit ${String(tasks)} ${tasks === 1 ? "task" : "tasks"}`;
  return specFiles > 0 ? "Commit spec" : "Commit plan";
}

export function asApplied(value: unknown): Applied | undefined {
  if (!isRecord(value) || !isRecord(value.created)) return undefined;
  const edited = Array.isArray(value.edited) ? (value.edited as string[]) : [];
  const closed = Array.isArray(value.closed) ? (value.closed as string[]) : [];
  return { created: value.created as Record<string, string>, edited, closed };
}

/** One card of the tree: a task to create (with its depth under its parent), an edit or a task to close. */
export type ProposalRow =
  | { proposalRowType: "create"; task: ProposedTask; depth: number }
  | { proposalRowType: "edit"; edit: TaskEdit; depth: number }
  | { proposalRowType: "close"; close: TaskClose };

/** The tasks to create as an indented tree, each under its parent of the proposal, then the edits, then the closes. */
export function proposalRows(proposal: Proposal): ProposalRow[] {
  const refs = new Set(proposal.create.map((task) => task.ref));
  const children = new Map<string, ProposedTask[]>();
  const roots: ProposedTask[] = [];
  for (const task of proposal.create) {
    const parent = task.parent && refs.has(task.parent) ? task.parent : undefined;
    if (parent) children.set(parent, [...(children.get(parent) ?? []), task]);
    else roots.push(task);
  }
  const rows: ProposalRow[] = [];
  const seen = new Set<string>();
  const walk = (task: ProposedTask, depth: number) => {
    if (seen.has(task.ref)) return; // a cycle the API would refuse: never loop on it
    seen.add(task.ref);
    rows.push({ proposalRowType: "create", task, depth });
    for (const child of children.get(task.ref) ?? []) walk(child, depth + 1);
  };
  for (const root of roots) walk(root, 0);
  for (const task of proposal.create) walk(task, 0); // what a cycle left out
  return [
    ...rows,
    ...proposal.edit.map((edit) => ({ proposalRowType: "edit" as const, edit, depth: 0 })),
    ...proposal.close.map((close) => ({ proposalRowType: "close" as const, close })),
  ];
}

/** The proposal with the task `ref` changed by `change`. */
export function updateTask(
  proposal: Proposal,
  ref: string,
  change: Partial<ProposedTask>,
): Proposal {
  return {
    ...proposal,
    create: proposal.create.map((task) => (task.ref === ref ? { ...task, ...change } : task)),
  };
}

export function updateEdit(proposal: Proposal, key: string, change: Partial<TaskEdit>): Proposal {
  return {
    ...proposal,
    edit: proposal.edit.map((edit) => (edit.key === key ? { ...edit, ...change } : edit)),
  };
}

/**
 * The proposal without the task `ref`: no task names it any more (its sub-issues move up to its own parent, its
 * dependents drop it), so what is left still validates.
 */
export function removeTask(proposal: Proposal, ref: string): Proposal {
  const removed = proposal.create.find((task) => task.ref === ref);
  const reparent = (parent: string | null | undefined) =>
    parent === ref ? (removed?.parent ?? null) : (parent ?? null);
  const drop = (names: string[] | undefined) => (names ?? []).filter((name) => name !== ref);
  return {
    ...proposal,
    create: proposal.create
      .filter((task) => task.ref !== ref)
      .map((task) => ({
        ...task,
        parent: reparent(task.parent),
        depends_on: drop(task.depends_on),
      })),
    edit: proposal.edit.map((edit) => ({
      ...edit,
      parent: reparent(edit.parent),
      depends_on: drop(edit.depends_on),
    })),
  };
}

export function removeEdit(proposal: Proposal, key: string): Proposal {
  return { ...proposal, edit: proposal.edit.filter((edit) => edit.key !== key) };
}

export function removeClose(proposal: Proposal, key: string): Proposal {
  return { ...proposal, close: proposal.close.filter((close) => close.key !== key) };
}

export interface DiffLine {
  change: "same" | "added" | "removed";
  text: string;
}

/** A line diff of `before` to `after` (longest common subsequence: task bodies are short). */
export function lineDiff(before: string, after: string): DiffLine[] {
  const a = before.split("\n");
  const b = after.split("\n");
  const width = b.length + 1;
  const lengths = new Array<number>((a.length + 1) * width).fill(0); // [i * width + j]: the LCS of a[i:], b[j:]
  const at = (i: number, j: number) => lengths[i * width + j] ?? 0;
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lengths[i * width + j] =
        a[i] === b[j] ? at(i + 1, j + 1) + 1 : Math.max(at(i + 1, j), at(i, j + 1));
    }
  }
  const lines: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      lines.push({ change: "same", text: a[i] ?? "" });
      i++;
      j++;
    } else if (at(i + 1, j) >= at(i, j + 1)) {
      lines.push({ change: "removed", text: a[i++] ?? "" });
    } else {
      lines.push({ change: "added", text: b[j++] ?? "" });
    }
  }
  while (i < a.length) lines.push({ change: "removed", text: a[i++] ?? "" });
  while (j < b.length) lines.push({ change: "added", text: b[j++] ?? "" });
  return lines;
}
