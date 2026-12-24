import { useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { Icon } from "@/components/icons";
import { OutputBarContext } from "@/components/output/output-bar";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Menu, MenuItem } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { SHEET_ROW, Sheet } from "@/components/ui/sheet";
import { StatusDot } from "@/components/ui/status-dot";
import { useNarrow } from "@/lib/narrow";
import type { StreamState } from "@/lib/output-stream";

// What the log and the transcript share: the bar above them (live badge, download; for a transcript Download is a
// menu: Transcript, fact's events, and Raw transcript, the harness's own output for debugging) and the state shown
// before any output arrived.

/** A transcript's two files: fact's events and the harness's own output. */
function transcriptFiles(download: string, raw: string) {
  return [
    { label: "Transcript", href: download },
    { label: "Raw transcript", href: raw },
  ];
}

/** A transcript's Download: a menu of fact's events and the harness's own output. */
function DownloadMenu({ download, raw }: { download: string; raw: string }) {
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (open) menu.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
  }, [open]);
  const close = () => {
    setOpen(false);
  };
  return (
    <Popover
      open={open}
      onClose={close}
      align="end"
      className="w-48 p-0"
      trigger={
        <Button
          variant="secondary"
          size="sm"
          aria-haspopup="menu"
          aria-expanded={open}
          onClick={() => {
            setOpen(!open);
          }}
        >
          <Icon name="download" />
          Download
        </Button>
      }
    >
      <div ref={menu}>
        <Menu label="Download" onTab={close}>
          {transcriptFiles(download, raw).map((entry) => (
            <MenuItem key={entry.label} asChild onClick={close}>
              <a href={entry.href} download>
                <Icon name="download" className="text-ink-muted" />
                {entry.label}
              </a>
            </MenuItem>
          ))}
        </Menu>
      </div>
    </Popover>
  );
}

function LiveBadge() {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
      <StatusDot status="running" size={8} pulse />
      Live
    </span>
  );
}

interface ToolbarProps {
  state: StreamState;
  download: string;
  raw?: string | undefined;
  /** The output's search field (`SearchBox`), and what empties it as a narrow window hides it. */
  search: ReactNode;
  onSearchClosed: () => void;
  /** The session's usage so far (a transcript's). */
  usage?: ReactNode;
  children?: ReactNode;
}

/** A narrow window's Download: the file, or a sheet of a transcript's two with its usage so far. */
function NarrowDownload({
  download,
  raw,
  usage,
}: Pick<ToolbarProps, "download" | "raw" | "usage">) {
  const [open, setOpen] = useState(false);
  if (!raw)
    return (
      <Button variant="secondary" size="icon" className="size-11" asChild>
        <a href={download} download aria-label="Download">
          <Icon name="download" />
        </a>
      </Button>
    );
  const close = () => {
    setOpen(false);
  };
  return (
    <>
      <Button
        variant="secondary"
        size="icon"
        className="size-11"
        aria-label="More"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => {
          setOpen(true);
        }}
      >
        <Icon name="actions" />
      </Button>
      <Sheet open={open} onClose={close} label="More">
        {transcriptFiles(download, raw).map((entry) => (
          <a key={entry.label} href={entry.href} download className={SHEET_ROW} onClick={close}>
            <Icon name="download" className="text-ink-muted" />
            Download the {entry.label.toLowerCase()}
          </a>
        ))}
        {usage && <div className="px-3 py-2">{usage}</div>}
      </Sheet>
    </>
  );
}

/**
 * The bar on a narrow window: Search and Download as icons beside the tabs' button (`OutputBarContext`), the search
 * field on a row of its own once Search opened it.
 */
function NarrowToolbar({ state, search, onSearchClosed, ...files }: ToolbarProps) {
  const bar = useContext(OutputBarContext);
  const [searching, setSearching] = useState(false);
  return (
    <>
      {bar &&
        createPortal(
          <>
            {isLive(state) && <LiveBadge />}
            <Button
              variant="secondary"
              size="icon"
              className="size-11 aria-expanded:bg-sage-soft"
              aria-label="Search"
              aria-expanded={searching}
              onClick={() => {
                if (searching) onSearchClosed();
                setSearching(!searching);
              }}
            >
              <Icon name="search" />
            </Button>
            <NarrowDownload {...files} />
          </>,
          bar,
        )}
      {searching && <div className="flex shrink-0 items-center gap-2">{search}</div>}
    </>
  );
}

function isLive(state: StreamState): boolean {
  return state === "live" || state === "connecting";
}

export function OutputToolbar(props: ToolbarProps) {
  const { state, download, raw, search, usage, children } = props;
  if (useNarrow()) return <NarrowToolbar {...props} />;
  return (
    <div className="flex flex-wrap items-center gap-2">
      {search}
      {children}
      {usage}
      <span className="flex-1" />
      {isLive(state) && <LiveBadge />}
      {raw ? (
        <DownloadMenu download={download} raw={raw} />
      ) : (
        <Button variant="secondary" size="sm" asChild>
          <a href={download} download>
            <Icon name="download" />
            Download
          </a>
        </Button>
      )}
    </div>
  );
}

export function StreamNote({
  state,
  empty,
  what,
}: {
  state: StreamState;
  empty: boolean;
  what: string;
}) {
  if (state === "error") return <ErrorState message={`Could not read the ${what}.`} />;
  if (!empty) return null;
  if (state === "connecting") return <Loading label={`Loading the ${what}…`} />;
  if (state === "ended") return <p className="py-4 text-sm text-muted-foreground">No {what}.</p>;
  return <p className="py-4 text-sm text-muted-foreground">Waiting for output…</p>;
}
