import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "@/api/client";
import { Icon } from "@/components/icons";
import { RepositoryPicker } from "@/components/projects/repository-picker";
import { Section } from "@/components/settings/fields";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { detailOf } from "@/lib/api-errors";
import { suggestedName } from "@/lib/factory";

// New project (docs/spec/11-ui-and-notifications.md, Projects and New project): pick a repository the GitHub App
// reaches and name the project; creating it starts its onboarding run (docs/spec/12-integrations.md).

function Create({
  home,
  onRegistered,
}: {
  home: string;
  onRegistered: (name: string) => void | Promise<void>;
}) {
  const client = useQueryClient();
  const [name, setName] = useState(suggestedName(home));
  const create = useMutation({
    mutationFn: async () => {
      const { data, error } = await api.POST("/api/v1/projects", {
        body: { name: name.trim(), home },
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
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        create.mutate();
      }}
    >
      <Field label="Project name" className="max-w-sm">
        <Input
          required
          mono
          value={name}
          onChange={(event) => {
            setName(event.target.value);
          }}
        />
      </Field>
      <Button
        type="submit"
        className="self-start"
        disabled={!name.trim()}
        pending={create.isPending}
      >
        <Icon name="add" />
        Create and onboard
      </Button>
      {create.isError && (
        <ErrorState message={`Could not create the project: ${create.error.message}`} />
      )}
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
      {home && (
        <Section title="Name the project">
          <Create key={home} home={home} onRegistered={onRegistered} />
        </Section>
      )}
    </div>
  );
}
