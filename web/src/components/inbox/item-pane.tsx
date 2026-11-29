import { Link } from "@tanstack/react-router";

import { PullRequestLinks } from "@/components/links";
import { RelativeTime } from "@/components/relative-time";
import type { Decision } from "@/components/inbox/actions";
import { gateOf, reviewReasons, type Notification, type RunDetail } from "@/components/inbox/model";
import { NeedsYou } from "@/components/inbox/needs-you";
import { TaskContext } from "@/components/inbox/task-context";
import { Button } from "@/components/ui/button";

export interface PaneProps {
  item: Notification;
  run: RunDetail | undefined;
  project: string | undefined;
  note: string;
  onNote: (note: string) => void;
  onDecide: (decision: Decision) => void;
  answering: boolean;
  error: string | undefined;
  onClose: () => void;
}

/** A gate's call to action: a reply to its question (above), then Approve or Reject. */
function Gate({ note, onNote, onDecide, answering }: PaneProps) {
  return (
    <form
      aria-label="Needs you"
      className="flex flex-col gap-2 rounded-md border border-status-waiting/50 bg-status-waiting/10 p-3"
      onSubmit={(event) => {
        event.preventDefault();
        onDecide("approve");
      }}
    >
      <label className="flex flex-col gap-1 text-sm">
        Reply
        <textarea
          value={note}
          onChange={(event) => {
            onNote(event.target.value);
          }}
          rows={3}
          placeholder="For the run, such as why you reject"
          className="rounded-md border bg-card px-2 py-1.5 text-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        />
      </label>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={answering}>
          Approve <kbd className="text-xs opacity-70">a</kbd>
        </Button>
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={answering}
          onClick={() => {
            onDecide("reject");
          }}
        >
          Reject <kbd className="text-xs opacity-70">x</kbd>
        </Button>
      </div>
    </form>
  );
}

function PullRequests({ item, run }: PaneProps) {
  const reasons = reviewReasons(item.body);
  return (
    <div className="flex flex-col gap-2 text-sm">
      <PullRequestLinks prs={run?.prs} />
      {reasons.length > 0 && (
        <>
          <h3 className="font-sans font-medium">Why a review</h3>
          <ul aria-label="Why a review" className="list-disc pl-5">
            {reasons.map((why) => (
              <li key={why}>{why}</li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

/** The kinds whose call to action already opens the run. */
const CTA_OPENS_RUN = new Set(["prs_ready", "run_failed", "task_held", "usage_wait"]);
/** The kinds that only inform: read, they leave the inbox (`fact.core.enums.INFORMATIONAL_KINDS`). */
const INFORMS = new Set(["run_finished", "step_notice"]);

/**
 * The opened item: what it is about and its kind's action inline (docs/spec/11-ui-and-notifications.md, Inbox). There
 * is no Resolve: an item asking for something leaves the inbox once that is done; one that informs, once read.
 */
export function ItemPane(props: PaneProps) {
  const { item, run, project, onClose } = props;
  const taskKey = item.task_key ?? run?.task_key ?? undefined;
  return (
    <aside
      aria-label="Notification"
      className="flex min-w-0 flex-col gap-4 rounded-md border bg-card p-4 wrap-anywhere"
    >
      <div className="flex min-w-0 items-start justify-between gap-2">
        <h2 className="reading min-w-0 text-lg leading-snug">{item.title}</h2>
        <Button variant="ghost" size="sm" aria-label="Close" className="xl:hidden" onClick={onClose}>
          ✕
        </Button>
      </div>
      {/* What it needs from you first, then the task it is about: the context to decide or answer. */}
      <ItemBody {...props} />
      {project && taskKey && <TaskContext project={project} taskKey={taskKey} />}
    </aside>
  );
}

function ItemBody(props: PaneProps) {
  const { item, run, project, error } = props;
  const gate = gateOf(item);
  const open = item.resolved_at === null;
  return (
    <div className="flex reading min-w-0 flex-col gap-4">
      <p className="text-xs text-muted-foreground">
        {item.kind.replace("_", " ")} · <RelativeTime value={item.created_at} />
      </p>
      {item.body && item.kind !== "prs_ready" && (
        <p className="text-sm whitespace-pre-wrap">{item.body}</p>
      )}
      {item.kind === "prs_ready" && <PullRequests {...props} />}
      {open && gate && <Gate {...props} />}
      {open && !gate && <NeedsYou item={item} run={run} project={project} />}
      {!open && !INFORMS.has(item.kind) && (
        <p className="text-sm text-muted-foreground">Done: it left the inbox by itself.</p>
      )}
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error}
        </p>
      )}
      {!(open && CTA_OPENS_RUN.has(item.kind)) && item.run_id && project && (
        <Link
          to="/$project/runs/$runId"
          params={{ project, runId: item.run_id }}
          className="text-sm text-sage-ink hover:underline"
        >
          Open the run
        </Link>
      )}
    </div>
  );
}
