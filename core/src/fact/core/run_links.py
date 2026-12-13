"""
The run's link fact writes outside itself: its page in fact's UI (`docs/spec/12-integrations.md`, Run links go to fact's UI).

Never Temporal's Web UI, which only factory admins reach (the run page's Open in Temporal, `fact.api.run_detail`).
"""

from urllib.parse import quote

from fact.core.settings import Settings


def run_link(settings: Settings, project: str, run_id: str) -> str:
    """Return `<ui.url>/projects/<project>/runs/<run id>`, each segment quoted; "" without `ui.url`."""
    if not settings.ui.url:
        return ""
    return f"{settings.ui.url.rstrip('/')}/projects/{quote(project, safe='')}/runs/{quote(run_id, safe='')}"
