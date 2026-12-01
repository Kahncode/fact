import type { FileEdit } from "@/lib/files-edited";
import { cn } from "@/lib/utils";
import { CARD } from "@/components/ui/surface";

// The files an agent step edited, one row each with the lines added and removed; a row opens the transcript at the
// first call that touched it. The PR shows the change itself.

const count = new Intl.NumberFormat("en-US");

function plural(n: number, one: string, many: string): string {
  return `${count.format(n)} ${n === 1 ? one : many}`;
}

function Row({ file, onOpen }: { file: FileEdit; onOpen: () => void }) {
  return (
    <li>
      <button
        type="button"
        onClick={onOpen}
        title={`${file.path}: open in the transcript`}
        className="flex w-full items-center gap-3 rounded-md px-2 py-1.5 text-left text-sm transition-colors hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
      >
        <span className="min-w-0 flex-1 truncate font-mono text-xs">{file.path}</span>
        {file.written && (
          <span className="rounded-md bg-paper-sunken px-1.5 text-xs text-muted-foreground">
            written
          </span>
        )}
        {file.failed > 0 && (
          <span className="text-xs text-status-failed">{`${count.format(file.failed)} failed`}</span>
        )}
        <span className="text-xs text-muted-foreground">{plural(file.edits, "edit", "edits")}</span>
        <span className="w-14 text-right font-mono text-xs text-status-passed">
          {`+${count.format(file.added)}`}
        </span>
        <span
          className={cn(
            "w-14 text-right font-mono text-xs",
            file.removed > 0 ? "text-status-failed" : "text-muted-foreground",
          )}
        >
          {`−${count.format(file.removed)}`}
        </span>
      </button>
    </li>
  );
}

export function FilesEditedView({
  files,
  onOpen,
}: {
  files: FileEdit[];
  onOpen: (file: FileEdit) => void;
}) {
  const added = files.reduce((sum, file) => sum + file.added, 0);
  const removed = files.reduce((sum, file) => sum + file.removed, 0);
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <p className="text-sm text-muted-foreground">
        {`${plural(files.length, "file", "files")} · +${count.format(added)} −${count.format(removed)} lines`}
      </p>
      <ul aria-label="Files edited" className={cn(CARD, "min-h-0 flex-1 overflow-auto p-1")}>
        {files.map((file) => (
          <Row
            key={file.path}
            file={file}
            onOpen={() => {
              onOpen(file);
            }}
          />
        ))}
      </ul>
    </div>
  );
}
