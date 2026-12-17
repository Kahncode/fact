// The live commit count: read out of GitHub's paging, and none when GitHub refuses.
import { describe, expect, it, vi } from "vitest";
import { commitsOnMain } from "./commits.ts";

const LINK =
  '<https://api.github.com/repositories/1/commits?sha=main&per_page=1&page=2>; rel="next", ' +
  '<https://api.github.com/repositories/1/commits?sha=main&per_page=1&page=728>; rel="last"';

const REPOSITORY = "https://github.com/owner/name";

describe("the commits on main", () => {
  it("are the number of GitHub's last page", async () => {
    const github = vi.fn<typeof fetch>(() =>
      Promise.resolve(new Response("[]", { headers: { Link: LINK } })),
    );
    expect(await commitsOnMain(REPOSITORY, github)).toBe(728);
    expect(github).toHaveBeenCalledWith(
      "https://api.github.com/repos/owner/name/commits?sha=main&per_page=1",
    );
  });

  it("are unknown when GitHub refuses", async () => {
    const github = () => Promise.resolve(new Response("rate limited", { status: 403 }));
    expect(await commitsOnMain(REPOSITORY, github)).toBeUndefined();
  });
});
