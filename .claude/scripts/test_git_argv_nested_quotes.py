"""hooks/git_argv_guard.py: a `$(…)` in double quotes is a context of its own, as bash reads it.

A commit message given by a heredoc stands in one, and a quote in the message is text there.
"""

import contextlib
import importlib.util
import time
import unittest

from review_helpers import SCRIPTS, run_bash, setUpModule  # noqa: F401 - unittest calls setUpModule

BODY = SCRIPTS.parent / "hooks" / "git_argv_guard.py"
PUSH = "git push origin +HEAD:main"


def load_guard():
    spec = importlib.util.spec_from_file_location("git_argv_guard", BODY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def message(text, opener="<<'EOS'"):
    return f'git commit -m "$(cat {opener}\n{text}\nEOS\n)"'


class Judged(unittest.TestCase):

    def setUp(self):
        self.guard = load_guard()

    def admitted(self, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNone(self.guard.offence(command))

    def refused(self, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNotNone(self.guard.offence(command))


class ASubstitutionInDoubleQuotes(Judged):
    TEXTS = (
        'a 5" disk',
        'a "quoted" word',
        "it's one",
        "it's two's",
        'a ) and a "',
        "a $( and a `",
        "# it's \\",
        "case x in")

    def reads_past(self, body):
        """The state is asserted too: a push is refused as unreadable where it is wrong, and a reset is not."""
        command = f'echo "$({body})"; {PUSH}; echo ")"'
        self.refused(command)
        with self.subTest(command=command):
            self.assertEqual("", self.guard.quote_states(command)[command.index(PUSH)])

    def test_a_quote_in_a_message_refuses_nothing(self):
        for text in self.TEXTS:
            self.admitted(message(text), message(text) + "\ngit status", message(text) + " && git log -1")
        self.admitted(message('a 5" disk', "<<EOS"), message('a 5" disk', "<<-EOS"), message('a 5" disk', '<<"EOS"'))

    def test_a_quote_in_a_message_hides_nothing_behind_it(self):
        for text in self.TEXTS:
            self.refused(*(message(text) + join + PUSH for join in ("\n", "; ", " && ")))
            self.refused(f"{message(text)}\n{PUSH} #'", f'{message(text)}\n{PUSH} #"')

    def test_a_message_naming_a_push_is_text(self):
        self.admitted(message(PUSH), message(f'"{PUSH}'), message(f"'\n{PUSH}"))

    def test_a_script_for_a_shell_in_the_quotes_is_judged(self):
        self.refused(
            f'echo "$(bash <<\'EOS\'\n{PUSH}\nEOS\n)"',
            f'echo "$(cat <<\'EOS\' | bash\n{PUSH}\nEOS\n)"',
            f'echo "$(cat <<\'EOS\' |\n{PUSH}\nEOS\nbash)"',
            f'echo "$(cat <<EOS\n$({PUSH})\nEOS\n)"',
            f'echo "$({PUSH} <<EOS\nit\'s\nEOS\n)"',
            f'echo "$(cat <<EOS\nit\'s\nEOS\n{PUSH})"',
            f'echo "$(cat <<\'EOS\'\n{PUSH}\nEOS\n)" | bash')

    def test_the_paren_of_a_case_pattern_closes_nothing(self):
        for body in (
            'case a in a) echo "it\'s";; esac',
            'case a in (a) echo "it\'s";; esac',
            'case a in b) :;; a|c) echo "it\'s";; esac',
            'if :; then case a in a) echo "it\'s"; esac; fi',
            'case $(echo a)b in ab) echo "it\'s";; esac'
        ):
            self.refused(f"cat <<EOF \"$({body})\"\nEOF\n{PUSH}\n#'", f"echo \"$({body})\"\n{PUSH}\n#'")
            self.admitted(f'echo "$({body})"; git status', f'cat <<EOF "$({body})"\n{PUSH}\nEOF')

    def test_a_word_that_is_no_case_closes_as_any(self):
        for body in ("echo case x in y", "x=(case a in b)", "echo esac", "(case a in a) :;; esac)", "a case b in c"):
            self.refused(f'echo "$({body})"; {PUSH}; echo "esac)"', f'echo "$({body})"\n{PUSH}\n: ")"')

    def test_a_paren_in_braces_is_text(self):
        for body in (
            "echo ${x#(}",
            "echo ${x%)}",
            "echo ${x:-${y:-(}}",
            "echo ${x:-$(echo a)(}",
            "echo ${x:-'}'(}",
            "echo ${x:- #(}",
            "echo ${x:-<(echo })}"
        ):
            self.reads_past(body)

    def test_a_sum_is_read_by_its_parens_alone(self):
        for body in (
            "(1 #))",
            "( 1 # 2 ))",
            "echo $(( 2 # 3 ))",
            "((case a in 1)); echo",
            "(case a in 1))",
            "(case in 1))",
            "echo $((case))"
        ):
            self.reads_past(body)
        # Two subshells, where a comment and a `case` are read.
        for body in ("((echo a) # )\n)", "((case a in a) echo 1;; esac) )", "((echo a) | (cat # )\n))"):
            self.reads_past(body)

    def test_a_continuation_splits_no_sum(self):
        for opener in ("$\\\n((", "$(\\\n(", "$\\\n(\\\n("):
            self.refused(f"""echo "{opener}echo a) # )" '\n'\n{PUSH}\n: '\n)" # '""")

        # In a comment the backslash continues nothing, so its `$` stands before no paren.
        command = f"""echo "$(echo # $\\\n((echo a) # it's )\n))"\n{PUSH}\n: "'))" """
        self.refused(command)
        self.assertEqual("", self.guard.quote_states(command)[command.index(PUSH)])

    def test_a_paren_after_a_process_substitutions_is_counted(self):
        self.refused(f"""echo "$(cat <((echo a) # ) )" '\n'\n{PUSH}\n: '\n))" # '""")

    def test_a_look_ahead_ends_with_the_backtick_around_it(self):
        self.refused(f"""echo "$(echo `((echo a # (`; ((1 # 2)))" '\n'\n{PUSH}\n: '\n)))" # '""")

    def test_more_sums_than_are_read_ahead_are_refused(self):
        self.admitted('echo "$(echo; ' + "((1)); " * 60 + ')"')
        with self.assertRaises(RuntimeError):
            self.guard.offence('echo "$(echo; ' + "((1)); " * 65 + f'((1 #)))"; {PUSH} #\n))"')

    def test_backticks_end_before_what_is_read_inside_them(self):
        for body in (
            "echo `echo #`",
            "echo `echo # it's`",
            "echo `echo a # b` c",
            "echo `echo # (`",
            "echo `# \\` '`",
            "echo `case a in a) echo 1;; esac`",
            "echo `echo \\\\`"
        ):
            self.reads_past(body)
        self.refused(
            f'echo "$(echo `{PUSH}`)"',
            f'echo "$(echo `echo; {PUSH}`)"',
            f'echo "$(`{PUSH} #`)"',
            f'echo "$(echo `echo "$({PUSH})"`)"',
            f'echo "$(echo `case a in a) {PUSH};; esac`)"',
            f'echo "$(echo "$(echo `cat <<E\nit\'s\nE\n{PUSH}`)")"')
        self.refused(
            f'echo "$(`(echo a # <<\'E\'\n{PUSH}\nE\n)`)"',
            f'echo "$(echo `echo "$(cat <<\'E\'\na\n)"`\n{PUSH}\nE\n)"')
        self.admitted(f'echo "$(echo `cat <<\'E\'\n{PUSH}\nE\n`)"', 'echo "$(echo `echo "it\'s"`)" && git status')

    def test_a_quote_in_quoted_backticks_ends_no_quote_around_them(self):
        for body in (
            'echo "`echo " # "`"',
            'echo "`git log --format=" # "`"',
            'echo "`echo " it\'s "`"',
            'echo "`echo \\" # \\"`"'
        ):
            self.reads_past(body)
            self.refused(f'echo "$({body})"; {PUSH}\n)"')
        self.refused(f'echo "$(echo "`{PUSH} # " "`")"')
        self.admitted('echo "$(echo "`echo "a # b"`")" && git status')

    def test_the_words_a_case_may_follow(self):
        case = 'case a in a) echo "it\'s";; esac'
        for body in (
            f"time {case}",
            f"time -p -- {case}",
            f"coproc {case}",
            f"coproc N {{ {case}; }}",
            f"function f {{ {case}; }}",
            f"for x do {case}; done",
            f"for x in 1; do {case}; done",
            "for case in a b; do echo $case; done",
            "function case { :; }",
            "echo time case a in"
        ):
            self.reads_past(body)

    def test_what_opens_no_context(self):
        # `$$` is the shell's own number, and the paren after it is text.
        self.refused(
            f'echo "\\$("; {PUSH}; echo ")"',
            f"echo '$('; {PUSH}; echo ')'",
            f'echo "$$("\n{PUSH}\necho ")"',
            f'echo "$\\\n$("\n{PUSH}\necho ")"')

    def test_a_body_that_its_substitution_closes_before_is_none(self):
        # Bash 5.2 takes the lines after for its body and others need not, so they are judged as commands.
        self.refused(f'echo "$(cat <<EOF)"\n{PUSH}\nEOF')

    def test_a_sum_in_the_quotes_opens_no_body(self):
        self.refused(f'echo "$((1<<4))"\n{PUSH}\n4', f'echo "$(( (1) <<4 ))"\n{PUSH}\n4')
        self.admitted('echo "$((1<<4))"\ngit status')

    def test_a_paren_that_is_text_closes_no_sum_around_it(self):
        reset = "git reset --hard"
        for body in (
            "case a in a) echo 1;; esac",
            "case a in b) :;; (a) echo 1;; esac",
            "echo ${x%)}1",
            "echo ${x#(}1"
        ):
            for command in (f'echo $(( "$({body})" <<4 ))\n{reset}\n4', f'echo "$(( "$({body})" <<4 ))"\n{reset}\n4'):
                with self.subTest(command=command):
                    self.assertIn(reset, self.guard.performed_text(command))
        # The sum stands in the quotes, and its line ends inside it.
        for text in (
            "$(case a in a) echo 1;; esac)",
            "`case a in a) echo 1;; esac`",
            "${x%)}1",
            "${x#(}1",
            "`((cat <<E\n(\nE\n) # ))\n)`",
            "`((cat <<E >/dev/null\n(\nE\n) # (\necho 1)`"
        ):
            for command in (f'echo "$(( {text} <<4\n))"\n{reset}\n4', f'echo "$(echo $(( {text} <<4\n)))"\n{reset}\n4'):
                with self.subTest(command=command):
                    self.assertIn(reset, self.guard.performed_text(command))

    def test_a_body_waits_for_the_line_of_its_own_substitution(self):
        inner = "cat <<E $(cat <<F\nF\n)\n"
        self.admitted(f'git commit -m "$({inner}E\n)" -m "it\'s" && git status')
        self.admitted(f'git commit -m "$({inner}{PUSH}\nE\n)" && git status')
        self.refused(f'echo "$({inner}E\n)" "it\'s"; {PUSH}')
        command = f'echo "$(cat <<E $(cat <<F\nF\n{PUSH}\n)\nE\n)"'
        self.assertIn(PUSH, self.guard.performed_text(command))
        # The first paren of a `$((` that is no sum opens a subshell, which waits with what holds it.
        self.refused(f'echo "$((cat <<E); (cat <<F\n\'\nE\n)\nF\n))" "it\'s"; {PUSH}')
        self.refused(f'echo "$((cat <<E | cat\n\'\nE\n)\n: # )\n)"; {PUSH}')
        # One whose substitution closed first has no body there.
        self.refused(f'echo "$(echo $(cat <<F)\n{PUSH}\nF\n)"')
        # One that closed leaves nothing to the next, a `!(` is a subshell on the line around it, a glob has no line.
        for command, left in (
                ('echo "$(echo $(cat <<F) $(echo\nx\nF\n))"', 'echo "$(echo $(cat <<F) $(echo\nx\nF\n))"'),
                ('echo "$(echo <(cat <<F) <(echo\nx\nF\n))"', 'echo "$(echo <(cat <<F) <(echo\nx\nF\n))"'),
                ('echo "$(cat <<E; !(cat\nit\'s\nE\n)\n)"', 'echo "$(cat <<E; !(cat\n\n)\n)"'),
                *((text, text) for text in (
                    'echo "$(cat <<E; [[ x == !(a\n$(x)\nE\n) ]])"',
                    'echo "$(cat <<E; [[ x == @(a\n$(x)\nE\n) ]])"',
                    'echo "$([[ x == !(a <<E\n$(x)\nE\n) ]])"'))):
            with self.subTest(command=command):
                self.assertEqual(left, self.guard.strip_heredocs(command))

    def test_a_body_in_the_quotes_and_one_around_it(self):
        both = f'cat <<A "$(cat <<B\n{PUSH}\nB\n)"\n{PUSH}\nA\n'
        self.admitted(both + "git status")
        self.refused(both + PUSH)
        # The line the outer body waits for ends past the inner one, whose quotes are text.
        for text in ("it's", 'a 5" disk', "$(", ")"):
            line = f"cat <<A \"$(cat <<'B'\n{text}\nB\n)\"\nit's\nA\n"
            self.admitted(line + "git status")
            self.refused(line + PUSH, f"{line}{PUSH} #'", f'{line}{PUSH} #"')

    def test_the_quotes_inside_are_no_end_of_the_word(self):
        self.admitted('echo "$(echo "it\'s; a (b")" && git status', 'echo "$(echo "$(echo "it\'s")")"')
        self.refused(f'echo "$(echo "it\'s")"; {PUSH}; echo "it\'s"', f'echo "$(echo "$(echo "it\'s")")"; {PUSH}')

    def test_bash_agrees_on_what_runs(self):
        # The control of the rows above: `echo RAN` stands where the push does.
        if int(run_bash("echo ${BASH_VERSINFO[0]}").stdout) < 4:
            self.skipTest("bash 3.2, macOS's own, counts the quotes and parens of a body in a quoted substitution")
        ran = [message(text).replace("git commit -m", ":") + "\necho RAN" for text in self.TEXTS] + [
            "cat <<EOF \"$(case a in a) echo \"it's\";; esac)\"\nEOF\necho RAN\n#'",
            'echo "$$("\necho RAN\necho ")"',
            'echo "$(echo case x in y)"; echo RAN; echo "esac)"',
            'echo "$(x=(case a in b))"; echo RAN; echo "esac)"',
            'echo "$((1<<4))"\necho RAN\n4']
        for command in ran:
            with self.subTest(command=command):
                self.assertIn("RAN", run_bash(command).stdout.splitlines())
        text = ': "$(cat <<\'EOS\'\n"\necho RAN\nEOS\n)"'
        self.assertNotIn("RAN", run_bash(text).stdout.splitlines())

    def test_the_scan_stays_linear(self):
        for unit in (
            '"$(cat <<E\n',
            message('a 5" x') + "\n",
            '"$(echo "',
            '"$(case a in a) ',
            "$(",
            'cat <<A "$(cat <<B\n',
            '"$((`cat <<E ',
            "cat <<A \"$(cat <<B\nit's\nB\n)\"\nA\n",
            '"$( ((',
            '"$(`((a) )` ',
            '"$(( `cat <<E\n` '
        ):
            with self.subTest(unit=unit):
                started = time.process_time()
                with contextlib.suppress(RuntimeError):  # A `((` too many is refused, and in time too.
                    self.guard.heredoc_spans(unit * (40_000 // len(unit)))
                self.assertLess(time.process_time() - started, 10)


if __name__ == "__main__":
    unittest.main()
