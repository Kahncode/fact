import { useState } from "react";

import { Code, External } from "@/components/runners/setup-parts";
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
  const docker = runType === "docker";
  return (
    <>
      {docker && (
        <p className="text-sm">
          You run two blocks: the first, with <code>sudo</code>, installs Docker&apos;s rootless
          parts and makes an account for the runner; the second, as that account, starts a Docker of
          its own, which cannot touch anything outside the account. The steps come from
          Docker&apos;s own guide,{" "}
          <External href="https://docs.docker.com/engine/security/rootless/">
            Rootless mode
          </External>
          .
        </p>
      )}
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
        For Debian 12 and Ubuntu 22.04, or later. On another distribution, install those packages
        with the server's package manager instead of the <code>apt-get</code> lines.
      </p>
      {docker && (
        <p className="text-xs text-muted-foreground">
          Everything on the server still shares one kernel, memory, CPU and disk. Only a server or
          virtual machine of its own isolates the runner from those.
        </p>
      )}
    </>
  );
}
