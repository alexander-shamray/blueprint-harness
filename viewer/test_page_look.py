import itertools
import json
import re
import unittest

from viewer import task_graph
from viewer.cases import scripts
from viewer.whole_page import whole


def rules(page):
    """The page's style sheet as [selector, declarations], a rule inside an at-rule like any other, without comments and the
    strings it writes on the page."""
    sheet = re.search(r"<style[^>]*>(.*?)</style>", page, re.S)[1]
    sheet = re.sub(
        r"/\*.*?\*/",
        "",
        re.sub(r'(=?)"[^"]*"', lambda each: each[0] if each[1] else '""', sheet),
        flags=re.S)
    return [[
        selector.strip(),
        [[part.strip() for part in each.split(":", 1)] for each in body.split(";") if each.strip()]]
            for selector, body in re.findall(r"([^{};]*)\{([^{}]*)\}", sheet)]


SKINS = ("graphite", "midnight", "paper", "contrast")


SKIN = re.compile(r'\[data-skin="(\w+)"\]')
# Where a token may be declared: a skin's block, and the density's.
OWNERS = (
    ":root",
    ":root, [data-skin]",
    ':root[data-density="tight"]',
    *(f'[data-skin="{skin}"]' for skin in SKINS[1:]))


def tokens(page, skin="graphite"):
    """What each token is under `skin`, in the density a new page has."""
    worn = (":root", ":root, [data-skin]", f'[data-skin="{skin}"]')
    return {name: value for selector, body in rules(page) if selector in worn for name, value in body if name.startswith("--")}


def colours(page, skin="graphite"):
    """The tokens of `skin` that are a colour, or another token that is one: [light, dark] by the name."""
    held, found = tokens(page, skin), {}
    for name, value in held.items():
        while alias := re.fullmatch(r"var\((--[\w-]+)\)", value):
            value = held[alias[1]]
        if both := re.fullmatch(r"light-dark\((#\w+), (#\w+)\)", value):
            found[name[2:]] = list(both.groups())
    return found


# The words a declaration that can hold a colour has besides; any other may be the name of one.
PLAIN = {
    "none",
    "solid",
    "dashed",
    "inset",
    "transparent",
    "currentColor",
    "inherit",
    "collapse",
    "repeating-linear-gradient",
    "underline",
    "line-through"}


def own_looks(page):
    """Each declaration outside the blocks of tokens with a colour, a radius or a duration of its own, or a token nothing declares."""
    held, found = tokens(page), []
    for selector, body in rules(page):
        for name, value in body:
            bare = re.sub(r"var\(--[\w-]+\)", "", value)
            words = re.findall(r"(?<![\w.-])[A-Za-z][\w-]*", bare)
            wrong = [each for each in re.findall(r"var\((--[\w-]+)", value) if each not in held and each != "--side"]
            if selector not in OWNERS:
                wrong += re.findall(
                    r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|(?:ok)?(?:lab|lch)|color|color-mix|light-dark)\(",
                    bare)
                wrong += re.findall(r"(?<![\w-])[\d.]+m?s\b", bare)
                if name.startswith("--"):
                    wrong.append(name)
                if re.search(r"color|background|border|outline|shadow|fill|stroke|decoration", name) and name != "color-scheme" and not re.search(
                    "radius|stroke-line",
                    name
                ):
                    wrong += set(words) - PLAIN
                if "radius" in name:
                    wrong += [each for each in value.split() if each != "0" and not re.fullmatch(
                        r"var\(--round(-\w+)?\)",
                        each)]
            if wrong:
                found.append((selector, name, value))
    return found


def times(rows, parts):
    return [sum(a * b for a, b in zip(row, parts)) for row in rows]


def light(ink):
    ink = ink[1:] if len(ink) == 7 else "".join(2 * each for each in ink[1:])
    parts = [int(ink[n:n + 2], 16) / 255 for n in (0, 2, 4)]
    return [part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts]


def contrast(one, other):
    low, high = sorted(times([[0.2126, 0.7152, 0.0722]], light(ink))[0] for ink in (one, other))
    return (high + 0.05) / (low + 0.05)


class PageTests(unittest.TestCase):
    def test_no_rule_holds_a_colour_a_radius_or_a_duration_of_its_own(self):
        page = whole()
        self.assertGreater(len(rules(page)), 200)
        self.assertEqual([], own_looks(page))
        # Each of these is seen, in a rule by itself and inside an at-rule.
        for bad in (
            "color: #fff",
            "background: rgb(1 2 3)",
            "border: 1px solid red",
            "border-left-color: tomato",
            "color: light-dark(#fff, #000)",
            "box-shadow: 0 1px 2px black",
            "background: color-mix(in srgb, var(--line) 45%, transparent)",
            "border-radius: 4px",
            "border-radius: var(--round) 3px 0 0",
            "border-top-left-radius: 50%",
            "transition: opacity 150ms",
            "animation: turn .2s",
            "color: var(--nothing)",
            "--mine: 4px",
            "text-decoration: underline wavy red"
        ):
            for rule in (f"#a {{ {bad}; }}", f"@media (max-width: 9px) {{ b {{ margin: 0; }} #a {{ {bad} }} }}"):
                with self.subTest(rule):
                    self.assertEqual(
                        ["#a"],
                        [selector for selector, *_ in own_looks(page.replace("</style>", f"{rule}</style>"))])
        for good in (
            "border-radius: 0 var(--round-l)",
            "color: inherit",
            "transition: opacity var(--quick)",
            "border: 0"
        ):
            self.assertEqual([], own_looks(page.replace("</style>", f"#a {{ {good} }}</style>")), good)

    def test_the_graph_draws_in_the_tokens_alone(self):
        page = whole()
        script = scripts(page)

        def drawn(text):
            """What each assignment begins with, one that another goes on into left out for that other."""
            return re.findall(
                r"\b(?:fillStyle|strokeStyle|shadowColor)\s*=\s*+(?!g\.(?:fill|stroke)Style\s*=)(?=(.{4}))",
                text)

        self.assertGreater(len(drawn(script)), 15)
        self.assertEqual({"ink("}, set(drawn(script)))
        self.assertEqual(['"tom'], drawn('g.strokeStyle = g.fillStyle = "tomato";'))
        self.assertEqual([], re.findall(r"""["'`](?:#(?:[0-9a-fA-F]{3,4}){1,2}|rgba?\(.*?|hsla?\(.*?)["'`]""", script))
        read = re.search(r"function ink\(name\).*?\[(\"bg\".*?)\]", script, re.S)[1]
        self.assertLessEqual(set(json.loads(f"[{read}]")), set(colours(page)))

    def test_text_edges_and_signs_stand_out_on_every_surface_in_every_skin_and_both_themes(self):
        page = whole()
        surfaces, states = ("bg", "card", "over", "pick", "panel", "tile"), (
            "run",
            "ok",
            "bad",
            "wait",
            "own",
            "rest",
            "track")
        # A state is text on each of them: a chip under the pointer and the row of the chosen task are of the ground of what is picked.
        least = {
            4.5: [(ink, ground) for ink in ("text", "dim", "low", "medium", "high", "critical", *states) for ground in surfaces]
            + [("text", "hit")] + [("accent", ground) for ground in ("bg", "card", "over", "panel", "tile")],
            3: [(ink, ground) for ink in ("edge", "focus", "accent") for ground in surfaces]}
        for skin in SKINS:
            inks = colours(page, skin)
            for theme in (0, 1):
                for bound, pairs in least.items():
                    # Контраст is the skin for a reader who needs more of a text.
                    bound = 7 if skin == "contrast" and bound == 4.5 else bound
                    for ink, ground in pairs:
                        with self.subTest(skin=skin, ink=ink, ground=ground, theme=("light", "dark")[theme]):
                            self.assertGreaterEqual(contrast(inks[ink][theme], inks[ground][theme]), bound)
                # What is written on the accent, or on its state's colour in an open chip, is of the page's ground.
                for ink in ("accent", "run", "ok", "bad", "wait", "own"):
                    with self.subTest(skin=skin, on=ink, theme=("light", "dark")[theme]):
                        self.assertGreaterEqual(
                            contrast(inks["bg"][theme], inks[ink][theme]),
                            7 if skin == "contrast" else 4.5)

    def test_a_card_is_a_step_from_its_panel_and_the_panel_from_the_page(self):
        page = whole()
        for skin, theme in itertools.product(SKINS, (0, 1)):
            inks = colours(page, skin)
            with self.subTest(skin=skin, theme=("light", "dark")[theme]):
                self.assertGreaterEqual(contrast(inks["tile"][theme], inks["panel"][theme]), 1.15)
                # Контраст has an edge there, and black has nothing under it.
                if (skin, theme) != ("contrast", 1):
                    self.assertGreaterEqual(contrast(inks["panel"][theme], inks["bg"][theme]), 1.05)
                # In the light the card is the lightest, and in the dark each is lighter than the one under it.
                shades = [times([[0.2126, 0.7152, 0.0722]], light(inks[name][theme]))[0] for name in (
                    "panel",
                    "bg",
                    "tile")]
                self.assertGreater(shades[2], shades[0])
                self.assertGreaterEqual(shades[2], shades[1])
                self.assertEqual(bool(theme) and skin != "contrast", shades[0] > shades[1])

    def test_a_skin_is_a_block_of_tokens_and_nothing_else(self):
        page = whole()
        named = [(selector, body) for selector, body in rules(page) if SKIN.search(selector)]
        self.assertEqual([f'[data-skin="{skin}"]' for skin in SKINS[1:]], [selector for selector, _ in named])
        first = tokens(page)
        for selector, body in named:
            with self.subTest(selector):
                self.assertEqual([], [name for name, _ in body if name not in first])
                # The spaces are the density's, and the sizes and the times are the page's.
                self.assertEqual([], [name for name, _ in body if re.match(r"--(s\d|step|type|quick|slow)", name)])
        # The head, the menu and the sheet name the same ones, and the menu shows each beside its name.
        self.assertEqual(SKINS, tuple(json.loads(re.search(r'skin: (\[.*?\])', page)[1])))
        menu = re.search(r'<div id="theme".*?</header>', page, re.S)[0]
        self.assertEqual([*SKINS], re.findall(r'name="skin" value="(\w+)"', menu))
        self.assertEqual([*SKINS], re.findall(r'class="swatch" data-skin="(\w+)"', menu))

    def test_the_density_changes_the_step_of_the_spaces_alone(self):
        page = whole()
        self.assertEqual(
            [[':root[data-density="tight"]', [["--step", "3px"]]]],
            [each for each in rules(page) if "density" in each[0]])
        self.assertEqual("4px", tokens(page)["--step"])
        self.assertEqual(
            {"--s1", "--s2", "--s3", "--s4"},
            {name for name, value in tokens(page).items() if "--step" in value})

    def test_nothing_moves_for_a_reader_who_asked_for_no_movement(self):
        page = whole()
        sheet = re.sub(r"/\*.*?\*/", "", re.search(r"<style[^>]*>(.*?)</style>", page, re.S)[1], flags=re.S)
        moving = r"(?<![\w-])(?:animation|transition)[\w-]*\s*:|scroll-behavior"
        begin = sheet.index("@media (prefers-reduced-motion: no-preference) {")
        end, depth = sheet.index("{", begin) + 1, 1
        while depth:
            depth += {"{": 1, "}": -1}.get(sheet[end], 0)
            end += 1
        self.assertEqual([], re.findall(moving, sheet[:begin] + sheet[end:]))
        self.assertGreaterEqual(len(re.findall(moving, sheet[begin:end])), 2)
        # The script moves nothing by itself, and both times are short.
        self.assertNotRegex(scripts(page), r'\.animate\(|behavior: ?"smooth"')
        self.assertEqual(["150ms", "200ms"], [tokens(page)[name] for name in ("--quick", "--slow")])

    def test_every_sign_of_a_state_has_an_icon_drawn_in_the_page(self):
        page = whole()
        drawn = set(re.findall(r'"(.)": "M', re.search(r"const ICONS = \{(.*?)\};", page, re.S)[1]))
        # A table has a sign first, whatever it is a table of.
        signs = set(re.findall(r': \["([^"\w\s])", "', page))
        self.assertGreater(len(signs), 12)
        # A task nobody has given a severity has a dash for it, which is text.
        self.assertEqual({"—"}, signs - drawn)

    def test_log_text_never_becomes_markup(self):
        page = whole()
        for way in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(way, page)

    def test_every_dispatch_status_the_runs_hold_has_a_word(self):
        from dispatch_run import ACTIVE, CLOSED, HANDED
        page = whole()
        for status in {*ACTIVE, *CLOSED, *HANDED, "verified", "merged-claimed"}:
            self.assertRegex(page, rf'(\b{status}|"{status}"): \[', status)

    def test_every_state_of_a_task_has_a_mark_and_a_word_of_its_own(self):
        page = whole()
        table = re.search(r"const TASKS = \{(.*?)\};", page, re.S)[1]
        found = re.findall(r'(\w+): \["(.)", "(\w+)", "([^"]+)", "([^"]+)", "[^"]+"\]', table)
        waits = {*task_graph.WAITING.values(), "tasks"}
        self.assertEqual(
            {*task_graph.STATES.values(), "work", "error"} - {"waits"} | waits,
            {each[0] for each in found})
        for at in (1, 3, 4):
            self.assertEqual(len(found), len({each[at] for each in found}))
        # The page has these names here and nowhere else.
        rest = page.replace(table, "").lower()
        self.assertEqual(
            [],
            [name for each in found for name in each[3:] if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", rest)])
        # The server's YOURS and AT_CONDUCTOR are among these names, in the same words.
        self.assertLessEqual({task_graph.YOURS, task_graph.AT_CONDUCTOR}, {each[3] for each in found})
        self.assertRegex("она готова.", r"(?<!\w)готова(?!\w)")
        # What waits is told apart by its sign. It has the colour of the paused, and amber where somebody has to end the wait.
        hand, inks = {"conductor", "main"}, {each[0]: each[2] for each in found}
        self.assertEqual({"wait"}, {inks[state] for state in hand})
        self.assertEqual({"rest"}, {inks[state] for state in waits - hand | {"paused"}})
        others = [ink for state, ink in inks.items() if state not in waits | {"paused"}]
        self.assertEqual(len(others), len({*others} - {"wait", "rest"}))

    def test_the_colours_of_the_states_read_as_text_and_are_told_apart_by_a_colour_blind_reader(self):
        page = whole()
        table = re.search(r"const TASKS = \{(.*?)\};", page, re.S)[1]
        states = dict(re.findall(r'(\w+): \[".", "(\w+)"', table))

        # Machado's matrices for full protanopia and deuteranopia, and the distance in OKLab.
        sights = {
            "full": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            "protan": [
                [0.152286, 1.052583, -0.204868],
                [0.114503, 0.786281, 0.099216],
                [-0.003882, -0.048116, 1.051998]],
            "deutan": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.01182, 0.04294, 0.968881]]}

        def lab(ink, sight):
            seen = [min(1, max(0, part)) for part in times(sights[sight], light(ink))]
            cones = [part ** (1 / 3) for part in times(
                [
                    [0.4122214708, 0.5363325363, 0.0514459429],
                    [0.2119034982, 0.6806995451, 0.1073969566],
                    [0.0883024619, 0.2817188376, 0.6299787005]],
                seen)]
            return times(
                [
                    [0.2104542553, 0.793617785, -0.0040720468],
                    [1.9779984951, -2.428592205, 0.4505937099],
                    [0.0259040371, 0.7827717662, -0.808675766]],
                cones)
        self.assertEqual(13, len(states))
        for skin, theme in itertools.product(SKINS, (0, 1)):
            inks = colours(page, skin)
            for state, ink in states.items():
                for ground in ("bg", "card"):
                    self.assertGreaterEqual(
                        contrast(inks[ink][theme], inks[ground][theme]),
                        4.5,
                        (state, ground, skin, theme))
            # A chip is of the card's ground with an edge of its own, and pressed it is dim with the page's ground for ink.
            for ground in ("bg", "card"):
                self.assertGreaterEqual(contrast(inks["edge"][theme], inks[ground][theme]), 3, (ground, skin, theme))
                self.assertGreaterEqual(contrast(inks["dim"][theme], inks[ground][theme]), 4.5, (ground, skin, theme))
            # What recedes is hollow besides, so it is not among those only a colour would part, and the two in amber have one colour.
            loud = [state for state, ink in states.items() if ink not in ("rest", "track") and state != "main"]
            self.assertEqual(["work", "owner", "error", "conductor", "ready"], sorted(loud, key=[*states].index))
            for sight in sights:
                for n, one in enumerate(loud):
                    for other in loud[:n]:
                        far = 100 * sum((a - b) ** 2 for a, b in zip(*(lab(inks[states[each]][theme], sight) for each in (
                            one,
                            other)))) ** 0.5
                        self.assertGreaterEqual(far, 15 if sight == "full" else 8, (one, other, sight, skin, theme))
            # A severity reads as text, filled or not, and has the colour of no state.
            for grade in task_graph.SEVERITIES:
                self.assertNotIn(grade, states.values())
                for ground in ("bg", "card"):
                    self.assertGreaterEqual(
                        contrast(inks[grade][theme], inks[ground][theme]),
                        4.5,
                        (grade, ground, skin, theme))
                for state, ink in states.items():
                    far = 100 * sum((a - b) ** 2 for a, b in zip(
                        lab(inks[grade][theme], "full"),
                        lab(inks[ink][theme], "full"))) ** 0.5
                    self.assertGreaterEqual(far, 6, (grade, state, skin, theme))


if __name__ == "__main__":
    unittest.main()
