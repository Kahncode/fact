import { useEffect, useRef, useState } from "react";

import type { Schemas } from "@/api/client";
import { useCreatePoolToken, useRevokePoolToken } from "@/api/pool-queries";

// Connect a runner's token (docs/spec/connecting-a-runner.md, Connecting a runner): made once when the panel opens,
// named "Runner <n>" by default, and shown once. Renaming it before a runner used it makes a new one under the new name
// and revokes the first, since a token's name never changes.

type Created = Schemas["PoolTokenCreated"];

export function useConnectToken(project: string, pool: string, firstName: string) {
  const create = useCreatePoolToken(project, pool);
  const revoke = useRevokePoolToken(project, `${project}/${pool}`);
  const [created, setCreated] = useState<Created>();
  const asked = useRef(false); // once per panel, Strict Mode's second effect included
  const { mutate } = create;
  useEffect(() => {
    if (asked.current) return;
    asked.current = true;
    mutate(firstName, { onSuccess: setCreated });
  }, [mutate, firstName]);

  /** Name the runner `name`: a new token under it, the old one revoked. */
  const rename = (name: string) => {
    const wanted = name.trim();
    if (!created || !wanted || wanted === created.record.name) return;
    const old = created.record.id;
    create.mutate(wanted, {
      onSuccess: (next) => {
        setCreated(next);
        revoke.mutate(old);
      },
    });
  };

  return {
    created,
    pending: create.isPending,
    error: create.error,
    retry: () => {
      create.mutate(firstName, { onSuccess: setCreated });
    },
    rename,
  };
}
