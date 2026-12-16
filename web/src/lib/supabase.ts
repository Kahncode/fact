import { createClient, type SupabaseClient } from "@supabase/supabase-js";

// Supabase Auth, the hosted UI's sign-in (`docs/guides/deploy.md`): only its auth client is used, never its database.
// The project URL and publishable key are public values the hosted build bakes in; without them (local dev) there is no
// Supabase, and people sign in through the one-time link `fact dev` prints.
const url = import.meta.env.VITE_SUPABASE_URL as string | undefined;
const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined;

export const supabase: SupabaseClient | null =
  url && key
    ? createClient(url, key, { auth: { flowType: "pkce", detectSessionInUrl: true } })
    : null;
