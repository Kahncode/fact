import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { comparisonQuery } from "@/api/comparison-queries";
import { benchmarksQuery, experimentsQuery } from "@/api/improve-queries";
import { Icon } from "@/components/icons";
import { ComparisonForm, type Filled } from "@/components/improve/comparison-form";
import { COMPARISONS_SUBTITLE } from "@/components/improve/comparisons-view";
import { ImproveNav } from "@/components/improve/improve-nav";
import { Page, PageTitle } from "@/components/page";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import type { NewComparisonSearch } from "@/lib/comparisons";
import { useNarrowFrame } from "@/lib/narrow";

// New comparison (docs/spec/benchmarks.md, Comparisons), `improve/new-comparison`: a page of its own. `?experiment=`
// opens it with that experiment chosen (Compare on its page), `?from=` filled in as a comparison was (Compare again),
// less what is gone since: a variant no longer declared, a benchmark task deleted.

function filledFrom(
  experiments: readonly Schemas["ExperimentOut"][],
  tasks: readonly Schemas["BenchmarkTaskRow"][],
  name: string | undefined,
  from: Schemas["ComparisonOut"] | undefined,
): Filled {
  const experiment = experiments.find((one) => one.name === (from?.experiment ?? name));
  if (!experiment) return { experiment: "", variants: [], tasks: [] };
  const variants = Object.keys(experiment.variants);
  if (!from) return { experiment: experiment.name, variants, tasks: [] };
  const known = new Set(tasks.map((task) => task.key));
  return {
    experiment: experiment.name,
    variants: from.variants.filter((variant) => variants.includes(variant)),
    tasks: from.tasks.filter((key) => known.has(key)),
    runsEach: from.runs_each,
  };
}

function NoExperiment({ project }: { project: string }) {
  const navigate = useNavigate();
  return (
    <Callout
      actions={
        <Button
          variant="secondary"
          size="sm"
          onClick={() =>
            void navigate({ to: "/projects/$project/improve/experiments", params: { project } })
          }
        >
          <Icon name="improve" />
          Experiments
        </Button>
      }
    >
      The project declares no experiment. Start one from the Experiments view; it can be compared
      once its PR has merged.
    </Callout>
  );
}

function FormBody({ project, search }: { project: string; search: NewComparisonSearch }) {
  const experiments = useQuery(experimentsQuery(project));
  const tasks = useQuery(benchmarksQuery(project));
  const from = useQuery({
    ...comparisonQuery(project, search.from ?? 0),
    enabled: search.from !== undefined,
  });
  const reads = [experiments, tasks, ...(search.from === undefined ? [] : [from])];
  if (reads.some((read) => read.isError && read.data === undefined))
    return (
      <ErrorState
        message="Could not load what can be compared."
        onRetry={() => {
          for (const read of reads) if (read.isError) void read.refetch();
        }}
      />
    );
  if (!experiments.data || !tasks.data || (search.from !== undefined && !from.data))
    return <Loading label="Loading what can be compared…" />;
  const declared = experiments.data.filter(
    (one) => one.declared && Object.keys(one.variants).length > 0,
  );
  if (declared.length === 0) return <NoExperiment project={project} />;
  return (
    <ComparisonForm
      key={`${search.experiment ?? ""}:${String(search.from ?? "")}`}
      project={project}
      experiments={declared}
      tasks={tasks.data}
      filled={filledFrom(declared, tasks.data, search.experiment, from.data)}
    />
  );
}

export function NewComparisonView({
  project,
  search = {},
}: {
  project: string;
  search?: NewComparisonSearch;
}) {
  useNarrowFrame({
    back: {
      label: "Comparisons",
      to: "/projects/$project/improve/comparisons",
      params: { project },
    },
  });
  return (
    <Page
      header={<PageTitle title="New comparison" subtitle={COMPARISONS_SUBTITLE} />}
      sidebar={
        <ImproveNav
          project={project}
          view="comparisons"
          sub={{
            label: "New comparison",
            link: { to: "/projects/$project/improve/new-comparison", params: { project } },
          }}
        />
      }
    >
      <FormBody project={project} search={search} />
    </Page>
  );
}
