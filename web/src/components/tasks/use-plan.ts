import { useNavigate } from "@tanstack/react-router";

// Plan and Chat on a task, wherever they are offered (its page, a Needs you card, a filed idea): they open the task's
// chat and start nothing (docs/spec/planning-sessions.md, Starting). The person's first message there starts its run,
// and a message to a draft resumes it.

export function usePlan(project: string) {
  const navigate = useNavigate();
  return (key: string) =>
    void navigate({ to: "/projects/$project/chats/$key", params: { project, key } });
}
