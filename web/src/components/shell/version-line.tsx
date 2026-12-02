import { useQuery } from "@tanstack/react-query";

import { versionQuery } from "@/api/queries";
import { Tooltip } from "@/components/ui/tooltip";

// The version line in the page's bottom-right corner: the fact version and commit the API runs, so an upgrade
// (`fact use`, `fact dev --follow`) can be followed from the UI. Polled, as the API restarting on a new pin sends no
// change hint. The UI's own commit shows beside it only when it differs (a dev server on a newer source tree).

const SHORT = 7;

function short(sha: string): string {
  return /^[0-9a-f]{40}$/.test(sha) ? sha.slice(0, SHORT) : sha;
}

export function VersionLine({ uiSha = __FACT_UI_SHA__ }: { uiSha?: string }) {
  const { data } = useQuery(versionQuery);
  if (!data) return null;
  const uiDiffers = uiSha !== "" && uiSha !== data.factory_sha;
  const details = (
    <div className="flex flex-col gap-0.5 text-xs">
      <span>fact {data.fact_version}</span>
      <code className="break-all">API {data.factory_sha}</code>
      {uiSha && <code className="break-all">UI {uiSha}</code>}
    </div>
  );
  return (
    <div className="pointer-events-none fixed right-3 bottom-2 z-20">
      <Tooltip content={details} side="top" align="end">
        <span
          tabIndex={0}
          aria-label="fact version"
          className="pointer-events-auto rounded-md bg-paper/80 px-1.5 py-0.5 font-mono text-xs text-ink-muted backdrop-blur-sm"
        >
          fact {data.fact_version} · {short(data.factory_sha)}
          {uiDiffers && <span> · UI {short(uiSha)}</span>}
        </span>
      </Tooltip>
    </div>
  );
}
