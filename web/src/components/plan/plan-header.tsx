import { Link } from "@tanstack/react-router";
import { use, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { StatusChip, Tag } from "@/components/ui/chip";
import { Heading } from "@/components/ui/heading";
import { useChatHead } from "@/lib/chat-head";
import { ShowProjectContext } from "@/lib/chats";
import { formatUsd } from "@/lib/format";
import { useNarrow } from "@/lib/narrow";
import { isAnswered, isDiscarded } from "@/lib/planning-draft";
import { isGettingReady } from "@/lib/session-phase";
import { useSessionCopy, type SessionCopy } from "@/lib/session-variant";
import type { Status } from "@/lib/status";

// The session page's header (docs/spec/ui-chats.md, Planning view; AI edit): where it is (a task's
// planning, a project's AI edit), the title, the session's state, its cost and turns, and no action: every action is
// docked beside Send. On a narrow window the shell's header says the title, state and cost (`useChatHead`), and the rest
// is one line that scrolls with the conversation.

type Run = Schemas["RunDetail"];
type Session = Schemas["SessionStatus"];

export interface SessionState {
  status: Status;
  words: string;
  pulse?: boolean;
}

/** What the session is doing, as its chip says it. */
function sessionState(
  run: Run | undefined,
  session: Session | undefined,
  copy: SessionCopy,
  starting: boolean,
): SessionState {
  if (starting && run?.status !== "finished" && isGettingReady(session?.phase))
    return { status: "running", words: "Getting ready", pulse: true };
  if (!run) return { status: "queued", words: "Not started" };
  if (run.status === "finished") {
    if (run.outcome === "succeeded") return { status: "passed", words: copy.done };
    if (isDiscarded(run)) return { status: "queued", words: "Discarded" };
    if (isAnswered(run)) return { status: "passed", words: "Answered" };
    if (run.outcome === "stopped") return { status: "queued", words: "Draft saved" };
    return { status: "failed", words: `Ended (${run.outcome ?? "finished"})` };
  }
  if (!session) return { status: "running", words: "Starting", pulse: true };
  if (session.conflict) return { status: "waiting", words: "Conflict with the default branch" };
  if (session.state === "thinking") return { status: "running", words: "Thinking", pulse: true };
  if (session.state === "committing")
    return { status: "running", words: copy.committing, pulse: true };
  if (session.state === "applying") return { status: "running", words: "Applying", pulse: true };
  if (session.state === "stopping")
    return { status: "running", words: "Saving the draft", pulse: true };
  return { status: "waiting", words: "Waiting for you" };
}

/** A task's planning: Tasks / its key (New task before its first message). */
export function TaskCrumbs({ project, taskKey }: { project: string; taskKey: string | undefined }) {
  return (
    <>
      <Link
        to="/projects/$project/tasks"
        params={{ project }}
        className="text-sage-ink hover:underline"
      >
        Tasks
      </Link>
      {" / "}
      {taskKey ? (
        <Link
          to="/projects/$project/tasks/$key"
          params={{ project, key: taskKey }}
          className="font-mono text-sage-ink hover:underline"
        >
          {taskKey}
        </Link>
      ) : (
        <span>New task</span>
      )}
    </>
  );
}

export function PlanHeader({
  project,
  title,
  crumbs,
  run,
  session,
  starting = false,
  ended,
}: {
  project: string;
  title: string;
  /** Where the page is: `TaskCrumbs` on planning's. */
  crumbs: ReactNode;
  run: Run | undefined;
  session: Session | undefined;
  /** The chat is being started: its agent has not replied yet. */
  starting?: boolean;
  /** How the session ended, when the run alone does not say: an AI edit's PR in review, merged or closed. */
  ended?: SessionState | undefined;
}) {
  const copy = useSessionCopy();
  const showProject = use(ShowProjectContext);
  const state = ended ?? sessionState(run, session, copy, starting);
  const narrow = useNarrow();
  const turns = session && `${String(session.turns)} turn${session.turns === 1 ? "" : "s"}`;
  const cost = run && `${formatUsd(run.cost_usd)}${run.cost_unknown_steps > 0 ? " +?" : ""}`;
  useChatHead({ title, state: state.words, cost });
  const itsRun = run && (
    <>
      {" · "}
      <Link
        to="/projects/$project/runs/$runId"
        params={{ project, runId: run.id }}
        className="text-sage-ink hover:underline"
      >
        its run
      </Link>
    </>
  );
  if (narrow)
    return (
      <nav aria-label="Breadcrumb" className="text-xs wrap-anywhere text-muted-foreground">
        {crumbs}
        {turns && <span className="font-mono tabular-nums"> · {turns}</span>}
        {itsRun}
      </nav>
    );
  return (
    <header className="flex flex-wrap items-start gap-4">
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <nav aria-label="Breadcrumb" className="text-xs text-muted-foreground">
          {showProject && (
            <>
              <Tag muted>{project}</Tag>{" "}
            </>
          )}
          {crumbs}
        </nav>
        <Heading level="page">{title}</Heading>
        <p aria-label="Session" className="text-xs text-muted-foreground">
          <span className="font-mono tabular-nums">
            {[turns, cost].filter(Boolean).join(" · ")}
          </span>
          {itsRun}
        </p>
      </div>
      <span role="status">
        <StatusChip status={state.status} pulse={state.pulse === true}>
          {state.words}
        </StatusChip>
      </span>
    </header>
  );
}
