import { needsYouRows, useOpenNotifications } from "@/components/home/home-data";
import { InboxNeedsRow } from "@/components/home/needs-row";
import { HOME_SHOWN, HomeSection, More } from "@/components/home/section";
import { useInboxTasks } from "@/components/inbox/use-inbox-tasks";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Surface } from "@/components/ui/surface";
import { useFitRows } from "@/lib/use-fit-rows";

/** The most rows the Inbox shows, however tall the Queue beside it. */
const INBOX_MOST = 12;

/**
 * A project's home's Inbox (docs/spec/ui-home.md, A project's home): what waits on a person, one row per task, the
 * first few (`HOME_SHOWN`, or as many as fit beside a taller Queue), each opening its item in the project's Inbox, as
 * the heading opens the whole of it. What needs nobody (a failed or finished run's notice) is not here
 * (`home-data.ts`).
 */
export function NeedsYou({ project }: { project: string }) {
  const list = useOpenNotifications(project);
  const rows = needsYouRows(list.data ?? []);
  const taskOf = useInboxTasks(rows, project);
  const { boxRef, shown, minHeight } = useFitRows(HOME_SHOWN);
  const link = { to: "/projects/$project/inbox", params: { project } } as const;
  return (
    <HomeSection id="home-needs-you" title="Inbox" count={list.data && rows.length} link={link}>
      {list.isPending && <Loading label="Loading the inbox…" />}
      {list.isError && (
        <ErrorState
          message="Could not load the inbox"
          error={list.error}
          onRetry={() => void list.refetch()}
        />
      )}
      {list.data && rows.length === 0 && (
        <Empty title="Nothing in your inbox" sketch="coffee" size="small" />
      )}
      {rows.length > 0 && (
        <Surface padding="none" className="flex grow flex-col p-1 max-lg:p-0">
          <div
            ref={boxRef}
            style={{ minHeight }}
            className="h-0 grow overflow-clip [overflow-clip-margin:4px]"
          >
            <ul aria-label="Inbox" className="flex flex-col max-lg:[&>li+li]:border-t">
              {rows.slice(0, INBOX_MOST).map((row, index) => (
                <InboxNeedsRow
                  key={row.key}
                  row={row}
                  task={taskOf(row)}
                  linkTo={(item) => ({ ...link, search: { item } })}
                  unseen={index >= shown}
                />
              ))}
            </ul>
          </div>
          <More hidden={rows.length - Math.min(shown, INBOX_MOST)} link={link} />
        </Surface>
      )}
    </HomeSection>
  );
}
