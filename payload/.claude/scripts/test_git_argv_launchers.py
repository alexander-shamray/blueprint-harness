"""hooks/git_argv_guard.py: the git another shell's inline script runs, and a git, a quote or a sum that is only text.

The guard's other cases, and how one is judged, are `test_git_argv_guard.py`'s.
"""

import unittest

import test_git_argv_nested_quotes as quotes_suite
from review_helpers import setUpModule  # noqa: F401 - unittest calls setUpModule

PUSH = quotes_suite.PUSH


class AScriptOfAnotherShell(quotes_suite.Judged):
    """`powershell`, `pwsh` and `cmd` typed in the Bash tool, whose script is read for its git runs alone."""

    def test_git_in_the_script_is_judged(self):
        self.refused(
            f'powershell -Command "{PUSH}"',
            f"powershell.exe -NoProfile -ExecutionPolicy Bypass -Command '{PUSH}'",
            f'powershell -NoProfile "{PUSH}"',
            f"pwsh -c '{PUSH}'",
            f"pwsh -nop -Comm {PUSH}",
            f"pwsh -CommandWithArgs '{PUSH}'",
            f'cmd /c "{PUSH}"',
            f"cmd //C {PUSH}",
            f'cmd.exe //d //c "{PUSH}"',
            f"timeout 60 pwsh -c '{PUSH}'")

    def test_git_is_found_past_what_stands_before_it(self):
        self.refused(
            f"pwsh -c 'cd sub; {PUSH}'",
            f"pwsh -c '$out = {PUSH}'",
            f"pwsh -c '& {PUSH} 2>&1 | Out-Null'",
            f"pwsh -c 'if ($x) {{ {PUSH} }}'",
            f"pwsh -c 'Get-ChildItem C:\\x; {PUSH}'",
            f"pwsh -c 'C:\\Git\\bin\\{PUSH}'",
            "pwsh -c 'git pu`sh origin +HEAD:main'",
            f'cmd //c "cd /d sub && {PUSH}"',
            f"cmd //c 'dir & @{PUSH} >nul'",
            f"cmd //c \"echo it's & {PUSH}\"")

    def test_git_is_found_behind_a_wrapper(self):
        self.refused(
            f"cmd //c 'if exist x {PUSH}'",
            f"cmd //c 'start /wait {PUSH}'",
            f"cmd //c 'start C:\\Git\\bin\\{PUSH}'",
            f"cmd //c 'if \"a\\\" == x {PUSH}'",
            "cmd //c 'start /wait git push>nul origin +HEAD:main'",
            "cmd //c 'start /wait git log \"open'",
            "pwsh -c 'timeout 60 git log \">x;\" --upload-pack=x'",
            "pwsh -c 'timeout 60 git push$x origin +HEAD:main'",
            f"pwsh -c 'cmd /c {PUSH}'",
            f"pwsh -c 'cmd /c \"{PUSH}\"'",
            f"cmd //c 'powershell -Command \"{PUSH}\"'",
            f"pwsh -c 'bash -c \"{PUSH}\"'")
        self.admitted(
            f"pwsh -c 'Write-Host {PUSH}'",
            f"pwsh -c 'Get-ChildItem x | Select-String {PUSH}'",
            f"pwsh -c 'Set-Content x.txt \"run {PUSH}\"'",
            f"cmd //c 'echo {PUSH}'")

    def test_a_comment_is_no_command_and_opens_no_quote(self):
        self.refused(f"pwsh -c \"# don't\n{PUSH}\n# can't\"", f"pwsh -c \"<# don't #> {PUSH}\"")
        # Only `#>` past the opener closes a block, a carriage return ends a line, and an escaped space opens no word.
        self.refused(
            f"pwsh -c \"<#> don't #> {PUSH}\"",
            f"pwsh -c \"# x\r{PUSH}\"",
            f"pwsh -c 'echo ` #x; {PUSH}'",
            f"pwsh -c 'echo ${{x}}#x; {PUSH}'")
        # An escaped line end is white space, after which a comment may open.
        for end in ("\n", "\r\n"):
            self.refused(
                f"pwsh -c \"echo hi \\`{end}# don't{end}{PUSH}{end}# can't\"",
                f"pwsh -c 'Write-Output \"$(echo hi `{end}# a \"{end}{PUSH}{end})\"'")
            self.admitted(f"pwsh -c \"git status \\`{end}# it's\"")
        self.admitted(f"pwsh -c '# {PUSH}'", f"pwsh -c 'git status <# {PUSH} #>'")

    def test_a_subexpression_in_a_string_is_judged(self):
        self.refused(
            f"pwsh -c '$h = \"at $({PUSH})\"'",
            f"pwsh -c 'Write-Output \"done $({PUSH})\"'",
            f"pwsh -c 'Write-Output \"done $({PUSH}\"'")
        path = 'Write-Output "$(Join-Path "C:\\dir\\" x)"'
        self.refused(
            f"pwsh -c '{path}; {PUSH}; Write-Output \"done; ok\"'",
            f"pwsh -c 'Write-Output \"$($x -join \"`n\")\"; {PUSH}; Write-Output \"a`nb\"'",
            f"pwsh -c 'Write-Output \"$(<# ) #> {PUSH})\"'")
        self.admitted("pwsh -c 'Write-Output \"at $(git rev-parse HEAD)\"'", f"pwsh -c '{path}; git status'")

    def test_a_quote_or_a_variable_is_read_as_powershell_reads_it(self):
        self.refused(
            f"pwsh -c 'Write-Output \u201cdone\u201d; {PUSH}; Write-Output \"a\"'",
            f"pwsh -c 'Write-Output \u201ca; b\"; {PUSH}; Write-Output \"c\u201d'",
            "pwsh -c 'git \"$()push\" origin +HEAD:main'",
            f"pwsh -c '${{out}}={PUSH}'")
        self.admitted("pwsh -c 'git log ${branch} -1'", "pwsh -c 'Write-Output \"${env:X}\"; git status'")

    def test_a_redirection_of_every_stream_is_no_argument(self):
        self.admitted(
            "pwsh -c 'git push origin HEAD:refs/heads/x *> $null'",
            "pwsh -c 'git push origin HEAD:refs/heads/x *>&1'")

    def test_what_bash_alone_reads_as_syntax_is_text_to_cmd(self):
        self.refused(
            "cmd //c 'start /wait git -c user.name=a;b push origin +HEAD:main'",
            "cmd //c 'git -c user.name=a;b push origin +HEAD:main'",
            "cmd //c 'git log #x --upload-pack=x'")

    def test_a_git_run_the_guard_cannot_split_is_refused(self):
        self.refused("pwsh -c 'git log \"open'")

    def test_the_rest_of_the_script_is_not_judged_as_bash(self):
        self.admitted(
            'powershell -Command "Get-ChildItem C:\\x | Where-Object { \\$_.Length -gt 3 }"',
            "pwsh -c '$x = \"a`nb\"; Get-Process | % { $_.Name }'",
            "pwsh -c 'Set-Content C:\\x\\y.txt \"it''s\"; git status > $null'",
            "pwsh -c 'git log -1; git status'",
            "cmd //c dir",
            "cmd //c 'git status >nul 2>nul'",
            "cmd //c \"echo it's & git status\"")

    def test_a_script_file_or_a_word_of_text_is_no_script(self):
        self.admitted(
            f"pwsh -File build.ps1 '{PUSH}'",
            f"pwsh build.ps1 '{PUSH}'",
            f"echo pwsh -c '{PUSH}'",
            f"grep -n \"pwsh -c '{PUSH}'\" notes.txt",
            "powershell -NoLogo",
            "cmd")


class WhatIsOnlyText(quotes_suite.Judged):

    def test_a_quote_an_expansion_holds_as_text_ends_no_word(self):
        for value in ('${a//\'"\'/}', '${a//\\"/}', '${x:-"a b"}'):
            self.admitted(f'a="{value}"; git status')
            self.refused(f'a="{value}"; {PUSH}')
        self.admitted("""a="${a//'"'/}" b="${b//'"'/}"; git status""")

    def test_a_reader_runs_no_git_it_is_given(self):
        self.admitted(f"grep {PUSH} notes.txt", f"X=1 grep -n {PUSH} notes.txt", f"cat a | grep {PUSH}")
        # One that runs its words is no reader, and what is behind the reader is still judged.
        self.refused(f"xargs {PUSH}", f"grep x f; {PUSH}", f"grep x f && {PUSH}", f'grep "$({PUSH})" f')

    def test_a_sum_redirects_nothing(self):
        # Where a run on the line may write, a redirection onto a glob is refused, as `>9?n-9:1` read as one is.
        for line in (
            'touch b; sed -n "$((n>9?n-9:1)),5p" f',
            "python x.py; m=$((n>9?n-9:1)); touch b",
            "for i in 1 2; do python x.py; m=$((n>9?n-9:1)); done",
            'touch b; echo "$(sed -n "$((n>9?n-9:1)),5p" f)"'
        ):
            self.admitted(line)
        self.refused(f"echo $(( $({PUSH}) > 1 ))", f"echo $(({PUSH}) )", f"echo $(( `{PUSH}` ))")

    def test_a_reading_of_an_expansion_names_no_file_in_a_nested_script(self):
        self.admitted(
            'bash -c "rm -rf $OUT/*"',
            "ls | xargs -I{} sh -c \"echo {} > '$R/sc-{}.log'\"")
        self.refused(f'bash -c "{PUSH} $OUT"')


if __name__ == "__main__":
    unittest.main()
