// The commits on `main`, read from GitHub by the visitor's browser when the proof section opens. Never through the
// site's Worker: GitHub allows 60 anonymous reads an hour per address, and Workers share theirs with other sites.

/** The commits on `main` of `repository` (its GitHub page's URL): with one commit per page, the number of the last page. Undefined when GitHub refuses. */
export async function commitsOnMain(
  repository: string,
  fetcher: typeof fetch = fetch,
): Promise<number | undefined> {
  const path = new URL(repository).pathname;
  const response = await fetcher(`https://api.github.com/repos${path}/commits?sha=main&per_page=1`);
  if (!response.ok) return undefined;
  const last = /[?&]page=(\d+)[^>]*>;\s*rel="last"/.exec(response.headers.get("Link") ?? "")?.[1];
  return last === undefined ? undefined : Number(last);
}
