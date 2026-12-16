# Workflows call activities by name, through a contract in fact.core

Project workflows import `fact.sdk` and are loaded in Temporal's workflow sandbox. If the SDK imported the worker to call its activities, workflow code would pull in runners, harnesses and HTTP clients. So the queue names, activity names and input models live in `fact.core`, and workflows call activities by their string name.

## Consequences

A typed reference to the activity function is given up: the specs in `fact.core` carry the input and output types instead. Tests register fake activities under the real names.
