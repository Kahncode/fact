"""Workflows with project `Script` steps: alone, without a checkout, reading the run context, and as a check, and in `ChangeSet`'s `describe` slot."""

import json

from fact.core.enums import RunOutcome
from fact.core.types import RunResult
from fact.sdk import Agent, ChangeSet, ChangeSetFacts, Checks, PRDescription, Script, Workflow, secret, workflow
from pydantic import BaseModel

WHERE = 'import json, os; json.dump({"cwd": os.getcwd()}, open(os.environ["FACT_RESULT"], "w"))'


class Greeting(BaseModel):
    name: str


class Reply(BaseModel):
    text: str
    length: int


@workflow("scripted")
class Scripted(Workflow):
    greet = Script("Greet", run=["python", ".fact/steps/greet.py"], input=Greeting, output=Reply, max_duration="2m")

    async def steps(self) -> RunResult:
        reply = await self.greet(Greeting(name="widget"))
        return RunResult(outcome=RunOutcome.SUCCEEDED, summary=f"{reply.text} ({reply.length})")


@workflow("described_by_a_script")
class DescribedByAScript(Workflow):
    implement = Agent("Implement")
    ship = ChangeSet(
        describe=Script(
            "Describe", run=["python", ".fact/steps/describe.py"], input=ChangeSetFacts, output=PRDescription
        ),
        on_green="wait",
    )

    async def steps(self) -> None:
        await self.implement()
        await self.ship()


class Where(BaseModel):
    cwd: str


@workflow("scripted_without_a_checkout")
class ScriptedWithoutACheckout(Workflow):
    """A `workspace=False` script, then one in the clone: the workspace is prepared once, with the checkout."""

    where = Script("Where", run=["python", "-c", WHERE], output=Where, workspace=False)
    greet = Script("Greet", run=["python", ".fact/steps/greet.py"], input=Greeting, output=Reply)

    async def steps(self) -> RunResult:
        where = await self.where()
        reply = await self.greet(Greeting(name="widget"))
        return RunResult(outcome=RunOutcome.SUCCEEDED, summary=f"{where.cwd}|{reply.text}")


@workflow("runner_only")
class RunnerOnly(Workflow):
    """Only a `workspace=False` script: the workspace is prepared without repositories, and never set up."""

    where = Script("Where", run=["python", "-c", WHERE], output=Where, workspace=False, max_duration="90s")

    async def steps(self) -> RunResult:
        where = await self.where()
        return RunResult(outcome=RunOutcome.SUCCEEDED, summary=where.cwd)


# the run context, as the script read it from `FACT_CONTEXT`
CONTEXT = (
    'import json, os; context = json.load(open(os.environ["FACT_CONTEXT"]));'
    ' json.dump({"context": context}, open(os.environ["FACT_RESULT"], "w"))'
)


class Context(BaseModel):
    context: dict


@workflow("script_context")
class ScriptContext(Workflow):
    """A `Script` with no input: the run context still reaches it, from the framework."""

    context = Script("Context", run=["python", "-c", CONTEXT], output=Context, workspace=False)

    async def steps(self) -> RunResult:
        result = await self.context()
        return RunResult(outcome=RunOutcome.SUCCEEDED, summary=json.dumps(result.context))


SCRIPT_SECRET = "USAGE_TOKEN_FOR_THIS_TEST"  # noqa: S105 - the secret's name
# says it got the secret by its length, and leaks it in its log, its result and an event
LEAK = (
    "import json, os; token = os.environ['TOKEN']; print('token', token);"
    ' open(os.environ["FACT_EVENTS"], "a").write(json.dumps({"progress": "read " + token}));'
    ' json.dump({"text": token, "length": len(token)}, open(os.environ["FACT_RESULT"], "w"))'
)


@workflow("reads_with_a_secret")
class ReadsWithASecret(Workflow):
    """A `Script` whose command gets a secret of the runner under a name of its own, and a plain variable."""

    usage = Script(
        "Read usage",
        run=["python", "-c", LEAK],
        output=Reply,
        workspace=False,
        env={"TOKEN": secret(SCRIPT_SECRET), "REGION": "eu"},
    )

    async def steps(self) -> RunResult:
        read = await self.usage()
        return RunResult(outcome=RunOutcome.SUCCEEDED, summary=f"{read.text} ({read.length})")


# fails the first time, its error above more output than a step's outputs keep of it
FAILS_ONCE = (
    "import pathlib; ran = pathlib.Path('ran'); again = ran.exists(); ran.touch();"
    " print('E the first line'); print('teardown\\n' * 2000); raise SystemExit(0 if again else 1)"
)


@workflow("checked_by_a_script")
class CheckedByAScript(Workflow):
    implement = Agent("Implement")
    smoke = Checks(fix=implement, script=Script("Smoke", run=["python", "-c", FAILS_ONCE], writes=False))

    async def steps(self) -> None:
        await self.implement()
        await self.smoke()
