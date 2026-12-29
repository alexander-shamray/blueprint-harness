// The graph of the tasks: its plan, its camera, what is drawn of it, and the card beside it.
import { $, el, ICONS, sketch, TASKS, HELD, stateOf, FRESH, SYNC, BUMPS, titled, chip, icon, leads } from "./words.js";
import { mem, phone } from "./record.js";
import { lexicon, findable, searcher } from "./search.js";
import { traced, agesOf, pullsOf, waitedOf, groupState, groupSaid } from "./tasks.js";
import { numbered, lateFor, resumes } from "./lists.js";
import { bring, seek } from "./journal.js";
import { go, lose, ask, GRAPH, breaks, panelled, turnTo } from "./frame.js";

// The graph of tasks.
// What an island lacks, as a mark at it: why is told by the sign of the data. A repository outside the run is dim there.
const UNREAD = ["⚠ список не прочитан", "⚠ PR не прочитаны"], lack = r => r.outside ? "dim" : "wait";
// What an island is red for: its `main`, or a harness sync that failed there.
const rests = r => r?.start?.place === "held", faulty = r => !!r.red?.length && !rests(r) || [...tasks.values()].some(t => t.repo === r.name && t.sync && t.state === "error");
// The states named in the first view, and those drawn hollow: what waits by itself has a grey too near the green of a ready one.
const LOUD = ["work", "error", "owner", "ready"], PALE = Object.keys(TASKS).filter(state => ["rest", "track"].includes(TASKS[state][1]));
// An island is a table of cells of UNIT by ROW: a named task takes WIDE cells, so that its label has room. Each level of a
// chain is a terrace of its own, DROP lower and nearer than the one it waits on. TILT is the first view's, by which a
// layout measured in the plane of the screen is stood up in depth.
const UNIT = 38, ROW = 44, WIDE = 5, CROWN = 48, PAD = 12, GUT = 52, DROP = 24, TILT = 0.95, STEP = DROP * Math.cos(TILT);
const LOOSE = -2, IDLE = -1;

// Seats for one repository's tasks in a table so many cells wide: {cols, rows: {band: rows}, at: {id: seat}}. A band is a
// level of the chains, or the tasks tied to none, named or not. A task keeps the seat it `held` while that still stands under
// what it waits on and is wide enough, so a refresh moves only a task that has to move.
function seat(cols, list, tied, held) {
  const at = new Map(), rows = new Map(held?.rows), here = new Set(list.map(t => t.id));
  for (const [id, o] of held?.at ?? []) if (here.has(id)) at.set(id, o);
  const over = t => t.waits.filter(id => at.has(id) && !(id in t.behind) && id !== t.id).map(id => at.get(id));
  const want = t => { const own = over(t); return own.length ? own.reduce((sum, o) => sum + o.u, 0) / own.length : 0; };
  const rank = t => Object.keys(TASKS).indexOf(t.state), holds = t => Object.keys(t.behind).length;
  for (const level of [...new Set(list.map(t => t.level))].sort((a, b) => a - b)) {
    const row = list.filter(t => t.level === level).map(t => [t, want(t)])
      .sort(([a, x], [b, y]) => x - y || holds(b) - holds(a) || rank(a) - rank(b) || (a.number ?? 1e9) - (b.number ?? 1e9) || (a.id < b.id ? -1 : 1));
    for (const [t] of row) {
      const had = at.get(t.id), loud = LOUD.includes(t.state), w = loud ? WIDE : tied.has(t.id) ? 2 : 1;
      const band = tied.has(t.id) ? Math.max(had?.band >= 0 ? had.band : level, ...over(t).map(o => o.band + 1))
        : had && had.w >= w ? had.band : loud ? LOOSE : IDLE;
      if (had?.band === band && had.w >= w) continue;
      at.delete(t.id);
      const taken = [...at.values()].filter(o => o.band === band), near = want(t);
      let best = null;
      for (let r = 0; !best; r++) for (let u = 0; u + w <= cols; u++)
        if ((!best || Math.abs(u - near) < Math.abs(best.u - near)) && !taken.some(o => o.row === r && o.u < u + w && u < o.u + o.w)) best = { band, row: r, u, w };
      at.set(t.id, best); rows.set(band, Math.max(rows.get(band) ?? 0, best.row + 1));
    }
  }
  return { cols, rows, at };
}

// Where each band of a table starts and how deep it stands, and the size of the island that holds them all.
function measure(room) {
  const bands = new Map(); let from = 0, deep = -1;
  for (const band of [...room.rows.keys()].sort((a, b) => a - b)) {
    if (band >= 0) deep++;
    bands.set(band, { from, rows: room.rows.get(band), deep: Math.max(0, deep) }); from += room.rows.get(band);
  }
  return { ...room, bands, deep: Math.max(0, deep), w: room.cols * UNIT + 2 * PAD, h: CROWN + from * ROW + Math.max(0, deep) * STEP + PAD };
}

// The islands on shelves, each in the one of its shapes that lets the whole stand largest in a window of this size, and each
// shelf drawn out to the common width.
function pack(shapes, wide, high) {
  const all = [...shapes].map(([name, each]) => ({ name, each, area: Math.min(...each.map(s => s.w * s.h)) })).sort((a, b) => b.area - a.area || (a.name < b.name ? -1 : 1));
  // The lowest shelf no wider than `most` that holds these: the narrowest shape of each that is low enough.
  const shelf = (some, most) => {
    for (const h of [...new Set(some.flatMap(o => o.each.map(s => s.h)))].sort((a, b) => a - b)) {
      const on = some.map(o => ({ name: o.name, ...o.each.filter(s => s.h <= h).reduce((a, b) => !a || b.w < a.w ? b : a, null) }));
      const w = on.reduce((sum, s) => sum + s.w + GUT, -GUT);
      if (on.every(s => s.w) && w <= most) return { w, h, all: on };
    }
    return null; };
  const least = Math.max(0, ...all.map(o => Math.min(...o.each.map(s => s.w)))), full = all.reduce((sum, o) => sum + Math.max(...o.each.map(s => s.w)) + GUT, -GUT);
  let best = null;
  for (let n = 0; n <= 40 && all.length; n++) {
    const most = least * Math.max(1, full / least) ** (n / 40) + 1, rest = [{ h: -GUT, shelves: [] }];
    // The best shelves for the first `end` islands, from the best for fewer.
    for (let end = 1; end <= all.length; end++) for (let from = 0; from < end; from++) {
      const on = rest[from] && shelf(all.slice(from, end), most), h = on && rest[from].h + GUT + on.h;
      if (on && (!rest[end] || h < rest[end].h)) rest[end] = { h, shelves: [...rest[from].shelves, on] };
    }
    const { h, shelves } = rest.at(-1), w = Math.max(...shelves.map(s => s.w)), scale = Math.min(wide / w, high / h);
    if (!best || scale > best.scale * 1.001) best = { scale, w, h, shelves };
  }
  const plan = { w: best?.w ?? 0, h: best?.h ?? 0, shelves: [], isles: new Map() }; let v = 0;
  for (const { w, h, all } of best?.shelves ?? []) {
    const gaps = (all.length - 1) * GUT, draw = Math.min(1.7, (best.w - gaps) / (w - gaps)); let x = 0;
    plan.shelves.push({ v, h, names: all.map(s => s.name) });
    for (const s of all) { plan.isles.set(s.name, { ...s, x, v, w: s.w * draw, unit: (s.w * draw - 2 * PAD) / s.cols }); x += s.w * draw + GUT; }
    v += h + GUT;
  }
  return plan;
}

// A point of the scene as the camera sees it: right and up of the point it turns about, and how far beyond it.
function facing(cam, [x, y, z]) {
  [x, y, z] = [x - cam.x, y - cam.y, z - cam.z];
  const [sa, ca, sb, cb] = [Math.sin(cam.yaw), Math.cos(cam.yaw), Math.sin(cam.pitch), Math.cos(cam.pitch)];
  const deep = x * sa + z * ca;
  return [x * ca - z * sa, y * cb + deep * sb, deep * cb - y * sb];
}
// The camera's point moved by so much to the right and up of the view.
function shift(cam, right, up) {
  const [sa, ca, sb, cb] = [Math.sin(cam.yaw), Math.cos(cam.yaw), Math.sin(cam.pitch), Math.cos(cam.pitch)];
  cam.x += right * ca + up * sa * sb; cam.y += up * cb; cam.z += up * ca * sb - right * sa;
}

// A kept filter of a state the page no longer has is dropped, but for the one that has become several, and one of a repository it has not been told of hides nothing.
const space = $("space"), off = new Set(mem.off.flatMap(key => key === "waits" ? HELD : key).filter(key => key in TASKS)), gone = new Set(mem.gone), rooms = new Map();
let synced = mem.synced, bumped = mem.bumped || null, badges = [];
let tasks = new Map(), isles = [], plan = pack(new Map(), 1, 1), cam = null, picked = mem.task || null, chain = mem.chain || null, only = mem.only, over = null;
// The camera to be put back once there are islands, and whether the address chose the task before the tasks had come.
let camAt = mem.cam, linked = false;
let shown = [], labels = [], wanted = false, inks = null, graphed = "", asking = 0, size = [0, 0], frame = "", level = mem.flat;
const showing = () => !$("graph").hidden;
// A point of the plan, so far right and down, on a terrace so deep: laid out in the plane of the screen, or stood up in depth.
const solid = (x, v, deep = 0) => level ? [x, -v - deep * STEP, 0] : [x, -deep * DROP, -v / Math.sin(TILT)];
const isle = name => { const i = plan.isles.get(name); return i && solid(i.x, i.v); };
const point = id => { const t = tasks.get(id), i = plan.isles.get(t.repo), o = rooms.get(t.repo).at.get(id), b = i.bands.get(o.band);
  return solid(i.x + PAD + o.u * i.unit + UNIT * 0.45, i.v + CROWN + (b.from + o.row + 0.5) * ROW, b.deep); };
const listedNow = t => !off.has(t.state) && !gone.has(t.repo) && (!only || t.new) && (synced || !t.sync)
  && (!chain || t.id === chain || chain in t.ahead || chain in t.behind);
const lens = () => Math.min(...size) * 3.2;
const flat = p => { const [x, y, z] = facing(cam, p), s = lens() / (z + cam.dist);
  return z + cam.dist < 30 ? null : { x: size[0] / 2 + x * s, y: size[1] / 2 - y * s, s, far: z + cam.dist }; };

// Drawn when something changed and never on a clock: an open page that nothing happens to does no work.
const repaint = () => { inks = null; redraw(); };
function redraw() { if (!wanted && showing()) { wanted = true; requestAnimationFrame(() => { wanted = false; draw(); }); } }

// The corners of all an island holds, its terraces and its heading.
function corners(name) {
  const i = plan.isles.get(name), rows = [...i.bands.values()], right = i.x + i.w;
  return [[0, 0], ...rows.flatMap(b => [[b.from * ROW + CROWN - 4, b.deep], [(b.from + b.rows) * ROW + CROWN + PAD, b.deep]])]
    .flatMap(([v, deep]) => [solid(i.x, i.v + v, deep), solid(right, i.v + v, deep)]);
}
// The least outline round these points of the view, or nothing where one is behind the camera.
function outline(points) {
  const at = points.map(flat);
  if (at.includes(null)) return null;
  at.sort((a, b) => a.x - b.x || a.y - b.y);
  const half = all => { const side = [];
    for (const p of all) { while (side.length > 1 && (side.at(-1).x - side.at(-2).x) * (p.y - side.at(-2).y) <= (side.at(-1).y - side.at(-2).y) * (p.x - side.at(-2).x)) side.pop(); side.push(p); }
    return side.slice(0, -1); };
  return [...half(at), ...half(at.toReversed())];
}

// What stands over an island beside its name: [text, colour, whether a click on it lists Dependabot's pull requests]. Its
// tasks are one number, and where they are too far to be read they are those ready, in work, standing and tracked.
const heading = (r, far) => [...r.error ? [[UNREAD[0], lack(r)]] : !far ? [[`задач ${Object.values(r.counts).reduce((sum, n) => sum + n, 0)}`, "dim"]]
  : [...numbered(r.summary).filter(({ name }) => name !== "done").map(({ sign, n, cls }) => [`${sign} ${n}`, cls]),
    ...r.counts.tracking ? [[`${TASKS.tracking[0]} ${r.counts.tracking}`, TASKS.tracking[1]]] : []],
  ...rests(r) ? [[`${TASKS.paused[0]} ${TASKS.paused[3]}${r.red?.length ? ", main красный" : ""}`, "dim"]] : [],
  ...r.syncs ? [[`${SYNC[0]} ${r.syncs}`, SYNC[1]]] : [], ...r.bumps?.length ? [[`${BUMPS[0]} ${r.bumps.length}`, BUMPS[1], true]] : [], ...r.unread ? [[UNREAD[1], lack(r)]] : []];
// A mark smaller than SIGNED has no sign in it, and an island whose waiting tasks have none is too far to be read.
const SIGNED = 5, afar = s => RADIUS.tasks * s < SIGNED;
// A text of the scene as the sign it opens with, if any, and the rest.
const parted = text => ICONS[text[0]] && text[1] === " " ? [text[0], text.slice(2)] : ["", text];
// A sign drawn on the scene in the colour that is set, with its middle at a point.
function stamp(g, sign, x, y, size, width = 1.8) {
  g.save(); g.translate(x - size / 2, y - size / 2); g.scale(size / 16, size / 16); g.lineWidth = width; g.lineCap = g.lineJoin = "round"; g.stroke(new Path2D(ICONS[sign])); g.restore();
}
// These texts in a line or two no wider than the room, each with its place, or nothing where they have no room.
function flow(g, texts, room, apart, size) {
  let x = 0, row = 0;
  const all = texts.map(each => { const [sign, rest] = parted(each[0]), wide = (sign ? size * 1.3 : 0) + g.measureText(rest).width; if (x && x + wide > room) { x = 0; row++; }
    const at = { each, x, row, wide }; x += wide + apart; return at; });
  return row > 1 || all.some(at => at.wide > room) ? null : all;
}

// Seats and shelves for what the filters leave. Laid out anew, every table takes the shape that suits the window; otherwise
// each keeps its own, and the islands move only when one has grown. Answers whether they moved.
function lay(anew) {
  const list = [...tasks.values()].filter(listedNow), here = new Set(list.map(t => t.id)), tied = new Set();
  for (const t of list) for (const id of t.waits) if (here.has(id)) tied.add(id).add(t.id);
  if (anew) rooms.clear();
  const shapes = new Map();
  for (const r of isles) {
    const own = list.filter(t => t.repo === r.name), held = rooms.get(r.name);
    const told = heading(r, true).reduce((sum, [text]) => sum + Math.max(56, text.length * 9), 0), least = Math.max(WIDE, Math.ceil(Math.max(r.name.length * 9, told) / UNIT));
    // A list the server met half-written has no tasks in this answer and has them in the next, so theirs is kept, but for
    // a sync that has no place yet.
    if (r.error && held && own.every(t => held.at.has(t.id))) { shapes.set(r.name, [measure({ ...held, cols: Math.max(held.cols, least) })]); continue; }
    if (!own.length) continue;
    const most = Math.max(least, Math.min(40, own.length * WIDE)), widths = held ? [Math.max(held.cols, least)] : Array.from({ length: most - least + 1 }, (_, i) => least + i);
    shapes.set(r.name, widths.map(cols => measure(seat(cols, own, tied, held))));
  }
  const sizes = all => JSON.stringify([...all].map(([name, s]) => [name, s.cols, [...s.rows]]).sort());
  const same = !anew && [...shapes.values()].every(all => all.length === 1) && sizes(plan.isles) === sizes([...shapes].map(([name, all]) => [name, all[0]]));
  if (!same) { const [w, h] = size[0] && size[1] ? size : [1600, 900]; plan = pack(shapes, w - CORNER - 48, h - 32); }
  for (const name of [...rooms.keys()]) if (!shapes.has(name)) rooms.delete(name);
  for (const [name, all] of shapes) { const { cols, rows, at } = same ? all[0] : plan.isles.get(name); rooms.set(name, { cols, rows, at }); }
  bare();
  return !same;
}

// How the graph stands in the window: how many windows wide or high it is, whichever is more, and how much of it is seen.
// One that reaches behind the camera has no size, and none of it counts as seen.
const MOST = 0.75, NEAR = 1.25;
// How wide a strip at the right the camera's buttons take, which a fitted graph leaves to them.
const CORNER = 36;
function stands() {
  const at = [...plan.isles.keys()].flatMap(corners).map(flat);
  if (!at.length || at.includes(null)) return { big: Infinity, seen: 0 };
  const [x, y] = ["x", "y"].map((key, n) => { const all = at.map(p => p[key]), [from, to] = [Math.min(...all), Math.max(...all)];
    return { big: (to - from) / size[n], seen: Math.max(0, Math.min(to, size[n]) - Math.max(from, 0)) / (to - from) }; });
  return { big: Math.max(x.big, y.big), seen: x.seen * y.seen };
}
// Whether the owner has brought the view nearer than all of the graph was last shown from, by more than a step of the wheel.
// A turn alone can make the graph wider than the window, and is no reason to let it go.
const neared = () => cam.dist * NEAR < cam.whole;
// A view somebody has moved, after the layout or the window changed from how it stood in `was`. One brought near to read a
// part is left where it is while the graph has no room in the window; any other gets the graph back when it has gone out.
function keep(was) {
  const now = stands(), out = now.seen < MOST;
  if (neared() ? now.big <= 1 && out : now.seen < 1 && (out || was.seen === 1 || !cam.put)) frameAll(cam.dist);
}

// The first view: every island in the window, as large as it lets them stand.
function fit() {
  cam = { yaw: 0, pitch: level ? 0 : TILT, dist: 1, still: true };
  frameAll();
}
// Every island in the window by the turn the camera has, from no nearer than `least`.
function frameAll(least = 0) {
  if (!plan.isles.size) return;
  [cam.x, cam.y, cam.z] = solid(plan.w / 2, plan.h / 2);
  const all = [...plan.isles.keys()].flatMap(corners);
  // Each step centres the corners and comes as near as still holds them all.
  const step = nearest => {
    const at = all.map(flat);
    if (at.includes(null)) { cam.dist *= 1.5; return; }
    const [xs, ys] = [at.map(p => p.x), at.map(p => p.y)], [l, r, t, b] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    shift(cam, (l + r - size[0] + CORNER) / 2 * cam.dist / lens(), (size[1] - t - b) / 2 * cam.dist / lens());
    cam.dist = Math.max(nearest, cam.dist * Math.max((r - l) / Math.max(100, size[0] - CORNER - 32), (b - t) / Math.max(100, size[1] - 24)));
  };
  cam.dist = 8 * Math.max(plan.w, plan.h, 400);
  for (let i = 0; i < 30; i++) step(lens() / 2.4);
  // What counts as near goes by where the graph fits, and not by how far off the owner had gone.
  cam.first = lens() / cam.dist; cam.whole = cam.dist;
  if (least > cam.dist) { cam.dist = least; for (let i = 0; i < 8; i++) step(least); }
}
function home() { lay(true); fit(); }

// The island nearest to what the camera looks at, and the point a view is held by: such an island, or the middle of them all.
const nearest = () => { const far = name => { const [x, y, z] = isle(name), i = plan.isles.get(name); return Math.hypot(x + i.w / 2 - cam.x, y - cam.y, z - cam.z); };
  return [...plan.isles.keys()].sort((a, b) => far(a) - far(b))[0]; };
const base = name => name ? isle(name) : solid(plan.w / 2, plan.h / 2);
// A moved view as it is kept: by that point, since a layout made anew may set the islands elsewhere. One nobody has moved
// is fitted to the window anew, and so is not kept.
const room = () => [...size, plan.w, plan.h].map(Math.round).join();
function snap() {
  if (!cam || cam.still) return cam ? null : camAt;
  const { yaw, pitch, dist, first, whole, put } = cam, held = neared() ? nearest() : "", [x, y, z] = base(held);
  return { yaw, pitch, dist, first, whole, put: !!put, held, by: [cam.x - x, cam.y - y, cam.z - z], room: room() };
}
const sees = () => [...plan.isles.keys()].some(name => { const at = corners(name).map(flat).filter(Boolean);
  return at.length && ["x", "y"].every((key, n) => Math.max(...at.map(p => p[key])) > 0 && Math.min(...at.map(p => p[key])) < size[n]); });
function aim({ yaw, pitch, dist, first, whole, put, held, by, room: was }) {
  Object.assign(cam, { yaw, pitch, put, still: false }); frameAll();
  const to = base(held);
  if (to) { const [x, y, z] = to.map((n, i) => n + by[i]); Object.assign(cam, { x, y, z, dist, first, whole }); }
  if (!to || !sees()) { frameAll(); cam.put = false; } else if (was !== room()) keep({});
}
// All of the graph again, by the turn it has.
function centre() { if (cam) { frameAll(); cam.put = false; redraw(); } }

// The layout after the tasks or the filters changed. A view nobody has moved is fitted again; one that was moved keeps
// its turn and goes with the middle of the graph, or, brought near, with the island it is over.
function settle(anew) {
  const was = cam && !cam.still && stands(), held = was && neared() && nearest(), from = was && base(held);
  if (lay(anew) && cam) {
    const to = was && base(held);
    if (cam.still) fit(); else if (!to) frameAll(cam.dist);
    else { [cam.x, cam.y, cam.z] = [cam.x + to[0] - from[0], cam.y + to[1] - from[1], cam.z + to[2] - from[2]]; keep(was); }
  }
  redraw();
}

function ink(name) {
  if (!inks) { inks = {};
    for (const each of ["bg", "card", "line", "text", "dim", "run", "ok", "bad", "wait", "own", "rest", "track"]) {
      $("tip").style.color = `var(--${each})`; inks[each] = getComputedStyle($("tip")).color; }
    $("tip").style.color = ""; }
  return inks[name];
}

// How strong a task or an edge is drawn while one is chosen: the chosen and the next level full, each further paler.
const FAINT = 0.13, strength = level => level === undefined ? FAINT : Math.max(0.4, 1 - 0.17 * Math.max(0, level - 1));
const RADIUS = { work: 12, error: 12, owner: 12, ready: 11, conductor: 9, answered: 9, tasks: 9, date: 9, files: 9, main: 9, unplaced: 9, paused: 7, tracking: 7 };

// The way of the edges from one island to another: out into the gap between the shelves, along it, past the shelves between
// by the nearest gap in each, and in. Edges of one pair of islands go as one line, and each pair has a lane of its own.
// One drawn whole, from task to task, leaves and enters by the island's right edge, where `hall` brings it.
function route(from, to, lane, whole = false) {
  const a = plan.isles.get(from), b = plan.isles.get(to), on = name => plan.shelves.findIndex(s => s.names.includes(name));
  const [i, j] = [on(from), on(to)], aside = (lane % 5 - 2) * 7, down = j >= i, gap = n => (plan.shelves[n]?.v ?? plan.h + GUT) - GUT / 2 + aside;
  const inside = (o, x) => whole ? o.x + o.w - 5 : Math.min(o.x + o.w - 20, Math.max(o.x + 20, x)), end = (o, low) => o.v + (low ? o.h - o.deep * STEP : 0);
  let x = inside(a, b.x + b.w / 2 + aside * 2), g = down ? i + 1 : i;
  const way = [solid(x, end(a, down), down ? a.deep : 0), solid(x, gap(g))], last = j > i ? j : j + 1;
  for (; g !== last; g += down ? 1 : -1) {
    const row = plan.shelves[down ? g : g - 1].names.map(name => plan.isles.get(name)), gaps = [row[0].x, ...row.map(o => o.x + o.w + GUT)].map(at => at - GUT / 2 + aside);
    const aim = b.x + b.w / 2; x = gaps.reduce((best, at) => Math.abs(at - aim) < Math.abs(best - aim) ? at : best);
    way.push(solid(x, gap(g)), solid(x, gap(g + (down ? 1 : -1))));
  }
  x = inside(b, a.x + a.w / 2 + aside * 2);
  return [...way, solid(x, gap(last)), solid(x, end(b, j <= i), j <= i ? b.deep : 0)];
}

// The tasks of the groups that hold this one, all of its own repository. A server not yet restarted names none.
const holders = t => (t.held ?? []).filter(id => tasks.has(id));

const FONT = "system-ui, sans-serif";
function cut(g, text, room) {
  if (g.measureText(text).width <= room) return text;
  let [low, high] = [0, text.length];
  while (low < high) { const mid = (low + high + 1) >> 1; if (g.measureText(`${text.slice(0, mid).trimEnd()}…`).width <= room) low = mid; else high = mid - 1; }
  return low ? `${text.slice(0, low).trimEnd()}…` : "";
}
// A text in lines no wider than its room, the last cut where it does not end.
function fold(g, text, room, most) {
  const lines = [], words = text.split(/\s+/);
  while (words.length && lines.length < most) {
    let line = words.shift();
    if (lines.length === most - 1) { lines.push(cut(g, [line, ...words].join(" "), room)); break; }
    while (words.length && g.measureText(`${line} ${words[0]}`).width <= room) line += ` ${words.shift()}`;
    if (g.measureText(line).width > room) { lines.push(cut(g, [line, ...words].join(" "), room)); break; }
    lines.push(line);
  }
  return lines.filter(Boolean);
}

function draw() {
  const box = $("scene"), ratio = devicePixelRatio || 1, next = [box.clientWidth, box.clientHeight];
  if (!next[0] || !next[1]) return;
  const resized = next.join() !== size.join(), was = resized && cam && !cam.still && stands();
  size = next;
  if (space.width !== Math.round(size[0] * ratio) || space.height !== Math.round(size[1] * ratio))
    [space.width, space.height] = size.map(n => Math.round(n * ratio));
  // A new window is laid out anew. A row or the card that has grown only leaves the scene less room, so the tasks keep
  // their places and an unmoved view is fitted again. A moved one keeps its tasks' places in either.
  const old = frame; frame = `${innerWidth}x${innerHeight}`;
  if (!cam || cam.still && old !== frame) home(); else if (cam.still && resized) fit(); else if (was) keep(was);
  const g = space.getContext("2d");
  if (camAt && plan.isles.size) { const at = camAt; camAt = null; aim(at); }
  // A view of nothing is no view: what comes later is fitted, however the pointer has moved until then.
  if (!plan.isles.size) cam = null;
  g.setTransform(ratio, 0, 0, ratio, 0, 0); g.clearRect(0, 0, ...size); g.lineJoin = "round"; g.textBaseline = "alphabetic";
  badges = [];
  if (!cam) { [shown, labels] = [[], []]; return; }
  const root = picked && tasks.get(picked), depth = id => id === picked ? 0 : root?.behind[id];
  const line = points => { g.beginPath(); points.forEach(p => g.lineTo(p.x, p.y)); };
  const arrow = (x, y, ux, uy, long) => { line([[0, 0], [-1, -0.5], [-1, 0.5]].map(([a, b]) => ({ x: x + (ux * a - uy * b) * long, y: y + (uy * a + ux * b) * long }))); g.fill(); };
  // A line of several points with its corners rounded, and an arrow where it ends.
  const wire = (points, long) => {
    const [a, z] = points.slice(-2), far = Math.hypot(z.x - a.x, z.y - a.y) || 1, [ux, uy] = [(z.x - a.x) / far, (z.y - a.y) / far];
    g.beginPath(); g.moveTo(points[0].x, points[0].y);
    points.slice(1, -1).forEach((p, i) => g.arcTo(p.x, p.y, points[i + 2].x, points[i + 2].y, 12));
    g.lineTo(z.x - ux * long, z.y - uy * long); g.stroke(); arrow(z.x, z.y, ux, uy, long);
  };

  shown = [...tasks.values()].filter(t => rooms.get(t.repo)?.at.has(t.id)).map(t => ({ t, ...flat(point(t.id)) })).filter(p => p.s).sort((a, b) => b.far - a.far);
  for (const p of shown) p.r = Math.min(30, Math.max(3.5, RADIUS[p.t.state] * p.s));
  const by = new Map(shown.map(p => [p.t.id, p])), ties = [], pairs = new Map();
  for (const p of shown) for (const id of p.t.waits) {
    const from = by.get(id); if (!from) continue;
    const chained = depth(id) !== undefined && depth(p.t.id) > 0;
    const tie = { from, p, chained, lit: chained || over === id || over === p.t.id || picked === p.t.id, ringed: p.t.cycle && id in p.t.behind || id === p.t.id };
    ties.push(tie);
    if (from.t.repo !== p.t.repo) { const key = `${from.t.repo}>${p.t.repo}`; pairs.set(key, [...pairs.get(key) ?? [], tie]); }
  }
  // A group's hold is no dependency, so it is lit from its own two ends alone and is in no chain.
  for (const p of shown) for (const id of holders(p.t)) {
    const from = by.get(id); if (from) ties.push({ from, p, held: true, lit: [id, p.t.id].some(end => end === over || end === picked) });
  }
  const bold = tie => { g.globalAlpha = tie.chained ? strength(depth(tie.p.t.id)) : tie.lit ? 0.9 : root ? FAINT : 0.55;
    g.strokeStyle = g.fillStyle = ink(tie.ringed ? "bad" : tie.lit ? "text" : "dim"); g.lineWidth = tie.lit ? 2.5 : 1.25; };

  const seen = [...plan.isles].map(([name, i]) => ({ name, i, r: isles.find(r => r.name === name), ring: outline(corners(name)) })).filter(o => o.ring);
  for (const { i, r, ring } of seen) {
    line(ring); g.closePath(); g.globalAlpha = 0.7; g.fillStyle = ink("card"); g.fill(); g.globalAlpha = 1;
    g.lineWidth = 1; g.strokeStyle = ink(faulty(r) ? "bad" : "line"); g.stroke();
    for (const b of i.bands.values()) {
      if (!b.deep) continue;
      const v = i.v + CROWN + b.from * ROW, step = [solid(i.x, v - 4, b.deep), solid(i.x + i.w, v - 4, b.deep)].map(flat);
      if (!step.includes(null)) { line(step); g.globalAlpha = 0.6; g.stroke(); g.globalAlpha = 1; }
    }
  }
  [...pairs].forEach(([key, all], lane) => {
    const way = route(...key.split(">"), lane).map(flat);
    if (way.includes(null)) return;
    g.setLineDash([7, 5]); g.globalAlpha = root || over ? FAINT : 0.4; g.strokeStyle = g.fillStyle = ink("dim"); g.lineWidth = Math.min(4, 1 + all.length * 0.5);
    wire(way, 9); g.setLineDash([]);
    const on = name => plan.shelves.findIndex(s => s.names.includes(name)), [i, j] = key.split(">").map(on), full = route(...key.split(">"), lane, true).map(flat);
    for (const tie of all) if (tie.lit) {
      const [out, into] = [hall(tie.from.t.id, j >= i, true), hall(tie.p.t.id, j <= i, false)];
      if (![...out, ...full, ...into].includes(null)) { bold(tie); wire([tie.from, ...out, ...full.slice(1, -1), ...into, short(into.at(-1), tie.p)], 9); }
    }
  });
  for (const tie of ties) {
    const { from, p } = tie; if (from.t.repo !== p.t.repo) continue;
    // A slight bow, to the side the labels are not on, takes a line past the marks between its ends.
    const long = Math.hypot(p.x - from.x, p.y - from.y) || 1, bow = long > 1.6 * ROW * p.s ? Math.min(0.12, UNIT * 0.4 * p.s / long) * 2 : 0;
    const [mx, my] = [(p.x + from.x) / 2 - (p.y - from.y) * bow, (p.y + from.y) / 2 + (p.x - from.x) * bow], end = short({ x: mx, y: my }, p);
    const far = Math.hypot(end.x - mx, end.y - my) || 1, [ux, uy] = [(end.x - mx) / far, (end.y - my) / far];
    bold(tie); if (tie.held) { g.setLineDash([0, 6]); g.lineCap = "round"; g.lineWidth += 1.25; }
    g.beginPath(); g.moveTo(from.x, from.y); g.quadraticCurveTo(mx, my, end.x - ux * 6, end.y - uy * 6); g.stroke();
    g.setLineDash([]); g.lineCap = "butt"; arrow(end.x, end.y, ux, uy, 8);
  }

  for (const p of shown) {
    const { t, r } = p, [mark, color] = TASKS[t.state], step = depth(t.id), pale = PALE.includes(t.state);
    const disc = (x, y, r) => { g.beginPath(); g.arc(x, y, r, 0, 7); };
    const body = r => { if (!t.sync) disc(p.x, p.y, r); else { g.beginPath(); g.rect(p.x - r * 0.92, p.y - r * 0.92, r * 1.84, r * 1.84); } };
    g.globalAlpha = 1; g.fillStyle = ink("bg"); body(r); g.fill();
    g.globalAlpha = root ? strength(step) : 1; g.fillStyle = g.strokeStyle = ink(color);
    if (pale) { g.lineWidth = 1.25; g.stroke(); } else g.fill();
    if (r >= SIGNED) { g.strokeStyle = ink(pale ? color : "bg"); stamp(g, mark, p.x, p.y, r * 1.3, 2); }
    // What is new wears a dot, and what depends on the chosen task its steps from it; neither touches the state's colour.
    if (t.new) { g.fillStyle = ink("bg"); disc(p.x + r * 0.8, p.y - r * 0.8, Math.max(2.5, r * 0.36) + 1.5); g.fill();
      g.fillStyle = ink(FRESH[1]); disc(p.x + r * 0.8, p.y - r * 0.8, Math.max(2.5, r * 0.36)); g.fill(); }
    if (step > 0) { const small = Math.max(7, r * 0.6); g.fillStyle = ink("text"); disc(p.x - r * 0.8, p.y - r * 0.8, small); g.fill();
      g.font = `700 ${Math.round(small * 1.4)}px ${FONT}`; g.textAlign = "center"; g.textBaseline = "middle"; g.fillStyle = ink("bg"); g.fillText(step, p.x - r * 0.8, p.y - r * 0.8 + 1); }
    if (t.id === picked || t.cycle || t.id === over) { body(r + 3); g.lineWidth = 2; g.strokeStyle = ink(t.cycle ? "bad" : "text"); g.stroke(); }
    g.globalAlpha = 1;
  }

  g.textAlign = "left"; g.textBaseline = "alphabetic"; labels = [];
  const taken = shown.map(p => ({ box: [p.x - p.r - 1, p.y - p.r - 1, p.x + p.r + 1, p.y + p.r + 1] }));
  const free = ([l, t, r, b]) => [...taken, ...labels].every(({ box }) => box[0] >= r || box[2] <= l || box[1] >= b || box[3] <= t);
  for (const { name, i, r, ring } of seen) {
    const s = flat(solid(i.x, i.v))?.s ?? cam.first, big = Math.min(26, Math.max(11, 14.5 * s)), small = Math.min(22, Math.max(10, 12 * s)), room = i.w * s - 2 * PAD * s;
    g.font = `600 ${big}px ${FONT}`; const title = cut(g, name, room) || name, wide = g.measureText(title).width, high = big * 1.2, leading = small * 1.3;
    const top = ring.reduce((a, b) => a.y < b.y ? a : b), rest = flat(solid(i.x + PAD, i.v + 6));
    // The heading stands on its island, and above it, in the window, where marks are in its place. What has room in neither is left out.
    let told = [], at = null;
    g.font = `600 ${small}px ${FONT}`;
    for (const texts of [heading(r, afar(s)), heading(r), []]) {
      told = flow(g, texts, room, small * 0.7, small); if (!told) continue;
      const whole = Math.max(wide, ...told.map(({ x, wide }) => x + wide)), deep = told.length ? (told.at(-1).row + 1) * leading : 0, frame = (x, y) => [x, y, x + whole, y + high + deep];
      const own = rest && frame(rest.x, rest.y), over = frame(top.x - whole / 2, top.y - high - deep - 3);
      at = own && free(own) ? own : over[0] >= 0 && over[1] >= 0 && over[2] <= size[0] && free(over) ? over : texts.length ? null : own ?? over; if (at) break;
    }
    labels.push({ name, box: at }); g.lineWidth = 3; g.strokeStyle = ink("card");
    g.font = `600 ${big}px ${FONT}`; g.fillStyle = ink(r.error && r.outside ? "dim" : "text"); g.strokeText(title, at[0], at[1] + big); g.fillText(title, at[0], at[1] + big);
    g.font = `600 ${small}px ${FONT}`;
    for (const { each: [text, color, lists], x, row, wide } of told) { const left = at[0] + x, y = at[1] + high + row * leading;
      if (lists) badges.push({ name, box: [left - 3, y - 2, left + wide + 3, y + leading + 2] });
      const [sign, words] = parted(text), from = left + (sign ? small * 1.3 : 0);
      if (sign) { stamp(g, sign, left + small / 2, y + small * 0.65, small, 6); g.strokeStyle = ink(color); stamp(g, sign, left + small / 2, y + small * 0.65, small); g.strokeStyle = ink("card"); }
      g.fillStyle = ink(color); g.strokeText(words, from, y + small); g.fillText(words, from, y + small); }
  }
  const close = lens() / cam.dist > 1.5 * cam.first, order = Object.keys(TASKS), first = p => p.t.id === picked ? -2 : p.t.id === over ? -1 : depth(p.t.id) ?? 99;
  const named = shown.filter(p => first(p) < 99 || !root && (LOUD.includes(p.t.state) || close));
  for (const p of named.sort((a, b) => first(a) - first(b) || order.indexOf(a.t.state) - order.indexOf(b.t.state) || a.far - b.far)) {
    const { t } = p, unit = plan.isles.get(t.repo).unit * p.s, seated = rooms.get(t.repo).at.get(t.id);
    const text = `${t.number ? `#${t.number}` : "без номера"}${t.cycle ? " ⟳ цикл" : ""} ${t.title}`, x = p.x + p.r + 5;
    // A label has the cells up to the next task of its row, and fewer or one line where another is in the way of that.
    const beside = [...rooms.get(t.repo).at.values()].filter(o => o.band === seated.band && o.row === seated.row && o.u > seated.u).map(o => o.u);
    const cells = Math.min(3 * WIDE, Math.min(rooms.get(t.repo).cols, ...beside) - seated.u);
    const font = Math.min(cells < 3 ? 13 : 22, Math.max(11, 12 * p.s)), tall = font * 1.25; g.font = `${t.id === picked ? "600 " : ""}${font}px ${FONT}`;
    const most = Math.max(1, Math.min(close ? 3 : 2, Math.floor((ROW * p.s - 3) / tall)));
    for (const [some, rows] of [[cells, most], [cells, 1], [Math.min(cells, 2), most], [Math.min(cells, 2), 1]]) {
      const lines = fold(g, text, some * unit - (some === cells && !beside.length ? UNIT * 0.45 : RADIUS.work + 1) * p.s - p.r - 9, rows);
      if (!lines.length || !lines[0].startsWith(text.split(" ")[0])) continue;
      const high = lines.length * tall, box = [x - 2, p.y - high / 2 - 1, x + Math.max(...lines.map(l => g.measureText(l).width)) + 3, p.y + high / 2 + 1];
      if (!free(box)) continue;
      labels.push({ id: t.id, box }); g.globalAlpha = root ? Math.max(0.65, strength(depth(t.id))) : 1;
      g.fillStyle = ink("card"); g.fillRect(box[0], box[1], box[2] - box[0], box[3] - box[1]);
      g.fillStyle = ink("text"); lines.forEach((l, n) => g.fillText(l, x, box[1] + 1 + n * tall + font)); g.globalAlpha = 1;
      break;
    }
  }
}
// The way between a mark and the edge of its island, by the space between the rows: `low` where it comes to the bottom.
function hall(id, low, leaving) {
  const t = tasks.get(id), i = plan.isles.get(t.repo), o = rooms.get(t.repo).at.get(id), b = i.bands.get(o.band), side = i.x + i.w - 5;
  const x = i.x + PAD + o.u * i.unit + UNIT * 0.45, v = i.v + CROWN + (b.from + o.row + (leaving ? 0.95 : 0.05)) * ROW;
  const way = [solid(x, v, b.deep), solid(side, v, b.deep), low ? solid(side, i.v + i.h - i.deep * STEP, i.deep) : solid(side, i.v)].map(flat);
  return leaving ? way : way.reverse();
}
// The end of a line that comes from `from` to a mark, at the mark's edge.
const short = (from, p) => { const long = Math.hypot(p.x - from.x, p.y - from.y) || 1, r = (p.r + 3) / long; return { x: p.x - (p.x - from.x) * r, y: p.y - (p.y - from.y) * r }; };

const hit = e => { const box = space.getBoundingClientRect(), x = e.clientX - box.left, y = e.clientY - box.top, far = p => Math.hypot(p.x - x, p.y - y);
  const mark = shown.filter(p => far(p) < Math.max(e.pointerType === "touch" ? 22 : 10, p.r + 3)).sort((a, b) => far(a) - far(b))[0];
  return mark?.t.id ?? labels.find(({ id, box: [l, t, r, b] }) => id && x >= l && x <= r && y >= t && y <= b)?.id ?? null; };

const badge = e => { const box = space.getBoundingClientRect(), x = e.clientX - box.left, y = e.clientY - box.top;
  return badges.find(({ box: [l, t, r, b] }) => x >= l && x <= r && y >= t && y <= b)?.name ?? null; };

// A task found by the search or named on a card may be one the filters hide, so they let it through.
function admit(t) { synced ||= !!t.sync; off.delete(t.state); gone.delete(t.repo); only &&= t.new; if (!listedNow(t)) chain = null; }
function pick(id) {
  picked = id; bumped = null; lose("task"); go("pushState"); const t = tasks.get(id);
  if (t && !listedNow(t)) { admit(t); sieve(); }
  card(); redraw();
}
// Dependabot's open pull requests of one repository, each with the task a night repairs or holds it under.
function list(name) { picked = null; bumped = name; lose("task"); go("pushState"); card(); redraw(); }
function bumps(r) {
  const ul = el("ul");
  ul.append(...r.bumps.map(b => { const li = el("li"), id = `${r.name}#${b.issue}`; li.append(leads(`#${b.number} ${b.title}`, b.url));
    if (b.work) li.append(sketch("small", TASKS.work[1], ` ${TASKS.work[0]} ${TASKS.work[2]}`));
    if (tasks.has(id)) { const to = el("button", "", `задача #${b.issue}`); to.type = "button"; to.onclick = () => pick(id); li.append(" ", to); }
    return li; }));
  return [el("h2", "", `${r.name}: ${BUMPS[2]}, ${r.bumps.length}`), ul];
}

// The chosen task beside the scene: what holds it, what it holds, and the way to its issue and its log.
function card() {
  const t = tasks.get(picked), box = $("card"), r = !t && isles.find(r => r.name === bumped);
  if (r?.bumps?.length) { box.replaceChildren(...bumps(r)); return; }
  if (!t) { box.replaceChildren(el("p", "dim", "Щёлкните по задаче: загорится всё, что от неё зависит.")); return; }
  const [mark, color, word] = TASKS[t.state], link = (text, act) => { const b = el("button", "", text); b.type = "button"; b.onclick = act; return b; };
  // When a ready one starts, where no night that runs will take it.
  const start = t => t.state === "ready" && isles.find(r => r.name === t.repo)?.start?.say || "";
  const named = id => { const other = tasks.get(id), li = el("li"), [sign, cls, is] = TASKS[other.state], when = start(other);
    li.append(link(`${other.repo === t.repo ? "" : other.repo}${other.number ? `#${other.number}` : ""} ${other.title}`, () => pick(id)), sketch("small", when ? "dim" : cls, ` ${sign} ${is}${when && `, ${when}`}`)); return li; };
  const list = (title, ids) => { if (!ids.length) return []; const ul = el("ul"); ul.append(...ids.map(named)); return [el("h2", "", title), ul]; };
  const rows = [el("h2", "", `${t.repo}${t.number ? `#${t.number}` : ""} ${t.title}`), sketch("p", color, `${mark} ${word}`)];
  if (t.at) rows.push(sketch("p", groupState(t)[1], `${groupState(t)[0]} ${groupSaid(t)}`));
  if (start(t)) rows.push(el("p", "dim", start(t)));
  if (t.new) rows.push(sketch("p", FRESH[1], t.outside ? `${FRESH[0]} Новая: её ещё нет в списке задач` : `${FRESH[0]} Новая: ни одна ночь её ещё не брала`));
  if (t.note) rows.push(el("p", "", t.note));
  if (t.why) { const why = el("p", "", t.why); why.append(...lateFor(t)); rows.push(why); }
  if (t.resume) rows.push(el("p", "", resumes(t)));
  if (t.cause) rows.push(el("p", "dim", `Почему отложена: ${t.cause}`));
  if (t.reason) rows.push(el("p", "bad", t.reason));
  if (t.last) rows.push(el("p", "dim", t.last));
  if (t.cycle) rows.push(sketch("p", "bad", "⟳ Ошибка в списке: задача через другие ждёт саму себя"));
  const about = el("p", "dim"); about.append(...[t.severity, t.group && `группа ${t.group}`, ...waitedOf(t.waited)].filter(Boolean).flatMap((each, at) => at ? [" · ", each] : [each])); rows.push(about);
  const ways = el("p");
  if (t.url && !(t.sync && traced[t.id])) ways.append(leads(t.sync ? "Pull request на GitHub" : "Задача на GitHub", t.url), " ");
  for (const pulls of pullsOf([t.id], "card")) { const line = el("p", "traced"); line.append(pulls); rows.push(line); }
  // A finished night is in the archive, and past the newest few only on demand; the log goes with its line there.
  if (t.log) ways.append(link("Журнал", () => { const { repo, run, group, past } = t.log; if (past) $("archive").open = $("all").checked = true; if (phone.matches) bring(true); turnTo("log"); seek(`${repo}/${run}/${group}`); }), " ");
  ways.append(link(chain === t.id ? "Показать все задачи" : "Только её цепочка", () => { chain = chain === t.id ? null : t.id; sieve(); card(); }));
  rows.push(ways, ...list("Ждёт", t.waits), ...list("Её держит группа задач", holders(t)));
  // An open sync may wait too, and is no task.
  const levels = Object.keys(t.behind).filter(id => !tasks.get(id)?.sync).map(id => t.behind[id]), direct = Object.keys(t.behind).filter(id => t.behind[id] === 1);
  rows.push(...list("Держит", direct), ...list("Ждут, пока закончит её группа", [...tasks.values()].filter(each => holders(each).includes(t.id)).map(each => each.id)));
  if (levels.length) rows.push(el("p", "", `Зависят от неё: ${levels.length} — ` + [...new Set(levels)].sort((a, b) => a - b)
    .map(l => `уровень ${l}: ${levels.filter(x => x === l).length}`).join(", ")));
  const held = document.activeElement?.dataset?.key;
  box.replaceChildren(...rows.filter(row => row.textContent));
  if (held) document.querySelector(`#card [data-key="${CSS.escape(held)}"]`)?.focus({ preventScroll: true });
}

// What a filter changes is laid out anew. A chosen task it hides is let go, or all that is left would stay as faint as
// what does not depend on it, with nothing on the scene to say why.
function sieve() {
  const t = tasks.get(picked);
  if (t && !listedNow(t)) { picked = null; go("replaceState"); card(); }
  $("whole").hidden = !chain; dials.forEach(sync => sync()); settle(true);
}
const dials = [];
function boxes() {
  dials.length = 0;
  // A click with Ctrl, Alt, Shift or Cmd leaves this one of its row alone, and the same click again brings the row back.
  const dial = (row, count, on, act) => { const b = chip(row, count()), number = b.lastChild;
    b.onclick = e => { act(!on(), e.ctrlKey || e.altKey || e.shiftKey || e.metaKey); sieve(); };
    const say = () => { b.setAttribute("aria-pressed", String(on())); number.textContent = String(count()); }; dials.push(say); say(); return b; };
  const flip = (set, keys, key) => (on, lone) => {
    if (!lone) { set[on ? "delete" : "add"](key); return; }
    const was = keys.every(each => set.has(each) === (each !== key)); set.clear(); if (!was) keys.filter(each => each !== key).forEach(each => set.add(each)); };
  const states = Object.keys(TASKS), names = isles.map(r => r.name), alone = "Щелчок с Ctrl или Shift оставит только это", many = test => () => [...tasks.values()].filter(test).length;
  const fresh = dial(titled(FRESH), many(t => t.new), () => only, on => { only = on; }); fresh.className += " sole";
  $("states").replaceChildren(...states.map(key => dial([...titled(TASKS[key]).slice(0, 4), `${TASKS[key][4]}. ${alone}`], many(t => !t.sync && t.state === key), () => !off.has(key), flip(off, states, key))),
    dial(titled(SYNC), many(t => t.sync), () => synced, on => { synced = on; }), fresh);
  $("islands").replaceChildren(...names.map(name => dial(["", "", name, name, alone], many(t => !t.sync && t.repo === name), () => !gone.has(name), flip(gone, names, name))));
}
// The filters as the page first opens with them.
const unsifted = () => [...off].join() === "tracking" && !isles.some(r => gone.has(r.name)) && !only && synced && !chain;
// In a narrow window the filters are folded, and the graph takes the room they leave.
$("filters").onclick = () => { $("filters").setAttribute("aria-expanded", String($("filters").ariaExpanded !== "true")); redraw(); };
$("reset").onclick = () => { off.clear(); off.add("tracking"); gone.clear(); only = false; synced = true; chain = null; sieve(); card(); };

// A repository with nothing to draw takes a line under the scene and no island.
function bare() {
  const rows = isles.filter(r => !gone.has(r.name) && !plan.isles.has(r.name)).map(r => r.error ? sketch("span", lack(r), `${r.name}: ${UNREAD[0]}`)
    : el("span", "dim", `${r.name}: ${Object.keys(r.counts).length || r.syncs ? "все задачи скрыты фильтрами" : "открытых задач нет"}`));
  for (const r of isles) if (!gone.has(r.name)) {
    if (r.unread && !plan.isles.has(r.name)) rows.push(sketch("span", lack(r), `${r.name}: ${UNREAD[1]}`));
    if (r.bumps?.length && !plan.isles.has(r.name)) { const b = sketch("button", "", `${r.name}: ${BUMPS[0]} ${r.bumps.length}`); b.type = "button"; b.onclick = () => list(r.name); rows.push(b); }
  }
  $("foot").replaceChildren(...rows); $("foot").hidden = !rows.length;
  const out = [...tasks.values()].filter(t => !listedNow(t)).length;
  $("hid").textContent = out ? `скрыто ${out} из ${tasks.size}` : ""; $("reset").hidden = unsifted();
}
$("resources").open = mem.resources;
$("resources").ontoggle = redraw;

function take(all) {
  const names = isles.map(r => r.name).join(), blind = all.repos.filter(r => r.error).map(r => r.name);
  const kept = id => all.nodes.some(t => t.id === id) || blind.includes(owners.get(id) ?? id?.split(/[# ]/)[0]);
  const nodes = all.nodes.map(t => ({ ...t, state: stateOf(t) }));
  tasks = new Map(nodes.map(t => [t.id, t]));
  isles = all.repos.map(r => { const counts = {}; for (const t of nodes) if (t.repo === r.name && !t.sync) counts[t.state] = (counts[t.state] ?? 0) + 1; return { ...r, counts }; });
  for (const id of new Set([picked, chain])) if (id && !kept(id)) lose("task", `Задачи ${id} в графе больше нет`);
  if (!kept(picked)) picked = null;
  if (!kept(chain)) chain = null;
  for (const t of all.nodes) owners.set(t.id, t.repo);
  $("blank").hidden = true;
  if (names !== isles.map(r => r.name).join()) boxes(); else dials.forEach(sync => sync());
  Object.assign(traced, all.links);
  const said = lexicon(); targets = all.nodes.map(({ id, title }) => { const pulls = (traced[id]?.pulls ?? []).map(p => `PR #${p.number}`); return findable([`${id} ${title}`, ...pulls].join(" "), said, { id, title, pulls }); });
  if (finder.owes() || !$("found").hidden) finder.soon(0);
  const t = tasks.get(picked);
  if (t && !listedNow(t)) { if (linked) admit(t); else { lose("task", `Задачу ${picked} скрыли фильтры`); picked = null; } dials.forEach(sync => sync()); }
  linked &&= !!picked && !t; go("replaceState");
  $("whole").hidden = !chain; settle(false); card();
}
const owners = new Map();

// The search over the tasks shows its answer in a list under its field, whose best is aimed at from the start.
const LISTED = 50;
let targets = [], aimed = null;
const options = () => [...$("finds").childNodes];
const finder = searcher($("find"), () => targets, found => {
  if (!found.terms.length) { shut(); return; }
  const best = found.best(), shown = best.slice(0, LISTED);
  $("foundsaid").textContent = [!best.length && "ничего не найдено", found.said(), best.length > LISTED && `показаны ${LISTED} из ${best.length}`].filter(Boolean).join(" · ");
  $("finds").replaceChildren(...shown.map(({ id, title, pulls }, n) => {
    // A pull request is on the line where it is what was searched for.
    const li = el("li"), met = pulls.filter(pull => found.marks(pull).some(([start, end]) => /\d/.test(pull.slice(start, end)))), text = [`${id} ${title}`, ...met].join(" · "); let from = 0;
    li.id = `find-${n}`; li.role = "option"; li.dataset.id = id; li.onclick = () => settleOn(id);
    for (const [start, end] of found.marks(text)) { li.append(text.slice(from, start), el("mark", "", text.slice(start, end))); from = end; }
    li.append(text.slice(from)); return li; }));
  $("found").hidden = false; $("find").ariaExpanded = "true"; beneath();
  choice(Math.max(0, shown.findIndex(t => t.id === aimed)));
  sure = found.isExact();
});
let sure = false;
function choice(n) {
  const all = options(), li = all[(n + all.length) % all.length];
  all.forEach(each => { each.ariaSelected = String(each === li); });
  aimed = li?.dataset.id ?? null;
  if (li) { $("find").setAttribute("aria-activedescendant", li.id); li.scrollIntoView({ block: "nearest" }); } else $("find").removeAttribute("aria-activedescendant");
}
function beneath() {
  const { left, bottom } = $("find").getBoundingClientRect(), { style } = $("found");
  style.left = `${Math.max(8, Math.min(left, innerWidth - $("found").offsetWidth - 8))}px`; style.top = `${bottom + 2}px`; style.maxHeight = `${Math.max(80, innerHeight - bottom - 12)}px`;
}
function shut() { finder.stop(); $("found").hidden = true; $("finds").replaceChildren(); $("find").ariaExpanded = "false"; $("find").removeAttribute("aria-activedescendant"); aimed = null; }
function settleOn(id) { $("find").value = ""; shut(); pick(id); }
$("find").oninput = () => { aimed = null; finder.soon(); };
$("find").onfocus = () => { if ($("find").value.trim()) finder.soon(0); };
$("find").onblur = shut;
$("find").onkeydown = e => {
  const open = !$("found").hidden, step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (e.isComposing) return;
  if (e.key === "Enter") {
    // One similar to what was typed is taken only once the reader has seen it named.
    if (finder.now() ? sure && aimed : open && aimed) settleOn(aimed); else if (!open) finder.soon(0);
  } else if (step) { e.preventDefault(); if (open) choice(options().findIndex(li => li.dataset.id === aimed) + step); else finder.soon(0); }
  else if (e.key === "Escape" && open) { e.stopPropagation(); e.preventDefault(); shut(); }
};
// A press on the list leaves the focus in the field.
$("found").onmousedown = e => e.preventDefault();
$("sift").onscroll = () => { if (!$("found").hidden) beneath(); };

let cardAges = "";
async function graph() {
  clearTimeout(asking);
  if (!showing()) return;
  try {
    const all = await ask("/api/graph"), text = JSON.stringify(all);
    await panelled;
    if (text !== graphed) { graphed = text; take(all); } else if (agesOf([picked]) !== cardAges) card();
    cardAges = agesOf([picked]);
    breaks(GRAPH);
  } catch (e) { if (showing()) breaks(GRAPH, e.told ? e.message : "не отвечает"); }
  clearTimeout(asking); asking = setTimeout(graph, 5000);
}

// The task an address names is chosen as the page opens, and one the graph does not hold is looked for in a new reading.
function pickAt(task) { if (task != null) picked = task || null; linked = !!task; if (picked) bumped = null; }
function readAnew() { linked = true; graphed = ""; graph(); }
$("home").onclick = () => { cam = camAt = null; redraw(); };
$("centre").onclick = centre;
// The flat view is the same layout seen straight on, with nothing nearer or farther, so it does not turn.
const lie = () => { if (level) icon("flat", "◈", "Объёмный вид"); else icon("flat", "▱", "Плоский вид");
  const ways = el("ul"); ways.append(...[`${BUMPS[0]} — ${BUMPS[3]}`, "→ — от задачи к той, что её ждёт; пунктир — между репозиториями",
    "···▸ — от задачи идущей группы к той, которая начнётся не раньше, чем эта группа закончит"].map(text => sketch("li", "", text)));
  $("how").replaceChildren(el("p", "", `Левая кнопка двигает граф, ${level ? "" : "правая или Shift вращает, "}колесо приближает, двойной щелчок по пустому месту показывает весь граф. На сенсорном экране граф двигают и приближают двумя пальцами.`), ways); };
icon("centre", "⛶", "Весь граф, без смены поворота"); icon("home", "⌂", "Исходный вид"); icon("near", "+", "Ближе"); icon("far", "−", "Дальше"); icon("help", "?", "Как двигать граф и что значат линии");
const explain = on => { $("how").hidden = !on; $("help").setAttribute("aria-expanded", String(on)); };
$("help").onclick = () => explain($("how").hidden); explain(mem.help);
for (const [id, by] of [["near", 0.8], ["far", 1.25]]) $(id).onclick = () => { if (cam) zoom(by); };
$("flat").onclick = () => { level = !level; camAt = null; if (cam) fit(); lie(); card(); redraw(); };
lie();
$("whole").onclick = () => { chain = null; sieve(); card(); };

const turn3 = (yaw, pitch) => { if (level) return; cam.still = false; cam.yaw += yaw; cam.pitch = Math.min(1.5, Math.max(-0.3, cam.pitch + pitch)); };
// A view put where it stands by hand: moved or brought nearer, and not only turned.
const placed = () => { cam.still = false; cam.put = true; };
// Nearer or farther about a point of the view, which stays where it is.
function zoom(by, x = size[0] / 2, y = size[1] / 2) {
  const dist = Math.min(6e4, Math.max(60, cam.dist * by)), moved = (cam.dist - dist) / lens();
  shift(cam, (x - size[0] / 2) * moved, (size[1] / 2 - y) * moved); cam.dist = dist; placed(); redraw();
}
let drag = null;
// The left button moves the scene, as on a map; the right one or Shift turns it, where there is depth, and the cursor says so.
const turns = e => !level && (e.button === 2 || e.shiftKey), grip = on => { space.className = on ? "turns" : ""; };
space.oncontextmenu = e => e.preventDefault();
// One finger is the page's, to scroll it over the scene, and picks a task by a tap; two move the scene and bring it nearer.
const fingers = new Map(), midst = () => { const [a, b] = [...fingers.values()]; return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, apart: Math.hypot(a.x - b.x, a.y - b.y) }; };
const lift = e => { if (!fingers.delete(e.pointerId)) return false; if (!fingers.size) pinched = false; return true; };
let pinched = false;
for (const name of ["touchstart", "touchmove"]) space.addEventListener(name, e => { if (e.touches.length > 1 && e.cancelable) e.preventDefault(); }, { passive: false });
function pinch(e) {
  if (fingers.size !== 2) { fingers.set(e.pointerId, { x: e.clientX, y: e.clientY }); return; }
  const was = midst(); fingers.set(e.pointerId, { x: e.clientX, y: e.clientY }); const now = midst(), box = space.getBoundingClientRect();
  shift(cam, (was.x - now.x) * cam.dist / lens(), (now.y - was.y) * cam.dist / lens()); placed();
  zoom(was.apart / Math.max(1, now.apart), now.x - box.left, now.y - box.top);
}
space.onpointerdown = e => { if (e.pointerType === "touch") { fingers.set(e.pointerId, { x: e.clientX, y: e.clientY }); pinched ||= fingers.size > 1; return; }
  if (e.button === 1 || drag) return;
  drag = { x: e.clientX, y: e.clientY, far: false, move: !turns(e), button: e.button }; grip(!drag.move); space.setPointerCapture(e.pointerId); };
space.onpointermove = e => {
  if (!cam) return;
  if (e.pointerType === "touch") { if (fingers.has(e.pointerId)) pinch(e); return; }
  if (!drag) { grip(turns(e)); const id = hit(e), t = tasks.get(id), box = $("scene").getBoundingClientRect();
    if (t) { $("tip").textContent = `${t.id} ${t.title} — ${TASKS[t.state][2]}${t.new ? `, ${FRESH[2]}` : ""}`;
      for (const pulls of pullsOf([t.id])) { const line = el("div"); line.append(pulls); $("tip").append(line); }
      $("tip").style.left = `${Math.max(0, Math.min(e.clientX - box.left + 14, box.width - 330))}px`; $("tip").style.top = `${e.clientY - box.top + 14}px`; }
    $("tip").hidden = !t; space.style.cursor = !t && badge(e) ? "pointer" : ""; if (id !== over) { over = id; redraw(); } return; }
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if (!drag.far && Math.hypot(dx, dy) < 5) return;
  drag.far = true; $("tip").hidden = true; [drag.x, drag.y] = [e.clientX, e.clientY];
  if (drag.move) { shift(cam, -dx * cam.dist / lens(), dy * cam.dist / lens()); placed(); } else turn3(-dx * 0.006, dy * 0.006);
  redraw();
};
const choosing = e => { const id = hit(e), name = badge(e); if (!id && name) list(name); else pick(id); };
space.onpointerup = e => { if (e.pointerType === "touch") { const tap = !pinched; if (lift(e) && tap) choosing(e); return; } const was = drag; drag = null; grip(!level && e.shiftKey); if (was && !was.far && was.button === 0) choosing(e); };
space.onpointercancel = e => { if (lift(e)) return; drag = null; grip(false); };
space.ondblclick = e => { if (!hit(e) && !badge(e)) centre(); };
space.onpointerleave = () => { $("tip").hidden = true; if (over) { over = null; redraw(); } };
space.onwheel = e => { e.preventDefault(); if (!cam) return; const box = space.getBoundingClientRect();
  zoom(Math.exp(Math.max(-100, Math.min(100, e.deltaY)) * 0.0015), e.clientX - box.left, e.clientY - box.top); };
space.onkeydown = e => {
  const by = { ArrowLeft: [0.1, 0], ArrowRight: [-0.1, 0], ArrowUp: [0, -0.1], ArrowDown: [0, 0.1] }[e.key], near = { "+": 0.85, "=": 0.85, "-": 1.18 }[e.key];
  if (!cam || !by && !near) return;
  e.preventDefault(); if (by) { if (level) { shift(cam, -400 * by[0] / cam.first, 400 * by[1] / -cam.first); placed(); } else turn3(...by); redraw(); } else zoom(near);
};
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", repaint);

export {
  off, gone, synced, bumped, only, chain, picked, tasks, level, showing, repaint, redraw, snap, pick, card, beneath,
  graph, pickAt, readAnew, drag, grip
};