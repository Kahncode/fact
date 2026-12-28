import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { projectWorkflowsQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { Section } from "@/components/settings/fields";
import { Empty, ErrorState, Loading } from "@/components/states";
import { baseFileUrl, viewOnGitHubUrl } from "@/lib/github";

// Settings' Workflows (docs/spec/ui-settings.md, Sections): one row per workflow, whose it is and its file on GitHub.
// What a workflow does is its code, read there; how it performs is on Insights.

type Workflow = Schemas["WorkflowOut"];

/** The base's name when a project extends fact's own workflows (`extends: stock`). */
const STOCK = "stock";

function about(workflow: Workflow): string {
  const base = workflow.base?.name;
  const whose = !base
    ? "Your own"
    : base === STOCK
      ? "fact's stock workflow"
      : `From the base ${base}`;
  const byPerson = workflow.change_sets.some((step) => step.auto_merge === false);
  return byPerson ? `${whose} · a person merges` : whose;
}

function WorkflowRow({
  project,
  workflow,
}: {
  project: Schemas["ProjectDetail"];
  workflow: Workflow;
}) {
  const { base, path, lines } = workflow;
  return (
    <li
      aria-label={workflow.name}
      className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5 first:pt-0 last:pb-0"
    >
      <div className="min-w-40 flex-1">
        <p className="font-medium">{workflow.name}</p>
        <p className="text-xs text-muted-foreground">{about(workflow)}</p>
      </div>
      <a
        href={base ? baseFileUrl(base, path, lines) : viewOnGitHubUrl(project, path, lines)}
        target="_blank"
        rel="noreferrer"
        aria-label={`Open ${path} on GitHub`}
        className="inline-flex items-center gap-1 font-mono text-sm text-sage-ink hover:underline"
      >
        {path.slice(path.lastIndexOf("/") + 1)}
        <Icon name="external" className="size-3.5" />
      </a>
    </li>
  );
}

export function WorkflowsSection({ project }: { project: Schemas["ProjectDetail"] }) {
  const workflows = useQuery(projectWorkflowsQuery(project.name));
  const { error, workflows: found = [] } = workflows.data ?? {};
  return (
    <Section title="Workflows">
      {workflows.isPending && <Loading label="Loading the workflows…" />}
      {workflows.isError && (
        <ErrorState
          message="Could not load the workflows"
          error={workflows.error}
          onRetry={() => void workflows.refetch()}
        />
      )}
      {error && <ErrorState message={`Could not read the workflow files: ${error}`} />}
      {workflows.data && !error && found.length === 0 && (
        <Empty title="No workflow files" sketch="folder" size="section">
          Where do we start?
        </Empty>
      )}
      {found.length > 0 && (
        <ul className="flex flex-col divide-y">
          {found.map((workflow) => (
            <WorkflowRow key={workflow.name} project={project} workflow={workflow} />
          ))}
        </ul>
      )}
    </Section>
  );
}
