import { useId, type ReactNode } from "react";

// Read-only settings as label and value rows; each value is labelled by its term, so it can be found by it.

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
          <code className="rounded bg-muted px-1.5 py-0.5 text-sm">{item}</code>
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
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id={id} className="text-xl">
          {title}
        </h2>
        {action}
      </div>
      <div className="flex flex-col gap-4 rounded-md border bg-card px-4 py-4">{children}</div>
    </section>
  );
}
