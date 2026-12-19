"""
Write Supabase Auth's six sign-in emails to `deploy/supabase/emails/`, in the layout of fact's emails.

They come from `fact.api.invitations.emails.supabase_templates`: one HTML file each, and `subjects.json`, which names
each email's subject and HTML file. Every deploy sets them on Supabase from the deployed commit
(`scripts/supabase_deploy.py`). Run after changing them: `uv run python scripts/supabase_emails.py`.
"""

import json
from pathlib import Path

from fact.api.invitations.emails import supabase_templates

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "deploy" / "supabase" / "emails"  # `supabase_deploy.EMAILS`
SUBJECTS = "subjects.json"  # `supabase_deploy.SUBJECTS`


def main() -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    subjects = {}
    for name, template in supabase_templates().items():
        file = f"{name.replace('_', '-')}.html"
        (FOLDER / file).write_text(template.html, encoding="utf-8", newline="\n")
        subjects[name] = {"subject": template.subject, "html": file}
        print(f"Wrote {FOLDER / file}")
    (FOLDER / SUBJECTS).write_text(json.dumps(subjects, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {FOLDER / SUBJECTS}")


if __name__ == "__main__":
    main()
