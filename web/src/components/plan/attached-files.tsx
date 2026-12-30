import { useRef } from "react";

import { Icon } from "@/components/icons";
import { LocalPicture } from "@/components/plan/local-picture";
import type { Attachment, Attachments } from "@/components/plan/use-attachments";
import { Button } from "@/components/ui/button";
import { Meter } from "@/components/ui/meter";
import { isPicture } from "@/lib/chat-files";
import { formatBytes } from "@/lib/format";

// The composer's attached files (docs/spec/chat-files.md, What a person attaches): the row above the message field, and
// the bar's button that picks them.

function AttachedFile({
  attachment,
  onRemove,
  disabled,
}: {
  attachment: Attachment;
  onRemove: () => void;
  disabled: boolean;
}) {
  const { file, share, stored } = attachment;
  const percent = Math.round(share * 100);
  return (
    <li className="flex max-w-full items-center gap-2 rounded-md border bg-card p-1 text-xs">
      {isPicture(file.type) ? (
        <LocalPicture file={file} alt={file.name} className="size-10 rounded-sm object-cover" />
      ) : (
        <span className="flex min-w-0 flex-col pl-2">
          <span className="max-w-48 truncate">{file.name}</span>
          <span className="text-muted-foreground">{formatBytes(file.size)}</span>
        </span>
      )}
      {!stored && (
        <span className="flex w-16 flex-col gap-1 font-mono text-muted-foreground">
          {percent}%
          <Meter label={`Uploading ${file.name}`} share={share} />
        </span>
      )}
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        className="max-lg:size-11"
        aria-label={`Remove ${file.name}`}
        disabled={disabled}
        onClick={onRemove}
      >
        <Icon name="close" />
      </Button>
    </li>
  );
}

/** The files attached, each with its upload's progress and Remove. */
export function AttachedFiles({
  attached,
  disabled,
}: {
  attached: Attachments;
  /** An action runs. */
  disabled: boolean;
}) {
  if (attached.files.length === 0) return null;
  return (
    <ul aria-label="Attached files" className="flex max-h-40 flex-wrap gap-2 overflow-y-auto">
      {attached.files.map((each) => (
        <AttachedFile
          key={each.key}
          attachment={each}
          disabled={disabled}
          onRemove={() => {
            attached.remove(each);
          }}
        />
      ))}
    </ul>
  );
}

/** Picks files of any sort; on a phone, from its photos, camera or files. */
export function AttachButton({
  onAttach,
  disabled,
}: {
  onAttach: (files: File[]) => void;
  disabled: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <Button
        writes
        type="button"
        size="icon"
        variant="secondary"
        className="max-lg:size-11"
        aria-label="Attach files"
        disabled={disabled}
        onClick={() => input.current?.click()}
      >
        <Icon name="attach" />
      </Button>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        onChange={(event) => {
          const files = Array.from(event.target.files ?? []);
          event.target.value = ""; // the same file can be picked again
          if (files.length > 0) onAttach(files);
        }}
      />
    </>
  );
}
