import { Asked } from "@/components/needs-you/gate-fields";
import { CARD } from "@/components/ui/surface";
import { cn } from "@/lib/utils";

// What the run asks, the first row of a gate's chat (docs/spec/ui-chats.md, A chat on a task or a gate).

export function AskedRow({ question }: { question: string }) {
  return (
    <li className={cn(CARD, "flex max-w-[72ch] flex-col gap-2 px-4 py-3")}>
      <span className="text-xs font-medium text-muted-foreground">The run asks</span>
      <Asked text={question} />
    </li>
  );
}
