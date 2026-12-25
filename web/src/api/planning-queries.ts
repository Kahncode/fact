import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { refusal } from "@/api/refusal";
import { useRefetchTasks } from "@/api/task-queries";
import type { Proposal } from "@/lib/proposal";
import { SESSION_POLL_MS } from "@/lib/refresh-times";
import type { QuestionAnswer } from "@/lib/chat-questions";
import { useWhileMounted } from "@/lib/while-mounted";

// The planning view's reads and actions (docs/spec/planning-sessions.md, The planner): the interactive step's state and
// the task's conversation, New task and Plan (Continue), and the person's actions in the session (Send, edit the
// proposal, Commit plan, Pause) and Discard of a draft. Every key starts with `runs`, so its run's hint on the stream
// refetches them: a message recorded in the conversation sends one. While a turn, an Apply or a commit runs, or the last
// turn is saved, the session is polled too: its phase sends no hint.

/** The step's state, last reply, output and what the last Apply wrote; only while its run goes. */
export function sessionQuery(runId: string, active: boolean) {
  return queryOptions({
    queryKey: ["runs", "session", runId],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/api/v1/runs/{run_id}/session", {
        params: { path: { run_id: runId } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    enabled: active,
    retry: false,
    refetchInterval: ({ state: { data } }) =>
      active && (data?.state !== "waiting" || data.saving) ? SESSION_POLL_MS : false,
  });
}

/** The task's whole conversation, across its runs, oldest first. */
export function conversationQuery(runId: string) {
  return queryOptions({
    queryKey: ["runs", "conversation", runId],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/api/v1/runs/{run_id}/conversation", {
        params: { path: { run_id: runId } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
  });
}

function useRefetchRuns() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: ["runs"] });
}

/**
 * New task: start a planning session, its session task's body the first message, and its run. `onStarted` hears of it at
 * once, before what the page shows is read again, unless the person has left the page.
 */
export function useNewTask(
  project: string,
  onStarted: (started: Schemas["PlanningStarted"]) => void,
) {
  const refetch = useRefetchTasks();
  const show = useWhileMounted(onStarted);
  return useMutation({
    /** `choice`: the model picker's pick, else the step's default. */
    mutationFn: async ({ message, choice }: { message: string; choice?: string | undefined }) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/planning-sessions",
        {
          params: { path: { project } },
          body: { message, choice: choice ?? null },
        },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: (started) => {
      show(started);
      return refetch();
    },
  });
}

/**
 * Plan: start the project's planning workflow on the task. A draft resumes, `message` (a message sent to it) its first
 * turn's prompt. On a closed session task it is Continue: an uncommitted session resumes on the same task, a committed
 * one starts a new session task; the answer's `key` names it. `onStarted` hears of the run at once, before the task is read
 * again, unless the person has left the page.
 */
export function usePlanTask(
  project: string,
  onStarted?: (started: Schemas["PlanningStarted"]) => void,
) {
  const refetch = useRefetchTasks();
  const show = useWhileMounted(onStarted);
  return useMutation({
    mutationFn: async ({
      key,
      message = "",
      answers,
      choice,
    }: {
      key: string;
      message?: string;
      /** Instead of a message, the answers to what the draft's agent asked. */
      answers?: QuestionAnswer[];
      /** The model picker's pick, else the draft's own. */
      choice?: string | undefined;
    }) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/tasks/{key}/plan",
        {
          params: { path: { project, key } },
          body: { message, answers: answers ?? [], choice: choice ?? null },
        },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: (started) => {
      show(started);
      return refetch();
    },
  });
}

/**
 * Send the planner a message: its next turn answers it. While a turn runs it is queued as the next one's (`queued`),
 * replacing one queued before (`replaced`).
 */
export function useSendMessage(runId: string) {
  const refetch = useRefetchRuns();
  return useMutation({
    /** `choice`: the model picker's pick, from this message's turn on; undefined: the chat's own. */
    mutationFn: async ({
      text,
      answers = [],
      choice,
    }: {
      text: string;
      /** Instead of a text, the answers to what the agent asked. */
      answers?: QuestionAnswer[];
      choice?: string | undefined;
    }) => {
      const { data, error, response } = await api.POST("/api/v1/runs/{run_id}/session/messages", {
        params: { path: { run_id: runId } },
        body: { text, answers, choice: choice ?? null },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Cancel the message queued behind the running turn: it never runs. */
export function useCancelQueued(runId: string) {
  const refetch = useRefetchRuns();
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.POST("/api/v1/runs/{run_id}/session/cancel", {
        params: { path: { run_id: runId } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Replace the proposal with the person's edit: it is stored, the commit writes it, the planner hears of it next turn. */
export function useEditProposal(runId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (proposal: Proposal) => {
      const { data, error, response } = await api.PUT("/api/v1/runs/{run_id}/session/output", {
        params: { path: { run_id: runId } },
        body: { output: { ...proposal } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["runs", "session", runId] }),
  });
}

/** A session action that takes no body (`POST /runs/{id}/session/<action>`). */
type SessionPath = "/api/v1/runs/{run_id}/session/commit" | "/api/v1/runs/{run_id}/session/pause";

function useSessionAction(runId: string, path: SessionPath) {
  const refetch = useRefetchTasks(); // the session task's state follows the run
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.POST(path, {
        params: { path: { run_id: runId } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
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
  const refetch = useRefetchTasks(); // the task's state, its runs, the chats
  return useMutation({
    mutationFn: async (key: string) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/tasks/{key}/draft/discard",
        { params: { path: { project, key } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}
