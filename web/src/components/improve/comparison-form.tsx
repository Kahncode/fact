import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState, type SyntheticEvent } from "react";

import type { Schemas } from "@/api/client";
import {
  comparisonPreviewQuery,
  useStartComparison,
  type ComparisonAsk,
  type PreviewAsk,
} from "@/api/comparison-queries";
import { Icon } from "@/components/icons";
import { FormSetups } from "@/components/improve/comparison-form-setups";
import { FormTasks } from "@/components/improve/comparison-form-tasks";
import { Writes } from "@/components/read-only";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { useAllowed } from "@/lib/access";
import { startSetups, type Setups } from "@/lib/comparison-setups";
import { counted } from "@/lib/comparisons";
import { formatUsd } from "@/lib/format";
import { useSettled } from "@/lib/use-settled";

// New comparison's form (docs/spec/benchmarks.md, Comparisons): the experiment, if any, the setups, the
// benchmark tasks and the runs each. The line above its buttons and the number on Start are the API's preview of the
// same request, so nothing here counts runs.

type Experiment = Schemas["ExperimentOut"];
type Preview = Schemas["ComparisonPreview"];

/** What the form opens with. */
export interface Filled {
  /** "": none, to compare pools. */
  experiment: string;
  setups: Setups;
  tasks: readonly string[];
  /** Undefined: the project's own. */
  runsEach?: number | undefined;
}

const WHOLE = /^[1-9]\d*$/;

/** The runs starting makes, how many are done, and what the others cost. */
function Total({ preview }: { preview: Preview }) {
  const { runs, runs_ended: ended, runs_going: going, runs_left: left } = preview;
  if (runs === 0) return "Every task chosen is left out, so there is nothing to run.";
  const total = <strong>{counted(runs, "run")}</strong>;
  if (left === 0 && going === 0) return <>{total}, all done already: the result shows at once.</>;
  const parts = [
    `${String(ended)} done already`,
    ...(going > 0 ? [`${String(going)} in progress`] : []),
    `${String(left)} to run`,
  ];
  const cost = left > 0 ? preview.estimated_cost_usd : null;
  return (
    <>
      {total}: {parts.join(", ")}.
      {typeof cost === "number" && (
        <>
          {" "}
          About <span className="font-mono">{formatUsd(cost)}</span>, from what these tasks have
          cost.
        </>
      )}
    </>
  );
}

/** The preview of `ask`, the one before it while the API works out the new one (`stale`). */
function usePreview(project: string, ask: PreviewAsk | undefined) {
  const { signedIn } = useAllowed();
  const text = JSON.stringify(ask ?? null);
  const settled = useSettled(text);
  const asked = JSON.parse(settled) as PreviewAsk | null;
  const query = useQuery({
    ...comparisonPreviewQuery(project, asked ?? {}),
    enabled: asked !== null && ask !== undefined && signedIn,
    placeholderData: keepPreviousData,
  });
  const current = settled === text && !query.isPlaceholderData;
  return {
    preview: ask && !(current && query.isError) ? query.data : undefined,
    error: current && ask ? query.error : null,
    stale: !current,
  };
}

/** What starting makes, then Start, with how many runs it starts, and Cancel. */
function Submit({
  project,
  preview,
  counting,
  incomplete,
  ready,
  pending,
  error,
}: {
  project: string;
  preview: Preview | undefined;
  /** The API is working out the numbers. */
  counting: boolean;
  /** A setup or a task is still to choose. */
  incomplete: boolean;
  ready: boolean;
  pending: boolean;
  error: Error | null;
}) {
  const navigate = useNavigate();
  const nothingLeft = preview?.runs_left === 0;
  const start = preview ? `Start ${counted(preview.runs_left, "run")}` : "Start";
  return (
    <div className="flex flex-col gap-3 border-t pt-3">
      <p role="status" className="text-sm empty:hidden">
        {incomplete && "Choose two setups or more, and a task."}
        {preview && <Total preview={preview} />}
        {!preview && counting && "Counting the runs…"}
      </p>
      <ActionError error={error} what="start the comparison" />
      <div className="flex flex-wrap gap-2">
        <Button writes type="submit" disabled={!ready} pending={pending}>
          <Icon name={nothingLeft ? "compare" : "start"} />
          {nothingLeft ? "Compare" : start}
        </Button>
        <Button
          type="button"
          variant="secondary"
          onClick={() =>
            void navigate({ to: "/projects/$project/improve/comparisons", params: { project } })
          }
        >
          <Icon name="close" />
          Cancel
        </Button>
      </div>
    </div>
  );
}

export function ComparisonForm({
  project,
  experiments,
  pools,
  tasks,
  filled,
}: {
  project: string;
  /** Those the project declares. */
  experiments: readonly Experiment[];
  /** The project's pools, by priority. */
  pools: readonly string[];
  tasks: readonly Schemas["BenchmarkTaskRow"][];
  filled: Filled;
}) {
  const navigate = useNavigate();
  const { write } = useAllowed();
  const start = useStartComparison(project);
  const [name, setName] = useState(filled.experiment);
  const [setups, setSetups] = useState(filled.setups);
  const [chosen, setChosen] = useState(filled.tasks);
  const [each, setEach] = useState(filled.runsEach?.toString()); // undefined until typed: the project's own
  const experiment = experiments.find((one) => one.name === name);
  const several = pools.length > 1;
  const complete = setups.rows.length > 1 && chosen.length > 0;
  const valid = each === undefined || WHOLE.test(each.trim());
  const ask: PreviewAsk | undefined =
    complete && valid
      ? {
          experiment: name || null,
          setups: [...setups.rows],
          tasks: [...chosen],
          ...(each !== undefined && { runs_each: Number(each) }),
        }
      : undefined;
  const { preview, error, stale } = usePreview(project, ask);
  const ready = ask !== undefined && preview !== undefined && preview.runs > 0 && !stale;
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    if (!ready || !write || start.isPending) return;
    const wanted: ComparisonAsk = { ...ask, reference: setups.reference };
    start.mutate(wanted, {
      onSuccess: ({ id }) =>
        void navigate({
          to: "/projects/$project/improve/comparisons/$id",
          params: { project, id: String(id) },
        }),
    });
  };
  return (
    <form aria-label="New comparison" onSubmit={submit} className="flex max-w-3xl flex-col gap-5">
      <Field
        label="Experiment"
        help={
          experiment ? experiment.description : several && "Choose one to compare the variants."
        }
      >
        <Writes className="flex w-full">
          {(readOnly) => (
            <Select
              size="default"
              className="w-full max-w-xs"
              value={name}
              disabled={readOnly}
              onChange={(event) => {
                const picked = experiments.find((one) => one.name === event.target.value);
                setName(event.target.value);
                setSetups(startSetups(picked && Object.keys(picked.variants), pools));
              }}
            >
              <option value="">{several ? "None: compare pools" : "Choose an experiment"}</option>
              {experiments.map((one) => (
                <option key={one.name} value={one.name}>
                  {one.name}
                </option>
              ))}
            </Select>
          )}
        </Writes>
      </Field>
      {(several || experiment) && (
        <FormSetups
          variants={Object.keys(experiment?.variants ?? {})}
          pools={pools}
          setups={setups}
          onChange={setSetups}
        />
      )}
      <FormTasks
        project={project}
        tasks={tasks}
        chosen={chosen}
        preview={preview}
        onChange={setChosen}
      />
      <Field
        label="Runs each"
        help="Per setup, on each task."
        error={valid ? undefined : "A whole number, 1 or more."}
        className="max-w-52"
      >
        <Writes className="flex w-full flex-col">
          {(readOnly) => (
            <Input
              mono
              inputMode="numeric"
              disabled={readOnly}
              placeholder="The project's"
              value={each ?? preview?.runs_each.toString() ?? ""}
              onChange={(event) => {
                setEach(event.target.value);
              }}
            />
          )}
        </Writes>
      </Field>
      <Submit
        project={project}
        preview={preview}
        counting={complete && valid && !error && write}
        incomplete={!complete}
        ready={ready}
        pending={start.isPending}
        error={start.error ?? error}
      />
    </form>
  );
}
