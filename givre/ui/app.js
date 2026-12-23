"use strict";

const $ = (id) => document.getElementById(id);
const BUSY = ["junk", "files", "duplicates", "compare", "deleting"];
const TABS = ["junk", "duplicates", "files", "folders"];
const UNIT = { junk: "élément", duplicates: "dossier", files: "fichier", folders: "dossier" };
const emptyData = () => ({ junk: [], duplicates: [], files: [], folders: { items: [], trail: [], hidden: 0 } });
const state = {
  api: null, tab: "junk", status: { phase: "idle", ready: [] }, chosen: new Set(), folder: null,
  data: emptyData(),
  // Sélection de chaque onglet : identifiant → { name, size }
  picked: Object.fromEntries(TABS.map((tab) => [tab, new Map()])),
};

const number = new Intl.NumberFormat("fr-FR");
const count = (n, one, many = one + "s") => `${number.format(n)} ${n < 2 ? one : many}`;
function bytes(value) {
  const units = ["o", "Ko", "Mo", "Go", "To"];
  let unit = 0;
  while (value >= 1024 && unit < 4) { value /= 1024; unit++; }
  return `${value.toLocaleString("fr-FR", { maximumFractionDigits: unit < 2 || value >= 100 ? 0 : 1 })} ${units[unit]}`;
}

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((child) => child !== null));
  return node;
}

// Disques

async function loadDrives() {
  const drives = await state.api.drives();
  if (!state.chosen.size) drives.forEach((d) => state.chosen.add(d.root));
  $("drives").replaceChildren(...drives.map((drive) => {
    const box = el("input", { type: "checkbox", checked: state.chosen.has(drive.root) });
    box.setAttribute("aria-label", `Analyser ${drive.root}`);
    box.onchange = () => {
      box.checked ? state.chosen.add(drive.root) : state.chosen.delete(drive.root);
      renderScanButton();
    };
    const level = drive.total ? drive.used / drive.total : 0;
    const card = el("label", { className: drive.free / drive.total < 0.05 ? "drive full" : "drive" },
      el("span", { className: "water" }),
      el("span", { className: "title" }, el("strong", { textContent: drive.root.slice(0, 2) }),
        el("span", { className: "label", textContent: drive.label || "Disque local" })), box,
      el("span", { className: "free", textContent: `${bytes(drive.free)} libres sur ${bytes(drive.total)}` }));
    card.style.setProperty("--level", `${level * 100}%`);
    return card;
  }));
  renderScanButton();
}

function renderScanButton() {
  const { phase } = state.status;
  const scanning = phase !== "deleting" && BUSY.includes(phase);
  $("scan").textContent = scanning ? "Arrêter" : state.status.ready.length ? "Analyser à nouveau" : "Analyser";
  $("scan").disabled = phase === "deleting" || (!scanning && !state.chosen.size);
}

// Analyse

async function toggleScan() {
  if (BUSY.includes(state.status.phase)) return state.api.cancel();
  if (!(await state.api.scan([...state.chosen]))) return;
  TABS.forEach((tab) => state.picked[tab].clear());
  state.data = emptyData();
  state.folder = null;
  state.status = { phase: "junk", ready: [] };
  render();
  poll();
}

async function poll() {
  const before = state.status;
  state.status = await state.api.status();
  const fresh = state.status.ready.filter((tab) => !before.ready.includes(tab));
  for (const tab of fresh) {
    await load(tab);
    if (tab === "junk") preselectJunk();
  }
  if (fresh.length || before.phase !== state.status.phase) render();
  else if (!state.status.ready.includes(state.tab)) renderWaiting();
  if (BUSY.includes(state.status.phase)) setTimeout(poll, 250);
}

async function load(tab) {
  if (tab === "junk") state.data.junk = await state.api.junk();
  if (tab === "duplicates") state.data.duplicates = await state.api.duplicates();
  if (tab === "files") state.data.files = await state.api.files();
  if (tab === "folders") state.data.folders = await state.api.children(state.folder);
}

function preselectJunk() {
  for (const item of state.data.junk) {
    if (item.id !== "bin" && !item.open) state.picked.junk.set(item.id, { name: item.label, size: item.size });
  }
}

// Affichage

function render() {
  renderScanButton();
  const extra = (groups) => groups.reduce((sum, g) => sum + g.size * (g.items.length - 1), 0);
  const totals = {
    junk: state.data.junk.reduce((sum, item) => sum + item.size, 0),
    duplicates: extra(state.data.duplicates), files: extra(state.data.files),
  };
  document.querySelectorAll("#tabs button").forEach((button) => {
    const { tab } = button.dataset;
    button.setAttribute("aria-selected", tab === state.tab);
    button.tabIndex = tab === state.tab ? 0 : -1;
    button.querySelector("span").textContent = state.status.ready.includes(tab) && totals[tab] ? bytes(totals[tab]) : "";
  });
  if (state.status.ready.includes(state.tab)) {
    ({ junk: renderJunk, duplicates: renderCopies, files: renderCopies, folders: renderFolders })[state.tab]();
  } else renderWaiting();
  renderBar();
}

function renderWaiting() {
  const { phase, files, message, progress, error } = state.status;
  const text = {
    idle: ["Retrouvez de la place sur ce PC", "Choisissez les disques à analyser. Rien n'est supprimé sans votre accord, et Windows reste hors de portée."],
    junk: ["Mesure des caches…", message],
    files: [`${count(files || 0, "fichier parcouru", "fichiers parcourus")}`, message],
    duplicates: ["Comparaison des dossiers…", "Givre lit les fichiers qui se ressemblent pour confirmer qu'ils sont identiques. Les autres onglets sont déjà utilisables."],
    compare: ["Comparaison des fichiers…", "Givre compare les fichiers de plus de 1 Mo, même quand leurs noms diffèrent. Les autres onglets sont déjà utilisables."],
    cancelled: ["Analyse arrêtée", "Relancez l'analyse pour voir cet onglet."],
    error: ["L'analyse a échoué", error],
  }[phase] || ["Un instant…", ""];
  $("tools").replaceChildren();
  const bar = ["duplicates", "compare"].includes(phase) ? el("progress", { max: 1, value: progress || 0 }) : null;
  $("list").replaceChildren(el("div", { className: "empty" },
    el("h2", { textContent: text[0] }), bar, el("p", { textContent: text[1] || "" })));
}

function renderEmpty(title, detail) {
  $("tools").replaceChildren();
  $("list").replaceChildren(el("div", { className: "empty" }, el("h2", { textContent: title }), el("p", { textContent: detail })));
}

function row({ tab, id, name, detail, warn, size, disabled, locked, onOpen }) {
  const picked = state.picked[tab];
  const box = el("input", { type: "checkbox", checked: picked.has(id), disabled });
  box.setAttribute("aria-label", `Sélectionner ${name}`);
  box.onchange = () => {
    if (box.checked) {
      if (tab === "folders") dropRelatives(name);
      picked.set(id, { name, size });
    } else picked.delete(id);
    renderKeepingScroll();
  };
  const open = onOpen ? el("button", { className: "quiet open", textContent: "Ouvrir", onclick: onOpen }) : el("span");
  const title = el("span", { className: "name", textContent: tab === "folders" ? name.split("\\").filter(Boolean).pop() : name, title: name });
  return el("div", { className: locked ? "row locked" : "row" }, box,
    el("div", {}, title, detail ? el("span", { className: warn ? "detail warn" : "detail", textContent: detail }) : null),
    el("span", { className: "size", textContent: locked ? "" : bytes(size) }), open);
}

// Choisir un dossier remplace la sélection de ses parents et de ses sous-dossiers.
function dropRelatives(path) {
  for (const [id, item] of state.picked.folders) {
    if (item.name.startsWith(path + "\\") || path.startsWith(item.name + "\\")) state.picked.folders.delete(id);
  }
}

function renderKeepingScroll() {
  const top = $("list").scrollTop;
  render();
  $("list").scrollTop = top;
}

function renderJunk() {
  if (!state.data.junk.length) return renderEmpty("Aucun cache à nettoyer", "Regardez plutôt les doublons et les gros dossiers.");
  $("tools").replaceChildren(el("p", { textContent: "Ces fichiers sont recréés par les applications. Ils sont effacés sans passer par la corbeille." }));
  $("list").replaceChildren(...state.data.junk.map((item) => row({
    tab: "junk", id: item.id, name: item.label, size: item.size, disabled: item.open, warn: item.open || item.id === "bin",
    detail: item.open ? "Application ouverte. Fermez-la, puis relancez l'analyse." : `${item.detail} ${count(item.count, item.id === "bin" ? "élément" : "fichier")}.`,
  })));
}

function flags(item) {
  return [item.program && "Contient un programme : désinstallez-le plutôt depuis Windows", item.cloud && "Synchronisé : sera aussi supprimé en ligne"].filter(Boolean);
}

// La copie à garder : pas « Copie de… » ni « (1) », puis le chemin le plus court.
function bestCopy(items) {
  const looksCopied = (path) => /copie|copy|\(\d+\)|backup|sauvegarde/i.test(path) ? 1 : 0;
  return [...items].sort((a, b) => looksCopied(a.path) - looksCopied(b.path) || a.path.length - b.path.length)[0];
}

function pickCopies() {
  const picked = state.picked[state.tab];
  picked.clear();
  for (const group of state.data[state.tab]) {
    const kept = bestCopy(group.items);
    for (const item of group.items) {
      if (item !== kept && !item.program && !item.cloud) picked.set(item.id, { name: item.path, size: item.size });
    }
  }
  render();
}

function renderCopies() {
  const { tab } = state, groups = state.data[tab], picked = state.picked[tab], files = tab === "files";
  if (!groups.length && files) return renderEmpty("Aucun fichier en double", "Givre compare les fichiers de plus de 1 Mo, hors programmes et projets de code.");
  if (!groups.length) return renderEmpty("Aucun dossier en double", "Givre compare les dossiers de plus de 100 Ko dont tous les fichiers ont le même nom et le même contenu.");
  $("tools").replaceChildren(
    el("p", { textContent: files ? "Contenu identique, lu en entier, même si les noms diffèrent. Une copie est toujours conservée." : "Contenu identique, vérifié fichier par fichier. Une copie est toujours conservée." }),
    picked.size
      ? el("button", { textContent: "Tout désélectionner", onclick: () => { picked.clear(); render(); } })
      : el("button", { textContent: "Sélectionner les copies", onclick: pickCopies }));
  $("list").replaceChildren(...groups.map((group) => {
    const left = group.items.filter((item) => !picked.has(item.id)).length;
    return el("div", { className: "group" },
      el("h3", {}, el("b", { textContent: `${group.items.length} copies` }), files ? ` de ${bytes(group.size)}` : ` de ${bytes(group.size)}, ${count(group.count, "fichier")} chacune`),
      ...group.items.map((item) => {
        const last = left === 1 && !picked.has(item.id);
        const notes = flags(item);
        return row({
          tab, id: item.id, name: item.path, size: item.size, disabled: last,
          warn: !last && notes.length > 0, detail: last ? "Copie conservée" : notes.join(". "), onOpen: () => files ? state.api.reveal_file(item.id) : state.api.reveal(item.id),
        });
      }));
  }));
}

async function enter(id) {
  state.folder = id;
  await load("folders");
  render();
  $("list").scrollTop = 0;
}

function renderFolders() {
  const { items, trail, hidden } = state.data.folders;
  const crumbs = [{ id: null, name: "Disques" }, ...trail].map((step) =>
    el("button", { className: "crumb", textContent: step.name, onclick: () => enter(step.id) }));
  const nav = el("nav", { id: "trail" }, ...crumbs);
  nav.setAttribute("aria-label", "Chemin");
  const here = trail.at(-1);
  $("tools").replaceChildren(nav, here ? el("button", { textContent: "Voir dans l'Explorateur", onclick: () => state.api.reveal(here.id) }) : "");
  if (!items.length) {
    $("list").replaceChildren(el("div", { className: "empty" }, el("p", { textContent: "Aucun sous-dossier ici." })));
    return;
  }
  const rows = items.map((item) => {
    const notes = flags(item);
    return row({
      tab: "folders", id: item.id, name: item.path, size: item.size, disabled: !item.selectable, locked: Boolean(item.locked),
      warn: !item.locked && notes.length > 0,
      detail: item.locked ? `Protégé : ${item.locked}` : notes.join(". ") || count(item.count, "fichier"),
      onOpen: !item.locked && item.folders ? () => enter(item.id) : null,
    });
  });
  if (hidden) rows.push(el("p", { className: "detail", textContent: `${count(hidden, "dossier")} plus petits non affichés.` }));
  $("list").replaceChildren(...rows);
}

function renderBar() {
  const picked = state.picked[state.tab];
  const size = [...picked.values()].reduce((sum, item) => sum + item.size, 0);
  const isJunk = state.tab === "junk";
  $("bar").hidden = !picked.size;
  $("mode").hidden = isJunk;
  $("remove").disabled = BUSY.includes(state.status.phase);
  $("remove").textContent = state.status.phase === "deleting" ? "Suppression…" : "Supprimer";
  const note = $("remove").disabled && state.status.phase !== "deleting" ? "Suppression possible à la fin de l'analyse"
    : isJunk || forever() ? "Suppression définitive" : "L'espace se libère quand vous videz la corbeille";
  $("summary").replaceChildren(
    el("b", { textContent: `${bytes(size)} sélectionnés` }),
    el("span", { textContent: `${count(picked.size, UNIT[state.tab])}. ${note}.` }));
}

// Suppression

const forever = () => document.querySelector("[name=mode]:checked").value === "forever";

function ask({ title, text, lines = [], ok, danger, cancel = true }) {
  $("dialog-title").textContent = title;
  $("dialog-text").textContent = text;
  $("dialog-list").replaceChildren(...lines.map((line) => el("li", { textContent: line })));
  $("dialog-ok").textContent = ok;
  $("dialog-ok").className = danger ? "danger" : "quiet";
  $("dialog-cancel").hidden = !cancel;
  const dialog = $("dialog");
  dialog.returnValue = "";
  dialog.showModal();
  (cancel ? $("dialog-cancel") : $("dialog-ok")).focus();
  return new Promise((resolve) => dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"), { once: true }));
}

function shorten(lines, limit = 60) {
  return lines.length > limit ? [...lines.slice(0, limit), `et ${count(lines.length - limit, "autre")}`] : lines;
}

async function removePicked() {
  const tab = state.tab, picked = state.picked[tab], permanent = tab === "junk" || forever();
  const size = bytes([...picked.values()].reduce((sum, item) => sum + item.size, 0));
  const what = count(picked.size, UNIT[tab]);
  const agreed = await ask({
    title: permanent ? `Supprimer définitivement ${what} ?` : `Mettre ${what} à la corbeille ?`,
    text: permanent ? `${size} seront effacés. Cette action est irréversible.` : `${size}. Vous pourrez les restaurer depuis la corbeille de Windows.`,
    lines: shorten([...picked.values()].map((item) => item.name)),
    ok: permanent ? "Supprimer définitivement" : "Mettre à la corbeille", danger: true,
  });
  if (!agreed) return;
  const ids = [...picked.keys()];
  state.status.phase = "deleting";
  render();
  const report = await state.api.remove(tab, ids, permanent);
  state.status = await state.api.status();
  TABS.forEach((name) => state.picked[name].clear());
  await Promise.all([loadDrives(), ...state.status.ready.map(load)]);
  render();
  const done = permanent ? "supprimés" : "mis à la corbeille";
  const skipped = report.skipped ? ` ${count(report.skipped, "fichier utilisé a été laissé", "fichiers utilisés ont été laissés")} en place.` : "";
  await ask({
    title: report.deleted ? `${bytes(report.size)} ${done}` : "Rien n'a été supprimé",
    text: (report.errors.length ? `${count(report.errors.length, "élément conservé", "éléments conservés")} :` : "Tout s'est bien passé.") + skipped,
    lines: shorten(report.errors.map((error) => `${error.name} : ${error.reason}`)), ok: "Fermer", cancel: false,
  });
}

// Démarrage

$("scan").onclick = toggleScan;
$("remove").onclick = removePicked;
$("dialog-ok").onclick = () => $("dialog").close("ok");
$("dialog-cancel").onclick = () => $("dialog").close();
$("mode").onchange = renderBar;
$("tabs").onclick = (event) => {
  const button = event.target.closest("button");
  if (button) { state.tab = button.dataset.tab; render(); $("list").scrollTop = 0; }
};
$("tabs").onkeydown = (event) => {
  const step = { ArrowRight: 1, ArrowLeft: TABS.length - 1 }[event.key];
  if (!step) return;
  state.tab = TABS[(TABS.indexOf(state.tab) + step) % TABS.length];
  render();
  document.querySelector(`[data-tab=${state.tab}]`).focus();
};

async function start(api) {
  state.api = api;
  await loadDrives();
  state.status = await api.status();
  render();
}

render();
if (new URLSearchParams(location.search).has("demo")) {
  document.head.append(el("script", { src: "demo.js", onload: () => start(demoApi) }));
} else if (window.pywebview?.api?.drives) start(window.pywebview.api);
else addEventListener("pywebviewready", () => start(window.pywebview.api), { once: true });
