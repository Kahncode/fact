import { Markdown } from "@/components/markdown";
import { JsonBlock } from "@/components/output/transcript-items";
import { CopyBox } from "@/components/ui/copy-button";
import type { StepInput } from "@/lib/step-input";

// The Inputs tab of a step's output: an agent step's prompt as Markdown, a Script step's input as JSON
// (read by `useStepInput`, `@/lib/step-input`).

function parsed(text: string): unknown {
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return undefined;
  }
}

export function InputsView({ input }: { input: StepInput }) {
  const json = input.format === "json" ? parsed(input.text) : undefined;
  return (
    <div className="min-h-0 flex-1 overflow-auto rounded-md border bg-paper-raised p-3">
      {json !== undefined ? (
        <JsonBlock value={json} label="Copy input" />
      ) : input.format === "markdown" ? (
        <CopyBox text={input.text} label="Copy prompt">
          <Markdown text={input.text} />
        </CopyBox>
      ) : (
        <pre className="font-mono text-xs break-words whitespace-pre-wrap">{input.text}</pre>
      )}
    </div>
  );
}
