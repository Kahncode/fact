import { useState } from "react";

import type { Schemas } from "@/api/client";
import { LogView } from "@/components/output/log-view";
import { TranscriptView } from "@/components/output/transcript-view";
import { cn } from "@/lib/utils";

// A step attempt's output in its side panel: the log, and for an agent step its transcript first with the log a
// second tab. Both follow the output stream; the download is the artifact file itself.

type Step = Schemas["StepOut"];
type Tab = "transcript" | "log";

/** Where the attempt's file is in the artifact store (`runs/<run>/<stage>/<attempt>/<name>`) while it has no ref. */
function artifactKey(step: Step, name: string): string {
  return ["runs", step.run_id, step.stage_id, String(step.attempt), name].join("/");
}

function downloadUrl(key: string): string {
  return `/api/v1/artifacts/${key.split("/").map(encodeURIComponent).join("/")}`;
}

/** Fills its parent's height (a flex column): the log or transcript takes whatever the tabs leave. */
export function StepOutput({ step }: { step: Step }) {
  const agent = step.kind === "agent" || step.transcript_ref !== null;
  const [tab, setTab] = useState<Tab>(agent ? "transcript" : "log");
  const live = step.status !== "finished";
  const tabs: Tab[] = agent ? ["transcript", "log"] : ["log"];
  const shown = agent ? tab : "log";
  return (
    <section aria-label="Output" className="flex min-h-0 flex-1 flex-col gap-2">
      <div role="tablist" aria-label="Output" className="flex shrink-0 gap-1">
        {tabs.map((name) => (
          <button
            key={name}
            type="button"
            role="tab"
            aria-selected={shown === name}
            onClick={() => {
              setTab(name);
            }}
            className={cn(
              "rounded-md px-2 py-1 text-sm capitalize hover:bg-accent",
              shown === name && "bg-paper-sunken font-semibold",
            )}
          >
            {name}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        aria-label={shown === "log" ? "Log" : "Transcript"}
        className="flex min-h-0 flex-1 flex-col"
      >
        {shown === "transcript" ? (
          <TranscriptView
            key={step.id}
            stepId={step.id}
            live={live}
            download={downloadUrl(step.transcript_ref ?? artifactKey(step, "transcript.jsonl"))}
          />
        ) : (
          <LogView
            key={step.id}
            stepId={step.id}
            live={live}
            download={downloadUrl(step.log_ref ?? artifactKey(step, "output.log"))}
          />
        )}
      </div>
    </section>
  );
}
