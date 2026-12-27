"""Where the factory's API is served: the one prefix the worker and the CLI put before every route they call."""

API_PREFIX = "/api/v1"


def api_path(api_url: str, path: str = "") -> str:
    """Return the URL of the API's `path` (which starts with `/`) on the factory at `api_url`."""
    return f"{api_url.rstrip('/')}{API_PREFIX}{path}"
