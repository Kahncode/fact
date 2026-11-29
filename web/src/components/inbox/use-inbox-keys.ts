import { useEffect, useEffectEvent } from "react";

import type { Decision } from "@/components/inbox/actions";
import type { Notification } from "@/components/inbox/model";
import { isShortcut } from "@/lib/keys";

interface Keys {
  order: readonly Notification[];
  cursor: number | undefined;
  setCursor: (id: number | undefined) => void;
  open: (item: Notification) => void;
  decide: (decision: Decision) => void;
  resolve: () => void;
  close: () => void;
}

/** Whether the key press lands on a control of its own (a button, a link), whose Enter is its own action. */
function onControl(target: EventTarget | null): boolean {
  return (
    target instanceof Element &&
    target.closest("a[href], button, summary, [role=button], [role=link], [role=menuitem]") !== null
  );
}

function move(order: readonly Notification[], at: number, step: number) {
  return order[Math.min(Math.max(at + step, 0), order.length - 1)]?.id;
}

/** The inbox's shortcuts: `j`/`k` move, Enter opens, `a` approves, `x` rejects, `e` resolves, Escape closes. */
export function useInboxKeys({ order, cursor, setCursor, open, decide, resolve, close }: Keys) {
  const onKey = useEffectEvent((event: KeyboardEvent) => {
    if (!isShortcut(event)) {
      return;
    }
    const at = order.findIndex((item) => item.id === cursor);
    // Each action says whether it acted, so a key it leaves alone keeps its default.
    const actions: Record<string, (() => boolean) | undefined> = {
      j: () => {
        setCursor(move(order, at, 1));
        return true;
      },
      k: () => {
        setCursor(move(order, at, -1));
        return true;
      },
      Enter: () => {
        const item = order[at];
        if (!item || onControl(event.target)) {
          return false; // a focused button or link answers Enter itself
        }
        open(item);
        return true;
      },
      a: () => {
        decide("approve");
        return true;
      },
      x: () => {
        decide("reject");
        return true;
      },
      e: () => {
        resolve();
        return true;
      },
      Escape: () => {
        close();
        return true;
      },
    };
    if (actions[event.key]?.()) {
      event.preventDefault();
    }
  });
  useEffect(() => {
    const listener = (event: KeyboardEvent) => {
      onKey(event);
    };
    document.addEventListener("keydown", listener);
    return () => {
      document.removeEventListener("keydown", listener);
    };
  }, []);
}
