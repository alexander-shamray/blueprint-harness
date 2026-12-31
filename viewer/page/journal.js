// The journal of a task: which one is open, its entries, its filters and the place in it.
import { $, el, sketch, bones, clock, lapse, plural } from "./words.js";
import { mem, phone, phoneTurns, inSight, rolls, listSpot } from "./record.js";
import { lexicon, findable, searchFor, searcher, REST } from "./search.js";
import { traced, agesOf, waysOf, waitedWords, tasksOf } from "./tasks.js";
import { save, place, screenNow, go, lose, ask, drawn, latest } from "./frame.js";

// The journal on the right is the chosen one's, and with nothing chosen the one that is `standing` in: `standby` says which,
// by the newest answer about the runs, once `drift` answers in a row have named another.
let standing = null, drift = 0;
const reading = () => chosen ?? standing;
let listed = "", chosen = null, session = "", timer = 0, turn = 0, missed = 0;
// The page holds a part of the journal, from the byte `begins` to the byte `cursor`, which is none before the first answer. There
// may be `older` entries, and `ahead` newer ones, that it was not given yet. `sifted` is what the server chose its entries by,
// where they are not all, and `counts` how many there are in the whole journal. `view` is another for each part begun anew.
let begins = 0, cursor = 0, older = false, ahead = false, sifted = null, counts = null, view = 0;
// Whether what the server found is similar only: one that is exact puts those away.
let similar = false;
// Whether an answer of what is older, or of what is newer, is on its way.
let digging = false, fetching = false;
// Whether the last answer of the journal was a refusal: one alone may be of a file half written.
let unanswered = false;
const entire = () => !older && !ahead && !sifted;
// Whether a phone has the journal on its screen and not the list.
let opened = false;
// Where the list and the log are to stand once they are there and shown; the kept agent the server has not yet answered for; and whether the run is to be found in the list, and older runs were asked for to.
let listAt = mem.list, readAt = null, guest = "", sought = false, widened = false;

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
function entryRow(e, held = span) {
  const row = el("div", "entry"); row.dataset.kind = e.kind; row.dataset.place = e.place; drawnAt.set(e.place, row);
  // The search finds the text as it was written and as it is shown.
  let text = `${e.tool || ""} ${e.title} ${e.text}`;
  const shown = (cls, written) => { const box = markdown(el("div", cls), written.split("\n")); text += `\n${pieces(box).text}`; return box; };
  let body;
  if (e.kind === "say" || e.kind === "pr") body = shown(`say ${e.kind === "pr" ? "ok" : ""}`, e.text || e.title);
  else if (e.kind === "compact") { body = el("details"); body.append(el("summary", "dim", e.title)); held.squeeze = { row, text }; }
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
// What one row draws of several entries may come in two answers, so what is drawn has its ends kept: its newest compaction with
// all its row says, the entries that go under one and have met none, and its newest and its oldest pull request.
const pieceEnds = () => ({ squeeze: null, loose: [], pull: null, oldest: null });
let span = pieceEnds();
// The row each entry stands in, by its place.
const drawnAt = new Map();
// The summary a compaction leaves and the skill loaded again after it go under its line. Gives that line's row.
function foldIn(e, squeeze) {
  const written = markdown(el("div", "say"), e.text.split("\n")), { row } = squeeze;
  row.lastChild.append(el("p", "dim", e.tool), written); drawnAt.set(e.place, row);
  squeeze.text += `\n${e.text}\n${pieces(written).text}`; drawnRows.set(row, findable(squeeze.text, spoken));
  return row;
}

// The rows of some entries in turn, whose ends are `held`, and those rows of before that say more by them.
function rowsFor(entries, held) {
  const rows = [], changed = new Set();
  for (const e of entries) {
    // Under a filter the server gives a compaction again once more stands under it.
    if (sifted && drawnAt.has(e.place)) continue;
    // A session records its pull request again at every push. What the server sifted has each once.
    if (e.kind === "pr" && !sifted && held.pull?.title === e.title) { drawnAt.set(e.place, held.pull.row); continue; }
    if (e.kind === "fold" && held.squeeze) { changed.add(foldIn(e, held.squeeze)); continue; }
    const row = entryRow(e, held); rows.push(row); changed.add(row);
    if (e.kind === "pr") { held.pull = { title: e.title, row }; held.oldest ??= held.pull; }
    if (e.kind === "fold") held.loose.push({ e, row });
  }
  return { rows, changed };
}
// An older piece goes under what is drawn: a pull request both name stays where it stands, and what met no compaction goes
// under the piece's last. Gives the piece's rows that are left and the row that took those in.
function join(rows, piece) {
  const twice = piece.pull && piece.pull.title === span.oldest?.title && !sifted ? piece.pull.row : null;
  if (twice) for (const [at, row] of drawnAt) if (row === twice) drawnAt.set(at, span.oldest.row);
  if (piece.oldest && piece.oldest.row !== twice) span.oldest = piece.oldest;
  span.pull ??= piece.pull;
  if (piece.squeeze) for (const { e, row } of span.loose) { row.remove(); foldIn(e, piece.squeeze); }
  const taken = piece.squeeze && span.loose.length ? piece.squeeze.row : null;
  span.loose = piece.squeeze ? piece.loose : [...piece.loose, ...span.loose]; span.squeeze ??= piece.squeeze;
  return { rows: rows.filter(row => row !== twice), taken };
}

// The answer the log shows, to which new entries are judged as they come.
let quest = searchFor(""), lamp = null;
const ofKind = rows => { const kinds = $("kind").value.split(" ").filter(Boolean); return [...rows].filter(row => !kinds.length || kinds.includes(row.dataset.kind)).map(row => drawnRows.get(row)); };
const hunt = searcher($("search"), () => ofKind($("log").querySelectorAll(".entry")), next => { quest = next; tell(); save(); });
function sift(rows) { for (const _ of quest.over(ofKind(rows))); tell(); }
function tell() {
  const all = [...$("log").querySelectorAll(".entry")]; tellSifts();
  // Of a journal the page holds a part of, the server has said what is found and how many there are.
  if (!entire()) { tally(); $("alike").textContent = sifted ? quest.said() : ""; light(all); return; }
  const found = quest.found(), rows = [];
  for (const row of all) { const out = !found.has(drawnRows.get(row)); if (row.hidden !== out) row.hidden = out; if (!out) rows.push(row); }
  $("count").textContent = `${rows.length} из ${all.length}`; $("alike").textContent = quest.said();
  light(rows);
}
const tally = () => { $("count").textContent = counts ? `${counts.found} из ${counts.all}` : ""; };
// The log is another's: what is typed is looked for in it from the start.
function anew() { hunt.stop(); view++; begins = 0; older = ahead = digging = similar = false; sifted = counts = null; span = pieceEnds(); drawnAt.clear(); spoken = lexicon(); quest = searchFor($("search").value); $("alike").textContent = ""; light([]); tellSifts(); }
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
const queryFor = more => new URLSearchParams({ ...reading().query, session, agent: $("agent").value, ...more });
// What the journal is to be sifted by, as the server is asked for it, or null.
const strain = () => { const q = $("search").value.trim(), kind = $("kind").value; return q || kind ? { q, kind } : null; };
// The newest entries at first, or those about the place to be read at, and then what has come since.
async function log() {
  clearTimeout(timer);
  if (!reading()) return;
  const mine = ++turn, opening = !cursor, by = opening ? strain() : sifted;
  let wait = 2000, failed = false;
  fetching = true;
  try {
    const got = await ask(`/api/log?${queryFor({ ...by, ...opening ? readAt?.at && { at: readAt.at } : { from: cursor, first: begins, ...!entire() && { count: 1 } } })}`);
    if (mine !== turn) return;
    unanswered = false;
    // What stood in place of the log goes with the first answer.
    if (opening) $("log").replaceChildren();
    // Nothing of a log that starts over is being read yet, but for one the page was opened again on.
    if (got.reset) {
      $("log").replaceChildren(); anew(); if (session !== got.session) readAt = null; $("follow").checked = !readAt;
      sifted = got.sifted ? by : null; begins = got.first ?? 0; older = !!got.older;
    }
    if (sifted && similar && !got.similar) return beginHere();
    similar = !!got.similar;
    if (guest && guest !== got.agent) lose("run", GUEST);
    guest = ""; ahead = !!got.more; counts = got.numbers ?? counts;
    [cursor, session] = [got.next, got.session];
    agents(got.agents, got.agent);
    const tall = $("log").scrollHeight, box = rolls($("log")), top = box.scrollTop, { rows, changed } = rowsFor(got.entries, span);
    if (brow.isConnected) brow.after(...rows.toReversed()); else $("log").prepend(...rows.toReversed());
    if (changed.size || got.reset) sift(changed); else if (!entire()) tally();
    tellEdges();
    // What is being read stays where it is while newer entries come in above it.
    if (readAt) settleLog();
    else if ($("log").scrollHeight !== tall) box.scrollTop = $("follow").checked ? 0 : top + $("log").scrollHeight - tall;
    // More has come than one answer holds: the newest are read, and not all of it in turn.
    if (ahead && $("follow").checked) return begin();
    // What was typed while the first answer was on its way is not what it was sifted by, nor is a whole journal the page sifted
    // itself once a longer one is in its place.
    if ((opening || got.reset) && !entire() && JSON.stringify(by) !== JSON.stringify(strain())) return beginHere();
  } catch (e) {
    if (mine !== turn) return;
    if (e.told && guest) { $("agent").value = guest = ""; readAt = null; lose("run", GUEST); return restart(); }
    // Entries drawn go at the second in a row alone, and their reader is brought back to their place.
    if (e.told && (unanswered || !drawnAt.size)) {
      if (!opening) readAt ??= spot();
      anew(); $("log").replaceChildren(el("p", "dim", e.message));
      // The session stays: the next answer may be a relaunch's, and the server tells one by it.
      cursor = 0;
    }
    wait = 5000; failed = true; unanswered = !!e.told;
  } finally { if (mine === turn) fetching = false; }
  // What is newer than the part held waits for the reader to come near it.
  if (!ahead || failed) timer = setTimeout(log, wait);
  reach();
}
// The piece before the oldest entry held goes under it, where it moves nothing.
async function dig() {
  const mine = view;
  digging = true;
  try {
    const got = await ask(`/api/log?${queryFor({ ...sifted, before: begins })}`);
    if (mine !== view || !cursor) return;
    if (got.reset) return begin();
    const piece = pieceEnds(), { rows: drawn, changed } = rowsFor(got.entries, piece), box = rolls($("log"));
    // A row over the reader may go under a compaction of the piece.
    const at = drawnAt.get(spot()?.at), was = at?.offsetTop, { rows, taken } = join(drawn, piece);
    if (at?.isConnected && at.offsetTop !== was) box.scrollTop += at.offsetTop - was;
    foot.before(...rows.toReversed());
    begins = got.first; older = got.older; counts = got.numbers ? { ...got.numbers, after: counts?.after ?? 0 } : (counts && { ...counts, before: Math.max(0, counts.before - rows.length) });
    for (const row of drawn) if (!rows.includes(row)) changed.delete(row);
    if (taken) changed.add(taken);
    sift(changed); tellEdges(); digging = false; reach();
  } catch { if (mine === view) setTimeout(() => { if (mine === view) { digging = false; reach(); } }, 5000); }
}
// The lines at the ends of the part held say what is past them, and bring it for a reader with no wheel.
const [brow, foot] = [() => { if (!fetching) log(); }, () => { if (!digging) dig(); }].map(act => { const b = el("button", "edge plain"); b.type = "button"; b.onclick = act; return b; });
function tellEdges() {
  const said = (word, n) => `${word}: ещё ${n == null ? "" : `${n.toLocaleString("ru")} `}${n == null ? "записи" : plural(n, "запись", "записи", "записей")}`;
  if (ahead) { brow.textContent = said("новее", counts?.after); if (!brow.isConnected) $("log").prepend(brow); } else if (brow.isConnected) brow.remove();
  if (older) { foot.textContent = said("раньше", counts?.before); if (!foot.isConnected) $("log").append(foot); } else if (foot.isConnected) foot.remove();
}
// What is past an end is asked for as the reader comes within two windows of it.
function reach() {
  if (!cursor || readAt || !inSight($("log"))) return;
  const { scrollTop, clientHeight, scrollHeight } = rolls($("log"));
  if (older && !digging && scrollHeight - scrollTop < 3 * clientHeight) dig();
  if (ahead && !fetching && scrollTop < 2 * clientHeight) log();
}

const GUEST = "Журнала этого агента больше нет, показан журнал самой задачи";
// How far each row is under the first line of its journal, which on a phone is under what stays over it. What is over the journal
// may end between two pixels, and comes later than the rows, so the two are not rounded apart.
const depths = box => { const from = phone.matches ? $("top").offsetHeight - scrollY : box.getBoundingClientRect().top - box.scrollTop; return row => Math.round(row.getBoundingClientRect().top - from); };
// The entry last read, and the width the places were last settled for. Until a new width is told of, the box that scrolls is
// another and at its top, where nobody has read.
let spotted = null, fitted = phone.matches;
const turning = () => phone.matches !== fitted, notePlace = () => spotted = readAt ?? spot();
// The entry the reader has at the top, by its place in the file, since newer ones come in above it, and how far into it.
function spot() {
  if ($("follow").checked) return null;
  if (turning()) return spotted;
  const box = $("log"), top = depths(box), { scrollTop } = rolls(box);
  const row = [...box.querySelectorAll(".entry")].find(row => !row.hidden && top(row) + row.offsetHeight > scrollTop);
  return row ? { at: row.dataset.place, by: scrollTop - top(row) } : { at: "", by: 0 };
}
// What is hidden has no scroll, so a page the reader comes back to is put where it was. An entry a search `led` to is marked and
// opened. One that is not among the rows has the next older one in its place.
function settleLog() {
  if (!inSight($("log")) || !cursor) return;
  const box = $("log"), roll = rolls(box), top = depths(box), same = readAt?.at && drawnAt.get(readAt.at), rows = [...box.querySelectorAll(".entry")].filter(row => !row.hidden);
  const row = same && !same.hidden ? same : readAt?.at && (rows.find(each => parseInt(each.dataset.place) <= parseInt(readAt.at)) ?? rows.at(-1));
  if (readAt?.led && row && row === same) {
    const fold = row.querySelector("details"); if (fold) fold.open = true;
    row.className = "entry at"; roll.scrollTop = top(row) - 40;
  } else if ($("follow").checked) roll.scrollTop = 0;
  else if (row) roll.scrollTop = top(row) + (row === same ? readAt.by : 0);
  readAt = null; reach();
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
phoneTurns.onchange = () => { fitted = phone.matches; listAt = inSight($("list")) ? null : listAt ?? 0; if (!$("follow").checked) readAt ??= spotted; settleLog(); };

// The issue and the pull requests of the task whose journal is open.
function showWays() {
  const { repo, run, group } = reading()?.query ?? {}, n = latest?.nights.find(each => each.repo === repo && each.run === run), g = n?.groups.find(each => each.id === group);
  $("whose").textContent = !reading() ? "" : g?.title || (reading().query.conduct ? "Оркестратор" : reading().key);
  const ids = g ? tasksOf(n, g) : [], said = JSON.stringify([group, g?.waited, ids.map(id => traced[id]), agesOf(ids)]);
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
  clearTimeout(timer); turn++; cursor = 0; $("agent").replaceChildren(); $("count").textContent = ""; anew();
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
// The part held is begun anew, and stands until the first answer comes.
function begin() { cursor = 0; log(); }
// The same, with a reader who has gone down into it left at the entry they read.
function beginHere() { if (!$("follow").checked) readAt ??= spot(); begin(); }
function restart(from = "") { session = from; anew(); $("log").replaceChildren(el("p", "dim", "читаю журнал…"), bones(6)); $("count").textContent = ""; begin(); }
// What is typed or chosen is looked for in the rows the page has, where they are the whole journal, and by the server where not.
let straining = 0;
function resift(wait) {
  clearTimeout(straining);
  if (cursor && entire()) return hunt.soon(wait);
  const mine = view;
  straining = setTimeout(() => {
    if (mine !== view || !reading()) return;
    $("count").textContent = "читаю журнал…"; beginHere();
  }, wait ?? REST);
}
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
$("search").oninput = () => resift();
$("kind").onchange = () => resift(0);
// Scrolling down to read stops the jumps to the newest entry; coming back to the top starts them again. The margin is
// less than an entry's height, so one that comes in above the reader does not start them. The place is noted once a scroll rests, since
// finding it reads each row above it, and a scroll of a page without the focus saves nothing.
let resting = 0;
const followed = () => { if (turning()) return; if (inSight($("log"))) $("follow").checked = rolls($("log")).scrollTop < 10 && !ahead; clearTimeout(resting); resting = setTimeout(notePlace, 100); reach(); };
$("log").onscroll = () => { if (!phone.matches) followed(); }; document.onscroll = () => { if (phone.matches) followed(); };
$("follow").onchange = () => { if (!$("follow").checked) return; if (ahead) { readAt = null; begin(); } else rolls($("log")).scrollTop = 0; };

// What is kept is the width the list came out at, since the window bounds it.
function widen(width) {
  document.body.style.setProperty("--side", `${width}px`);
  mem.side = $("list").offsetWidth; save();
}

export {
  standing, reading, chosen, session, opened, listAt, notePlace, settleLog, settleList, leavePlaces, listFree,
  bring, openAt, showWays, leave, stand, choose, seek, bringOut, letGo, widen
};