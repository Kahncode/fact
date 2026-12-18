import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useEffect } from "react";

import { reachableRepositoriesQuery } from "@/api/queries";
import { installReturnPath } from "@/lib/github-install";

/**
 * `/github/installed`: the GitHub App's Setup URL, where GitHub sends the person after an install or a change of the
 * App's repositories. It shows nothing and goes at once, in place of itself, to the page the install link was on
 * (`state`), or Home when there is none (a change made on GitHub). The repositories the App reaches are read again on
 * the way. GitHub's `installation_id` and `setup_action` are ignored: anyone can write them, and the API reads the
 * App's real access itself.
 */
export function GitHubInstalledPage({ state }: { state: string | undefined }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  useEffect(() => {
    void queryClient.invalidateQueries({ queryKey: reachableRepositoriesQuery.queryKey });
    void navigate({ href: installReturnPath(state, window.location.origin), replace: true });
  }, [queryClient, navigate, state]);
  return null;
}
