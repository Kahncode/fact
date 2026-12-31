import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import type { ChatPr } from "@/lib/open-chat";
import { cn } from "@/lib/utils";

// The PR of a chat's `.fact/` change as the end of its conversation (docs/spec/ui-chats.md, Once the PR is open; DESIGN.md, Components:
// PR card): its title, its repository and number, its state in its colour, and Review PR, the page's main action, which
// opens it on GitHub in a new tab; View PR, secondary, once it merged or closed.

/** A link to the chat's PR on GitHub. */
export function PrLink({ pr }: { pr: Pick<ChatPr, "url" | "number"> }) {
  return (
    <a href={pr.url} target="_blank" rel="noreferrer" className="text-sage-ink hover:underline">
      PR #{pr.number}
    </a>
  );
}

const STATES = {
  open: { word: "Open", tone: "text-pr-open" },
  merged: { word: "Merged", tone: "text-pr-merged" },
  closed: { word: "Closed", tone: "text-pr-closed" },
} as const;

export function PrCard({ pr, title }: { pr: ChatPr; title: string }) {
  const state = STATES[pr.state];
  const open = pr.state === "open";
  return (
    <li
      aria-label={`PR #${String(pr.number)}`}
      className="flex max-w-[72ch] flex-wrap items-center gap-3 rounded-md border bg-card p-3 text-sm"
    >
      <Icon name="pr" className={cn("size-5", state.tone)} />
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <b className="font-semibold">{title}</b>
        <span className="text-xs text-muted-foreground">
          <span className="font-mono">
            {pr.repo.split("/").pop()} #{pr.number}
          </span>
          {" · "}
          <span className={cn("font-medium", state.tone)}>{state.word}</span>
        </span>
      </span>
      <Button variant={open ? "default" : "secondary"} asChild>
        <a href={pr.url} target="_blank" rel="noreferrer">
          {open ? "Review PR" : "View PR"}
          <Icon name="external" />
        </a>
      </Button>
    </li>
  );
}
