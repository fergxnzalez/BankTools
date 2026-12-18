/* BankTools 3.0 – the window. Everything is done by Python (gui_web/api.py) through pywebview:
   this file only shows things and asks. No Internet, no libraries. */
"use strict";

const BT = (window.BT = {});
const $ = (sel, root = document) => root.querySelector(sel);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const baseName = (p) => String(p).split(/[\\/]/).pop();
const MAC = navigator.platform.toUpperCase().includes("MAC");

/* ------------------------------------------------------------------ DOM helper */
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (["value", "checked", "disabled", "hidden", "selected", "title", "type", "placeholder"].includes(k)) el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const clear = (el, ...kids) => { el.replaceChildren(); kids.flat(Infinity).forEach((k) => k != null && k !== false && el.append(k)); return el; };

/* ------------------------------------------------------------------ calls to Python */
class Handled extends Error { constructor(e) { super(errText(e)); this.handled = true; } }
function errText(e) { return (e && (e.message || e.toString && e.toString())) || "Unexpected error."; }

async function api(name, ...args) {
  try {
    return await window.pywebview.api[name](...args);
  } catch (e) {
    await ui.alert("BankTools", errText(e));
    throw new Handled(e);
  }
}
/* Wraps a button action: errors already shown by api() are not shown twice. */
const act = (fn) => (...a) => Promise.resolve().then(() => fn(...a)).catch((e) => {
  if (!e || !e.handled) ui.alert("BankTools", errText(e));
});

async function runJob(id, onLine) {
  let next = 0;
  for (;;) {
    const r = await api("job_poll", id, next);
    (r.lines || []).forEach((l) => onLine && onLine(l));
    next = r.next;
    if (r.done) return r;
    await sleep(250);
  }
}

/* ------------------------------------------------------------------ dialogs */
const ui = {
  stack: [],
  modal(title, body, buttons, opts = {}) {
    return new Promise((resolve) => {
      const layer = $("#modal-layer");
      const close = (value) => {
        box.remove();
        ui.stack.pop();
        layer.hidden = ui.stack.length === 0;
        document.removeEventListener("keydown", keys, true);
        resolve(value);
      };
      const keys = (e) => {
        if (ui.stack[ui.stack.length - 1] !== box) return;
        if (e.key === "Escape") { e.preventDefault(); close(opts.cancel === undefined ? null : opts.cancel); }
        if (e.key === "Enter" && opts.enter !== undefined && e.target.tagName !== "TEXTAREA") {
          e.preventDefault(); close(typeof opts.enter === "function" ? opts.enter() : opts.enter);
        }
      };
      const footer = h("footer", {}, opts.footerLeft || null, opts.footerLeft ? h("span", { class: "grow" }) : null,
        buttons.map((b) => h("button", {
          class: "btn" + (b.primary ? " primary" : ""),
          onclick: () => {
            if (b.check && !b.check()) return;
            close(typeof b.value === "function" ? b.value() : b.value);
          },
        }, b.label)));
      const content = typeof body === "string" ? h("div", { class: "body" }, body) : h("div", { class: "body plain" }, body);
      const box = h("div", { class: "modal " + (opts.size || "") }, h("header", {}, title), content, footer);
      box.closeWith = close;
      ui.stack.push(box);
      layer.append(box);
      layer.hidden = false;
      document.addEventListener("keydown", keys, true);
      const focus = box.querySelector("input, textarea, select") || footer.querySelector(".primary");
      if (focus) setTimeout(() => focus.focus(), 0);
    });
  },
  alert(title, text) {
    return ui.modal(title, String(text), [{ label: "OK", value: true, primary: true }], { enter: true, cancel: true });
  },
  confirm(title, text, yes = "Yes", no = "No") {
    return ui.modal(title, String(text), [{ label: no, value: false }, { label: yes, value: true, primary: true }],
      { enter: true, cancel: false });
  },
  prompt(title, text, initial = "", password = false) {
    const input = h("input", { type: password ? "password" : "text", value: initial });
    const body = h("div", {}, h("div", { style: "white-space: pre-wrap" }, text), input);
    return ui.modal(title, body, [{ label: "Cancel", value: null }, { label: "OK", value: () => input.value, primary: true }],
      { enter: () => input.value });
  },
};
BT.ui = ui;

function showMenu(x, y, items) {
  const layer = $("#menu-layer");
  const menu = h("div", { class: "menu" }, items.map((it) => it === null ? h("hr") :
    h("button", { onclick: () => { hide(); act(it[1])(); } }, it[0])));
  const hide = () => { layer.hidden = true; layer.replaceChildren(); };
  layer.replaceChildren(menu);
  layer.hidden = false;
  layer.onclick = (e) => { if (e.target === layer) hide(); };
  layer.oncontextmenu = (e) => { e.preventDefault(); hide(); };
  const r = menu.getBoundingClientRect();
  menu.style.left = Math.min(x, innerWidth - r.width - 8) + "px";
  menu.style.top = Math.min(y, innerHeight - r.height - 8) + "px";
}
function moreButton(items, label = "More ▾") {
  const b = h("button", { class: "btn", onclick: () => { const r = b.getBoundingClientRect(); showMenu(r.left, r.bottom + 4, items); } }, label);
  return b;
}

function heading(title, subtitle, help) {
  return h("div", { class: "head" },
    h("div", { class: "grow" }, h("h1", {}, title), subtitle ? h("p", {}, subtitle) : null),
    help ? h("button", { class: "btn ghost", onclick: () => ui.alert(title, help) }, "ⓘ  Help") : null);
}

/* ------------------------------------------------------------------ PDF passwords */
async function unlock(paths) {
  const locked = await api("locked_pdfs", paths);
  const skipped = [];
  for (const p of locked) {
    let wrong = false;
    for (;;) {
      if ((await api("locked_pdfs", [p])).length === 0) break;      // a password typed for another file
      const name = baseName(p);
      const pw = await ui.prompt("PDF password", wrong
        ? `Wrong password for:\n${name}\n\nTry again, or press Cancel to skip this file.`
        : `This PDF is protected with a password:\n${name}\n\nType the password (it is only kept while BankTools is open, never saved):`,
        "", true);
      if (pw === null) { skipped.push(p); break; }
      if (await api("try_password", p, pw)) break;
      wrong = true;
    }
  }
  return { ready: paths.filter((p) => !skipped.includes(p)), skipped: skipped.map(baseName) };
}

/* ------------------------------------------------------------------ navigation */
const pages = {};
let current = null;
function go(name, ...args) {
  const page = pages[name];
  if (!page) return;
  for (const [n, p] of Object.entries(pages)) p.el.hidden = n !== name;
  document.querySelectorAll(".nav").forEach((b) => b.classList.toggle("active", b.dataset.page === name));
  current = name;
  if (page.show) act(page.show)(...args);
}
BT.go = go;

async function refreshState() {
  const s = await window.pywebview.api.state();
  BT.state = s;
  $("#version").textContent = `BankTools ${s.version}`;
  const badge = $("#problem-badge");
  badge.hidden = !s.problems;
  badge.textContent = s.problems;
  if (pages.banks) pages.banks.setCount(s.problems);
  return s;
}

/* Files dropped on the window (app.py sends their full paths). */
BT.dropped = (paths) => act(async () => {
  document.body.classList.remove("dragging");
  if (BT.anonymizeOpen) return BT.anonymizeOpen(paths);
  if (current === "balances") return pages.balances.dropped(paths);
  if (paths.some((p) => /\.zip$/i.test(p)) && current === "settings") return installZip(paths.find((p) => /\.zip$/i.test(p)));
  go("convert");
  return pages.convert.add(await api("describe_files", paths));
})();

/* ================================================================== Convert */
function convertPage() {
  const st = { files: [], running: false, logShown: false };
  const status = h("span", { class: "status" }, "Add the bank statements you want to convert.");
  const count = h("span", { class: "muted" });
  const log = h("pre", { class: "log" });
  const logCard = h("div", { class: "card", hidden: true }, log);
  const list = h("div", { class: "list" });
  const output = h("span", { class: "muted" });
  const perAccount = h("input", { type: "radio", name: "mode", onchange: () => api("set_per_account", true) });
  const perStatement = h("input", { type: "radio", name: "mode", onchange: () => api("set_per_account", false) });
  const empty = h("div", { class: "empty drop-target" },
    h("div", { class: "big" }, "⇪"),
    h("h3", {}, "Drop your bank statements here"),
    h("p", {}, "PDF, bank CSV or Excel files, or a whole folder. Banks, months and years can be mixed."),
    h("div", { class: "row" },
      h("button", { class: "btn primary", onclick: act(addFiles) }, "Add files..."),
      h("button", { class: "btn", onclick: act(addFolder) }, "Add folder...")));
  const listCard = h("div", { class: "card fill drop-target", hidden: true },
    h("h2", {}, "Statements to convert", count, h("span", { class: "grow" }),
      h("button", { class: "btn small", onclick: act(addFiles) }, "+ Add files..."),
      h("button", { class: "btn small", onclick: act(addFolder) }, "Add folder..."),
      h("button", { class: "btn small", onclick: () => removeSelected() }, "Remove selected"),
      h("button", { class: "btn small", onclick: () => clearList() }, "Clear")),
    list);
  const convertBtn = h("button", { class: "btn primary", onclick: act(start) }, "Convert");
  const detailsBtn = h("button", { class: "btn ghost", onclick: () => toggleLog() }, "Show details");

  const el = h("section", { class: "page" },
    heading("Convert statements", "Bank statement PDFs or bank CSVs → CSV for your accounting program.",
      "Output: Date, Description, Amount.\nOne CSV per account: every statement of the same account in this conversion is joined into ONE file sorted by date (BANK_ACCOUNT_from_to.csv) - one import in Sage per account. Statements whose account number cannot be read keep their own CSV.\nEvery statement and its CSV are also stored by bank, account, year and month (Library).\n\nIf a statement does not add up, no CSV is created and NAME_ERRORS.txt explains why.\n\nUnknown bank: BankTools offers to create its reader with Claude (only an anonymized copy is sent, and you see it first).\n\nThe list of banks is in Banks > Readers."),
    empty, listCard, logCard,
    h("div", { class: "card" },
      h("div", { class: "row" }, h("b", {}, "Save the CSV files in"), output, h("span", { class: "grow" }),
        h("button", { class: "btn small", onclick: act(async () => { output.textContent = await api("choose_output"); }) }, "Change..."),
        h("button", { class: "btn small", onclick: act(() => api("open_output")) }, "Open")),
      h("div", { class: "row" },
        h("label", { class: "check" }, perAccount, "One CSV per account (for Sage)"),
        h("label", { class: "check" }, perStatement, "One CSV per statement"),
        h("span", { class: "grow" }), h("span", { class: "status" }, "Every statement is also kept in the Library."))),
    h("div", { class: "actions" }, convertBtn,
      h("button", { class: "btn", onclick: () => go("viewer") }, "View results"), status,
      h("span", { class: "grow" }), detailsBtn));

  let selected = new Set();
  function render() {
    count.textContent = `${st.files.length} file(s)`;
    empty.hidden = st.files.length > 0;
    listCard.hidden = st.files.length === 0;
    clear(list, st.files.map((f, i) => h("div", {
      class: "item" + (selected.has(i) ? " sel" : ""),
      onclick: (e) => { if (!(e.ctrlKey || e.metaKey)) selected.clear(); selected.has(i) ? selected.delete(i) : selected.add(i); render(); },
      oncontextmenu: (e) => { e.preventDefault(); if (!selected.has(i)) { selected = new Set([i]); render(); }
        showMenu(e.clientX, e.clientY, [["Remove selected", removeSelected], ["Clear list", clearList]]); },
    }, f.name, h("small", {}, f.folder))));
  }
  function add(files) {
    const known = new Set(st.files.map((f) => f.path));
    for (const f of files || []) if (!known.has(f.path)) { st.files.push(f); known.add(f.path); }
    status.textContent = `${st.files.length} file(s) ready.`;
    render();
  }
  async function addFiles() { add(await api("pick_statements")); }
  async function addFolder() { add(await api("pick_statement_folder")); }
  function removeSelected() {
    st.files = st.files.filter((_f, i) => !selected.has(i));
    selected.clear();
    status.textContent = `${st.files.length} file(s) ready.`;
    render();
  }
  function clearList() { st.files = []; selected.clear(); status.textContent = "Add the bank statements you want to convert."; render(); }
  function toggleLog(show) {
    st.logShown = show === undefined ? !st.logShown : show;
    logCard.hidden = !st.logShown;
    detailsBtn.textContent = st.logShown ? "Hide details" : "Show details";
  }
  function line(text) { log.textContent += text + "\n"; log.scrollTop = log.scrollHeight; }

  async function start() {
    if (st.running) return;
    if (!st.files.length) return ui.alert("BankTools", "Add at least one PDF, CSV or Excel file first.");
    const { ready, skipped } = await unlock(st.files.map((f) => f.path));
    if (!ready.length) return ui.alert("BankTools", "Nothing to convert: all files were skipped.");
    st.running = true;
    convertBtn.disabled = true;
    toggleLog(true);
    log.textContent = "";
    skipped.forEach((n) => line(`[SKIPPED] ${n}: no password given.`));
    status.textContent = "Converting... (scanned statements can take a while)";
    try {
      const r = await runJob(await api("convert", ready, perAccount.checked), line);
      if (r.error || !r.result) {
        status.textContent = "Stopped by an unexpected error (see the details).";
        return ui.alert("BankTools", "The conversion stopped because of an unexpected error. See the details for more.");
      }
      const res = r.result;
      res.bad += skipped.length;
      status.textContent = `Finished: ${res.ok} correct, ${res.bad} with problems.`;
      await refreshState();
      await summary(res);
    } finally {
      st.running = false;
      convertBtn.disabled = false;
    }
  }

  async function summary(res) {
    let text = `${res.ok} file(s) converted` + (res.bad ? `, ${res.bad} with problems (see the details and the _ERRORS.txt files).` : ".");
    if (res.account_files) text += `\n\n${res.account_files} CSV file(s), one per account.`;
    if (res.bad) text += `\n\n${res.bad} PDF(s) could not be converted. They are listed in Banks > Problems (always available) with the reason; from there Claude can create or fix the reader.`;
    if (res.incomplete) text += `\n\n${res.incomplete} account file(s) are INCOMPLETE (name ends in _INCOMPLETE): a statement of that account is in Problems. Do not import them in Sage yet.`;
    const buttons = [];
    if (res.bad) buttons.push({ label: "Show problems", value: "problems" });
    buttons.push({ label: "Open output folder", value: "output" }, { label: "Close", value: null },
      { label: "Open Library", value: "library", primary: true });
    const choice = await ui.modal("Conversion finished", text, buttons, { size: "medium" });
    if (choice === "problems") go("banks", "problems");
    if (choice === "library") go("library");
    if (choice === "output") api("open_output");
  }

  return {
    el, add, show: async () => {
      const s = BT.state || (await refreshState());
      output.textContent = s.output;
      (s.per_account ? perAccount : perStatement).checked = true;
    },
    convertFiles: async (paths) => { add(await api("describe_files", paths)); },
  };
}

/* ================================================================== Library */
function libraryPage() {
  const st = { group: "bank", newest: true, search: "", sortCol: null, sortRev: false, open: new Set(), sel: new Set(),
    nodes: [], flat: [], used: {}, anchor: null };
  const status = h("span", { class: "status" });
  const search = h("input", { type: "search", placeholder: "Bank, account, statement, tag…", style: "width: 260px" });
  const group = h("select", {});
  const order = h("select", {}, h("option", { value: "new" }, "Newest first"), h("option", { value: "old" }, "Oldest first"));
  const head = h("thead");
  const body = h("tbody");
  const table = h("table", { class: "grid" }, head, body);
  const tableCard = h("div", { class: "card fill", style: "padding: 4px 4px 4px 8px" }, h("div", { class: "table-wrap" }, table));
  const empty = h("div", { class: "empty" }, h("div", { class: "big" }, "▤"), h("h3", {}, "Your Library is empty"),
    h("p", {}, "Every statement you convert is kept here, by bank, account, year and month."));
  let timer = null;
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(act(refresh), 220); });
  group.addEventListener("change", act(() => { st.group = group.value; return refresh(); }));
  order.addEventListener("change", act(() => { st.newest = order.value === "new"; return refresh(); }));

  const more = [["Show in folder", showFolder], ["Tags...", tags], ["Rename account...", rename], null, ["Remove", remove]];
  const el = h("section", { class: "page" },
    heading("Library", "All statements and CSV files by bank, account, year and month.",
      "Every converted statement is kept here. A statement that covers several months is split by month. Converting the same PDF again replaces it (no duplicates).\n\nExport for Sage: select an account, a year, some months (Ctrl / Cmd + click selects several, Shift + click a range) or a whole bank, and press Export: you get ONE CSV per account, sorted by date.\n\nTags...: your own labels (e.g. 'Client X', 'Pending'); view the library grouped by tag. Write '-Pending' to remove a tag.\nSage ✓: marks the selected months as imported in Sage (column Sage), so nothing is imported twice. After 'Export for Sage' BankTools offers to mark them.\nClick a column title to sort by it (click again to reverse).\n\nBalances by year: select an account (or part of it) to see its balance at the start and end of every year and month, and which statement's own balance does not match the rows (where something is missing or repeated).\n\nRename account: give an account a clearer name, or move a statement whose account was not identified to the right account (write the same name to join them). BankTools remembers it.\n\nThe files are real folders: 'Show in folder' opens them. Settings > Library folder moves the library (e.g. to Documents or a shared drive)."),
    h("div", { class: "row" }, h("span", { class: "muted" }, "Search"), search, h("span", { class: "grow" }),
      h("span", { class: "muted" }, "Group by"), group, order),
    tableCard, empty, status,
    h("div", { class: "actions" },
      h("button", { class: "btn primary", onclick: act(exportSage) }, "Export for Sage..."),
      h("button", { class: "btn", onclick: act(openViewer) }, "Open in Viewer"),
      h("button", { class: "btn", onclick: act(toggleSage) }, "Imported in Sage ✓ / ✗"),
      h("button", { class: "btn", onclick: act(balances) }, "Balances by year"),
      moreButton(more)));

  const COLS = [["label", "Name", ""], ["rows", "Rows", "num"], ["net", "Net", "num"], ["period", "Dates", ""],
    ["sage", "Sage", "center"], ["tags", "Tags", ""], ["check", "Check", ""]];

  async function refresh() {
    st.search = search.value;
    const keepSel = new Set([...st.sel].map((id) => pathOf(id)).filter(Boolean));
    const data = await api("library", st.group, st.newest, st.search, st.sortCol, st.sortRev);
    if (!group.options.length) {
      for (const [k, v] of Object.entries(data.groups)) group.append(h("option", { value: k }, v));
      group.value = st.group;
    }
    st.nodes = data.nodes;
    st.used = data.used;
    st.byId = {};
    const walk = (ns, parent) => ns.forEach((n) => { n.parent = parent; st.byId[n.id] = n; walk(n.children, n); });
    walk(st.nodes, null);
    st.sel = new Set(Object.values(st.byId).filter((n) => keepSel.has(n.path)).map((n) => n.id));
    status.textContent = data.summary;
    const has = st.nodes.length > 0 || !!st.search.trim();
    tableCard.hidden = !has;
    empty.hidden = has;
    render();
  }
  const pathOf = (id) => st.byId && st.byId[id] && st.byId[id].path;
  const isOpen = (n) => st.open.has(n.path) || (!!st.search.trim() && !n.leaf);

  function render() {
    const cols = COLS.filter(([k]) => !(k in st.used) || st.used[k]);
    clear(head, h("tr", {}, cols.map(([k, title, cls]) => h("th", {
      class: `sortable ${cls}`, onclick: act(() => {
        st.sortRev = st.sortCol === k ? !st.sortRev : ["rows", "net", "period"].includes(k);
        st.sortCol = k;
        return refresh();
      }),
    }, title + (st.sortCol === k ? (st.sortRev ? " ▾" : " ▴") : "")))));
    st.flat = [];
    const rows = [];
    const add = (ns, depth) => ns.forEach((n) => {
      const idx = st.flat.length;
      st.flat.push(n);
      const cells = cols.map(([k, , cls]) => {
        if (k === "label") {
          return h("td", { style: `padding-left: ${10 + depth * 18}px`, title: n.label },
            n.leaf ? h("span", { class: "toggle" }, "") :
              h("span", { class: "toggle", onclick: (e) => { e.stopPropagation(); toggle(n); } }, isOpen(n) ? "▾" : "▸"),
            depth === 0 ? h("b", {}, n.label) : n.label);
        }
        return h("td", { class: cls + (k === "check" && n.check ? " warn" : ""), title: k === "check" ? n.check : null }, n[k]);
      });
      rows.push(h("tr", {
        class: (st.sel.has(n.id) ? "sel " : "") + (n.check ? "warn" : ""),
        onclick: (e) => select(idx, e),
        ondblclick: () => { if (!n.leaf) toggle(n); else act(openViewer)(); },
        oncontextmenu: (e) => {
          e.preventDefault();
          if (!st.sel.has(n.id)) { st.sel = new Set([n.id]); render(); }
          showMenu(e.clientX, e.clientY, [["Open in Viewer", openViewer], ["Export for Sage...", exportSage],
            ["Imported in Sage ✓ / ✗", toggleSage], ["Balances by year", balances], null, ...more]);
        },
      }, cells));
      if (!n.leaf && isOpen(n)) add(n.children, depth + 1);
    });
    add(st.nodes, 0);
    clear(body, rows);
  }
  function toggle(n) { st.open.has(n.path) ? st.open.delete(n.path) : st.open.add(n.path); render(); }
  function select(idx, e) {
    const id = st.flat[idx].id;
    if (e.shiftKey && st.anchor !== null) {
      const [a, b] = [Math.min(st.anchor, idx), Math.max(st.anchor, idx)];
      if (!(e.ctrlKey || e.metaKey)) st.sel.clear();
      for (let i = a; i <= b; i++) st.sel.add(st.flat[i].id);
    } else if (e.ctrlKey || e.metaKey) {
      st.sel.has(id) ? st.sel.delete(id) : st.sel.add(id);
      st.anchor = idx;
    } else {
      st.sel = new Set([id]);
      st.anchor = idx;
    }
    render();
  }
  function chosen() {
    if (!st.sel.size) throw new Error("Select an account, a year, a month or a statement first.");
    return [...st.sel];
  }

  async function exportSage() {
    const ids = chosen();
    const res = await api("library_export", ids);
    if (res.cancelled) return;
    let text = `${res.files.length} file(s), one per account:\n\n${res.files.join("\n")}`;
    if (res.warnings.length) text += `\n\nCheck:\n${res.warnings.join("\n")}`;
    if (await ui.confirm("Export for Sage", text + `\n\nMark these ${res.months} month file(s) as imported in Sage?`)) {
      await api("library_set_sage", ids, true);
      await refresh();
    }
  }
  async function toggleSage() { status.textContent = await api("library_set_sage", chosen(), null); await refresh(); }
  async function tags() {
    const ids = chosen();
    const info = await api("library_tags_info", ids);
    const text = await ui.prompt("Tags", `${info.count} month file(s). Tags now: ${info.current.join(", ") || "-"}\n\nAdd tags (separated by commas). To remove one, write it with '-' (e.g. -Pending).` +
      (info.existing.length ? `\nExisting tags: ${info.existing.join(", ")}` : ""));
    if (!text) return;
    status.textContent = await api("library_tags", ids, text);
    await refresh();
  }
  async function rename() {
    const ids = chosen();
    const info = await api("library_rename_info", ids);
    const text = await ui.prompt("Rename account", `${info.bank}\n${info.whole ? "Account" : `${info.count} month(s) of`}: ${info.account}\n\nNew account name (an existing name joins them):` +
      (info.others.length ? `\nExisting: ${info.others.join(", ")}` : ""), info.account);
    if (!text || text.trim() === info.account) return;
    status.textContent = await api("library_rename", ids, text);
    await refresh();
  }
  async function remove() {
    const ids = chosen();
    const n = new Set(ids.flatMap((id) => leafIds(st.byId[id]))).size;
    if (!(await ui.confirm("BankTools", `Remove ${n} month file(s) from the Library?\n(The original PDFs you converted are not touched.)`))) return;
    status.textContent = await api("library_remove", ids);
    st.sel.clear();
    await refresh();
  }
  const leafIds = (n) => (n.leaf ? [n.path] : n.children.flatMap(leafIds));
  async function showFolder() { await api("library_show_folder", chosen()); }
  async function balances() {
    const r = await api("library_balances", chosen());
    const num = (v, cls = "") => h("td", { class: "num " + cls }, v);
    const th = (t, cls = "") => h("th", { class: cls }, t);
    const yearRows = [];
    for (const y of r.years) {
      const months = y.months.map((m) => h("tr", { hidden: true, class: "month-of-" + y.year },
        h("td", { style: "padding-left: 28px" }, m.label), num(m.rows), num(m.in), num(m.out), num(m.net), num(m.start), num(m.end)));
      const arrow = h("span", { class: "toggle" }, "▸");
      yearRows.push(h("tr", {
        style: "cursor: pointer", title: "Click to see the months",
        onclick: () => { const open = arrow.textContent === "▸"; arrow.textContent = open ? "▾" : "▸"; months.forEach((t) => { t.hidden = !open; }); },
      }, h("td", {}, arrow, h("b", {}, String(y.year))), num(y.rows), num(y.in), num(y.out), num(y.net), num(y.start), h("td", { class: "num" }, h("b", {}, y.end))), months);
    }
    const years = h("table", { class: "grid" },
      h("thead", {}, h("tr", {}, th("Year"), th("Rows", "num"), th("Money in", "num"), th("Money out", "num"), th("Net", "num"),
        th("Balance at start", "num"), th("Balance at end", "num"))), h("tbody", {}, yearRows));
    const known = r.statements.some((s) => s.bank_opening || s.bank_closing);
    const stmts = h("table", { class: "grid" },
      h("thead", {}, h("tr", {}, th("Statement"), th("From"), th("To"), th("Rows", "num"), th("Statement opening", "num"),
        th("Library before", "num"), th("Statement closing", "num"), th("Library after", "num"), th("Difference", "num"))),
      h("tbody", {}, r.statements.map((s) => h("tr", { class: s.problem ? "warn" : "", title: s.problem || null },
        h("td", {}, (s.problem ? "⚠ " : "") + s.source), h("td", {}, s.first), h("td", {}, s.last), num(s.rows),
        num(s.bank_opening), num(s.before), num(s.bank_closing), num(s.after), num(s.diff_closing || s.diff_opening, s.problem ? "warn" : "")))));
    const result = r.first_problem
      ? h("p", { class: "warn" }, "⚠ First difference found: " + r.first_problem)
      : known ? h("p", { class: "ok" }, "✓ Every balance shown in the statements matches the Library rows.")
        : null;
    const body = h("div", {},
      h("p", {}, `${r.bank} – ${r.account}: ${r.rows} rows, balance now ${r.end}. The balance is the sum of every row in the Library up to that moment (oldest first), so it is the bank balance only if the oldest row is the first money of the account (e.g. the "Saldo inicial" of the Excel). Click a year to see its months.`),
      h("div", { class: "table-wrap" }, years),
      h("h4", {}, "Statements"),
      h("p", { class: "muted" }, known
        ? "Each statement's own opening and closing balance compared with the sum of the Library rows. The first statement with a difference shows where rows are missing or repeated (before it: a missing statement or month)."
        : "Convert the statements again (BankTools 3.0.7 or newer) to compare each one with the balance it shows: that tells exactly which statement or month is wrong."),
      result,
      h("div", { class: "table-wrap" }, stmts));
    const save = await ui.modal(`Balances by year – ${r.account}`, body,
      [{ label: "Save as CSV...", value: true }, { label: "Close", value: false, primary: true }], { size: "wide", cancel: false });
    if (save) {
      const res = await api("library_balances_save", r.bank, r.account);
      if (!res.cancelled) status.textContent = "Balances saved in " + res.file;
    }
  }
  async function openViewer() {
    const res = await api("library_open", chosen());
    go("viewer", res.csv, res.pdf);
  }
  return { el, show: refresh, refresh };
}

/* ================================================================== Viewer */
function viewerPage() {
  const st = { files: [], extra: [], csv: null, pages: [], pdf: null, page: 1, count: 0, zoom: 100, selRow: null };
  const fileList = h("div", { class: "list" });
  const head = h("thead", {}, h("tr", {}, h("th", { class: "num" }, "#"), h("th", {}, "Date"),
    h("th", { class: "num" }, "Amount"), h("th", {}, "Description")));
  const body = h("tbody");
  const info = h("div", { class: "status", style: "padding: 6px 4px 0" });
  const pageText = h("span", { class: "status" });
  const pdfArea = h("div", { class: "pdf-area" });
  const navBtn = (label, fn, title) => h("button", { class: "btn small", title, onclick: act(fn) }, label);
  const el = h("section", { class: "page" },
    heading("Viewer", "Check a CSV next to its PDF.",
      "Pick a CSV from the output folder (or any other). If BankTools created it, its PDF opens next to it, and clicking a row shows the page where that transaction is."),
    h("div", { class: "viewer" },
      h("div", { class: "card" }, h("h2", {}, "CSV files"), fileList,
        h("button", { class: "btn small", style: "margin-top: 8px", onclick: act(openCsv) }, "Open CSV..."),
        h("button", { class: "btn small", style: "margin-top: 6px", onclick: act(openPdf) }, "Open PDF...")),
      h("div", { class: "card" }, h("div", { class: "table-wrap" }, h("table", { class: "grid" }, head, body)), info),
      h("div", { class: "card" },
        h("div", { class: "row", style: "margin-bottom: 8px" },
          navBtn("‹", () => goPage(-1), "Previous page"), navBtn("›", () => goPage(1), "Next page"),
          navBtn("−", () => zoom(-20), "Smaller"), navBtn("+", () => zoom(20), "Bigger"), pageText),
        pdfArea)));
  placeholder();

  function placeholder() {
    clear(pdfArea, h("div", { class: "placeholder" }, h("div", { style: "font-size: 40px" }, "◫"),
      h("b", {}, "Pick a CSV on the left"), "Its PDF opens here, at the page of each row."));
  }
  async function refresh() {
    st.files = await api("viewer_files");
    const known = new Set(st.files.map((f) => f.path));
    const all = st.extra.filter((f) => !known.has(f.path)).concat(st.files);
    clear(fileList, all.map((f) => h("div", {
      class: "item" + (st.csv === f.path ? " sel" : ""), title: f.path, onclick: act(() => show(f.path, "", false)),
    }, f.name)));
    return all;
  }
  async function show(csv, pdf, addToList = true) {
    if (!csv) {                                           // just opened: the most recent CSV
      const all = await refresh();
      if (!st.csv && all.length) return show(all[0].path, "", false);
      return;
    }
    if (addToList && !st.extra.some((f) => f.path === csv)) st.extra.unshift({ path: csv, name: baseName(csv) });
    const data = await api("viewer_load", csv);
    st.csv = csv;
    st.pages = data.pages;
    st.selRow = null;
    clear(body, data.rows.map((r, i) => h("tr", { onclick: act(() => rowSelected(i)) },
      h("td", { class: "num muted" }, r.n), h("td", {}, r.date),
      h("td", { class: "num" + (r.neg ? " neg" : "") }, r.amount), h("td", { title: r.description }, r.description))));
    info.textContent = data.info;
    await refresh();
    const known = pdf || data.pdf;
    if (known) await loadPdf(known);
    else { st.pdf = null; pageText.textContent = ""; placeholder(); }
  }
  async function rowSelected(i) {
    [...body.children].forEach((tr, j) => tr.classList.toggle("sel", j === i));
    st.selRow = i;
    const item = st.pages[i];
    if (!item) return;
    const [pdf, page] = item;
    if (pdf && pdf !== st.pdf) await loadPdf(pdf);
    if (st.pdf && page) { st.page = page; await render(); }
  }
  async function loadPdf(path) {
    let res = await api("pdf_info", path);
    if (res.locked) {
      const { ready } = await unlock([path]);
      if (!ready.length) return;
      res = await api("pdf_info", path);
    }
    st.pdf = path;
    st.count = res.pages;
    st.page = 1;
    await render();
  }
  // The page picture is made once per page; zooming only resizes it (instant) and, when the zoom
  // stops, a sharper picture replaces it if the zoom is bigger than the one it was made for.
  const ZOOM_MIN = 25, ZOOM_MAX = 400;
  let made = 0, sharpTimer = null, request = 0;
  function label() {
    if (st.pdf) pageText.textContent = `${baseName(st.pdf)}   page ${st.page} / ${st.count}   ${Math.round(st.zoom)} %`;
  }
  async function render() {
    if (!st.pdf) return;
    label();
    const ask = ++request;
    const res = await api("pdf_page", st.pdf, st.page, Math.max(100, Math.min(250, st.zoom)));
    if (ask !== request) return;                          // another page was asked meanwhile
    if (res.image) {
      clear(pdfArea, h("img", { src: res.image, alt: `Page ${st.page}`, draggable: "false", style: `width: ${st.zoom}%` }));   // 100 % = page width
      made = Math.max(100, Math.min(250, st.zoom));
    } else { clear(pdfArea, h("pre", {}, res.text)); made = 0; }
    pdfArea.scrollTop = 0;
  }
  async function sharpen() {
    const img = pdfArea.querySelector("img");
    if (!st.pdf || !img || made >= Math.min(250, st.zoom)) return;
    const ask = ++request, page = st.page, pdf = st.pdf;
    const res = await api("pdf_page", pdf, page, Math.min(250, st.zoom));
    if (ask !== request || page !== st.page || pdf !== st.pdf || !res.image) return;
    img.src = res.image;                                  // same width: nothing moves
    made = Math.min(250, st.zoom);
  }
  function setZoom(value, x, y) {
    // x, y: point of the window that must stay under the mouse (default: centre of the PDF area)
    const img = pdfArea.querySelector("img");
    st.zoom = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, value));
    label();
    if (!img) return;
    const area = pdfArea.getBoundingClientRect();
    if (x === undefined) { x = area.left + area.width / 2; y = area.top + area.height / 2; }
    const before = img.getBoundingClientRect();
    const fx = (x - before.left) / before.width, fy = (y - before.top) / before.height;
    img.style.width = `${st.zoom}%`;
    const after = img.getBoundingClientRect();
    pdfArea.scrollLeft += after.left + fx * after.width - x;
    pdfArea.scrollTop += after.top + fy * after.height - y;
    clearTimeout(sharpTimer);
    sharpTimer = setTimeout(() => sharpen().catch(() => {}), 350);
  }
  async function goPage(step) {
    if (st.pdf && st.page + step >= 1 && st.page + step <= st.count) { st.page += step; await render(); }
  }
  async function zoom(step) { setZoom(st.zoom + step); }
  // mouse wheel (or trackpad pinch) = zoom where the mouse is
  pdfArea.addEventListener("wheel", (e) => {
    if (!pdfArea.querySelector("img")) return;
    e.preventDefault();
    const delta = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1);
    setZoom(st.zoom * Math.exp(-Math.max(-300, Math.min(300, delta)) * 0.0015), e.clientX, e.clientY);
  }, { passive: false });
  // drag with the mouse = move around the page
  let drag = null;
  pdfArea.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || !pdfArea.querySelector("img")) return;
    drag = { x: e.clientX, y: e.clientY, left: pdfArea.scrollLeft, top: pdfArea.scrollTop, id: e.pointerId };
    try { pdfArea.setPointerCapture(e.pointerId); } catch (_) { /* keeps working without capture */ }
    pdfArea.classList.add("dragging");
    e.preventDefault();
  });
  pdfArea.addEventListener("pointermove", (e) => {
    if (!drag) return;
    pdfArea.scrollLeft = drag.left - (e.clientX - drag.x);
    pdfArea.scrollTop = drag.top - (e.clientY - drag.y);
  });
  const endDrag = () => {
    if (!drag) return;
    try { pdfArea.releasePointerCapture(drag.id); } catch (_) { /* already released */ }
    drag = null;
    pdfArea.classList.remove("dragging");
  };
  pdfArea.addEventListener("pointerup", endDrag);
  pdfArea.addEventListener("pointercancel", endDrag);
  async function openCsv() { const p = await api("pick_csv"); if (p) await show(p); }
  async function openPdf() { const p = await api("pick_pdf"); if (p) { st.pages = []; await loadPdf(p); } }
  return { el, show, openCsv };
}

/* ================================================================== Average balances */
function balancesPage() {
  const st = { path: "", groups: [] };
  const fileName = h("b", {}, "No file selected");
  const sheet = h("select", { style: "min-width: 220px" });
  const year = h("input", { type: "text", value: String(new Date().getFullYear() - 1), style: "width: 90px" });
  const opts = {};
  const option = (key, label, on) => h("label", { class: "check" }, (opts[key] = h("input", { type: "checkbox", checked: on })), label);
  const qAll = h("input", { type: "radio", name: "qmode", checked: true });
  const qLast = h("input", { type: "radio", name: "qmode" });
  const groupsBox = h("div");
  const coverage = h("div", { class: "status" });
  const status = h("span", { class: "status" }, "Select the input Excel file.");
  const el = h("section", { class: "page scroll" },
    heading("Average balances", "Annual and quarterly average balances from an Excel file.",
      "Input: the accounting program export (Bank Account | Debit | Credit | Balance) or a table with Bank, Account, Currency, Date, Balance. The layout is detected automatically.\n\nEUR sheets: each balance is converted with the official rate of its movement date (USD: ECB, AED: CBUAE). Closing balances use the rate of 31 December.\n\nFilter groups: each group creates one sheet with the transactions whose 'Account / Customer / Supplier' contains any of its filters."),
    h("div", { class: "card drop-target" },
      h("h2", {}, "Input Excel", h("span", { class: "muted" }, "accounting program export or a Bank / Account / Date / Balance table")),
      h("div", { class: "row" }, h("span", { style: "font-size: 28px; color: var(--success)" }, "▦"),
        h("div", { class: "grow" }, fileName, h("div", { class: "muted small" }, "Drop the .xls / .xlsx file here, or select it.")),
        h("button", { class: "btn primary", onclick: act(pick) }, "Select Excel...")),
      h("div", { class: "row" }, h("span", { class: "muted" }, "Input sheet"), sheet,
        h("span", { class: "muted", style: "margin-left: 16px" }, "Year to analyse"), year)),
    h("div", { class: "card" }, h("h2", {}, "Include in the report"),
      option("annual", "Annual average balance", true),
      h("div", { class: "row" }, option("quarter", "Quarterly average balances:", true),
        h("label", { class: "check" }, qAll, "all quarters (Q1-Q4)"), h("label", { class: "check" }, qLast, "only the last quarter (Q4)")),
      option("closing", "Opening and closing balances", true),
      option("accounts", "Detail by account (besides the summary by currency)", true),
      option("eur_daily", "Sheets in EUR (official rate of each date)", true),
      option("detail", "Detail of periods, days and balance x days", false)),
    h("div", { class: "card" },
      h("h2", {}, "Filter groups", h("span", { class: "muted" }, "one extra sheet per group"), h("span", { class: "grow" }),
        h("button", { class: "btn small", onclick: () => { st.groups.push({ name: "", filters: [""] }); renderGroups(); } }, "+ Add filter group")),
      groupsBox),
    coverage,
    h("div", { class: "actions" },
      h("button", { class: "btn primary", onclick: act(generate) }, "Generate Excel report"),
      h("button", { class: "btn", onclick: act(template) }, "Create input template"), status));

  function renderGroups() {
    clear(groupsBox, st.groups.map((g, i) => h("div", { class: "group" },
      h("div", { class: "row" }, h("b", {}, `Group ${i + 1}`), h("span", { class: "muted" }, "Sheet name"),
        h("input", { type: "text", value: g.name || `Group ${i + 1}`, oninput: (e) => { g.name = e.target.value; } }),
        h("span", { class: "grow" }),
        h("button", { class: "btn small", onclick: () => { st.groups.splice(i, 1); renderGroups(); } }, "Remove group")),
      g.filters.map((f, j) => h("div", { class: "row" }, h("span", { class: "muted", style: "width: 70px" }, "Contains"),
        h("input", { type: "text", value: f, style: "width: 320px", oninput: (e) => { g.filters[j] = e.target.value; } }),
        h("button", { class: "btn small", title: "Remove filter", onclick: () => { g.filters.splice(j, 1); renderGroups(); } }, "✕"))),
      h("button", { class: "btn ghost small", onclick: () => { g.filters.push(""); renderGroups(); } }, "+ Add filter"))));
  }
  function loaded(res) {
    if (!res || res.cancelled) return;
    st.path = res.path;
    fileName.textContent = res.name;
    clear(sheet, res.sheets.map((s) => h("option", { value: s }, s)));
    sheet.value = res.selected;
    status.textContent = "File loaded. Choose the options and generate the report.";
  }
  async function pick() { loaded(await api("balances_pick")); }
  async function generate() {
    const options = Object.fromEntries(Object.entries(opts).map(([k, v]) => [k, v.checked]));
    options.quarter_mode = qLast.checked ? "last" : "all";
    const groups = st.groups.map((g, i) => ({ name: g.name || `Group ${i + 1}`, filters: g.filters }));
    let res = await api("balances_generate", sheet.value, year.value, options, groups, false);
    if (res.warnings) {
      if (!(await ui.confirm("Please check the input", res.warnings.join("\n\n") + "\n\nContinue and create the report anyway?", "Continue", "Cancel"))) return;
      res = await api("balances_generate", sheet.value, year.value, options, groups, true);
    }
    if (res.file) { status.textContent = "Report saved: " + res.file; await ui.alert("Report created", "File saved:\n" + res.file); }
  }
  async function template() {
    const res = await api("balances_template");
    if (res.file) await ui.alert("Template", "Template saved.");
  }
  return {
    el,
    show: async () => {
      if (coverage.textContent) return;
      const info = await api("balances_info");
      coverage.textContent = info.coverage;
      st.groups = info.groups.map((g) => ({ name: g.name || "", filters: (g.filters || []).length ? g.filters : [""] }));
      renderGroups();
    },
    dropped: async (paths) => {
      const excel = paths.find((p) => /\.xlsx?$/i.test(p));
      if (!excel) return ui.alert("BankTools", "Those files cannot be used here. Accepted: .xls, .xlsx");
      loaded(await api("balances_load", excel));
    },
  };
}

/* ================================================================== Banks: problems + readers */
function banksPage() {
  const st = { tab: "problems", problems: [], sel: new Set(), readers: [], openBanks: new Set(), rsel: null, busy: false };
  const tabProblems = h("button", { onclick: () => setTab("problems") }, "Problems");
  const tabReaders = h("button", { onclick: () => setTab("readers") }, "Readers");

  /* ---- problems */
  const pBody = h("tbody");
  const pStatus = h("span", { class: "status" });
  const details = h("div", { class: "details" });
  const detailsCard = h("div", { class: "card", hidden: true }, details);
  const pTable = h("div", { class: "card fill", style: "padding: 4px 4px 4px 8px" }, h("div", { class: "table-wrap" },
    h("table", { class: "grid" }, h("thead", {}, h("tr", {}, ["PDF", "Bank", "Reason", "Account", "Date"].map((t) => h("th", {}, t)))), pBody)));
  const pEmpty = h("div", { class: "empty success" }, h("div", { class: "big" }, "✓"), h("h3", {}, "No problems"),
    h("p", {}, "Every statement converted correctly. PDFs that cannot be converted appear here, with the reason, until they convert."));
  const pMore = [["Open PDF", openPdf], ["Open errors file", openErrors], null, ["Remove from list", removeProblems]];
  const pActions = h("div", { class: "actions" },
    h("button", { class: "btn primary", onclick: act(claudeProblem) }, "Fix with Claude..."),
    h("button", { class: "btn", onclick: act(retrySelected) }, "Convert again"),
    h("button", { class: "btn", onclick: act(() => retry(null)) }, "Convert all again"), moreButton(pMore), pStatus);
  const problemsPanel = h("div", { class: "fill", style: "gap: 12px" },
    heading("Problems", "PDFs that could not be converted. They stay here until they convert.",
      "Reasons:\n- Bank / layout not recognised: no reader knows this PDF. Create one with Claude.\n- Does not add up: a reader read it but the balances do not match (wrong or missing rows). Fix the reader with Claude (the problem is filled in for you).\n- Could not be read: password, scanned PDF without text, or an error.\n\nEvery reader that recognises a PDF is tried, so a new reader for another layout of the same bank never breaks the PDFs that already worked.\n\nAfter a new or fixed reader, 'Convert all again' re-converts every PDF of this list: the ones that work now leave the list.\n\nIf Claude cannot make a reader (even with Opus), send the anonymized copy of the PDF (Settings > Anonymize a file) to the developer."),
    pTable, pEmpty, detailsCard, pActions);

  /* ---- readers */
  const rBody = h("tbody");
  const log = h("pre", { class: "log" });
  const logCard = h("div", { class: "card", hidden: true }, log);
  const fixBtn = h("button", { class: "btn primary", onclick: act(fixReader) }, "Fix with Claude...");
  const readersPanel = h("div", { class: "fill", style: "gap: 12px", hidden: true },
    heading("Bank readers", "Banks BankTools can read. Click ☐ to tick what you have checked.",
      "Working: tick a bank when its statements convert correctly.\nChecked: tick an account when you have compared its CSV with the PDF (Viewer).\n\nFix with Claude: when a bank converts wrongly. Choose the bank, a PDF and write what is wrong.\nNew reader with Claude: choose any PDF (e.g. a credit card statement) and say what document it is, what must be read and, best of all, a few example transactions as they must be in the CSV: they are checked on the real PDF here. Only an ANONYMIZED copy of the PDF text is sent, you see it first, and the new reader is tested on the real PDF here. The previous version is kept: 'Restore previous' puts it back.\n\nUnknown bank: when a PDF is not recognised in Convert, it goes to Problems, where Claude can create its reader the same way."),
    h("div", { class: "card fill", style: "padding: 4px 4px 4px 8px" }, h("div", { class: "table-wrap" },
      h("table", { class: "grid" }, h("thead", {}, h("tr", {}, h("th", {}, "Bank / account"), h("th", { class: "center" }, "OK"), h("th", {}, ""))), rBody))),
    logCard,
    h("div", { class: "actions" }, fixBtn, h("button", { class: "btn", onclick: act(newReader) }, "New reader with Claude..."),
      h("button", { class: "btn", onclick: act(readerViewer) }, "Open in Viewer"),
      moreButton([["Restore previous version", restore], ["Refresh", refreshReaders]])));

  const el = h("section", { class: "page" }, h("div", { class: "tabs" }, tabProblems, tabReaders), problemsPanel, readersPanel);

  function setTab(tab) {
    st.tab = tab;
    problemsPanel.hidden = tab !== "problems";
    readersPanel.hidden = tab !== "readers";
    tabProblems.classList.toggle("active", tab === "problems");
    tabReaders.classList.toggle("active", tab === "readers");
    act(tab === "problems" ? refreshProblems : refreshReaders)();
  }
  function setCount(n) { tabProblems.textContent = n ? `Problems (${n})` : "Problems"; }
  function line(text) { logCard.hidden = false; log.textContent += text + "\n"; log.scrollTop = log.scrollHeight; }

  async function refreshProblems() {
    st.problems = await api("problems");
    const keep = new Set([...st.sel].filter((p) => st.problems.some((x) => x.pdf === p)));
    st.sel = keep;
    renderProblems();
    pStatus.textContent = st.problems.length ? `${st.problems.length} PDF(s) with problems` : "No problems.";
    const has = st.problems.length > 0;
    pTable.hidden = !has; pActions.hidden = !has; pEmpty.hidden = has;
    if (!has) detailsCard.hidden = true;
    setCount(st.problems.length);
    refreshState();
  }
  function renderProblems() {
    clear(pBody, st.problems.map((p) => h("tr", {
      class: st.sel.has(p.pdf) ? "sel" : "",
      onclick: (e) => { if (!(e.ctrlKey || e.metaKey)) st.sel.clear(); st.sel.has(p.pdf) ? st.sel.delete(p.pdf) : st.sel.add(p.pdf); renderProblems(); showDetails(); },
      ondblclick: () => { st.sel = new Set([p.pdf]); act(claudeProblem)(); },
      oncontextmenu: (e) => { e.preventDefault(); if (!st.sel.has(p.pdf)) { st.sel = new Set([p.pdf]); renderProblems(); showDetails(); }
        showMenu(e.clientX, e.clientY, [["Fix with Claude...", claudeProblem], ["Convert again", retrySelected], null, ...pMore]); },
    }, h("td", { title: p.pdf }, p.name + (p.exists ? "" : "  (file moved?)")), h("td", {}, p.bank || "-"),
      h("td", { class: "danger" }, p.reason), h("td", {}, p.accounts.join(", ") || "-"), h("td", {}, p.date))));
  }
  function showDetails() {
    const p = st.problems.find((x) => st.sel.has(x.pdf));
    detailsCard.hidden = !p;
    if (p) details.textContent = `${p.name}\n${p.pdf}\n\n${p.reason}\n\n${p.details || ""}` + (p.claude ? `\n\nLast Claude attempt: ${p.claude}` : "");
  }
  function selectedProblems(one) {
    const chosen = st.problems.filter((p) => st.sel.has(p.pdf));
    if (!chosen.length) throw new Error("Select a PDF of the list first.");
    return one ? chosen.slice(0, 1) : chosen;
  }
  async function retrySelected() { await retry(selectedProblems().filter((p) => p.exists).map((p) => p.pdf)); }
  async function retry(paths) {
    if (st.busy) return;
    const all = paths || st.problems.filter((p) => p.exists).map((p) => p.pdf);
    if (!all.length) return;
    const { ready } = await unlock(all);
    if (!ready.length) return;
    go("banks", "problems");
    st.busy = true;
    pStatus.textContent = `Converting ${ready.length} PDF(s) again...`;
    try {
      const r = await runJob(await api("problems_retry", ready), () => {});
      await refreshProblems();
      const res = r.result || { ok: 0, bad: ready.length, output: "" };
      await ui.alert("BankTools", `${res.ok} PDF(s) converted now, ${res.bad} still with problems.\n\nThe CSV files are in ${res.output || "the output folder"} and in the Library.`);
    } finally { st.busy = false; }
  }
  async function openPdf() { for (const p of selectedProblems(true)) await api("open", p.pdf); }
  async function openErrors() {
    for (const p of selectedProblems(true)) {
      const r = await api("problem_errors_file", p.pdf);
      if (r.error) await ui.alert("BankTools", r.error);
    }
  }
  async function removeProblems() {
    const chosen = selectedProblems();
    if (!(await ui.confirm("BankTools", `Remove ${chosen.length} PDF(s) from the list?\n(Nothing is deleted from the computer.)`))) return;
    await api("problems_remove", chosen.map((p) => p.pdf));
    st.sel.clear();
    await refreshProblems();
  }
  async function claudeProblem() {
    const [p] = selectedProblems(true);
    const info = await api("claude_problem_info", p.pdf);
    if (info.fixable) {
      const choice = await ui.modal("BankTools", `Fix the existing reader?\n\nFix = fix ${info.fixable} (the current version is kept as a backup).\nNew reader = create a NEW reader only for this layout (the existing one stays as it is).`,
        [{ label: "Cancel", value: null }, { label: "New reader", value: "new" }, { label: "Fix", value: "fix", primary: true }]);
      if (!choice) return;
      if (choice === "fix") return claude(p.pdf, info.fixable, info.complaint);
    }
    return claude(p.pdf);
  }
  async function newReader() {
    if (st.busy) return;
    const pdf = await api("pick_pdf");
    if (pdf) await claude(pdf);
  }

  /* ---- readers */
  async function refreshReaders() {
    st.readers = await api("readers");
    renderReaders();
  }
  function renderReaders() {
    const rows = [];
    for (const r of st.readers) {
      const nOk = r.accounts.filter((a) => a.checked).length;
      const open = st.openBanks.has(r.name);
      const key = `b:${r.name}`;
      rows.push(h("tr", { class: st.rsel === key ? "sel" : "", onclick: () => { st.rsel = key; renderReaders(); },
        oncontextmenu: (e) => readerMenu(e, key) },
        h("td", {}, r.accounts.length ? h("span", { class: "toggle", onclick: (e) => { e.stopPropagation(); open ? st.openBanks.delete(r.name) : st.openBanks.add(r.name); renderReaders(); } }, open ? "▾" : "▸") : h("span", { class: "toggle" }), h("b", {}, r.name)),
        h("td", { class: "center" }, h("span", { class: "tick", onclick: act(async (e) => { e.stopPropagation(); await api("set_working", r.name, !r.working); await refreshReaders(); }) }, r.working ? "☑" : "☐")),
        h("td", { class: "muted" }, r.kind + (r.accounts.length ? `   ·   ${r.accounts.length} account(s), ${nOk} checked` : ""))));
      if (!open) continue;
      for (const a of r.accounts) {
        const akey = `a:${r.name}|${a.account}`;
        rows.push(h("tr", { class: st.rsel === akey ? "sel" : "", onclick: () => { st.rsel = akey; renderReaders(); },
          ondblclick: act(readerViewer), oncontextmenu: (e) => readerMenu(e, akey) },
          h("td", { style: "padding-left: 38px" }, a.account),
          h("td", { class: "center" }, h("span", { class: "tick", onclick: act(async (e) => { e.stopPropagation(); await api("set_checked", r.name, a.account, !a.checked); await refreshReaders(); }) }, a.checked ? "☑" : "☐")),
          h("td", { class: a.ok ? "muted" : "warn" }, `last ${a.ok ? "converted" : "did NOT add up"} ${a.last}   ·   ${a.pdf_name}`)));
      }
    }
    clear(rBody, rows);
  }
  function readerMenu(e, key) {
    e.preventDefault();
    st.rsel = key;
    renderReaders();
    showMenu(e.clientX, e.clientY, [["Fix with Claude...", fixReader], ["Open in Viewer", readerViewer], null,
      ["Restore previous version", restore], ["Refresh", refreshReaders]]);
  }
  function selectedReader() {
    if (!st.rsel) throw new Error("Select a bank (or one of its accounts) first.");
    const [kind, rest] = [st.rsel.slice(0, 1), st.rsel.slice(2)];
    if (kind === "b") return { reader: st.readers.find((r) => r.name === rest), account: null };
    const [bank, ...acc] = rest.split("|");
    const reader = st.readers.find((r) => r.name === bank);
    return { reader, account: reader && reader.accounts.find((a) => a.account === acc.join("|")) };
  }
  async function readerViewer() {
    const { account } = selectedReader();
    if (!account) return;
    const res = await api("account_csv", account.csv, account.pdf);
    go("viewer", res.csv, res.pdf);
  }
  async function restore() {
    const { reader } = selectedReader();
    if (!reader.can_restore) return ui.alert("BankTools", `There is no previous version of ${reader.name}.`);
    if (!(await ui.confirm("BankTools", `Go back to the previous version of ${reader.name}?\nThe current one is kept in custom_readers/backups.`))) return;
    line(await api("restore_reader", reader.name));
    await refreshReaders();
  }
  async function fixReader() {
    if (st.busy) return;
    const { reader, account } = selectedReader();
    const choice = await api("reader_pdf_choice", reader.name);
    if (choice.error) return ui.alert("BankTools", choice.error);
    let pdf = account && account.pdf ? account.pdf : choice.pdf;
    if (!pdf || !(await ui.confirm("BankTools", `Use this PDF?\n${baseName(pdf)}`))) {
      pdf = await api("pick_pdf");
      if (!pdf) return;
    }
    await claude(pdf, reader.name);
  }

  /* ---- Claude: what the person wants, review, send, try again with Opus */
  const OUTPUTS = {
    account: "One row per transaction: date, description and amount (money out negative, money in positive), and the balance after each transaction when the statement shows it.",
    card: "One row per card transaction: posting date, description and the total amount in the statement currency, fees and VAT included (purchases negative, payments and refunds positive). Skip the summary boxes and the rewards / points sections.",
    other: "",
  };
  async function brief(pdf, fix, complaint) {
    const guessCard = /card|tarjeta|visa|master|amex/i.test(fix + " " + baseName(pdf));
    const type = h("select", {}, [["account", "Bank account statement"], ["card", "Credit card statement"], ["other", "Other (describe it below)"]]
      .map(([k, v]) => h("option", { value: k, selected: k === (guessCard ? "card" : "account") }, v)));
    const area = (rows, value, placeholder) => { const t = h("textarea", { rows, spellcheck: "false", placeholder, style: "width: 100%; resize: vertical; font: inherit" }); t.value = value; return t; };
    const output = area(4, OUTPUTS[type.value], "What BankTools must read and how the CSV must look.");
    type.onchange = () => { if (!output.value.trim() || Object.values(OUTPUTS).includes(output.value)) output.value = OUTPUTS[type.value]; };
    const expected = area(4, "", "28/07/2026  POS LA BOTIGA DEL PA BARCELONA  -81.73\n05/08/2026  PAYMENT RECEIVED - THANK YOU  500.00 CR");
    const problem = area(3, complaint || "", "e.g. a transaction is missing on page 3, the payments have the wrong sign, the descriptions are cut");
    const label = (text, note) => h("div", { style: "margin-top: 10px" }, h("b", {}, text), note ? h("span", { class: "muted" }, "   " + note) : null);
    const body = h("div", { style: "display: flex; flex-direction: column; gap: 4px; min-width: 620px" },
      h("div", { class: "muted", style: "white-space: pre-wrap" }, `${fix ? `Fixing ${fix} - ` : ""}${baseName(pdf)}\nWrite in English. It is anonymized like the PDF and you see everything before it is sent.`),
      fix ? label("What is wrong") : null, fix ? problem : null,
      label("What document is it?"), type,
      label("What must be read (the output you need)", "edit it as needed: what to include, skip, which date or amount column..."), output,
      label("Example transactions (optional, very useful)", "one per line, copied from the PDF: date, description, amount as it must be in the CSV. They are checked on the real PDF here."), expected);
    const ok = await ui.modal(fix ? "Fix reader with Claude" : "New reader with Claude", body,
      [{ label: "Cancel", value: false }, { label: "Next: review the text", value: true, primary: true }], { size: "wide", cancel: false });
    if (!ok) return null;
    return { complaint: problem.value, brief: { type: type.value, instructions: output.value, expected: expected.value } };
  }
  async function claude(pdf, fix = "", complaint = "") {
    if (st.busy) return;
    const wants = await brief(pdf, fix, complaint);
    if (!wants) return;
    let prep = await api("claude_prepare", pdf, fix, wants.complaint, wants.brief);
    if (prep.locked) {
      const { ready } = await unlock([pdf]);
      if (!ready.length) return;
      prep = await api("claude_prepare", pdf, fix, wants.complaint, wants.brief);
    }
    go("banks", "readers");
    const reviewed = await review(prep);
    if (!reviewed) { line(`Cancelled: nothing was sent for ${prep.name}.`); return; }
    st.busy = true;
    fixBtn.disabled = true;
    try {
      let id = await api("claude_send", prep.token, reviewed.text, reviewed.approved, reviewed.level, reviewed.remember);
      for (;;) {
        const r = await runJob(id, line);
        const res = r.result || { ok: false, error: r.error, level: "maximum" };
        await refreshProblems();
        if (res.ok) { st.busy = false; return done(res); }
        if (res.can_retry && await ui.confirm("No reader saved", `${res.error}\n\nTry again with Maximum - Opus (more capable, more expensive)? The same anonymized text is sent.`)) {
          line("Trying again with Maximum - Opus...");
          id = await api("claude_retry", prep.token, "maximum");
          continue;
        }
        if (!res.can_retry) await ui.alert("No reader saved", `${res.error}\n\nThe PDF stays in the Problems list. Send its anonymized copy (Settings > Anonymize a file) to the developer.`);
        return;
      }
    } finally { st.busy = false; fixBtn.disabled = false; }
  }
  async function done(res) {
    await refreshReaders();
    if (res.problems > 0) {
      if (await ui.confirm("Reader saved", `Reader saved: custom_readers/${res.reader}\nIt worked on the real PDF on this computer.\n\nConvert again the ${res.problems} PDF(s) of the Problems list now? (The new reader may also fix other PDFs of the same layout.)`))
        await retry(null);
      return;
    }
    if (await ui.confirm("Reader saved", `Reader saved: custom_readers/${res.reader}\nConvert ${baseName(res.pdf)} now?`)) {
      const r = await runJob(await api("convert", [res.pdf], null), line);
      const out = r.result || { ok: 0, bad: 1 };
      await refreshState();
      await ui.alert("BankTools", `${out.ok} file(s) converted, ${out.bad} with problems.`);
    }
  }

  async function review(prep) {
    const approved = new Set();
    let issues = prep.issues;
    const text = h("textarea", { spellcheck: "false" });
    text.value = prep.text;
    const info = h("div", { class: "status" });
    const items = h("div", { class: "list" });
    const picked = new Set();
    const level = h("select", {}, Object.entries(prep.levels).map(([k, v]) => h("option", { value: k, selected: k === prep.level }, v)));
    const remember = h("input", { type: "checkbox" });
    const paint = () => {
      clear(items, issues.map((it) => h("div", {
        class: "item" + (picked.has(it.item) ? " sel" : ""), title: "Click to find it in the text",
        onclick: (e) => {
          if (!(e.ctrlKey || e.metaKey)) picked.clear();
          picked.has(it.item) ? picked.delete(it.item) : picked.add(it.item);
          paint();
          const at = text.value.indexOf(it.item);
          if (at >= 0) { text.focus(); text.setSelectionRange(at, at + it.item.length); }
        },
      }, `${it.item}   (${it.count}x, ${it.kind})`)));
      info.textContent = issues.length
        ? `${issues.length} item(s) do not look anonymized (listed on the right). Mask them, edit the text, or mark them as not sensitive if they are harmless.`
        : "Everything looks anonymized." + (approved.size ? ` ${approved.size} item(s) marked as not sensitive will be sent as they are.` : "");
    };
    const check = async () => { issues = await api("claude_check", prep.token, text.value, [...approved]); [...picked].forEach((p) => issues.some((i) => i.item === p) || picked.delete(p)); paint(); };
    const which = () => (picked.size ? [...picked] : issues.length === 1 ? [issues[0].item] : []);
    const mask = act(async (list) => { text.value = await api("claude_mask", text.value, list); picked.clear(); await check(); });
    paint();
    const body = h("div", { style: "display: flex; flex-direction: column; gap: 8px; height: 100%" },
      h("div", {}, "This is ALL that Claude will receive (plus anonymized error reports). The PDF itself is not sent. You can edit the text."),
      info,
      h("div", { class: "review grow" }, text,
        h("div", { class: "side" }, h("b", {}, "Not anonymized"), items,
          h("button", { class: "btn", onclick: () => mask(which()) }, "Mask selected"),
          h("button", { class: "btn", onclick: act(async () => { which().forEach((i) => approved.add(i)); await check(); }) }, "Not sensitive (send as is)"),
          h("button", { class: "btn", onclick: () => mask(issues.map((i) => i.item)) }, "Mask all"),
          h("button", { class: "btn", onclick: act(check) }, "Check again"),
          h("label", { class: "check" }, remember, "Remember 'not sensitive' words for next time"))));
    for (;;) {
      const send = await ui.modal(`Review before sending - ${prep.name}`, body,
        [{ label: "Cancel", value: false }, { label: "Send to Claude", value: true, primary: true }],
        { size: "wide", cancel: false, footerLeft: h("span", { class: "row" }, "Model:", level) });
      if (!send) return null;
      await check();
      if (issues.length) {
        const listed = issues.slice(0, 15).map((c) => `  ${c.item} (${c.count}x)`).join("\n") + (issues.length > 15 ? `\n  ... and ${issues.length - 15} more` : "");
        if (!(await ui.confirm("Send anyway?", `These ${issues.length} item(s) will be sent to Claude AS THEY ARE:\n\n${listed}\n\nSend anyway?`))) continue;
        issues.forEach((c) => approved.add(c.item));
      }
      return { text: text.value, approved: [...approved], level: level.value, remember: remember.checked };
    }
  }

  return {
    el, setCount, retryAll: () => retry(null),
    show: async (tab) => setTab(tab || st.tab),
  };
}

/* ================================================================== Settings */
function settingsPage() {
  const key = h("input", { type: "password", placeholder: "sk-ant-…", style: "flex: 1; min-width: 260px" });
  const keyStatus = h("div", { class: "status", style: "margin-top: 8px" });
  const version = h("b");
  const libPath = h("span", { class: "grow mono" });
  const classic = h("input", { type: "checkbox", onchange: act(async () => {
    await api("use_classic", classic.checked);
    if (classic.checked) await ui.alert("BankTools", "The classic window opens the next time BankTools starts.\n(Settings there has a button to come back to this one.)");
  }) });
  const el = h("section", { class: "page scroll" },
    heading("Settings", "Claude API key, updates, the Library folder and tools.",
      "Claude API key: used only to create or fix bank readers (Banks tab). It is saved only on this computer and never included in updates.\n\nUpdates: new versions are published on GitHub. BankTools checks when it opens and shows 'Update to ...' at the bottom. Updating keeps everything of this computer: banks created with Claude, Library, results, API key, settings.\n\nLibrary folder: where the statements and CSV files are archived (it can be moved, e.g. to Documents or a shared drive)."),
    h("div", { class: "card" }, h("h2", {}, "Claude API key", h("span", { class: "muted" }, "only used to create or fix bank readers")),
      h("div", { class: "row" }, key,
        h("button", { class: "btn primary", onclick: act(saveKey) }, "Save key"),
        h("button", { class: "btn", onclick: act(testKey) }, "Test key")), keyStatus),
    h("div", { class: "card" }, h("h2", {}, "Updates"),
      h("div", { class: "row" }, version, h("span", { class: "grow" }),
        h("button", { class: "btn primary", onclick: act(() => checkUpdates(false)) }, "Check for updates")),
      h("div", { class: "row" },
        h("button", { class: "btn small", onclick: act(() => installZip()) }, "Install update from ZIP..."),
        h("button", { class: "btn small", onclick: act(() => api("open_releases")) }, "Releases page"),
        h("span", { class: "status" }, "A ZIP can also be dropped on this page."))),
    h("div", { class: "card" }, h("h2", {}, "Library folder", h("span", { class: "muted" }, "where statements and CSV files are archived")),
      h("div", { class: "row" }, libPath,
        h("button", { class: "btn", onclick: act(() => api("open_library_folder")) }, "Open"),
        h("button", { class: "btn", onclick: act(moveLibrary) }, "Move..."))),
    h("div", { class: "card" }, h("h2", {}, "Tools"),
      h("div", { class: "row" },
        h("button", { class: "btn", onclick: act(anonymizeWindow) }, "Anonymize a file..."),
        h("button", { class: "btn", onclick: () => go("banks", "problems") }, "Problems"),
        h("button", { class: "btn", onclick: act(() => api("open_output")) }, "Open output folder"),
        h("button", { class: "btn", onclick: act(() => api("open_guide")) }, "User guide"),
        h("button", { class: "btn", onclick: act(async () => ui.alert("About BankTools", await api("about"))) }, "About"))),
    h("div", { class: "card" }, h("h2", {}, "Window"),
      h("label", { class: "check" }, classic, "Open the classic window next time (the one of version 2)"),
      h("div", { class: "status" }, "If something does not work in this window, the classic one has every function too.")));

  async function showKey() { keyStatus.textContent = await api("key_status"); }
  async function saveKey() {
    keyStatus.textContent = await api("save_key", key.value);
    key.value = "";
    try { await ui.alert("BankTools", "API key saved on this computer.\n\n" + (await window.pywebview.api.test_key())); }
    catch (e) { await ui.alert("BankTools", "API key saved on this computer.\n\n" + errText(e)); }
  }
  async function testKey() { await ui.alert("BankTools", await api("test_key")); }
  async function moveLibrary() {
    const target = await api("library_move_target");
    if (!target) return;
    if (!(await ui.confirm("BankTools", `Move the Library to:\n${target}?`))) return;
    await ui.alert("BankTools", await api("library_move", target));
    libPath.textContent = await api("library_root");
  }
  return {
    el,
    show: async () => {
      const s = await refreshState();
      version.textContent = `BankTools ${s.version} installed`;
      classic.checked = s.classic;
      libPath.textContent = await api("library_root");
      await showKey();
    },
  };
}

/* ================================================================== Anonymize (window) */
async function anonymizeWindow() {
  const status = h("div", { class: "status", style: "white-space: pre-wrap; margin-top: 10px" });
  let last = "";
  const openBtn = h("button", { class: "btn", disabled: true, onclick: act(() => api("open", last.replace(/[\\/][^\\/]*$/, ""))) }, "Open folder");
  const runOn = async (files) => {
    const paths = files.map((f) => f.path || f);
    if (!paths.length) return;
    const { ready, skipped } = await unlock(paths);
    status.textContent = "Anonymizing...";
    const res = await api("anonymize", ready);
    const failed = skipped.map((n) => `${n}: skipped (no password given).`).concat(res.failed);
    if (res.done.length) { last = res.done[res.done.length - 1]; openBtn.disabled = false; }
    const lines = res.done.map((p) => `Created: ${p}`).concat(failed.map((f) => `NOT anonymized: ${f}`));
    status.textContent = lines.join("\n");
    if (failed.length) await ui.alert("Some files could not be anonymized", lines.join("\n\n"));
    else await ui.alert("BankTools", `${res.done.length} anonymized copy(ies) created next to the original(s).\n\nOpen them and check them before sending them.`);
  };
  BT.anonymizeOpen = act(async (paths) => runOn(await api("describe_files", paths, [".pdf", ".csv", ".xls", ".xlsx"])));
  const body = h("div", {},
    h("p", { class: "muted", style: "margin-top: 0" }, "Safe copy (..._ANONYMOUS) to share a new layout without real data. Kept: layout, generic words (Date, Balance...), the shape of dates and amounts. Changed: amounts are random, dates keep year and month, names and other words become XXXX, long numbers become XXXX. PDF → .txt, bank CSV → .csv, Excel → .xlsx. The original is not changed. Words that are not sensitive can be added to allowed_words.txt."),
    h("div", { class: "empty drop-target", style: "min-height: 200px" }, h("div", { class: "big" }, "⇪"),
      h("h3", {}, "Drop files to anonymize here"),
      h("p", {}, "Bank statements (PDF / CSV) or an Excel file."),
      h("div", { class: "row" },
        h("button", { class: "btn primary", onclick: act(async () => runOn(await api("anonymize_pick", "statements"))) }, "Bank statements..."),
        h("button", { class: "btn", onclick: act(async () => runOn(await api("anonymize_pick", "excel"))) }, "Excel file..."))),
    status);
  try {
    await ui.modal("Anonymize a file", body, [{ label: "Close", value: null, primary: true }],
      { size: "medium", footerLeft: openBtn });
  } finally { BT.anonymizeOpen = null; }
}

/* ================================================================== updates (bottom bar) */
const updates = { release: null };
async function checkUpdates(quiet) {
  const text = $("#update-text");
  const s = BT.state || (await refreshState());
  const res = await window.pywebview.api.check_update().catch((e) => ({ error: errText(e) }));
  if (res.error) { if (!quiet) await ui.alert("BankTools", `Could not check for updates.\n\n${res.error}`); return; }
  if (res.latest) {
    text.textContent = `BankTools ${s.version} - up to date`;
    if (!quiet) await ui.alert("BankTools", `BankTools ${s.version} is the latest version.`);
    return;
  }
  updates.release = res;
  text.textContent = `BankTools ${s.version}  ·  version ${res.version} is available`;
  $("#update-button").textContent = `Update to ${res.version}`;
  $("#update-button").hidden = false;
  $("#update-notes").hidden = !res.notes;
  if (!quiet) await updateNow();
}
async function updateNow() {
  const r = updates.release;
  if (!r) return;
  if (!(await ui.confirm("Update", `Update BankTools from ${r.current} to ${r.version}?\n\nA backup of the current version is kept. Your banks (also the ones created with Claude), Library, results, API key and settings are not touched.`))) return;
  const button = $("#update-button");
  button.disabled = true;
  $("#update-text").textContent = `Downloading version ${r.version}...`;
  try { await finishInstall(await api("update_now")); } finally { button.disabled = false; }
}
async function installZip(path) {
  const info = path ? await api("inspect_zip", path) : await api("pick_update_zip");
  if (info.cancelled) return;
  if (info.error) return ui.alert("Not a valid update", info.error);
  if (!(await ui.confirm("Install update", info.question))) return;
  await finishInstall(await api("install_zip", info.path));
}
async function finishInstall(jobId) {
  const lines = [];
  const r = await runJob(jobId, (l) => lines.push(l));
  const details = lines.filter((l) => !/^Traceback|^\s+File |^\s{4}/.test(l)).join("\n");
  if (r.error) {
    $("#update-text").textContent = `BankTools ${BT.state.version}`;
    return ui.alert("The update was not installed", `${r.error}\n\n${details}`);
  }
  $("#update-text").textContent = `BankTools ${r.result.version} installed - restart to use it`;
  if (await ui.confirm("Update installed", `Version ${r.result.version} installed.\n\n${details}\n\nRestart BankTools now?`))
    await api("restart");
}

/* ================================================================== start */
async function start() {
  const host = $("#pages");
  pages.convert = convertPage();
  pages.library = libraryPage();
  pages.viewer = viewerPage();
  pages.balances = balancesPage();
  pages.banks = banksPage();
  pages.settings = settingsPage();
  for (const p of Object.values(pages)) { p.el.hidden = true; host.append(p.el); }
  document.querySelectorAll(".nav").forEach((b) => b.addEventListener("click", () => go(b.dataset.page)));
  $("#update-button").addEventListener("click", act(updateNow));
  $("#update-notes").addEventListener("click", () => updates.release && ui.alert(`What's new in ${updates.release.version}`, updates.release.notes));

  const s = await refreshState();
  $("#update-text").textContent = `BankTools ${s.version}`;
  go("convert");
  $("#loading").remove();

  /* keyboard: Ctrl/Cmd + 1..6 pages, Ctrl/Cmd + O add statements */
  const order = ["convert", "library", "viewer", "balances", "banks", "settings"];
  document.addEventListener("keydown", (e) => {
    if (!(MAC ? e.metaKey : e.ctrlKey) || ui.stack.length) return;
    if (e.key >= "1" && e.key <= "6") { e.preventDefault(); go(order[+e.key - 1]); }
    if (e.key.toLowerCase() === "o") { e.preventDefault(); go("convert"); act(async () => pages.convert.add(await api("pick_statements")))(); }
  });
  /* drag and drop: Python receives the dropped files (app.py) */
  let leaveTimer = null;
  document.addEventListener("dragover", (e) => { e.preventDefault(); document.body.classList.add("dragging");
    clearTimeout(leaveTimer); leaveTimer = setTimeout(() => document.body.classList.remove("dragging"), 300); });
  document.addEventListener("drop", (e) => { e.preventDefault(); document.body.classList.remove("dragging"); });
  document.addEventListener("contextmenu", (e) => { if (!e.target.closest("input, textarea, .details, pre")) e.preventDefault(); });

  setTimeout(() => checkUpdates(true).catch(() => {}), 1500);
}

if (window.pywebview && window.pywebview.api && window.pywebview.api.state) start();
else window.addEventListener("pywebviewready", () => start().catch((e) => { document.body.textContent = "BankTools could not start: " + errText(e); }));
