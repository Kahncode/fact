import { api } from "@/api/client";
import { claimSavedChats, forgetSavedChats, leaveSavedChats } from "@/lib/chat-store";
import { claimUnsent, forgetUnsent } from "@/lib/unsent";
import { turnOffDevice } from "@/lib/notified-device";
import { supabase } from "@/lib/supabase";

// The UI's session is the API's cookie (`docs/spec/access.md`, Auth). Signed in through Supabase, the UI exchanges
// its access token for it once; every later call and stream sends the cookie alone.

export const LOGIN_PATH = "/login";
/** The factory admins' login page: GitHub and a sign-in link by email (docs/spec/access.md, Sign-in is GitHub). */
export const ADMIN_LOGIN_PATH = "/admin/login";
/** Where a factory admin goes once signed in from `/admin/login`. */
export const ADMIN_PATH = "/admin";

/** How long a confirmed session is trusted without asking again, so navigating does not wait on the API each time. */
export const SESSION_FRESH_MS = 30_000;

let confirmedAt: number | undefined;

// Any call the API refuses as signed out (401) makes the next navigation ask again.
api.use({
  onResponse({ response }) {
    if (response.status === 401) {
      confirmedAt = undefined;
    }
  },
});

/**
 * Whether the session cookie (or the local link's) still signs the browser in, as last confirmed within
 * `SESSION_FRESH_MS`. An API out of reach is not a sign-out: the pages show their own offline states.
 */
export async function signedIn(): Promise<boolean> {
  if (confirmedAt !== undefined && Date.now() - confirmedAt < SESSION_FRESH_MS) {
    return true;
  }
  try {
    const { data, response } = await api.GET("/api/v1/auth/session");
    confirmedAt = response.ok ? Date.now() : undefined;
    // before any page draws: the chats another person left on this browser go, and only this one's are read
    if (data) {
      const person = String(data.user_id ?? data.author);
      claimSavedChats(person);
      claimUnsent(person);
    } else leaveSavedChats();
    return response.ok;
  } catch {
    return true;
  }
}

/** The project a page of it names (`/projects/<project>/...`), else nothing. */
export function projectOfPath(pathname: string): string | undefined {
  const match = /^\/projects\/([^/]+)/.exec(pathname);
  if (!match?.[1]) return undefined;
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return undefined;
  }
}

/**
 * Whether a signed-out browser may open `pathname` (docs/spec/ui.md, Public view): a page of a
 * project the API lets it read, a public one; a private or unknown one answers 404, and every other page is signed in.
 * An API out of reach lets the page show its own offline state, as `signedIn` does.
 */
export async function openSignedOut(pathname: string): Promise<boolean> {
  const project = projectOfPath(pathname);
  if (project === undefined) return false;
  try {
    const { response } = await api.GET("/api/v1/projects/{project}", {
      params: { path: { project } },
    });
    return response.ok;
  } catch {
    return true;
  }
}

/**
 * Exchange a Supabase access token for the session cookie: `started`, `needs_github` when the account has no
 * GitHub identity (403: it came through a link in an email), else the status the API answered.
 */
export async function startSession(
  accessToken: string,
): Promise<"started" | "needs_github" | number> {
  const { response } = await api.POST("/api/v1/auth/session", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  if (response.ok) return "started";
  return response.status === 403 ? "needs_github" : response.status;
}

/** Whether `href` (a path, with its query and fragment) is `/admin` or a page under it. */
export function isAdminPage(href: string | undefined): boolean {
  return href !== undefined && /^\/admin(?=[/?#]|$)/.test(href);
}

/** The login page a signed-out browser asking for `pathname` goes to: the admins' for a page under `/admin`. */
export function loginPathFor(pathname: string): typeof LOGIN_PATH | typeof ADMIN_LOGIN_PATH {
  return isAdminPage(pathname) ? ADMIN_LOGIN_PATH : LOGIN_PATH;
}

/** Notify this device no more, delete the chats saved on it, end both sessions, the API's cookie and Supabase's, then go to the login page. */
export async function signOut(): Promise<void> {
  confirmedAt = undefined;
  await turnOffDevice().catch(() => undefined); // signing out never waits on it
  forgetUnsent();
  await forgetSavedChats();
  await api.POST("/api/v1/auth/logout");
  await supabase?.auth.signOut();
  window.location.assign(LOGIN_PATH);
}

/** Supabase's `error_code` for a GitHub account with no Supabase account: sign-ups are off, so it was not invited. */
const NOT_INVITED_CODE = "signup_disabled";
/** Its `error_code` for a link in an email that was used already or is too old. */
const EMAIL_LINK_CODE = "otp_expired";

/**
 * The error Supabase sent back in the URL (`?error_description=` or `#error_description=`), if any: `not_invited` for
 * an account nobody invited, `email_link_expired` for a link in an email that was used already or is too old, else
 * its message.
 */
export function returnedError(location: {
  search: string;
  hash: string;
}): "not_invited" | "email_link_expired" | { message: string } | undefined {
  for (const part of [location.search, location.hash.replace(/^#/, "")]) {
    const params = new URLSearchParams(part);
    const code = params.get("error_code");
    if (code === NOT_INVITED_CODE) return "not_invited";
    if (code === EMAIL_LINK_CODE) return "email_link_expired";
    const message = params.get("error_description") ?? params.get("error");
    if (message) {
      return { message };
    }
  }
  return undefined;
}

/** Where to go once signed in: `redirect` when it is a path on this origin (`//` and `/\` name another), else Home. */
export function afterLogin(redirect: string | undefined): string {
  return redirect && /^\/(?![/\\])/.test(redirect) ? redirect : "/";
}
