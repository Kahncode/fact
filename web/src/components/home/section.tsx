import { Link, type LinkProps } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { Icon } from "@/components/icons";

// A Home section (docs/spec/11-ui-and-notifications.md, Home): its heading, with its count, opens the page that lists
// all of it (Needs you the inbox, Queue the Tasks page's queue, Running the runs, Finished the Tasks page's Finished),
// and its list shows only the first few (`HOME_SHOWN`), saying how many more that page has. Side by side, two
// sections' cards stretch to the taller one (`grow`), so a short list leaves no gap under its card.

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
      {count !== null && <span className="font-mono text-base font-bold"> {count ?? "–"}</span>}
    </>
  );
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 id={id} className="text-lg font-semibold">
          {link ? (
            <Link {...link} className="group inline-flex items-baseline gap-1 hover:text-sage-ink">
              {label}
              <Icon
                name="more"
                className="self-center text-ink-muted transition-transform group-hover:translate-x-0.5 group-hover:text-sage-ink"
              />
            </Link>
          ) : (
            label
          )}
        </h2>
      </div>
      {children}
    </section>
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
