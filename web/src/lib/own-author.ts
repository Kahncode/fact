import { useQuery } from "@tanstack/react-query";

import { sessionQuery } from "@/api/queries";
import { useAllowed } from "@/lib/access";

/** What the signed-in person's messages are signed with; undefined for a visitor, or until the session is read. */
export function useOwnAuthor(): string | undefined {
  const { signedIn } = useAllowed();
  return useQuery({ ...sessionQuery, retry: false, enabled: signedIn }).data?.author;
}
