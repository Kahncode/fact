# The config

A project's `.fact/project.yaml` says what the project is and how its tasks run. This page has the rules for it, for
scheduled tasks, experiments and prompts, then the schemas. Where a rule names `project_yaml` or `schedule_yaml` in the
SDK snapshot, that is the schema below.

## What `project.yaml` sets

| Key | Sets |
| --- | --- |
| `name`, `fact` | The project's name, and the range of fact versions its config works with, such as `>=0.33` |
| `extends` | The base its `.fact/` is laid over: `stock` for fact's own workflows |
| `repositories` | Every repository of the project, with its role and default branch |
| `task_source` | The tracker its tasks come from; without one it has only fact's internal tasks |
| `workflows` | `plan`: the workflow that runs planning sessions. A task's own is picked by the `route` hook ([Workflows](workflows.md)) |
| `pools` | Its runner pools, each with a name, a `priority` (0 by default: a run goes to the highest that can take it) and, if it needs one, a cap, `max_concurrent_runs` (none: its runners' free slots alone limit it; a `github` pool must state it) |
| `default_sandbox` | The sandbox of a workflow that names none ([Sandboxes](sandboxes.md)) |
| `step_defaults`, `budget_usd_per_day` | Limits on a step, and on a day's cost |
| `planning` | The paths a planning session may change ([Specs and tasks](planning.md)) |
| `classify` | The paths whose changes a person always reviews |
| `experiments`, `benchmarks` | What the project measures and compares |

A project being set up gets a starter `project.yaml` in its prompt. Keep the values that prompt gives.

## The rules

- **A project extending a base** (`extends` in `.fact/project.yaml`: `extends: stock` is fact's own workflows) holds only its own files. The base gives its `workflows/`, `hooks/`, `prompts/` and `templates/`, which are not in this repository; fact and its check lay the project's `.fact/` over them. A file of the project's at a base file's path (such as `.fact/prompts/implement.md`) replaces the base's file whole: nothing is merged or appended, and the copy no longer follows the base's updates, so never copy a base file into the project unless the project needs it to differ. `project.yaml`, `repo.yaml`, `schedules/` and `sandboxes/` are always the project's own.
- `.fact/project.yaml` names the project, its `fact` range, its repositories (at least one) and, when it plans in fact, its planning workflow (`workflows.plan`); its schema is `project_yaml` in the SDK snapshot.
- A scheduled task, `.fact/schedules/<name>.yaml`, has a 5-field cron, exactly one of `prompt` and `body`, and names a workflow that exists, with `prompt` an existing prompt; its schema is `schedule_yaml` in the SDK snapshot.
- **Experiments** are the project's own: declared under `experiments` in its `.fact/project.yaml` (variants with probabilities, a prose `description`, the `scorers` of its exposed runs, an optional `analyze` cron) and branched on in its own files with `await self.experiment("<name>")`, which returns the variant or None for the default. A base's files may call it too: in a project that does not declare that experiment it returns None and records nothing, and one that declares it (with its own probabilities) takes part without copying the file. To experiment on a base's workflow in a way the base does not offer, override that file in the project's `.fact/`. A variant's probability may be 0: no run is assigned it, and a person can still force it. Shipping an experiment keeps the variant's branch as the only path and removes the declaration; stopping it removes the branch and the declaration, and an override that no longer differs from the base's file.
- Every prompt a workflow names exists as `.fact/prompts/<name>.md` (in the project or its base): an `Agent`'s `prompt` (else its stage id), a `Checks` fix prompt when its fix is an agent, a stage's `prompt` in the settings file, and the framework's agent stages the workflow has (`classify`, `resolve_conflicts`, `review_reply`, `answer`). A prompt's answer may add fields in `.fact/prompts/<name>.schema.json` (`{"properties": {...}, "required": [...]}`).

## The schema of `.fact/project.yaml`

`project.yaml` is read against this JSON schema. A key it does not name is refused.

```json
{
  "$defs": {
    "AgentStepDefaults": {
      "additionalProperties": false,
      "properties": {
        "max_continuations": {
          "anyOf": [
            {
              "minimum": 0,
              "type": "integer"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Max Continuations"
        },
        "max_turns": {
          "anyOf": [
            {
              "minimum": 1,
              "type": "integer"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Max Turns"
        },
        "permission_mode": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Permission Mode"
        },
        "timeout_minutes": {
          "anyOf": [
            {
              "exclusiveMinimum": 0,
              "type": "number"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Timeout Minutes"
        }
      },
      "title": "AgentStepDefaults",
      "type": "object"
    },
    "BenchmarksConfig": {
      "additionalProperties": false,
      "description": "`benchmarks:` in `.fact/project.yaml`: how its benchmark tasks are replayed.",
      "properties": {
        "drift": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Drift"
        },
        "on_change": {
          "default": true,
          "title": "On Change",
          "type": "boolean"
        },
        "repetitions": {
          "default": 3,
          "maximum": 20,
          "minimum": 1,
          "title": "Repetitions",
          "type": "integer"
        },
        "scorers": {
          "default": [],
          "items": {
            "type": "string"
          },
          "title": "Scorers",
          "type": "array"
        }
      },
      "title": "BenchmarksConfig",
      "type": "object"
    },
    "ClassifyPaths": {
      "additionalProperties": false,
      "description": "A project's own classify paths, `classify:` in its `.fact/project.yaml`.\n\n`ChangeSet` adds them to its step's `ClassifyRules` (both apply), so a workflow shared by several projects names\nno path of its own. The run carries them (`RunInput.classify`); workflow code never reads the file.",
      "properties": {
        "always_review_paths": {
          "items": {
            "type": "string"
          },
          "title": "Always Review Paths",
          "type": "array"
        },
        "review_before_merge_paths": {
          "items": {
            "type": "string"
          },
          "title": "Review Before Merge Paths",
          "type": "array"
        }
      },
      "title": "ClassifyPaths",
      "type": "object"
    },
    "ExperimentConfig": {
      "additionalProperties": false,
      "description": "One experiment's variants, in config order (the runs none of them takes get the default), and its analysis.",
      "properties": {
        "analyze": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Analyze"
        },
        "description": {
          "default": "",
          "title": "Description",
          "type": "string"
        },
        "scorers": {
          "default": [],
          "items": {
            "type": "string"
          },
          "title": "Scorers",
          "type": "array"
        },
        "variants": {
          "additionalProperties": {
            "$ref": "#/$defs/VariantConfig"
          },
          "minProperties": 1,
          "title": "Variants",
          "type": "object"
        }
      },
      "required": [
        "variants"
      ],
      "title": "ExperimentConfig",
      "type": "object"
    },
    "Extends": {
      "anyOf": [
        {
          "const": "stock",
          "type": "string"
        },
        {
          "$ref": "#/$defs/ExtendsConfig"
        }
      ]
    },
    "ExtendsConfig": {
      "additionalProperties": false,
      "description": "A base in any repository at any ref (`extends: {repo, ref, path}`): its `.fact/` the project's is laid over.\n\n`ref` is a branch, a tag or a SHA, never interpreted: the worker resolves it with `git ls-remote` in its config\nround. `path` is the base's folder in that repository, `.fact` by default.",
      "properties": {
        "path": {
          "default": ".fact",
          "title": "Path",
          "type": "string"
        },
        "ref": {
          "maxLength": 255,
          "minLength": 1,
          "pattern": "^[^\\s~^:?*\\[\\\\-][^\\s~^:?*\\[\\\\]*$",
          "title": "Ref",
          "type": "string"
        },
        "repo": {
          "pattern": "^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$",
          "title": "Repo",
          "type": "string"
        }
      },
      "required": [
        "repo",
        "ref"
      ],
      "title": "ExtendsConfig",
      "type": "object"
    },
    "PlanningConfig": {
      "additionalProperties": false,
      "description": "What a planning run's commit may merge through its own PR (`docs/spec/planning-sessions.md`, The planner).\n\n`direct_paths` are globs over repository paths, matched whole (`PurePosixPath.full_match`): `*` stays within one\nfolder, `**` spans any number, so `*.md` is a top-level file and `docs/**` everything under `docs/`.",
      "properties": {
        "direct_paths": {
          "default": [],
          "items": {
            "type": "string"
          },
          "title": "Direct Paths",
          "type": "array"
        }
      },
      "title": "PlanningConfig",
      "type": "object"
    },
    "RepositoryConfig": {
      "additionalProperties": false,
      "properties": {
        "default_branch": {
          "default": "main",
          "title": "Default Branch",
          "type": "string"
        },
        "full_name": {
          "title": "Full Name",
          "type": "string"
        },
        "merge_order": {
          "default": 0,
          "title": "Merge Order",
          "type": "integer"
        },
        "role": {
          "title": "Role",
          "type": "string"
        }
      },
      "required": [
        "full_name",
        "role"
      ],
      "title": "RepositoryConfig",
      "type": "object"
    },
    "RunnerPoolSettings": {
      "additionalProperties": false,
      "description": "A runner pool as its project declares it: its name, its priority among the project's pools and its cap.\n\n`max_concurrent_runs` is how many of its runs go at once, the only concurrency cap. Left out, the pool has none and\nits runners' free slots alone limit it; a `github` pool, whose runners advertise no slots, must state it.\n\nHow a machine runs the pool (`docker` or `local`), its slots and the sandbox limits are each runner's own\n(`fact.core.runner_settings.RunnerPool`; `docs/spec/runner-pools.md`, A runner decides how it runs a pool), so a\nproject's config never reaches another person's machine. A pool without `type` is served by the runners enrolled\nwith its tokens. `github` dispatches its project's runner workflow `workflow` per run, whose job runs the run's\ncontainer with fact's default limits; `workflow` and `job_deadline_margin` mean something only there.",
      "properties": {
        "job_deadline_margin": {
          "default": "PT30M",
          "format": "duration",
          "title": "Job Deadline Margin",
          "type": "string"
        },
        "max_concurrent_runs": {
          "anyOf": [
            {
              "minimum": 1,
              "type": "integer"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Max Concurrent Runs"
        },
        "name": {
          "pattern": "^[a-z0-9]+(?:-[a-z0-9]+)*$",
          "title": "Name",
          "type": "string"
        },
        "priority": {
          "default": 0,
          "title": "Priority",
          "type": "integer"
        },
        "type": {
          "anyOf": [
            {
              "const": "github",
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Type"
        },
        "workflow": {
          "default": "fact-runner.yaml",
          "pattern": "^[A-Za-z0-9_.-]+\\.ya?ml$",
          "title": "Workflow",
          "type": "string"
        }
      },
      "required": [
        "name"
      ],
      "title": "RunnerPoolSettings",
      "type": "object"
    },
    "ShellStepDefaults": {
      "additionalProperties": false,
      "properties": {
        "timeout_minutes": {
          "anyOf": [
            {
              "exclusiveMinimum": 0,
              "type": "number"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Timeout Minutes"
        }
      },
      "title": "ShellStepDefaults",
      "type": "object"
    },
    "StepDefaultsConfig": {
      "additionalProperties": false,
      "description": "Limits per step executor. Typed fields, not a dict, so setting one value keeps the others' defaults.",
      "properties": {
        "agent": {
          "$ref": "#/$defs/AgentStepDefaults"
        },
        "shell": {
          "$ref": "#/$defs/ShellStepDefaults"
        }
      },
      "title": "StepDefaultsConfig",
      "type": "object"
    },
    "TaskSourceConfig": {
      "additionalProperties": false,
      "description": "Where the project's tracker tasks live: the issues of one GitHub repository.",
      "properties": {
        "repo": {
          "title": "Repo",
          "type": "string"
        },
        "type": {
          "const": "github",
          "title": "Type",
          "type": "string"
        }
      },
      "required": [
        "type",
        "repo"
      ],
      "title": "TaskSourceConfig",
      "type": "object"
    },
    "VariantConfig": {
      "additionalProperties": false,
      "properties": {
        "payload": {
          "additionalProperties": true,
          "default": {},
          "title": "Payload",
          "type": "object"
        },
        "probability": {
          "maximum": 1,
          "minimum": 0,
          "title": "Probability",
          "type": "number"
        }
      },
      "required": [
        "probability"
      ],
      "title": "VariantConfig",
      "type": "object"
    },
    "WorkflowsConfig": {
      "additionalProperties": false,
      "description": "The project's named workflows: its planning workflow.\n\nWhich workflow a task's run takes is the project's `route` hook (`.fact/hooks/route.py`, `fact.core.hooks`).\n`plan` is the workflow Plan and New task start (`docs/spec/planning-sessions.md`, The planner), named explicitly as\na scheduled task names its own; None: the project has no planner.",
      "properties": {
        "plan": {
          "anyOf": [
            {
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Plan"
        }
      },
      "title": "WorkflowsConfig",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "benchmarks": {
      "$ref": "#/$defs/BenchmarksConfig",
      "default": {
        "drift": null,
        "on_change": true,
        "repetitions": 3,
        "scorers": []
      }
    },
    "budget_usd_per_day": {
      "anyOf": [
        {
          "minimum": 0,
          "type": "number"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Budget Usd Per Day"
    },
    "classify": {
      "$ref": "#/$defs/ClassifyPaths",
      "default": {
        "always_review_paths": [],
        "review_before_merge_paths": []
      }
    },
    "default_sandbox": {
      "anyOf": [
        {
          "pattern": "^[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*$",
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Default Sandbox"
    },
    "experiments": {
      "additionalProperties": {
        "$ref": "#/$defs/ExperimentConfig"
      },
      "default": {},
      "title": "Experiments",
      "type": "object"
    },
    "extends": {
      "anyOf": [
        {
          "$ref": "#/$defs/Extends"
        },
        {
          "type": "null"
        }
      ],
      "default": null
    },
    "fact": {
      "title": "Fact",
      "type": "string"
    },
    "name": {
      "title": "Name",
      "type": "string"
    },
    "planning": {
      "$ref": "#/$defs/PlanningConfig",
      "default": {
        "direct_paths": []
      }
    },
    "pools": {
      "items": {
        "$ref": "#/$defs/RunnerPoolSettings"
      },
      "title": "Pools",
      "type": "array"
    },
    "repositories": {
      "items": {
        "$ref": "#/$defs/RepositoryConfig"
      },
      "minItems": 1,
      "title": "Repositories",
      "type": "array"
    },
    "reviewers": {
      "default": [],
      "items": {
        "type": "string"
      },
      "title": "Reviewers",
      "type": "array"
    },
    "step_defaults": {
      "$ref": "#/$defs/StepDefaultsConfig",
      "default": {
        "agent": {
          "max_continuations": null,
          "max_turns": null,
          "permission_mode": null,
          "timeout_minutes": null
        },
        "shell": {
          "timeout_minutes": null
        }
      }
    },
    "task_source": {
      "anyOf": [
        {
          "$ref": "#/$defs/TaskSourceConfig"
        },
        {
          "type": "null"
        }
      ],
      "default": null
    },
    "workflows": {
      "$ref": "#/$defs/WorkflowsConfig",
      "default": {
        "plan": null
      }
    }
  },
  "required": [
    "name",
    "fact",
    "repositories"
  ],
  "title": "ProjectConfig",
  "type": "object"
}
```

## The schema of `.fact/schedules/<name>.yaml`

```json
{
  "additionalProperties": false,
  "description": "One scheduled task: when it fires (UTC), the workflow it runs, its body and the task fields of its runs.",
  "properties": {
    "body": {
      "anyOf": [
        {
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Body"
    },
    "complexity": {
      "default": "standard",
      "enum": [
        "trivial",
        "standard",
        "complex"
      ],
      "title": "Complexity",
      "type": "string"
    },
    "cron": {
      "title": "Cron",
      "type": "string"
    },
    "enabled": {
      "default": true,
      "title": "Enabled",
      "type": "boolean"
    },
    "priority": {
      "default": "high",
      "enum": [
        "urgent",
        "high",
        "medium",
        "low"
      ],
      "title": "Priority",
      "type": "string"
    },
    "prompt": {
      "anyOf": [
        {
          "pattern": "^[A-Za-z0-9][A-Za-z0-9_-]*$",
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Prompt"
    },
    "title": {
      "minLength": 1,
      "title": "Title",
      "type": "string"
    },
    "type": {
      "default": "chore",
      "enum": [
        "feature",
        "chore",
        "bug",
        "onboard"
      ],
      "title": "Type",
      "type": "string"
    },
    "workflow": {
      "minLength": 1,
      "title": "Workflow",
      "type": "string"
    }
  },
  "required": [
    "title",
    "cron",
    "workflow"
  ],
  "title": "ScheduleConfig",
  "type": "object"
}
```
