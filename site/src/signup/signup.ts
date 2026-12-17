// The "Keep me posted" signup (docs/spec/site.md, Signup): /api/subscribe checks the address and mails one signed
// confirmation link; /api/confirm verifies it and adds the address to the list. Double opt-in, no database. Everything
// outside (the mail, the list, the clock, the pages) is injected, so the Worker, the local preview and the
// tests run the same code.
import { confirmationMail } from "./mail.ts";
import type { RecentSends } from "./recent.ts";
import type { Contacts, Mailer } from "./resend.ts";
import { signToken, verifyToken } from "./token.ts";

/** The honeypot: a field people never see. A post that fills it is answered as sent, and nothing is sent. */
export const HONEYPOT = "website";

/** The pages /api/confirm answers a refused link with (src/pages/subscribe/[state].astro). */
export type RefusedPage = "invalid" | "expired" | "used" | "failed";

export interface SignupDeps {
  secret: string;
  mailer: Mailer;
  contacts: Contacts;
  recent: RecentSends;
  /** A built page of the site, answered with `status`. */
  page(state: RefusedPage, status: number, request: Request): Promise<Response>;
  now(): number;
}

export type Outcome = "sent" | "invalid" | "failed";
const STATUS: Record<Outcome, number> = { sent: 200, invalid: 400, failed: 502 };

/** A plausible address, lowercased: one @, a dot in the domain, no spaces or control characters, at most 254. */
export function normalizeEmail(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  const email = value.trim().toLowerCase();
  if (email.length > 254 || !/^[^\s@\p{Cc}]+@[^\s@\p{Cc}]+\.[^\s@\p{Cc}]+$/u.test(email))
    return undefined;
  return email;
}

/** JSON for the page's form (it asks for it), a redirect back to the form's section for a plain post. */
export function answer(request: Request, outcome: Outcome): Response {
  if (request.headers.get("Accept")?.includes("application/json")) {
    return Response.json(
      { ok: outcome === "sent", ...(outcome !== "sent" && { error: outcome }) },
      {
        status: STATUS[outcome],
      },
    );
  }
  return Response.redirect(
    new URL(`/?subscribe=${outcome}#community`, request.url).toString(),
    303,
  );
}

/** The per-address mark's key: an HMAC of the address, so the cache holds no address. */
async function recentKey(email: string, secret: string): Promise<string> {
  const data = new TextEncoder().encode(`recent\n${email}`);
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const digest = new Uint8Array(await crypto.subtle.sign("HMAC", key, data));
  return Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** POST /api/subscribe: one confirmation mail per address an hour, none for a malformed address or a filled honeypot. */
export async function subscribe(request: Request, deps: SignupDeps): Promise<Response> {
  let form: FormData;
  try {
    form = await request.formData();
  } catch {
    return answer(request, "invalid");
  }
  const trap = form.get(HONEYPOT);
  if (typeof trap === "string" && trap !== "") return answer(request, "sent");
  const email = normalizeEmail(form.get("email"));
  if (!email) return answer(request, "invalid");
  const key = await recentKey(email, deps.secret);
  if (await deps.recent.seen(key)) return answer(request, "sent");
  // marked before the send, so a repeat that arrives while the mail is on its way gets none; cleared if it fails
  await deps.recent.mark(key);
  const token = await signToken(email, deps.secret, deps.now());
  const link = new URL(`/api/confirm?token=${token}`, request.url).toString();
  try {
    await deps.mailer.send(confirmationMail(email, link));
  } catch (error) {
    console.error(error instanceof Error ? error.message : "sending the confirmation failed");
    await deps.recent.clear(key);
    return answer(request, "failed");
  }
  return answer(request, "sent");
}

/** GET /api/confirm: a valid, unused link adds the address (or puts back one that left) and redirects to the
 * page that says so, so a reload never opens the used link again; any other is refused. */
export async function confirm(request: Request, deps: SignupDeps): Promise<Response> {
  const token = new URL(request.url).searchParams.get("token") ?? "";
  const verified = await verifyToken(token, deps.secret, deps.now());
  if (!verified.ok) return deps.page(verified.reason, 400, request);
  try {
    // a link is used once: an address already on the list means it was (or the person had joined before); someone
    // who left the list and signed up again is put back on it
    const contact = await deps.contacts.find(verified.email);
    if (!contact) await deps.contacts.add(verified.email);
    else if (contact.unsubscribed) await deps.contacts.resubscribe(verified.email);
    else return await deps.page("used", 409, request);
  } catch (error) {
    console.error(error instanceof Error ? error.message : "adding the contact failed");
    return deps.page("failed", 502, request);
  }
  return Response.redirect(new URL("/subscribe/confirmed/", request.url).toString(), 303);
}
