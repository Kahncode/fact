import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { comparisonQuery } from "@/api/comparison-queries";
import { benchmarksQuery, experimentsQuery } from "@/api/improve-queries";
import { projectQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { ComparisonForm, type Filled } from "@/components/improve/comparison-form";
import { COMPARISONS_SUBTITLE } from "@/components/improve/comparisons-view";
import { ImproveNav } from "@/components/improve/improve-nav";
import { Page, PageTitle } from "@/components/page";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { setupsOf, startSetups } from "@/lib/comparison-setups";
import type { NewComparisonSearch } from "@/lib/comparisons";
import { useNarrowFrame } from "@/lib/narrow";

// New comparison (docs/spec/benchmarks.md, Comparisons), `improve/new-comparison`: a page of its own. `?experiment=`
// opens it with that experiment chosen (Compare on its page), `?from=` filled in as a comparison was (Compare again),
// less what is gone since: a variant or a pool no longer declared, a benchmark task deleted.

function filledFrom(
  experiments: readonly Schemas["ExperimentOut"][],
  tasks: readonly Schemas["BenchmarkTaskRow"][],
  pools: readonly string[],
  name: string | undefined,
  from: Schemas["ComparisonOut"] | undefined,
): Filled {
  const experiment = experiments.find((one) => one.name === (from ? from.experiment : name));
  const variants = experiment && Object.keys(experiment.variants);
  const filled = { experiment: experiment?.name ?? "", setups: startSetups(variants, pools) };
  if (!from || (from.experiment !== null && !experiment)) return { ...filled, tasks: [] };
  const known = new Set(tasks.map((task) => task.key));
  return {
    ...filled,
    setups: setupsOf(from, variants ?? [], pools),
    tasks: from.tasks.filter((key) => known.has(key)),
    runsEach: from.runs_each,
  };
}

function NothingToCompare({ project }: { project: string }) {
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
      The project declares no experiment and has one runner pool, so there is nothing to compare.
      Start an experiment from the Experiments view; it can be compared once its PR has merged.
    </Callout>
  );
}

function FormBody({ project, search }: { project: string; search: NewComparisonSearch }) {
  const experiments = useQuery(experimentsQuery(project));
  const tasks = useQuery(benchmarksQuery(project));
  const settings = useQuery(projectQuery(project));
  const from = useQuery({
    ...comparisonQuery(project, search.from ?? 0),
    enabled: search.from !== undefined,
  });
  const reads = [experiments, tasks, settings, ...(search.from === undefined ? [] : [from])];
  if (reads.some((read) => read.isError && read.data === undefined))
    return (
      <ErrorState
        message="Could not load what can be compared."
        onRetry={() => {
          for (const read of reads) if (read.isError) void read.refetch();
        }}
      />
    );
  if (
    !experiments.data ||
    !tasks.data ||
    !settings.data ||
    (search.from !== undefined && !from.data)
  )
    return <Loading label="Loading what can be compared…" />;
  if (settings.data.settings_error)
    return (
      <ErrorState
        message={`Could not read the project's runner pools: ${settings.data.settings_error}`}
        onRetry={() => void settings.refetch()}
      />
    );
  const pools = (settings.data.pools ?? []).map(({ pool }) => pool);
  const declared = experiments.data.filter(
    (one) => one.declared && Object.keys(one.variants).length > 0,
  );
  if (declared.length === 0 && pools.length < 2) return <NothingToCompare project={project} />;
  return (
    <ComparisonForm
      key={`${search.experiment ?? ""}:${String(search.from ?? "")}`}
      project={project}
      experiments={declared}
      pools={pools}
      tasks={tasks.data}
      filled={filledFrom(declared, tasks.data, pools, search.experiment, from.data)}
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
