import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useCallback, useEffect, useState } from "react";

import { notificationQuery, runQuery } from "@/api/queries";
import { useInboxActions, type Decision } from "@/components/inbox/actions";
import { gateOf, type Notification } from "@/components/inbox/model";
import { noteTooLong } from "@/lib/gate-note";

/** Mark the opened item read once, when it is opened unread by one who may (read is the item's, for everyone). */
function useMarkRead(
  opened: Notification | undefined,
  writes: boolean,
  markRead: (id: number, onRead?: (item: Notification) => void) => void,
  onRead: (item: Notification) => void,
) {
  const id = opened?.id;
  const unread = opened?.read_at === null;
  useEffect(() => {
    if (id !== undefined && unread && writes) {
      markRead(id, onRead);
    }
  }, [id, unread, writes, markRead, onRead]);
}

export interface OpenedScope {
  /** The inbox's project: an item outside the list is read under it (a project read, a public view's too). */
  project?: string | undefined;
  /** Whether the viewer may act on `item`: answer it, and mark it read. A reader only looks. */
  writes: (item: Notification) => boolean;
  /** Whether the list as filtered shows the item: one it does not is never opened. */
  shown: (id: number) => boolean;
  /** What to open once the item with this id is answered: the next one in the list, else none. */
  next: (id: number) => number | undefined;
}

/**
 * The opened item (`selected`) and what can be done with it. Only an item the list as filtered shows is opened, but
 * for one that resolved as it was read here (an informational item), which stays until another is opened; its note
 * is cleared when another is opened. One the list does not hold (`?item=<id>`, another project's) is read by its id
 * and opened only while it is open. `hidden` says the selection shows nothing: the inbox then selects another.
 */
export function useOpened(
  items: readonly Notification[],
  selected: number | undefined,
  onSelect: (id: number | undefined) => void,
  { project, writes, shown, next }: OpenedScope,
) {
  // the item that resolved as it was read here, as the read returned it
  const [readHere, setReadHere] = useState<Notification>();
  const keptRead = readHere?.id === selected ? readHere : undefined;
  const inList = items.find((item) => item.id === selected);
  const listed = keptRead ?? (inList && shown(inList.id) ? inList : undefined);
  // An item outside the shown list (another filter's, another project's, or opened from a desktop notification)
  // is read on its own.
  const single = useQuery({
    ...notificationQuery(selected ?? 0, project),
    enabled: selected !== undefined && inList === undefined && keptRead === undefined,
  });
  // only while the list does not hold it: once it does, its filter decides (an earlier read stays cached)
  const alone =
    inList === undefined &&
    single.data &&
    single.data.id === selected &&
    single.data.resolved_at === null
      ? single.data
      : undefined;
  const opened = listed ?? alone;
  const loading = selected !== undefined && inList === undefined && single.isPending;
  const hidden = selected !== undefined && opened === undefined && !loading;
  const [note, setNote] = useState("");
  const [stopping, setStopping] = useState(false);
  const [noteFor, setNoteFor] = useState(selected);
  if (noteFor !== selected) {
    setNoteFor(selected);
    setNote("");
    setStopping(false);
  }
  const { answer, markRead } = useInboxActions();
  const navigate = useNavigate();
  const run = useQuery({ ...runQuery(opened?.run_id ?? ""), enabled: Boolean(opened?.run_id) });
  const writable = opened !== undefined && writes(opened);
  const onRead = useCallback((item: Notification) => {
    if (item.resolved_at !== null) setReadHere(item);
  }, []);
  useMarkRead(opened, writable, markRead, onRead);

  const open = (item: Notification) => {
    answer.reset();
    onSelect(item.id);
  };
  const gateId = opened ? gateOf(opened) : undefined;
  // an open gate: what its card's buttons and the keys act on
  const decidable = Boolean(opened?.run_id && gateId && opened.resolved_at === null && writable);
  const need = opened?.human_need;
  const card = opened?.card;
  /** Answer the open gate, as its card's buttons do. */
  const decide = (decision: Decision) => {
    if (!opened?.run_id || !gateId || !decidable || noteTooLong(note)) {
      return;
    }
    if (need === "instruction" && !note.trim()) return; // an answer says something
    if (card === "review" && decision === "reject" && !note.trim()) return; // Request changes says what
    const id = opened.id;
    const openNext = () => {
      onSelect(next(id));
    };
    answer.mutate(
      { runId: opened.run_id, gateId, decision, note: note.trim() },
      { onSuccess: openNext },
    );
  };
  /**
   * The inbox's keys on the open gate: `a` its card's primary action, `x` its Stop (a choice's second button). On
   * onboarding's connect gate `a` opens the project's onboarding view and `x` does nothing.
   */
  const press = (key: "a" | "x") => {
    if (card === "connect") {
      if (key === "a" && opened?.subject && gateId && opened.resolved_at === null) {
        void navigate({ to: "/projects/$project/onboarding", params: { project: opened.subject } });
      }
      return;
    }
    if (key === "a") {
      decide("approve");
      return;
    }
    if (need || card === "review") {
      if (decidable && !noteTooLong(note)) setStopping(true); // Stop asks why, as on the run's page
      return;
    }
    decide("reject");
  };
  const error = answer.error?.message;
  return {
    opened,
    hidden,
    run: run.data,
    note,
    setNote,
    open,
    decide,
    press,
    decidable,
    stopping,
    setStopping,
    answering: answer.isPending ? answer.variables.decision : undefined,
    error,
  };
}
