import { useState, type SyntheticEvent } from "react";

import { useRunExperiment } from "@/api/improve-queries";
import { LIMITS } from "@/api/limits";
import { useProjectPools } from "@/api/pool-queries";
import { Icon } from "@/components/icons";
import { TaskPicker } from "@/components/tasks/task-picker";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { CARD } from "@/components/ui/surface";
import { overLimit } from "@/lib/limits";
import { poolName } from "@/lib/runners";
import { isTaskKey } from "@/lib/task-key";
import { cn } from "@/lib/utils";

// Run on a task's form, under the experiment's header (docs/spec/experiments.md, Run on a task), as Run
// now's and Add task's: the task's key, the variant and the runner pool when there are several, and Start. The run is live, so the form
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
  const pools = useProjectPools(project);
  const [pool, setPool] = useState(""); // "": by priority
  const max = LIMITS.ExperimentRunIn.task_key;
  const ready = isTaskKey(taskKey.trim()) && !overLimit(taskKey, max) && variant !== "";
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    if (!ready || run.isPending) return;
    run.mutate(
      { task_key: taskKey.trim(), variant, pool: pool || null },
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
      <TaskPicker
        project={project}
        label="Task"
        help="Any open task of the project, ready or not."
        value={taskKey}
        max={max}
        openOnly
        onChange={setTaskKey}
      />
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
      {pools.length > 1 && (
        <Field label="Runner pool">
          <Select
            size="default"
            className="w-full max-w-xs"
            value={pool}
            onChange={(event) => {
              setPool(event.target.value);
            }}
          >
            <option value="">By priority</option>
            {pools.map((key) => (
              <option key={key} value={key}>
                {poolName(key)}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <p className="text-sm text-muted-foreground">
        This is a live run: it opens a PR and can merge it.
      </p>
      <ActionError error={run.error} what="start the run" />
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
