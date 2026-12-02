// POST /api/subscribe: the "Keep me posted" form (src/signup/signup.ts).
import { notConfigured, pagesDeps, type Context } from "../../src/signup/pages.ts";
import { subscribe } from "../../src/signup/signup.ts";

export async function onRequestPost({ request, env }: Context): Promise<Response> {
  const deps = pagesDeps(env);
  return deps ? subscribe(request, deps) : notConfigured(request);
}
