import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";

export function usePause(project: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (pause: boolean) => {
      const params = { path: { project } };
      const { data, error, response } = pause
        ? await api.POST("/api/v1/projects/{project}/pause", { params })
        : await api.POST("/api/v1/projects/{project}/resume", { params });
      if (error) {
        throw refusal(error, response);
      }
      return data;
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["projects"] }),
  });
}
