import { useNavigate } from "@tanstack/react-router";

import { usePlanTask } from "@/api/planning-queries";

// Plan on a task, wherever it is offered (its page, a Needs you card): start the project's planning workflow on it,
// then open its chat (a closed session task's Continue may answer a new session task's key). A task holding a draft
// only opens its chat: a message sent there resumes it (docs/spec/planning-sessions.md, Drafts).

export function usePlan(project: string) {
  const navigate = useNavigate();
  const plan = usePlanTask(project);
  const open = (key: string) =>
    void navigate({ to: "/projects/$project/chats/$key", params: { project, key } });
  const start = (key: string, draft = false) => {
    if (draft) {
      open(key);
      return;
    }
    plan.mutate(
      { key },
      {
        onSuccess: (started) => {
          open(started.key);
        },
      },
    );
  };
  return { plan, start };
}
