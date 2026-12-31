import { LoaderCircle } from "lucide-react";
import { useContext, useId, useState, type ComponentProps, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import {
  DownloadLink,
  FileTools,
  FileView,
  FullScreenButton,
  SANDBOX,
} from "@/components/plan/file-view";
import { TextFile } from "@/components/plan/text-file";
import {
  chatFileAddress,
  chatFileName,
  InLinkContext,
  PAGE,
  ReplyContext,
  TEXT,
  type ChatFile as File,
} from "@/lib/chat-files";
import { formatBytes } from "@/lib/format";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";

// An image of a text's markdown. In an agent's reply (docs/spec/chat-files.md) only the message's own files show:
// a picture, a page or a text, each opening full screen (`file-view`), or any other file, downloaded. Any other image is
// a link, never loaded. Markdown puts an image inside a paragraph,
// so all here is phrasing content (`span`, not `figure` or `div`).

const FRAME = "overflow-hidden rounded-md border bg-paper";
const PRESSED = "focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none";

/** A file with nothing to draw: its caption and why. */
export function NotDrawn({ caption, why, icon }: { caption: string; why: string; icon: IconName }) {
  const id = useId();
  return (
    <span
      role="figure"
      aria-labelledby={id}
      className="flex items-start gap-2 rounded-md border border-dashed p-3 text-xs"
    >
      <Icon name={icon} className="text-muted-foreground" />
      <span className="flex min-w-0 flex-col wrap-anywhere">
        <span id={id}>{caption}</span>
        <span className="text-muted-foreground">{why}</span>
      </span>
    </span>
  );
}

/** A file of a reply still being written: its place is kept. */
function Uploading({ caption }: { caption: string }) {
  const id = useId();
  return (
    <span
      role="figure"
      aria-labelledby={id}
      aria-busy="true"
      className="flex flex-col gap-2 rounded-md border border-dashed p-3 text-xs"
    >
      <span className="grid aspect-[16/10] place-items-center rounded-md bg-paper-sunken">
        <LoaderCircle
          aria-hidden="true"
          className="size-4 text-muted-foreground motion-safe:animate-spin"
        />
      </span>
      <span className="flex min-w-0 flex-col wrap-anywhere">
        <span id={id}>{caption}</span>
        <span className="text-muted-foreground">Uploading…</span>
      </span>
    </span>
  );
}

/** A page as a still preview: `inert`, so it takes no pointer, key or focus, and a drag over it scrolls the chat. */
function PagePreview({ address, caption }: { address: string; caption: string }) {
  return (
    <iframe
      src={address}
      title={caption}
      sandbox={SANDBOX}
      loading="lazy"
      // eslint-disable-next-line @typescript-eslint/no-deprecated -- nothing else hides the bars of a page it cannot style
      scrolling="no"
      inert
      tabIndex={-1}
      className="pointer-events-none block aspect-[16/10] w-full"
    />
  );
}

/** A picture or a page, in place: pressed, or by its button, it opens full screen. */
export function Drawn({
  address,
  name,
  caption,
  view,
}: {
  address: string;
  name: string;
  caption: string;
  view: "picture" | "page";
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const label = `Open ${caption}`;
  const show = (event: { preventDefault: () => void }) => {
    event.preventDefault(); // inside a link, the link is not followed
    setOpen(true);
  };
  return (
    <span role="figure" aria-labelledby={id} className="flex flex-col items-start gap-1">
      <span className={cn("relative block", view === "page" ? "w-full" : "max-w-full")}>
        {view === "page" ? (
          <span className={`block w-full ${FRAME}`}>
            <PagePreview address={address} caption={caption} />
            {/* over the frame, not around it: a button may hold no frame */}
            <button
              type="button"
              aria-label={label}
              onClick={show}
              className={`absolute inset-0 rounded-md ring-inset ${PRESSED}`}
            />
          </span>
        ) : (
          <button
            type="button"
            aria-label={label}
            onClick={show}
            className={`block max-w-full ${FRAME} ${PRESSED}`}
          >
            <img src={address} alt={caption} loading="lazy" className="block h-auto max-w-full" />
          </button>
        )}
        <FileTools>
          <FullScreenButton of={caption} onClick={show} />
        </FileTools>
      </span>
      <span id={id} className="text-xs wrap-anywhere text-muted-foreground">
        {caption}
      </span>
      {open && (
        <FileView
          title={caption}
          shown={{ view, address, name }}
          onClose={() => {
            setOpen(false);
          }}
        />
      )}
    </span>
  );
}

/** Any other file: its name and size, with Download. */
function OtherFile({ file, address, caption }: { file: File; address: string; caption: string }) {
  const id = useId();
  return (
    <span role="figure" aria-labelledby={id} className="flex flex-col gap-1">
      <span className="flex items-center gap-3 rounded-md border bg-paper py-2 pr-2 pl-3 text-sm">
        <Icon name="file" className="text-muted-foreground" />
        <span className="flex min-w-0 flex-1 flex-col wrap-anywhere">
          <span id={id}>{file.name}</span>
          {file.size != null && (
            <span className="text-xs text-muted-foreground">{formatBytes(file.size)}</span>
          )}
        </span>
        <DownloadLink
          address={address}
          name={file.name}
          label={`Download ${file.name}`}
          className="max-lg:size-11"
        />
      </span>
      {caption !== file.name && (
        <span className="text-xs wrap-anywhere text-muted-foreground">{caption}</span>
      )}
    </span>
  );
}

/** What stands for a file of a recorded reply that has nothing to show; undefined when it has. */
function notDrawn(file: File | undefined, deleted: boolean) {
  if (file?.problem) return { why: `Not shown: ${file.problem}`, icon: "error" } as const;
  if (deleted) return { why: "File deleted", icon: "delete" } as const;
  return file?.media_type ? undefined : ({ why: "Not shown", icon: "error" } as const);
}

/** A file of a recorded reply, as its format shows. */
function Shown({ file, address, caption }: { file: File; address: string; caption: string }) {
  if (file.media_type === TEXT) return <TextFile file={file} address={address} caption={caption} />;
  if (file.media_type === PAGE || file.media_type?.startsWith("image/"))
    return (
      <Drawn
        address={address}
        name={file.name}
        caption={caption}
        view={file.media_type === PAGE ? "page" : "picture"}
      />
    );
  return <OtherFile file={file} address={address} caption={caption} />;
}

/** An image that is no file of the reply: a link to it, or its words alone inside a link or without an address. */
function ImageLink({ address, text }: { address: string; text: string }): ReactNode {
  if (useContext(InLinkContext) || !address) return text;
  return (
    <a href={address} target="_blank" rel="noreferrer">
      {text}
    </a>
  );
}

/** `Markdown`'s renderer of an image. */
export function MarkdownImage({ src, alt = "", title }: ComponentProps<"img">) {
  const reply = useContext(ReplyContext);
  if (!reply) return <img src={src} alt={alt} title={title} />;
  const address = typeof src === "string" ? src : "";
  const name = chatFileName(address);
  if (name === undefined) return <ImageLink address={address} text={alt || address} />;
  const caption = alt || name;
  if (reply === "streaming") return <Uploading caption={caption} />;
  const file = reply.files.find((each) => each.name === name);
  const none = notDrawn(file, reply.files_deleted);
  if (none) return <NotDrawn caption={caption} {...none} />;
  if (!file) return null;
  return <Shown file={file} address={chatFileAddress(reply, file)} caption={caption} />;
}
