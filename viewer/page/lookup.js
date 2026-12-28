// The search over every journal, a page of its own.
import { $, el, sketch, day, number } from "./words.js";
import { mem, phone } from "./record.js";
import { lexicon, findable, searchFor, REST } from "./search.js";
import { bring, seek } from "./journal.js";
import { place, ask, turnTo } from "./frame.js";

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
function openHit({ repo, run, group }, { agent, session, place: at }) {
  $("kind").value = $("search").value = "";
  if (phone.matches) bring(true); turnTo("log"); seek(group ? `${repo}/${run}/${group}` : `conduct/${run}`, { agent, session, read: { at, by: 0, led: true } });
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

export { lookUp };