# Rules every session must follow are injected into its prompt

**What:** A prompt places `.fact/prompts/shared/<name>.md` with `$shared_<name>`, and fact puts the whole text there (`fact.core.shared_prompts`, `fact.worker.activities.agent_prompt`). It is read where the prompt is, the home's else its base's; a missing one fails the step and is refused by `fact.sdk.check`. `testing.md` goes into `implement`, `fix_checks`, `fix_ci`, `review` and `address_review`; `docs.md` into `learn` and `plan`. `.fact/project.yaml` asks for `~0.24.3`, so an older worker refuses these prompts and keeps the previous version instead of failing every step on an unknown placeholder.

**Why:** The prompts named a `testing` skill, or `.agents/skills/testing/SKILL.md` without it. Both were left to the agent to open, and a project extending fact's `.fact/` had neither, so its review judged tests by rules it could not see. A fixed placeholder per rule, as `$sdk_api` is, would need a fact change for each new text; rules copied into each prompt would drift. The text costs about 1,500 tokens a session.

**Choices:** The shared texts copy the `kahnclaude` plugin's rules, so runs and people's own sessions follow the same ones, rather than installing the plugin in the sandbox: that would tie every project's runs to Claude Code and to a repository outside the pinned factory version.
