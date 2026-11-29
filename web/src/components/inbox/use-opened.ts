import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { runQuery } from "@/api/queries";
import { useInboxActions, type Decision } from "@/components/inbox/actions";
import { gateOf, type Notification } from "@/components/inbox/model";

/** Mark the opened item read once, when it is opened unread. */
function useMarkRead(opened: Notification | undefined, markRead: (id: number) => void) {
  const id = opened?.id;
  const unread = opened?.read_at === null;
  useEffect(() => {
    if (id !== undefined && unread) {
      markRead(id);
    }
  }, [id, unread, markRead]);
}

/**
 * The opened item (`selected`) and what can be done with it. It stays shown once it leaves the list (resolved by
 * hand, for its Undo) until another is opened; its note is cleared when another is opened.
 */
export function useOpened(
  items: readonly Notification[],
  selected: number | undefined,
  onSelect: (id: number | undefined) => void,
) {
  const [kept, keep] = useState<Notification>();
  const opened =
    items.find((item) => item.id === selected) ?? (kept?.id === selected ? kept : undefined);
  const [note, setNote] = useState("");
  const [noteFor, setNoteFor] = useState(selected);
  if (noteFor !== selected) {
    setNoteFor(selected);
    setNote("");
  }
  const { mark, answer, markRead } = useInboxActions();
  const run = useQuery({ ...runQuery(opened?.run_id ?? ""), enabled: Boolean(opened?.run_id) });
  useMarkRead(opened, markRead);

  const open = (item: Notification) => {
    keep(item);
    answer.reset();
    mark.reset();
    onSelect(item.id);
  };
  const decide = (decision: Decision) => {
    const gateId = opened ? gateOf(opened) : undefined;
    if (!opened?.run_id || !gateId || opened.resolved_at !== null) {
      return;
    }
    const closePane = () => {
      onSelect(undefined);
    };
    answer.mutate({ runId: opened.run_id, gateId, decision, note }, { onSuccess: closePane });
  };
  const setResolved = (resolved: boolean) => {
    if (opened) {
      mark.mutate(
        { id: opened.id, action: resolved ? "resolve" : "unresolve" },
        { onSuccess: keep },
      );
    }
  };
  const error = answer.error?.message ?? mark.error?.message;
  return {
    opened,
    run: run.data,
    note,
    setNote,
    open,
    decide,
    setResolved,
    answering: answer.isPending,
    error,
  };
}
