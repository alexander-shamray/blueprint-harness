"""rescue-snapshot.py reads a git command the shell runs inside the line: in a substitution, in a script a heredoc, a
here-string or a pipe hands a shell, and behind an assignment whose value is unread (#1568)."""

import test_rescue_snapshot as rescue_suite
from review_helpers import setUpModule  # noqa: F401 - unittest calls setUpModule

git = rescue_suite.git
SAVED = {".gitignore", "tracked.txt", "untracked.txt"}


# The fixture is reached through its module, so unittest does not collect that suite's own classes here again.
class ACommandInsideTheLine(rescue_suite.Fixture):
    def saves_once(self, command, klass):
        with self.subTest(command=command):
            stdout, _ = self.fire(command)
            self.assertEqual("", stdout, "the hook decided something")
            name, oid = self.only_rescue(klass)
            self.assertEqual(SAVED, self.files_in(oid))
        for name in self.rescues():
            git(self.root, "update-ref", "-d", name)

    def test_it_is_read(self):
        self.dirty()
        for command, klass in (
            ("out=$(git reset --hard 2>&1)", "reset-hard"),
            ('result="$(git clean -fd)"', "clean"),
            ("echo `git reset --hard`", "reset-hard"),
            ("echo $(echo $(git reset --hard))", "reset-hard"),
            ("cat <<EOS\n$(git reset --hard)\nEOS", "reset-hard"),
            ("X=$(date) git reset --hard", "reset-hard"),
            ('X="$(date)" Y=`id` git clean -fd', "clean"),
            ("if X=$(date) git reset --hard; then :; fi", "reset-hard"),
            ("bash <<'EOS'\ngit reset --hard\nEOS", "reset-hard"),
            ("bash <<'EOS'\nout=$(git clean -fd)\nEOS", "clean"),
            ("cat <<'EOS' | bash\ngit reset --hard\nEOS", "reset-hard"),
            ("bash <<< 'git reset --hard'", "reset-hard"),
        ):
            self.saves_once(command, klass)

    def test_one_the_line_only_quotes_writes_no_ref(self):
        self.dirty()
        for command in ("git commit -m 'run $(git reset --hard)'", "cat <<'EOS'\n$(git reset --hard)\nEOS",
                        "git commit -F - <<'EOS'\ngit reset --hard\nEOS", "X=$(date) echo git reset --hard",
                        "out=$(echo git reset --hard)", "bash <<'EOS'\n# git reset --hard\nEOS"):
            with self.subTest(command=command):
                stdout, _ = self.fire(command)
                self.assertEqual("", stdout)
                self.assertEqual({}, self.rescues())
