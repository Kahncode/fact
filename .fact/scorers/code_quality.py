"""
`code_quality`: an agent judges each scored run's change against a rubric, `.fact/prompts/code_quality.md`.

For each run, the workspace is put at its result (`checkout`) and a read-only judge session reads the diff of each
repository from its base and scores it from 0 to 1 against the whole task (title, body and acceptance criteria, given
as untrusted data), its reason the score's note. The judge is never told which model wrote the code or which experiment
the run was in, so it cannot favour one. A run that left no result in any repository is not judged and stays unscored;
so does one whose judge did not answer. Stock: every project extending `stock` gets it; `sample: 0`, so it scores only
what asks for it.
"""

from fact.sdk import Agent, Score, Scorer, Scores, claude_code, scorer, untrusted_block
from pydantic import BaseModel, Field


class Judgement(BaseModel):
    score: float = Field(ge=0.0, le=1.0)
    reason: str


@scorer("code_quality", sample=0.0, batch=10)
class CodeQuality(Scorer):
    harness = claude_code(model="opus")
    judge = Agent("Judge the code", prompt="code_quality", answer=Judgement, pr_text=False, ask=False, writes=False)

    async def steps(self) -> dict[str, Scores]:
        found: dict[str, Scores] = {}
        for target in self.targets:
            result = await self.checkout(target)
            changed = [(name, r) for name, r in result.repos.items() if r.head and r.base]
            if not changed:
                continue
            diffs = "\n".join(f"- `{name}` in `{r.path}`: `git diff {r.base} {r.head}`" for name, r in changed)
            criteria = "\n".join(f"- {c}" for c in target.acceptance_criteria) or "(none listed)"
            text = f"# {target.task_title}\n\n{target.task_body}\n\n## Acceptance criteria\n\n{criteria}"
            task = untrusted_block(f"task {target.task_key}", text)
            context = f"## The run to judge\n\nRun `{target.run_id}`. Its task:\n\n{task}\n\n"
            context += f"Its change, by repository:\n\n{diffs}\n"
            judged = await self.judge(context, required=False)
            if judged.passed and judged.answer is not None:
                found[target.run_id] = {"code_quality": Score(value=judged.answer.score, note=judged.answer.reason)}
        return found
