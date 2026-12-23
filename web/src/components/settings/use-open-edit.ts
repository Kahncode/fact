import { useNavigate } from "@tanstack/react-router";

import { EDIT_CHAT } from "@/lib/chats";

/** Opens the project's AI edit, `message` prefilled in its composer. */
export function useOpenEdit(project: string) {
  const navigate = useNavigate();
  return (message?: string) =>
    void navigate({
      to: "/projects/$project/chats/$key",
      params: { project, key: EDIT_CHAT },
      ...(message !== undefined && { state: { message } }),
    });
}
