"""hooks/git_argv_guard.py: a shell inside an `if`, a loop, a `case` or a quoted substitution reads the pipe before it.

The guard's other cases, and how one is judged, are `test_git_argv_guard.py`'s.
"""

import json
import unittest

import test_git_argv_guard as guard_suite
from review_helpers import setUpModule

PUSH = "git push origin +HEAD:main"

# Each keyword that opens a compound command, with a shell in it that executes its stdin.
A_SHELL_IN = {
    "if": "if true; then bash; fi",
    "while": "while true; do bash; done",
    "until": "until false; do bash; done",
    "for": "for i in 1; do bash; done",
    "select": "select x in a; do bash; done",
    "case": "case a in a) bash;; esac",
}


def keywords_the_guard_opens():
    """The keywords the guard itself opens a compound command at."""
    namespace = {"__name__": "git_argv_guard_read", "__file__": str(guard_suite.BODY)}
    exec(compile(guard_suite.BODY.read_text(encoding="utf-8"), str(guard_suite.BODY), "exec"), namespace)
    return set(namespace["COMPOUNDS"])


def fed(reader, text=PUSH):
    """`text` written into `reader` down a pipe, from a printer, a here-string and a heredoc."""
    first, newline, rest = reader.partition("\n")
    return (
        f"echo '{text}' | {reader}",
        f"cat <<<'{text}' | {reader}",
        f"cat <<'EOF' | {first}\n{text}\nEOF{newline}{rest}")


class AShellInACompoundCommand(unittest.TestCase):
    """What a shell in a compound command executes, and what it is handed as data."""

    def judge(self, command):
        event = {"tool_name": "Bash", "tool_input": {"command": command}}
        status, stdout, stderr = guard_suite.judged_in_time(self, guard_suite.HOOK, event)
        self.assertEqual(0, status, stderr)
        return json.loads(stdout)["hookSpecificOutput"]["permissionDecisionReason"] if stdout.strip() else None

    def assertRefused(self, *commands):
        for command in commands:
            with self.subTest(command=command):
                reason = self.judge(command)
                self.assertIsNotNone(reason, "admitted")
                self.assertNotIn("crashed the guard", reason)

    def assertAdmitted(self, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNone(self.judge(command))

    def test_every_keyword_the_guard_opens_has_a_row(self):
        self.assertEqual(set(A_SHELL_IN), keywords_the_guard_opens())

    def test_a_shell_under_each_keyword_reads_the_pipe_before_it(self):
        for reader in A_SHELL_IN.values():
            self.assertRefused(*fed(reader))

    def test_a_shell_reads_the_pipe_from_any_place_in_a_compound(self):
        for reader in (
            "if bash; then ls; fi",
            "if ls; then ls; elif ls; then ls; else bash; fi",
            "until bash; do ls; done",
            "for ((i=0;i<1;i++)); do bash; done",
            "time while true; do bash; done",
            "while true; do if true; then (bash); fi; done",
            "{ if ls; then ls; fi; bash; }",
            "if true\nthen\nbash\nfi",
            "while true; do case a in esac; bash; done",
            "if true; then case a in done) ls;; a) bash;; esac; fi"
        ):
            self.assertRefused(*fed(reader))

    def test_a_shell_in_a_case_clause_is_no_part_of_its_pattern(self):
        for reader in (
            "case a in (a) bash;; esac",
            "case a in b) ls;; (a) bash;; esac",
            "case a in a) (bash);; esac",
            "case a in a) ls; (bash);; esac",
            "case a in a) ls;\n(bash);; esac",
            "case a in a)\n\n(bash);; esac",
            "case a in a) ls\n\n\n(bash);; esac",
            "case a in a) ls;>x.log\n(bash);; esac",
            "case a in a) ls\n>x.log\n(bash);; esac",
            "case a in a) ls;>x.log 2>y.log;(bash);; esac"
        ):
            self.assertRefused(*fed(reader))
        self.assertRefused(f"find . -exec ls {{}} \\;\n{PUSH}", f"ls;\n{PUSH}", f"ls\n\n{PUSH}")

    def test_a_shell_after_a_test_reads_the_pipe(self):
        for reader in (
            "while true; do [[ a == b || a == a ]] && bash; done",
            "{ [[ a && b ]] || bash; }",
            "if [[ $(ls) == b || a ]]; then bash; fi",
            "while [[ $(bash) ]]; do ls; done"
        ):
            self.assertRefused(*fed(reader))

    def test_a_printer_under_each_keyword_feeds_the_shell_after_it(self):
        for reader in A_SHELL_IN.values():
            self.assertRefused(reader.replace("bash", f"echo '{PUSH}'") + " | bash")

    def test_a_redirection_on_a_compound_feeds_the_shell_in_it(self):
        for reader in A_SHELL_IN.values():
            self.assertRefused(f"{reader} <<<'{PUSH}'", f"{reader} <<'EOF'\n{PUSH}\nEOF")

    def test_a_shell_handed_a_script_file_reads_the_pipe_as_data(self):
        self.assertAdmitted("printf '%s\\n' a b | while read f; do bash scripts/check.sh \"$f\"; done")
        for reader in A_SHELL_IN.values():
            reader = reader.replace("bash", 'bash scripts/check.sh "$f"')
            self.assertAdmitted(*fed(reader), f"printf '%s\\n' a b | {reader}")
        for reader in (
            'while read f; do bash "$f"; done',
            "while read f; do bash -x check.sh; done",
            "while read f; do bash +e check.sh; done",
            'while read f; do bash -euo pipefail check.sh "$f"; done',
            "while read f; do timeout 5 bash check.sh 2>&1; done",
            "while read f; do (bash check.sh); done"
        ):
            self.assertAdmitted(f"printf '%s\\n' a b | {reader}")

    def test_a_shell_with_no_script_file_is_not_taken_for_one_with(self):
        for shell in (
            "bash -",
            "bash -x",
            "bash -s check.sh",
            "bash /dev/stdin",
            "bash 2>err.log",
            "bash +x",
            "bash +B",
            "bash //dev/stdin",
            "bash -o pipefail",
            "bash -euo pipefail",
            "SHELL=/bin/bash bash"
        ):
            self.assertRefused(*fed(f"while true; do {shell}; done"))

    def test_a_script_file_exempts_only_text_from_outside_the_compound(self):
        self.assertRefused(
            f"if true; then echo '{PUSH}' | bash check.sh; fi",
            f"echo '{PUSH}' | bash check.sh",
            f"while read f; do bash <<<'{PUSH}'; done")

    def test_a_shell_in_a_quoted_or_backtick_substitution_reads_the_pipe(self):
        for reader in (
            'cat "$(bash)"',
            "cat `bash`",
            'cat "`bash`"',
            'cat "$(cat | bash)"',
            'cat "$(echo "$(bash)")"',
            'while read x; do y="$(bash)"; done'
        ):
            self.assertRefused(*fed(reader))
        self.assertRefused(f"echo `echo '{PUSH}'` | bash")
        self.assertAdmitted(*fed('cat "$(bash check.sh)"'))
        for literal in ("grep '$(bash)'", "grep '`bash`'"):
            self.assertAdmitted(f"printf '%s\\n' a b | {literal}", *fed(literal))

    def test_a_shells_name_that_runs_nothing_is_no_shell(self):
        for reader in (
            "while read s; do case $s in zsh) ls;; bash|sh) ls;; esac; done",
            "while read s; do case $s in (bash|sh) ls;; esac; done",
            "while read s; do case $s in zsh) ls;; (bash|sh) ls;; esac; done",
            "while read s; do case $s in\nzsh) ls\n;;\n(bash|sh) ls;; esac; done",
            'while read s; do if [ "$s" = bash ]; then ls; fi; done',
            "while read s; do if [[ $s == sh || $s == bash || $s == zsh ]]; then ls; fi; done",
            "while read s; do [[ ( $s == sh || $s == bash ) && -n $s ]] && ls; done",
            "while read s; do [[ $s =~ ^(bash|sh)$ ]] && ls; done",
            "while read f; do if grep -q bash $f; then echo $f; fi; done",
            "while read f; do for s in bash sh; do echo $s; done; done"
        ):
            self.assertAdmitted(*fed(reader))

    def test_a_shell_after_a_compound_reads_no_pipe_before_it(self):
        self.assertAdmitted(*fed("if true; then cat; fi; bash"), *fed("while true; do cat; done; bash"))


if __name__ == "__main__":
    unittest.main()
