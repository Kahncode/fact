import { InstructionCard } from "@/components/run/instruction-card";
import { Surface } from "@/components/ui/surface";
import type { StepInstruction } from "@/lib/step-instructions";

// The Instructions tab of an agent step's output: every instruction a person gave that its session received, oldest
// first, each with who gave it and when, where it was given (instructions for the next run, or Add instruction) and how
// it reached the session (in its context at the start, or while it ran), then its text as the session got it.

export function InstructionsView({ instructions }: { instructions: readonly StepInstruction[] }) {
  return (
    <Surface padding="compact" className="min-h-0 flex-1 overflow-y-auto">
      <ul aria-label="Instructions received" className="flex flex-col gap-2">
        {instructions.map((item) => (
          <InstructionCard
            key={item.key}
            author={item.author}
            at={item.at}
            text={item.text}
            meta={
              <>
                <span>· {item.source}</span>
                <span>· {item.delivery}</span>
              </>
            }
          />
        ))}
      </ul>
    </Surface>
  );
}
