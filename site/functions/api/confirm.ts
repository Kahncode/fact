// GET /api/confirm?token=...: the link in the confirmation mail (src/signup/signup.ts).
import { assetPage, pagesDeps, type Context } from "../../src/signup/pages.ts";
import { confirm } from "../../src/signup/signup.ts";

export async function onRequestGet({ request, env }: Context): Promise<Response> {
  const deps = pagesDeps(env);
  return deps ? confirm(request, deps) : assetPage(env.ASSETS)("failed", 503, request);
}
