import { createContext, useContext, useEffect, useSyncExternalStore } from "react";

// The narrow layout (docs/design/patterns.md, The narrow layout): every window below `lg` (1024 px) takes it. What
// only reshapes a component is CSS (`max-lg:`, `lg:`); what renders another component on a narrow window (a sheet in
// place of a popover, the bottom bar) reads this, so a component never mounts twice and hides one of its copies.

/** Tailwind's `max-lg`: below 64rem. */
export const NARROW_QUERY = "not all and (min-width: 64rem)";

function media(): MediaQueryList | undefined {
  // jsdom has no `matchMedia`: a component test renders the wide layout unless it stubs one
  return typeof window.matchMedia === "function" ? window.matchMedia(NARROW_QUERY) : undefined;
}

function subscribe(onChange: () => void) {
  const list = media();
  list?.addEventListener("change", onChange);
  return () => {
    list?.removeEventListener("change", onChange);
  };
}

/** Whether the window is below `lg`, following it as it resizes. */
export function useNarrow(): boolean {
  return useSyncExternalStore(subscribe, () => media()?.matches ?? false);
}

/** Inside the popup of a chat over the page (`ChatPopup`), about as wide as a phone on a wide window. */
export const InPopupContext = createContext(false);

/**
 * Whether a chat takes the narrow layout: on a narrow window, and in the popup. What opens from it (a menu, a sheet)
 * still follows the window (`useNarrow`).
 */
export function useNarrowChat(): boolean {
  const inPopup = useContext(InPopupContext);
  return useNarrow() || inPopup;
}

/** Inside a sheet of actions (`MoreActions`): every `Button` is one of its rows. */
export const SheetRowsContext = createContext(false);

/**
 * Where an action of a sheet of actions shows its error (`OutsideSheet`): beside the `⋯` button, in the header, since
 * the sheet closes on the pick and stays mounted hidden.
 */
export const SheetErrorsContext = createContext<HTMLElement | null>(null);

/** Inside a page's sidebar on a narrow window: a `SideNav` is one button opening its items in a sheet. */
export const SideNavInSheetContext = createContext(false);

/**
 * Where a list puts its Filters button (`FiltersSheet`): beside the button of the page's view, else beside its title.
 * null while that place is not mounted yet; undefined outside a narrow `Page`, where the button stays in place.
 */
export const NarrowToolbarContext = createContext<HTMLElement | null | undefined>(undefined);

/** The list a detail page goes back to: its name and its route (a list of `routeTree`'s, with its parameters). */
export interface BackTo {
  label: string;
  to: string;
  params?: Record<string, string> | undefined;
  /** What stays in the address when Back clears an `inPlace` detail opened from a link (Insights' `?workflow=`, the Inbox's filters). */
  search?: Record<string, string | number | boolean> | undefined;
  /**
   * The detail shows at the address of what it opened from, in its search (the Inbox's `?item=`, a run's `?step=`,
   * Insights' `?stage=`):
   * Back clears the search (but `search`), or goes to the history's previous entry when that is it (`HistoryState.listBehind`).
   */
  inPlace?: boolean | undefined;
  /** The detail was opened over another page (`HistoryState.over`): Back returns to that page, not to the list. */
  overPage?: boolean | undefined;
}

/**
 * What a page tells the narrow layout's frame: `back`, it is a detail page and the list it goes back to (Back takes
 * the logo's place, the list's name the switcher's); `line`, what shows under that name ("3 of 7"); `title`, the
 * page's own title in the list's name's place (an open step, an open chat), with a chat's `state` and `cost` after the
 * line; `bottomBar: false` hides the bottom bar (an open chat, an open step); `newChat` puts New chat in the header (an
 * open chat).
 */
export interface NarrowFrame {
  back?: BackTo | undefined;
  line?: string | undefined;
  title?: string | undefined;
  state?: string | undefined;
  cost?: string | undefined;
  bottomBar?: boolean | undefined;
  newChat?: boolean | undefined;
}

/** The shell's setter of the open page's frame (`useNarrowFrame`); nothing outside the shell. */
export const NarrowFrameContext = createContext<(frame: NarrowFrame | null) => void>(
  () => undefined,
);

/** Declares the open page's frame for as long as it is mounted. */
export function useNarrowFrame(frame: NarrowFrame) {
  const set = useContext(NarrowFrameContext);
  // the frame is plain data: compared as its text, so a new object of the same frame changes nothing
  const key = JSON.stringify(frame);
  useEffect(() => {
    set(JSON.parse(key) as NarrowFrame);
    return () => {
      set(null);
    };
  }, [set, key]);
}

// Where each list was left, so Back restores it as it was: the search of every path visited, and the path before the
// open one. A cache of this tab's own navigation: losing it (a reload) only loses the search a list had.
const searches = new Map<string, string>();
let previousPath: string | undefined;
let currentPath: string | undefined;

/** Called by the shell on every navigation. */
export function rememberLocation(pathname: string, search: string) {
  searches.set(pathname, search);
  if (pathname === currentPath) return;
  previousPath = currentPath;
  currentPath = pathname;
}

/**
 * How Back reaches the list at `pathname`: the history's previous entry when it is that list (its scroll comes
 * back too), else the list's address with the search it was left with.
 */
export function backTarget(pathname: string): { historyBack: true } | { href: string } {
  if (previousPath === pathname) return { historyBack: true };
  return { href: `${pathname}${searches.get(pathname) ?? ""}` };
}
