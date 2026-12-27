import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { reasonOf } from "@/api/refusal";
import { Icon } from "@/components/icons";
import { Sketch, type SketchName, type SketchSize } from "@/components/sketches";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { StatusDot } from "@/components/ui/status-dot";
import { cn } from "@/lib/utils";

// One loading, empty and error pattern for every page (docs/design/patterns.md, Shared patterns).

export type LoadingSize = "page" | "section";

/**
 * A read in flight, centred where the content will be: `page` when it replaces a whole page (a bigger ring, the label
 * in the heading font, and the page's height so nothing jumps), `section` (the default) inside a page that keeps its
 * heading and chrome. The ring stands still under `prefers-reduced-motion`.
 */
export function Loading({
  label = "Loading…",
  size = "section",
}: {
  label?: string;
  size?: LoadingSize;
}) {
  const page = size === "page";
  return (
    <div
      role="status"
      className={cn(
        "flex flex-1 flex-col items-center justify-center text-center",
        page ? "min-h-[50vh] gap-3.5 pb-[6%]" : "min-h-32 gap-2 py-6 text-muted-foreground",
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          "rounded-full border-sage-soft border-t-primary motion-safe:animate-spin",
          page ? "size-9 border-[3px]" : "size-5 border-2",
        )}
      />
      <span className={page ? "font-heading text-lg" : undefined}>{label}</span>
    </div>
  );
}

const EMPTY_SIZES: Record<SketchSize, { box: string; title: string }> = {
  page: { box: "min-h-[50vh] gap-3 py-12", title: "mt-2 text-2xl" },
  section: { box: "min-h-64 gap-2 py-10", title: "mt-1 text-lg" },
  small: { box: "min-h-32 gap-1 py-4", title: "text-base" },
};

/**
 * Nothing there yet: its sketch (one per meaning, `sketches.tsx`), what is empty (the title, a line in the heading
 * font, not a heading in the outline) and a line of a few words under it, never an explanation; only `small` may leave
 * that line out. `size` has no default, so each use chooses: `page` when it is the whole content of a page or tab,
 * beside its title and sidebar (the list it would hold is all there is); `section` for a panel or a main section of a
 * page; `small` for a list among several. Each keeps a least height. The rules are in docs/design/patterns.md, Empty.
 */
export function Empty({
  title,
  sketch,
  size,
  children,
}: { title: string; sketch: SketchName } & (
  { size: "page" | "section"; children: ReactNode } | { size: "small"; children?: ReactNode }
)) {
  const { box, title: titleClass } = EMPTY_SIZES[size];
  return (
    <div className={cn("flex flex-col items-center justify-center text-center", box)}>
      <Sketch name={sketch} size={size} />
      <p className={cn("font-heading", titleClass)}>{title}</p>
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
        <Button variant="link" className="h-auto p-0" onClick={onClear}>
          Clear filters
        </Button>
      )}
    </p>
  );
}

/**
 * A page or a section could not load: an error callout with what failed, why (`error`, the API's reason) and a retry.
 * A refused action is `ActionError` instead.
 */
export function ErrorState({
  message,
  error,
  onRetry,
}: {
  message: string;
  error?: Error | null | undefined;
  onRetry?: () => void;
}) {
  return (
    <Callout
      tone="error"
      role="alert"
      actions={
        onRetry && (
          <Button variant="secondary" size="sm" onClick={onRetry}>
            <Icon name="retry" />
            Try again
          </Button>
        )
      }
    >
      {error ? `${message}: ${reasonOf(error)}` : message}
    </Callout>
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
      <StatusDot status="running" size={8} pulse />
      Refreshing from {source}…
    </p>
  );
}

/** A live read that failed while an earlier copy is shown: the copy stays, with a retry, in a small error callout. */
export function RefreshFailed({ source, onRetry }: { source: string; onRetry: () => void }) {
  return (
    <Callout tone="error" role="alert" className="px-2 py-1 text-xs">
      Could not refresh from {source}: showing fact&apos;s last copy.{" "}
      <Button variant="link" className="h-auto p-0 text-xs" onClick={onRetry}>
        Try again
      </Button>
    </Callout>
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
  quiet = false,
  size = "section",
  children,
}: {
  /** The loading line's size: `page` when the query is the whole page's content. */
  size?: LoadingSize;
  query: UseQueryResult<T>;
  /** Show no "Refreshing" note (it would shift the page's layout as it comes and goes); a failed refresh still shows. */
  quiet?: boolean;
  /** Where the live read comes from, as the note says it: "the task tracker", "GitHub". */
  source: string;
  loading: string;
  failed: string;
  children: (data: T, status: LiveStatus) => ReactNode;
}) {
  const retry = () => void query.refetch();
  if (query.data === undefined) {
    if (query.isError) return <ErrorState message={failed} error={query.error} onRetry={retry} />;
    return <Loading label={loading} size={size} />;
  }
  const placeholder = query.isPlaceholderData;
  let note: ReactNode = null;
  if (query.isError) note = <RefreshFailed source={source} onRetry={retry} />;
  else if (!quiet && (placeholder || query.isFetching)) note = <Refreshing source={source} />;
  return <>{children(query.data, { placeholder, note })}</>;
}
