import { useQuery } from "@tanstack/react-query";
import type { LinkOptions } from "@tanstack/react-router";
import type { ComponentType } from "react";

import { sessionQuery } from "@/api/queries";
import { AdminAgents } from "@/components/admin/admin-agents";
import { AdminKillSwitch } from "@/components/admin/admin-kill-switch";
import { AdminPools } from "@/components/admin/admin-pools";
import { NotFoundPage } from "@/components/not-found";
import { Page } from "@/components/page";
import { Loading } from "@/components/states";
import { SideNav } from "@/components/ui/side-nav";
import type { IconName } from "@/lib/icons";

// Admin at `/admin` (docs/spec/11-ui-and-notifications.md, Admin): the pages for operating the factory, picked in a
// left sidebar as Insights' dashboards, each a fixed word under `/admin`. Pools (`/admin/pools`) is the first, then the
// Kill switch (`/admin/kill-switch`); versions and the scheduler join them later. Only a factory admin (and the local `fact dev` session) opens it:
// anyone else gets the page that is not there, and the API refuses them its reads anyway.

interface AdminPageEntry {
  /** Its fixed word under `/admin`. */
  page: string;
  label: string;
  icon: IconName;
  link: LinkOptions;
  Body: ComponentType;
}

/** Admin's pages, in its sidebar's order. */
const PAGES: readonly [AdminPageEntry, ...AdminPageEntry[]] = [
  { page: "pools", label: "Pools", icon: "pools", link: { to: "/admin/pools" }, Body: AdminPools },
  {
    page: "agents",
    label: "Agents",
    icon: "settings",
    link: { to: "/admin/agents" },
    Body: AdminAgents,
  },
  {
    page: "kill-switch",
    label: "Kill switch",
    icon: "killSwitch",
    link: { to: "/admin/kill-switch" },
    Body: AdminKillSwitch,
  },
];

function Pages({ current }: { current: string }) {
  return (
    <SideNav
      label="Admin"
      groups={[
        {
          items: PAGES.map((item) => ({
            label: item.label,
            icon: item.icon,
            current: item.page === current,
            link: item.link,
          })),
        },
      ]}
    />
  );
}

/** The Admin page whose fixed word is `page`. */
export function AdminPage({ page }: { page: string }) {
  const session = useQuery({ ...sessionQuery, retry: false });
  if (session.isPending) return <Loading label="Loading the admin pages…" size="page" />;
  if (!session.data?.factory_admin) return <NotFoundPage />;
  const { Body } = PAGES.find((item) => item.page === page) ?? PAGES[0];
  return (
    <Page title="Admin" sidebar={<Pages current={page} />}>
      <Body />
    </Page>
  );
}
