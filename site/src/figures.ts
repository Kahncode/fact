// `GET /api/figures`: the proof section's figure that moves by itself, the commits on `main`, read from GitHub and
// kept ten minutes per Cloudflare location (one minute when the read failed). The page is built with the last figures
// `scripts/site_facts.py` wrote and shows these instead once they arrive; a failed read leaves the built ones.
const COMMITS = "https://api.github.com/repos/Kahncode/fact/commits?sha=main&per_page=1";
const KEPT = 10 * 60;
const KEPT_FAILED = 60;

/** Where answers are kept: the Cache API on Cloudflare; the local preview and the tests give their own. */
export interface FiguresCache {
  match(url: string): Promise<Response | undefined>;
  put(url: string, response: Response): Promise<void>;
}

/** The commits on `main`: with one commit per page, the number of the last page. */
export function commitCount(link: string | null): number | undefined {
  const last = /[?&]page=(\d+)[^>]*>;\s*rel="last"/.exec(link ?? "")?.[1];
  return last === undefined ? undefined : Number(last);
}

async function read(fetcher: typeof fetch): Promise<Response> {
  let commits: number | undefined;
  try {
    const response = await fetcher(COMMITS, {
      headers: { Accept: "application/vnd.github+json", "User-Agent": "fact-site" },
    });
    if (response.ok) commits = commitCount(response.headers.get("Link"));
    else console.error(`The figures: GitHub answered ${String(response.status)}`);
  } catch (error) {
    console.error("The figures: GitHub is out of reach", error);
  }
  const found = commits !== undefined;
  return Response.json(found ? { commits_on_main: commits } : {}, {
    status: found ? 200 : 503,
    headers: { "Cache-Control": `public, max-age=${String(found ? KEPT : KEPT_FAILED)}` },
  });
}

/** Answers the figures, from `cache` when it holds them. */
export async function figures(cache: FiguresCache, fetcher: typeof fetch = fetch) {
  const kept = await cache.match(COMMITS);
  if (kept) return kept;
  const response = await read(fetcher);
  await cache.put(COMMITS, response.clone());
  return response;
}
