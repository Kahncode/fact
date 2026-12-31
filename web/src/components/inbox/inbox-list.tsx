import { placeOf, type InboxRow } from "@/api/inbox-queries";
import { InboxRowView } from "@/components/inbox/inbox-row";
import { NARROW_LIST } from "@/components/inbox/narrow-row";
import { isFactory, type Rows } from "@/components/inbox/use-rows";
import { LoadMore } from "@/components/load-more";
import { ErrorState, Loading, NoMatch } from "@/components/states";
import { Heading } from "@/components/ui/heading";
import { cn } from "@/lib/utils";

export function InboxList({
  found: { pages, rows, loaded },
  empty,
  hideEmpty,
  onClear,
  projectOf,
  cursor,
  selected,
  onOpen,
}: {
  found: Rows;
  /** What an emptied list says. */
  empty: string;
  /** Projects with a problem to fix fill the list above, or are not read: no quiet line under them. */
  hideEmpty: boolean;
  /** Back to the whole list, when a filter or a search emptied it. */
  onClear: (() => void) | undefined;
  projectOf: ((id: number | null | undefined) => string | undefined) | undefined;
  cursor: number | undefined;
  selected: number | undefined;
  onOpen: (id: number) => void;
}) {
  if (!pages.data) {
    if (!pages.isError) return <Loading label="Loading the inbox…" />;
    return (
      <ErrorState
        message="Could not load the inbox"
        error={pages.error}
        onRetry={() => void pages.refetch()}
      />
    );
  }
  if (rows.length === 0) {
    if (!loaded) return <Loading label="Loading the inbox…" />; // another list's, not known empty
    // an inbox with nothing open is `Empty`: here a filter or a search emptied it, a quiet line
    return hideEmpty ? null : <NoMatch title={empty} onClear={onClear} />;
  }
  const itemList = (label: string, shown: readonly InboxRow[]) => (
    <ul aria-label={label} className={cn("flex flex-col gap-0.5", NARROW_LIST)}>
      {shown.map((row) => (
        <InboxRowView
          key={row.key}
          row={row}
          project={projectOf?.(row.item.project_id)}
          active={placeOf([row], cursor) === 0}
          opened={placeOf([row], selected) === 0}
          onOpen={() => {
            onOpen(row.item.id);
          }}
        />
      ))}
    </ul>
  );
  const factory = rows.filter(isFactory);
  const others = rows.filter((row) => !isFactory(row));
  // one shape whatever it holds: factory items read late never mount the rows again
  return (
    <div className="flex flex-col gap-3">
      {factory.length > 0 && (
        <section aria-labelledby="inbox-factory" className="flex flex-col gap-1">
          <Heading id="inbox-factory" level="label" className="lg:px-3">
            Factory
          </Heading>
          {itemList("Factory items", factory)}
        </section>
      )}
      {others.length > 0 && itemList("Items", others)}
      <LoadMore pages={pages} />
    </div>
  );
}
