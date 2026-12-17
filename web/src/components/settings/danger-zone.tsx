import type { Schemas } from "@/api/client";
import { DangerSection } from "@/components/settings/danger-section";
import { DeleteRow } from "@/components/settings/delete-project";
import { PauseRow } from "@/components/settings/pause-project";
import { VisibilityRow } from "@/components/settings/project-visibility";
import { isFactory } from "@/lib/factory";

// The end of a project's settings, like GitHub's danger zone (docs/spec/ui-settings.md, Danger zone): what stops the
// factory working on the project, what opens it to anyone, and last what deletes it. The factory project is never
// public nor deleted.

export function DangerZone({
  project,
  onDeleted,
}: {
  project: Schemas["ProjectOut"];
  onDeleted: (project: string) => void;
}) {
  return (
    <DangerSection>
      <PauseRow project={project} />
      {!isFactory(project.name) && project.status === "active" && (
        <VisibilityRow project={project} />
      )}
      {!isFactory(project.name) && <DeleteRow project={project} onDeleted={onDeleted} />}
    </DangerSection>
  );
}
