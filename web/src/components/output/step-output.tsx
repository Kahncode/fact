import { useMemo, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { DeletedOutput } from "@/components/output/deleted-output";
import { FilesEditedView } from "@/components/output/files-edited-view";
import { LogView } from "@/components/output/log-view";
import { JsonBlock } from "@/components/output/fields-view";
import { OutputTabs } from "@/components/output/output-tabs";
import { InputsView, PromptView } from "@/components/output/step-inputs";
import { InstructionsView } from "@/components/output/step-instructions";
import { AnswerCard } from "@/components/output/transcript-items";
import { TranscriptView } from "@/components/output/transcript-view";
import { StepTasks } from "@/components/run/step-tasks";
import { filesEdited, findCall, useStepChanges, type CallPlace } from "@/lib/files-edited";
import { useOutputStream } from "@/lib/output-stream";
import { shownTabs, type OutputTab } from "@/lib/output-tab";
import { artifactKey, hasInputs, useStepInputs, type StepInputs } from "@/lib/step-input";
import { stepAnswer } from "@/lib/step-answer";
import { stepInstructions } from "@/lib/step-instructions";
import { isAgentStep } from "@/lib/step-executor";
import { stepTaskCount } from "@/lib/step-tasks";
import { buildTranscript, parseEvent } from "@/lib/transcript";

// A step attempt's output in its side panel, as tabs from what it received to what it gave: for an agent step its
// prompt (as the agent got it), its inputs, the instructions people gave that its session received, its
// transcript (the first shown), the log, the files the step changed in git, the tasks it filed and its answer; for
// another step its inputs, the log, the files it changed (a writing `Script`), the tasks it filed and its outputs. A
// tab with nothing to show for the step is left out. The transcript (fact's transcript events) and log follow the output stream; the download is the artifact file
// itself. On a narrow window the tabs are one button (`NarrowOutput`). The transcript's Download is a menu that also offers the raw transcript (the harness's own output).

type Step = Schemas["StepOut"];
type Steering = readonly Schemas["SteeringStatus"][];

function downloadUrl(key: string): string {
  return `/api/v1/artifacts/${key.split("/").map(encodeURIComponent).join("/")}`;
}

function Log({ step }: { step: Step }) {
  return (
    <LogView
      key={step.id}
      step={step}
      live={step.status !== "finished"}
      download={downloadUrl(step.log_ref ?? artifactKey(step, "output.log"))}
    />
  );
}

function AgentOutput({
  step,
  project,
  inputs,
  steering,
  above,
}: {
  step: Step;
  project: string | undefined;
  inputs: StepInputs;
  steering: Steering | undefined;
  above: ReactNode;
}) {
  const output = useOutputStream(step, "transcript", parseEvent);
  const root = useMemo(
    () => buildTranscript(output.items, output.count, step.status === "finished"),
    [output.items, output.count, step.status],
  );
  const changes = useStepChanges(step);
  const files = useMemo(() => filesEdited(changes, root), [changes, root]);
  const answer = useMemo(() => stepAnswer(step, root), [step, root]);
  const tasks = stepTaskCount(step);
  const instructions = useMemo(() => stepInstructions(step, steering), [step, steering]);
  const [tab, setTab] = useState<OutputTab>("transcript");
  // a file opened from Files edited: the transcript mounts afresh at its first call
  const [focus, setFocus] = useState<{ place: CallPlace; n: number }>();
  const tabs = shownTabs([
    ["prompt", inputs.prompt !== undefined],
    ["inputs", hasInputs(inputs)],
    ["instructions", instructions.length > 0],
    ["transcript", true],
    ["log", true],
    ["files", files.length > 0],
    ["tasks", tasks > 0],
    ["answer", answer],
  ]);
  const shown = tabs.includes(tab) ? tab : "transcript";
  const select = (next: OutputTab) => {
    setFocus(undefined);
    setTab(next);
  };
  const live = step.status !== "finished";
  return (
    <OutputTabs
      tabs={tabs}
      shown={shown}
      counts={{ instructions: instructions.length, files: files.length, tasks }}
      above={above}
      onSelect={select}
    >
      {shown === "prompt" && inputs.prompt !== undefined && <PromptView text={inputs.prompt} />}
      {shown === "inputs" && <InputsView inputs={inputs} />}
      {shown === "instructions" && <InstructionsView instructions={instructions} />}
      {shown === "transcript" && (
        <TranscriptView
          key={`${step.id}:${String(focus?.n ?? 0)}`}
          root={root}
          state={output.state}
          count={output.count}
          live={live}
          focus={focus?.place}
          failure={answer?.isError ? answer.outcome : undefined}
          download={downloadUrl(artifactKey(step, "events.jsonl"))}
          raw={downloadUrl(step.transcript_ref ?? artifactKey(step, "transcript.jsonl"))}
        />
      )}
      {shown === "log" && <Log step={step} />}
      {shown === "files" && (
        <FilesEditedView
          files={files}
          onOpen={(callId) => {
            const place = findCall(root, callId);
            setFocus(place ? { place, n: (focus?.n ?? 0) + 1 } : undefined);
            setTab("transcript");
          }}
        />
      )}
      {shown === "tasks" && <StepTasks step={step} project={project} />}
      {shown === "answer" && answer && (
        <div className="min-h-0 flex-1 overflow-auto">
          <AnswerCard answer={answer} />
        </div>
      )}
    </OutputTabs>
  );
}

/** Any other step: its inputs, its log and the outputs it recorded. */
function PlainOutput({
  step,
  project,
  inputs,
  above,
}: {
  step: Step;
  project: string | undefined;
  inputs: StepInputs;
  above: ReactNode;
}) {
  const [tab, setTab] = useState<OutputTab>("log");
  const changes = useStepChanges(step);
  const files = useMemo(
    () => changes.map((change) => ({ ...change, callId: undefined })),
    [changes],
  );
  const tasks = stepTaskCount(step);
  const outputs = step.outputs && Object.keys(step.outputs).length > 0 ? step.outputs : undefined;
  const tabs = shownTabs([
    ["inputs", hasInputs(inputs)],
    ["log", true],
    ["files", files.length > 0],
    ["tasks", tasks > 0],
    ["answer", outputs],
  ]);
  const shown = tabs.includes(tab) ? tab : "log";
  return (
    <OutputTabs
      tabs={tabs}
      shown={shown}
      counts={{ files: files.length, tasks }}
      above={above}
      onSelect={setTab}
    >
      {shown === "inputs" && <InputsView inputs={inputs} />}
      {shown === "log" && <Log step={step} />}
      {shown === "files" && <FilesEditedView files={files} />}
      {shown === "tasks" && <StepTasks step={step} project={project} />}
      {shown === "answer" && outputs && (
        <div className="min-h-0 flex-1 overflow-auto">
          <JsonBlock value={outputs} label="Copy outputs" />
        </div>
      )}
    </OutputTabs>
  );
}

interface StepOutputProps {
  step: Step;
  /** The run's project, whose tasks the Tasks tab links to. */
  project?: string | undefined;
  steering?: Steering | undefined;
  above?: ReactNode;
}

function StoredOutput({ step, project, steering, above }: StepOutputProps) {
  const inputs = useStepInputs(step);
  return isAgentStep(step) ? (
    <AgentOutput step={step} project={project} inputs={inputs} steering={steering} above={above} />
  ) : (
    <PlainOutput step={step} project={project} inputs={inputs} above={above} />
  );
}

/**
 * Fills its parent's height (a flex column): the shown tab takes whatever the tab bar leaves. `steering` is the run's
 * live list of Add instruction's instructions (the status query's), for those a running step took so far. `above` is
 * what a narrow window's page shows between the tabs' button and the tab (`StepPage`). `filesDeleted`: fact deleted the
 * run's files, so what the step's row holds is all there is to show, and no file is asked for (`DeletedOutput`).
 */
export function StepOutput({
  filesDeleted = false,
  ...props
}: StepOutputProps & { filesDeleted?: boolean }) {
  return filesDeleted ? (
    <DeletedOutput step={props.step} project={props.project} above={props.above} />
  ) : (
    <StoredOutput {...props} />
  );
}
