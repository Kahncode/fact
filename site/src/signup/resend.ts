// The Resend calls the signup makes: send the confirmation mail, look a contact up in the audience, add it. The
// `fetch` is injected, so tests run without the network (docs/deploy.md: the domain sofact.dev is verified there).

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

/** The list: whether an address is on it, and adding one (with the time it was confirmed). */
export interface Contacts {
  has(email: string): Promise<boolean>;
  add(email: string): Promise<void>;
}

export const SENDER = "fact <no-reply@sofact.dev>";
const API = "https://api.resend.com";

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
  return {
    async send(mail) {
      const response = await call("/emails", {
        method: "POST",
        body: JSON.stringify({ from: SENDER, ...mail }),
      });
      if (!response.ok) throw fail("send", response);
    },
    async has(email) {
      const response = await call(`${contacts}/${encodeURIComponent(email)}`);
      if (response.status === 404) return false;
      if (!response.ok) throw fail("contact lookup", response);
      return true;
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
