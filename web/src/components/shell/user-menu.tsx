import { useQuery } from "@tanstack/react-query";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";

import { sessionQuery } from "@/api/queries";
import type { components } from "@/api/schema";
import { Icon } from "@/components/icons";
import type { IconName } from "@/lib/icons";
import { signOut } from "@/lib/session";
import { openShortcutsHelp } from "@/lib/shortcuts";
import { cn } from "@/lib/utils";

// The header's user menu: the avatar at the top right opens who is signed in, the keyboard shortcuts and Sign out.
// Its entries are lists, so one more (a user's own settings, say) is one more line.

type Session = components["schemas"]["SessionOut"];

interface MenuEntry {
  label: string;
  icon: IconName;
  kbd?: string;
  onSelect: () => void;
}

const GROUPS: MenuEntry[][] = [
  [{ label: "Keyboard shortcuts", icon: "shortcuts", kbd: "?", onSelect: openShortcutsHelp }],
  [{ label: "Sign out", icon: "signOut", onSelect: () => void signOut() }],
];

const itemClass =
  "flex w-full items-center gap-2.5 rounded-sm px-2.5 py-1.5 text-left text-ink outline-none hover:bg-accent focus-visible:bg-accent";

/** Who the session is, as the menu names them: a local `fact dev` session has no account. */
function describe(session: Session | undefined): { name: string; detail: string; local: boolean } {
  const name = session?.name ?? session?.email;
  if (!name) return { name: "Local session", detail: "fact dev on this machine", local: true };
  if (session?.provider === "github")
    return { name, detail: "Signed in with GitHub", local: false };
  if (session?.email && session.email !== name)
    return { name, detail: session.email, local: false };
  return { name, detail: "Signed in with an email link", local: false };
}

function initials(name: string): string {
  const words = name
    .replace(/@.*/, "")
    .split(/[\s._-]+/)
    .filter(Boolean);
  return words
    .slice(0, 2)
    .map((word) => word[0]?.toUpperCase() ?? "")
    .join("");
}

function Avatar({ session, size }: { session: Session | undefined; size: string }) {
  const [broken, setBroken] = useState(false);
  const who = describe(session);
  const box = cn(
    "grid shrink-0 place-items-center overflow-hidden rounded-full font-semibold",
    size,
  );
  if (session?.avatar_url && !broken) {
    const onError = () => {
      setBroken(true);
    };
    return <img src={session.avatar_url} alt="" onError={onError} className={box} />;
  }
  if (who.local) {
    return (
      <span className={cn(box, "bg-paper-sunken text-ink")}>
        <Icon name="user" className="size-1/2 text-ink" />
      </span>
    );
  }
  return (
    <span className={cn(box, "bg-sage-ink text-xs text-paper-raised")}>{initials(who.name)}</span>
  );
}

/** Arrow keys, Home and End move through the menu's items; Tab leaves it closed. */
function moveFocus(event: ReactKeyboardEvent<HTMLDivElement>, close: () => void) {
  const items = [...event.currentTarget.querySelectorAll<HTMLElement>('[role="menuitem"]')];
  const at = items.indexOf(document.activeElement as HTMLElement);
  const next: Record<string, number> = {
    ArrowDown: (at + 1) % items.length,
    ArrowUp: (at - 1 + items.length) % items.length,
    Home: 0,
    End: items.length - 1,
  };
  if (event.key === "Tab") close();
  if (!(event.key in next)) return;
  event.preventDefault();
  items[next[event.key] ?? 0]?.focus();
}

/** Escape and a click outside close the menu; Escape gives the focus back to the avatar. */
function useDismiss(open: boolean, close: (refocus: boolean) => void) {
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    root.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
    const onPointer = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) close(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close(true);
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, close]);
  return root;
}

function Entry({ entry, close }: { entry: MenuEntry; close: () => void }) {
  const content = (
    <>
      <Icon name={entry.icon} className="text-ink-muted" />
      {entry.label}
      {entry.kbd && (
        <kbd className="ml-auto rounded-sm border px-1.5 font-mono text-xs text-ink-muted">
          {entry.kbd}
        </kbd>
      )}
    </>
  );
  const select = () => {
    close();
    entry.onSelect();
  };
  return (
    <button type="button" role="menuitem" tabIndex={-1} className={itemClass} onClick={select}>
      {content}
    </button>
  );
}

/** The avatar button at the header's top right and the menu it opens. */
export function UserMenu() {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const { data: session } = useQuery(sessionQuery);
  const close = useCallback((refocus = false) => {
    setOpen(false);
    if (refocus) button.current?.focus();
  }, []);
  const root = useDismiss(open, close);
  const who = describe(session);
  const toggle = () => {
    setOpen(!open);
  };
  return (
    <div ref={root} className="relative shrink-0">
      <button
        ref={button}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Account menu, ${who.name}`}
        onClick={toggle}
        className={cn(
          "grid size-8 place-items-center rounded-full ring-2 ring-paper-raised outline-none focus-visible:ring-sage",
          open && "ring-sage",
        )}
      >
        <Avatar session={session} size="size-8" />
      </button>
      {open && (
        <div
          role="menu"
          aria-label="Account"
          onKeyDown={(event) => {
            moveFocus(event, close);
          }}
          className="shadow-md absolute top-full right-0 z-20 mt-2 flex w-66 max-w-[calc(100vw-2rem)] flex-col rounded-md border bg-popover p-1 text-sm"
        >
          <div className="flex items-center gap-2.5 p-2.5">
            <Avatar session={session} size="size-9" />
            <div className="min-w-0">
              <div className="truncate font-semibold">{who.name}</div>
              <div className="truncate text-xs text-ink-muted">{who.detail}</div>
            </div>
          </div>
          {GROUPS.map((group) => (
            <div key={group[0]?.label} role="group" className="mt-1 border-t pt-1">
              {group.map((entry) => (
                <Entry key={entry.label} entry={entry} close={close} />
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
