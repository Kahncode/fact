// The Worker's routing (wrangler.jsonc): the two signup routes run the signup, any other path is the static build.
import { describe, expect, it } from "vitest";
import type { Env } from "./signup/cloudflare.ts";
import worker from "./worker.ts";

const SITE = "https://sofact.dev";

function env(): Env & { served: string[] } {
  const served: string[] = [];
  return {
    served,
    ASSETS: {
      fetch: (input) => {
        served.push(new URL(typeof input === "string" ? input : input.url).pathname);
        return Promise.resolve(new Response("page"));
      },
    },
  };
}

describe("the site's Worker", () => {
  it("answers a page from the static build", async () => {
    const e = env();
    const response = await worker.fetch(new Request(`${SITE}/privacy/`), e);
    expect(await response.text()).toBe("page");
    expect(e.served).toEqual(["/privacy/"]);
  });

  it("runs the signup, which fails without its secrets rather than mail nothing quietly", async () => {
    const e = env();
    const subscribe = await worker.fetch(
      new Request(`${SITE}/api/subscribe`, {
        method: "POST",
        headers: { Accept: "application/json" },
        body: new URLSearchParams({ email: "a@example.com" }),
      }),
      e,
    );
    expect(await subscribe.json()).toMatchObject({ ok: false, error: "failed" });
    const confirm = await worker.fetch(new Request(`${SITE}/api/confirm?token=x`), e);
    expect(confirm.status).toBe(503);
    expect(e.served).toEqual(["/subscribe/failed/"]);
  });

  it("answers a folder of the docs for agents with its index.md, as Markdown", async () => {
    const e = env();
    for (const path of [
      "/docs/agents/",
      "/docs/agents",
      "/docs/agents/0.27.8/",
      "/docs/agents/0.27.8",
    ]) {
      const response = await worker.fetch(new Request(`${SITE}${path}`), e);
      expect(response.headers.get("Content-Type")).toBe("text/markdown; charset=utf-8");
    }
    await worker.fetch(new Request(`${SITE}/docs/agents/0.27.8/sdk.md`), e);
    expect(e.served).toEqual([
      "/docs/agents/index.md",
      "/docs/agents/index.md",
      "/docs/agents/0.27.8/index.md",
      "/docs/agents/0.27.8/index.md",
      "/docs/agents/0.27.8/sdk.md",
    ]);
  });

  it("answers 404 for another path under /api/", async () => {
    const response = await worker.fetch(new Request(`${SITE}/api/nope`), env());
    expect(response.status).toBe(404);
  });
});
