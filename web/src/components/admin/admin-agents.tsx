import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";

import { api, type Schemas } from "@/api/client";
import { refusal } from "@/api/refusal";
import { Icon } from "@/components/icons";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Section } from "@/components/ui/heading";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";

type Selection = Schemas["AgentSelection"];
type Provider = NonNullable<Selection["provider"]>;

const agentsQuery = queryOptions({
  queryKey: ["admin", "agent"],
  queryFn: async () => {
    const { data, error, response } = await api.GET("/api/v1/admin/agent");
    if (!response.ok || !data) throw refusal(error, response);
    return data;
  },
});

function AgentForm({ initial }: { initial: Schemas["AgentSelectionOut"] }) {
  const sectionId = useId();
  const providerId = useId();
  const modelId = useId();
  const client = useQueryClient();
  const [provider, setProvider] = useState<Provider>(initial.provider ?? "configured");
  const [model, setModel] = useState(initial.model ?? "");
  const selected = initial.options.find((option) => option.provider === provider);
  const save = useMutation({
    mutationFn: async (body: Selection) => {
      const { data, error, response } = await api.PUT("/api/v1/admin/agent", { body });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: (selection) => client.setQueryData(agentsQuery.queryKey, selection),
  });

  return (
    <Section id={sectionId} title="Agent for new runs">
      {!initial.editable ? (
        <p className="text-sm text-muted-foreground">
          This factory uses its instance configuration.
        </p>
      ) : (
        <form
          className="flex max-w-md flex-col gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate({
              provider,
              model: selected?.editable_model ? model.trim() || null : null,
            });
          }}
        >
          <label htmlFor={providerId} className="flex flex-col gap-1.5 text-sm font-medium">
            Provider
            <Select
              id={providerId}
              size="default"
              value={provider}
              onChange={(event) => {
                setProvider(event.target.value);
                setModel("");
                save.reset();
              }}
            >
              {initial.options.map((option) => (
                <option key={option.provider} value={option.provider}>
                  {option.label}
                </option>
              ))}
            </Select>
          </label>
          {selected?.editable_model && (
            <label htmlFor={modelId} className="flex flex-col gap-1.5 text-sm font-medium">
              Model
              <Input
                id={modelId}
                value={model}
                placeholder={selected.default_model ?? undefined}
                onChange={(event) => setModel(event.target.value)}
              />
            </label>
          )}
          {!selected?.editable_model && selected?.default_model && (
            <p className="text-sm text-muted-foreground">Model: {selected.default_model}</p>
          )}
          {provider === "openai" && (
            <p className="text-sm text-muted-foreground">
              Requires OPENAI_API_KEY in the runner environment.
            </p>
          )}
          {provider === "ollama" && (
            <p className="text-sm text-muted-foreground">
              The selected model must be installed in a running local Ollama server.
            </p>
          )}
          <div className="flex items-center gap-3">
            <Button
              type="submit"
              disabled={
                save.isPending ||
                (provider === initial.provider && model.trim() === (initial.model ?? ""))
              }
            >
              <Icon name="done" />
              Save agent
            </Button>
            <span role="status" className="text-sm text-muted-foreground">
              New runs only
            </span>
          </div>
          {save.error && <ErrorState message={save.error.message} />}
        </form>
      )}
    </Section>
  );
}

export function AdminAgents() {
  const selection = useQuery(agentsQuery);
  if (selection.isPending) return <Loading label="Loading agent selection…" />;
  if (selection.isError) {
    return (
      <ErrorState message={selection.error.message} onRetry={() => void selection.refetch()} />
    );
  }
  return <AgentForm key={JSON.stringify(selection.data)} initial={selection.data} />;
}
