// The signup's mails (docs/brand/voice.md): the confirmation (what the link does, how long it holds, that ignoring it
// leaves the address off the list) and the owner's note that someone asked to join the beta. Each has a plain-text
// version and an HTML one with the site's look: paper, ink and a sage button, in inline styles and a table, as mail
// clients render no stylesheet and no custom property.
import { BETA_PROPERTY, type Mail } from "./resend.ts";

// the tokens' light values (src/styles/tokens.css), typed here because a mail cannot read them
const PAPER = "#f0ece1";
const RAISED = "#f8f6ef";
const INK = "#2f2e2b";
const MUTED = "#66625b";
const LINE = "#d5cebf";
const SAGE = "#5a7560";
const SANS = "'DM Sans', Helvetica, Arial, sans-serif";
const SERIF = "Fraunces, Georgia, 'Times New Roman', serif";

const escape = (text: string) =>
  text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

interface Look {
  heading: string;
  /** Paragraphs of HTML, each escaped by the caller. */
  body: string[];
  button?: { label: string; href: string };
  /** Small muted lines under the button, HTML. */
  note: string[];
}

/** One mail in the site's look: a paper card with a serif heading, ink text, a sage button and muted notes. */
function page({ heading, body, button, note }: Look): string {
  const paragraph = (html: string, color = INK, size = 15) =>
    `<p style="margin:0 0 12px;color:${color};font:${String(size)}px/1.5 ${SANS}">${html}</p>`;
  const action = button
    ? `<table role="presentation" cellpadding="0" cellspacing="0" style="margin:4px 0 16px"><tr><td style="background:${SAGE};border-radius:6px"><a href="${escape(button.href)}" style="display:inline-block;padding:9px 16px;color:${RAISED};font:500 15px/1.2 ${SANS};text-decoration:none">${escape(button.label)}</a></td></tr></table>`
    : "";
  return [
    `<!doctype html><html><body style="margin:0;padding:0;background:${PAPER}">`,
    `<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:${PAPER}"><tr><td align="center" style="padding:24px 12px">`,
    `<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:${PAPER};border:1px solid ${LINE};border-radius:10px"><tr><td style="padding:24px">`,
    `<h1 style="margin:0 0 12px;color:${INK};font:600 22px/1.25 ${SERIF}">${escape(heading)}</h1>`,
    ...body.map((html) => paragraph(html)),
    action,
    ...note.map((html) => paragraph(html, MUTED, 13)),
    "</td></tr></table>",
    "</td></tr></table>",
    "</body></html>",
  ].join("\n");
}

/** The confirmation of a signup, which also asks to join the beta when `beta`. */
export function confirmationMail(to: string, link: string, beta: boolean): Mail {
  const asked = beta
    ? "Someone, hopefully you, asked to get news of fact at this address, and to join its private beta."
    : "Someone, hopefully you, asked to get news of fact at this address.";
  const ignore =
    "If it wasn't you, ignore this mail: this address is not added to the list unless you confirm.";
  const leave = "Every mail from the list has a link to leave it.";
  const text = [
    asked,
    "",
    `Confirm here (the link works for 48 hours): ${link}`,
    "",
    ignore,
    leave,
  ].join("\n");
  const html = page({
    heading: beta ? "Confirm: keep me posted, and the beta" : "Confirm: keep me posted",
    body: [escape(asked)],
    button: { label: "Confirm", href: link },
    note: ["The link works for 48 hours.", `${escape(ignore)} ${escape(leave)}`],
  });
  return { to, subject: "Confirm: keep me posted on fact", text, html };
}

/** The owner's note that `email` confirmed a request to join the beta. */
export function betaRequestMail(owner: string, email: string): Mail {
  const asked = `${email} confirmed their address and asked to join the private beta.`;
  const next = "To let them in, invite them from fact: your avatar's menu, Invite someone.";
  const marked = `Their contact in Resend is marked: ${BETA_PROPERTY} is yes.`;
  const text = [asked, "", next, marked].join("\n");
  const html = page({
    heading: "Someone asked to join the beta",
    body: [escape(asked), escape(next)],
    note: [escape(marked)],
  });
  return { to: owner, subject: "fact: a request to join the beta", text, html };
}
