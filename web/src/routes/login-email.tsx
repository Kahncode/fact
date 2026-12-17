import type { SupabaseClient } from "@supabase/supabase-js";
import { useState, type SubmitEvent } from "react";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";

// The email field of `/admin/login` (and of `/login` on the way to an admin page): a sign-in link for a factory admin.
// Accounts exist only because someone was invited, so the link never creates one (`shouldCreateUser: false`).

export type EmailStatus =
  | { loginPhase: "working" }
  | { loginPhase: "sent"; email: string }
  | { loginPhase: "error"; message: string };

const REFUSED = "This account cannot sign in to this factory.";

// What Supabase answers an email link for an address with no account (sign-ups are off, `shouldCreateUser: false`).
const NO_ACCOUNT = new Set(["user_not_found", "otp_disabled", "signup_disabled"]);

export function EmailSignIn({
  auth,
  back,
  working,
  setStatus,
}: {
  auth: SupabaseClient["auth"];
  /** Where the link comes back to, `/login?redirect=<the admin page>`. */
  back: string;
  working: boolean;
  setStatus: (status: EmailStatus) => void;
}) {
  const [email, setEmail] = useState("");

  async function send(event: SubmitEvent) {
    event.preventDefault();
    setStatus({ loginPhase: "working" });
    const { error } = await auth.signInWithOtp({
      email,
      options: { shouldCreateUser: false, emailRedirectTo: back },
    });
    if (!error) {
      setStatus({ loginPhase: "sent", email });
    } else {
      const refused = error.code !== undefined && NO_ACCOUNT.has(error.code);
      setStatus({ loginPhase: "error", message: refused ? REFUSED : error.message });
    }
  }

  return (
    <form onSubmit={(event) => void send(event)} className="flex flex-col gap-2">
      <Field label="Email">
        <Input
          id="login-email"
          type="email"
          required
          autoComplete="email"
          value={email}
          onChange={(event) => {
            setEmail(event.target.value);
          }}
        />
      </Field>
      <Button type="submit" variant="secondary" disabled={working}>
        <Icon name="mail" />
        Email a sign-in link
      </Button>
    </form>
  );
}
