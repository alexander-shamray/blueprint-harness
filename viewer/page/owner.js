// What waits for the owner, and the answers given to it here.
import { $, el, TASKS, day, lasting, capital, plural, leads } from "./words.js";
import { mem, unfolded, opens } from "./record.js";
import { traced, waysOf } from "./tasks.js";
import { GRADES, graver, gradeOf, graded, taskList } from "./lists.js";
import { save, latest } from "./frame.js";

// What waited for the owner when they last had the list of it open.
let seenYours = mem.seen;
// What was typed to answer with, by what it answers, until the answer is taken: { text, day, typed, went, over, title }.
const drafts = mem.drafts ?? {};

// What waits for the owner, as the server has judged it: one line until it is opened, and then rows under what each asks of
// them. An opened row takes an answer where the server says so in its `reply`, and the conductor records it.
const dayOnly = at => /^\d{4}-\d\d-\d\d$/.test(at), since = at => dayOnly(at) ? new Date(`${at}T00:00`).toLocaleDateString("ru") : day(at);
const waited = at => { const m = Math.max(0, Math.round((Date.now() - new Date(dayOnly(at) ? `${at}T00:00` : at)) / 6e4)); return m < 2880 ? lasting(m) : `${Math.floor(m / 1440)} дн`; };
// When the conductor recorded an answer; a server started before the page was changed does not say.
const written = at => at ? `, записано ${since(at)}` : "";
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
    const draft = { ...drafts[key], text: text.value, day: day.value, title: item.what || item.title, typed: Date.now() };
    if (text.value || day.value || draft.went) drafts[key] = draft; else delete drafts[key];
    draw(); };
  const draw = () => {
    const { state, refused, until, recorded } = item.reply, went = drafts[key]?.went ?? 0;
    // Until the next answer about the runs says so itself, the page goes by its own sending.
    const sent = state === "sent" || Date.now() - went < 15e3, busy = sending || sent;
    for (const e of [text, day, ...choices.querySelectorAll("button")]) e.disabled = busy;
    send.disabled = busy || !text.value.trim() && !day.value; left.textContent = `${text.value.length} из ${desk.limit}`;
    says.className = sent ? "" : wrong || state === "refused" ? "bad" : "dim";
    says.textContent = sending ? "отправляется" : sent ? `отправлено: ${desk.conductor ? "оркестратор запишет ответ" : "оркестратор сейчас не работает, и ответ его дождётся"}` : wrong ? `не отправлено: ${wrong}`
      : state === "refused" ? `не принято: ${refused}` : state === "recorded" || state === "elsewhere" ? `${state === "elsewhere" ? "уже есть ответ, данный не здесь" : until ? `принято: отложено до ${since(until)}` : "принято"}${written(recorded)}` : ""; };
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
    const row = el("div", "given"), gone = el("button", "", "Убрать"), says = how === "viewer" ? `принято${written(desk.recorded?.[to])}` : how ? `уже есть ответ, данный не здесь${written(desk.recorded?.[to])}` : "ответа больше не ждёт";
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

export { seenYours, drafts, showYours };