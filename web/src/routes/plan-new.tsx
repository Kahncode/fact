import { LIMITS } from "@/api/limits";
import { useNewTask } from "@/api/planning-queries";
import { NewAboutRow } from "@/components/chats/about-row";
import { ChatPage } from "@/components/plan/chat-page";
import { TaskCrumbs } from "@/components/plan/plan-header";
import { Empty } from "@/components/states";
import { useChatFrame } from "@/lib/chat-frame";

// `/projects/<project>/chats/new`, a new chat before its first message: nothing exists until Send creates the session
// task and opens its chat. It has no default message. One opened over a page is about what that page shows, until × removes
// it; any other is about nothing.

/** A new chat before its first message (New chat, New task): Send creates the session task and opens its chat. */
export function NewPlanningChat({ project }: { project: string }) {
  const { about, dropAbout, goTo } = useChatFrame(project);
  const create = useNewTask(project, (started) => {
    goTo(started.key);
  });
  return (
    <ChatPage
      source={{
        project,
        about: { subject: "nothing" },
        taskKey: "",
        title: "New chat",
        aboutRow: about && (
          <NewAboutRow
            project={project}
            about={about}
            onDrop={create.isPending ? undefined : dropAbout}
          />
        ),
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
            create.mutate({ message: text, choice, files, about }, { onError: onRefused });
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
