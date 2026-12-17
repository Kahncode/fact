import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { PROJECT_FILE, ViewOnGitHub } from "@/components/settings/edit-on-github";
import { CodeList, Field, Fields, Section } from "@/components/settings/fields";
import { formatUsd } from "@/lib/format";
import { spanOf } from "@/lib/github";

// The project-wide settings of `.fact/project.yaml` (`fact.core.project_config.ProjectConfig`), read-only, in the
// page's sections: General, Repositories, Runner pool, Daily budget and Experiments. The API sends the file's settings as JSON with
// every default filled in, and the lines each top-level setting spans in the file (`settings_lines`).

interface ProjectSettings {
  task_source: { type: "github"; repo: string } | null; // null: internal tasks only
  repositories: { full_name: string; role: string; default_branch: string }[];
  runner_pool: string; // one of the pools it declares (`pools`), by name
  experiments?: Record<string, { variants: Record<string, { probability: number }> }>;
}

type Project = Schemas["ProjectDetail"];

/** The settings General shows, by their key in the file. */
const GENERAL_KEYS = ["task_source"];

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
  return source ? (
    <>
      GitHub Issues on <code>{source.repo}</code>
    </>
  ) : (
    "None: scheduled tasks only"
  );
}

/** The task tracker and agents. */
export function GeneralSection({ project }: { project: Project }) {
  const settings = settingsOf(project);
  if (!settings) return null;
  return (
    <FileSection title="General" project={project} keys={GENERAL_KEYS}>
      <Fields>
        <Field term="Task tracker">{tracker(settings.task_source)}</Field>
        <Field term="Agent harnesses">In each workflow&apos;s code</Field>
      </Fields>
    </FileSection>
  );
}

/** The project's repositories. */
export function RepositoriesSection({ project }: { project: Project }) {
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
    </FileSection>
  );
}

/** The project's runner pool (one it declares, keyed `<project>/<pool>`) with its cap and load, from `project.pool`. */
export function RunnerPoolSection({ project }: { project: Project }) {
  const name = settingsOf(project)?.runner_pool;
  if (name === undefined) return null;
  const pool = project.pool;
  return (
    <FileSection title="Runner pool" project={project} keys={["pools", "runner_pool"]}>
      <Fields>
        {pool ? (
          <>
            <Field term="Pool">
              <code>{pool.pool}</code>{" "}
              <span className="text-sm text-muted-foreground">{pool.pool_type}</span>
            </Field>
            <Field term="Max concurrent runs">{pool.max_concurrent_runs}</Field>
            <Field term="Active runs">
              {pool.active} of {pool.max_concurrent_runs}
            </Field>
          </>
        ) : (
          <Field term="Pool">
            <code>{name}</code> (its settings not read yet)
          </Field>
        )}
      </Fields>
    </FileSection>
  );
}

/** Today's spend, from `project.spend`, as it stands against the budget: whether the budget holds the project. */
function budgetState(spend: NonNullable<Project["spend"]>): string {
  if (spend.held) return "Reached: no new task starts and runs hold until 00:00 UTC";
  if (spend.lifted) return "Lifted for today by an admin";
  return "Under the budget";
}

/** The project's daily budget (`budget_usd_per_day`) and what it spent since 00:00 UTC. */
export function BudgetSection({ project }: { project: Project }) {
  const spend = project.spend;
  if (!settingsOf(project) || !spend) return null;
  const budget = spend.budget_usd;
  const share =
    budget && Number(budget) > 0
      ? Math.round((Number(spend.spent_usd) / Number(budget)) * 100)
      : null;
  return (
    <FileSection title="Daily budget" project={project} keys={["budget_usd_per_day"]}>
      <Fields>
        <Field term="Budget">
          {budget === null ? "None: no limit" : `${formatUsd(budget)} a day`}
        </Field>
        <Field term="Spent today">
          {formatUsd(spend.spent_usd)}
          {budget !== null && ` of ${formatUsd(budget)}`}
          {share !== null && ` (${String(share)}%)`}{" "}
          <span className="text-sm text-muted-foreground">since 00:00 UTC</span>
        </Field>
        {spend.unknown_steps > 0 && (
          <Field term="Unknown cost">
            {spend.unknown_steps} {spend.unknown_steps === 1 ? "step" : "steps"} reported no cost:
            they count nothing
          </Field>
        )}
        {budget !== null && <Field term="State">{budgetState(spend)}</Field>}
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
