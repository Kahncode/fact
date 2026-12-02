import { readFileSync } from "node:fs";

// The seeded API writes its local token here (`scripts/seeded_api.py --token-file`); the setup project signs in with
// it, and saves the session cookie every scenario starts with.
export const TOKEN_FILE = "e2e/.auth/token";
export const STORAGE_STATE = "e2e/.auth/session.json";
// The session cookies of the private project `vault`'s viewer, member and admin (`scripts/seeded_roles.py`).
export const ROLES_FILE = "e2e/.auth/roles.json";

export type Role = "viewer" | "member" | "admin";

/** The session cookie of `vault`'s `role`, for `context.addCookies` (read once the seeded API wrote it). */
export function roleCookie(role: Role, baseURL: string) {
  const cookies = JSON.parse(readFileSync(ROLES_FILE, "utf-8")) as Record<Role, string>;
  return {
    name: "fact_session",
    value: cookies[role],
    url: baseURL,
    httpOnly: true,
    sameSite: "Strict" as const,
  };
}

// The `Authorization` header of the local provider's token: a `service` credential, as the workers send it.
export function asService(): Record<string, string> {
  return { Authorization: `Bearer ${readFileSync(TOKEN_FILE, "utf-8").trim()}` };
}
