import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { useNewTask } from "@/api/planning-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { useReadOnly } from "@/lib/access";
import { FieldHelp } from "@/components/ui/input";
import { Popover } from "@/components/ui/popover";
import { Textarea } from "@/components/ui/textarea";
import { usePageActions } from "@/lib/page-actions";
import { useShortcuts } from "@/lib/shortcuts";

// New task, the Tasks tab's main action (docs/spec/11-ui-and-notifications.md, New task): the person's first
// message creates a planning session task (`fact:<project>/plan-<n>`) and starts its planning run, then its planning view opens. It
// starts work only once the form is sent, so the command box may offer it ("New task", on the Tasks tab) and `c` opens
// it there. Its form opens in a `Popover`.

export function NewTask({ project }: { project: string }) {
  const navigate = useNavigate();
  const create = useNewTask(project);
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState("");
  const readOnly = useReadOnly();
  // the command box's "New task": the same open the button does, never for a read-only viewer
  usePageActions(
    readOnly
      ? []
      : [
          {
            id: "tasks:new-task",
            label: "New task",
            run: () => {
              setOpen(true);
            },
          },
        ],
  );
  useShortcuts(
    "Tasks",
    [
      {
        keys: ["c"],
        label: "New task",
        run: () => {
          setOpen(true);
        },
      },
    ],
    !readOnly,
  );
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
          aria-expanded={open}
          onClick={() => {
            if (open) close();
            else setOpen(true);
          }}
        >
          <Icon name="add" />
          New task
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
            onSuccess: (started) => {
              setOpen(false);
              setMessage("");
              void navigate({
                to: "/projects/$project/tasks/$key/plan",
                params: { project, key: started.key },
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
