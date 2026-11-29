import type { Schemas } from "@/api/client";
import { runTone } from "@/lib/run-status";
import { cn } from "@/lib/utils";

// Pieces the Runs page and the run page share: the status badge and the PR chips.

export function StatusBadge({ run }: { run: { status: string; outcome: string | null } }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-sm">
      <span aria-hidden="true" className={cn("size-2.5 shrink-0 rounded-full", runTone(run))} />
      {run.status}
    </span>
  );
}

const PR_TONES: Record<string, string> = {
  open: "border-status-running/50",
  merged: "border-status-passed/60",
  closed: "border-status-failed/50",
};

/** `fact:needs-review` reads "needs review". */
function labelText(label: string): string {
  return label.replace(/^fact:/, "").replace(/-/g, " ");
}

export function PullRequestChips({ prs = [] }: { prs?: Schemas["RunPR"][] | undefined }) {
  if (prs.length === 0) return <span className="text-muted-foreground">—</span>;
  return (
    <ul aria-label="Pull requests" className="flex flex-wrap gap-1">
      {prs.map((pr) => (
        <li key={pr.url}>
          <a
            href={pr.url}
            target="_blank"
            rel="noreferrer"
            className={cn(
              "inline-flex items-center gap-1 rounded-md border bg-card px-1.5 py-0.5 text-xs hover:bg-accent",
              pr.state && PR_TONES[pr.state],
            )}
          >
            <span className="font-mono">
              {pr.repo.split("/").pop()}#{pr.number}
            </span>
            {pr.state && <span>{pr.state}</span>}
            {pr.label && <span className="text-muted-foreground">· {labelText(pr.label)}</span>}
          </a>
        </li>
      ))}
    </ul>
  );
}
