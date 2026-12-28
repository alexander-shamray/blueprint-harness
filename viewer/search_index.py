"""The index by which the page searches every journal at once: SQLite's FTS5 over what each entry shows.

One process fills it with `Index.refresh`, and the server only reads it, with `search`. README.md, *What a search finds*,
owns the rules of words, layouts and typos, which page.html follows too, and *A search over every journal* the rest.
"""

import contextlib
import json
import os
import re
import sqlite3
import subprocess
import time
import zlib
from dataclasses import astuple, dataclass, field
from datetime import datetime
from pathlib import Path

# What the file holds: another number is another shape, and the index is made again.
VERSION = 2
KEPT_DAYS = 30
# Bytes of the index, which with its write-ahead log stay under a gigabyte.
BOUND = 950_000_000
# Bytes of the journals read and written as one step.
CHUNK = 4 * 1024 * 1024
DAY = 86_400_000
# An entry is indexed in pieces of so many letters, each with the first ones of the next, so that a long one is not judged
# for a word whose three-letter parts stand all over it. A longer word than OVERLAP is asked for by its beginning.
PIECE, OVERLAP = 1000, 40
# Entries shown of one task and of all, and the seconds one search may take.
EACH, SHOWN, BUDGET = 5, 200, 2.0
# How many three-letter parts a word of one or two letters is looked for by. One in more of them than this is in nearly
# every entry, and is judged on the text alone.
SHORT = 300
# How many beginnings of similar words one word is looked for by, the nearest of them.
SIMILAR = 400
LONGEST_QUERY = 300

LATIN = "`qwertyuiop[]asdfghjkl;'zxcvbnm,.~{}:<>"
RUSSIAN = "ёйцукенгшщзхъфывапролджэячсмитьбюёхъжбю"
# The first of two equal keys wins, as `indexOf` has it on the page.
TO_RUSSIAN = {ord(a): b for a, b in reversed(list(zip(LATIN, RUSSIAN)))}
TO_LATIN = {ord(b): a for a, b in reversed(list(zip(LATIN, RUSSIAN)))}
RUN = re.compile(r"[^\W_]+(?:-[^\W_]+)*")
DIGIT = re.compile(r"\d")
LAST = chr(0x10FFFF)


# The rules, as page.html has them

def plain(text):
    """A text as it is compared, as long as it was, so that a place in one is the same place in the other."""
    low = text.lower()
    if len(low) != len(text):
        low = "".join(c.lower() if len(c.lower()) == 1 else c for c in text)
    return low.replace("ё", "е")


def forgiven(word):
    """How many edits a word is forgiven."""
    return 0 if len(word) < 5 or re.search(r"[\d#/\\_.]", word) else 1 if len(word) < 9 else 2


def words_of(run):
    """The words of one run of letters and hyphens that a similar one may be, each with its place in it."""
    if "-" not in run:
        return [] if len(run) < 4 or DIGIT.search(run) else [(0, run[:64])]
    found, at, tail = [], len(run) + 1, ""
    for part in reversed(run.split("-")):
        at -= len(part) + 1
        tail = "" if DIGIT.search(part) else (f"{part}-{tail}" if tail else part)[:64]
        if len(tail) > 3:
            found.append((at, tail))
    return found


@dataclass
class Form:
    """One reading of a word: as it was typed, or in the other layout."""
    text: str
    most: int = 0
    # The beginnings of the words of the index that are similar to it.
    near: tuple = ()

    def __post_init__(self):
        self.data = self.text.encode()


def terms_of(query):
    """What is typed as its words, each as the readings of it."""
    found = []
    for word in re.finditer(r'"([^"]*)"?|[^\s"]+', query.lower()):
        if word[1] is not None:
            found += [[Form(plain(word[1]))]] if word[1].strip() else []
            continue
        typed = word[0]
        latin, russian = re.search("[a-z]", typed), re.search("[а-яё]", typed)
        most, forms = forgiven(typed), [Form(plain(typed), forgiven(typed))]
        if bool(latin) != bool(russian):
            other = typed.translate(TO_RUSSIAN if latin else TO_LATIN)
            forms.append(Form(plain(other), min(most, forgiven(other))))
        found.append(forms)
    return found


class Late(Exception):
    """The search has used the time it is given."""


def similar(db, word, most, in_time=lambda: None):
    """The beginnings of the index's words that `most` edits make of `word`, the nearest first. The words are walked as a
    tree, a letter at a step, and a branch is left once no word on it can be near enough. `in_time` is called at each
    step and may raise."""
    found, size, far = [], len(word), most + 1
    after = "SELECT word FROM words WHERE word > ? ORDER BY word LIMIT 1"
    first = "SELECT word FROM words WHERE word >= ? ORDER BY word LIMIT 1"

    def visit(prefix, row, before):
        in_time()
        if row[size] <= most:
            found.append((row[size], prefix))
            return
        if min(row) >= most:
            # No edit is left, so only a letter that is due goes on, or one that ends a swap.
            letters = {word[i] for i in range(size) if row[i] <= most}
            letters |= {word[i] for i in range(size - 1) if before and before[i] < most and word[i + 1] == prefix[-1]}
            for letter in letters:
                got = db.execute(first, (prefix + letter,)).fetchone()
                if got and got[0].startswith(prefix + letter):
                    step(prefix, letter, row, before)
            return
        bound = prefix
        while (got := db.execute(after, (bound,)).fetchone()) and got[0].startswith(prefix):
            letter = got[0][len(prefix)]
            step(prefix, letter, row, before)
            bound = prefix + letter + LAST

    def step(prefix, letter, one, two):
        row = [min(one[0] + 1, far)]
        for i in range(1, size + 1):
            cost = min(one[i] + 1, row[i - 1] + 1, one[i - 1] + (word[i - 1] != letter), far)
            if i > 1 and two and word[i - 1] == prefix[-1] and word[i - 2] == letter:
                cost = min(cost, two[i - 2] + 1)
            row.append(cost)
        if min(row) <= most or min(one) < most:
            visit(prefix + letter, row, one)

    visit("", [min(i, far) for i in range(size + 1)], None)
    return tuple(prefix for _, prefix in sorted(found)[:SIMILAR])


# The file

def own(folder):
    """Make `folder` with what it holds the owner's alone to read, or raise OSError. Where it was not so, others could
    have written the viewer's key there, and it goes. The folder's rights are changed last, so that a call cut short is
    made whole by the next."""
    folder.mkdir(parents=True, exist_ok=True)
    key = folder / "key"
    if os.name != "nt":
        was = folder.stat()
        loose = was.st_uid != os.getuid() or was.st_mode & 0o077
        if loose:
            key.unlink(missing_ok=True)
        for path in folder.iterdir():
            # SQLite lets go of its own files as it closes.
            with contextlib.suppress(FileNotFoundError):
                path.chmod(0o600)
        folder.chmod(0o700)
        if loose:
            key.unlink(missing_ok=True)
        return
    # A mode says nothing of who reads a file on Windows. What the folder holds takes its rights from it.
    tools = Path(os.environ["SystemRoot"]) / "System32"

    def run(tool, *given):
        try:
            done = subprocess.run(
                [str(tools / tool), *given],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=60,
                creationflags=subprocess.CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise OSError(f"{tool} did not end over {folder}") from None
        if done.returncode:
            raise OSError(f"{tool} ended with {done.returncode} over {folder}")
        return done.stdout.decode("oem", "replace")
    user = re.search(r'"([^"]+)","(S-1-[\d-]+)"', run("whoami.exe", "/user", "/fo", "csv", "/nh"))
    if not user:
        raise OSError("whoami.exe names no user")

    def alone():
        rights = [line.strip() for line in run("icacls.exe", str(folder)).splitlines() if ":(" in line]
        return len(rights) == 1 and rights[0].casefold().endswith(f" {user[1]}:(OI)(CI)(F)".casefold())
    if alone():
        return
    key.unlink(missing_ok=True)
    if any(folder.iterdir()):
        run("icacls.exe", str(folder / "*"), "/reset", "/q")
    run("icacls.exe", str(folder), "/inheritance:r", "/grant:r", f"*{user[2]}:(OI)(CI)F", "/q")
    key.unlink(missing_ok=True)
    if not alone():
        raise OSError(f"{folder} lets in others by rights of its own, which icacls /reset takes away")


def connect(path):
    db = sqlite3.connect(path, timeout=30, isolation_level=None)
    try:
        db.execute("PRAGMA journal_size_limit = 16000000")
        # A power cut may lose the last steps, which the next pass takes again, and never spoils the file.
        db.execute("PRAGMA synchronous = NORMAL")
    except sqlite3.Error:
        # An open file cannot be deleted on Windows, and one that is no index is to be.
        db.close()
        raise
    return db


@dataclass
class Journal:
    """What the page opens a session's file by: `run` of a conductor has no repository and no group, and `agent` is a
    subagent's, with what it was asked."""
    repo: str
    run: str
    group: str = ""
    title: str = ""
    agent: str = ""
    about: str = ""
    session: str = ""


def lines(path, start, room):
    """(the whole lines of the `room` bytes from `start`, or the one that is longer, each with its place; where they end;
    whether there is more to read). Nothing before `start` is read."""
    with open(path, "rb") as handle:
        handle.seek(start)
        data = handle.read(room)
        if b"\n" not in data and len(data) == room:
            data += handle.readline()
        more = len(data) >= room
    data, found, at = data[:data.rfind(b"\n") + 1], [], start
    for line in data.splitlines(keepends=True):
        found.append((at, line))
        at += len(line)
    return found, at, more


def shown_text(entry):
    # What JSON can hold and UTF-8 cannot, half of a pair, would stop SQLite.
    text = f"{entry.get('tool') or ''} {entry['title']} {entry['text']}"
    return text.encode("utf-8", "replace").decode()


def moment(at, otherwise):
    """A record's time in milliseconds; the one before it where it has none, and never one still to come."""
    try:
        return min(max(0, int(datetime.fromisoformat(at).timestamp() * 1000)), int(time.time() * 1000))
    except (TypeError, ValueError, OverflowError, OSError):
        return otherwise


class Index:
    """The one that writes. `entries` is what the page shows of a journal's record."""

    def __init__(self, path, entries, bound=BOUND):
        self.path, self.entries, self.bound, self.pieces = Path(path), entries, bound, 0
        self.owned = False

    def refresh(self, journals, wait=lambda: None):
        """One pass over `journals`, {file: Journal}: what was added to each since the last one is read, the newest file
        first, and what is gone is let go of. `wait` is called before each step."""
        if not self.owned:
            own(self.path.parent)
            self.owned = True
        try:
            self._pass(journals, wait)
        except sqlite3.DatabaseError as error:
            # A lock, a full disk or an interruption is an OperationalError, and says nothing of what the file holds.
            if isinstance(error, sqlite3.OperationalError):
                raise
            for end in ("", "-wal", "-shm"):
                Path(f"{self.path}{end}").unlink(missing_ok=True)
            self._pass(journals, wait)

    def _pass(self, journals, wait):
        began, sizes = int(time.time() * 1000), {}
        cutoff = began - KEPT_DAYS * DAY
        for file in journals:
            with contextlib.suppress(OSError):
                stat = os.stat(file)
                if stat.st_mtime * 1000 >= cutoff:
                    sizes[str(file)] = stat.st_mtime, stat.st_size
        # SQLite gives the files beside it the rights of this one.
        os.close(os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600))
        with contextlib.closing(connect(self.path)) as db:
            self._make(db)
            self._forget(db, journals, sizes)
            self._drop(db, cutoff)
            known = dict(db.execute("SELECT path, next FROM files"))
            floor = db.execute("SELECT floor FROM state").fetchone()[0]
            # A file last written before what the index still has room for holds nothing for it.
            owed = {file: size - (known.get(file, 0) if known.get(file, 0) <= size else 0)
                    for file, (at, size) in sizes.items() if known.get(file) != size and at * 1000 >= floor}
            left, queue = sum(owed.values()), sorted(owed, key=lambda file: sizes[file][0])
            while queue:
                wait()
                left = max(0, left - self._step(db, queue, journals, left))
                self._bound(db)
            db.execute("UPDATE state SET until = ?, remains = 0", (began,))

    @staticmethod
    def _make(db):
        if db.execute("PRAGMA user_version").fetchone()[0] == VERSION:
            return
        if db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
            raise sqlite3.DatabaseError("the index is of another version")
        db.execute("PRAGMA journal_mode = WAL")
        # `next` is the byte the next pass reads from, `count` how many entries were met, `last` the last one's time and
        # `pull` the last pull request it named. An entry's number is that of its first piece, and the pieces are numbered
        # one after another, since the index keeps the steps between the numbers. An entry of a journal that is gone keeps
        # its row until its day goes, with no file to it. `count` and `nth` are asked for by nothing, and go with the next
        # VERSION, since that alone is no reason to read every journal again.
        db.executescript(f"""BEGIN;
            CREATE TABLE state(until INTEGER, remains INTEGER, floor INTEGER, pieces INTEGER);
            INSERT INTO state VALUES(NULL, 0, 0, 0);
            CREATE TABLE files(id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT UNIQUE, next INTEGER, count INTEGER,
                last INTEGER, pull TEXT, missed INTEGER, repo TEXT, run TEXT, gid TEXT, title TEXT, agent TEXT, about TEXT,
                session TEXT);
            CREATE TABLE days(day INTEGER PRIMARY KEY);
            CREATE TABLE entries(id INTEGER PRIMARY KEY, at INTEGER, file INTEGER, kind TEXT, nth INTEGER, place INTEGER,
                part INTEGER, text BLOB);
            CREATE INDEX times ON entries(at);
            CREATE TABLE words(word TEXT PRIMARY KEY, day INTEGER) WITHOUT ROWID;
            PRAGMA user_version = {VERSION};
            COMMIT;""")

    @staticmethod
    def _forget(db, journals, sizes):
        """A file that is gone or old goes at once. One no run names any more goes at the second pass that finds it so,
        since a run's record met half-written names none."""
        named = {str(file) for file in journals}
        db.execute("BEGIN IMMEDIATE")
        for number, path, missed in db.execute("SELECT id, path, missed FROM files").fetchall():
            if path in sizes:
                db.execute("UPDATE files SET missed = 0 WHERE id = ? AND missed", (number,))
            elif path in named or missed or not os.path.exists(path):
                db.execute("DELETE FROM files WHERE id = ?", (number,))
            else:
                db.execute("UPDATE files SET missed = 1 WHERE id = ?", (number,))
        for file, about in journals.items():
            # One that is as it was is not written: there are thousands, at every pass.
            now = astuple(about)
            db.execute(
                "UPDATE files SET (repo, run, gid, title, agent, about, session) = (?, ?, ?, ?, ?, ?, ?) "
                "WHERE path = ? AND (repo, run, gid, title, agent, about, session) IS NOT (?, ?, ?, ?, ?, ?, ?)",
                (*now, str(file), *now))
        db.execute("COMMIT")

    @staticmethod
    def _drop(db, before):
        """Let the days that ended by `before` go, and take nothing older from now on."""
        db.execute("BEGIN IMMEDIATE")
        for day, in db.execute("SELECT day FROM days WHERE (day + 1) * ? <= ?", (DAY, before)).fetchall():
            db.execute(f"DROP TABLE parts{day}")
            db.execute(f"DROP TABLE day{day}")
            db.execute("DELETE FROM entries WHERE at < ?", ((day + 1) * DAY,))
            db.execute("DELETE FROM days WHERE day = ?", (day,))
            db.execute("DELETE FROM words WHERE day <= ?", (day,))
        db.execute("UPDATE state SET floor = max(floor, ?)", (min(before, int(time.time() * 1000)),))
        db.execute("COMMIT")

    def _bound(self, db):
        def used():
            pages, free, size = (db.execute(f"PRAGMA {name}").fetchone()[0]
                                 for name in ("page_count", "freelist_count", "page_size"))
            return (pages - free) * size
        while used() > self.bound:
            oldest = db.execute("SELECT min(day) FROM days").fetchone()[0]
            if oldest is None:
                return
            self._drop(db, (oldest + 1) * DAY)

    def _step(self, db, queue, journals, left):
        """Take in up to `CHUNK` bytes from the end of `queue`, dropping the files read to their ends, as one
        transaction: a small one leaves the index in pieces. How many bytes were read."""
        # What was read before is asked within the transaction, so that a second viewer takes nothing in twice.
        db.execute("BEGIN IMMEDIATE")
        try:
            floor, self.pieces = db.execute("SELECT floor, pieces FROM state").fetchone()
            words, texts, read = {}, {}, 0
            while queue and read < CHUNK:
                took, more = self._take(db, queue[-1], journals[Path(queue[-1])], CHUNK - read, floor, words, texts)
                read += took
                if not more:
                    queue.pop()
            for day, rows in texts.items():
                if not db.execute("SELECT 1 FROM days WHERE day = ?", (day,)).fetchone():
                    db.execute("INSERT INTO days VALUES(?)", (day,))
                    db.execute(f"CREATE VIRTUAL TABLE day{day} USING fts5(text, content='', columnsize=0, detail=none, "
                               "tokenize='trigram case_sensitive 1')")
                    db.execute(f"CREATE VIRTUAL TABLE parts{day} USING fts5vocab(day{day}, row)")
                db.executemany(f"INSERT INTO day{day}(rowid, text) VALUES(?, ?)", rows)
            rows = sorted((word, day) for run, day in words.items() for _, word in words_of(run))
            db.executemany(
                "INSERT INTO words VALUES(?, ?) ON CONFLICT(word) DO UPDATE SET day = excluded.day "
                "WHERE day < excluded.day",
                rows)
            db.execute("UPDATE state SET remains = ?, pieces = ?", (max(0, left - read), self.pieces))
            db.execute("COMMIT")
            return read
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise

    def _take(self, db, file, about, room, floor, words, texts):
        """Read what `room` lets of one journal, its words and texts into `words` and `texts`: (how many bytes were read,
        whether there are more)."""
        row = db.execute("SELECT id, next, count, last, pull FROM files WHERE path = ?", (file,)).fetchone()
        try:
            stat = os.stat(file)
            if row and stat.st_size < row[1]:
                # A file shorter than what was read is another file: start over.
                db.execute("DELETE FROM files WHERE id = ?", (row[0],))
                row = None
            number, start, count, last, pull = row or (None, 0, 0, int(stat.st_mtime * 1000), "")
            found, after, more = lines(file, start, room)
        except OSError:
            return 0, False
        if number is None:
            number = db.execute(
                "INSERT INTO files(path, missed, repo, run, gid, title, agent, about, session) "
                "VALUES(?, 0, ?, ?, ?, ?, ?, ?, ?)",
                (file, *astuple(about))).lastrowid
        for place, line in found:
            try:
                record = json.loads(line)
            except (ValueError, RecursionError):
                continue
            for part, entry in enumerate(self.entries(record)):
                last, nth, count = moment(entry["at"], last), count, count + 1
                # The page shows a pull request once however often the session names it.
                if entry["kind"] == "pr":
                    if pull == entry["title"]:
                        continue
                    pull = entry["title"]
                if last < floor:
                    continue
                text, day = plain(shown_text(entry)), last // DAY
                db.execute(
                    "INSERT INTO entries VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                    (self.pieces + 1, last, number, entry["kind"], nth, place, part, zlib.compress(text.encode(), 1)))
                # A word of one or two letters is found by the parts it begins, so the last ones need what follows.
                # The tokenizer of an older SQLite ends a text at its first zero.
                padded = text.replace("\0", " ") + "\n\n"
                for at in range(0, len(text), PIECE):
                    self.pieces += 1
                    texts.setdefault(day, []).append((self.pieces, padded[at:at + PIECE + OVERLAP]))
                for run in RUN.findall(text):
                    if words.get(run, -1) < day:
                        words[run] = day
        db.execute(
            "UPDATE files SET next = ?, count = ?, last = ?, pull = ? WHERE id = ?",
            (after, count, last, pull, number))
        return after - start, more and after > start


# The search

def quoted(piece):
    return '"' + piece.replace('"', '""') + '"'


def asked_of(db, day, terms, alike):
    """What FTS5 is asked for one day, an expression for each word that narrows the entries, or None where the day cannot
    hold them all. It only narrows them, since a word is asked for by its parts, wherever each stands."""
    asked = []
    # Nothing holds the one word of a query to the letter by the time a similar one is looked for.
    own = not alike or len(terms) > 1
    for term in terms:
        ways = []
        for text in (text[:OVERLAP] for form in term for text in (*[form.text] * own, *(form.near if alike else ()))):
            if len(text) > 2:
                ways.append(" AND ".join(sorted({quoted(text[i:i + 3]) for i in range(len(text) - 2)})))
                continue
            parts = [row[0] for row in db.execute(
                f"SELECT term FROM parts{day} WHERE term >= ? AND term < ? LIMIT ?",
                (text, text + LAST, SHORT + 1))]
            if len(parts) > SHORT:
                break
            ways += map(quoted, parts)
        else:
            if not ways:
                return None
            asked.append(" OR ".join(f"({way})" for way in ways))
    return asked


def nearby(low, term):
    """Each word of a plain text that is similar to `term`, as its place and length."""
    for prefix in (prefix for form in term for prefix in form.near):
        at = low.find(prefix)
        while at >= 0:
            # From the beginning of a word on, a run reads as it does from its own.
            if not at or not low[at - 1].isalnum():
                yield from ((at, len(word)) for place, word in words_of(RUN.match(low, at)[0])
                            if not place and word.startswith(prefix))
            at = low.find(prefix, at + 1)


def holds(data, terms, alike):
    """Whether a plain text, as its bytes, has every word."""
    low = None
    for term in terms:
        if any(form.data in data for form in term):
            continue
        if not alike:
            return False
        low = low or data.decode()
        if next(nearby(low, term), None) is None:
            return False
    return True


def excerpt(text, terms, alike, before=60, after=160):
    """The pieces of a text about the first place of each word, on one line."""
    low, spans = plain(text), []
    for term in terms:
        places = [(low.find(form.text), len(form.text)) for form in term if form.text in low]
        places = places or [*nearby(low, term)] if alike else places
        spans += [(max(0, at - before), min(len(text), at + size + after)) for at, size in sorted(places)[:1]]
    joined = []
    for start, end in sorted(spans):
        if joined and start <= joined[-1][1]:
            joined[-1][1] = max(end, joined[-1][1])
        else:
            joined.append([start, end])
    said = " … ".join(re.sub(r"\s", " ", text[start:end]) for start, end in joined)
    return ("…" if joined and joined[0][0] else "") + said + ("…" if joined and joined[-1][1] < len(text) else "")


@dataclass
class Asked:
    """A search: the words, and what is left of the journals by repository, run and kind of entry, from `since` on."""
    text: str
    repo: str = ""
    run: str = ""
    kinds: tuple = ()
    since: int = 0
    terms: list = field(init=False)

    def __post_init__(self):
        self.terms = terms_of(self.text[:LONGEST_QUERY].replace("\0", " ").encode("utf-8", "replace").decode())


class Reader:
    def __init__(self, db, asked, entries):
        self.db, self.asked, self.entries, self.end = db, asked, entries, time.monotonic() + BUDGET
        names = ("id", "path", "repo", "run", "group", "title", "agent", "about", "session")
        rows = db.execute(
            "SELECT id, path, repo, run, gid, title, agent, about, session FROM files WHERE "
            "(? = '' OR repo = ?) AND (? = '' OR run = ?)",
            (asked.repo, asked.repo, asked.run, asked.run))
        self.files = {row[0]: dict(zip(names, row)) for row in rows}
        self.groups, self.count, self.cut, self.full = {}, 0, False, False
        # One statement may work long before its first row; the short ones between are timed by `_in_time`.
        db.set_progress_handler(lambda: time.monotonic() > self.end, 10_000)

    def _in_time(self):
        if time.monotonic() > self.end:
            raise Late

    def look(self, alike):
        """Gather the newest entries that hold every word, by their task, as far as the time goes."""
        try:
            self._look(alike)
        except (Late, sqlite3.OperationalError):
            if time.monotonic() <= self.end:
                raise
            self.cut = True

    def _look(self, alike):
        if alike:
            for term in self.asked.terms:
                for form in term if term[0].most else ():
                    form.near = similar(self.db, form.text, form.most, self._in_time) if form.most else ()
            if not any(form.near for term in self.asked.terms for form in term):
                return
        for day, in self.db.execute(
            "SELECT day FROM days WHERE (day + 1) * ? > ? ORDER BY day DESC",
            (DAY, self.asked.since)
        ).fetchall():
            self._in_time()
            asked = asked_of(self.db, day, self.asked.terms, alike)
            if asked is None:
                continue
            found = " INTERSECT ".join([f"SELECT (SELECT max(id) FROM entries WHERE id <= day{day}.rowid) AS id "
                                        f"FROM day{day} WHERE day{day} MATCH ?"] * len(asked))
            # A cross join keeps SQLite from going through all the day's entries to look each up in what was found.
            rows = self.db.execute(
                "SELECT DISTINCT e.id, at, file, kind, place, part "
                f"FROM {f'({found}) f CROSS JOIN' if asked else ''} entries e "
                f"WHERE {'e.id = f.id AND' if asked else ''} at >= ? AND at < ? ORDER BY at DESC, e.id DESC",
                (*asked, max(day * DAY, self.asked.since), (day + 1) * DAY))
            for row in rows:
                self._in_time()
                self._weigh(row, alike)
                if self.full:
                    return

    def _weigh(self, row, alike):
        number, at, file, kind, place, part = row
        file = self.files.get(file)
        if file is None or self.asked.kinds and kind not in self.asked.kinds:
            return
        key = file["repo"], file["run"], file["group"]
        group = self.groups.get(key)
        if group and group["more"]:
            return
        data = zlib.decompress(self.db.execute("SELECT text FROM entries WHERE id = ?", (number,)).fetchone()[0])
        if not holds(data, self.asked.terms, alike):
            return
        # What is shown is the journal's own, so one that is gone since the last pass is not found.
        try:
            with open(file["path"], "rb") as handle:
                handle.seek(place)
                text = shown_text(self.entries(json.loads(handle.readline()))[part])
        except (OSError, ValueError, LookupError, RecursionError):
            return
        if plain(text).encode() != data:
            return
        if group and len(group["hits"]) == EACH:
            group["more"] = True
            return
        # One more that would be shown, and not only looked at, is what says that there is more.
        if self.count >= SHOWN:
            self.full = True
            return
        if group is None:
            group = self.groups[key] = {
                **{name: file[name] for name in ("repo", "run", "group", "title")},
                "more": False,
                "hits": []}
        self.count += 1
        group["hits"].append({
            "at": at,
            "kind": kind,
            "place": f"{place}.{part}",
            "session": file["session"],
            "agent": file["agent"],
            "about": file["about"],
            "text": excerpt(text, self.asked.terms, alike)})


def search(path, asked, entries):
    """What the page is given: the tasks with what was found in each, the newest first, `similar` where nothing was
    exact, `cut` where the time ran out and `full` where there is more than is shown; the runs there are to choose from;
    and how far the index has come, None before there is one."""
    empty = {"groups": [], "similar": False, "cut": False, "full": False, "runs": [], "state": None}
    if not Path(path).is_file():
        return empty
    try:
        with contextlib.closing(connect(path)) as db:
            db.execute("PRAGMA query_only = 1")
            if db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
                return empty
            # One reading of the file, whatever is written meanwhile.
            db.execute("BEGIN")
            until, left, floor = db.execute("SELECT until, remains, floor FROM state").fetchone()
            runs = [{"repo": repo, "run": run} for repo, run in
                    db.execute("SELECT DISTINCT repo, run FROM files ORDER BY run DESC, repo")]
            found = {**empty, "runs": runs, "state": {"until": until, "left": left, "floor": floor}}
            if not asked.terms:
                return found
            reader = Reader(db, asked, entries)
            reader.look(False)
            alike = not reader.groups and not reader.cut
            if alike:
                reader.look(True)
            return {
                **found,
                "groups": list(reader.groups.values()),
                "similar": alike and bool(reader.groups),
                "cut": reader.cut,
                "full": reader.full}
    except sqlite3.DatabaseError:
        return empty
