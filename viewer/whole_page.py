"""The page as one text, for the suites: `page.html` with each part it names in its place.

Its style is one sheet, in the order of the cascade, and its script one classic script, in the order a browser runs the
modules in, without the lines that join them. So a suite reads a rule, or runs a function in Node, wherever it stands.
"""

import re

from viewer.run_viewer import HERE

SHEET = re.compile(r'(?:<link rel="stylesheet" nonce="NONCE" href="/page/[\w-]+\.css">\n)+')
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
    page = (HERE / "page.html").read_text(encoding="utf-8")
    sheet, modules = SHEET.search(page), MODULES.search(page)
    style = "".join(map(part, re.findall(r"/page/([\w-]+\.css)", sheet[0])))
    script = "".join(
        EXPORT.sub("", IMPORT.sub("", part(f"{name}.js")))
        for name in in_turn(re.findall(r"/page/([\w-]+)\.js", modules[0])))
    return "".join((
        page[:sheet.start()],
        f'<style nonce="NONCE">\n{style}</style>\n',
        page[sheet.end():modules.start()],
        f'<script nonce="NONCE">\n{script}</script>\n',
        page[modules.end():]))
