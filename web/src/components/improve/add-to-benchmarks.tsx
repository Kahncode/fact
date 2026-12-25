import { useNavigate } from "@tanstack/react-router";

import { useAddBenchmark } from "@/api/improve-queries";
import { OutsideSheet } from "@/components/header-actions";
import { Icon } from "@/components/icons";
import { ActionError } from "@/components/improve/improve-actions";
import { Button } from "@/components/ui/button";

/**
 * Add to benchmarks, on a task's page and its runs' (docs/spec/benchmarks.md, The Benchmarks view): it copies the task
 * into a benchmark task, as Add task does, and opens it.
 */
export function AddToBenchmarks({ project, taskKey }: { project: string; taskKey: string }) {
  const add = useAddBenchmark(project);
  const navigate = useNavigate();
  return (
    <>
      <Button
        writes
        variant="secondary"
        pending={add.isPending}
        onClick={() => {
          add.mutate(
            { task_key: taskKey },
            {
              onSuccess: ({ key }) =>
                void navigate({
                  to: "/projects/$project/improve/benchmarks/$key",
                  params: { project, key },
                }),
            },
          );
        }}
      >
        <Icon name="benchmark" />
        Add to benchmarks
      </Button>
      <OutsideSheet>
        <ActionError error={add.error} what="add it to the benchmarks" />
      </OutsideSheet>
    </>
  );
}
