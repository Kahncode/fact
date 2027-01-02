"""An `Interactive` step's call needs the commit that writes what its session proposes."""

from types import SimpleNamespace

import pytest
from fact.sdk import Interactive


class _Talk:
    """What a step reads of its workflow: the run its call is bound to, which a refused call never touches."""

    fact_run = SimpleNamespace()
    talk = Interactive("Talk")


async def test_a_call_without_a_commit_is_refused_naming_what_to_pass() -> None:
    call = _Talk().talk  # untyped, as a project that runs no type checker calls it

    with pytest.raises(TypeError, match=r"Interactive 'Talk'.*commit=self\.commit_plan"):
        await call("an idea")
