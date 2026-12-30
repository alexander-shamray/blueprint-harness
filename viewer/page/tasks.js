// The cards of tasks: a group of a night, its pull requests, its load and what it is at.
import { el, sketch, TASKS, BETWEEN, state, lasting, spent, quiet, plural, comma, number, gigabytes, leads } from "./words.js";
import { phone, unfolded, opens } from "./record.js";
import { marksOf } from "./lists.js";
import { chosen, bring, choose } from "./journal.js";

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
// The merge-time guard of a pull request, by its state: a sign, a colour, what a row says and what a card adds. One that failed
// under a live executor waits to be started again, since a failure of the change itself ends that executor.
const GUARDS = { running: ["⟳", "run", "последняя проверка", " перед слиянием"], again: ["●", "dim", "последняя проверка не прошла", ", агент ждёт, чтобы начать её снова"], failed: ["✗", "bad", "последняя проверка не прошла", ""] };
const GUARD = "Последняя проверка перед слиянием: проверки ещё раз, над pull request вместе со свежим main. Она идёт отдельным запуском, и на странице pull request её нет";
// How long one is usually, by those that had nothing to repeat and those that ran checks: past the first bound it is of the others.
function usually([short, whole], since) {
  const least = short && Math.ceil(short / 60), most = whole && Math.ceil(whole / 60);
  if (least && (new Date() - new Date(since)) / 6e4 <= least) return `обычно до ${lasting(least)}${most ? `, с повтором проверок до ${lasting(most)}` : ""}`;
  return most ? `обычно до ${lasting(most)}` : "";
}
function guardOf(p, key) {
  const { state, since, usual, url } = p.guard, [icon, cls, word, more] = GUARDS[state === "failed" && p.now ? "again" : state] ?? GUARDS.failed;
  const tail = more + (state === "running" ? `, ${comma(`идёт ${spent(since)}`, usually(usual, since))}` : "");
  const box = el("span", "guard"), said = sketch("span", cls, icon), rest = el("span", "rest"), run = leads("запуск", url);
  run.dataset.key = `${key}/guard`; said.append(el("span", "says", ` ${word}`)); rest.append(`${tail} · `, run); box.append(said, rest);
  box.title = `${word}${tail}\n${GUARD}`; return box;
}
// How long the guards of these tasks go, which changes with no new answer.
const agesOf = ids => ids.flatMap(id => traced[id]?.pulls ?? []).filter(p => p.guard).map(p => spent(p.guard.since)).join();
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
    if (p.guard) told.push(" ", guardOf(p, a.dataset.key)); else if (word) say("span", cls, icon, word);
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
// A line of its own to each of these tasks, { id, name, title, url, waits, closed }: its number, which leads to its issue, its whole title, how many wait for it,
// and that it is closed where others of its group are not.
const linesOf = (rows, key) => rows.map(({ id, name, title, url, waits, closed }) => {
  const line = el("div", "line"), number = url ? leads(name, url) : name;
  if (url) { number.title = `Задача ${id} на GitHub`; number.dataset.key = `issue/${key}/${id}`; }
  line.append(number, ` ${title}`); if (waits) line.append(" ", el("span", "dim", `ждут: ${waits}`)); if (closed) line.append(" ", sketch("span", "dim", "✓ закрыта")); return line; });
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
// What a task takes of the machine, as its runner read it: its share of the whole processor over the last minute, with its
// containers and its pull request's checks on this laptop, and its memory. One read without them shows its threads. A tenth of
// the processor is little. A heavy task is at work as any other, so its mark is a word and no warning.
const inGigabytes = bytes => `${gigabytes(bytes)}\u00a0ГБ`, rounded = n => n >= 1 ? Math.round(n) : Math.round(n * 10) / 10;
const threads = n => `${number(rounded(n))}\u00a0${Number.isInteger(rounded(n)) ? plural(rounded(n), "поток", "потока", "потоков") : "потока"}`;
const percent = (n, of) => `${number(rounded(100 * n / of))}\u00a0%`;
const SHARES = { own: "Свои процессы", containers: "Контейнеры и сборки образов", checks: "Проверки её PR на этом ноутбуке" };
function takenOf(load) {
  if (!load) return [];
  const heavy = load.heavy.length > 0, line = el("span", `load ${!heavy && load.threads < load.of / 10 ? "dim" : ""}`), bar = el("span", "fill"), part = el("span");
  part.style.width = `${Math.min(100, 100 * load.threads / load.of).toFixed(1)}%`; bar.append(part); bar.ariaHidden = "true";
  line.append(bar, el("span", "", load.parts ? `${percent(load.threads, load.of)} процессора · ${inGigabytes(load.memory)}` : `${number(rounded(load.threads))} из ${load.of} потоков · ${inGigabytes(load.memory)} · только агент`), ...heavy ? [el("b", "", "тяжёлая")] : []);
  line.title = [...load.parts ? ["Какую долю всего процессора задача занимала за последнюю минуту, с программами, которые уже закончились, и сколько памяти занимает сейчас. Все задачи и то, что вне задач, вместе дают загрузку ноутбука",
    ...Object.entries(SHARES).map(([part, name]) => `${name}: ${percent(load.parts[part].threads, load.of)}, ${threads(load.parts[part].threads)}, ${inGigabytes(load.parts[part].memory)}`)]
    : ["Сколько потоков процессора занимал за последнюю минуту сам агент, с программами, которые уже закончились, и сколько памяти занимает сейчас. Контейнеры задачи и проверки её PR сюда не входят"],
    load.programs.length && `Больше всего${load.parts ? " из своих" : ""}: ${load.programs.map(p => `${p.name} ${threads(p.threads)}, ${inGigabytes(p.memory)}`).join("; ")}`,
    `Время процессора${load.parts ? " у своих процессов" : ""} с начала: ${lasting(Math.round(load.spent / 60))}`, heavy && "Тяжёлая: уже минуту занимает больше трети потоков или больше 8 ГБ памяти"].filter(Boolean).join("\n");
  return [line];
}
// What the machine does for no task, named by what does it. A check goes on the page under its runner and what it checks.
const WORKS = { runner: w => `раннер ${w.name}${w.pr ? `, PR #${w.pr}` : w.branch ? `, ветка ${w.branch}` : " без задания"}`, containers: w => `контейнеры ${w.name}`, builds: () => "сборка образов",
  distribution: () => "программы в WSL", docker: () => "сам Docker", antivirus: () => "антивирус", system: () => "система" };
// The rest of the machine's load past the tasks' own, a line each. The figures are of several minutes that end some seconds
// apart, so the named are held to the rest: with the tasks they come to the machine's load. Under half a percent has no line.
function restOf({ of, machine: { busy, works } }, read) {
  const claimed = new Set(read.flatMap(g => g.load.claims)), none = Math.max(0, busy - read.reduce((sum, g) => sum + g.load.threads, 0));
  const free = works.filter(w => WORKS[w.kind] && !claimed.has(w.key) && w.threads > 0), all = free.reduce((sum, w) => sum + w.threads, 0), fit = all > none ? none / all : 1;
  const named = free.map(w => ({ said: WORKS[w.kind](w), threads: w.threads * fit, memory: w.memory })).filter(w => w.threads >= of / 200).sort((a, b) => b.threads - a.threads);
  const other = none - named.reduce((sum, w) => sum + w.threads, 0); return { none, named: other >= of / 200 ? [...named, { said: "остальное, не разделить", threads: other }] : named };
}
// The tasks at work, the heaviest of the heavy ones, and what the machine does for none of them, by the newest reading. Those
// with no figure yet are in the rest, which then says so.
function loadLines(nights) {
  const live = nights.flatMap(n => n.groups.filter(g => g.status === "running" && !g.at).map(g => ({ ...g, ids: tasksOf(n, g) }))), read = live.filter(g => g.load);
  // By the bound each is past: 8 GB weigh as a third of the threads.
  const share = ({ load }) => Math.max(load.threads / load.of, load.heavy.includes("memory") ? load.memory / 2 ** 33 / 3 : 0), [most] = read.filter(g => g.load.heavy.length).sort((a, b) => share(b) - share(a));
  const lines = { heavy: null, rest: [] }, line = (text, title) => { const e = el("span", "", text); e.title = title; return e; };
  if (most) lines.heavy = line(`больше всех: ${most.ids.map(id => id.slice(id.indexOf("#"))).join(", ")}, ${comma(most.load.parts ? percent(most.load.threads, most.load.of) : threads(most.load.threads), most.load.heavy.includes("memory") && inGigabytes(most.load.memory))}`, `${most.ids.join(", ")}: ${most.title}`);
  const newest = read.map(g => g.load).filter(l => l.machine).sort((a, b) => new Date(b.at) - new Date(a.at))[0], unread = live.length > read.length && `с задачами без замера: ${live.length - read.length}`;
  if (newest?.machine.works) { const { none, named } = restOf(newest, read), share = n => `${percent(n, newest.of)}, ${threads(n)}`;
    lines.rest = [line(comma(`вне задач: ${share(none)}`, unread), "Что занято не задачами. Вместе с задачами это вся загрузка ноутбука, строки ниже говорят, чем именно"),
      ...named.map(w => line(`${w.said}: ${comma(share(w.threads), w.memory && inGigabytes(w.memory))}`, "Входит в то, что вне задач"))];
  } else if (newest) { const { busy, docker, docker_memory: memory } = newest.machine, none = Math.max(docker, busy - read.reduce((sum, g) => sum + g.load.threads, 0));
    lines.rest = [line(comma(`вне задач: ${threads(none)}`, `из них Docker ${number(rounded(docker))} и ${inGigabytes(memory)}`, unread),
      "Что занято не задачами. Контейнеры, которые запустила задача, работают внутри машины Docker, и по задачам их не разделить")]; }
  return lines;
}
// What the executor of each task in work is at and since when, by the task's id, as the last answer told it. What is not known is left out.
const STAGES = { write: "пишется", review: "в ревью", checks: "ждёт проверок CI", merge: "ждёт слияния" };
let doing = {};
const doingOf = nights => Object.fromEntries(nights.filter(n => n.open).flatMap(n => n.groups.filter(g => (g.status === "running" || g.at) && !g.sync).flatMap(g => {
  const word = g.at ? groupState(g)[2] : STAGES[g.stage] ?? (g.launched ? TASKS.work[2] : ""), from = g.at ? g.at.since && g.at.since * 1e3 : g.stage_since ?? g.launched;
  return word ? tasksOf(n, g).map(id => [id, { word: g.stage === "review" && g.rounds && !g.at ? `${word}, круг ${g.rounds}` : word, from }]) : []; })));
function weigh(nights) { doing = doingOf(nights); }
const tasksOf = (n, g) => (g.sync ? [g.pr] : g.issues || []).map(number => `${n.repo}#${number}`);

const groupState = g => g.at ? BETWEEN[g.at.state] : state(g.status);
// Its name on a card, with for how long nobody has read its end, or by which pull request a sync was replaced.
const groupSaid = g => g.status === "superseded" && g.replaced ? `заменён PR #${g.replaced}` : comma(groupState(g)[2], g.at?.state === "unread" && spent(g.at.since * 1e3));
// Whether a group is in work, and whether it stands until the owner answers or signs in again. Any other is idle.
const working = g => groupState(g)[1] === "run" || g.at?.state === "absent", awaits = g => !g.at && ["handed-back", "account"].includes(g.status);
const groupRank = g => working(g) ? 0 : awaits(g) ? 1 : 2;
// An idle group in one line, and at a press its whole card in the line's place. One whose journal is open is open too, or
// the journal would be shut with it.
function idleTask(key, card, { icon, cls, marks, title, why }) {
  const [fold] = folded(`${key}/idle`, [card], ""), head = fold.firstChild, what = el("span", "what", title), stands = el("span", "why", why);
  fold.className = "idle"; head.className = ""; if (chosen?.key === key) fold.open = true;
  what.title = title; stands.title = why;
  head.append(sketch("span", cls, icon), ...marks, what, stands, el("span", "shut", "свернуть"));
  return fold;
}

function groupTask(n, g) {
  const [icon, cls] = groupState(g), word = groupSaid(g);
  const over = g.status !== "running", ids = tasksOf(n, g), key = `${n.repo}/${n.run}/${g.id}`, led = ids.length && ids.every(id => traced[id]);
  // A record whose rows cannot be read has no title for each task, and its card is as that of one.
  const rows = ids.length > 1 ? ids.map((id, at) => ({ id, name: id.slice(id.indexOf("#")), title: g.tasks?.[at]?.title, url: traced[id]?.url, waits: g.waited?.each?.[id], closed: g.tasks?.[at]?.closed })) : [], many = rows.length > 0 && rows.every(each => each.title);
  const closed = many ? [] : (g.tasks ?? []).filter(each => each.closed).map(each => each.id);
  const stands = (g.landing ? "готов к слиянию, " : "") + (g.waits && g.status !== "superseded" ? `${word} ${g.waits}` : word) + (g.answers?.length ? ` (${g.answers.join(", ")})` : "");
  const title = many ? `${ids.length} ${plural(ids.length, "задача", "задачи", "задач")} в одной работе` : g.title;
  const sized = card => groupRank(g) < 2 ? card : idleTask(key, card, { icon, cls, title, marks: marksOf(g.tasks), why: [stands, g.status !== "superseded" && g.reason].filter(Boolean).join(" · ") });
  const info = [stands, closed.length && `уже закрыты: ${closed.join(", ")}`,
    ...led ? [] : [!many && (g.issues || []).map(i => `#${i}`).join(" "), g.pr && `PR #${g.pr}`], g.rounds && `ревью: ${g.rounds}`, g.tokens && `${(g.tokens / 1e6).toFixed(1)} млн токенов`, g.model]
    .filter(Boolean).join(" · ");
  const under = many ? el("div") : null;
  const row = task(key, { repo: n.repo, run: n.run, group: g.id }, { icon, cls, info, under,
    title, waited: waitedOf(g.waited), time: over && !g.ended ? "" : spent(g.launched, g.ended), last: g.last || g.reason, command: g.command, marks: marksOf(g.tasks), load: takenOf(g.load),
    warn: g.squeezed ? `⚠ память сжимается часто: ${g.squeezed} ${plural(g.squeezed, "раз", "раза", "раз")} за 30 минут` : "",
    quiet: quiet(g.activity, !["checks", "merge"].includes(g.stage)) }, g.log);
  if (!led && !many) return sized(row);
  // Beside the button and not in it, since a button holds no link; the frame round both is as good to press, but for a link.
  const box = el("div", "deal"), told = nodes => { const ways = el("div", "traced led-by"); ways.append(...nodes); return ways; };
  // Where each task has a line, its links are told again only beside a pull request.
  box.append(row, ...many ? [told(linesOf(rows, key)), under] : [], ...led && (!many || ids.some(id => traced[id].pulls.length)) ? [told(waysOf(ids, many ? `${key}/all` : key))] : []);
  if (g.log) box.onclick = e => { if (!e.target.closest("a, button")) row.click(); };
  return sized(box);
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

export {
  task, traced, agesOf, pullsOf, waysOf, waitedOf, waitedWords, loadLines, doing, weigh, tasksOf, groupState, groupSaid, groupRank, groupTask,
  folded
};