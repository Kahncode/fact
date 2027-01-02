import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";

import { inboxHoldsQuery, placeOf, type InboxRow } from "@/api/inbox-queries";
import { notificationQuery } from "@/api/queries";
import { runQuery } from "@/api/run-queries";
import { useInboxActions, type Decision } from "@/components/inbox/actions";
import { type Notification } from "@/components/inbox/model";
import { usePlanConfirm } from "@/components/needs-you/use-plan-confirm";
import type { InboxControls } from "@/lib/inbox-search";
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
  /** What the list shows: an item it leaves out, but by its search alone, is never opened. */
  controls: InboxControls;
  /** Opens what follows the item with this id, once it is answered. */
  openNext: (id: number) => Promise<void>;
}

/**
 * The item `selected` names, wherever it is: in a loaded row, else read by its id (an older one of its row, on a page
 * not loaded, left out by the search, or named by a link) and shown only when the list has its row (`inboxHoldsQuery`).
 * `loading` while that is not known: under a search, the item stands in for itself meanwhile.
 */
function useSelected(
  rows: readonly InboxRow[],
  selected: number | undefined,
  readHere: Notification | undefined,
  { project, controls }: Pick<OpenedScope, "project" | "controls">,
) {
  const kept = readHere?.id === selected ? readHere : undefined;
  const row = rows[placeOf(rows, selected)];
  const listed = kept ?? (row?.item.id === selected ? row?.item : undefined);
  const alone = selected !== undefined && listed === undefined;
  const single = useQuery({ ...notificationQuery(selected ?? 0, project), enabled: alone });
  const holds = useQuery({
    ...inboxHoldsQuery(project, selected ?? 0, controls),
    enabled: alone && row === undefined,
  });
  const read = alone && single.data?.id === selected ? single.data : undefined;
  const open = read && (read.resolved_at === null || controls.resolved === true);
  const found = listed ?? (open && (row !== undefined || holds.data) ? read : undefined);
  const loading = alone && !found && (single.isFetching || (row === undefined && holds.isFetching));
  const [last, setLast] = useState<Notification>();
  if (found && found !== last) setLast(found);
  return {
    found,
    shown:
      found ?? (loading && controls.q !== undefined && last?.id === selected ? last : undefined),
    loading,
    resolved: read != null && read.resolved_at !== null,
  };
}

/**
 * The opened item (`selected`) and what can be done with it. Only an item the list as filtered has is opened, but for
 * one that resolved as it was read here (an informational item), which stays until another is opened; its note is
 * cleared when another is opened. `hidden` says the selection shows nothing, and `resolved` that it is because it
 * resolved: the inbox then selects another (`useKeptOpen`).
 */
export function useOpened(
  rows: readonly InboxRow[],
  selected: number | undefined,
  onSelect: (id: number | undefined, fromList?: boolean) => void,
  { project, writes, controls, openNext }: OpenedScope,
) {
  // the item that resolved as it was read here, as the read returned it
  const [readHere, setReadHere] = useState<Notification>();
  const item = useSelected(rows, selected, readHere, { project, controls });
  const { found, shown: opened } = item;
  const [note, setNote] = useState("");
  const [stopping, setStopping] = useState(false);
  const [noteFor, setNoteFor] = useState(selected);
  if (noteFor !== selected) {
    setNoteFor(selected);
    setNote("");
    setStopping(false);
  }
  const { answer, markRead } = useInboxActions();
  const { ask, asking, confirm } = usePlanConfirm();
  // an answer on its way opens the next item itself
  const hidden =
    selected !== undefined && opened === undefined && !item.loading && !answer.isPending;
  const resolved = hidden && item.resolved;
  const run = useQuery({ ...runQuery(opened?.run_id ?? ""), enabled: Boolean(opened?.run_id) });
  const writable = found !== undefined && writes(found);
  const onRead = useCallback((item: Notification) => {
    if (item.resolved_at !== null) setReadHere(item);
  }, []);
  useMarkRead(found, writable, markRead, onRead);

  const open = (id: number, fromList = false) => {
    answer.reset();
    onSelect(id, fromList);
  };
  const gateId = opened?.gate_id;
  // an open gate: what its card's buttons and the keys act on
  const decidable = Boolean(opened?.run_id && gateId && opened.resolved_at === null && writable);
  const need = opened?.human_need;
  /** Answer the open gate, as its card's buttons do: with the note, or `said` in its place (an option picked). */
  const decide = (decision: Decision, said = note) => {
    if (!opened?.run_id || !gateId || !decidable || noteTooLong(said)) {
      return;
    }
    if (need === "instruction" && !said.trim()) return; // an answer says something
    const id = opened.id;
    const gate = { runId: opened.run_id, gateId };
    ask(gate, decision, () => {
      answer.mutate(
        { ...gate, decision, note: said.trim() },
        { onSuccess: () => void openNext(id) },
      );
    });
  };
  /** The inbox's keys on the open gate: `a` its card's primary action, `x` its Stop (a choice's second button). */
  const press = (key: "a" | "x") => {
    if (key === "a") {
      decide("approve");
      return;
    }
    if (need) {
      if (decidable && !noteTooLong(note)) setStopping(true); // Stop asks why, as on the run's page
      return;
    }
    decide("reject");
  };
  return {
    opened,
    hidden,
    resolved,
    run: run.data,
    note,
    setNote,
    open,
    decide,
    press,
    decidable,
    stopping,
    setStopping,
    answering: answer.isPending ? answer.variables.decision : asking,
    confirm,
    error: answer.error,
  };
}
