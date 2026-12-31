import { useShortcuts } from "@/lib/shortcuts";

interface Keys {
  /** Moves to the next row, or the one before. */
  step: (by: 1 | -1) => void;
  /** Opens the row `j` and `k` stand on, if any; whether there is one. */
  openCursor: () => boolean;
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

/**
 * The inbox's shortcuts, in the registry under "Inbox": `j`/`k` move, Enter opens, `a` is a gate's primary action
 * (answer, mark done, a choice's first button), `x` opens its Stop (a choice's
 * second button). Nothing
 * dismisses an item: it leaves the inbox once what it asks for is done.
 */
export function useInboxKeys({ step, openCursor, press }: Keys) {
  useShortcuts("Inbox", [
    {
      keys: ["j"],
      label: "Next item",
      run: () => {
        step(1);
      },
    },
    {
      keys: ["k"],
      label: "Previous item",
      run: () => {
        step(-1);
      },
    },
    {
      keys: ["Enter"],
      label: "Open the item",
      run: (event) => {
        if (onControl(event.target)) return false; // a focused button or link answers Enter itself
        return openCursor() ? undefined : false;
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
