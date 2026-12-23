# The SDK reference

Every public name of `fact.sdk` at fact $version: the only names a workflow, a hook or a scorer may import from fact
(`from fact.sdk import Agent, Workflow, workflow`). A signature is the one fact's SDK snapshot records; a class lists
its public members. The schemas of the config files are in [The config](config.md).

$names

## The step protocol of `Script` steps

What a `Script` step's command is given and may return: its input file and result file, by environment.

$step_protocol
