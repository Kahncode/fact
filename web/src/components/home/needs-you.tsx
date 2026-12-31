import { useQuery } from "@tanstack/react-query";

import { needsYouQuery } from "@/api/inbox-queries";
import { InboxNeedsRow } from "@/components/home/needs-row";
import { HOME_SHOWN, HomeSection, More } from "@/components/home/section";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Surface } from "@/components/ui/surface";

/**
 * A project's home's Inbox (docs/spec/ui-home.md, A project's home): what waits on a person, one row per task, the
 * first few (`HOME_SHOWN`), each opening its item in the project's Inbox, as the heading opens the whole of it. What
 * needs nobody (a failed or finished run's notice) is not here (`needsYouQuery`).
 */
export function NeedsYou({ project }: { project: string }) {
  const list = useQuery(needsYouQuery(project, HOME_SHOWN));
  const rows = list.data?.rows ?? [];
  const total = list.data?.total;
  const link = { to: "/projects/$project/inbox", params: { project } } as const;
  return (
    <HomeSection id="home-needs-you" title="Inbox" count={total} link={link}>
      {list.isPending && <Loading label="Loading the inbox…" />}
      {list.isError && (
        <ErrorState
          message="Could not load the inbox"
          error={list.error}
          onRetry={() => void list.refetch()}
        />
      )}
      {total === 0 && <Empty title="Nothing in your inbox" sketch="coffee" size="small" />}
      {rows.length > 0 && (
        <Surface padding="none" className="flex grow flex-col p-1 max-lg:p-0">
          <ul aria-label="Inbox" className="flex flex-col max-lg:divide-y">
            {rows.map((row) => (
              <InboxNeedsRow
                key={row.key}
                row={row}
                linkTo={(item) => ({ ...link, search: { item } })}
              />
            ))}
          </ul>
          <More hidden={(total ?? 0) - rows.length} link={link} />
        </Surface>
      )}
    </HomeSection>
  );
}
