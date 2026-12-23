// Draws the master mockup: the menu of screens, the toolbar (states, view, theme) and the stage.
// The address is mockups.html#<screen>/<state>, so a link, an issue or a PR can point at one exact state.

const $ = (selector) => document.querySelector(selector);
const remembered = (key, fallback) => {
  try {
    return localStorage.getItem(`fact-mockup-${key}`) || fallback;
  } catch {
    return fallback;
  }
};
const remember = (key, value) => {
  try {
    localStorage.setItem(`fact-mockup-${key}`, value);
  } catch {
    // a page opened from the disk may have no storage: the choice lasts until the page is closed
  }
};

const view = { layout: remembered("layout", "both"), theme: remembered("theme", "light"), all: false };

function route() {
  const [id, stateSlug] = decodeURIComponent(location.hash.slice(1)).split("/");
  const current = SCREENS.find((s) => s.id === id) || SCREENS[0];
  const state = current.states.find((s) => slug(s) === stateSlug) || current.states[0];
  return { current, state };
}

function drawMenu(current) {
  const groups = AREAS.map((area) => {
    const items = SCREENS.filter((s) => s.area === area);
    if (!items.length) return "";
    const links = items.map((s) => `<a href="#${s.id}"${s === current ? ' aria-current="page"' : ""}>${s.name}<span>${s.states.length}</span></a>`);
    return `<div><h5>${area}</h5>${links.join("")}</div>`;
  });
  $("#mk-menu").innerHTML = groups.join("");
}

function drawToolbar(current, state) {
  const states = current.states.map((s) => `<button value="${slug(s)}" aria-pressed="${!view.all && s === state}">${s}</button>`);
  if (current.states.length > 1) states.push(`<button value="*" aria-pressed="${view.all}">All states</button>`);
  $("#mk-states").innerHTML = states.join("");
  $("#mk-states").hidden = current.states.length < 2;
  for (const [group, value] of [["#mk-layout", view.layout], ["#mk-theme", view.theme]])
    document.querySelectorAll(`${group} button`).forEach((b) => b.setAttribute("aria-pressed", String(b.value === value)));
  $("#mk-name").textContent = current.name;
  $("#mk-note").innerHTML = current.note || "";
}

function frames(current, state) {
  const desk = view.layout !== "phone" ? desktopFrame(current, state) : "";
  const phone = view.layout !== "desktop" ? phoneFrame(current, state) : "";
  return `<div class="mk-frames mk-${view.layout}">${desk}${phone}</div>`;
}

function draw() {
  const { current, state } = route();
  document.documentElement.dataset.theme = view.theme;
  drawMenu(current);
  drawToolbar(current, state);
  const shown = view.all ? current.states : [state];
  const stage = $("#mk-stage");
  stage.innerHTML = shown.map((s) => (view.all ? `<h2 class="mk-state">${s}</h2>` : "") + frames(current, s)).join("");
  drawPencils(stage);
  if (current.ready) shown.forEach((s) => current.ready(stage, s));
}

function onClick(event) {
  const target = event.target.closest("[data-go]");
  if (target) {
    event.preventDefault();
    view.all = false;
    location.hash = target.dataset.go;
    return;
  }
  const state = event.target.closest("#mk-states button");
  if (state) {
    view.all = state.value === "*";
    if (!view.all) location.hash = `${route().current.id}/${state.value}`;
    draw();
    return;
  }
  const choice = event.target.closest("#mk-layout button, #mk-theme button");
  if (choice) {
    const key = choice.parentElement.id === "mk-layout" ? "layout" : "theme";
    view[key] = choice.value;
    remember(key, choice.value);
    draw();
    return;
  }
  const segment = event.target.closest("#mk-stage .fx-seg button");
  if (segment) segment.parentElement.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === segment)));
  if (event.target.closest('#mk-stage a[href="#"]')) event.preventDefault();
}

document.body.insertAdjacentHTML("afterbegin", sprite());
document.addEventListener("click", onClick);
window.addEventListener("hashchange", () => {
  view.all = false;
  draw();
});
draw();
