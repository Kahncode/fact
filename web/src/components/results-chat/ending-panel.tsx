import type { ReactNode } from "react";

import type { EndingOffer, useTakeEnding } from "@/api/results-chat-queries";
import { Icon } from "@/components/icons";
import { Markdown } from "@/components/markdown";
import { PlanPanel } from "@/components/plan/plan-panel";
import { WhyOff } from "@/components/plan/session-actions";
import { Button } from "@/components/ui/button";
import { Heading } from "@/components/ui/heading";
import { useAllowed } from "@/lib/access";
import { ENDING_ADMINS, ENDINGS } from "@/lib/results-chat";

// The ending a chat on results proposes (docs/spec/experiments.md, A chat on the results): the panel says what it does,
// and the composer's main button, named after it and its runs, takes it. Nothing else does.

export function EndingButton({
  offer,
  why,
  take,
  size,
}: {
  offer: EndingOffer;
  /** Why it may not be taken now, whatever it is. */
  why: string | undefined;
  take: ReturnType<typeof useTakeEnding>;
  size?: "sm" | undefined;
}) {
  const { admin } = useAllowed();
  const off = (offer.changes && !admin ? ENDING_ADMINS : undefined) ?? offer.refused ?? why;
  return (
    <WhyOff why={off}>
      <Button
        writes
        type="button"
        size={size}
        variant={offer.name === "drop" ? "destructive" : "default"}
        disabled={off !== undefined}
        pending={take.isPending}
        onClick={() => {
          take.mutate(offer);
        }}
      >
        <Icon name={ENDINGS[offer.name].icon} />
        {offer.label}
      </Button>
    </WhyOff>
  );
}

export function EndingPanel({
  project,
  offer,
  live,
  foot,
}: {
  project: string;
  offer: EndingOffer;
  /** Thinking: the proposal may change; false: up to date; undefined: the session ended. */
  live: boolean | undefined;
  foot?: ReactNode;
}) {
  return (
    <PlanPanel
      label="Answer"
      head={<Heading level="section">{ENDINGS[offer.name].label}</Heading>}
      live={live}
      foot={foot}
    >
      <Markdown text={offer.text} project={project} />
    </PlanPanel>
  );
}
