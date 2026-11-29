import type { Schemas } from "@/api/client";
import { EditOnGitHub } from "@/components/settings/edit-on-github";
import { CodeList, Field, Fields, Section } from "@/components/settings/fields";
import { ErrorState } from "@/components/states";

export const PROJECT_FILE = ".fact/project.yaml";

// The fields of `.fact/project.yaml` the page shows (`fact.core.project_config.ProjectConfig`); the API sends the
// file's settings as JSON with every default filled in.
interface ProjectSettings {
  task_source: { kind: "files" | "github"; path: string; repo: string | null };
  repositories: { full_name: string; role: string; default_branch: string }[];
  defaults: { harness: string; model: string };
  runner_pool: string; // a runner pool of the factory settings, by name
  require_plan_approval: boolean;
  auto_merge: boolean;
  merge_method: string;
  classify: {
    schema_paths: string[];
    api_paths: string[];
    always_review_paths: string[];
    review_spec_ambiguous: boolean;
  };
}

const HARNESS_ACCOUNTS: Record<string, string> = {
  "claude-code": "Claude subscription (the Claude Code login fact runs with)",
};

function tracker(source: ProjectSettings["task_source"]) {
  return source.kind === "github" ? (
    <>
      GitHub Issues on <code>{source.repo}</code>
    </>
  ) : (
    <>
      Task files in <code>{source.path}</code>
    </>
  );
}

function Repositories({ repos }: { repos: ProjectSettings["repositories"] }) {
  return (
    <ul className="flex flex-col gap-1">
      {repos.map((repo) => (
        <li key={repo.full_name}>
          <code>{repo.full_name}</code>{" "}
          <span className="text-sm text-muted-foreground">
            {repo.role} · {repo.default_branch}
          </span>
        </li>
      ))}
    </ul>
  );
}

function ClassifyPaths({ classify }: { classify: ProjectSettings["classify"] }) {
  return (
    <>
      <Field term="Schema paths">
        <CodeList items={classify.schema_paths} />
      </Field>
      <Field term="API paths">
        <CodeList items={classify.api_paths} />
      </Field>
      <Field term="Always review">
        <CodeList items={classify.always_review_paths} />
      </Field>
      <Field term="Review an ambiguous spec">{classify.review_spec_ambiguous ? "Yes" : "No"}</Field>
    </>
  );
}

function RunnerPool({
  name,
  pool,
}: {
  name: string;
  pool: Schemas["PoolLoad"] | null | undefined;
}) {
  if (!pool) {
    return (
      <Field term="Runner pool">
        <code>{name}</code> (not defined in the factory settings)
      </Field>
    );
  }
  const projects = pool.projects ?? [];
  const others = projects.length > 1 ? ` · shared by ${projects.join(", ")}` : "";
  return (
    <>
      <Field term="Runner pool">
        <code>{pool.pool}</code> <span className="text-sm text-muted-foreground">{pool.kind}</span>
      </Field>
      <Field term="Max concurrent runs">{pool.max_concurrent_runs}</Field>
      <Field term="Active runs">
        {pool.active} of {pool.max_concurrent_runs}
        {others}
      </Field>
    </>
  );
}

function SettingsFields({
  settings,
  pool,
}: {
  settings: ProjectSettings;
  pool: Schemas["PoolLoad"] | null | undefined;
}) {
  return (
    <Fields>
      <Field term="Task tracker">{tracker(settings.task_source)}</Field>
      <Field term="Repositories">
        <Repositories repos={settings.repositories} />
      </Field>
      <Field term="Default harness">{settings.defaults.harness}</Field>
      <Field term="Default model">{settings.defaults.model}</Field>
      <Field term="Agent account">
        {HARNESS_ACCOUNTS[settings.defaults.harness] ?? settings.defaults.harness}
      </Field>
      <RunnerPool name={settings.runner_pool} pool={pool} />
      <Field term="Plan approval">
        {settings.require_plan_approval ? "Required" : "Not required"}
      </Field>
      <Field term="Auto-merge">{settings.auto_merge ? "On" : "Off"}</Field>
      <Field term="Merge method">{settings.merge_method}</Field>
      <ClassifyPaths classify={settings.classify} />
    </Fields>
  );
}

/** The project-wide settings of `.fact/project.yaml`, read-only; edits go through GitHub. */
export function ProjectSection({ project }: { project: Schemas["ProjectDetail"] }) {
  return (
    <Section title="Project" action={<EditOnGitHub project={project} path={PROJECT_FILE} />}>
      {project.settings ? (
        <SettingsFields
          settings={project.settings as unknown as ProjectSettings}
          pool={project.pool}
        />
      ) : (
        <ErrorState
          message={`Could not read ${PROJECT_FILE}: ${project.settings_error ?? "unknown error"}`}
        />
      )}
    </Section>
  );
}
