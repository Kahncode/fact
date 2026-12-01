import { useMemo, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { FilesEditedView } from "@/components/output/files-edited-view";
import { LogView } from "@/components/output/log-view";
import { JsonBlock } from "@/components/output/fields-view";
import { InputsView, PromptView } from "@/components/output/step-inputs";
import { AnswerCard } from "@/components/output/transcript-items";
import { TranscriptView } from "@/components/output/transcript-view";
import { filesEdited, findCall, type CallPlace } from "@/lib/files-edited";
import { useOutputStream } from "@/lib/output-stream";
import { artifactKey, hasInputs, useStepInputs, type StepInputs } from "@/lib/step-input";
import { buildTranscript, parseMessage } from "@/lib/transcript";
import { cn } from "@/lib/utils";

// A step attempt's output in its side panel, as tabs from what it received to what it gave: for an agent step its
// prompt (as the agent got it), its inputs, its transcript (the first shown), the log, the files the agent edited and
// its answer; for another step its inputs, the log and its outputs. A tab with nothing to show for the step is left
// out. The transcript and log follow the output stream; the download is the artifact file itself.

type Step = Schemas["StepOut"];
type Tab = "prompt" | "inputs" | "transcript" | "log" | "files" | "answer";

const LABELS: Record<Tab, string> = {
  prompt: "Prompt",
  inputs: "Inputs",
  transcript: "Transcript",
  log: "Log",
  files: "Files edited",
  answer: "Output",
};

function downloadUrl(key: string): string {
  return `/api/v1/artifacts/${key.split("/").map(encodeURIComponent).join("/")}`;
}

function Tabs({
  tabs,
  shown,
  onSelect,
  children,
}: {
  tabs: Tab[];
  shown: Tab;
  onSelect: (tab: Tab) => void;
  children: ReactNode;
}) {
  return (
    <section aria-label="Output" className="flex min-h-0 flex-1 flex-col gap-2">
      <div role="tablist" aria-label="Output" className="flex shrink-0 flex-wrap gap-1">
        {tabs.map((name) => (
          <button
            key={name}
            type="button"
            role="tab"
            aria-selected={shown === name}
            onClick={() => {
              onSelect(name);
            }}
            className={cn(
              "rounded-md px-2 py-1 text-sm hover:bg-accent",
              shown === name && "bg-paper-sunken font-semibold",
            )}
          >
            {LABELS[name]}
          </button>
        ))}
      </div>
      <div role="tabpanel" aria-label={LABELS[shown]} className="flex min-h-0 flex-1 flex-col">
        {children}
      </div>
    </section>
  );
}

function Log({ step }: { step: Step }) {
  return (
    <LogView
      key={step.id}
      stepId={step.id}
      live={step.status !== "finished"}
      download={downloadUrl(step.log_ref ?? artifactKey(step, "output.log"))}
    />
  );
}

/** The tabs whose flag is on, in order. */
function shownTabs(flags: [Tab, unknown][]): Tab[] {
  return flags.filter(([, on]) => Boolean(on)).map(([tab]) => tab);
}

function AgentOutput({ step, inputs }: { step: Step; inputs: StepInputs }) {
  const output = useOutputStream(step.id, "transcript", parseMessage);
  const root = useMemo(
    () => buildTranscript(output.items, output.count),
    [output.items, output.count],
  );
  const files = useMemo(() => filesEdited(root), [root]);
  const [tab, setTab] = useState<Tab>("transcript");
  // a file opened from Files edited: the transcript mounts afresh at its first call
  const [focus, setFocus] = useState<{ place: CallPlace; n: number }>();
  const tabs = shownTabs([
    ["prompt", inputs.prompt !== undefined],
    ["inputs", hasInputs(inputs)],
    ["transcript", true],
    ["log", true],
    ["files", files.length > 0],
    ["answer", root.answer],
  ]);
  const shown = tabs.includes(tab) ? tab : "transcript";
  const select = (next: Tab) => {
    setFocus(undefined);
    setTab(next);
  };
  const live = step.status !== "finished";
  return (
    <Tabs tabs={tabs} shown={shown} onSelect={select}>
      {shown === "prompt" && inputs.prompt !== undefined && <PromptView text={inputs.prompt} />}
      {shown === "inputs" && <InputsView inputs={inputs} />}
      {shown === "transcript" && (
        <TranscriptView
          key={`${step.id}:${String(focus?.n ?? 0)}`}
          root={root}
          state={output.state}
          count={output.count}
          live={live}
          focus={focus?.place}
          download={downloadUrl(step.transcript_ref ?? artifactKey(step, "transcript.jsonl"))}
        />
      )}
      {shown === "log" && <Log step={step} />}
      {shown === "files" && (
        <FilesEditedView
          files={files}
          onOpen={(file) => {
            const place = findCall(root, file.callId);
            setFocus(place ? { place, n: (focus?.n ?? 0) + 1 } : undefined);
            setTab("transcript");
          }}
        />
      )}
      {shown === "answer" && root.answer && (
        <div className="min-h-0 flex-1 overflow-auto">
          <AnswerCard answer={root.answer} />
        </div>
      )}
    </Tabs>
  );
}

/** Any other step: its inputs, its log and the outputs it recorded. */
function PlainOutput({ step, inputs }: { step: Step; inputs: StepInputs }) {
  const [tab, setTab] = useState<Tab>("log");
  const outputs = step.outputs && Object.keys(step.outputs).length > 0 ? step.outputs : undefined;
  const tabs = shownTabs([
    ["inputs", hasInputs(inputs)],
    ["log", true],
    ["answer", outputs],
  ]);
  const shown = tabs.includes(tab) ? tab : "log";
  return (
    <Tabs tabs={tabs} shown={shown} onSelect={setTab}>
      {shown === "inputs" && <InputsView inputs={inputs} />}
      {shown === "log" && <Log step={step} />}
      {shown === "answer" && outputs && (
        <div className="min-h-0 flex-1 overflow-auto">
          <JsonBlock value={outputs} label="Copy outputs" />
        </div>
      )}
    </Tabs>
  );
}

/** Fills its parent's height (a flex column): the shown tab takes whatever the tab bar leaves. */
export function StepOutput({ step }: { step: Step }) {
  const inputs = useStepInputs(step);
  const agent = step.kind === "agent" || step.transcript_ref !== null;
  return agent ? (
    <AgentOutput step={step} inputs={inputs} />
  ) : (
    <PlainOutput step={step} inputs={inputs} />
  );
}
