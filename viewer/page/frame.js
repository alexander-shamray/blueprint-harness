// The frame: the one place that reads the server, the address and the history, the switch of the pages and the head.

const $ = id => document.getElementById(id);
// What a log says goes in as text alone, through textContent or append, and as the address of an http(s) link: a log
// can hold any markup.
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls;
  if (text != null) e.textContent = text; return e; };
// How each sign is drawn, on a square of 16 by 16 and in one stroke. The page writes a sign as its character, and this is the one
// place that knows its shape; one that is not here is shown as it is written.
const ICONS = { "▸": "M5.5 3.5v9l7-4.5z", "●": "M1.5 8.5h3l2-5 3 9 2-4h3", "?": "M5.2 6a2.8 2.8 0 1 1 4.2 2.4C8.4 9 8 9.5 8 10.5M8 13.3v.1", "✗": "M4 4l8 8M12 4l-8 8", "✓": "M3 8.5l3.5 3.5 6.5-7.5",
  "◆": "M8 2l6 6-6 6-6-6z", "⛓": "M6.5 9.5l3-3M7.5 4.5l1-1a2.8 2.8 0 0 1 4 4l-1 1M8.5 11.5l-1 1a2.8 2.8 0 0 1-4-4l1-1", "◷": "M8 2a6 6 0 1 0 0 12A6 6 0 1 0 8 2M8 4.5V8l2.5 1.5",
  "▤": "M3.5 2h6l3 3v9h-9zM6 8h4M6 11h4", "⚑": "M4 14.5V2.5h8.5l-2.5 3 2.5 3H4", "◌": "M6.4 2.2a6 6 0 0 1 3.2 0M12.8 4.4a6 6 0 0 1 1.2 3M13.3 10.8a6 6 0 0 1-2.3 2.4M8 14a6 6 0 0 1-3-.8M2.7 10.8a6 6 0 0 1-.7-3.2M3.2 4.4a6 6 0 0 1 .8-.8",
  "‖": "M5.5 3v10M10.5 3v10", "◎": "M8 2a6 6 0 1 0 0 12A6 6 0 1 0 8 2M8 5.8a2.2 2.2 0 1 0 0 4.4A2.2 2.2 0 1 0 8 5.8", "○": "M8 3a5 5 0 1 0 0 10A5 5 0 1 0 8 3", "↩": "M6 3L2.5 6.5 6 10M2.5 6.5H10a3.5 3.5 0 0 1 0 7H7",
  "↷": "M10 3l3.5 3.5L10 10M13.5 6.5H6a3.5 3.5 0 0 0 0 7h3", "⏳": "M4 2h8M4 14h8M5 2v2.5L8 8l3-3.5V2M5 14v-2.5L8 8l3 3.5V14", "⊘": "M8 2a6 6 0 1 0 0 12A6 6 0 1 0 8 2M3.8 3.8l8.4 8.4", "☑": "M13.5 8v5.5h-11v-11H10M5.5 7.5L8 10l5.5-6.5",
  "…": "M3 8h.1M8 8h.1M13 8h.1", "•": "M8 6.5a1.5 1.5 0 1 0 0 3A1.5 1.5 0 1 0 8 6.5", "■": "M3 3h10v10H3z", "⇡": "M8 10V2.5M4.5 6L8 2.5 11.5 6M3 13.5h10", "⚠": "M8 2.2L14.5 13.5h-13zM8 6.5v3M8 11.5v.1", "⟳": "M13 8a5 5 0 1 1-1.5-3.5L13 6M13 2.5V6H9.5",
  "⛨": "M8 1.8l5.5 2v4c0 3-2.3 5.2-5.5 6.4-3.2-1.2-5.5-3.4-5.5-6.4v-4z", "✱": "M8 2.5v11M3.2 5.2l9.6 5.6M12.8 5.2l-9.6 5.6", "∅": "M8 3a5 5 0 1 0 0 10A5 5 0 1 0 8 3M13.5 2.5l-11 11", "+": "M8 3v10M3 8h10", "−": "M3 8h10", "¶": "M12.5 2.5H6.5a3 3 0 0 0 0 6H8M8 2.5v11M11 2.5v11",
  "◂": "M10.5 3.5v9L3.5 8z", "◈": "M8 1.8l5.5 3v6.4l-5.5 3-5.5-3V4.8zM2.5 4.8l5.5 3 5.5-3M8 7.8v6.4", "▱": "M5 4h9.5L11 12H1.5z", "⛶": "M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10", "⌂": "M2 8l6-5.5L14 8M4 6.5v7h8v-7", "◐": "M8 2a6 6 0 1 0 0 12A6 6 0 1 0 8 2M8 2v12M8 5l3.7-1.7M8 8.5l5.9-1M8 12l4.5-2" };
// The same words with their signs drawn. A sign is one that stands by itself; its character stays in it as its description.
const signed = text => text.split(/(?<=^|\s)(\S)(?=\s|$)/).filter(Boolean).map(part => {
  if (!ICONS[part]) return part;
  const [svg, says, path] = ["svg", "desc", "path"].map(tag => document.createElementNS("http://www.w3.org/2000/svg", tag));
  svg.setAttribute("class", "icon"); svg.setAttribute("viewBox", "0 0 16 16"); svg.setAttribute("aria-hidden", "true"); says.textContent = part; path.setAttribute("d", ICONS[part]);
  svg.append(says, path); return svg; });
const sketch = (tag, cls, text) => { const e = el(tag, cls); e.append(...signed(text)); return e; };
// What stands where something is still being read.
const bones = n => { const e = el("div", "bones"); e.ariaHidden = "true"; e.append(...Array.from({ length: n }, () => el("span"))); return e; };
// The one table of a task's states: a sign, a colour, its name after one and after any other number, and what it means. The
// journal's numbers and chips, the graph's filters, marks and islands, and the card read it, so none of them can name or show
// a state otherwise, and no name of one is written elsewhere in the page. What asks for a hand comes right after what is in work.
// Amber, `wait`, and red are here and all over the page for what is wrong or asks somebody to act. A wait that ends by itself has neither.
const TASKS = { work: ["●", "run", "в работе", "в работе", "Её ведёт ночь"], owner: ["?", "own", "ждёт вас", "ждут вас", "Нужно ваше решение"],
  error: ["✗", "bad", "остановлена", "остановлены", "Ночь не справилась или main красный"],
  conductor: ["◆", "wait", "ответ нужен оркестратору", "ответ нужен оркестратору", "Её вернули из-за раннера, сети, проверки или синхронизации, или не сказано, что вам решать"], ready: ["▸", "ok", "готова", "готовы", "Её ничто не держит"],
  answered: ["✓", "rest", "ответ получен", "ответ получен", "Вы ответили, и её возьмёт следующая ночь, если ответ её не откладывает"],
  tasks: ["⛓", "rest", "ждёт задач", "ждут задач", "Её держит другая задача, группа или иное условие, кроме даты"],
  date: ["◷", "rest", "ждёт даты", "ждут даты", "Её черёд придёт в названный день"],
  files: ["▤", "rest", "ждёт файлов", "ждут файлов", "Её файлы держит идущая группа, или неизвестно, какие она тронет"],
  main: ["⚑", "wait", "ждёт зелёного main", "ждут зелёного main", "main красный, и запускается только его починка"],
  unplaced: ["◌", "rest", "не размещена", "не размещены", "Волну и группу ей выберет ночь"],
  paused: ["‖", "rest", "на паузе", "на паузе", "Отложена до дня, до условия или вами без срока"],
  tracking: ["◎", "track", "отслеживается", "отслеживаются", "Сама в работу не берётся"] };
const STATES = { running: ["●", "run", "идёт"], done: ["✓", "ok", "готово"], verified: ["✓", "ok", "слито"],
  "merged-claimed": ["●", "run", "проверяется слияние"], closed: ["✓", "dim", "закрыто"],
  returned: ["↩", "dim", "вернулась в очередь"], relaunch: ["●", "run", "перезапуск"],
  window: ["⏳", "dim", "ждёт лимита"], week: ["⏳", "dim", "ждёт недельного лимита"],
  account: ["✗", "bad", "ждёт входа в аккаунт"], "handed-back": ["?", "wait", "передано на решение"], conductor: TASKS.conductor, unmerged: ["⏳", "wait", "не слито, ждёт исправления"],
  yielded: ["⏳", "dim", "ждёт"],
  stopped: ["✗", "bad", "остановлено"], "crash-hand-back": ["✗", "bad", "упало"], "crashed-before-launch": ["✗", "bad", "не запустилось"],
  pending: ["○", "dim", "в очереди"], failed: ["✗", "bad", "не вышло"],
  superseded: ["↷", "dim", "заменена следующей синхронизацией"] };
const state = s => STATES[s] || ["○", "dim", s || "не начато"];
const KINDS = { run: "ночь", wait: "ожидание", ask: "вопрос" };
// What a wait is for, by its condition, in the case both "ждёт" and "ожидание" take.
const WAITS = { "pr-merged": s => `слияния PR ${s.repo}#${s.cond.number}`, "issue-closed": s => `закрытия ${s.repo}#${s.cond.number}`,
  "checks-green": s => `зелёных проверок PR ${s.repo}#${s.cond.number}`, "sync-pr-open": s => `PR синхронизации в ${s.repo}`,
  "dispatch-run-closed": s => `конца ночи, запущенной вами в ${s.repo}`, date: s => until(s.cond), "limit-reset": s => `сброса лимита ${until(s.cond)}` };
const clock = at => at ? new Date(at).toLocaleTimeString("ru", { hour12: false }) : "";
const day = at => at ? new Date(at).toLocaleString("ru", { dateStyle: "short", timeStyle: "short" }) : "";
// A bare date is its first minute here, and a Date reads it as UTC's.
const until = cond => day(/^\d{4}-\d\d-\d\d$/.test(cond.until) ? `${cond.until}T00:00` : cond.until);
const lasting = m => m < 60 ? `${m} мин` : `${Math.floor(m / 60)} ч ${m % 60} мин`;
const spent = (from, to) => from ? lasting(Math.round(((to ? new Date(to) : new Date()) - new Date(from)) / 6e4)) : "";
// How long a task has written nothing. Past QUIET minutes an executor may hang, as dispatch's hang watch counts
// silence, but a long build is as silent, and only that watch, which sees the commands, judges a hang. One that waits for CI
// or a merge is silent by its work, so its age is shown and never marked. The
// conductor waits on its steps and on the owner in silence, so its age is shown and never marked.
const QUIET = 15;
const quiet = (at, marked = true) => { if (!at) return null;
  const late = marked && Math.round((Date.now() - at * 1e3) / 6e4) >= QUIET;
  const e = sketch("span", late ? "wait" : "dim", `${late ? "⚠ " : ""}ответ ${spent(at * 1e3)} назад`);
  e.title = "Когда задача последний раз что-то записала в свой журнал"; return e; };
const FINISHED = ["done", "verified"];

// Where the reader was: one record, written once a change has settled and read as the page opens and never after, so that
// another tab's does not move this one, but for what it wears. Its fields here are what a page with no record opens with. A change of what one of
// them means takes the next `v`, and a record of another is dropped.
const NEW = { v: VERSION, page: "log", side: 0, resources: true, help: false, flat: false, off: ["tracking"], gone: [], only: false, synced: true,
  chain: "", task: "", bumped: "", find: "", cam: null, run: "", stand: "", agent: "", session: "", read: null, kind: "", search: "",
  follow: true, all: false, archive: false, unfolded: [], seen: [], drafts: {}, list: 0, look: "", lookrepo: "", lookrun: "", lookkind: "", lookdays: "7" };
const LOOKS = ["look", "lookrepo", "lookrun", "lookkind", "lookdays"];
function recall() {
  const found = { ...NEW }, kind = value => Array.isArray(value) ? "array" : typeof value;
  // Storage may be off, and it may hold anything.
  try {
    const text = localStorage.getItem("viewer"), kept = JSON.parse(text);
    if (kept?.v === NEW.v) for (const key in NEW) if (kind(kept[key]) === kind(NEW[key])) found[key] = kept[key];
    // What was kept before there was a record.
    if (text === null) Object.assign(found, { side: Number(localStorage.getItem("side")) || 0,
      flat: localStorage.getItem("flat") === "1" });
  } catch {}
  return found;
}
const mem = recall();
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
    ...reading() ? { agent: $("agent").value || "", session, read: spotted = readAt ?? spot(), follow: $("follow").checked } : { agent: mem.agent, session: mem.session, read: mem.read, follow: mem.follow },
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

// What scrolls a list or a journal: itself, but on a phone the page, which has one of them at a time. What is out of sight has
// no scroll, so none is read of it or given to it.
const phone = matchMedia("(max-width: 599px)"), inSight = box => box.checkVisibility();
const rolls = box => !phone.matches ? box : inSight(box) ? document.documentElement : { scrollTop: 0 };
// Where the pages a phone's reader left had been scrolled to.
const tops = {};
// Whether the head has gone up from over a list or a journal on a phone, whose reader is then at a place in it and not on the page.
const headGone = box => rolls(box).scrollTop + $("top").offsetHeight > box.offsetTop;
// What stands over a list or a journal may grow or shrink: the reader stays at the row they are at, and one at the head at the head.
function steady(change) {
  const box = phone.matches && [$("list"), $("log")].find(inSight); if (!box) return change();
  const roll = rolls(box), top = roll.scrollTop, was = headGone(box) ? box.offsetTop : 0;
  change(); roll.scrollTop = was ? top + box.offsetTop - was : top;
}
// The place in the list: in a phone's from the list's own top, or, with the head in sight, from the page's and below zero.
const listSpot = () => { const box = $("list"), { scrollTop } = rolls(box); return !phone.matches || !inSight(box) ? scrollTop : headGone(box) ? scrollTop + $("top").offsetHeight - box.offsetTop : -scrollTop; };

// The page, the task and the run stand in the address. What it names wins over the record, an empty name being none, and
// what it leaves out is as it was.
const PAGES = ["log", "graph", "search"], place = () => showing() ? "graph" : $("lookup").hidden ? "log" : "search";
const screenNow = () => place() !== "log" ? place() : opened ? "journal" : "list";
const address = () => `#${place() === "log" && opened ? "journal" : place()}&task=${encodeURIComponent(picked ?? "")}&run=${encodeURIComponent(chosen?.key ?? "")}`;
const named = () => { const [page, ...rest] = location.hash.slice(1).split("&"), names = new URLSearchParams(rest.join("&"));
  // A wide window writes `#log` over an open journal, so a phone led to that address opens it; one the page wrote itself has a state.
  const journal = page === "journal" || phone.matches && page === "log" && !!names.get("run") && history.state === null;
  return { page: page === "journal" ? "log" : PAGES.includes(page) ? page : null, journal, task: names.get("task"), run: names.get("run") }; };
// The entry last read, for a window that changes its width.
let spotted = null;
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

const unfolded = new Set(mem.unfolded);
// What waited for the owner when they last had the list of it open.
let seenYours = mem.seen;
// What was typed to answer with, by what it answers, until the answer is taken: { text, day, went, over, title }.
const drafts = mem.drafts ?? {};
// The journal on the right is the chosen one's, and with nothing chosen the one that is `standing` in: `standby` says which,
// by the newest answer about the runs, once `drift` answers in a row have named another.
let standing = null, drift = 0;
const reading = () => chosen ?? standing;
let met = 0, listed = "", chosen = null, cursor = 0, session = "", timer = 0, turn = 0, pull = "", missed = 0;
// Whether a phone has the journal on its screen and not the list.
let opened = false;
// Where the list and the log are to stand once they are there and shown; whether the whole log has come; the kept agent
// the server has not yet answered for; and whether the run is to be found in the list, and older runs were asked for to.
let listAt = mem.list, readAt = null, full = false, guest = "", sought = false, widened = false;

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

function task(key, query, parts, hasLog) {
  const b = el("button", "task");
  b.dataset.key = key; b.disabled = !hasLog; b.setAttribute("aria-current", String(chosen?.key === key));
  const top = el("span", "top");
  const name = el("b", "", parts.title); name.title = parts.title;
  top.append(sketch("span", parts.cls, parts.icon), ...parts.marks ?? [], name, el("span", "dim", parts.time));
  if (parts.quiet) top.append(parts.quiet);
  const info = el("span", "dim", parts.info);
  for (const count of parts.waited ?? []) info.append(" · ", count);
  const state = [info, ...parts.load ?? [], ...parts.warn ? [sketch("small", "wait last", parts.warn)] : [], ...parts.last ? [el("span", "dim last", parts.last)] : []];
  if (parts.last && parts.command) state.at(-1).title = parts.command;
  b.append(top);
  // What a card is at stands in `under` where its tasks come between, and the button is still described by it.
  if (parts.under) { parts.under.append(...state); b.setAttribute("aria-description", state.map(e => e.textContent).join(" · ")); } else b.append(...state);
  b.onclick = () => { choose({ key, query }); if (phone.matches) bring(true); };
  return b;
}

// The issue and the pull requests of each task, by its id, as the server's answers have told them: every address is its.
const traced = {};
// How each state of a pull request is told: a sign, a colour, a word and its tooltip. One that is open says nothing, unless its checks do.
const PULLS = { open: ["", "dim", "", "Открыт"], checks: ["⟳", "run", "проверки идут", "Открыт, проверки идут"], green: ["⏳", "wait", "ждёт слияния", "Открыт, проверки прошли"],
  red: ["✗", "bad", "проверки не прошли", "Открыт, проверки не прошли"], mending: ["●", "dim", "проверки не прошли, исправляет", "Открыт, проверки не прошли, и агент исправляет это"],
  merged: ["✓", "ok", "слит", "Слит в main"], closed: ["⊘", "dim", "закрыт без слияния", "Закрыт без слияния"], "": ["…", "dim", "неизвестен", "GitHub ещё не сказал, что с ним"] };
// Red checks are the ordinary work of an executor that is at them, and one it still works on does not wait for its merge.
const pullState = p => PULLS[p.now ? { red: "mending", green: "open" }[p.state] ?? p.state : p.state] ?? PULLS[""];
// The pull requests of these tasks: the newest, and at a press of the button after it the older ones before it, so that
// all stand in the order they were opened. Tasks with none have nothing here. Without a `key` there is no button, for a tooltip.
function pullsOf(ids, key) {
  const all = [...new Map(ids.flatMap(id => traced[id]?.pulls ?? []).map(p => [p.url, p])).values()].sort((a, b) => a.number - b.number);
  if (!all.length) return [];
  const box = el("span", "pulls"), older = all.slice(0, -1), own = `pulls/${key}`;
  const one = p => {
    const [icon, cls, word, says] = pullState(p), a = leads(`PR #${p.number}`, p.url), told = [a];
    a.title = [says, p.title, p.now && "Работа идёт в нём сейчас"].filter(Boolean).join("\n"); a.dataset.key = `${own}/${p.number}`;
    const say = (tag, cls, sign, word) => { const e = sketch(tag, cls, sign); e.append(el("span", "says", ` ${word}`)); told.push(" ", e); };
    if (word) say("span", cls, icon, word);
    // Of one alone there is nothing to tell it from.
    if (p.now && older.length) say("b", "run", "◂", "текущий");
    return told; };
  const row = pulls => pulls.flatMap((p, at) => at ? [" · ", ...one(p)] : one(p));
  if (older.length && key) {
    const more = el("button", "plain", `ещё ${older.length}`), rest = el("span");
    opens(more, own, rest, () => [...row(older), " · "]); box.append(rest, ...one(all.at(-1)), " ", more);
  } else box.append(...one(all.at(-1)));
  return [box];
}
// These tasks with the links to their issues, and after those of one newest pull request that one, once. A task with none stands
// alone, and a sync, which has no issue, is its pull request.
function waysOf(ids, key) {
  const parts = new Map();
  for (const id of ids.filter(id => traced[id])) { const by = traced[id].pulls.reduce((a, b) => a && a.number > b.number ? a : b, null)?.url ?? id; parts.set(by, [...parts.get(by) ?? [], id]); }
  return [...parts.values()].flatMap((some, at) => {
    const way = el("span", "way"), pulls = pullsOf(some, `${key}/${some.join(" ")}`);
    const issues = some.filter(id => traced[id].url).map(id => { const issue = leads(id.slice(id.indexOf("#")), traced[id].url); issue.title = `Задача ${id} на GitHub`; issue.dataset.key = `issue/${key}/${id}`; return issue; });
    way.append(...issues.flatMap((issue, at) => at ? [" · ", issue] : [issue]), ...issues.length && pulls.length ? [" → "] : [], ...pulls);
    return at ? [" ", way] : [way]; });
}
// A line of its own to each of these tasks, { id, name, title, url, waits }: its number, which leads to its issue, its whole title, and how many wait for it.
const linesOf = (rows, key) => rows.map(({ id, name, title, url, waits }) => {
  const line = el("div", "line"), number = url ? leads(name, url) : name;
  if (url) { number.title = `Задача ${id} на GitHub`; number.dataset.key = `issue/${key}/${id}`; }
  line.append(number, ` ${title}`); if (waits) line.append(" ", el("span", "dim", `ждут: ${waits}`)); return line; });
// How many open tasks wait for a card's, as the server counted them: those that wait directly and, in brackets, all of them.
const waitedSaid = w => `Открытых задач, которые ждут напрямую: ${w.near.length}${w.all > w.near.length ? `, на всех уровнях: ${w.all}` : ""}`;
function waitedOf(w) {
  if (!w?.all) return [];
  const count = el("span", "", `ждут: ${w.near.length}${w.all > w.near.length ? ` (${w.all})` : ""}`);
  count.title = [waitedSaid(w), ...w.near.map(t => `${t.id} ${t.title}`)].join("\n"); return [count];
}
// The same in words, for a phone, where a tap on the card opens the task and leaves its tooltip behind.
function waitedWords(w) {
  if (!w?.all) return [];
  const box = el("div", "waited"); box.append(waitedSaid(w), ...linesOf(w.near.map(t => ({ ...t, name: t.id })), "waited")); return [box];
}
// What a task takes of the machine, as its runner read it: the threads it kept busy over the last minute, and its memory. A
// tenth of the threads is little. A heavy task is at work as any other, so its mark is a word and no warning.
const inGigabytes = bytes => `${gigabytes(bytes)}\u00a0ГБ`, rounded = n => n >= 1 ? Math.round(n) : Math.round(n * 10) / 10;
const threads = n => `${number(rounded(n))}\u00a0${Number.isInteger(rounded(n)) ? plural(rounded(n), "поток", "потока", "потоков") : "потока"}`;
function takenOf(load) {
  if (!load) return [];
  const heavy = load.heavy.length > 0, line = el("span", `load ${!heavy && load.threads < load.of / 10 ? "dim" : ""}`), bar = el("span", "fill"), part = el("span");
  part.style.width = `${Math.min(100, 100 * load.threads / load.of).toFixed(1)}%`; bar.append(part); bar.ariaHidden = "true";
  line.append(bar, el("span", "", `${number(rounded(load.threads))} из ${load.of} потоков · ${inGigabytes(load.memory)}`), ...heavy ? [el("b", "", "тяжёлая")] : []);
  line.title = ["Сколько потоков процессора задача занимала за последнюю минуту, с программами, которые уже закончились, и сколько памяти занимает сейчас",
    load.programs.length && `Больше всего: ${load.programs.map(p => `${p.name} ${threads(p.threads)}, ${inGigabytes(p.memory)}`).join("; ")}`,
    `Время процессора с начала: ${lasting(Math.round(load.spent / 60))}`, heavy && "Тяжёлая: уже минуту занимает больше трети потоков или больше 8 ГБ памяти"].filter(Boolean).join("\n");
  return [line];
}
// The tasks at work, the heaviest of the heavy ones, and what the machine does for none of them, by the newest reading. Those
// with no figure yet are in the rest, which then says so.
function loadLines(nights) {
  const live = nights.flatMap(n => n.groups.filter(g => g.status === "running" && g.alive !== false).map(g => ({ ...g, ids: tasksOf(n, g) }))), read = live.filter(g => g.load);
  // By the bound each is past: 8 GB weigh as a third of the threads.
  const share = ({ load }) => Math.max(load.threads / load.of, load.heavy.includes("memory") ? load.memory / 2 ** 33 / 3 : 0), [most] = read.filter(g => g.load.heavy.length).sort((a, b) => share(b) - share(a));
  const lines = { heavy: null, rest: null }, line = (text, title) => { const e = el("span", "", text); e.title = title; return e; };
  if (most) lines.heavy = line(`больше всех: ${most.ids.map(id => id.slice(id.indexOf("#"))).join(", ")}, ${comma(threads(most.load.threads), most.load.heavy.includes("memory") && inGigabytes(most.load.memory))}`, `${most.ids.join(", ")}: ${most.title}`);
  const newest = read.map(g => g.load).filter(l => l.machine).sort((a, b) => new Date(b.at) - new Date(a.at))[0]?.machine;
  if (newest) { const { busy, docker, docker_memory: memory } = newest, none = Math.max(docker, busy - read.reduce((sum, g) => sum + g.load.threads, 0));
    lines.rest = line(comma(`вне задач: ${threads(none)}`, `из них Docker ${number(rounded(docker))} и ${inGigabytes(memory)}`, live.length > read.length && `с задачами без замера: ${live.length - read.length}`),
      "Что занято не задачами. Контейнеры, которые запустила задача, работают внутри машины Docker, и по задачам их не разделить"); }
  return lines;
}
// What the executor of each task in work is at and since when, by the task's id, as the last answer told it. What is not known is left out.
const STAGES = { write: "пишется", review: "в ревью", checks: "ждёт проверок CI", merge: "ждёт слияния" };
let doing = {};
const doingOf = nights => Object.fromEntries(nights.filter(n => n.open).flatMap(n => n.groups.filter(g => g.status === "running" && !g.sync).flatMap(g => {
  const lost = g.alive === false, word = lost ? groupState(g)[2] : STAGES[g.stage] ?? (g.launched ? TASKS.work[2] : ""), from = lost ? null : g.stage_since ?? g.launched;
  return word ? tasksOf(n, g).map(id => [id, { word: g.stage === "review" && g.rounds && !lost ? `${word}, круг ${g.rounds}` : word, from }]) : []; })));
function weigh(nights) { doing = doingOf(nights); }
const tasksOf = (n, g) => (g.sync ? [g.pr] : g.issues || []).map(number => `${n.repo}#${number}`);

const groupState = g => g.status === "running" && g.alive === false ? ["✗", "bad", "процесс не найден"] : state(g.status);

function groupTask(n, g) {
  const [icon, cls, word] = groupState(g);
  const over = g.status !== "running", ids = tasksOf(n, g), key = `${n.repo}/${n.run}/${g.id}`, led = ids.length && ids.every(id => traced[id]);
  // A record whose rows cannot be read has no title for each task, and its card is as that of one.
  const rows = ids.length > 1 ? ids.map((id, at) => ({ id, name: id.slice(id.indexOf("#")), title: g.tasks?.[at]?.title, url: traced[id]?.url, waits: g.waited?.each?.[id] })) : [], many = rows.length > 0 && rows.every(each => each.title);
  const info = [(g.landing ? "готов к слиянию, " : "") + (g.waits ? `${word} ${g.waits}` : word),
    ...led ? [] : [!many && (g.issues || []).map(i => `#${i}`).join(" "), g.pr && `PR #${g.pr}`], g.rounds && `ревью: ${g.rounds}`, g.tokens && `${(g.tokens / 1e6).toFixed(1)} млн токенов`, g.model]
    .filter(Boolean).join(" · ");
  const under = many ? el("div") : null;
  const row = task(key, { repo: n.repo, run: n.run, group: g.id }, { icon, cls, info, under,
    title: many ? `${ids.length} ${plural(ids.length, "задача", "задачи", "задач")} в одной работе` : g.title, waited: waitedOf(g.waited), time: over && !g.ended ? "" : spent(g.launched, g.ended), last: g.last || g.reason, command: g.command, marks: marksOf(g.tasks), load: takenOf(g.load),
    warn: g.squeezed ? `⚠ память сжимается часто: ${g.squeezed} ${plural(g.squeezed, "раз", "раза", "раз")} за 30 минут` : "",
    quiet: quiet(g.activity, !["checks", "merge"].includes(g.stage)) }, g.log);
  if (!led && !many) return row;
  // Beside the button and not in it, since a button holds no link; the frame round both is as good to press, but for a link.
  const box = el("div", "deal"), told = nodes => { const ways = el("div", "traced led-by"); ways.append(...nodes); return ways; };
  // Where each task has a line, its links are told again only beside a pull request.
  box.append(row, ...many ? [told(linesOf(rows, key)), under] : [], ...led && (!many || ids.some(id => traced[id].pulls.length)) ? [told(waysOf(ids, many ? `${key}/all` : key))] : []);
  if (g.log) box.onclick = e => { if (!e.target.closest("a, button")) row.click(); };
  return box;
}

// Rows under one line, what is finished under its number. The list is drawn again and again, so what was opened is kept by key.
function folded(key, rows, name = `Готово: ${rows.length}`) {
  if (!rows.length) return [];
  const fold = el("details"), head = el("summary", "dim", name);
  head.dataset.key = key; fold.open = unfolded.has(key);
  fold.ontoggle = () => { unfolded[fold.open ? "add" : "delete"](key); };
  fold.append(head, ...rows);
  return [fold];
}

function stepLine(s) {
  const [icon, cls, word] = state(s.status), what = WAITS[s.cond?.type]?.(s);
  if (!what) return sketch("div", cls, `${icon} ${s.id} ${s.repo || ""} ${KINDS[s.kind] || ""} — ${word}`);
  if (s.status !== "running") return sketch("div", cls, `${icon} ${s.id} ожидание ${what} — ${word}`);
  const limit = s.cond.until && !["date", "limit-reset"].includes(s.cond.type) ? ` (не дольше ${until(s.cond)})` : "";
  return sketch("div", "dim", `⏳ ${s.id} ждёт ${what}${limit}`);
}

// The server has one state for all that waits, and the part of what stands says for what.
const HELD = ["conductor", "answered", "tasks", "date", "files", "main", "unplaced"], stateOf = t => t.state !== "waits" ? t.state : HELD.includes(t.part) ? t.part : "tasks";
const FRESH = ["•", "text", "новая", "только новые", "Точка у знака: ни одна ночь её ещё не брала"];
// A harness sync is square, in the colour and with the sign of its state, and Dependabot's pull requests are a number.
const SYNC = ["■", "text", "синхронизация", "синхронизации", "Квадратный знак: открытый pull request, который приносит новый harness; цвет и знак — его состояние"];
const BUMPS = ["⇡", "dim", "обновления от Dependabot", "число над островом: открытые pull request'ы Dependabot; щелчок по нему откроет их список"];
// A row of the table with its name as it opens a line.
const capital = text => text[0].toUpperCase() + text.slice(1), titled = ([sign, cls, one, many, means]) => [sign, cls, one, capital(many), means];
// A chip of either page: a sign, a name and how many. What it means is its tooltip.
function chip([sign, cls, , name, means], count, loud = false) {
  const b = el("button", loud ? `chip ${cls}` : "chip"), mark = sketch("span", cls, sign);
  b.type = "button"; mark.ariaHidden = "true"; b.append(...sign ? [mark, " "] : [], `${name} `, el("b", "", String(count)));
  return means ? hint(b, means) : b;
}
// A tooltip the pointer and the keyboard alike bring out, which a `title` is not. An `icon` has no name but it.
let hinted = null;
// Whether the last thing done here was done by a finger, and the clock of a tooltip a tap brought out, which nothing else has.
let touched = false, passing = 0;
const LINGERS = 5000;
const hush = () => { clearTimeout(passing); passing = 0; hinted = null; $("hint").hidden = true; };
const lapse = () => { if (passing) hush(); };
for (const name of ["pointerover", "pointerdown", "keydown"]) addEventListener(name, e => { touched = e.pointerType === "touch"; }, true);
function attend() {
  if (!hinted) return;
  const box = $("hint"), at = hinted.getBoundingClientRect(), below = at.bottom + 4, room = below + box.offsetHeight <= innerHeight;
  box.style.left = `${Math.max(4, Math.min(at.left, innerWidth - box.offsetWidth - 4))}px`; box.style.top = `${room ? below : Math.max(4, at.top - box.offsetHeight - 4)}px`;
}
addEventListener("scroll", () => { if (passing) hush(); else attend(); }, true); addEventListener("resize", attend);
for (const name of ["visibilitychange", "pagehide"]) addEventListener(name, lapse);
// What does something of its own when it is tapped. A row that opens has its handler on itself, and not for what it opened.
const ACTS = "a, button, input, select, textarea, summary, label, [role=separator]";
const acts = e => { for (let at = e; at?.matches && !at.matches(".more"); at = at.parentElement) if (at.onclick || at.matches(ACTS)) return true; return false; };
// Whether a title stands whole beside what it is of, where a tooltip would only say it again.
const legible = e => (e.parentElement ?? e).innerText?.includes(e.title) && e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight;
// A finger brings no `title` out by standing over it, so its tap does, where the tap does nothing else.
addEventListener("click", e => { const tap = e.pointerType === "touch", of = tap && !acts(e.target) && e.target.closest?.("[title]");
  if (hinted && (tap || !hinted.contains(e.target))) hush();
  if (of?.title && !legible(of)) { hinted = of; $("hint").textContent = of.title; $("hint").hidden = false; attend(); passing = setTimeout(hush, LINGERS); } });
function hint(e, text, attribute = "aria-description") {
  const say = () => { if (touched) return; hush(); hinted = e; $("hint").textContent = text; $("hint").hidden = false; attend(); };
  e.setAttribute(attribute, text); e.onpointerenter = e.onfocus = say; e.onpointerleave = e.onblur = hush;
  if (hinted === e) say();
  return e;
}
const icon = (id, sign, name) => { $(id).replaceChildren(...signed(sign)); hint($(id), name, "aria-label"); };

// The four numbers of a run, a repository and a closed run, of which a far island has the first three, in the order of what can be acted on: the sign, its
// colour, and the word after one and after any other number. A server started before the page was changed sends none, and a
// list it could not read leaves out what it holds. Every place takes them from `summed`, the narrow ones without the words.
const NUMBERS = { ready: TASKS.ready, running: TASKS.work,
  standing: ["⊘", "rest", "стоит", "стоят"], done: ["☑", "dim", "выполнено", "выполнено"] };
const summed = counts => Object.entries(NUMBERS).map(([name, [sign, cls, one, many]]) => { const n = counts?.[name];
  return { name, sign, cls, n, word: n % 10 === 1 && n % 100 !== 11 ? one : many, beside: BESIDE[name]?.(counts ?? {}) ?? [], about: ABOUT[name](counts ?? {}) }; });
// What stands beside a number, [class, text] each: the agents where they are not as many as the tasks; and the day's, what is
// the run's own, what is the others', and what was filed, which is said as soon as the server tells of it, unread or not. A
// repository that has a line of its own under the numbers, for its list or for its age, is not said to be on its way.
const BESIDE = { running: ({ running, agents }) => agents == null || agents === running ? [] : [["crew", `${agents} ${plural(agents, "агент", "агента", "агентов")}`]],
  done: ({ done_today: own, others, filed, untold, unread: lost, stale }) => [...own || others || filed !== undefined ? [["", `сегодня ${own ?? 0}${others ? ` (+${others} ${plural(others, "сторонняя", "сторонних", "сторонних")})` : ""}`]] : [],
    ...filed !== undefined ? [["came", `заведено ${filed?.length ?? "н/д"}${untold?.some(name => !lost?.includes(name) && !(stale && (stale.repos ?? untold).includes(name))) ? ", ещё читается" : ""}`]] : []] };
// What each number counts, for its tooltip.
const ABOUT = { ready: () => "Задачи, которые свободный агент может начать сейчас", standing: () => "Остальные открытые задачи: каждая чего-то ждёт",
  running: ({ agents, syncing, crews = [] }) => ["Задачи, которые ведут агенты или которые в списке задач уже взяты", agents != null && `Агентов: ${agents}${syncing ? `, из них с синхронизацией: ${syncing}` : ""}`,
    ...crews.map(({ repo, group, tasks }) => `${repo}, группа ${group}, один агент: ${tasks.join(", ")}`)].filter(Boolean).join("\n"),
  done: ({ done, done_today: own, others, untold, filed, filed_paused, filed_since }) => [`Задачи, которые выполнил запуск: ${done}, из них сегодня: ${own ?? 0}`,
    others != null && `Сторонние: ${others}. Закрыты на GitHub сегодня, но не запуском: вручную, как повтор или другой сессией`, filed && `Заведены на GitHub сегодня, вместе с уже закрытыми: ${filed.length}${filed_paused ? `, из них ${TASKS.paused[3]}: ${filed_paused}` : ""}`, filed_since != null && `Заведены с начала общего запуска: ${filed_since}`,
    filed && others != null && !untold && balance(filed.length - (own ?? 0) - others), untold && unread(untold)].filter(Boolean).join("\n") };
// Whether the day made the work more or less, which one repository nobody has read leaves unknown.
const balance = more => more ? `За день задач стало ${more > 0 ? "больше" : "меньше"} на ${Math.abs(more)}` : "За день заведено столько же, сколько закончено";
const unread = names => `Сторонние и заведённые сегодня не прочитаны: ${names.join(", ")}`;
const numbered = counts => summed(counts).filter(({ n }) => n != null);
const figure = ({ name, sign, cls, n, word, beside, about }, tag = "span") => { const cell = el(tag, `num${{ ready: " lead", done: " quiet" }[name] ?? ""}`), mark = sketch("span", cls, sign);
  // One that is not known keeps its place in the row.
  if (n == null) return cell;
  const line = el("span", "line"), day = el("small", "day"), said = beside.map(([kind, text]) => el(name === "done" ? "span" : "small", kind, text));
  mark.ariaHidden = "true"; line.append(mark, ` ${word}`); cell.append(el("b", "", String(n)), " ", line);
  if (name === "done") { if (said.length) { day.append(...said.flatMap((part, at) => at ? [" ", part] : [part])); cell.append(" ", day); } } else cell.append(...said.flatMap(part => [" ", part]));
  cell.title = about; return cell; };
// The state each part of what stands is of, where the two are not called alike. The server gives the parts the most first.
// LOUDEST alone are coloured whole.
const PARTS = { stopped: "error" }, partOf = name => { const row = TASKS[PARTS[name] ?? name]; return row ? titled(row) : ["…", "dim", name, name, ""]; };
const LOUDEST = ["owner", "stopped"];
// What is told beside the numbers and is in none of them: a sync has no issue, and a tracked issue is not taken into work.
const ASIDE = { tracking: TASKS.tracking[3], syncing: "синхронизаций идёт", syncs: "открытых синхронизаций" };
// How severe a task is, the highest first: the badge's word, and what it means. An issue with no such label is told from one
// whose labels were not read, which is also what a server started before the page was changed leaves it with.
const GRADES = { critical: ["critical", "важность critical"], high: ["high", "важность high"], medium: ["medium", "важность medium"], low: ["low", "важность low"],
  none: ["—", "без метки важности"], unread: ["н/д", "метки не прочитаны"] };
// What is about no issue has no severity to read: it is in no count, and goes before them all.
const gradeOf = t => t.apart ? "" : t.severity === "" ? "none" : t.severity in GRADES ? t.severity : "unread", graver = (a, b) => Object.keys(GRADES).indexOf(gradeOf(a)) - Object.keys(GRADES).indexOf(gradeOf(b));
const SORTS = { security: ["⛨", "безопасность"], bug: ["✱", "ошибка"], "test-gap": ["∅", "пробел в тестах"], enhancement: ["+", "улучшение"], documentation: ["¶", "документация"] };
const graded = t => [GRADES[gradeOf(t)]?.[1], SORTS[t.kind]?.[1]].filter(Boolean).join(", ");
// The badge and the sign of the kind of these tasks, by the gravest of them; of several, the tooltip names each one's own.
function marksOf(tasks) {
  if (!tasks?.length) return [];
  const [top] = [...tasks].sort(graver), sort = SORTS[top.kind], badge = el("span", `grade ${gradeOf(top)}`, GRADES[gradeOf(top)][0]), kind = sketch("span", "kind", sort?.[0] ?? "");
  const says = (e, text) => { e.title = text; e.setAttribute("role", "img"); e.setAttribute("aria-label", text); };
  says(badge, tasks.length > 1 ? tasks.map(t => `${t.id}: ${graded(t)}`).join("\n") : GRADES[gradeOf(top)][1]);
  if (sort) says(kind, sort[1]);
  return [badge, kind];
}
// Every list of tasks: a row each, the gravest first and then in the order given; where reasons differ, under each reason,
// the reason of the gravest first. What all have in common, their repository
// and their reason, is on no row. What was filtered and opened is kept by key, as a fold is. A list with an `order` of
// reasons is of no one repository's place: its reasons stand in that order, each with its count, and a row always says what
// repository it is of, how long it has waited and, opened, what its `fill` gives. One that is `bare` is its rows alone.
const FIRST = 10;
function taskList(key, ids, about, { order, bare, able = [] } = {}) {
  const parted = id => { const at = id.search(/[# ]/); return at < 0 ? ["", id] : [id.slice(0, at), id.slice(at).trim()]; }, placed = t => order ? order.indexOf(t.why) : 0;
  const all = ids.map(id => ({ id, ...about[id] })).sort((a, b) => placed(a) - placed(b) || graver(a, b)), several = new Set(all.map(t => parted(t.id)[0])).size > 1;
  const traces = t => (t.tasks?.map(each => each.id) ?? [t.id]).filter(id => traced[id]?.pulls.length);
  // Its stage, or how long it has stood where that is known and no line of its own says it.
  const at = t => doing[t.id] ?? (t.since && !t.late && !t.rerun ? { word: "ждёт", from: t.since } : able.includes(t.id) ? { word: TASKS.ready[2] } : null);
  const why = t => t.why ?? "", shared = !order && all.every(t => why(t) === why(all[0])), present = Object.keys(GRADES).filter(name => all.some(t => gradeOf(t) === name));
  const box = el("div", "tasks"), tally = el("div", "tally"), rows = el("ul", "jobs"), more = el("button", "plain dim"), only = name => `${key}/only/${name}`;
  const row = t => {
    const li = el("li", "job"), [home, number] = parted(t.ref ?? t.id), repo = home || t.repo, where = el("span", "where"), name = el("button", "plain name", t.title || t.id), own = `${key}/row/${t.id}`, open = () => unfolded.has(own);
    if (repo && (several || order)) { const of = el("small", "", repo); of.title = repo; where.append(of, " "); }
    where.append(t.url ? leads(number, t.url) : !home || number.startsWith("#") ? number : "без номера");
    const rest = el(t.fill ? "div" : "small", "more"); opens(name, own, rest, t.fill ?? (() => [[graded(t), t.resume && resumes(t)].filter(Boolean).join(" · ")])); li.append(...t.apart ? [el("span"), el("span")] : marksOf(t.tasks ?? [t]), where, name);
    const now = at(t); if (now) { const said = el("small", "doing", [now.word, spent(now.from)].filter(Boolean).join(" · ")); said.title = [said.textContent, now.from && `с ${day(now.from)}`].filter(Boolean).join(", "); li.append(said); }
    li.append(...pullsOf(traces(t), own));
    if (order) { const age = el("span", "age", t.age); age.title = t.from ?? ""; li.append(age); }
    // Opened, the title is whole where it stands.
    hint(name, t.title || t.id); const say = name.onfocus, act = name.onclick;
    name.onfocus = name.onpointerenter = () => { if (!open()) say(); }; name.onclick = () => { act(); if (open()) hush(); };
    // The title is the row's button, and the rest of the row but a link is as good to press.
    li.onclick = e => { if (!e.target.closest("a, button, .more")) name.click(); };
    if (t.late || t.rerun) { const late = el("small", "more"); late.append(...lateFor(t)); li.append(late); }
    li.append(rest); return li; };
  const draw = () => {
    const lone = !bare && present.find(name => unfolded.has(only(name))), some = lone ? all.filter(t => gradeOf(t) === lone) : all;
    const seen = bare || unfolded.has(`${key}/more`) ? some : some.slice(0, FIRST), by = new Map();
    for (const t of seen) { const cause = shared ? "" : why(t); by.set(cause, [...by.get(cause) ?? [], t]); }
    // A row with no reason stands under nobody else's.
    rows.replaceChildren(...[...by].sort(([a], [b]) => !!a - !!b).flatMap(([cause, those]) => [...cause && !bare ? [el("li", "cause", order ? `${cause}: ${some.filter(t => why(t) === cause).length}` : cause)] : [], ...those.map(row)]));
    for (const b of buttons) b.setAttribute("aria-pressed", String(b.dataset.key === only(lone)));
    more.hidden = some.length <= FIRST; more.textContent = seen.length < some.length ? `ещё ${some.length - FIRST}` : `только первые ${FIRST}`; };
  const buttons = present.map(name => { const b = el("button", "plain", `${GRADES[name][name === "unread" || name === "none" ? 1 : 0]} ${all.filter(t => gradeOf(t) === name).length}`);
    b.type = "button"; b.dataset.key = only(name);
    b.onclick = () => { const on = unfolded.has(only(name)); present.forEach(each => unfolded.delete(only(each))); if (!on) unfolded.add(only(name)); draw(); }; return b; });
  more.type = "button"; more.dataset.key = `${key}/more`; more.onclick = () => { unfolded[unfolded.has(`${key}/more`) ? "delete" : "add"](`${key}/more`); draw(); };
  tally.append(...buttons.flatMap((b, at) => at ? ["·", b] : [b])); draw();
  if (bare) { box.append(rows); return box; }
  box.append(tally, ...shared && all.length && why(all[0]) ? [el("div", "dim", why(all[0]))] : [], rows, more);
  return box;
}
// How long the conductor has let one of its own stand, once that is too long, or that it has had the checks run again.
const again = r => `проверка идёт повторно, попытка ${r.try} из ${r.of}`;
const lateFor = t => t.rerun ? [" ", el("span", "run", again(t.rerun))] : t.late ? [" ", sketch("span", "bad", `⚠ без ответа ${spent(t.since)}`)] : [];
const resumes = t => `Вернуть в работу, когда: ${t.resume}`;
// A button that shows and hides `box`, filled as it opens. What was opened is kept by key, as a fold is, and only what a
// reader opened moves: the box that new data brings in its place does not.
function opens(button, key, box, fill) {
  const show = () => { const on = unfolded.has(key); button.setAttribute("aria-expanded", String(on)); box.hidden = !on; box.replaceChildren(...on ? fill() : []); };
  button.type = "button"; button.dataset.key = key; button.onclick = () => { unfolded[unfolded.has(key) ? "delete" : "add"](key); box.dataset.opened = ""; show(); };
  show();
}
// The head of a run or a repository's card, one for both: the name, `since`, [its words, its tooltip], and, while it is open,
// the numbers with what is in none of them. Under it stand the tasks each number opens.
// The day is told only where it is another; the tooltip has it whole.
const startedAt = at => at && `с ${new Date(at).toLocaleString("ru", { ...today(at) ? {} : { day: "2-digit", month: "2-digit" }, hour: "2-digit", minute: "2-digit" })}`;
function headOf(name, [words, tip], counts, key, about) {
  const head = el("div", "head"), h = el("h2", "", `${name} `), small = el("small", "", words); small.title = tip ?? ""; h.append(small); head.append(h);
  if (!counts) return [head];
  const { cells, aside, boxes } = summary(counts, key, about), row = el("div", "figures"); row.append(...cells);
  if (aside) { const line = el("small", "aside", aside); line.title = aside; head.append(line); }
  head.append(row, ...lacking(counts, key)); return [head, ...boxes];
}
// The number of each figure as it was last shown, for one that has changed to be seen to.
const shownOnce = new Map();
// The numbers, each of which opens the tasks it counts; that of the done has what was filed today for a second list.
function summary(counts, key, about = {}) {
  const boxes = [], cells = summed(counts).map(one => {
    const own = `sum/${key}/${one.name}`, ids = { ready: counts?.able, running: counts?.busy, done: counts?.past }[one.name], standing = one.name === "standing",
      told = cell => { if (one.n != null) { if ((shownOnce.get(own) ?? one.n) !== one.n) cell.firstChild.className = "changed"; shownOnce.set(own, one.n); } return cell; }, filed = one.name === "done" && counts?.filed?.length ? counts.filed : null;
    if (one.n == null || !filed && !(one.n && (standing ? counts.parts : ids?.length))) return told(figure(one));
    const cell = figure(one, "button"), box = el("div", standing ? "reasons" : "parts");
    opens(cell, own, box, () => standing ? shares(counts.parts, key, about) : [...ids?.length ? [taskList(own, ids, about)] : [],
      ...filed ? [el("div", "filed", `Заведены сегодня: ${filed.length}`), taskList(`${own}/filed`, filed, about, { able: counts.able })] : []]); boxes.push(box); return told(cell); });
  const aside = Object.entries(ASIDE).filter(([name]) => counts[name]).map(([name, word]) => `${word} ${counts[name]}`).join(" · ");
  return { cells, aside, boxes };
}
// Under the numbers, what they lack, a line each in plain words; pressed, it opens the list of the sources, where the reason is.
function lacking({ stale, unread: lost }, key) {
  return Object.entries({ stale: stale && `GitHub ${stale.held ? "не спрашивают из-за лимита" : "не отвечает"} ${startedAt(stale.at)}, числа на это время${stale.repos ? `: ${stale.repos.join(", ")}` : ""}`,
    lost: lost && `Без задач ${lost.join(", ")}: ${lost.length > 1 ? "списки не читаются" : "список не читается"}` }).filter(([, text]) => text).map(([name, text]) => {
    const line = el("button", "plain lack", text); line.type = "button"; line.dataset.key = `${name}/${key}`; line.onclick = toSources; return line; });
}
// What stands, as a bar of its shares and a chip for each part, which opens the list of its tasks under all the chips. A part
// this page does not know yet is told by its name, or the sum would not hold.
function shares(parts, key, about) {
  const bar = el("div", "shares"), row = el("div", "chips"), lists = [];
  bar.ariaHidden = "true";
  for (const name of Object.keys(parts).filter(name => parts[name].length)) {
    const named = partOf(name), own = `part/${key}/${name}`, n = parts[name].length;
    const piece = el("span", named[1]), b = chip(named, n, LOUDEST.includes(name)), box = el("div", "parts");
    piece.dataset.part = name; piece.style.flexGrow = n; piece.title = `${named[3]}: ${n}`;
    opens(b, own, box, () => [taskList(own, parts[name], about)]);
    bar.append(piece); row.append(b); lists.push(box);
  }
  return [bar, row, ...lists];
}
// A closed run in one line: what it left standing, how many it finished, and how it ended, by the words of the states.
function ending(started, counts, words, whole) {
  const left = new Map();
  for (const word of words) left.set(word, (left.get(word) ?? 0) + 1);
  return [day(started), ...numbered(counts).map(({ n, word }) => `${n} ${word}`), [...left].map(([word, n]) => `${word} ${n}`).join(", ") || whole].filter(Boolean).join(" · ");
}

// What waits for the owner, as the server has judged it: one line until it is opened, and then rows under what each asks of
// them. An opened row takes an answer where the server says so in its `reply`, and the conductor records it.
const dayOnly = at => /^\d{4}-\d\d-\d\d$/.test(at), since = at => dayOnly(at) ? new Date(`${at}T00:00`).toLocaleDateString("ru") : day(at);
const plural = (n, one, few, many) => n % 10 === 1 && n % 100 !== 11 ? one : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? few : many;
const waited = at => { const m = Math.max(0, Math.round((Date.now() - new Date(dayOnly(at) ? `${at}T00:00` : at)) / 6e4)); return m < 2880 ? lasting(m) : `${Math.floor(m / 1440)} дн`; };
const ASKS = { answer: "Нужен ваш ответ", hand: "Сделать самому", day: "К дате" };
// What an opened row says under its title.
function askedOf(item, tasks, desk) {
  const name = item.question || !item.title ? item.title : item.what, held = item.held ?? [], about = el("small");
  const holds = held.length ? [`держит ${held.length} ${plural(held.length, "задачу", "задачи", "задач")}: `, ...held.flatMap((id, at) => {
    const t = tasks[id], one = t?.url ? leads(id, t.url) : el("span", "", id); if (t?.title) one.title = t.title; return [at ? ", " : "", one]; })] : [];
  // The row has the links of one task, and of several which pull request is whose is told here.
  const several = (item.tasks ?? []).length > 1 && item.tasks.map(t => t.id);
  const parts = [[(item.tasks ?? []).length === 1 && graded(item.tasks[0])], [item.pr && !(item.tasks ?? []).some(t => traced[t.id]?.pulls.some(p => p.url === item.pr.url)) && leads(`PR #${item.pr.number}`, item.pr.url)], several && waysOf(several, `asked/${item.id}`), [item.question], [item.day ? `ждёт до ${since(item.day)}` : item.since && `с ${since(item.since)}`],
    holds, [item.steps && `держит ${item.steps} ${plural(item.steps, "шаг", "шага", "шагов")} запуска`]].filter(part => part && part[0]);
  about.append(...parts.flatMap((part, at) => at ? [" · ", ...part] : part));
  const lines = [...name ? [el("div", "", name)] : [], about];
  if (item.command) {
    const row = el("div", "owed"), code = el("code", "", item.command), copy = el("button", "", "Скопировать");
    copy.type = "button"; copy.dataset.key = `copy/${item.id}`;
    copy.onclick = async () => { try { await navigator.clipboard.writeText(item.command); copy.textContent = "Скопировано"; } catch { getSelection().selectAllChildren(code); copy.textContent = "Выделено"; } };
    row.append(code, copy); lines.push(row);
  }
  return [...lines, ...replyTo(item, desk)];
}
// A question's number is its run's, and an issue's stays.
const draftOf = (desk, to) => /^Q\d+$/.test(to) ? `${desk.run}/${to}` : to;
const CLOSED = { approve: "Здесь не одобряют: ответьте на запрос Claude Code, в терминале или в Telegram.", run: "Открытого запуска нет, и принять ответ отсюда некому: ответьте в терминале.",
  scope: "Этого репозитория нет в открытом запуске: ответьте в терминале.", phone: "Здесь только читают: ответьте в Telegram или с ноутбука." };
// The cards that take an answer, by the same key as their drafts. Each is made once and moved as the list is drawn anew, so
// that what is being typed, and the place in it, stays.
const replies = new Map();
function replyTo(item, desk) {
  const { to, issue, closed } = item.reply ?? {};
  // A server started before the page was changed takes no answer.
  if (!to) return [];
  if (closed || !desk) return CLOSED[closed || "run"] ? [el("div", "", CLOSED[closed || "run"])] : [];
  if (!TOKEN) return [el("div", "", CLOSED.phone)];
  const key = draftOf(desk, to);
  // A question asked of an issue goes on with what was typed about the issue.
  if (key !== issue) for (const kept of [replies, { get: at => drafts[at], has: at => at in drafts, set: (at, value) => { drafts[at] = value; }, delete: at => { delete drafts[at]; } }])
    if (kept.has(issue) && !kept.has(key)) { kept.set(key, kept.get(issue)); kept.delete(issue); }
  if (!replies.has(key)) replies.set(key, replyCard());
  const card = replies.get(key); card.show(key, item, desk);
  return [card.box];
}
function replyCard() {
  const box = el("div", "reply"), why = el("div"), choices = el("div", "reply"), text = el("textarea"), left = el("small", "dim"), act = el("div", "act"), day = el("input"), off = el("label", "", "Отложить до "), send = el("button", "", "Отправить"), says = el("div");
  let key = "", item = null, desk = null, sending = false, wrong = "";
  text.rows = 3; text.placeholder = "Ваш ответ"; text.ariaLabel = "Ваш ответ"; day.type = "date"; send.type = "button"; says.setAttribute("role", "status"); off.append(day);
  const typed = () => {
    const draft = { ...drafts[key], text: text.value, day: day.value, title: item.what || item.title };
    if (text.value || day.value || draft.went) drafts[key] = draft; else delete drafts[key];
    draw(); };
  const draw = () => {
    const { state, refused, until } = item.reply, went = drafts[key]?.went ?? 0;
    // Until the next answer about the runs says so itself, the page goes by its own sending.
    const sent = state === "sent" || Date.now() - went < 15e3, busy = sending || sent;
    for (const e of [text, day, ...choices.querySelectorAll("button")]) e.disabled = busy;
    send.disabled = busy || !text.value.trim() && !day.value; left.textContent = `${text.value.length} из ${desk.limit}`;
    says.className = sent ? "" : wrong || state === "refused" ? "bad" : "dim";
    says.textContent = sending ? "отправляется" : sent ? `отправлено: ${desk.conductor ? "оркестратор запишет ответ" : "оркестратор сейчас не работает, и ответ его дождётся"}` : wrong ? `не отправлено: ${wrong}`
      : state === "refused" ? `не принято: ${refused}` : state === "recorded" && until ? `принято: отложено до ${since(until)}` : ""; };
  const post = async () => {
    if (send.disabled) return;
    sending = true; wrong = ""; draw();
    try {
      const answer = await fetch("/api/answer", { method: "POST", headers: { "Content-Type": "application/json", "X-Viewer-Token": TOKEN }, body: JSON.stringify({ run: desk.run, to: item.reply.to, text: text.value, until: day.value }) });
      const value = await answer.json();
      if (answer.ok) drafts[key] = { ...drafts[key], text: text.value, day: day.value, title: item.what || item.title, went: Date.now() }; else wrong = value.error;
    } catch { wrong = "сервер страницы не отвечает"; }
    sending = false; draw(); save(); };
  text.oninput = day.oninput = typed; send.onclick = post;
  text.onkeydown = e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.isComposing) { e.preventDefault(); post(); } };
  act.append(off, send, left); box.append(why, choices, text, act, says);
  return { box, get id() { return item.id; }, get title() { return item.what || item.title; }, show(at, of, by) {
    const first = key === ""; key = at; item = of; desk = by;
    const { card, state } = item.reply;
    // One that was put off is taken, and the card is there for the next.
    if (state === "recorded" && drafts[key]?.went) { delete drafts[key]; text.value = day.value = ""; }
    if (first) { const from = drafts[key] ?? (["sent", "refused"].includes(state) ? { text: item.reply.text, day: item.reply.until } : { text: "", day: "" }); text.value = from.text; day.value = from.day; }
    text.maxLength = desk.limit; const next = new Date(); next.setDate(next.getDate() + 1); day.min = next.toLocaleDateString("sv");
    text.dataset.key = `reply/${key}/text`; day.dataset.key = `reply/${key}/day`; send.dataset.key = `reply/${key}/send`;
    why.hidden = !card.why; why.textContent = `Почему спрашивают: ${card.why}`; choices.hidden = !card.choices?.length;
    choices.replaceChildren(...(card.choices ?? []).map(({ answer, then }, n) => { const row = el("div", "choice"), pick = el("button", "", answer);
      pick.type = "button"; pick.dataset.key = `reply/${key}/${n}`; pick.onclick = () => { text.value = answer; day.value = ""; typed(); send.focus(); };
      row.append(pick, ...then ? [el("small", "dim", then)] : []); return row; }));
    draw();
  } };
}
// What was being answered here and waits no more: whether this answer was taken or another came first. An answer taken goes
// by itself in a while, and any at the reader's word.
const LINGER = 10 * 6e4;
function settledRows(items, desk) {
  if (!desk?.given) return [];
  const live = new Set(items.filter(item => item.reply).map(item => draftOf(desk, item.reply.to)));
  // One question has taken over what was typed about its issue, once its row is opened.
  for (const item of items) if (item.reply) live.add(item.reply.issue);
  for (const [key, card] of replies) if (!live.has(key)) { if (unfolded.has(`yours/row/${card.id}`)) drafts[key] ??= { text: "", day: "", title: card.title }; replies.delete(key); }
  return Object.entries(drafts).filter(([key]) => !live.has(key)).flatMap(([key, draft]) => {
    const [run, to] = key.includes("/") ? key.split("/") : [desk.run, key], how = desk.given[to];
    const forget = () => { delete drafts[key]; save(); };
    if (run !== desk.run) { forget(); return []; }
    draft.over ??= Date.now();
    if (how === "viewer" && Date.now() - draft.over > LINGER) { forget(); return []; }
    const row = el("div", "given"), gone = el("button", "", "Убрать"), says = how === "viewer" ? "принято" : how ? "уже есть ответ, данный не здесь" : "ответа больше не ждёт";
    gone.type = "button"; gone.dataset.key = `given/${key}`; gone.onclick = () => { forget(); showYours(latest.yours, latest.tasks); };
    row.append(el("span", "", `${draft.title}: ${says}${draft.text && how !== "viewer" ? `. Ваш текст: ${draft.text}` : ""}`), gone); return [row]; });
}
// An item as `taskList` takes one. A question is called by what it asks, and any other by its task's title.
function askRow(item, tasks, desk) {
  const [top] = [...item.tasks ?? []].sort(graver);
  return { title: item.question || !item.title ? item.what : item.title, url: item.url, repo: item.repo, ref: item.id === item.question ? item.tasks?.[0]?.id : item.id, tasks: item.tasks, severity: top?.severity, apart: !top,
    why: ASKS[item.day ? "day" : item.by_hand ? "hand" : "answer"], age: item.day ? since(item.day) : item.since ? waited(item.since) : "",
    from: item.day ? "До этого дня вас не ждут" : item.since && `Ждёт с ${since(item.since)}`, fill: () => askedOf(item, tasks, desk) };
}
$("yours").ariaLabel = capital(TASKS.owner[2]);
function showYours(yours, tasks = {}) {
  const button = $("mine"), now = yours?.now ?? [], dated = yours?.dated ?? [], n = now.length;
  // A server started before the page was changed sends no list, and its number is not known.
  const settled = settledRows([...now, ...dated], yours?.desk);
  button.hidden = !n; $("yours").hidden = !n && !dated.length && !settled.length;
  if ($("yours").hidden) { $("yours").replaceChildren(); return; }
  button.textContent = `${plural(n, "ждёт", "ждут", "ждут")} вас ${n}`;
  const items = [...now, ...dated].sort((a, b) => !!b.holds - !!a.holds), about = Object.fromEntries(items.map(item => [item.id, askRow(item, tasks, yours.desk)])), order = Object.values(ASKS);
  const asked = now.filter(item => item.question).map(item => item.id), mark = item => `${item.id} ${item.question}`;
  const held = new Set(now.flatMap(item => item.held ?? [])).size, count = Object.keys(GRADES).map(name => [name, now.filter(item => gradeOf(about[item.id]) === name).length]).filter(([, some]) => some);
  const head = el("h2"), line = el("button", "plain own"), list = el("div"), beside = el("div", "asked"), key = "yours";
  const draw = () => {
    const open = unfolded.has(key), fresh = now.filter(item => !seenYours.includes(mark(item))).length;
    // With the list open all of it is seen, and its own head has the counts.
    if (open) seenYours = now.map(mark);
    const more = open ? [] : [count.map(([name, some]) => `${GRADES[name][name === "unread" || name === "none" ? 1 : 0]} ${some}`).join(" · "), held && `${plural(n, "держит", "держат", "держат")} ${held} ${plural(held, "задачу", "задачи", "задач")}`].filter(Boolean);
    line.replaceChildren(n ? `${$("yours").ariaLabel}: ${n}` : `${ASKS.day}: ${dated.length}`, ...more.map(text => el("small", "", ` · ${text}`)), ...!open && fresh ? [" · ", el("b", "", `новых ${fresh}`)] : []);
    beside.hidden = open || !asked.length; beside.replaceChildren(...beside.hidden ? [] : [taskList(key, asked, about, { order, bare: true })]);
  };
  opens(line, key, list, () => [taskList(key, items.map(item => item.id), about, { order })]);
  const turn = line.onclick; line.onclick = () => { turn(); draw(); }; draw();
  head.append(line); $("yours").replaceChildren(...items.length ? [head, beside, list] : [], ...settled);
}

function conductPart(c, about, back = []) {
  const box = el("section", "total");
  const rest = c.steps.filter(s => !FINISHED.includes(s.status) && !s.superseded);
  const since = c.open ? [[startedAt(c.started), "открыт"].filter(Boolean).join(" · "), c.started && `Начат ${day(c.started)}`] : [ending(c.started, c.counts, rest.map(s => state(s.status)[2]), "все шаги сделаны")];
  box.append(...headOf("Общий запуск", since, c.open && c.counts, `conduct/${c.run}`, about));
  box.append(task(`conduct/${c.run}`, { conduct: 1, run: c.run }, { icon: "◆", cls: c.open ? "run" : "dim",
    title: "Оркестратор", time: "", info: c.log ? "журнал оркестратора" : "журнала нет",
    quiet: quiet(c.activity, false) }, c.log));
  const late = c.open ? back.filter(b => b.late) : [];
  if (late.length) box.append(sketch("p", "bad", `⚠ Оркестратор долго не отвечает: ${late.map(b => `${b.repo}#${b.number} (${b.minutes} мин)`).join(", ")}`));
  if (c.open) box.append(...back.filter(b => b.rerun).map(b => el("p", "run", `${b.repo}#${b.number}: ${again(b.rerun)}`)));
  // The conductor's own plan, last what is over: a failed night or wait a later night has made good is, under its own mark.
  const order = ["run", "bad", "wait", "dim"], over = s => FINISHED.includes(s.status) || s.superseded;
  // What is under way as a wait comes before what has not begun, though both are dim.
  const rank = s => over(s) ? order.length + 1 : s.status === "pending" ? order.length : order.indexOf(stepLine(s).className);
  const lines = c.steps.map(s => [rank(s), stepLine(s)]);
  if (c.open) lines.sort(([a], [b]) => a - b);
  box.append(...folded(`steps/${c.run}`, lines.map(([, line]) => line), "Шаги запуска"));
  return box;
}
// A night is told once, by its repository's card. `ran` is whether the night is the one this step launched, or went on with.
const nightly = s => s.kind === "run" && s.status === "running";
const ran = (s, n) => s.repo === n.repo && (s.night ? s.night === n.run : !s.launched || !n.started || new Date(n.started) >= new Date(s.launched));
const begun = (step, at) => [[step?.id, startedAt(at)].filter(Boolean).join(" · "), at && `Ночь начата ${day(at)}`];
// The card of a night that is launched and has not written its first word.
function startingPart(s) {
  const box = el("section", "repo");
  box.append(...headOf(s.repo, begun(s, s.launched)), el("p", "dim", "ночь начинается, задач ещё нет"));
  return box;
}
// What has not begun, under the cards: the nights in the queue, the waits for a date and the other waits, a line each, with
// what each is held by in its tooltip.
function queueLines({ steps, questions }) {
  const asked = questions.filter(q => q.answer == null).map(q => q.id), waits = s => WAITS[s.cond?.type]?.(s) ?? "неизвестно чего";
  const why = s => {
    const on = [...steps.filter(a => s.after?.includes(a.id) && !FINISHED.includes(a.status)).map(a => a.kind === "wait" ? `${waits(a)} (${a.id})` : a.kind === "run" ? `конца ночи ${a.repo} (${a.id})` : `шага ${a.id}`),
      ...asked.filter(q => s.blocked_by?.includes(q)).map(q => `ответа на ${q}`)], busy = steps.find(a => nightly(a) && a.repo === s.repo);
    return on.length ? on.join(", ") : busy ? `конца ночи ${s.repo} (${busy.id})` : "своей очереди"; };
  const line = (head, some, name, told) => { if (!some.length) return [];
    const p = el("p", "dim", `${head}: `), by = new Map(); for (const s of some) by.set(name(s), [...by.get(name(s)) ?? [], told(s)]);
    [...by].forEach(([text, all], at) => { const item = el("span", "", text); item.title = all.join("\n"); p.append(at ? ", " : "", item); }); return [p]; };
  const nights = steps.filter(s => s.kind === "run" && s.status === "pending"), open = steps.filter(s => s.kind === "wait" && ["running", "pending"].includes(s.status));
  const dated = s => ["date", "limit-reset"].includes(s.cond?.type), wait = s => s.status === "pending" ? `${s.id} ждёт ${why(s)}, затем ${waits(s)}` : `${s.id} ждёт ${waits(s)}${s.cond?.until && !dated(s) ? `, не дольше ${until(s.cond)}` : ""}`;
  return [...line("в очереди", nights, s => s.repo ?? s.id, s => `${s.id} ждёт ${why(s)}`),
    ...line(TASKS.date[3], open.filter(dated), s => `${s.repo ?? s.id} ${waits(s)}`, wait), ...line("ждут", open.filter(s => !dated(s)), waits, wait)];
}

function nightPart(n, about, step) {
  const box = el("section", n.open ? "repo" : "");
  // A sync a later one replaced waits on nobody, and goes with what is finished.
  const over = n.groups.filter(g => [...FINISHED, "superseded"].includes(g.status)), finished = n.open ? over : [];
  const rest = n.groups.filter(g => !over.includes(g)).map(g => groupState(g)[2]);
  box.append(...headOf(n.repo, n.open ? begun(step, n.started) : [ending(n.started, n.counts, rest, n.groups.length ? "всё сделано" : "")], n.open && n.counts, `night/${n.repo}/${n.run}`, about));
  const live = g => groupState(g)[1] === "run";
  const shown = n.groups.filter(g => !finished.includes(g));
  if (n.open) shown.sort((a, b) => live(b) - live(a));
  box.append(...shown.map(g => groupTask(n, g)), ...folded(`finished/night/${n.repo}/${n.run}`, finished.map(g => groupTask(n, g))));
  if (!n.groups.length) box.append(el("p", "dim", "задач ещё нет"));
  return box;
}

// A card for each resource, in the order of what limits the work, in one panel over every view; folded, their figures stand in
// one line. A bar is how much of a limit is used up, so a fuller one is always nearer to it, and has the colour of the line
// under it. Amber and red, each with its sign, are for what does harm and for what stands; a pause that ends by itself has a sign alone. The first of `said` is the card's one line, and
// the name opens the rest.
const SIGNS = { pause: "‖", wait: "⚠", bad: "✗" }, STALE = 15, inkOf = level => level === "pause" || !level ? "dim" : level;
const comma = (...said) => said.filter(Boolean).join(", ");
const number = n => n.toLocaleString("ru", { maximumFractionDigits: 1, useGrouping: false });
function aged(at) {
  const m = at ? Math.round((Date.now() - new Date(at)) / 6e4) : 0;
  return m > STALE ? `данные ${m < 60 ? `${m} ${plural(m, "минуту", "минуты", "минут")}` : m < 1440 ? lasting(m) : `${Math.floor(m / 1440)} д`} назад` : "";
}
const signOf = level => { const mark = sketch("span", `sign ${level}`, SIGNS[level]); mark.ariaHidden = "true"; return mark; };
// One with no reading keeps the bar's place empty, since an empty bar would read as nothing used. `even` is the percent an even
// use would have come to by now, and has a mark.
function barOf(level, used, of, even = null) {
  const bar = el("div", `fill ${used == null ? "unread" : inkOf(level)}`);
  if (used != null) { const part = el("span"); part.style.width = `${number(used < of ? 100 * used / of : used ? 100 : 0).replace(",", ".")}%`; bar.append(part); }
  if (used != null && even != null) { const mark = el("i"); mark.style.left = `${even}%`; bar.append(mark); }
  return bar;
}
function resource({ key, name, level = "", figure = "нет данных", used = null, of = 100, at = null, said = [], hint = "", colon = false, even = null }) {
  const age = aged(at), card = el("section", age ? "res old" : "res"), cap = el("div", "cap"), title = el("span"), [line, ...rest] = said.filter(Boolean);
  const head = rest.length ? el("button", "plain") : el("span"), words = el("div", inkOf(level)), more = el("ul", "dim rest-of");
  card.dataset.row = key; head.append(el("b", "", name)); title.append(head, ...SIGNS[level] ? [signOf(level)] : []); cap.append(title, el("small", "", age));
  const fig = el("div", "fig", figure); words.append(line ?? ""); card.append(cap, fig, barOf(level, used, of, even), words);
  if (rest.length) { opens(head, `card/${key}`, more, () => rest.map(part => { const li = el("li"); li.append(part); return li; })); card.append(more); }
  const brief = el("span", age ? `${level} old` : level); brief.append(...SIGNS[level] ? [signOf(level)] : [], `${name}${colon ? ":" : ""} `, el("span", "shown", comma(figure, age)));
  if (hint) fig.title = brief.title = hint;
  return { card, brief, fig };
}

// The card is the week's, or the shorter window's while that one's state is the worse; the rest are lines under it, each with
// its own reading's age.
const WINDOWS = { "неделя": "Неделя Claude", "5 часов": "5 часов Claude" };
function limitCard(limits) {
  const grave = ({ level }) => Object.keys(SIGNS).indexOf(level), plain = text => (text ?? "").replace(/^нет данных: /, "");
  const own = [...limits].sort((a, b) => grave(b) - grave(a))[0], used = l => `использовано ${number(100 - l.left)} %`;
  const say = l => comma(`${l.name}: ${l.left == null ? "нет данных" : used(l)}`, plain(l.detail), aged(l.at) !== aged(own.at) && aged(l.at));
  // A server started before the page was changed sends the words alone.
  return resource({ key: "limit", name: WINDOWS[own.name] ?? own.name ?? "Неделя Claude", level: SIGNS[own.level] ? own.level : "", at: own.at,
    ...own.left == null ? {} : { figure: used(own), used: 100 - own.left, even: own.even, hint: own.even != null && `при ровном расходе было бы ${number(own.even)} %` }, said: [plain(own.detail ?? own.text), ...limits.filter(l => l !== own).map(say)] });
}

const MODES = { speed: "быстрый режим", economy: "экономный режим" };
// Why the number of executors moved: by the run, or by the owner, wherever they asked.
const MOVED = { overload: "ноутбук перегружен", unread: "нет замера ноутбука", room: "все агенты заняты, а у ноутбука есть запас",
  terminal: "по вашему слову в терминале", telegram: "по вашему слову в Telegram" };
const today = at => new Date(at).toDateString() === new Date().toDateString();
const moment = at => today(at) ? new Date(at).toLocaleTimeString("ru", { hour: "2-digit", minute: "2-digit" }) : day(at);
const ends = value => String(value).replace("-", "–");
const moveText = m => `предел ${ends(m.from)} → ${ends(m.to)} в ${moment(m.at)}: ${MOVED[m.kind] ?? m.by}`;
// Whose an idle executor is and what it waits for, by the kinds `status` tells apart.
const SEATS = { path: w => `держит ночь ${w.repo} на критическом пути: для задач, которые освободят её слияния`,
  wake: w => `держит ночь ${w.repo} до своего следующего пробуждения: там готово задач ${w.count}`,
  unboarded: w => `держит ночь ${w.repo}: она только началась и ещё не разобрала задачи`,
  empty: w => `держит ночь ${w.repo}: в ней ничего не идёт, она закончится при следующем пробуждении`,
  unused: w => `держит ночь ${w.repo} до следующего перераспределения`,
  stopped: () => "запуск остановлен", overload: () => "ноутбук перегружен, новые ночи не запускаются",
  starting: w => `${w.names.join(", ")} начнётся при следующем пробуждении`,
  owner: w => `готовых задач нет, а ${w.names.join(", ")} ждёт вашего решения и держит других задач: ${w.count}`,
  nothing: () => "готовых задач нет", ending: w => `ночь ${w.repo} заканчивается, готовое там ждёт следующей`,
  ceiling: w => `у ночи ${w.repo} уже ${w.count} агента, больше одной ночи не дают`,
  share: w => `ночь ${w.repo} ещё не открылась и считается по выданному ей`,
  raise: w => `достанется ночи ${w.repo} при следующем перераспределении`,
  overlaps: w => `в ${w.repo} готовое (${w.count}) пересекается с тем, что идёт, или ещё не разобрано`,
  spent: w => `последние ночи ${w.repo} ничего не слили, готово там ${w.count}`,
  unplanned: w => `в ${w.repo} готово ${w.count}, но ночь не запланирована`,
  asked: w => `ночь ${w.repo} ждёт вашего ответа: ${w.names.join(", ")}`,
  economy: w => `в ${w.repo} одна мелкая группа, экономный режим подождёт с ней конца других ночей`,
  after: w => `ночь ${w.repo} ждёт ${w.names.join(", ") || "своего условия"}`, held: () => "всё готовое уже держат идущие ночи" };
function idleLine({ seats, stood, why }) {
  const longest = Math.max(0, ...stood), line = el("span", "", comma(`${seats} без дела: ${why.map(w => SEATS[w.kind]?.(w) ?? w.text).join("; ")}`,
    longest && `уже ${longest} мин`));
  line.title = why.map(w => w.text).join("; ");
  return line;
}

// What an executor waited for the longest over the last day, by the same kinds, whichever night it was.
const IDLED = { path: "слияний на критическом пути", wake: "следующего пробуждения ночи", unboarded: "начала ночи", empty: "конца ночи", unused: "перераспределения",
  stopped: "запуск остановлен", overload: "ноутбук перегружен", starting: "начала ночи", owner: "вашего решения", nothing: "готовых задач нет", ending: "конца ночи",
  ceiling: "готовое было там, где больше агентов не дают", share: "начала ночи", raise: "перераспределения", overlaps: "готовое пересекалось с тем, что шло",
  spent: "последние ночи ничего не слили", unplanned: "ночь не запланирована", asked: "вашего ответа", economy: "экономный режим", after: "другого шага запуска",
  held: "всё готовое держали идущие ночи" };
const idledLine = day => day?.minutes > 0 && comma(`за сутки простаивали ${lasting(day.minutes)}`, IDLED[day.why] && `дольше всего ждали: ${IDLED[day.why]}`);

// Why a repository of the priority holds no more executors, by the kinds of `PRIORITY_KINDS`.
const FIRSTS = { stopped: "запуск остановлен", ending: "его ночь заканчивается, готовое ждёт следующей", overload: "ноутбук перегружен, новые ночи не запускаются",
  raise: "добавят при следующем перераспределении", starting: "ночь начнётся при следующем пробуждении", busy: "остальные агенты заняты, первый освободившийся достанется ему",
  behind: "остальные агенты заняты, первый освободившийся достанется тому, кто выше по приоритету",
  waits: "его ночь ждёт другого шага или вашего ответа", unplanned: "ночь не запланирована", share: "ночь считается по выданному ей", ceiling: "больше одной ночи не дают",
  beside: "больше готового, что можно начать рядом, там нет", nothing: "готовых задач там нет" };
function firstLine({ repo, place, of, holds, could, why }) {
  // A server started before the priority had an order sends no place.
  const line = el("span", "", comma(`приоритет ${place ? `${place} из ${of} ` : ""}у ${repo}: держит ${holds} из ${could} возможных`, FIRSTS[why.kind] ?? why.text));
  line.title = why.text;
  return line;
}

function agentsCard(pool) {
  if (pool.why) return resource({ key: "agents", name: "Агенты", said: [`не прочитано: ${pool.why}`] });
  const [low, high] = pool.range, over = pool.working - pool.limit;
  const moves = [...pool.moves].reverse().map(m => { const line = el("span", "", moveText(m)); line.title = m.by; return line; });
  // Lowered under what ran: nothing is broken, and it passes as they end, so it has no colour.
  return resource({ key: "agents", name: "Агенты", figure: `${pool.working} из ${pool.limit} ${plural(pool.working, "работает", "работают", "работают")}`,
    used: pool.working, of: pool.limit, said: [over > 0 && `${over} сверх предела ${plural(over, "доработает и закончится", "доработают и закончатся", "доработают и закончатся")}`,
      ...pool.idle.map(idleLine), ...(pool.priority ?? []).map(firstLine), pool.kept && "держится нижний край: нет замера ноутбука", idledLine(pool.idled),
      comma(low < high ? `предел меняется сам, от ${low} до ${high}` : "предел постоянный", MODES[pool.mode] ?? pool.mode), ...moves.length ? moves : ["предел не менялся"],
      "Изменить: напишите оркестратору в Telegram или в терминале новый предел, например «пар 4-8». Он выполнит conduct_board.py pairs 4-8 --by telegram"] });
}

// Included minutes that are gone while the runners do the work are the plan, and ask nothing of the owner.
const ADVICE = { local: "проверки на своём раннере", stop: "проверки только на своём раннере", overflow: "очередь длинная, часть проверок можно отдать GitHub" };
const date = at => new Date(at).toLocaleDateString("ru", { day: "numeric", month: "long", timeZone: "UTC" });
const upTo = wait => wait < 1 ? "меньше минуты" : `до ${Math.round(wait)} мин`;
function runnerLine(r) {
  if (r.why) return `${r.name}: очередь не прочитана: ${r.why}`;
  const line = el("span", r.paused ? "off" : "", `${r.name}: ${r.running || r.queued ? comma(`идёт ${r.running}`, `ждут ${r.queued}`, r.queued > 0 && r.wait != null && upTo(r.wait)) : "проверок нет"}${r.paused ? `, ${TASKS.paused[3]}` : ""}`);
  if (r.busy != null) line.title = `Раннер занят ${r.busy} % последнего часа`;
  return line;
}
// The bar is the longest wait against its bound, and where no runner's queue was read, the minutes that are used.
function checksCard(m) {
  const read = new Date(m.at), fresh = `новые ${date(Date.UTC(read.getUTCFullYear(), read.getUTCMonth() + 1, 1))}`, runners = m.runners ?? [], known = runners.filter(r => !r.why && !r.paused);
  const waiting = known.filter(r => r.queued > 0), waits = r => r.wait ?? -1, longest = [...waiting].sort((a, b) => waits(b) - waits(a))[0], late = longest && m.bound != null && waits(longest) > m.bound;
  const queued = waiting.reduce((sum, r) => sum + r.queued, 0), used = m.left == null ? null : m.included - m.left, spentOf = `${used} из ${m.included} минут`;
  const shown = known.length ? { figure: !longest ? "очереди нет" : longest.wait == null ? `ждут ${queued} ${plural(queued, "проверка", "проверки", "проверок")}` : `ждут ${upTo(longest.wait)}`,
    used: m.bound == null ? null : longest ? longest.wait : 0, of: m.bound } : used == null ? {} : { figure: `использовано ${spentOf}`, used, of: m.included };
  const minutes = used == null ? `минуты неизвестны${m.why ? `: ${m.why}` : ""}` : !m.left ? `минуты закончились, ${fresh}`
    : comma(known.length && `использовано ${spentOf}`, m.advice === "stop" && `осталось меньше запаса в ${m.reserve}`, m.ends && `хватит до ${date(m.ends)}`, fresh);
  return resource({ key: "checks", name: "Проверки GitHub", level: late ? "wait" : "", at: m.at, ...shown,
    said: [late && runnerLine(longest), minutes, ...runners.filter(r => !late || r !== longest).map(runnerLine), ADVICE[m.advice]] });
}

// Each value of the reading with its bounds, and as the figure tells it: past the first bound there is no room for one more
// executor, and past the second the run lowers their number.
const seconds = v => `${v.toFixed(v < 1 ? 2 : 1).replace(".", ",")} с`, NO_MORE = "новых агентов не добавляю";
const VALUES = { use: ["процессор занят на", v => `${number(v)}\u00a0%`, v => `загружен на ${number(v)} %`],
  queue: ["ждут процессора:", number, v => `${number(v)} ${plural(v, "поток ждёт", "потока ждут", "потоков ждут")} процессора`],
  start: ["процесс стартует за", v => `${v.toFixed(2).replace(".", ",")}\u00a0с`, v => `программы запускаются за ${seconds(v)}`] };
// What the line says of trouble, by what is wrong.
const TROUBLE = { queue: v => `процессора подолгу ждут, в очереди ${number(v)} ${plural(v, "поток", "потока", "потоков")}`, start: v => `программы запускаются медленно, ${seconds(v)}` };
// A machine as busy as it can be is what the run aims at, so it has no sign and no colour, whatever one reading says. `trouble`
// is the board's word on the last minutes: most readings over a limit, or a machine that stands. The third is no reading for STALE minutes.
function loadOf(read) {
  const base = { key: "machine", name: "Ноутбук", at: read?.at };
  if (!read) return { ...base, said: ["замера ещё не было"] };
  const since = read.why ? read.unread : read.at, blind = !!aged(since);
  const lost = `замера нет ${lasting(Math.round((Date.now() - new Date(since)) / 6e4))}, число агентов не увеличиваю`;
  if (read.why) return { ...base, level: blind ? "wait" : "", said: [...blind ? [lost] : [], `замера нет: ${read.why}`] };
  // A server started before the page was changed sends no `trouble`.
  const { level = "", by, value } = !blind && read.trouble || {}, past = Object.values(read.marks), told = by ?? "use", tell = VALUES[told][2](by ? value : read.use);
  const follows = blind ? lost : level === "bad" ? `работа стоит, программы запускаются по ${seconds(value)} уже минуту; ${NO_MORE}` : level ? `${TROUBLE[by](value)}; ${past.includes("bad") ? NO_MORE : "последний замер уже в пределах"}`
    : past.includes("bad") ? "последний замер выше предела, новые ночи пока не начинаю" : past.includes("wait") ? "загружен работой, все места заняты" : "есть место ещё одному агенту";
  return { ...base, level: blind ? "wait" : level, figure: `${level === "bad" ? "тормозит: " : ""}${tell}`, used: by ? value : read.use, of: read.limits[told] ?? 100,
    // The processor's share and `тормозит` are said of the laptop, and the threads and the programs of themselves.
    colon: level !== "bad" && !!by, hint: follows,
    said: [follows, ...Object.entries(VALUES).map(([name, [say, unit]]) => el("span", name === by && read.marks[name] === "bad" ? level : "", comma(`${say} ${unit(read[name])}`,
      name === "use" && read.fallback && "возможно, без виртуальной машины Docker", read.room && `место есть до ${unit(read.room[name])}`, read.limits[name] != null && `предел ${unit(read.limits[name])}`)))] };
}

// The temperatures the server reads itself stand in the place of the laptop's name, each beside its load. The processor's load is
// the reading above, so the page has one number for it. A temperature is judged by the whole degrees it is shown in. One that
// does harm has a sign and a word beside its colour, and a machine warm from its work has none.
const HOT = "горячо", LEVELS = ["", "wait", "bad"], CHIPS = { cpu: "ЦП", gpu: "ГП" };
const LACKS = { temp: "температура", use: "загрузка", memory: "память", power: "мощность", clock: "частота" };
// A server started before the page was changed sends two bounds, and the second is the one.
const boundOf = (limits, name) => [limits[name]].flat().at(-1), heated = ({ limits, ...heat }, name) => heat[name].temp >= boundOf(limits, name) ? "wait" : "";
// The heaviest task stands at the end of the line in sight, and what no task holds right under it.
function machineCard(read, heat, { heavy, rest }) {
  const beside = said => { const [line, ...others] = said.filter(Boolean); if (!heavy) return [line, rest, ...others]; const first = el("span"); first.append(...line ? [line, "; "] : [], heavy); return [first, rest, ...others]; };
  const own = loadOf(read); if (!heat) return resource({ ...own, said: beside(own.said) });
  const { cpu, gpu, limits } = heat, late = aged(read?.at), fresh = !!read && !read.why && !late, use = fresh ? read.use : null, state = own.level || "", age = aged(heat.at);
  const known = Object.keys(CHIPS).filter(name => heat[name].temp != null), near = name => heat[name].temp / boundOf(limits, name), rank = level => LEVELS.indexOf(level);
  const hottest = [...known].sort((a, b) => rank(heated(heat, b)) - rank(heated(heat, a)) || near(b) - near(a))[0], hot = known.filter(name => heated(heat, name));
  const leads = hottest && (!fresh && !state || rank(heated(heat, hottest)) > rank(state)), level = leads ? heated(heat, hottest) : state;
  const parts = () => Object.entries({ cpu: use, gpu: gpu.use }).filter(([name, load]) => heat[name].temp != null || load != null).flatMap(([name, load], at) => {
    const own = heat[name].temp == null ? "" : heated(heat, name), part = el("span", `warm ${own}`);
    part.append(...own ? [signOf(own)] : [], [CHIPS[name], [heat[name].temp != null && [`${heat[name].temp}°`, own && HOT].filter(Boolean).join("\u00a0"), load != null && `${number(load)}\u00a0%`].filter(Boolean).join("\u00a0· ")].join("\u00a0"));
    return at ? [" · ", part] : [part]; });
  // What the load alone would have said in place of the processor's share.
  const slow = fresh && state ? own.figure : "", [follows, ...bounds] = own.said, span = ranged(heat);
  const unread = [...["cpu", "gpu"].filter(name => heat[name].why).map(name => `${CHIPS[name]}: ${heat[name].why}`), ...Object.entries(gpu.lacks ?? {}).filter(([key]) => LACKS[key]).map(([key, why]) => `ГП, ${LACKS[key]}: ${why}`)].map(why => `не прочитано: ${why}`);
  const zone = known.includes("cpu") && "Температура ЦП — самая горячая из зон, о которых сообщает Windows или Linux, а не самое горячее ядро";
  const warmth = hot.map(name => `${CHIPS[name]} ${HOT}: ${heat[name].temp} °C, предел ${boundOf(limits, name)} °C`).join("; ");
  const { card, brief, fig } = resource({ ...own, level, figure: parts().length ? "" : "нет данных", at: heat.at, ...leads ? { used: heat[hottest].temp, of: boundOf(limits, hottest) } : fresh ? {} : { used: null },
    hint: [fresh && own.hint, ...unread, zone].filter(Boolean).join("; "),
    said: beside([leads && warmth, read !== undefined && comma(slow, follows), !leads && warmth, !read && !hot.length && span, ...rowsOf(read, heat, late),
      known.length && heatChart(heat, span), ...unread, ...bounds, zone]) });
  if (!parts().length) return { card, brief };
  const shown = el("span", "shown"); shown.append(...parts(), ...[slow, age].filter(Boolean).map(said => `, ${said}`));
  fig.append(...parts()); brief.className = age ? `${state} old` : state; brief.replaceChildren(...SIGNS[state] ? [signOf(state)] : [], shown);
  return { card, brief };
}
// The rows of the panel, each with its bar against its limit; one whose number was not read is left out.
const gigabytes = bytes => number(bytes / 2 ** 30);
function rowsOf(read, heat, late) {
  const { cpu, gpu, limits } = heat, of = (value, most, unit) => `${value}${most ? ` из ${most}` : ""}\u00a0${unit}`, temp = name => [`${CHIPS[name]}, температура`, `${heat[name].temp}\u00a0°C`, heat[name].temp, boundOf(limits, name), heated(heat, name)];
  return [cpu.temp != null && temp("cpu"), read && !read.why && [`ЦП, загрузка${late && `, ${late}`}`, `${number(read.use)}\u00a0%`, read.use, 100], gpu.temp != null && temp("gpu"), gpu.use != null && ["ГП, загрузка", `${gpu.use}\u00a0%`, gpu.use, 100],
    gpu.memory && ["ГП, память", of(gigabytes(gpu.memory[0]), gigabytes(gpu.memory[1]), "ГБ"), ...gpu.memory], gpu.power != null && ["ГП, мощность", of(Math.round(gpu.power), gpu.power_limit && Math.round(gpu.power_limit), "Вт"), gpu.power_limit && gpu.power, gpu.power_limit],
    gpu.clock != null && ["ГП, частота", of(gpu.clock, gpu.clock_limit, "МГц"), gpu.clock_limit && gpu.clock, gpu.clock_limit]].filter(Boolean).map(([name, text, used, most, level = ""]) => {
    const row = el("div", "gauge"), value = el("b", level); value.append(...level ? [signOf(level)] : [], text); row.append(el("span", "", name), value, ...used == null ? [] : [barOf(level, used, most)]);
    if (name.startsWith("ГП")) row.title = gpu.name ?? ""; return row; });
}
// The least and the most of each temperature over the ten minutes, in words.
function ranged({ line }) {
  const said = Object.values(CHIPS).map((name, at) => { const all = line.map(point => point[at + 1]).filter(temp => temp != null), [least, most] = [Math.min(...all), Math.max(...all)]; return all.length && `${name} ${least === most ? least : `${least}–${most}`}°`; });
  return comma(...said) && `за 10 минут: ${comma(...said)}`;
}
// Both temperatures over the last ten minutes, on a scale from 40 to 100 °C, at whose edge what is past it stands. Where readings
// are missing the line is broken. The one the pointer is nearest to is told under the chart, over new readings too.
const PLOT = { left: 26, right: 256, top: 8, bottom: 98, span: 600, hole: 75 };
let probed = null;
function heatChart({ line }, span) {
  const sign = (tag, attrs, text) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [name, value] of Object.entries(attrs)) e.setAttribute(name, value); if (text != null) e.textContent = text; return e; };
  const end = line.at(-1)[0], x = at => +(PLOT.right - (end - at) / PLOT.span * (PLOT.right - PLOT.left)).toFixed(1), y = temp => +(PLOT.bottom - (Math.min(100, Math.max(40, temp)) - 40) / 60 * (PLOT.bottom - PLOT.top)).toFixed(1);
  const chart = sign("svg", { class: "heat", viewBox: "0 0 320 116", role: "img", "aria-label": `Температура ${span}` }), told = el("div", "", span), box = el("div"), ends = [];
  for (const temp of [40, 60, 80, 100]) chart.append(sign("path", { d: `M${PLOT.left} ${y(temp)}H${PLOT.right}` }), sign("text", { x: PLOT.left - 5, y: y(temp) + 4, "text-anchor": "end" }, temp));
  chart.append(sign("text", { x: PLOT.left, y: 113 }, "10 минут назад"), sign("text", { x: PLOT.right, y: 113, "text-anchor": "end" }, "сейчас"));
  Object.entries(CHIPS).forEach(([key, name], at) => {
    const points = line.map(point => [point[0], point[at + 1]]).filter(([, temp]) => temp != null); if (!points.length) return;
    const last = points.at(-1), broken = (n, was = points[n - 1]) => !was || points[n][0] - was[0] > PLOT.hole || line.some(([when, ...temps]) => temps[at] == null && when > was[0] && when < points[n][0]);
    // One reading alone between two breaks is a dot.
    chart.append(sign("path", { class: key, d: points.map(([when, temp], n) => `${broken(n) ? "M" : "L"}${x(when)} ${y(temp)}${broken(n) ? "h.01" : ""}`).join("") }));
    ends.push({ key, y: y(last[1]), text: last[0] === end ? `${name} ${last[1]}°` : name });
  });
  // Two ends that meet are moved apart by the height of a letter, the hotter above.
  const [high, low] = ends.sort((a, b) => a.y - b.y); if (low && low.y - high.y < 13) { const middle = Math.min(PLOT.bottom - 6.5, Math.max(PLOT.top + 6.5, (high.y + low.y) / 2)); high.y = middle - 6.5; low.y = middle + 6.5; }
  for (const { key, y, text } of ends) chart.append(sign("path", { class: key, d: `M${PLOT.right + 6} ${y}h6` }), sign("text", { class: "end", x: PLOT.right + 17, y: y + 4 }, text));
  const probe = sign("path", { class: "probe", d: "" }); chart.append(probe);
  const tell = () => { const point = probed == null ? null : line.reduce((a, b) => Math.abs(x(b[0]) - probed) < Math.abs(x(a[0]) - probed) ? b : a);
    probe.setAttribute("d", point ? `M${x(point[0])} ${PLOT.top}V${PLOT.bottom}` : "");
    told.textContent = point ? `${new Date(point[0] * 1000).toLocaleTimeString("ru")}: ${comma(...Object.values(CHIPS).map((name, at) => `${name} ${point[at + 1] == null ? "не прочитано" : `${point[at + 1]}°`}`))}` : span; };
  chart.onpointermove = chart.onpointerdown = event => { const { left, width } = chart.getBoundingClientRect(); probed = (event.clientX - left) / width * 320; tell(); };
  chart.onpointerleave = () => { probed = null; tell(); };
  tell(); box.append(chart, told); return box;
}

// The machine's card as it is shown, with the time of its temperatures, and what puts a new one in its place: they are read every
// few seconds, and nothing else of the page is drawn anew for them.
let machined = null, warmed = null;
function showHeat(all) {
  const was = machined; if (!was) return showResources(all);
  // Not under a finger, whose press would be lost.
  if (was.card.matches(":active")) return;
  const pool = all.conducts.find(c => c.open)?.pool, held = was.card.contains(document.activeElement), high = was.card.offsetHeight;
  machined = machineCard(pool ? pool.machine ?? null : undefined, all.heat, loadLines(all.nights)); warmed = all.heat.at;
  was.card.replaceWith(machined.card); was.brief.replaceWith(machined.brief);
  if (held) machined.card.querySelector("button")?.focus({ preventScroll: true });
  if (machined.card.offsetHeight !== high) redraw();
}
function showResources({ limits = [], conducts, nights, heat }) {
  const run = conducts.find(c => c.open), pool = run?.pool; machined = pool || heat ? machineCard(pool ? pool.machine ?? null : undefined, heat, loadLines(nights)) : null; warmed = heat?.at;
  const cards = [...pool ? [agentsCard(pool)] : [], ...machined ? [machined] : [],
    ...limits.length ? [limitCard(limits)] : [], ...run?.minutes ? [checksCard(run.minutes)] : []];
  $("rows").replaceChildren(...cards.map(({ card }) => card));
  $("strip").replaceChildren(...cards.flatMap(({ brief }, at) => at ? [" · ", brief] : [brief]));
  $("pool").hidden = !pool || !!pool.why;
  if (!$("pool").hidden) $("pool").textContent = `${pool.working} из ${pool.limit} ${plural(pool.limit, "агента", "агентов", "агентов")}`;
  redraw();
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
    latest = all; Object.assign(traced, all.links); weigh(all.nights);
    const { heat, ...rest } = all, text = JSON.stringify(rest) + Math.floor(Date.now() / 6e4) + chosen?.key;
    if (text !== drawn) {
      drawn = text;
      const conducts = open => all.conducts.filter(c => c.open === open).map(c => conductPart(c, all.tasks, all.yours?.conductor));
      const run = all.conducts.find(c => c.open), steps = run?.steps.filter(nightly) ?? [];
      const nights = open => all.nights.filter(n => n.open === open).map(n => nightPart(n, all.tasks, steps.find(s => ran(s, n))));
      const starting = steps.filter(s => !all.nights.some(n => (n.open || s.launched) && ran(s, n))).map(startingPart);
      const now = conducts(true), past = [...conducts(false), ...nights(false)], live = [...nights(true), ...starting], repos = el("div", "repos");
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
    stand(); breaks(SERVER);
  } catch (e) { breaks(SERVER, e.told ? e.message : "не отвечает"); }
  panelDrawn();
  setTimeout(runs, 5000);
}

const INLINE = new RegExp([/(?<raw>\\[*~`\[])/, /(?<!`)(?<tick>`+)(?!`)(?<code>.+?)(?<!`)\k<tick>(?!`)/,
  /(?<!\*)\*\*(?=\S)(?!\*\*)(?<strong>(?:`[^`]*`|[^`])+?)(?<=[^\s\\])\*\*(?!\*)/, /(?<![\w*])\*(?=[^\s*])(?<em>(?:`[^`]*`|[^`*])+?)(?<=[^\s\\])\*(?![\w*])/,
  /~~(?=\S)(?<del>[^~]+)~~/, /\[(?<label>(?:`[^`]*`|[^\[\]`])+)\]\((?<href>https?:\/\/(?:[^\s()]|\([^\s()]*\))+)\)/,
  /(?<url>https?:\/\/(?:[^\s<>()|`*]|\([^\s<>()|`*]*\))*(?:[^\s<>()|`*.,:;!?"']|\([^\s<>()|`*]*\)))/].map(r => r.source).join("|"), "gsu");
function inline(box, text) {
  let at = 0;
  for (const m of text.matchAll(INLINE)) {
    const g = m.groups;
    box.append(text.slice(at, m.index)); at = m.index + m[0].length;
    if (g.code) { box.append(el("code", "", g.code.trim() && /^ .* $/s.test(g.code) ? g.code.slice(1, -1) : g.code)); continue; }
    if (g.raw || g.url && box.href) { box.append(m[0]); continue; }
    if (g.url || g.href) {
      const a = el("a", "", g.url); a.href = g.url || g.href; a.target = "_blank"; a.rel = "noreferrer";
      box.append(g.label ? inline(a, g.label) : a); continue;
    }
    const tag = ["strong", "em", "del"].find(name => g[name]);
    box.append(inline(el(tag), g[tag]));
  }
  box.append(text.slice(at));
  return box;
}

const FENCE = /^ {0,3}(`{3,}|~{3,})([^`]*)$/, HEAD = /^ {0,3}(#{1,6})\s+(\S[^]*)$/, RULE = /^ {0,3}([-*_])(\s*\1){2,}\s*$/;
const QUOTE = /^ {0,3}> ?/, ITEM = /^(\s*)([-*+]|\d{1,9}[.)])(\s+)(?=\S)/;
const cells = line => line.trim().replace(/^\||(?<!\\)\|$/g, "").split(/(?<!\\)\|/).map(c => c.trim().replaceAll("\\|", "|"));
const table = (lines, i) => lines[i].includes("|") && (lines[i + 1] || "").includes("|")
  && cells(lines[i + 1]).every(c => /^:?-+:?$/.test(c)) && cells(lines[i]).length === cells(lines[i + 1]).length;
const starts = (lines, i) => [FENCE, HEAD, RULE, QUOTE, ITEM].some(r => r.test(lines[i])) || table(lines, i);

// The Markdown a session writes: what is not recognised stays the text it was, and so does what is nested past any
// reader's use, since a log can nest deeper than the stack goes.
function markdown(box, lines, depth = 0) {
  if (depth > 20) { box.append(lines.join("\n")); return box; }
  for (let i = 0; i < lines.length;) {
    const line = lines[i], from = i;
    let m;
    if (!line.trim()) i++;
    else if (m = FENCE.exec(line)) {
      const end = new RegExp(`^ {0,3}${m[1][0]}{${m[1].length},}\\s*$`);
      while (++i < lines.length && !end.test(lines[i]));
      box.append(el("pre", "", lines.slice(from + 1, i++).join("\n")));
    } else if (m = HEAD.exec(line)) { box.append(inline(el(`h${Math.min(m[1].length + 2, 6)}`), m[2].trimEnd().replace(/\s#+$/, ""))); i++; }
    else if (RULE.test(line)) { box.append(el("hr")); i++; }
    else if (QUOTE.test(line)) {
      while (i < lines.length && QUOTE.test(lines[i])) i++;
      box.append(markdown(el("blockquote"), lines.slice(from, i).map(l => l.replace(QUOTE, "")), depth + 1));
    } else if (m = ITEM.exec(line)) {
      const ordered = /\d/.test(m[2]), list = el(ordered ? "ol" : "ul");
      if (ordered) list.start = parseInt(m[2], 10);
      const indent = l => l.search(/\S|$/), next = j => { while (j < lines.length && !lines[j].trim()) j++; return j; };
      while (i < lines.length && (m = ITEM.exec(lines[i])) && /\d/.test(m[2]) === ordered && !RULE.test(lines[i])) {
        const deep = m[0].length, inner = [lines[i++].slice(deep)];
        // An item holds what is indented under it, and a line that only goes on with its text.
        for (let to; (to = next(i)) < lines.length && (indent(lines[to]) > m[1].length || to === i && !starts(lines, i));)
          while (i <= to) inner.push(lines[i].slice(Math.min(deep, indent(lines[i++]))));
        list.append(markdown(el("li"), inner, depth + 1));
        if (ITEM.test(lines[next(i)] || "")) i = next(i);
      }
      box.append(list);
    } else if (table(lines, i)) {
      const t = el("table"), row = (tag, l) => { const r = el("tr"); r.append(...cells(l).map(c => inline(el(tag), c))); return r; };
      t.append(row("th", line));
      for (i += 2; i < lines.length && lines[i].includes("|"); i++) t.append(row("td", lines[i]));
      box.append(t);
    } else {
      while (++i < lines.length && lines[i].trim() && !starts(lines, i));
      box.append(inline(el("p"), lines.slice(from, i).join("\n")));
    }
  }
  return box;
}

// What a search finds and marks: README.md, *What a search finds*, owns the rules, and both searches of the page go by these.
// A key of the English layout stands over the same key of the Russian one, first as it is and then with Shift.
const LATIN = "`qwertyuiop[]asdfghjkl;'zxcvbnm,.~{}:<>", RUSSIAN = "ёйцукенгшщзхъфывапролджэячсмитьбюёхъжбю";
const retype = (word, from, to) => Array.from(word, c => to[from.indexOf(c)] ?? c).join("");
// A text as it is compared, which is as long as it was, so that a place in one is the same place in the other.
function plain(text) {
  const low = text.toLowerCase(), small = c => c.toLowerCase().length === c.length ? c.toLowerCase() : c;
  return (low.length === text.length ? low : Array.from(text, small).join("")).replaceAll("ё", "е");
}
// How many edits a word is forgiven.
const forgiven = word => word.length < 5 || /[\p{N}#/\\_.]/u.test(word) ? 0 : word.length < 9 ? 1 : 2;
// The words of a plain text that a similar one may be, each with its place: no word with a digit, none too short to be
// one, and each part of a hyphened one with what follows it. The beginning of a longer one than LONGEST is enough.
const LONGEST = 64;
function* wordsIn(text) {
  for (const { 0: run, index } of text.matchAll(/[\p{L}\p{M}\p{N}]+(?:-[\p{L}\p{M}\p{N}]+)*/gu)) {
    let at = index + run.length + 1, tail = "";
    for (const part of run.split("-").reverse()) {
      at -= part.length + 1;
      tail = /\p{N}/u.test(part) ? "" : (tail ? `${part}-${tail}` : part).slice(0, LONGEST);
      if (tail.length > 3) yield [at, tail];
    }
  }
}
// The words of all that one search is over, each by its number, so that one in a thousand entries is compared once.
const lexicon = () => ({ numbers: new Map(), words: [] });
// What can be found: its text, and the numbers of its distinct words, taken from it once.
function findable(text, known, rest) {
  const low = plain(text), own = new Set();
  for (const [, word] of wordsIn(low)) { let n = known.numbers.get(word); if (n === undefined) { known.numbers.set(word, n = known.words.length); known.words.push(word); } own.add(n); }
  return { ...rest, text: low, known, words: [...own] };
}
// The fewest edits that make `word` the beginning of `other`, or one more than `most` where they are more. Two neighbouring
// letters swapped are one edit.
function edits(word, other, most) {
  const far = most + 1, long = Math.min(other.length, word.length + most);
  if (long < word.length - most) return far;
  // An edit brings in one letter at most, so a word with more letters that the other lacks is told without the count.
  let lacks = 0;
  for (let i = 0; i < word.length; i++) { const at = other.indexOf(word[i]); if ((at < 0 || at >= long) && ++lacks > most) return far; }
  let two = null, one = Array.from({ length: long + 1 }, (_, j) => Math.min(j, far));
  for (let i = 1; i <= word.length; i++) {
    const row = new Array(long + 1).fill(far); row[0] = Math.min(i, far);
    for (let j = Math.max(1, i - most); j <= Math.min(long, i + most); j++) {
      row[j] = Math.min(far, one[j] + 1, row[j - 1] + 1, one[j - 1] + (word[i - 1] !== other[j - 1]));
      if (i > 1 && j > 1 && word[i - 1] === other[j - 2] && word[i - 2] === other[j - 1]) row[j] = Math.min(row[j], two[j - 2] + 1);
    }
    if (Math.min(...row) > most && Math.min(...one) > most) return far;
    [two, one] = [one, row];
  }
  return Math.min(...one);
}
const ALIKE = "точных совпадений нет, показаны похожие";
// One search. `over` judges some more of what there is, a thing at a step, and `found` holds what it found so far: each with
// how it has every word, by which layout and with how many edits.
function searchFor(query = "") {
  const terms = Array.from(query.toLowerCase().matchAll(/"([^"]*)"?|[^\s"]+/g), ([word, piece]) => {
    if (piece !== undefined) return piece.trim() ? [{ text: plain(piece), most: 0 }] : [];
    const latin = /[a-z]/.test(word), russian = /[а-яё]/.test(word), most = forgiven(word), own = { text: plain(word), most };
    if (latin === russian) return [own];
    const other = latin ? retype(word, LATIN, RUSSIAN) : retype(word, RUSSIAN, LATIN);
    return [own, { text: plain(other), said: other, most: Math.min(most, forgiven(other)) }];
  }).filter(term => term.length);
  // The nearest reading of a term to a word, or null; and the same by the word's number, compared once.
  const nearest = (term, word) => term.reduce((best, form, at) => { const off = form.most ? edits(form.text, word, form.most) : 1; return off <= form.most && !(best?.off <= off) ? { at, off } : best; }, null);
  const near = terms.map(() => []), away = (n, { words }, number) => { const had = near[n][number]; return had !== undefined ? had : near[n][number] = nearest(terms[n], words[number]); };
  const judge = (thing, alike) => {
    const how = [];
    for (let n = 0; n < terms.length; n++) {
      let best = null;
      const at = terms[n].findIndex(form => thing.text.includes(form.text));
      if (at >= 0) best = { at, off: 0 };
      else if (alike && terms[n][0].most) for (const number of thing.words) { const one = away(n, thing.known, number); if (one && !(best?.off <= one.off)) best = one; }
      if (!best) return null;
      how.push(best);
    }
    return how;
  };
  const exact = new Map(), similar = new Map(), found = () => exact.size ? exact : similar;
  function* over(things) {
    for (const thing of things) { const how = judge(thing, false); if (how) exact.set(thing, how); yield; }
    if (!exact.size) for (const thing of things) { const how = judge(thing, true); if (how) similar.set(thing, how); yield; }
  }
  const places = function* (text, form) { for (let at = text.indexOf(form.text); at >= 0; at = text.indexOf(form.text, at + form.text.length)) yield [at, at + form.text.length]; };
  const inWord = (text, at) => /^[\p{L}\p{N}]{2}$/u.test(text.slice(Math.max(0, at - 1), at + 1));
  return { terms, found, over, isExact: () => exact.size > 0,
    said() {
      const all = [...found().values()], others = terms.filter((_, n) => all.length && all.every(how => how[n].at === 1)).map(term => term[1].said);
      return [similar.size && !exact.size && ALIKE, others.length && `искали также: ${others.join(", ")}`].filter(Boolean).join(" · ");
    },
    // The best first: the fewest edits, then the most whole words, then the layout it was typed in.
    best() {
      const whole = ({ text }, form) => [...places(text, form)].some(([from, to]) => !inWord(text, from) && !inWord(text, to));
      const cost = (thing, how) => how.reduce(([edits, parts, others], { at, off }, n) => [edits + off, parts + (!off && !whole(thing, terms[n][at])), others + at], [0, 0, 0]);
      return Array.from(found(), ([thing, how]) => [thing, cost(thing, how)]).sort(([, a], [, b]) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]).map(([thing]) => thing);
    },
    // Where in a text that was found stands what found it, from and to, in order and none over another.
    marks(text) {
      const low = plain(text), all = [];
      for (const term of terms) {
        const here = term.flatMap(form => [...places(low, form)]);
        if (!here.length && !exact.size) for (const [at, word] of wordsIn(low)) { const one = nearest(term, word); if (one) {
          const form = term[one.at], end = word.indexOf("-", form.text.length - form.most); here.push([at, at + (end < 0 ? word.length : end)]); } }
        all.push(...here);
      }
      return all.sort(([a], [b]) => a - b).reduce((kept, [from, to]) => { const last = kept.at(-1);
        if (last && from <= last[1]) last[1] = Math.max(last[1], to); else kept.push([from, to]); return kept; }, []);
    } };
}
// The search of one field over `things()`: it starts once the keys rest, gives way to the page every SLICE milliseconds of
// work, and is ended by a newer key. `show` is handed the whole answer.
const REST = 150, SLICE = 10;
// The page's own work comes between, with none of the milliseconds a browser adds to a timer set again and again.
const breath = () => new Promise(done => { const { port1, port2 } = new MessageChannel(); port1.onmessage = () => { port1.close(); done(); }; port2.postMessage(0); });
function searcher(field, things, show) {
  let later = 0, turn = 0, owed = false;
  const stop = () => { clearTimeout(later); owed = false; return ++turn; };
  const all = (quest, some) => { for (const _ of quest.over(some)); return quest; };
  async function work(mine) {
    const quest = searchFor(field.value), had = new Set(things());
    let from = performance.now();
    for (const _ of quest.over([...had])) if (performance.now() - from >= SLICE) {
      await breath();
      if (mine !== turn) return;
      from = performance.now();
    }
    owed = false;
    // What has come in while it worked.
    show(all(quest, things().filter(thing => !had.has(thing))));
  }
  return { stop, owes: () => owed, soon(wait = REST) { const mine = stop(); owed = true; later = setTimeout(() => work(mine), wait); },
    // The answer owed is given at once; says whether one was.
    now() { if (!owed) return false; stop(); show(all(searchFor(field.value), things())); return true; } };
}

// The text under a node and where each piece of it starts. What is not in the line of its neighbour is apart from it, so
// that no word runs over the edge of a block.
const INLINED = ["A", "CODE", "DEL", "EM", "SPAN", "STRONG"];
function pieces(node, all = { text: "", at: [] }) {
  if (node.nodeType === 3) { all.at.push([all.text.length, node]); all.text += node.data; return all; }
  for (const kid of node.childNodes ?? []) pieces(kid, all);
  if (!INLINED.includes(node.tagName)) all.text += "\n";
  return all;
}

// What the search has of each entry drawn, and the words of the log that is open.
const drawnRows = new WeakMap();
let spoken = lexicon();
function entryRow(e) {
  const row = el("div", "entry"); row.dataset.kind = e.kind; row.dataset.nth = e.nth;
  // The search finds the text as it was written and as it is shown.
  let text = `${e.tool || ""} ${e.title} ${e.text}`;
  const shown = (cls, written) => { const box = markdown(el("div", cls), written.split("\n")); text += `\n${pieces(box).text}`; return box; };
  let body;
  if (e.kind === "say" || e.kind === "pr") body = shown(`say ${e.kind === "pr" ? "ok" : ""}`, e.text || e.title);
  else if (e.kind === "compact") { body = el("details"); body.append(el("summary", "dim", e.title)); squeeze = { row, text }; }
  else {
    const name = e.tool || { prompt: "Задание", error: "✗ Ошибка", result: "Вывод" }[e.kind];
    const first = e.title || e.text.split("\n", 1)[0].slice(0, 200);
    const cls = { tool: "run", error: "bad" }[e.kind] || "dim";
    if (e.text && (e.title || e.text !== first)) {
      body = el("details"); const s = el("summary");
      s.append(sketch("span", cls, `${name} `), first); body.append(s, e.kind === "prompt" ? shown("say", e.text) : el("pre", "", e.text));
      body.open = e.kind === "error";
    } else { body = el("div"); body.append(sketch("span", cls, `${name} `), first || (e.kind === "prompt" ? "" : "пусто")); }
  }
  row.append(el("span", "dim", clock(e.at)), body);
  drawnRows.set(row, findable(text, spoken));
  return row;
}
// The newest compaction drawn, with all its row says, and the row of each entry that stands folded in one, by its number.
let squeeze = null;
const within = new Map();
// The summary a compaction leaves and the skill loaded again after it go under its line. Gives that line's row.
function foldIn(e) {
  const written = markdown(el("div", "say"), e.text.split("\n")), { row } = squeeze;
  row.lastChild.append(el("p", "dim", e.tool), written); within.set(e.nth, row);
  squeeze.text += `\n${e.text}\n${pieces(written).text}`; drawnRows.set(row, findable(squeeze.text, spoken));
  return row;
}

// The answer the log shows, to which new entries are judged as they come.
let quest = searchFor(""), lamp = null;
const ofKind = rows => { const kinds = $("kind").value.split(" ").filter(Boolean); return [...rows].filter(row => !kinds.length || kinds.includes(row.dataset.kind)).map(row => drawnRows.get(row)); };
const hunt = searcher($("search"), () => ofKind($("log").querySelectorAll(".entry")), next => { quest = next; tell(); save(); });
function sift(rows) { for (const _ of quest.over(ofKind(rows))); tell(); }
function tell() {
  const all = [...$("log").querySelectorAll(".entry")], found = quest.found(), rows = []; tellSifts();
  for (const row of all) { const out = !found.has(drawnRows.get(row)); if (row.hidden !== out) row.hidden = out; if (!out) rows.push(row); }
  $("count").textContent = `${rows.length} из ${all.length}`; $("alike").textContent = quest.said();
  light(rows);
}
// The log is another's: what is typed is looked for in it from the start.
function anew() { hunt.stop(); squeeze = null; within.clear(); spoken = lexicon(); quest = searchFor($("search").value); $("alike").textContent = ""; light([]); tellSifts(); }
// What the journal is sifted by, in the one line a phone folds that into.
function tellSifts() { $("sifts").firstChild.textContent = [...["agent", "kind"].map(name => $(name).selectedOptions[0]?.text), $("search").value.trim() && `«${$("search").value.trim()}»`].filter(Boolean).join(" · "); }
$("sifts").onclick = () => $("sifts").setAttribute("aria-expanded", String($("sifts").ariaExpanded !== "true"));
// What was found is marked over the text and not in it, and in an entry only as it comes near the window.
function light(rows) {
  lamp?.disconnect(); lamp = null;
  if (!globalThis.Highlight) return;
  if (!quest.terms.length || !rows.length) { CSS.highlights.delete("found"); return; }
  const marks = new Highlight(), { marks: places } = quest;
  lamp = new IntersectionObserver((seen, own) => {
    for (const { isIntersecting, target } of seen) if (isIntersecting) {
      own.unobserve(target);
      const { text, at } = pieces(target.lastChild), piece = (to, last) => { const [from, node] = at.findLast(([start]) => last ? start < to : start <= to); return [node, Math.min(node.length, to - from)]; };
      for (const [from, to] of places(text)) { const [[startContainer, startOffset], [endContainer, endOffset]] = [piece(from), piece(to, true)];
        marks.add(new StaticRange({ startContainer, startOffset, endContainer, endOffset })); }
    }
    CSS.highlights.set("found", marks);
  }, { root: phone.matches ? null : $("log"), rootMargin: "100% 0px" });
  rows.forEach(row => lamp.observe(row));
}

function agents(list, shown) {
  const pick = $("agent");
  if (listed !== (listed = JSON.stringify(list)))
    pick.replaceChildren(new Option(whose(), ""), ...list.map(a => new Option(`агент: ${a.title}`, a.id)));
  pick.value = shown; tellSifts();
}

// Whose journal it is, bar its agents'.
const whose = () => chosen ? chosen.query.conduct ? "оркестратор" : "сама задача" : standing.name;
async function log() {
  clearTimeout(timer);
  if (!reading()) return;
  const mine = ++turn;
  let wait = 2000;
  try {
    const query = new URLSearchParams({ ...reading().query, from: cursor, session, agent: $("agent").value });
    const got = await ask(`/api/log?${query}`);
    if (mine !== turn) return;
    // What stood in place of the log goes with the first answer.
    if (!cursor) $("log").replaceChildren();
    // Nothing of a log that starts over is being read yet, but for one the page was opened again on.
    if (got.reset) { met = 0; $("log").replaceChildren(); anew(); pull = ""; if (session !== got.session) readAt = null; $("follow").checked = !readAt; }
    if (guest && guest !== got.agent) lose("run", GUEST);
    guest = ""; full = !got.more;
    [cursor, session] = [got.next, got.session];
    agents(got.agents, got.agent);
    const tall = $("log").scrollHeight, box = rolls($("log")), top = box.scrollTop, rows = [], changed = new Set();
    for (const e of got.entries.map(e => ({ ...e, nth: met++ }))) {
      // A session records its pull request again at every push.
      if (e.kind === "pr" && pull === (pull = e.title)) continue;
      if (e.kind === "fold" && squeeze) { changed.add(foldIn(e)); continue; }
      rows.push(entryRow(e)); changed.add(rows.at(-1));
    }
    $("log").prepend(...rows.toReversed());
    if (changed.size || got.reset) sift(changed);
    // What is being read stays where it is while newer entries come in above it.
    if (readAt) settleLog();
    else if (rows.length) box.scrollTop = $("follow").checked ? 0 : top + $("log").scrollHeight - tall;
    if (got.more) wait = 0;
  } catch (e) {
    if (mine !== turn) return;
    if (e.told && guest) { $("agent").value = guest = ""; readAt = null; lose("run", GUEST); return restart(); }
    if (e.told) $("log").replaceChildren(el("p", "dim", e.message));
    // The session stays: the next answer may be a relaunch's, and the server tells one by it.
    if (e.told) cursor = 0;
    wait = 5000;
  }
  timer = setTimeout(log, wait);
}

const GUEST = "Журнала этого агента больше нет, показан журнал самой задачи";
// Where the first line of a journal is on the page: under what stays over it.
const brink = box => phone.matches ? $("top").offsetHeight : box.offsetTop;
// The entry the reader has at the top, counted from the oldest, since newer ones come in above it, and how far into it.
function spot() {
  if ($("follow").checked) return null;
  const box = $("log"), rows = [...box.querySelectorAll(".entry")], top = row => row.offsetTop - brink(box), { scrollTop } = rolls(box);
  const at = rows.findIndex(row => !row.hidden && top(row) + row.offsetHeight > scrollTop);
  return at < 0 ? { n: -1, by: 0 } : { n: rows.length - 1 - at, by: scrollTop - top(rows[at]) };
}
// What is hidden has no scroll, so a page the reader comes back to is put where it was. An entry a search led to is known
// by its number among all the session's own, and is marked and opened.
function settleLog() {
  if (!inSight($("log")) || !full) return;
  const box = $("log"), roll = rolls(box), rows = [...box.querySelectorAll(".entry")], row = readAt && rows.at(-1 - readAt.n);
  const led = readAt?.nth != null && (within.get(readAt.nth) ?? rows.find(each => each.dataset.nth === String(readAt.nth)));
  if (led) {
    const fold = led.querySelector("details"); if (fold) fold.open = true;
    led.className = "entry at"; roll.scrollTop = led.offsetTop - brink(box) - 40;
  } else if ($("follow").checked) roll.scrollTop = 0;
  else if (row && readAt.n >= 0) roll.scrollTop = row.offsetTop - brink(box) + readAt.by;
  readAt = null;
}
function settleList() { if (listAt == null || !inSight($("list")) || !drawn) return; rolls($("list")).scrollTop = !phone.matches ? listAt : listAt > 0 ? listAt + $("list").offsetTop - $("top").offsetHeight : -listAt; listAt = null; }
function leavePlaces() { listAt ??= listSpot(); readAt ??= spot(); }
function listFree() { listAt = null; }
// The journal comes in place of the list, or the list in its place, each to where it was; one newly chosen has no place yet.
function bring(journal) {
  if (journal === opened) return;
  lapse();
  if (place() === "log") { if (journal) listAt ??= listSpot(); else readAt ??= spot(); }
  opened = journal; document.documentElement.dataset.screen = screenNow(); go("pushState");
  if (place() !== "log") return;
  if (journal) { rolls($("log")).scrollTop = 0; settleLog(); } else settleList();
}
function openAt(journal) { opened = journal; }
// A window grown past a phone's width, or shrunk to it, scrolls by another box: the entry read is found again in it, and the list starts from its top.
phone.onchange = () => { listAt = inSight($("list")) ? null : listAt ?? 0; if (!$("follow").checked) readAt ??= spotted; settleLog(); };

// The issue and the pull requests of the task whose journal is open.
function showWays() {
  const { repo, run, group } = reading()?.query ?? {}, n = latest?.nights.find(each => each.repo === repo && each.run === run), g = n?.groups.find(each => each.id === group);
  $("whose").textContent = !reading() ? "" : g?.title || (reading().query.conduct ? "Оркестратор" : reading().key);
  const said = JSON.stringify([group, g?.waited, g && tasksOf(n, g).map(id => traced[id])]);
  if ($("ways").dataset.said === said) return;
  const held = document.activeElement?.dataset?.key;
  $("ways").dataset.said = said; $("ways").replaceChildren(...g ? [...waysOf(tasksOf(n, g), "journal"), ...waitedWords(g.waited)] : []);
  if (held) document.querySelector(`#ways [data-key="${CSS.escape(held)}"]`)?.focus({ preventScroll: true });
}

// The log goes with its task: one the list no longer holds, or holds under a closed fold, is not what is being looked at.
const buttons = () => [...document.querySelectorAll(".task")].filter(b => b.dataset.key === chosen?.key);
const away = () => chosen && !buttons().some(b => !b.closest("details:not([open])"));
function leave() {
  buttons().forEach(b => b.setAttribute("aria-current", "false"));
  // An answer still on its way finds another turn and is dropped.
  go("replaceState"); bring(false); clearTimeout(timer); turn++; chosen = readAt = null; sought = widened = false;
  empty(); stand(); showWays();
}
function empty() {
  clearTimeout(timer); turn++; $("agent").replaceChildren(); $("count").textContent = ""; anew();
  $("log").replaceChildren(el("p", "dim", latest ? "Журналов ещё нет." : "Запуски ещё читаются."), ...latest ? [] : [bones(6)]);
}
// The journal for a reader who has chosen none: the open conductor's, else the newest run's. A run with no conductor, or none
// whose session is there, has its last task's.
function standby({ conducts, nights }) {
  const of = c => nights.filter(n => n.conducted && n.run >= c.run && !conducts.some(o => o.run > c.run && o.run <= n.run)), led = conducts.flatMap(c => of(c).filter(n => c.open || !n.open));
  const runs = [...conducts.map(c => ({ c, run: c.run, rank: c.open ? 0 : 2, nights: of(c) })), ...nights.filter(n => !led.includes(n)).map(n => ({ run: n.run, rank: n.open ? 1 : 2, nights: [n] }))];
  for (const { c, run, nights } of runs.sort((a, b) => a.rank - b.rank || (a.run < b.run ? 1 : -1))) {
    if (c?.log) return { key: `conduct/${run}`, query: { conduct: 1, run }, name: "оркестратор" };
    const at = ([, g]) => Date.parse(g.launched) || 0, [n, g] = nights.flatMap(n => n.groups.filter(g => g.log).map(g => [n, g])).reduce((a, b) => a && at(a) >= at(b) ? a : b, null) ?? [];
    if (g) return { key: `${n.repo}/${n.run}/${g.id}`, query: { repo: n.repo, run: n.run, group: g.id }, name: `последняя задача: ${g.title}` };
  }
  return null;
}
// One answer may have met a file half-written, and what a reader has gone down into is not taken away while it is there.
function stand() {
  if (chosen || !latest) return;
  const next = standby(latest);
  if (next?.key === standing?.key) { drift = 0; if (!next) empty(); return; }
  if (standing && (++drift < 2 || !$("follow").checked && [...document.querySelectorAll(".task")].some(b => b.dataset.key === standing.key))) return;
  standing = next; drift = 0;
  if (!next) { empty(); return; }
  const kept = next.key === mem.stand ? mem : {}; mem.stand = ""; unroll(kept);
}
function restart(from = "") { [cursor, session, full] = [0, from, false]; $("log").replaceChildren(bones(6)); $("count").textContent = ""; anew(); log(); }
// With what is `kept` of a log it is opened again as it was: its agent, and the place in it while the session is the same.
function choose(next, kept = {}) {
  chosen = next; standing = null; mem.stand = ""; missed = 0; sought = widened = false; lose("run"); go("pushState");
  document.querySelectorAll(".task").forEach(b => b.setAttribute("aria-current", String(b.dataset.key === next.key)));
  unroll(kept);
}
function unroll(kept) {
  listed = ""; guest = kept.agent || ""; readAt = kept.follow ? null : kept.read ?? null;
  $("agent").replaceChildren(new Option(whose(), ""), ...guest ? [new Option(`агент: ${guest}`, guest)] : []); $("agent").value = guest;
  restart(kept.session); showWays();
}
// The log of a run known by its key alone. Its line may be under a closed fold, or among the older runs, and is brought out.
function seek(key, kept) {
  const [repo, run = "", ...group] = key.split("/");
  choose({ key, query: repo === "conduct" ? { conduct: 1, run } : { repo, run, group: group.join("/") } }, kept);
  sought = !reveal();
}
function reveal() {
  const all = buttons();
  for (const b of all) for (let fold = b.closest("details"); fold; fold = fold.parentElement.closest("details")) fold.open = true;
  return all.length > 0;
}
// The list is drawn anew: the chosen task sought in it is brought out, by way of the older runs where it is not among these.
function bringOut() {
  if (sought && chosen) {
    if (reveal()) sought = widened = false;
    else if (!$("all").checked) $("all").checked = widened = true;
  }
}
// And one it holds no more is let go of.
function letGo() {
  // The server answers as if a file were empty when it meets it half-written, so one answer without the task is not enough.
  missed = away() ? missed + 1 : 0;
  if (missed > 1) {
    const { key } = chosen, there = buttons().length;
    if (widened) $("all").checked = false;
    leave();
    if (!there) lose("run", `Журнал закрыт: ${key} больше нет в списке`);
  }
}
// A toggle does not bubble, so the list hears its folds on the way down. A fold drawn open sends one too.
$("list").addEventListener("toggle", e => { if (!e.target.open && away()) leave(); }, true);
$("agent").onchange = () => { readAt = null; restart(); };
$("search").oninput = () => hunt.soon();
$("kind").onchange = () => hunt.soon(0);
// Scrolling down to read stops the jumps to the newest entry; coming back to the top starts them again. The margin is
// less than an entry's height, so one that comes in above the reader does not start them.
const followed = () => { if (inSight($("log"))) $("follow").checked = rolls($("log")).scrollTop < 10; };
$("log").onscroll = () => { if (!phone.matches) followed(); }; document.onscroll = () => { if (phone.matches) followed(); };
$("follow").onchange = () => { if ($("follow").checked) rolls($("log")).scrollTop = 0; };

// What is kept is the width the list came out at, since the window bounds it.
function widen(width) {
  document.body.style.setProperty("--side", `${width}px`);
  mem.side = $("list").offsetWidth; save();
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

// The graph of tasks.
// What an island lacks, as a mark at it: why is told by the sign of the data. A repository outside the run is dim there.
const UNREAD = ["⚠ список не прочитан", "⚠ PR не прочитаны"], lack = r => r.outside ? "dim" : "wait";
// What an island is red for: its `main`, or a harness sync that failed there.
const faulty = r => !!r.red?.length || [...tasks.values()].some(t => t.repo === r.name && t.sync && t.state === "error");
// The states named in the first view, and those drawn hollow: what waits by itself has a grey too near the green of a ready one.
const LOUD = ["work", "error", "owner", "ready"], PALE = Object.keys(TASKS).filter(state => ["rest", "track"].includes(TASKS[state][1]));
// An island is a table of cells of UNIT by ROW: a named task takes WIDE cells, so that its label has room. Each level of a
// chain is a terrace of its own, DROP lower and nearer than the one it waits on. TILT is the first view's, by which a
// layout measured in the plane of the screen is stood up in depth.
const UNIT = 38, ROW = 44, WIDE = 5, CROWN = 48, PAD = 12, GUT = 52, DROP = 24, TILT = 0.95, STEP = DROP * Math.cos(TILT);
const LOOSE = -2, IDLE = -1;

// Seats for one repository's tasks in a table so many cells wide: {cols, rows: {band: rows}, at: {id: seat}}. A band is a
// level of the chains, or the tasks tied to none, named or not. A task keeps the seat it `held` while that still stands under
// what it waits on and is wide enough, so a refresh moves only a task that has to move.
function seat(cols, list, tied, held) {
  const at = new Map(), rows = new Map(held?.rows), here = new Set(list.map(t => t.id));
  for (const [id, o] of held?.at ?? []) if (here.has(id)) at.set(id, o);
  const over = t => t.waits.filter(id => at.has(id) && !(id in t.behind) && id !== t.id).map(id => at.get(id));
  const want = t => { const own = over(t); return own.length ? own.reduce((sum, o) => sum + o.u, 0) / own.length : 0; };
  const rank = t => Object.keys(TASKS).indexOf(t.state), holds = t => Object.keys(t.behind).length;
  for (const level of [...new Set(list.map(t => t.level))].sort((a, b) => a - b)) {
    const row = list.filter(t => t.level === level).map(t => [t, want(t)])
      .sort(([a, x], [b, y]) => x - y || holds(b) - holds(a) || rank(a) - rank(b) || (a.number ?? 1e9) - (b.number ?? 1e9) || (a.id < b.id ? -1 : 1));
    for (const [t] of row) {
      const had = at.get(t.id), loud = LOUD.includes(t.state), w = loud ? WIDE : tied.has(t.id) ? 2 : 1;
      const band = tied.has(t.id) ? Math.max(had?.band >= 0 ? had.band : level, ...over(t).map(o => o.band + 1))
        : had && had.w >= w ? had.band : loud ? LOOSE : IDLE;
      if (had?.band === band && had.w >= w) continue;
      at.delete(t.id);
      const taken = [...at.values()].filter(o => o.band === band), near = want(t);
      let best = null;
      for (let r = 0; !best; r++) for (let u = 0; u + w <= cols; u++)
        if ((!best || Math.abs(u - near) < Math.abs(best.u - near)) && !taken.some(o => o.row === r && o.u < u + w && u < o.u + o.w)) best = { band, row: r, u, w };
      at.set(t.id, best); rows.set(band, Math.max(rows.get(band) ?? 0, best.row + 1));
    }
  }
  return { cols, rows, at };
}

// Where each band of a table starts and how deep it stands, and the size of the island that holds them all.
function measure(room) {
  const bands = new Map(); let from = 0, deep = -1;
  for (const band of [...room.rows.keys()].sort((a, b) => a - b)) {
    if (band >= 0) deep++;
    bands.set(band, { from, rows: room.rows.get(band), deep: Math.max(0, deep) }); from += room.rows.get(band);
  }
  return { ...room, bands, deep: Math.max(0, deep), w: room.cols * UNIT + 2 * PAD, h: CROWN + from * ROW + Math.max(0, deep) * STEP + PAD };
}

// The islands on shelves, each in the one of its shapes that lets the whole stand largest in a window of this size, and each
// shelf drawn out to the common width.
function pack(shapes, wide, high) {
  const all = [...shapes].map(([name, each]) => ({ name, each, area: Math.min(...each.map(s => s.w * s.h)) })).sort((a, b) => b.area - a.area || (a.name < b.name ? -1 : 1));
  // The lowest shelf no wider than `most` that holds these: the narrowest shape of each that is low enough.
  const shelf = (some, most) => {
    for (const h of [...new Set(some.flatMap(o => o.each.map(s => s.h)))].sort((a, b) => a - b)) {
      const on = some.map(o => ({ name: o.name, ...o.each.filter(s => s.h <= h).reduce((a, b) => !a || b.w < a.w ? b : a, null) }));
      const w = on.reduce((sum, s) => sum + s.w + GUT, -GUT);
      if (on.every(s => s.w) && w <= most) return { w, h, all: on };
    }
    return null; };
  const least = Math.max(0, ...all.map(o => Math.min(...o.each.map(s => s.w)))), full = all.reduce((sum, o) => sum + Math.max(...o.each.map(s => s.w)) + GUT, -GUT);
  let best = null;
  for (let n = 0; n <= 40 && all.length; n++) {
    const most = least * Math.max(1, full / least) ** (n / 40) + 1, rest = [{ h: -GUT, shelves: [] }];
    // The best shelves for the first `end` islands, from the best for fewer.
    for (let end = 1; end <= all.length; end++) for (let from = 0; from < end; from++) {
      const on = rest[from] && shelf(all.slice(from, end), most), h = on && rest[from].h + GUT + on.h;
      if (on && (!rest[end] || h < rest[end].h)) rest[end] = { h, shelves: [...rest[from].shelves, on] };
    }
    const { h, shelves } = rest.at(-1), w = Math.max(...shelves.map(s => s.w)), scale = Math.min(wide / w, high / h);
    if (!best || scale > best.scale * 1.001) best = { scale, w, h, shelves };
  }
  const plan = { w: best?.w ?? 0, h: best?.h ?? 0, shelves: [], isles: new Map() }; let v = 0;
  for (const { w, h, all } of best?.shelves ?? []) {
    const gaps = (all.length - 1) * GUT, draw = Math.min(1.7, (best.w - gaps) / (w - gaps)); let x = 0;
    plan.shelves.push({ v, h, names: all.map(s => s.name) });
    for (const s of all) { plan.isles.set(s.name, { ...s, x, v, w: s.w * draw, unit: (s.w * draw - 2 * PAD) / s.cols }); x += s.w * draw + GUT; }
    v += h + GUT;
  }
  return plan;
}

// A point of the scene as the camera sees it: right and up of the point it turns about, and how far beyond it.
function facing(cam, [x, y, z]) {
  [x, y, z] = [x - cam.x, y - cam.y, z - cam.z];
  const [sa, ca, sb, cb] = [Math.sin(cam.yaw), Math.cos(cam.yaw), Math.sin(cam.pitch), Math.cos(cam.pitch)];
  const deep = x * sa + z * ca;
  return [x * ca - z * sa, y * cb + deep * sb, deep * cb - y * sb];
}
// The camera's point moved by so much to the right and up of the view.
function shift(cam, right, up) {
  const [sa, ca, sb, cb] = [Math.sin(cam.yaw), Math.cos(cam.yaw), Math.sin(cam.pitch), Math.cos(cam.pitch)];
  cam.x += right * ca + up * sa * sb; cam.y += up * cb; cam.z += up * ca * sb - right * sa;
}

// A kept filter of a state the page no longer has is dropped, but for the one that has become several, and one of a repository it has not been told of hides nothing.
const space = $("space"), off = new Set(mem.off.flatMap(key => key === "waits" ? HELD : key).filter(key => key in TASKS)), gone = new Set(mem.gone), rooms = new Map();
let synced = mem.synced, bumped = mem.bumped || null, badges = [];
let tasks = new Map(), isles = [], plan = pack(new Map(), 1, 1), cam = null, picked = mem.task || null, chain = mem.chain || null, only = mem.only, over = null;
// The camera to be put back once there are islands, and whether the address chose the task before the tasks had come.
let camAt = mem.cam, linked = false;
let shown = [], labels = [], wanted = false, inks = null, graphed = "", asking = 0, size = [0, 0], frame = "", level = mem.flat;
const showing = () => !$("graph").hidden;
// A point of the plan, so far right and down, on a terrace so deep: laid out in the plane of the screen, or stood up in depth.
const solid = (x, v, deep = 0) => level ? [x, -v - deep * STEP, 0] : [x, -deep * DROP, -v / Math.sin(TILT)];
const isle = name => { const i = plan.isles.get(name); return i && solid(i.x, i.v); };
const point = id => { const t = tasks.get(id), i = plan.isles.get(t.repo), o = rooms.get(t.repo).at.get(id), b = i.bands.get(o.band);
  return solid(i.x + PAD + o.u * i.unit + UNIT * 0.45, i.v + CROWN + (b.from + o.row + 0.5) * ROW, b.deep); };
const listedNow = t => !off.has(t.state) && !gone.has(t.repo) && (!only || t.new) && (synced || !t.sync)
  && (!chain || t.id === chain || chain in t.ahead || chain in t.behind);
const lens = () => Math.min(...size) * 3.2;
const flat = p => { const [x, y, z] = facing(cam, p), s = lens() / (z + cam.dist);
  return z + cam.dist < 30 ? null : { x: size[0] / 2 + x * s, y: size[1] / 2 - y * s, s, far: z + cam.dist }; };

// Drawn when something changed and never on a clock: an open page that nothing happens to does no work.
const repaint = () => { inks = null; redraw(); };
function redraw() { if (!wanted && showing()) { wanted = true; requestAnimationFrame(() => { wanted = false; draw(); }); } }

// The corners of all an island holds, its terraces and its heading.
function corners(name) {
  const i = plan.isles.get(name), rows = [...i.bands.values()], right = i.x + i.w;
  return [[0, 0], ...rows.flatMap(b => [[b.from * ROW + CROWN - 4, b.deep], [(b.from + b.rows) * ROW + CROWN + PAD, b.deep]])]
    .flatMap(([v, deep]) => [solid(i.x, i.v + v, deep), solid(right, i.v + v, deep)]);
}
// The least outline round these points of the view, or nothing where one is behind the camera.
function outline(points) {
  const at = points.map(flat);
  if (at.includes(null)) return null;
  at.sort((a, b) => a.x - b.x || a.y - b.y);
  const half = all => { const side = [];
    for (const p of all) { while (side.length > 1 && (side.at(-1).x - side.at(-2).x) * (p.y - side.at(-2).y) <= (side.at(-1).y - side.at(-2).y) * (p.x - side.at(-2).x)) side.pop(); side.push(p); }
    return side.slice(0, -1); };
  return [...half(at), ...half(at.toReversed())];
}

// What stands over an island beside its name: [text, colour, whether a click on it lists Dependabot's pull requests]. Its
// tasks are one number, and where they are too far to be read they are those ready, in work, standing and tracked.
const heading = (r, far) => [...r.error ? [[UNREAD[0], lack(r)]] : !far ? [[`задач ${Object.values(r.counts).reduce((sum, n) => sum + n, 0)}`, "dim"]]
  : [...numbered(r.summary).filter(({ name }) => name !== "done").map(({ sign, n, cls }) => [`${sign} ${n}`, cls]),
    ...r.counts.tracking ? [[`${TASKS.tracking[0]} ${r.counts.tracking}`, TASKS.tracking[1]]] : []],
  ...r.syncs ? [[`${SYNC[0]} ${r.syncs}`, SYNC[1]]] : [], ...r.bumps?.length ? [[`${BUMPS[0]} ${r.bumps.length}`, BUMPS[1], true]] : [], ...r.unread ? [[UNREAD[1], lack(r)]] : []];
// A mark smaller than SIGNED has no sign in it, and an island whose waiting tasks have none is too far to be read.
const SIGNED = 5, afar = s => RADIUS.tasks * s < SIGNED;
// A text of the scene as the sign it opens with, if any, and the rest.
const parted = text => ICONS[text[0]] && text[1] === " " ? [text[0], text.slice(2)] : ["", text];
// A sign drawn on the scene in the colour that is set, with its middle at a point.
function stamp(g, sign, x, y, size, width = 1.8) {
  g.save(); g.translate(x - size / 2, y - size / 2); g.scale(size / 16, size / 16); g.lineWidth = width; g.lineCap = g.lineJoin = "round"; g.stroke(new Path2D(ICONS[sign])); g.restore();
}
// These texts in a line or two no wider than the room, each with its place, or nothing where they have no room.
function flow(g, texts, room, apart, size) {
  let x = 0, row = 0;
  const all = texts.map(each => { const [sign, rest] = parted(each[0]), wide = (sign ? size * 1.3 : 0) + g.measureText(rest).width; if (x && x + wide > room) { x = 0; row++; }
    const at = { each, x, row, wide }; x += wide + apart; return at; });
  return row > 1 || all.some(at => at.wide > room) ? null : all;
}

// Seats and shelves for what the filters leave. Laid out anew, every table takes the shape that suits the window; otherwise
// each keeps its own, and the islands move only when one has grown. Answers whether they moved.
function lay(anew) {
  const list = [...tasks.values()].filter(listedNow), here = new Set(list.map(t => t.id)), tied = new Set();
  for (const t of list) for (const id of t.waits) if (here.has(id)) tied.add(id).add(t.id);
  if (anew) rooms.clear();
  const shapes = new Map();
  for (const r of isles) {
    const own = list.filter(t => t.repo === r.name), held = rooms.get(r.name);
    const told = heading(r, true).reduce((sum, [text]) => sum + Math.max(56, text.length * 9), 0), least = Math.max(WIDE, Math.ceil(Math.max(r.name.length * 9, told) / UNIT));
    // A list the server met half-written has no tasks in this answer and has them in the next, so theirs is kept, but for
    // a sync that has no place yet.
    if (r.error && held && own.every(t => held.at.has(t.id))) { shapes.set(r.name, [measure({ ...held, cols: Math.max(held.cols, least) })]); continue; }
    if (!own.length) continue;
    const most = Math.max(least, Math.min(40, own.length * WIDE)), widths = held ? [Math.max(held.cols, least)] : Array.from({ length: most - least + 1 }, (_, i) => least + i);
    shapes.set(r.name, widths.map(cols => measure(seat(cols, own, tied, held))));
  }
  const sizes = all => JSON.stringify([...all].map(([name, s]) => [name, s.cols, [...s.rows]]).sort());
  const same = !anew && [...shapes.values()].every(all => all.length === 1) && sizes(plan.isles) === sizes([...shapes].map(([name, all]) => [name, all[0]]));
  if (!same) { const [w, h] = size[0] && size[1] ? size : [1600, 900]; plan = pack(shapes, w - CORNER - 48, h - 32); }
  for (const name of [...rooms.keys()]) if (!shapes.has(name)) rooms.delete(name);
  for (const [name, all] of shapes) { const { cols, rows, at } = same ? all[0] : plan.isles.get(name); rooms.set(name, { cols, rows, at }); }
  bare();
  return !same;
}

// How the graph stands in the window: how many windows wide or high it is, whichever is more, and how much of it is seen.
// One that reaches behind the camera has no size, and none of it counts as seen.
const MOST = 0.75, NEAR = 1.25;
// How wide a strip at the right the camera's buttons take, which a fitted graph leaves to them.
const CORNER = 36;
function stands() {
  const at = [...plan.isles.keys()].flatMap(corners).map(flat);
  if (!at.length || at.includes(null)) return { big: Infinity, seen: 0 };
  const [x, y] = ["x", "y"].map((key, n) => { const all = at.map(p => p[key]), [from, to] = [Math.min(...all), Math.max(...all)];
    return { big: (to - from) / size[n], seen: Math.max(0, Math.min(to, size[n]) - Math.max(from, 0)) / (to - from) }; });
  return { big: Math.max(x.big, y.big), seen: x.seen * y.seen };
}
// Whether the owner has brought the view nearer than all of the graph was last shown from, by more than a step of the wheel.
// A turn alone can make the graph wider than the window, and is no reason to let it go.
const neared = () => cam.dist * NEAR < cam.whole;
// A view somebody has moved, after the layout or the window changed from how it stood in `was`. One brought near to read a
// part is left where it is while the graph has no room in the window; any other gets the graph back when it has gone out.
function keep(was) {
  const now = stands(), out = now.seen < MOST;
  if (neared() ? now.big <= 1 && out : now.seen < 1 && (out || was.seen === 1 || !cam.put)) frameAll(cam.dist);
}

// The first view: every island in the window, as large as it lets them stand.
function fit() {
  cam = { yaw: 0, pitch: level ? 0 : TILT, dist: 1, still: true };
  frameAll();
}
// Every island in the window by the turn the camera has, from no nearer than `least`.
function frameAll(least = 0) {
  if (!plan.isles.size) return;
  [cam.x, cam.y, cam.z] = solid(plan.w / 2, plan.h / 2);
  const all = [...plan.isles.keys()].flatMap(corners);
  // Each step centres the corners and comes as near as still holds them all.
  const step = nearest => {
    const at = all.map(flat);
    if (at.includes(null)) { cam.dist *= 1.5; return; }
    const [xs, ys] = [at.map(p => p.x), at.map(p => p.y)], [l, r, t, b] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    shift(cam, (l + r - size[0] + CORNER) / 2 * cam.dist / lens(), (size[1] - t - b) / 2 * cam.dist / lens());
    cam.dist = Math.max(nearest, cam.dist * Math.max((r - l) / Math.max(100, size[0] - CORNER - 32), (b - t) / Math.max(100, size[1] - 24)));
  };
  cam.dist = 8 * Math.max(plan.w, plan.h, 400);
  for (let i = 0; i < 30; i++) step(lens() / 2.4);
  // What counts as near goes by where the graph fits, and not by how far off the owner had gone.
  cam.first = lens() / cam.dist; cam.whole = cam.dist;
  if (least > cam.dist) { cam.dist = least; for (let i = 0; i < 8; i++) step(least); }
}
function home() { lay(true); fit(); }

// The island nearest to what the camera looks at, and the point a view is held by: such an island, or the middle of them all.
const nearest = () => { const far = name => { const [x, y, z] = isle(name), i = plan.isles.get(name); return Math.hypot(x + i.w / 2 - cam.x, y - cam.y, z - cam.z); };
  return [...plan.isles.keys()].sort((a, b) => far(a) - far(b))[0]; };
const base = name => name ? isle(name) : solid(plan.w / 2, plan.h / 2);
// A moved view as it is kept: by that point, since a layout made anew may set the islands elsewhere. One nobody has moved
// is fitted to the window anew, and so is not kept.
const room = () => [...size, plan.w, plan.h].map(Math.round).join();
function snap() {
  if (!cam || cam.still) return cam ? null : camAt;
  const { yaw, pitch, dist, first, whole, put } = cam, held = neared() ? nearest() : "", [x, y, z] = base(held);
  return { yaw, pitch, dist, first, whole, put: !!put, held, by: [cam.x - x, cam.y - y, cam.z - z], room: room() };
}
const sees = () => [...plan.isles.keys()].some(name => { const at = corners(name).map(flat).filter(Boolean);
  return at.length && ["x", "y"].every((key, n) => Math.max(...at.map(p => p[key])) > 0 && Math.min(...at.map(p => p[key])) < size[n]); });
function aim({ yaw, pitch, dist, first, whole, put, held, by, room: was }) {
  Object.assign(cam, { yaw, pitch, put, still: false }); frameAll();
  const to = base(held);
  if (to) { const [x, y, z] = to.map((n, i) => n + by[i]); Object.assign(cam, { x, y, z, dist, first, whole }); }
  if (!to || !sees()) { frameAll(); cam.put = false; } else if (was !== room()) keep({});
}
// All of the graph again, by the turn it has.
function centre() { if (cam) { frameAll(); cam.put = false; redraw(); } }

// The layout after the tasks or the filters changed. A view nobody has moved is fitted again; one that was moved keeps
// its turn and goes with the middle of the graph, or, brought near, with the island it is over.
function settle(anew) {
  const was = cam && !cam.still && stands(), held = was && neared() && nearest(), from = was && base(held);
  if (lay(anew) && cam) {
    const to = was && base(held);
    if (cam.still) fit(); else if (!to) frameAll(cam.dist);
    else { [cam.x, cam.y, cam.z] = [cam.x + to[0] - from[0], cam.y + to[1] - from[1], cam.z + to[2] - from[2]]; keep(was); }
  }
  redraw();
}

function ink(name) {
  if (!inks) { inks = {};
    for (const each of ["bg", "card", "line", "text", "dim", "run", "ok", "bad", "wait", "own", "rest", "track"]) {
      $("tip").style.color = `var(--${each})`; inks[each] = getComputedStyle($("tip")).color; }
    $("tip").style.color = ""; }
  return inks[name];
}

// How strong a task or an edge is drawn while one is chosen: the chosen and the next level full, each further paler.
const FAINT = 0.13, strength = level => level === undefined ? FAINT : Math.max(0.4, 1 - 0.17 * Math.max(0, level - 1));
const RADIUS = { work: 12, error: 12, owner: 12, ready: 11, conductor: 9, answered: 9, tasks: 9, date: 9, files: 9, main: 9, unplaced: 9, paused: 7, tracking: 7 };

// The way of the edges from one island to another: out into the gap between the shelves, along it, past the shelves between
// by the nearest gap in each, and in. Edges of one pair of islands go as one line, and each pair has a lane of its own.
// One drawn whole, from task to task, leaves and enters by the island's right edge, where `hall` brings it.
function route(from, to, lane, whole = false) {
  const a = plan.isles.get(from), b = plan.isles.get(to), on = name => plan.shelves.findIndex(s => s.names.includes(name));
  const [i, j] = [on(from), on(to)], aside = (lane % 5 - 2) * 7, down = j >= i, gap = n => (plan.shelves[n]?.v ?? plan.h + GUT) - GUT / 2 + aside;
  const inside = (o, x) => whole ? o.x + o.w - 5 : Math.min(o.x + o.w - 20, Math.max(o.x + 20, x)), end = (o, low) => o.v + (low ? o.h - o.deep * STEP : 0);
  let x = inside(a, b.x + b.w / 2 + aside * 2), g = down ? i + 1 : i;
  const way = [solid(x, end(a, down), down ? a.deep : 0), solid(x, gap(g))], last = j > i ? j : j + 1;
  for (; g !== last; g += down ? 1 : -1) {
    const row = plan.shelves[down ? g : g - 1].names.map(name => plan.isles.get(name)), gaps = [row[0].x, ...row.map(o => o.x + o.w + GUT)].map(at => at - GUT / 2 + aside);
    const aim = b.x + b.w / 2; x = gaps.reduce((best, at) => Math.abs(at - aim) < Math.abs(best - aim) ? at : best);
    way.push(solid(x, gap(g)), solid(x, gap(g + (down ? 1 : -1))));
  }
  x = inside(b, a.x + a.w / 2 + aside * 2);
  return [...way, solid(x, gap(last)), solid(x, end(b, j <= i), j <= i ? b.deep : 0)];
}

// The tasks of the groups that hold this one, all of its own repository. A server not yet restarted names none.
const holders = t => (t.held ?? []).filter(id => tasks.has(id));

const FONT = "system-ui, sans-serif";
function cut(g, text, room) {
  if (g.measureText(text).width <= room) return text;
  let [low, high] = [0, text.length];
  while (low < high) { const mid = (low + high + 1) >> 1; if (g.measureText(`${text.slice(0, mid).trimEnd()}…`).width <= room) low = mid; else high = mid - 1; }
  return low ? `${text.slice(0, low).trimEnd()}…` : "";
}
// A text in lines no wider than its room, the last cut where it does not end.
function fold(g, text, room, most) {
  const lines = [], words = text.split(/\s+/);
  while (words.length && lines.length < most) {
    let line = words.shift();
    if (lines.length === most - 1) { lines.push(cut(g, [line, ...words].join(" "), room)); break; }
    while (words.length && g.measureText(`${line} ${words[0]}`).width <= room) line += ` ${words.shift()}`;
    if (g.measureText(line).width > room) { lines.push(cut(g, [line, ...words].join(" "), room)); break; }
    lines.push(line);
  }
  return lines.filter(Boolean);
}

function draw() {
  const box = $("scene"), ratio = devicePixelRatio || 1, next = [box.clientWidth, box.clientHeight];
  if (!next[0] || !next[1]) return;
  const resized = next.join() !== size.join(), was = resized && cam && !cam.still && stands();
  size = next;
  if (space.width !== Math.round(size[0] * ratio) || space.height !== Math.round(size[1] * ratio))
    [space.width, space.height] = size.map(n => Math.round(n * ratio));
  // A new window is laid out anew. A row or the card that has grown only leaves the scene less room, so the tasks keep
  // their places and an unmoved view is fitted again. A moved one keeps its tasks' places in either.
  const old = frame; frame = `${innerWidth}x${innerHeight}`;
  if (!cam || cam.still && old !== frame) home(); else if (cam.still && resized) fit(); else if (was) keep(was);
  const g = space.getContext("2d");
  if (camAt && plan.isles.size) { const at = camAt; camAt = null; aim(at); }
  // A view of nothing is no view: what comes later is fitted, however the pointer has moved until then.
  if (!plan.isles.size) cam = null;
  g.setTransform(ratio, 0, 0, ratio, 0, 0); g.clearRect(0, 0, ...size); g.lineJoin = "round"; g.textBaseline = "alphabetic";
  badges = [];
  if (!cam) { [shown, labels] = [[], []]; return; }
  const root = picked && tasks.get(picked), depth = id => id === picked ? 0 : root?.behind[id];
  const line = points => { g.beginPath(); points.forEach(p => g.lineTo(p.x, p.y)); };
  const arrow = (x, y, ux, uy, long) => { line([[0, 0], [-1, -0.5], [-1, 0.5]].map(([a, b]) => ({ x: x + (ux * a - uy * b) * long, y: y + (uy * a + ux * b) * long }))); g.fill(); };
  // A line of several points with its corners rounded, and an arrow where it ends.
  const wire = (points, long) => {
    const [a, z] = points.slice(-2), far = Math.hypot(z.x - a.x, z.y - a.y) || 1, [ux, uy] = [(z.x - a.x) / far, (z.y - a.y) / far];
    g.beginPath(); g.moveTo(points[0].x, points[0].y);
    points.slice(1, -1).forEach((p, i) => g.arcTo(p.x, p.y, points[i + 2].x, points[i + 2].y, 12));
    g.lineTo(z.x - ux * long, z.y - uy * long); g.stroke(); arrow(z.x, z.y, ux, uy, long);
  };

  shown = [...tasks.values()].filter(t => rooms.get(t.repo)?.at.has(t.id)).map(t => ({ t, ...flat(point(t.id)) })).filter(p => p.s).sort((a, b) => b.far - a.far);
  for (const p of shown) p.r = Math.min(30, Math.max(3.5, RADIUS[p.t.state] * p.s));
  const by = new Map(shown.map(p => [p.t.id, p])), ties = [], pairs = new Map();
  for (const p of shown) for (const id of p.t.waits) {
    const from = by.get(id); if (!from) continue;
    const chained = depth(id) !== undefined && depth(p.t.id) > 0;
    const tie = { from, p, chained, lit: chained || over === id || over === p.t.id || picked === p.t.id, ringed: p.t.cycle && id in p.t.behind || id === p.t.id };
    ties.push(tie);
    if (from.t.repo !== p.t.repo) { const key = `${from.t.repo}>${p.t.repo}`; pairs.set(key, [...pairs.get(key) ?? [], tie]); }
  }
  // A group's hold is no dependency, so it is lit from its own two ends alone and is in no chain.
  for (const p of shown) for (const id of holders(p.t)) {
    const from = by.get(id); if (from) ties.push({ from, p, held: true, lit: [id, p.t.id].some(end => end === over || end === picked) });
  }
  const bold = tie => { g.globalAlpha = tie.chained ? strength(depth(tie.p.t.id)) : tie.lit ? 0.9 : root ? FAINT : 0.55;
    g.strokeStyle = g.fillStyle = ink(tie.ringed ? "bad" : tie.lit ? "text" : "dim"); g.lineWidth = tie.lit ? 2.5 : 1.25; };

  const seen = [...plan.isles].map(([name, i]) => ({ name, i, r: isles.find(r => r.name === name), ring: outline(corners(name)) })).filter(o => o.ring);
  for (const { i, r, ring } of seen) {
    line(ring); g.closePath(); g.globalAlpha = 0.7; g.fillStyle = ink("card"); g.fill(); g.globalAlpha = 1;
    g.lineWidth = 1; g.strokeStyle = ink(faulty(r) ? "bad" : "line"); g.stroke();
    for (const b of i.bands.values()) {
      if (!b.deep) continue;
      const v = i.v + CROWN + b.from * ROW, step = [solid(i.x, v - 4, b.deep), solid(i.x + i.w, v - 4, b.deep)].map(flat);
      if (!step.includes(null)) { line(step); g.globalAlpha = 0.6; g.stroke(); g.globalAlpha = 1; }
    }
  }
  [...pairs].forEach(([key, all], lane) => {
    const way = route(...key.split(">"), lane).map(flat);
    if (way.includes(null)) return;
    g.setLineDash([7, 5]); g.globalAlpha = root || over ? FAINT : 0.4; g.strokeStyle = g.fillStyle = ink("dim"); g.lineWidth = Math.min(4, 1 + all.length * 0.5);
    wire(way, 9); g.setLineDash([]);
    const on = name => plan.shelves.findIndex(s => s.names.includes(name)), [i, j] = key.split(">").map(on), full = route(...key.split(">"), lane, true).map(flat);
    for (const tie of all) if (tie.lit) {
      const [out, into] = [hall(tie.from.t.id, j >= i, true), hall(tie.p.t.id, j <= i, false)];
      if (![...out, ...full, ...into].includes(null)) { bold(tie); wire([tie.from, ...out, ...full.slice(1, -1), ...into, short(into.at(-1), tie.p)], 9); }
    }
  });
  for (const tie of ties) {
    const { from, p } = tie; if (from.t.repo !== p.t.repo) continue;
    // A slight bow, to the side the labels are not on, takes a line past the marks between its ends.
    const long = Math.hypot(p.x - from.x, p.y - from.y) || 1, bow = long > 1.6 * ROW * p.s ? Math.min(0.12, UNIT * 0.4 * p.s / long) * 2 : 0;
    const [mx, my] = [(p.x + from.x) / 2 - (p.y - from.y) * bow, (p.y + from.y) / 2 + (p.x - from.x) * bow], end = short({ x: mx, y: my }, p);
    const far = Math.hypot(end.x - mx, end.y - my) || 1, [ux, uy] = [(end.x - mx) / far, (end.y - my) / far];
    bold(tie); if (tie.held) { g.setLineDash([0, 6]); g.lineCap = "round"; g.lineWidth += 1.25; }
    g.beginPath(); g.moveTo(from.x, from.y); g.quadraticCurveTo(mx, my, end.x - ux * 6, end.y - uy * 6); g.stroke();
    g.setLineDash([]); g.lineCap = "butt"; arrow(end.x, end.y, ux, uy, 8);
  }

  for (const p of shown) {
    const { t, r } = p, [mark, color] = TASKS[t.state], step = depth(t.id), pale = PALE.includes(t.state);
    const disc = (x, y, r) => { g.beginPath(); g.arc(x, y, r, 0, 7); };
    const body = r => { if (!t.sync) disc(p.x, p.y, r); else { g.beginPath(); g.rect(p.x - r * 0.92, p.y - r * 0.92, r * 1.84, r * 1.84); } };
    g.globalAlpha = 1; g.fillStyle = ink("bg"); body(r); g.fill();
    g.globalAlpha = root ? strength(step) : 1; g.fillStyle = g.strokeStyle = ink(color);
    if (pale) { g.lineWidth = 1.25; g.stroke(); } else g.fill();
    if (r >= SIGNED) { g.strokeStyle = ink(pale ? color : "bg"); stamp(g, mark, p.x, p.y, r * 1.3, 2); }
    // What is new wears a dot, and what depends on the chosen task its steps from it; neither touches the state's colour.
    if (t.new) { g.fillStyle = ink("bg"); disc(p.x + r * 0.8, p.y - r * 0.8, Math.max(2.5, r * 0.36) + 1.5); g.fill();
      g.fillStyle = ink(FRESH[1]); disc(p.x + r * 0.8, p.y - r * 0.8, Math.max(2.5, r * 0.36)); g.fill(); }
    if (step > 0) { const small = Math.max(7, r * 0.6); g.fillStyle = ink("text"); disc(p.x - r * 0.8, p.y - r * 0.8, small); g.fill();
      g.font = `700 ${Math.round(small * 1.4)}px ${FONT}`; g.textAlign = "center"; g.textBaseline = "middle"; g.fillStyle = ink("bg"); g.fillText(step, p.x - r * 0.8, p.y - r * 0.8 + 1); }
    if (t.id === picked || t.cycle || t.id === over) { body(r + 3); g.lineWidth = 2; g.strokeStyle = ink(t.cycle ? "bad" : "text"); g.stroke(); }
    g.globalAlpha = 1;
  }

  g.textAlign = "left"; g.textBaseline = "alphabetic"; labels = [];
  const taken = shown.map(p => ({ box: [p.x - p.r - 1, p.y - p.r - 1, p.x + p.r + 1, p.y + p.r + 1] }));
  const free = ([l, t, r, b]) => [...taken, ...labels].every(({ box }) => box[0] >= r || box[2] <= l || box[1] >= b || box[3] <= t);
  for (const { name, i, r, ring } of seen) {
    const s = flat(solid(i.x, i.v))?.s ?? cam.first, big = Math.min(26, Math.max(11, 14.5 * s)), small = Math.min(22, Math.max(10, 12 * s)), room = i.w * s - 2 * PAD * s;
    g.font = `600 ${big}px ${FONT}`; const title = cut(g, name, room) || name, wide = g.measureText(title).width, high = big * 1.2, leading = small * 1.3;
    const top = ring.reduce((a, b) => a.y < b.y ? a : b), rest = flat(solid(i.x + PAD, i.v + 6));
    // The heading stands on its island, and above it, in the window, where marks are in its place. What has room in neither is left out.
    let told = [], at = null;
    g.font = `600 ${small}px ${FONT}`;
    for (const texts of [heading(r, afar(s)), heading(r), []]) {
      told = flow(g, texts, room, small * 0.7, small); if (!told) continue;
      const whole = Math.max(wide, ...told.map(({ x, wide }) => x + wide)), deep = told.length ? (told.at(-1).row + 1) * leading : 0, frame = (x, y) => [x, y, x + whole, y + high + deep];
      const own = rest && frame(rest.x, rest.y), over = frame(top.x - whole / 2, top.y - high - deep - 3);
      at = own && free(own) ? own : over[0] >= 0 && over[1] >= 0 && over[2] <= size[0] && free(over) ? over : texts.length ? null : own ?? over; if (at) break;
    }
    labels.push({ name, box: at }); g.lineWidth = 3; g.strokeStyle = ink("card");
    g.font = `600 ${big}px ${FONT}`; g.fillStyle = ink(r.error && r.outside ? "dim" : "text"); g.strokeText(title, at[0], at[1] + big); g.fillText(title, at[0], at[1] + big);
    g.font = `600 ${small}px ${FONT}`;
    for (const { each: [text, color, lists], x, row, wide } of told) { const left = at[0] + x, y = at[1] + high + row * leading;
      if (lists) badges.push({ name, box: [left - 3, y - 2, left + wide + 3, y + leading + 2] });
      const [sign, words] = parted(text), from = left + (sign ? small * 1.3 : 0);
      if (sign) { stamp(g, sign, left + small / 2, y + small * 0.65, small, 6); g.strokeStyle = ink(color); stamp(g, sign, left + small / 2, y + small * 0.65, small); g.strokeStyle = ink("card"); }
      g.fillStyle = ink(color); g.strokeText(words, from, y + small); g.fillText(words, from, y + small); }
  }
  const close = lens() / cam.dist > 1.5 * cam.first, order = Object.keys(TASKS), first = p => p.t.id === picked ? -2 : p.t.id === over ? -1 : depth(p.t.id) ?? 99;
  const named = shown.filter(p => first(p) < 99 || !root && (LOUD.includes(p.t.state) || close));
  for (const p of named.sort((a, b) => first(a) - first(b) || order.indexOf(a.t.state) - order.indexOf(b.t.state) || a.far - b.far)) {
    const { t } = p, unit = plan.isles.get(t.repo).unit * p.s, seated = rooms.get(t.repo).at.get(t.id);
    const text = `${t.number ? `#${t.number}` : "без номера"}${t.cycle ? " ⟳ цикл" : ""} ${t.title}`, x = p.x + p.r + 5;
    // A label has the cells up to the next task of its row, and fewer or one line where another is in the way of that.
    const beside = [...rooms.get(t.repo).at.values()].filter(o => o.band === seated.band && o.row === seated.row && o.u > seated.u).map(o => o.u);
    const cells = Math.min(3 * WIDE, Math.min(rooms.get(t.repo).cols, ...beside) - seated.u);
    const font = Math.min(cells < 3 ? 13 : 22, Math.max(11, 12 * p.s)), tall = font * 1.25; g.font = `${t.id === picked ? "600 " : ""}${font}px ${FONT}`;
    const most = Math.max(1, Math.min(close ? 3 : 2, Math.floor((ROW * p.s - 3) / tall)));
    for (const [some, rows] of [[cells, most], [cells, 1], [Math.min(cells, 2), most], [Math.min(cells, 2), 1]]) {
      const lines = fold(g, text, some * unit - (some === cells && !beside.length ? UNIT * 0.45 : RADIUS.work + 1) * p.s - p.r - 9, rows);
      if (!lines.length || !lines[0].startsWith(text.split(" ")[0])) continue;
      const high = lines.length * tall, box = [x - 2, p.y - high / 2 - 1, x + Math.max(...lines.map(l => g.measureText(l).width)) + 3, p.y + high / 2 + 1];
      if (!free(box)) continue;
      labels.push({ id: t.id, box }); g.globalAlpha = root ? Math.max(0.65, strength(depth(t.id))) : 1;
      g.fillStyle = ink("card"); g.fillRect(box[0], box[1], box[2] - box[0], box[3] - box[1]);
      g.fillStyle = ink("text"); lines.forEach((l, n) => g.fillText(l, x, box[1] + 1 + n * tall + font)); g.globalAlpha = 1;
      break;
    }
  }
}
// The way between a mark and the edge of its island, by the space between the rows: `low` where it comes to the bottom.
function hall(id, low, leaving) {
  const t = tasks.get(id), i = plan.isles.get(t.repo), o = rooms.get(t.repo).at.get(id), b = i.bands.get(o.band), side = i.x + i.w - 5;
  const x = i.x + PAD + o.u * i.unit + UNIT * 0.45, v = i.v + CROWN + (b.from + o.row + (leaving ? 0.95 : 0.05)) * ROW;
  const way = [solid(x, v, b.deep), solid(side, v, b.deep), low ? solid(side, i.v + i.h - i.deep * STEP, i.deep) : solid(side, i.v)].map(flat);
  return leaving ? way : way.reverse();
}
// The end of a line that comes from `from` to a mark, at the mark's edge.
const short = (from, p) => { const long = Math.hypot(p.x - from.x, p.y - from.y) || 1, r = (p.r + 3) / long; return { x: p.x - (p.x - from.x) * r, y: p.y - (p.y - from.y) * r }; };

const hit = e => { const box = space.getBoundingClientRect(), x = e.clientX - box.left, y = e.clientY - box.top, far = p => Math.hypot(p.x - x, p.y - y);
  const mark = shown.filter(p => far(p) < Math.max(e.pointerType === "touch" ? 22 : 10, p.r + 3)).sort((a, b) => far(a) - far(b))[0];
  return mark?.t.id ?? labels.find(({ id, box: [l, t, r, b] }) => id && x >= l && x <= r && y >= t && y <= b)?.id ?? null; };

const badge = e => { const box = space.getBoundingClientRect(), x = e.clientX - box.left, y = e.clientY - box.top;
  return badges.find(({ box: [l, t, r, b] }) => x >= l && x <= r && y >= t && y <= b)?.name ?? null; };

// A task found by the search or named on a card may be one the filters hide, so they let it through.
function admit(t) { synced ||= !!t.sync; off.delete(t.state); gone.delete(t.repo); only &&= t.new; if (!listedNow(t)) chain = null; }
function pick(id) {
  picked = id; bumped = null; lose("task"); go("pushState"); const t = tasks.get(id);
  if (t && !listedNow(t)) { admit(t); sieve(); }
  card(); redraw();
}

const leads = (text, url) => { const a = el("a", "", text); a.href = url; a.target = "_blank"; a.rel = "noreferrer"; return a; };
// Dependabot's open pull requests of one repository, each with the task a night repairs or holds it under.
function list(name) { picked = null; bumped = name; lose("task"); go("pushState"); card(); redraw(); }
function bumps(r) {
  const ul = el("ul");
  ul.append(...r.bumps.map(b => { const li = el("li"), id = `${r.name}#${b.issue}`; li.append(leads(`#${b.number} ${b.title}`, b.url));
    if (b.work) li.append(sketch("small", TASKS.work[1], ` ${TASKS.work[0]} ${TASKS.work[2]}`));
    if (tasks.has(id)) { const to = el("button", "", `задача #${b.issue}`); to.type = "button"; to.onclick = () => pick(id); li.append(" ", to); }
    return li; }));
  return [el("h2", "", `${r.name}: ${BUMPS[2]}, ${r.bumps.length}`), ul];
}

// The chosen task beside the scene: what holds it, what it holds, and the way to its issue and its log.
function card() {
  const t = tasks.get(picked), box = $("card"), r = !t && isles.find(r => r.name === bumped);
  if (r?.bumps?.length) { box.replaceChildren(...bumps(r)); return; }
  if (!t) { box.replaceChildren(el("p", "dim", "Щёлкните по задаче: загорится всё, что от неё зависит.")); return; }
  const [mark, color, word] = TASKS[t.state], link = (text, act) => { const b = el("button", "", text); b.type = "button"; b.onclick = act; return b; };
  const named = id => { const other = tasks.get(id), li = el("li"), [sign, cls, is] = TASKS[other.state];
    li.append(link(`${other.repo === t.repo ? "" : other.repo}${other.number ? `#${other.number}` : ""} ${other.title}`, () => pick(id)), sketch("small", cls, ` ${sign} ${is}`)); return li; };
  const list = (title, ids) => { if (!ids.length) return []; const ul = el("ul"); ul.append(...ids.map(named)); return [el("h2", "", title), ul]; };
  const rows = [el("h2", "", `${t.repo}${t.number ? `#${t.number}` : ""} ${t.title}`), sketch("p", color, `${mark} ${word}`)];
  if (t.new) rows.push(sketch("p", FRESH[1], t.outside ? `${FRESH[0]} Новая: её ещё нет в списке задач` : `${FRESH[0]} Новая: ни одна ночь её ещё не брала`));
  if (t.note) rows.push(el("p", "", t.note));
  if (t.why) { const why = el("p", "", t.why); why.append(...lateFor(t)); rows.push(why); }
  if (t.resume) rows.push(el("p", "", resumes(t)));
  if (t.cause) rows.push(el("p", "dim", `Почему отложена: ${t.cause}`));
  if (t.reason) rows.push(el("p", "bad", t.reason));
  if (t.last) rows.push(el("p", "dim", t.last));
  if (t.cycle) rows.push(sketch("p", "bad", "⟳ Ошибка в списке: задача через другие ждёт саму себя"));
  const about = el("p", "dim"); about.append(...[t.severity, t.group && `группа ${t.group}`, ...waitedOf(t.waited)].filter(Boolean).flatMap((each, at) => at ? [" · ", each] : [each])); rows.push(about);
  const ways = el("p");
  if (t.url && !(t.sync && traced[t.id])) ways.append(leads(t.sync ? "Pull request на GitHub" : "Задача на GitHub", t.url), " ");
  for (const pulls of pullsOf([t.id], "card")) { const line = el("p", "traced"); line.append(pulls); rows.push(line); }
  // A finished night is in the archive, and past the newest few only on demand; the log goes with its line there.
  if (t.log) ways.append(link("Журнал", () => { const { repo, run, group, past } = t.log; if (past) $("archive").open = $("all").checked = true; if (phone.matches) bring(true); turnTo("log"); seek(`${repo}/${run}/${group}`); }), " ");
  ways.append(link(chain === t.id ? "Показать все задачи" : "Только её цепочка", () => { chain = chain === t.id ? null : t.id; sieve(); card(); }));
  rows.push(ways, ...list("Ждёт", t.waits), ...list("Её держит группа задач", holders(t)));
  // An open sync may wait too, and is no task.
  const levels = Object.keys(t.behind).filter(id => !tasks.get(id)?.sync).map(id => t.behind[id]), direct = Object.keys(t.behind).filter(id => t.behind[id] === 1);
  rows.push(...list("Держит", direct), ...list("Ждут, пока закончит её группа", [...tasks.values()].filter(each => holders(each).includes(t.id)).map(each => each.id)));
  if (levels.length) rows.push(el("p", "", `Зависят от неё: ${levels.length} — ` + [...new Set(levels)].sort((a, b) => a - b)
    .map(l => `уровень ${l}: ${levels.filter(x => x === l).length}`).join(", ")));
  const held = document.activeElement?.dataset?.key;
  box.replaceChildren(...rows.filter(row => row.textContent));
  if (held) document.querySelector(`#card [data-key="${CSS.escape(held)}"]`)?.focus({ preventScroll: true });
}

// What a filter changes is laid out anew. A chosen task it hides is let go, or all that is left would stay as faint as
// what does not depend on it, with nothing on the scene to say why.
function sieve() {
  const t = tasks.get(picked);
  if (t && !listedNow(t)) { picked = null; go("replaceState"); card(); }
  $("whole").hidden = !chain; dials.forEach(sync => sync()); settle(true);
}
const dials = [];
function boxes() {
  dials.length = 0;
  // A click with Ctrl, Alt, Shift or Cmd leaves this one of its row alone, and the same click again brings the row back.
  const dial = (row, count, on, act) => { const b = chip(row, count()), number = b.lastChild;
    b.onclick = e => { act(!on(), e.ctrlKey || e.altKey || e.shiftKey || e.metaKey); sieve(); };
    const say = () => { b.setAttribute("aria-pressed", String(on())); number.textContent = String(count()); }; dials.push(say); say(); return b; };
  const flip = (set, keys, key) => (on, lone) => {
    if (!lone) { set[on ? "delete" : "add"](key); return; }
    const was = keys.every(each => set.has(each) === (each !== key)); set.clear(); if (!was) keys.filter(each => each !== key).forEach(each => set.add(each)); };
  const states = Object.keys(TASKS), names = isles.map(r => r.name), alone = "Щелчок с Ctrl или Shift оставит только это", many = test => () => [...tasks.values()].filter(test).length;
  const fresh = dial(titled(FRESH), many(t => t.new), () => only, on => { only = on; }); fresh.className += " sole";
  $("states").replaceChildren(...states.map(key => dial([...titled(TASKS[key]).slice(0, 4), `${TASKS[key][4]}. ${alone}`], many(t => !t.sync && t.state === key), () => !off.has(key), flip(off, states, key))),
    dial(titled(SYNC), many(t => t.sync), () => synced, on => { synced = on; }), fresh);
  $("islands").replaceChildren(...names.map(name => dial(["", "", name, name, alone], many(t => !t.sync && t.repo === name), () => !gone.has(name), flip(gone, names, name))));
}
// The filters as the page first opens with them.
const unsifted = () => [...off].join() === "tracking" && !isles.some(r => gone.has(r.name)) && !only && synced && !chain;
$("reset").onclick = () => { off.clear(); off.add("tracking"); gone.clear(); only = false; synced = true; chain = null; sieve(); card(); };

// A repository with nothing to draw takes a line under the scene and no island.
function bare() {
  const rows = isles.filter(r => !gone.has(r.name) && !plan.isles.has(r.name)).map(r => r.error ? sketch("span", lack(r), `${r.name}: ${UNREAD[0]}`)
    : el("span", "dim", `${r.name}: ${Object.keys(r.counts).length || r.syncs ? "все задачи скрыты фильтрами" : "открытых задач нет"}`));
  for (const r of isles) if (!gone.has(r.name)) {
    if (r.unread && !plan.isles.has(r.name)) rows.push(sketch("span", lack(r), `${r.name}: ${UNREAD[1]}`));
    if (r.bumps?.length && !plan.isles.has(r.name)) { const b = sketch("button", "", `${r.name}: ${BUMPS[0]} ${r.bumps.length}`); b.type = "button"; b.onclick = () => list(r.name); rows.push(b); }
  }
  $("foot").replaceChildren(...rows); $("foot").hidden = !rows.length;
  const out = [...tasks.values()].filter(t => !listedNow(t)).length;
  $("hid").textContent = out ? `скрыто ${out} из ${tasks.size}` : ""; $("reset").hidden = unsifted();
}
$("resources").open = mem.resources;
$("resources").ontoggle = redraw;

function take(all) {
  const names = isles.map(r => r.name).join(), blind = all.repos.filter(r => r.error).map(r => r.name);
  const kept = id => all.nodes.some(t => t.id === id) || blind.includes(owners.get(id) ?? id?.split(/[# ]/)[0]);
  const nodes = all.nodes.map(t => ({ ...t, state: stateOf(t) }));
  tasks = new Map(nodes.map(t => [t.id, t]));
  isles = all.repos.map(r => { const counts = {}; for (const t of nodes) if (t.repo === r.name && !t.sync) counts[t.state] = (counts[t.state] ?? 0) + 1; return { ...r, counts }; });
  for (const id of new Set([picked, chain])) if (id && !kept(id)) lose("task", `Задачи ${id} в графе больше нет`);
  if (!kept(picked)) picked = null;
  if (!kept(chain)) chain = null;
  for (const t of all.nodes) owners.set(t.id, t.repo);
  $("blank").hidden = true;
  if (names !== isles.map(r => r.name).join()) boxes(); else dials.forEach(sync => sync());
  Object.assign(traced, all.links);
  const said = lexicon(); targets = all.nodes.map(({ id, title }) => { const pulls = (traced[id]?.pulls ?? []).map(p => `PR #${p.number}`); return findable([`${id} ${title}`, ...pulls].join(" "), said, { id, title, pulls }); });
  if (finder.owes() || !$("found").hidden) finder.soon(0);
  const t = tasks.get(picked);
  if (t && !listedNow(t)) { if (linked) admit(t); else { lose("task", `Задачу ${picked} скрыли фильтры`); picked = null; } dials.forEach(sync => sync()); }
  linked &&= !!picked && !t; go("replaceState");
  $("whole").hidden = !chain; settle(false); card();
}
const owners = new Map();

// The search over the tasks shows its answer in a list under its field, whose best is aimed at from the start.
const LISTED = 50;
let targets = [], aimed = null;
const options = () => [...$("finds").childNodes];
const finder = searcher($("find"), () => targets, found => {
  if (!found.terms.length) { shut(); return; }
  const best = found.best(), shown = best.slice(0, LISTED);
  $("foundsaid").textContent = [!best.length && "ничего не найдено", found.said(), best.length > LISTED && `показаны ${LISTED} из ${best.length}`].filter(Boolean).join(" · ");
  $("finds").replaceChildren(...shown.map(({ id, title, pulls }, n) => {
    // A pull request is on the line where it is what was searched for.
    const li = el("li"), met = pulls.filter(pull => found.marks(pull).some(([start, end]) => /\d/.test(pull.slice(start, end)))), text = [`${id} ${title}`, ...met].join(" · "); let from = 0;
    li.id = `find-${n}`; li.role = "option"; li.dataset.id = id; li.onclick = () => settleOn(id);
    for (const [start, end] of found.marks(text)) { li.append(text.slice(from, start), el("mark", "", text.slice(start, end))); from = end; }
    li.append(text.slice(from)); return li; }));
  $("found").hidden = false; $("find").ariaExpanded = "true"; beneath();
  choice(Math.max(0, shown.findIndex(t => t.id === aimed)));
  sure = found.isExact();
});
let sure = false;
function choice(n) {
  const all = options(), li = all[(n + all.length) % all.length];
  all.forEach(each => { each.ariaSelected = String(each === li); });
  aimed = li?.dataset.id ?? null;
  if (li) { $("find").setAttribute("aria-activedescendant", li.id); li.scrollIntoView({ block: "nearest" }); } else $("find").removeAttribute("aria-activedescendant");
}
function beneath() {
  const { left, bottom } = $("find").getBoundingClientRect(), { style } = $("found");
  style.left = `${Math.max(8, Math.min(left, innerWidth - $("found").offsetWidth - 8))}px`; style.top = `${bottom + 2}px`; style.maxHeight = `${Math.max(80, innerHeight - bottom - 12)}px`;
}
function shut() { finder.stop(); $("found").hidden = true; $("finds").replaceChildren(); $("find").ariaExpanded = "false"; $("find").removeAttribute("aria-activedescendant"); aimed = null; }
function settleOn(id) { $("find").value = ""; shut(); pick(id); }
$("find").oninput = () => { aimed = null; finder.soon(); };
$("find").onfocus = () => { if ($("find").value.trim()) finder.soon(0); };
$("find").onblur = shut;
$("find").onkeydown = e => {
  const open = !$("found").hidden, step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (e.isComposing) return;
  if (e.key === "Enter") {
    // One similar to what was typed is taken only once the reader has seen it named.
    if (finder.now() ? sure && aimed : open && aimed) settleOn(aimed); else if (!open) finder.soon(0);
  } else if (step) { e.preventDefault(); if (open) choice(options().findIndex(li => li.dataset.id === aimed) + step); else finder.soon(0); }
  else if (e.key === "Escape" && open) { e.stopPropagation(); e.preventDefault(); shut(); }
};
// A press on the list leaves the focus in the field.
$("found").onmousedown = e => e.preventDefault();
$("sift").onscroll = () => { if (!$("found").hidden) beneath(); };

async function graph() {
  clearTimeout(asking);
  if (!showing()) return;
  try {
    const all = await ask("/api/graph"), text = JSON.stringify(all);
    await panelled;
    if (text !== graphed) { graphed = text; take(all); }
    breaks(GRAPH);
  } catch (e) { if (showing()) breaks(GRAPH, e.told ? e.message : "не отвечает"); }
  clearTimeout(asking); asking = setTimeout(graph, 5000);
}

// The task an address names is chosen as the page opens, and one the graph does not hold is looked for in a new reading.
function pickAt(task) { if (task != null) picked = task || null; linked = !!task; if (picked) bumped = null; }
function readAnew() { linked = true; graphed = ""; graph(); }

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

// The search over every journal. The server finds, by the rules the searches here go by, and gives of each entry the piece
// that holds every word; the page says and marks by them what was found.
let looked = 0, lookLater = 0;
const lookSoon = (wait = REST) => { looked++; clearTimeout(lookLater); lookLater = setTimeout(lookUp, wait); };
const repoName = name => name === "conduct" ? "оркестратор" : name;
const runName = run => { const [, year, month, date, hour, minute] = /^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)/.exec(run) || []; return year ? `${date}.${month} ${hour}:${minute}` : run; };
// What was chosen stays in its list though the index has no such run any more.
function choices(runs) {
  const [repo, run] = [$("lookrepo").value || mem.lookrepo, $("lookrun").value || mem.lookrun], key = r => `${r.repo}/${r.run}`;
  mem.lookrepo = mem.lookrun = "";
  const repos = new Set([...runs.map(r => r.repo), ...repo ? [repo] : []]), ofRepo = runs.filter(r => !repo || r.repo === repo).map(key);
  if (run && !ofRepo.includes(run)) ofRepo.push(run);
  const fill = (box, first, names, said, value) => { const text = names.join("\n"); if (box.dataset.names !== text || !box.options.length) { box.dataset.names = text;
    box.replaceChildren(new Option(first, ""), ...names.map(name => new Option(said(name), name))); } box.value = value; };
  fill($("lookrepo"), "все репозитории", [...repos].sort(), repoName, repo);
  fill($("lookrun"), "все запуски", ofRepo, name => { const [of, run] = name.split("/"); return `${repoName(of)} ${runName(run)}`; }, run);
}
const bulk = n => n < 1e6 ? "меньше 1 МБ" : n < 1e9 ? `${Math.round(n / 1e6)} МБ` : `${number(n / 1e9)} ГБ`;
function freshness(state, since) {
  if (!state) return "индекс ещё не создан";
  const at = state.until && new Date(state.until), now = new Date();
  const done = state.left ? `проиндексировано не всё, осталось ${bulk(state.left)}`
    : at ? `проиндексировано до ${at.toDateString() === now.toDateString() ? at.toLocaleTimeString("ru", { timeStyle: "short" }) : day(at)}` : "индекс создаётся";
  // An hour's slack, since the index lets its oldest go at a pass and not at each question.
  return state.floor > since + 36e5 ? `${done} · записи раньше ${day(state.floor)} в него не вошли` : done;
}
async function lookUp() {
  clearTimeout(lookLater);
  const mine = ++looked, q = $("look").value, since = Date.now() - $("lookdays").value * 864e5;
  if (place() !== "search") return;
  try {
    const chosenRun = $("lookrun").value || mem.lookrun, [ofRun, run = ""] = chosenRun.split("/");
    const got = await ask(`/api/search?${new URLSearchParams({ q, repo: ofRun || $("lookrepo").value || mem.lookrepo, run, kind: $("lookkind").value, since: Math.round(since) })}`);
    if (mine !== looked) return;
    choices(got.runs); $("fresh").textContent = freshness(got.state, since); showHits(got, q); lookLater = setTimeout(stay, 5000);
  } catch (e) {
    // What stands under the words is another question's answer until this one is answered, so it is asked again.
    if (mine === looked) { $("fresh").textContent = e.told ? e.message : "Сервер не отвечает"; lookLater = setTimeout(lookUp, 5000); }
  }
}
// What was found stands still under the reader, and only how far the index has come is asked again.
async function stay() {
  const mine = looked;
  if (place() !== "search") return;
  try { const { state, runs } = await ask("/api/search"); if (mine !== looked) return; choices(runs); $("fresh").textContent = freshness(state, Date.now() - $("lookdays").value * 864e5); }
  catch (e) { if (mine === looked) $("fresh").textContent = e.told ? e.message : "Сервер не отвечает"; }
  if (mine === looked) lookLater = setTimeout(stay, 5000);
}
const ENTRY = { say: ["dim", ""], prompt: ["dim", "Задание"], pr: ["ok", ""], tool: ["run", "Команда"], error: ["bad", "✗ Ошибка"], result: ["dim", "Вывод"],
  compact: ["dim", ""], service: ["dim", ""], fold: ["dim", ""] };
function showHits({ groups, cut, full }, text) {
  const quest = searchFor(text), known = lexicon(), hits = groups.flatMap(g => g.hits);
  for (const _ of quest.over(hits.map(h => findable(h.text, known))));
  $("looksaid").textContent = !quest.terms.length ? "" : [!hits.length && !cut && "ничего не найдено", quest.said(),
    full && `показаны ${hits.length} новейших`, cut && "поиск прерван по времени, сузьте его"].filter(Boolean).join(" · ");
  $("hits").replaceChildren(...groups.map(g => {
    const box = el("section"), h = el("h2", "", g.group ? `${g.repo} · ${g.title} ` : `${g.title} `);
    h.append(el("small", "", [runName(g.run), g.group].filter(Boolean).join(" · "))); box.append(h);
    for (const hit of g.hits) {
      const b = el("button", "hit"), [cls, word] = ENTRY[hit.kind] || ENTRY.say, said = el("span"); let from = 0;
      for (const [start, end] of quest.marks(hit.text)) { said.append(hit.text.slice(from, start), el("mark", "", hit.text.slice(start, end))); from = end; }
      said.append(hit.text.slice(from));
      b.append(el("span", "dim", `${day(hit.at)} `), ...hit.agent ? [el("span", "dim", `агент: ${hit.about} `)] : [], ...word ? [sketch("span", cls, `${word} `)] : [], said);
      b.onclick = () => openHit(g, hit); box.append(b);
    }
    if (g.more) box.append(el("p", "dim", "в этом журнале есть ещё"));
    return box;
  }));
}
// A filter of the log would hide the entry it is opened at, or those about it.
function openHit({ repo, run, group }, { agent, session, nth }) {
  $("kind").value = $("search").value = "";
  if (phone.matches) bring(true); turnTo("log"); seek(group ? `${repo}/${run}/${group}` : `conduct/${run}`, { agent, session, read: { n: -1, by: 0, nth } });
}
// The field stands over every page, and its words, Enter in it or its key open the search.
$("look").oninput = () => { if (place() === "search") lookSoon(); else if ($("look").value.trim()) turnTo("search"); };
$("look").onkeydown = e => { if (e.key !== "Enter" || e.isComposing) return; if (place() === "search") lookSoon(0); else turnTo("search"); };
// By its place too, since another layout has another sign on it.
addEventListener("keydown", e => {
  if (e.key !== "/" && (e.code !== "Slash" || e.shiftKey) || e.ctrlKey || e.altKey || e.metaKey || e.target.closest?.("input:not([type=checkbox], [type=radio]), select, textarea")) return;
  e.preventDefault(); if (place() === "search") $("look").focus(); else turnTo("search"); $("look").select();
});
$("lookrepo").onchange = () => { $("lookrun").value = ""; lookSoon(0); };
for (const name of ["lookrun", "lookkind", "lookdays"]) $(name).onchange = () => lookSoon(0);
$("home").onclick = () => { cam = camAt = null; redraw(); };
$("centre").onclick = centre;
// The flat view is the same layout seen straight on, with nothing nearer or farther, so it does not turn.
const lie = () => { if (level) icon("flat", "◈", "Объёмный вид"); else icon("flat", "▱", "Плоский вид");
  const ways = el("ul"); ways.append(...[`${BUMPS[0]} — ${BUMPS[3]}`, "→ — от задачи к той, что её ждёт; пунктир — между репозиториями",
    "···▸ — от задачи идущей группы к той, которая начнётся не раньше, чем эта группа закончит"].map(text => sketch("li", "", text)));
  $("how").replaceChildren(el("p", "", `Левая кнопка двигает граф, ${level ? "" : "правая или Shift вращает, "}колесо приближает, двойной щелчок по пустому месту показывает весь граф. На сенсорном экране граф двигают и приближают двумя пальцами.`), ways); };
icon("centre", "⛶", "Весь граф, без смены поворота"); icon("home", "⌂", "Исходный вид"); icon("near", "+", "Ближе"); icon("far", "−", "Дальше"); icon("help", "?", "Как двигать граф и что значат линии");
const explain = on => { $("how").hidden = !on; $("help").setAttribute("aria-expanded", String(on)); };
$("help").onclick = () => explain($("how").hidden); explain(mem.help);
for (const [id, by] of [["near", 0.8], ["far", 1.25]]) $(id).onclick = () => { if (cam) zoom(by); };
$("flat").onclick = () => { level = !level; camAt = null; if (cam) fit(); lie(); card(); redraw(); };
lie();
$("whole").onclick = () => { chain = null; sieve(); card(); };

const turn3 = (yaw, pitch) => { if (level) return; cam.still = false; cam.yaw += yaw; cam.pitch = Math.min(1.5, Math.max(-0.3, cam.pitch + pitch)); };
// A view put where it stands by hand: moved or brought nearer, and not only turned.
const placed = () => { cam.still = false; cam.put = true; };
// Nearer or farther about a point of the view, which stays where it is.
function zoom(by, x = size[0] / 2, y = size[1] / 2) {
  const dist = Math.min(6e4, Math.max(60, cam.dist * by)), moved = (cam.dist - dist) / lens();
  shift(cam, (x - size[0] / 2) * moved, (size[1] / 2 - y) * moved); cam.dist = dist; placed(); redraw();
}
let drag = null;
// The left button moves the scene, as on a map; the right one or Shift turns it, where there is depth, and the cursor says so.
const turns = e => !level && (e.button === 2 || e.shiftKey), grip = on => { space.className = on ? "turns" : ""; };
space.oncontextmenu = e => e.preventDefault();
// One finger is the page's, to scroll it over the scene, and picks a task by a tap; two move the scene and bring it nearer.
const fingers = new Map(), midst = () => { const [a, b] = [...fingers.values()]; return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, apart: Math.hypot(a.x - b.x, a.y - b.y) }; };
const lift = e => { if (!fingers.delete(e.pointerId)) return false; if (!fingers.size) pinched = false; return true; };
let pinched = false;
for (const name of ["touchstart", "touchmove"]) space.addEventListener(name, e => { if (e.touches.length > 1 && e.cancelable) e.preventDefault(); }, { passive: false });
function pinch(e) {
  if (fingers.size !== 2) { fingers.set(e.pointerId, { x: e.clientX, y: e.clientY }); return; }
  const was = midst(); fingers.set(e.pointerId, { x: e.clientX, y: e.clientY }); const now = midst(), box = space.getBoundingClientRect();
  shift(cam, (was.x - now.x) * cam.dist / lens(), (now.y - was.y) * cam.dist / lens()); placed();
  zoom(was.apart / Math.max(1, now.apart), now.x - box.left, now.y - box.top);
}
space.onpointerdown = e => { if (e.pointerType === "touch") { fingers.set(e.pointerId, { x: e.clientX, y: e.clientY }); pinched ||= fingers.size > 1; return; }
  if (e.button === 1 || drag) return;
  drag = { x: e.clientX, y: e.clientY, far: false, move: !turns(e), button: e.button }; grip(!drag.move); space.setPointerCapture(e.pointerId); };
space.onpointermove = e => {
  if (!cam) return;
  if (e.pointerType === "touch") { if (fingers.has(e.pointerId)) pinch(e); return; }
  if (!drag) { grip(turns(e)); const id = hit(e), t = tasks.get(id), box = $("scene").getBoundingClientRect();
    if (t) { $("tip").textContent = `${t.id} ${t.title} — ${TASKS[t.state][2]}${t.new ? `, ${FRESH[2]}` : ""}`;
      for (const pulls of pullsOf([t.id])) { const line = el("div"); line.append(pulls); $("tip").append(line); }
      $("tip").style.left = `${Math.max(0, Math.min(e.clientX - box.left + 14, box.width - 330))}px`; $("tip").style.top = `${e.clientY - box.top + 14}px`; }
    $("tip").hidden = !t; space.style.cursor = !t && badge(e) ? "pointer" : ""; if (id !== over) { over = id; redraw(); } return; }
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if (!drag.far && Math.hypot(dx, dy) < 5) return;
  drag.far = true; $("tip").hidden = true; [drag.x, drag.y] = [e.clientX, e.clientY];
  if (drag.move) { shift(cam, -dx * cam.dist / lens(), dy * cam.dist / lens()); placed(); } else turn3(-dx * 0.006, dy * 0.006);
  redraw();
};
const choosing = e => { const id = hit(e), name = badge(e); if (!id && name) list(name); else pick(id); };
space.onpointerup = e => { if (e.pointerType === "touch") { const tap = !pinched; if (lift(e) && tap) choosing(e); return; } const was = drag; drag = null; grip(!level && e.shiftKey); if (was && !was.far && was.button === 0) choosing(e); };
space.onpointercancel = e => { if (lift(e)) return; drag = null; grip(false); };
space.ondblclick = e => { if (!hit(e) && !badge(e)) centre(); };
space.onpointerleave = () => { $("tip").hidden = true; if (over) { over = null; redraw(); } };
space.onwheel = e => { e.preventDefault(); if (!cam) return; const box = space.getBoundingClientRect();
  zoom(Math.exp(Math.max(-100, Math.min(100, e.deltaY)) * 0.0015), e.clientX - box.left, e.clientY - box.top); };
space.onkeydown = e => {
  const by = { ArrowLeft: [0.1, 0], ArrowRight: [-0.1, 0], ArrowUp: [0, -0.1], ArrowDown: [0, 0.1] }[e.key], near = { "+": 0.85, "=": 0.85, "-": 1.18 }[e.key];
  if (!cam || !by && !near) return;
  e.preventDefault(); if (by) { if (level) { shift(cam, -400 * by[0] / cam.first, 400 * by[1] / -cam.first); placed(); } else turn3(...by); redraw(); } else zoom(near);
};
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
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", repaint);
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
{
  const { page, journal, task, run } = named(), log = run ?? mem.run; openAt(journal); go("replaceState");
  pickAt(task);
  for (const name of ["find", "search", "kind", "look", "lookkind", "lookdays"]) $(name).value = mem[name];
  // What the boxes hold from now on is theirs; the two whose choices the server gives take theirs with its first answer.
  mem.look = mem.lookkind = "";
  // A choice the page no longer offers leaves the box with none.
  for (const [name, first] of [["kind", ""], ["lookkind", ""], ["lookdays", NEW.lookdays]]) if ($(name).selectedIndex < 0) $(name).value = first;
  for (const name of ["all", "follow"]) $(name).checked = mem[name];
  $("archive").open = mem.archive;
  if (log) seek(log, log === mem.run ? mem : {});
  turnTo(page ?? (PAGES.includes(mem.page) ? mem.page : "log"));
}
runs();
