// The panel of the resources: the limits, the executors, the checks and the laptop.
import { $, el, sketch, TASKS, day, lasting, plural, comma, number, today, gigabytes } from "./words.js";
import { opens } from "./record.js";
import { loadLines } from "./tasks.js";
import { redraw } from "./graph.js";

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
  const own = [...limits].sort((a, b) => grave(b) - grave(a))[0], used = l => `использовано ${number(100 - l.left)}\u00a0%`;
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
  sync: w => `синхронизация ${w.names.join(", ")} в ${w.repo} ждёт места до следующего перераспределения`,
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
  ceiling: "готовое было там, где больше агентов не дают", share: "начала ночи", raise: "перераспределения", sync: "места для синхронизации", overlaps: "готовое пересекалось с тем, что шло",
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
// The heaviest task stands at the end of the line in sight, and what no task holds right under it, a line for each part.
function machineCard(read, heat, { heavy, rest }) {
  const beside = said => { const [line, ...others] = said.filter(Boolean); if (!heavy) return [line, ...rest, ...others]; const first = el("span"); first.append(...line ? [line, "; "] : [], heavy); return [first, ...rest, ...others]; };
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

export { warmed, showHeat, showResources };