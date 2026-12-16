import { useQuery } from "@tanstack/react-query";
import { useId, useState, type ReactNode } from "react";

import { LIMITS } from "@/api/limits";
import { projectPoolsQuery } from "@/api/pool-queries";
import { versionQuery } from "@/api/queries";
import { Requirements } from "@/components/runners/requirements";
import { useConnectToken } from "@/components/runners/use-connect-token";
import { ErrorState, Loading } from "@/components/states";
import { Callout } from "@/components/ui/callout";
import { CloseButton } from "@/components/ui/close-button";
import { CopyBox } from "@/components/ui/copy-button";
import { Heading } from "@/components/ui/heading";
import { Field, Input } from "@/components/ui/input";
import { RadioCards } from "@/components/ui/radio-cards";
import { Surface } from "@/components/ui/surface";
import { overLimit } from "@/lib/limits";
import {
  envFiles,
  envLines,
  installCommand,
  joinCommand,
  nextRunnerName,
  poolName,
  thisOs,
  type MachineOs,
  type RunType,
} from "@/lib/runners";

// Connect a runner (docs/spec/11-ui-and-notifications.md, Connect a runner): one panel, the same in Settings and in
// onboarding (which has no Close), in four steps: Where, Requirements, the command with a new pool token (made when
// the panel opens, shown once; the join line alone for a machine that already runs a fact runner) and the secrets the
// project's harnesses reference, with the file they go in on that OS, then Waiting for your runner, which
// turns into Connected once the runner's first heartbeat comes down the stream (the pools read refetches on the
// project's hint, `@/api/pool-queries`).

type Where = "new" | "existing";

const WHERE = [
  {
    value: "new",
    title: "A new machine",
    help: "Install the runner and join this pool. It starts at sign-in from then on.",
  },
  {
    value: "existing",
    title: "A machine already running a fact runner",
    help: "Add this pool to its runner, which takes it within a minute.",
  },
] as const;

const CODE_BOX = "rounded-md border bg-paper-sunken px-3 py-2";

function Step({ n, title, children }: { n: number; title?: string; children: ReactNode }) {
  return (
    <li className="flex gap-3">
      <span
        aria-hidden="true"
        className="flex size-6 shrink-0 items-center justify-center rounded-md border bg-card font-mono text-xs font-bold"
      >
        {n}
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        {title && <Heading level="subsection">{title}</Heading>}
        {children}
      </div>
    </li>
  );
}

function Code({ text, label }: { text: string; label: string }) {
  return (
    <CopyBox text={text} label={`Copy ${label.toLowerCase()}`} className={CODE_BOX}>
      <pre aria-label={label} className="font-mono text-xs leading-5 break-all whitespace-pre-wrap">
        {text}
      </pre>
    </CopyBox>
  );
}

function Waiting({ connected }: { connected: { machine: string; slots: number } | undefined }) {
  if (connected) {
    return (
      <Callout tone="success" role="status">
        Connected: <code>{connected.machine}</code>, {connected.slots}{" "}
        {connected.slots === 1 ? "slot" : "slots"}.
      </Callout>
    );
  }
  return (
    <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
      <span
        aria-hidden="true"
        className="size-4 rounded-full border-2 border-sage-soft border-t-primary motion-safe:animate-spin"
      />
      Waiting for the first heartbeat…
    </p>
  );
}

export function ConnectRunner({
  project,
  pool,
  runType,
  secrets,
  onClose,
}: {
  project: string;
  /** The pool's own name, such as `default`. */
  pool: string;
  runType: RunType;
  /** The secret names the project's harnesses reference. */
  secrets: readonly string[];
  /** Settings' Close; onboarding has none. */
  onClose?: () => void;
}) {
  const key = `${project}/${pool}`;
  const titleId = useId();
  const pools = useQuery(projectPoolsQuery(project));
  const version = useQuery(versionQuery);
  const [where, setWhere] = useState<Where>("new");
  const [os, setOs] = useState<MachineOs>(thisOs);
  const existing = where === "existing";
  const files = envFiles(os, project, pool);
  const [firstName] = useState(() => nextRunnerName(pools.data?.find((p) => p.name === key)));
  const [name, setName] = useState(firstName);
  const token = useConnectToken(project, pool, firstName);
  const rename = () => {
    if (!overLimit(name, LIMITS.PoolTokenCreate.name)) token.rename(name);
  };
  const record = token.created?.record;
  const runner = pools.data
    ?.find((p) => p.name === key)
    ?.connections?.find((each) => each.token_id === record?.id);
  const join =
    token.created &&
    joinCommand({
      api: window.location.origin,
      pool: key,
      token: token.created.token,
      runType,
    });
  const install = version.data && installCommand(version.data.factory_sha);
  const command = existing ? join : join && install && `${install}\n${join}`;
  return (
    <Surface aria-labelledby={titleId} role="region" className="flex flex-col gap-4">
      <div className="flex items-start justify-between gap-3">
        <Heading level="section" id={titleId}>
          Connect a runner to{" "}
          <span className="font-mono text-base">
            {project} / {poolName(key)}
          </span>
        </Heading>
        {onClose && <CloseButton label="Close" onClick={onClose} />}
      </div>
      <ol className="flex flex-col gap-5">
        <Step n={1}>
          <RadioCards title="Where" value={where} options={WHERE} onChange={setWhere} />
        </Step>
        <Step n={2} title="Requirements">
          <Requirements os={os} onOs={setOs} runType={runType} installed={existing} />
        </Step>
        <Step n={3} title="Run this on the machine">
          <Field
            label="Name this runner"
            className="max-w-60"
            limit={{ value: name, max: LIMITS.PoolTokenCreate.name }}
          >
            <Input
              value={name}
              disabled={runner !== undefined || token.pending}
              onChange={(event) => {
                setName(event.target.value);
              }}
              onBlur={rename}
              onKeyDown={(event) => {
                if (event.key === "Enter") rename();
              }}
            />
          </Field>
          {token.error && (
            <ErrorState
              message={`Could not make the token: ${token.error.message}`}
              onRetry={token.retry}
            />
          )}
          {!token.error &&
            (command ? (
              <Code text={command} label="The command" />
            ) : (
              <Loading label="Making the token…" />
            ))}
          <p className="text-xs text-muted-foreground">
            The token is shown once, joins this pool only and works on one machine. Remove the
            runner here any time.
          </p>
          {secrets.length > 0 && (
            <>
              <span className="text-xs font-medium text-muted-foreground">
                Then add the secrets this project&apos;s agent needs to{" "}
                <code className="break-all">{files.shared}</code> on that machine
              </span>
              <Code text={envLines(secrets)} label="The secrets" />
              <p className="text-xs text-muted-foreground">
                The command makes that file and prints its path. Its secrets are shared by every
                project on that runner: put a key only this project uses in{" "}
                <code className="break-all">{files.own}</code> instead. fact never sees the values.
              </p>
            </>
          )}
        </Step>
        <Step n={4} title={runner ? "Your runner is connected" : "Waiting for your runner"}>
          <Waiting connected={runner && { machine: runner.machine_id, slots: runner.slots }} />
        </Step>
      </ol>
    </Surface>
  );
}
