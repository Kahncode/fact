/**
 * The `detail` of an API error answer, else `fallback`: FastAPI's `{detail}` is a message, or for a request that does
 * not validate a list of `{loc, msg}`, shown as "field: message".
 */
export function detailOf(error: unknown, fallback: string): string {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") {
    return detail;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((item: { loc?: unknown[]; msg?: string }) => {
        const field = item.loc?.at(-1);
        return typeof field === "string" ? `${field}: ${item.msg ?? ""}` : (item.msg ?? "");
      })
      .join("; ");
  }
  return fallback;
}
