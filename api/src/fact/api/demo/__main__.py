"""
`python -m fact.api.demo --bundle <path>`: serve a demo bundle as `demo.sofact.dev` does.

The `demo` image runs it on its volume's bundle (`docker/demo.Dockerfile`), and a person previews a bundle with the same
command before uploading it (`docs/guides/deploy-demo.md`, Deploy the demo): the same server, the same copy, the same
refusals. It needs the UI built into `web/dist` (`pnpm build` in `web/`), which the image has.
"""

import argparse
from pathlib import Path

import uvicorn
from fact.api.__main__ import listen_sockets
from fact.api.demo.server import DemoServer
from fact.core.logging import configure_logging, get_logger
from fact.core.settings import AppEnv

DEFAULT_PORT = 8000
log = get_logger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--bundle", type=Path, required=True, help="the bundle `scripts/demo_snapshot.py` wrote")
    parser.add_argument("--host", default="127.0.0.1", help="`::` in the image (IPv4 and IPv6)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    configure_logging(AppEnv.PRODUCTION, "INFO")
    server = DemoServer(args.bundle.resolve())
    log.info("demo_serving", project=server.manifest.project, at=server.manifest.at.isoformat(), port=args.port)
    config = uvicorn.Config(server, host=args.host, port=args.port, lifespan="on", log_config=None, access_log=False)
    uvicorn.Server(config).run(sockets=listen_sockets(args.host, args.port))


if __name__ == "__main__":
    main()
