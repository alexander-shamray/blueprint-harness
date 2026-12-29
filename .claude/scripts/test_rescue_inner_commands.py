"""rescue-snapshot.py reads a git command the shell runs inside the line: in a substitution, in a script a heredoc, a
here-string or a pipe hands a shell, and behind an assignment whose value is unread."""

import test_rescue_snapshot as rescue_suite
from review_helpers import setUpModule  # noqa: F401 - unittest calls setUpModule

git = rescue_suite.git
SAVED = {".gitignore", "tracked.txt", "untracked.txt"}


# The fixture is reached through its module, so unittest does not collect that suite's own classes here again.
class ACommandInsideTheLine(rescue_suite.Fixture):
    def saves_once(self, command, klass, cwd=None, files=frozenset(SAVED)):
        with self.subTest(command=command):
            stdout, _ = self.fire(command, cwd=cwd)
            self.assertEqual("", stdout, "the hook decided something")
            name, oid = self.only_rescue(klass)
            self.assertEqual(files, self.files_in(oid))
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

    def test_a_script_for_powershell_or_cmd_is_read(self):
        self.dirty()
        for command, klass in (
            ('powershell -NoProfile -Command "git reset --hard"', "reset-hard"),
            ("pwsh -c 'Get-Date; git clean -fd'", "clean"),
            ('cmd //c "git reset --hard"', "reset-hard"),
        ):
            self.saves_once(command, klass)

    def test_a_quote_an_expansion_holds_as_text_hides_no_script(self):
        self.dirty()
        self.saves_once("""a="${a//'"'/}"; bash -c 'git reset --hard'""", "reset-hard")

    def test_a_hash_in_a_parameter_expansion_hides_no_command(self):
        self.dirty()
        for command, klass in (
            ('if [ ${#files[@]} -gt 0 ]; then git checkout -- "${files[@]}"; fi', "checkout"),
            ("line=${line%% #*}; git reset --hard", "reset-hard"),
            ('line="${line%% #*}"; git reset --hard', "reset-hard"),
            ('line="${line%" #"*}"; git reset --hard', "reset-hard"),
            ("n=${#name}; git clean -fd", "clean"),
            ("echo $(line=${line%% #*}; git reset --hard)", "reset-hard"),
        ):
            self.saves_once(command, klass)
        self.fire("line=${line%% #*} # git reset --hard")
        self.assertEqual({}, self.rescues())

    def test_one_the_line_only_quotes_writes_no_ref(self):
        self.dirty()
        for command in (
            "git commit -m 'run $(git reset --hard)'",
            "cat <<'EOS'\n$(git reset --hard)\nEOS",
            "git commit -F - <<'EOS'\ngit reset --hard\nEOS",
            "X=$(date) echo git reset --hard",
            "out=$(echo git reset --hard)",
            "bash <<'EOS'\n# git reset --hard\nEOS"
        ):
            with self.subTest(command=command):
                stdout, _ = self.fire(command)
                self.assertEqual("", stdout)
                self.assertEqual({}, self.rescues())

    def test_a_variable_the_line_assigns_is_read_inside_it(self):
        self.dirty()
        elsewhere = self.root.parent
        place = self.root.as_posix()
        for command in (
            f'W={place}; out=$(git -C "$W" reset --hard)',
            f'W={place}; X=$(date); git -C "$W" reset --hard',
            f'W={place}; echo $(echo $(git -C "$W" reset --hard))',
            f'W={place}; bash -c "git -C $W reset --hard"',
            f"W={place}; bash <<EOS\ngit -C $W reset --hard\nEOS",
            # The script's own assignment is the one its command reads.
            f"W=/nowhere; bash <<'EOS'\nW={place}; git -C $W reset --hard\nEOS"
        ):
            self.saves_once(command, "reset-hard", cwd=elsewhere)

    def test_it_is_saved_only_where_it_runs(self):
        # The session's own checkout holds work too, and none of these commands touches it.
        self.dirty()
        linked = self.root / ".claude" / "worktrees" / "linked"
        git(self.root, "worktree", "add", "-q", "-b", "side", str(linked))
        (linked / "side.txt").write_text("side\n", encoding="utf-8")
        place = linked.as_posix()
        for command in (
            f"cd {place} && out=$(git reset --hard)",
            f"cd {place} && echo \"$(git reset --hard)\"",
            f"W={place}; cd \"$W\" && out=$(git reset --hard 2>&1)",
            f"cd {place} && bash <<'EOS'\ngit reset --hard\nEOS",
            f"cd {place} && bash -c 'git reset --hard'",
            f"out=$(cd {place} && git reset --hard)"
        ):
            self.saves_once(command, "reset-hard", files={".gitignore", "tracked.txt", "side.txt"})
        # A `cd` that may fail or moves only its subshell leaves the session's checkout at stake.
        # So does a heredoc in a substitution, which the line's other commands say nothing about.
        for command in (
            f"cd {place}; out=$(git reset --hard)",
            f"(cd {place} && ls); out=$(git reset --hard)",
            f"out=$(bash <<'EOS'\ngit reset --hard\nEOS\n); cd {place} && ls",
            f"cd \"$(bash <<'EOS'\ngit reset --hard\nEOS\n)\"; cd {place} && ls",
            f"cd {place} <<EOS && ls\n$(git reset --hard)\nEOS",
            f"{{ cd {place} && ls; }} <<EOS\n$(git reset --hard)\nEOS"
        ):
            with self.subTest(command=command):
                self.fire(command)
                self.assertIn(SAVED, [self.files_in(oid) for oid in self.rescues().values()])
            for name in self.rescues():
                git(self.root, "update-ref", "-d", name)
        # A function's body runs where it is called.
        for body in ("out=$(git reset --hard)", "git reset --hard"):
            with self.subTest(body=body):
                self.fire(f"f() {{ {body}; }}; cd {place} && f")
                self.assertIn(
                    {".gitignore", "tracked.txt", "side.txt"},
                    [self.files_in(oid) for oid in self.rescues().values()])
            for name in self.rescues():
                git(self.root, "update-ref", "-d", name)

    def test_a_quoted_script_does_not_see_the_lines_variable(self):
        # The shell it runs in has no `W`, so git drops the newest entry and not the one the line's value names.
        for text in ("two\n", "three\n"):
            (self.root / "tracked.txt").write_text(text, encoding="utf-8")
            git(self.root, "stash")
        entries = set(git(self.root, "stash", "list", "--format=%H").split())
        for command in ("W=1; bash -c 'git stash drop $W'", "W=1; bash <<'EOS'\ngit stash drop $W\nEOS"):
            with self.subTest(command=command):
                self.fire(command)
                self.assertEqual(entries, set(self.rescues().values()))
            for name in self.rescues():
                git(self.root, "update-ref", "-d", name)
