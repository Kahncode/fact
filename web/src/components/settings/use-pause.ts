import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered } from "@/api/refusal";

export function usePause(project: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (pause: boolean) => {
      const params = { path: { project } };
      return answered(
        pause
          ? api.POST("/api/v1/projects/{project}/pause", { params })
          : api.POST("/api/v1/projects/{project}/resume", { params }),
      );
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["projects"] }),
  });
}
