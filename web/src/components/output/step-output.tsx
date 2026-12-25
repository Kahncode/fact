import { useId, useMemo, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { FilesEditedView } from "@/components/output/files-edited-view";
import { LogView } from "@/components/output/log-view";
import { JsonBlock } from "@/components/output/fields-view";
import { InputsView, PromptView } from "@/components/output/step-inputs";
import { InstructionsView } from "@/components/output/step-instructions";
import { AnswerCard } from "@/components/output/transcript-items";
import { TranscriptView } from "@/components/output/transcript-view";
import { NarrowOutput } from "@/components/output/narrow-output";
import { StepTasks } from "@/components/run/step-tasks";
import { ContentTabs } from "@/components/ui/content-tabs";
import { filesEdited, findCall, useStepChanges, type CallPlace } from "@/lib/files-edited";
import type { IconName } from "@/lib/icons";
import { useNarrow } from "@/lib/narrow";
import { useOutputStream } from "@/lib/output-stream";
import { artifactKey, hasInputs, useStepInputs, type StepInputs } from "@/lib/step-input";
import { stepAnswer } from "@/lib/step-answer";
import { stepInstructions } from "@/lib/step-instructions";
import { stepTaskCount } from "@/lib/step-tasks";
import { buildTranscript, parseEvent } from "@/lib/transcript";

// A step attempt's output in its side panel, as tabs from what it received to what it gave: for an agent step its
// prompt (as the agent got it), its inputs, the instructions people gave that its session received, its
// transcript (the first shown), the log, the files the step changed in git, the tasks it filed and its answer; for
// another step its inputs, the log, the files it changed (a writing `Script`), the tasks it filed and its outputs. A
// tab with nothing to show for the step is left out. The transcript (fact's transcript events) and log follow the output stream; the download is the artifact file
// itself. On a narrow window the tabs are one button (`NarrowOutput`). The transcript's Download is a menu that also offers the raw transcript (the harness's own output).

type Step = Schemas["StepOut"];
type Tab =
  "prompt" | "inputs" | "instructions" | "transcript" | "log" | "files" | "tasks" | "answer";
type Steering = readonly Schemas["SteeringStatus"][];

const TABS: Record<Tab, { label: string; icon: IconName }> = {
  prompt: { label: "Prompt", icon: "instruct" },
  inputs: { label: "Inputs", icon: "queue" },
  instructions: { label: "Instructions", icon: "user" },
  transcript: { label: "Transcript", icon: "agent" },
  log: { label: "Log", icon: "script" },
  files: { label: "Files edited", icon: "edit" },
  tasks: { label: "Tasks", icon: "tasks" },
  answer: { label: "Output", icon: "done" },
};

function downloadUrl(key: string): string {
  return `/api/v1/artifacts/${key.split("/").map(encodeURIComponent).join("/")}`;
}

function Tabs({
  tabs,
  shown,
  counts = {},
  above,
  onSelect,
  children,
}: {
  tabs: Tab[];
  shown: Tab;
  /** How many things a tab holds, in a narrow window's sheet. */
  counts?: Partial<Record<Tab, number>>;
  above: ReactNode;
  onSelect: (tab: Tab) => void;
  children: ReactNode;
}) {
  const id = useId();
  if (useNarrow()) {
    const options = tabs.map((name) => ({ id: name, ...TABS[name], count: counts[name] }));
    return (
      <NarrowOutput tabs={options} shown={shown} above={above} onSelect={onSelect}>
        {children}
      </NarrowOutput>
    );
  }
  return (
    <section aria-label="Output" className="flex min-h-0 flex-1 flex-col gap-2">
      <ContentTabs
        label="Output"
        tabs={tabs.map((name) => ({ id: name, label: TABS[name].label }))}
        value={shown}
        onChange={onSelect}
        tabId={(name) => `${id}-tab-${name}`}
        panelId={(name) => `${id}-panel-${name}`}
      />
      <div
        role="tabpanel"
        id={`${id}-panel-${shown}`}
        aria-labelledby={`${id}-tab-${shown}`}
        className="flex min-h-0 flex-1 flex-col"
      >
        {children}
      </div>
    </section>
  );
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

/** The tabs whose flag is on, in order. */
function shownTabs(flags: [Tab, unknown][]): Tab[] {
  return flags.filter(([, on]) => Boolean(on)).map(([tab]) => tab);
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
  const [tab, setTab] = useState<Tab>("transcript");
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
  const select = (next: Tab) => {
    setFocus(undefined);
    setTab(next);
  };
  const live = step.status !== "finished";
  return (
    <Tabs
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
    </Tabs>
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
  const [tab, setTab] = useState<Tab>("log");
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
    <Tabs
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
    </Tabs>
  );
}

/**
 * Fills its parent's height (a flex column): the shown tab takes whatever the tab bar leaves. `steering` is the run's
 * live list of Add instruction's instructions (the status query's), for those a running step took so far. `above` is
 * what a narrow window's page shows between the tabs' button and the tab (`StepPage`).
 */
export function StepOutput({
  step,
  project,
  steering,
  above,
}: {
  step: Step;
  /** The run's project, whose tasks the Tasks tab links to. */
  project?: string | undefined;
  steering?: Steering | undefined;
  above?: ReactNode;
}) {
  const inputs = useStepInputs(step);
  const agent = step.executor === "agent" || step.transcript_ref !== null;
  return agent ? (
    <AgentOutput step={step} project={project} inputs={inputs} steering={steering} above={above} />
  ) : (
    <PlainOutput step={step} project={project} inputs={inputs} above={above} />
  );
}
