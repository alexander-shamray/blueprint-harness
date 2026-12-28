import json
import re
import unittest

from viewer import task_graph
from viewer.cases import ScriptCase, sent
from viewer.whole_page import whole

GROW_DRIVER = r"""
take(given[0]); size = [1000, 600]; home(); const [x, , z] = isle("shed");
Object.assign(cam, { x: x + 5, z: z + 3, yaw: 1, dist: 321, still: false, put: true }); take(given[1]);
const [nx, , nz] = isle("shed");
process.stdout.write(JSON.stringify([nx !== x || nz !== z, Math.round(cam.x - nx), Math.round(cam.z - nz), cam.yaw, cam.dist]));
"""
BLINK_DRIVER = r"""
const seen = [];
for (const all of given) { take(all); if (!seen.length) picked = chain = "shop#2"; seen.push([picked, chain, rooms.get("shop")?.at.get("shop#2") ?? null]); }
process.stdout.write(JSON.stringify(seen));
"""
PLACE_DRIVER = r"""
const seen = [];
for (const all of given) { take(all); seen.push(Object.fromEntries([...rooms.get("shop").at].map(([id, o]) => [id, [o.band, o.row, o.u]]))); }
process.stdout.write(JSON.stringify(seen));
"""
CAMERA_DRIVER = r"""
take(given); size = [1000, 600]; home();
const near = (a, b) => Math.hypot(a.x - b.x, a.y - b.y) < 0.01, all = [...tasks.keys()].map(id => flat(point(id)));
const inside = all.every(p => p.x > 0 && p.x < 1000 && p.y > 0 && p.y < 600);
// What stands on the plane the camera turns about stays under the pointer as the wheel brings it nearer.
const under = [cam.x, cam.y, cam.z]; shift(cam, 90, 40);
const before = flat(under); zoom(0.5, before.x, before.y); const zoomed = near(before, flat(under));
const from = { ...cam }; space.setPointerCapture = () => {}; space.getBoundingClientRect = () => ({ left: 0, top: 0 });
const act = (dx, more = {}) => { space.onpointerdown({ button: 0, clientX: 0, clientY: 0, pointerId: 1, ...more });
  space.onpointermove({ clientX: dx, clientY: 0 }); held.space.seen = space.className; space.onpointerup({ clientX: dx, clientY: 0 }); };
shown = [{ t: tasks.get("shop#1"), x: 0, y: 0, r: 9 }];
act(0); const clicked = picked; act(80); const moved = cam.yaw === from.yaw && cam.x !== from.x && !held.space.seen, still = picked;
const turned = [{ shiftKey: true }, { button: 2 }].every(more => { const { x, yaw } = cam; act(80, more); return cam.yaw !== yaw && cam.x === x && held.space.seen === "turns"; });
const camera = { ...cam }; take(given); const same = JSON.stringify(camera) === JSON.stringify(cam) && picked === still;
shown = []; act(0); const { yaw, pitch } = cam; space.ondblclick({ clientX: 0, clientY: 0 });
const whole = stands().seen === 1 && cam.yaw === yaw && cam.pitch === pitch;
level = true; const x = cam.x; act(80); const slid = cam.x !== x; act(80, { shiftKey: true }); const lies = slid && cam.yaw === yaw && !held.space.seen;
process.stdout.write(JSON.stringify({ inside, zoomed, clicked, turned, kept: still, moved, same, cleared: picked, whole, lies }));
"""
# A canvas that writes down what is drawn in what colour, with letters somewhat wider than the page's own. An icon is written
# as the sign it is of, before the words it leads, and its wide edge is not written.
CANVAS = r"""
const inked = [], pen = { font: "", fillStyle: "", strokeStyle: "", measureText: text => ({ width: text.length * 0.58 * parseFloat(/[\d.]+(?=px)/.exec(pen.font)[0]) }),
  fillText: text => { if (inkLed) inked.at(-1)[0] += ` ${text}`; else inked.push([String(text), pen.fillStyle]); inkLed = false; },
  fill: () => { inked.push([null, pen.fillStyle]); inkLed = false; },
  stroke: path => { if (!path || pen.lineWidth > 3) return; inked.push([Object.keys(ICONS).find(sign => ICONS[sign] === path.d), pen.strokeStyle]); inkLed = pen.lineWidth < 2; } };
let inkLed = false; Path2D = class { constructor(d) { this.d = d; } };
const canvas = new Proxy(pen, { get: (held, name) => held[name] ?? (() => {}), set: (held, name, value) => { held[name] = value; return true; } });
globalThis.devicePixelRatio = 1;
globalThis.Option = class extends Node { constructor() { super("option"); } };
$("tip").style = {}; space.getContext = () => canvas; space.getBoundingClientRect = () => ({ left: 0, top: 0 });
const look = (wide, high) => { $("scene").clientWidth = wide; $("scene").clientHeight = high; inked.length = 0; draw(); };
"""
STAY_DRIVER = CANVAS + r"""
take(given.steps[0]); look(1580, 880);
if (given.act.startsWith("turned")) turn3(0.9, -0.3);
if (given.act.endsWith("shoved")) shift(cam, 60 * cam.dist / lens(), 0), placed();
if (["in", "out"].includes(given.act)) space.onwheel({ preventDefault() {}, deltaY: given.act === "in" ? -100 : 100, clientX: 790, clientY: 440 });
const { yaw, pitch } = cam, seen = [], note = () => seen.push([Math.round(stands().seen * 1e6) / 1e6, cam.yaw === yaw && cam.pitch === pitch]);
note();
for (const all of given.steps.slice(1)) { take(all); look(1580, 880); note(); }
for (const [wide, high] of [[700, 900], [2400, 700]]) { innerWidth = wide; look(wide, high); note(); }
process.stdout.write(JSON.stringify(seen));
"""
NEAR_DRIVER = CANVAS + r"""
take(given[0]); look(1000, 600); const [x, , z] = isle("shed"), seen = [];
Object.assign(cam, { x: x + 5, z: z + 3, yaw: 1, dist: 321, still: false, put: true });
const note = () => { const [x, , z] = isle("shed"); seen.push([Math.round(cam.x - x), Math.round(cam.z - z)]); };
take(given[1]); look(1000, 600); note(); innerWidth = 1400; look(1400, 700); note();
process.stdout.write(JSON.stringify(seen));
"""
BACK_DRIVER = CANVAS + r"""
take(given[0]); look(1580, 880); const fits = cam.dist;
zoom(2); shift(cam, 900 * cam.dist / lens(), 0); take(given[1]); look(1580, 880);
const back = [stands().seen === 1, Math.abs(cam.dist / fits - 2) < 0.01]; zoom(fits / cam.dist);
process.stdout.write(JSON.stringify([...back, neared(), lens() / cam.dist > 1.5 * cam.first]));
"""
HOW_DRIVER = r"""
process.stdout.write(JSON.stringify([$("how").textContent]));
"""
VIEW_DRIVER = CANVAS + r"""
take(given.graph);
process.stdout.write(JSON.stringify(given.sizes.map(([wide, high]) => {
  cam = null; look(wide, high);
  const pairs = []; level && shown.forEach(p => p.t.waits.forEach(id => { const from = tasks.get(id).repo;
    if (from !== p.t.repo) pairs.push([from, p.t.repo]); }));
  if (given.turn) { turn3(...given.turn); zoom(given.near ?? 0.8); look(wide, high); }
  return { labels: labels.map(l => [l.id ?? null, l.name ?? null, ...l.box]), marks: shown.map(p => [p.t.id, p.t.repo, p.t.state, p.x, p.y, p.r]),
    islands: [...plan.isles.keys()].map(name => [name, outline(corners(name)).map(p => [p.x, p.y])]),
    clicked: shown.every(p => hit({ clientX: p.x, clientY: p.y }) === p.t.id),
    routes: pairs.map(([a, b], lane) => [a, b, route(a, b, lane).map(flat).map(p => [p.x, p.y])]) };
})));
"""
COLOUR_DRIVER = CANVAS + r"""
take(given); off.clear(); sieve(); look(1580, 880); const near = inked.map(([text]) => text).filter(text => /^(задач|[▸●⊘☑◎]) \d/.test(text)), first = [...inked];
zoom(2.2); look(1580, 880); const far = [...inked];
const find = (node, cls) => [...node.className === cls ? [node.textContent.trim()] : [], ...(node.kids || []).flatMap(kid => kid.kids ? find(kid, cls) : [])];
process.stdout.write(JSON.stringify([near, Object.entries(TASKS).map(([state, [sign, cls, word, , means]], n) => { pick([...tasks.values()].find(t => t.state === state).id);
  const b = $("states").kids[n];
  return { state, sign, word, colour: `var(--${cls})`, chip: [b.textContent, b.kids[0].className === cls, b.attrs["aria-description"].startsWith(means)],
    named: [titled(TASKS[state])[3], [...tasks.values()].filter(t => t.state === state).length], card: find($("card"), cls), counts: far.filter(([text]) => text && text.startsWith(`${sign} `) && !text.includes("#")).map(([, colour]) => colour),
    marks: first.flatMap(([text], i) => text === sign ? [first[i - 1][1] === "var(--bg)" ? first[i][1] : first[i - 1][1]] : []) }; })]));
"""
FILTER_DRIVER = CANVAS + r"""
take(given); look(1580, 880);
const seen = {}, note = name => { seen[name] = [[...off].sort(), [...gone].sort(), only, chain, picked]; }, dial = (row, text) => $(row).kids.find(kid => kid.textContent.includes(text));
const click = (row, text, more = {}) => dial(row, text).onclick(more), told = () => [$("reset").hidden, $("hid").textContent];
note("first"); seen.untouched = told(); click("states", "Ждут задач", { ctrlKey: true }); note("alone"); seen.sifted = told(); click("states", "Ждут задач", { shiftKey: true }); note("again");
seen.pressed = $("states").kids.map(kid => kid.attrs["aria-pressed"]); click("states", "Готовы"); seen.let = dial("states", "Готовы").attrs["aria-pressed"];
click("islands", "shed"); note("one"); click("islands", "shop"); note("bare");
$("reset").onclick(); note("reset"); seen.returned = told();
pick("shop#1"); note("chosen"); click("states", "Готовы"); note("hidden"); look(1580, 880); seen.faint = strength(undefined) < 1 && labels.some(l => l.id);
pick("shop#1"); note("sought"); chain = "shop#1"; sieve(); pick("shed#1"); note("beyond");
process.stdout.write(JSON.stringify(seen));
"""
SEATS_DRIVER = CANVAS + r"""
const seen = {}, note = name => { const all = outline([...plan.isles.keys()].flatMap(corners)); seen[name] = [JSON.stringify([...rooms.get("shop").at]), cam.still && all.every(p => p.y >= 0 && p.y <= size[1])]; };
take(given[0]); look(1580, 880); take(given[1]); look(1580, 880); note("refreshed");
look(1580, 500); note("lower"); $("flat").onclick(); look(1580, 500); note("flat"); $("flat").onclick();
innerHeight = 600; look(1580, 500); note("resized");
process.stdout.write(JSON.stringify(seen));
"""
LATE_DRIVER = CANVAS + r"""
const seen = []; for (const all of given) { take(all); look(1580, 880); seen.push([badges.length, inked.map(([text]) => text).filter(text => /^(⇡|⚠)/.test(text ?? "")), [...rooms.get("shop").at]]); }
process.stdout.write(JSON.stringify(seen));
"""
EDGE_DRIVER = CANVAS + r"""
const edges = [], stamps = pen.stroke; let closed = false;
Object.assign(pen, { beginPath: () => { closed = false; }, closePath: () => { closed = true; }, stroke: path => { if (path) stamps(path); else if (closed) edges.push(pen.strokeStyle); } });
process.stdout.write(JSON.stringify(given.map(all => { take(all); edges.length = 0; look(1580, 880);
  const by = Object.fromEntries([...plan.isles.keys()].filter(name => outline(corners(name))).map((name, at) => [name, edges[at]]));
  return { edges: [by.shop, by.shed], marks: inked.filter(([text]) => text?.startsWith("⚠")), name: inked.find(([text]) => text === "shop")[1] }; })));
"""
KEPT_DRIVER = CANVAS + r"""
// A wheel turned before the tasks have come does not spoil the first view of them.
take({ repos: [], nodes: [] }); look(1580, 880); space.onwheel({ preventDefault() {}, deltaY: 100, clientX: 5, clientY: 5 });
take(given); look(1580, 880); if (!cam.still) throw new Error("the first view is not fitted"); const first = [level, cam.pitch > 0, $("how").hidden];
$("flat").onclick(); $("help").onclick(); look(1580, 880);
const yaw = cam.yaw; turn3(1, 0);
process.stdout.write(JSON.stringify([first, [level, cam.pitch, cam.yaw === yaw], (write(), kept.viewer), kept.flat, $("foot").textContent, [...plan.isles.keys()]]));
"""
HOLD_DRIVER = CANVAS + r"""
const seen = {}; let dash = [], start = null, curves = [];
const closest = (x, y) => [...shown].sort((a, b) => Math.hypot(a.x - x, a.y - y) - Math.hypot(b.x - x, b.y - y))[0].t.id;
Object.assign(pen, { setLineDash: next => { dash = next; }, moveTo: (x, y) => { start = [x, y]; },
  quadraticCurveTo: (mx, my, x, y) => { curves.push([closest(...start), closest(x, y), dash.length > 0, pen.strokeStyle]); } });
for (const [name, all] of Object.entries(given)) {
  take(all); curves = []; pick(null); look(1580, 880); const lines = curves;
  curves = []; pick("shop#1"); look(1580, 880); const lit = curves; const bands = Object.fromEntries([...rooms.get("shop").at].map(([id, o]) => [id, o.band]));
  seen[name] = { lines, lit, bands, cards: Object.fromEntries([...tasks.keys()].map(id => { pick(id); return [id, $("card").textContent]; })) };
}
const find = node => node.tag === "button" && node.textContent.startsWith("#1 ") ? node : (node.kids || []).map(find).find(Boolean);
take(given.held); pick("shop#2"); find($("card")).onclick(); seen.chose = picked; seen.signs = $("how").textContent;
process.stdout.write(JSON.stringify(seen));
"""
SYNC_DRIVER = CANVAS + r"""
let squares = 0; pen.rect = () => { squares++; };
const seen = {}, at = (x, y) => { space.setPointerCapture = () => {}; space.onpointerdown({ button: 0, clientX: x, clientY: y, pointerId: 1 }); space.onpointerup({ clientX: x, clientY: y }); };
const dial = text => $("states").kids.find(kid => kid.textContent.includes(text)), names = () => [...tasks.values()].filter(listedNow).map(t => t.id);
take(given); look(1580, 880);
seen.squares = squares; seen.text = inked.map(([text]) => text).filter(Boolean); seen.signs = $("how").textContent; seen.bare = $("foot").textContent;
const box = badges[0].box; at((box[0] + box[2]) / 2, (box[1] + box[3]) / 2); seen.list = $("card").textContent; seen.links = $("card").toString();
pick("shop#90"); seen.card = $("card").textContent;
const press = dial("Синхронизации"); seen.first = [press.textContent, press.attrs["aria-pressed"], press.attrs["aria-description"], names()];
press.onclick({}); seen.hidden = [names(), picked];
pick("shop#90"); seen.sought = names(); synced = false; $("reset").onclick(); seen.reset = names();
process.stdout.write(JSON.stringify(seen));
"""
CARD_DRIVER = r"""
globalThis.Option = class extends Node { constructor() { super("option"); } };
take(given); const text = id => { pick(id); return $("card").textContent; };
const cards = Object.fromEntries([...tasks.keys()].map(id => [id, text(id)]));
// A card asked for a task the filters hid, which let it through.
$("reset").onclick();
const ids = () => [...tasks.values()].filter(listedNow).map(t => t.id), all = ids();
off.delete("tracking"); const tracking = ids(); off.add("tracking");
only = true; const fresh = ids(); only = false; chain = "shop#2"; const chained = ids(); chain = null;
gone.add("shed"); const shop = ids(); gone.clear();
process.stdout.write(JSON.stringify({ cards, all, tracking, fresh, chained, shop }));
"""


# A hundred tasks in seven repositories: how many of each state every one holds, in the order they are numbered.
CROWD = {
    "alpha": "work:1 ready:3 waits:2 owner:1 paused:4 tracking:3",
    "bravo-backend": "work:2 ready:6 owner:2 paused:14 tracking:2",
    "charlie-frontend": "error:1 waits:2 conductor:1 paused:11",
    "delta": "work:1 waits:2 paused:1 tracking:1",
    "echo-warehouse-backend": "work:2 error:1 ready:4 owner:2 waits:8 date:2 files:1 main:1 unplaced:1 answered:1 paused:3",
    "foxtrot": "ready:1 waits:9 paused:2",
    "golf": "ready:1 paused:1"}


# A waiting task of these repositories waits on one a little before it, and these wait across repositories.
CHAINS = ("alpha", "echo-warehouse-backend", "foxtrot")
ACROSS = {
    "foxtrot#103": "echo-warehouse-backend#110",
    "foxtrot#107": "echo-warehouse-backend#113",
    "alpha#106": "bravo-backend#104",
    "charlie-frontend#102": "alpha#103",
    "delta#103": "echo-warehouse-backend#108",
    "echo-warehouse-backend#120": "golf#101"}
TITLE = "Keep the reservation of a parcel while its delivery slot is being moved to another courier"


def crowd():
    waits, more = {}, {}
    for name, held in CROWD.items():
        states = [state for each in held.split() for state in [each.split(":")[0]] * int(each.split(":")[1])]
        for n, state in enumerate(states, 101):
            key = f"{name}#{n}"
            waits[key] = [f"{name}#{n - 1 - n % 3}"] if name in CHAINS and state == "waits" else []
            waits[key] += [ACROSS[key]] if key in ACROSS else []
            more[key] = {
                **({"state": "waits", "part": state} if state in task_graph.WAITING.values() else {"state": state}),
                "title": f"{TITLE[n % 7 * 5:]} {n}",
                "new": state in ("ready", "waits", "owner") and n % 3 > 0}
    return sent(waits, tuple(CROWD), **more)


class GraphPageTests(ScriptCase):
    graph = staticmethod(sent)

    def test_a_task_stays_where_it_stands_while_it_can(self):
        first = self.graph({"shop#1": [], "shop#2": ["shop#1"], "shop#3": ["shop#2"], "shop#4": []})
        # One is paused, so its wait is gone from the list; one closed; one is new; and one now waits on a lower task.
        second = self.graph(
            {"shop#2": [], "shop#3": ["shop#2"], "shop#4": ["shop#3"], "shop#5": []},
            **{"shop#2": {"state": "paused"}})
        before, after, again = self.drive(PLACE_DRIVER, [first, second, second])
        self.assertEqual([0, 1, 2, -2], [before[f"shop#{n}"][0] for n in (1, 2, 3, 4)])
        self.assertEqual(
            [before["shop#2"], before["shop#3"], 3],
            [after["shop#2"], after["shop#3"], after["shop#4"][0]])
        self.assertEqual(["shop#2", "shop#3", "shop#4", "shop#5"], sorted(after))
        self.assertEqual(after, again)
        for places in (before, after):
            self.assertEqual(len(places), len({tuple(place) for place in places.values()}))

    def test_the_first_view_of_a_hundred_tasks_has_nothing_over_anything(self):
        graph = crowd()
        self.assertEqual((100, 7), (len(graph["nodes"]), len(graph["repos"])))
        # What a 1920x1080 and a 3840x2160 window leave the scene beside the card, the filters and the legend.
        sizes = [[1580, 855], [3500, 2010]]
        for flat in (False, True):
            for size, view in zip(sizes, self.drive(VIEW_DRIVER, {"graph": graph, "sizes": sizes, "flat": flat})):
                with self.subTest(flat=flat, size=size):
                    self.clear(view, size)

    def test_a_turned_view_leaves_out_a_label_that_would_lie_on_something(self):
        for view in self.drive(VIEW_DRIVER, {"graph": crowd(), "sizes": [[1580, 855]], "turn": [0.7, -0.35]}):
            named = [(task, box) for task, _, *box in view["labels"] if task]
            marks = [(None, [x - r, y - r, x + r, y + r]) for *_, x, y, r in view["marks"]]
            self.assertGreater(len(named), 5)
            self.assertEqual(
                [],
                [(a, b) for n, (a, one) in enumerate(named) for b, other in marks + named[:n]
                 if not self.apart(one, other)])

    def test_every_task_is_named_once_the_view_is_near(self):
        view, = self.drive(VIEW_DRIVER, {"graph": crowd(), "sizes": [[1580, 855]], "turn": [0, 0], "near": 0.3})
        self.assertEqual({key for key, *_ in view["marks"]}, {task for task, *_ in view["labels"] if task})

    def test_a_tie_between_far_shelves_goes_round_the_islands_between(self):
        view, = self.drive(VIEW_DRIVER, {"graph": crowd(), "sizes": [[560, 2400]], "flat": True})
        self.assertGreater(len({round(min(y for _, y in shape)) for _, shape in view["islands"]}), 3)
        self.led_round(view)

    @staticmethod
    def apart(a, b):
        return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]

    def led_round(self, view):
        shapes = dict(view["islands"])
        for start, end, way in view["routes"]:
            for (ax, ay), (bx, by) in zip(way, way[1:]):
                for step in range(1, 20):
                    at = ax + (bx - ax) * step / 20, ay + (by - ay) * step / 20
                    self.assertEqual(
                        [],
                        [name for name, shape in shapes.items() if self.within(shape, *at, -1)],
                        (start, end))

    def clear(self, view, size):
        named = [(task or name, box) for task, name, *box in view["labels"]]
        marks = [(key, [x - r, y - r, x + r, y + r]) for key, _, _, x, y, r in view["marks"]]
        things = named + [(f"mark {key}", box) for key, box in marks]
        self.assertEqual(
            [],
            [(a, b) for n, (a, one) in enumerate(things) for b, other in things[:n] if not self.apart(one, other)])
        self.assertTrue(view["clicked"])
        loud = {key for key, _, state, *_ in view["marks"] if state in ("work", "error", "owner", "ready")}
        self.assertEqual(loud | set(CROWD), {key for key, _ in named})
        self.assertEqual(
            sum(state != "tracking" for states in CROWD.values() for each in states.split()
                for state in [each.split(":")[0]] * int(each.split(":")[1])),
            len(marks))
        shapes = dict(view["islands"])
        for name, shape in shapes.items():
            held = [box for key, box in things if key.removeprefix("mark ").split("#")[0] == name]
            for left, top, right, bottom in held:
                for x, y in ((left, top), (right, top), (left, bottom), (right, bottom)):
                    self.assertTrue(self.within(shape, x, y), (name, x, y))
            # The strip at the right is the camera's buttons'.
            self.assertTrue(all(0 <= x <= size[0] - 40 and 0 <= y <= size[1] for x, y in shape), name)
            for other in shapes.keys() - {name}:
                self.assertTrue(self.parted(shape, shapes[other]), (name, other))
        spread = [max(at[n] for shape in shapes.values() for at in shape) - min(at[n] for shape in shapes.values() for at in shape) for n in (
            0,
            1)]
        self.assertGreater(max(spread[0] / size[0], spread[1] / size[1]), 0.95)
        self.led_round(view)

    @staticmethod
    def sides(shape):
        return list(zip(shape, [*shape[1:], shape[0]]))

    def within(self, shape, x, y, slack=0.5):
        """Whether the point is inside the convex outline, or out of it by no more than `slack`."""
        def out(a, b):
            long = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 or 1
            return ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / long
        found = [out(a, b) for a, b in self.sides(shape)]
        return min(found) >= -slack or max(found) <= slack

    def parted(self, one, other):
        """Whether some side of either convex outline has the other wholly beyond it."""
        for shape, far in ((one, other), (other, one)):
            for (ax, ay), (bx, by) in self.sides(shape):
                def side(at):
                    return (bx - ax) * (at[1] - ay) - (by - ay) * (at[0] - ax)
                own = max((side(at) for at in shape), key=abs)
                if own and all(side(at) * own < 0 for at in far):
                    return True
        return False

    def test_neither_a_scene_of_another_height_nor_the_flat_view_moves_a_task(self):
        full, less = (self.graph({f"shop#{n}": [] for n in range(first, 9)}) for first in (1, 2))
        seen = self.drive(SEATS_DRIVER, [full, less])
        self.assertEqual([seen["refreshed"]] * 2, [seen["lower"], seen["flat"]])
        # A task has closed, so a new window lays the rest out where they would not stand yet.
        self.assertNotEqual(seen["refreshed"][0], seen["resized"][0])
        self.assertEqual([True] * 4, [fitted for _, fitted in seen.values()])

    def test_a_state_has_one_colour_and_one_sign_everywhere(self):
        near, states = self.drive(COLOUR_DRIVER, crowd())
        # Where the tasks can be read an island says how many it has, and nothing by state.
        self.assertEqual(
            sorted(f"задач {sum(int(each.split(':')[1]) for each in held.split())}" for held in CROWD.values()),
            sorted(near))
        for shown in states:
            with self.subTest(shown["state"]):
                told, colour = f"{shown['sign']} {shown['word']}", shown["colour"]
                name, count = shown["named"]
                self.assertEqual([f"{shown['sign']} {name} {count}", True, True], shown["chip"])
                self.assertIn(told, shown["card"])
                self.assertEqual({colour}, set(shown["marks"]))
                # A far island says what can start, what is in work and what is tracked by the signs of the marks.
                self.assertEqual(
                    {colour} if shown["state"] in ("ready", "work", "tracking") else set(),
                    set(shown["counts"]))

    def test_the_filters_are_set_one_by_one_alone_and_back(self):
        graph = self.graph({"shop#1": [], "shop#2": ["shop#1"], "shed#1": []}, **{"shop#2": {"state": "waits"}})
        seen = self.drive(FILTER_DRIVER, graph)
        waits = {*task_graph.WAITING.values(), "tasks"}
        states = sorted({*task_graph.STATES.values(), "work", "error"} - {"waits"} | waits)
        opened = [["tracking"], [], False, None, None]
        rest = [state for state in states if state != "tasks"]
        self.assertEqual(
            [opened, [rest, *opened[1:]], [[], *opened[1:]]],
            [seen[name] for name in ("first", "alone", "again")])
        self.assertEqual([*["true"] * 14, "false"], seen["pressed"])
        self.assertEqual("false", seen["let"])
        # The way back is there only while there is something to go back from, and says how much is hidden.
        self.assertEqual(
            [[True, ""], [False, "скрыто 2 из 3"], [True, ""]],
            [seen[name] for name in ("untouched", "sifted", "returned")])
        self.assertEqual([["shed"], ["shed", "shop"], opened], [seen["one"][1], seen["bare"][1], seen["reset"]])

    def test_a_filter_that_hides_the_chosen_task_lets_it_go(self):
        graph = self.graph({"shop#1": [], "shop#2": ["shop#1"], "shed#1": []}, **{"shed#1": {"state": "owner"}})
        seen = self.drive(FILTER_DRIVER, graph)
        self.assertEqual(["shop#1", None, True], [seen["chosen"][4], seen["hidden"][4], seen["faint"]])
        # One the search or a card names is shown, whatever hides it.
        self.assertEqual(
            [[["tracking"], [], False, None, "shop#1"], [["tracking"], [], False, None, "shed#1"]],
            [seen["sought"], seen["beyond"]])

    def test_the_flat_view_and_the_open_help_are_kept_and_an_empty_island_is_a_line(self):
        graph = self.graph({"shop#1": []})
        first, flat, kept, old, bare, islands = self.drive(KEPT_DRIVER, graph)
        kept = json.loads(kept)
        self.assertEqual([[False, True, True], [True, 0, True], True, True], [first, flat, kept["flat"], kept["help"]])
        # The key of its own this had before there was one record goes into it.
        self.assertIsNone(old)
        self.assertEqual(["shed: открытых задач нет", ["shop"]], [bare, islands])
        graph["repos"][1]["unread"] = "HTTP 502"
        self.assertEqual("shed: открытых задач нетshed: ⚠ PR не прочитаны", self.drive(KEPT_DRIVER, graph)[4])
        self.assertTrue(self.drive(KEPT_DRIVER, {**graph, "flat": True})[0][0])

    def test_the_camera_turns_moves_and_zooms_to_the_pointer(self):
        shown = self.drive(CAMERA_DRIVER, self.graph({"shop#1": [], "shop#2": ["shop#1"], "shed#1": []}))
        self.assertEqual(
            {
                "inside": True,
                "zoomed": True,
                "clicked": "shop#1",
                "turned": True,
                "kept": "shop#1",
                "moved": True,
                "same": True,
                "cleared": None,
                "whole": True,
                "lies": True},
            shown)

    def test_a_moved_view_keeps_the_graph_in_the_window_as_the_backlog_and_the_window_change(self):
        # Islands grow, shrink, come and go, so the shelves are packed anew at each step.
        steps = [self.graph(
            {f"{name}#{n}": [] for k, name in enumerate(("shop", "shed", "yard", "barn"))
             for n in range(1, 2 + (step * (7 + 4 * k) + 5 * k) % 23) if (step + k) % 5},
            ("shop", "shed", "yard", "barn"))
                 for step in range(21)]
        for flat in (False, True):
            for act in ("out", "in", "shoved") if flat else ("turned", "out", "in", "shoved", "turned and shoved"):
                with self.subTest(flat=flat, act=act):
                    seen = self.drive(STAY_DRIVER, {"steps": steps, "act": act, "flat": flat})
                    self.assertEqual((23, True), (len(seen), all(kept for _, kept in seen)))
                    self.assertGreaterEqual(min(part for part, _ in seen[1:]), 1 if act in ("turned", "out") else 0.75)

    def test_a_view_brought_near_stays_over_its_island_in_a_window_of_another_size(self):
        few, many = (self.graph({"shed#1": [], **{f"shop#{n}": [] for n in range(1, last)}}) for last in (3, 90))
        self.assertEqual([[5, 3], [5, 3]], self.drive(NEAR_DRIVER, [few, many]))

    def test_a_view_brought_back_from_afar_is_not_near_once_it_fills_the_window(self):
        few, more = (self.graph({"shed#1": [], **{f"shop#{n}": [] for n in range(1, last)}}) for last in (30, 34))
        self.assertEqual([True, True, False, False], self.drive(BACK_DRIVER, [few, more]))

    def test_what_a_drag_does_stays_in_sight_while_a_task_is_chosen(self):
        page = whole()
        self.assertLess(page.index('<div id="scene">'), page.index('<div id="how"'))
        self.assertLess(page.index('<div id="how"'), page.index('<aside id="card"'))
        self.assertEqual(["двигает", "вращает"], re.findall("двигает|вращает", self.drive(HOW_DRIVER, {})[0]))
        self.assertEqual(["двигает"], re.findall("двигает|вращает", self.drive(HOW_DRIVER, {"flat": True})[0]))

    def test_an_island_that_outgrows_its_room_leaves_the_camera_over_the_same_one(self):
        few, many = (self.graph({"shed#1": [], **{f"shop#{n}": [] for n in range(1, last)}}) for last in (3, 90))
        self.assertEqual([True, 5, 3, 1, 321], self.drive(GROW_DRIVER, [few, many]))

    def test_one_unread_list_loses_neither_the_choice_nor_the_places(self):
        full = self.graph({"shop#1": [], "shop#2": ["shop#1"], "shed#1": []})
        gone, blind = self.graph({"shed#1": []}), self.graph({"shed#1": []})
        blind["repos"][0]["error"] = "список задач не читается"
        first, unread, again, closed = self.drive(BLINK_DRIVER, [full, blind, full, gone])
        self.assertEqual("shop#2", first[0])
        self.assertEqual([first, first], [unread, again])
        self.assertEqual([None, None, None], closed)
        # A sync that comes while the list is unread has no place among those kept, and is given one.
        late = self.graph({"shop#2": [], "shed#1": []}, **{"shop#2": {"sync": True}})
        late["repos"][0]["error"] = "список задач не читается"
        self.assertIsNotNone(self.drive(BLINK_DRIVER, [self.graph({"shop#1": []}), late])[1][2])

    def test_the_card_names_both_ends_of_a_tie(self):
        graph = self.graph(
            {"shop#1": [], "shop#2": ["shop#1"], "shed#1": ["shop#2"], "shop#3": [], "shop#4": ["shop#4"]},
            **{
                "shop#3": {"state": "tracking"},
                "shed#1": {"new": True, "state": "waits", "why": "ждёт own/shop#2"},
                "shop#2": {"state": "error", "reason": "CI is red"}})
        shown = self.drive(CARD_DRIVER, graph)
        cards = shown["cards"]
        self.assertIn("Держитshed#1 title shed#1", cards["shop#2"])
        self.assertIn("Ждётshop#2 title shop#2", cards["shed#1"])
        self.assertIn("Новая", cards["shed#1"])
        self.assertIn("✗ остановленаCI is red", cards["shop#2"])
        self.assertIn("Зависят от неё: 2 — уровень 1: 1, уровень 2: 1", cards["shop#1"])
        self.assertIn("ждёт саму себя", cards["shop#4"])
        everything = {"shop#1", "shop#2", "shop#4", "shed#1"}
        self.assertEqual(
            [everything, everything | {"shop#3"}, {"shed#1"}, everything - {"shop#4"}, everything - {"shed#1"}],
            [set(shown[k]) for k in ("all", "tracking", "fresh", "chained", "shop")])

    def test_the_card_of_a_task_in_work_says_what_its_group_is_at_with_no_process(self):
        states = ("closing", "lost")
        graph = self.graph(
            {f"shop#{n}": [] for n, _ in enumerate(states, 1)},
            **{f"shop#{n}": {"state": "work", "at": {"state": state, "since": None}} for n, state in enumerate(
                states,
                1)})
        cards = self.drive(CARD_DRIVER, graph)["cards"]
        self.assertIn("● в работе● завершает: проверяет слияние", cards["shop#1"])
        self.assertIn("● в работе✗ процесс не найден", cards["shop#2"])

    def test_a_task_held_by_a_group_has_a_line_of_its_own_until_the_group_ends(self):
        ties = {"shop#1": [], "shop#2": [], "shop#3": ["shop#1"]}
        held = {"state": "waits", "why": "держит L17: 4 общих файла или больше", "held": ["shop#1"]}
        # The second holder is one the list has lost since `wake` judged it.
        more = {"shop#1": {"state": "work"}, "shop#3": {"state": "waits"}}
        seen = self.drive(
            HOLD_DRIVER,
            {
                "held": self.graph(ties, **more, **{"shop#2": {**held, "held": ["shop#1", "shop#9"]}}),
                "ended": self.graph(ties, **more, **{"shop#2": {"held": []}}),
                "old": self.graph(ties, **more)})
        chain, hold = ["shop#1", "shop#3", False], ["shop#1", "shop#2", True]
        self.assertEqual([[*chain, "var(--dim)"], [*hold, "var(--dim)"]], seen["held"]["lines"])
        self.assertEqual([[*chain, "var(--text)"], [*hold, "var(--text)"]], seen["held"]["lit"])
        for name in ("ended", "old"):
            self.assertEqual([[*chain, "var(--dim)"]], seen[name]["lines"], name)
            self.assertNotRegex("".join(seen[name]["cards"].values()), "групп[аы]", name)
        # It is no dependency: the held task stays among those tied to none, and counts in no chain.
        self.assertEqual({"shop#1": 0, "shop#3": 1}, {k: v for k, v in seen["held"]["bands"].items() if k != "shop#2"})
        self.assertLess(seen["held"]["bands"]["shop#2"], 0)
        cards = seen["held"]["cards"]
        self.assertIn("держит L17: 4 общих файла или больше", cards["shop#2"])
        self.assertIn("Её держит группа задач#1 title shop#1", cards["shop#2"])
        self.assertIn("Ждут, пока закончит её группа#2 title shop#2", cards["shop#1"])
        self.assertIn("Зависят от неё: 1 ", cards["shop#1"])
        self.assertEqual("shop#1", seen["chose"])
        self.assertIn("не раньше, чем эта группа закончит", seen["signs"])

    def test_a_sync_is_square_and_dependabots_pull_requests_are_a_number_with_a_list(self):
        graph = self.graph(
            {"shop#7": [], "shop#90": ["shop#7"], "shed#1": []},
            **{"shop#90": {
                "sync": True,
                "state": "waits",
                "note": "Приносит коммит harness abc1234",
                "url": "https://github.com/own/shop/pull/90"}})
        graph["repos"][0].update(bumps=[{
            "number": n,
            "title": f"bump {n}",
            "url": f"https://github.com/own/shop/pull/{n}",
            "issue": issue,
            "work": issue == 7} for n, issue in ((30, 7), (31, None))])
        graph["repos"][1]["unread"] = "HTTP 502"
        seen = self.drive(SYNC_DRIVER, graph)
        self.assertIn("■ 1", seen["text"])
        # The other marks are round.
        self.assertEqual(1, seen["squares"])
        self.assertIn("⇡ 2", seen["text"])
        self.assertIn("⚠ PR не прочитаны", seen["text"])
        # Why is for the sign of the data to say.
        self.assertNotIn("HTTP 502", seen["bare"])
        self.assertIn("⇡ — число над островом", seen["signs"])
        self.assertIn("#30 bump 30 ● в работе задача #7#31 bump 31", seen["list"])
        self.assertIn("<a https://github.com/own/shop/pull/31>", seen["links"])
        self.assertIn("Приносит коммит harness abc1234", seen["card"])
        self.assertIn("Pull request на GitHub", seen["card"])
        every = ["shop#7", "shop#90", "shed#1"]
        self.assertEqual(["■ Синхронизации 1", "true", every], [*seen["first"][:2], seen["first"][3]])
        self.assertIn("приносит новый harness", seen["first"][2])
        self.assertEqual([["shop#7", "shed#1"], None], seen["hidden"])
        self.assertEqual([every, every], [seen["sought"], seen["reset"]])

    def test_what_github_answers_after_the_first_view_has_room_over_its_island(self):
        first, late = (self.graph(
            {f"shop#{n}": [] for n in range(1, 6)},
            **{f"shop#{n}": {"state": state} for n, state in enumerate(("work", "error", "owner", "waits", "ready"), 1)})
                       for _ in range(2))
        late["repos"][0].update(
            unread="HTTP 502",
            bumps=[{"number": 30, "title": "bump", "url": "u", "issue": None, "work": False}])
        before, after = self.drive(LATE_DRIVER, [first, late])
        self.assertEqual([[0, []], [1, ["⇡ 1", "⚠ PR не прочитаны"]]], [before[:2], after[:2]])
        self.assertEqual(before[2], after[2])
        # They stand beside a task list that cannot be read, on the narrowest island too.
        told = ["⚠ список не прочитан", *after[1]]
        for few in (first, self.graph({"shop#1": []})):
            blind = {
                **late,
                "nodes": [],
                "repos": [{**late["repos"][0], "error": "список задач не читается"}, late["repos"][1]]}
            seated, unread = self.drive(LATE_DRIVER, [few, blind])
            self.assertEqual([1, told, seated[2]], unread)

    def test_an_island_is_red_for_its_main_or_a_failed_sync_and_for_nothing_unread(self):
        graph = lambda **state: self.graph(
            {"shop#1": [], "shop#90": [], "shed#1": []},
            **{"shop#90": {"sync": True, "state": "ready", **state}})
        plain, failed, red, unread, outside, rests = (graph() for _ in range(6))
        failed = graph(state="error")
        red["repos"][0]["red"] = [{"id": "shop#1", "title": "main is red", "url": None, "ready": 1}]
        unread["repos"][0].update(error="список задач не читается", unread="HTTP 502", outside=False)
        outside["repos"][0].update(error="список задач не читается", unread="HTTP 502", outside=True)
        # What a repository on pause is red for holds nothing that would start.
        rests["repos"][0].update(red=red["repos"][0]["red"], start={"place": "held", "say": "на паузе до 10.01"})
        line, bad, dim, wait = (f"var(--{name})" for name in ("line", "bad", "dim", "wait"))
        shown = self.drive(EDGE_DRIVER, [plain, failed, red, unread, outside, rests])
        self.assertEqual(
            [[line, line], [bad, line], [bad, line], [line, line], [line, line], [line, line]],
            [each["edges"] for each in shown])
        # An unread source is an amber mark at its island, and one outside the run is dim with its island's name.
        self.assertEqual(
            [
                [],
                [],
                [],
                [["⚠ список не прочитан", wait], ["⚠ PR не прочитаны", wait]],
                [["⚠ список не прочитан", dim], ["⚠ PR не прочитаны", dim]],
                []],
            [each["marks"] for each in shown])
        self.assertEqual(["var(--text)"] * 4 + [dim, "var(--text)"], [each["name"] for each in shown])

    def test_a_ready_task_no_running_night_takes_says_in_its_card_when_it_starts(self):
        graph = self.graph({"shop#1": [], "shed#2": ["shop#1"]}, **{"shed#2": {"state": "tasks"}})
        said = "на паузе по решению от 27.12"
        graph["repos"][0]["start"] = {"place": "held", "say": said}
        cards = self.drive(CARD_DRIVER, graph)["cards"]
        # Its own card, and its row in that of a task it is tied to; a task that is not ready has another reason.
        self.assertIn(f"▸ готова{said}", cards["shop#1"])
        self.assertIn(f"готова, {said}", cards["shed#2"])
        self.assertEqual(1, cards["shed#2"].count(said))

    def test_how_the_last_night_ended_is_a_line_of_the_card_and_not_its_state(self):
        told = "Последняя ночь: часть сделана: сервер; осталось: страница"
        cards = self.drive(CARD_DRIVER, self.graph({"shop#1": [], "shop#2": []}, **{"shop#1": {"last": told}}))["cards"]
        self.assertIn("▸ готова", cards["shop#1"])
        self.assertIn(told, cards["shop#1"])
        self.assertNotIn("Последняя ночь", cards["shop#2"])


if __name__ == "__main__":
    unittest.main()
