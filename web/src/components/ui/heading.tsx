import type { ComponentProps, ReactNode } from "react";

import { cn } from "@/lib/utils";

// Headings by level (docs/design/foundations.md, Typography): the only place type sizes for headings live. `page` is
// the page's h1 (once, in `Page`), `section` an h2 (a page's sections, a panel's or a dialog's title), `subsection`
// an h3, `label` a group title in the Label style (a sidebar group, a menu group). `as` changes the element, not the
// look, where the outline needs another level.

const LEVELS = {
  page: { tag: "h1", style: "font-heading text-3xl font-semibold" },
  section: { tag: "h2", style: "font-heading text-lg font-semibold" },
  subsection: { tag: "h3", style: "font-heading text-base font-semibold" },
  label: { tag: "h3", style: "font-sans text-xs font-medium text-muted-foreground" },
} as const;

export type HeadingLevel = keyof typeof LEVELS;

export function Heading({
  level,
  as,
  className,
  ...props
}: ComponentProps<"h2"> & {
  level: HeadingLevel;
  as?: "h1" | "h2" | "h3" | "h4";
}) {
  const Tag = as ?? LEVELS[level].tag;
  return <Tag {...props} className={cn(LEVELS[level].style, className)} />;
}

/** A heading's count beside its title, mono bold (`Needs you 3`); "–" while it is not known. */
export function HeadingCount({ value }: { value: ReactNode }) {
  return <span className="font-mono text-base font-bold"> {value ?? "–"}</span>;
}

/**
 * A page's section: its heading (with its count, "–" while loading, none with `null`), the actions or "all" link at
 * its right, then its content.
 */
export function Section({
  id,
  title,
  count = null,
  actions,
  level = "section",
  className,
  children,
}: {
  /** The heading's id, which names the section for assistive technology. */
  id: string;
  title: ReactNode;
  count?: ReactNode;
  /** What sits at the heading's right: buttons, a note, an "all" link. */
  actions?: ReactNode;
  level?: "section" | "subsection";
  className?: string;
  children?: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className={cn("flex min-w-0 flex-col gap-3", className)}>
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <Heading id={id} level={level}>
          {title}
          {count !== null && <HeadingCount value={count} />}
        </Heading>
        {actions}
      </div>
      {children}
    </section>
  );
}
