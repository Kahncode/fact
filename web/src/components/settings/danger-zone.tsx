import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";

import { api, type Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { CloseButton } from "@/components/ui/close-button";
import { detailOf } from "@/lib/api-errors";
import { formatCost } from "@/lib/insights";

// The end of a project's settings, like GitHub's danger zone (docs/spec/11-ui-and-notifications.md, Danger zone and
// Delete project): what stops the factory working on the project, and last what deletes it.

/** The project the factory runs itself in: never deleted. */
const FACTORY_PROJECT = "factory";

const DANGER_OUTLINE =
  "w-full shrink-0 border-status-failed/60 text-status-failed hover:bg-status-failed hover:text-white sm:w-44";

/** A row: its words take the room left, its button keeps its place at the right (under them on a phone). */
const ROW = "flex flex-col gap-3 sm:flex-row sm:items-center sm:gap-4";

function usePause(project: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (pause: boolean) => {
      const params = { path: { project } };
      const { data, error } = pause
        ? await api.POST("/api/v1/projects/{project}/pause", { params })
        : await api.POST("/api/v1/projects/{project}/resume", { params });
      if (error) {
        throw new Error(detailOf(error, "the API refused"));
      }
      return data;
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["projects"] }),
  });
}

function PauseRow({ project }: { project: Schemas["ProjectOut"] }) {
  const toggle = usePause(project.name);
  const paused = project.paused;
  return (
    <div className="flex flex-col gap-2">
      <div className={ROW}>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="font-medium">
            {paused ? "This project is paused" : "Pause this project"}
          </span>
          <span className="text-sm text-muted-foreground">
            A paused project starts no new tasks. Runs in progress continue, and Run now still
            works.
          </span>
        </div>
        <Button
          variant="secondary"
          pending={toggle.isPending}
          onClick={() => {
            toggle.mutate(!paused);
          }}
          className={DANGER_OUTLINE}
        >
          <Icon name={paused ? "start" : "held"} />
          {paused ? "Resume project" : "Pause project"}
        </Button>
      </div>
      {toggle.isError && (
        <ErrorState message={`Could not pause or resume the project: ${toggle.error.message}`} />
      )}
    </div>
  );
}

/** What a delete removes, counted: every run (with its cost) and every task of the mirror, open or closed. */
function deletionSummaryQuery(project: string) {
  return queryOptions({
    queryKey: ["projects", project, "deletion-summary"],
    queryFn: async () => {
      const path = { project };
      const [insights, tasks] = await Promise.all([
        api.GET("/api/v1/projects/{project}/insights", {
          params: { path, query: { from: new Date(0).toISOString() } },
        }),
        api.GET("/api/v1/projects/{project}/tasks", { params: { path, query: { scope: "all" } } }),
      ]);
      if (!insights.data || !tasks.data) {
        throw new Error(`could not count what ${project} holds`);
      }
      return {
        runs: insights.data.runs,
        cost: formatCost(insights.data.cost_usd, insights.data.cost_unknown_steps),
        tasks: tasks.data.length,
      };
    },
  });
}

function count(n: number, one: string, many: string): string {
  return `${String(n)} ${n === 1 ? one : many}`;
}

function useDelete(project: string, onDeleted: (project: string) => void) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { error } = await api.DELETE("/api/v1/projects/{project}", {
        params: { path: { project } },
        body: { name: project },
      });
      if (error) {
        throw new Error(detailOf(error, "the API refused"));
      }
    },
    onSuccess: async () => {
      // its own reads would only answer not found now: drop them rather than refetch them
      client.removeQueries({ queryKey: ["projects", project] });
      await Promise.all([
        client.invalidateQueries({ queryKey: ["projects"], exact: true }),
        client.invalidateQueries({ queryKey: ["runs"] }),
        client.invalidateQueries({ queryKey: ["notifications"] }),
      ]);
      onDeleted(project);
    },
  });
}

/**
 * The dialog that deletes the project: what goes, that GitHub keeps everything, and a button enabled once the
 * project's name is typed. Escape, the close button or Cancel closes it.
 */
function DeleteDialog({
  project,
  onClose,
  onDeleted,
}: {
  project: string;
  onClose: () => void;
  onDeleted: (project: string) => void;
}) {
  const id = useId();
  const [typed, setTyped] = useState("");
  const summary = useQuery(deletionSummaryQuery(project));
  const remove = useDelete(project, onDeleted);
  const input = useRef<HTMLInputElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    input.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        close.current();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  const goes = summary.data
    ? `its ${count(summary.data.runs, "run", "runs")} (with their steps, logs and outputs) and ${count(summary.data.tasks, "task", "tasks")}, its costs (${summary.data.cost}) and its notifications`
    : "its runs (with their steps, logs and outputs) and tasks, its costs and its notifications";
  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-ink/30 px-4 pt-[10vh]"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        className="shadow-lg flex w-full max-w-md flex-col gap-4 rounded-md border bg-popover p-5"
      >
        <div className="flex items-center justify-between">
          <h2 id={`${id}-title`} className="font-heading text-lg">
            Delete {project}
          </h2>
          <CloseButton label="Close" onClick={onClose} className="-mr-2" />
        </div>
        <p className="text-sm">
          This deletes {project} from fact at once, with {goes}. It cannot be undone.
        </p>
        <p className="text-sm text-muted-foreground">
          Nothing on GitHub changes: issues, labels, pull requests, branches and the App
          installation stay as they are, so adding the repository again picks them up.
        </p>
        <form
          className="flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (typed === project) remove.mutate();
          }}
        >
          <label className="flex flex-col gap-1 text-sm">
            <span>
              Type <span className="font-mono font-medium">{project}</span> to confirm
            </span>
            <input
              ref={input}
              value={typed}
              onChange={(event) => {
                setTyped(event.target.value);
              }}
              autoComplete="off"
              spellCheck={false}
              className="h-9 rounded-md border bg-card px-3 font-mono"
            />
          </label>
          {remove.isError && (
            <ErrorState message={`Could not delete the project: ${remove.error.message}`} />
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button
              type="submit"
              variant="destructive"
              disabled={typed !== project}
              pending={remove.isPending}
            >
              Delete project
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}

/**
 * The last row: Delete project while no run is open; else Pause project (what lets the open runs end), disabled once
 * paused, as open runs refuse the delete.
 */
function DeleteRow({
  project,
  onDeleted,
}: {
  project: Schemas["ProjectOut"];
  onDeleted: (project: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const pause = usePause(project.name);
  const busy = project.open_runs > 0;
  const id = useId();
  return (
    <div
      role="group"
      aria-labelledby={id}
      className="flex flex-col gap-2 border-t border-status-failed/30 pt-4"
    >
      <div className={ROW}>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span id={id} className="font-medium">
            Delete this project
          </span>
          <span className="text-sm text-muted-foreground">
            {busy
              ? "A project with a run in progress cannot be deleted. Wait for it, stop it, or pause the project."
              : "Deletes its runs, tasks, costs and notifications from fact; GitHub keeps everything."}
          </span>
        </div>
        {busy && !project.paused ? (
          <Button
            variant="secondary"
            pending={pause.isPending}
            onClick={() => {
              pause.mutate(true);
            }}
            className={DANGER_OUTLINE}
          >
            <Icon name="held" />
            Pause project
          </Button>
        ) : (
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() => {
              setOpen(true);
            }}
            className={DANGER_OUTLINE}
          >
            <Icon name="delete" />
            Delete project
          </Button>
        )}
      </div>
      {pause.isError && (
        <ErrorState message={`Could not pause the project: ${pause.error.message}`} />
      )}
      {open && (
        <DeleteDialog
          project={project.name}
          onDeleted={onDeleted}
          onClose={() => {
            setOpen(false);
          }}
        />
      )}
    </div>
  );
}

export function DangerZone({
  project,
  onDeleted,
}: {
  project: Schemas["ProjectOut"];
  onDeleted: (project: string) => void;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <h2 id={id} className="text-xl text-status-failed">
        Danger zone
      </h2>
      <div className="flex flex-col gap-4 rounded-md border border-status-failed/60 bg-card px-4 py-4">
        <PauseRow project={project} />
        {project.name !== FACTORY_PROJECT && <DeleteRow project={project} onDeleted={onDeleted} />}
      </div>
    </section>
  );
}
