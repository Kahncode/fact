// The "Keep me posted" signup (docs/spec/site.md, Signup): /api/subscribe checks the address and mails one signed
// confirmation link, which carries the wish to join the private beta; /api/confirm verifies it, adds the address to the
// list and, for the beta, marks the contact and tells the owner. Double opt-in, no database. Everything
// outside (the mail, the list, the clock, the pages) is injected, so the Worker, the local preview and the
// tests run the same code.
import { betaRequestMail, confirmationMail } from "./mail.ts";
import type { RecentSends } from "./recent.ts";
import { ResendError, type Contacts, type Mailer } from "./resend.ts";
import { signToken, verifyToken } from "./token.ts";

/** The honeypot: a field people never see. A post that fills it is answered as sent, and nothing is sent. */
export const HONEYPOT = "website";

/** The form's checkbox asking to join the private beta, `yes` when ticked. */
export const BETA_FIELD = "beta";

/** The pages /api/confirm answers a refused link with (src/pages/subscribe/[state].astro). */
export type RefusedPage = "invalid" | "expired" | "used" | "failed";

export interface SignupDeps {
  secret: string;
  /** Who is told of each request to join the beta, a setting of the Worker. */
  owner: string;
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

/** The per-address mark's key: an HMAC of the address and its wish, so the cache holds no address, and a request for
 * the beta is not held back by the same address's signup without it. */
async function recentKey(email: string, beta: boolean, secret: string): Promise<string> {
  const data = new TextEncoder().encode(`recent\n${email}${beta ? "\nbeta" : ""}`);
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
  const beta = form.get(BETA_FIELD) === "yes";
  const key = await recentKey(email, beta, deps.secret);
  if (await deps.recent.seen(key)) return answer(request, "sent");
  // marked before the send, so a repeat that arrives while the mail is on its way gets none; cleared if it fails
  await deps.recent.mark(key);
  const token = await signToken(email, beta, deps.secret, deps.now());
  const link = new URL(`/api/confirm?token=${token}`, request.url).toString();
  try {
    await deps.mailer.send(confirmationMail(email, link, beta));
  } catch (error) {
    console.error(error instanceof ResendError ? error.message : "sending the confirmation failed");
    await deps.recent.clear(key);
    return answer(request, "failed");
  }
  return answer(request, "sent");
}

/** Puts the address on the list, marked for the beta when it asked: whether that took a step, so a used link does
 * nothing. A link is used once: an address on the list (marked, for a beta request) means it was, or the person had
 * joined before; someone who left the list and signed up again is put back, someone on it who asks for the beta is
 * marked. */
async function enlist(email: string, beta: boolean, contacts: Contacts): Promise<boolean> {
  const contact = await contacts.find(email);
  if (!contact) await contacts.add(email);
  else if (contact.unsubscribed) await contacts.resubscribe(email);
  else if (!beta || contact.beta) return false;
  if (beta && !contact?.beta) await contacts.markBeta(email);
  return true;
}

/** Tells the owner of a request to join the beta. A failure leaves the person confirmed and is logged without either
 * address (a Resend error carries only its status). */
async function tellOwner(email: string, deps: SignupDeps): Promise<void> {
  try {
    await deps.mailer.send(betaRequestMail(deps.owner, email));
  } catch (error) {
    const reason = error instanceof ResendError ? `: ${error.message}` : "";
    console.error(`Telling the owner of a beta request failed${reason}`);
  }
}

/** GET /api/confirm: a valid, unused link adds the address (or puts back one that left, or marks one on the list
 * that asks for the beta), tells the owner of a beta request, and redirects to the page that says so, so a reload
 * never opens the used link again; any other is refused. */
export async function confirm(request: Request, deps: SignupDeps): Promise<Response> {
  const token = new URL(request.url).searchParams.get("token") ?? "";
  const verified = await verifyToken(token, deps.secret, deps.now());
  if (!verified.ok) return deps.page(verified.reason, 400, request);
  const { email, beta } = verified;
  try {
    if (!(await enlist(email, beta, deps.contacts))) return await deps.page("used", 409, request);
  } catch (error) {
    console.error(error instanceof ResendError ? error.message : "adding the contact failed");
    return deps.page("failed", 502, request);
  }
  if (beta) await tellOwner(email, deps);
  const page = beta ? "/subscribe/beta/" : "/subscribe/confirmed/";
  return Response.redirect(new URL(page, request.url).toString(), 303);
}
