import { useCallback, useEffect, useRef, useState } from "react";

import type { Schemas } from "@/api/client";
import { useCreatePoolToken, useRenamePoolToken, useRevokePoolToken } from "@/api/pool-queries";

// Connect a runner's token (docs/spec/connecting-a-runner.md, Connecting a runner): made once when the panel opens,
// named "Runner <n>" by default, and shown once. Renaming it changes its name alone. Reopened for a token already made
// (`replaces`), the new one takes its place: fact keeps only a token's hash, so the first command cannot be shown again.

type Created = Schemas["PoolTokenCreated"];

/** The token a new one takes the place of, by its id, and the name both carry. */
export interface ReplacedToken {
  id: number;
  name: string | undefined;
}

export function useConnectToken(
  project: string,
  pool: string,
  firstName: string,
  replaces?: ReplacedToken,
) {
  const create = useCreatePoolToken(project, pool);
  const naming = useRenamePoolToken(project, pool);
  const revoke = useRevokePoolToken(project, `${project}/${pool}`);
  const [created, setCreated] = useState<Created>();
  const asked = useRef(false); // once per panel, Strict Mode's second effect included
  const { mutate } = create;
  const { mutate: revokeToken } = revoke;
  const replacedId = replaces?.id;
  const make = useCallback(() => {
    mutate(firstName, {
      onSuccess: (next) => {
        setCreated(next);
        if (replacedId !== undefined) revokeToken(replacedId);
      },
    });
  }, [mutate, revokeToken, firstName, replacedId]);
  useEffect(() => {
    if (asked.current) return;
    asked.current = true;
    make();
  }, [make]);

  /** Name the runner `name`: its token, and the command copied already, keep working. */
  const rename = (name: string) => {
    const wanted = name.trim();
    if (!created || !wanted || wanted === created.record.name) return;
    naming.mutate(
      { tokenId: created.record.id, name: wanted },
      {
        onSuccess: (record) => {
          setCreated({ ...created, record });
        },
      },
    );
  };

  return {
    created,
    pending: create.isPending,
    error: create.error,
    retry: make,
    rename,
    renameError: naming.error,
  };
}
