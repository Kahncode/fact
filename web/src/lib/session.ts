import { api } from "@/api/client";
import { supabase } from "@/lib/supabase";

// The UI's session is the API's cookie (`docs/spec/19-cloud.md`, Auth). Signed in through Supabase, the UI exchanges
// its access token for it once; every later call and stream sends the cookie alone.

export const LOGIN_PATH = "/login";

/** Whether the session cookie (or the local link's) still signs the browser in. */
export async function signedIn(): Promise<boolean> {
  const { response } = await api.GET("/api/v1/auth/session");
  return response.ok;
}

/** Exchange a Supabase access token for the session cookie; false when the API refuses it. */
export async function startSession(accessToken: string): Promise<boolean> {
  const { response } = await api.POST("/api/v1/auth/session", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  return response.ok;
}

/** End both sessions, the API's cookie and Supabase's, then go to the login page. */
export async function signOut(): Promise<void> {
  await api.POST("/api/v1/auth/logout");
  await supabase?.auth.signOut();
  window.location.assign(LOGIN_PATH);
}

/** Where to go once signed in: `redirect` when it is a path on this origin (`//` and `/\` name another), else Home. */
export function afterLogin(redirect: string | undefined): string {
  return redirect && /^\/(?![/\\])/.test(redirect) ? redirect : "/";
}
