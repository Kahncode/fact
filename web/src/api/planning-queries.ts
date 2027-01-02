import { queryOptions, useMutation, useQueryClient, type QueryClient } from "@tanstack/react-query";

import { chatAboutQuery } from "@/api/chat-queries";
import { fileIds, type SentFile } from "@/api/chat-uploads";
import { api, type Schemas } from "@/api/client";
import { gateChatQuery } from "@/api/gate-chat-queries";
import { answered } from "@/api/refusal";
import { resultsChatQuery, type ResultsAbout } from "@/api/results-chat-queries";
import { keepStart } from "@/api/started-chats";
import { useRefetchTasks } from "@/api/task-queries";
import { gateOfChatKey } from "@/lib/chats";
import type { AboutRef } from "@/lib/page-about";
import type { Proposal } from "@/lib/proposal";
import { SESSION_POLL_MS } from "@/lib/refresh-times";
import type { QuestionAnswer } from "@/lib/chat-questions";
import { useWhileMounted } from "@/lib/while-mounted";
import { runsKey } from "@/api/runs-key";

// The planning view's reads and actions (docs/spec/planning-sessions.md, The planner): the interactive step's state
// (the conversation is `conversation-queries.ts`), New task and Plan (Continue), and the person's actions in the session (Send, edit the
// proposal, Commit plan, Pause) and Discard of a draft. Every key starts with `runs`, so its run's hint on the stream
// refetches them: a message recorded in the conversation sends one. While a turn, an Apply or a commit runs, or the last
// turn is saved, the session is polled too: its phase sends no hint.

/** The step's state, last reply, output and what the last Apply wrote; only while its run goes. */
export function sessionQuery(runId: string, active: boolean) {
  return queryOptions({
    queryKey: runsKey("session", runId),
    queryFn: () =>
      answered(
        api.GET("/api/v1/runs/{run_id}/session", {
          params: { path: { run_id: runId } },
        }),
      ),
    enabled: active,
    retry: false,
    refetchInterval: ({ state: { data } }) =>
      active && (data?.state !== "waiting" || data.saving) ? SESSION_POLL_MS : false,
  });
}

function useRefetchRuns() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: ["runs"] });
}

export interface NewChatMessage {
  message: string;
  files?: readonly SentFile[] | undefined;
  /** The model picker's pick, else the step's default. */
  choice?: string | undefined;
  /** The results it is on, a chat of theirs. */
  results?: ResultsAbout | undefined;
  /** What the chat was opened on, a page's. */
  about?: AboutRef | undefined;
}

export function postSession(
  project: string,
  { message, choice, files, results, about }: NewChatMessage,
) {
  return answered(
    api.POST("/api/v1/projects/{project}/planning-sessions", {
      params: { path: { project } },
      body: {
        message,
        choice: choice ?? null,
        files: fileIds(files),
        results: results ? { subject: results.subject, name: results.name } : null,
        about: about ?? null,
      },
    }),
  );
}

export interface PlanMessage {
  key: string;
  message?: string;
  /** Instead of a message, the answers to what the draft's agent asked. */
  answers?: QuestionAnswer[];
  files?: readonly SentFile[] | undefined;
  /** The model picker's pick, else the draft's own. */
  choice?: string | undefined;
}

export function postPlan(
  project: string,
  { key, message = "", answers, choice, files }: PlanMessage,
) {
  return answered(
    api.POST("/api/v1/projects/{project}/tasks/{key}/plan", {
      params: { path: { project, key } },
      body: { message, answers: answers ?? [], choice: choice ?? null, files: fileIds(files) },
    }),
  );
}

/**
 * Keep what a message to the task's chat started: the message, and the run in what the page of a gate's chat or of one
 * on results reads, so it shows at once.
 */
export function keepPlan(
  client: QueryClient,
  project: string,
  { key, run }: Schemas["PlanningStarted"],
  { message, files }: Pick<PlanMessage, "message" | "files">,
) {
  const runId = run.run_id;
  keepStart(client, key, runId, message, files);
  const gate = gateOfChatKey(key);
  if (gate)
    client.setQueryData(
      gateChatQuery(gate.runId, gate.gateId).queryKey,
      (chat) => chat && { ...chat, run_id: runId, running: true },
    );
  client.setQueryData(
    resultsChatQuery(project, key).queryKey,
    (chat) => chat && { ...chat, run_id: runId, state: "running" as const },
  );
}

/**
 * New task: start a planning session, its session task's body the first message, and its run. `onStarted` hears of it at
 * once, before what the page shows is read again, unless the person has left the page.
 */
export function useNewTask(
  project: string,
  onStarted: (started: Schemas["PlanningStarted"]) => void,
) {
  const client = useQueryClient();
  const refetch = useRefetchTasks();
  const show = useWhileMounted(onStarted);
  return useMutation({
    mutationFn: (sent: NewChatMessage) => postSession(project, sent),
    onSuccess: (started, { message, files, about }) => {
      const named = about && client.getQueryData(chatAboutQuery(project, about).queryKey);
      keepStart(client, started.key, started.run.run_id, message, files, true, named);
      show(started);
      return refetch();
    },
  });
}

/**
 * Plan: start the project's chat workflow on the task. A draft resumes, `message` (a message sent to it) its first
 * turn's prompt. On a closed session task it is Continue: an uncommitted session resumes on the same task, a committed
 * one starts a new session task, and a message to an ended chat on results its subject's next chat; the answer's `key`
 * names it. `onStarted` hears of the run at once, before the task is read
 * again, unless the person has left the page.
 */
export function usePlanTask(
  project: string,
  onStarted?: (started: Schemas["PlanningStarted"]) => void,
) {
  const client = useQueryClient();
  const refetch = useRefetchTasks();
  const show = useWhileMounted(onStarted);
  return useMutation({
    mutationFn: (sent: PlanMessage) => postPlan(project, sent),
    onSuccess: (started, sent) => {
      keepPlan(client, project, started, sent);
      show(started);
      return refetch();
    },
  });
}

export interface SessionMessage {
  text: string;
  /** Instead of a text, the answers to what the agent asked. */
  answers?: QuestionAnswer[];
  files?: readonly SentFile[] | undefined;
  choice?: string | undefined;
}

/** Send a message to the session of run `runId`. */
export function postMessage(runId: string, { text, answers = [], choice, files }: SessionMessage) {
  return answered(
    api.POST("/api/v1/runs/{run_id}/session/messages", {
      params: { path: { run_id: runId } },
      body: { text, answers, choice: choice ?? null, files: fileIds(files) },
    }),
  );
}

/**
 * Send the agent a message: its next turn answers it. While a turn runs it is queued as the next one's (`queued`),
 * replacing one queued before (`replaced`).
 */
export function useSendMessage(runId: string) {
  const refetch = useRefetchRuns();
  return useMutation({
    /** `choice`: the model picker's pick, from this message's turn on; undefined: the chat's own. */
    mutationFn: (message: SessionMessage) => postMessage(runId, message),
    onSuccess: refetch,
  });
}

/** Cancel the message queued behind the running turn: it never runs. */
export function useCancelQueued(runId: string) {
  const refetch = useRefetchRuns();
  return useMutation({
    mutationFn: () =>
      answered(
        api.POST("/api/v1/runs/{run_id}/session/cancel", {
          params: { path: { run_id: runId } },
        }),
      ),
    onSuccess: refetch,
  });
}

/** Replace the proposal with the person's edit: it is stored, the commit writes it, the agent hears of it next turn. */
export function useEditProposal(runId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (proposal: Proposal) =>
      answered(
        api.PUT("/api/v1/runs/{run_id}/session/output", {
          params: { path: { run_id: runId } },
          body: { output: { ...proposal } },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: runsKey("session", runId) }),
  });
}

/** A session action that takes no body (`POST /runs/{id}/session/<action>`). */
type SessionPath = "/api/v1/runs/{run_id}/session/commit" | "/api/v1/runs/{run_id}/session/pause";

function useSessionAction(runId: string, path: SessionPath) {
  const refetch = useRefetchTasks(); // the session task's state follows the run
  return useMutation({
    mutationFn: () =>
      answered(
        api.POST(path, {
          params: { path: { run_id: runId } },
        }),
      ),
    onSuccess: refetch,
  });
}

/** Commit plan: the spec lands, the tasks are written, the session ends; a failure shows as `commit_error`. */
export function useCommitPlan(runId: string) {
  return useSessionAction(runId, "/api/v1/runs/{run_id}/session/commit");
}

/** Pause: the planning run ends at once, keeping its draft; a message resumes it. */
export function usePause(runId: string) {
  return useSessionAction(runId, "/api/v1/runs/{run_id}/session/pause");
}

/**
 * Discard the task's planning draft: an open planning run is cancelled, the work branch deleted, the proposal marked
 * discarded and a session task closed; the conversation and the runs stay.
 */
export function useDiscardDraft(project: string) {
  return useDraftAction(project, "/api/v1/projects/{project}/tasks/{key}/draft/discard");
}

/** End chat: the chat, which has nothing to write or send, ends and goes to History; an open run is cancelled. */
export function useEndChat(project: string) {
  return useDraftAction(project, "/api/v1/projects/{project}/tasks/{key}/draft/end");
}

/** What ends the draft of a task's chat (`POST .../draft/<action>`), its run open or over. */
type DraftPath =
  | "/api/v1/projects/{project}/tasks/{key}/draft/discard"
  | "/api/v1/projects/{project}/tasks/{key}/draft/end";

function useDraftAction(project: string, path: DraftPath) {
  const refetch = useRefetchTasks(); // the task's state, its runs, the chats
  return useMutation({
    mutationFn: (key: string) =>
      answered(
        api.POST(path, {
          params: { path: { project, key } },
        }),
      ),
    onSuccess: refetch,
  });
}
