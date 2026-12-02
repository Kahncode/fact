import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { RelativeTime } from "@/components/relative-time";
import { Empty } from "@/components/states";
import { CARD } from "@/components/ui/surface";
import { landings, type Landing } from "@/lib/landings";
import { cn } from "@/lib/utils";

// The planning view's Spec tab: what the session pushed to the default branch, newest first, each push's commits
// (linked on GitHub) and its diff, as its checkpoint step recorded them.

function diffLineClass(line: string): string | undefined {
  if (line.startsWith("+++") || line.startsWith("---")) return "text-muted-foreground";
  if (line.startsWith("+")) return "text-status-passed";
  if (line.startsWith("-")) return "text-status-failed";
  if (line.startsWith("@@") || line.startsWith("diff ")) return "text-sage-ink";
  return undefined;
}

function Push({ landing }: { landing: Landing }) {
  return (
    <li
      aria-label={`${landing.repo} at ${landing.head.slice(0, 7)}`}
      className={cn(CARD, "flex flex-col gap-2 p-3")}
    >
      <p className="flex flex-wrap items-center gap-2 text-sm">
        <Icon name="pr" />
        <span className="font-mono">{landing.repo}</span>
        <span className="text-muted-foreground">
          <RelativeTime value={landing.at} />
        </span>
      </p>
      <ul className="flex flex-col gap-0.5 text-sm">
        {landing.commits.map((commit) => (
          <li key={commit.sha} className="flex gap-2">
            <a
              href={`https://github.com/${landing.repo}/commit/${commit.sha}`}
              target="_blank"
              rel="noreferrer"
              className="font-mono text-sage-ink hover:underline"
            >
              {commit.sha.slice(0, 7)}
            </a>
            <span>{commit.subject}</span>
          </li>
        ))}
      </ul>
      {landing.diff && (
        <details>
          <summary className="cursor-pointer text-xs text-sage-ink">Diff</summary>
          <pre className="mt-1 max-h-[32rem] overflow-auto rounded-md bg-paper-sunken p-2 font-mono text-xs">
            {landing.diff.split("\n").map((line, index) => (
              // a diff's lines repeat: their place is their identity
              <div key={index} className={cn(diffLineClass(line))}>
                {line || " "}
              </div>
            ))}
          </pre>
        </details>
      )}
    </li>
  );
}

export function SpecCommits({ run }: { run: Schemas["RunDetail"] | undefined }) {
  const pushes = landings(run).reverse();
  if (pushes.length === 0) {
    return (
      <Empty title="Nothing pushed yet" sketch="folder">
        The planner&apos;s spec and backlog edits land on the default branch at the end of each
        turn.
      </Empty>
    );
  }
  return (
    <ul aria-label="Spec commits" className="flex flex-col gap-3">
      {pushes.map((landing) => (
        <Push key={`${landing.repo}:${landing.head}`} landing={landing} />
      ))}
    </ul>
  );
}
