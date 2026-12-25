import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { useDeleteBenchmark, useRunBenchmarks } from "@/api/improve-queries";
import { OutsideSheet } from "@/components/header-actions";
import { Icon } from "@/components/icons";
import { ActionError } from "@/components/improve/improve-actions";
import { WhyOff } from "@/components/plan/session-actions";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { whyNoRun } from "@/lib/benchmark-history";

// A benchmark task's two actions, for its header: Run, off with why while there is nothing to run, and Delete, which
// asks first and leaves its runs and results as they are.

export function RunBenchmark({
  project,
  taskKey,
  progress,
}: {
  project: string;
  taskKey: string;
  progress: Schemas["TaskProgress"] | undefined;
}) {
  const run = useRunBenchmarks(project);
  const why = whyNoRun(progress);
  return (
    <>
      <WhyOff why={why}>
        <Button
          writes
          pending={run.isPending}
          disabled={why !== undefined}
          onClick={() => {
            run.mutate(taskKey);
          }}
        >
          <Icon name="start" />
          Run
        </Button>
      </WhyOff>
      <ActionError error={run.error} what="run it" />
    </>
  );
}

export function DeleteBenchmark({ project, taskKey }: { project: string; taskKey: string }) {
  const remove = useDeleteBenchmark(project, taskKey);
  const navigate = useNavigate();
  const [confirming, setConfirming] = useState(false);
  return (
    <>
      <Button
        writes
        variant="destructive"
        onClick={() => {
          setConfirming(true);
        }}
      >
        <Icon name="delete" />
        Delete
      </Button>
      <OutsideSheet>
        <ActionError error={remove.error} what="delete it" />
      </OutsideSheet>
      {confirming && (
        <ConfirmDialog
          question="Delete this benchmark task?"
          deletes="It leaves the benchmarks and is never run again. This cannot be undone."
          stays="The runs it had stay, with their results."
          action="Delete"
          pending={remove.isPending}
          onCancel={() => {
            setConfirming(false);
          }}
          onConfirm={() => {
            remove.mutate(undefined, {
              onSuccess: () =>
                void navigate({ to: "/projects/$project/improve/benchmarks", params: { project } }),
              onSettled: () => {
                setConfirming(false);
              },
            });
          }}
        />
      )}
    </>
  );
}
