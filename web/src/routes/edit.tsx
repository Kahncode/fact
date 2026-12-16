import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { editQuery } from "@/api/edit-queries";
import { useCommitPlan } from "@/api/planning-queries";
import { EditChanges, EditEnded, EditGuide, PrLink } from "@/components/plan/edit-parts";
import { CommitButton } from "@/components/plan/session-actions";
import { SessionMain, SessionView } from "@/components/plan/session-view";
import { useSession } from "@/components/plan/use-session";
import { ErrorState, Loading } from "@/components/states";
import { PAGE_CLASSES } from "@/lib/page";
import { latestChanges } from "@/lib/plan-changes";
import { openPrWhy } from "@/lib/session-outputs";
import { SessionVariantContext } from "@/lib/session-variant";
import { cn } from "@/lib/utils";

// AI edit's page (docs/spec/11-ui-and-notifications.md, AI edit), `/projects/<project>/edit`: the session page's AI edit
// variant (`SessionView`, shared with planning's), on the project's current edit (`GET /projects/{project}/edit`).
// Its panel is the `.fact/` diff of the session's work branch, and its commit Open PR, off until the last `fact-check`
// passed; once the PR is open the page links it. Settings' AI edit starts or continues the edit, then opens this page,
// where the agent speaks first. `?message=` (Fix with AI, the deprecation notice) prefills the first message, editable,
// and nothing starts before Send.

type Edit = Schemas["CurrentEdit"];

/** How often a going session's run and conversation are read again: no stream hint follows the factory's run. */
const POLL_MS = 3_000;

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
  onStarted,
}: {
  project: string;
  edit: Edit;
  message: string | undefined;
  onStarted: () => void;
}) {
  const model = useSession(
    edit.run_id ?? undefined,
    edit.state === "running" ? "running" : "finished",
    POLL_MS,
  );
  const { run, live, waiting, stale } = model;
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
      guide={<EditGuide session={live} ready={ready} refused={commit.error} />}
      placeholder={ready ? "Ask for another change…" : "Answer the agent…"}
      sendPrimary={!ready}
      discardKey=""
      empty="The agent reads .fact/ and speaks first, or answers the message you send."
      commit={
        <CommitButton
          why={why}
          count={undefined}
          pending={commit.isPending}
          onOpen={() => {
            commit.mutate();
          }}
        />
      }
      ended={
        <EditEnded
          project={project}
          edit={edit}
          run={run}
          message={message}
          onStarted={onStarted}
        />
      }
      panel={
        <EditChanges
          changes={changes}
          committed={run?.outcome === "succeeded"}
          live={model.going ? live?.state === "thinking" : undefined}
        />
      }
    />
  );
}

/** The project's current edit, loaded: its session (`Editing`), else its loading or error state. */
function EditSession({
  project,
  message,
  onStarted,
}: {
  project: string;
  message: string | undefined;
  onStarted: () => void;
}) {
  const edit = useQuery(editQuery(project));
  return (
    <>
      {edit.isPending && <Loading label="Loading the edit session…" size="page" />}
      {edit.isError && (
        <div className={cn("py-6", PAGE_CLASSES.wide)}>
          <ErrorState
            message={`Could not load ${project}'s AI edit: ${edit.error.message}`}
            onRetry={() => void edit.refetch()}
          />
        </div>
      )}
      {edit.data && (
        <Editing
          // a new run is a new session: its composer and its reads start afresh
          key={edit.data.run_id ?? "none"}
          project={project}
          edit={edit.data}
          message={message}
          onStarted={onStarted}
        />
      )}
    </>
  );
}

export function EditPage({
  project,
  message,
  onStarted,
}: {
  project: string;
  /** The first message to prefill, from the page's address. */
  message: string | undefined;
  /** The edit started or continued: the message is sent, the address forgets it. */
  onStarted: () => void;
}) {
  return (
    <SessionMain variant="edit">
      <EditSession project={project} message={message} onStarted={onStarted} />
    </SessionMain>
  );
}

/** An AI edit's chat, opened beside the Chats list: the project's current edit (one at a time per project). */
export function EditChat({ project }: { project: string }) {
  return (
    <SessionVariantContext value="edit">
      <EditSession project={project} message={undefined} onStarted={() => undefined} />
    </SessionVariantContext>
  );
}
