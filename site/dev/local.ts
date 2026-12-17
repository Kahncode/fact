// The signup with no accounts, for the local preview: the confirmation link printed to the console instead of mailed,
// the list kept in site/.dev-contacts.json (git-ignored). Node only; never on Cloudflare (src/signup/cloudflare.ts).
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import type { Contacts, Mail, Mailer } from "../src/signup/resend.ts";

interface Contact {
  email: string;
  confirmed_at: string;
  unsubscribed?: boolean;
}

/** Prints each mail's link instead of sending it. */
export const consoleMailer: Mailer = {
  send(mail: Mail) {
    const link = /https?:\/\/\S+/.exec(mail.text)?.[0] ?? mail.text;
    console.log(
      `\n[signup] no RESEND_API_KEY: the confirmation for ${mail.to} is not mailed. Open:\n  ${link}\n`,
    );
    return Promise.resolve();
  },
};

/** The list as a JSON file: `{ "contacts": [{ "email", "confirmed_at", "unsubscribed"? }] }`. */
export function fileContacts(path: string, now: () => number = Date.now): Contacts {
  const read = (): Contact[] =>
    existsSync(path)
      ? (JSON.parse(readFileSync(path, "utf8")) as { contacts: Contact[] }).contacts
      : [];
  const write = (contacts: Contact[]) => {
    writeFileSync(path, `${JSON.stringify({ contacts }, null, 2)}\n`);
  };
  return {
    find(email) {
      const contact = read().find((entry) => entry.email === email);
      return Promise.resolve(contact && { unsubscribed: contact.unsubscribed === true });
    },
    add(email) {
      const contacts = [...read(), { email, confirmed_at: new Date(now()).toISOString() }];
      write(contacts);
      console.log(`[signup] ${email} confirmed, kept in ${path}`);
      return Promise.resolve();
    },
    resubscribe(email) {
      const confirmed_at = new Date(now()).toISOString();
      write(read().map((entry) => (entry.email === email ? { email, confirmed_at } : entry)));
      console.log(`[signup] ${email} confirmed again, kept in ${path}`);
      return Promise.resolve();
    },
  };
}

/** The variables of a `.dev.vars` file (KEY=VALUE lines, `#` comments, optional quotes), as wrangler reads it. */
export function readDevVars(path: string): Record<string, string> {
  if (!existsSync(path)) return {};
  const vars: Record<string, string> = {};
  for (const line of readFileSync(path, "utf8").split(/\r?\n/)) {
    const match = /^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/.exec(line);
    if (!match?.[1] || line.trim().startsWith("#")) continue;
    vars[match[1]] = (match[2] ?? "").replace(/^(["'])(.*)\1$/, "$2");
  }
  return vars;
}
