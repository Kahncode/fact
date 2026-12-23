// Inbox: the opened item (`ItemPane`, item-pane.tsx): what is asked first (its need or notification type, stage, attempt
// and age, its title, its run and PRs, the message, the card), then the task it is about (`TaskContext`). On a wide
// window it is one framed card beside the list; in the narrow layout the same parts are the item's own page.
(() => {
  const { LOOKS, tile, code, TASKS } = INBOX;

  function meta(item) {
    const { pane: p, row: r } = item;
    const at = p.stage ? `<span>· ${p.stage}</span><span>· attempt ${p.attempt}</span>` : "";
    return `<p class="fx-imeta"><span class="who">${tile(r.look, true)}${LOOKS[r.look].label}</span>${at}<span>· ${r.age} ago</span></p>`;
  }

  /** `RunLinks`: the run, where it stands, each PR; on a phone the task's key first, all small on one wrapping line. */
  function links(item, phone) {
    const { pane: p, row: r } = item;
    const parts = [];
    if (phone && r.key) parts.push(`<li>${taskRef(r.key)}</li>`);
    if (p.run) parts.push(`<li><a href="#"${go("run")}>${dot(p.run.status)}Run <span class="m">· ${p.run.text}</span></a></li>`);
    for (const [number, state] of p.prs ?? []) parts.push(`<li>${prRef(number, state)}</li>`);
    if (parts.length === 0) return "";
    return `<ul class="fx-ilinks${phone ? " sm" : ""}" aria-label="Run and pull requests">${parts.join("")}</ul>`;
  }

  /** The task's runs: the task page's table, a list in the narrow layout. */
  function runs(task, phone) {
    if (task.runs.length === 0) return `<p class="cap" style="font-size:14px;line-height:20px">fact has not run this task yet.</p>`;
    if (phone) return list(task.runs.map(([status, id, step, age]) => ({ title: step, facts: [dot(status), mono(id), age], to: ["run"] })));
    const rows = task.runs.map(([status, , step, age, time = "12m", cost = "$0.84"]) => ({ cells: [chip(status, step), age, time, cost], to: ["run"] }));
    return table(["Status", "When", ["Duration", "num"], ["Cost", "num"]], rows);
  }

  /**
   * `TaskContext`: its title, key and tracker link, its description whole, its runs and a compact sidebar, under them:
   * the sidebar goes beside them only from a 48rem pane (`@3xl`), wider than the pane at these widths.
   */
  function taskPart(key, phone) {
    const task = TASKS[key];
    const text = `<div class="fx-prose stack" style="gap:8px">${task.text.map((p) => `<p class="fx-reading">${code(p)}</p>`).join("")}</div>`;
    const about = keyValue([["State and queue place", [["State", chip(...task.state)], ["Priority", tag(task.priority, true)], ["Labels", task.labels.map((l) => tag(l)).join(" ")]]], ["All runs", [["Runs", mono(task.runs.length)]]]]);
    const main = `<div class="stack" style="gap:16px;min-width:0">${text}<div class="stack" style="gap:8px"><h4>${icon("runs")}Runs</h4>${runs(task, phone)}</div></div>`;
    return `<section class="fx-itask" aria-label="Task"><div class="stack" style="gap:4px"><h3>${task.title}</h3>${taskRef(key)}</div><div class="cols one">${main}${about}</div></section>`;
  }

  /**
   * The pane of `item` (an entry of INBOX.ITEMS). o: { phone, keys, readOnly, resolved, dropping, admin, note,
   * stopping }: a resolved item shows no card, and an item that asked something says it is done.
   */
  INBOX.pane = (item, o = {}) => {
    const p = item.pane;
    const message = p.message ? `<div class="fx-callout"><p class="fx-reading">${code(p.message)}</p></div>` : "";
    const filed = p.filed && !o.resolved ? INBOX.cards.idea(o) : "";
    const asks = p.card && !o.resolved ? p.card(o) : "";
    const done = p.card && o.resolved ? `<p class="fx-idone">Done: it left the inbox by itself.</p>` : "";
    const asked = `<section class="fx-iasked" aria-label="What is asked">${meta(item)}<h2 class="fx-ititle">${code(p.title)}</h2>${links(item, o.phone)}${filed}${message}${asks}${done}</section>`;
    const task = item.row.key ? taskPart(item.row.key, o.phone) : "";
    return `<aside class="fx-ipane${o.phone ? " page" : ""}" aria-label="Inbox item">${asked}${task}</aside>`;
  };
})();
