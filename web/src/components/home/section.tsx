import { Link, type LinkProps } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { HeadingCount, Section } from "@/components/ui/heading";

// A Home section (docs/spec/ui-home.md, Home): its heading, with its count, opens the page that lists all of it (Your
// projects the projects, Inbox the inbox, Queue the Tasks page's queue, Running the runs, Finished the Tasks page's
// Finished), and its list shows only the first few (`HOME_SHOWN`), saying how many more that page has. Side by side, two
// sections' cards stretch to the taller one (`grow`), so a short list leaves no gap under its card. It is the shared
// `Section` with the heading as its link.

/** How many rows a Home list shows. */
export const HOME_SHOWN = 5;

export function HomeSection({
  id,
  title,
  count,
  link,
  children,
}: {
  id: string;
  title: string;
  /** Its rows' number, "–" while loading; none with `null`. */
  count: number | undefined | null;
  /** The page listing all of it; a plain heading without. */
  link?: LinkProps | undefined;
  children: ReactNode;
}) {
  const label = (
    <>
      {title}
      {count !== null && <HeadingCount value={count} />}
    </>
  );
  return (
    <Section
      id={id}
      title={
        link ? (
          <Link {...link} className="group inline-flex items-baseline gap-1 hover:text-sage-ink">
            {label}
            <Icon
              name="more"
              className="self-center text-ink-muted transition-transform group-hover:translate-x-0.5 group-hover:text-sage-ink"
            />
          </Link>
        ) : (
          label
        )
      }
    >
      {children}
    </Section>
  );
}

/** "3 more" under a capped list, opening the page that has them. */
export function More({ hidden, link }: { hidden: number; link?: LinkProps | undefined }) {
  if (hidden <= 0) return null;
  const text = `${String(hidden)} more`;
  return link ? (
    <Link {...link} className="px-3 pt-1 pb-1.5 text-xs text-sage-ink hover:underline">
      {text}
    </Link>
  ) : (
    <span className="px-3 pt-1 pb-1.5 text-xs text-muted-foreground">{text}</span>
  );
}
