// How fast an open page refreshes (docs/spec/ui.md, How fresh a page is): the one place for every refresh window and
// every poll of the UI. They are constants, not settings: no factory needs its own.

const SECOND_MS = 1_000;
const MINUTE_MS = 60 * SECOND_MS;

/** What a query belongs to, by how fast it must show a change (`@/lib/refresh-groups` says which is which). */
export type RefreshGroup = "chat" | "open" | "count" | "list" | "insights";

/** The spec's table: a change shows within this, as a hint refetches a query once per window, at its end. */
export const WINDOW_MS: Record<RefreshGroup, number> = {
  chat: 2 * SECOND_MS, // the chat or planning session that is open
  open: 5 * SECOND_MS, // the run or the task that is open
  count: 10 * SECOND_MS, // the inbox, and every count
  list: 30 * SECOND_MS, // tasks, runs, chats, projects, Home's sections
  insights: 5 * MINUTE_MS,
};

/** Lists and counts, which hints keep fresh, are read again this often in case one was lost. */
export const SAFETY_NET_MS = 5 * MINUTE_MS;

// What no hint tells is polled, as slowly as the table allows, and never in a hidden tab.

/** A session while a turn, an Apply or a commit runs: its phase and its action's steps. */
export const SESSION_POLL_MS = WINDOW_MS.chat;
/** An open run's live status: an instruction delivered, why it waits. */
export const RUN_STATUS_POLL_MS = WINDOW_MS.open;
/** A running step's input file, until it is uploaded. */
export const STEP_FILE_POLL_MS = WINDOW_MS.open;
/** What a runner's heartbeat says: the runners' connections, and a project's problems. */
export const RUNNER_POLL_MS = WINDOW_MS.list;
/**
 * What shows runs: read as fast as a runner's heartbeat while one of them is open, as its machine going silent pauses
 * it (`RunPause`) and nothing hints it; else at the usual `rest`.
 */
export function openRunsPoll<T extends number | false>(
  runs: readonly ({ status: string } | null | undefined)[],
  rest: T,
): number | T {
  return runs.some((run) => run && run.status !== "finished") ? RUNNER_POLL_MS : rest;
}
/** The API itself: its version, the factory's halt, an upgrade holding it. */
export const API_POLL_MS = MINUTE_MS;

/** Nor are the Label filter's choices: a new label can wait. */
export const LABELS_STALE_MS = MINUTE_MS;
/** A project's commands are not read again within this: a new chat's report replaces them, nothing waits on it. */
export const COMMANDS_STALE_MS = MINUTE_MS;
