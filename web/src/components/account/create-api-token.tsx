import { useRef, useState } from "react";

import { type ApiTokenCreate, useCreateApiToken } from "@/api/api-token-queries";
import { LIMITS } from "@/api/limits";
import { Icon } from "@/components/icons";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { CopyBox } from "@/components/ui/copy-button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input } from "@/components/ui/input";
import { RadioCards } from "@/components/ui/radio-cards";
import { Select } from "@/components/ui/select";

// Create token (docs/spec/ui-settings.md, API tokens): a name, Read or Read and write, Admin (only for a person with an
// admin right, `admin_offered`, off by default) and the expiry, 90 days by default. Once made, the same dialog shows the
// token once, with Copy, and how to send it.

type Access = "read" | "write";
/** Whether each choice lets the token write. */
const WRITES: Record<Access, boolean> = { read: false, write: true };
type Days = ApiTokenCreate["days"];

const ACCESS = [
  { value: "read", title: "Read", help: "See what you see. Changes nothing." },
  {
    value: "write",
    title: "Read and write",
    help: "Also act as you: start runs, answer gates, plan.",
  },
] as const;

const EXPIRIES: { days: Days; label: string }[] = [
  { days: 30, label: "30 days" },
  { days: 90, label: "90 days" },
  { days: 365, label: "1 year" },
];

function Created({ name, token, onClose }: { name: string; token: string; onClose: () => void }) {
  return (
    <Dialog title={name} onClose={onClose}>
      <p className="text-sm">Copy the token now. It is shown only once.</p>
      <CopyBox
        text={token}
        label="Copy the token"
        className="rounded-md border bg-paper-sunken px-3 py-2"
      >
        <code aria-label="The token" className="font-mono text-xs leading-5 break-all">
          {token}
        </code>
      </CopyBox>
      <p className="text-xs text-muted-foreground">
        Send it as <span className="font-mono">Authorization: Bearer &lt;token&gt;</span>.
      </p>
      <div className="flex justify-end">
        <Button onClick={onClose}>
          <Icon name="done" />
          Done
        </Button>
      </div>
    </Dialog>
  );
}

export function CreateApiTokenDialog({
  adminOffered,
  onClose,
}: {
  adminOffered: boolean;
  onClose: () => void;
}) {
  const [name, setName] = useState("");
  const [access, setAccess] = useState<Access>("read");
  const [admin, setAdmin] = useState(false);
  const [days, setDays] = useState<Days>(90);
  const create = useCreateApiToken();
  const field = useRef<HTMLInputElement>(null);
  if (create.data) {
    return <Created name={create.data.record.name} token={create.data.token} onClose={onClose} />;
  }
  const trimmed = name.trim();
  return (
    <Dialog title="Create token" onClose={onClose} initialFocus={field}>
      <form
        className="flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (!trimmed) return;
          create.mutate({
            name: trimmed,
            write: WRITES[access],
            admin: adminOffered && admin,
            days,
          });
        }}
      >
        <Field label="Name">
          <Input
            ref={field}
            value={name}
            onChange={(event) => {
              setName(event.target.value);
            }}
            maxLength={LIMITS.ApiTokenCreate.name}
            placeholder="Claude diagnosis"
            autoComplete="off"
          />
        </Field>
        <RadioCards title="Access" value={access} options={ACCESS} onChange={setAccess} />
        {adminOffered && (
          <Checkbox
            checked={admin}
            onChange={(event) => {
              setAdmin(event.target.checked);
            }}
            className="items-start gap-3"
          >
            <span className="flex flex-col gap-0.5">
              <span className="font-medium">Admin</span>
              <span className="text-xs text-muted-foreground">Use your admin rights too.</span>
            </span>
          </Checkbox>
        )}
        <Field label="Expires after">
          <Select
            size="default"
            value={days}
            onChange={(event) => {
              setDays(Number(event.target.value) as Days);
            }}
          >
            {EXPIRIES.map((expiry) => (
              <option key={expiry.days} value={expiry.days}>
                {expiry.label}
              </option>
            ))}
          </Select>
        </Field>
        {create.isError && (
          <ErrorState message={`Could not create the token: ${create.error.message}`} />
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" writes disabled={!trimmed} pending={create.isPending}>
            <Icon name="add" />
            Create token
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
