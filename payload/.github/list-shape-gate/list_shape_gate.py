#!/usr/bin/env python3
"""The shape of a list in C#, TypeScript and Python: on one line, or one element to a line.

docs/harness/list-shape.md owns the rule; `--fix` rewrites what is named. Exit 1 is a finding, 2 a refusal.
"""

import argparse
import difflib
import io
import json
import re
import subprocess
import sys
import tokenize
from bisect import bisect_right
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath

WIDTH_LIMIT = 120
CONFIG = ".github/list-shape-gate/config.json"
MANIFEST = ".harness/manifest.json"
# The code a tool writes in every .NET target; a target names its own beside these, under `except`.
GENERATED = re.compile(r"(?:^|/)Migrations/|\.(?:Designer|g)\.cs$")
LANGUAGES = {".cs": "cs", ".ts": "ts", ".mts": "ts", ".cts": "ts", ".py": "py"}
INDENT = {"cs": 4, "ts": 2, "py": 4}
MARKER = re.compile(r"\blist-shape: table\b")


class Unreadable(Exception):
    """A diff, a file or a config the gate cannot read, which refuses the run."""


@dataclass(frozen=True)
class Token:
    """One token at its place in the text; `kind` is word, number, string, comment, directive or punct."""

    kind: str
    start: int
    end: int
    text: str


# Reading C#

_SPACE = re.compile(r"\s+")
_WORD = re.compile(r"[@#]?[^\W\d][\w$]*|\$[\w$]*")
_NUMBER = re.compile(r"\d\w*(?:\.\d\w*)?")
_PUNCT = re.compile(r"=>|<=|>=|===?|!==?|&&|\|\||\?\?|\?\.|<<|::|->|\+\+|--|\.\.\.?|[^\w\s]")
_CS_BRANCH = re.compile(r"[ \t]*#[ \t]*(if|elif|else|endif)\b[^\n]*(?:\n|\Z)")


def _line_end(text, i):
    while i < len(text) and text[i] not in "\r\n":
        i += 1
    return i


def _lost(language, text, i, what):
    return Unreadable(f"{language} with {what} at line {text.count(chr(10), 0, i) + 1}")


def _cs_lex(text, i, out, hole=False):
    """The tokens from `i` to the end, or past the `}` that closes an interpolation's hole."""
    depth = nest = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        start, kind = i, "punct"
        if c == "#" and not text[text.rfind("\n", 0, i) + 1:i].strip():
            kind, i = "directive", _cs_directive(text, i)
        elif text.startswith("//", i):
            kind, i = "comment", _line_end(text, i)
        elif text.startswith("/*", i):
            close = text.find("*/", i + 2)
            if close < 0:
                raise _lost("C#", text, i, "an unclosed comment")
            kind, i = "comment", close + 2
        elif c == "'":
            kind, i = "string", _cs_char(text, i)
        elif c in "$@\"" and (end := _cs_string(text, i)):
            kind, i = "string", end
        elif match := _WORD.match(text, i):
            kind, i = "word", match.end()
        elif match := _NUMBER.match(text, i):
            kind, i = "number", match.end()
        else:
            if hole and c == "}" and depth == 0:
                return i + 1
            if hole and c == ":" and depth == 0 and nest <= 0 and not text.startswith("::", i):
                # A hole's own colon opens its format, which is literal text up to the brace that closes the hole.
                close = text.find("}", i)
                return n if close < 0 else close + 1
            i = _PUNCT.match(text, i).end()
            depth += (c == "{") - (c == "}")
            nest += (c in "([") - (c in ")]")
        out.append(Token(kind, start, i, text[start:i]))
    return i


def _cs_directive(text, i):
    """Past a directive's line, and past every branch but the first: two branches need not balance together."""
    end = _line_end(text, i)
    if not re.match(r"#[ \t]*(?:elif|else)\b", text[i:end]):
        return end
    depth, at = 0, text.find("\n", i) + 1
    while 0 < at < len(text):
        match = _CS_BRANCH.match(text, at)
        if match and match[1] == "if":
            depth += 1
        elif match and match[1] == "endif":
            if not depth:
                return _line_end(text, at)
            depth -= 1
        at = text.find("\n", at) + 1
    return len(text)


def _cs_char(text, start):
    i = start + 1
    while i < len(text) and text[i] not in "'\r\n":
        i += 2 if text[i] == "\\" else 1
    if text[i:i + 1] != "'":
        raise _lost("C#", text, start, "an unclosed character")
    return i + 1


def _run(text, i, character):
    j = i
    while j < len(text) and text[j] == character:
        j += 1
    return j - i


def _cs_string(text, i):
    """Past the string that opens at `i`, or None where a `$` or an `@` opens none."""
    j = i
    while j < len(text) and text[j] in "$@":
        j += 1
    prefix = text[i:j]
    quotes = _run(text, j, '"')
    if not quotes:
        return None
    dollars = prefix.count("$")
    if quotes >= 3 and "@" not in prefix:
        return _cs_raw(text, j + quotes, quotes, dollars)
    return _cs_quoted(text, j + 1, "@" in prefix, dollars)


def _cs_quoted(text, i, verbatim, dollars):
    start = i
    while i < len(text):
        c = text[i]
        if c == '"':
            if verbatim and text.startswith('""', i):
                i += 2
                continue
            return i + 1
        if c == "\\" and not verbatim:
            i += 2
        elif c in "\r\n" and not verbatim:
            break
        elif dollars and text.startswith("{{", i):
            i += 2
        elif dollars and c == "{":
            i = _cs_lex(text, i + 1, [], hole=True)
        else:
            i += 1
    raise _lost("C#", text, start, "an unclosed string")


def _cs_raw(text, i, quotes, dollars):
    start = i
    while i < len(text):
        if text.startswith('"' * quotes, i):
            return i + quotes
        run = _run(text, i, "{") if dollars else 0
        if run >= dollars > 0:
            i = _cs_lex(text, i + run, [], hole=True) + dollars - 1
        else:
            i += run or 1
    raise _lost("C#", text, start, "an unclosed string")


def csharp(text):
    out = []
    _cs_lex(text, 0, out)
    return out


# Reading TypeScript

_TS_STRING = re.compile(r"""'(?:[^'\\\r\n]|\\(?:\r\n|[\s\S]))*'|"(?:[^"\\\r\n]|\\(?:\r\n|[\s\S]))*\"""")
_TS_REGEX = re.compile(r"/(?:[^\\/\[\r\n]|\\[^\r\n]|\[(?:[^\]\\\r\n]|\\[^\r\n])*\])+/[\w$]*")
# The words an expression follows, so a `/` after one opens a regular expression.
_TS_PREFIX = frozenset((
    "await",
    "case",
    "default",
    "delete",
    "do",
    "else",
    "extends",
    "in",
    "instanceof",
    "new",
    "of",
    "return",
    "throw",
    "typeof",
    "void",
    "yield"))
# The words whose parentheses a statement follows, and the tokens a block rather than an object literal follows.
_TS_HEAD = frozenset(("for", "if", "while", "with"))
_TS_BLOCK = frozenset(("", ";", "{", "}", ")", ">", "=>", "do", "else"))


def _ts_lost(text, i, what):
    return _lost("TypeScript", text, i, what)


def _ts_lex(text, i, out, hole=None):
    """The tokens from `i` to the end, or past the `}` that closes the template hole opened at `hole`.

    `operand` is whether a value has just ended, so that a `/` divides; an open bracket holds what its closer leaves.
    """
    operand, last, opened = False, "", []
    while i < len(text):
        c = text[i]
        if c.isspace():
            i += 1
            continue
        start, kind = i, "punct"
        if text.startswith("//", i):
            i = _line_end(text, i)
            out.append(Token("comment", start, i, text[start:i]))
            continue
        if text.startswith("/*", i):
            close = text.find("*/", i + 2)
            if close < 0:
                raise _ts_lost(text, i, "an unclosed comment")
            i = close + 2
            out.append(Token("comment", start, i, text[start:i]))
            continue
        if match := _WORD.match(text, i):
            kind, i = "word", match.end()
            # A property may be spelt as a keyword, and `for await (` heads a loop as `for (` does.
            if last in (".", "?."):
                operand, last = True, "0"
            elif (last, match[0]) != ("for", "await"):
                operand, last = match[0] not in _TS_PREFIX, match[0]
        elif match := _NUMBER.match(text, i):
            kind, operand, last, i = "number", True, "0", match.end()
        elif c == "`":
            kind, operand, last, i = "string", True, c, _ts_template(text, i)
        elif c in "'\"":
            match = _TS_STRING.match(text, i)
            if not match:
                raise _ts_lost(text, i, "an unclosed string")
            kind, operand, last, i = "string", True, c, match.end()
        elif c == "/" and not operand and (match := _TS_REGEX.match(text, i)):
            kind, operand, last, i = "string", True, c, match.end()
        elif c in "([{":
            value = last not in _TS_HEAD if c == "(" else c == "[" or not (operand or last in _TS_BLOCK)
            opened.append((i, {"(": ")", "[": "]", "{": "}"}[c], value))
            operand, last, i = False, c, i + 1
        elif c in ")]}":
            if not opened and c == "}" and hole is not None:
                return i + 1
            if not opened or opened[-1][1] != c:
                raise _ts_lost(text, i, f"a `{c}` that closes nothing")
            operand, last, i = opened.pop()[2], c, i + 1
        else:
            word = _PUNCT.match(text, i).group()
            # A `!` right after a value asserts it, and `++` leaves a value one.
            operand = operand and (word in ("++", "--") or word == "!" and not text[i - 1].isspace())
            last, i = word, i + len(word)
        out.append(Token(kind, start, i, text[start:i]))
    if opened or hole is not None:
        raise _ts_lost(text, opened[-1][0] if opened else hole, "an unclosed bracket")
    return i


def _ts_template(text, start):
    i = start + 1
    while i < len(text):
        if text[i] == "`":
            return i + 1
        if text.startswith("${", i):
            i = _ts_lex(text, i + 2, [], hole=i)
        else:
            i += 2 if text[i] == "\\" else 1
    raise _ts_lost(text, start, "an unclosed template literal")


def typescript(text):
    out = []
    _ts_lex(text, _line_end(text, 0) if text.startswith("#!") else 0, out)
    return out


# Reading Python

_PY_KINDS = {tokenize.NAME: "word", tokenize.NUMBER: "number", tokenize.STRING: "string", tokenize.COMMENT: "comment"}
_PY_BLANK = (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER)


def _py_tokens(text):
    lines = iter(re.findall(r"[^\n]*\n|[^\n]+", text))
    try:
        return list(tokenize.generate_tokens(lambda: next(lines, "")))
    except (tokenize.TokenError, SyntaxError) as error:
        raise Unreadable(f"Python that does not parse: {error}") from None


def python(text):
    """An f-string is one token, its holes with it: what stands inside a string is left alone."""
    starts = _line_starts(text)
    out, inside = [], []
    for token in _py_tokens(text):
        start = starts[token.start[0] - 1] + token.start[1] if token.type not in _PY_BLANK else 0
        if token.type == tokenize.FSTRING_START:
            inside.append(start)
        elif token.type == tokenize.FSTRING_END:
            start = inside.pop()
            if not inside:
                end = starts[token.end[0] - 1] + token.end[1]
                out.append(Token("string", start, end, text[start:end]))
        elif not inside and token.type not in _PY_BLANK:
            kind = _PY_KINDS.get(token.type, "punct")
            out.append(Token(kind, start, start + len(token.string), token.string))
    return out


READERS = {"cs": csharp, "ts": typescript, "py": python}


def language(path):
    return LANGUAGES.get(PurePosixPath(path).suffix)


def said(lang, text):
    """What a fix may not change: every token in its order, and in Python the blocks they stand in."""
    if lang == "py":
        return [(token.type, token.string.replace("\r\n", "\n") if token.type == tokenize.NEWLINE else token.string)
                for token in _py_tokens(text) if token.type != tokenize.NL]
    return [(token.kind, token.text) for token in READERS[lang](text)]


def _line_starts(text):
    # LF alone ends a line, as git numbers a diff's.
    return [0] + [found.end() for found in re.finditer("\n", text)]


# Finding the lists

_CLOSERS = {"(": ")", "[": "]", "{": "}"}
_CS_TYPES = frozenset(("class", "struct", "interface", "namespace"))
# What may stand before `record` where it declares a type: a statement's start, an attribute or a modifier.
_CS_BEFORE_RECORD = frozenset((
    "",
    "]",
    "abstract",
    "file",
    "internal",
    "new",
    "partial",
    "private",
    "protected",
    "public",
    "readonly",
    "sealed",
    "static",
    "unsafe"))
_CS_NO_NAMES = _CS_TYPES | {
    "record",
    "extension",
    "enum",
    "where",
    "delegate",
    "using",
    "case",
    "return",
    "from",
    "orderby"}
_CS_QUERY = frozenset(("ascending", "descending", "from", "group", "join", "let", "orderby", "select", "where"))
_CS_BEFORE_PATTERN = frozenset(("and", "case", "is", "not", "or", "switch"))
_CS_BEFORE_CALL = frozenset((
    "and",
    "as",
    "await",
    "case",
    "do",
    "else",
    "in",
    "is",
    "new",
    "not",
    "or",
    "out",
    "ref",
    "return",
    "throw",
    "when",
    "yield",
    "params",
    "readonly",
    "static",
    "this"))
_CS_BUILT_IN = frozenset((
    "bool",
    "byte",
    "char",
    "decimal",
    "double",
    "dynamic",
    "float",
    "int",
    "long",
    "nint",
    "nuint",
    "object",
    "sbyte",
    "short",
    "string",
    "uint",
    "ulong",
    "ushort"))
_TS_NAMES = frozenset(("let", "const", "var"))
_TS_STATEMENTS = _TS_NAMES | {
    "return",
    "throw",
    "if",
    "for",
    "while",
    "do",
    "switch",
    "try",
    "function",
    "class",
    "import",
    "export",
    "case",
    "default",
    "@"}
_TS_HUGS = frozenset(("=>", "{", "[", "function", "class"))
_PY_HEADERS = frozenset(("def", "class", "async", "if", "elif", "while", "for", "with", "match", "case", "except"))
# The headers that are names too, and head a block only where their statement ends in a colon.
_PY_SOFT = frozenset(("match", "case"))
_PY_WORDS = frozenset((
    "and",
    "assert",
    "await",
    "case",
    "del",
    "elif",
    "else",
    "for",
    "from",
    "if",
    "import",
    "in",
    "is",
    "lambda",
    "not",
    "or",
    "return",
    "while",
    "with",
    "yield",
    "except",
    "match"))
# A line break before one of these is a chain's, broken for its reading order and never for its width.
_CHAIN = (".", "?.")


@dataclass
class Shape:
    """One list: its brackets, or a declaration's first token and its `;`, and the elements between them."""

    open: int
    close: int
    items: list
    commas: list
    kind: str
    depth: int = 0
    level: list = field(default_factory=list)

    @property
    def trailing(self):
        return len(self.commas) >= len(self.items)


@dataclass(frozen=True)
class Finding:
    """A list out of shape: the line it opens on, the lines that are its own, and what to say of it."""

    line: int
    lines: frozenset
    message: str
    shape: Shape
    long: bool = False
    # The list is a column already, which the author's break keeps from being joined.
    column: bool = False


class Source:
    """One file's text with its tokens, its lines and its lists."""

    def __init__(self, lang, text):
        self.lang, self.text = lang, text
        self.starts = _line_starts(text)
        self.tokens = READERS[lang](text)
        self.eol = "\r\n" if re.search(r"^[^\n]*\r\n", text) else "\n"
        self.angles = {} if lang == "py" else self._angles()
        self.shapes = []
        # The C# initialisers of one member: no list, and what a list inside one opens when it splits.
        self.singles = []
        self._pair()

    def line(self, offset):
        return bisect_right(self.starts, offset)

    def first_line(self, k):
        return self.line(self.tokens[k].start)

    def last_line(self, k):
        return self.line(max(self.tokens[k].start, self.tokens[k].end - 1))

    def gap(self, k):
        """What stands between token `k` and the one after it."""
        return self.text[self.tokens[k].end:self.tokens[k + 1].start]

    def column(self, offset):
        return offset - self.starts[self.line(offset) - 1]

    def indent(self, offset):
        """The indentation of the line an offset is on, or of the line that opens the string its line starts in."""
        while True:
            start = self.starts[self.line(offset) - 1]
            k = bisect_right(self.tokens, start, key=lambda token: token.start) - 1
            if k < 0 or not self.tokens[k].start < start < self.tokens[k].end:
                return re.compile(r"[ \t]*").match(self.text, start).group()
            offset = self.tokens[k].start

    def significant(self, k, step):
        """The nearest token from `k` on that is no comment, or None."""
        while 0 <= k < len(self.tokens):
            if self.tokens[k].kind != "comment":
                return k
            k += step
        return None

    def before(self, k):
        k = self.significant(k - 1, -1)
        return self.tokens[k] if k is not None else Token("punct", 0, 0, "")

    # Type arguments, told from a comparison

    def _angles(self):
        """Each `<` that opens type arguments, with its `>`."""
        found = {}
        for k, token in enumerate(self.tokens):
            if token.text != "<" or token.kind != "punct" or k + 1 == len(self.tokens):
                continue
            before = self.before(k)
            against = before.end == token.start and before.kind == "word" and before.text != "operator"
            # An arrow function's own type parameters follow no value, so no comparison can stand there.
            leads = self.lang == "ts" and (before.kind == "punct" and before.text not in (")", "]", "}")
                                           or before.text == "async")
            if (against or leads) and (close := self._angle_end(k)):
                found[k] = close
        return found

    def _angle_end(self, k):
        stack = []
        for j in range(k, len(self.tokens)):
            token = self.tokens[j]
            if token.kind == "comment":
                continue
            if token.text == "<" and token.kind == "punct":
                stack.append(">")
            elif token.text in _CLOSERS:
                stack.append(_CLOSERS[token.text])
            elif token.text in (">", ")", "]", "}") and token.kind == "punct":
                if stack.pop() != token.text:
                    return None
                if not stack:
                    return j
            elif self.lang == "cs":
                if token.kind != "word" and token.text not in (",", ".", "?", "::", "*"):
                    return None
            elif token.text in ("&&", "||", "??", "==", "===", "!=", "!==", "<=", ">=", "+", "/", "%", "<<"):
                return None
            elif token.text == ";" and "}" not in stack:
                return None
        return None

    # Brackets into lists

    def _pair(self):
        closes = set(self.angles.values())
        frames = [Shape(-1, -1, [], [], "")]
        for k, token in enumerate(self.tokens):
            if token.kind == "comment":
                continue
            opens = token.kind == "punct" and (token.text in _CLOSERS or k in self.angles)
            shuts = token.kind == "punct" and (token.text in (")", "]", "}") or k in closes)
            if shuts:
                frame = frames.pop() if len(frames) > 1 else None
                wanted = frame and _CLOSERS.get(self.tokens[frame.open].text, ">")
                if wanted != token.text:
                    raise Unreadable(f"a `{token.text}` that closes nothing at line {self.first_line(k)}")
                frame.close = k
                self._close(frame, frames[-1])
            frames[-1].level.append(k)
            if opens:
                frames.append(Shape(k, -1, [], [], "", depth=len(frames) - 1))
        if len(frames) > 1:
            raise Unreadable(f"an unclosed bracket at line {self.first_line(frames[-1].open)}")
        if self.lang != "py":
            self._declarations(frames[0])
        self.shapes.sort(key=lambda shape: (shape.open, -shape.close))

    def _close(self, frame, parent):
        """Keep a bracket that holds a list; a block's own statements may declare several names."""
        opener = self.tokens[frame.open].text
        texts = [self.tokens[k].text for k in frame.level]
        if opener == "{" and self.lang != "py" and self._is_block(frame, parent, texts):
            self._declarations(frame)
            return
        if ";" in texts and self.lang != "py":
            return
        inner = self._inner_commas(frame.level)
        frame.commas = [k for k in frame.level if self.tokens[k].text == "," and k not in inner]
        frame.items = self._items(frame.level, frame.commas)
        if len(frame.items) > 1:
            frame.kind = self._kind(frame, parent)
            self.shapes.append(frame)
        elif frame.items and opener == "{" and self._initialises(parent):
            self.singles.append(frame)

    def _initialises(self, parent):
        """Whether a C# brace about to close is an initialiser's: after `with` or `=`, or a `new` and its type."""
        if self.lang != "cs":
            return False
        before = [self.tokens[k] for k in reversed(parent.level[:-1])]
        if before and before[0].text in ("with", "="):
            return True
        for token in before:
            if token.text == "new" or token.text in _CS_BEFORE_PATTERN:
                return token.text == "new"
            if token.kind != "word" and token.text not in (".", "::", "?", "<", ">", "(", ")", "[", "]"):
                return False
        return False

    def _is_block(self, frame, parent, texts):
        if ";" in texts:
            # A type literal's members end in one, and none of them is a declaration.
            return True
        if self.lang == "ts":
            first = texts[0] if texts else ""
            return first in _TS_STATEMENTS and texts[1:2] not in ([":"], [","], ["("], ["as"])
        head = self._head(parent)
        if "enum" in head:
            return False
        # The word after a constraint's colon asks for a kind of type and declares none. `record` and `extension` are
        # names too: the one declares a type after a modifier and before a name, the other at its statement's start.
        for after, word, before in zip(["", *head], head, [*head[1:], ""]):
            if word in _CS_TYPES and before != ":" or word == "extension" and not before and after in ("(", "<"):
                return True
            if word != "record" or before not in _CS_BEFORE_RECORD or after in ("with", "is", "as", "switch"):
                continue
            if _WORD.fullmatch(after):
                return True
        return False

    def _head(self, parent):
        """The words of the statement a bracket about to close belongs to, back to the one before it."""
        words = []
        for k in reversed(parent.level[:-1]):
            if self.tokens[k].text in (";", "}") or self.tokens[k].kind == "directive":
                break
            words.append(self.tokens[k].text)
        return words

    def _inner_commas(self, level):
        """Commas that part no element: a lambda's parameters, a comprehension's targets, a query's orderings."""
        found, lambdas, target, query, ordering = set(), 0, False, False, False
        for k in level:
            text = self.tokens[k].text
            if text == ",":
                if lambdas or target or ordering:
                    found.add(k)
                else:
                    query = False
            elif self.lang == "py":
                lambdas += (text == "lambda") - (text == ":" and lambdas > 0)
                target = text == "for" or target and text != "in"
            elif self.lang == "cs" and text in _CS_QUERY:
                query = query or text == "from"
                ordering = query and text in ("orderby", "ascending", "descending")
        return found

    def _items(self, level, commas):
        items, parts, commas = [], [], set(commas)
        for k in [*level, None]:
            if k is None or k in commas:
                if parts:
                    items.append((parts[0], parts[-1]))
                parts = []
            else:
                parts.append(k)
        return items

    def _declarations(self, frame):
        """Each statement of a block that declares several names."""
        parts = []
        for at, k in enumerate(frame.level):
            token = self.tokens[k]
            if token.kind == "directive" or self.lang == "ts" and token.text in _TS_NAMES:
                parts = [part for part in parts if self.tokens[part].text in ("export", "declare")]
            if token.kind != "directive":
                parts.append(k)
            follows = self.tokens[frame.level[at + 1]].text if at + 1 < len(frame.level) else ""
            if token.text == ";" and token.kind == "punct":
                self._declaration(parts)
                parts = []
            elif token.text == "}" and token.kind == "punct" and follows not in (",", ";", ".", "?.", "!", ")"):
                parts = []

    def _declaration(self, parts):
        words = {self.tokens[k].text for k in parts if self.tokens[k].kind == "word"}
        commas = [k for k in parts if self.tokens[k].text == ","]
        if not commas or (_TS_NAMES.isdisjoint(words) if self.lang == "ts" else not _CS_NO_NAMES.isdisjoint(words)):
            return
        items = self._items(parts[:-1], commas)
        if len(items) > 1:
            self.shapes.append(Shape(parts[0], parts[-1], items, commas, "names", level=parts))

    def _kind(self, frame, parent):
        opener = self.tokens[frame.open].text
        at = parent.level.index(frame.open)
        back = [self.tokens[k] for k in reversed(parent.level[max(0, at - 2):at])]
        name = back[0].text if back and back[0].kind == "word" else ""
        ahead = back[1].text if len(back) > 1 else ""
        of = f" of `{name}`" if name else ""
        if opener == "<":
            return f"the type arguments{of}"
        if opener == "{":
            head = self._head(Shape(-1, -1, [], [], "", level=parent.level[:at + 1])) if self.lang != "py" else []
            return "the members of an enum" if "enum" in head else "the members between braces"
        words = _PY_WORDS if self.lang == "py" else _CS_BEFORE_CALL
        called = back and (name and name not in words or back[0].text in (")", "]", ">", "}"))
        if opener == "[":
            against = back and back[0].end == self.tokens[frame.open].start and not self._casts(parent, at)
            return f"the subscripts{of}" if called and against else "the elements of a collection"
        if name == "import":
            return "the names imported"
        if not called:
            return "the elements of a tuple"
        named = ahead in ("def", "record", "class", "struct", "function") or name == "constructor"
        typed = self.lang == "cs" and len(back) > 1 and name and ahead not in _CS_BEFORE_CALL and (
            back[1].kind == "word" or ahead in (">", "]", "?"))
        return f"the {'parameters' if named or typed else 'arguments'}{of}"

    def _casts(self, parent, at):
        """Whether the parentheses right before a C# bracket are a cast: they hold what can only be a type."""
        if self.lang != "cs" or at < 2 or [self.tokens[k].text for k in parent.level[at - 2:at]] != ["(", ")"]:
            return False
        opens, closes = parent.level[at - 2:at]
        called = self.tokens[parent.level[at - 3]] if at > 2 else Token("punct", 0, 0, "")
        # `typeof(int[])[…]` hands the type to a call.
        if called.kind == "word" and called.text not in _CS_BEFORE_CALL or called.text in (")", "]", ">", "}"):
            return False
        last = self.significant(closes - 1, -1)
        if last - 1 == opens:
            return self.tokens[last].text in _CS_BUILT_IN
        before = self.before(last).text
        return self.tokens[last].text == "?" or last in self.angles.values() or (
            self.tokens[last].text == "]" and before in ("[", ","))

    # Judging

    def findings(self, tail):
        """Every list out of shape, in the file's order; on the lines in `tail`, what follows a closer counts too."""
        found, wide = [], -1
        for shape in self.shapes:
            if self._left_alone(shape):
                continue
            names = shape.kind == "names"
            lines = frozenset([
                self.first_line(shape.open),
                self.first_line(shape.close),
                *(self.first_line(first) for first, _ in shape.items),
                *(self.first_line(comma) for comma in shape.commas),
            ])
            line = self.first_line(shape.open)
            column = False
            if line == self.last_line(shape.close):
                # Prettier decides the width of a line of TypeScript.
                end = self._tail(shape.close) if line in tail else self.tokens[shape.close].end
                over = self.column(end) > WIDTH_LIMIT and self.lang != "ts"
                if not over or shape.open < wide:
                    continue
                wide = shape.close
                what = f"past {WIDTH_LIMIT} columns on one line"
            elif names:
                what = "over several lines"
            elif self._in_column(shape):
                column = True
                if self._shallow(shape):
                    what = "in a column less than one step past the line it opens on"
                elif self._contained(shape) and not self._leads_line(shape.close):
                    what = "over several lines with the closer beside the last of them"
                else:
                    continue
            elif self.lang == "ts" and self._as_prettier(shape):
                continue
            else:
                what = "over several lines and not one to a line"
            if names:
                message = f"one declaration of several names runs {what}: one line, or one declaration for each name"
            elif column:
                message = f"{shape.kind} run {what}: one step for each element, and the closer as the rule gives it"
            else:
                message = f"{shape.kind} run {what}: one line, or one line for each"
            long = line == self.last_line(shape.close)
            found.append(Finding(line, lines, message, shape, long=long, column=column))
        return found

    def _tail(self, k):
        """The end of the closers, the comma and the semicolon that follow a list on its line, which move with it."""
        while k + 1 < len(self.tokens) and "\n" not in self.gap(k) and (
                self.tokens[k + 1].text in (")", "]", "}", ",", ";")):
            k += 1
        return self.tokens[k].end

    def _shallow(self, shape):
        """Whether an element of a column stands less than one step past the line its list opens on."""
        base = self.indent(self.tokens[shape.open].start)
        indents = [self.indent(self.tokens[first].start) for first, _ in shape.items]
        # What a tab is worth is the editor's.
        return not any("\t" in indent for indent in (base, *indents)) and (
            min(map(len, indents)) < len(base) + INDENT[self.lang])

    def _in_column(self, shape):
        return all(self.last_line(self.significant(first - 1, -1)) < self.first_line(first)
                   for first, _ in shape.items)

    def _as_prettier(self, shape):
        """The shapes Prettier gives a list past one line, beside the column: a last or a first element that alone
        runs on, a test's body before its time limit, and an array of numbers filled to the width."""
        if all(self.tokens[last].kind == "number" for _, last in shape.items):
            return self.tokens[shape.open].text == "["
        if any(self.last_line(self.significant(first - 1, -1)) < self.first_line(first) for first, _ in shape.items):
            return False
        runs = [item for item in shape.items if self.first_line(item[0]) < self.last_line(item[1])]
        if len(runs) != 1:
            return False
        at = shape.items.index(runs[0])
        name, limit = (self.tokens[shape.items[end][0]].kind for end in (0, -1))
        timed = len(shape.items) == 3 and name == "string" and limit == "number"
        if 0 < at < len(shape.items) - 1 and not timed:
            return False
        first, last = runs[0]
        own = [self.tokens[k] for k in shape.level if first <= k <= last]
        return any(token.text in _TS_HUGS or token.text.startswith("`") for token in own)

    def _left_alone(self, shape):
        """Whether a table's marker stands at the list or at one around it, or a directive parts its elements."""
        return any(self.tokens[k].kind == "directive" for k in shape.level) or any(
            start <= shape.open and shape.close <= end for start, end in self._tables())

    def _tables(self):
        if not hasattr(self, "_marked"):
            marks = [k for k, token in enumerate(self.tokens) if token.kind == "comment" and MARKER.search(token.text)]
            self._marked = []
            for shape in self.shapes if marks else []:
                line, first = self.first_line(shape.open), shape.items[0][0]
                if any(shape.open < k < first or self.last_line(k) in (line - 1, line) for k in marks):
                    self._marked.append((shape.open, shape.close))
        return self._marked

    # Fixing

    def edits(self, finding):
        """The blanks to replace so that the list keeps its shape, as (start, end, new), or None: left to a hand."""
        shape = finding.shape
        if shape.kind == "names" and (finding.long or self.lang == "ts"):
            return None
        edits = None if finding.long or finding.column else self._join(shape)
        if edits is None and shape.kind != "names":
            edits = self._split(shape)
        if edits is None or any(self.text[start:end].strip() for start, end, _ in edits):
            return None
        return [edit for edit in edits if self.text[edit[0]:edit[1]] != edit[2]] or None

    def opened(self, finding):
        """The finding, or where its list is about to be split inside C# initialisers of one member, each on that list's
        lines, the outermost of them: an initialiser that runs over lines has its brackets on lines of their own."""
        shape = finding.shape
        if shape.kind == "names" or not (finding.long or finding.column) and self._join(shape):
            return finding
        lines = self.first_line(shape.open), self.last_line(shape.close)
        for single in sorted(self.singles, key=lambda single: single.open):
            if single.open < shape.open and shape.close < single.close and \
                    (self.first_line(single.open), self.last_line(single.close)) == lines:
                return replace(finding, shape=single, column=True)
        return finding

    def displaced(self, shape, edits):
        """The trailing comments, by token, that a split leaves beside one element, or none, of the several before."""
        if not any("\n" in new for _, _, new in edits):
            return set()
        found = set()
        ends = self.last_line(shape.close)
        for k in range(shape.open, len(self.tokens)):
            line = self.first_line(k)
            if line > ends:
                break
            trails = self.tokens[k].kind == "comment" and not self._leads_line(k) and (
                k + 1 == len(self.tokens) or "\n" in self.gap(k))
            if trails and sum(first < k and self.last_line(last) >= line and self.first_line(first) <= line
                              for first, last in shape.items) > 1:
                found.add(k)
        return found

    def moved(self, k):
        """The finding that hands a comment a split has moved to a hand."""
        line = self.first_line(k)
        return Finding(
            line,
            frozenset([line]),
            "this comment ended a line of several elements that is split now: put it beside what it is about",
            None)

    def _join(self, shape):
        """The list on one line, or None where something in it holds a line of its own or the line is too long."""
        first = shape.open
        if self._contained(shape) and self._leads_line(first) and first:
            before = self.tokens[first - 1]
            attributes = self.tokens[first].text == "[" and before.text == "]"
            if before.kind not in ("comment", "directive") and not attributes and \
                    before.text not in (",", "(", "[", "{", "}", ";"):
                first -= 1
        if any(shape.open < other.open and other.close < shape.close and self._breaks(other) and self._in_column(other)
               for other in self.shapes if other.kind != "names"):
            return None
        edits, opened = [], []
        line = self.text[self.starts[self.first_line(first) - 1]:self.tokens[first].end]
        for k in range(first, shape.close):
            token, after, gap = self.tokens[k], self.tokens[k + 1], self.gap(k)
            if "\n" in after.text or after.kind == "directive":
                return None
            if k >= shape.open and token.text in _CLOSERS:
                opened.append(token.text)
            elif k >= shape.open and token.text in (")", "]", "}"):
                opened.pop()
            if "\n" in gap:
                held = token.text.startswith("//") or token.kind == "comment" and self.lang == "py"
                if held or token.text in (",", ";") and k + 1 == shape.close or token.text == ";":
                    return None
                if after.text in _CHAIN or token.kind == after.kind == "string" or after.text in ("}",) and \
                        token.text == ",":
                    return None
                # A line break between braces may end a statement of TypeScript or a member of a type.
                if self.lang == "ts" and opened[-1:] == ["{"] and token.text not in ("{", ",") and after.text != "}":
                    return None
                edits.append((token.end, after.start, self._blank(k)))
                gap = self._blank(k)
            line += gap + after.text
        end = self.tokens[shape.close].end
        line += self.text[end:_line_end(self.text, end)]
        return edits if len(line.rstrip()) <= WIDTH_LIMIT else None

    def _breaks(self, shape):
        return self.first_line(shape.open) < self.last_line(shape.close)

    def _blank(self, k):
        """What stands between two tokens once their line break is gone."""
        token, after = self.tokens[k], self.tokens[k + 1]
        tight = ("(", "[", "{") if self.lang == "py" else ("(", "[")
        shut = (")", "]", "}") if self.lang == "py" else (")", "]")
        if token.text in tight or k in self.angles or after.text in (*shut, ",", ";"):
            return ""
        return "" if k + 1 in self.angles or k + 1 in self.angles.values() else " "

    def _contained(self, shape):
        """Whether C# gives the brackets lines of their own: a collection's or an initialiser's."""
        return self.lang == "cs" and (self.tokens[shape.open].text == "{"
                                      or shape.kind == "the elements of a collection")

    def _leads_line(self, k):
        start = self.starts[self.first_line(k) - 1]
        return not self.text[start:self.tokens[k].start].strip()

    def _split(self, shape):
        """One element to a line, or None where the text around the list is indented by tabs."""
        opener = self.tokens[shape.open]
        base = self.indent(opener.start)
        unit = " " * INDENT[self.lang]
        edits = []
        if self._contained(shape) and not self._leads_line(shape.open):
            before = self.tokens[shape.open - 1]
            if before.kind != "comment":
                base += unit if before.text in ("(", "[", "{") else ""
                edits.append((before.end, opener.start, self.eol + base))
        elements = base + unit
        for at, (first, last) in enumerate(shape.items):
            k = self.significant(first - 1, -1)
            edits += self._own_lines(k, first, elements)
            edits += self._shifted(shape, first, last, len(elements))
            if at < len(shape.commas) and shape.commas[at] == last + 1:
                edits.append((self.tokens[last].end, self.tokens[last + 1].start, ""))
        last = self.significant(shape.close - 1, -1)
        if self._closer_leads(shape, last):
            edits += self._own_lines(last, shape.close, elements, closer=base)
        else:
            edits.append((self.tokens[last].end, self.tokens[shape.close].start, ""))
        touched = {self.line(offset) for start, end, _ in edits for offset in (start, end)}
        if any("\t" in self.indent(self.starts[line - 1]) for line in touched):
            return None
        return edits

    def _closer_leads(self, shape, last):
        if shape.close - last > 1 or self.lang == "ts" or self._contained(shape):
            return True
        if self.lang == "cs":
            return self._ends_in_block(shape, last)
        if shape.trailing or self._leads_line(shape.close):
            return True
        # A statement that opens a block keeps its last elements apart from the block's first line.
        head = shape.open
        while head and "\n" not in self.gap(head - 1):
            head -= 1
        word = self.tokens[head].text
        return shape.depth == 0 and word in _PY_HEADERS and (word not in _PY_SOFT or self._heads_block(shape.close))

    def _heads_block(self, k):
        """Whether the statement a closer outside every other bracket belongs to ends in a colon."""
        depth = 0
        while k + 1 < len(self.tokens):
            if not depth and ("\n" in self.gap(k) or self.tokens[k + 1].kind == "comment"):
                break
            k += 1
            depth += (self.tokens[k].text in _CLOSERS) - (self.tokens[k].text in (")", "]", "}"))
        return self.tokens[k].text == ":"

    def _ends_in_block(self, shape, last):
        """Whether a C# tuple's last element ends in a lambda's block, whose brace the formatter lets no `)` follow."""
        if shape.kind != "the elements of a tuple" or self.tokens[last].text != "}":
            return False
        k = self._opener(last)
        if self.before(k).text == ")":
            # An anonymous method's parameters, or the arguments of a constructor.
            return self.before(self._opener(self.significant(k - 1, -1))).text == "delegate"
        return self.before(k).text in ("=>", "delegate")

    def _opener(self, k):
        """The brace or parenthesis the closer at `k` closes."""
        closer, opener = self.tokens[k].text, {"}": "{", ")": "("}[self.tokens[k].text]
        depth = 1
        while depth:
            k -= 1
            depth += (self.tokens[k].text == closer) - (self.tokens[k].text == opener)
        return k

    def _own_lines(self, k, stop, indent, closer=None):
        """The blanks from token `k` to `stop`, each comment between them kept beside what it follows or leads."""
        edits = []
        for j in range(k, stop):
            token, after, gap = self.tokens[j], self.tokens[j + 1], self.gap(j)
            if "\n" not in gap:
                ends = after.kind == "comment" and (j + 2 > stop or "\n" in self.gap(j + 1))
                leads = token.kind == "comment" and j > k and j + 1 == stop and closer is None
                if ends or leads or token.kind == after.kind == "comment":
                    continue
            into = closer if closer is not None and j + 1 == stop else indent
            lines = max(1, gap.count("\n")) if j > k or token.text == "," else 1
            edits.append((token.end, after.start, self.eol * lines + into))
        return edits

    def _shifted(self, shape, first, last, column):
        """The later lines of an element that runs over several, moved as far as its first line is."""
        start = self.tokens[first].start
        inner = []
        for line in range(self.first_line(first) + 1, self.last_line(last) + 1):
            at = self.starts[line - 1]
            k = bisect_right(self.tokens, at, key=lambda token: token.start) - 1
            blank = re.compile(r"[ \t]*").match(self.text, at)
            # A line inside a string or a comment is its text, a blank one has nothing to move, and a C# directive
            # keeps its column.
            head = self.text[blank.end():blank.end() + 1]
            if self.tokens[k].end > at > self.tokens[k].start or head in "\r\n" or head == "#" and self.lang != "py":
                continue
            inner.append((at, blank.end()))
        if not inner:
            return []
        # Lines aligned under the element or under its list's bracket are moved from there, and others from the line's
        # own indentation, or from their own where that is less.
        least, step = min(end - at for at, end in inner), INDENT[self.lang]
        indent = min(least, len(self.indent(start)))
        aligned = (self.column(start), self.column(self.tokens[shape.open].end))
        old = max((place for place in aligned if place <= least), default=0)
        old = max(old, indent)
        # One step in, a line stands under a short opening by chance, unless it is right under it or in its bracket.
        if least == indent + step and least - old > 1:
            old = indent
        # What a bracket of the element's own holds, no deeper than the line that bracket opens on, goes a step past it.
        if least == indent and all(self._inside(first, end) for at, end in inner if end - at == least):
            old = least - step
        return [(at, end, " " * max(0, end - at + column - old)) for at, end in inner]


    def _inside(self, first, offset):
        """Whether the line whose text starts at `offset` opens inside a bracket opened from token `first` on."""
        depth = 0
        for k in range(first, len(self.tokens)):
            token = self.tokens[k]
            if token.start >= offset:
                return depth > 0 and token.text not in (")", "]", "}")
            depth += (token.text in _CLOSERS) - (token.text in (")", "]", "}")) if token.kind == "punct" else 0
        return False


def _apply(text, edits):
    out, at = [], 0
    for start, end, new in sorted(edits):
        if start < at:
            raise Unreadable("two fixes that meet")
        out += [text[at:start], new]
        at = end
    return "".join([*out, text[at:]])


def _moved(touched, old, new):
    """The touched lines' numbers after a fix, with every line the fix wrote."""
    after = set()
    matcher = difflib.SequenceMatcher(None, old.split("\n"), new.split("\n"), autojunk=False)
    for tag, start, end, into, stop in matcher.get_opcodes():
        if tag == "equal":
            after.update(line - start + into for line in range(start + 1, end + 1) if line in touched)
        else:
            after.update(range(into + 1, stop + 1))
    return after


def judge(lang, text, touched=None):
    """The findings of one file: all, or those a touched line is one of the lines of.

    The closers after a list count in the width of a touched line alone, as the comment gate counts them: a tree
    declared clean holds such lines from before they counted.
    """
    found = Source(lang, text).findings(tail=touched or frozenset())
    return [each for each in found if touched is None or each.lines & touched]


def fix(lang, text, touched=None):
    """The text with every list it can reshape in shape, and the findings left to a hand, a moved comment's among them.

    Each pass takes the outermost lists that share no line, since a list moved moves what is in it. A file taken whole
    has the lines of the lists `judge` names touched, and the closers count on those the fix wrote alone.
    """
    before = said(lang, text)
    tail = touched or frozenset()
    if touched is None:
        touched = frozenset().union(*(each.lines for each in judge(lang, text)))
    # By their place among the tokens, which no fix changes.
    displaced = set()
    while True:
        source = Source(lang, text)
        found = [f for f in source.findings(tail) if f.lines & touched]
        edits, taken = [], 0
        for finding in map(source.opened, found):
            shape = finding.shape
            opens = max(0, shape.open - 1)
            if source.first_line(opens) <= taken or not (planned := source.edits(finding)):
                continue
            edits += planned
            displaced |= source.displaced(shape, planned)
            taken = source.last_line(shape.close)
        if not edits:
            return text, sorted([*found, *(source.moved(k) for k in displaced)], key=lambda finding: finding.line)
        fixed = _apply(text, edits)
        if said(lang, fixed) != before:
            raise Unreadable(f"a fix near line {found[0].line} would change more than blanks, so nothing is written")
        touched, tail = (_moved(lines, text, fixed) for lines in (touched, tail))
        text = fixed


# What to read

def _git(*args, given=None):
    result = subprocess.run(["git", *args], capture_output=True, input=given)
    if result.returncode:
        raise Unreadable(f"git {' '.join(args)}: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout


# The limit is git's own ceiling, so configuration cannot lower it and turn a
# rename into a whole file of added lines.
_RENAMES = ("-M", "-l32767")


def added_lines(diff):
    """Each file's added line numbers, from a `git diff -U0` of the change."""
    added, path, left = {}, None, 0
    hunk = re.compile(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
    for line in diff.split("\n"):
        if left:
            left -= not line.startswith("\\")
        elif line.startswith("+++ "):
            # Git ends a name holding a space with a tab, and quotes any name holding a tab.
            name = line[4:].removesuffix("\t")
            if not name.startswith("b/"):
                raise Unreadable(f"a diff header it does not know: {name}")
            path = name[2:]
        elif match := hunk.match(line):
            if path is None:
                raise Unreadable("a hunk of no file")
            old, new = (int(match[group] or 1) if match[group] != "0" else 0 for group in (1, 3))
            left = old + new
            added.setdefault(path, set()).update(range(int(match[2]), int(match[2]) + new))
    return added


def _changed(*span):
    """The files a span changes, each with the lines it adds."""
    if not _git("diff", "--name-only", "-z", *span).strip(b"\0"):
        raise Unreadable(f"{' '.join(span)} changes no file, so the base or the head is not the pull request's")
    names = _git("diff", "--name-only", "-z", *_RENAMES, "--diff-filter=AMRT", *span).decode("utf-8")
    diff = _git(
        "-c",
        "core.quotePath=false",
        "diff",
        "-U0",
        "--no-color",
        "--no-ext-diff",
        "--text",
        "--no-textconv",
        "--diff-algorithm=myers",
        "--no-indent-heuristic",
        "--inter-hunk-context=0",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        *_RENAMES,
        "--diff-filter=AMRT",
        *span)
    added = added_lines(diff.decode("utf-8", errors="replace"))
    return {path: added.get(path, set()) for path in names.split("\0") if path}


def _pattern(glob):
    """A glob as git reads one: `*` stays inside a directory and `**/` crosses them."""
    parts = re.split(r"(\*\*/|\*\*|\*|\?)", glob)
    into = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    return re.compile("".join(into.get(part) or re.escape(part) for part in parts) + r"\Z")


def settings(raw):
    """The config's two lists of globs, `clean` and `except`; None is a target that has none yet."""
    if raw is None:
        return [], []
    try:
        config = json.loads(raw)
    except ValueError as error:
        raise Unreadable(f"{CONFIG} is not JSON: {error}") from None
    if not isinstance(config, dict) or set(config) - {"clean", "except"}:
        raise Unreadable(f"{CONFIG} must be an object of `clean` and `except` alone")
    for key, globs in config.items():
        if not isinstance(globs, list) or not all(isinstance(glob, str) and glob for glob in globs):
            raise Unreadable(f"{CONFIG} `{key}` must be a list of globs")
        if any("\\" in glob or glob.startswith("/") for glob in globs):
            raise Unreadable(f"{CONFIG} `{key}` globs are relative and take `/`")
    return config.get("clean", []), config.get("except", [])


def managed(raw):
    """The paths a sync writes. Each is judged in the harness, where it is changed; None is a target with no list."""
    if raw is None:
        return frozenset()
    try:
        return frozenset(json.loads(raw)["files"])
    except (ValueError, KeyError, TypeError):
        raise Unreadable(f"{MANIFEST} holds no `files`") from None


class Tree:
    """The files the gate may read: a commit's, or the working tree's tracked ones."""

    def __init__(self, commit=None):
        self.commit = commit
        self.top = Path(_git("rev-parse", "--show-toplevel").decode().strip())
        listed = ["ls-tree", "-r", "-z", commit] if commit else ["ls-files", "-s", "-z"]
        rows = _git("-C", str(self.top), *listed).decode("utf-8").split("\0")
        # A symlink or a submodule holds no text of its own.
        self.paths = {row.split("\t", 1)[1] for row in rows if row.startswith("100")}
        self.clean, self.outside = settings(self._held(CONFIG))
        self.managed = managed(self._held(MANIFEST))

    def _held(self, path):
        return self.read([path])[path] if path in self.paths else None

    def judged(self, path):
        """Whether the gate holds a path to the rule at all."""
        return (path in self.paths and language(path) is not None and path not in self.managed
                and not GENERATED.search(path) and not any(_pattern(glob).match(path) for glob in self.outside))

    def declared_clean(self):
        """The files the config says are clean, judged whole; a glob that matches none has stopped covering any."""
        found = set()
        for glob in self.clean:
            matched = {path for path in self.paths if language(path) and _pattern(glob).match(path)}
            if not matched:
                raise Unreadable(f"{CONFIG} `clean` glob {glob} matches no file the gate reads")
            found |= matched
        return {path for path in found if self.judged(path)}

    def raw(self, paths):
        if self.commit is None:
            return {path: (self.top / path).read_bytes() for path in paths}
        if any("\n" in path for path in paths):
            raise Unreadable("a path with a line break in it")
        given = "".join(f"{self.commit}:{path}\n" for path in paths).encode()
        out, at, held = _git("cat-file", "--batch", given=given), 0, {}
        for path in paths:
            end = out.index(b"\n", at)
            header = out[at:end].split()
            if header[1:2] != [b"blob"]:
                raise Unreadable(f"{path} is no file at {self.commit}")
            size = int(header[2])
            held[path] = out[end + 1:end + 1 + size]
            at = end + size + 2
        return held

    def read(self, paths):
        texts = {}
        for path, raw in self.raw(sorted(paths)).items():
            try:
                texts[path] = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise Unreadable(f"{path} is not UTF-8") from None
        return texts


def _under(tree, roots):
    listed = _git("ls-files", "-z", "--full-name", "--", *roots).decode("utf-8").split("\0")
    paths = {path for path in listed if path and tree.judged(path)}
    if not paths:
        raise Unreadable(f"no file it judges under {' '.join(roots)}")
    return dict.fromkeys(paths)


def _each(tree, wanted, work):
    """`work` over each file wanted, the path said where one cannot be read."""
    for path, text in tree.read(wanted).items():
        try:
            yield path, text, work(language(path), text, wanted[path])
        except Unreadable as error:
            raise Unreadable(f"{path}: {error}") from None


def _fix(tree, wanted):
    left, written = [], 0
    done = list(_each(tree, wanted, fix))
    for path, text, (fixed, found) in done:
        left += [(path, finding) for finding in found]
        if fixed != text:
            whole = tree.top / path
            mark = b"\xef\xbb\xbf" if whole.read_bytes().startswith(b"\xef\xbb\xbf") else b""
            whole.write_bytes(mark + fixed.encode("utf-8"))
            written += 1
            print(f"fixed {path}")
    for path, finding in left:
        print(f"{path}:{finding.line}: {finding.message}")
    print(f"fixed {written} of {len(wanted)} file(s), {len(left)} finding(s) left to a hand")
    return 1 if left else 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--base", help="judge what a pull request from this commit touches")
    mode.add_argument("--tree", nargs="+", metavar="PATH", help="judge every list of the tracked files under a path")
    parser.add_argument("--head", help="the pull request's last commit, HEAD unless named")
    parser.add_argument("--fix", action="store_true", help="rewrite the working tree's files in place of judging")
    args = parser.parse_args(argv[1:])
    if args.head is not None and (args.tree or args.fix):
        parser.error("--head names a diff's end, and --tree and --fix read the working tree")
    head = args.head or "HEAD"
    try:
        if args.tree:
            tree = Tree()
            wanted = _under(tree, args.tree)
        else:
            tree = Tree(None if args.fix else head)
            span = [_git("merge-base", args.base, "HEAD").decode().strip()] if args.fix else [f"{args.base}...{head}"]
            wanted = {path: lines for path, lines in _changed(*span).items() if tree.judged(path)}
            wanted.update(dict.fromkeys(tree.declared_clean()))
        if args.fix:
            return _fix(tree, wanted)
        found = [(path, finding) for path, _, findings in _each(tree, wanted, judge) for finding in findings]
    except (Unreadable, UnicodeDecodeError, OSError) as error:
        print(f"::error::list-shape gate refused the run: {error}")
        return 2
    for path, finding in found:
        if not args.tree:
            print(f"::error file={path},line={finding.line}::{finding.message}")
        print(f"{path}:{finding.line}: {finding.message}")
    if found:
        print("`--fix` with the same arguments, --head left out, rewrites these but for a declaration to take apart")
    whole = sum(lines is None for lines in wanted.values())
    print(f"judged {len(wanted)} file(s), {whole} of them whole, {len(found)} finding(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
