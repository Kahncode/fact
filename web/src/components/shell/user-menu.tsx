import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useCallback, useEffect, useRef, useState } from "react";

import { sessionQuery } from "@/api/queries";
import type { components } from "@/api/schema";
import { Icon } from "@/components/icons";
import { InstallApp } from "@/components/shell/install-app";
import { NotifyDevice } from "@/components/shell/notify-device";
import { Menu, MenuGroupTitle, MenuItem, MenuSeparator } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { Sheet } from "@/components/ui/sheet";
import { VersionLabel } from "@/components/shell/version-line";
import type { IconName } from "@/lib/icons";
import { currentDemo } from "@/lib/demo";
import { useNarrow } from "@/lib/narrow";
import { LOGIN_PATH, signOut } from "@/lib/session";
import { openShortcutsHelp } from "@/lib/shortcuts";
import { setThemeChoice, useThemeChoice, type ThemeChoice } from "@/lib/theme";
import { cn } from "@/lib/utils";

// The header's user menu: the avatar at the top right opens who is signed in, API tokens (every signed-in person's,
// not the demo's: `/account/api-tokens`), Admin (a factory admin's only, the local
// `fact dev` session's too: `SessionOut.factory_admin`; inviting a beta-tester is one of its pages), the theme (Light, Dark or System), Install
// fact, Notify this device, the keyboard shortcuts and Sign out.
// Its entries are lists, so one more (a user's own settings, say) is one more line. On a narrow window
// (docs/design/patterns.md, The narrow layout) it opens in a sheet, with fact's version at its foot and no keyboard
// shortcuts.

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
function groups(signedOut: boolean, narrow: boolean): MenuEntry[][] {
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
  const shortcuts = narrow ? [] : [SHORTCUTS];
  return currentDemo() ? shortcuts : [...shortcuts, [session]];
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

/** Who is signed in, the person's own pages, the theme, then Sign out: the menu's rows. */
function AccountMenu({
  session,
  signedOut,
  narrow,
  onClose,
}: {
  session: Session | undefined;
  signedOut: boolean;
  narrow: boolean;
  onClose: () => void;
}) {
  const who = describe(session, signedOut);
  const navigate = useNavigate();
  const admin: MenuEntry = {
    label: "Admin",
    icon: "admin",
    onSelect: () => void navigate({ to: "/admin" }),
  };
  const apiTokens: MenuEntry = {
    label: "API tokens",
    icon: "apiTokens",
    onSelect: () => void navigate({ to: "/account/api-tokens" }),
  };
  // a signed-in person's own: API tokens for everyone, then Admin for a factory admin; none in the demo
  const own =
    signedOut || currentDemo() ? [] : [apiTokens, ...(session?.factory_admin ? [admin] : [])];
  return (
    <Menu label="Account" onTab={narrow ? undefined : onClose}>
      <div className="flex items-center gap-2 p-2">
        <Avatar session={session} size="size-9" />
        <div className="min-w-0">
          <div className="truncate font-semibold">{who.name}</div>
          <div className="truncate text-xs text-ink-muted">{who.detail}</div>
        </div>
      </div>
      {session && own.length > 0 && <EntryGroup entries={own} onClose={onClose} />}
      <MenuSeparator />
      <ThemeChoices />
      <InstallApp onClose={onClose} />
      {session && !currentDemo() && <NotifyDevice />}
      {groups(signedOut, narrow).map((group) => (
        <EntryGroup key={group[0]?.label} entries={group} onClose={onClose} />
      ))}
    </Menu>
  );
}

/** The avatar at the header's top right, which opens the menu: 44 px on a narrow window, for a thumb. */
function AvatarButton({
  session,
  name,
  open,
  narrow,
  onToggle,
}: {
  session: Session | undefined;
  name: string;
  open: boolean;
  narrow: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      aria-haspopup={narrow ? "dialog" : "menu"}
      aria-expanded={open}
      aria-label={`Account menu, ${name}`}
      onClick={onToggle}
      className={cn(
        "grid shrink-0 place-items-center rounded-full ring-2 ring-paper-raised outline-none focus-visible:ring-sage",
        narrow ? "size-11 ring-0 focus-visible:ring-2" : "size-8",
        open && "ring-sage",
      )}
    >
      <Avatar session={session} size="size-8" />
    </button>
  );
}

/** The avatar button at the header's top right and the menu it opens. */
export function UserMenu() {
  const [open, setOpen] = useState(false);
  // a visitor of a public project is not signed in: the API refuses the session (401), so there is no retry
  const { data: session, isError: signedOut } = useQuery({ ...sessionQuery, retry: false });
  const close = useCallback(() => {
    setOpen(false);
  }, []);
  const narrow = useNarrow();
  const who = describe(session, signedOut);
  const menu = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (open && !narrow) menu.current?.querySelector<HTMLElement>('[role^="menuitem"]')?.focus();
  }, [open, narrow]);
  const trigger = (
    <AvatarButton
      session={session}
      name={who.name}
      open={open}
      narrow={narrow}
      onToggle={() => {
        setOpen(!open);
      }}
    />
  );
  const content = (
    <AccountMenu session={session} signedOut={signedOut} narrow={narrow} onClose={close} />
  );
  if (narrow)
    return (
      <>
        {trigger}
        <Sheet open={open} onClose={close} label="Account">
          {content}
          <VersionLabel />
        </Sheet>
      </>
    );
  return (
    <Popover
      open={open}
      onClose={close}
      align="end"
      rootClassName="shrink-0"
      className="mt-2 w-66 p-0"
      trigger={trigger}
    >
      <div ref={menu}>{content}</div>
    </Popover>
  );
}
