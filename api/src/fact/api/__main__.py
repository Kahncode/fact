"""`python -m fact.api`: run the API with uvicorn on the configured host and port, until its stop file appears."""

import socket

import uvicorn
from fact.api.app import create_app
from fact.core.settings import get_settings
from fact.core.stop_file import stop_file_path, watch_stop_file


def listen_sockets(host: str, port: int) -> list[socket.socket] | None:
    """
    Bind one dual-stack socket for "::"; for any other host return None, for uvicorn to bind itself.

    asyncio binds "::" IPv6-only (IPV6_V6ONLY), so IPv4 clients, such as Docker's published ports, would be refused.
    """
    if host != "::":
        return None
    return [socket.create_server(("::", port), family=socket.AF_INET6, dualstack_ipv6=True)]


def main() -> None:
    settings = get_settings()
    # log_config=None keeps uvicorn's loggers on the root structlog handler; the middleware logs requests itself.
    config = uvicorn.Config(
        create_app(settings), host=settings.api.host, port=settings.api.port, log_config=None, access_log=False
    )
    server = uvicorn.Server(config)
    if (path := stop_file_path()) is not None:  # started by `fact dev`: shut down as uvicorn does on Ctrl-C

        def stop() -> None:
            server.should_exit = True

        watch_stop_file(path, stop)
    server.run(sockets=listen_sockets(settings.api.host, settings.api.port))


if __name__ == "__main__":
    main()
