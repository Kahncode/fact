import { useQuery } from "@tanstack/react-query";

import { projectsQuery } from "@/api/queries";
import { TabLink, TabRow, YourTurnCount } from "@/components/shell/project-tabs";
import { useAllowed } from "@/lib/access";
import { noProjectYet } from "@/lib/factory";

/**
 * Home's tabs: Overview (`/`, every project's Needs you and projects) and Chats (`/chats`, every project's chats, with
 * the Your turn count). Chats is for a signed-in person: a public view has no chat.
 * Before there is a project of your own there are no tabs, nor while that is not known, so they never flash.
 */
export function HomeTabs() {
  const { signedIn } = useAllowed();
  const projects = useQuery(projectsQuery);
  if (projects.isPending || (projects.data && noProjectYet(projects.data))) return null;
  return (
    <TabRow label="Home">
      <li>
        <TabLink tab={{ label: "Overview", to: "/", exact: true, icon: "home" }} />
      </li>
      {signedIn && (
        <li>
          <TabLink tab={{ label: "Chats", to: "/chats", exact: false, icon: "ai" }}>
            <YourTurnCount project={undefined} />
          </TabLink>
        </li>
      )}
    </TabRow>
  );
}
