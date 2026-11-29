import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { projectWorkflowsQuery } from "@/api/queries";
import { DataTable } from "@/components/data-table";
import { PROJECT_FILE, ViewOnGitHub } from "@/components/settings/edit-on-github";
import { CodeList, Field, Fields, Section } from "@/components/settings/fields";
import { Empty, ErrorState, Loading } from "@/components/states";
import type { Column } from "@/lib/table";

type StageSettings = Schemas["WorkflowOut"]["stages"][number];

const UNSET = <span className="text-muted-foreground">—</span>;

const STAGE_COLUMNS: Column<StageSettings>[] = [
  {
    id: "stage",
    header: "Stage",
    cell: (stage) => <code>{stage.stage === "*" ? "* (every stage)" : stage.stage}</code>,
    sort: (stage) => stage.stage,
  },
  {
    id: "harness",
    header: "Harness",
    cell: (stage) => stage.harness ?? UNSET,
    sort: (s) => s.harness,
  },
  { id: "model", header: "Model", cell: (stage) => stage.model ?? UNSET, sort: (s) => s.model },
  {
    id: "prompt",
    header: "Prompt",
    cell: (stage) => (stage.prompt ? <code>.fact/prompts/{stage.prompt}.md</code> : UNSET),
    sort: (stage) => stage.prompt,
  },
  {
    id: "retries",
    header: "Retries",
    cell: (stage) => stage.max_fixes ?? UNSET,
    sort: (stage) => stage.max_fixes,
  },
];

function StagesTable({ workflow }: { workflow: Schemas["WorkflowOut"] }) {
  if (workflow.stages.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        Every stage keeps the project&apos;s defaults.
      </p>
    );
  }
  return (
    <DataTable
      label={`Stages of ${workflow.name}`}
      columns={STAGE_COLUMNS}
      rows={workflow.stages}
      rowKey={(stage) => stage.stage}
    />
  );
}

function WorkflowCard({
  project,
  workflow,
}: {
  project: Schemas["ProjectDetail"];
  workflow: Schemas["WorkflowOut"];
}) {
  return (
    <article aria-label={workflow.name} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="font-heading text-lg">
          {workflow.name} <code className="text-sm text-muted-foreground">{workflow.path}</code>
        </h3>
        <ViewOnGitHub project={project} path={workflow.path} lines={workflow.lines} />
      </div>
      <Fields>
        <Field term="Task types">
          <CodeList items={workflow.types.length ? workflow.types : ["any"]} />
        </Field>
        <Field term="Complexities">
          <CodeList items={workflow.complexities.length ? workflow.complexities : ["any"]} />
        </Field>
      </Fields>
      <StagesTable workflow={workflow} />
    </article>
  );
}

/** Each workflow file's settings (`.fact/workflows/<name>.yaml`), read-only; edits go through GitHub. */
export function WorkflowsSection({ project }: { project: Schemas["ProjectDetail"] }) {
  const workflows = useQuery(projectWorkflowsQuery(project.name));
  return (
    <Section
      title="Workflows"
      action={
        <ViewOnGitHub
          project={project}
          path={PROJECT_FILE}
          lines={project.settings_lines?.workflows}
        />
      }
    >
      <p className="text-sm text-muted-foreground">
        Each workflow&apos;s file opens on GitHub with its pencil; edit the config with Edit on
        GitHub at the top of the page.
      </p>
      {workflows.isPending && <Loading label="Loading workflows…" />}
      {workflows.isError && (
        <ErrorState
          message="Could not load the workflows."
          onRetry={() => void workflows.refetch()}
        />
      )}
      {workflows.data?.error && (
        <ErrorState message={`Could not read the workflow files: ${workflows.data.error}`} />
      )}
      {workflows.data && !workflows.data.error && workflows.data.workflows.length === 0 && (
        <Empty title="No workflow files">
          The project has no <code>.fact/workflows/*.yaml</code>.
        </Empty>
      )}
      {workflows.data?.workflows.map((workflow) => (
        <WorkflowCard key={workflow.name} project={project} workflow={workflow} />
      ))}
    </Section>
  );
}
