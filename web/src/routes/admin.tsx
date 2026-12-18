import { useQuery } from "@tanstack/react-query";
import type { LinkOptions } from "@tanstack/react-router";
import type { ComponentType } from "react";

import { sessionQuery } from "@/api/queries";
import { AdminInvite } from "@/components/admin/admin-invite";
import { AdminDangerZone } from "@/components/admin/admin-danger-zone";
import { AdminPools } from "@/components/admin/admin-pools";
import { NotFoundPage } from "@/components/not-found";
import { Page } from "@/components/page";
import { Loading } from "@/components/states";
import { SideNav } from "@/components/ui/side-nav";
import type { IconName } from "@/lib/icons";

// Admin at `/admin` (docs/spec/ui-settings.md, Admin): the pages for operating the factory, picked in a
// left sidebar as Insights' dashboards, each a fixed word under `/admin`. Pools (`/admin/pools`) is the first, then the
// Invite beta-tester (`/admin/invite`, when the factory can invite), the Danger zone (`/admin/danger-zone`); versions and the scheduler join them later. Only a factory admin (and the local `fact dev` session) opens it:
// anyone else gets the page that is not there, and the API refuses them its reads anyway.

interface AdminPageEntry {
  /** Its fixed word under `/admin`. */
  page: string;
  label: string;
  icon: IconName;
  link: LinkOptions;
  Body: ComponentType;
  /** Listed only when the factory can invite (`SessionOut.can_invite`). */
  invites?: boolean;
}

/** Admin's pages, in its sidebar's order. */
const PAGES: readonly [AdminPageEntry, ...AdminPageEntry[]] = [
  { page: "pools", label: "Pools", icon: "pools", link: { to: "/admin/pools" }, Body: AdminPools },
  {
    page: "invite",
    label: "Invite beta-tester",
    icon: "mail",
    link: { to: "/admin/invite" },
    Body: AdminInvite,
    invites: true,
  },
  {
    page: "danger-zone",
    label: "Danger zone",
    icon: "dangerZone",
    link: { to: "/admin/danger-zone" },
    Body: AdminDangerZone,
  },
];

function Pages({ pages, current }: { pages: readonly AdminPageEntry[]; current: string }) {
  return (
    <SideNav
      label="Admin"
      groups={[
        {
          items: pages.map((item) => ({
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
  const canInvite = session.data.can_invite;
  const pages = PAGES.filter((item) => canInvite || !item.invites);
  const { Body } = pages.find((item) => item.page === page) ?? PAGES[0];
  return (
    <Page title="Admin" sidebar={<Pages pages={pages} current={page} />}>
      <Body />
    </Page>
  );
}
