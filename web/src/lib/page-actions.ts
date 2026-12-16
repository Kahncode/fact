import { useEffect, useRef, useSyncExternalStore } from "react";

// The actions of what is open (docs/spec/11-ui-and-notifications.md, Keyboard and search): a page registers the
// actions it offers while they apply (Add instruction on a run's page), each with the very function its own button
// calls, and the header's search-and-command box lists them. One path: the box never acts on its own.
//
// Never register a dangerous action here: nothing that starts work (Run now, Mark ready), stops it (Stop) or answers a
// gate (Approve, Decline), even behind a form. A stray Enter in the box must never do harm; those stay on their buttons.
// The one exception is New task on the Tasks tab: it only opens an empty form, and nothing starts until the person sends it.

export interface PageAction {
  /** Unique among the registered actions, such as `run:add-instruction`. */
  id: string;
  label: string;
  /** What it acts on, such as the task's key. */
  detail?: string | undefined;
  run: () => void;
}

let registered: readonly PageAction[] = [];
const listeners = new Set<() => void>();

function changed() {
  for (const listener of listeners) listener();
}

/** Adds actions to the registry; the function it returns takes them out. */
export function registerPageActions(actions: readonly PageAction[]): () => void {
  registered = [...registered, ...actions];
  changed();
  return () => {
    registered = registered.filter((action) => !actions.includes(action));
    changed();
  };
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** The actions the open page offers now, in the order registered. */
export function usePageActionList(): readonly PageAction[] {
  return useSyncExternalStore(subscribe, () => registered);
}

/**
 * Registers `actions` while the component is mounted. List only the actions that apply now; each `run` always sees the
 * latest render, and the registry changes only when an id, a label or a detail does.
 */
export function usePageActions(actions: readonly PageAction[]) {
  const latest = useRef(actions);
  useEffect(() => {
    latest.current = actions;
  });
  const signature = actions
    .map((action) => `${action.id}\t${action.label}\t${action.detail ?? ""}`)
    .join("\n");
  useEffect(() => {
    if (!signature) return;
    return registerPageActions(
      latest.current.map((action, index) => ({
        id: action.id,
        label: action.label,
        detail: action.detail,
        run: () => {
          latest.current[index]?.run();
        },
      })),
    );
  }, [signature]);
}
