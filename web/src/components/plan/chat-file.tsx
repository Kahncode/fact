import { LoaderCircle } from "lucide-react";
import { useContext, useId, useState, type ComponentProps, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import { Dialog } from "@/components/ui/dialog";
import {
  chatFileAddress,
  chatFileName,
  InLinkContext,
  ReplyContext,
  type ChatFile as File,
} from "@/lib/chat-files";
import type { IconName } from "@/lib/icons";

// An image of a text's markdown. In an agent's reply (docs/spec/chat-files.md) only the message's own files are drawn,
// a picture or a page, each opening full screen; any other image is a link, never loaded. A page is untrusted: its
// frame's sandbox lets its scripts run and nothing else, so never add to it. Markdown puts an image inside a paragraph,
// so all here is phrasing content (`span`, not `figure` or `div`).

const PAGE = "text/html";
const SANDBOX = "allow-scripts";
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

/** The file full screen, where a page can be used. Escape closes it until the page itself has the focus: Close stays. */
function FullScreen({
  address,
  caption,
  page,
  onClose,
}: {
  address: string;
  caption: string;
  page: boolean;
  onClose: () => void;
}) {
  return (
    <Dialog title={caption} size="full" onClose={onClose}>
      {page ? (
        <iframe
          src={address}
          title={caption}
          sandbox={SANDBOX}
          className="min-h-0 w-full flex-1 bg-paper"
        />
      ) : (
        <img src={address} alt={caption} className="min-h-0 w-full flex-1 object-contain p-4" />
      )}
    </Dialog>
  );
}

export function Drawn({
  address,
  caption,
  page,
}: {
  address: string;
  caption: string;
  page: boolean;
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
      {page ? (
        <span className={`relative block w-full ${FRAME}`}>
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
      <span id={id} className="text-xs wrap-anywhere text-muted-foreground">
        {caption}
      </span>
      {open && (
        <FullScreen
          address={address}
          caption={caption}
          page={page}
          onClose={() => {
            setOpen(false);
          }}
        />
      )}
    </span>
  );
}

/** What stands for a file of a recorded reply that is not drawn; undefined when it is. */
function notDrawn(file: File | undefined, deleted: boolean) {
  if (file?.problem) return { why: `Not shown: ${file.problem}`, icon: "error" } as const;
  if (deleted) return { why: "File deleted", icon: "delete" } as const;
  const drawn = file?.media_type === PAGE || file?.media_type?.startsWith("image/");
  return drawn ? undefined : ({ why: "Not shown", icon: "error" } as const);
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
  return (
    <Drawn
      address={chatFileAddress(reply, file)}
      caption={caption}
      page={file.media_type === PAGE}
    />
  );
}
