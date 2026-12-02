import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { useNewTask } from "@/api/planning-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { FieldHelp } from "@/components/ui/input";
import { Popover } from "@/components/ui/popover";
import { Textarea } from "@/components/ui/textarea";

// New task, the header's main action in a project (docs/spec/11-ui-and-notifications.md, New task): the person's first
// message creates a draft (`fact:<project>/draft-<n>`) and starts its planning run, then its planning view opens. It
// starts work, so the command box never offers it. Its form opens in a `Popover`.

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
    <Popover
      open={open}
      onClose={close}
      align="end"
      className="w-[min(28rem,90vw)] p-3"
      trigger={
        <Button
          writes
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
      }
    >
      <form
        aria-label="New task"
        className="flex flex-col gap-2"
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
      >
        <label className="flex flex-col gap-1 text-sm">
          What should {project} do? The planner takes it from there.
          <Textarea
            aria-label="First message"
            autoFocus
            rows={4}
            value={message}
            placeholder="An idea, a problem, a feature"
            onChange={(event) => {
              setMessage(event.target.value);
            }}
          />
        </label>
        {create.error && <FieldHelp error>{create.error.message}</FieldHelp>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" size="sm" onClick={close}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={!message.trim()} pending={create.isPending}>
            <Icon name="ai" />
            Start planning
          </Button>
        </div>
      </form>
    </Popover>
  );
}
