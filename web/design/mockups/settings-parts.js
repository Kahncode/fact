// Settings' shared parts, for settings.js and settings-*.js: a section with its pencil, read-only fields, the page's
// header actions, the Danger zone's frame and rows, Connect a runner's steps, radio cards and copy boxes
// (web/src/components/settings/, runners/). Each takes `n`, true in the narrow layout, where rows stack.
const SETTINGS_PARTS = (() => {
  const FILE = ".fact/project.yaml";

  /** A section's pencil: the file on GitHub at the section's lines. */
  const pen = (path = FILE) => `<button class="fx-btn ghost icon-xs" aria-label="View ${path} on GitHub at this section" title="${path}">${icon("edit")}</button>`;
  /** A settings section: its h2 and pencil, then its content in one card. */
  const section = (title, body, action = pen()) => `<section class="fx-set-section"><div class="fx-set-h"><h2>${title}</h2>${action}</div>${card(body)}</section>`;
  const fields = (pairs, n) => `<dl class="fx-fields ${n ? "narrow" : ""}">${pairs.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`;
  const codeList = (items) => `<ul class="fx-codelist">${items.map((i) => `<li><code>${i}</code></li>`).join("")}</ul>`;
  const line = (html) => `<p class="fx-set-line">${html}</p>`;
  const link = (text, ext = true) => `<a class="fx-set-link" href="#">${text}${ext ? icon("external") : ""}</a>`;
  const unset = muted("—");

  /** A tooltip shown open under what it explains (a disabled button's reason). */
  const tipped = (html, text, side = "right") =>
    `<span style="position:relative;display:inline-flex">${html}<span class="fx-tip" style="position:absolute;top:calc(100% + 6px);${side}:0;width:288px;z-index:5">${text}</span></span>`;

  const AI_EDIT_ADMINS = "AI edit is for the project's admins: it changes .fact/, which runs on the factory.";
  /** The header's actions: Edit on GitHub, the project's one edit while there is one, AI edit. */
  function headActions({ edit, pending = false, member = false } = {}) {
    const github = btn("Edit on GitHub", { size: "sm", after: "external", aria: `Edit ${FILE} on GitHub` });
    const current = { review: `<a class="fx-set-link" href="#">${icon("pr")}Edit in review: PR #12</a>`, draft: `<a class="fx-set-link" href="#"${go("chat")}>Draft edit</a>` }[edit] ?? "";
    const ai = btn("AI edit", { variant: "default", size: "sm", icon: "ai", pending, disabled: member, to: member ? undefined : ["chat"] });
    return github + current + (member ? tipped(ai, AI_EDIT_ADMINS) : ai);
  }
  /** The page's title and actions: `pageHead` wide; a heading over a wrapping row on a phone. */
  const head = (actions, n, sub = "") =>
    n
      ? `<div class="stack" style="gap:12px"><h2 style="font-size:24px;line-height:32px">Settings</h2>${sub}<div class="row" style="flex-wrap:wrap">${actions}</div></div>`
      : pageHead("Settings", actions, sub);
  /** The page: narrow (896) on a desktop; the phone's main is its own column. */
  const wrap = (html, n) => (n ? html : page(html, "narrow"));

  /** The banner of a paused project, an admin's Resume on it. */
  const pausedBanner = () =>
    callout("attention", "held", `<b>${DATA.project} is paused</b>: no new task starts; runs going on continue.`, btn("Resume", { size: "sm", icon: "start" }));

  /** A Danger zone row: its words, its outlined red button at the right (under them on a phone), then `extra`. */
  const dangerRow = (title, text, button, n, extra = "") =>
    `<div class="fx-danger-group" role="group" aria-label="${title}"><div class="fx-danger-row ${n ? "narrow" : ""}"><div><b>${title}</b><span>${text}</span></div>${button}</div>${extra}</div>`;
  const danger = (rows) => `<section class="fx-danger"><h2>Danger zone</h2>${card(rows)}</section>`;

  /** A command to copy: the sunken box, its copy button floated at its top right. */
  const copyBox = (text, label = "the command") =>
    `<div class="fx-copybox"><button class="fx-btn ghost icon-xs" aria-label="Copy ${label}">${icon("copy")}</button><pre aria-label="${label}">${esc(text)}</pre></div>`;
  /** Numbered steps: [title or "", html]. */
  const steps = (list) =>
    `<ol class="fx-steps">${list.map(([title, html], i) => `<li><span class="n" aria-hidden="true">${i + 1}</span><div class="b">${title ? `<h3>${title}</h3>` : ""}${html}</div></li>`).join("")}</ol>`;
  /** `RadioCards`: a subsection title, one card per option ([title, help]), the chosen one sage. */
  const radioCards = (title, options, chosen) =>
    `<div class="stack" style="gap:8px"><h3>${title}</h3><div class="fx-rcards" role="radiogroup">${options
      .map(([t, help]) => `<label class="fx-rcard ${t === chosen ? "on" : ""}"><input class="fx-radio" type="radio"${t === chosen ? " checked" : ""}><span><b>${t}</b><span class="h">${help}</span></span></label>`)
      .join("")}</div></div>`;

  /** The `factory` sketch's empty state (the kit's `empty` lacks it), with an action under its line. */
  const factoryEmpty = (title, html, action = "") =>
    `<div class="fx-empty"><span class="fx-sketch" aria-hidden="true" style="width:117px;height:140px">${pencil("factory")}</span><p class="t">${title}</p><div class="d stack" style="align-items:center;gap:12px"><span>${html}</span>${action}</div></div>`;

  return { FILE, pen, section, fields, codeList, line, link, unset, tipped, headActions, head, wrap, pausedBanner, dangerRow, danger, copyBox, steps, radioCards, factoryEmpty };
})();
