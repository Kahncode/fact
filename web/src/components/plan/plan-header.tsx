import { Link } from "@tanstack/react-router";
import { use, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { CHAT_STATES } from "@/components/chats/model";
import { ChatTitle } from "@/components/plan/chat-title";
import { StatusChip, Tag } from "@/components/ui/chip";
import { useChatHead } from "@/lib/chat-head";
import type { ChatState, ChatWord } from "@/lib/chat-state";
import { ShowProjectContext } from "@/lib/chats";
import { formatUsd } from "@/lib/format";
import { useNarrowChat } from "@/lib/narrow";

// The session page's header (docs/spec/ui-chats.md, What goes where): where it is (a task's planning, a
// gate's), the title on one line (`ChatTitle`), the chat's state in its row's words (`CHAT_STATES`) or how it ended, its cost and turns,
// and no action: every action is docked beside Send. It says its head to the Chats view (`useChatHead`), whose list
// follows it at every width. On a narrow window the shell's header says the title, state and cost, and the rest is one
// line that scrolls with the conversation.

type Run = Schemas["RunDetail"];
type Session = Schemas["SessionStatus"];

const NOT_STARTED: ChatWord = { status: "queued", word: "Not started" };

/** A task's planning: Tasks / its key (New task before its first message). */
export function TaskCrumbs({ project, taskKey }: { project: string; taskKey: string | undefined }) {
  return (
    <>
      <Link
        to="/projects/$project/tasks"
        params={{ project }}
        className="text-sage-ink hover:underline"
      >
        Tasks
      </Link>
      {" / "}
      {taskKey ? (
        <Link
          to="/projects/$project/tasks/$key"
          params={{ project, key: taskKey }}
          className="font-mono text-sage-ink hover:underline"
        >
          {taskKey}
        </Link>
      ) : (
        <span>New task</span>
      )}
    </>
  );
}

export function PlanHeader({
  project,
  title,
  crumbs,
  run,
  session,
  started = false,
  state,
  ended: settled,
}: {
  project: string;
  title: string;
  /** Where the page is: `TaskCrumbs` on planning's. */
  crumbs: ReactNode;
  run: Run | undefined;
  session: Session | undefined;
  /** The chat has a run: before its first message it has none. */
  started?: boolean;
  /** The chat's state; none before it starts, and until it is read. */
  state?: ChatState | undefined;
  /** How the chat was settled (`endedWord`); none while it goes on, waits as a draft or has its PR in review. */
  ended?: ChatWord | undefined;
}) {
  const showProject = use(ShowProjectContext);
  const said = settled ?? (state ? CHAT_STATES[state] : started ? undefined : NOT_STARTED);
  const narrow = useNarrowChat();
  const turns = session && `${String(session.turns)} turn${session.turns === 1 ? "" : "s"}`;
  const cost = run && `${formatUsd(run.cost_usd)}${run.cost_unknown_steps > 0 ? " +?" : ""}`;
  const paused = state === "paused" ? run?.paused : undefined;
  useChatHead({ title, said, state, paused, ended: settled !== undefined, cost });
  const runLink = run && (
    <>
      {" · "}
      <Link
        to="/projects/$project/runs/$runId"
        params={{ project, runId: run.id }}
        className="text-sage-ink hover:underline"
      >
        Run
      </Link>
    </>
  );
  if (narrow)
    return (
      <nav aria-label="Breadcrumb" className="text-xs wrap-anywhere text-muted-foreground">
        {crumbs}
        {turns && <span className="font-mono tabular-nums"> · {turns}</span>}
        {runLink}
      </nav>
    );
  return (
    <header className="flex flex-wrap items-start gap-4">
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <nav aria-label="Breadcrumb" className="text-xs text-muted-foreground">
          {showProject && (
            <>
              <Tag muted>{project}</Tag>{" "}
            </>
          )}
          {crumbs}
        </nav>
        <ChatTitle title={title} />
        <p aria-label="Session" className="text-xs text-muted-foreground">
          <span className="font-mono tabular-nums">
            {[turns, cost].filter(Boolean).join(" · ")}
          </span>
          {runLink}
        </p>
      </div>
      <span role="status">
        {said && (
          <StatusChip status={said.status} pulse={said.pulse === true}>
            {said.word}
          </StatusChip>
        )}
      </span>
    </header>
  );
}
