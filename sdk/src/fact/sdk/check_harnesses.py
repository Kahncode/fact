"""
The harnesses a workflow's agent sessions run on, read from its declarations: what `fact.sdk.check` checks of them.

Each must be a `Harness` or a chooser of one, and a step that resumes its session needs one that can. The worker reads
them too: which CLIs a sandbox's image needs, and which harnesses a run needs of a runner pool.
"""

from typing import Any

from fact.core.enums import StepExecutor
from fact.core.harness_spec import RESUME, Harness
from fact.sdk.base import FactWorkflow
from fact.sdk.change_set_step import ChangeSet
from fact.sdk.checks import Checks
from fact.sdk.interactive import Interactive
from fact.sdk.run_machine import FirstUsable, HarnessChooser, is_chooser
from fact.sdk.stages import declarations
from fact.sdk.step_defaults import HARNESS
from fact.sdk.steps import Agent


def session_steps(cls: type[FactWorkflow]) -> list[Agent[Any] | Interactive[Any]]:
    """Return every step the workflow runs agent sessions with: an `Agent` or `Interactive` declared, a `ChangeSet`'s, a `Checks` fix."""
    agents: list[Agent[Any] | Interactive[Any]] = []
    for declaration in declarations(cls):
        if isinstance(declaration, (Agent, Interactive)):
            agents.append(declaration)
        elif isinstance(declaration, ChangeSet):
            agents += [a for a in (declaration.ci_fix, declaration.redescribe) if isinstance(a, Agent)]
        elif isinstance(declaration, Checks) and isinstance(declaration.fix, Agent):
            agents.append(declaration.fix)
    return agents


def session_harnesses(cls: type[FactWorkflow]) -> list[Harness | HarnessChooser]:
    """
    Return the harness, or its chooser, of each of the workflow's agent stages: a step's own, else the workflow's.

    Not of a step offering `choices`, whose person picks. A step's call may still name another (`harness=`).
    """
    steps = {a.id: a for a in session_steps(cls)}
    default = cls.harness or HARNESS
    stages = [steps.get(s.id) for s in cls.stage_manifest if s.executor == StepExecutor.AGENT]
    picked = [step for step in stages if not (isinstance(step, Interactive) and step.choices)]
    return [(step.harness if step is not None else None) or default for step in picked]


def workflow_harnesses(cls: type[FactWorkflow]) -> list[Harness]:
    """
    Return every harness the workflow's agent stages declare: a step's own, else the workflow's (or the SDK's).

    A stage whose harness a chooser picks (`fact.sdk.run_machine`) has none: only the machine it runs on says which. A
    step offering `choices` has the first.
    """
    first = [next(iter(a.choices.values())) for a in session_steps(cls) if isinstance(a, Interactive) and a.choices]
    unique: list[Harness] = []
    for harness in [*session_harnesses(cls), *first]:
        if isinstance(harness, Harness) and harness not in unique:  # equal values once
            unique.append(harness)
    return unique


def _listed_problems(step: Interactive[Any], chooser: HarnessChooser) -> list[str]:
    """Return what is wrong with an `Interactive` step's chooser."""
    if not isinstance(chooser, FirstUsable):
        return [f"{step.id}: `harness` must be a harness value or `first_usable([...])`: the turns resume a session"]
    return [
        f"{step.id}: harness {each.name!r} cannot resume a session (the turns resume it): declare {RESUME!r}"
        for each in chooser.harnesses
        if not each.can(RESUME)
    ]


def harness_problems(cls: type[FactWorkflow]) -> list[str]:
    """
    Each harness must be a `Harness`, and a step that resumes its session must run on one declaring `resume`.

    An `Interactive` step resumes every turn, and an `Agent` that asks a person (`ask`) resumes with the answer.
    A chooser is as good, what it returns known only when it runs; an `Interactive` takes `first_usable`'s alone, each of
    which must resume.
    """
    if cls.harness is not None and not isinstance(cls.harness, Harness) and not is_chooser(cls.harness):
        return ["`harness` must be a harness value, such as `claude_code()` or `harness(command=[...])`"]
    found: list[str] = []
    for agent in {id(a): a for a in session_steps(cls)}.values():  # a `Checks` fix may be a declared step too
        harness = agent.harness or cls.harness or HARNESS
        if is_chooser(harness):
            if isinstance(agent, Interactive):
                found += _listed_problems(agent, harness)
            continue
        if not isinstance(harness, Harness):  # the step's own: the workflow's is checked above
            found.append(f"{agent.id}: `harness` must be a harness value, such as `claude_code()`")
            continue
        if agent.needs_resume and not harness.can(RESUME):
            why = "the turns resume the session" if isinstance(agent, Interactive) else "a question's answer resumes it"
            found.append(
                f"{agent.id}: harness {harness.name!r} cannot resume a session ({why}): declare {RESUME!r} in the harness's "
                f"`capabilities`, or give the step a harness that can (`ask=False` for an `Agent` that never asks)"
            )
        if isinstance(agent, Interactive):  # the default is its `harness`, checked above
            found += [
                f"{agent.id}: choice {name!r} cannot resume a session (the turns resume it): declare {RESUME!r}"
                for name, choice in list(agent.choices.items())[1:]
                if not choice.can(RESUME)
            ]
    return found
