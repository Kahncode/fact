import { useQuery } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";

import { useAddBenchmark } from "@/api/improve-queries";
import { LIMITS } from "@/api/limits";
import { projectQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { CARD } from "@/components/ui/surface";
import { Textarea } from "@/components/ui/textarea";
import { overLimit } from "@/lib/limits";
import { cn } from "@/lib/utils";

// Add task on the Benchmarks view (docs/spec/21-experiments-and-benchmarks.md, Benchmarks): a form under the header, as
// Drop's, that copies a task of the project by its key (its text, labels and base SHAs) or takes one written by hand,
// its title, body and the commit each repository of the project starts at. The new task opens once added.

type Mode = "copy" | "write";

const SHA = /^[0-9a-f]{40}$/i;

function CopyFields({ taskKey, onChange }: { taskKey: string; onChange: (key: string) => void }) {
  return (
    <Field
      label="Task to copy"
      help="Its key, as its page shows it. Its text, labels and base commits are copied; nothing else."
      limit={{ value: taskKey, max: LIMITS.BenchmarkAdd.task_key }}
    >
      <Input
        mono
        autoFocus
        value={taskKey}
        placeholder="gh:owner/repo#12"
        onChange={(event) => {
          onChange(event.target.value);
        }}
      />
    </Field>
  );
}

interface Written {
  title: string;
  body: string;
  bases: Record<string, string>;
}

function WriteFields({
  repositories,
  written,
  onChange,
}: {
  repositories: readonly string[];
  written: Written;
  onChange: (written: Written) => void;
}) {
  return (
    <>
      <Field label="Title" limit={{ value: written.title, max: LIMITS.BenchmarkAdd.title }}>
        <Input
          autoFocus
          value={written.title}
          onChange={(event) => {
            onChange({ ...written, title: event.target.value });
          }}
        />
      </Field>
      <Field label="Body" limit={{ value: written.body, max: LIMITS.BenchmarkAdd.body }}>
        <Textarea
          rows={4}
          value={written.body}
          onChange={(event) => {
            onChange({ ...written, body: event.target.value });
          }}
        />
      </Field>
      {repositories.map((name) => (
        <Field key={name} label={`Base commit of ${name}`} help="The full SHA its runs start at.">
          <Input
            mono
            value={written.bases[name] ?? ""}
            onChange={(event) => {
              onChange({ ...written, bases: { ...written.bases, [name]: event.target.value } });
            }}
          />
        </Field>
      ))}
    </>
  );
}

export function AddBenchmarkForm({
  project,
  onAdded,
  onCancel,
}: {
  project: string;
  onAdded: (key: string) => void;
  onCancel: () => void;
}) {
  const add = useAddBenchmark(project);
  const repositories = (useQuery(projectQuery(project)).data?.repositories ?? []).map(
    (repo) => repo.full_name,
  );
  const [mode, setMode] = useState<Mode>("copy");
  const [taskKey, setTaskKey] = useState("");
  const [written, setWritten] = useState<Written>({ title: "", body: "", bases: {} });
  const ready =
    mode === "copy"
      ? taskKey.trim() !== "" && !overLimit(taskKey, LIMITS.BenchmarkAdd.task_key)
      : written.title.trim() !== "" &&
        !overLimit(written.title, LIMITS.BenchmarkAdd.title) &&
        !overLimit(written.body, LIMITS.BenchmarkAdd.body) &&
        repositories.every((name) => SHA.test(written.bases[name]?.trim() ?? ""));
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    if (!ready || add.isPending) return;
    const body =
      mode === "copy"
        ? { task_key: taskKey.trim() }
        : { title: written.title.trim(), body: written.body, base_sha: written.bases };
    add.mutate(body, {
      onSuccess: (added) => {
        onAdded(added.key);
      },
    });
  };
  return (
    <form aria-label="Add task" onSubmit={submit} className={cn(CARD, "flex flex-col gap-3 p-3")}>
      <Segmented
        label="Add task"
        segments={[
          { id: "copy", label: "Copy a task" },
          { id: "write", label: "Write one" },
        ]}
        value={mode}
        onChange={setMode}
        className="self-start"
      />
      {mode === "copy" ? (
        <CopyFields taskKey={taskKey} onChange={setTaskKey} />
      ) : (
        <WriteFields repositories={repositories} written={written} onChange={setWritten} />
      )}
      {add.error && (
        <p role="alert" className="text-sm text-status-failed">
          Could not add the task: {add.error.message}
        </p>
      )}
      <div className="flex gap-2">
        <Button writes type="submit" size="sm" disabled={!ready} pending={add.isPending}>
          <Icon name="add" />
          Add task
        </Button>
        <Button type="button" variant="secondary" size="sm" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
