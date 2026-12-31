import { createRoute, redirect } from "@tanstack/react-router";

import { BenchmarkTaskView } from "@/components/improve/benchmark-task";
import { BenchmarksView } from "@/components/improve/benchmarks-view";
import { ComparisonView } from "@/components/improve/comparison-page";
import { ComparisonsView } from "@/components/improve/comparisons-view";
import { ExperimentView } from "@/components/improve/experiment-page";
import { ExperimentsView } from "@/components/improve/experiments-view";
import { NewComparisonView } from "@/components/improve/new-comparison";
import { ScorerView } from "@/components/improve/scorer-page";
import { ScorersView } from "@/components/improve/scorers-view";
import { parseNewComparison } from "@/lib/comparisons";
import { aboutRef } from "@/lib/page-about";
import { parseScorerSearch } from "@/lib/scorer-search";
import { projectRoute } from "@/project-routes";

// A project's Improve tab (docs/spec/experiments.md, The Improve tab), its views picked in its
// sidebar: Benchmarks (`improve/benchmarks`, the tab's default, so `improve` opens it), a benchmark task
// (`improve/benchmarks/<key>`, the key one encoded segment), Comparisons (`improve/comparisons`, one at
// `improve/comparisons/<id>`, the form that starts one at `improve/new-comparison`), Experiments (`improve/experiments`, an experiment at
// `improve/experiments/<name>`) and Scorers (`improve/scorers`, a scorer at `improve/scorers/<name>`, its score
// and its runs' order in the URL).

export const projectImproveRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "improve",
  beforeLoad: ({ params }) => {
    // eslint-disable-next-line @typescript-eslint/only-throw-error -- TanStack Router redirects by throwing
    throw redirect({ to: "/projects/$project/improve/benchmarks", params, replace: true });
  },
});

export const projectBenchmarksRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "improve/benchmarks",
  component: function ProjectBenchmarks() {
    const { project } = projectBenchmarksRoute.useParams();
    return <BenchmarksView project={project} />;
  },
});

export const projectBenchmarkRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "improve/benchmarks/$key",
  staticData: { about: ({ key }) => aboutRef("benchmark", key) },
  component: function ProjectBenchmark() {
    const { project, key } = projectBenchmarkRoute.useParams();
    return <BenchmarkTaskView project={project} taskKey={key} />;
  },
});

export const projectComparisonsRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "improve/comparisons",
  component: function ProjectComparisons() {
    const { project } = projectComparisonsRoute.useParams();
    return <ComparisonsView project={project} />;
  },
});

export const projectComparisonRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "improve/comparisons/$id",
  staticData: { about: ({ id }) => aboutRef("comparison", id) },
  component: function ProjectComparison() {
    const { project, id } = projectComparisonRoute.useParams();
    return <ComparisonView key={id} project={project} id={Number(id)} />;
  },
});

export const projectNewComparisonRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "improve/new-comparison",
  validateSearch: parseNewComparison,
  component: function ProjectNewComparison() {
    const { project } = projectNewComparisonRoute.useParams();
    return <NewComparisonView project={project} search={projectNewComparisonRoute.useSearch()} />;
  },
});

export const projectExperimentsRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "improve/experiments",
  component: function ProjectExperiments() {
    const { project } = projectExperimentsRoute.useParams();
    return <ExperimentsView project={project} />;
  },
});

export const projectExperimentRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "improve/experiments/$name",
  staticData: { about: ({ name }) => aboutRef("experiment", name) },
  component: function ProjectExperiment() {
    const { project, name } = projectExperimentRoute.useParams();
    return <ExperimentView project={project} name={name} />;
  },
});

export const projectScorersRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "improve/scorers",
  component: function ProjectScorers() {
    const { project } = projectScorersRoute.useParams();
    return <ScorersView project={project} />;
  },
});

export const projectScorerRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "improve/scorers/$name",
  validateSearch: parseScorerSearch,
  component: function ProjectScorer() {
    const { project, name } = projectScorerRoute.useParams();
    const navigate = projectScorerRoute.useNavigate();
    return (
      <ScorerView
        project={project}
        name={name}
        search={projectScorerRoute.useSearch()}
        onSearchChange={(search) => void navigate({ search, replace: true })}
      />
    );
  },
});

export const IMPROVE_ROUTES = [
  projectImproveRoute,
  projectBenchmarksRoute,
  projectBenchmarkRoute,
  projectComparisonsRoute,
  projectComparisonRoute,
  projectNewComparisonRoute,
  projectExperimentsRoute,
  projectExperimentRoute,
  projectScorersRoute,
  projectScorerRoute,
] as const;
