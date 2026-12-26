import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { chatsQuery } from "@/api/chat-queries";
import { problemsToFixQuery, projectsQuery } from "@/api/queries";
import { CodeSpans } from "@/components/code-spans";
import { CHAT_STATES, chatId, isYourTurn, sortChats, type Chat } from "@/components/chats/model";
import { useOpenNotifications } from "@/components/home/home-data";
import { InboxNeedsRow, NeedsRow } from "@/components/home/needs-row";
import { HOME_SHOWN, HomeSection } from "@/components/home/section";
import {
  groupRows,
  NOTIFICATION_TYPE_ICONS,
  othersOf,
  sortRows,
  type ProblemRow,
} from "@/components/inbox/model";
import { IconTile } from "@/components/inbox/notification-type-icon";
import { ProblemTile, PROJECT_PROBLEM } from "@/components/inbox/problem-rows";
import { useInboxTasks } from "@/components/inbox/use-inbox-tasks";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Surface } from "@/components/ui/surface";

// The user home's Needs you (docs/spec/ui-home.md, The user home): the first few (`HOME_SHOWN`) of what waits on the
// person across projects: a row for each project with a problem to fix, the inbox's rows by priority, then the chats
// whose turn it is, newest first; then how many more of each there are. A row opens its project, its item in Home's
// Inbox, or its chat; none has a button.

function ChatNeedsRow({ chat }: { chat: Chat }) {
  const label = CHAT_STATES[chat.state].word;
  return (
    <NeedsRow
      link={{ to: "/chats", search: { project: chat.project, key: chat.key } }}
      icon={
        <IconTile icon="ai" tone={NOTIFICATION_TYPE_ICONS.chat_open?.tone ?? ""} label={label} />
      }
      title={chat.title}
      label={label}
      ask={chat.last_message}
      project={chat.project}
      at={chat.last_at}
      unread={chat.unread}
    />
  );
}

function ProblemNeedsRow({ problem }: { problem: ProblemRow }) {
  return (
    <NeedsRow
      link={{ to: "/projects/$project", params: { project: problem.project } }}
      icon={<ProblemTile problem={problem} />}
      title={<CodeSpans text={problem.headline} />}
      label={PROJECT_PROBLEM}
      ask={othersOf(problem)}
      project={problem.project}
      at={problem.since}
      unread
    />
  );
}

const MORE = "text-xs text-sage-ink hover:underline";

/** "2 more in Inbox", "2 chats are your turn": what the list leaves out, each opening the page that has it. */
function LeftOut({
  items,
  chats,
  chatShown,
}: {
  items: number;
  chats: number;
  chatShown: boolean;
}) {
  if (items <= 0 && chats <= 0) return null;
  const more = chatShown ? "more " : "";
  return (
    <p className="flex flex-wrap gap-x-3 gap-y-1 px-3 pt-1 pb-1.5">
      {items > 0 && (
        <Link to="/inbox" className={MORE}>
          {items} more in Inbox
        </Link>
      )}
      {chats > 0 && (
        <Link to="/chats" search={{ filter: "your_turn" }} className={MORE}>
          {chats === 1
            ? `1 ${more}chat is your turn`
            : `${String(chats)} ${more}chats are your turn`}
        </Link>
      )}
    </p>
  );
}

export function OverviewNeedsYou() {
  const list = useOpenNotifications(undefined);
  const problems = useQuery(problemsToFixQuery);
  const chats = useQuery(chatsQuery(undefined));
  const projects = useQuery(projectsQuery);
  const open = groupRows(list.data ?? []);
  const taskOf = useInboxTasks(open);
  const rows = sortRows(open, "priority", taskOf);
  const turns = sortChats((chats.data ?? []).filter(isYourTurn));
  const toFix = problems.data ?? [];
  const shownProblems = toFix.slice(0, HOME_SHOWN);
  const shownRows = rows.slice(0, HOME_SHOWN - shownProblems.length);
  const shownChats = turns.slice(0, HOME_SHOWN - shownProblems.length - shownRows.length);
  const reads = [problems, list, chats];
  const loaded = reads.every((read) => read.data !== undefined);
  const count = toFix.length + rows.length + turns.length;
  return (
    <HomeSection
      id="home-needs-you"
      title="Needs you"
      count={loaded ? count : undefined}
      link={{ to: "/inbox" }}
    >
      {reads.some((read) => read.isPending) && count === 0 && (
        <Loading label="Loading the inbox…" />
      )}
      {problems.isError && (
        <ErrorState
          message="Could not load the projects' problems"
          error={problems.error}
          onRetry={() => void problems.refetch()}
        />
      )}
      {list.isError && (
        <ErrorState
          message="Could not load the inbox"
          error={list.error}
          onRetry={() => void list.refetch()}
        />
      )}
      {chats.isError && (
        <ErrorState
          message="Could not load the chats"
          error={chats.error}
          onRetry={() => void chats.refetch()}
        />
      )}
      {loaded && count === 0 && (
        <Empty title="Nothing in your inbox" sketch="coffee" size="small" />
      )}
      {count > 0 && (
        <Surface padding="none" className="flex flex-col p-1 max-lg:p-0">
          <ul aria-label="Needs you" className="flex flex-col max-lg:divide-y">
            {shownProblems.map((problem) => (
              <ProblemNeedsRow key={problem.project} problem={problem} />
            ))}
            {shownRows.map((row) => (
              <InboxNeedsRow
                key={row.key}
                row={row}
                task={taskOf(row)}
                project={
                  projects.data?.find((known) => known.id === row.items[0]?.project_id)?.name
                }
                linkTo={(item) => ({ to: "/inbox", search: { item } })}
              />
            ))}
            {shownChats.map((chat) => (
              <ChatNeedsRow key={chatId(chat)} chat={chat} />
            ))}
          </ul>
          <LeftOut
            items={toFix.length + rows.length - shownProblems.length - shownRows.length}
            chats={turns.length - shownChats.length}
            chatShown={shownChats.length > 0}
          />
        </Surface>
      )}
    </HomeSection>
  );
}
