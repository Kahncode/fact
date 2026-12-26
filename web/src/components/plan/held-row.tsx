import type { Schemas } from "@/api/client";
import { Callout } from "@/components/ui/callout";

/** Why a held task is held, the first row of its chat (docs/spec/ui-chats.md, A chat on a task or a gate). */
export function HeldRow({ task }: { task: Schemas["TaskDetail"] }) {
  const { needs } = task;
  if (task.state !== "needs_human" || !needs) return null;
  const why = needs.body.trim() ? needs.body : needs.title;
  return (
    <li className="max-w-[72ch]">
      <Callout tone="attention" icon="held">
        <strong className="font-semibold">Held</strong>:{" "}
        <span className="whitespace-pre-wrap">{why}</span>
      </Callout>
    </li>
  );
}
