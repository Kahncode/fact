import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { Heading, HeadingCount } from "@/components/ui/heading";
import type { IconName } from "@/lib/icons";

/** A titled group of the queue, with how many tasks it has in all. */
export function Group({
  title,
  icon,
  count,
  extra,
  children,
}: {
  title: string;
  icon: IconName;
  count: number;
  /** Shown after the count. */
  extra?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="flex flex-col gap-2">
      <Heading level="section" className="flex items-center gap-2">
        <Icon name={icon} className="text-ink-muted" />
        {title}
        <HeadingCount value={count} />
        {extra}
      </Heading>
      {children}
    </section>
  );
}
