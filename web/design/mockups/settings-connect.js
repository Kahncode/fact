// Settings: Connect a runner (web/src/components/runners/connect-runner.tsx and its steps), open in a pool card: where
// it runs, what the machine needs (per OS, or a server's sudo block), the command with its new token, then the wait for
// the runner, which turns into Connected. Onboarding shows the same panel without Close.
(() => {
  const P = SETTINGS_PARTS;
  const KEY = `${DATA.project}/docker`;
  const SHA = "85c997cc2f6e9d04b1a7c3e58f0d6a2b9c4e1f73";
  const TOKEN = "fact_pool_example-token-shown-once";
  const INSTALL = `uv tool install "fact-cli @ git+https://github.com/Kahncode/fact@${SHA}#subdirectory=cli"`;
  const join = (type = "") => `fact runner join --api https://app.sofact.dev --pool ${KEY} --token ${TOKEN}${type}`;
  const UV = { Windows: 'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"', macOS: "curl -LsSf https://astral.sh/uv/install.sh | sh", Linux: "curl -LsSf https://astral.sh/uv/install.sh | sh" };
  const WHERE = [
    ["My computer", "Windows, macOS or Linux, under your own account. It starts when you sign in."],
    ["A Linux server", "A cloud VM or a dedicated machine. The runner gets an account of its own and starts at boot."],
    ["A machine already running a fact runner", "Add this pool to its runner, which takes it within seconds."],
  ];

  const requirements = (os) =>
    `${contentTabs(["Windows", "macOS", "Linux"], os)}<ul aria-label="Requirements"><li>${P.link("git")}</li><li>uv, which installs the runner:</li></ul>${P.copyBox(UV[os], "the uv install")}<p class="fx-help">Then open a new terminal, so it finds them.</p>`;

  const prepare = (account, bad) => {
    const block = [
      "# git, git LFS and Docker, if missing",
      "sudo apt-get update &&",
      "sudo apt-get install -y curl git git-lfs &&",
      "{ command -v docker >/dev/null || curl -fsSL https://get.docker.com | sudo sh; } &&",
      "",
      "# The runner's account, if missing: no password, no admin rights",
      "{ id fact >/dev/null 2>&1 || sudo useradd --create-home --shell /bin/bash fact; } &&",
      "sudo usermod -aG docker fact &&",
      "",
      "# Keep its services running from boot, with nobody signed in",
      "sudo loginctl enable-linger fact",
    ].join("\n");
    const help = bad ? "Use an account of its own, not root." : undefined;
    return `<p>Sign in to the server with your own account, one that can use <code>sudo</code>. Only this step needs admin rights.</p><div style="max-width:240px">${field("", { label: "Account for the runner", value: account, mono: true, error: bad, help })}</div><p>Then run this. It asks for your password, skips what is already there, and is safe to run again:</p>${P.copyBox(block, "the server setup")}<p class="fx-help">For Debian and Ubuntu. On another distribution, install those packages with its package manager instead of the <code>apt-get</code> line. Docker access is as powerful as root, so use a server that holds nothing else you care about.</p>`;
  };

  /** Step 3: whose shell, the runner's name, the command (or the token being made, or its error), what the terminal asks. */
  function command(where, o) {
    const before = {
      "A Linux server": `<p>Switch to the runner's account. If sudo asks for a password, it is yours:</p>${P.copyBox("sudo -iu fact", "the account switch")}<p>Then, in that shell, install the runner and join this pool:</p>`,
      "A machine already running a fact runner": "<p>Run it on that machine, signed in as the account its runner uses.</p>",
    }[where] ?? "";
    const server = `{ [[ ":$PATH:" == *":$HOME/.local/bin:"* ]] || export PATH="$HOME/.local/bin:$PATH"; } &&\n{ command -v uv >/dev/null || ${UV.Linux}; } &&\n${INSTALL} &&\n${join()}`;
    const text = { "A Linux server": server, "A machine already running a fact runner": join() }[where] ?? `${INSTALL}\n${join()}`;
    const replaced = o.replaces ? "<p>This command has a new token. The one made before no longer works.</p>" : "";
    const name = `<div style="max-width:240px">${field("", { label: "Name this runner", value: o.replaces ? "Runner 6" : "Runner 3", disabled: o.token === "making" })}</div>`;
    const box = o.token === "making" ? loading("Making the token…") : o.token === "error" ? errorBox("Could not make the token: the API did not answer.") : P.copyBox(text, "the command");
    return `${before}${replaced}${name}${box}<p class="fx-help">The token is shown once, joins this pool only and works on one machine. Remove the runner here any time.</p><p>It then asks the rest in the terminal: Docker or not, how many tasks at once, the harnesses and how each signs in. Secrets stay on the machine; fact never sees them.</p>`;
  }

  function waiting(where, o) {
    if (o.connected) return callout("success", "passed", "Connected: <code>build-01</code>, 4 slots.");
    const server = where === "A Linux server";
    const items = [
      `Run <code>fact runner status</code>${server ? " as <code>fact</code>" : ""}: it says whether the runner is running and what it misses. <code>fact runner start</code> starts it.`,
      ...(server ? ["It says there is no systemd user session: type <code>exit</code> to go back to your own account, run the server setup again, then the two commands after it."] : []),
      `Run <code>docker ps</code>. If it fails, ${server ? "<code>fact</code> has no access to Docker yet: run the server setup again, then restart the server." : "start Docker."}`,
    ];
    return `<p class="fx-waitline" role="status"><span class="ring" aria-hidden="true"></span>Waiting for your runner to connect. It takes about a minute once the commands are done.</p><details class="fx-trouble"${o.trouble ? " open" : ""}><summary>Troubleshooting</summary><ul>${items.map((i) => `<li>${i}</li>`).join("")}</ul></details>`;
  }

  /** The panel. o: where, os, account, bad (account refused), token (making, error), replaces, connected, trouble. */
  function connectPanel(o = {}) {
    const where = o.where ?? "My computer";
    const list = [["", P.radioCards("Where will it run?", WHERE, where)]];
    if (where === "A Linux server") list.push(["Prepare the server", prepare(o.account ?? "fact", o.bad)]);
    else if (where === "My computer") list.push(["Install what it needs", requirements(o.os ?? "macOS")]);
    list.push([where === "A machine already running a fact runner" ? "Join this pool" : "Install the runner", command(where, o)]);
    list.push([o.connected ? "Your runner is connected" : "Waiting for your runner", waiting(where, o)]);
    const top = `<div class="row" style="justify-content:space-between;align-items:flex-start;flex-wrap:nowrap"><h2 style="font-size:18px;line-height:28px">Connect a runner to <span style="font-family:var(--font-mono);font-size:16px">${DATA.project} / docker</span></h2>${btn("", { variant: "ghost", size: "icon-sm", icon: "close", aria: "Close" })}</div>`;
    return `<div class="fx-surface stack" style="gap:16px" role="region" aria-label="Connect a runner">${top}${P.steps(list)}</div>`;
  }
  P.connectPanel = connectPanel;

  const STATES = {
    "My computer": {},
    "My computer, Windows": { os: "Windows" },
    "My computer, Linux": { os: "Linux" },
    "A Linux server": { where: "A Linux server" },
    "Account refused": { where: "A Linux server", account: "root", bad: true },
    "A machine with a runner": { where: "A machine already running a fact runner" },
    "Making the token": { token: "making" },
    "Token error": { token: "error" },
    Troubleshooting: { where: "A Linux server", trouble: true },
    Connected: { where: "A Linux server", connected: true },
    "Replacing a token": { replaces: true },
  };

  const draw = (state, n) => {
    const o = STATES[state];
    const keys = o.connected ? ["mbp", "build"] : ["mbp"];
    const cardHtml = P.poolCard("docker", { keys, token: o.replaces, panel: connectPanel(o) }, n);
    return P.wrap(P.head(P.headActions(), n) + P.runnersSection(cardHtml), n);
  };

  screen({
    id: "settings-connect",
    area: "Settings",
    name: "Settings: Connect a runner",
    tab: "Settings",
    note: "From a bare machine to a connected runner: where it runs decides the commands, each to copy in order, each saying whose account runs it. The terminal asks the rest; secrets stay on the machine.",
    states: Object.keys(STATES),
    desktop: (state) => draw(state, false),
    phone: (state) => draw(state, true),
  });
})();
