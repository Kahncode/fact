"""
Whether a GitHub comment or issue was written by fact's own bot, the only place fact's hidden markers count.

fact marks what it posts with an invisible HTML comment (`<!-- fact:... -->`) so a retried post does not post twice.
Anyone can type such a comment, so a marker counts only in an item whose author is the App's bot user, `<slug>[bot]`
of type `Bot` (a login no person can register). `performed_via_github_app` is not enough: GitHub sets it on what a
person writes through the App with a user token too.
"""

from collections.abc import Iterable, Mapping
from typing import Any

BOT_TYPE = "Bot"


def bot_login(slug: str) -> str:
    """Return the App's bot user, `<slug>[bot]`."""
    return f"{slug}[bot]"


def by_app(item: Mapping[str, Any], slug: str) -> bool:
    """Whether the comment, review or issue `item` (as the REST API returns it) was written by the App's bot user."""
    user = item.get("user") or {}
    login = str(user.get("login") or "")
    return user.get("type") == BOT_TYPE and login.lower() == bot_login(slug).lower()


def app_bodies(items: Iterable[Mapping[str, Any]], slug: str) -> str:
    """Return the bodies of the items the App's bot user wrote, joined, to look for fact's markers in."""
    return "\n".join(str(item.get("body") or "") for item in items if by_app(item, slug))
