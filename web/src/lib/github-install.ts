import { useLocation } from "@tanstack/react-router";

// The GitHub App's install link and the way back from it. GitHub has one fixed Setup URL for the App,
// `/github/installed`, and sends the person there after an install or a change of its repositories; fact's own links to
// the install carry the page they were on in GitHub's `state` parameter, which GitHub hands back unchanged.

/** The page shown, path and search: where a link to the install comes back to. */
export function useHere() {
  return useLocation({ select: ({ pathname, searchStr }) => pathname + searchStr });
}

/** The App's `install_url` with `state` set to the page it is linked from (`here`: path and search). */
export function installUrlFrom(installUrl: string, here: string) {
  const url = new URL(installUrl);
  url.searchParams.set("state", here);
  return url.toString();
}

/** Whether `link` is the App's install page (`github.com/apps/<slug>/installations/new`), which can carry `state`. */
export function isInstallUrl(link: string) {
  return /^https:\/\/github\.com\/apps\/[^/?#]+\/installations\/new(?:[?#]|$)/.test(link);
}

/**
 * Where `/github/installed` goes: `state` when it is a path of this app, `/` otherwise. `state` comes back from GitHub
 * as anyone may have written it, so a path to another site (`//host`, `/\host`, a scheme) is refused.
 */
export function installReturnPath(state: unknown, origin: string) {
  if (typeof state !== "string" || !state.startsWith("/")) return "/";
  if (state.startsWith("//") || state.startsWith("/\\")) return "/";
  try {
    const url = new URL(state, origin);
    return url.origin === origin ? url.pathname + url.search + url.hash : "/";
  } catch {
    return "/";
  }
}
