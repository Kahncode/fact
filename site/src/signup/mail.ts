// The confirmation mail's words (docs/brand/voice.md): what the link does, how long it holds, and that ignoring it
// leaves the address off the list.
import type { Mail } from "./resend.ts";

const escape = (text: string) =>
  text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

export function confirmationMail(to: string, link: string): Mail {
  const text = [
    "Someone, hopefully you, asked to get news of fact at this address.",
    "",
    `Confirm here (the link works for 48 hours): ${link}`,
    "",
    "If it wasn't you, ignore this mail: this address is not added to the list unless you confirm.",
    "Every mail from the list has a link to leave it.",
  ].join("\n");
  const html = [
    "<p>Someone, hopefully you, asked to get news of fact at this address.</p>",
    `<p><a href="${escape(link)}">Confirm: keep me posted</a> (the link works for 48 hours).</p>`,
    "<p>If it wasn't you, ignore this mail: this address is not added to the list unless you confirm. Every mail from the list has a link to leave it.</p>",
  ].join("\n");
  return { to, subject: "Confirm: keep me posted on fact", text, html };
}
