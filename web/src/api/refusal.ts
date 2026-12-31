// A call to the API, unwrapped: `answered` gives its data and `done` waits for one with no body, and both throw what the
// API said when it refused, as a sentence a person reads, so a refusal reads the same on every page and card. A call
// that does more than check and throw (a status it accepts, a header it reads) throws `refusal` itself.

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

/** A request the API refused: `reason` is the refusal in words (`refusalText`), and the message puts `what` before it. */
export class Refusal extends Error {
  readonly reason: string;
  readonly status: number;
  constructor(reason: string, status: number, what?: string) {
    super(what ? `${what}: ${reason}` : reason);
    this.reason = reason;
    this.status = status;
  }
}

/** Whether the API would not give it: it answered 4xx, which asking again will not change. */
function isRefused(error: Error): boolean {
  return error instanceof Refusal && error.status >= 400 && error.status < 500;
}

/** A read's `retry`: a refusal (an unknown key, no access) shows at once, any other failure after three more tries. */
export function retryUnrefused(failures: number, error: Error): boolean {
  return !isRefused(error) && failures < 3;
}

/** The error to throw for a refused request; `what` says what could not be done ("could not load the run"). */
export function refusal(
  error: unknown,
  response: Pick<Response, "status" | "statusText">,
  what?: string,
): Refusal {
  return new Refusal(refusalText(error, response), response.status, what);
}

/** Why a request failed, for text that already says what failed: the API's reason alone, else the error's message. */
export function reasonOf(error: Error): string {
  return error instanceof Refusal ? error.reason : error.message;
}

/** What the typed client answers with. An error answer with an empty body has no `error`: only the status tells. */
interface Answer<T> {
  data?: T;
  error?: unknown;
  response: Response;
}

/** The data the API answered with (null and an empty string are data), else the refusal thrown, `what` before it. */
export async function answered<T>(call: Promise<Answer<T>>, what?: string): Promise<T> {
  const { data, error, response } = await call;
  if (!response.ok || data === undefined) throw refusal(error, response, what);
  return data;
}

/** Wait for a call whose answer has no body, or none that is read; a refusal is thrown as `answered` does. */
export async function done(call: Promise<Answer<unknown>>, what?: string): Promise<void> {
  const { error, response } = await call;
  if (!response.ok) throw refusal(error, response, what);
}
