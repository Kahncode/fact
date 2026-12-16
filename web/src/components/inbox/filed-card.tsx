import { FiledActions } from "@/components/inbox/filed-actions";
import type { Notification } from "@/components/inbox/model";
import { NotificationTypeIcon } from "@/components/inbox/notification-type-icon";
import { Markdown } from "@/components/markdown";
import { Callout } from "@/components/ui/callout";

// A filed idea's card (`task_filed`), laid out as the Needs you card is, in green: it is news, not a request. Its line
// opens with "Idea.", then the task's first lines, then what to do with it (`FiledActions`) on a line of their own.

/** Its headings read as its text: the card's own title is the item's. */
const PLAIN_HEADINGS =
  "[&_h1]:text-sm [&_h1]:font-medium [&_h2]:text-sm [&_h2]:font-medium [&_h3]:text-sm [&_h3]:font-medium";

/** The task's first lines: their blank lines are gone, and a rule right under a line would make it a heading. */
function firstLines(body: string): string {
  return body.trim().replace(/\n-{3,}\n/g, "\n\n---\n\n");
}

export function FiledCard({ item, project }: { item: Notification; project: string | undefined }) {
  const text = firstLines(item.body);
  return (
    <section aria-label="Idea">
      <Callout tone="success" icon={null}>
        <div className="flex flex-col gap-2">
          <p className="flex min-w-0 items-center gap-2">
            <NotificationTypeIcon item={item} className="size-5" />
            <span>
              <span className="font-semibold">Idea.</span> A run left this for later.
            </span>
          </p>
          {text && <Markdown text={text} project={project} className={PLAIN_HEADINGS} />}
          {project && item.task_key && <FiledActions project={project} taskKey={item.task_key} />}
        </div>
      </Callout>
    </section>
  );
}
