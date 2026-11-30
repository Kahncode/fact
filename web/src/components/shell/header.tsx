import { Link, useParams } from "@tanstack/react-router";

import { NotificationsLink } from "@/components/shell/notifications";
import { ProjectSwitcher } from "@/components/shell/project-switcher";
import { CommandBox } from "@/components/shell/command-box";
import { Button } from "@/components/ui/button";
import { signOut } from "@/lib/session";

/**
 * The header's top row: the breadcrumb (the project switcher), the search and command box, the notifications and the
 * factory's Settings. The `?` beside the box opens the keyboard shortcuts, as the `?` key does.
 */
export function Header({ onHelp }: { onHelp: () => void }) {
  const { project } = useParams({ strict: false });
  return (
    <div className="flex items-center gap-2 py-2 sm:gap-4">
      <nav aria-label="Breadcrumb" className="flex min-w-0 shrink items-center gap-1">
        <ProjectSwitcher current={project} />
      </nav>
      <div className="ml-auto flex min-w-0 flex-1 items-center justify-end gap-2 sm:gap-3">
        <CommandBox />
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
        <NotificationsLink />
        <Button asChild variant="ghost" size="sm">
          <Link to="/settings" aria-label="Factory settings">
            Settings
          </Link>
        </Button>
        <Button variant="ghost" size="sm" onClick={() => void signOut()}>
          Sign out
        </Button>
      </div>
    </div>
  );
}
