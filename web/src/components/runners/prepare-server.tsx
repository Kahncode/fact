import { useState } from "react";

import { Code } from "@/components/runners/setup-parts";
import { Field, Input } from "@/components/ui/input";
import { accountError, prepareServer } from "@/lib/runner-setup";
import type { RunType } from "@/lib/runners";

// Connect a runner's step 2 on a Linux server (docs/spec/ui-settings.md, Connect a runner): all that needs
// admin rights, in one block of `sudo` commands, safe to run again. The commands take the account's name once it is a valid one.

export function PrepareServer({
  account,
  onAccount,
  runType,
}: {
  account: string;
  onAccount: (account: string) => void;
  runType: RunType;
}) {
  const [typed, setTyped] = useState(account);
  return (
    <>
      <p className="text-sm">
        Sign in to the server with your own account, one that can use <code>sudo</code>. Only this
        step needs admin rights.
      </p>
      <Field label="Account for the runner" className="max-w-60" error={accountError(typed)}>
        <Input
          value={typed}
          mono
          spellCheck={false}
          autoCapitalize="none"
          onChange={(event) => {
            const name = event.target.value;
            setTyped(name);
            if (!accountError(name)) onAccount(name);
          }}
        />
      </Field>
      <p className="text-sm">
        Then run this. It asks for your password, skips what is already there, and is safe to run
        again:
      </p>
      <Code text={prepareServer(account, runType)} label="The server setup" />
      <p className="text-xs text-muted-foreground">
        For Debian and Ubuntu. On another distribution, install those packages with its package
        manager instead of the <code>apt-get</code> line.
        {runType === "docker" &&
          " Docker access is as powerful as root, so use a server that holds nothing else you care about."}
      </p>
    </>
  );
}
