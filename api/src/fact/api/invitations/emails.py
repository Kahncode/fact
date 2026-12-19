"""
The emails fact sends, in one layout: HTML that mail clients render, with its plain-text version.

The HTML is tables and inline styles, so a client that drops `<style>` (Gmail's app, Outlook) still shows it, in
system fonts, so no web font is needed. The `<style>` block only adds the dark colours, for the clients that honour
`prefers-color-scheme`; the others render the light ones, or invert them, and both read. Colours are the design
tokens' brand colours (`web/design/tokens.json`), light and dark.

Supabase Auth's six sign-in emails are this layout too (`supabase_templates`), written to `deploy/supabase/emails/` by
`scripts/supabase_emails.py` and set on Supabase by every deploy (`scripts/supabase_deploy.py`). *Invite user* opens the
GitHub sign-in, as fact's invitation does; *Magic link* signs a factory admin in by email; the four others say that
nothing changed (`docs/spec/hosting.md`, Supabase's emails).
"""

from dataclasses import dataclass
from html import escape
from urllib.parse import urlsplit

SANS = "'DM Sans', -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
SERIF = "Fraunces, Georgia, 'Times New Roman', serif"
LIGHT = {"paper": "#f0ece1", "raised": "#f8f6ef", "sage": "#5a7560", "ink": "#2f2e2b", "muted": "#66625b"}
DARK = {"paper": "#1d1c19", "raised": "#272622", "sage": "#86a28b", "ink": "#ece7da", "muted": "#a49e91"}
LINE = {"light": "#d5cebf", "dark": "#3c3a34"}
LOGIN_PATH = "/login"


@dataclass(frozen=True)
class Content:
    """What one email says: its subject and heading, its paragraph, its one button and a note under it."""

    subject: str
    heading: str
    paragraph: str
    button: str
    url: str
    note: str


@dataclass(frozen=True)
class Email:
    subject: str
    html: str
    text: str


_DARK_STYLE = f"""
  :root {{ color-scheme: light dark; supported-color-schemes: light dark; }}
  @media (prefers-color-scheme: dark) {{
    .fact-page {{ background-color: {DARK["paper"]} !important; }}
    .fact-card {{ background-color: {DARK["raised"]} !important; border-color: {LINE["dark"]} !important; }}
    .fact-ink {{ color: {DARK["ink"]} !important; }}
    .fact-muted {{ color: {DARK["muted"]} !important; }}
    .fact-button {{ background-color: {DARK["sage"]} !important; }}
    .fact-button a {{ color: {DARK["paper"]} !important; }}
  }}"""


def _button(label: str, url: str) -> str:
    link = (
        f'<a href="{escape(url)}" style="display:inline-block;padding:10px 20px;font-family:{SANS};font-size:15px;'
        f'font-weight:600;line-height:20px;color:{LIGHT["raised"]};text-decoration:none;border-radius:6px;">'
        f"{escape(label)}</a>"
    )
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 0;"><tr>'
        f'<td class="fact-button" style="background-color:{LIGHT["sage"]};border-radius:6px;">{link}</td>'
        "</tr></table>"
    )


def _card(content: Content) -> str:
    text = f"font-family:{SANS};font-size:15px;line-height:24px;color:{LIGHT['ink']};margin:0 0 16px;"
    heading = (
        f'<h1 class="fact-ink" style="font-family:{SERIF};font-size:24px;line-height:30px;font-weight:600;'
        f'color:{LIGHT["ink"]};margin:0 0 14px;">{escape(content.heading)}</h1>'
    )
    note = (
        f'<p class="fact-muted" style="font-family:{SANS};font-size:13px;line-height:20px;color:{LIGHT["muted"]};'
        f'margin:16px 0 0;">{escape(content.note)}</p>'
    )
    return (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="fact-card" '
        f'style="max-width:520px;background-color:{LIGHT["raised"]};border:1px solid {LINE["light"]};'
        'border-radius:10px;"><tr><td style="padding:32px;">'
        f'{heading}<p class="fact-ink" style="{text}">{escape(content.paragraph)}</p>'
        f"{_button(content.button, content.url)}{note}"
        "</td></tr></table>"
    )


def html(content: Content) -> str:
    """Return the email's HTML: the page, the card, its heading, paragraph, button and note."""
    return (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="color-scheme" content="light dark">\n<meta name="supported-color-schemes" content="light dark">\n'
        f"<title>{escape(content.subject)}</title>\n<style>{_DARK_STYLE}\n</style>\n</head>\n"
        f'<body class="fact-page" style="margin:0;padding:0;background-color:{LIGHT["paper"]};">\n'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" class="fact-page" '
        f'style="background-color:{LIGHT["paper"]};"><tr><td align="center" style="padding:32px 16px;">\n'
        f"{_card(content)}\n</td></tr></table>\n</body>\n</html>\n"
    )


def text(content: Content) -> str:
    """Return the email's plain-text version: the same words, the button as its label and URL."""
    return f"{content.heading}\n\n{content.paragraph}\n\n{content.button}: {content.url}\n\n{content.note}\n"


def render(content: Content) -> Email:
    return Email(subject=content.subject, html=html(content), text=text(content))


def invitation(ui_url: str) -> Email:
    """Return fact's invitation: its button opens the login page of the UI at `ui_url`, and carries no token."""
    base = ui_url.rstrip("/")
    return render(
        Content(
            subject="You're invited to fact",
            heading="You're invited to fact",
            paragraph=(
                "fact turns your GitHub issues into reviewed pull requests. "
                "Sign in with the GitHub account that uses this email address."
            ),
            button="Sign in with GitHub",
            url=f"{base}{LOGIN_PATH}",
            note=f"Opens {urlsplit(base).netloc or base}. The link does not expire.",
        )
    )


@dataclass(frozen=True)
class Template:
    """One of Supabase's emails: its subject and its HTML, Go template syntax included (`{{ .SiteURL }}`)."""

    subject: str
    html: str


def _template(content: Content) -> Template:
    return Template(subject=content.subject, html=html(content))


def _nothing_changed(subject: str) -> Template:
    """Return an email fact never asks Supabase for: fact has no password, so nothing changed; a button to sign in."""
    return _template(
        Content(
            subject=subject,
            heading=subject,
            paragraph=(
                "fact signs you in with GitHub and keeps no password, so nothing about your account was changed. "
                "If you did not ask for this, ignore this email."
            ),
            button="Sign in with GitHub",
            url="{{ .SiteURL }}" + LOGIN_PATH,
            note="Opens fact's sign-in page.",
        )
    )


def supabase_templates() -> dict[str, Template]:
    """
    Return Supabase Auth's six sign-in emails, by Supabase's name for each (`mailer_subjects_<name>`).

    *Invite user* opens `{{ .SiteURL }}/login`, never Supabase's confirmation link, which would sign in without GitHub.
    *Magic link* is the email sign-in of factory admins: its button is that link. The four others are sent only when
    someone calls Supabase's public sign-in API: they carry no link or code of Supabase's.
    """
    invite = Content(
        subject="You're invited to fact",
        heading="You're invited to fact",
        paragraph=(
            "fact turns your GitHub issues into reviewed pull requests. "
            "Sign in with the GitHub account that uses this email address."
        ),
        button="Sign in with GitHub",
        url="{{ .SiteURL }}" + LOGIN_PATH,
        note="Opens fact's sign-in page. The link does not expire.",
    )
    magic_link = Content(
        subject="Sign in to fact",
        heading="Sign in to fact",
        paragraph="Open this link in the browser you asked for it from.",
        button="Sign in",
        url="{{ .ConfirmationURL }}",
        note="The link works once and expires soon. If you did not ask for it, ignore this email.",
    )
    return {
        "invite": _template(invite),
        "magic_link": _template(magic_link),
        "confirmation": _nothing_changed("There is nothing to confirm"),
        "recovery": _nothing_changed("fact has no password to reset"),
        "email_change": _nothing_changed("Your email address did not change"),
        "reauthentication": _nothing_changed("fact has no code to send"),
    }
