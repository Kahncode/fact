import { Empty } from "@/components/states";
import { Tag } from "@/components/ui/chip";
import { FoldedCard } from "@/components/ui/folded-card";
import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";
import { diffRows, diffStat, statLabel, type DiffRow, type FileChange } from "@/lib/plan-changes";
import { useNarrowChat } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// A chat's changed files (docs/spec/ui-chats.md, Planning view), the panel's Spec and `.fact/` tabs, or its whole when
// only `.fact/` changed: the commit's subject (the spec's), then every file the session's work branch changes against the
// default branch, each a card with its path, its count of lines added and removed, and its diff (DESIGN.md, Components:
// `DiffBlock`), folded on a narrow window.

const ROW_CLASSES: Record<DiffRow["kind"], string> = {
  add: "bg-status-passed/14",
  del: "bg-status-failed/12 text-muted-foreground line-through",
  hunk: "text-muted-foreground",
  same: "",
};

/**
 * A file's diff: mono 12/18, an added line on a green tint, a removed one struck through on a red tint. From git's
 * diff, or `rows` already made (a transcript's edit call, `@/lib/tool-edits`). A long line wraps; with `code`, on a
 * narrow window it scrolls sideways inside the block, its indentation kept.
 */
export function DiffBlock(props: ({ diff: string } | { rows: DiffRow[] }) & { code?: boolean }) {
  const rows = "rows" in props ? props.rows : diffRows(props.diff);
  if (rows.length === 0)
    return <p className="px-3 py-2 text-xs text-muted-foreground">No line to show.</p>;
  return (
    <div className="overflow-x-auto py-2 font-mono text-xs leading-[18px]">
      <div className={cn(props.code && "max-lg:w-max max-lg:min-w-full")}>
        {rows.map((row, index) => (
          // a diff's lines repeat: their place is their identity
          <div
            key={index}
            className={cn(
              "px-3 whitespace-pre-wrap",
              props.code && "max-lg:whitespace-pre",
              ROW_CLASSES[row.kind],
            )}
          >
            {row.text || " "}
          </div>
        ))}
      </div>
    </div>
  );
}

function FileCard({ change }: { change: FileChange }) {
  const narrow = useNarrowChat();
  const stat = statLabel(diffStat(change.diff));
  if (narrow) {
    const how = { A: "new · ", D: "deleted · " }[change.status] ?? "";
    return (
      <FoldedCard
        title={<span className="font-mono text-xs wrap-anywhere">{change.path}</span>}
        value={
          <span className="whitespace-nowrap">
            {how}
            <span className="font-mono">{stat}</span>
          </span>
        }
      >
        <div className="-mx-4 -my-3">
          <DiffBlock diff={change.diff} />
        </div>
      </FoldedCard>
    );
  }
  return (
    <Surface padding="none" aria-label={change.path} className="overflow-hidden">
      <div className="flex items-center gap-2 border-b bg-paper-sunken px-3 py-2">
        <span className="min-w-0 font-mono text-xs wrap-anywhere">{change.path}</span>
        {change.status === "A" && <span className="text-xs text-muted-foreground">new</span>}
        {change.status === "D" && <span className="text-xs text-muted-foreground">deleted</span>}
        <span className="ml-auto">
          <Tag muted>{stat}</Tag>
        </span>
      </div>
      <DiffBlock diff={change.diff} />
    </Surface>
  );
}

export function FileChanges({
  label,
  changes,
  subject,
}: {
  /** What the list is: Spec changes, .fact/ changes. */
  label: string;
  changes: FileChange[];
  /** The commit's subject, on the Spec tab: what the commit will say. */
  subject?: string | undefined;
}) {
  if (changes.length === 0) {
    return (
      <Empty title="No spec change yet" sketch="folder" size="section">
        Blank pages, for now.
      </Empty>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      {subject && <Heading level="section">{subject}</Heading>}
      <ul aria-label={label} className="flex flex-col gap-3">
        {changes.map((change) => (
          <li key={`${change.repo}:${change.path}`}>
            <FileCard change={change} />
          </li>
        ))}
      </ul>
    </div>
  );
}
