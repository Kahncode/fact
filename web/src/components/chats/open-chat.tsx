import { Tag } from "@/components/ui/chip";
import { isEditKey, NEW_CHAT } from "@/lib/chats";
import { EditChat } from "@/routes/edit";
import { NewPlanningChat, PlanningChat } from "@/routes/plan";

// The chat opened beside the Chats list (docs/spec/11-ui-and-notifications.md, Chats): the session page of its variant,
// its conversation, composer and panel. A new chat (`new`) is planning's empty page, an AI edit the project's edit,
// any other a task's planning. On Home it names its project first.

export function OpenChat({
  project,
  chatKey,
  showProject,
}: {
  project: string;
  chatKey: string;
  showProject: boolean;
}) {
  return (
    <section aria-label="Chat" className="flex min-w-0 flex-col gap-4">
      {showProject && (
        <span className="flex">
          <Tag muted>{project}</Tag>
        </span>
      )}
      {chatKey === NEW_CHAT ? (
        <NewPlanningChat project={project} />
      ) : isEditKey(chatKey) ? (
        <EditChat project={project} />
      ) : (
        <PlanningChat key={chatKey} project={project} taskKey={chatKey} />
      )}
    </section>
  );
}
