import { TabLink, TabRow, YourTurnCount } from "@/components/shell/project-tabs";
import { useHomeTabs } from "@/components/shell/tabs";

/**
 * Home's tabs: Overview (`/`, every project's Needs you and projects) and Chats (`/chats`, every project's chats, with
 * the Your turn count).
 */
export function HomeTabs() {
  const tabs = useHomeTabs();
  if (tabs.length === 0) return null;
  return (
    <TabRow label="Home">
      {tabs.map((tab) => (
        <li key={tab.label}>
          <TabLink tab={tab}>{tab.yourTurn && <YourTurnCount project={undefined} />}</TabLink>
        </li>
      ))}
    </TabRow>
  );
}
