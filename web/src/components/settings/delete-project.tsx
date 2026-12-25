import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";

import { api, type Schemas } from "@/api/client";
import { refusal } from "@/api/refusal";
import { Icon } from "@/components/icons";
import { DANGER_OUTLINE, ROW } from "@/components/settings/danger-row";
import { usePause } from "@/components/settings/use-pause";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { formatCost } from "@/lib/insights";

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
        api.GET("/api/v1/projects/{project}/tasks", {
          params: { path, query: { scope: "all", limit: 1 } },
        }),
      ]);
      if (!insights.data || !tasks.data) {
        throw new Error(`could not count what ${project} holds`);
      }
      return {
        runs: insights.data.runs,
        cost: formatCost(insights.data.cost_usd, insights.data.cost_unknown_steps),
        tasks: tasks.data.total,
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
      const { error, response } = await api.DELETE("/api/v1/projects/{project}", {
        params: { path: { project } },
        body: { name: project },
      });
      if (error) {
        throw refusal(error, response);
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
 * project's name is typed, which takes the focus on opening. Escape, the close button, a click beside it or Cancel
 * closes it.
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
  const [typed, setTyped] = useState("");
  const summary = useQuery(deletionSummaryQuery(project));
  const remove = useDelete(project, onDeleted);
  const input = useRef<HTMLInputElement>(null);

  const goes = summary.data
    ? `its ${count(summary.data.runs, "run", "runs")} (with their steps, logs and outputs) and ${count(summary.data.tasks, "task", "tasks")}, its costs (${summary.data.cost}) and its notifications`
    : "its runs (with their steps, logs and outputs) and tasks, its costs and its notifications";
  return (
    <Dialog title={`Delete ${project}`} onClose={onClose} initialFocus={input}>
      <p className="text-sm">
        This deletes {project} from fact at once, with {goes}. It cannot be undone.
      </p>
      <p className="text-sm text-muted-foreground">
        Nothing on GitHub changes: issues, labels, pull requests, branches and the App installation
        stay as they are, so adding the repository again picks them up.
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
          <Input
            ref={input}
            mono
            value={typed}
            onChange={(event) => {
              setTyped(event.target.value);
            }}
            autoComplete="off"
            spellCheck={false}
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
            <Icon name="delete" />
            Delete project
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/**
 * The last row: Delete project while no run is open; else Pause project (what lets the open runs end), disabled once
 * paused, as open runs refuse the delete.
 */
export function DeleteRow({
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
