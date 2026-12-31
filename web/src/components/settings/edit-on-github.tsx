import type { Schemas } from "@/api/client";
import { AI_EDIT } from "@/components/agent-prompt/default-messages";
import { Icon } from "@/components/icons";
import { EditButton } from "@/components/settings/edit-button";
import { Button } from "@/components/ui/button";
import { editOnGitHubUrl } from "@/lib/github";

// How Settings reaches the config, which is code in the project's home: the page's header says so, and edits the project
// file on GitHub or asks an agent to (AI edit).

type Project = Pick<Schemas["ProjectOut"], "name" | "home_repo" | "repositories">;

export const PROJECT_FILE = ".fact/project.yaml";

/** The line under the page's title: where the settings live and how to change them. */
export function SettingsAreCode({ project }: { project: Project }) {
  return (
    <>
      Most settings are code, in the <code>.fact/</code> folder of <code>{project.home_repo}</code>.
      Use AI edit to change them, or edit them on GitHub.
    </>
  );
}

/** The page header's actions: Edit on GitHub (the project file in GitHub's editor) and AI edit. */
export function SettingsActions({ project }: { project: Project }) {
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
      <EditButton
        project={project.name}
        label="AI edit"
        message={AI_EDIT}
        about={{}}
        variant="default"
        size="sm"
      />
    </div>
  );
}
