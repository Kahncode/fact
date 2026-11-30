import socket

import pytest
from fact.api.__main__ import listen_sockets


@pytest.mark.skipif(not socket.has_dualstack_ipv6(), reason="no dual-stack IPv6 on this machine")
def test_listen_sockets_on_ipv6_any_accept_ipv4() -> None:
    # Regression: uvicorn on "::" listened on IPv6 only, so the api image refused Docker's IPv4 port forward
    sockets = listen_sockets("::", 0)
    assert sockets is not None
    [server] = sockets
    with server:
        port = server.getsockname()[1]
        with socket.create_connection(("127.0.0.1", port), timeout=5):
            pass
