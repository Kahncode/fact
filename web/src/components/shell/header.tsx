import { useParams } from "@tanstack/react-router";

import { ChatsLink, NotificationsLink } from "@/components/shell/notifications";
import { ProjectSwitcher } from "@/components/shell/project-switcher";
import { CommandBox } from "@/components/shell/command-box";
import { UserMenu } from "@/components/shell/user-menu";
import { Button } from "@/components/ui/button";
import { useAllowed } from "@/lib/access";

/**
 * The header's top row: the breadcrumb (the project switcher), the search and command box, the inbox and chats
 * icons with every project's counts, and the user menu behind the avatar (who is signed in, the keyboard shortcuts, Sign out). The `?` beside the box opens the
 * keyboard shortcuts, as the `?` key does.
 */
export function Header({ onHelp }: { onHelp: () => void }) {
  const { project } = useParams({ strict: false });
  // an anonymous visitor has no project switcher, inbox icon or chats icon: none is public
  const { signedIn } = useAllowed();
  return (
    <div className="flex items-center gap-2 py-2 sm:gap-4">
      <nav aria-label="Breadcrumb" className="flex min-w-0 shrink items-center gap-1">
        {signedIn ? (
          <ProjectSwitcher current={project} />
        ) : (
          <span className="truncate px-2 font-heading text-lg font-semibold">{project}</span>
        )}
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
        {signedIn && <NotificationsLink />}
        {signedIn && <ChatsLink />}
        <UserMenu />
      </div>
    </div>
  );
}
