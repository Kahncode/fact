import { SavedChat } from "@/components/chats/saved-chat";
import { GateChat } from "@/components/gate-chat/gate-chat";
import { ResultsChatPage } from "@/components/results-chat/results-chat";
import { EDIT_CHAT, gateOfChatKey, isEditKey, NEW_CHAT, ShowProjectContext } from "@/lib/chats";
import { resultsOfChatKey } from "@/lib/results-chat";
import { EditChat } from "@/routes/edit";
import { PlanningChat } from "@/routes/plan";
import { NewPlanningChat } from "@/routes/plan-new";

// The chat opened beside the Chats list, or in its place on a narrow window (docs/spec/ui-chats.md, Chats): the one page of every chat (`ChatPage`),
// its conversation, composer and panel. A new chat (`new`) is planning's empty page, an AI edit the project's edit,
// a gate's chat its gate's, a chat on results its comparison's, experiment's or benchmark task's, any other a task's planning. On Home its header names its project.
// One opened before shows as the device saved it, at once (`SavedChat`).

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
    <section
      aria-label="Chat"
      className="flex min-w-0 flex-1 flex-col max-lg:min-h-0 lg:overflow-y-auto"
    >
      <ShowProjectContext value={showProject}>
        <SavedChat project={project} chatKey={chatKey}>
          {chatKey === NEW_CHAT ? (
            <NewPlanningChat key={project} project={project} />
          ) : chatKey === EDIT_CHAT || isEditKey(chatKey) ? (
            <EditChat key={project} project={project} chatKey={chatKey} />
          ) : gateOfChatKey(chatKey) ? (
            <GateChat key={chatKey} project={project} taskKey={chatKey} />
          ) : resultsOfChatKey(chatKey) ? (
            <ResultsChatPage key={chatKey} project={project} chatKey={chatKey} />
          ) : (
            <PlanningChat key={chatKey} project={project} taskKey={chatKey} />
          )}
        </SavedChat>
      </ShowProjectContext>
    </section>
  );
}
