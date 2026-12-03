import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal, useRefetchTasks } from "@/api/task-queries";
import type { Proposal } from "@/lib/proposal";

// The planning view's reads and actions (docs/spec/08-planning.md, The planner): the interactive step's state and the
// task's conversation, New task and Plan, and the person's actions in the step (Send, edit the proposal, Apply,
// Finish). Every key starts with `runs`, so a run or step hint on the stream refetches them; while a turn or an Apply
// runs, which sends no hint until it records its reply, they also poll.

const BUSY_MS = 1_500; // a turn or an Apply runs: its reply lands any moment
const WAITING_MS = 15_000;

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
    refetchInterval: (query) =>
      !active ? false : query.state.data?.state === "waiting" ? WAITING_MS : BUSY_MS,
  });
}

/** The task's whole conversation, across its runs, oldest first. */
export function conversationQuery(runId: string, busy: boolean) {
  return queryOptions({
    queryKey: ["runs", "conversation", runId],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/api/v1/runs/{run_id}/conversation", {
        params: { path: { run_id: runId } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    refetchInterval: busy ? BUSY_MS : false,
  });
}

function useRefetchRuns() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: ["runs"] });
}

/** New task: start a planning session, its session task's body the first message, and its run. */
export function useNewTask(project: string) {
  const refetch = useRefetchTasks();
  return useMutation({
    mutationFn: async (message: string) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/planning-sessions",
        {
          params: { path: { project } },
          body: { message },
        },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/**
 * Plan: start the project's planning workflow on the task. On a closed session task it is Continue: an uncommitted
 * session resumes on the same task, a committed one starts a new session task; the answer's `key` names it.
 */
export function usePlanTask(project: string) {
  const refetch = useRefetchTasks();
  return useMutation({
    mutationFn: async (key: string) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/tasks/{key}/plan",
        { params: { path: { project, key } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Send the planner a message: its next turn answers it. */
export function useSendMessage(runId: string) {
  const refetch = useRefetchRuns();
  return useMutation({
    mutationFn: async (text: string) => {
      const { data, error, response } = await api.POST("/api/v1/runs/{run_id}/session/messages", {
        params: { path: { run_id: runId } },
        body: { text },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Replace the proposal with the person's edit: Apply writes it, and the planner hears of it next turn. */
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

/** Apply: fact writes the proposal through the task source. */
export function useApply(runId: string) {
  const refetch = useRefetchRuns();
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.POST("/api/v1/runs/{run_id}/session/apply", {
        params: { path: { run_id: runId } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Finish: the interactive step ends and the run goes on to its end. */
export function useFinish(runId: string) {
  const refetch = useRefetchTasks();
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.POST("/api/v1/runs/{run_id}/session/finish", {
        params: { path: { run_id: runId } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}
