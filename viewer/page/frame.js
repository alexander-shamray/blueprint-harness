// The frame: the one place that reads the server, the address and the history, the switch of the pages and the head.
import {
  $, el, signed, sketch, bones, TASKS, state, WAITS, clock, day, until, lasting, spent, quiet, FINISHED, stepLine,
  titled, capital, chip, hinted, hush, lapse, hint, icon, plural, comma, number, today, gigabytes, leads
} from "./words.js";
import { NEW, LOOKS, mem, phone, inSight, rolls, tops, steady, listSpot, unfolded, opens } from "./record.js";
import { lexicon, findable, searchFor, REST, searcher } from "./search.js";
import {
  off, gone, synced, bumped, only, chain, picked, tasks, level, showing, repaint, redraw, snap, pick, card, beneath,
  graph, readAnew, drag, grip
} from "./graph.js";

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
  PAGES, named, go, lose, ask, traced, pullsOf, waitedOf, numbered, lateFor, resumes, GRAPH, breaks, panelled, runs,
  bring, openAt, seek, turnTo
};