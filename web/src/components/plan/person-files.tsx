import { Drawn, NotDrawn } from "@/components/plan/chat-file";
import { Icon } from "@/components/icons";
import { LocalPicture } from "@/components/plan/local-picture";
import { TextFile } from "@/components/plan/text-file";
import { isPicture, TEXT, type ChatFile } from "@/lib/chat-files";
import { formatBytes } from "@/lib/format";

// The files of a person's message (docs/spec/chat-files.md, What a person attaches): a picture and a text show as in an
// agent's reply, any other is its name and size, which downloads it. A person's HTML or SVG is a text, never drawn.

/** A file of a person's message, with their own copy while this page has it. */
export type PersonFile = ChatFile & { local?: Blob };

function NameAndSize({ file }: { file: PersonFile }) {
  return (
    <>
      <span className="min-w-0 wrap-anywhere">{file.name}</span>{" "}
      {file.size != null && (
        <span className="shrink-0 text-xs text-muted-foreground">{formatBytes(file.size)}</span>
      )}
    </>
  );
}

function Shown({ file, address }: { file: PersonFile; address: string | undefined }) {
  const picture = isPicture(file.media_type);
  if (picture && address)
    return <Drawn address={address} name={file.name} caption={file.name} view="picture" />;
  if (file.media_type === TEXT && address)
    return <TextFile file={file} address={address} caption={file.name} />;
  if (picture && file.local)
    return (
      <LocalPicture
        file={file.local}
        alt={file.name}
        className="h-auto max-w-full rounded-md border bg-paper"
      />
    );
  if (!address)
    return (
      <span className="flex items-center gap-2 text-sm">
        <NameAndSize file={file} />
      </span>
    );
  return (
    <a
      href={address}
      download={file.name}
      className="flex items-center gap-2 text-sm text-sage-ink hover:underline max-lg:min-h-11"
    >
      <Icon name="download" />
      <NameAndSize file={file} />
    </a>
  );
}

export function PersonFiles({
  files,
  addressOf,
  deleted,
}: {
  files: readonly PersonFile[];
  /** Where a file is read; none before its message is recorded. */
  addressOf: ((file: ChatFile) => string) | undefined;
  /** Deleted with its run's files. */
  deleted: boolean;
}) {
  return (
    <ul aria-label="Files" className="flex flex-col items-start gap-2">
      {files.map((file) => (
        <li key={file.id} className="max-w-full">
          {deleted ? (
            <NotDrawn caption={file.name} why="File deleted" icon="delete" />
          ) : (
            <Shown file={file} address={addressOf?.(file)} />
          )}
        </li>
      ))}
    </ul>
  );
}
