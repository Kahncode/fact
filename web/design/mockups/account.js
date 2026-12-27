// Account: the person's own pages. API tokens (web/src/routes/api-tokens.tsx, components/account/create-api-token.tsx):
// the list, Create token and the token shown once, Revoke's confirmation, Remove of an expired one.
(() => {
  const TOKENS = [
    { name: "Claude diagnosis", write: false, admin: false, expires: "in 2 months", used: "3 hours ago" },
    { name: "Deploy script", write: true, admin: true, expires: "in 11 months", used: null },
    { name: "Old CI hook", write: true, admin: false, expired: true, used: "2 months ago" },
  ];
  const SECRET = "fact_api_" + "Qm9xV2t4bFpQbHN3cU1xY0dLd0t3a1hNcGJ5U3pGZEg";
  const access = (t) => `${t.write ? "Read and write" : "Read"}${t.admin ? ` <span style="margin-left:8px">${tag("Admin")}</span>` : ""}`;
  const expires = (t) => (t.expired ? chip("queued", "Expired") : t.expires);
  const used = (t) => t.used ?? muted("Never");
  const action = (t) => (t.expired ? btn("Remove", { size: "sm", icon: "close" }) : btn("Revoke", { size: "sm", variant: "destructive", icon: "delete" }));
  const tokenTable = () => table(["Name", "Access", "Expires", "Last used", ""], TOKENS.map((t) => [`<b style="font-weight:500">${t.name}</b>`, access(t), expires(t), used(t), `<div class="row" style="justify-content:flex-end">${action(t)}</div>`]));

  const SUB = `<p class="cap" style="font-size:14px;line-height:20px">A token lets your scripts and agents call fact as you.</p>`;
  const CREATE = btn("Create token", { variant: "default", icon: "add" });
  const EMPTY = empty("folder", "No API tokens yet", "Got a script in mind?", "page");

  /** `RadioCards`: Access, Read or Read and write. */
  const accessCards = (current) => {
    const card = ([title, help]) => `<label class="fx-rcard ${title === current ? "on" : ""}"><input class="fx-radio" type="radio" name="access"${title === current ? " checked" : ""}><span><b>${title}</b><span>${help}</span></span></label>`;
    const options = [["Read", "See what you see. Changes nothing."], ["Read and write", "Also act as you: start runs, answer gates, plan."]];
    return `<div class="stack" style="gap:8px"><h4 style="font:600 14px/20px var(--font-sans)">Access</h4><div class="fx-rcards" role="radiogroup">${options.map(card).join("")}</div></div>`;
  };
  const adminBox = `<label class="fx-opt" style="align-items:flex-start;gap:12px"><input class="fx-check" type="checkbox"><span class="stack" style="gap:2px"><span style="font-weight:500">Admin</span><span class="fx-help">Use your admin rights too.</span></span></label>`;
  const createDialog = ({ admin = true, name = "", error = false } = {}) => {
    const body = [
      field("Claude diagnosis", { label: "Name", value: name || undefined }),
      accessCards("Read"),
      admin ? adminBox : "",
      `<div class="stack" style="gap:4px"><label class="fx-label">Expires after</label>${select("90 days", { size: "", width: 372 })}</div>`,
      error ? actionError("Could not create the token: the API answered 503.") : "",
    ].join("");
    return dialog("Create token", `<div class="stack" style="gap:16px">${body}</div>`, btn("Cancel") + btn("Create token", { variant: "default", icon: "add", disabled: !name }));
  };
  const created = () =>
    dialog(
      "Claude diagnosis",
      `<p style="font-size:14px">Copy the token now. It is shown only once.</p><div class="fx-tokenbox"><code aria-label="The token">${SECRET}</code>${btn("", { variant: "ghost", size: "icon-xs", icon: "copy", aria: "Copy the token" })}</div><p class="fx-help">Send it as ${mono("Authorization: Bearer &lt;token&gt;")}.</p>`,
      btn("Done", { variant: "default", icon: "done" }),
    );
  const revoke = () =>
    dialog(
      "Revoke Claude diagnosis?",
      `<div class="stack" style="gap:8px;font-size:14px"><p>Whatever uses this token stops working at once.</p><p class="cap" style="font-size:14px">What it did stays in fact's history.</p></div>`,
      btn("Cancel") + btn("Revoke token", { variant: "destructive", icon: "delete" }),
    );

  // each state's body, given how the tokens are drawn: a table from 1024 px, a list on a phone
  const BODY = {
    Tokens: (rows) => rows(),
    Empty: () => EMPTY,
    Loading: () => loading("Loading your API tokens…"),
    Error: () => errorBox("Could not load your API tokens: the API did not answer."),
    "Create token": (rows) => rows() + createDialog({ name: "Claude diagnosis" }),
    "Create token, without an admin right": (rows) => rows() + createDialog({ admin: false }),
    "Could not create": (rows) => rows() + createDialog({ name: "Claude diagnosis", error: true }),
    "Token shown once": (rows) => rows() + created(),
    "Revoke asks first": (rows) => rows() + revoke(),
    "Could not revoke": (rows) => actionError("Could not revoke the token: the API answered 503.") + rows(),
  };
  const desktop = (state) => page(`${pageHead("API tokens", CREATE, SUB)}<div class="stack">${BODY[state](tokenTable)}</div>`, "narrow");

  const listFacts = (t) => [t.write ? "Read and write" : "Read", ...(t.admin ? [tag("Admin")] : []), t.expired ? "Expired" : `expires ${t.expires}`, t.used ? `used ${t.used}` : "never used"];
  const tokenList = () => list(TOKENS.map((t) => ({ title: t.name, facts: listFacts(t), end: action(t) })));
  const phone = (state) => `<div class="row" style="justify-content:space-between"><h2 style="font-size:24px;line-height:32px">API tokens</h2>${CREATE}</div>${SUB}${BODY[state](tokenList)}`;

  screen({
    id: "api-tokens",
    area: "Account and admin",
    name: "API tokens",
    frame: "plain",
    note: "A person's own tokens, so a script or an agent can call fact as them. A token is shown once; Revoke asks first, since whatever uses it stops at once.",
    states: Object.keys(BODY),
    desktop,
    phone,
    narrow: () => ({ title: "API tokens" }),
  });
})();
