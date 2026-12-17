"""
Write Supabase's *Invite user* and *Magic link* templates to `deploy/supabase/emails/`, in the layout of fact's emails.

They come from `fact.api.invitations.emails.supabase_templates`; paste each into the Supabase dashboard
(`docs/guides/deploy-accounts.md`). Run after changing the layout: `uv run python scripts/supabase_emails.py`.
"""

from pathlib import Path

from fact.api.invitations.emails import supabase_templates

FOLDER = Path(__file__).resolve().parents[1] / "deploy" / "supabase" / "emails"


def main() -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    for name, html in supabase_templates().items():
        (FOLDER / name).write_text(html, encoding="utf-8", newline="\n")
        print(f"Wrote {FOLDER / name}")


if __name__ == "__main__":
    main()
