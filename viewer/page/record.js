// What the page keeps for the next visit, as it was read, and where the reader is in what scrolls.
import { $ } from "./words.js";

// Where the reader was: one record, written once a change has settled and read as the page opens and never after, so that
// another tab's does not move this one, but for what it wears. Its fields here are what a page with no record opens with. A change of what one of
// them means takes the next `v`, and a record of another is dropped.
const NEW = { v: VERSION, page: "log", side: 0, resources: true, help: false, flat: false, off: ["tracking"], gone: [], only: false, synced: true,
  chain: "", task: "", bumped: "", find: "", cam: null, run: "", stand: "", agent: "", session: "", read: null, kind: "", search: "",
  follow: true, all: false, archive: false, unfolded: [], seen: [], drafts: {}, list: 0, look: "", lookrepo: "", lookrun: "", lookkind: "", lookdays: "7" };
const LOOKS = ["look", "lookrepo", "lookrun", "lookkind", "lookdays"];
function recall() {
  const found = { ...NEW }, kind = value => Array.isArray(value) ? "array" : typeof value;
  // Storage may be off, and it may hold anything.
  try {
    const text = localStorage.getItem("viewer"), kept = JSON.parse(text);
    if (kept?.v === NEW.v) for (const key in NEW) if (kind(kept[key]) === kind(NEW[key])) found[key] = kept[key];
    // What was kept before there was a record.
    if (text === null) Object.assign(found, { side: Number(localStorage.getItem("side")) || 0,
      flat: localStorage.getItem("flat") === "1" });
  } catch {}
  return found;
}
const mem = recall();

// What scrolls a list or a journal: itself, but on a phone the page, which has one of them at a time. What is out of sight has
// no scroll, so none is read of it or given to it.
const PHONE = "(max-width: 599px), (max-height: 559px) and (max-width: 950px)", phone = matchMedia(PHONE), inSight = box => box.checkVisibility();
const rolls = box => !phone.matches ? box : inSight(box) ? document.documentElement : { scrollTop: 0 };
// Tells that `phone` has changed. Chrome tells no change of a query that was read between the new width and its word, so this one
// is never read.
const phoneTurns = matchMedia(PHONE);
// Where the pages a phone's reader left had been scrolled to.
const tops = {};
// Whether the head has gone up from over a list or a journal on a phone, whose reader is then at a place in it and not on the page.
const headGone = box => rolls(box).scrollTop + $("top").offsetHeight > box.offsetTop;
// What stands over a list or a journal may grow or shrink: the reader stays at the row they are at, and one at the head at the head.
function steady(change) {
  const box = phone.matches && [$("list"), $("log")].find(inSight); if (!box) return change();
  const roll = rolls(box), top = roll.scrollTop, was = headGone(box) ? box.offsetTop : 0;
  change(); roll.scrollTop = was ? top + box.offsetTop - was : top;
}
// The place in the list: in a phone's from the list's own top, or, with the head in sight, from the page's and below zero.
const listSpot = () => { const box = $("list"), { scrollTop } = rolls(box); return !phone.matches || !inSight(box) ? scrollTop : headGone(box) ? scrollTop + $("top").offsetHeight - box.offsetTop : -scrollTop; };

const unfolded = new Set(mem.unfolded);
// A button that shows and hides `box`, filled as it opens. What was opened is kept by key, as a fold is, and only what a
// reader opened moves: the box that new data brings in its place does not. One that `stands` open is kept by its key once shut.
function opens(button, key, box, fill, stands = false) {
  const show = () => { const on = unfolded.has(key) !== stands; button.setAttribute("aria-expanded", String(on)); box.hidden = !on; box.replaceChildren(...on ? fill() : []); };
  button.type = "button"; button.dataset.key = key; button.onclick = () => { unfolded[unfolded.has(key) ? "delete" : "add"](key); box.dataset.opened = ""; show(); };
  show();
}

export { NEW, LOOKS, mem, phone, phoneTurns, inSight, rolls, tops, steady, listSpot, unfolded, opens };