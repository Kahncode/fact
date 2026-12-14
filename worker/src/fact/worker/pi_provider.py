"""Configure Pi presets in a private harness folder, outside the project clone."""

import json

from fact.core.harness_protocol import HarnessRequest
from fact.core.types import WorkspaceHandle
from fact.worker import harness_files
from fact.worker.runners.base import ExecExit, Runner, RunnerError
from fact.worker.step_protocol import root_path

PI_PACKAGE = "@earendil-works/pi-coding-agent@1.10.0"
_INSTALL = """
if ! command -v pi >/dev/null && ! test -x "$1/node_modules/.bin/pi"; then
    npm install --prefix "$1" --ignore-scripts --no-audit --no-fund "$2"
fi
"""


async def prepare_pi(
    runner: Runner, handle: WorkspaceHandle, folder: str, request: HarnessRequest, provider: str
) -> dict[str, str]:
    env = {"PI_CODING_AGENT_DIR": folder}
    if request.isolation == "container":
        tools = root_path(runner, handle, ".fact-harness", "pi-cli")
        argv = [runner.fact_sh, "-c", _INSTALL, "fact-pi-install", tools, PI_PACKAGE]
        code = -1
        async for item in runner.exec(handle, argv, timeout=180):
            if isinstance(item, ExecExit):
                code = item.exit_code
        if code != 0:
            msg = f"Pi could not be installed in the runner sandbox (exit code {code})"
            raise RunnerError(msg)
        env["PATH"] = f"{tools}/node_modules/.bin:/home/fact/.local/bin:/usr/local/bin:/usr/bin:/bin"
    if provider == "ollama":
        host = "host.docker.internal" if request.isolation == "container" else "127.0.0.1"
        config = {
            "providers": {
                "ollama": {
                    "baseUrl": f"http://{host}:11434/v1",
                    "api": "openai-completions",
                    "apiKey": "ollama",
                    "models": [{"id": request.model, "contextWindow": 32768, "maxTokens": 4096}],
                },
            },
        }
        # Each attempt has its own Pi settings. Use the runner's paths for either Windows or a container.
        path = harness_files.model_settings_path(runner, folder)
        await harness_files.write_bytes(runner, handle, path, json.dumps(config).encode())
    return env
