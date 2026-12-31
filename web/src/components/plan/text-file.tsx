import { useId, useState } from "react";

import { FileTools, FileView, FullScreenButton } from "@/components/plan/file-view";
import { NumberedText } from "@/components/plan/numbered-text";
import { CopyButton } from "@/components/ui/copy-button";
import type { ChatFile } from "@/lib/chat-files";
import { readWhole, textLines, useTextStart, type TextStart } from "@/lib/chat-text";
import { formatBytes } from "@/lib/format";
import { useSeen } from "@/lib/use-seen";

// A text of a chat's message (docs/spec/chat-files.md): its first lines, numbered, with Copy and Full screen at its top
// right. It is read once it comes near the view.

const FIRST_LINES = 10;

/** How long the text is: its lines, or its size when only its start was read. */
function length(start: TextStart, file: ChatFile): string {
  if (!start.whole) return file.size == null ? "" : ` · ${formatBytes(file.size)}`;
  const lines = textLines(start.text).length;
  return ` · ${String(lines)} ${lines === 1 ? "line" : "lines"}`;
}

export function TextFile({
  file,
  address,
  caption,
}: {
  file: ChatFile;
  address: string;
  /** What the reply says of it, before its name; its name says nothing more. */
  caption: string;
}) {
  const id = useId();
  const { ref, seen } = useSeen<HTMLSpanElement>();
  const { data: start, isError } = useTextStart(address, seen);
  const [open, setOpen] = useState(false);
  const show = (event: { preventDefault: () => void }) => {
    event.preventDefault(); // inside a link, the link is not followed
    setOpen(true);
  };
  return (
    <span
      ref={ref}
      role="figure"
      aria-labelledby={id}
      className="flex max-w-full min-w-0 flex-col gap-1"
    >
      <span className="relative block overflow-hidden rounded-md border bg-paper-sunken">
        <FileTools>
          <CopyButton
            text={start?.whole ? start.text : () => readWhole(address)}
            label={`Copy ${file.name}`}
            className="max-lg:size-9"
          />
          <FullScreenButton of={file.name} onClick={show} />
        </FileTools>
        <span
          className="block min-h-11 cursor-pointer overflow-x-auto"
          onClick={(event) => {
            if (window.getSelection()?.isCollapsed !== false) show(event); // not at the end of selecting its text
          }}
        >
          {start && <NumberedText text={textLines(start.text).slice(0, FIRST_LINES).join("\n")} />}
          {isError && (
            <span role="alert" className="block p-3 text-xs text-muted-foreground">
              Could not read the file
            </span>
          )}
        </span>
      </span>
      <span id={id} className="text-xs wrap-anywhere text-muted-foreground">
        {caption !== file.name && `${caption} · `}
        {file.name}
        {start && length(start, file)}
      </span>
      {open && (
        <FileView
          title={file.name}
          shown={{ view: "text", address, name: file.name }}
          onClose={() => {
            setOpen(false);
          }}
        />
      )}
    </span>
  );
}
