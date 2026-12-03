import { Link, useNavigate } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { useFinish, usePlanTask } from "@/api/planning-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { formatUsd } from "@/lib/format";
import { Heading } from "@/components/ui/heading";

// The planning view's header (docs/spec/11-ui-and-notifications.md, Planning view): the task's key and title, the
// session's state, its cost and turns, Finish while it goes, and Continue (Plan again) once it ended.

type Run = Schemas["RunDetail"];
type Session = Schemas["SessionStatus"];
type Task = Schemas["TaskDetail"];

/** What the session is doing, in a few words. */
function sessionState(run: Run | undefined, session: Session | undefined): string {
  if (!run) return "not started";
  if (run.status === "finished") return `ended (${run.outcome ?? "finished"})`;
  if (!session) return "starting";
  if (session.conflict) return "conflict with the default branch";
  if (session.state === "waiting") return "waiting for you";
  return session.state;
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex gap-1.5">
      <dt className="text-muted-foreground">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

export function PlanHeader({
  project,
  task,
  run,
  session,
  onStarted,
}: {
  project: string;
  task: Task;
  run: Run | undefined;
  session: Session | undefined;
  onStarted: () => void;
}) {
  const finish = useFinish(run?.id ?? "");
  const plan = usePlanTask(project);
  const navigate = useNavigate();
  const going = run !== undefined && run.status !== "finished";
  const error = finish.error ?? plan.error;
  return (
    <header className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <Heading level="page">{task.title}</Heading>
          <span className="font-mono text-sm text-muted-foreground">{task.key}</span>
        </div>
        <div className="flex flex-wrap gap-2">
          {going ? (
            <Button
              writes
              variant="secondary"
              disabled={session?.state !== "waiting"}
              pending={finish.isPending}
              onClick={() => {
                finish.mutate();
              }}
            >
              <Icon name="passed" />
              Finish
            </Button>
          ) : (
            <Button
              writes
              pending={plan.isPending}
              onClick={() => {
                plan.mutate(task.key, {
                  onSuccess: (started) => {
                    if (started.key === task.key) onStarted();
                    // Continue on a committed session: a new session task holds the new session
                    else
                      void navigate({
                        to: "/projects/$project/tasks/$key/plan",
                        params: { project, key: started.key },
                      });
                  },
                });
              }}
            >
              <Icon name="ai" />
              {run ? "Continue" : "Plan"}
            </Button>
          )}
        </div>
      </div>
      <dl aria-label="Session" className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
        <Fact label="Session">
          <span role="status">{sessionState(run, session)}</span>
        </Fact>
        {run && (
          <Fact label="Cost">
            <span className="font-mono tabular-nums">
              {formatUsd(run.cost_usd)}
              {run.cost_unknown_steps > 0 && " +?"}
            </span>
          </Fact>
        )}
        {session && (
          <Fact label="Turns">
            <span className="font-mono tabular-nums">{session.turns}</span>
          </Fact>
        )}
        {run && (
          <Fact label="Run">
            <Link
              to="/projects/$project/runs/$runId"
              params={{ project, runId: run.id }}
              className="text-sage-ink hover:underline"
            >
              its page
            </Link>
          </Fact>
        )}
      </dl>
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error.message}
        </p>
      )}
    </header>
  );
}
