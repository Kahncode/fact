import { readFileSync } from "node:fs";

// The seeded API writes its local token here (`scripts/seeded_api.py --token-file`); the setup project signs in with
// it, and saves the session cookie every scenario starts with.
export const TOKEN_FILE = "e2e/.auth/token";
export const STORAGE_STATE = "e2e/.auth/session.json";

// The `Authorization` header of the local provider's token: a `service` credential, as the workers send it.
export function asService(): Record<string, string> {
  return { Authorization: `Bearer ${readFileSync(TOKEN_FILE, "utf-8").trim()}` };
}
