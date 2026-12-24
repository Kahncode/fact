import { useState } from "react";

import { DiffBlock } from "@/components/plan/spec-changes";
import { Tag } from "@/components/ui/chip";
import { CARD } from "@/components/ui/surface";
import type { FileEdit } from "@/lib/files-edited";
import { cn } from "@/lib/utils";

// The files a writing step changed in git, one row each (its path in its repository, the repository when the run has
// several, the lines added and removed), opening to its diff; a file an edit call in the transcript touched also
// opens that call. On a narrow window the path takes its own line, wrapping, over the counts.

const count = new Intl.NumberFormat("en-US");

function plural(n: number, one: string, many: string): string {
  return `${count.format(n)} ${n === 1 ? one : many}`;
}

function Row({
  file,
  showRepo,
  onOpen,
}: {
  file: FileEdit;
  showRepo: boolean;
  onOpen: (() => void) | undefined;
}) {
  const [open, setOpen] = useState(false);
  return (
    <li className="flex flex-col">
      <div className="flex items-center gap-1">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => {
            setOpen(!open);
          }}
          title={`${file.path}: ${open ? "hide" : "show"} its diff`}
          className="flex min-w-0 flex-1 items-center gap-3 rounded-md px-2 py-1.5 text-left text-sm transition-colors hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none max-lg:min-h-11 max-lg:flex-wrap max-lg:gap-y-0.5"
        >
          <span className="min-w-0 flex-1 truncate font-mono text-xs max-lg:basis-full max-lg:wrap-anywhere max-lg:whitespace-normal">
            {file.path}
          </span>
          {showRepo && <Tag muted>{file.repo}</Tag>}
          {file.status === "A" && <span className="text-xs text-muted-foreground">new</span>}
          {file.status === "D" && <span className="text-xs text-muted-foreground">deleted</span>}
          <span className="text-right font-mono text-xs text-status-passed lg:w-14">
            {`+${count.format(file.added)}`}
          </span>
          <span
            className={cn(
              "text-right font-mono text-xs lg:w-14",
              file.removed > 0 ? "text-status-failed" : "text-muted-foreground",
            )}
          >
            {`−${count.format(file.removed)}`}
          </span>
        </button>
        {onOpen && (
          <button
            type="button"
            onClick={onOpen}
            title={`${file.path}: open the call that edited it in the transcript`}
            className="rounded-md px-2 py-1.5 text-xs text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            Transcript
          </button>
        )}
      </div>
      {open && (
        <div aria-label={`Diff of ${file.path}`} className="mx-2 mb-2 rounded-md border">
          <DiffBlock code diff={file.diff} />
        </div>
      )}
    </li>
  );
}

export function FilesEditedView({
  files,
  onOpen,
}: {
  files: FileEdit[];
  /** Opens a file's edit call in the transcript; undefined where there is none (a step without one). */
  onOpen?: ((callId: string) => void) | undefined;
}) {
  const added = files.reduce((sum, file) => sum + file.added, 0);
  const removed = files.reduce((sum, file) => sum + file.removed, 0);
  const showRepo = new Set(files.map((file) => file.repo)).size > 1;
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <p className="text-sm text-muted-foreground">
        {`${plural(files.length, "file", "files")} · +${count.format(added)} −${count.format(removed)} lines`}
      </p>
      <ul aria-label="Files edited" className={cn(CARD, "min-h-0 flex-1 overflow-auto p-1")}>
        {files.map((file) => {
          const callId = file.callId;
          return (
            <Row
              key={`${file.repo}:${file.path}`}
              file={file}
              showRepo={showRepo}
              onOpen={
                onOpen && callId !== undefined
                  ? () => {
                      onOpen(callId);
                    }
                  : undefined
              }
            />
          );
        })}
      </ul>
    </div>
  );
}
