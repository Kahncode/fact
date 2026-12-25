// Sign in: the login pages and what comes before the app (web/src/routes/login.tsx, login-email.tsx), the page that is
// not there (components/not-found.tsx) and GitHub's return (routes/github-installed.tsx).
(() => {
  /** A `Callout` as the app draws it: its icon and text in one growing group, then its actions. */
  const note = (tone, name, html, action = "") => `<div class="fx-callout ${tone}" role="${tone === "error" ? "alert" : "status"}"><span class="grow">${icon(name)}<span>${html}</span></span>${action}</div>`;
  /** `GitHubMark`: GitHub's own mark, filled, at 16 px (components/icons.tsx). */
  const GITHUB = `<svg class="fx-ghmark" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0 0 16 8c0-4.42-3.58-8-8-8Z"/></svg>`;
  const gitHub = (working = false) =>
    `<button class="fx-btn default"${working ? " disabled" : ""}>${working ? `<svg class="fx-icon fx-spin" aria-hidden="true"><use href="#i-spin"/></svg>` : GITHUB}Continue with GitHub</button>`;
  const head = `<div class="brand">${pencil("logomark")}<h1 style="font-size:30px;line-height:36px">Sign in</h1></div>`;
  const column = (html) => `<main class="fx-login">${head}${html}</main>`;
  const alert = (html, action = "") => note("error", "failed", html, action);

  const NOT_INVITED = alert(
    `<b style="font-weight:500">This GitHub account is not invited.</b><br>fact is in private beta. If you were invited, sign in with the GitHub account whose primary email received the invitation.`,
    btn("Keep me posted", { size: "sm", icon: "mail" }),
  );
  const LOGIN = {
    "Sign in": () => gitHub(),
    "Signing in": () => gitHub(true),
    "Not invited": () => gitHub() + NOT_INVITED,
    "Came by an email link": () => gitHub() + alert("Sign in with GitHub to continue. fact doesn't accept sign-in links sent by email."),
    "API refused": () => gitHub() + alert("Could not sign in: the API answered 502."),
    "API out of reach": () => gitHub() + alert("Could not sign in: the API is out of reach."),
    "Local factory": () =>
      `<p class="cap" style="font-size:14px;line-height:20px">Open the one-time sign-in link <code>fact dev</code> prints at each start. Each link signs in once: after signing out, restart <code>fact dev</code> for a new one.</p>`,
  };
  const login = (state) => column(LOGIN[state]());

  screen({
    id: "login",
    area: "Sign in and onboarding",
    name: "Sign in",
    frame: "bare",
    note: "Where a signed-out browser lands. People sign in with GitHub and nothing else; a refusal says why and what to do.",
    states: Object.keys(LOGIN),
    desktop: login,
    phone: login,
  });

  // `/admin/login`: GitHub, then a sign-in link by email for a factory admin (login-email.tsx)
  const emailForm = ({ value = "", working = false } = {}) =>
    `<div class="stack" style="gap:8px">${field("", { label: "Email", value: value || undefined })}${btn("Email a sign-in link", { icon: "mail", pending: working })}</div>`;
  const withEmail = (form, after = "") => `<div class="stack" style="gap:16px">${gitHub(form.working)}${emailForm(form)}</div>${after}`;
  const ADMIN = {
    "Sign in": () => withEmail({}),
    "Sending the link": () => withEmail({ value: "ada@example.com", working: true }),
    "Link sent": () => `<p>We sent a sign-in link to ada@example.com. Open it in this browser.</p>`,
    "Account refused": () => withEmail({ value: "someone@example.com" }, alert("This account cannot sign in to this factory.")),
    "Link used or too old": () => withEmail({}, alert("This sign-in link was used already or is too old. Ask for a new one.")),
  };
  const adminLogin = (state) => column(ADMIN[state]());

  screen({
    id: "login-admin",
    area: "Sign in and onboarding",
    name: "Sign in: factory admins",
    frame: "bare",
    note: "/admin/login: the same page with a sign-in link by email under GitHub, so whoever runs the factory gets in when GitHub sign-in is broken.",
    states: Object.keys(ADMIN),
    desktop: adminLogin,
    phone: adminLogin,
  });

  const nowhere = () => page(`${pageHead("Not found")}${empty("signpost", "There is no page here", "Wrong turn?", "page")}`, "narrow");
  screen({
    id: "not-found",
    area: "Sign in and onboarding",
    name: "Not found",
    frame: "plain",
    note: "A URL with nothing behind it, or a page the viewer may not open (Admin, for anyone but a factory admin): the same answer, so it says nothing of what is there.",
    states: ["No page here"],
    desktop: nowhere,
    phone: () => `<h2 style="font-size:24px;line-height:32px">Not found</h2>${empty("signpost", "There is no page here", "Wrong turn?", "page")}`,
    narrow: () => ({ title: "Not found" }),
  });

  // `/github/installed` shows nothing: it goes at once to where the install link was, or Home
  const away = () =>
    `<div class="fx-login" style="align-items:center;text-align:center"><p class="cap">This page shows nothing. Back from GitHub, it goes at once to the page the install link was on, or Home after a change made on GitHub.</p><div class="row">${btn("New project", { to: ["new-project"] })}${btn("Home", { to: ["home"] })}</div></div>`;
  screen({
    id: "github-installed",
    area: "Sign in and onboarding",
    name: "Back from GitHub",
    frame: "bare",
    note: "/github/installed, the GitHub App's Setup URL: where GitHub sends a person after an install or a change of the App's repositories. It reads the repositories again and leaves.",
    states: ["Going back"],
    desktop: away,
    phone: away,
  });
})();
