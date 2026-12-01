import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { useNewTask } from "@/api/planning-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";

// New task, the header's main action in a project (docs/spec/11-ui-and-notifications.md, New task): the person's first
// message creates a draft (`fact:<project>/draft-<n>`) and starts its planning run, then its planning view opens. It
// starts work, so the command box never offers it.

export function NewTask({ project }: { project: string }) {
  const navigate = useNavigate();
  const create = useNewTask(project);
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState("");
  const close = () => {
    setOpen(false);
    create.reset();
  };
  return (
    <div className="relative">
      <Button
        size="sm"
        aria-expanded={open}
        onClick={() => {
          if (open) close();
          else setOpen(true);
        }}
      >
        <Icon name="add" />
        <span className="hidden sm:inline">New task</span>
      </Button>
      {open && (
        <form
          aria-label="New task"
          className="absolute right-0 z-20 mt-2 flex w-[min(28rem,90vw)] flex-col gap-2 rounded-md border bg-card p-3 shadow-lg"
          onSubmit={(event) => {
            event.preventDefault();
            if (!message.trim()) return;
            create.mutate(message, {
              onSuccess: (draft) => {
                setOpen(false);
                setMessage("");
                void navigate({
                  to: "/projects/$project/tasks/$key/plan",
                  params: { project, key: draft.key },
                });
              },
            });
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") close();
          }}
        >
          <label className="flex flex-col gap-1 text-sm">
            What should {project} do? The planner takes it from there.
            <textarea
              aria-label="First message"
              autoFocus
              rows={4}
              value={message}
              className="w-full resize-y rounded-md border bg-background p-2 text-sm"
              placeholder="An idea, a problem, a feature"
              onChange={(event) => {
                setMessage(event.target.value);
              }}
            />
          </label>
          {create.error && (
            <p role="alert" className="text-sm text-status-failed">
              {create.error.message}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" size="sm" onClick={close}>
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={!message.trim()} pending={create.isPending}>
              <Icon name="ai" />
              Start planning
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}
