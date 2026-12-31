import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { NumberedText } from "@/components/plan/numbered-text";
import { Button } from "@/components/ui/button";
import { CopyButton } from "@/components/ui/copy-button";
import { Dialog } from "@/components/ui/dialog";
import { Tooltip } from "@/components/ui/tooltip";
import { useWholeText } from "@/lib/chat-text";

// The one full-screen view of a chat's file (docs/spec/chat-files.md, Full screen): a picture, a page, a text or a
// reply's code block fills the window, under a bar with Back to chat, Copy for a text and Download. And the buttons a
// file has at its top right, which open it.

/** A page is untrusted: its frame's sandbox lets its scripts run and nothing else, so never add to it. */
export const SANDBOX = "allow-scripts";

/** What fills the window: a file at its address, or a code block's own text. */
type Viewed =
  | { view: "picture" | "page" | "text"; address: string; name: string }
  | { view: "code"; text: string };

/** A file's buttons, over its top right. */
export function FileTools({ children }: { children: ReactNode }) {
  return (
    <span className="absolute top-1 right-1 z-10 flex gap-0.5 rounded-md bg-card">{children}</span>
  );
}

/** `of`: what it opens, for its name. */
export function FullScreenButton({
  of,
  onClick,
}: {
  of: string;
  onClick: (event: { preventDefault: () => void }) => void;
}) {
  return (
    <Tooltip content="Full screen">
      <Button
        type="button"
        variant="ghost"
        size="icon-xs"
        aria-label={`Full screen: ${of}`}
        onClick={onClick}
        className="max-lg:size-9 [&_svg]:size-3.5"
      >
        <Icon name="fullScreen" />
      </Button>
    </Tooltip>
  );
}

export function DownloadLink({
  address,
  name,
  label,
  className,
}: {
  address: string;
  name: string;
  label: string;
  className?: string;
}) {
  return (
    <Button asChild variant="ghost" size="icon" className={className}>
      <a href={address} download={name} aria-label={label}>
        <Icon name="download" />
      </a>
    </Button>
  );
}

const ACTION = "max-lg:size-11";

/** A text whole, under its bar. */
function TextView({
  title,
  text,
  address,
  name,
  failed = false,
  onClose,
}: {
  title: string;
  text: string | undefined;
  address: string;
  name: string;
  failed?: boolean;
  onClose: () => void;
}) {
  return (
    <Dialog
      title={title}
      size="full"
      back="Back to chat"
      onClose={onClose}
      actions={
        <>
          {text !== undefined && (
            <CopyButton text={text} label="Copy" size="icon" className={ACTION} />
          )}
          <DownloadLink address={address} name={name} label="Download" className={ACTION} />
        </>
      }
    >
      <div className="min-h-0 flex-1 overflow-auto bg-paper-sunken">
        {text !== undefined ? (
          <NumberedText text={text} />
        ) : (
          <p role={failed ? "alert" : "status"} className="p-3 text-sm text-muted-foreground">
            {failed ? "Could not read the file" : "Loading…"}
          </p>
        )}
      </div>
    </Dialog>
  );
}

function StoredText({ address, ...rest }: { address: string } & ViewProps) {
  const { data, isError } = useWholeText(address);
  return <TextView {...rest} address={address} text={data} failed={isError} />;
}

interface ViewProps {
  title: string;
  name: string;
  onClose: () => void;
}

/** Escape closes a page too, until the page itself has the focus: Back to chat stays in view. */
export function FileView({
  title,
  shown,
  onClose,
}: {
  title: string;
  shown: Viewed;
  onClose: () => void;
}) {
  if (shown.view === "code")
    return (
      <TextView
        title={title}
        text={shown.text}
        address={`data:text/plain;charset=utf-8,${encodeURIComponent(shown.text)}`}
        name="code.txt"
        onClose={onClose}
      />
    );
  const { view, address, name } = shown;
  if (view === "text")
    return <StoredText title={title} address={address} name={name} onClose={onClose} />;
  return (
    <Dialog
      title={title}
      size="full"
      back="Back to chat"
      onClose={onClose}
      actions={<DownloadLink address={address} name={name} label="Download" className={ACTION} />}
    >
      {view === "page" ? (
        <iframe
          src={address}
          title={title}
          sandbox={SANDBOX}
          className="min-h-0 w-full flex-1 bg-paper"
        />
      ) : (
        <img src={address} alt={title} className="min-h-0 w-full flex-1 object-contain p-4" />
      )}
    </Dialog>
  );
}
