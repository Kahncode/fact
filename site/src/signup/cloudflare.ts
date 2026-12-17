// The signup on Cloudflare: its dependencies from the Worker's variables and secrets (site/README.md, The signup).
// Without them it refuses to run rather than fall back to the local preview's console and file.
import { cacheRecentSends } from "./recent.ts";
import { resendClient } from "./resend.ts";
import { answer, type RefusedPage, type SignupDeps } from "./signup.ts";

export interface Env {
  SUBSCRIBE_SECRET?: string;
  RESEND_API_KEY?: string;
  RESEND_AUDIENCE_ID?: string;
  /** Who is told of each request to join the beta: the owner's own address, never in the repository. */
  OWNER_EMAIL?: string;
  /** The static build, the Worker's assets binding (wrangler.jsonc). */
  ASSETS: { fetch(input: Request | string): Promise<Response> };
}

/** A built page of the site, answered with `status` (a refused link keeps its 4xx). */
export function assetPage(assets: Env["ASSETS"]) {
  return async (state: RefusedPage, status: number, request: Request): Promise<Response> => {
    const page = await assets.fetch(new URL(`/subscribe/${state}/`, request.url).toString());
    return new Response(page.body, {
      status,
      headers: { "Content-Type": "text/html; charset=utf-8" },
    });
  };
}

/** The signup's dependencies, or undefined (and a log line naming what is missing) when a variable is not set. */
export function cloudflareDeps(env: Env): SignupDeps | undefined {
  const {
    SUBSCRIBE_SECRET: secret,
    RESEND_API_KEY: apiKey,
    RESEND_AUDIENCE_ID: audienceId,
    OWNER_EMAIL: owner,
  } = env;
  if (!secret || !apiKey || !audienceId || !owner) {
    const missing = Object.entries({
      SUBSCRIBE_SECRET: secret,
      RESEND_API_KEY: apiKey,
      RESEND_AUDIENCE_ID: audienceId,
      OWNER_EMAIL: owner,
    })
      .filter(([, value]) => !value)
      .map(([name]) => name);
    console.error(`The signup is not configured: ${missing.join(", ")} not set`);
    return undefined;
  }
  const resend = resendClient(apiKey, audienceId);
  return {
    secret,
    owner,
    mailer: resend,
    contacts: resend,
    recent: cacheRecentSends(),
    page: assetPage(env.ASSETS),
    now: Date.now,
  };
}

/** The form's answer while the signup is not configured: it failed, nothing was sent. */
export const notConfigured = (request: Request) => answer(request, "failed");
