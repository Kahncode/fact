import { useLayoutEffect, type ReactNode } from "react";

/** An open stage on a narrow window, full screen in the dashboard's place, from its top. */
export function StagePage({ children }: { children: ReactNode }) {
  useLayoutEffect(() => {
    document.documentElement.scrollTop = 0;
  }, []);
  return <main className="@container">{children}</main>;
}
