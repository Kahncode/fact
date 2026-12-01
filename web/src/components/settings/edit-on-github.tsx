import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { isFactory } from "@/lib/factory";
import { editOnGitHubUrl, viewOnGitHubUrl } from "@/lib/github";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";

// How Settings reaches the config files, which live in the project's home: the page's header edits the project file
// on GitHub (or, later, asks an agent to); each section's pencil shows the file on GitHub at that section's lines.
// The factory project's config ships with fact, so its sections have no pencil.

type Project = Pick<Schemas["ProjectOut"], "home_repo" | "repositories">;
type NamedProject = Project & Pick<Schemas["ProjectOut"], "name">;

export const PROJECT_FILE = ".fact/project.yaml";

/** The page header's actions: Edit on GitHub (the project file in GitHub's editor) and AI edit (not yet). */
export function SettingsActions({ project }: { project: Project }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button asChild variant="secondary" size="sm">
        <a
          href={editOnGitHubUrl(project, PROJECT_FILE)}
          target="_blank"
          rel="noreferrer"
          aria-label={`Edit ${PROJECT_FILE} on GitHub`}
        >
          Edit on GitHub
          <Icon name="external" />
        </a>
      </Button>
      {/* A disabled button shows no tooltip of its own: its focusable wrapper carries it. */}
      <Tooltip content="Coming with the planner: an agent edits the config and opens a PR">
        <TooltipTarget>
          <Button size="sm" disabled>
            <Icon name="ai" />
            AI edit
          </Button>
        </TooltipTarget>
      </Tooltip>
    </div>
  );
}

/**
 * A section's pencil: the file on GitHub at the section's lines, or its editor when the section is not written; none
 * for the factory project.
 */
export function ViewOnGitHub({
  project,
  path,
  lines,
}: {
  project: NamedProject;
  path: string;
  lines: { start: number; end: number } | null | undefined;
}) {
  if (isFactory(project.name)) return null;
  return (
    <Tooltip
      content={
        lines ? `${path}, lines ${String(lines.start)}–${String(lines.end)}` : `Add it to ${path}`
      }
    >
      <a
        href={viewOnGitHubUrl(project, path, lines)}
        target="_blank"
        rel="noreferrer"
        aria-label={`View ${path} on GitHub at this section`}
        className="inline-grid size-7 place-items-center rounded-md text-ink-muted hover:bg-accent hover:text-ink"
      >
        <Icon name="edit" />
      </a>
    </Tooltip>
  );
}
