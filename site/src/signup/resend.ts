// The Resend calls the signup makes: send a mail, look a contact up, add it to the audience, put back one that left,
// mark one that asked to join the beta (a contact property, created first when Resend does not have it yet). The
// `fetch` is injected, so tests run without the network (docs/guides/deploy.md: the domain sofact.dev is verified
// there).

/** One mail to one address. */
export interface Mail {
  to: string;
  subject: string;
  text: string;
  html: string;
}

export interface Mailer {
  send(mail: Mail): Promise<void>;
}

/** An address the list knows: on it, or kept after leaving it (`unsubscribed`); `beta` once it asked to join. */
export interface Contact {
  unsubscribed: boolean;
  beta: boolean;
}

/** The list: looking an address up, adding one (with the time it was confirmed), putting back one that left, marking
 * one that asked to join the private beta. */
export interface Contacts {
  /** The contact, or undefined when the list has never had the address. */
  find(email: string): Promise<Contact | undefined>;
  add(email: string): Promise<void>;
  resubscribe(email: string): Promise<void>;
  markBeta(email: string): Promise<void>;
}

export const SENDER = "fact <no-reply@sofact.dev>";
const API = "https://api.resend.com";

/** The contact property saying the person asked to join the beta: a string, `yes` once asked, `no` until then. */
export const BETA_PROPERTY = "beta_requested";
const BETA_ASKED = "yes";

/** Whether a contact's `properties` (each `{ value, type }` in Resend's answer) say the beta was asked for. */
function askedBeta(properties: unknown): boolean {
  if (typeof properties !== "object" || properties === null) return false;
  const property: unknown = (properties as Record<string, unknown>)[BETA_PROPERTY];
  const value =
    typeof property === "object" && property !== null
      ? (property as { value?: unknown }).value
      : property;
  return value === BETA_ASKED;
}

export class ResendError extends Error {}

/** Resend as the mailer and the list: the API key and the audience the contacts go to. */
export function resendClient(
  apiKey: string,
  audienceId: string,
  fetcher: typeof fetch = fetch,
): Mailer & Contacts {
  const call = async (path: string, init: RequestInit = {}): Promise<Response> => {
    const headers = { Authorization: `Bearer ${apiKey}`, "Content-Type": "application/json" };
    return fetcher(`${API}${path}`, { ...init, headers });
  };
  // never the response body or the key in the error: only what failed and its status
  const fail = (what: string, response: Response) =>
    new ResendError(`Resend ${what} failed: HTTP ${String(response.status)}`);
  const contacts = `/audiences/${encodeURIComponent(audienceId)}/contacts`;
  // a property must exist before a contact can carry it: created the first time it is needed
  const ensureBetaProperty = async () => {
    const listed = await call("/contact-properties?limit=100");
    if (!listed.ok) throw fail("list contact properties", listed);
    const body = (await listed.json().catch(() => ({}))) as { data?: { key?: unknown }[] };
    if (body.data?.some((property) => property.key === BETA_PROPERTY)) return;
    const created = await call("/contact-properties", {
      method: "POST",
      body: JSON.stringify({ key: BETA_PROPERTY, type: "string", fallback_value: "no" }),
    });
    if (!created.ok) throw fail("create contact property", created);
  };
  return {
    async send(mail) {
      const response = await call("/emails", {
        method: "POST",
        body: JSON.stringify({ from: SENDER, ...mail }),
      });
      if (!response.ok) throw fail("send", response);
    },
    async find(email) {
      // the contact itself, not its audience's copy: only it carries the properties
      const response = await call(`/contacts/${encodeURIComponent(email)}`);
      if (response.status === 404) return undefined;
      if (!response.ok) throw fail("contact lookup", response);
      const body = (await response.json().catch(() => ({}))) as {
        unsubscribed?: unknown;
        properties?: unknown;
      };
      return { unsubscribed: body.unsubscribed === true, beta: askedBeta(body.properties) };
    },
    async markBeta(email) {
      await ensureBetaProperty();
      const response = await call(`/contacts/${encodeURIComponent(email)}`, {
        method: "PATCH",
        body: JSON.stringify({ properties: { [BETA_PROPERTY]: BETA_ASKED } }),
      });
      if (!response.ok) throw fail("mark contact for the beta", response);
    },
    async resubscribe(email) {
      const response = await call(`${contacts}/${encodeURIComponent(email)}`, {
        method: "PATCH",
        body: JSON.stringify({ unsubscribed: false }),
      });
      if (!response.ok) throw fail("resubscribe contact", response);
    },
    async add(email) {
      const response = await call(contacts, {
        method: "POST",
        body: JSON.stringify({ email, unsubscribed: false }),
      });
      if (!response.ok) throw fail("add contact", response);
    },
  };
}
