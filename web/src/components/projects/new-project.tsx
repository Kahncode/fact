import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type Schemas } from "@/api/client";
import { reachableRepositoriesQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { RepositoryPicker } from "@/components/projects/repository-picker";
import { Section } from "@/components/settings/fields";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { detailOf } from "@/lib/api-errors";
import { GITHUB_APP_DOCS, PROJECT_CONFIG_DOCS } from "@/lib/docs";

// New project (docs/spec/11-ui-and-notifications.md, Projects and New project): pick a repository the GitHub App
// reaches, check it as registering would (the App's access and `.fact/project.yaml`), then register it.

function Problem({
  title,
  message,
  links,
}: {
  title: string;
  message: string;
  links: { label: string; href: string }[];
}) {
  return (
    <div
      role="alert"
      className="flex flex-col gap-2 rounded-md border border-status-failed/40 bg-card px-4 py-3"
    >
      <p className="font-medium text-status-failed">{title}</p>
      <pre className="text-sm break-words whitespace-pre-wrap">{message}</pre>
      <ul className="flex flex-wrap gap-x-4 text-sm">
        {links.map((link) => (
          <li key={link.href}>
            <a href={link.href} className="text-sage-ink hover:underline">
              {link.label}
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}

function CheckProblems({ check }: { check: Schemas["HomeCheck"] }) {
  const reachable = useQuery(reachableRepositoriesQuery);
  const installUrl = reachable.data?.install_url;
  if (check.access_error) {
    const install = installUrl ? [{ label: "Install the GitHub App", href: installUrl }] : [];
    return (
      <Problem
        title={`The GitHub App cannot read ${check.home}`}
        message={check.access_error}
        links={[...install, { label: "How to set up the GitHub App", href: GITHUB_APP_DOCS }]}
      />
    );
  }
  if (check.config_error) {
    return (
      <Problem
        title={`${check.home} has no usable .fact/project.yaml`}
        message={check.config_error}
        links={[{ label: "How to write .fact/project.yaml", href: PROJECT_CONFIG_DOCS }]}
      />
    );
  }
  return null;
}

function Register({
  check,
  onRegistered,
}: {
  check: Schemas["HomeCheck"];
  onRegistered: (name: string) => void | Promise<void>;
}) {
  const client = useQueryClient();
  const [name, setName] = useState(check.name ?? "");
  const [paused, setPaused] = useState(false);
  const register = useMutation({
    mutationFn: async () => {
      const { data, error } = await api.POST("/api/v1/projects", {
        body: { name: name.trim(), home: check.home, paused },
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
        register.mutate();
      }}
    >
      <p className="text-sm">
        <code>{check.home}</code> is ready: its <code>.fact/project.yaml</code> lists{" "}
        {check.repositories.map((repo) => (
          <code key={repo} className="mr-1">
            {repo}
          </code>
        ))}
      </p>
      <label className="flex flex-col gap-1 text-sm">
        Project name
        <input
          required
          value={name}
          onChange={(event) => {
            setName(event.target.value);
          }}
          className="h-9 max-w-sm rounded-md border bg-card px-3 font-mono"
        />
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={paused}
          onChange={(event) => {
            setPaused(event.target.checked);
          }}
        />
        Start paused: the scheduler starts none of its tasks until you resume it in Settings
      </label>
      <Button
        type="submit"
        className="self-start"
        disabled={!name.trim()}
        pending={register.isPending}
      >
        <Icon name="add" />
        Register project
      </Button>
      {register.isError && (
        <ErrorState message={`Could not register it: ${register.error.message}`} />
      )}
    </form>
  );
}

function HomeCheckResult({
  check,
  onRegistered,
}: {
  check: Schemas["HomeCheck"];
  onRegistered: (name: string) => void | Promise<void>;
}) {
  if (check.project) {
    return (
      <p role="status">
        <code>{check.home}</code> is the home of {check.project} already.
      </p>
    );
  }
  if (!check.ok) {
    return <CheckProblems check={check} />;
  }
  return <Register key={check.home} check={check} onRegistered={onRegistered} />;
}

export function NewProject({
  onRegistered,
}: {
  onRegistered: (name: string) => void | Promise<void>;
}) {
  const [home, setHome] = useState<string>();
  const check = useMutation({
    mutationFn: async (fullName: string) => {
      const { data, error } = await api.POST("/api/v1/project-checks", {
        body: { home: fullName },
      });
      if (error) {
        throw new Error(detailOf(error, "the API refused"));
      }
      return data;
    },
  });
  return (
    <div className="flex flex-col gap-8">
      <Section title="Home repository">
        <p className="text-sm text-muted-foreground">
          The repository holding the project&apos;s <code>.fact/</code> folder.
        </p>
        <RepositoryPicker
          selected={home}
          onSelect={(fullName) => {
            setHome(fullName);
            check.mutate(fullName);
          }}
        />
      </Section>
      {home && (
        <Section title="Check and register">
          {check.isPending && <Loading label={`Checking ${home}…`} />}
          {check.isError && (
            <ErrorState message={`Could not check ${home}: ${check.error.message}`} />
          )}
          {check.isSuccess && <HomeCheckResult check={check.data} onRegistered={onRegistered} />}
        </Section>
      )}
    </div>
  );
}
