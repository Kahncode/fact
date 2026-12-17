// The Resend client against a fake `fetch`: the calls it makes, a missing contact read as absent, the beta property
// created before it is first set, and errors that carry the status but never the key.
import { describe, expect, it } from "vitest";
import { BETA_PROPERTY, resendClient, SENDER } from "./resend.ts";

const KEY = "re_test_not_real";

function fake(status: number, body: string | ((url: string) => string) = "{}") {
  const calls: { url: string; method: string; body: unknown; auth: string | null }[] = [];
  const fetcher: typeof fetch = (input, init) => {
    const headers = new Headers(init?.headers);
    const url = input instanceof Request ? input.url : input.toString();
    calls.push({
      url,
      method: init?.method ?? "GET",
      body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined,
      auth: headers.get("Authorization"),
    });
    return Promise.resolve(new Response(typeof body === "string" ? body : body(url), { status }));
  };
  return { calls, client: resendClient(KEY, "aud 1", fetcher) };
}

describe("resendClient", () => {
  it("sends from no-reply@sofact.dev and adds a contact to the audience", async () => {
    const { calls, client } = fake(200);
    await client.send({ to: "ada@example.com", subject: "s", text: "t", html: "h" });
    await client.add("ada@example.com");
    expect(calls).toEqual([
      {
        url: "https://api.resend.com/emails",
        method: "POST",
        body: { from: SENDER, to: "ada@example.com", subject: "s", text: "t", html: "h" },
        auth: `Bearer ${KEY}`,
      },
      {
        url: "https://api.resend.com/audiences/aud%201/contacts",
        method: "POST",
        body: { email: "ada@example.com", unsubscribed: false },
        auth: `Bearer ${KEY}`,
      },
    ]);
    expect(SENDER).toContain("<no-reply@sofact.dev>");
  });

  it("reads a contact Resend does not have as absent, one that left, and one that asked for the beta", async () => {
    expect(await fake(404).client.find("ada@example.com")).toBeUndefined();
    const on = JSON.stringify({ email: "ada@example.com", unsubscribed: false });
    expect(await fake(200, on).client.find("ada@example.com")).toEqual({
      unsubscribed: false,
      beta: false,
    });
    const off = JSON.stringify({
      email: "ada@example.com",
      unsubscribed: true,
      properties: { [BETA_PROPERTY]: { value: "yes", type: "string" } },
    });
    expect(await fake(200, off).client.find("ada@example.com")).toEqual({
      unsubscribed: true,
      beta: true,
    });
  });

  it.each([
    ["creates the property first when Resend does not have it", [], true],
    ["sets the property Resend has already", [{ key: BETA_PROPERTY }], false],
  ])("marks a contact for the beta: %s", async (_, properties, creates) => {
    const { calls, client } = fake(200, (url) =>
      url.includes("/contact-properties?") ? JSON.stringify({ data: properties }) : "{}",
    );
    await client.markBeta("ada@example.com");
    const writes = calls.filter((call) => call.method !== "GET");
    expect(writes.map(({ url, method, body }) => ({ url, method, body }))).toEqual([
      ...(creates
        ? [
            {
              url: "https://api.resend.com/contact-properties",
              method: "POST",
              body: { key: BETA_PROPERTY, type: "string", fallback_value: "no" },
            },
          ]
        : []),
      {
        url: "https://api.resend.com/contacts/ada%40example.com",
        method: "PATCH",
        body: { properties: { [BETA_PROPERTY]: "yes" } },
      },
    ]);
  });

  it("puts a contact back on the list with a PATCH", async () => {
    const { calls, client } = fake(200);
    await client.resubscribe("ada@example.com");
    expect(calls).toEqual([
      {
        url: "https://api.resend.com/audiences/aud%201/contacts/ada%40example.com",
        method: "PATCH",
        body: { unsubscribed: false },
        auth: `Bearer ${KEY}`,
      },
    ]);
  });

  it("fails with the status, never the key", async () => {
    const error: unknown = await fake(500)
      .client.send({ to: "a@example.com", subject: "s", text: "t", html: "h" })
      .catch((caught: unknown) => caught);
    expect(String(error)).toContain("HTTP 500");
    expect(String(error)).not.toContain(KEY);
  });
});
