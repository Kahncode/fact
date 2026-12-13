import { useEffect, useRef, useState, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { FilterChip } from "@/components/ui/filter-chip";
import { Menu, MenuItem } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { StatusDot } from "@/components/ui/status-dot";
import type { StreamState } from "@/lib/output-stream";

// What the log and the transcript share: the bar above them (live badge, follow toggle, download; for a transcript
// Download is a menu: Transcript, fact's events, and Raw transcript, the harness's own output for debugging) and the
// state shown before any output arrived.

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
  const entries = [
    { label: "Transcript", href: download },
    { label: "Raw transcript", href: raw },
  ];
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
          {entries.map((entry) => (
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

export function OutputToolbar({
  state,
  follow,
  onFollowChange,
  download,
  raw,
  children,
}: {
  state: StreamState;
  follow: boolean;
  onFollowChange: (follow: boolean) => void;
  download: string;
  raw?: string | undefined;
  children?: ReactNode;
}) {
  const live = state === "live" || state === "connecting";
  return (
    <div className="flex flex-wrap items-center gap-2">
      {children}
      <span className="flex-1" />
      {live && (
        <>
          <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
            <StatusDot status="running" size={8} pulse />
            Live
          </span>
          <FilterChip
            pressed={follow}
            onClick={() => {
              onFollowChange(!follow);
            }}
          >
            Follow
          </FilterChip>
        </>
      )}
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
