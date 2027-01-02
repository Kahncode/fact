import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { useDiscardDraft, useEndChat, usePlanTask } from "@/api/planning-queries";
import type { ChatSource, Rest, Restarting } from "@/components/plan/chat-source";
import { useChatFrame } from "@/lib/chat-frame";
import { prOf } from "@/lib/open-chat";
import { isEnded, isSettled } from "@/lib/planning-draft";

// What every chat kept on a task shares, whatever it is about (a task, a gate, results): Send with no run going, which
// starts the chat's next run, Discard and End chat.

type Shared = Pick<ChatSource, "discard" | "end"> & { restart: Omit<Restarting, "first"> };

/** Where the chat stands once `run`, its last, ended. */
export function restOfRun(run: Schemas["RunDetail"]): Rest {
  if (isEnded(run)) return "committed";
  if (isSettled(run)) return "afresh";
  if (run.outcome !== "succeeded") return "draft";
  return prOf(run)?.state === "open" ? "in_review" : "committed";
}

/** The chat of task `key`. `onRun` hears at once of the run a message started on it; one on another task is opened. */
export function useTaskChat(project: string, key: string, onRun?: (runId: string) => void): Shared {
  const { goTo } = useChatFrame(project);
  const plan = usePlanTask(project, (started) => {
    if (started.key === key) onRun?.(started.run.run_id);
    else goTo(started.key);
  });
  const discard = useDiscardDraft(project);
  const end = useEndChat(project);
  return {
    discard: {
      go: (onDone) => {
        discard.mutate(key, { onSuccess: onDone });
      },
      isPending: discard.isPending,
      error: discard.error,
    },
    end: {
      go: () => {
        end.mutate(key);
      },
      isPending: end.isPending,
      error: end.error,
    },
    restart: {
      send: ({ text, answers, choice, files }, onRefused) => {
        plan.mutate({ key, message: text, answers, choice, files }, { onError: onRefused });
      },
      isPending: plan.isPending,
      error: plan.error,
      max: LIMITS.PlanIn.message,
      // one in review goes on from its PR's branch
      prepares: (rest) => (rest === "in_review" ? undefined : { taskKey: key }),
    },
  };
}
