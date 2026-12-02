import { SetupChecklist } from "@/components/repository-setup/setup-checklist";
import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";
import type { RepositorySetup } from "@/lib/repository-setup";

// The onboarding run's `setup` stage as advice (docs/spec/12-integrations.md, Onboarding a project): each repository's
// setup checklist, which never stopped the run; the person changes what they want on GitHub, now or later in Settings.

export function SetupAdvice({ repositories }: { repositories: RepositorySetup[] }) {
  return (
    <section aria-labelledby="setup-advice" className="flex min-w-0 flex-col gap-3">
      <Heading id="setup-advice" level="section">
        Repository setup
      </Heading>
      <p className="reading text-sm text-muted-foreground">
        Advice only: the onboarding goes on whatever it says. fact changes no repository setting;
        these are yours to change on GitHub, and Settings shows them again once the project is
        active.
      </p>
      {repositories.map((repo) => (
        <Surface key={repo.full_name} className="flex flex-col gap-3">
          <Heading level="subsection">
            <code>{repo.full_name}</code>
          </Heading>
          <SetupChecklist setup={repo} />
        </Surface>
      ))}
    </section>
  );
}
