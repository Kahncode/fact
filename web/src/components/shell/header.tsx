import { useParams } from "@tanstack/react-router";

import { NotificationsLink } from "@/components/shell/notifications";
import { ProjectSwitcher } from "@/components/shell/project-switcher";
import { CommandBox } from "@/components/shell/command-box";
import { UserMenu } from "@/components/shell/user-menu";

/**
 * The header's top row: the breadcrumb (the project switcher), the search and command box, the notifications and the
 * user menu behind the avatar (who is signed in, the keyboard shortcuts, Sign out).
 */
export function Header() {
  const { project } = useParams({ strict: false });
  return (
    <div className="flex items-center gap-2 py-2 sm:gap-4">
      <nav aria-label="Breadcrumb" className="flex min-w-0 shrink items-center gap-1">
        <ProjectSwitcher current={project} />
      </nav>
      <div className="ml-auto flex min-w-0 flex-1 items-center justify-end gap-2 sm:gap-3">
        <CommandBox />
        <NotificationsLink />
        <UserMenu />
      </div>
    </div>
  );
}
