import { Markdown } from "@/components/markdown";
import { Loading } from "@/components/states";
import { CopyButton } from "@/components/ui/copy-button";
import { Heading } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { cn } from "@/lib/utils";

/**
 * A task's description, whole, in a box filling the main column, as a pull request's body: a task's page, an inbox
 * item's task, a benchmark task's copy (`title` says it is one). `placeholder`: the page shows fact's copy of the
 * task, which has no description, while the live read is on its way.
 */
export function Description({
  body,
  title = "Description",
  placeholder = false,
}: {
  body: string;
  title?: string;
  placeholder?: boolean;
}) {
  const text = body.trim();
  return (
    <section aria-label={title} className={cn(CARD, "overflow-hidden")}>
      <div className="flex items-center justify-between gap-2 border-b bg-paper-sunken/50 px-4 py-1.5">
        <Heading level="label" as="h2">
          {title}
        </Heading>
        {!placeholder && text && <CopyButton text={body} label="Copy the description" />}
      </div>
      {placeholder ? (
        <Loading label="Reading the description from the task tracker…" />
      ) : text ? (
        <Markdown text={body} reading={false} className="p-4" />
      ) : (
        <p className="p-4 text-sm text-muted-foreground">No description.</p>
      )}
    </section>
  );
}
