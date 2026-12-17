import { type ReactNode, useId } from "react";

import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";

/** A Danger zone's frame, a project's and Admin's: the red heading over one red-bordered card of `ROW`s. */
export function DangerSection({ children }: { children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <Heading level="section" id={id} className="text-status-failed">
        Danger zone
      </Heading>
      <Surface className="flex flex-col gap-4 border-status-failed/60">{children}</Surface>
    </section>
  );
}
