import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered } from "@/api/refusal";

/** The header's search box: projects, open tasks and runs matching the text (none for no text). */
export function searchQuery(text: string) {
  return queryOptions({
    queryKey: ["search", text],
    queryFn: () =>
      answered(api.GET("/api/v1/search", { params: { query: { q: text } } }), "could not search"),
    enabled: text.trim() !== "",
  });
}

/** The tasks of one project `text` finds, for a field that takes a task (`TaskPicker`). */
export function taskSearchQuery(project: string, text: string, benchmarkable = false) {
  return queryOptions({
    queryKey: ["search", project, text, benchmarkable],
    queryFn: async () => {
      const data = await answered(
        api.GET("/api/v1/search", {
          params: { query: { q: text, project, limit: 20, benchmarkable } },
        }),
        "could not search",
      );
      return data.tasks;
    },
    enabled: text.trim() !== "",
  });
}
