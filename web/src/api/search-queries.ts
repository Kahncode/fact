import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";

/** The header's search box: projects, open tasks and runs matching the text (none for no text). */
export function searchQuery(text: string) {
  return queryOptions({
    queryKey: ["search", text],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/search", { params: { query: { q: text } } });
      if (error) {
        throw new Error("could not search", { cause: error });
      }
      return data;
    },
    enabled: text.trim() !== "",
  });
}

/** The tasks of one project `text` finds, for a field that takes a task (`TaskPicker`). */
export function taskSearchQuery(project: string, text: string) {
  return queryOptions({
    queryKey: ["search", project, text],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/search", {
        params: { query: { q: text, project, limit: 20 } },
      });
      if (error) {
        throw new Error("could not search", { cause: error });
      }
      return data.tasks;
    },
    enabled: text.trim() !== "",
  });
}
