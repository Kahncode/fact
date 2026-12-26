import type { Schemas } from "@/api/client";
import type { ChatSubject } from "@/components/agent-prompt/chat-prompts";
import {
  DROP_EXPERIMENT,
  RUN_MORE,
  shipVariant,
  tryVariant,
} from "@/components/agent-prompt/default-messages";
import { ResultsChatButton } from "@/components/results-chat/results-chat-button";
import { NEXT_STEPS } from "@/lib/comparisons";
import { DEFAULT_ARM, dropMessage, shipMessage, tryLiveMessage } from "@/lib/improve";

// A comparison's next steps, under its report (docs/spec/benchmarks.md, Results: The report): the one it recommends
// first and primary. Each opens the comparison's chat with its request sent, so there is one way to do it. Those that
// change `.fact/` are an admin's; none is offered once the experiment ended.

type Comparison = Schemas["ComparisonOut"];
type Report = Schemas["ComparisonReportOut"];
type Step = keyof typeof NEXT_STEPS;

const STEPS: readonly Step[] = ["ship", "try_live", "run_more", "drop"];

/** What `step` asks: in fact, and of the person's own agent. */
function asks(step: Step, { experiment }: Comparison, report: Report) {
  const best = report.best_variant;
  const variant = best && best !== DEFAULT_ARM ? best : undefined;
  const edit = (message: string): ChatSubject => ({
    chat: "edit",
    message,
    attached: {
      source: `the comparison's report, run ${report.run_id}`,
      text: `${report.summary}\n\n${report.report}`,
    },
  });
  switch (step) {
    case "ship":
      return {
        message: shipVariant(variant),
        prompt: edit(shipMessage(experiment, variant ?? "<the variant to keep>")),
      };
    case "try_live":
      return {
        message: tryVariant(variant),
        prompt: edit(tryLiveMessage(experiment, variant ?? "<the variant to try>")),
      };
    case "drop":
      return { message: DROP_EXPERIMENT, prompt: edit(dropMessage(experiment)) };
    case "run_more":
      return { message: RUN_MORE };
  }
}

export function NextSteps({
  project,
  comparison,
  report,
}: {
  project: string;
  comparison: Comparison;
  report: Report;
}) {
  const first = report.next_step;
  return [first, ...STEPS.filter((step) => step !== first)].map((step) => (
    <ResultsChatButton
      key={step}
      project={project}
      about={{ subject: "comparison", name: String(comparison.id) }}
      label={NEXT_STEPS[step]}
      {...asks(step, comparison, report)}
      admins={step !== "run_more"}
      variant={step === first ? "default" : "secondary"}
      size="sm"
      disabled={!comparison.declared}
    />
  ));
}
