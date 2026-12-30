import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useSearch } from "@tanstack/react-router";
import { useEffect } from "react";

import type { Schemas } from "@/api/client";
import { editQuery, useSendingEdit } from "@/api/edit-queries";
import { useCommitPlan } from "@/api/planning-queries";
import { isSaid, useStartedChat } from "@/api/started-chats";
import { taskQuery } from "@/api/task-queries";
import { EditChanges, EditEnded, EditPrCard, PrLink } from "@/components/plan/edit-parts";
import { prEnded, startsAfresh } from "@/components/plan/edit-state";
import { CommitButton } from "@/components/plan/session-actions";
import { SessionView } from "@/components/plan/session-view";
import { useSession, type SessionModel } from "@/components/plan/use-session";
import { ErrorState, Loading } from "@/components/states";
import { EDIT_CHAT } from "@/lib/chats";
import { asSearch, filterOf } from "@/lib/chats-search";
import { PAGE_CLASSES } from "@/lib/page";
import { latestChanges } from "@/lib/plan-changes";
import { openPrWhy } from "@/lib/session-outputs";
import { SessionVariantContext } from "@/lib/session-variant";
import { cn } from "@/lib/utils";

// AI edit's chat (docs/spec/ui-chats.md, AI edit), opened beside the Chats list: the session page's AI edit variant
// (`SessionView`, shared with planning's), on the project's current edit (`GET /projects/{project}/edit`), or at a
// task's address on that task's edit, the current one or one that ended. Its panel is the `.fact/` diff of the
// session's work branch, and its commit Open PR, off until `.fact/` is valid; once the PR is open the conversation ends
// with its card, Review PR the page's main action, until it merged or closed. Every link to it is `/projects/<project>/chats/edit`, which needs no task key.
// AI edit, Fix with AI and the others start it with the click; opened by its link, or once discarded, it starts nothing
// and the default message is in the field. The navigation's `message` (`HistoryState`) is what such a button asked while
// an edit was already going: in the field, editable, for the person to send.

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
  const session = useSession(
    project,
    edit.run_id ?? undefined,
    edit.state === "running" ? "running" : "finished",
    false,
    started,
    message,
  );
  const sending = useSendingEdit(project);
  // the first message of an edit with no run yet: in the conversation while it starts
  const first = edit.run_id == null ? sending : undefined;
  const model: SessionModel = {
    ...session,
    pending: first
      ? [{ text: first.message, answers: [], files: first.files ?? [], after: 0 }]
      : session.pending,
    state: first ? "answering" : session.state,
    onSend: (text) => {
      onSent();
      session.onSend(text);
    },
    onAnswer: (answers) => {
      onSent();
      session.onAnswer(answers);
    },
  };
  const { run, live, waiting, stale } = model;
  // the edit's first message is its task's body, not in the conversation
  const task = useQuery({ ...taskQuery(project, edit.key ?? ""), enabled: edit.key != null }).data;
  const body = task?.body ?? (started?.isTaskBody ? started.message : undefined);
  const commit = useCommitPlan(model.runId);
  const changes = latestChanges(run);
  const why = openPrWhy(live, stale);
  const ready = waiting && why === undefined;
  return (
    <SessionView
      project={project}
      title={`Edit .fact/ of ${project}`}
      crumbs={<Crumbs project={project} edit={edit} />}
      model={model}
      opening={body ? { body, author: task?.body_author ?? undefined } : undefined}
      placeholder={
        live?.state === "committing"
          ? "Ask for a change to this PR…"
          : ready
            ? "Ask for another change…"
            : "Message the agent…"
      }
      sendPrimary={!ready}
      discardKey=""
      actions={{
        onRetry: () => {
          commit.mutate();
        },
        retrying: commit.isPending,
        refused: commit.error?.message,
        keepDone: false,
      }}
      tail={!model.going && <EditPrCard edit={edit} run={run} />}
      endedWord={prEnded(edit)}
      commit={
        <CommitButton
          why={why}
          count={undefined}
          pending={commit.isPending}
          onCommit={() => {
            commit.mutate();
          }}
        />
      }
      ended={
        <EditEnded
          key={startsAfresh(edit) ? "afresh" : "goes on"} // discarded, its field takes the default message
          project={project}
          edit={edit}
          message={message}
          asked={model.asked}
          reading={model.reading}
          onSent={onSent}
          onStarted={onStarted}
        />
      }
      panelCount={changes.length}
      panel={
        <EditChanges
          changes={changes}
          live={model.going ? live?.state === "thinking" : undefined}
        />
      }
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
          // a new run is a new session: its composer and its reads start afresh
          key={shown.run_id ?? "none"}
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
    <SessionVariantContext value="edit">
      <EditSession
        project={project}
        chatKey={chatKey === EDIT_CHAT ? undefined : chatKey}
        message={message}
        onSent={() => {
          if (message !== undefined) goTo(chatKey);
        }}
        onStarted={goTo}
      />
    </SessionVariantContext>
  );
}
