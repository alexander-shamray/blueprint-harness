// The runs with their numbers, and the lists of tasks those open.
import {
  el, sketch, TASKS, state, WAITS, day, until, spent, quiet, FINISHED, stepLine, titled, chip, hush, hint, plural,
  comma, today, leads
} from "./words.js";
import { unfolded, opens } from "./record.js";
import { task, traced, pullsOf, doing, groupState, groupRank, groupTask, folded } from "./tasks.js";
import { toSources } from "./frame.js";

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
// Where what is ready in each repository of the open run stands, by its plan: {repository: {place, say, why, red}}. A server
// started before the page was changed sends none.
let places = {};
const setPlaces = next => { places = next ?? {}; };
const homed = id => { const at = id.search(/[# ]/); return at < 0 ? ["", id] : [id.slice(0, at), id.slice(at).trim()]; };
const redIn = place => place?.red?.length ? `main красный, ${place.red.map(n => `#${n}`).join(", ")}` : "";
// The ready tasks of a heading by when they start: `soon`, by a night that runs, with the `files` that such a night's own
// groups hold and it takes next; `planned`; and `free`, in no night. Nothing for a run of one repository, or where every one is
// soon: there one number says it all.
function startsOf(counts) {
  if (!counts?.able?.length || Object.keys(places).length < 2) return null;
  const at = { soon: [], planned: [], free: [] }, placeOf = id => places[homed(id)[0]]?.place;
  for (const id of counts.able) at[{ soon: "soon", planned: "planned", held: "planned" }[placeOf(id)] ?? "free"].push(id);
  return at.soon.length === counts.able.length ? null : { ...at, files: (counts.parts?.files ?? []).filter(id => placeOf(id) === "soon") };
}
// The three parts, each folded by itself, under a switch that leaves the first alone until all are asked for.
function startsBox(key, at, about) {
  const box = el("div"), row = el("div", "tally"), body = el("div"), all = () => unfolded.has(`${key}/all`);
  const told = (ids, say) => Object.fromEntries(ids.map(id => [id, { ...about[id], ...say(id, places[homed(id)[0]]) }]));
  const holders = id => about[id]?.held?.map(by => homed(by)[0] === homed(id)[0] ? homed(by)[1] : by) ?? [];
  const waits = id => { const by = at.files.includes(id) ? holders(id) : []; return by.length ? `пока ${by.join(", ")} ${by.length > 1 ? "освободят" : "освободит"} файлы` : at.files.includes(id) ? about[id]?.why : "ждут свободного места"; };
  const parts = [["soon", "скоро начнутся", [...at.soon, ...at.files], id => ({ why: waits(id), low: at.files.includes(id) })],
    ["planned", "в плане", at.planned, (id, place) => ({ why: [`${homed(id)[0]}: ${place.say.replace(/^в плане: /, "")}`, redIn(place)].filter(Boolean).join(", "), low: place.place === "held", faint: place.place === "held" })],
    ["free", "без плана", at.free, (id, place) => ({ why: redIn(place) && `${homed(id)[0]}: ${redIn(place)}` })]];
  const draw = () => {
    body.replaceChildren(...parts.slice(0, all() ? 3 : 1).flatMap(([name, title, ids, say]) => {
      const head = el("button", "plain part", `${title}: ${at[name].length}${name === "soon" && at.files.length ? `, ${TASKS.files[3]}: ${at.files.length}` : ""}`), list = el("div");
      opens(head, `${key}/shut/${name}`, list, () => ids.length ? [taskList(`${key}/${name}`, ids, told(ids, say), { named: true })] : [el("p", "dim", "ничего")], true);
      return [head, list]; }));
    for (const b of buttons) b.setAttribute("aria-pressed", String(b.dataset.key.endsWith("/all") === all())); };
  const buttons = [["near", `${TASKS.work[3]} ближайшее`], ["all", "все доступные"]].map(([name, text]) => { const b = el("button", "plain", text); b.type = "button"; b.dataset.key = `${key}/${name}`;
    b.onclick = () => { unfolded[name === "all" ? "add" : "delete"](`${key}/all`); draw(); }; return b; });
  row.append(buttons[0], "·", buttons[1]); draw(); box.append(row, body); return box;
}
// Every list of tasks: a row each, the gravest first and then in the order given; where reasons differ, under each reason,
// the reason of the gravest first. What all have in common, their repository
// and their reason, is on no row. What was filtered and opened is kept by key, as a fold is. A list with an `order` of
// reasons is of no one repository's place: its reasons stand in that order, each with its count, and a row always says what
// repository it is of, how long it has waited and, opened, what its `fill` gives. One that is `bare` is its rows alone.
// One `named` is of a few such lists, so a row says its repository though all here share it. A task that is `low` stands after
// every other whatever its grade, and a `faint` one is dim.
const FIRST = 10;
function taskList(key, ids, about, { order, bare, named, able = [] } = {}) {
  const placed = t => order ? order.indexOf(t.why) : 0;
  const all = ids.map(id => ({ id, ...about[id] })).sort((a, b) => placed(a) - placed(b) || !!a.low - !!b.low || graver(a, b)), several = named || new Set(all.map(t => homed(t.id)[0])).size > 1;
  const traces = t => (t.tasks?.map(each => each.id) ?? [t.id]).filter(id => traced[id]?.pulls.length);
  // Its stage, or how long it has stood where that is known and no line of its own says it.
  const at = t => doing[t.id] ?? (t.since && !t.late && !t.rerun ? { word: "ждёт", from: t.since } : able.includes(t.id) ? { word: TASKS.ready[2] } : null);
  const why = t => t.why ?? "", shared = !order && all.every(t => why(t) === why(all[0])), present = Object.keys(GRADES).filter(name => all.some(t => gradeOf(t) === name));
  const box = el("div", "tasks"), tally = el("div", "tally"), rows = el("ul", "jobs"), more = el("button", "plain dim"), only = name => `${key}/only/${name}`;
  const row = t => {
    const li = el("li", t.faint ? "job faint" : "job"), [home, number] = homed(t.ref ?? t.id), repo = home || t.repo, where = el("span", "where"), name = el("button", "plain name", t.title || t.id), own = `${key}/row/${t.id}`, open = () => unfolded.has(own);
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
  const boxes = [], at = key.startsWith("conduct/") ? startsOf(counts) : null, cells = summed(counts).map(one => {
    const split = one.name === "ready" && at;
    if (split) one = { ...one, n: at.soon.length, word: "скоро", beside: [["open", `${counts.ready} доступно`]],
      about: `Задачи, которые возьмёт идущая ночь: ${at.soon.length}\nВсего ${TASKS.ready[3]}: ${counts.ready}, из них в плане: ${at.planned.length}, без плана: ${at.free.length}` };
    const own = `sum/${key}/${one.name}`, ids = { ready: counts?.able, running: counts?.busy, done: counts?.past }[one.name], standing = one.name === "standing",
      told = cell => { if (one.n != null) { if ((shownOnce.get(own) ?? one.n) !== one.n) cell.firstChild.className = "changed"; shownOnce.set(own, one.n); } return cell; }, filed = one.name === "done" && counts?.filed?.length ? counts.filed : null;
    if (one.n == null || !filed && !((one.n || split) && (standing ? counts.parts : ids?.length))) return told(figure(one));
    const cell = figure(one, "button"), box = el("div", standing ? "reasons" : "parts");
    opens(cell, own, box, () => standing ? shares(counts.parts, key, about) : split ? [startsBox(own, at, about)] : [...ids?.length ? [taskList(own, ids, about)] : [],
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
// A /deps night is no step's: a script starts it, beside the conductor's nights.
const ran = (s, n) => !n.deps && s.repo === n.repo && (s.night ? s.night === n.run : !s.launched || !n.started || new Date(n.started) >= new Date(s.launched));
const begun = (step, at) => [[step?.id, startedAt(at)].filter(Boolean).join(" · "), at && `Ночь начата ${day(at)}`];
// The card of a night that is launched and has not written its first word.
function startingPart(s, updates) {
  const box = el("section", "repo");
  box.append(...headOf(s.repo, begun(s, s.launched)), el("p", "dim", "ночь начинается, задач ещё нет"), ...updatesIn(updates));
  return box;
}
// What an open /deps night has done about each pull request of Dependabot's, by the state `read_bumps.py` gave it, and which
// of them it is done with. Amber is where a person is to act.
const BUMPED = { merged: ["✓", "ok", "слит"], repaired: ["✓", "ok", "обновлено починкой"], handed: ["↷", "dim", "передан в harness"], closed: ["⊘", "dim", "закрыт без слияния"],
  person: ["?", "wait", "нужен человек"], repair: ["●", "run", "чинит агент"], prepare: ["●", "run", "готовит агент"], given: ["↷", "dim", "починка передана ночи"],
  rerun: ["⟳", "run", "проверки не прошли, запущены снова"], checks: ["⟳", "run", "проверки идут"], rebase: ["⏳", "dim", "ждёт rebase от Dependabot"],
  young: ["◷", "dim", "версия слишком новая, ждёт следующих ночей"], waits: ["⏳", "dim", "ждёт"], new: ["○", "dim", "ещё не разобран"] };
const LANDED = ["merged", "repaired", "handed", "closed"];
function bumpLine(n, { number, title, url, state, why, issue }) {
  const [sign, cls, word] = BUMPED[state] ?? BUMPED.waits, line = el("div", "line"), said = el("span", "dim", ` · ${word}`), own = `bump/${n.repo}/${n.run}/${number}`;
  const way = (text, to, key) => { if (!to) return text; const a = leads(text, to); a.dataset.key = key; return a; };
  if (issue) said.append(", ", way(`#${issue.number}`, issue.url, `${own}/issue`));
  said.title = why; line.append(sketch("span", cls, sign), " ", way(`PR #${number}`, url, own), ` ${title}`, said); return line;
}
// The open /deps nights of one repository, two where one goes on with a repair of the other, under the card they stand in: a
// line that names them, each pull request, and the repairs as any group of a night.
function updatesIn(nights) {
  if (!nights.length) return [];
  const head = el("p", "dim", ["Обновления зависимостей", startedAt(nights[0].started)].filter(Boolean).join(" · ")), rows = el("div", "traced led-by"), key = `bumps/${nights[0].repo}/${nights[0].run}`;
  const lines = over => nights.flatMap(n => n.deps.filter(b => LANDED.includes(b.state) === over).map(b => bumpLine(n, b))), past = lines(true);
  const groups = nights.flatMap(n => n.groups.map(g => [n, g])).sort(([, a], [, b]) => groupRank(a) - groupRank(b)), over = ([, g]) => FINISHED.includes(g.status), cards = some => some.map(([n, g]) => groupTask(n, g));
  rows.append(...lines(false), ...folded(key, past));
  if (!lines(false).length && !past.length && !groups.length) rows.append("pull request'ы ещё не прочитаны");
  return [head, rows, ...cards(groups.filter(g => !over(g))), ...folded(`${key}/groups`, cards(groups.filter(over)), `Починок закончено: ${groups.filter(over).length}`)];
}
// The card of a repository that has a /deps night open and no other.
function updatesPart(nights) {
  const box = el("section", "repo"); box.append(...headOf(nights[0].repo, ["", ""]), ...updatesIn(nights)); return box;
}
// What has not begun, under the cards: the nights in the queue, which start by themselves, the repositories on pause, the waits
// for a date and the other waits, a line each, with what each is held by in its tooltip. The wait that is a pause and nothing
// else is told by its repositories, and a red `main` the head of the page leaves out is told here.
function queueLines({ steps, questions }) {
  const asked = questions.filter(q => q.answer == null).map(q => q.id), waits = s => WAITS[s.cond?.type]?.(s) ?? "неизвестно чего";
  const why = s => {
    const on = [...steps.filter(a => s.after?.includes(a.id) && !FINISHED.includes(a.status)).map(a => a.kind === "wait" ? `${waits(a)} (${a.id})` : a.kind === "run" ? `конца ночи ${a.repo} (${a.id})` : `шага ${a.id}`),
      ...asked.filter(q => s.blocked_by?.includes(q)).map(q => `ответа на ${q}`)], busy = steps.find(a => nightly(a) && a.repo === s.repo);
    return on.length ? on.join(", ") : busy ? `конца ночи ${s.repo} (${busy.id})` : "своей очереди"; };
  const line = (head, some, name, told) => { if (!some.length) return [];
    const p = el("p", "dim", `${head}: `), by = new Map(); for (const s of some) by.set(name(s), [...by.get(name(s)) ?? [], told(s)]);
    [...by].forEach(([text, all], at) => { const item = el("span", "", text); item.title = all.join("\n"); p.append(at ? ", " : "", item); }); return [p]; };
  const coming = steps.filter(s => s.kind === "run" && s.status === "pending"), held = name => places[name]?.place === "held", behind = id => coming.filter(s => s.behind?.includes(id));
  const nights = coming.filter(s => !s.behind?.length), rests = Object.keys(places).filter(held), idle = Object.keys(places).filter(name => places[name].place === "none" && redIn(places[name]));
  const open = steps.filter(s => s.kind === "wait" && ["running", "pending"].includes(s.status) && !(behind(s.id).length && behind(s.id).every(each => held(each.repo))));
  const dated = s => ["date", "limit-reset"].includes(s.cond?.type), wait = s => s.status === "pending" ? `${s.id} ждёт ${why(s)}, затем ${waits(s)}` : `${s.id} ждёт ${waits(s)}${s.cond?.until && !dated(s) ? `, не дольше ${until(s.cond)}` : ""}`;
  return [...line("в очереди", nights, s => s.repo ?? s.id, s => `${s.id} ждёт ${why(s)}`),
    ...line(`${TASKS.paused[3]} по вашему слову`, rests, name => [name, redIn(places[name])].filter(Boolean).join(": "), name => places[name].why),
    ...line("ночей нет", idle, name => `${name}: ${redIn(places[name])}`, () => "Его починку не ведёт и не ждёт ни одна ночь"),
    ...line(TASKS.date[3], open.filter(dated), s => `${s.repo ?? s.id} ${waits(s)}`, wait), ...line("ждут", open.filter(s => !dated(s)), waits, wait)];
}

function nightPart(n, about, step, updates) {
  const box = el("section", n.open ? "repo" : "");
  // A sync a later one replaced and a group whose issues are closed wait on nobody, and go with what is finished.
  const over = n.groups.filter(g => [...FINISHED, "superseded", "unchanged", "shut"].includes(g.status)), finished = n.open ? over : [];
  const rest = n.groups.filter(g => !over.includes(g)).map(g => groupState(g)[2]);
  box.append(...headOf(n.repo, n.open ? begun(step, n.started) : [comma(n.deps && "обновления зависимостей", ending(n.started, n.counts, rest, n.groups.length ? "всё сделано" : ""))], n.open && n.counts, `night/${n.repo}/${n.run}`, about));
  // What is in work, then what waits for the owner, then the rest, and of each the newest above.
  const since = g => Date.parse(g.launched) || 0, cards = groups => [...groups].sort((a, b) => groupRank(a) - groupRank(b) || since(b) - since(a)).map(g => groupTask(n, g));
  box.append(...cards(n.groups.filter(g => !finished.includes(g))), ...folded(`finished/night/${n.repo}/${n.run}`, cards(finished)));
  if (!n.groups.length) box.append(el("p", "dim", "задач ещё нет"));
  box.append(...updatesIn(updates));
  return box;
}

export {
  numbered, GRADES, graver, gradeOf, graded, marksOf, taskList, lateFor, resumes, conductPart, nightly, ran,
  startingPart, updatesPart, queueLines, nightPart, setPlaces
};