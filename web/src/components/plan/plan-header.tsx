import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { StatusChip } from "@/components/ui/chip";
import { Heading } from "@/components/ui/heading";
import { formatUsd } from "@/lib/format";
import { isDiscarded } from "@/lib/planning-draft";
import type { Status } from "@/lib/status";

// The planning view's header (docs/spec/11-ui-and-notifications.md, Planning view): the title and key, the session's
// state, its cost and turns, and no action: every action is docked beside Send.

type Run = Schemas["RunDetail"];
type Session = Schemas["SessionStatus"];

interface SessionState {
  status: Status;
  words: string;
  pulse?: boolean;
}

/** What the session is doing, as its chip says it. */
function sessionState(run: Run | undefined, session: Session | undefined): SessionState {
  if (!run) return { status: "queued", words: "Not started" };
  if (run.status === "finished") {
    if (run.outcome === "succeeded") return { status: "passed", words: "Committed" };
    if (isDiscarded(run)) return { status: "queued", words: "Discarded" };
    if (run.outcome === "stopped") return { status: "queued", words: "Draft saved" };
    return { status: "failed", words: `Ended (${run.outcome ?? "finished"})` };
  }
  if (!session) return { status: "running", words: "Starting", pulse: true };
  if (session.conflict) return { status: "waiting", words: "Conflict with the default branch" };
  if (session.state === "thinking")
    return { status: "running", words: "Planner is thinking", pulse: true };
  if (session.state === "committing")
    return { status: "running", words: "Committing the plan", pulse: true };
  if (session.state === "applying") return { status: "running", words: "Applying", pulse: true };
  if (session.state === "stopping")
    return { status: "running", words: "Saving the draft", pulse: true };
  return { status: "waiting", words: "Waiting for you" };
}

export function PlanHeader({
  project,
  title,
  taskKey,
  run,
  session,
}: {
  project: string;
  title: string;
  /** The session's task; none on a new session's page, before its first message. */
  taskKey: string | undefined;
  run: Run | undefined;
  session: Session | undefined;
}) {
  const state = sessionState(run, session);
  const facts = [
    "Planning session",
    session ? `${String(session.turns)} turn${session.turns === 1 ? "" : "s"}` : undefined,
    run ? `${formatUsd(run.cost_usd)}${run.cost_unknown_steps > 0 ? " +?" : ""}` : undefined,
  ].filter(Boolean);
  return (
    <header className="flex flex-wrap items-start gap-4">
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <nav aria-label="Breadcrumb" className="text-xs text-muted-foreground">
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
        </nav>
        <Heading level="page">{title}</Heading>
        <p aria-label="Session" className="text-xs text-muted-foreground">
          <span className="font-mono tabular-nums">{facts.join(" · ")}</span>
          {run && (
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
          )}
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
