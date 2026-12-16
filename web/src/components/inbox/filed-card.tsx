import { FiledActions } from "@/components/inbox/filed-actions";
import type { Notification } from "@/components/inbox/model";
import { NotificationTypeIcon } from "@/components/inbox/notification-type-icon";
import { Markdown } from "@/components/markdown";
import { Callout } from "@/components/ui/callout";

// A filed idea's card (`task_filed`), laid out as the Needs you card is, in green: it is news, not a request. Its line
// opens with "Idea.", then the task's first lines, then what to do with it (`FiledActions`) on a line of their own.

/** A rule (which right under a line would make it a heading), or where the task comes from: its run's link says it. */
const LEFT_OUT = /^(?:-{3,}|={3,}|Left by fact run \[.*)$/;

/** The task's first lines as paragraphs: the notification keeps no blank line between them. */
function firstLines(body: string): string {
  return body
    .split("\n")
    .filter((line) => !LEFT_OUT.test(line.trim()))
    .join("\n\n")
    .trim();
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
          {text && <Markdown text={text} project={project} />}
          {project && item.task_key && <FiledActions project={project} taskKey={item.task_key} />}
        </div>
      </Callout>
    </section>
  );
}
