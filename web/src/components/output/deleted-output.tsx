import { useMemo, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { JsonBlock } from "@/components/output/fields-view";
import { OutputTabs } from "@/components/output/output-tabs";
import { InputsView } from "@/components/output/step-inputs";
import { InstructionsView } from "@/components/output/step-instructions";
import { AnswerCard } from "@/components/output/transcript-items";
import { StepTasks } from "@/components/run/step-tasks";
import { Empty } from "@/components/states";
import { shownTabs, type OutputTab } from "@/lib/output-tab";
import { stepAnswer } from "@/lib/step-answer";
import { isAgentStep } from "@/lib/step-executor";
import { hasInputs, rowInputs } from "@/lib/step-input";
import { stepInstructions } from "@/lib/step-instructions";
import { stepTaskCount } from "@/lib/step-tasks";
import { buildTranscript } from "@/lib/transcript";

// A step's output once fact deleted its run's files (docs/spec/observability.md, Retention): that they are gone, where
// its transcript or log was; beside it the tabs its row still fills (its inputs, its instructions, the tasks it filed,
// its answer or outputs). The tabs that were files alone (the prompt, the files it changed) are left out, and nothing
// is asked of the artifact store.

export function DeletedOutput({
  step,
  project,
  above,
}: {
  step: Schemas["StepOut"];
  project: string | undefined;
  above: ReactNode;
}) {
  const agent = isAgentStep(step);
  const gone: OutputTab = agent ? "transcript" : "log";
  const [tab, setTab] = useState<OutputTab>(gone);
  const inputs = rowInputs(step);
  const instructions = useMemo(() => stepInstructions(step, undefined), [step]);
  const answer = useMemo(
    () => (agent ? stepAnswer(step, buildTranscript([], 0, true)) : undefined),
    [agent, step],
  );
  const outputs = step.outputs && Object.keys(step.outputs).length > 0 ? step.outputs : undefined;
  const tasks = stepTaskCount(step);
  const tabs = shownTabs([
    ["inputs", hasInputs(inputs)],
    ["instructions", instructions.length > 0],
    [gone, true],
    ["tasks", tasks > 0],
    ["answer", answer ?? outputs],
  ]);
  const shown = tabs.includes(tab) ? tab : gone;
  return (
    <OutputTabs
      tabs={tabs}
      shown={shown}
      counts={{ instructions: instructions.length, tasks }}
      above={above}
      onSelect={setTab}
    >
      {shown === gone && (
        <Empty title="Files deleted" sketch="folder" size="section">
          fact deletes a run's logs and transcripts 30 days after it ends.
        </Empty>
      )}
      {shown === "inputs" && <InputsView inputs={inputs} />}
      {shown === "instructions" && <InstructionsView instructions={instructions} />}
      {shown === "tasks" && <StepTasks step={step} project={project} />}
      {shown === "answer" && (
        <div className="min-h-0 flex-1 overflow-auto">
          {answer ? (
            <AnswerCard answer={answer} />
          ) : (
            <JsonBlock value={outputs} label="Copy outputs" />
          )}
        </div>
      )}
    </OutputTabs>
  );
}
