import type { Notification } from "@/components/inbox/model";
import { useShortcuts } from "@/lib/shortcuts";

interface Keys {
  order: readonly Notification[];
  cursor: number | undefined;
  setCursor: (id: number | undefined) => void;
  open: (item: Notification) => void;
  /** The open item's `a` and `x` (`useOpened`'s `press`). */
  press: (key: "a" | "x") => void;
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

/**
 * The inbox's shortcuts, in the registry under "Inbox": `j`/`k` move, Enter opens, `a` is a gate's primary action
 * (answer, mark done, a choice's first button, Open PR, onboarding's Connect a runner), `x` opens its Stop (a choice's
 * second button; nothing on onboarding's connect gate). Nothing
 * dismisses an item: it leaves the inbox once what it asks for is done.
 */
export function useInboxKeys({ order, cursor, setCursor, open, press }: Keys) {
  const at = order.findIndex((item) => item.id === cursor);
  useShortcuts("Inbox", [
    {
      keys: ["j"],
      label: "Next item",
      run: () => {
        setCursor(move(order, at, 1));
      },
    },
    {
      keys: ["k"],
      label: "Previous item",
      run: () => {
        setCursor(move(order, at, -1));
      },
    },
    {
      keys: ["Enter"],
      label: "Open the item",
      run: (event) => {
        const item = order[at];
        if (!item || onControl(event.target)) return false; // a focused button or link answers Enter itself
        open(item);
      },
    },
    {
      keys: ["a"],
      label: "Answer, or the card's first action",
      run: () => {
        press("a");
      },
    },
    {
      keys: ["x"],
      label: "Stop the run",
      run: () => {
        press("x");
      },
    },
  ]);
}
