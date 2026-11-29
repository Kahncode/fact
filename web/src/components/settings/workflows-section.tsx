import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { projectWorkflowsQuery } from "@/api/queries";
import { EditOnGitHub } from "@/components/settings/edit-on-github";
import { CodeList, Field, Fields, Section } from "@/components/settings/fields";
import { Empty, ErrorState, Loading } from "@/components/states";

const STAGE_COLUMNS = ["Stage", "Harness", "Model", "Prompt", "Retries"];

function StagesTable({ workflow }: { workflow: Schemas["WorkflowOut"] }) {
  if (workflow.stages.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        Every stage keeps the project&apos;s defaults.
      </p>
    );
  }
  const unset = <span className="text-muted-foreground">—</span>;
  return (
    <div className="overflow-x-auto">
      <table aria-label={`Stages of ${workflow.name}`} className="w-full text-left text-sm">
        <thead>
          <tr className="border-b text-muted-foreground">
            {STAGE_COLUMNS.map((column) => (
              <th key={column} scope="col" className="py-1.5 pr-4 font-normal">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {workflow.stages.map((stage) => (
            <tr key={stage.stage} className="border-b last:border-0">
              <td className="py-1.5 pr-4">
                <code>{stage.stage === "*" ? "* (every stage)" : stage.stage}</code>
              </td>
              <td className="py-1.5 pr-4">{stage.harness ?? unset}</td>
              <td className="py-1.5 pr-4">{stage.model ?? unset}</td>
              <td className="py-1.5 pr-4">
                {stage.prompt ? <code>.fact/prompts/{stage.prompt}.md</code> : unset}
              </td>
              <td className="py-1.5 pr-4">{stage.max_fixes ?? unset}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function WorkflowCard({
  project,
  workflow,
}: {
  project: Schemas["ProjectOut"];
  workflow: Schemas["WorkflowOut"];
}) {
  return (
    <article aria-label={workflow.name} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="font-heading text-lg">
          {workflow.name} <code className="text-sm text-muted-foreground">{workflow.path}</code>
        </h3>
        <EditOnGitHub project={project} path={workflow.path} />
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
export function WorkflowsSection({ project }: { project: Schemas["ProjectOut"] }) {
  const workflows = useQuery(projectWorkflowsQuery(project.name));
  return (
    <Section title="Workflows">
      <p className="text-sm text-muted-foreground">
        Editing here, through a pull request on the default branch, is coming; until then each
        workflow&apos;s file opens on GitHub.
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
