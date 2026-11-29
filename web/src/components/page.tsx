import type { ReactNode } from "react";

/** A page's body: its title, then its content, centered at desktop width. */
export function Page({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <main className="mx-auto flex w-full max-w-6xl flex-col gap-6 px-4 py-6 sm:px-6 sm:py-8">
      <h1 className="text-3xl font-semibold">{title}</h1>
      {children}
    </main>
  );
}
