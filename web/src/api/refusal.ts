// What the API said when it refused a request, as a sentence a person reads in the form's error: the one helper every
// call to the API throws with (`throw refusal(error, response)`), so a refusal reads the same on every card.

/** The reason phrases of the statuses the API answers with, for a refusal with no words of its own. */
const REASON_PHRASES: Record<number, string> = {
  400: "Bad Request",
  401: "Unauthorized",
  403: "Forbidden",
  404: "Not Found",
  405: "Method Not Allowed",
  409: "Conflict",
  410: "Gone",
  413: "Content Too Large",
  422: "Unprocessable Content",
  429: "Too Many Requests",
  500: "Internal Server Error",
  502: "Bad Gateway",
  503: "Service Unavailable",
  504: "Gateway Timeout",
};

/** Where a request's part lives in FastAPI's `loc`, not a field's name. */
const LOCATIONS = new Set(["body", "query", "path", "header", "cookie"]);

interface Problem {
  loc?: unknown;
  msg?: unknown;
  type?: unknown;
  ctx?: unknown;
}

/** The field a validation problem is about, from its `loc` (`["body", "note"]` is `note`), else none. */
function fieldOf(loc: unknown): string | undefined {
  if (!Array.isArray(loc)) return undefined;
  const parts = loc.filter((part, index) => !(index === 0 && LOCATIONS.has(String(part))));
  return parts.length > 0 ? parts.map(String).join(".") : undefined;
}

/** A validation problem in words, from its `type` and `ctx` where they say it shorter than Pydantic's `msg`. */
function problemOf({ msg, type, ctx }: Problem): string {
  const context = (ctx ?? {}) as Record<string, unknown>;
  const bound = (key: string) =>
    typeof context[key] === "number" ? String(context[key]) : undefined;
  const known: Record<string, string | undefined> = {
    missing: "required",
    string_too_long: bound("max_length") && `at most ${bound("max_length") ?? ""} characters`,
    string_too_short: bound("min_length") && `at least ${bound("min_length") ?? ""} characters`,
    too_long: bound("max_length") && `at most ${bound("max_length") ?? ""} items`,
    too_short: bound("min_length") && `at least ${bound("min_length") ?? ""} items`,
    greater_than_equal: bound("ge") && `at least ${bound("ge") ?? ""}`,
    less_than_equal: bound("le") && `at most ${bound("le") ?? ""}`,
    greater_than: bound("gt") && `more than ${bound("gt") ?? ""}`,
    less_than: bound("lt") && `less than ${bound("lt") ?? ""}`,
    literal_error: typeof context.expected === "string" ? `one of ${context.expected}` : undefined,
    enum: typeof context.expected === "string" ? `one of ${context.expected}` : undefined,
  };
  const words = typeof type === "string" ? known[type] : undefined;
  if (words) return words;
  return typeof msg === "string" ? msg.replace(/^Value error, /, "") : "not valid";
}

/** One problem of a validation list: "note: at most 4000 characters". */
function validationOf(problem: unknown): string {
  const item = (problem ?? {}) as Problem;
  const field = fieldOf(item.loc);
  const words = problemOf(item);
  return field ? `${field}: ${words}` : words;
}

/**
 * A refusal in words: the API's `detail` when it is a message, a `{message}` (such as unfinished dependencies), or
 * FastAPI's validation list (each field and its problem), else the status with its reason phrase. Never raw JSON.
 */
export function refusalText(
  error: unknown,
  response: Pick<Response, "status" | "statusText">,
): string {
  const detail = (error as { detail?: unknown } | null | undefined)?.detail;
  if (typeof detail === "string" && detail) return detail;
  const message = (detail as { message?: unknown } | null | undefined)?.message;
  if (typeof message === "string" && message) return message;
  if (Array.isArray(detail) && detail.length > 0) return detail.map(validationOf).join("; ");
  const phrase = REASON_PHRASES[response.status] ?? response.statusText;
  return `the API answered ${String(response.status)}${phrase ? ` ${phrase}` : ""}`;
}

/** The error to throw for a refused request, its message the refusal in words (`refusalText`). */
export function refusal(error: unknown, response: Pick<Response, "status" | "statusText">): Error {
  return new Error(refusalText(error, response));
}
