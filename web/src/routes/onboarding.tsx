import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { editQuery } from "@/api/edit-queries";
import { onboardingQuery } from "@/api/onboarding-queries";
import { FillMain } from "@/components/fill-main";
import { AbandonButton } from "@/components/onboarding/abandon";
import { ProjectLive } from "@/components/onboarding/project-live";
import { SetupChat } from "@/components/onboarding/setup-chat";
import { Page, PageTitle } from "@/components/page";
import { ErrorState, Loading } from "@/components/states";
import { useAllowed } from "@/lib/access";
import { PAGE_CLASSES } from "@/lib/page";
import { SessionVariantContext } from "@/lib/session-variant";
import { cn } from "@/lib/utils";

// `/projects/<project>/onboarding` (docs/spec/onboarding.md, The page): the first page a new project's person sees, one
// thing at a time. While the project is onboarding, the setup's chat (`SetupChat`), up to its PR's merge; once its home
// holds a valid `.fact/` the project is live, and the page offers Connect a runner (`ProjectLive`), then its Home. The
// run behind the chat is the factory's own and is never named here.

/** The setup, until the project is live: its chat as tall as the window, Abandon at its bottom left. */
function Setup({
  project,
  problem,
  onAbandoned,
}: {
  project: string;
  problem: string | null | undefined;
  onAbandoned: () => Promise<void>;
}) {
  const { admin } = useAllowed();
  const edit = useQuery(editQuery(project));
  return (
    <FillMain>
      <div className={cn("flex min-h-0 flex-col gap-4 pt-6 pb-10 lg:h-full", PAGE_CLASSES.narrow)}>
        <PageTitle title={`Set up ${project}`} />
        {edit.isPending && <Loading label="Loading the setup…" size="page" />}
        {edit.isError && (
          <ErrorState
            message={`Could not load the setup: ${edit.error.message}`}
            onRetry={() => void edit.refetch()}
          />
        )}
        {edit.data && (
          // a new run is a new session: its composer and its reads start afresh
          <SetupChat
            key={edit.data.run_id ?? "none"}
            project={project}
            edit={edit.data}
            problem={problem}
            abandon={
              admin && (
                <AbandonButton
                  project={project}
                  hasPr={Boolean(edit.data.pr)}
                  onAbandoned={onAbandoned}
                />
              )
            }
          />
        )}
      </div>
    </FillMain>
  );
}

export function OnboardingPage({
  project,
  onAbandoned,
}: {
  project: string;
  onAbandoned: () => Promise<void>;
}) {
  const client = useQueryClient();
  const onboarding = useQuery(onboardingQuery(project));
  const live = onboarding.data?.status === "active";
  // the rest of the app learns it too: the header's tabs, the project's other pages
  useEffect(() => {
    if (live) void client.invalidateQueries({ queryKey: ["projects"] });
  }, [live, client]);
  if (onboarding.isPending || onboarding.isError) {
    return (
      <Page title={`Set up ${project}`} width="narrow">
        {onboarding.isError ? (
          <ErrorState
            message="Could not load the setup."
            onRetry={() => void onboarding.refetch()}
          />
        ) : (
          <Loading label="Loading the setup…" size="page" />
        )}
      </Page>
    );
  }
  if (live) {
    return (
      <main className={cn("flex flex-col gap-6 py-6 sm:py-8", PAGE_CLASSES.narrow)}>
        <ProjectLive project={project} />
      </main>
    );
  }
  return (
    <SessionVariantContext value="setup">
      <Setup project={project} problem={onboarding.data.config_problem} onAbandoned={onAbandoned} />
    </SessionVariantContext>
  );
}
