import { useQuery } from "@tanstack/react-query";
import type { LinkOptions } from "@tanstack/react-router";

import { benchmarksQuery, experimentsQuery, scorersQuery } from "@/api/improve-queries";
import { SideNav, type SideNavLink } from "@/components/ui/side-nav";

// The Improve tab's sidebar (docs/spec/21-experiments-and-benchmarks.md, The Improve tab): Benchmarks (the default),
// Experiments and Scorers, each with how many it holds; the page opened under one (a benchmark task, an experiment)
// is its sub-item.

export type ImproveView = "benchmarks" | "experiments" | "scorers";

/** The page opened under a view: its label and where it is. */
export interface ImproveSub {
  label: string;
  link: LinkOptions;
}

export function ImproveNav({
  project,
  view,
  sub,
}: {
  project: string;
  view: ImproveView;
  sub?: ImproveSub | undefined;
}) {
  const benchmarks = useQuery(benchmarksQuery(project)).data;
  const experiments = useQuery(experimentsQuery(project)).data;
  const scorers = useQuery(scorersQuery(project)).data;
  const item = (
    id: ImproveView,
    label: string,
    icon: SideNavLink["icon"],
    count: number | undefined,
  ): SideNavLink => ({
    label,
    icon,
    count,
    // the view is current on its list; on a page under it, that page's sub-item is
    current: id === view && sub === undefined,
    link: { to: `/projects/$project/improve/${id}`, params: { project } },
    items: id === view && sub ? [{ label: sub.label, current: true, link: sub.link }] : undefined,
  });
  return (
    <SideNav
      label="Improve"
      groups={[
        {
          items: [
            item("benchmarks", "Benchmarks", "benchmark", benchmarks?.length),
            item("experiments", "Experiments", "improve", experiments?.length),
            item("scorers", "Scorers", "scorer", scorers?.length),
          ],
        },
      ]}
    />
  );
}
