import { useNavigate } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { useDiscardDraft, usePlanTask } from "@/api/planning-queries";
import type { ChatSource, Rest, Restarting } from "@/components/plan/chat-source";
import { prOf } from "@/lib/open-chat";
import { isSettled } from "@/lib/planning-draft";

// What every chat kept on a task shares, whatever it is about (a task, a gate, results): Send with no run going, which
// starts the chat's next run, and Discard.

type Shared = Pick<ChatSource, "discard"> & { restart: Omit<Restarting, "first"> };

/** Where the chat stands once `run`, its last, ended. */
export function restOfRun(run: Schemas["RunDetail"]): Rest {
  if (isSettled(run)) return "afresh";
  if (run.outcome !== "succeeded") return "draft";
  return prOf(run)?.state === "open" ? "in_review" : "committed";
}

/** The chat of task `key`. `onRun` hears at once of the run a message started on it; one on another task is opened. */
export function useTaskChat(project: string, key: string, onRun?: (runId: string) => void): Shared {
  const navigate = useNavigate();
  const plan = usePlanTask(project, (started) => {
    if (started.key === key) onRun?.(started.run.run_id);
    else
      void navigate({
        to: "/projects/$project/chats/$key",
        params: { project, key: started.key },
      });
  });
  const discard = useDiscardDraft(project);
  return {
    discard: {
      go: (onDone) => {
        discard.mutate(key, { onSuccess: onDone });
      },
      isPending: discard.isPending,
      error: discard.error,
    },
    restart: {
      send: ({ text, answers, choice, files }, onRefused) => {
        plan.mutate({ key, message: text, answers, choice, files }, { onError: onRefused });
      },
      isPending: plan.isPending,
      error: plan.error,
      max: LIMITS.PlanIn.message,
      // one in review goes on from its PR's branch
      prepares: (rest) => (rest === "in_review" ? undefined : { chat: "plan", taskKey: key }),
    },
  };
}
