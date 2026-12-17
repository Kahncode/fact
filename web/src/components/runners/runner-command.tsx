import { useState } from "react";

import { LIMITS } from "@/api/limits";
import { Code } from "@/components/runners/setup-parts";
import type { useConnectToken } from "@/components/runners/use-connect-token";
import { ErrorState, Loading } from "@/components/states";
import { Field, Input } from "@/components/ui/input";
import { overLimit } from "@/lib/limits";

// Connect a runner's command, with the pool token made for it, and the runner's name: renaming it makes a new token.
// The command is hidden meanwhile: clicking Copy right after typing a name would copy the token about to be revoked.

export function RunnerCommand({
  command,
  token,
  firstName,
  connected,
}: {
  /** Undefined until the token and the factory's version are there. */
  command: string | undefined;
  token: ReturnType<typeof useConnectToken>;
  firstName: string;
  connected: boolean;
}) {
  const [name, setName] = useState(token.created?.record.name ?? firstName);
  const rename = () => {
    if (!overLimit(name, LIMITS.PoolTokenCreate.name)) token.rename(name);
  };
  return (
    <>
      <Field
        label="Name this runner"
        className="max-w-60"
        limit={{ value: name, max: LIMITS.PoolTokenCreate.name }}
      >
        <Input
          value={name}
          disabled={connected || token.pending}
          onChange={(event) => {
            setName(event.target.value);
          }}
          onBlur={rename}
          onKeyDown={(event) => {
            if (event.key === "Enter") rename();
          }}
        />
      </Field>
      {token.error ? (
        <ErrorState
          message={`Could not make the token: ${token.error.message}`}
          onRetry={token.retry}
        />
      ) : command && !token.pending ? (
        <Code text={command} label="The command" />
      ) : (
        <Loading label="Making the token…" />
      )}
      <p className="text-xs text-muted-foreground">
        The token is shown once, joins this pool only and works on one machine. Remove the runner
        here any time.
      </p>
    </>
  );
}
