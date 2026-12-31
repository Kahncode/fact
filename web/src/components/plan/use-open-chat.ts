import type { ChatSource } from "@/components/plan/chat-source";
import type { SessionModel } from "@/components/plan/use-session";
import { splitChanges, type OpenChat } from "@/lib/open-chat";
import { latestChanges } from "@/lib/plan-changes";
import { asApplied, asProposal, prTitleOf } from "@/lib/proposal";
import { outputData } from "@/lib/session-outputs";

/** What the open chat is about and holds (`OpenChat`), read from its session and its run. */
export function useOpenChat(
  source: ChatSource,
  { live, run, asked }: SessionModel,
): OpenChat & { prTitle: string | undefined } {
  // the live session's proposal, else the one stored on the run (an ended session reopens where it stopped)
  const output = live?.output ?? outputData(run, "proposal");
  const proposal = asProposal(output);
  const written = asApplied(live?.applied) ?? asApplied(outputData(run, "tasks"));
  const { about } = source;
  const ends = source.ends(live);
  return {
    about,
    ends,
    proposal,
    written,
    ...splitChanges(latestChanges(run), proposal, written),
    answer:
      proposal?.answer != null ||
      proposal?.gate_answer != null ||
      (about.subject === "results" && about.results.offer != null && ends === "answer"),
    asks: asked.length > 0,
    prTitle: prTitleOf(output),
  };
}
