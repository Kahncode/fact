import type { Schemas } from "@/api/client";
import { TaskLink } from "@/components/links";
import { RelativeTime } from "@/components/relative-time";
import { Description } from "@/components/tasks/description";
import { None, Section } from "@/components/tasks/sidebar-section";
import { shortVersion } from "@/lib/improve";

// A benchmark task's Task tab: what its runs are asked, as a task's page shows it, beside where it came from and the
// commit each repository starts at.

type Task = Schemas["BenchmarkTaskOut"];

/** The commit each repository starts at, on GitHub; the repository named only when there are several. */
function Bases({ bases }: { bases: Record<string, string> }) {
  const all = Object.entries(bases);
  if (all.length === 0) return <None />;
  return (
    <ul className="flex flex-col gap-0.5">
      {all.map(([repo, sha]) => (
        <li key={repo}>
          <a
            href={`https://github.com/${repo}/commit/${sha}`}
            target="_blank"
            rel="noreferrer"
            className="font-mono text-sage-ink hover:underline"
          >
            {all.length > 1 && `${repo.split("/").pop() ?? repo} `}
            {shortVersion(sha)}
          </a>
        </li>
      ))}
    </ul>
  );
}

export function BenchmarkText({ project, task }: { project: string; task: Task }) {
  return (
    <div className="grid items-start gap-8 xl:grid-cols-[minmax(0,1fr)_232px]">
      <Description
        body={task.body}
        title={task.copied_from ? "Description, as copied" : "Description"}
      />
      <dl
        aria-label="About the benchmark task"
        className="flex min-w-0 flex-col max-lg:rounded-md max-lg:border max-lg:bg-card max-lg:px-4 max-lg:py-3"
      >
        <Section term="Copied from">
          {task.copied_from ? (
            <TaskLink project={project} taskKey={task.copied_from} />
          ) : (
            <span className="text-muted-foreground">Written by hand</span>
          )}
        </Section>
        <Section term="Type">{task.work_type ?? <None />}</Section>
        <Section term="Complexity">{task.complexity ?? <None />}</Section>
        <Section term="Starts at">
          <Bases bases={task.base_sha ?? {}} />
        </Section>
        <Section term="Added">
          <RelativeTime value={task.created_at} />
        </Section>
      </dl>
    </div>
  );
}
