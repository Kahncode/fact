import { useState } from "react";

import type { Schemas } from "@/api/client";
import { useAddBenchmark } from "@/api/improve-queries";
import { LIMITS } from "@/api/limits";
import { ActionError } from "@/components/improve/improve-actions";
import { Writes } from "@/components/read-only";
import { TaskPicker } from "@/components/tasks/task-picker";
import { Checkbox } from "@/components/ui/checkbox";
import { counted } from "@/lib/comparisons";
import { shortKey } from "@/lib/task-key";

// New comparison's tasks (docs/spec/benchmarks.md, Comparisons): the project's benchmark tasks to tick, each with how
// many of the runs it needs are done already, then a search that finds any other past task: choosing one adds it to
// the benchmarks and ticks it.

type Benchmark = Schemas["BenchmarkTaskRow"];
type Preview = Schemas["ComparisonPreview"];

function TaskRow({
  task,
  checked,
  preview,
  onToggle,
}: {
  task: Benchmark;
  checked: boolean;
  preview: Preview | undefined;
  onToggle: () => void;
}) {
  const done = checked ? preview?.tasks_done?.find((each) => each.key === task.key) : undefined;
  const out = checked ? preview?.left_out?.find((each) => each.key === task.key) : undefined;
  return (
    <li className="flex min-h-8 flex-wrap items-center justify-between gap-x-3 gap-y-0.5 max-lg:min-h-11">
      <Writes>
        {(readOnly) => (
          <Checkbox checked={checked} disabled={readOnly} onChange={onToggle}>
            {task.title}
          </Checkbox>
        )}
      </Writes>
      <span className="flex items-center gap-2 text-xs text-muted-foreground">
        {task.copied_from ? (
          <span className="font-mono">{shortKey(task.copied_from)}</span>
        ) : (
          "Written by hand"
        )}
        {done !== undefined && done.runs_ended > 0 && (
          <span>{counted(done.runs_ended, "run")} done</span>
        )}
      </span>
      {out && <p className="basis-full text-xs text-muted-foreground">Left out: {out.reason}</p>}
    </li>
  );
}

export function FormTasks({
  project,
  tasks,
  chosen,
  preview,
  onChange,
}: {
  project: string;
  tasks: readonly Benchmark[];
  /** The keys ticked. */
  chosen: readonly string[];
  preview: Preview | undefined;
  onChange: (update: (chosen: readonly string[]) => readonly string[]) => void;
}) {
  const add = useAddBenchmark(project);
  const [text, setText] = useState("");
  const tick = (key: string) => {
    onChange((now) => (now.includes(key) ? now : [...now, key]));
  };
  const pick = (taskKey: string) => {
    if (add.isPending) return;
    setText("");
    const copied = tasks.find((task) => task.copied_from === taskKey);
    if (copied) {
      tick(copied.key); // a benchmark already: never a second copy
      return;
    }
    add.mutate(
      { task_key: taskKey },
      {
        onSuccess: (added) => {
          tick(added.key);
        },
      },
    );
  };
  return (
    <fieldset className="flex min-w-0 flex-col gap-1">
      <legend className="mb-1 text-xs font-medium text-muted-foreground">Benchmark tasks</legend>
      {tasks.length > 0 && (
        <ul>
          {tasks.map((task) => (
            <TaskRow
              key={task.key}
              task={task}
              checked={chosen.includes(task.key)}
              preview={preview}
              onToggle={() => {
                onChange((now) =>
                  now.includes(task.key)
                    ? now.filter((key) => key !== task.key)
                    : [...now, task.key],
                );
              }}
            />
          ))}
        </ul>
      )}
      <Writes className="flex w-full flex-col">
        {(readOnly) => (
          <TaskPicker
            project={project}
            label="Another past task"
            hideLabel
            placeholder="Find another past task, by number or title…"
            listLabel="Past tasks"
            help={
              add.isPending
                ? "Adding it to the benchmarks…"
                : "Choosing one adds it to the benchmarks."
            }
            value={text}
            max={LIMITS.BenchmarkAdd.task_key}
            benchmarkable
            autoFocus={false}
            disabled={readOnly || add.isPending}
            onPick={pick}
            onChange={setText}
          />
        )}
      </Writes>
      <ActionError error={add.error} what="add the task" />
    </fieldset>
  );
}
