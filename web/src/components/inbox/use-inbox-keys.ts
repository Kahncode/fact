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
    const actions: Record<string, (() => void) | undefined> = {
      j: () => {
        setCursor(move(order, at, 1));
      },
      k: () => {
        setCursor(move(order, at, -1));
      },
      Enter: () => {
        const item = order[at];
        if (item) {
          open(item);
        }
      },
      a: () => {
        decide("approve");
      },
      x: () => {
        decide("reject");
      },
      e: resolve,
      Escape: close,
    };
    const action = actions[event.key];
    if (action) {
      event.preventDefault();
      action();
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
