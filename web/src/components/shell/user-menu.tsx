import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useCallback, useEffect, useRef, useState } from "react";

import { sessionQuery } from "@/api/queries";
import type { components } from "@/api/schema";
import { Icon } from "@/components/icons";
import { InviteDialog } from "@/components/shell/invite-dialog";
import { Menu, MenuGroupTitle, MenuItem, MenuSeparator } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import type { IconName } from "@/lib/icons";
import { currentDemo } from "@/lib/demo";
import { LOGIN_PATH, PRIVACY_PATH, signOut } from "@/lib/session";
import { openShortcutsHelp } from "@/lib/shortcuts";
import { setThemeChoice, useThemeChoice, type ThemeChoice } from "@/lib/theme";
import { cn } from "@/lib/utils";

// The header's user menu: the avatar at the top right opens who is signed in, Admin (a factory admin's only, the local
// `fact dev` session's too: `SessionOut.factory_admin`) with Invite someone under it (when the factory can invite:
// `SessionOut.can_invite`), the theme (Light, Dark or System), the keyboard shortcuts, the
// privacy notice and Sign out.
// Its entries are lists, so one more (a user's own settings, say) is one more line.

type Session = components["schemas"]["SessionOut"];

interface MenuEntry {
  label: string;
  icon: IconName;
  kbd?: string;
  onSelect: () => void;
}

const SHORTCUTS: MenuEntry[] = [
  { label: "Keyboard shortcuts", icon: "shortcuts", kbd: "?", onSelect: openShortcutsHelp },
];

/**
 * The menu's groups after the theme: Sign out, or for a visitor not signed in (a public project's page), Sign in, back
 * here; none in the demo, which has no sign-in (lib/demo.ts).
 */
function groups(signedOut: boolean): MenuEntry[][] {
  const session: MenuEntry = signedOut
    ? {
        label: "Sign in",
        icon: "user",
        onSelect: () => {
          const back = `${window.location.pathname}${window.location.search}`;
          window.location.assign(
            `${LOGIN_PATH}?${new URLSearchParams({ redirect: back }).toString()}`,
          );
        },
      }
    : { label: "Sign out", icon: "signOut", onSelect: () => void signOut() };
  const privacy: MenuEntry = {
    label: "Privacy",
    icon: "privacy",
    onSelect: () => {
      window.location.assign(PRIVACY_PATH);
    },
  };
  return currentDemo() ? [[...SHORTCUTS, privacy]] : [[...SHORTCUTS, privacy], [session]];
}

/** Who the session is, as the menu names them: a local `fact dev` session has no account. */
function describe(
  session: Session | undefined,
  signedOut = false,
): { name: string; detail: string; local: boolean } {
  if (signedOut) return { name: "Not signed in", detail: "Public view, read only", local: true };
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

const THEMES: { choice: ThemeChoice; label: string; icon: IconName }[] = [
  { choice: "light", label: "Light", icon: "themeLight" },
  { choice: "dark", label: "Dark", icon: "themeDark" },
  { choice: "system", label: "System", icon: "themeSystem" },
];

/** The theme choice: Light, Dark or System (the system's setting), the current one ticked. It stays open. */
function ThemeChoices() {
  const current = useThemeChoice();
  return (
    <div role="group" aria-label="Theme" className="flex flex-col gap-0.5">
      <MenuGroupTitle>Theme</MenuGroupTitle>
      {THEMES.map((theme) => (
        <MenuItem
          key={theme.choice}
          icon={theme.icon}
          checked={theme.choice === current}
          onClick={() => {
            setThemeChoice(theme.choice);
          }}
        >
          {theme.label}
        </MenuItem>
      ))}
    </div>
  );
}

/** A group of entries, after a separator; each closes the menu, then does its thing. */
function EntryGroup({ entries, onClose }: { entries: MenuEntry[]; onClose: () => void }) {
  return (
    <div role="group" className="flex flex-col gap-0.5">
      <MenuSeparator />
      {entries.map((entry) => (
        <MenuItem
          key={entry.label}
          icon={entry.icon}
          kbd={entry.kbd}
          onClick={() => {
            onClose();
            entry.onSelect();
          }}
        >
          {entry.label}
        </MenuItem>
      ))}
    </div>
  );
}

/** The avatar button at the header's top right and the menu it opens. */
export function UserMenu() {
  const [open, setOpen] = useState(false);
  const [inviting, setInviting] = useState(false);
  // a visitor of a public project is not signed in: the API refuses the session (401), so there is no retry
  const { data: session, isError: signedOut } = useQuery({ ...sessionQuery, retry: false });
  const close = useCallback(() => {
    setOpen(false);
  }, []);
  const who = describe(session, signedOut);
  const navigate = useNavigate();
  const admin: MenuEntry = {
    label: "Admin",
    icon: "admin",
    onSelect: () => void navigate({ to: "/admin/pools" }),
  };
  const invite: MenuEntry = {
    label: "Invite someone",
    icon: "mail",
    onSelect: () => {
      setInviting(true);
    },
  };
  const menu = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (open) menu.current?.querySelector<HTMLElement>('[role^="menuitem"]')?.focus();
  }, [open]);
  const popover = (
    <Popover
      open={open}
      onClose={close}
      align="end"
      rootClassName="shrink-0"
      className="mt-2 w-66 p-0"
      trigger={
        <button
          type="button"
          aria-haspopup="menu"
          aria-expanded={open}
          aria-label={`Account menu, ${who.name}`}
          onClick={() => {
            setOpen(!open);
          }}
          className={cn(
            "grid size-8 place-items-center rounded-full ring-2 ring-paper-raised outline-none focus-visible:ring-sage",
            open && "ring-sage",
          )}
        >
          <Avatar session={session} size="size-8" />
        </button>
      }
    >
      <div ref={menu}>
        <Menu label="Account" onTab={close}>
          <div className="flex items-center gap-2 p-2">
            <Avatar session={session} size="size-9" />
            <div className="min-w-0">
              <div className="truncate font-semibold">{who.name}</div>
              <div className="truncate text-xs text-ink-muted">{who.detail}</div>
            </div>
          </div>
          {session?.factory_admin && !signedOut && (
            <EntryGroup entries={session.can_invite ? [admin, invite] : [admin]} onClose={close} />
          )}
          <MenuSeparator />
          <ThemeChoices />
          {groups(signedOut).map((group) => (
            <EntryGroup key={group[0]?.label} entries={group} onClose={close} />
          ))}
        </Menu>
      </div>
    </Popover>
  );
  return (
    <>
      {popover}
      {inviting && (
        <InviteDialog
          onClose={() => {
            setInviting(false);
          }}
        />
      )}
    </>
  );
}
