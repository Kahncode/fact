import type { useAnalyzeComparison } from "@/api/comparison-queries";
import type { Schemas } from "@/api/client";
import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";

// Analyze on a comparison that was stopped or ended early (docs/spec/benchmarks.md, Results: The report): it asks for
// the report no such comparison gets by itself, in fact or with the person's agent.

export function AnalyzeComparison({
  project,
  comparison,
  analyze,
}: {
  project: string;
  comparison: Schemas["ComparisonOut"];
  analyze: ReturnType<typeof useAnalyzeComparison>;
}) {
  const start = useAgentStart({
    label: "Analyze",
    project,
    chat: {
      chat: "analyze_comparison",
      id: comparison.id,
      experiment: comparison.experiment,
      setups: comparison.setups.map(({ name }) => name),
    },
    inFact: () => {
      analyze.mutate();
    },
  });
  const coming = (comparison.runs_left_to_score ?? comparison.analysis_run_id ?? null) !== null;
  return (
    <AgentSplitButton label="Analyze" start={start} pending={analyze.isPending} disabled={coming} />
  );
}
