import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useSearch } from "@tanstack/react-router";
import { useEffect } from "react";

import type { Schemas } from "@/api/client";
import { editQuery, useDiscardEdit, useStartEdit } from "@/api/edit-queries";
import { LIMITS } from "@/api/limits";
import { isSaid, useStartedChat } from "@/api/started-chats";
import { taskQuery } from "@/api/task-queries";
import { AI_EDIT } from "@/components/agent-prompt/default-messages";
import { ChatPage } from "@/components/plan/chat-page";
import type { Rest } from "@/components/plan/chat-source";
import { PrLink } from "@/components/plan/pr-card";
import { ErrorState, Loading } from "@/components/states";
import { EDIT_CHAT } from "@/lib/chats";
import { asSearch, filterOf } from "@/lib/chats-search";
import { PAGE_CLASSES } from "@/lib/page";
import { cn } from "@/lib/utils";

// AI edit's chat (docs/spec/ui-chats.md, AI edit), opened beside the Chats list on the page of every chat (`ChatPage`):
// the project's current edit (`GET /projects/{project}/edit`), or at a task's address that task's edit, the current one
// or one that ended. Its workflow ends in a PR of `.fact/` alone. Every link to it is `/projects/<project>/chats/edit`,
// which needs no task key. AI edit, Fix with AI and the others start it with the click; opened by its link, or once
// discarded, it starts nothing and the default message is in the field. The navigation's `message` (`HistoryState`) is
// what such a button asked while an edit was already going: in the field, editable, for the person to send.

type Edit = Schemas["CurrentEdit"];

function Crumbs({ project, edit }: { project: string; edit: Edit }) {
  return (
    <>
      <Link
        to="/projects/$project/settings"
        params={{ project }}
        className="text-sage-ink hover:underline"
      >
        Settings
      </Link>
      {" / AI edit"}
      {edit.pr && (
        <>
          {" · "}
          <PrLink pr={edit.pr} />
        </>
      )}
    </>
  );
}

/** Where the edit stands once no run of it goes. */
function restOf(edit: Edit): Rest | undefined {
  switch (edit.state) {
    case "draft":
      return "draft";
    case "open_pr":
      return "in_review";
    case "ended":
      return edit.pr ? "committed" : "afresh"; // with no PR it was discarded
    default:
      return undefined;
  }
}

function Editing({
  project,
  edit,
  message,
  onSent,
  onStarted,
}: {
  project: string;
  edit: Edit;
  message: string | undefined;
  onSent: () => void;
  onStarted: (key: string) => void;
}) {
  const started = useStartedChat(edit.key);
  const start = useStartEdit(project);
  const discard = useDiscardEdit(project);
  // the edit's first message is its task's body, not in the conversation
  const task = useQuery({ ...taskQuery(project, edit.key ?? ""), enabled: edit.key != null }).data;
  const body = task?.body ?? (started?.isTaskBody ? started.message : undefined);
  return (
    <ChatPage
      source={{
        project,
        about: { subject: "nothing" },
        taskKey: edit.key ?? "",
        title: `Edit .fact/ of ${project}`,
        crumbs: <Crumbs project={project} edit={edit} />,
        opening: body ? { body, author: task?.body_author ?? undefined } : undefined,
        runId: edit.run_id ?? undefined,
        runStatus: edit.state === "running" ? "running" : "finished",
        started,
        handed: message,
        onSent,
        offers: false,
        ends: () => "fact_pr",
        pr: edit.pr ?? undefined,
        discard: {
          go: (onDone) => {
            discard.mutate(undefined, { onSuccess: onDone });
          },
          isPending: discard.isPending,
          error: discard.error,
        },
        rest: () => restOf(edit),
        restart: {
          send: ({ text, answers, files }, onRefused) => {
            start.mutate(
              { message: text, answers, files },
              {
                onSuccess: ({ key }) => {
                  onStarted(key);
                },
                onError: onRefused,
              },
            );
          },
          isPending: start.isPending,
          error: start.error,
          // a message continuing an open PR is its run's instructions, whose limit is lower
          max: edit.state === "open_pr" ? LIMITS.RunStart.instructions : LIMITS.EditIn.message,
          prepares: () => ({ chat: "edit" }),
          first: AI_EDIT,
        },
      }}
    />
  );
}

/** The project's current edit, loaded: its session (`Editing`), else its loading or error state. */
function EditSession({
  project,
  chatKey,
  message,
  onSent,
  onStarted,
}: {
  project: string;
  /** The edit's task; none at `chats/edit`, the project's current edit. */
  chatKey: string | undefined;
  message: string | undefined;
  /** Something was sent from the field: the message handed over is used up. */
  onSent: () => void;
  onStarted: (key: string) => void;
}) {
  const edit = useQuery(editQuery(project, chatKey));
  const started = useStartedChat(chatKey);
  // one just started here shows at once, its session taking the edit once read
  const shown: Edit | undefined =
    edit.data ??
    (chatKey !== undefined && isSaid(started)
      ? { state: "running", key: chatKey, run_id: started.runId }
      : undefined);
  return (
    <>
      {!shown && edit.isPending && <Loading label="Loading the edit session…" size="page" />}
      {edit.isError && (
        <div className={cn("py-6", PAGE_CLASSES.wide)}>
          <ErrorState
            message={`Could not load ${project}'s AI edit`}
            error={edit.error}
            onRetry={() => void edit.refetch()}
          />
        </div>
      )}
      {shown && (
        <Editing
          project={project}
          edit={shown}
          message={message}
          onSent={onSent}
          onStarted={onStarted}
        />
      )}
    </>
  );
}

/**
 * An AI edit's chat, opened beside the Chats list: the project's current edit (one at a time per project). At
 * `chats/edit` it has no task yet, or goes to its task's own address, the message to prefill with it.
 */
export function EditChat({ project, chatKey }: { project: string; chatKey: string }) {
  const search = useSearch({ strict: false });
  // only this value: reading the whole location would render, so redirect, again on every navigation
  const message = useLocation({ select: ({ state }) => state.message });
  const navigate = useNavigate();
  const edit = useQuery(editQuery(project)).data;
  const going = edit && edit.state !== "none" ? edit.key : undefined;
  const moveTo = chatKey === EDIT_CHAT ? going : undefined;
  const filter = filterOf(search);
  // an effect on its values, not `Navigate`, which goes again on every render while the navigation is pending
  useEffect(() => {
    if (!moveTo) return;
    void navigate({
      to: "/projects/$project/chats/$key",
      params: { project, key: moveTo },
      search: asSearch(filter),
      state: true,
      replace: true,
    });
  }, [project, moveTo, filter, navigate]);
  // without the navigation's `message`: once sent, the history entry forgets it, so no field takes it again
  const goTo = (key: string) =>
    void navigate({
      to: "/projects/$project/chats/$key",
      params: { project, key },
      search: asSearch(filter),
      replace: true,
    });
  return (
    <EditSession
      project={project}
      chatKey={chatKey === EDIT_CHAT ? undefined : chatKey}
      message={message}
      onSent={() => {
        if (message !== undefined) goTo(chatKey);
      }}
      onStarted={goTo}
    />
  );
}
