import { Link } from "@tanstack/react-router";

import { RelativeTime } from "@/components/relative-time";
import type { Decision } from "@/components/inbox/actions";
import {
  gateOf,
  pullRequestsOf,
  reviewReasons,
  type Notification,
  type RunDetail,
} from "@/components/inbox/model";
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
  onResolve: () => void;
  onUndo: () => void;
  onClose: () => void;
}

function Gate({ note, onNote, onDecide, answering }: PaneProps) {
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        onDecide("approve");
      }}
    >
      <label className="flex flex-col gap-1 text-sm">
        Note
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
  const prs = pullRequestsOf(run);
  const reasons = reviewReasons(item.body);
  return (
    <div className="flex flex-col gap-2 text-sm">
      <ul aria-label="Pull requests" className="flex flex-col gap-1">
        {prs.map((pr) => (
          <li key={pr.url}>
            <a
              href={pr.url}
              target="_blank"
              rel="noreferrer"
              className="text-sage-ink hover:underline"
            >
              {`${pr.repo}#${String(pr.number)}`}
            </a>
          </li>
        ))}
      </ul>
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

/** The opened item: what it is about and its action inline (docs/spec/11-ui-and-notifications.md, Inbox). */
export function ItemPane(props: PaneProps) {
  const { item, project, error, onResolve, onUndo, onClose } = props;
  const gate = gateOf(item);
  const open = item.resolved_at === null;
  return (
    <aside
      aria-label="Notification"
      className="flex flex-col gap-4 rounded-md border bg-card p-4 lg:sticky lg:top-4"
    >
      <div className="flex items-start justify-between gap-2">
        <h2 className="text-lg leading-snug">{item.title}</h2>
        <Button variant="ghost" size="sm" aria-label="Close" onClick={onClose}>
          ✕
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        {item.kind.replace("_", " ")} · <RelativeTime value={item.created_at} />
      </p>
      {item.body && item.kind !== "prs_ready" && (
        <p className="text-sm whitespace-pre-wrap">{item.body}</p>
      )}
      {gate && open && <Gate {...props} />}
      {item.kind === "prs_ready" && <PullRequests {...props} />}
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3 text-sm">
        {item.run_id && project && (
          <Link
            to="/$project/runs/$runId"
            params={{ project, runId: item.run_id }}
            className="text-sage-ink hover:underline"
          >
            Open the run
          </Link>
        )}
        {item.link && !pullRequestsOf(props.run).some((pr) => pr.url === item.link) && (
          <a
            href={item.link}
            target="_blank"
            rel="noreferrer"
            className="text-sage-ink hover:underline"
          >
            Open link
          </a>
        )}
        {open ? (
          <Button variant="outline" size="sm" className="ml-auto" onClick={onResolve}>
            Resolve <kbd className="text-xs opacity-70">e</kbd>
          </Button>
        ) : (
          <span className="ml-auto flex items-center gap-2 text-muted-foreground">
            Resolved
            <Button variant="outline" size="sm" onClick={onUndo}>
              Undo
            </Button>
          </span>
        )}
      </div>
    </aside>
  );
}
