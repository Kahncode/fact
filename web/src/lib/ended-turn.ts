import type { Schemas } from "@/api/client";

/** fact's own message for a turn that ended without a reply (`InteractiveTurnSteps._take`). */
const ENDED = /^The turn ended (\w+): ?([\s\S]*)$/;

/** The outcome and summary of a turn that ended without a reply, from the message saying so; none for any other. */
export function endedTurn(
  message: Pick<Schemas["MessageOut"], "author_type" | "body">,
): { outcome: string; summary: string } | undefined {
  if (message.author_type !== "fact") return undefined;
  const [, outcome, summary = ""] = ENDED.exec(message.body) ?? [];
  return outcome === undefined ? undefined : { outcome, summary };
}
