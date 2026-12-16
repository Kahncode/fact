// `pnpm preview:functions`: the built site (dist/) with the signup's Functions on http://localhost:8788, no accounts
// needed. It reads site/.dev.vars like `wrangler pages dev`; without RESEND_API_KEY the confirmation link is printed
// here and a confirmed address goes to site/.dev-contacts.json. It stands in for wrangler because the Workers runtime
// cannot write a local file. Run with Node (its type stripping): `node dev/preview-functions.ts`.
import { randomBytes } from "node:crypto";
import { existsSync, readFileSync, statSync } from "node:fs";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { extname, join, normalize, resolve, sep } from "node:path";
import { figures } from "../src/figures.ts";
import { memoryRecentSends } from "../src/signup/recent.ts";
import { resendClient } from "../src/signup/resend.ts";
import { confirm, subscribe, type RefusedPage, type SignupDeps } from "../src/signup/signup.ts";
import { consoleMailer, fileContacts, readDevVars } from "./local.ts";

const SITE = resolve(import.meta.dirname, "..");
const DIST = join(SITE, "dist");
const PORT = Number(process.env.PORT ?? 8788);
// the live figures are read from GitHub on each visit here
const NO_CACHE = { match: () => Promise.resolve(undefined), put: () => Promise.resolve() };
const TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css",
  ".js": "text/javascript",
  ".json": "application/json",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".webp": "image/webp",
  ".woff2": "font/woff2",
  ".ico": "image/x-icon",
  ".txt": "text/plain; charset=utf-8",
};

/** The file of dist/ a path names (a folder's index.html), or undefined; never outside dist/. */
function asset(pathname: string): string | undefined {
  const path = normalize(join(DIST, decodeURIComponent(pathname)));
  if (path !== DIST && !path.startsWith(DIST + sep)) return undefined;
  if (existsSync(path) && statSync(path).isFile()) return path;
  const index = join(path, "index.html");
  return existsSync(index) ? index : undefined;
}

function fileResponse(path: string | undefined, status = 200): Response {
  if (!path) return new Response("Not found", { status: 404 });
  const type = TYPES[extname(path)] ?? "application/octet-stream";
  return new Response(readFileSync(path), { status, headers: { "Content-Type": type } });
}

function deps(vars: Record<string, string>): SignupDeps {
  const {
    RESEND_API_KEY: apiKey,
    RESEND_AUDIENCE_ID: audienceId,
    SUBSCRIBE_SECRET: secret = "",
  } = vars;
  const resend = apiKey && audienceId ? resendClient(apiKey, audienceId) : undefined;
  return {
    // without SUBSCRIBE_SECRET, one for this process: its links die when it stops
    secret: secret === "" ? randomBytes(32).toString("hex") : secret,
    mailer: resend ?? consoleMailer,
    contacts: resend ?? fileContacts(join(SITE, ".dev-contacts.json")),
    recent: memoryRecentSends(),
    page: (state: RefusedPage, status: number) =>
      Promise.resolve(fileResponse(asset(`/subscribe/${state}/`), status)),
    now: Date.now,
  };
}

async function toRequest(message: IncomingMessage): Promise<Request> {
  const chunks: Buffer[] = [];
  for await (const chunk of message) chunks.push(chunk as Buffer);
  const headers = new Headers();
  for (const [name, value] of Object.entries(message.headers)) {
    if (typeof value === "string") headers.set(name, value);
  }
  const url = new URL(
    message.url ?? "/",
    `http://${message.headers.host ?? `localhost:${String(PORT)}`}`,
  );
  const body =
    message.method === "GET" || message.method === "HEAD" ? undefined : Buffer.concat(chunks);
  return new Request(url, { method: message.method ?? "GET", headers, ...(body && { body }) });
}

async function send(response: Response, out: ServerResponse): Promise<void> {
  out.writeHead(response.status, Object.fromEntries(response.headers));
  out.end(Buffer.from(await response.arrayBuffer()));
}

function main(): void {
  if (!existsSync(DIST))
    throw new Error("No dist/: run `pnpm build` first (`pnpm preview:functions` does)");
  const vars = readDevVars(join(SITE, ".dev.vars"));
  const signup = deps(vars);
  console.log(
    vars.RESEND_API_KEY
      ? "[signup] mailing through Resend"
      : "[signup] no RESEND_API_KEY: links print here",
  );
  createServer((message, out) => {
    void (async () => {
      const request = await toRequest(message);
      const { pathname } = new URL(request.url);
      let response: Response;
      if (pathname === "/api/subscribe" && request.method === "POST")
        response = await subscribe(request, signup);
      else if (pathname === "/api/confirm" && request.method === "GET")
        response = await confirm(request, signup);
      else if (pathname === "/api/figures" && request.method === "GET")
        response = await figures(NO_CACHE);
      else response = fileResponse(asset(pathname));
      await send(response, out);
    })().catch((error: unknown) => {
      console.error(error);
      out.writeHead(500).end();
    });
  }).listen(PORT, () => {
    console.log(`The site with its Functions: http://localhost:${String(PORT)}`);
  });
}

main();
