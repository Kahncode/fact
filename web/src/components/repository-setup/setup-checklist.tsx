import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { StatusChip } from "@/components/ui/chip";
import { installUrlFrom, isInstallUrl, useHere } from "@/lib/github-install";
import { LABELS_CHECK, type RepositorySetup } from "@/lib/repository-setup";

// One repository's setup checklist (docs/design/components-product.md, SetupChecklist): a row per check that did not
// pass, with its title, message and the GitHub page to change it on, then the passed ones on one line. Advice only: fact
// changes no setting, so the one action a row may carry is fact's own label sync (`labelsAction`, on the labels row). A
// link to the App's install (the access row, for a repository it is not on) carries this page, so GitHub's return comes
// back here (lib/github-install.ts).

export function SetupChecklist({
  setup,
  labelsAction,
}: {
  setup: RepositorySetup;
  labelsAction?: ReactNode;
}) {
  const here = useHere();
  const checks = setup.checks ?? [];
  const open = checks.filter((check) => check.status !== "passed");
  const passed = checks.filter((check) => check.status === "passed");
  return (
    <div className="flex flex-col gap-3">
      {open.length > 0 && (
        <ul aria-label={`Setup checks of ${setup.full_name}`} className="flex flex-col divide-y">
          {open.map((check) => (
            <li
              key={check.id}
              aria-label={check.title}
              className="flex flex-col gap-1.5 py-2.5 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:gap-4"
            >
              <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                <span className="flex flex-wrap items-center gap-2 text-sm font-medium">
                  {check.title}
                  {check.status === "unknown" && (
                    <StatusChip status="queued" size="sm">
                      Unknown
                    </StatusChip>
                  )}
                </span>
                <p className="reading text-sm break-words text-muted-foreground">{check.message}</p>
              </div>
              {check.id === LABELS_CHECK && labelsAction}
              <a
                href={isInstallUrl(check.link) ? installUrlFrom(check.link, here) : check.link}
                target="_blank"
                rel="noreferrer"
                className="inline-flex shrink-0 items-center gap-1 text-sm text-sage-ink hover:underline"
              >
                Open on GitHub
                <Icon name="external" className="size-3.5" />
              </a>
            </li>
          ))}
        </ul>
      )}
      {passed.length > 0 && (
        <p className="text-xs text-muted-foreground">
          Passed: {passed.map((check) => check.title).join(", ")}
        </p>
      )}
    </div>
  );
}
