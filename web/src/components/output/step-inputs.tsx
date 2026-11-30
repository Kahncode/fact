import { useState } from "react";

import { Markdown } from "@/components/markdown";
import {
  FieldList,
  FieldsSwitch,
  JsonBlock,
  type FieldsView,
} from "@/components/output/fields-view";
import { CopyBox } from "@/components/ui/copy-button";
import type { StepInput, StepInputs } from "@/lib/step-input";

// The Inputs tab of a step's output: the structured inputs on its row (Fields or JSON, as the Answer card shows its
// answer), then an agent step's prompt as Markdown or a Script step's input file as JSON (`useStepInputs`).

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

function File({ file }: { file: StepInput }) {
  const json = file.format === "json" ? parsed(file.text) : undefined;
  if (json !== undefined) return <JsonBlock value={json} label="Copy input" />;
  if (file.format === "markdown")
    return (
      <section aria-label="Prompt">
        <CopyBox text={file.text} label="Copy prompt">
          <Markdown text={file.text} />
        </CopyBox>
      </section>
    );
  return <pre className="font-mono text-xs break-words whitespace-pre-wrap">{file.text}</pre>;
}

export function InputsView({ inputs }: { inputs: StepInputs }) {
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-auto rounded-md border bg-paper-raised p-3">
      {inputs.fields && <Fields fields={inputs.fields} />}
      {inputs.file && <File file={inputs.file} />}
    </div>
  );
}
