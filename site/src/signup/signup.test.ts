// The signup's rules (docs/spec/20-site.md, Signup; the task's acceptance criteria): a link adds its address once and
// is refused when changed, expired or used; a malformed address or a filled honeypot mails nothing; the same address
// twice in an hour mails once; no secret leaves in a response. The mail and the list are in-memory fakes.
import { describe, expect, it } from "vitest";
import { memoryRecentSends } from "./recent.ts";
import type { Contacts, Mail } from "./resend.ts";
import { confirm, subscribe, type SignupDeps } from "./signup.ts";
import { TOKEN_LIFETIME } from "./token.ts";

const SECRET = "test-secret-not-real"; // pragma: allowlist secret
const SITE = "https://sofact.dev";

function setup() {
  let now = Date.UTC(2026, 11, 2, 12);
  const sent: Mail[] = [];
  const list = new Set<string>();
  const left = new Set<string>();
  const contacts: Contacts = {
    find: (email) =>
      Promise.resolve(
        list.has(email) || left.has(email) ? { unsubscribed: left.has(email) } : undefined,
      ),
    add: (email) => {
      list.add(email);
      return Promise.resolve();
    },
    resubscribe: (email) => {
      left.delete(email);
      list.add(email);
      return Promise.resolve();
    },
  };
  const mailer = { fail: false };
  const deps: SignupDeps = {
    secret: SECRET,
    mailer: {
      send: (mail) =>
        mailer.fail ? Promise.reject(new Error("down")) : Promise.resolve(void sent.push(mail)),
    },
    contacts,
    recent: memoryRecentSends(() => now),
    page: (state, status) => Promise.resolve(new Response(`page:${state}`, { status })),
    now: () => now,
  };
  const post = (fields: Record<string, string>, json = true) =>
    subscribe(
      new Request(`${SITE}/api/subscribe`, {
        method: "POST",
        headers: json ? { Accept: "application/json" } : {},
        body: new URLSearchParams(fields),
      }),
      deps,
    );
  const click = (token: string) =>
    confirm(new Request(`${SITE}/api/confirm?token=${encodeURIComponent(token)}`), deps);
  const tokenOf = (mail: Mail | undefined) => {
    const match = /\/api\/confirm\?token=([^\s"]+)/.exec(mail?.text ?? "");
    if (!match?.[1]) throw new Error("no link in the mail");
    return match[1];
  };
  const advance = (seconds: number) => (now += seconds * 1000);
  return { sent, list, left, mailer, post, click, tokenOf, advance };
}

describe("subscribe", () => {
  it("mails one confirmation link to a valid address, for the form and for a plain post", async () => {
    const { sent, post } = setup();
    const json = await post({ email: " Ada@Example.com " });
    expect(json.status).toBe(200);
    expect(await json.json()).toEqual({ ok: true });
    expect(sent.map((mail) => mail.to)).toEqual(["ada@example.com"]);
    expect(sent[0]?.text).toContain(`${SITE}/api/confirm?token=`);

    const plain = await post({ email: "bob@example.com" }, false);
    expect(plain.status).toBe(303);
    expect(plain.headers.get("Location")).toBe(`${SITE}/?subscribe=sent#community`);
    expect(sent).toHaveLength(2);
  });

  it.each([
    ["not-an-address"],
    ["a@b"],
    ["a b@example.com"],
    [""],
    [`${"a".repeat(250)}@example.com`],
  ])("mails nothing to the malformed address %j", async (email) => {
    const { sent, post } = setup();
    const response = await post({ email });
    expect(response.status).toBe(400);
    expect(await response.json()).toEqual({ ok: false, error: "invalid" });
    expect(sent).toHaveLength(0);
  });

  it("answers a filled honeypot as sent and mails nothing", async () => {
    const { sent, post } = setup();
    const response = await post({ email: "ada@example.com", website: "https://spam.example" });
    expect(await response.json()).toEqual({ ok: true });
    expect(sent).toHaveLength(0);
  });

  it("mails the same address once within an hour, and again after it", async () => {
    const { sent, post, advance } = setup();
    await post({ email: "ada@example.com" });
    advance(59 * 60);
    expect((await post({ email: "ADA@example.com" })).status).toBe(200);
    expect(sent).toHaveLength(1);
    advance(2 * 60);
    await post({ email: "ada@example.com" });
    expect(sent).toHaveLength(2);
  });

  it("lets a repeat mail once a failed send is over", async () => {
    const { sent, mailer, post } = setup();
    mailer.fail = true;
    expect((await post({ email: "ada@example.com" })).status).toBe(502);
    mailer.fail = false;
    await post({ email: "ada@example.com" });
    expect(sent.map((mail) => mail.to)).toEqual(["ada@example.com"]);
  });

  it("never puts the secret in a mail or a response", async () => {
    const { sent, post } = setup();
    const response = await post({ email: "ada@example.com" });
    expect(await response.text()).not.toContain(SECRET);
    expect(JSON.stringify(sent)).not.toContain(SECRET);
  });
});

describe("confirm", () => {
  it("adds the address once; a second use of the link is refused", async () => {
    const { sent, list, post, click, tokenOf } = setup();
    await post({ email: "ada@example.com" });
    const token = tokenOf(sent[0]);

    const first = await click(token);
    expect(first.status).toBe(303);
    expect(first.headers.get("Location")).toBe(`${SITE}/?subscribe=confirmed#community`);
    expect([...list]).toEqual(["ada@example.com"]);

    const again = await click(token);
    expect(again.status).toBe(409);
    expect(await again.text()).toBe("page:used");
    expect(list.size).toBe(1);
  });

  it("puts back on the list an address that left it and signed up again", async () => {
    const { sent, list, left, post, click, tokenOf } = setup();
    left.add("ada@example.com");
    await post({ email: "ada@example.com" });
    const response = await click(tokenOf(sent[0]));
    expect(response.status).toBe(303);
    expect(response.headers.get("Location")).toBe(`${SITE}/?subscribe=confirmed#community`);
    expect([...list, ...left]).toEqual(["ada@example.com"]);
    expect((await click(tokenOf(sent[0]))).status).toBe(409);
  });

  it("refuses an expired link", async () => {
    const { sent, list, post, click, tokenOf, advance } = setup();
    await post({ email: "ada@example.com" });
    advance(TOKEN_LIFETIME);
    const response = await click(tokenOf(sent[0]));
    expect([response.status, await response.text()]).toEqual([400, "page:expired"]);
    expect(list.size).toBe(0);
  });

  it.each([
    ["a changed signature", (t: string) => t.slice(0, -2) + (t.endsWith("AA") ? "BB" : "AA")],
    [
      "a later expiry",
      (t: string) => t.replace(/\.(\d+)\./, (_, n: string) => `.${String(Number(n) + 3600)}.`),
    ],
    [
      "another address",
      (t: string) =>
        `${btoa("eve@example.com").replace(/=+$/, "")}.${t.split(".").slice(1).join(".")}`,
    ],
    ["a cut link", (t: string) => t.split(".").slice(0, 2).join(".")],
    ["no token", () => ""],
  ])("refuses %s", async (_, change) => {
    const { sent, list, post, click, tokenOf } = setup();
    await post({ email: "ada@example.com" });
    const response = await click(change(tokenOf(sent[0])));
    expect([response.status, await response.text()]).toEqual([400, "page:invalid"]);
    expect(list.size).toBe(0);
  });
});
