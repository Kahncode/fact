import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { repositoryConfigQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { RepositoryPicker } from "@/components/projects/repository-picker";
import { Section } from "@/components/settings/fields";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Input } from "@/components/ui/input";
import { type RadioCardOption, RadioCards } from "@/components/ui/radio-cards";
import { detailOf } from "@/lib/api-errors";
import { suggestedName } from "@/lib/factory";
import { overLimit } from "@/lib/limits";

// New project (docs/spec/11-ui-and-notifications.md, Projects and New project): pick a repository the GitHub App
// reaches, name the project and, for a home without `.fact/project.yaml`, choose the template's options; Where its
// tasks run is always asked. Creating it starts its onboarding run with those choices
// (docs/spec/12-integrations.md, Onboarding a project, Start).

type Choices = Schemas["OnboardingChoices"];

const DEFAULT_CHOICES: Choices = {
  task_source: "github",
  merging: "wait",
  harness: "claude_code",
  runner_pool: "docker",
};

function taskOptions(home: string): RadioCardOption<Choices["task_source"]>[] {
  return [
    {
      value: "github",
      title: (
        <>
          GitHub issues of <code>{home}</code>
        </>
      ),
      help: (
        <>
          fact runs the issues you label <code>fact:ready</code>, and creates its labels on the
          repository.
        </>
      ),
    },
    {
      value: "internal",
      title: "fact's own tasks",
      help: (
        <>
          Tasks live in fact only: planned in fact, or scheduled from <code>.fact/schedules/</code>.
        </>
      ),
    },
  ];
}

const MERGING: RadioCardOption<Choices["merging"]>[] = [
  {
    value: "wait",
    title: "You review every PR",
    help: "fact opens the PR and you merge it on GitHub.",
  },
  {
    value: "merge",
    title: "fact merges low-risk changes",
    help: "fact merges what it judges low-risk once CI is green; you review the rest.",
  },
];

const AGENTS: RadioCardOption<Choices["harness"]>[] = [
  {
    value: "claude_code",
    title: "Claude Code",
    help: (
      <>
        Your runner needs <code>CLAUDE_CODE_OAUTH_TOKEN</code>.
      </>
    ),
  },
  {
    value: "codex",
    title: "Codex",
    help: (
      <>
        Your runner needs <code>CODEX_API_KEY</code>.
      </>
    ),
  },
  {
    value: "pi",
    title: "Pi",
    help: (
      <>
        Through OpenRouter. Your runner needs <code>OPENROUTER_API_KEY</code>.
      </>
    ),
  },
];

const WHERE: RadioCardOption<Choices["runner_pool"]>[] = [
  {
    value: "docker",
    title: "Docker on your machine",
    help: "Each task runs in its own container. Needs Docker Desktop.",
  },
  {
    value: "local",
    title: "On your machine without a sandbox",
    help: "Tasks run directly on the machine. Faster to set up; the agent can reach everything you can.",
  },
];

/** Tasks, Merging and Agent for a home without `.fact/project.yaml`; the note for one that has it. */
function TemplateOptions({
  home,
  choices,
  onChange,
}: {
  home: string;
  choices: Choices;
  onChange: (choices: Choices) => void;
}) {
  const config = useQuery(repositoryConfigQuery(home));
  if (config.isPending) {
    return <Loading label={`Checking ${home} for a .fact/ folder…`} />;
  }
  if (config.isError) {
    return (
      <ErrorState
        message={`Could not read ${home}: ${config.error.message}`}
        onRetry={() => void config.refetch()}
      />
    );
  }
  if (config.data.has_config) {
    return (
      <Callout>
        <code>{home}</code> already has a <code>.fact/</code> folder. fact checks it and uses it as
        it is.
      </Callout>
    );
  }
  return (
    <>
      <p className="text-sm text-muted-foreground">
        fact writes its template into <code>{home}</code> and opens a PR for you to merge. You can
        change any of this later with AI edit in Settings.
      </p>
      <RadioCards
        title="Tasks"
        value={choices.task_source}
        options={taskOptions(home)}
        onChange={(task_source) => {
          onChange({ ...choices, task_source });
        }}
      />
      <RadioCards
        title="Merging"
        value={choices.merging}
        options={MERGING}
        onChange={(merging) => {
          onChange({ ...choices, merging });
        }}
      />
      <RadioCards
        title="Agent"
        value={choices.harness}
        options={AGENTS}
        onChange={(harness) => {
          onChange({ ...choices, harness });
        }}
      />
    </>
  );
}

function Create({
  home,
  onRegistered,
}: {
  home: string;
  onRegistered: (name: string) => void | Promise<void>;
}) {
  const client = useQueryClient();
  const [name, setName] = useState(suggestedName(home));
  const [choices, setChoices] = useState<Choices>(DEFAULT_CHOICES);
  // the options depend on what the home holds: Create waits until that is known
  const config = useQuery(repositoryConfigQuery(home));
  const create = useMutation({
    mutationFn: async () => {
      const { data, error } = await api.POST("/api/v1/projects", {
        body: { name: name.trim(), home, choices },
      });
      if (error) {
        throw new Error(detailOf(error, "the API refused"));
      }
      return data;
    },
    onSuccess: async (project) => {
      await client.invalidateQueries({ queryKey: ["projects"] });
      await onRegistered(project.name);
    },
  });
  return (
    <form
      className="flex flex-col gap-8"
      onSubmit={(event) => {
        event.preventDefault();
        if (!overLimit(name, LIMITS.ProjectCreate.name)) create.mutate();
      }}
    >
      <Section title="Name the project">
        <Field
          label="Project name"
          className="max-w-sm"
          limit={{ value: name, max: LIMITS.ProjectCreate.name }}
        >
          <Input
            required
            mono
            value={name}
            onChange={(event) => {
              setName(event.target.value);
            }}
          />
        </Field>
      </Section>
      <Section title="Set up the project">
        <TemplateOptions home={home} choices={choices} onChange={setChoices} />
        <div className="flex flex-col gap-2">
          <RadioCards
            title="Where its tasks run"
            value={choices.runner_pool}
            options={WHERE}
            onChange={(runner_pool) => {
              setChoices({ ...choices, runner_pool });
            }}
          />
          <p className="text-sm text-muted-foreground">
            You connect the machine while fact sets the project up.
          </p>
        </div>
      </Section>
      <div className="flex flex-col gap-3">
        <Button
          type="submit"
          className="self-start"
          disabled={!name.trim() || overLimit(name, LIMITS.ProjectCreate.name) || !config.isSuccess}
          pending={create.isPending}
        >
          <Icon name="add" />
          Create and onboard
        </Button>
        {create.isError && (
          <ErrorState message={`Could not create the project: ${create.error.message}`} />
        )}
      </div>
    </form>
  );
}

export function NewProject({
  onRegistered,
}: {
  onRegistered: (name: string) => void | Promise<void>;
}) {
  const [home, setHome] = useState<string>();
  return (
    <div className="flex flex-col gap-8">
      <Section title="Home repository">
        <p className="text-sm text-muted-foreground">
          The repository that will hold the project&apos;s <code>.fact/</code> folder.
        </p>
        <RepositoryPicker selected={home} onSelect={setHome} />
      </Section>
      {home && <Create key={home} home={home} onRegistered={onRegistered} />}
    </div>
  );
}
