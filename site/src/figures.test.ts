// The live figures: the count out of GitHub's paging, one read for many visitors, and a failed read that says so.
import { describe, expect, it, vi } from "vitest";
import { figures, type FiguresCache } from "./figures.ts";

const LINK =
  '<https://api.github.com/repositories/1/commits?sha=main&per_page=1&page=2>; rel="next", ' +
  '<https://api.github.com/repositories/1/commits?sha=main&per_page=1&page=728>; rel="last"';

function memoryCache(): FiguresCache {
  const kept = new Map<string, Response>();
  return {
    match: (url) => Promise.resolve(kept.get(url)?.clone()),
    put: (url, response) => {
      kept.set(url, response);
      return Promise.resolve();
    },
  };
}

describe("the live figures", () => {
  it("counts the commits by GitHub's last page, and asks GitHub once for many visitors", async () => {
    const github = vi.fn<typeof fetch>(() =>
      Promise.resolve(new Response("[]", { headers: { Link: LINK } })),
    );
    const cache = memoryCache();
    for (let visitor = 0; visitor < 3; visitor++) {
      const response = await figures(cache, github);
      expect(await response.json()).toEqual({ commits_on_main: 728 });
    }
    expect(github).toHaveBeenCalledTimes(1);
  });

  it("answers no figure when GitHub refuses", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const response = await figures(memoryCache(), () =>
      Promise.resolve(new Response("rate limited", { status: 403 })),
    );
    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({});
  });
});
