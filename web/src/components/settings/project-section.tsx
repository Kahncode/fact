import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { PROJECT_FILE, ViewOnGitHub } from "@/components/settings/edit-on-github";
import { CodeList, Field, Fields, Section } from "@/components/settings/fields";
import { spanOf } from "@/lib/github";

// The project-wide settings of `.fact/project.yaml` (`fact.core.project_config.ProjectConfig`), read-only, in the
// page's sections: General, Repositories, Runner pool and Experiments. The API sends the file's settings as JSON with
// every default filled in, and the lines each top-level setting spans in the file (`settings_lines`).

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
  experiments?: Record<string, { variants: Record<string, { probability: number }> }>;
}

type Project = Schemas["ProjectDetail"];

const HARNESS_ACCOUNTS: Record<string, string> = {
  "claude-code": "Claude subscription (the Claude Code login fact runs with)",
};

/** The settings General shows, by their key in the file. */
const GENERAL_KEYS = [
  "task_source",
  "defaults",
  "require_plan_approval",
  "auto_merge",
  "merge_method",
  "classify",
];

function settingsOf(project: Project): ProjectSettings | undefined {
  return project.settings ? (project.settings as unknown as ProjectSettings) : undefined;
}

/** A section of `.fact/project.yaml` with its pencil at the lines of `keys`. */
function FileSection({
  title,
  project,
  keys,
  children,
}: {
  title: string;
  project: Project;
  keys: readonly string[];
  children: ReactNode;
}) {
  const lines = spanOf(keys.map((key) => project.settings_lines?.[key]));
  return (
    <Section
      title={title}
      action={<ViewOnGitHub project={project} path={PROJECT_FILE} lines={lines} />}
    >
      {children}
    </Section>
  );
}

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

/** The task tracker, agents, plan approval and merging; `controls` (label sync) follow its fields. */
export function GeneralSection({ project, controls }: { project: Project; controls: ReactNode }) {
  const settings = settingsOf(project);
  if (!settings) return null;
  return (
    <FileSection title="General" project={project} keys={GENERAL_KEYS}>
      <Fields>
        <Field term="Task tracker">{tracker(settings.task_source)}</Field>
        <Field term="Default harness">{settings.defaults.harness}</Field>
        <Field term="Default model">{settings.defaults.model}</Field>
        <Field term="Agent account">
          {HARNESS_ACCOUNTS[settings.defaults.harness] ?? settings.defaults.harness}
        </Field>
        <Field term="Plan approval">
          {settings.require_plan_approval ? "Required" : "Not required"}
        </Field>
        <Field term="Auto-merge">{settings.auto_merge ? "On" : "Off"}</Field>
        <Field term="Merge method">{settings.merge_method}</Field>
        <ClassifyPaths classify={settings.classify} />
      </Fields>
      {controls}
    </FileSection>
  );
}

/** The project's repositories; `controls` (the GitHub access check) follow them. */
export function RepositoriesSection({
  project,
  controls,
}: {
  project: Project;
  controls: ReactNode;
}) {
  const settings = settingsOf(project);
  if (!settings) return null;
  return (
    <FileSection title="Repositories" project={project} keys={["repositories"]}>
      <ul aria-label="Repositories" className="flex flex-col gap-1">
        {settings.repositories.map((repo) => (
          <li key={repo.full_name}>
            <code>{repo.full_name}</code>{" "}
            <span className="text-sm text-muted-foreground">
              {repo.role} · {repo.default_branch}
            </span>
          </li>
        ))}
      </ul>
      {controls}
    </FileSection>
  );
}

/** The runner pool the project names (a pool of the factory settings) with its cap and load, from `project.pool`. */
export function RunnerPoolSection({ project }: { project: Project }) {
  const name = settingsOf(project)?.runner_pool;
  if (name === undefined) return null;
  const pool = project.pool;
  const projects = pool?.projects ?? [];
  const others = projects.length > 1 ? ` · shared by ${projects.join(", ")}` : "";
  return (
    <FileSection title="Runner pool" project={project} keys={["runner_pool"]}>
      <Fields>
        {pool ? (
          <>
            <Field term="Pool">
              <code>{pool.pool}</code>{" "}
              <span className="text-sm text-muted-foreground">{pool.kind}</span>
            </Field>
            <Field term="Max concurrent runs">{pool.max_concurrent_runs}</Field>
            <Field term="Active runs">
              {pool.active} of {pool.max_concurrent_runs}
              {others}
            </Field>
          </>
        ) : (
          <Field term="Pool">
            <code>{name}</code> (not defined in the factory settings)
          </Field>
        )}
      </Fields>
    </FileSection>
  );
}

/** The project's experiments, shown only when it declares some. */
export function ExperimentsSection({ project }: { project: Project }) {
  const experiments = Object.entries(settingsOf(project)?.experiments ?? {});
  if (experiments.length === 0) return null;
  return (
    <FileSection title="Experiments" project={project} keys={["experiments"]}>
      <Fields>
        {experiments.map(([name, experiment]) => (
          <Field key={name} term={name}>
            <CodeList
              items={Object.entries(experiment.variants).map(
                ([variant, { probability }]) =>
                  `${variant} ${String(Math.round(probability * 100))}%`,
              )}
            />
          </Field>
        ))}
      </Fields>
    </FileSection>
  );
}
