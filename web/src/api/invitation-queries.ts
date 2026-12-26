import { useMutation } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered } from "@/api/refusal";

// Inviting a person (docs/spec/access.md, Sign-in is GitHub, by invitation): their account on Supabase, then fact's
// email. Sending the same address again is safe, and sends the email again.

export function useInvite() {
  return useMutation({
    mutationFn: (email: string) => answered(api.POST("/api/v1/invitations", { body: { email } })),
  });
}
