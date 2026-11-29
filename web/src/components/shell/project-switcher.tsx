import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";

import { projectsQuery } from "@/api/queries";

function useDismiss(open: boolean, close: () => void) {
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) {
      return;
    }
    const onPointer = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) {
        close();
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        close();
      }
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, close]);
  return root;
}

const itemClass =
  "block truncate rounded-sm px-3 py-1.5 hover:bg-accent aria-[current=true]:font-semibold";

/** The breadcrumb's project: shows the current one and switches to another. */
export function ProjectSwitcher({ current }: { current: string | undefined }) {
  const [open, setOpen] = useState(false);
  const close = () => {
    setOpen(false);
  };
  const root = useDismiss(open, close);
  const projects = useQuery(projectsQuery);

  return (
    <div ref={root} className="relative min-w-0">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
        }}
        className="flex max-w-full min-w-0 items-center gap-1 rounded-md px-2 py-1 font-heading text-lg font-semibold hover:bg-accent"
      >
        <span className="truncate">{current ?? "All projects"}</span>
        <svg
          aria-hidden="true"
          viewBox="0 0 16 16"
          className="size-3.5 shrink-0"
          fill="currentColor"
        >
          <path d="M4 6l4 4 4-4z" />
        </svg>
      </button>
      {open && (
        <div
          role="menu"
          className="absolute top-full left-0 z-20 mt-1 flex w-60 max-w-[calc(100vw-2rem)] flex-col rounded-md border bg-popover p-1 text-sm shadow-md"
        >
          <Link to="/projects" role="menuitem" className={itemClass} onClick={close}>
            All projects
          </Link>
          <div className="my-1 border-t" />
          {projects.isPending && <p className="px-3 py-1.5 text-muted-foreground">Loading…</p>}
          {projects.isError && <p className="px-3 py-1.5 text-status-failed">Could not load.</p>}
          {projects.data?.map((project) => (
            <Link
              key={project.id}
              to="/$project"
              params={{ project: project.name }}
              role="menuitem"
              aria-current={project.name === current ? "true" : undefined}
              className={itemClass}
              onClick={close}
            >
              {project.name}
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
