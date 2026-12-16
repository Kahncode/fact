import { Link, useNavigate } from "@tanstack/react-router";
import { useMemo, useState } from "react";

import { Icon } from "@/components/icons";
import { NoticeRow } from "@/components/output/notice-row";
import { CallRow } from "@/components/output/transcript-calls";
import { SubagentLine } from "@/components/output/transcript-items";
import { useOutputStream, type StepAttempt } from "@/lib/output-stream";
import { buildTranscript, parseEvent, type Agent, type Item } from "@/lib/transcript";
import { transcriptErrors } from "@/lib/transcript-places";
import { turnWork, type TurnWork } from "@/lib/turn-transcript";
import { callLabel, workSummary } from "@/lib/work-summary";
import { cn } from "@/lib/utils";

// What a chat's agent did in one turn (docs/spec/11-ui-and-notifications.md, Planning view), from its step's transcript
// and with the step transcript's own rows: one folded line above the reply ("Worked 41s · ran 3 commands · ● 1
// failed"), opening to the calls, each opening to its input and result. A failed call only counts on the line, which
// stays folded; a warning of the session shows under it, never folded. Search, errors one by one, usage and a
// subagent's own transcript are on the step's panel, one link away.

/** A turn's step: the attempt, and its id, which opens its panel on the run's page. */
export interface TurnStep extends StepAttempt {
  id: string;
}

/** The turn's transcript as it stands, followed while its step runs. */
export function useTurn(step: TurnStep): { work: TurnWork; cwd: string | undefined } {
  const output = useOutputStream(step, "transcript", parseEvent);
  return useMemo(() => {
    const session = buildTranscript(output.items, output.count);
    return { work: turnWork(session), cwd: session.cwd };
  }, [output]);
}

export function StepLink({ project, step }: { project: string; step: TurnStep }) {
  return (
    <Link
      to="/projects/$project/runs/$runId"
      params={{ project, runId: step.run_id }}
      search={{ step: step.id }}
      className="inline-flex items-center gap-1 text-xs text-sage-ink hover:underline"
    >
      <Icon name="runs" />
      Open the step
    </Link>
  );
}

function summary({ calls, agents }: TurnWork): string {
  const started = `${String(agents.length)} ${agents.length === 1 ? "agent" : "agents"}`;
  if (agents.length === 0) return workSummary(calls);
  return calls.length === 0 ? `Ran ${started}` : `${workSummary(calls)} · ran ${started}`;
}

function WorkItem({
  item,
  cwd,
  openCalls,
  onCallOpen,
  onAgent,
}: {
  item: Item;
  cwd: string | undefined;
  openCalls: ReadonlySet<string>;
  onCallOpen: (id: string, open: boolean) => void;
  onAgent: (agent: Agent) => void;
}) {
  switch (item.itemType) {
    case "text":
      return <p className="px-2 py-1 text-sm whitespace-pre-wrap text-ink-muted">{item.text}</p>;
    case "notice":
      return <NoticeRow notice={item.notice} />;
    case "subagent":
      return (
        <SubagentLine
          agent={item.agent}
          open={false}
          errors={transcriptErrors(item.agent).length}
          onOpen={() => {
            onAgent(item.agent);
          }}
        />
      );
    case "work":
      return item.calls.map((call) => (
        <CallRow
          key={call.id}
          call={call}
          cwd={cwd}
          open={openCalls.has(call.id)}
          onOpenChange={(open) => {
            onCallOpen(call.id, open);
          }}
          highlight={undefined}
          mark={undefined}
        />
      ));
  }
}

/** The turn's folded line and, under it, its session's warnings; nothing for a turn that only answered. */
export function TurnWorkView({
  project,
  step,
  work,
  cwd,
  live = false,
}: {
  project: string;
  step: TurnStep;
  work: TurnWork;
  cwd: string | undefined;
  /** The turn runs: the call it waits on is named under the line. */
  live?: boolean;
}) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [openCalls, setOpenCalls] = useState<ReadonlySet<string>>(new Set());
  const onCallOpen = (id: string, opened: boolean) => {
    setOpenCalls((current) => {
      const next = new Set(current);
      if (opened) next.add(id);
      else next.delete(id);
      return next;
    });
  };
  const toStep = () =>
    void navigate({
      to: "/projects/$project/runs/$runId",
      params: { project, runId: step.run_id },
      search: { step: step.id },
    });
  const running = live ? work.calls.findLast((call) => !call.result) : undefined;
  const did = work.calls.length > 0 || work.agents.length > 0;
  return (
    <>
      {did && (
        <div
          className={cn("rounded-md border border-transparent", open && "border-border bg-card")}
        >
          <button
            type="button"
            aria-expanded={open}
            onClick={() => {
              setOpen(!open);
            }}
            className="flex w-full items-center gap-2 rounded-md px-2 py-1 text-left font-mono text-xs text-muted-foreground transition-colors hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            <span aria-hidden="true">{open ? "▾" : "▸"}</span>
            <span>
              {summary(work)}
              {work.failures > 0 && (
                <>
                  {" · "}
                  <span className="font-semibold text-status-failed">
                    <span aria-hidden="true">● </span>
                    {work.failures} failed
                  </span>
                </>
              )}
            </span>
          </button>
          {open && (
            <div
              role="group"
              aria-label="What it did"
              className="mb-1 ml-6 flex flex-col border-l pr-2 pl-2"
            >
              {work.items.map((item) => (
                <WorkItem
                  key={item.key}
                  item={item}
                  cwd={cwd}
                  openCalls={openCalls}
                  onCallOpen={onCallOpen}
                  onAgent={toStep}
                />
              ))}
              <div className="px-2 py-1">
                <StepLink project={project} step={step} />
              </div>
            </div>
          )}
        </div>
      )}
      {running && !open && (
        <p className="truncate pl-7 font-mono text-xs text-muted-foreground">
          {callLabel(running, cwd)}
        </p>
      )}
      {work.warnings.map((notice) => (
        <NoticeRow key={notice.noticeType} notice={notice} className="py-0" />
      ))}
    </>
  );
}
