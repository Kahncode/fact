import { useId, useRef, useState } from "react";

import { useInvite } from "@/api/invitation-queries";
import { LIMITS } from "@/api/limits";
import { Icon } from "@/components/icons";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Section } from "@/components/ui/heading";
import { Field, Input } from "@/components/ui/input";

// Admin's Invite beta-tester (docs/spec/access.md, Sign-in is GitHub, by invitation), listed when the factory can
// invite (`SessionOut.can_invite`): one email address, the primary one of the person's GitHub account. Sending it
// creates their account and emails them fact's invitation; then the field is empty, ready for another, and the line
// under it says who was invited.

export function AdminInvite() {
  const id = useId();
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState<string>();
  const invite = useInvite();
  const input = useRef<HTMLInputElement>(null);
  const address = email.trim();
  return (
    <Section id={id} title="Invite beta-tester">
      <form
        className="flex max-w-md flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (!address) return;
          setSent(undefined);
          invite.mutate(address, {
            onSuccess: () => {
              setSent(address);
              setEmail("");
              input.current?.focus();
            },
          });
        }}
      >
        <Field label="Email" help="The primary email of their GitHub account.">
          <Input
            ref={input}
            type="email"
            value={email}
            onChange={(event) => {
              setEmail(event.target.value);
            }}
            maxLength={LIMITS.InvitationIn.email}
            placeholder="ada@example.com"
            autoComplete="off"
            spellCheck={false}
          />
        </Field>
        {invite.isError && (
          <ErrorState message={`Could not send the invitation: ${invite.error.message}`} />
        )}
        {sent !== undefined && (
          <Callout tone="success" role="status">
            Invitation sent to {sent}.
          </Callout>
        )}
        <Button
          type="submit"
          className="self-start"
          disabled={!address}
          pending={invite.isPending}
        >
          <Icon name="mail" />
          Send invitation
        </Button>
      </form>
    </Section>
  );
}
