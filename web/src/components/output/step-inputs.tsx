import { useState } from "react";

import {
  FieldList,
  FieldsSwitch,
  JsonBlock,
  type FieldsView,
} from "@/components/output/fields-view";
import { CopyBox } from "@/components/ui/copy-button";
import type { StepInputs } from "@/lib/step-input";
import { Surface } from "@/components/ui/surface";

// The Inputs tab of a step's output: the structured inputs on its row, whole (Fields or JSON, as the Answer card shows
// its answer), then a Script step's input file when too large for the row (`useStepInputs`). An agent step's prompt
// has its own tab, as the agent got it: plain text, since a prompt's XML-like tags and comments are part of what it
// read, which rendered Markdown would hide.

function parsed(text: string): unknown {
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return undefined;
  }
}

function Fields({ fields }: { fields: Record<string, unknown> }) {
  const [view, setView] = useState<FieldsView>("fields");
  return (
    <section aria-label="Input fields" className="flex flex-col gap-2 text-sm">
      <FieldsSwitch label="Inputs view" value={view} onChange={setView} className="self-end" />
      {view === "json" ? (
        <JsonBlock value={fields} label="Copy inputs" />
      ) : (
        <FieldList fields={Object.entries(fields)} />
      )}
    </section>
  );
}

function File({ text }: { text: string }) {
  const json = parsed(text);
  if (json !== undefined) return <JsonBlock value={json} label="Copy input" />;
  return <pre className="font-mono text-xs break-words whitespace-pre-wrap">{text}</pre>;
}

/** The Prompt tab: the rendered prompt, whole, with its copy button. */
export function PromptView({ text }: { text: string }) {
  return (
    <Surface padding="compact" className="min-h-0 flex-1 overflow-auto">
      <CopyBox text={text} label="Copy prompt" className="rounded-md bg-paper-sunken">
        <pre className="p-2 font-mono text-xs break-words whitespace-pre-wrap">{text}</pre>
      </CopyBox>
    </Surface>
  );
}

export function InputsView({ inputs }: { inputs: StepInputs }) {
  return (
    <Surface padding="compact" className="flex min-h-0 flex-1 flex-col gap-4 overflow-auto">
      {inputs.fields && <Fields fields={inputs.fields} />}
      {inputs.file !== undefined && <File text={inputs.file} />}
    </Surface>
  );
}
