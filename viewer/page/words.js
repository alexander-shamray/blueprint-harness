// What every part draws and says with: elements, signs, times, the words of the states, and the tooltip.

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
  conductor: ["◆", "wait", "ответ нужен оркестратору", "ответ нужен оркестратору", "Её вернула ночь, и вас о ней ещё не спросили, или не сказано, что вам решать"], ready: ["▸", "ok", "готова", "готовы", "Её ничто не держит"],
  answered: ["✓", "rest", "ответ получен", "ответ получен", "Вы ответили, и её возьмёт следующая ночь, если ответ её не откладывает; заведённую не вами ночь не берёт"],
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
  account: ["✗", "bad", "ждёт входа в аккаунт"], "handed-back": ["?", "wait", "передано на решение"], conductor: ["◆", "wait", "решает оркестратор"], unmerged: ["⏳", "wait", "ждёт исправления"],
  yielded: ["⏳", "dim", "ждёт"],
  // What became of a group that was handed back: its issues are closed, it is decided, or a later group has it.
  unchanged: ["✓", "dim", "закрыта без изменений в коде"], shut: ["✓", "dim", "закрыта"], decided: ["✓", "dim", "решено, ждёт следующей ночи"], retaken: ["↷", "dim", "снова взята в работу"],
  held: ["‖", "dim", "отложена вашим ответом"], main: [TASKS.main[0], "dim", TASKS.main[2]], tasks: TASKS.tasks, date: TASKS.date, paused: TASKS.paused, tracking: TASKS.tracking,
  stopped: ["✗", "bad", "остановлено"], "crash-hand-back": ["✗", "bad", "упало"], "crashed-before-launch": ["✗", "bad", "не запустилось"],
  pending: ["○", "dim", "в очереди"], failed: ["✗", "bad", "не вышло"],
  superseded: ["↷", "dim", "заменена следующей синхронизацией"] };
// What a group is at while its process is not there, by the state `group_state.py` gave it. Only the last two are a failure.
const BETWEEN = { starting: ["●", "run", "запускается"], absent: ["⏳", "dim", "процесса ещё нет"],
  closing: ["●", "run", "завершает: проверяет слияние"], merged: ["●", "run", "слит, закрывается"],
  unread: ["✗", "bad", "ночь не забрала результат"], lost: ["✗", "bad", "процесс не найден"] };
const state = s => STATES[s] || ["○", "dim", s || "не начато"];
const KINDS = { run: "ночь", wait: "ожидание", ask: "вопрос" };
// What a wait is for, by its condition, in the case both "ждёт" and "ожидание" take.
const WAITS = { "pr-merged": s => `слияния PR ${s.repo}#${s.cond.number}`, "issue-closed": s => `закрытия ${s.repo}#${s.cond.number}`,
  "checks-green": s => `зелёных проверок PR ${s.repo}#${s.cond.number}`, "sync-pr-open": s => `PR синхронизации в ${s.repo}`,
  "copies-pr-open": s => `PR с копиями конфигов в ${s.repo}`,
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
const plural = (n, one, few, many) => n % 10 === 1 && n % 100 !== 11 ? one : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? few : many;
const comma = (...said) => said.filter(Boolean).join(", ");
const number = n => n.toLocaleString("ru", { maximumFractionDigits: 1, useGrouping: false });
const today = at => new Date(at).toDateString() === new Date().toDateString();
// The rows of the panel, each with its bar against its limit; one whose number was not read is left out.
const gigabytes = bytes => number(bytes / 2 ** 30);

const leads = (text, url) => { const a = el("a", "", text); a.href = url; a.target = "_blank"; a.rel = "noreferrer"; return a; };

export {
  $, el, ICONS, signed, sketch, bones, TASKS, BETWEEN, state, WAITS, clock, day, until, lasting, spent, quiet, FINISHED,
  stepLine, HELD, stateOf, FRESH, SYNC, BUMPS, titled, capital, chip, hinted, hush, lapse, hint, icon, plural, comma,
  number, today, gigabytes, leads
};