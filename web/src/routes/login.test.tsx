import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse } from "msw";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { LoginPage } from "@/routes/login";
import { http, server } from "@/test/server";

// The hosted login pages (docs/spec/access.md, Sign-in is GitHub, by invitation): `/login` offers GitHub alone,
// `/admin/login` an email link below it, which creates no account and comes back to the one URL Supabase allows,
// `/login?redirect=<the admin page>`, where a link used already or too old asks for a new one.

const auth = vi.hoisted(() => ({
  getSession: vi.fn(() => Promise.resolve({ data: { session: null } })),
  signInWithOAuth: vi.fn(() => Promise.resolve({ error: null })),
  signInWithOtp: vi.fn(() => Promise.resolve({ error: null })),
  signOut: vi.fn(),
}));
vi.mock("@/lib/supabase", () => ({ supabase: { auth } }));

const ADMIN_BACK = `${window.location.origin}/login?redirect=%2Fadmin%2Fdanger-zone`;

beforeEach(() => {
  server.use(
    http.untyped.get("/api/v1/auth/session", () => new HttpResponse(null, { status: 401 })),
  );
});

afterEach(() => {
  window.history.replaceState(null, "", "/");
  vi.clearAllMocks();
});

/** Open the page and wait for it to have checked the session, its buttons enabled. */
async function open(path: string, page: { admin?: boolean; redirect?: string }) {
  window.history.replaceState(null, "", path);
  render(<LoginPage {...page} onSignedIn={vi.fn()} />);
  const gitHub = await screen.findByRole("button", { name: "Continue with GitHub" });
  await waitFor(() => {
    expect(gitHub).toBeEnabled();
  });
}

test("/login offers GitHub alone", async () => {
  await open("/login", {});
  expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
});

test("/admin/login emails a link that creates no account and comes back to /login with the admin page", async () => {
  await open("/admin/login?redirect=%2Fadmin%2Fdanger-zone", {
    admin: true,
    redirect: "/admin/danger-zone",
  });
  fireEvent.change(screen.getByLabelText("Email"), {
    target: { value: "admin@example.com" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Email a sign-in link" }));

  expect(auth.signInWithOtp).toHaveBeenCalledWith({
    email: "admin@example.com",
    options: { shouldCreateUser: false, emailRedirectTo: ADMIN_BACK },
  });
  expect(await screen.findByText(/We sent a sign-in link to admin@example.com/)).toBeVisible();
});

test("/admin/login signs in with GitHub through /login, and goes to /admin by default", async () => {
  await open("/admin/login", { admin: true });
  fireEvent.click(screen.getByRole("button", { name: "Continue with GitHub" }));

  expect(auth.signInWithOAuth).toHaveBeenCalledWith({
    provider: "github",
    options: { redirectTo: `${window.location.origin}/login?redirect=%2Fadmin` },
  });
});

test.each([
  ["/admin/danger-zone", "This sign-in link was used already or is too old.", true],
  ["/projects", "fact doesn't accept sign-in links sent by email.", false],
])("back to /login?redirect=%s with a used email link", async (redirect, message, emailField) => {
  await open(`/login?redirect=${encodeURIComponent(redirect)}#error_code=otp_expired`, {
    redirect,
  });
  expect(screen.getByRole("alert")).toHaveTextContent(message);
  expect(screen.queryByLabelText("Email") !== null).toBe(emailField);
});
