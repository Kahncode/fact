import type { Schemas } from "@/api/client";
import { Button } from "@/components/ui/button";
import { editOnGitHubUrl } from "@/lib/github";

/** Opens a config file of the project's home in GitHub's editor, on its default branch. */
export function EditOnGitHub({ project, path }: { project: Schemas["ProjectOut"]; path: string }) {
  return (
    <Button asChild variant="outline" size="sm">
      <a
        href={editOnGitHubUrl(project, path)}
        target="_blank"
        rel="noreferrer"
        aria-label={`Edit ${path} on GitHub`}
      >
        Edit on GitHub
      </a>
    </Button>
  );
}
