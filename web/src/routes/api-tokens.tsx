import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { apiTokensQuery, useRevokeApiToken } from "@/api/api-token-queries";
import type { Schemas } from "@/api/client";
import { CreateApiTokenDialog } from "@/components/account/create-api-token";
import { DataTable } from "@/components/data-table";
import { Icon } from "@/components/icons";
import { Page } from "@/components/page";
import { RelativeTime } from "@/components/relative-time";
import { Empty, ErrorState, Loading } from "@/components/states";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { StatusChip, Tag } from "@/components/ui/chip";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import type { Column } from "@/lib/table";

// `/account/api-tokens` (docs/spec/ui-settings.md, API tokens), for any signed-in person: their own API tokens, with
// Create token at the title's right. Each row says its rights, when it expires and when it was last used; Revoke asks
// to confirm, since whatever uses the token stops at once. An expired token stays, marked Expired, until Remove, which
// does not ask.

type Token = Schemas["ApiTokenOut"];

function access(token: Token) {
  return (
    <>
      {token.write ? "Read and write" : "Read"}
      {token.admin && (
        <span className="ml-2">
          <Tag>Admin</Tag>
        </span>
      )}
    </>
  );
}

function columns(
  onRevoke: (token: Token) => void,
  onRemove: (token: Token) => void,
): Column<Token>[] {
  return [
    {
      id: "name",
      header: "Name",
      cell: (token) => <span className="font-medium">{token.name}</span>,
    },
    { id: "access", header: "Access", cell: access },
    {
      id: "expires",
      header: "Expires",
      cell: (token) =>
        token.expired ? (
          <StatusChip status="queued" size="sm">
            Expired
          </StatusChip>
        ) : (
          <RelativeTime value={token.expires_at} />
        ),
    },
    {
      id: "used",
      header: "Last used",
      cell: (token) =>
        token.last_used_at ? (
          <RelativeTime value={token.last_used_at} />
        ) : (
          <span className="text-muted-foreground">Never</span>
        ),
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (token) =>
        token.expired ? (
          <Button
            size="sm"
            variant="secondary"
            writes
            onClick={() => {
              onRemove(token);
            }}
          >
            <Icon name="close" />
            Remove
          </Button>
        ) : (
          <Button
            size="sm"
            variant="destructive"
            writes
            onClick={() => {
              onRevoke(token);
            }}
          >
            <Icon name="delete" />
            Revoke
          </Button>
        ),
    },
  ];
}

export function ApiTokensPage() {
  const tokens = useQuery(apiTokensQuery);
  const revoke = useRevokeApiToken();
  const [creating, setCreating] = useState(false);
  const [revoking, setRevoking] = useState<Token>();
  const rows = tokens.data?.tokens ?? [];
  const table = columns(setRevoking, (token) => {
    revoke.mutate(token.id);
  });
  return (
    <Page
      title="API tokens"
      subtitle="A token lets your scripts and agents call fact as you."
      width="narrow"
      actions={
        <Button
          writes
          onClick={() => {
            setCreating(true);
          }}
        >
          <Icon name="add" />
          Create token
        </Button>
      }
    >
      {tokens.isPending && <Loading label="Loading your API tokens…" />}
      {tokens.isError && (
        <ErrorState
          message="Could not load your API tokens"
          error={tokens.error}
          onRetry={() => void tokens.refetch()}
        />
      )}
      <ActionError error={revoke.error} what="revoke the token" />
      {tokens.data && rows.length === 0 && (
        <Empty title="No API tokens yet" sketch="folder" size="page">
          Got a script in mind?
        </Empty>
      )}
      {rows.length > 0 && (
        <DataTable
          label="Your API tokens"
          columns={table}
          rows={rows}
          rowKey={(token) => String(token.id)}
        />
      )}
      {creating && tokens.data && (
        <CreateApiTokenDialog
          adminOffered={tokens.data.admin_offered}
          onClose={() => {
            setCreating(false);
          }}
        />
      )}
      {revoking && (
        <ConfirmDialog
          question={`Revoke ${revoking.name}?`}
          deletes="Whatever uses this token stops working at once."
          stays="What it did stays in fact's history."
          action="Revoke token"
          pending={revoke.isPending}
          onConfirm={() => {
            revoke.mutate(revoking.id, {
              onSuccess: () => {
                setRevoking(undefined);
              },
            });
          }}
          onCancel={() => {
            setRevoking(undefined);
          }}
        />
      )}
    </Page>
  );
}
