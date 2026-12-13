import { TabLink, TabRow, YourTurnCount } from "@/components/shell/project-tabs";
import { useAllowed } from "@/lib/access";

/**
 * Home's tabs: Overview (`/`, every project's Needs you and projects) and Chats (`/chats`, every project's chats, with
 * the Your turn count). Chats is for a signed-in person: a public view has no chat.
 */
export function HomeTabs() {
  const { signedIn } = useAllowed();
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
