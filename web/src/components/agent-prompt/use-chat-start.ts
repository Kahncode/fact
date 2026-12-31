import { useMutation, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useRef } from "react";

import { chatsQuery } from "@/api/chat-queries";
import { editQuery, postEdit } from "@/api/edit-queries";
import { gateChatQuery } from "@/api/gate-chat-queries";
import { keepPlan, postMessage, postPlan, postSession } from "@/api/planning-queries";
import { openResultsChatQuery, type ResultsAbout } from "@/api/results-chat-queries";
import { runQuery } from "@/api/run-queries";
import { keepStart } from "@/api/started-chats";
import { taskQuery, useRefetchTasks } from "@/api/task-queries";
import {
  AI_EDIT,
  HELP_ANSWER,
  HELP_DECIDE,
  taskMessage,
} from "@/components/agent-prompt/default-messages";
import { chatStarted, isSettled } from "@/lib/planning-draft";

// The one way a button starts a chat in fact (docs/spec/planning-sessions.md, Starting): the click sends its message as
// the person's own and opens the chat's page. A second click does nothing while the first starts it, and a chat already
// open on the same thing is only opened, nothing sent.

/** What a button's chat is about. */
export type ChatAbout =
  | { chat: "task"; taskKey: string }
  | { chat: "gate"; runId: string; gateId: string }
  | { chat: "edit" }
  /** A chat on a comparison, an experiment or a benchmark task. */
  | ({ chat: "results" } & ResultsAbout)
  /** A new chat about something with no task (a red default branch, a new experiment). */
  | { chat: "plan" };

/** The chat to open; `prefill`: the message nothing sent, for its field. */
interface Opened {
  project: string;
  key: string;
  prefill?: string;
}

const fresh = { staleTime: 0 };
/** What was just read `fresh`, not read again. */
const asRead = { staleTime: Infinity };

/** Open the chat when `find` says one is open, else start it; a start another one beat opens that one. */
async function openOrStart(
  find: () => Promise<Opened | undefined>,
  start: () => Promise<Opened>,
): Promise<Opened> {
  const open = await find();
  if (open) return open;
  try {
    return await start();
  } catch (error) {
    const since = await find().catch(() => undefined);
    if (since) return since;
    throw error;
  }
}

/** Send `message` to the chat of task `key`, no run of it going: it starts, or goes on from its draft or its PR. */
async function sendTo(
  client: QueryClient,
  project: string,
  key: string,
  message: string,
): Promise<Opened> {
  const started = await postPlan(project, { key, message });
  keepPlan(client, project, started, { message });
  return { project, key: started.key };
}

/** Plan or Chat on a task; without `typed`, its default, and with no default the page only opens. */
async function onTask(client: QueryClient, project: string, taskKey: string, typed: string) {
  const opened = { project, key: taskKey };
  const read = () => client.query({ ...taskQuery(project, taskKey), ...fresh });
  const message = typed || taskMessage(await read());
  if (!message) return opened;
  return openOrStart(
    async () => (chatStarted(await read()) ? opened : undefined),
    () => sendTo(client, project, taskKey, message),
  );
}

async function onGate(client: QueryClient, runId: string, gateId: string, typed: string) {
  const read = gateChatQuery(runId, gateId);
  return openOrStart(
    async () => {
      const chat = await client.query({ ...read, ...fresh });
      const opened = { project: chat.project, key: chat.key };
      if (chat.running || !chat.gate_open) return opened;
      if (!chat.run_id) return undefined;
      // ended: a draft goes on where it stopped, a discarded one starts again
      return isSettled(await client.query({ ...runQuery(chat.run_id), ...fresh }))
        ? undefined
        : opened;
    },
    async () => {
      const chat = await client.query({ ...read, ...asRead });
      return sendTo(client, chat.project, chat.key, typed || HELP_ANSWER);
    },
  );
}

/** AI edit, one per project: one going, a draft or an open PR is opened, what the button asked in its field. */
async function onEdit(client: QueryClient, project: string, message: string) {
  return openOrStart(
    async () => {
      const edit = await client.query({ ...editQuery(project), ...fresh });
      if (edit.state === "none" || !edit.key) return undefined;
      return { project, key: edit.key, ...(message !== AI_EDIT && { prefill: message }) };
    },
    async () => {
      const { key, run, resumed } = await postEdit(project, { message });
      keepStart(client, key, run.run_id, message, [], !resumed);
      return { project, key };
    },
  );
}

/**
 * A chat on results, one open at a time on each: Chat opens the open one, nothing sent; a next step (Run more, Ship)
 * sends it what it asks, whether its run goes, waits as a draft or opened its PR.
 */
async function onResults(
  client: QueryClient,
  project: string,
  { subject, name }: ResultsAbout,
  typed: string,
): Promise<Opened> {
  const about = { subject, name };
  const read = openResultsChatQuery(project, about);
  const message = typed || HELP_DECIDE;
  const goOn = async (): Promise<Opened | undefined> => {
    const chat = await client.query({ ...read, ...fresh });
    if (!chat.key) return undefined;
    const opened = { project, key: chat.key };
    if (!typed) return opened;
    if (chat.state !== "running" || !chat.run_id) return undefined;
    await postMessage(chat.run_id, { text: message });
    return opened;
  };
  return openOrStart(goOn, async () => {
    const open = await client.query({ ...read, ...asRead });
    if (open.key) return sendTo(client, project, open.key, message);
    const { key, run } = await postSession(project, { message, about });
    keepStart(client, key, run.run_id, message);
    return { project, key };
  });
}

/** A chat whose first message holds what it is about: one still open with the same message is the same chat. */
async function onMessage(client: QueryClient, project: string, message: string) {
  const [title] = message.split("\n");
  return openOrStart(
    async () => {
      const chats = await client.query({ ...chatsQuery(project), ...fresh });
      const same = chats.filter((chat) => chat.workflow === "plan" && chat.title === title);
      const tasks = await Promise.all(
        same.map((chat) => client.query({ ...taskQuery(project, chat.key), ...fresh })),
      );
      const found = tasks.find((task) => task.body.trim() === message.trim());
      return found && { project, key: found.key };
    },
    async () => {
      const { key, run } = await postSession(project, { message });
      keepStart(client, key, run.run_id, message, [], true);
      return { project, key };
    },
  );
}

function open(
  client: QueryClient,
  project: string,
  about: ChatAbout,
  message: string,
): Promise<Opened> {
  switch (about.chat) {
    case "task":
      return onTask(client, project, about.taskKey, message);
    case "gate":
      return onGate(client, about.runId, about.gateId, message);
    case "edit":
      return onEdit(client, project, message);
    case "results":
      return onResults(client, project, about, message);
    case "plan":
      return onMessage(client, project, message);
  }
}

export function useChatStart(project: string) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const refetch = useRefetchTasks();
  const starting = useRef(false); // a second click comes before the button renders off
  const request = useMutation({
    mutationFn: ({ about, message }: { about: ChatAbout; message: string }) =>
      open(client, project, about, message),
    onSuccess: ({ project: of, key, prefill }: Opened) => {
      void navigate({
        to: "/projects/$project/chats/$key",
        params: { project: of, key },
        ...(prefill !== undefined && { state: { message: prefill } }),
      });
      void refetch();
    },
    onSettled: () => {
      starting.current = false;
    },
  });
  return {
    /**
     * Start the chat about `about`, or open the one already open. `message`: the button's default, or what the person
     * typed in the card's field; blank on a task or a gate, their own default.
     */
    start: (about: ChatAbout, message = "") => {
      if (starting.current) return;
      starting.current = true;
      request.mutate({ about, message: message.trim() });
    },
    pending: request.isPending,
    error: request.error,
  };
}
