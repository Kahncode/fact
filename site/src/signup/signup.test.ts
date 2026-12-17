// The signup's rules (docs/spec/site.md, Signup; the task's acceptance criteria): a link adds its address once and
// is refused when changed, expired or used; a malformed address or a filled honeypot mails nothing; the same address
// twice in an hour mails once; no secret leaves in a response; a request to join the beta marks the contact and tells
// the owner once, never with an address in a log. The mail and the list are in-memory fakes.
import { describe, expect, it, vi } from "vitest";
import { memoryRecentSends } from "./recent.ts";
import { ResendError, type Contacts, type Mail } from "./resend.ts";
import { confirm, subscribe, type SignupDeps } from "./signup.ts";
import { TOKEN_LIFETIME } from "./token.ts";

const SECRET = "test-secret-not-real";
const SITE = "https://sofact.dev";
const OWNER = "owner@example.org";

function setup() {
  let now = Date.UTC(2026, 11, 2, 12);
  const sent: Mail[] = [];
  const list = new Set<string>();
  const left = new Set<string>();
  const beta = new Set<string>();
  const contacts: Contacts = {
    find: (email) =>
      Promise.resolve(
        list.has(email) || left.has(email)
          ? { unsubscribed: left.has(email), beta: beta.has(email) }
          : undefined,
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
    markBeta: (email) => Promise.resolve(void beta.add(email)),
  };
  // `fail` fails every send; `failTo` only those to that address, as a Resend error does
  const mailer = { fail: false, failTo: "" };
  const deps: SignupDeps = {
    secret: SECRET,
    owner: OWNER,
    mailer: {
      send: (mail) =>
        mailer.fail || mail.to === mailer.failTo
          ? Promise.reject(new ResendError("Resend send failed: HTTP 500"))
          : Promise.resolve(void sent.push(mail)),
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
  const toOwner = () => sent.filter((mail) => mail.to === OWNER);
  return { sent, list, left, beta, mailer, post, click, tokenOf, advance, toOwner };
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
    expect(first.headers.get("Location")).toBe(`${SITE}/subscribe/confirmed/`);
    expect([...list]).toEqual(["ada@example.com"]);
    expect(sent).toHaveLength(1);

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
    expect(response.headers.get("Location")).toBe(`${SITE}/subscribe/confirmed/`);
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
    ["an added wish to join the beta", (t: string) => t.replace(/\.0\./, ".1.")],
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

describe("asking to join the beta", () => {
  it("marks the contact and tells the owner once; the used link tells nobody again", async () => {
    const { sent, list, beta, post, click, tokenOf, toOwner } = setup();
    await post({ email: "ada@example.com", beta: "yes" }, false);
    const response = await click(tokenOf(sent[0]));
    expect(response.headers.get("Location")).toBe(`${SITE}/subscribe/beta/`);
    expect([...list, ...beta]).toEqual(["ada@example.com", "ada@example.com"]);
    expect(toOwner()).toHaveLength(1);
    expect(toOwner()[0]?.text).toContain("ada@example.com");

    expect((await click(tokenOf(sent[0]))).status).toBe(409);
    expect(toOwner()).toHaveLength(1);
  });

  it("marks an address already on the list, and tells the owner", async () => {
    const { sent, list, beta, post, click, tokenOf, toOwner } = setup();
    list.add("ada@example.com");
    await post({ email: "ada@example.com", beta: "yes" });
    const response = await click(tokenOf(sent[0]));
    expect(response.headers.get("Location")).toBe(`${SITE}/subscribe/beta/`);
    expect([...beta]).toEqual(["ada@example.com"]);
    expect(toOwner()).toHaveLength(1);
  });

  it("is mailed even when the same address just signed up without it", async () => {
    const { sent, post } = setup();
    await post({ email: "ada@example.com" });
    await post({ email: "ada@example.com", beta: "yes" });
    expect(sent.map((mail) => mail.to)).toEqual(["ada@example.com", "ada@example.com"]);
  });

  it("confirms the person when the owner's mail fails, and logs neither address", async () => {
    const { sent, beta, mailer, post, click, tokenOf } = setup();
    const log = vi.spyOn(console, "error").mockImplementation(() => undefined);
    try {
      mailer.failTo = OWNER;
      await post({ email: "ada@example.com", beta: "yes" });
      const response = await click(tokenOf(sent[0]));
      expect(response.headers.get("Location")).toBe(`${SITE}/subscribe/beta/`);
      expect([...beta]).toEqual(["ada@example.com"]);
      mailer.fail = true;
      await post({ email: "bob@example.com", beta: "yes" });
      const logged = JSON.stringify(log.mock.calls);
      expect(log).toHaveBeenCalledTimes(2);
      for (const address of [OWNER, "ada@example.com", "bob@example.com"])
        expect(logged).not.toContain(address);
    } finally {
      log.mockRestore();
    }
  });
});
