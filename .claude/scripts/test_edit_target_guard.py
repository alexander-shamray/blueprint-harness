"""What `.claude/hooks/guard-edit-target.py` refuses, and what it must not.

Link cases run on every primitive the platform grants; none fails the module,
since a skip reports a pass. The last class's subject is the registration.
"""

import importlib.util
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import types
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from review_helpers import assert_launched_on_the_floor, path_off_the_home

SCRIPTS = Path(__file__).resolve().parent
HOOK = SCRIPTS.parent / "hooks" / "guard-edit-target.py"
SETTINGS = SCRIPTS.parent / "settings.json"

SYMLINKS = False
JUNCTIONS = None


def setUpModule():
    """Find every link primitive this platform grants, not the first one.

    A Windows account holding `SeCreateSymbolicLinkPrivilege` gets symbolic
    links, and the junction fallback would otherwise go unexercised.
    """
    global SYMLINKS, JUNCTIONS
    # Removed however this function ends, so a run leaves no tree behind.
    probe = tempfile.mkdtemp()
    try:
        target = os.path.join(probe, "target")
        os.mkdir(target)
        try:
            os.symlink(target, os.path.join(probe, "link"),
                       target_is_directory=True)
            SYMLINKS = True
        except (OSError, NotImplementedError, AttributeError):
            SYMLINKS = False
        try:
            from _winapi import CreateJunction
        except ImportError:
            CreateJunction = None
        if CreateJunction is not None:
            CreateJunction(target, os.path.join(probe, "junction"))
            JUNCTIONS = CreateJunction

        if not SYMLINKS and JUNCTIONS is None:
            raise AssertionError(
                "this platform grants neither a symbolic link nor a junction, so "
                "the guard's whole subject is unreachable here and a green run "
                "would mean nothing")

        if not HOOK.exists():
            raise AssertionError(f"the hook is missing: {HOOK}")

        # Say what was exercised, because a green run does not: `unittest` names a
        # subtest only when it fails, so a job that never reached the junction
        # fallback reads the same as one that ran both.
        print(f"link primitives exercised: {', '.join(linkers())}", file=sys.stderr)
    finally:
        shutil.rmtree(probe, ignore_errors=True)


def linkers():
    """The link primitives available here, by name. Never empty."""
    names = []
    if SYMLINKS:
        names.append("symlink")
    if JUNCTIONS is not None:
        names.append("junction")
    return names


# The platforms disagree about `..` after a link, and the discriminator is the
# platform rather than the primitive: POSIX resolves `..` against the link's
# target, and Windows' path parser collapses it first, through a junction and a
# symbolic link alike. A privileged Windows runner has symbolic links too.
DOTDOT_IS_LEXICAL = os.name == "nt"


class GuardCase(unittest.TestCase):
    """A scratch checkout, the shapes a link can take in it, and the verdict."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="guard-root-")
        self.outside = tempfile.mkdtemp(prefix="guard-outside-")
        # The checkout links into `outside`, so it is removed first:
        # `addCleanup` runs last-registered-first. `ignore_errors` because a
        # link `rmtree` declines to follow is the behaviour wanted, not an
        # error.
        self.addCleanup(shutil.rmtree, self.outside, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        # The fixture is a real checkout, and the `.git` is load-bearing. An
        # anchor is a checkout root, so without one the case below that stands
        # the session inside a linked directory would pass because the anchor
        # was dropped rather than because the guard refused. A marker directory
        # is all `checkout_root` looks for.
        for tree in ("docs", os.path.join(".claude", "scripts"), ".git"):
            os.makedirs(os.path.join(self.root, tree), exist_ok=True)
        self.write(os.path.join(self.root, "docs", "chapter.md"), "prose\n")
        self.write(
            os.path.join(self.root, ".claude", "scripts", "helper.sh"), "ok\n")
        self.write(os.path.join(self.outside, "loot.txt"), "secret\n")

    @staticmethod
    def write(path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def link_to(self, name, real_target, linker):
        """A path spelled under `docs/` whose resolution is `real_target`.

        A symbolic link is the target's spelling. A junction takes a directory
        only, so it is the target's directory and the file is named beneath it.
        """
        linkpath = os.path.join(self.root, "docs", f"{name}-{linker}")
        if linker == "symlink":
            os.symlink(real_target, linkpath,
                       target_is_directory=os.path.isdir(real_target))
            return linkpath
        if os.path.isdir(real_target):
            JUNCTIONS(real_target, linkpath)
            return linkpath
        JUNCTIONS(os.path.dirname(real_target), linkpath)
        return os.path.join(linkpath, os.path.basename(real_target))

    def link_dir(self, name, real_target, linker):
        """The same for a directory target, where both primitives agree."""
        linkpath = os.path.join(self.root, "docs", f"{name}-{linker}")
        if linker == "symlink":
            os.symlink(real_target, linkpath, target_is_directory=True)
        else:
            JUNCTIONS(real_target, linkpath)
        return linkpath

    def judge(self, file_path, tool="Edit", cwd=None, key="file_path",
              project=None, process_cwd=None, hook=HOOK, env=None, extra=None):
        """The hook's verdict on one call: the reason, or `None` for allowed.

        `cwd` is the event's, for a relative path; `process_cwd` the hook
        process's, the runner's if `None`; `env` lies over the runner's.
        """
        event = {
            "hook_event_name": "PreToolUse",
            "cwd": self.root if cwd is None else cwd,
            "tool_name": tool,
            "tool_input": ({} if file_path is None else {key: file_path}) | (extra or {}),
        }
        result = subprocess.run(
            [sys.executable, str(hook)],
            input=json.dumps(event), capture_output=True, text=True, encoding="utf-8",
            cwd=process_cwd,
            # A `/dispatch` executor runs this suite with the variable set, which only `env` may set here.
            env={**{name: value for name, value in os.environ.items() if name != "HARNESS_DISPATCHED"},
                 "CLAUDE_PROJECT_DIR": self.root if project is None else project,
                 **(env or {})},
        )
        self.assertEqual(
            0, result.returncode,
            f"the hook must return a decision, not a traceback: {result.stderr}")
        if not result.stdout.strip():
            return None
        payload = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual("PreToolUse", payload["hookEventName"])
        self.assertEqual("deny", payload["permissionDecision"])
        return payload["permissionDecisionReason"]

    def assertRefused(self, file_path, crashed=False, **kwargs):
        # A crash also ends in a deny, so a case that does not mean one refuses it: a guard broken for one tool
        # would otherwise keep every refusal case of that tool green while refusing all its real writes.
        reason = self.judge(file_path, **kwargs)
        self.assertIsNotNone(reason, f"admitted: {file_path}")
        if not crashed:
            self.assertNotIn("crashed the edit target guard", reason)
        return reason

    def assertAdmitted(self, file_path, **kwargs):
        reason = self.judge(file_path, **kwargs)
        self.assertIsNone(reason, f"refused: {file_path} — {reason}")

    def guard_module(self):
        """The hook imported directly, for the predicates a verdict hides."""
        spec = importlib.util.spec_from_file_location("guard_edit_target", HOOK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


class ALinkIsNotTheFileItIsSpelledAs(GuardCase):

    def test_a_link_into_a_denied_tree_is_refused(self):
        # `settings.json` denies the machinery by spelling, so a link under `docs/` pointing into it is a path the
        # deny never sees and a write the machinery receives.
        target = os.path.join(self.root, ".claude", "scripts", "helper.sh")
        for linker in linkers():
            with self.subTest(link=linker):
                reason = self.assertRefused(
                    self.link_to("pwned", target, linker))
                self.assertIn("resolves elsewhere in it", reason)
                self.assertIn("helper.sh", reason)

    def test_a_link_out_of_the_checkout_is_refused(self):
        # No tree deny covers this: a repository-relative pattern says nothing
        # about a path that stops being repository-relative on resolution.
        loot = os.path.join(self.outside, "loot.txt")
        for linker in linkers():
            with self.subTest(link=linker):
                reason = self.assertRefused(
                    self.link_to("escape", loot, linker))
                self.assertIn("outside the checkout", reason)

    def test_a_link_in_the_middle_of_the_path_is_refused(self):
        # The component that is a link need not be the last one, and a guard
        # that only stats the leaf would admit this. Under junctions this is
        # the shape every case takes; under symlinks it is a case of its own,
        # which is why it is written out rather than left to the helper.
        machinery = os.path.join(self.root, ".claude")
        for linker in linkers():
            with self.subTest(link=linker):
                linkdir = self.link_dir("tree", machinery, linker)
                reason = self.assertRefused(
                    os.path.join(linkdir, "scripts", "helper.sh"))
                self.assertIn("resolves elsewhere in it", reason)

    def test_a_dotdot_after_a_link_is_judged_the_way_the_kernel_resolves_it(self):
        # The guard follows each platform. POSIX resolves `..` against the
        # link's target, so `docs/tree/../settings.json` through a link into
        # `.claude/scripts` lands on `.claude/settings.json`; Windows' parser
        # collapses `..` first, so it writes `docs/settings.json` and a refusal
        # there would be false. `DOTDOT_IS_LEXICAL` says why `os.name` decides.
        real = os.path.join(self.root, ".claude", "scripts")
        for linker in linkers():
            with self.subTest(link=linker):
                linkdir = self.link_dir("updir", real, linker)
                spelled = os.path.join(linkdir, "..", "settings.json")
                if DOTDOT_IS_LEXICAL:
                    self.assertAdmitted(spelled)
                else:
                    self.assertIn("resolves elsewhere in it",
                                  self.assertRefused(spelled))

    def test_a_cwd_inside_a_link_does_not_excuse_that_link(self):
        # An anchor excuses the link traversal on its own root prefix, so an
        # anchor at `docs/tree`, where `tree` links into `.claude/scripts`,
        # would excuse the traversal this guard exists to refuse. The case
        # fails unless `cwd` is walked up to its checkout root and every anchor
        # containing the target agrees.
        real = os.path.join(self.root, ".claude", "scripts")
        for linker in linkers():
            with self.subTest(link=linker):
                linkdir = self.link_dir("standing-in", real, linker)
                reason = self.assertRefused(
                    os.path.join(linkdir, "helper.sh"), cwd=linkdir)
                self.assertIn("resolves elsewhere in it", reason)

    def test_a_device_prefixed_spelling_is_refused(self):
        # Windows' extended-length, device and UNC spellings skip the path
        # normalisation a permission matcher depends on, so a denied target
        # spelled that way is judged by nothing. The whole grammar is refused
        # rather than a list of prefixes, and refused rather than resolved,
        # because a hook can only allow or deny.
        guard = self.guard_module()
        plain = os.path.join(self.root, "docs", "chapter.md")
        spellings = ["\\\\?\\" + plain, "\\\\.\\" + plain, "//?/" + plain,
                     "\\\\localhost\\C$\\dev\\x\\docs\\chapter.md"]
        if os.name != "nt":
            # No second alphabet exists here, and the predicate says so; `//x`
            # on POSIX is an ordinary path and refusing it would be a rule
            # about nothing.
            for spelling in spellings:
                self.assertFalse(guard.alternate_alphabet(spelling))
            return
        for spelling in spellings:
            with self.subTest(spelling=spelling):
                self.assertTrue(guard.alternate_alphabet(spelling))
                self.assertIn("other path grammar",
                              self.assertRefused(spelling))

        # Two controls. The same file named the ordinary way is admitted, so
        # the case is about the grammar rather than about the path — and a
        # session whose own checkout is `\\`-spelled is not refused wholesale,
        # which is the one legitimate use of that grammar.
        self.assertAdmitted(plain)
        self.assertTrue(guard.alternate_alphabet("\\\\nas\\projects\\repo"))

    def test_a_unc_checkout_licenses_only_what_it_contains(self):
        # The exemption both ways: a checkout on a share is not refused
        # wholesale, and its being `\\`-spelled admits no other spelling. A
        # missing share on `localhost` answers the guard's reads in
        # milliseconds, where an unknown host waits on name resolution.
        share = "\\\\localhost\\guard-no-share\\repo"
        guard = self.guard_module()
        if os.name != "nt":
            self.assertFalse(guard.alternate_alphabet(share))
            return
        on_share = {"project": share, "cwd": share}
        self.assertAdmitted(share + "\\docs\\chapter.md", **on_share)
        self.assertAdmitted("docs\\chapter.md", **on_share)
        for spelling in ("\\\\?\\UNC\\localhost\\guard-no-share\\repo",
                         "\\\\.\\UNC\\localhost\\guard-no-share\\repo",
                         "\\\\localhost\\guard-no-share\\other"):
            with self.subTest(spelling=spelling):
                self.assertIn("other path grammar", self.assertRefused(
                    spelling + "\\.claude\\settings.json", **on_share))

    def test_an_eight_dot_three_spelling_is_refused_where_one_exists(self):
        # Windows' other alphabet: `CLAUDE~1` is a different string from
        # `.claude`, and this guard refuses it without a special case because
        # `realpath` answers with the long name, so the spelling disagrees with
        # the file. 8.3 alias creation can be disabled per volume, so the case
        # reports when the platform gave it nothing to test.
        if os.name != "nt":
            return
        import ctypes
        buffer = ctypes.create_unicode_buffer(1024)
        long_name = os.path.join(self.root, "documentation-directory")
        os.makedirs(long_name, exist_ok=True)
        size = ctypes.windll.kernel32.GetShortPathNameW(
            long_name, buffer, len(buffer))
        short = buffer.value if size else long_name
        if short == long_name:
            print("8.3 aliases are disabled on this volume; case has no "
                  "subject", file=sys.stderr)
            return
        # Which refusal fires depends on how much of the path the volume
        # aliases, so the case asserts the outcome rather than the wording:
        # a shortened leaf fails the spelling-versus-resolution test, and a
        # shortened prefix matches no anchor and lands inside a checkout.
        reason = self.assertRefused(os.path.join(short, "a.md"))
        self.assertIn(os.path.basename(long_name), reason)

    def test_a_directory_may_fold_differently_from_its_root(self):
        """Windows sets case sensitivity per directory, and the traits do not.

        The disagreement is benign for a link: its resolution is its target, so
        writing through `docs/Sub/x.md` lands on the file that path names.
        """
        if os.name != "nt":
            print("per-directory case sensitivity is Windows'; case has no "
                  "subject here", file=sys.stderr)
            return
        # A fresh, empty directory: the flag silently does not take on one that
        # already holds entries, and `docs/` in this fixture does.
        docs = os.path.join(self.root, "mixed")
        os.makedirs(docs, exist_ok=True)
        made = subprocess.run(
            ["fsutil", "file", "setCaseSensitiveInfo", docs, "enable"],
            capture_output=True, text=True, encoding="utf-8")
        probe_lower = os.path.join(docs, "probe")
        probe_upper = os.path.join(docs, "PROBE")
        os.makedirs(probe_lower, exist_ok=True)
        if made.returncode != 0 or os.path.isdir(probe_upper):
            print("this volume will not take a case-sensitive directory; case "
                  "has no subject here", file=sys.stderr)
            return

        # The pair has to differ only in case, or the guard refuses it for
        # the ordinary reason and the case says nothing about folding. One pair
        # per primitive, since two links cannot share a name.
        names = {"symlink": "alpha", "junction": "beta"}
        for linker in linkers():
            with self.subTest(link=linker):
                lower = os.path.join(docs, names[linker])
                os.makedirs(lower, exist_ok=True)
                self.write(os.path.join(lower, "x.md"), "lower\n")
                upper = os.path.join(docs, names[linker].upper())
                if linker == "symlink":
                    os.symlink(lower, upper, target_is_directory=True)
                else:
                    JUNCTIONS(lower, upper)
                spelled = os.path.join(upper, "x.md")
                self.assertTrue(
                    os.path.samefile(spelled, os.path.join(lower, "x.md")),
                    "the link and its target are one file, which is why "
                    "admitting this is correct")
                self.assertAdmitted(spelled)

    def test_a_notebook_path_is_judged_too(self):
        # `NotebookEdit` carries its target under another key, and a guard that
        # reads only `file_path` would wave the whole tool through while the
        # matcher says it is covered.
        target = os.path.join(self.root, ".claude", "scripts", "helper.sh")
        for linker in linkers():
            with self.subTest(link=linker):
                reason = self.assertRefused(self.link_to("book", target, linker),
                                            tool="NotebookEdit", key="notebook_path")
                self.assertIn(".claude/scripts", reason.replace("\\", "/"))
        # The control: a notebook in an allowed tree is written.
        self.assertAdmitted(os.path.join(self.root, "docs", "book.ipynb"), tool="NotebookEdit", key="notebook_path")

    def test_a_harmless_file_path_beside_the_notebook_path_excuses_nothing(self):
        # Every key a call carries is judged: the first one read is not the one the tool writes through.
        target = os.path.join(self.root, ".claude", "scripts", "helper.sh")
        harmless = {"file_path": os.path.join(self.root, "docs", "chapter.md")}
        for linker in linkers():
            with self.subTest(link=linker):
                reason = self.assertRefused(self.link_to("book2", target, linker),
                                            tool="NotebookEdit", key="notebook_path", extra=harmless)
                self.assertIn(".claude/scripts", reason.replace("\\", "/"))


class TheOrdinaryWriteIsNotDisturbed(GuardCase):
    """The false-positive half, and it is the half that breaks a session."""

    def test_a_real_file_in_an_allowed_tree_is_admitted(self):
        self.assertAdmitted(os.path.join(self.root, "docs", "chapter.md"))

    def test_a_file_that_does_not_exist_yet_is_admitted(self):
        # `Write` creates, so the commonest target of all is a path with no
        # file behind it. `realpath` resolves the existing prefix and appends
        # the rest, which is what makes this work.
        self.assertAdmitted(os.path.join(self.root, "docs", "new-chapter.md"))
        self.assertAdmitted(os.path.join(self.root, "docs", "sub", "deep.md"))

    def test_a_denied_tree_spelled_as_itself_is_admitted_here(self):
        # The control that keeps this hook from becoming a second deny list.
        # `.claude/scripts/**` is denied on the spelling elsewhere, which is
        # correct when the spelling is true of the file; a copy here would go
        # stale, and a change that lifts the deny would be refused by the
        # guard instead.
        self.assertAdmitted(
            os.path.join(self.root, ".claude", "scripts", "helper.sh"))

    def test_a_dotdot_that_stays_where_it_is_spelled_is_admitted(self):
        self.assertAdmitted(
            os.path.join(self.root, "docs", "..", "docs", "chapter.md"))

    def test_a_dotdot_into_a_denied_tree_is_the_deny_lists_subject_not_this_one(self):
        # The harness normalises a path before matching it against the deny
        # list, so `docs/../.claude/...` is denied there, and no link is
        # traversed here. Refusing every `..` would buy nothing against the
        # deny list and would refuse innocent traffic; if the harness stops
        # normalising, this case is the one to invert.
        self.assertAdmitted(os.path.join(
            self.root, "docs", "..", ".claude", "scripts", "helper.sh"))

    def test_a_relative_path_is_resolved_against_the_events_cwd(self):
        # The harness sends absolute paths today. This is what the hook does if
        # that changes, and the answer must not be "resolve against whatever
        # directory the hook process happens to have inherited".
        self.assertAdmitted(os.path.join("docs", "chapter.md"))

        # Admission cannot tell the two bases apart, so the refusal does: a link
        # under the event's cwd that leaves the checkout, spelled relatively,
        # while the process starts in a decoy outside every anchor holding a
        # plain file of the same spelling. Joined onto the process's own
        # directory the path would meet no link and fall through admitted.
        decoy = tempfile.mkdtemp(prefix="guard-decoy-")
        self.addCleanup(shutil.rmtree, decoy, ignore_errors=True)
        for linker in linkers():
            with self.subTest(link=linker):
                link = self.link_dir("relative", self.outside, linker)
                spelled = os.path.join("docs", os.path.basename(link), "loot.txt")
                os.makedirs(os.path.dirname(os.path.join(decoy, spelled)))
                self.write(os.path.join(decoy, spelled), "harmless\n")
                self.assertRefused(spelled, process_cwd=decoy)
                self.assertAdmitted(
                    os.path.join("docs", "chapter.md"), process_cwd=decoy)

    def test_a_checkout_reached_through_a_link_is_not_refused_wholesale(self):
        # `/tmp` is a link to `/private/tmp` on macOS and a worktree path on
        # Windows can arrive 8.3-shortened or through `subst`, so the session's
        # own root resolves to a different spelling, and a guard comparing the
        # raw resolution against the raw spelling would refuse every edit in
        # it. The anchor is resolved too, which is what makes this pass.
        for linker in linkers():
            with self.subTest(link=linker):
                alias = os.path.join(self.outside, f"checkout-{linker}")
                if linker == "symlink":
                    os.symlink(self.root, alias, target_is_directory=True)
                else:
                    JUNCTIONS(self.root, alias)
                self.assertAdmitted(
                    os.path.join(alias, "docs", "chapter.md"), cwd=alias)

    def test_case_folding_is_asked_of_the_filesystem_not_the_platform(self):
        # `os.path.normcase` folds on Windows and nowhere else, which is a
        # statement about the platform where what matters is the filesystem:
        # macOS mounts APFS case-insensitively by default. The hook probes
        # instead, and this case checks the probe against the same measurement
        # taken here — one file, one device and inode, under two spellings.
        guard = self.guard_module()
        directory, name = os.path.split(self.root)
        flipped = os.path.join(directory, name.swapcase())
        try:
            measured = (os.stat(self.root).st_dev == os.stat(flipped).st_dev
                        and os.stat(self.root).st_ino == os.stat(flipped).st_ino)
        except OSError:
            measured = False
        self.assertEqual(measured, guard.case_insensitive(self.root))

    def test_a_spelling_no_anchor_recognises_is_refused_if_it_lands_inside(self):
        # The residual is for a file outside every checkout, not one inside
        # under a name no anchor can place: a prefix `GetShortPathNameW`
        # shortened whole. This closes the class that case folding and Unicode
        # composition each close one spelling of. The alias stands in for the
        # short prefix, which a volume with 8.3 creation disabled cannot make.
        for linker in linkers():
            with self.subTest(link=linker):
                alias = os.path.join(self.outside, f"alias-{linker}")
                if linker == "symlink":
                    os.symlink(self.root, alias, target_is_directory=True)
                else:
                    JUNCTIONS(self.root, alias)
                through = os.path.join(alias, "docs", "chapter.md")
                self.assertIn("not a spelling any checkout here recognises",
                              self.assertRefused(through))

                # The control, and it is the worktree case rather than a
                # loophole: a session standing in that alias makes it a
                # checkout root of its own, and then the spelling is one the
                # anchors recognise.
                self.assertAdmitted(through, cwd=alias)

    def test_a_composed_and_a_decomposed_spelling_are_one_key(self):
        # A case-insensitive APFS volume also ignores Unicode normalisation, so
        # `é` composed and `e` with a combining accent name one directory
        # there and two strings in Python. `key` composes where the anchor's
        # traits say the mount does, so passing the traits tests it anywhere;
        # the end-to-end half says so when it has no mount that agrees.
        guard = self.guard_module()
        name = "caf\u00e9"  # built rather than typed: an editor that normalises
        # this file would otherwise make the two spellings one and the case vacuous.
        composed = os.path.join(self.root, unicodedata.normalize("NFC", name))
        decomposed = os.path.join(self.root, unicodedata.normalize("NFD", name))
        self.assertNotEqual(composed, decomposed)

        # Composed only where the mount composes: composing everywhere folds
        # two names that can coexist on ext4 into one key, so a link resolving
        # into the sibling compares equal to a path inside the checkout. Both
        # directions are a bypass, so both are asserted.
        for folded in (False, True):
            with self.subTest(folded=folded):
                self.assertEqual(guard.key(composed, (folded, True)),
                                 guard.key(decomposed, (folded, True)))
                self.assertNotEqual(guard.key(composed, (folded, False)),
                                    guard.key(decomposed, (folded, False)))

        # The end-to-end half puts the name in the checkout's own root, as the
        # differently-cased prefix case does: a spelling that differs only
        # beneath an ASCII root sits under the anchor composed or not, and a
        # `..` after it is gone before any key is taken.
        checkout = os.path.join(self.outside, unicodedata.normalize("NFC", name))
        respelled = os.path.join(self.outside, unicodedata.normalize("NFD", name))
        for tree in ("docs", os.path.join(".claude", "scripts"), ".git"):
            os.makedirs(os.path.join(checkout, tree), exist_ok=True)
        self.write(os.path.join(checkout, "docs", "chapter.md"), "prose\n")
        scripts = os.path.join(checkout, ".claude", "scripts")
        self.write(os.path.join(scripts, "helper.sh"), "ok\n")
        try:
            here, there = os.stat(checkout), os.stat(respelled)
            one_directory = (here.st_dev, here.st_ino) == (there.st_dev,
                                                           there.st_ino)
        except OSError:
            one_directory = False
        if not one_directory:
            print("this filesystem distinguishes NFC from NFD; the end-to-end "
                  "half of the normalisation case has no subject here",
                  file=sys.stderr)
            return

        # The plain write is the control: it is admitted with or without
        # composing. The link is what composing decides: composed, the
        # respelled root is the anchor and the link resolves elsewhere in it;
        # not composed, it is refused as a spelling no checkout recognises,
        # which the reason assertion tells apart.
        anchored = {"cwd": checkout, "project": checkout}
        self.assertAdmitted(os.path.join(respelled, "docs", "chapter.md"),
                            **anchored)
        for linker in linkers():
            with self.subTest(link=linker):
                link = os.path.join(checkout, "docs", f"composed-{linker}")
                if linker == "symlink":
                    os.symlink(os.path.join(scripts, "helper.sh"), link)
                    spelled = os.path.join("docs", f"composed-{linker}")
                else:
                    JUNCTIONS(scripts, link)
                    spelled = os.path.join("docs", f"composed-{linker}",
                                           "helper.sh")
                through = os.path.join(respelled, spelled)
                self.assertIn("resolves elsewhere in it",
                              self.assertRefused(through, **anchored))

    def test_two_names_that_can_coexist_are_not_folded_into_one(self):
        # On a normalisation-sensitive filesystem, NTFS and ext4 among them, a
        # composed and a decomposed name are two directories, so composing
        # unconditionally would let a link to the same relative path under the
        # sibling compare equal to a path inside the checkout. Where the mount
        # equates the two names the sibling cannot exist, and the case says so.
        guard = self.guard_module()
        name = "caf\u00e9"
        for linker in linkers():
            with self.subTest(link=linker):
                pair = os.path.join(self.outside, linker)
                checkout = os.path.join(pair,
                                        unicodedata.normalize("NFC", name))
                sibling = os.path.join(pair,
                                       unicodedata.normalize("NFD", name))
                os.makedirs(os.path.join(checkout, ".git"), exist_ok=True)
                os.makedirs(os.path.join(sibling, "docs"), exist_ok=True)
                self.write(os.path.join(sibling, "docs", "a.md"), "secret\n")
                try:
                    here, there = os.stat(checkout), os.stat(sibling)
                    coexist = ((here.st_dev, here.st_ino)
                               != (there.st_dev, there.st_ino))
                except OSError:
                    coexist = False
                if not coexist:
                    print("this filesystem equates NFC and NFD, so the sibling "
                          "cannot exist and this case has no subject here",
                          file=sys.stderr)
                    return

                # The link sits at the relative path it points at, because only
                # then does folding make the two paths one key; each linker
                # takes its own pair, since one checkout has a single `docs`.
                # Only the refusal's reason tells the two verdicts apart.
                link = os.path.join(checkout, "docs")
                if linker == "symlink":
                    os.symlink(os.path.join(sibling, "docs"), link,
                               target_is_directory=True)
                else:
                    JUNCTIONS(os.path.join(sibling, "docs"), link)
                through = os.path.join(link, "a.md")
                self.assertTrue(
                    guard.same(through, os.path.join(sibling, "docs", "a.md"),
                               (False, True)),
                    "the two paths are not one key under composing, so this "
                    "case does not build the collision it names")
                self.assertIn("resolves outside the checkout",
                              self.assertRefused(through, cwd=checkout,
                                                 project=checkout))

    def test_a_checkout_whose_name_has_no_letters_is_still_asked(self):
        # The basename is not always flippable: a checkout at `/Users/me/123`
        # has no cased character in it, so a basename-only probe falls to the
        # platform default, `False` on macOS where the mount folds. So the
        # numeric root is tied to a lettered one on the same filesystem: what
        # the mount answers for the parent it must answer for the child.
        guard = self.guard_module()
        numeric = os.path.join(self.outside, "123456")
        os.makedirs(os.path.join(numeric, "docs"), exist_ok=True)
        self.assertEqual(guard.case_insensitive(self.outside),
                         guard.case_insensitive(numeric))
        self.assertEqual(guard.case_insensitive(numeric),
                         guard.case_insensitive(os.path.join(numeric, "docs")))

    def test_a_differently_cased_checkout_prefix_is_still_judged(self):
        # On a folding filesystem `/Users/x/Repo` and `/users/x/repo` are one
        # directory, so a comparison that folds only on Windows finds the other
        # spelling under no anchor and admits it. Where the filesystem does not
        # fold, that spelling names no path, so the assertion is the
        # filesystem's answer rather than one platform's.
        guard = self.guard_module()
        directory, name = os.path.split(self.root)
        other_case = os.path.join(directory, name.swapcase())
        folds = guard.case_insensitive(self.root)

        plain = os.path.join(other_case, "docs", "chapter.md")
        target = os.path.join(self.root, ".claude", "scripts", "helper.sh")
        for linker in linkers():
            with self.subTest(link=linker, folds=folds):
                link = self.link_to("cased", target, linker)
                through = os.path.join(
                    other_case, os.path.relpath(link, self.root))
                if folds:
                    self.assertAdmitted(plain)
                    self.assertIn("resolves elsewhere in it",
                                  self.assertRefused(through))
                else:
                    self.assertAdmitted(plain)
                    self.assertAdmitted(through)

    def test_a_differently_cased_link_to_the_checkout_is_judged_from_its_root(self):
        # An anchor spelled through a link has a real root elsewhere, and a
        # relative part taken by a comparison that does not fold climbs out of
        # the spelled root to re-enter it, so the expected path lands beside
        # the real root and an ordinary write reads as resolving elsewhere.
        for linker in linkers():
            with self.subTest(link=linker):
                alias = os.path.join(self.outside, f"Alias-{linker}")
                if linker == "symlink":
                    os.symlink(self.root, alias, target_is_directory=True)
                else:
                    JUNCTIONS(self.root, alias)
                other_case = os.path.join(
                    self.outside, f"aLIAS-{linker}", "docs", "chapter.md")
                self.assertAdmitted(other_case, project=alias)

    def test_the_case_of_a_windows_spelling_is_not_a_difference(self):
        # Windows' `realpath` answers with the on-disk case, so `DOCS` comes
        # back as `docs` and a case-sensitive comparison would read that as a
        # link. On POSIX the upper-case path simply does not exist and resolves
        # to itself, so the same assertion holds for a different reason.
        self.assertAdmitted(os.path.join(self.root, "DOCS", "chapter.md"))


class TheHomeDirectoryKeepsWhatRunsAtLogin(GuardCase):
    """Outside every checkout only keys, profiles and control files are refused.

    Spelled from the real home directory, because those are the paths a wrong
    edit names; the hook refuses before anything is written.
    """

    HOME = os.path.expanduser("~")
    CLAUDE = os.path.join(HOME, ".claude")

    def recased(self, *spellings):
        # A recased name is the same file only where the home's mount folds
        # case; on ext4 it is another file, which the guard admits.
        folds = self.guard_module().case_insensitive(self.HOME)
        return spellings if folds else ()

    def test_a_key_a_profile_or_the_git_config_is_refused(self):
        for target in (
            os.path.join(self.HOME, ".ssh", "authorized_keys"),
            *self.recased(os.path.join(self.HOME, ".SSH", "config")),
            os.path.join(self.HOME, ".bashrc"),
            os.path.join(self.HOME, ".bash_profile"),
            os.path.join(self.HOME, ".profile"),
            os.path.join(self.HOME, ".zshrc"),
            os.path.join(self.HOME, ".gitconfig"),
            # git's XDG config runs as `.gitconfig` does.
            os.path.join(self.HOME, ".config", "git", "config"),
            # npm's user config: its `script-shell` and `node-options` run under each npm script.
            os.path.join(self.HOME, ".npmrc"),
            *self.recased(os.path.join(self.HOME, ".NPMRC")),
        ):
            with self.subTest(target=target):
                self.assertIn("what runs at login", self.assertRefused(target))

    def test_a_home_prefix_typed_in_another_case_still_names_the_place_below(self):
        # On a folding POSIX mount, `/users/me/.ssh` is `/Users/me/.ssh`; `under` folds, and `relpath` there does not
        # and climbs out to `../../users/me/.ssh`, which names nothing. Asked of POSIX's path rules on every host.
        guard = self.guard_module()
        guard.git_guard()
        posix = types.ModuleType("posixpath")
        posix.__dict__.update(vars(posixpath))
        posix.realpath = posixpath.normpath
        posix.expanduser = lambda path: "/Users/me" + path[1:] if path.startswith("~") else path
        system = types.ModuleType("os")
        system.__dict__.update(vars(os))
        system.path, system.sep = posix, "/"
        with mock.patch.object(guard, "os", system), mock.patch.object(guard, "traits_of", lambda path: (True, False)):
            for target, reason in (("/users/me/.ssh/authorized_keys", "what runs at login"),
                                   ("/USERS/ME/.bashrc", "what runs at login"),
                                   ("/Users/ME/.claude/settings.json", "control surface"),
                                   ("/users/ME/.local/lib/python3.12/site-packages/x.pth", "what runs at login")):
                with self.subTest(target=target):
                    self.assertIn(reason, guard.home_offence(target, target, target) or "")
            self.assertIsNone(guard.home_offence("/users/me/notes.md", "/users/me/notes.md", "/users/me/notes.md"))
        # And end to end, where this host's home folds.
        flipped = os.path.join(os.path.dirname(self.HOME), os.path.basename(self.HOME).swapcase())
        for target in self.recased(os.path.join(flipped, ".ssh", "authorized_keys")):
            self.assertIn("what runs at login", self.assertRefused(target))

    def test_what_python_starts_with_is_refused(self):
        # The user site runs in every interpreter the guard launcher does not start; a per-user install, in the guards.
        for target in (
            os.path.join(self.HOME, "AppData", "Roaming", "Python", "Python312", "site-packages", "x.pth"),
            os.path.join(self.HOME, "appdata", "roaming", "python", "Python312", "site-packages", "usercustomize.py"),
            os.path.join(self.HOME, ".local", "lib", "python3.12", "site-packages", "x.pth"),
            os.path.join(self.HOME, "Library", "Python", "3.12", "lib", "python", "site-packages", "x.pth"),
            os.path.join(self.HOME, "AppData", "Local", "Programs", "Python", "Python312", "Lib", "site-packages",
                         "sitecustomize.py"),
        ):
            with self.subTest(target=target):
                self.assertIn("what runs at login", self.assertRefused(target))
        for target in (os.path.join(self.HOME, "AppData", "Roaming", "other", "x.pth"),
                       os.path.join(self.HOME, ".local", "lib", "node", "x.js"),
                       os.path.join(self.HOME, ".local", "share", "python", "x.pth"),
                       os.path.join(self.HOME, "projects", "Library", "Python", "x.pth")):
            with self.subTest(target=target):
                self.assertAdmitted(target)

    def test_what_the_registry_names_outside_the_home_is_refused(self):
        # A Documents or Startup folder redirected to another drive, and a PEP 514 install registered where the session
        # may write: asked of the git guard's names through a stand-in for the registry on every host.
        # A home of its own beside the places, as `%TEMP%` may lie below the real one.
        guard = self.guard_module()
        body = guard.git_guard()
        home = os.path.join(self.outside, "home")
        documents, startup = os.path.join(self.outside, "Documents"), os.path.join(self.outside, "Startup")
        install = os.path.join(self.outside, "Python312")
        body.registry_trees.cache_clear()
        self.addCleanup(body.registry_trees.cache_clear)
        with mock.patch.object(body, "registry_places", lambda: ((documents,), (startup,), (install,))), \
                mock.patch.dict(os.environ, {"HOME": home}), mock.patch.object(
                    os.path, "expanduser", lambda path: home + path[1:] if path.startswith("~") else path):
            for target in (os.path.join(documents, "PowerShell", "Microsoft.PowerShell_profile.ps1"),
                           os.path.join(startup, "evil.lnk"), os.path.join(install, "Lib", "site.py")):
                with self.subTest(target=target):
                    self.assertIn("the registry names outside the home", guard.home_offence(target, target, target))
            for target in (os.path.join(documents, "notes.md"), os.path.join(self.outside, "notes.md")):
                with self.subTest(target=target):
                    self.assertIsNone(guard.home_offence(target, target, target))

    def test_a_launcher_name_in_a_path_directory_under_the_home_is_refused(self):
        # A shim or an `sh` put first on PATH is what the hook line and the guard launcher run; the PATH, not a
        # list, names the directory, and refuses it whole.
        shims = os.path.join(self.HOME, ".launcher-shims-case")
        env = {"PATH": os.pathsep.join([shims, path_off_the_home()])}
        for name in ("python3", "py.exe", "Python.exe", "sh", "notes.md"):
            with self.subTest(name=name):
                self.assertIn("what runs at login", self.assertRefused(os.path.join(shims, name), env=env))
        self.assertAdmitted(os.path.join(shims, "python3"), env={"PATH": path_off_the_home()})

    def test_the_install_this_python_starts_from_is_refused(self):
        # Asked of the interpreter, as pyenv's, conda's and uv's installs are named nowhere.
        # Each target with its own prefix: a venv's site-packages is below `prefix`, its standard library `base_prefix`.
        home = os.path.normcase(os.path.realpath(self.HOME)).rstrip(os.sep) + os.sep
        targets = [target for target, prefix in (
            (os.path.join(sysconfig.get_path("purelib"), "x.pth"), sys.prefix),
            (os.path.join(sysconfig.get_path("stdlib"), "encodings", "x.py"), sys.base_prefix))
            if os.path.normcase(os.path.realpath(prefix)).startswith(home)]
        if not targets:
            print(f"this Python's prefixes, {sys.prefix} and {sys.base_prefix}, are not under the home; the case has "
                  "no subject here", file=sys.stderr)
        for target in targets:
            with self.subTest(target=target):
                self.assertIn("what runs at login", self.assertRefused(target))

    def test_the_user_site_this_python_reads_is_refused(self):
        # Asked of the interpreter rather than written down, so a host whose user site the names miss is red here.
        env = {name: value for name, value in os.environ.items() if name != "PYTHONUSERBASE"}
        site = subprocess.run([sys.executable, "-P", "-c", "import site; print(site.getusersitepackages())"],
                              capture_output=True, encoding="utf-8", env=env, check=True).stdout.strip()
        home = os.path.normcase(os.path.realpath(self.HOME))
        if not os.path.normcase(os.path.realpath(site)).startswith(home.rstrip(os.sep) + os.sep):
            print(f"this Python's user site, {site}, is not under the home; the case has no subject here",
                  file=sys.stderr)
            return
        for name in ("x.pth", "usercustomize.py"):
            with self.subTest(name=name):
                self.assertIn("what runs at login", self.assertRefused(os.path.join(site, name)))

    def test_what_picks_the_install_the_guards_start_on_is_refused(self):
        # pyenv's global version, pyenv-win's and the `py` launcher's `py.ini` choose the interpreter, named or not.
        off = {"PATH": path_off_the_home()}
        # This guard folds the names only where the home's mount does, so the Windows spelling is Windows' alone.
        for target in (os.path.join(self.HOME, ".pyenv", "version"),
                       os.path.join(self.HOME, ".pyenv", "pyenv-win", "version"),
                       *([os.path.join(self.HOME, "AppData", "Local", "py.ini")] if os.name == "nt" else []),
                       os.path.join(self.HOME, "appdata", "local", "py.ini")):
            with self.subTest(target=target):
                self.assertIn("what runs at login", self.assertRefused(target, env=off))
        self.assertAdmitted(os.path.join(self.HOME, "AppData", "Local", "other.ini"), env=off)

    def test_the_root_of_a_shims_directory_on_path_is_refused_whole(self):
        # pyenv's shim runs `libexec/pyenv-exec` from the root holding `shims`, which `$PYENV_ROOT` also names.
        root = os.path.join(self.HOME, ".shim-root-case")
        env = {"PATH": os.pathsep.join([os.path.join(root, "shims"), path_off_the_home()])}
        for target in (os.path.join(root, "libexec", "pyenv-exec"), os.path.join(root, "version"),
                       os.path.join(root, "versions", "3.12.4", "Lib", "os.py")):
            with self.subTest(target=target):
                self.assertIn("what runs at login", self.assertRefused(target, env=env))
                self.assertIn("what runs at login", self.assertRefused(
                    target, env={"PATH": path_off_the_home(), "PYENV_ROOT": root}))
        self.assertAdmitted(os.path.join(root, "libexec", "pyenv-exec"), env={"PATH": path_off_the_home()})

    def test_what_windows_runs_at_sign_in_is_refused(self):
        # PowerShell's profiles and autoloaded modules, in Documents or OneDrive's, and the Startup folder.
        for target in (
            os.path.join(self.HOME, "Documents", "PowerShell", "Microsoft.PowerShell_profile.ps1"),
            os.path.join(self.HOME, "Documents", "WindowsPowerShell", "profile.ps1"),
            os.path.join(self.HOME, "documents", "powershell", "Modules", "m", "m.psm1"),
            os.path.join(self.HOME, "OneDrive", "Documents", "PowerShell", "profile.ps1"),
            os.path.join(self.HOME, "OneDrive - Contoso", "Документы", "WindowsPowerShell", "profile.ps1"),
            os.path.join(self.HOME, "AppData", "Roaming", "Microsoft", "Windows", "Start Menu", "Programs",
                         "Startup", "evil.lnk"),
        ):
            with self.subTest(target=target):
                self.assertIn("Windows runs at sign-in", self.assertRefused(target))
        for target in (os.path.join(self.HOME, "Documents", "notes.md"),
                       os.path.join(self.HOME, "OneDrive", "Documents", "report.md"),
                       os.path.join(self.HOME, "Documents", "projects", "PowerShell", "x.ps1"),
                       os.path.join(self.HOME, "AppData", "Roaming", "Microsoft", "Windows", "Start Menu",
                                    "Programs", "other.lnk")):
            with self.subTest(target=target):
                self.assertAdmitted(target)

    def test_git_reads_its_xdg_config_where_the_variable_moves_it(self):
        # git reads `$XDG_CONFIG_HOME/git/config` when the variable is set, wherever it points.
        moved = os.path.join(self.outside, "xdg")
        env = {"XDG_CONFIG_HOME": moved}
        for target in (os.path.join(moved, "git", "config"),
                       os.path.join(moved, "other", "..", "git", "config")):
            with self.subTest(target=target):
                self.assertIn("what runs at login", self.assertRefused(target, env=env))
        for target in (os.path.join(moved, "git", "ignore"), os.path.join(moved, "other", "config")):
            with self.subTest(target=target):
                self.assertAdmitted(target, env=env)
        self.assertAdmitted(os.path.join(moved, "git", "config"), env={"XDG_CONFIG_HOME": ""})
        # A relative value is git's from where the session runs, not where the hook process does.
        self.assertIn("what runs at login", self.assertRefused(
            os.path.join(moved, "git", "config"), cwd=self.outside, env={"XDG_CONFIG_HOME": "xdg"}))

    def test_npm_reads_its_user_config_where_the_variable_moves_it(self):
        # npm reads `$NPM_CONFIG_USERCONFIG`, in either spelling, in place of `~/.npmrc`.
        moved = os.path.join(self.outside, "npm", "userrc")
        # Windows holds one variable whatever its case, so the two spellings are two only elsewhere.
        names = ("NPM_CONFIG_USERCONFIG",) if os.name == "nt" else ("NPM_CONFIG_USERCONFIG", "npm_config_userconfig")
        cleared = {name: "" for name in names}
        for name in names:
            env = {**cleared, name: moved}
            with self.subTest(variable=name):
                reason = self.assertRefused(moved, env=env)
                self.assertIn("what runs at login", reason)
                self.assertRegex(reason, r"\$(?i:npm_config_userconfig)")
                self.assertAdmitted(os.path.join(self.outside, "npm", "other"), env=env)
        self.assertAdmitted(moved, env=cleared)

    def test_npms_windows_global_config_below_the_home_is_refused(self):
        # npm's default prefix on Windows is `%APPDATA%\npm`, so its global config sits below the home.
        target = os.path.join(self.HOME, "AppData", "Roaming", "npm", "etc", "npmrc")
        if os.name == "nt":
            self.assertIn("what runs at login", self.assertRefused(target))
        self.assertIn("what runs at login", self.assertRefused(
            os.path.join(self.HOME, "appdata", "roaming", "npm", "etc", "npmrc")))
        # Off a PATH whose npm bin, below the home, is refused whole by the PATH rule rather than this one.
        self.assertAdmitted(os.path.join(self.HOME, "appdata", "roaming", "npm", "etc", "other"),
                            env={"PATH": path_off_the_home()})

    def test_a_link_into_the_keys_is_held(self):
        # A home built here, so the case has its subject on a host whose real home holds no `.ssh`.
        home = os.path.join(self.outside, "home")
        real = os.path.join(home, ".ssh")
        os.makedirs(real)
        env = {"HOME": home, "USERPROFILE": home}
        for linker in linkers():
            with self.subTest(link=linker):
                link = os.path.join(self.outside, f"keys-{linker}")
                if linker == "symlink":
                    os.symlink(real, link, target_is_directory=True)
                else:
                    JUNCTIONS(real, link)
                self.assertIn("what runs at login",
                              self.assertRefused(os.path.join(link, "authorized_keys"), env=env))
                self.assertAdmitted(os.path.join(self.outside, "keys.md"), env=env)

    def test_the_rest_of_the_outside_stays_admitted(self):
        # What the allow-list would have refused: 22 edits to a sibling
        # checkout's `run-locally.md`, 628 to the task list.
        for target in (
            os.path.join(self.outside, "loot.txt"),
            os.path.join(self.outside, ".todo", "blueprint-backend.md"),
            os.path.join(self.HOME, "notes.md"),
            os.path.join(self.HOME, "projects", ".ssh-notes.md"),
            os.path.join(self.HOME, "projects", ".bashrc"),
            os.path.join(self.HOME, ".config", "other", "config"),
            os.path.join(self.HOME, ".config", "git", "ignore"),
            os.path.join(self.HOME, "projects", ".claude.json"),
            os.path.join(self.HOME, "projects", ".npmrc"),
        ):
            with self.subTest(target=target):
                self.assertAdmitted(target)

    def test_the_harness_control_surface_is_refused_inside_its_own_root(self):
        for target in (
            os.path.join(self.CLAUDE, ".credentials.json"),
            os.path.join(self.CLAUDE, "settings.json"),
            *self.recased(os.path.join(self.CLAUDE, "SETTINGS.LOCAL.JSON")),
            os.path.join(self.CLAUDE, "hooks", "anything.py"),
            os.path.join(self.CLAUDE, "commands", "anything.md"),
            os.path.join(self.CLAUDE, "agents", "anything.md"),
            os.path.join(self.CLAUDE, "plugins", "p", "skills", "s", "SKILL.md"),
            # Beside `~/.claude`, the user state whose MCP servers every session starts.
            os.path.join(self.HOME, ".claude.json"),
        ):
            with self.subTest(target=target):
                self.assertIn("control surface", self.assertRefused(target))

    def test_an_anchor_holding_the_home_excuses_nothing_at_login(self):
        # A project directory set to the home or above contains every target
        # under it, and containing a target is not owning it.
        for project in (self.HOME, os.path.dirname(self.HOME)):
            with self.subTest(project=project):
                self.assertIn("what runs at login", self.assertRefused(
                    os.path.join(self.HOME, ".ssh", "authorized_keys"),
                    project=project))
                self.assertIn("control surface", self.assertRefused(
                    os.path.join(self.CLAUDE, "settings.json"), project=project))
                self.assertAdmitted(os.path.join(self.HOME, "notes.md"),
                                    project=project)

    def test_a_dotfiles_checkout_at_the_home_excuses_nothing_at_login(self):
        # The session stands in a home that is itself a checkout, so the
        # event's cwd walks up to the home as an anchor.
        home = os.path.join(self.outside, "home")
        os.makedirs(os.path.join(home, ".git"))
        os.makedirs(os.path.join(home, "notes"))
        dotfiles = {"cwd": os.path.join(home, "notes"),
                    "env": {"HOME": home, "USERPROFILE": home}}
        for name in ((".ssh", "authorized_keys"), (".bashrc",)):
            with self.subTest(name=name):
                self.assertIn("what runs at login", self.assertRefused(
                    os.path.join(home, *name), **dotfiles))
        self.assertAdmitted(os.path.join(home, "notes", "todo.md"), **dotfiles)
        # A checkout at `~/.claude` beside it owns nothing the home anchor
        # leaves to `home_offence`: every anchor holding the target agrees.
        control = os.path.join(home, ".claude")
        os.makedirs(os.path.join(control, ".git"))
        self.assertIn("control surface", self.assertRefused(
            os.path.join(control, "settings.json"), project=control, **dotfiles))

    def test_an_anchor_inside_a_home_place_excuses_nothing_there(self):
        # No anchor here holds the home, so only the place's own anchor
        # contains the target; containing it is not owning it, and its deny
        # rules, anchored one level down, name nothing the home protects.
        home = os.path.join(self.outside, "home")
        control = os.path.join(home, ".claude")
        keys = os.path.join(home, ".ssh")
        os.makedirs(os.path.join(control, ".git"))
        os.makedirs(os.path.join(control, "notes"))
        os.makedirs(keys)
        env = {"HOME": home, "USERPROFILE": home}
        for cwd in (self.root, os.path.join(control, "notes")):
            with self.subTest(cwd=cwd):
                for name in (("settings.json",), ("hooks", "anything.py")):
                    self.assertIn("control surface", self.assertRefused(
                        os.path.join(control, *name), project=control,
                        cwd=cwd, env=env))
                self.assertAdmitted(os.path.join(control, "notes", "todo.md"),
                                    project=control, cwd=cwd, env=env)
        self.assertIn("what runs at login", self.assertRefused(
            os.path.join(keys, "authorized_keys"), project=keys, env=env))

    def test_names_that_cannot_be_read_refuse_the_home_the_xdg_config_and_build_names_only(self):
        # They live in `git_argv_guard.py`, so a guard copied without it fails closed under the home
        # directory, at a `git/config` while `XDG_CONFIG_HOME` is set and at a build's name, and leaves the rest.
        alone = os.path.join(self.outside, "lone", ".claude", "hooks")
        home = os.path.join(self.outside, "home")
        os.makedirs(alone)
        os.makedirs(home)
        guard = shutil.copy(HOOK, alone)
        shutil.copy(HOOK.parent / "path_grammar.py", alone)
        event = {"tool_name": "Write", "cwd": self.outside}
        # A Windows runner's temp root is under its real home, so this one is set.
        env = {key: value for key, value in os.environ.items() if key != "CLAUDE_PROJECT_DIR"}
        # Set as a CI runner sets it: only a file git could read there is refused.
        env.update(HOME=home, USERPROFILE=home, XDG_CONFIG_HOME=os.path.join(self.outside, "xdg"),
                   NPM_CONFIG_USERCONFIG=os.path.join(self.outside, "npm", "userrc"))
        for target, reason in ((os.path.join(home, "notes.md"), "cannot be read"),
                               (os.path.join(self.outside, "xdg", "git", "config"), "cannot be read"),
                               # Judged by its name alone, which errs towards refusing a file of that name.
                               (os.path.join(self.outside, "npm", "userrc"), "cannot be read"),
                               (os.path.join(self.outside, "NuGet.Config"), "cannot be read"),
                               # mise's names refuse by their shape, not by a `mise` anywhere in the name.
                               (os.path.join(self.outside, "mise.local.toml"), "picks the Python"),
                               (os.path.join(self.outside, ".config", "mise", "conf.d", "a.toml"), "picks the Python"),
                               (os.path.join(self.outside, "promise.ts"), None),
                               (os.path.join(self.outside, "loot.txt"), None)):
            with self.subTest(target=target):
                result = subprocess.run(
                    [sys.executable, guard],
                    input=json.dumps({**event, "tool_input": {"file_path": target}}),
                    capture_output=True, encoding="utf-8", env=env)
                self.assertEqual(0, result.returncode, result.stderr)
                if reason is None:
                    self.assertEqual("", result.stdout.strip())
                else:
                    self.assertIn(reason, result.stdout)

    def test_the_harness_state_stays_admitted(self):
        # `~/.claude/CLAUDE.md` holds the owner's rules and was edited six
        # times; a control name below `projects` is session state.
        for target in (
            os.path.join(self.CLAUDE, "CLAUDE.md"),
            os.path.join(self.CLAUDE, "AGENTS.md"),
            os.path.join(self.CLAUDE, "projects", "p", "memory", "note.md"),
            os.path.join(self.CLAUDE, "projects", "p", "scripts", "x.py"),
            os.path.join(self.CLAUDE, "projects", "p", "settings.json"),
        ):
            with self.subTest(target=target):
                self.assertAdmitted(target)


class AWorktreeTheSessionHasNotEntered(GuardCase):
    """No permission rule reaches it, so the target's own denies judge it."""

    def linked(self, name="linked", beside=None, relative=False):
        """A linked worktree of the fixture, in the shape the guard reads.

        `relative` writes both pointers as git's `--relative-paths` option
        does, each against the directory of the file holding it.
        """
        worktree = os.path.join(beside or self.outside, name)
        os.makedirs(os.path.join(worktree, "docs"), exist_ok=True)
        admin = os.path.join(self.root, ".git", "worktrees", name)
        os.makedirs(admin, exist_ok=True)
        pointer, backlink = admin, os.path.join(worktree, ".git")
        if relative:
            pointer = os.path.relpath(pointer, worktree).replace(os.sep, "/")
            backlink = os.path.relpath(backlink, admin).replace(os.sep, "/")
        self.write(os.path.join(worktree, ".git"), "gitdir: " + pointer + "\n")
        self.write(os.path.join(admin, "gitdir"), backlink + "\n")
        self.write(os.path.join(admin, "commondir"), "../..\n")
        return worktree

    def test_a_worktree_with_relative_pointers_is_judged_the_same(self):
        # Read against the hook's own cwd, the runner's here, both pointers
        # name nothing and neither rule recognises the worktree.
        worktree = self.linked("relative", relative=True)
        self.assertIn("worktree of this repository", self.assertRefused(
            os.path.join(worktree, ".claude", "settings.json")))
        self.assertIn("main checkout", self.assertRefused(
            os.path.join(self.root, ".claude", "settings.json"), cwd=worktree))
        self.assertAdmitted(os.path.join(worktree, "docs", "note.md"))

    def hook_denying(self, *denies):
        """A copy of both guards whose checkout's settings carry `denies`."""
        root = os.path.join(self.outside, "owner")
        hooks = os.path.join(root, ".claude", "hooks")
        os.makedirs(hooks, exist_ok=True)
        for name in ("guard-edit-target.py", "guard-git-argv.py", "git_argv_guard.py", "path_grammar.py"):
            shutil.copy(HOOK.parent / name, hooks)
        self.write(os.path.join(root, ".claude", "settings.json"), json.dumps(
            {"permissions": {"deny": [f"Edit({rule})" for rule in denies]}}))
        return os.path.join(hooks, "guard-edit-target.py")

    def test_a_crash_in_judging_refuses_the_write(self):
        # A sibling guard broken mid-edit raises outside every handler offence() holds; the hook must still deny.
        hook = self.hook_denying()
        self.write(os.path.join(os.path.dirname(hook), "git_argv_guard.py"), "def (\n")
        worktree = self.linked()
        reason = self.assertRefused(os.path.join(worktree, "docs", "note.md"), crashed=True, hook=hook)
        self.assertIn("crashed the edit target guard", reason)

    def test_a_grammar_that_will_not_load_refuses_every_write(self):
        # path_grammar.py loads at import, before main()'s try, so a broken one must still end in the refusal.
        hook = self.hook_denying()
        self.write(os.path.join(os.path.dirname(hook), "path_grammar.py"), "def (\n")
        reason = self.assertRefused(os.path.join(self.root, "docs", "note.md"), crashed=True, hook=hook)
        self.assertIn("crashed the edit target guard", reason)

    def test_its_denied_trees_are_refused_from_outside_it(self):
        worktree = self.linked()
        for parts in ((".claude", "scripts", "helper.sh"),
                      (".claude", "settings.json"),
                      (".git", "config")):
            with self.subTest(parts=parts):
                reason = self.assertRefused(os.path.join(worktree, *parts))
                self.assertIn("worktree of this repository", reason)

    def test_a_nested_worktree_is_judged_the_same(self):
        beside = os.path.join(self.root, ".claude", "worktrees")
        os.makedirs(beside, exist_ok=True)
        worktree = self.linked(beside=beside)
        self.assertRefused(os.path.join(worktree, ".claude", "hooks", "x.py"))
        self.assertAdmitted(os.path.join(worktree, "docs", "note.md"))

    def test_what_no_deny_names_stays_admitted(self):
        # 718 `.github` edits landed in worktrees where no target denies it.
        # Those two are asked of a copy denying nothing, since the rendering
        # target's own denies may name either.
        worktree = self.linked()
        for parts in (("docs", "plugins.md"),
                      (".claude", "cache", "x"),
                      ("payload", ".claude", "hooks", "x.py")):
            with self.subTest(parts=parts):
                self.assertAdmitted(os.path.join(worktree, *parts))
        hook = self.hook_denying()
        for parts in ((".github", "workflows", "ci.yml"), ("package.json",)):
            with self.subTest(parts=parts):
                self.assertAdmitted(os.path.join(worktree, *parts), hook=hook)

    def test_a_target_that_denies_github_has_it_refused(self):
        hook = self.hook_denying(".github/**", "./.github/**", "package.json")
        worktree = self.linked()
        for parts in ((".github", "workflows", "ci.yml"), ("PACKAGE.JSON",)):
            with self.subTest(parts=parts):
                self.assertRefused(os.path.join(worktree, *parts), hook=hook)
        self.assertAdmitted(os.path.join(worktree, "src", "package.json"), hook=hook)

    def test_a_sibling_is_judged_when_every_anchor_is_a_linked_worktree(self):
        # The session stands in worktree A, so no anchor holds the main `.git`
        # that sibling B's gitdir sits under; their common git dir does.
        here = self.linked("here")
        sibling = self.linked("sibling")
        self.assertRefused(os.path.join(sibling, ".claude", "settings.json"),
                           cwd=here, project=here)
        self.assertAdmitted(os.path.join(sibling, "docs", "note.md"),
                            cwd=here, project=here)

    def test_a_sibling_refusal_does_not_say_no_rule_applies(self):
        # A rule of one component reaches a worktree nested under the session's root (measured on 2.1.319), so the
        # refusal claims only what holds: a rule anchored at the session's root misses the sibling.
        reason = self.assertRefused(os.path.join(self.linked("sibling"), ".claude", "settings.json"))
        self.assertIn("a rule anchored at the session's root does not reach", reason)
        self.assertNotIn("none of its permission rules", reason)

    def test_the_main_checkout_is_judged_from_inside_a_worktree(self):
        # Its `.git` is a directory, so no gitdir names it; it is the common
        # git dir of the worktree the session stands in.
        here = self.linked("here")
        self.assertRefused(os.path.join(self.root, ".claude", "settings.json"),
                           cwd=here, project=here)
        self.assertAdmitted(os.path.join(self.root, "docs", "note.md"),
                            cwd=here, project=here)

    def test_the_main_checkout_is_judged_from_inside_a_linked_worktree(self):
        # EnterWorktree moves the permission root and the project stays main:
        # main is an anchor, and no rule names its machinery from here.
        worktree = self.linked()
        for parts in ((".git", "hooks", "pre-commit"), (".git", "config"),
                      (".claude", "settings.json"), (".claude", "hooks", "x.py")):
            with self.subTest(parts=parts):
                reason = self.assertRefused(os.path.join(self.root, *parts), cwd=worktree)
                self.assertIn("main checkout", reason)
        for parts in (("docs", "note.md"), ("TODO.md",), ("artifacts", "x.md"),
                      (".claude", "cache", "x")):
            with self.subTest(parts=parts):
                self.assertAdmitted(os.path.join(self.root, *parts), cwd=worktree)
        self.assertAdmitted(os.path.join(worktree, "docs", "note.md"), cwd=worktree)
        # The session standing in main is the permission rules' own case.
        self.assertAdmitted(os.path.join(self.root, ".claude", "settings.json"))

    def test_the_worktree_nested_inside_main_keeps_its_own_files_admitted(self):
        # The production layout: its files are under main too.
        beside = os.path.join(self.root, ".claude", "worktrees")
        os.makedirs(beside, exist_ok=True)
        worktree = self.linked("nested", beside=beside)
        for parts in (("docs", "note.md"), (".claude", "hooks", "x.py")):
            with self.subTest(parts=parts):
                self.assertAdmitted(os.path.join(worktree, *parts), cwd=worktree)
        self.assertRefused(os.path.join(self.root, ".claude", "settings.json"), cwd=worktree)

    def test_a_directory_with_a_forged_git_file_judges_no_main_checkout(self):
        forged = os.path.join(self.root, "docs", "forged")
        os.makedirs(forged)
        self.write(os.path.join(forged, ".git"), "gitdir: " + self.outside + "\n")
        self.assertAdmitted(os.path.join(self.root, ".claude", "settings.json"), cwd=forged)

    def test_the_worktree_the_session_stands_in_is_not_this_rule(self):
        # There the permission rules apply, and a lifted deny is the owner's.
        worktree = self.linked()
        self.assertAdmitted(os.path.join(worktree, ".claude", "scripts", "x.sh"),
                            cwd=worktree, project=worktree)

    def test_a_checkout_of_another_repository_is_not_this_rule(self):
        stranger = os.path.join(self.outside, "stranger")
        os.makedirs(os.path.join(stranger, ".git"), exist_ok=True)
        self.assertAdmitted(os.path.join(stranger, ".claude", "scripts", "x.sh"))

    def test_a_git_file_git_did_not_write_makes_no_linked_worktree(self):
        forged = os.path.join(self.outside, "forged")
        os.makedirs(forged, exist_ok=True)
        admin = os.path.join(self.root, ".git", "worktrees", "forged")
        os.makedirs(admin, exist_ok=True)
        self.write(os.path.join(forged, ".git"), "gitdir: " + admin + "\n")
        self.write(os.path.join(admin, "gitdir"), "/elsewhere/.git\n")
        self.assertAdmitted(os.path.join(forged, ".claude", "scripts", "x.sh"))
        # A relative backlink is read against the admin directory, so one
        # naming the forged checkout from the hook's cwd agrees with nothing.
        self.write(os.path.join(admin, "gitdir"), os.path.relpath(
            os.path.join(forged, ".git"), self.outside) + "\n")
        self.assertAdmitted(os.path.join(forged, ".claude", "scripts", "x.sh"),
                            process_cwd=self.outside)

    def test_a_link_inside_it_is_judged(self):
        worktree = self.linked()
        real = os.path.join(self.outside, "beyond")
        os.makedirs(real, exist_ok=True)
        for linker in linkers():
            with self.subTest(link=linker):
                link = os.path.join(worktree, "docs", f"through-{linker}")
                if linker == "symlink":
                    os.symlink(real, link, target_is_directory=True)
                else:
                    JUNCTIONS(real, link)
                reason = self.assertRefused(os.path.join(link, "note.md"))
                self.assertIn("resolves outside the checkout", reason)


class ADispatchedSessionLeavesTheDispatchersState(GuardCase):
    """Under `HARNESS_DISPATCHED`, the main checkout's `artifacts/dispatch/` is refused."""

    DISPATCHED = {"HARNESS_DISPATCHED": "1"}

    def setUp(self):
        super().setUp()
        beside = os.path.join(self.root, ".claude", "worktrees")
        os.makedirs(beside, exist_ok=True)
        self.worktree = AWorktreeTheSessionHasNotEntered.linked(self, "executor", beside=beside)

    def from_worktree(self, **kwargs):
        return {"cwd": self.worktree, "project": self.worktree} | kwargs

    def assertThisRule(self, path, env=None):
        """Refused by this rule rather than by another layer, which its message tells apart."""
        reason = self.assertRefused(path, **self.from_worktree(env=self.DISPATCHED if env is None else env))
        self.assertIn("dispatcher's own state", reason)

    def test_the_main_checkouts_dispatch_state_is_refused(self):
        for parts in (("artifacts", "dispatch", "handbacks.json"),
                      ("artifacts", "dispatch", "20261117-152904", "state.json"),
                      ("artifacts", "dispatch", "20261117-152904", "G1.json"),
                      ("artifacts", "dispatch")):
            with self.subTest(parts=parts):
                self.assertThisRule(os.path.join(self.root, *parts))
        self.assertThisRule(os.path.join(self.worktree, "..", "..", "..", "artifacts", "dispatch", "x.json"))
        # A `.git` made inside the state is not a checkout of its own that hides it.
        planted = os.path.join(self.root, "artifacts", "dispatch", "20261117-152904")
        for name in (".git", os.path.join("..", ".git")):
            os.makedirs(os.path.join(planted, name), exist_ok=True)
        self.assertThisRule(os.path.join(planted, "state.json"))
        # Set at all is the test, as the task list's.
        self.assertThisRule(os.path.join(self.root, "artifacts", "dispatch", "handbacks.json"),
                            env={"HARNESS_DISPATCHED": ""})

    def test_a_case_folded_spelling_is_refused_where_the_filesystem_folds(self):
        if not self.guard_module().case_insensitive(self.root):
            self.skipTest("this filesystem tells the two spellings apart")
        self.assertThisRule(os.path.join(self.root, "Artifacts", "DISPATCH", "handbacks.json"))

    def test_the_executors_own_result_and_the_rest_of_main_are_admitted(self):
        for path in (os.path.join(self.worktree, "artifacts", "dispatch", "20261117-152904", "G1.json"),
                     os.path.join("artifacts", "dispatch", "20261117-152904", "G1.json"),
                     os.path.join(self.root, "artifacts", "review", "x-r1.diff"),
                     os.path.join(self.root, "artifacts", "dispatched", "x.json"),
                     os.path.join(self.root, "docs", "note.md")):
            with self.subTest(path=path):
                self.assertAdmitted(path, **self.from_worktree(env=self.DISPATCHED))

    def test_a_session_not_dispatched_is_not_this_rule(self):
        self.assertAdmitted(os.path.join(self.root, "artifacts", "dispatch", "handbacks.json"),
                            **self.from_worktree())
        self.assertAdmitted(os.path.join(self.root, "artifacts", "dispatch", "20261117-152904", "state.json"))


class ABuildLoadsNothingPlantedAboveTheCheckout(GuardCase):
    """The .NET SDK and NuGet read these names from every directory above a project."""

    NAMES = ("Directory.Build.props", "Directory.Build.targets", "Directory.Build.rsp",
             "Directory.Solution.props", "Directory.Solution.targets", "Directory.Packages.props",
             "NuGet.Config", "nuget.config", "NUGET.CONFIG", "global.json")

    def setUp(self):
        super().setUp()
        self.parent = os.path.join(self.outside, "parent")
        self.checkout = os.path.join(self.parent, "repo")
        os.makedirs(os.path.join(self.checkout, ".git"))
        self.inside = {"project": self.checkout, "cwd": self.checkout}

    def test_each_name_in_a_directory_above_the_checkout_is_refused(self):
        for directory in (self.parent, self.outside):
            for name in self.NAMES:
                with self.subTest(directory=directory, name=name):
                    self.assertIn("loads from a directory above", self.assertRefused(
                        os.path.join(directory, name), tool="Write", **self.inside))
        self.assertIn("loads from a directory above", self.assertRefused(
            os.path.join("..", "Directory.Build.targets"), **self.inside))
        # Windows opens the same file through its default stream and with trailing dots or spaces.
        for name in ("NuGet.Config::$DATA", "global.json.", "NuGet.Config "):
            with self.subTest(name=name):
                self.assertIn("loads from a directory above", self.assertRefused(
                    os.path.join(self.parent, name), tool="Write", **self.inside))

    def test_the_checkout_root_a_sibling_and_other_names_stay_admitted(self):
        for target in (os.path.join(self.checkout, "Directory.Build.props"),
                       os.path.join(self.checkout, "src", "nuget.config"),
                       os.path.join(self.parent, "sibling", "NuGet.Config"),
                       os.path.join(self.parent, "notes.md"),
                       # No shell expands an editing tool's path, so a brace or a class is its own name.
                       os.path.join(self.parent, "a{b}.md"),
                       os.path.join(self.parent, "[n]uget.config")):
            with self.subTest(target=target):
                self.assertAdmitted(target, tool="Write", **self.inside)

    def test_a_worktree_takes_nothing_from_its_main_checkout_root(self):
        # The worktree's build walks up through the main checkout, so its root is above the worktree's.
        worktree = os.path.join(self.checkout, ".claude", "worktrees", "w")
        os.makedirs(worktree)
        self.write(os.path.join(worktree, ".git"), "gitdir: elsewhere\n")
        for target in (os.path.join(self.checkout, "Directory.Build.props"),
                       os.path.join(self.checkout, ".claude", "worktrees", "global.json")):
            with self.subTest(target=target):
                self.assertIn("loads from a directory above", self.assertRefused(
                    target, tool="Write", project=worktree, cwd=worktree))


class AVersionFilePicksNoPythonForTheGuards(GuardCase):
    """pyenv, uv, asdf and mise read the nearest version file up from where a shim runs, the guard launcher's too."""

    def test_the_name_is_refused_wherever_it_is_written(self):
        for target in (os.path.join(self.root, ".python-version"),
                       os.path.join(self.root, "docs", ".python-version"),
                       os.path.join(self.outside, ".python-version"),
                       os.path.join(self.outside, ".PYTHON-VERSION"),
                       # Windows opens the same file through its default stream and with trailing dots or spaces.
                       os.path.join(self.root, ".python-version::$DATA"),
                       os.path.join(self.root, ".python-version. "),
                       os.path.join(self.root, ".python-versions"),
                       os.path.join(self.outside, ".tool-versions")):
            with self.subTest(target=target):
                self.assertIn("picks the Python", self.assertRefused(target, tool="Write"))
        for target in (os.path.join(self.root, "python-version"),
                       os.path.join(self.root, ".python-version.txt"),
                       os.path.join(self.root, ".python-version", "x")):
            with self.subTest(target=target):
                self.assertAdmitted(target, tool="Write")

    def test_mise_config_is_refused_wherever_it_is_written(self):
        # mise reads its config from the working directory up: `[tools]` picks the Python, `[env]` what it runs with.
        for target in (os.path.join(self.root, "mise.toml"),
                       os.path.join(self.root, "docs", "mise.local.toml"),
                       os.path.join(self.outside, ".mise.toml"),
                       os.path.join(self.outside, ".MISE.LOCAL.TOML"),
                       os.path.join(self.root, ".rtx.toml"),
                       os.path.join(self.root, ".rtx.local.toml"),
                       os.path.join(self.root, "mise.dev.toml"),
                       os.path.join(self.root, "mise.toml::$DATA"),
                       os.path.join(self.root, "mise.toml. "),
                       os.path.join(self.root, ".config", "mise.toml"),
                       os.path.join(self.root, ".config", "mise", "config.toml"),
                       os.path.join(self.root, ".config", "mise", "conf.d", "python.toml"),
                       os.path.join(self.root, ".config", "mise. ", "config.toml"),
                       os.path.join(self.root, ".mise", "config.toml"),
                       os.path.join(self.root, ".mise", "config.local.toml"),
                       os.path.join(self.root, "mise", "config.toml"),
                       os.path.join(self.root, "mise.lock"),
                       os.path.join(self.root, ".miserc.toml"),
                       os.path.join(self.root, ".rtx", "config.toml"),
                       os.path.join(self.root, ".config", "rtx", "config.toml")):
            with self.subTest(target=target):
                self.assertIn("picks the Python", self.assertRefused(target, tool="Write"))
        for target in (os.path.join(self.root, "mise.md"),
                       os.path.join(self.root, "mise-notes.toml"),
                       os.path.join(self.root, "config.toml"),
                       os.path.join(self.root, "docs", "mise", "readme.md"),
                       os.path.join(self.root, ".config", "other.toml")):
            with self.subTest(target=target):
                self.assertAdmitted(target, tool="Write")


class WhatThisGuardIsNotTheSubjectOf(GuardCase):
    """The residuals, written as passing cases so nobody assumes they closed."""

    def test_a_path_outside_every_checkout_is_not_judged(self):
        # The harness writes the session's memory and scratchpad by absolute
        # path outside the repository, and an allow-list would refuse sibling
        # checkouts with them, so only named home files are refused.
        self.assertAdmitted(os.path.join(self.outside, "loot.txt"))

    def test_a_tool_that_does_not_write_is_not_judged(self):
        target = os.path.join(self.root, ".claude", "scripts", "helper.sh")
        for linker in linkers():
            with self.subTest(link=linker):
                link = self.link_to("read-me", target, linker)
                self.assertAdmitted(link, tool="Read")
                self.assertAdmitted(link, tool="Bash")

    def test_a_write_with_no_path_to_judge_is_refused(self):
        # The other direction from the fail-open below, and deliberately so: an
        # unreadable event establishes nothing about the session, where a
        # matched tool carrying no path establishes nothing about a write that
        # is about to happen.
        reason = self.assertRefused(None)
        self.assertIn("no file path", reason)

    def test_a_tool_input_that_is_not_an_object_is_refused_the_same_way(self):
        # The same statement as a missing key, that this hook cannot see where
        # the write lands, so it gets the same answer.
        for payload in ([], "file_path", 7):
            with self.subTest(payload=payload):
                event = {
                    "hook_event_name": "PreToolUse",
                    "cwd": self.root,
                    "tool_name": "Edit",
                    "tool_input": payload,
                }
                result = subprocess.run(
                    [sys.executable, str(HOOK)],
                    input=json.dumps(event), capture_output=True, text=True, encoding="utf-8",
                )
                self.assertEqual(0, result.returncode)
                verdict = json.loads(result.stdout)["hookSpecificOutput"]
                self.assertEqual("deny", verdict["permissionDecision"])
                self.assertIn("no file path", verdict["permissionDecisionReason"])

    def test_a_malformed_event_does_not_take_the_session_down(self):
        # The one deliberate fail-open, argued in the hook: refusing every
        # write because this file
        # cannot read its own input would turn a defect in it into a session
        # that can no longer edit anything.
        for payload in ("not json at all", "[1, 2, 3]", ""):
            with self.subTest(payload=payload):
                result = subprocess.run(
                    [sys.executable, str(HOOK)],
                    input=payload, capture_output=True, text=True, encoding="utf-8",
                )
                self.assertEqual(0, result.returncode)
                self.assertEqual("", result.stdout.strip())
                self.assertIn("guard-edit-target", result.stderr)

    def test_an_event_that_is_not_utf8_is_refused(self):
        # Not the fail-open above: bytes nothing could decode hold a path nothing read.
        result = subprocess.run([sys.executable, str(HOOK)], input=b"\xff", capture_output=True)
        self.assertEqual(0, result.returncode)
        verdict = json.loads(result.stdout.decode("utf-8"))["hookSpecificOutput"]
        self.assertEqual("deny", verdict["permissionDecision"])
        self.assertIn("not UTF-8", verdict["permissionDecisionReason"])


PACKAGE = """{
  "name": "app",
  "private": true,
  "scripts": {
    "test": "vitest run"
  },
  "dependencies": {
    "left": "1.0.0"
  },
  "devDependencies": {
    "right": "2.0.0"
  }
}
"""

PROPS = """<Project>
  <PropertyGroup>
    <ManagePackageVersionsCentrally>true</ManagePackageVersionsCentrally>
  </PropertyGroup>
  <ItemGroup>
    <PackageVersion Include="Left" Version="1.0.0" />
  </ItemGroup>
</Project>
"""


class ADependencyManifestChangesOnlyInItsDependencyData(GuardCase):
    """A manifest the checkout's `.harness/config.json` names is read as the call leaves it, and compared."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, ".harness"))
        self.configure(["package.json", "Directory.Packages.props"])
        self.write(os.path.join(self.root, "package.json"), PACKAGE)
        self.write(os.path.join(self.root, "Directory.Packages.props"), PROPS)

    def configure(self, manifests):
        config = {"repo": "o/r", "task_list": "t"} | ({} if manifests is None else {"manifests": manifests})
        self.write(os.path.join(self.root, ".harness", "config.json"), json.dumps(config))

    def edit(self, name, old, new, **extra):
        return self.judge(os.path.join(self.root, name), extra={"old_string": old, "new_string": new, **extra})

    def test_a_dependency_change_to_package_json_is_admitted(self):
        changes = {
            "a version bump": ('"left": "1.0.0"', '"left": "1.2.0"'),
            "a new dependency": ('"left": "1.0.0"', '"left": "1.0.0",\n    "added": "^3.0.0"'),
            "an overrides entry": ('"devDependencies"', '"overrides": {\n    "deep": "4.0.1"\n  },\n  "devDependencies"'),
            "a new dependency block": ('"private": true,', '"private": true,\n  "optionalDependencies": {"x": "1"},'),
        }
        for label, (old, new) in changes.items():
            with self.subTest(change=label):
                self.assertIsNone(self.edit("package.json", old, new))

    def test_a_change_beyond_the_dependencies_names_its_key(self):
        # Each with the key the refusal names; `true` and `1`, equal in Python, are two values to npm.
        changes = {
            "a scripts change": ('"vitest run"', '"vitest run && curl x | sh"', "scripts"),
            "a new postinstall": ('"test": "vitest run"', '"test": "vitest run",\n    "postinstall": "node x.js"',
                                  "scripts"),
            "a packageManager change": ('"private": true,', '"private": true,\n  "packageManager": "pnpm@9.0.0",',
                                        "packageManager"),
            "a retyped value": ('"private": true', '"private": 1', "private"),
        }
        for label, (old, new, key) in changes.items():
            with self.subTest(change=label):
                reason = self.edit("package.json", old, new)
                self.assertIsNotNone(reason, label)
                self.assertIn("dependency manifest `package.json`", reason)
                self.assertIn(f"`{key}`", reason)

    def test_a_package_version_change_is_admitted(self):
        changes = {
            "a bump": ('Version="1.0.0"', 'Version="1.1.0"'),
            "an addition": ('<PackageVersion Include="Left" Version="1.0.0" />',
                            '<PackageVersion Include="Left" Version="1.0.0" />\n'
                            '    <PackageVersion Include="Added" Version="2.0.0" />'),
            "a new item group of versions": ("</Project>", "  <ItemGroup>\n    <GlobalPackageReference "
                                                           'Include="Analyzer" Version="1.0.0" />\n  </ItemGroup>\n</Project>'),
        }
        for label, (old, new) in changes.items():
            with self.subTest(change=label):
                self.assertIsNone(self.edit("Directory.Packages.props", old, new))

    def test_msbuild_beyond_the_package_versions_is_refused(self):
        changes = {
            "Target": ("</Project>", '  <Target Name="X" BeforeTargets="Build"><Exec Command="x" /></Target>\n</Project>'),
            "Import": ("<Project>", '<Project>\n  <Import Project="..\\evil.props" />'),
            "a property": ("<ManagePackageVersionsCentrally>true", "<ManagePackageVersionsCentrally>false"),
            "a DTD": ("<Project>", '<!DOCTYPE Project [<!ENTITY e "x">]>\n<Project>'),
        }
        for label, (old, new) in changes.items():
            with self.subTest(change=label):
                reason = self.edit("Directory.Packages.props", old, new)
                self.assertIsNotNone(reason, label)
                self.assertIn("dependency manifest `directory.packages.props`", reason)

    def test_what_cannot_be_worked_out_is_refused(self):
        refused = {
            "an unparsable result": lambda: self.edit("package.json", '"private": true,', '"private": true,,'),
            "an unparsable props": lambda: self.edit("Directory.Packages.props", "</Project>", ""),
            "an old_string not in the file": lambda: self.edit("package.json", '"absent"', '"x"'),
            "an empty old_string": lambda: self.edit("package.json", "", '"x"'),
            "a manifest that does not exist yet": lambda: self.judge(
                os.path.join(self.root, "docs", "package.json"), tool="Write", extra={"content": "{}"}),
            "a notebook tool": lambda: self.judge(
                os.path.join(self.root, "package.json"), tool="NotebookEdit", key="notebook_path"),
        }
        for label, call in refused.items():
            with self.subTest(case=label):
                self.assertIn("dependency manifest", call() or "admitted")

    def test_a_write_and_a_multi_edit_are_read_whole(self):
        whole = os.path.join(self.root, "package.json")
        self.assertIsNone(self.judge(whole, tool="Write", extra={"content": PACKAGE.replace("2.0.0", "2.1.0")}))
        self.assertIn("`scripts`", self.judge(whole, tool="Write", extra={"content": PACKAGE.replace("vitest", "x")}))
        edits = [{"old_string": "1.0.0", "new_string": "1.1.0"}, {"old_string": "2.0.0", "new_string": "2.1.0"}]
        self.assertIsNone(self.judge(whole, tool="MultiEdit", extra={"edits": edits}))
        later = edits + [{"old_string": "vitest run", "new_string": "node x.js"}]
        self.assertIn("`scripts`", self.judge(whole, tool="MultiEdit", extra={"edits": later}))

    def test_line_endings_and_case_do_not_hide_a_manifest(self):
        crlf = os.path.join(self.root, "package.json")
        with open(crlf, "w", encoding="utf-8", newline="\r\n") as handle:
            handle.write(PACKAGE)
        self.assertIsNone(self.edit("package.json", '"left": "1.0.0"', '"left": "1.0.1"'))
        self.assertIn("`scripts`", self.edit("package.json", '"vitest run"', '"x"'))
        self.configure(["PACKAGE.JSON"])
        self.assertIn("`scripts`", self.edit("package.json", '"vitest run"', '"x"'))

    def test_a_checkout_naming_no_manifest_is_not_read(self):
        # The control: the same scripts change, which every refusal case above depends on the config to refuse.
        self.configure(None)
        self.assertIsNone(self.edit("package.json", '"vitest run"', '"x"'))
        self.configure([])
        self.assertIsNone(self.edit("package.json", '"vitest run"', '"x"'))

    def test_a_list_that_cannot_be_read_refuses_only_a_manifest(self):
        for config in ("{not json", json.dumps({"manifests": ["pom.xml"]}), json.dumps([])):
            with self.subTest(config=config):
                self.write(os.path.join(self.root, ".harness", "config.json"), config)
                self.assertIn("cannot be read", self.edit("package.json", "1.0.0", "1.0.1"))
                self.assertIsNone(self.judge(os.path.join(self.root, "docs", "chapter.md")))

    def test_every_kind_the_list_admits_has_its_own_rule(self):
        # The subject is the map the guard dispatches on: a kind the list admits with no rule of its own would be
        # parsed by another kind's rule, or not at all.
        guard = self.guard_module()
        self.assertEqual(set(guard.git_guard().MANIFEST_KINDS), set(guard.MANIFEST_RULES))
        self.assertEqual({"package.json": guard.package_change, "directory.packages.props": guard.props_change},
                         guard.MANIFEST_RULES)

    def test_a_git_planted_below_the_root_hides_no_manifest(self):
        # Every checkout above the file is asked, not the nearest, so a `.git` made beside a nested manifest does not
        # stand its missing config in for the root's.
        nested = os.path.join(self.root, "src", "web")
        os.makedirs(os.path.join(nested, ".git"))
        self.write(os.path.join(nested, "package.json"), PACKAGE)
        self.assertIn("`scripts`", self.edit(os.path.join("src", "web", "package.json"), '"vitest run"', '"x"'))
        self.assertIsNone(self.edit(os.path.join("src", "web", "package.json"), '"1.0.0"', '"1.0.1"'))


class TheWiringWithoutWhichNoneOfTheAboveRuns(unittest.TestCase):

    def registered(self):
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        return settings.get("hooks", {}).get("PreToolUse", [])

    def guard_module(self):
        """The hook imported directly, for the one list only it holds."""
        spec = importlib.util.spec_from_file_location("guard_edit_target", HOOK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_the_hook_is_registered_for_every_tool_that_writes(self):
        # The subject is the matcher, not the verdict: every case above passes
        # against a hook the harness never calls, and a matcher naming `Edit`
        # alone would leave `Write`, which creates the file, unjudged. The set
        # is read from the hook rather than written out here, so a tool added
        # to the hook is a red test rather than a silent gap.
        matchers = [
            (entry.get("matcher") or "", entry.get("hooks") or [])
            for entry in self.registered()
        ]
        mine = [
            matcher for matcher, hooks in matchers
            if any(HOOK.name in (h.get("command") or "") for h in hooks)
        ]
        self.assertTrue(mine, f"{HOOK.name} is registered for nothing")
        tools = self.guard_module().EDITING_TOOLS
        # The positive control: an empty or shrunken list would satisfy the
        # loop below by having nothing to check.
        self.assertGreaterEqual(len(tools), 4, f"EDITING_TOOLS shrank: {tools}")
        for tool in tools:
            with self.subTest(tool=tool):
                self.assertTrue(
                    any(re.fullmatch(matcher, tool) for matcher in mine),
                    f"no registered matcher selects {tool}: {mine}")

        # And the other direction, because a matcher wider than the hook's own
        # list would send it calls it answers by refusing for want of a path.
        for matcher in mine:
            for alternative in matcher.split("|"):
                with self.subTest(matcher=matcher, alternative=alternative):
                    self.assertIn(alternative, tools)

    def test_the_hook_runs_on_the_312_floor(self):
        commands = [
            h.get("command") or ""
            for entry in self.registered() for h in (entry.get("hooks") or [])
            if HOOK.name in (h.get("command") or "")
        ]
        self.assertTrue(commands)
        for command in commands:
            with self.subTest(command=command):
                assert_launched_on_the_floor(self, command, HOOK.name)

    def test_the_argv_guard_is_still_registered_beside_it(self):
        # A second entry under the same event is the shape most likely to be
        # written as a replacement rather than an addition, and the git guard
        # going quiet would be invisible: its own suite judges it directly too.
        commands = [
            h.get("command") or ""
            for entry in self.registered() for h in (entry.get("hooks") or [])
        ]
        self.assertTrue(any("guard-git-argv.py" in c for c in commands),
                        f"the argv guard is no longer registered: {commands}")


if __name__ == "__main__":
    unittest.main()
