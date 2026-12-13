import { useId } from "react";

import type { Schemas } from "@/api/client";
import { DeleteRow } from "@/components/settings/delete-project";
import { PauseRow } from "@/components/settings/pause-project";
import { VisibilityRow } from "@/components/settings/project-visibility";
import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";
import { isFactory } from "@/lib/factory";

// The end of a project's settings, like GitHub's danger zone (docs/spec/11-ui-and-notifications.md, Danger zone, Make
// public and Delete project): what stops the factory working on the project, what opens it to anyone, and last what
// deletes it. The factory project is never public nor deleted.

export function DangerZone({
  project,
  onDeleted,
}: {
  project: Schemas["ProjectOut"];
  onDeleted: (project: string) => void;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <Heading level="section" id={id} className="text-status-failed">
        Danger zone
      </Heading>
      <Surface className="flex flex-col gap-4 border-status-failed/60">
        <PauseRow project={project} />
        {!isFactory(project.name) && project.status === "active" && (
          <VisibilityRow project={project} />
        )}
        {!isFactory(project.name) && <DeleteRow project={project} onDeleted={onDeleted} />}
      </Surface>
    </section>
  );
}
