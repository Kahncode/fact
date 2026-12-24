import { TabCount, TabLink, TabRow } from "@/components/shell/project-tabs";
import { useHomeCounts, useHomeTabs, type HomeTab } from "@/components/shell/tabs";

const COUNTED: Record<NonNullable<HomeTab["counts"]>, string> = {
  inbox: "unresolved",
  chats: "your turn",
};

/**
 * Home's tabs: Overview (`/`, what needs you and your projects), Inbox (`/inbox`) and Chats (`/chats`), each across
 * projects, the last two with their counts.
 */
export function HomeTabs() {
  const tabs = useHomeTabs();
  const counts = useHomeCounts();
  if (tabs.length === 0) return null;
  return (
    <TabRow label="Home">
      {tabs.map((tab) => (
        <li key={tab.label}>
          <TabLink tab={tab}>
            {tab.counts && <TabCount value={counts[tab.counts]} what={COUNTED[tab.counts]} />}
          </TabLink>
        </li>
      ))}
    </TabRow>
  );
}
