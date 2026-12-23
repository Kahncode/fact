"""A fake GitHub that also serves the home's `.fact/project.yaml`: for a project registered without a checkout."""

import httpx
from issues_env import PROJECT_YAML
from mirror_github import MirrorGitHub


class HomeGitHub(MirrorGitHub):
    """Also serves the home's `.fact/project.yaml`, as GitHub does for a project registered without a checkout."""

    config_status = 200  # another status fails the read of that file, as a GitHub outage would

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/acme/app/contents/.fact/project.yaml":
            if self.config_status != 200:  # noqa: PLR2004 - HTTP OK
                return httpx.Response(self.config_status, json={"message": "unavailable"})
            return httpx.Response(200, text=PROJECT_YAML)
        if "/contents/" in request.url.path:  # no workflow files
            return httpx.Response(404, json={"message": "Not Found"})
        return super().handle(request)
