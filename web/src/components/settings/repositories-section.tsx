import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { repositoryConfirmationsQuery, repositorySetupQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { SetupChecklist } from "@/components/repository-setup/setup-checklist";
import { ConfirmRepository } from "@/components/settings/confirm-repository";
import { Section } from "@/components/settings/fields";
import { SyncLabels } from "@/components/settings/sync-labels";
import { ErrorState } from "@/components/states";
import { StatusChip } from "@/components/ui/chip";
import type { RepositorySetup } from "@/lib/repository-setup";
import type { Status } from "@/lib/status";

// Settings' Repositories (docs/spec/ui-settings.md, Sections): one row per repository of the project, with what it
// needs from a person: its confirmation (docs/spec/project-isolation.md), or the setup checks that did not pass
// (docs/spec/github.md, Repository setup). A row that needs something starts open.

type Project = Schemas["ProjectDetail"];
type Waiting = Schemas["WaitingRepository"];

interface TaskSource {
  repo: string;
}

const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();

function rowState(
  setup: RepositorySetup | undefined,
  waiting: Waiting | undefined,
): { status: Status; label: string; needs: boolean } | undefined {
  if (waiting) return { status: "waiting", label: "To confirm", needs: true };
  if (!setup) return undefined;
  const count = (status: string) =>
    (setup.checks ?? []).filter((check) => check.status === status).length;
  const advice = count("advice");
  if (advice > 0) {
    const label = `${String(advice)} ${advice === 1 ? "suggestion" : "suggestions"}`;
    return { status: "waiting", label, needs: true };
  }
  const unknown = count("unknown");
  if (unknown > 0) return { status: "queued", label: `${String(unknown)} unknown`, needs: false };
  return { status: "passed", label: "All set", needs: false };
}

function RepositoryRow({
  project,
  name,
  setup,
  waiting,
}: {
  project: Project;
  name: string;
  setup: RepositorySetup | undefined;
  waiting: Waiting | undefined;
}) {
  const source = project.settings?.task_source as TaskSource | null | undefined;
  const role = project.repositories.find((repo) => same(repo.full_name, name))?.role;
  const facts = [
    same(project.home_repo, name) && "Home",
    role ?? waiting?.role,
    source && same(source.repo, name) && "tasks come from GitHub Issues here",
  ].filter(Boolean);
  const state = rowState(setup, waiting);
  return (
    <li aria-label={name} className="py-2.5 first:pt-0 last:pb-0">
      <details open={state?.needs ?? false} className="group">
        <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1 rounded-md outline-none select-none focus-visible:ring-[3px] focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
          <div className="min-w-40 flex-1">
            <code className="text-sm break-words">{name}</code>
            <p className="text-xs text-muted-foreground">{facts.join(" · ")}</p>
          </div>
          {state && (
            <StatusChip status={state.status} size="sm">
              {state.label}
            </StatusChip>
          )}
          <Icon name="more" className="text-ink-muted transition-transform group-open:rotate-90" />
        </summary>
        <div className="mt-3 flex flex-col gap-4 border-l-2 pl-4">
          {waiting && <ConfirmRepository project={project.name} repo={waiting} />}
          {setup ? (
            <SetupChecklist
              setup={setup}
              labelsAction={setup.task_repository && <SyncLabels project={project.name} />}
            />
          ) : (
            !waiting && <p className="text-sm text-muted-foreground">Setup not read yet.</p>
          )}
        </div>
      </details>
    </li>
  );
}

export function RepositoriesSection({ project }: { project: Project }) {
  const setup = useQuery(repositorySetupQuery(project.name));
  const confirmations = useQuery(repositoryConfirmationsQuery(project.name));
  const setups = setup.data?.repositories ?? [];
  const waiting = confirmations.data?.waiting ?? [];
  // the config may name a repository the project's row does not hold yet: one that waits is listed too
  const names = [...project.repositories, ...setups, ...waiting]
    .map((repo) => repo.full_name)
    .filter((name, index, all) => all.findIndex((other) => same(other, name)) === index);
  return (
    <Section title="Repositories">
      <ul aria-label="Repositories" className="flex flex-col divide-y">
        {names.map((name) => (
          <RepositoryRow
            key={name}
            project={project}
            name={name}
            setup={setups.find((repo) => same(repo.full_name, name))}
            waiting={waiting.find((repo) => same(repo.full_name, name))}
          />
        ))}
      </ul>
      {project.settings && project.settings.task_source === null && (
        <p className="text-sm text-muted-foreground">
          No task tracker: this project runs scheduled tasks only.
        </p>
      )}
      {setup.isError && (
        <ErrorState
          message="Could not read the repository setup"
          error={setup.error}
          onRetry={() => void setup.refetch()}
        />
      )}
      {confirmations.isError && (
        <ErrorState
          message="Could not read the repositories waiting for confirmation"
          error={confirmations.error}
          onRetry={() => void confirmations.refetch()}
        />
      )}
    </Section>
  );
}
