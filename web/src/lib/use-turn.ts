import { useMemo } from "react";

import { useOutputStream, type StepAttempt } from "@/lib/output-stream";
import { buildTranscript, parseEvent } from "@/lib/transcript";
import { turnWork, type TurnWork } from "@/lib/turn-transcript";

/** The turn's transcript as it stands, followed while its step runs. */
export function useTurn(
  step: StepAttempt,
  ended: boolean,
): { work: TurnWork; cwd: string | undefined } {
  const output = useOutputStream(step, "transcript", parseEvent);
  return useMemo(() => {
    const session = buildTranscript(output.items, output.count, ended);
    return { work: turnWork(session), cwd: session.cwd };
  }, [output, ended]);
}
