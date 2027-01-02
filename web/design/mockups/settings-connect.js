// Settings: Connect a runner (web/src/components/runners/connect-runner.tsx and its steps), open in a pool card: where
// it runs, what the machine needs (per OS, or a server's sudo block), the command with its new token, then the wait for
// the runner, which turns into Connected. On a local factory (`fact dev`, local-steps.tsx): the command and the wait
// alone. Onboarding shows the same panel without Close.
(() => {
  const P = SETTINGS_PARTS;
  const KEY = `${DATA.project}/docker`;
  const SHA = "85c997cc2f6e9d04b1a7c3e58f0d6a2b9c4e1f73";
  const TOKEN = "fact_pool_example-token-shown-once";
  const INSTALL = `uv tool install "fact-cli @ git+https://github.com/Kahncode/fact@${SHA}#subdirectory=cli"`;
  const join = (type = "") => `fact runner join --api https://app.sofact.dev --pool ${KEY} --token ${TOKEN}${type}`;
  const LOCAL_JOIN = `uv run fact runner join --dev --pool ${KEY} --token ${TOKEN}`;
  const UV = { Windows: 'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"', macOS: "curl -LsSf https://astral.sh/uv/install.sh | sh", Linux: "curl -LsSf https://astral.sh/uv/install.sh | sh" };
  const WHERE = [
    ["My computer", "Windows, macOS or Linux, under your own account. It starts when you sign in."],
    ["A Linux server", "A cloud VM or a dedicated machine. The runner gets an account of its own and starts at boot."],
    ["A machine already running a fact runner", "Add this pool to the runner, which takes it within seconds."],
  ];

  const requirements = (os) =>
    `${contentTabs(["Windows", "macOS", "Linux"], os)}<ul aria-label="Requirements"><li>${P.link("git")}</li><li>uv, which installs the runner:</li></ul>${P.copyBox(UV[os], "the uv install")}<p class="fx-help">Then open a new terminal, so it finds them.</p>`;

  // The rootless Docker steps, word for word those of core/src/fact/core/rootless_docker/ (web/src/mockups.test.ts)
  const SERVER_SETUP = String.raw`# git, git LFS, and what Docker needs to run without root: user id mapping (uidmap) and a session bus for its service
sudo apt-get update &&
sudo apt-get install -y curl git git-lfs uidmap dbus-user-session &&

# Docker, if missing, with its official installer, and its parts for running as an ordinary account
{ command -v docker >/dev/null || curl -fsSL https://get.docker.com | sudo sh; } &&
sudo apt-get install -y docker-ce-rootless-extras &&

# Ubuntu 24.04 and later only: lets Docker isolate containers without root, which the system blocks by default
{ [ "$(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns 2>/dev/null)" != 1 ] || {
  printf 'abi <abi/4.0>,\ninclude <tunables/global>\n"/usr/bin/rootlesskit" flags=(unconfined) {\n  userns,\n  include if exists <local/usr.bin.rootlesskit>\n}\n' |
  sudo tee /etc/apparmor.d/usr.bin.rootlesskit >/dev/null && sudo systemctl restart apparmor; }; } &&

# The runner's account, if missing: no password, no admin rights
{ id fact >/dev/null 2>&1 || sudo useradd --create-home --shell /bin/bash fact; } &&

# Checks that the account can map the user ids a container needs: useradd gives it a range of them
{ grep -q '^fact:' /etc/subuid || { echo 'fact has no range of user ids in /etc/subuid' >&2; false; }; } &&

# Keeps its services running from boot, with nobody signed in
sudo loginctl enable-linger fact`;
  const ACCOUNT_SETUP = String.raw`# sudo opens no login session, so tell Docker where the account's runtime folder is
export XDG_RUNTIME_DIR=/run/user/$(id -u) &&

# Starts a Docker of the account's own, now and from boot, and makes it the one its docker commands reach
dockerd-rootless-setuptool.sh install &&

# Checks that Docker now runs without root
docker info --format '{{.SecurityOptions}}' | grep -q rootless`;

  const prepare = (account, bad) => {
    const help = bad ? "Use an account of its own, not root." : undefined;
    return `<p>You run two blocks: the first, with <code>sudo</code>, installs Docker's rootless parts and makes an account for the runner; the second, as that account, starts a Docker of its own, which cannot touch anything outside the account. The steps come from Docker's own guide, ${P.link("Rootless mode")}.</p><p>Sign in to the server with your own account, one that can use <code>sudo</code>. Only this step needs admin rights.</p><div style="max-width:240px">${field("", { label: "Account for the runner", value: account, mono: true, error: bad, help })}</div><p>Then run this. It asks for your password, skips what is already there, and is safe to run again:</p>${P.copyBox(SERVER_SETUP, "the server setup")}<p class="fx-help">For Debian 12 and Ubuntu 22.04, or later. On another distribution, install those packages with the server's package manager instead of the <code>apt-get</code> lines.</p><p class="fx-help">Everything on the server still shares one kernel, memory, CPU and disk. Only a server or virtual machine of its own isolates the runner from those.</p>`;
  };

  /** Step 3: whose shell, the runner's name, the command (or the token being made, or its error), what the terminal asks. */
  function command(where, o) {
    const before = {
      "A Linux server": `<p>Switch to the runner's account. If sudo asks for a password, it is yours:</p>${P.copyBox("sudo -iu fact", "the account switch")}<p>Then, in that shell, start its Docker, install the runner and join this pool:</p>`,
      "A machine already running a fact runner": "<p>Run it on that machine, signed in as the account the runner uses.</p>",
      Local: "<p>Run it in your checkout of fact, on this machine.</p>",
    }[where] ?? "";
    const server = `${ACCOUNT_SETUP} &&\n\n# Installs uv, if missing, then the runner, and joins this pool\n{ [[ ":$PATH:" == *":$HOME/.local/bin:"* ]] || export PATH="$HOME/.local/bin:$PATH"; } &&\n{ command -v uv >/dev/null || ${UV.Linux}; } &&\n${INSTALL} &&\n${join()}`;
    const text = { "A Linux server": server, "A machine already running a fact runner": join(), Local: LOCAL_JOIN }[where] ?? `${INSTALL}\n${join()}`;
    const replaced = o.replaces ? "<p>This command has a new token. The one made before no longer works.</p>" : "";
    const name = `<div style="max-width:240px">${field("", { label: "Name this runner", value: o.replaces ? "Runner 6" : "Runner 3", disabled: o.token === "making" })}</div>`;
    const box = o.token === "making" ? loading("Making the token…") : o.token === "error" ? errorBox("Could not make the token: the API did not answer.") : P.copyBox(text, "the command");
    const secrets = where === "Local" ? "Secrets stay in that checkout's <code>.env</code>." : "Secrets stay on the machine; fact never sees them.";
    return `${before}${replaced}${name}${box}<p class="fx-help">The token is shown once, joins this pool only and works on one machine. Remove the runner here any time.</p><p>It then asks the rest in the terminal: Docker or not, how many tasks at once, the harnesses and how each signs in. ${secrets}</p>`;
  }

  function waiting(where, o) {
    if (o.connected) {
      const connected = callout("success", "passed", "Connected: <code>build-01</code>, 4 slots.");
      if (o.load === "loading") return `${connected}<p class="fx-waitline" role="status"><span class="ring" aria-hidden="true"></span>Loading the project on it. Building a sandbox image takes a few minutes.</p>`;
      if (o.load === "failed") return `${connected}${callout("error", "failed", `Could not get the ${DATA.project} project running, trying again shortly: docker build failed: no space left on device`)}`;
      return connected;
    }
    const server = where === "A Linux server";
    const local = where === "Local";
    const items = [
      local ? "Check that <code>uv run fact dev</code> is running in that checkout: the output says what the runner waits for." : `Run <code>fact runner status</code>${server ? " as <code>fact</code>" : ""}: it says whether the runner is running and what it misses. <code>fact runner start</code> starts it.`,
      ...(server ? ["<code>fact runner status</code> says there is no systemd user session: type <code>exit</code> to go back to your own account, run the server setup again, then the two commands after it."] : []),
      `Run <code>docker ps</code>. If it fails, ${server ? "the Docker of <code>fact</code> is not running: type <code>exit</code> to go back to your own account, run the server setup again, then the two commands after it." : "start Docker."}`,
    ];
    return `<p class="fx-waitline" role="status"><span class="ring" aria-hidden="true"></span>Waiting for your runner to connect. ${local ? "It takes a few seconds once the command is done." : "It takes about a minute once the commands are done."}</p><details class="fx-trouble"${o.trouble ? " open" : ""}><summary>Troubleshooting</summary><ul>${items.map((i) => `<li>${i}</li>`).join("")}</ul></details>`;
  }

  /** The panel. o: where, os, account, bad (account refused), token (making, error), replaces, connected, trouble. */
  function connectPanel(o = {}) {
    const where = o.where ?? "My computer";
    const list = where === "Local" ? [] : [["", P.radioCards("Where will it run?", WHERE, where)]];
    if (where === "A Linux server") list.push(["Prepare the server", prepare(o.account ?? "fact", o.bad)]);
    else if (where === "My computer") list.push(["Install what it needs", requirements(o.os ?? "macOS")]);
    list.push([["A machine already running a fact runner", "Local"].includes(where) ? "Join this pool" : "Install the runner", command(where, o)]);
    list.push([o.connected ? "Your runner is connected" : "Waiting for your runner", waiting(where, o)]);
    const top = `<div class="row" style="justify-content:space-between;align-items:flex-start;flex-wrap:nowrap"><h2 style="font-size:18px;line-height:28px">Connect a runner to <span style="font-family:var(--font-mono);font-size:16px">${DATA.project} / docker</span></h2>${btn("", { variant: "ghost", size: "icon-sm", icon: "close", aria: "Close" })}</div>`;
    return `<div class="fx-surface stack" style="gap:16px" role="region" aria-label="Connect a runner">${top}${o.load === "steps" ? loading("Loading the steps…") : P.steps(list)}</div>`;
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
    "Connected, loading the project": { where: "A Linux server", connected: true, load: "loading" },
    "Connected, load failed": { where: "A Linux server", connected: true, load: "failed" },
    "Replacing a token": { replaces: true },
    "Loading the steps": { load: "steps" },
    "Local factory": { where: "Local" },
    "Local factory, troubleshooting": { where: "Local", trouble: true },
    "Local factory, connected": { where: "Local", connected: true },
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
    note: "From a bare machine to a connected runner: where it runs decides the commands, each to copy in order, each saying whose account runs it. The terminal asks the rest; secrets stay on the machine. On a local factory, run by fact dev, one command joins the pool to its own runner.",
    states: Object.keys(STATES),
    desktop: (state) => draw(state, false),
    phone: (state) => draw(state, true),
  });
})();
