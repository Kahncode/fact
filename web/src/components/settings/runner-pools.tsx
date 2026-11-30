import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";

import { api, type Schemas } from "@/api/client";
import { RelativeTime } from "@/components/relative-time";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Tooltip } from "@/components/ui/tooltip";
import { detailOf } from "@/lib/api-errors";
import { apiDate, formatExact, formatUntil } from "@/lib/format";

// The factory Settings page's Runners section (docs/spec/19-cloud.md, How a runner connects): each runner pool with
// its connected runners (machine id, slots, last seen, paused until) or why it takes no new run, and its pool tokens.
// A new token is shown once, with the `fact runner` command that joins the pool with it; revoking one refuses every
// runner using it.

const poolsQuery = queryOptions({
  queryKey: ["pools"],
  queryFn: async () => {
    const { data, response } = await api.GET("/api/v1/pools");
    if (!response.ok || !data) {
      throw new Error(`could not load the runner pools: ${String(response.status)}`);
    }
    return data;
  },
});

/** The command a machine runs to join `pool`, against this factory's API (the origin the UI is served from). */
function runnerCommand(pool: string, token: string, origin = window.location.origin) {
  return `fact runner --api ${origin} --pool ${pool} --token ${token}`;
}

function useCreateToken(pool: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (name: string) => {
      const { data, error } = await api.POST("/api/v1/pools/{pool}/tokens", {
        params: { path: { pool } },
        body: { name },
      });
      if (error) {
        throw new Error(detailOf(error, "the API refused"));
      }
      return data;
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["pools"] }),
  });
}

function useRevokeToken(pool: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (tokenId: number) => {
      const { error } = await api.DELETE("/api/v1/pools/{pool}/tokens/{token_id}", {
        params: { path: { pool, token_id: tokenId } },
      });
      if (error) {
        throw new Error(detailOf(error, "the API refused"));
      }
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["pools"] }),
  });
}

function NewToken({ created }: { created: Schemas["PoolTokenCreated"] }) {
  return (
    <div
      role="status"
      className="flex flex-col gap-2 rounded-md border border-status-running/60 bg-muted/40 p-3"
    >
      <p className="text-sm">
        Token <strong>{created.record.name}</strong> created. Copy it now: it is not shown again.
      </p>
      <code aria-label="Token" className="rounded bg-muted px-2 py-1 text-sm break-all">
        {created.token}
      </code>
      <p className="text-sm text-muted-foreground">On the machine to join the pool, run:</p>
      <code aria-label="Runner command" className="rounded bg-muted px-2 py-1 text-sm break-all">
        {runnerCommand(created.record.pool, created.token)}
      </code>
    </div>
  );
}

function CreateToken({ pool }: { pool: string }) {
  const [name, setName] = useState("");
  const create = useCreateToken(pool);
  return (
    <div className="flex flex-col gap-2">
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          create.mutate(name.trim(), {
            onSuccess: () => {
              setName("");
            },
          });
        }}
      >
        <label className="flex flex-col gap-1 text-sm">
          New token name
          <input
            required
            maxLength={200}
            value={name}
            placeholder="my-workstation"
            onChange={(event) => {
              setName(event.target.value);
            }}
            className="h-9 max-w-sm rounded-md border bg-card px-3"
          />
        </label>
        <Button type="submit" variant="outline" disabled={create.isPending || !name.trim()}>
          Create token
        </Button>
      </form>
      {create.data && <NewToken created={create.data} />}
      {create.isError && <ErrorState message={`Could not create it: ${create.error.message}`} />}
    </div>
  );
}

function TokenRow({ token }: { token: Schemas["PoolTokenOut"] }) {
  const revoke = useRevokeToken(token.pool);
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 py-2">
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className="font-medium">{token.name}</span>
        <span className="text-sm text-muted-foreground">
          Created <RelativeTime value={token.created_at} />
          {" · "}
          {token.last_used_at ? (
            <>
              last used <RelativeTime value={token.last_used_at} />
            </>
          ) : (
            "never used"
          )}
        </span>
        {revoke.isError && <ErrorState message={`Could not revoke it: ${revoke.error.message}`} />}
      </div>
      <Button
        variant="outline"
        size="sm"
        aria-label={`Revoke ${token.name}`}
        disabled={revoke.isPending}
        onClick={() => {
          revoke.mutate(token.id);
        }}
        className="border-status-failed/60 text-status-failed hover:bg-status-failed hover:text-white"
      >
        Revoke
      </Button>
    </li>
  );
}

function PausedUntil({ value }: { value: string }) {
  const date = apiDate(value);
  return (
    <>
      {" · paused for its usage limit until "}
      <Tooltip content={formatExact(date)}>
        <time dateTime={date.toISOString()} className="font-medium">
          {formatUntil(date)}
        </time>
      </Tooltip>
    </>
  );
}

function Runners({ pool }: { pool: Schemas["RunnerPoolOut"] }) {
  const runners = pool.runners ?? [];
  return (
    <div className="flex flex-col gap-1">
      {runners.length > 0 && (
        <ul aria-label={`Runners of ${pool.name}`} className="flex flex-col gap-1 text-sm">
          {runners.map((runner) => (
            <li key={runner.machine_id}>
              <span className="font-mono font-medium">{runner.machine_id}</span>
              <span className="text-muted-foreground">
                {` · ${String(runner.free)} of ${String(runner.slots)} slots free · seen `}
                <RelativeTime value={runner.last_seen} />
                {runner.paused_until && <PausedUntil value={runner.paused_until} />}
              </span>
            </li>
          ))}
        </ul>
      )}
      {pool.hold && (
        <p role="status" className="text-sm text-status-waiting">
          No new run starts: {pool.hold}.
        </p>
      )}
    </div>
  );
}

function PoolCard({ pool }: { pool: Schemas["RunnerPoolOut"] }) {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      className="flex flex-col gap-3 rounded-md border bg-card px-4 py-4"
    >
      <h3 id={id} className="flex items-baseline gap-2">
        <span className="font-mono font-medium">{pool.name}</span>
        <span className="text-sm text-muted-foreground">
          {pool.kind ?? "no longer in the factory settings"}
        </span>
      </h3>
      {pool.kind !== null && <Runners pool={pool} />}
      {pool.tokens.length === 0 ? (
        <p className="text-sm text-muted-foreground">No tokens: no runner can join it yet.</p>
      ) : (
        <ul aria-label={`Tokens of ${pool.name}`} className="flex flex-col divide-y">
          {pool.tokens.map((token) => (
            <TokenRow key={token.id} token={token} />
          ))}
        </ul>
      )}
      {pool.kind !== null && <CreateToken pool={pool.name} />}
    </section>
  );
}

export function RunnersSection() {
  const id = useId();
  const pools = useQuery(poolsQuery);
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <h2 id={id} className="text-xl">
        Runners
      </h2>
      <p className="text-sm text-muted-foreground">
        A runner joins its pool with one of the pool&apos;s tokens. Several tokens per pool let you
        rotate them; revoking one cuts off every runner using it.
      </p>
      {pools.isPending && <Loading label="Loading the runner pools…" />}
      {pools.isError && (
        <ErrorState message={pools.error.message} onRetry={() => void pools.refetch()} />
      )}
      {pools.data?.length === 0 && <Empty title="No runner pools" />}
      {pools.data?.map((pool) => (
        <PoolCard key={pool.name} pool={pool} />
      ))}
    </section>
  );
}
