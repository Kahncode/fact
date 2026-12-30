import type { Schemas } from "@/api/client";
import { CompactNumber } from "@/components/compact-number";
import { DetailRow } from "@/components/run/detail-row";
import { stepCost, stepDuration } from "@/components/run/step-facts";
import { StepTimings } from "@/components/run/step-timings";
import { RelativeTime } from "@/components/relative-time";
import { Callout } from "@/components/ui/callout";
import { CopyBox } from "@/components/ui/copy-button";
import { Heading } from "@/components/ui/heading";
import { StatusDot } from "@/components/ui/status-dot";
import { foldedWarnings } from "@/lib/folded-steps";
import { formatDuration, formatUsd } from "@/lib/format";
import { stepState, stepStatus } from "@/lib/run-status";
import { askedModel, otherModels, othersText, shownModel } from "@/lib/usage";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// A step attempt's details, in its side panel (`step-panel.tsx`) and on its page on a narrow window (`step-page.tsx`):
// status, timings, harness, provider and model (the main one that answered, else the one asked for, named apart where they
// differ; a script's model alone), the harness CLI's version when reported, cost, each model when several answered, an interactive turn's phase timings and outputs.

function Status({ run, step, now }: { run: Pick<Run, "paused">; step: Step; now: Date }) {
  const asked = askedModel(step);
  const others = othersText(otherModels(step));
  return (
    <dl aria-label="Status" className="text-sm">
      <DetailRow term="State">
        <span className="inline-flex items-center gap-1.5">
          <StatusDot status={stepStatus(step, run)} />
          {stepState(step, run)}
        </span>
      </DetailRow>
      <DetailRow term="Executor">{step.executor}</DetailRow>
      {step.harness && (
        <DetailRow term="Harness and model">
          {[step.harness, step.provider, shownModel(step) ?? "default"].filter(Boolean).join(" · ")}
          {others && <span className="block text-xs text-muted-foreground">{others}</span>}
        </DetailRow>
      )}
      {!step.harness && step.served_model && (
        <DetailRow term="Model">{step.served_model}</DetailRow>
      )}
      {asked && <DetailRow term="Model asked for">{asked}</DetailRow>}
      {step.harness_version && (
        <DetailRow term="Harness version">
          <span className="font-mono">{step.harness_version}</span>
        </DetailRow>
      )}
      <DetailRow term="Started">
        {step.started_at ? <RelativeTime value={step.started_at} /> : "Not yet"}
      </DetailRow>
      <DetailRow term="Ended">
        {step.ended_at ? <RelativeTime value={step.ended_at} /> : "—"}
      </DetailRow>
      <DetailRow term="Duration">
        <span className="font-mono">{stepDuration(step, now)}</span>
      </DetailRow>
      <DetailRow term="Human wait">
        <span className="font-mono">{formatDuration(step.wait_seconds)}</span>
      </DetailRow>
    </dl>
  );
}

function Cost({ step }: { step: Step }) {
  return (
    <dl aria-label="Cost" className="text-sm">
      <DetailRow term="Cost">
        <span className="font-mono font-semibold">{stepCost(step)}</span>
      </DetailRow>
      <DetailRow term="Tokens in · out">
        <CompactNumber value={step.tokens_in} /> · <CompactNumber value={step.tokens_out} />
      </DetailRow>
      <DetailRow term="Cache read · write">
        <CompactNumber value={step.cache_read_tokens} /> ·{" "}
        <CompactNumber value={step.cache_write_tokens} />
      </DetailRow>
      {step.turns !== null && (
        <DetailRow term="Turns">
          <CompactNumber value={step.turns} />
        </DetailRow>
      )}
      {step.peak_context_tokens !== null && (
        <DetailRow term="Peak context">
          <CompactNumber value={step.peak_context_tokens} />
        </DetailRow>
      )}
    </dl>
  );
}

/** Each model that answered, with its calls, tokens and cost; nothing when only one did. */
function Models({ step }: { step: Step }) {
  const models = step.served_models ?? [];
  if (models.length < 2) return null;
  return (
    <section aria-label="Models that answered" className="flex flex-col gap-1">
      <Heading level="subsection">Models that answered</Heading>
      <dl className="text-sm">
        {models.map((each) => (
          <DetailRow key={each.model} term={each.model}>
            <span className="font-mono">
              <CompactNumber value={each.calls} /> {each.calls === 1 ? "call" : "calls"} ·{" "}
              <CompactNumber value={each.tokens_in} /> in ·{" "}
              <CompactNumber value={each.tokens_out} /> out ·{" "}
              {typeof each.cost_usd === "number" ? formatUsd(each.cost_usd) : "unknown"}
            </span>
          </DetailRow>
        ))}
      </dl>
    </section>
  );
}

function Outputs({ step }: { step: Step }) {
  if (!step.outputs || Object.keys(step.outputs).length === 0) return null;
  return (
    <section aria-label="Outputs" className="flex flex-col gap-1">
      <Heading level="subsection">Outputs</Heading>
      <CopyBox
        text={JSON.stringify(step.outputs, null, 2)}
        label="Copy outputs"
        className="rounded-md bg-paper-sunken"
        scroll="max-h-96"
      >
        <pre className="overflow-x-auto p-2 text-xs">{JSON.stringify(step.outputs, null, 2)}</pre>
      </CopyBox>
    </section>
  );
}

/** Everything recorded about the attempt, in two columns where its container has room. */
export function StepDetails({
  run,
  step,
  now,
}: {
  run: Pick<Run, "paused">;
  step: Step;
  now: Date;
}) {
  return (
    <div className="grid gap-x-6 gap-y-3 @2xl:grid-cols-2">
      <Status run={run} step={step} now={now} />
      <Cost step={step} />
      <StepTimings step={step} />
      <div className="flex min-w-0 flex-col gap-3 @2xl:col-span-2">
        <Models step={step} />
        <Outputs step={step} />
      </div>
    </div>
  );
}

/** What fact had to cut before the step got it (`inputs.warnings`, from the worker): never hidden in the inputs. */
export function Warnings({ step }: { step: Step }) {
  const warnings = step.inputs?.warnings;
  if (!Array.isArray(warnings) || warnings.length === 0) return null;
  return (
    <section aria-label="Warnings" className="shrink-0">
      <Callout tone="attention">
        <Heading level="label" className="text-ink">
          Input cut before the step got it
        </Heading>
        <ul className="list-disc pl-6">
          {warnings.map((warning) => (
            <li key={String(warning)} className="break-words">
              {String(warning)}
            </li>
          ))}
        </ul>
      </Callout>
    </section>
  );
}

/** What the steps folded into the attempt warned of, such as its checkpoint: a push that failed while the run went on. */
export function FoldedWarnings({ run, step }: { run: Run; step: Step }) {
  const warnings = foldedWarnings(run, step);
  if (warnings.length === 0) return null;
  return (
    <section aria-label="Warnings after it" className="shrink-0">
      <Callout tone="attention">
        <Heading level="label" className="text-ink">
          A step after it warned
        </Heading>
        <ul className="list-disc pl-6">
          {warnings.map((warning) => (
            <li key={warning} className="break-words">
              {warning}
            </li>
          ))}
        </ul>
      </Callout>
    </section>
  );
}
