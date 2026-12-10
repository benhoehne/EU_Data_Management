"use strict";
// All dynamic content is created with DOM APIs / textContent (never innerHTML).

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children) if (child != null) node.append(child);
  return node;
};
const debounce = (fn, ms) => {
  let timer;
  return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), ms); };
};

let meta = null;
let state = null;
let requestId = 0;

const emptyState = (dataset) => ({
  dataset, q: "", multi: {}, contains: {}, ranges: {},
  sort: meta.datasets[dataset].defaultSort[0], dir: meta.datasets[dataset].defaultSort[1],
  page: 1, pageSize: meta.pageSize,
  columns: meta.datasets[dataset].columns.filter((c) => c.default).map((c) => c.key),
});

function columnsOf(dataset = state.dataset) { return meta.datasets[dataset].columns; }
function columnByKey(key) { return columnsOf().find((c) => c.key === key); }

// ---- URL <-> state -------------------------------------------------------------------
function filterParams(s = state) {
  const p = new URLSearchParams();
  if (s.q) p.set("q", s.q);
  for (const [key, set] of Object.entries(s.multi)) for (const v of set) p.append(key, v);
  for (const [key, v] of Object.entries(s.contains)) if (v) p.set(`${key}_contains`, v);
  for (const [key, [lo, hi]] of Object.entries(s.ranges)) {
    if (lo) p.set(`${key}_min`, lo);
    if (hi) p.set(`${key}_max`, hi);
  }
  return p;
}
function queryParams(s = state, { paging = true } = {}) {
  const p = filterParams(s);
  p.set("sort", s.sort); p.set("dir", s.dir);
  p.set("columns", s.columns.join(","));
  if (paging) { p.set("page", s.page); p.set("page_size", s.pageSize); }
  return p;
}
function writeHash() {
  const p = queryParams(state);
  history.replaceState(null, "", `#${state.dataset}?${p.toString()}`);
}
function readHash() {
  const raw = location.hash.replace(/^#/, "");
  const [dataset, query = ""] = raw.split("?");
  if (!meta.datasets[dataset]) return emptyState(Object.keys(meta.datasets)[0]);
  const s = emptyState(dataset);
  const keys = new Set(columnsOf(dataset).map((c) => c.key));
  const p = new URLSearchParams(query);
  for (const [key, value] of p) {
    if (key === "q") s.q = value;
    else if (key === "sort" && keys.has(value)) s.sort = value;
    else if (key === "dir" && ["asc", "desc"].includes(value)) s.dir = value;
    else if (key === "page") s.page = Math.max(1, parseInt(value, 10) || 1);
    else if (key === "page_size") s.pageSize = Math.min(500, Math.max(1, parseInt(value, 10) || s.pageSize));
    else if (key === "columns") {
      const wanted = value.split(",").filter((k) => keys.has(k));
      if (wanted.length) s.columns = wanted;
    } else if (key.endsWith("_contains") && keys.has(key.slice(0, -9))) s.contains[key.slice(0, -9)] = value;
    else if (/_(min|max)$/.test(key) && keys.has(key.slice(0, -4))) {
      const base = key.slice(0, -4);
      s.ranges[base] = s.ranges[base] || ["", ""];
      s.ranges[base][key.endsWith("_min") ? 0 : 1] = value;
    } else if (keys.has(key)) (s.multi[key] = s.multi[key] || new Set()).add(value);
  }
  return s;
}

// ---- API -----------------------------------------------------------------------------
async function api(path, params) {
  const response = await fetch(`${path}?${params.toString()}`, { cache: "no-store" });
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch (_) { /* not JSON */ }
    throw new Error(detail);
  }
  return response.json();
}
function showError(message) {
  const box = $("error");
  box.hidden = !message;
  box.textContent = message || "";
}

// ---- formatting ----------------------------------------------------------------------
const money = new Intl.NumberFormat("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
function fmt(value, kind) {
  if (value === null || value === undefined) return null;
  if (kind === "money") return money.format(value);
  return String(value);
}
const isNumeric = (kind) => kind === "money" || kind === "int";

// ---- rendering: table ----------------------------------------------------------------
function renderHead(data) {
  const row = el("tr");
  for (const key of data.columns) {
    const column = columnByKey(key);
    const sorted = state.sort === key;
    const arrow = sorted ? (state.dir === "asc" ? " \u25B2" : " \u25BC") : "";
    row.append(el("th", {
      class: `${sorted ? "sorted" : ""} ${isNumeric(column.kind) ? "num" : ""}`.trim(),
      text: column.label + arrow,
      title: "Click to sort",
      onclick: () => {
        if (state.sort === key) state.dir = state.dir === "asc" ? "desc" : "asc";
        else {
          state.sort = key;
          state.dir = isNumeric(column.kind) || column.kind.startsWith("date") ? "desc" : "asc";
        }
        state.page = 1; refresh();
      },
    }));
  }
  $("grid-head").replaceChildren(row);
}
function renderBody(data) {
  const rows = data.rows.map((record) => {
    const tr = el("tr", {
      tabindex: "0", onclick: () => openRecord(record._id),
      onkeydown: (e) => { if (e.key === "Enter") openRecord(record._id); },
    });
    for (const key of data.columns) {
      const column = columnByKey(key);
      const text = fmt(record[key], column.kind);
      tr.append(el("td", {
        class: `col-${key} ${isNumeric(column.kind) ? "num" : ""} ${text === null ? "null" : ""}`.trim(),
        text: text === null ? "\u2013" : text,
      }));
    }
    return tr;
  });
  if (!rows.length) {
    rows.push(el("tr", {}, el("td", {
      colspan: String(data.columns.length), text: "No records match the current filters.",
    })));
  }
  $("grid-body").replaceChildren(...rows);
}
function renderSummary(data) {
  const totalAll = meta.datasets[state.dataset].count;
  const first = data.total === 0 ? 0 : (data.page - 1) * data.pageSize + 1;
  const last = Math.min(data.total, data.page * data.pageSize);
  $("summary").textContent = `${data.total.toLocaleString()} of ${totalAll.toLocaleString()} ` +
    `${state.dataset}` + (data.total ? ` \u00B7 showing ${first}\u2013${last}` : "");
  const pages = Math.max(1, Math.ceil(data.total / data.pageSize));
  $("pageinfo").textContent = `Page ${data.page} of ${pages}`;
  $("prev").disabled = data.page <= 1;
  $("next").disabled = data.page >= pages;
  $("export").textContent = `Export ${data.total.toLocaleString()} filtered rows (.xlsx)`;
  $("export").disabled = data.total === 0;
}

// ---- rendering: chips ----------------------------------------------------------------
function renderChips() {
  const chips = [];
  const chip = (label, remove) => chips.push(el("span", { class: "chip" }, label,
    el("button", {
      type: "button", "aria-label": `Remove ${label}`, text: "\u00D7",
      onclick: () => { remove(); state.page = 1; syncControls(); refresh(); },
    })));
  if (state.q) chip(`Search: ${state.q}`, () => { state.q = ""; });
  for (const [key, set] of Object.entries(state.multi)) {
    for (const value of set) {
      chip(`${columnByKey(key).label}: ${value}`, () => {
        set.delete(value); if (!set.size) delete state.multi[key];
      });
    }
  }
  for (const [key, value] of Object.entries(state.contains)) {
    if (value) chip(`${columnByKey(key).label} contains "${value}"`, () => { delete state.contains[key]; });
  }
  for (const [key, [lo, hi]] of Object.entries(state.ranges)) {
    if (lo || hi) chip(`${columnByKey(key).label}: ${lo || "\u2026"} to ${hi || "\u2026"}`, () => { delete state.ranges[key]; });
  }
  $("chips").replaceChildren(...chips);
}

// ---- rendering: filters --------------------------------------------------------------
let facetData = {};
const OPEN_BY_DEFAULT = ["status_code", "phase", "own_role"];

function multiGroup(column) {
  const key = column.key;
  const selected = state.multi[key] || new Set();
  const options = (facetData[key] || []).slice();
  for (const value of selected) {
    if (!options.some((o) => o.value === value)) options.push({ value, count: 0 });
  }
  const body = el("div", { class: "options" });
  for (const option of options) {
    const box = el("input", {
      type: "checkbox", checked: selected.has(option.value),
      onchange: (e) => {
        const set = (state.multi[key] = state.multi[key] || new Set());
        if (e.target.checked) set.add(option.value); else set.delete(option.value);
        if (!set.size) delete state.multi[key];
        state.page = 1; refresh();
      },
    });
    body.append(el("label", { class: `option ${option.count === 0 ? "zero" : ""}` }, box,
      el("span", { text: option.value }), el("span", { class: "n", text: String(option.count) })));
  }
  const badge = selected.size ? el("span", { class: "count", text: ` (${selected.size})` }) : null;
  return el("details", { class: "group", open: selected.size > 0 || OPEN_BY_DEFAULT.includes(key) },
    el("summary", {}, column.label, badge), body);
}
function containsGroup(column) {
  const key = column.key;
  const input = el("input", {
    type: "text", value: state.contains[key] || "", placeholder: "contains\u2026",
    oninput: debounce((e) => {
      if (e.target.value) state.contains[key] = e.target.value; else delete state.contains[key];
      state.page = 1; refresh();
    }, 350),
  });
  return el("details", { class: "group", open: !!state.contains[key] },
    el("summary", { text: column.label }), el("div", { class: "options" }, input));
}
function rangeGroup(column) {
  const key = column.key;
  const [lo, hi] = state.ranges[key] || ["", ""];
  const type = column.kind.startsWith("date") ? "date" : "number";
  const make = (index, value, label) => el("label", { text: label }, el("input", {
    type, value, step: column.kind === "money" ? "any" : "1",
    onchange: (e) => {
      const current = state.ranges[key] || ["", ""];
      current[index] = e.target.value;
      if (current[0] || current[1]) state.ranges[key] = current; else delete state.ranges[key];
      state.page = 1; refresh();
    },
  }));
  return el("details", { class: "group", open: !!(lo || hi) },
    el("summary", { text: column.label }),
    el("div", { class: "range" }, make(0, lo, "from"), make(1, hi, "to")));
}
function renderFilterGroups() {
  const builders = { multi: multiGroup, contains: containsGroup, range: rangeGroup };
  const groups = columnsOf().filter((c) => c.filter).map((c) => builders[c.filter](c));
  $("filter-groups").replaceChildren(...groups);
}
function syncControls() { $("search").value = state.q; }

// ---- columns picker ------------------------------------------------------------------
function renderColumnPicker() {
  const items = columnsOf().map((column) => el("label", { class: "option" },
    el("input", {
      type: "checkbox", checked: state.columns.includes(column.key),
      onchange: (e) => {
        const next = columnsOf().map((c) => c.key)
          .filter((k) => (k === column.key ? e.target.checked : state.columns.includes(k)));
        if (!next.length) { e.target.checked = true; return; }
        state.columns = next;
        if (!next.includes(state.sort)) state.sort = next[0];
        refresh();
      },
    }), el("span", { text: column.label })));
  $("colpicker").replaceChildren(...items);
}

// ---- record drawer -------------------------------------------------------------------
async function openRecord(id) {
  const drawer = $("drawer");
  $("drawer-body").replaceChildren(el("p", { class: "muted", text: "Loading\u2026" }));
  drawer.hidden = false;
  try {
    const response = await fetch(`/api/${state.dataset}/record/${encodeURIComponent(id)}`, { cache: "no-store" });
    if (!response.ok) throw new Error((await response.json()).detail || response.statusText);
    const data = await response.json();
    const fields = el("dl", { class: "kv" });
    for (const field of Object.values(data.fields)) {
      fields.append(el("dt", { text: field.label }),
        el("dd", { text: fmt(field.value, field.kind) ?? "\u2013" }));
    }
    const nodes = [fields];
    nodes.push(el("h3", { text: `Partners (${data.partners.length})` }));
    const table = el("table", { class: "mini" }, el("thead", {}, el("tr", {},
      ...["Name", "Role", "Status", "Country", "Total cost", "EC contribution"].map((h) => el("th", { text: h })))));
    const body = el("tbody");
    for (const p of data.partners) {
      body.append(el("tr", { class: p.own ? "own" : "" },
        el("td", { text: p.name || p.pic || "\u2013", title: p.pic || "" }),
        el("td", { text: p.role || "\u2013" }), el("td", { text: p.status || "\u2013" }),
        el("td", { text: p.country || "\u2013" }),
        el("td", { class: "num", text: fmt(p.totalCost, "money") ?? "\u2013" }),
        el("td", { class: "num", text: fmt(p.requestedEc, "money") ?? "\u2013" })));
    }
    table.append(body);
    nodes.push(table);
    nodes.push(el("h3", { text: "Version history" }));
    for (const h of data.history) {
      nodes.push(el("div", { text: `v${h.version} \u00B7 ${h.type} \u00B7 ${h.at}` +
        (h.fields.length ? ` \u00B7 ${h.fields.join(", ")}` : "") }));
    }
    $("drawer-body").replaceChildren(...nodes);
  } catch (error) {
    $("drawer-body").replaceChildren(el("p", { class: "error", text: error.message }));
  }
}

// ---- main refresh --------------------------------------------------------------------
async function refresh() {
  const ticket = ++requestId;
  writeHash();
  renderChips();
  renderColumnPicker();
  try {
    const [data, facets] = await Promise.all([
      api(`/api/${state.dataset}/rows`, queryParams(state)),
      api(`/api/${state.dataset}/facets`, filterParams(state)),
    ]);
    if (ticket !== requestId) return; // a newer request superseded this one
    showError("");
    facetData = facets;
    state.page = data.page;
    renderHead(data); renderBody(data); renderSummary(data); renderFilterGroups();
  } catch (error) {
    if (ticket !== requestId) return;
    showError(`Could not load data: ${error.message}`);
  }
}

function renderTabs() {
  const tabs = Object.keys(meta.datasets).map((name) => el("button", {
    type: "button", role: "tab", "aria-selected": String(name === state.dataset),
    text: `${name[0].toUpperCase()}${name.slice(1)} (${meta.datasets[name].count.toLocaleString()})`,
    onclick: () => { state = emptyState(name); syncControls(); renderTabs(); renderFreshness(); refresh(); },
  }));
  $("tabs").replaceChildren(...tabs);
}
function renderFreshness() {
  const when = meta.datasets[state.dataset].latestImport;
  $("freshness").textContent = when ? `Data as of latest import: ${when}` : "No import yet";
}

$("search").addEventListener("input", debounce((e) => { state.q = e.target.value; state.page = 1; refresh(); }, 350));
$("reset").addEventListener("click", () => { state = emptyState(state.dataset); syncControls(); refresh(); });
$("prev").addEventListener("click", () => { state.page = Math.max(1, state.page - 1); refresh(); });
$("next").addEventListener("click", () => { state.page += 1; refresh(); });
$("pagesize").addEventListener("change", (e) => { state.pageSize = parseInt(e.target.value, 10); state.page = 1; refresh(); });
$("drawer-close").addEventListener("click", () => { $("drawer").hidden = true; });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("drawer").hidden = true; });
$("export").addEventListener("click", () => {
  const link = el("a", { href: `/api/${state.dataset}/export.xlsx?${queryParams(state, { paging: false })}` });
  document.body.append(link); link.click(); link.remove();
});
window.addEventListener("hashchange", () => {
  const next = readHash();
  state = next; syncControls(); renderTabs(); renderFreshness(); refresh();
});

(async function start() {
  try {
    const response = await fetch("/api/meta", { cache: "no-store" });
    if (!response.ok) throw new Error(response.statusText);
    meta = await response.json();
  } catch (error) {
    showError(`Could not reach the explorer backend: ${error.message}`);
    return;
  }
  state = location.hash ? readHash() : emptyState(Object.keys(meta.datasets)[0]);
  $("pagesize").value = String(state.pageSize);
  syncControls(); renderTabs(); renderFreshness(); refresh();
})();
