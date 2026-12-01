import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { Sketch, type SketchName } from "@/components/sketches";
import { Button } from "@/components/ui/button";

// One loading, empty and error pattern for every page (docs/spec/11-ui-and-notifications.md, Shared patterns).

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <p role="status" className="animate-pulse py-6 text-muted-foreground">
      {label}
    </p>
  );
}

/** Nothing there yet: its sketch (one per meaning, `sketches.tsx`), what is empty and what to do about it. */
export function Empty({
  title,
  sketch,
  children,
}: {
  title: string;
  sketch: SketchName;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-2 py-10 text-center">
      <Sketch name={sketch} />
      <p className="font-heading text-lg">{title}</p>
      {children && <div className="max-w-prose text-muted-foreground">{children}</div>}
    </div>
  );
}

/** A list that filters emptied: one quiet line, never a sketch, and a way back to the whole list when there is one. */
export function NoMatch({ title, onClear }: { title: string; onClear?: (() => void) | undefined }) {
  return (
    <p
      role="status"
      className="flex flex-wrap items-center gap-2 py-6 text-sm text-muted-foreground"
    >
      <Icon name="search" className="size-4" />
      {title}
      {onClear && (
        <button
          type="button"
          onClick={onClear}
          className="font-medium text-sage-ink underline-offset-2 hover:underline"
        >
          Clear filters
        </button>
      )}
    </p>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-3 rounded-md border border-status-failed/40 bg-card px-4 py-3"
    >
      <span className="min-w-0 wrap-anywhere text-status-failed">{message}</span>
      {onRetry && (
        <Button variant="secondary" size="sm" onClick={onRetry}>
          <Icon name="retry" />
          Try again
        </Button>
      )}
    </div>
  );
}

/**
 * A small, non-blocking note that what is shown is being read again from an outside source (the task tracker,
 * GitHub): the page shows fact's copy at once and updates in place when the live read arrives.
 */
export function Refreshing({ source }: { source: string }) {
  return (
    <p
      role="status"
      className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
      data-refreshing="true"
    >
      <span aria-hidden="true" className="size-1.5 animate-pulse rounded-full bg-sage" />
      Refreshing from {source}…
    </p>
  );
}

/** A live read that failed while an earlier copy is shown: the copy stays, with a retry. */
export function RefreshFailed({ source, onRetry }: { source: string; onRetry: () => void }) {
  return (
    <p role="alert" className="inline-flex flex-wrap items-center gap-2 text-xs text-status-failed">
      Could not refresh from {source}: showing fact&apos;s last copy.
      <button
        type="button"
        onClick={onRetry}
        className="text-sage-ink underline-offset-2 hover:underline"
      >
        Try again
      </button>
    </p>
  );
}

/** Where a query that reads from outside stands, once it has something to show. */
export interface LiveStatus {
  /** What is shown is fact's copy (the placeholder), not yet the live read. */
  placeholder: boolean;
  /** The note to show near the content's heading: refreshing, a failed refresh, or nothing. */
  note: ReactNode;
}

/**
 * The one loading pattern for a read that may reach outside fact (the task tracker, GitHub): a loading line while
 * nothing is known, an error with a retry when nothing could be read, else the content at once (fact's copy as the
 * query's placeholder, or the last read) with a small note while the live read is on its way or when it failed.
 */
export function LiveQuery<T>({
  query,
  source,
  loading,
  failed,
  children,
}: {
  query: UseQueryResult<T>;
  /** Where the live read comes from, as the note says it: "the task tracker", "GitHub". */
  source: string;
  loading: string;
  failed: string;
  children: (data: T, status: LiveStatus) => ReactNode;
}) {
  const retry = () => void query.refetch();
  if (query.data === undefined) {
    if (query.isError) return <ErrorState message={failed} onRetry={retry} />;
    return <Loading label={loading} />;
  }
  const placeholder = query.isPlaceholderData;
  let note: ReactNode = null;
  if (query.isError) note = <RefreshFailed source={source} onRetry={retry} />;
  else if (placeholder || query.isFetching) note = <Refreshing source={source} />;
  return <>{children(query.data, { placeholder, note })}</>;
}
