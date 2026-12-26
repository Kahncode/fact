import { useQuery } from "@tanstack/react-query";
import type { LinkOptions } from "@tanstack/react-router";

import { improveCountsQuery } from "@/api/improve-queries";
import { SideNav, type SideNavLink } from "@/components/ui/side-nav";

// The Improve tab's sidebar (docs/spec/experiments.md, The Improve tab): Benchmarks (the default),
// Comparisons, Experiments and Scorers, each with how many it holds; the page opened under one (a benchmark task, a
// comparison, an experiment) is its sub-item.

export type ImproveView = "benchmarks" | "comparisons" | "experiments" | "scorers";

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
  const counts = useQuery(improveCountsQuery(project)).data;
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
            item("benchmarks", "Benchmarks", "benchmark", counts?.benchmarks),
            item("comparisons", "Comparisons", "compare", counts?.comparisons),
            item("experiments", "Experiments", "improve", counts?.experiments),
            item("scorers", "Scorers", "scorer", counts?.scorers),
          ],
        },
      ]}
    />
  );
}
