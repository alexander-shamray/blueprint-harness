// The journal of a task: which one is open, its entries, its filters and the place in it.
import { $, el, sketch, bones, clock, lapse } from "./words.js";
import { mem, phone, inSight, rolls, listSpot } from "./record.js";
import { lexicon, findable, searchFor, searcher } from "./search.js";
import { traced, waysOf, waitedWords, tasksOf } from "./tasks.js";
import { save, place, screenNow, spotted, go, lose, ask, drawn, latest } from "./frame.js";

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

export {
  standing, reading, chosen, session, opened, readAt, listAt, spot, settleLog, settleList, leavePlaces, listFree,
  bring, openAt, showWays, leave, stand, choose, seek, bringOut, letGo, widen
};