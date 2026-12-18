import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { AiEdit } from "@/components/settings/ai-edit";
import { Button } from "@/components/ui/button";
import { isFactory } from "@/lib/factory";
import { baseFileUrl, editOnGitHubUrl, viewOnGitHubUrl } from "@/lib/github";
import { Tooltip } from "@/components/ui/tooltip";

// How Settings reaches the config files, which live in the project's home: the page's header edits the project file
// on GitHub, or asks an agent to (AI edit); each section's pencil shows the file on GitHub at that section's lines.
// The factory project's config ships with fact, so its sections have no pencil.

type Project = Pick<Schemas["ProjectOut"], "home_repo" | "repositories">;
type NamedProject = Project & Pick<Schemas["ProjectOut"], "name">;

export const PROJECT_FILE = ".fact/project.yaml";

/** The page header's actions: Edit on GitHub (the project file in GitHub's editor) and AI edit. */
export function SettingsActions({ project }: { project: NamedProject }) {
  return (
    <div className="flex flex-wrap items-center justify-end gap-2">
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
      <AiEdit project={project.name} />
    </div>
  );
}

/**
 * A section's pencil: the file on GitHub at the section's lines, or its editor when the section is not written; none
 * for the factory project. With `base`, the file is the base's the project extends: shown there, never in an editor.
 */
export function ViewOnGitHub({
  project,
  path,
  lines,
  base,
}: {
  project: NamedProject;
  path: string;
  lines: { start: number; end: number } | null | undefined;
  base?: Schemas["WorkflowBase"] | null | undefined;
}) {
  if (isFactory(project.name)) return null;
  const missing = base ? path : `Add it to ${path}`;
  return (
    <Tooltip
      content={lines ? `${path}, lines ${String(lines.start)}–${String(lines.end)}` : missing}
    >
      <Button variant="ghost" size="icon-xs" asChild>
        <a
          href={base ? baseFileUrl(base, path, lines) : viewOnGitHubUrl(project, path, lines)}
          target="_blank"
          rel="noreferrer"
          aria-label={`View ${path} on GitHub at this section`}
        >
          <Icon name="edit" />
        </a>
      </Button>
    </Tooltip>
  );
}
