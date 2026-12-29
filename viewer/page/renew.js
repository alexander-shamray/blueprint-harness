// The page's own version: the foot tells it, and an open page takes a new one by itself.
import { $, number } from "./words.js";
import { phone, inSight } from "./record.js";
import { drafts } from "./owner.js";

// What was tapped tells the window too, which is what a page is fitted to and a phone says nowhere else.
let measured = false;
function tellVersion() {
  $("version").textContent = [`версия ${BUILT.slice(0, 7)}`, ...measured ? [`окно ${innerWidth} × ${innerHeight}`, `экран ${screen.width} × ${screen.height}`, `плотность ${number(devicePixelRatio)}`] : []].join(" · ");
}
$("version").onclick = () => { measured = !measured; tellVersion(); };
addEventListener("resize", () => { if (measured) tellVersion(); });
tellVersion();

// A quiet moment: the reader has done nothing for a while, longer where a choice may be open, which tells of itself nothing.
const STILL = 5e3, CHOOSING = 6e4;
let acted = Date.now();
for (const name of ["pointerdown", "pointermove", "touchmove", "wheel", "keydown"]) addEventListener(name, () => { acted = Date.now(); }, { capture: true, passive: true });
// An answer that was sent and then written anew, as one that was refused is, waits to be sent again.
const unsent = draft => !draft.over && !!(draft.text || draft.day) && (!draft.went || draft.typed > draft.went);
// What the reader unfolded in the journal is kept nowhere, so it holds the page while it is in sight.
function calm() {
  const at = document.activeElement, field = !!at?.matches("textarea, select, input:not([type='checkbox'], [type='radio'])");
  return Date.now() - acted > (field ? CHOOSING : STILL) && !(field && at.tagName !== "SELECT" && at.value) && !Object.values(drafts).some(unsent)
    && ![...document.querySelectorAll('#log .entry:not([data-kind="error"]) details[open]')].some(inSight)
    && !document.querySelector(":popover-open") && $("found").hidden && getSelection().isCollapsed;
}
// Each version is taken once in a tab, or a page that still came as the old one would load without end; so a tab that can
// keep nothing takes none. The record keeps the reader's place but for the scroll of a phone's page and of what was found.
const RENEWED = "viewer-renewed";
function renew(page, write) {
  if (!page || page === BUILT || !calm()) return;
  try {
    if (JSON.parse(sessionStorage.getItem(RENEWED))?.page === page) return;
    sessionStorage.setItem(RENEWED, JSON.stringify({ page, at: [document.documentElement.scrollTop, $("hits").scrollTop] }));
  } catch { return; }
  write(); location.reload();
}
// Where the page that this one took the place of was scrolled to, told once.
function scrolledTo() {
  try {
    const { page, at } = JSON.parse(sessionStorage.getItem(RENEWED)) ?? {};
    if (at) sessionStorage.setItem(RENEWED, JSON.stringify({ page }));
    return at;
  } catch {}
}
// What stands over the place comes with the first answers, so it is held there until they have, or the reader moves.
function holdAt([page, hits]) {
  const from = Date.now(), box = phone.matches ? document.documentElement : $("hits"), to = phone.matches ? page : hits;
  const hold = setInterval(() => { if (acted > from || Date.now() - from > STILL) clearInterval(hold); else if (box.scrollTop !== to) box.scrollTop = to; }, 100);
}

export { renew, scrolledTo, holdAt };
