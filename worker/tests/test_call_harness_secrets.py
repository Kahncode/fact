"""Only declared harnesses are required to load: one a step's call names inside `steps()` never refuses a version."""

import pytest
from fact.core.settings import REPO_ROOT
from fact.sdk import Agent, Workflow, codex, workflow
from fact.sdk.check_workflows import import_workflow_modules, workflow_classes
from fact.worker.load_errors import WorkflowLoadError
from fact.worker.secrets import check_secrets

CLAUDE = {"CLAUDE_CODE_OAUTH_TOKEN": "a-token-value-for-the-test"}  # neither CODEX_API_KEY nor OPENROUTER_API_KEY


@workflow("test_called_on_codex")
class CalledOnCodex(Workflow):
    implement = Agent("Implement")

    async def steps(self) -> None:
        await self.implement(harness=codex())


@workflow("test_declared_on_codex")
class DeclaredOnCodex(Workflow):
    implement = Agent("Implement", harness=codex())

    async def steps(self) -> None:
        await self.implement()


def test_a_harness_named_only_in_steps_loads_without_its_secret_and_a_declared_one_is_refused() -> None:
    check_secrets("acme", [CalledOnCodex], CLAUDE)

    with pytest.raises(WorkflowLoadError, match="CODEX_API_KEY"):
        check_secrets("acme", [DeclaredOnCodex], CLAUDE)


def test_facts_own_fact_dir_loads_on_a_runner_without_the_coder_variants_keys() -> None:
    modules, failed = import_workflow_modules(REPO_ROOT / ".fact")
    workflows = [cls for module in modules.values() for cls in workflow_classes(module)]
    assert not failed
    assert any(cls.__name__ == "Standard" for cls in workflows)  # the one reading `coder`

    check_secrets("fact", workflows, CLAUDE)
