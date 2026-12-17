import { useCallback, useEffect, useRef, useState } from "react";

import type { Schemas } from "@/api/client";
import { useCreatePoolToken, useRevokePoolToken } from "@/api/pool-queries";

// Connect a runner's token (docs/spec/connecting-a-runner.md, Connecting a runner): made once when the panel opens,
// named "Runner <n>" by default, and shown once. Renaming it before a runner used it makes a new one under the new name
// and revokes the first, since a token's name never changes. Reopened for a token already made (`replaces`), the new one
// takes its place: fact keeps only a token's hash, so the first command cannot be shown again.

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
  const revoke = useRevokePoolToken(project, `${project}/${pool}`);
  const [created, setCreated] = useState<Created>();
  const [renamed, setRenamed] = useState(false);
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

  /** Name the runner `name`: a new token under it, the old one revoked. */
  const rename = (name: string) => {
    const wanted = name.trim();
    if (!created || !wanted || wanted === created.record.name) return;
    const old = created.record.id;
    create.mutate(wanted, {
      onSuccess: (next) => {
        setCreated(next);
        setRenamed(true);
        revoke.mutate(old);
      },
    });
  };

  return {
    created,
    /** The token took the place of an earlier one, whose command no longer works. */
    replaced: created !== undefined && (renamed || replacedId !== undefined),
    pending: create.isPending,
    error: create.error,
    retry: make,
    rename,
  };
}
