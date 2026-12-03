import { useNavigate } from "@tanstack/react-router";

import { usePlanTask } from "@/api/planning-queries";

// Plan on a task, wherever it is offered (its page, a Needs you card): start the project's planning workflow on it,
// then open its planning view (a closed session task's Continue may answer a new session task's key).

export function usePlan(project: string) {
  const navigate = useNavigate();
  const plan = usePlanTask(project);
  const start = (key: string) => {
    plan.mutate(key, {
      onSuccess: (started) =>
        void navigate({
          to: "/projects/$project/tasks/$key/plan",
          params: { project, key: started.key },
        }),
    });
  };
  return { plan, start };
}
