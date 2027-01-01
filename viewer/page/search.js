// The searches' one engine: what a word finds, a word mistyped too, and what runs it while the page stays at work.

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
      // No word is nearer than one edit, since one with none is in the text, so the first such ends the count.
      else if (alike && terms[n][0].most) for (const number of thing.words) { const one = away(n, thing.known, number); if (one && !(best?.off <= one.off)) { best = one; if (one.off < 2) break; } }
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

export { lexicon, findable, searchFor, REST, searcher };