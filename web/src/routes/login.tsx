import { useEffect, useState } from "react";

import { GitHubMark, Icon } from "@/components/icons";
import { PencilImage } from "@/components/pencil-image";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Heading } from "@/components/ui/heading";
import {
  ADMIN_PATH,
  LOGIN_PATH,
  afterLogin,
  isAdminPage,
  returnedError,
  signedIn,
  startSession,
} from "@/lib/session";
import { supabase } from "@/lib/supabase";
import { EmailSignIn, type EmailStatus } from "@/routes/login-email";

// `/login`, outside the app shell: every other page sends a signed-out browser here (`router.tsx`). Hosted, people
// sign in with GitHub through Supabase Auth, and nothing else (docs/spec/access.md, Sign-in is GitHub, by
// invitation); back from Supabase, the page exchanges its access token for the API's session cookie. Supabase sends
// back a GitHub account nobody invited (sign-ups are off): the page says so, with a link to the landing page's Keep me
// posted. A person who came through a link in an email is asked to sign in with GitHub instead. Locally there is no
// Supabase: the one-time link `fact dev` prints signs in.
//
// `/admin/login` is the same page for factory admins, with a sign-in link by email below GitHub (docs/spec/access.md).
// Supabase sends people back only to `/login`, so both ways come back to `/login?redirect=<the admin page>`, which
// shows the email field too: there, a link used already or too old says so, and the field asks for a new one.

/** The landing page's last section: Keep me posted, by email and on Discord (docs/spec/site.md, Signup). */
const KEEP_ME_POSTED_URL = "https://sofact.dev/#community";

type Status =
  | { loginPhase: "idle" }
  | { loginPhase: "working" }
  | { loginPhase: "not_invited" }
  | { loginPhase: "needs_github" }
  | { loginPhase: "email_link_expired" }
  | EmailStatus;

async function exchange(accessToken: string): Promise<Status | "started"> {
  try {
    const started = await startSession(accessToken);
    if (started === "started") return started;
    if (started === "needs_github") return { loginPhase: "needs_github" };
    return {
      loginPhase: "error",
      message: `Could not sign in: the API answered ${String(started)}.`,
    };
  } catch {
    return { loginPhase: "error", message: "Could not sign in: the API is out of reach." };
  }
}

/** Back from Supabase (or already signed in), go on to `target`; otherwise stay on the page. */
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
        if (!error) return { loginPhase: "idle" };
        if (error === "email_link_expired" && !isAdminPage(target)) {
          return { loginPhase: "needs_github" };
        }
        return typeof error === "string"
          ? { loginPhase: error }
          : { loginPhase: "error", message: error.message };
      }
      const next = await exchange(session.access_token);
      if (next === "started") {
        onSignedIn(target);
        return { loginPhase: "working" };
      }
      await supabase?.auth.signOut();
      return next;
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

/** Where to go once signed in: from `/admin/login`, the admin page asked for, else `/admin`. */
function loginTarget(redirect: string | undefined, admin: boolean): string {
  if (!admin) return afterLogin(redirect);
  return isAdminPage(redirect) ? afterLogin(redirect) : ADMIN_PATH;
}

/** The page Supabase sends people back to: `/login`, the one it allows (from `/admin/login` too), with `?redirect=`. */
function backTo(target: string): string {
  const back = new URL(LOGIN_PATH, window.location.origin);
  back.searchParams.set("redirect", target);
  return back.href;
}

export function LoginPage({
  redirect,
  onSignedIn,
  admin = false,
}: {
  redirect?: string | undefined;
  onSignedIn: (to: string) => void;
  /** `/admin/login`: the email field below GitHub, and `/admin` once signed in. */
  admin?: boolean;
}) {
  const target = loginTarget(redirect, admin);
  const [status, setStatus] = useSignInOnArrival(target, onSignedIn);
  const back = backTo(target);
  return (
    <main className="mx-auto flex min-h-screen w-full max-w-sm flex-col justify-center gap-6 px-4 py-8">
      <div className="flex items-center gap-3">
        <PencilImage name="logomark" className="size-10" />
        <Heading level="page">Sign in</Heading>
      </div>
      {supabase ? (
        <SupabaseSignIn
          status={status}
          setStatus={setStatus}
          back={back}
          withEmail={admin || isAdminPage(target)}
        />
      ) : (
        <p className="text-ink-muted">
          Open the one-time sign-in link <code className="font-mono">fact dev</code> prints at each
          start. Each link signs in once: after signing out, restart{" "}
          <code className="font-mono">fact dev</code> for a new one.
        </p>
      )}
      {status.loginPhase === "not_invited" && <NotInvited />}
      {status.loginPhase === "needs_github" && (
        <Callout tone="error" role="alert">
          Sign in with GitHub to continue. fact doesn&apos;t accept sign-in links sent by email.
        </Callout>
      )}
      {status.loginPhase === "email_link_expired" && (
        <Callout tone="error" role="alert">
          This sign-in link was used already or is too old. Ask for a new one.
        </Callout>
      )}
      {status.loginPhase === "error" && (
        <Callout tone="error" role="alert">
          {status.message}
        </Callout>
      )}
    </main>
  );
}

function NotInvited() {
  return (
    <Callout
      tone="error"
      role="alert"
      actions={
        <Button variant="secondary" size="sm" asChild>
          <a href={KEEP_ME_POSTED_URL}>
            <Icon name="mail" />
            Keep me posted
          </a>
        </Button>
      }
    >
      <p className="font-medium">This GitHub account is not invited.</p>
      <p>
        fact is in private beta. If you were invited, sign in with the GitHub account whose primary
        email received the invitation.
      </p>
    </Callout>
  );
}

function SupabaseSignIn({
  status,
  setStatus,
  back,
  withEmail,
}: {
  status: Status;
  setStatus: (status: Status) => void;
  /** Where Supabase comes back to, `/login` with `?redirect=`. */
  back: string;
  /** A factory admin's page: the email field below GitHub. */
  withEmail: boolean;
}) {
  if (!supabase) {
    return null;
  }
  const auth = supabase.auth;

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

  if (status.loginPhase === "sent") {
    return <p>We sent a sign-in link to {status.email}. Open it in this browser.</p>;
  }
  const gitHub = (
    <Button onClick={() => void withGitHub()} disabled={status.loginPhase === "working"}>
      <GitHubMark />
      Continue with GitHub
    </Button>
  );
  if (!withEmail) return gitHub;
  return (
    <div className="flex flex-col gap-4">
      {gitHub}
      <EmailSignIn
        auth={auth}
        back={back}
        working={status.loginPhase === "working"}
        setStatus={setStatus}
      />
    </div>
  );
}
