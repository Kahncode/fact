import type { ReactNode } from "react";

import { HandEmptyTray } from "@/components/hand-drawn";
import { Button } from "@/components/ui/button";

// One loading, empty and error pattern for every page (docs/spec/11-ui-and-notifications.md, Shared patterns).

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <p role="status" className="animate-pulse py-6 text-muted-foreground">
      {label}
    </p>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 py-10 text-center">
      <HandEmptyTray />
      <p className="font-heading text-lg">{title}</p>
      {children && <div className="max-w-prose text-muted-foreground">{children}</div>}
    </div>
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
        <Button variant="outline" size="sm" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}
