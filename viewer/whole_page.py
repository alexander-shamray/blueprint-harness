"""The page as one text, for the suites: `page.html` as the server fills it, with each module it names in its place.

The script is one classic script, in the order a browser runs the modules in, without the lines that join them. So a suite
reads a rule, or runs a function in Node, wherever it stands.
"""

import re

from viewer.run_viewer import HERE, paged

MODULES = re.compile(r'(?:<script type="module" nonce="NONCE" src="/page/[\w-]+\.js"></script>\n)+')
IMPORT = re.compile(r'^import \{[^{}]*\} from "\./([\w-]+)\.js";\n', re.M)
EXPORT = re.compile(r"^export \{[^{}]*\};\n?", re.M)


def part(name):
    return (HERE / "page" / name).read_text(encoding="utf-8")


def in_turn(names):
    """The modules in the order they run in: each after those it imports, but for one that is already waiting for it."""
    met, order = set(), []

    def visit(name):
        if name not in met:
            met.add(name)
            for other in IMPORT.findall(part(f"{name}.js")):
                visit(other)
            order.append(name)
    for name in names:
        visit(name)
    return order


def whole():
    page = paged("NONCE", "ANSWER-TOKEN")
    modules = MODULES.search(page)
    script = "".join(
        EXPORT.sub("", IMPORT.sub("", part(f"{name}.js")))
        for name in in_turn(re.findall(r"/page/([\w-]+)\.js", modules[0])))
    return "".join((
        page[:modules.start()],
        f'<script nonce="NONCE">\n{script}</script>\n',
        page[modules.end():]))
