import { useState } from "react";

import { LIMITS } from "@/api/limits";
import { Code } from "@/components/runners/setup-parts";
import type { useConnectToken } from "@/components/runners/use-connect-token";
import { ErrorState, Loading } from "@/components/states";
import { Field, Input } from "@/components/ui/input";
import { overLimit } from "@/lib/limits";

// Connect a runner's command, with the pool token made for it, and the runner's name, which changes no token.

export function RunnerCommand({
  command,
  token,
  firstName,
}: {
  /** Undefined until the token and the factory's version are there. */
  command: string | undefined;
  token: ReturnType<typeof useConnectToken>;
  firstName: string;
}) {
  const [name, setName] = useState(token.created?.record.name ?? firstName);
  const rename = () => {
    if (!overLimit(name, LIMITS.PoolTokenRename.name)) token.rename(name);
  };
  return (
    <>
      <Field
        label="Name this runner"
        className="max-w-60"
        limit={{ value: name, max: LIMITS.PoolTokenRename.name }}
      >
        <Input
          value={name}
          disabled={!token.created}
          onChange={(event) => {
            setName(event.target.value);
          }}
          onBlur={rename}
          onKeyDown={(event) => {
            if (event.key === "Enter") rename();
          }}
        />
      </Field>
      {token.renameError && (
        <ErrorState message={`Could not rename it: ${token.renameError.message}`} />
      )}
      {token.error ? (
        <ErrorState
          message={`Could not make the token: ${token.error.message}`}
          onRetry={token.retry}
        />
      ) : command ? (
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
