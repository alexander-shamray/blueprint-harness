// The frame: the one place that reads the server, the address and the history, the switch of the pages and the head.
import { $, el, signed, sketch, day, spent, hinted, hush, lapse, icon, leads } from "./words.js";
import { NEW, LOOKS, mem, phone, inSight, tops, steady, listSpot, unfolded, opens } from "./record.js";
import { traced, weigh } from "./tasks.js";
import { conductPart, nightly, ran, startingPart, updatesPart, queueLines, nightPart, setPlaces } from "./lists.js";
import { seenYours, drafts, showYours } from "./owner.js";
import { warmed, showHeat, showResources } from "./resources.js";
import {
  standing, reading, chosen, session, opened, listAt, notePlace, settleLog, settleList, leavePlaces, listFree,
  bring, showWays, leave, stand, seek, bringOut, letGo, widen
} from "./journal.js";
import {
  off, gone, synced, bumped, only, chain, picked, tasks, level, showing, repaint, redraw, snap, pick, card, beneath,
  graph, readAnew, drag, grip
} from "./graph.js";
import { lookUp } from "./lookup.js";
import { renew } from "./renew.js";

// `owed` is what was chosen to wear here that storage has not taken: it holds in this tab until a write goes through or another tab's comes.
let saving = 0, owed = null;
// What is kept wins over what this tab wears, which another may have changed a moment ago; `next` is what this tab's reader has just chosen.
function write(next) {
  clearTimeout(saving); saving = 0;
  const due = next || owed ? { ...owed, ...next } : null;
  dress({ ...stored(), ...due });
  const now = { v: NEW.v, ...worn, page: place(), side: mem.side, resources: $("resources").open, help: !$("how").hidden, flat: level, off: [...off], gone: [...gone],
    only, synced, chain: chain ?? "", task: picked ?? "", bumped: bumped ?? "", find: $("find").value, cam: snap(),
    run: chosen?.key ?? "", stand: chosen ? "" : standing?.key ?? mem.stand, kind: $("kind").value, search: $("search").value,
    // Until a journal is open, what was kept of one is still to be used.
    ...reading() ? { agent: $("agent").value || "", session, read: notePlace(), follow: $("follow").checked } : { agent: mem.agent, session: mem.session, read: mem.read, follow: mem.follow },
    all: $("all").checked, archive: $("archive").open, unfolded: [...unfolded].slice(-200), seen: seenYours, drafts, list: listAt ?? listSpot(),
    ...Object.fromEntries(LOOKS.map(name => [name, $(name).value || mem[name]])) };
  owed = due;
  try { localStorage.setItem("viewer", JSON.stringify(now)); owed = null; for (const key of ["side", "flat", "legend"]) localStorage.removeItem(key); } catch {}
}
const save = () => { clearTimeout(saving); saving = setTimeout(() => write(), 300); };
// Whatever a reader does to the page is one of these. A scroll and a fold are also what the page does to itself as new
// data comes, which in a tab nobody is in is no reason to write over the record of the one in use.
for (const name of ["click", "change", "input", "keyup", "pointerup", "wheel", "scroll", "toggle"])
  addEventListener(name, () => { if (!["scroll", "toggle"].includes(name) || document.hasFocus()) save(); }, true);
addEventListener("pagehide", () => { if (saving) write(); });
// Another tab's choice is taken at once, and by a page that was put away as it comes back,
// unless it is owed a choice of its own. What a record does not name stays as it is.
const heed = () => dress({ ...stored(), ...owed });
addEventListener("storage", e => { if (e.key !== "viewer") return; owed = null; heed(); }); addEventListener("pageshow", e => { if (e.persisted) heed(); });

// The page, the task and the run stand in the address. What it names wins over the record, an empty name being none, and
// what it leaves out is as it was.
const PAGES = ["log", "graph", "search"], place = () => showing() ? "graph" : $("lookup").hidden ? "log" : "search";
const screenNow = () => place() !== "log" ? place() : opened ? "journal" : "list";
const address = () => `#${place() === "log" && opened ? "journal" : place()}&task=${encodeURIComponent(picked ?? "")}&run=${encodeURIComponent(chosen?.key ?? "")}`;
const named = () => { const [page, ...rest] = location.hash.slice(1).split("&"), names = new URLSearchParams(rest.join("&"));
  // A wide window writes `#log` over an open journal, so a phone led to that address opens it; one the page wrote itself has a state.
  const journal = page === "journal" || phone.matches && page === "log" && !!names.get("run") && history.state === null;
  return { page: page === "journal" ? "log" : PAGES.includes(page) ? page : null, journal, task: names.get("task"), run: names.get("run") }; };
// One click may change two of the three and is one step of the history. What the page changed by itself is none. A step keeps
// that it was made here, so that there is one to go back by, and any other address the page has stood at that it is the page's own. The page puts itself where it was, for it alone knows when that is drawn.
history.scrollRestoration = "manual";
let going = "";
function go(how) {
  if (!going) queueMicrotask(() => { const to = address(), by = going; going = "";
    if (to !== location.hash) { history[by](by === "pushState" || history.state || 0, "", to); if (by === "pushState" || document.hasFocus()) save(); }
    else if (history.state === null) history.replaceState(0, "", to); });
  if (going !== "replaceState") going = how;
}
// What the page had to let go of, said until another is chosen.
const losses = {};
const lose = (what, text = "") => { losses[what] = text; steady(() => { $("lost").textContent = Object.values(losses).filter(Boolean).join(" · "); }); };

// Everything the page reads comes through here. One that is not looked at asks nothing until it is, and a request that was
// under way as it came back to the front, whose connection may be gone, is made anew. `stood` is when an answer last came.
let stood = 0, front = new AbortController();
const SILENT = 30000, fronted = () => new Promise(done => addEventListener("visibilitychange", done, { once: true, capture: true }));
const afresh = () => { if (document.visibilityState === "visible") { const was = front; front = new AbortController(); was.abort(); } };
for (const name of ["visibilitychange", "online"]) addEventListener(name, afresh, true);
async function fetched(path) {
  while (document.visibilityState === "hidden") await fronted();
  const { signal } = front;
  try {
    const answer = await fetch(path, { signal: AbortSignal.any([signal, AbortSignal.timeout(SILENT)]) });
    return [answer, await answer.json()];
  } catch (e) { if (signal.aborted) return fetched(path); throw e; }
}
async function ask(path) {
  let got;
  try { got = await fetched(path); }
  catch (e) { lose("link", stood ? `Нет связи, показанное — на ${day(stood)}` : "Нет связи"); throw e; }
  const [answer, value] = got; stood = Date.now(); lose("link");
  if (!answer.ok) throw Object.assign(new Error(value.error), { told: true });
  return value;
}

// The one sign of the data, over every view: whether all of it was read, and lately. It opens the list of what the page is
// read from, what is wrong first. `broken` is what the page itself could not get, by its name.
const SERVER = "Сервер страницы", GRAPH = "Граф задач", broken = {};
function showSources() {
  const all = [...latest?.sources ?? [], ...Object.entries(broken).filter(([, wrong]) => wrong).map(([name, wrong]) => ({ name, wrong }))], bad = all.filter(s => s.wrong), button = $("data");
  // A server started before the page was changed sends none.
  button.hidden = !all.length; if (!all.length) { $("sources").hidden = true; return; }
  button.textContent = bad.length ? `прочитано не всё: ${bad.length}` : "данные свежие"; button.className = bad.length ? "wait" : "dim";
  opens(button, "sources", $("sources"), () => [...bad, ...all.filter(s => !s.wrong)].map(({ name, at, wrong, note }) => { const li = el("li", wrong ? "" : "dim");
    li.append(sketch("span", wrong ? "wait" : "ok", wrong ? "⚠" : "✓"), ` ${name}: ${[wrong || note, at ? `прочитано ${spent(at)} назад` : !wrong && !note && "читается при каждом ответе"].filter(Boolean).join(", ")}`); return li; }));
}
function toSources() { if ($("sources").hidden) $("data").onclick(); $("sources").scrollIntoView({ block: "nearest" }); $("data").focus({ preventScroll: true }); }
const breaks = (name, wrong = "") => { if ((broken[name] ?? "") !== wrong) { broken[name] = wrong; steady(showSources); } };

// A red `main` stops every launch in its repository, so it is said over both views, first of all.
function showRed(red = []) {
  $("red").hidden = !red.length;
  $("red").replaceChildren(...red.map(({ id, title, url, ready }) => { const line = el("div"), text = `${id} ${title}`;
    line.append(...signed("✗ main красный: "), url ? leads(text, url) : text, ` — держит готовых задач: ${ready}`); return line; }));
}

// The panel takes its height from the first answer. A graph laid out before that would have its room taken from under it, and
// a kept view would be fitted anew.
let panelDrawn = () => {};
const panelled = new Promise(done => { panelDrawn = done; });
// The newest answer about the runs, and the text of what was last drawn of it.
let latest = null, drawn = "";
async function runs() {
  try {
    const all = await ask(`/api/runs${$("all").checked ? "?all=1" : ""}`);
    latest = all; Object.assign(traced, all.links); weigh(all.nights); setPlaces(all.places);
    const { heat, page, ...rest } = all, text = JSON.stringify(rest) + Math.floor(Date.now() / 6e4) + chosen?.key;
    if (text !== drawn) {
      drawn = text;
      const conducts = open => all.conducts.filter(c => c.open === open).map(c => conductPart(c, all.tasks, all.yours?.conductor));
      const run = all.conducts.find(c => c.open), steps = run?.steps.filter(nightly) ?? [];
      // An open /deps night stands under its repository's one card, whatever that card is of, and has one of its own where there is none.
      const updates = Map.groupBy(all.nights.filter(n => n.open && n.deps), n => n.repo), updatesOf = repo => { const some = updates.get(repo) ?? []; updates.delete(repo); return some; };
      const nights = open => all.nights.filter(n => n.open === open && !(open && n.deps)).map(n => nightPart(n, all.tasks, steps.find(s => ran(s, n)), open ? updatesOf(n.repo) : []));
      const starting = steps.filter(s => !all.nights.some(n => (n.open || s.launched) && ran(s, n)));
      const now = conducts(true), past = [...conducts(false), ...nights(false)], live = [...nights(true), ...starting.map(s => startingPart(s, updatesOf(s.repo))), ...[...updates.values()].map(updatesPart)], repos = el("div", "repos");
      repos.append(...live); if (live.length) now.push(repos);
      if (run) now.push(...queueLines(run));
      const held = document.activeElement?.dataset?.key, said = hinted?.dataset.key, top = $("list").scrollTop;
      steady(() => {
        showRed(all.red);
        showResources(all); showYours(all.yours, all.tasks); showSources();
        $("runs").replaceChildren(...now.length ? now : [el("p", "dim", "Открытых запусков нет.")]);
        $("past").replaceChildren(...past);
        $("pastcount").textContent = String(past.length);
      });
      $("list").scrollTop = top;
      if (held) document.querySelector(`[data-key="${CSS.escape(held)}"]`)?.focus({ preventScroll: true });
      // A tooltip outlives neither its chip, which goes without a word, nor its being put away, which the focus given back undoes.
      if (said !== held || hinted?.isConnected === false) hush();
    } else if (heat && heat.at !== warmed) steady(() => showHeat(all));
    bringOut();
    settleList(); steady(showWays);
    letGo();
    stand(); breaks(SERVER); renew(page, write);
  } catch (e) { breaks(SERVER, e.told ? e.message : "не отвечает"); }
  panelDrawn();
  setTimeout(runs, 5000);
}
const split = $("split");
if (mem.side) document.body.style.setProperty("--side", `${mem.side}px`);
split.onpointerdown = e => { if (!e.button) split.setPointerCapture(e.pointerId); };
split.onpointermove = e => { if (split.hasPointerCapture(e.pointerId)) widen(e.clientX); };
split.ondblclick = () => { document.body.style.removeProperty("--side"); mem.side = 0; };
split.onkeydown = e => {
  const step = { ArrowLeft: -20, ArrowRight: 20 }[e.key];
  if (step) { e.preventDefault(); widen($("list").offsetWidth + step); }
};
// A separator that takes the focus has to say where it stands.
split.onfocus = split.onkeyup = () => split.setAttribute("aria-valuenow", Math.round(100 * $("list").offsetWidth / innerWidth));

function turnTo(to, at) {
  lapse();
  const from = place(), page = document.documentElement;
  if (to !== "log" && from === "log") leavePlaces();
  if (phone.matches) tops[from] = page.scrollTop;
  $("graph").hidden = to !== "graph"; $("lookup").hidden = to !== "search";
  // Nothing reads the graph while it is not shown, so nothing would take back that it was not read.
  if (to !== "graph") breaks(GRAPH);
  for (const part of [$("list"), split, document.querySelector("main")]) part.hidden = to !== "log";
  for (const [name, page] of [["tolog", "log"], ["tograph", "graph"]]) $(name).setAttribute("aria-pressed", String(to === page));
  document.documentElement.dataset.screen = screenNow(); go("pushState");
  if (phone.matches && to !== from) page.scrollTop = at ?? 0;
  if (to === "graph") { card(); redraw(); graph(); } else if (to === "search") { lookUp(); if (at == null) $("look").focus?.(); } else { settleList(); settleLog(); }
}
for (const [name, page] of [["tolog", "log"], ["tograph", "graph"]]) $(name).onclick = () => { if (place() !== page) turnTo(page); else if (phone.matches && page === "log") bring(false); };
// By the step that led here, as the phone's own Back does; a page opened at its address has none and goes to the list.
$("back").append(...signed("◂ Назад")); $("back").onclick = () => { if (history.state) return history.back(); go("replaceState"); bring(false); if (place() !== "log") turnTo("log"); };
$("pool").onclick = () => { if (!inSight($("resources"))) { bring(false); turnTo("log"); } $("resources").open = true; const head = document.querySelector('[data-key="card/agents"]'); head?.scrollIntoView({ block: "nearest" }); head?.focus({ preventScroll: true }); };
$("all").onchange = () => { drawn = ""; };
$("mine").onclick = () => { bring(false); turnTo("log"); unfolded.add("yours"); showYours(latest.yours, latest.tasks); listFree(); if (phone.matches) $("yours").scrollIntoView(); else $("list").scrollTop = 0; $("yours").focus({ preventScroll: true }); };
// The menu of the header. Its own Escape closes it and lets go of no task.
const themed = $("theme").querySelectorAll("input"), menuOpen = () => $("theme").matches(":popover-open");
const beside = () => { const { right, bottom } = $("themes").getBoundingClientRect(); $("theme").style.left = `${Math.max(8, right - 240)}px`; $("theme").style.top = `${bottom + 4}px`; };
function dress(next) {
  const was = Object.values(worn).join(); wear(next); if (was !== Object.values(worn).join()) repaint();
  for (const each of themed) each.checked = each.value === worn[each.name];
  // The bar over the page has the colour of the head in either theme.
  const tints = getComputedStyle(document.documentElement).getPropertyValue("--card").match(/#\w+/g) ?? [];
  barred.forEach(([bar], at) => { if (tints[at]) bar.content = tints[at]; });
}
for (const each of themed) each.onchange = () => write({ [each.name]: each.value });
$("theme").onbeforetoggle = e => { if (e.newState === "open") { hush(); beside(); } };
icon("themes", "◐", "Оформление"); dress(worn);
addEventListener("keydown", e => { if (e.key !== "Escape") return; if (menuOpen()) $("theme").hidePopover(); else if (hinted) hush(); else if (showing() && (picked || bumped)) pick(null); });
for (const name of ["keydown", "keyup"]) addEventListener(name, e => { if (e.key === "Shift" && !drag) grip(!level && e.shiftKey); });
addEventListener("resize", () => { redraw(); if (!$("found").hidden) beneath(); if (menuOpen()) beside(); });
// Back, forward, or an address typed over this one.
addEventListener("popstate", () => {
  const { page, journal, task, run } = named(); go("replaceState");
  if (page === "log") bring(journal);
  if (page && page !== place()) turnTo(page, phone.matches ? tops[page] : undefined);
  if (task != null && task !== (picked ?? "")) {
    pick(task || null);
    // Whether one the page does not hold is gone is for a new reading to say.
    if (picked && !tasks.has(picked)) readAnew();
  }
  if (run != null && run !== (chosen?.key ?? "")) { lose("run"); if (run) seek(run); else leave(); }
});

export {
  save, place, PAGES, screenNow, named, go, lose, ask, GRAPH, toSources, breaks, panelled, latest, drawn,
  runs, turnTo
};