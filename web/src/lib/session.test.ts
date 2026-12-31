import { HttpResponse } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { afterLogin, returnedError } from "@/lib/session";
import { http, server } from "@/test/server";

/** A fresh session module (its confirmation is module state), and a count of the session checks it sends. */
async function freshSession(answer: () => Response) {
  vi.resetModules();
  const asked = { count: 0 };
  server.use(
    http.get("/api/v1/auth/session", () => {
      asked.count += 1;
      return answer();
    }),
  );
  return { session: await import("@/lib/session"), asked };
}

describe("checking the session on each navigation", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("asks the API once while a confirmed session is fresh, and again after", async () => {
    const { session, asked } = await freshSession(() => HttpResponse.json({ auth_class: "user" }));
    expect(await session.signedIn()).toBe(true);
    expect(await session.signedIn()).toBe(true);
    expect(asked.count).toBe(1);
    vi.advanceTimersByTime(session.SESSION_FRESH_MS);
    expect(await session.signedIn()).toBe(true);
    expect(asked.count).toBe(2);
  });

  it("asks again once any call is refused as signed out", async () => {
    const { session, asked } = await freshSession(() => HttpResponse.json({ auth_class: "user" }));
    await session.signedIn();
    server.use(http.get("/api/v1/projects", () => new HttpResponse(null, { status: 401 })));
    const { api } = await import("@/api/client");
    await api.GET("/api/v1/projects");
    await session.signedIn();
    expect(asked.count).toBe(2);
  });

  it("does not take an API out of reach for a sign-out", async () => {
    const { session } = await freshSession(() => HttpResponse.error());
    expect(await session.signedIn()).toBe(true);
  });

  it("is signed out when the API says so", async () => {
    const { session, asked } = await freshSession(() => new HttpResponse(null, { status: 401 }));
    expect(await session.signedIn()).toBe(false);
    expect(await session.signedIn()).toBe(false);
    expect(asked.count).toBe(2);
  });
});

it("forgets what another person typed in this tab, and keeps the person's own", async () => {
  const person = { id: 1 };
  const { session } = await freshSession(() =>
    HttpResponse.json({ auth_class: "user", user_id: person.id }),
  );
  await session.signedIn();
  sessionStorage.setItem("fact:unsent:acme:new", "A new idea");
  const signInAgain = async () => {
    vi.resetModules();
    await (await import("@/lib/session")).signedIn();
  };
  await signInAgain();
  expect(sessionStorage.getItem("fact:unsent:acme:new")).toBe("A new idea");
  person.id = 2;
  await signInAgain();
  expect(sessionStorage.getItem("fact:unsent:acme:new")).toBeNull();
});

describe("an error Supabase sends back", () => {
  it("is read from the query or the fragment", () => {
    const description = "Unable to exchange external code";
    const query = `?error=server_error&error_description=${encodeURIComponent(description)}`;
    expect(returnedError({ search: query, hash: "" })).toEqual({ message: description });
    expect(returnedError({ search: "?redirect=%2F", hash: `#${query.slice(1)}` })).toEqual({
      message: description,
    });
    expect(returnedError({ search: "?redirect=%2F", hash: "" })).toBeUndefined();
  });

  it.each([
    ["signup_disabled", "not_invited"], // sign-ups are off: nobody invited this GitHub account
    ["otp_expired", "email_link_expired"], // a link in an email, used or too old
  ])("coded %s is %s", (code, expected) => {
    const hash = `#error=access_denied&error_code=${code}&error_description=Refused`;
    expect(returnedError({ search: "", hash })).toBe(expected);
  });
});

describe("exchanging Supabase's token for the session", () => {
  it.each([
    [204, "started"],
    [403, "needs_github"],
    [500, 500],
  ])("an API answering %i gives %s", async (status, expected) => {
    server.use(http.untyped.post("/api/v1/auth/session", () => new Response(null, { status })));
    const { startSession } = await import("@/lib/session");
    expect(await startSession("token")).toBe(expected);
  });
});

describe("the login page's way back", () => {
  it("returns to a path on this origin, never to another site", () => {
    expect(afterLogin("/projects/demo/runs?status=failed")).toBe(
      "/projects/demo/runs?status=failed",
    );
    for (const elsewhere of [
      undefined,
      "",
      "https://evil.example/",
      "//evil.example/x",
      "/\\evil.example",
      "demo",
    ]) {
      expect(afterLogin(elsewhere)).toBe("/");
    }
  });
});
