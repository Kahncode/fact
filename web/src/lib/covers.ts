import { useRouter, type RouterHistory } from "@tanstack/react-router";
import { useEffect, useRef } from "react";

// What covers the page (a dialog, a bottom sheet, a file full screen) and Back (docs/as-built/web-app.md, Back closes
// what covers the page): each one open has an entry of its own in the browser's history, over the page's, so the
// browser's or the phone's Back closes it and the page stays. Closed any other way, its entry goes too.
//
// The router never hears of these entries: they are written past it, and a move between them and their page is stopped
// before its listener. It would otherwise load the page again and scroll it to its top. An entry is its page's state,
// the router's key included, with `covers`: how many cover the page there.

interface Cover {
  close: () => void;
}

/** How long a step back may take. A page shown full screen may have added entries of its own, which take a step each. */
const STEP_MS = 300;
const MAX_STEPS = 10;

interface EntryState {
  __TSR_key?: string;
  covers?: number;
}

function entry(): EntryState {
  return (window.history.state ?? {}) as EntryState;
}

function depth(): number {
  return entry().covers ?? 0;
}

class Covers {
  private open: readonly Cover[] = [];
  /** Steps back being taken; none else is until they end. */
  private going: Promise<void> | undefined;
  private arrived: (() => void) | undefined;
  /** The page is about to change: no entry is added over the one it leaves. */
  private leaving = false;
  private unblock: (() => void) | undefined;

  constructor(private readonly history: RouterHistory) {
    window.addEventListener("popstate", this.onPop, { capture: true });
    history.subscribe(({ action }) => {
      if (action.type !== "PUSH" && action.type !== "REPLACE") return;
      this.leaving = false;
      this.settleSoon(); // what is still open covers the new entry
    });
    this.settleSoon(); // a page reloaded while covered starts on an entry whose cover is gone
  }

  add(cover: Cover): () => void {
    this.open = [...this.open, cover];
    this.settleSoon();
    return () => {
      this.open = this.open.filter((each) => each !== cover);
      this.settleSoon();
    };
  }

  /** Whether the browser is on the page the router shows: not with a history kept in memory (a component's test). */
  private onPage(): boolean {
    const key = entry().__TSR_key;
    return key !== undefined && key === this.history.location.state.__TSR_key;
  }

  /** Once what closes and opens together has: a dialog opened from a sheet takes over its entry. */
  private settleSoon() {
    queueMicrotask(() => {
      this.settle();
    });
  }

  /** As many entries over the page as there are covers. */
  private settle() {
    if (this.going || this.leaving || !this.onPage()) return;
    while (depth() < this.open.length) this.push();
    if (depth() > this.open.length)
      void this.backTo(this.open.length).then((there) => {
        if (there) this.settle();
      });
    if (depth() > 0) this.block();
  }

  private push() {
    const state = { ...entry(), covers: depth() + 1 };
    // not `window.history.pushState`, which the router replaced with its own
    History.prototype.pushState.call(window.history, state, "");
  }

  /** A navigation leaves from the page's own entry, so none of a cover's stays between the two pages. */
  private block() {
    this.unblock ??= this.history.block({
      blockerFn: async ({ action }) => {
        if (action !== "PUSH" && action !== "REPLACE") return false;
        this.leaving = true;
        await this.going;
        await this.backTo(0);
        this.unblock?.();
        this.unblock = undefined;
        return false;
      },
      enableBeforeUnload: false,
    });
  }

  /** Step back until `count` entries cover the page; false when the browser did not get there. */
  private async backTo(count: number): Promise<boolean> {
    this.going = this.stepBack(count);
    await this.going;
    this.going = undefined;
    return depth() <= count;
  }

  private async stepBack(count: number) {
    for (let step = 0; step < MAX_STEPS && depth() > count; step += 1) {
      await new Promise<void>((resolve) => {
        const timer = setTimeout(resolve, STEP_MS);
        this.arrived = () => {
          clearTimeout(timer);
          resolve();
        };
        window.history.go(count - depth());
      });
      this.arrived = undefined;
    }
  }

  private readonly onPop = (event: PopStateEvent) => {
    const here = this.onPage();
    // a page reloaded while covered: the router knows only the cover's entry, and has to hear of the page's
    if (here && !this.history.location.state.covers) event.stopImmediatePropagation();
    if (here && this.arrived) {
      this.arrived();
      return;
    }
    const left = here ? depth() : 0;
    const closed = this.open.slice(left).reverse();
    this.open = this.open.slice(0, left);
    for (const cover of closed) cover.close();
    this.settleSoon(); // Forward, onto the entry of a cover closed since
  };
}

const known = new WeakMap<RouterHistory, Covers>();

/** The covers of the page `history` shows. The app's router asks for them at its start, for a page reloaded covered. */
export function coversOf(history: RouterHistory): Covers {
  const covers = known.get(history) ?? new Covers(history);
  known.set(history, covers);
  return covers;
}

/** While `open`, what the component shows covers the page: Back calls `onClose` and leaves the page as it is. */
export function useCover(open: boolean, onClose: () => void) {
  // outside a router (a component's test) there is no history to add to
  const history = (useRouter({ warn: false }) as { history: RouterHistory } | undefined)?.history;
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    if (!open || !history) return undefined;
    return coversOf(history).add({
      close: () => {
        close.current();
      },
    });
  }, [open, history]);
}
