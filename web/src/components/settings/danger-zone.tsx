import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";

import { api, type Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Heading } from "@/components/ui/heading";
import { Input } from "@/components/ui/input";
import { Surface } from "@/components/ui/surface";
import { detailOf } from "@/lib/api-errors";
import { isFactory } from "@/lib/factory";
import { formatCost } from "@/lib/insights";

// The end of a project's settings, like GitHub's danger zone (docs/spec/11-ui-and-notifications.md, Danger zone, Make
// public and Delete project): what stops the factory working on the project, what opens it to anyone, and last what
// deletes it. The factory project is never public nor deleted.

const DANGER_OUTLINE =
  "w-full shrink-0 border-status-failed/60 text-status-failed hover:bg-destructive hover:text-destructive-foreground sm:w-44";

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

type Visibility = Schemas["ProjectOut"]["visibility"];

function useVisibility(project: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (visibility: Visibility) => {
      const { data, error } = await api.PUT("/api/v1/projects/{project}/visibility", {
        params: { path: { project } },
        body: { visibility },
      });
      if (error) {
        // a 409 names the repositories that are not public on GitHub
        throw new Error(detailOf(error, "the API refused"));
      }
      return data;
    },
    // the row reads the project's visibility: wait for it before the dialog closes, so the row has turned
    onSuccess: () => client.invalidateQueries({ queryKey: ["projects"] }),
  });
}

/** What anyone can read once the project is public: everything project-scoped, its whole history included. */
const EXPOSED = [
  "step logs and agent transcripts",
  "prompts and handoff notes",
  "task bodies, comments and answers",
  "run costs and tokens",
  "the whole run history, past runs included",
];

/**
 * The dialog that makes the project public: what becomes world-readable and the risk that comes with it, and a button
 * enabled once the project's name is typed. The API checks the repositories on submit; its refusal (409) names those
 * that are not public, shown here.
 */
function MakePublicDialog({ project, onClose }: { project: string; onClose: () => void }) {
  const [typed, setTyped] = useState("");
  const change = useVisibility(project);
  const input = useRef<HTMLInputElement>(null);
  return (
    <Dialog
      title={`Make ${project} public`}
      onClose={onClose}
      initialFocus={input}
      className="max-h-[85vh] overflow-y-auto"
    >
      <div className="flex flex-col gap-1 text-sm">
        <p>Anyone, signed in or not, can then read {project}:</p>
        <ul className="list-disc pl-5">
          {EXPOSED.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </div>
      <p className="text-sm">
        Agents echo whatever they read or run: environment values, file contents, command output. A
        secret that reaches a log becomes public with it. fact scrubs what visitors see, but the
        scrubber is best-effort, not a guarantee.
      </p>
      <p className="text-sm text-muted-foreground">
        Making the project private again stops access, but cannot recall what was already seen or
        cached elsewhere. Every repository of the project must be public on GitHub; fact checks when
        you confirm.
      </p>
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (typed === project) change.mutate("public", { onSuccess: onClose });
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
        {change.isError && (
          <ErrorState message={`Could not make the project public: ${change.error.message}`} />
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            variant="destructive"
            disabled={typed !== project}
            pending={change.isPending}
          >
            Make public
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Make public (through its dialog) while private; Make private, at once, while public. */
function VisibilityRow({ project }: { project: Schemas["ProjectOut"] }) {
  const [open, setOpen] = useState(false);
  const makePrivate = useVisibility(project.name);
  const isPublic = project.visibility === "public";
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
            {isPublic ? "This project is public" : "Make this project public"}
          </span>
          <span className="text-sm text-muted-foreground">
            {isPublic
              ? "Anyone, signed in or not, reads its runs, logs, transcripts and tasks. Making it private stops that from now on."
              : "Anyone, signed in or not, could read its runs, logs, transcripts and tasks. Every repository must be public on GitHub."}
          </span>
        </div>
        {isPublic ? (
          <Button
            variant="secondary"
            pending={makePrivate.isPending}
            onClick={() => {
              makePrivate.mutate("private");
            }}
            className={DANGER_OUTLINE}
          >
            <Icon name="makePrivate" />
            Make private
          </Button>
        ) : (
          <Button
            variant="secondary"
            onClick={() => {
              setOpen(true);
            }}
            className={DANGER_OUTLINE}
          >
            <Icon name="makePublic" />
            Make public
          </Button>
        )}
      </div>
      {makePrivate.isError && (
        <ErrorState message={`Could not make the project private: ${makePrivate.error.message}`} />
      )}
      {open && (
        <MakePublicDialog
          project={project.name}
          onClose={() => {
            setOpen(false);
          }}
        />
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
      <Heading level="section" id={id} className="text-status-failed">
        Danger zone
      </Heading>
      <Surface className="flex flex-col gap-4 border-status-failed/60">
        <PauseRow project={project} />
        {!isFactory(project.name) && project.status === "active" && (
          <VisibilityRow project={project} />
        )}
        {!isFactory(project.name) && <DeleteRow project={project} onDeleted={onDeleted} />}
      </Surface>
    </section>
  );
}
