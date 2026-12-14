import { useEffect, useState, type SubmitEvent } from "react";

import { GitHubMark, Icon } from "@/components/icons";
import { PencilImage } from "@/components/pencil-image";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Heading } from "@/components/ui/heading";
import { Field, Input } from "@/components/ui/input";
import { PRIVACY_PATH, afterLogin, returnedError, signedIn, startSession } from "@/lib/session";
import { supabase } from "@/lib/supabase";

// `/login`, outside the app shell: every other page sends a signed-out browser here (`router.tsx`). Hosted, people
// sign in with Supabase Auth (GitHub or an email link; accounts exist only on the Supabase dashboard, so the email
// link never creates one); back from Supabase, the page exchanges its access token for the API's session cookie.
// Locally there is no Supabase: the one-time link `fact dev` prints signs in.

type Status =
  | { loginPhase: "idle" }
  | { loginPhase: "working" }
  | { loginPhase: "sent"; email: string }
  | { loginPhase: "error"; message: string };

const REFUSED = "This account cannot sign in to this factory.";

// What Supabase answers an email link for an address with no account (sign-ups are off, `shouldCreateUser: false`).
const NO_ACCOUNT = new Set(["user_not_found", "otp_disabled", "signup_disabled"]);

/** Back from Supabase (or already signed in), go on to `target`; otherwise stay on the form. */
function useSignInOnArrival(target: string, onSignedIn: (to: string) => void) {
  const [status, setStatus] = useState<Status>({ loginPhase: "working" });
  useEffect(() => {
    let canceled = false;
    async function arrive(): Promise<Status> {
      if (await signedIn()) {
        onSignedIn(target);
        return { loginPhase: "working" };
      }
      const session = supabase ? (await supabase.auth.getSession()).data.session : null;
      if (!session) {
        const error = returnedError(window.location);
        return error ? { loginPhase: "error", message: error } : { loginPhase: "idle" };
      }
      if (await startSession(session.access_token)) {
        onSignedIn(target);
        return { loginPhase: "working" };
      }
      await supabase?.auth.signOut();
      return { loginPhase: "error", message: REFUSED };
    }
    void arrive().then((next) => {
      if (!canceled) {
        setStatus(next);
      }
    });
    return () => {
      canceled = true;
    };
  }, [target, onSignedIn]);
  return [status, setStatus] as const;
}

export function LoginPage({
  redirect,
  onSignedIn,
}: {
  redirect?: string | undefined;
  onSignedIn: (to: string) => void;
}) {
  const target = afterLogin(redirect);
  const [status, setStatus] = useSignInOnArrival(target, onSignedIn);
  return (
    <main className="mx-auto flex min-h-screen w-full max-w-sm flex-col justify-center gap-6 px-4 py-8">
      <div className="flex items-center gap-3">
        <PencilImage name="logomark" className="size-10" />
        <Heading level="page">Sign in</Heading>
      </div>
      {supabase ? (
        <SupabaseSignIn status={status} setStatus={setStatus} />
      ) : (
        <p className="text-ink-muted">
          Open the one-time sign-in link <code className="font-mono">fact dev</code> prints at each
          start. Each link signs in once: after signing out, restart{" "}
          <code className="font-mono">fact dev</code> for a new one.
        </p>
      )}
      {status.loginPhase === "error" && (
        <Callout tone="error" role="alert">
          {status.message}
        </Callout>
      )}
      <a href={PRIVACY_PATH} className="text-sm text-ink-muted hover:underline">
        Privacy: what fact sends to Sentry and PostHog
      </a>
    </main>
  );
}

function SupabaseSignIn({
  status,
  setStatus,
}: {
  status: Status;
  setStatus: (status: Status) => void;
}) {
  const [email, setEmail] = useState("");
  if (!supabase) {
    return null;
  }
  const auth = supabase.auth;
  const back = window.location.href; // Supabase comes back here, keeping `?redirect=`
  const working = status.loginPhase === "working";

  async function withGitHub() {
    setStatus({ loginPhase: "working" });
    const { error } = await auth.signInWithOAuth({
      provider: "github",
      options: { redirectTo: back },
    });
    if (error) {
      setStatus({ loginPhase: "error", message: error.message });
    }
  }

  async function withEmail(event: SubmitEvent) {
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

  if (status.loginPhase === "sent") {
    return <p>We sent a sign-in link to {status.email}. Open it in this browser.</p>;
  }
  return (
    <div className="flex flex-col gap-4">
      <Button onClick={() => void withGitHub()} disabled={working}>
        <GitHubMark />
        Continue with GitHub
      </Button>
      <form onSubmit={(event) => void withEmail(event)} className="flex flex-col gap-2">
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
    </div>
  );
}
