import { useParams } from "@tanstack/react-router";

import { NotificationsLink } from "@/components/shell/notifications";
import { ProjectSwitcher } from "@/components/shell/project-switcher";
import { CommandBox } from "@/components/shell/command-box";
import { NewTask } from "@/components/shell/new-task";
import { UserMenu } from "@/components/shell/user-menu";
import { Button } from "@/components/ui/button";
import { useReadOnly } from "@/lib/access";
import { FACTORY_PROJECT } from "@/lib/factory";

/**
 * The header's top row: the breadcrumb (the project switcher), the search and command box, New task (its main action,
 * in a project but the factory's, which plans nothing), the notifications and the user menu behind the avatar (who is signed in, the keyboard shortcuts, Sign out). The `?` beside the box opens
 * the keyboard shortcuts, as the `?` key does.
 */
export function Header({ onHelp }: { onHelp: () => void }) {
  const { project } = useParams({ strict: false });
  // a public view has no project switcher and no notifications: neither is public
  const readOnly = useReadOnly();
  return (
    <div className="flex items-center gap-2 py-2 sm:gap-4">
      <nav aria-label="Breadcrumb" className="flex min-w-0 shrink items-center gap-1">
        {readOnly ? (
          <span className="truncate px-2 font-heading text-lg font-semibold">{project}</span>
        ) : (
          <ProjectSwitcher current={project} />
        )}
      </nav>
      <div className="ml-auto flex min-w-0 flex-1 items-center justify-end gap-2 sm:gap-3">
        <CommandBox />
        {project && project !== FACTORY_PROJECT && <NewTask project={project} />}
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={onHelp}
          aria-label="Keyboard shortcuts"
          title="Keyboard shortcuts (?)"
          className="hidden font-mono sm:inline-flex"
        >
          ?
        </Button>
        {!readOnly && <NotificationsLink />}
        <UserMenu />
      </div>
    </div>
  );
}
