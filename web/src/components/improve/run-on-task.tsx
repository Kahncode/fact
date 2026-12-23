import { useState, type SyntheticEvent } from "react";

import { useRunExperiment } from "@/api/improve-queries";
import { LIMITS } from "@/api/limits";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { CARD } from "@/components/ui/surface";
import { overLimit } from "@/lib/limits";
import { cn } from "@/lib/utils";

// Run on a task's form, under the experiment's header (docs/spec/experiments.md, Run on a task), as Run
// now's and Add task's: the task's key, the variant when there are several, and Start. The run is live, so the form
// says so. A refusal (a run going, an unfinished dependency, ...) shows in it; once started, the run opens.

export function RunOnTaskForm({
  project,
  experiment,
  variants,
  onStarted,
  onCancel,
}: {
  project: string;
  experiment: string;
  variants: readonly string[];
  onStarted: (runId: string) => void;
  onCancel: () => void;
}) {
  const run = useRunExperiment(project, experiment);
  const [taskKey, setTaskKey] = useState("");
  const [variant, setVariant] = useState(variants[0] ?? "");
  const max = LIMITS.ExperimentRunIn.task_key;
  const ready = taskKey.trim() !== "" && !overLimit(taskKey, max) && variant !== "";
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    if (!ready || run.isPending) return;
    run.mutate(
      { task_key: taskKey.trim(), variant },
      {
        onSuccess: (started) => {
          onStarted(started.run_id);
        },
      },
    );
  };
  return (
    <form
      aria-label="Run on a task"
      onSubmit={submit}
      className={cn(CARD, "flex flex-col gap-3 p-3")}
    >
      <Field
        label="Task"
        help="The task's key, as shown on the task's page. Any open task of the project, ready or not."
        limit={{ value: taskKey, max }}
      >
        <Input
          mono
          autoFocus
          value={taskKey}
          placeholder="gh:owner/repo#12"
          onChange={(event) => {
            setTaskKey(event.target.value);
          }}
        />
      </Field>
      {variants.length > 1 && (
        <Field label="Variant">
          <Select
            size="default"
            value={variant}
            onChange={(event) => {
              setVariant(event.target.value);
            }}
          >
            {variants.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <p className="text-sm text-muted-foreground">
        This is a live run: it opens a PR and can merge it.
      </p>
      {run.error && (
        <p role="alert" className="text-sm text-status-failed">
          Could not start the run: {run.error.message}
        </p>
      )}
      <div className="flex gap-2">
        <Button writes type="submit" size="sm" disabled={!ready} pending={run.isPending}>
          <Icon name="start" />
          Start
        </Button>
        <Button type="button" variant="secondary" size="sm" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
