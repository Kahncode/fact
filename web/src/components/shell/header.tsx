import { Link, useParams } from "@tanstack/react-router";

import { NotificationsLink } from "@/components/shell/notifications";
import { ProjectSwitcher } from "@/components/shell/project-switcher";
import { CommandBox } from "@/components/shell/command-box";
import { Button } from "@/components/ui/button";
import { signOut } from "@/lib/session";

export function Header() {
  const { project } = useParams({ strict: false });
  return (
    <div className="flex items-center gap-2 px-4 py-2 sm:gap-4 sm:px-6">
      <nav aria-label="Breadcrumb" className="flex min-w-0 shrink items-center gap-1">
        <Link to="/" className="shrink-0 rounded-full" aria-label="fact home">
          <img src="/brand/logomark.png" alt="" className="size-9 rounded-full" />
        </Link>
        <span aria-hidden="true" className="text-ink-muted">
          /
        </span>
        <ProjectSwitcher current={project} />
      </nav>
      <div className="ml-auto flex min-w-0 flex-1 items-center justify-end gap-2 sm:gap-3">
        <CommandBox />
        <NotificationsLink />
        <Button variant="ghost" size="sm" onClick={() => void signOut()}>
          Sign out
        </Button>
      </div>
    </div>
  );
}
