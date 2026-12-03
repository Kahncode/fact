import { Empty } from "@/components/states";
import { Tag } from "@/components/ui/chip";
import { Surface } from "@/components/ui/surface";
import { diffRows, diffStat, statLabel, type DiffRow, type FileChange } from "@/lib/plan-changes";
import { cn } from "@/lib/utils";

// The planning view's Spec tab (docs/spec/11-ui-and-notifications.md, Planning view): every file the session's work
// branch changes against the default branch, each a card with its path, its count of lines added and removed, and its
// diff (DESIGN.md, Components: `DiffBlock`), then the line saying nothing is pushed before the commit.

const ROW_CLASSES: Record<DiffRow["kind"], string> = {
  add: "bg-status-passed/14",
  del: "bg-status-failed/12 text-muted-foreground line-through",
  hunk: "text-muted-foreground",
  same: "",
};

/** A file's diff: mono 12/18, an added line on a green tint, a removed one struck through on a red tint. */
export function DiffBlock({ diff }: { diff: string }) {
  const rows = diffRows(diff);
  if (rows.length === 0)
    return <p className="px-3 py-2 text-xs text-muted-foreground">No line to show.</p>;
  return (
    <div className="overflow-x-auto py-2 font-mono text-xs leading-[18px]">
      {rows.map((row, index) => (
        // a diff's lines repeat: their place is their identity
        <div key={index} className={cn("px-3 whitespace-pre-wrap", ROW_CLASSES[row.kind])}>
          {row.text || " "}
        </div>
      ))}
    </div>
  );
}

function FileCard({ change }: { change: FileChange }) {
  return (
    <Surface padding="none" aria-label={change.path} className="overflow-hidden">
      <div className="flex items-center gap-2 border-b bg-paper-sunken px-3 py-2">
        <span className="min-w-0 font-mono text-xs wrap-anywhere">{change.path}</span>
        {change.status === "A" && <span className="text-xs text-muted-foreground">new</span>}
        {change.status === "D" && <span className="text-xs text-muted-foreground">deleted</span>}
        <span className="ml-auto">
          <Tag muted>{statLabel(diffStat(change.diff))}</Tag>
        </span>
      </div>
      <DiffBlock diff={change.diff} />
    </Surface>
  );
}

export function SpecChanges({ changes, committed }: { changes: FileChange[]; committed: boolean }) {
  if (changes.length === 0) {
    return (
      <Empty title="No spec change yet" sketch="folder">
        The planner writes each decision into the spec as it is made; the files it changed show
        here.
      </Empty>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <ul aria-label="Spec changes" className="flex flex-col gap-3">
        {changes.map((change) => (
          <li key={`${change.repo}:${change.path}`}>
            <FileCard change={change} />
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">
        {committed
          ? "Landed on the default branch with the commit."
          : "Nothing is pushed until you commit the plan."}
      </p>
    </div>
  );
}
