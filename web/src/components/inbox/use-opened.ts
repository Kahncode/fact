import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { notificationQuery, runQuery } from "@/api/queries";
import { useInboxActions, type Decision } from "@/components/inbox/actions";
import { gateOf, type Notification } from "@/components/inbox/model";

/** Mark the opened item read once, when it is opened unread by one who may (read is the item's, for everyone). */
function useMarkRead(
  opened: Notification | undefined,
  writes: boolean,
  markRead: (id: number) => void,
) {
  const id = opened?.id;
  const unread = opened?.read_at === null;
  useEffect(() => {
    if (id !== undefined && unread && writes) {
      markRead(id);
    }
  }, [id, unread, writes, markRead]);
}

export interface OpenedScope {
  /** The inbox's project: an item outside the list is read under it (a project read, a public view's too). */
  project?: string | undefined;
  /** Whether the viewer may act on `item`: answer it, and mark it read. A reader only looks. */
  writes: (item: Notification) => boolean;
}

/**
 * The opened item (`selected`) and what can be done with it. It stays shown once it leaves the list (once read, an
 * informational item resolves) until another is opened; its note is cleared when another is opened. One the list does not
 * hold is read by its id, so `?item=<id>` opens it whatever the filter.
 */
export function useOpened(
  items: readonly Notification[],
  selected: number | undefined,
  onSelect: (id: number | undefined) => void,
  { project, writes }: OpenedScope,
) {
  const [kept, keep] = useState<Notification>();
  const listed =
    items.find((item) => item.id === selected) ?? (kept?.id === selected ? kept : undefined);
  // An item outside the shown list (another filter's, another project's, or opened from a desktop notification)
  // is read on its own.
  const single = useQuery({
    ...notificationQuery(selected ?? 0, project),
    enabled: selected !== undefined && listed === undefined,
  });
  const opened = listed ?? (single.data?.id === selected ? single.data : undefined);
  const [note, setNote] = useState("");
  const [noteFor, setNoteFor] = useState(selected);
  if (noteFor !== selected) {
    setNoteFor(selected);
    setNote("");
  }
  const { answer, markRead } = useInboxActions();
  const run = useQuery({ ...runQuery(opened?.run_id ?? ""), enabled: Boolean(opened?.run_id) });
  const writable = opened !== undefined && writes(opened);
  useMarkRead(opened, writable, markRead);

  const open = (item: Notification) => {
    keep(item);
    answer.reset();
    onSelect(item.id);
  };
  const gateId = opened ? gateOf(opened) : undefined;
  // an open gate: what Approve and Reject answer
  const decidable = Boolean(opened?.run_id && gateId && opened.resolved_at === null && writable);
  const decide = (decision: Decision) => {
    if (!opened?.run_id || !gateId || !decidable) {
      return;
    }
    const closePane = () => {
      onSelect(undefined);
    };
    answer.mutate({ runId: opened.run_id, gateId, decision, note }, { onSuccess: closePane });
  };
  const error = answer.error?.message;
  return {
    opened,
    run: run.data,
    note,
    setNote,
    open,
    decide,
    decidable,
    answering: answer.isPending ? answer.variables.decision : undefined,
    error,
  };
}
