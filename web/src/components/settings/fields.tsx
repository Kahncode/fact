import { useId, type ReactNode } from "react";

import { Section as PageSection } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";

// Read-only settings as label and value rows; each value is labeled by its term, so it can be found by it.

export function Fields({ children }: { children: ReactNode }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-[minmax(10rem,auto)_1fr]">
      {children}
    </dl>
  );
}

export function Field({ term, children }: { term: string; children: ReactNode }) {
  const id = useId();
  return (
    <>
      <dt id={id} className="text-sm text-muted-foreground">
        {term}
      </dt>
      <dd aria-labelledby={id} className="min-w-0 break-words">
        {children}
      </dd>
    </>
  );
}

/** A list of short code values (paths, globs), or "none" when empty. */
export function CodeList({ items }: { items: readonly string[] }) {
  if (items.length === 0) {
    return <span className="text-muted-foreground">none</span>;
  }
  return (
    <ul className="flex flex-wrap gap-1.5">
      {items.map((item) => (
        <li key={item}>
          <code className="rounded-md bg-muted px-1.5 py-0.5 text-sm">{item}</code>
        </li>
      ))}
    </ul>
  );
}

/** A settings section: a heading, an action beside it, then its content in a card. */
export function Section({
  title,
  action,
  children,
}: {
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <PageSection id={id} title={title} actions={action}>
      <Surface className="flex flex-col gap-4">{children}</Surface>
    </PageSection>
  );
}
