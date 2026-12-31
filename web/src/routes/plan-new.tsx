import { useNavigate } from "@tanstack/react-router";

import { LIMITS } from "@/api/limits";
import { useNewTask } from "@/api/planning-queries";
import { ChatPage } from "@/components/plan/chat-page";
import { TaskCrumbs } from "@/components/plan/plan-header";
import { Empty } from "@/components/states";

// `/projects/<project>/chats/new`, a new chat before its first message: nothing exists until Send creates the session
// task and opens its chat. It is about nothing yet, so it has no default message.

/** A new chat before its first message (New chat, New task): Send creates the session task and opens its chat. */
export function NewPlanningChat({ project }: { project: string }) {
  const navigate = useNavigate();
  const create = useNewTask(project, (started) => {
    void navigate({
      to: "/projects/$project/chats/$key",
      params: { project, key: started.key },
    });
  });
  return (
    <ChatPage
      source={{
        project,
        about: { subject: "nothing" },
        taskKey: "",
        title: "New chat",
        crumbs: <TaskCrumbs project={project} taskKey={undefined} />,
        empty: (
          <Empty title={`What should ${project} do?`} sketch="cups" size="section">
            Tell me what&apos;s on your mind.
          </Empty>
        ),
        runId: undefined,
        runStatus: undefined,
        offers: true,
        ends: () => "plan",
        discard: { go: () => undefined, isPending: false, error: null },
        rest: () => undefined,
        restart: {
          send: ({ text, choice, files }, onRefused) => {
            create.mutate({ message: text, choice, files }, { onError: onRefused });
          },
          isPending: create.isPending,
          error: create.error,
          max: LIMITS.SessionIn.message,
          prepares: () => ({ chat: "plan" }),
          first: "",
        },
      }}
    />
  );
}
