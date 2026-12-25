import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";

import { api, type Schemas } from "@/api/client";
import { refusal } from "@/api/refusal";
import { Icon } from "@/components/icons";
import { DANGER_OUTLINE, ROW } from "@/components/settings/danger-row";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

type Visibility = Schemas["ProjectOut"]["visibility"];

function useVisibility(project: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (visibility: Visibility) => {
      const { data, error, response } = await api.PUT("/api/v1/projects/{project}/visibility", {
        params: { path: { project } },
        body: { visibility },
      });
      if (error) {
        // a 409 names the repositories that are not public on GitHub
        throw refusal(error, response);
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
            <Icon name="makePublic" />
            Make public
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Make public (through its dialog) while private; Make private, at once, while public. */
export function VisibilityRow({ project }: { project: Schemas["ProjectOut"] }) {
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
