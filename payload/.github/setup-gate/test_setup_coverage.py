"""The coverage scan: the programs a repository's scripts start, read from each kind of file, against the manifest."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import setup_coverage
import test_setup_docs


def commands(script: str) -> set[str]:
    return setup_coverage.shell_commands(script)[0]


class ShellTests(unittest.TestCase):
    def test_each_command_of_a_pipeline_a_list_and_a_substitution_is_a_program(self) -> None:
        script = 'set -euo pipefail\nout="$(git log | head -1)" && jq . <"$f" || cat `which tr`; sort -u x\n'
        self.assertEqual(commands(script), {"git", "head", "jq", "cat", "which", "sort"})

    def test_builtins_reserved_words_and_assignments_are_no_program(self) -> None:
        script = ("if [ -n \"$x\" ]; then\n  local y=1\n  FOO=bar BAZ=qux gh pr view\nelif true; then :\n"
                  "else echo no >&2; exit 2\nfi\nwhile read -r line; do printf '%s' \"$line\"; done <<<\"$x\"\n")
        self.assertEqual(commands(script), {"gh"})

    def test_the_program_a_runner_starts_is_read_past_its_options(self) -> None:
        self.assertEqual(
            commands("timeout 30 git fetch\nxargs -n 1 rm\nsudo -E apt install x\ncommand -v jq\n"),
            {"timeout", "git", "xargs", "rm", "sudo", "apt", "jq"})

    def test_quoted_text_comments_heredocs_and_arithmetic_start_nothing(self) -> None:
        script = ("# grep here is prose\necho 'sed -n 1p' \"awk is quoted\"\ncat <<'EOF'\nnot a; command\nEOF\n"
                  "cat <<-EOF\n\tdocker run\n\tEOF\n(( count += 1 ))\nn=$(( n * 2 ))\nwc -l\n")
        self.assertEqual(commands(script), {"cat", "wc"})

    def test_case_patterns_and_for_lists_are_no_program(self) -> None:
        script = ("case \"$1\" in\n  start|stop) git status ;;\n  -*) usage ;;\n  *) tr a b ;;\nesac\n"
                  "for name in alpha beta; do basename \"$name\"; done\n")
        found, _ = setup_coverage.shell_commands(script)
        self.assertEqual(found, {"git", "usage", "tr", "basename"})

    def test_a_function_definition_is_returned_apart_from_the_programs(self) -> None:
        found, functions = setup_coverage.shell_commands("usage() {\n  sed -n 2p \"$0\"\n}\nfunction die {\n  :\n}\n")
        self.assertEqual((found, functions), ({"sed"}, {"usage", "die"}))

    def test_arrays_braces_and_paths_name_no_program(self) -> None:
        script = 'args=(one two)\n"${GIT:-git}" status\n./local.sh\n$HOME/bin/x\n[[ $a && -f b ]] && mkdir d\n'
        self.assertEqual(commands(script), {"mkdir"})

    def test_an_arithmetic_expansion_ends_where_its_parentheses_close(self) -> None:
        self.assertEqual(commands("echo $((a + b)) items\nwc -l\n"), {"wc"})

    def test_a_substitution_inside_double_quotes_is_read(self) -> None:
        self.assertEqual(commands('echo "count: $(wc -l < f) at $(date +%s)"\n'), {"wc", "date"})

    def test_a_quoted_substitution_ends_where_the_shell_ends_it(self) -> None:
        for body in (
            "cat <<EOF\nit's one) line\nEOF\n",
            "cat f # don't stop :)\n",
            "cat \"it's\"",
            "case $x in a) cat f ;; b) : ;; esac",
            "echo case; cat f",
            " (cat f)"
        ):
            with self.subTest(body=body):
                self.assertEqual(commands(f'out="$({body})"\njq .\n'), {"cat", "jq"})

    def test_a_substitution_among_words_that_start_nothing_is_read(self) -> None:
        for script in (
            "for x in a $(ls d) b; do wc $x; done",
            'for x in "$(ls d)"; do wc $x; done',
            "case $(ls d) in ls) wc f ;; esac",
            "case `ls d` in ls) wc f ;; esac",
            "[[ $(ls d) == git ]] && wc f",
            'xs=(git "$(ls d)" tr)\nwc f',
            "xs=(case $(ls d))\nwc f",
            "xs+=($(ls d) git); wc f"
        ):
            with self.subTest(script=script):
                self.assertEqual(commands(script), {"ls", "wc"})

    def test_the_words_after_a_substitution_are_still_arguments(self) -> None:
        self.assertEqual(commands("wc $(ls d) git\n$(ls d) git\nx=$(ls d) tr a b\n"), {"wc", "ls", "tr"})
        self.assertEqual(
            commands("diff <(ls a) <(ls b) git\nwhile read -r x; do :; done < <(tr a b)\n"),
            {"diff", "ls", "tr"})

    def test_a_runner_s_option_values_do_not_end_the_search(self) -> None:
        for line in (
            "timeout -s KILL 5 git x",
            "timeout -k 5 10 git x",
            "timeout --signal=KILL 5 git x",
            'timeout "$t" git x',
            "xargs -n 1 -P 4 git x",
            "xargs -n1 -I {} git x",
            "xargs -0rn 1 git x",
            "xargs 2>/dev/null git x",
            "sudo -u bob -E git x",
            "env -u HOME -C dir A=b git x",
            "env -P /usr/bin git x",
            "env --argv0 other git x",
            "nohup git x",
            "exec 2>&1 git x"
        ):
            with self.subTest(line=line):
                self.assertEqual(commands(line) - set(setup_coverage.RUNNERS), {"git"})


class WorkflowTests(unittest.TestCase):
    def test_bash_run_steps_are_read_and_a_step_in_another_shell_is_not(self) -> None:
        text = ("jobs:\n  a:\n    steps:\n      - name: One\n        run: git status\n"
                "      - name: Two\n        shell: pwsh\n        run: Get-Item x; gh pr list\n"
                "      - name: Three\n        run: |\n          jq . f\n          echo \"${{ github.sha }}\"\n"
                "      - run: 'tee out'\n        shell: bash\n")
        self.assertEqual(
            setup_coverage.workflow_scripts(text),
            ["git status", "          jq . f\n          echo \"${{ github.sha }}\"", "tee out"])

    def test_a_default_shell_decides_a_step_that_names_none(self) -> None:
        text = ("defaults:\n  run:\n    shell: pwsh\njobs:\n  a:\n    steps:\n      - run: Get-Item x\n"
                "      - run: git status\n        shell: bash\n  b:\n    defaults:\n      run:\n        shell: bash\n"
                "    steps:\n      - run: jq . f\n  c:\n    steps:\n      - run: Write-Host hi\n")
        self.assertEqual(setup_coverage.workflow_scripts(text), ["git status", "jq . f"])

    def test_a_default_written_after_the_steps_still_decides_them(self) -> None:
        text = ("jobs:\n  a:\n    steps:\n      - run: Get-Item x\n    defaults:\n      run:\n        shell: pwsh\n"
                "  b:\n    steps:\n      - run: git status\n")
        self.assertEqual(setup_coverage.workflow_scripts(text), ["git status"])
        late = "jobs:\n  a:\n    steps:\n      - run: Get-Item x\ndefaults:\n  run:\n    shell: pwsh\n"
        self.assertEqual(setup_coverage.workflow_scripts(late), [])

    def test_a_job_s_own_default_wins_over_a_workflow_default_written_after_it(self) -> None:
        text = ("jobs:\n  a:\n    defaults:\n      run:\n        shell: bash\n# a note at the margin\n"
                "    steps:\n      - run: git status\n  b:\n    steps:\n      - run: Get-Item x\n"
                "defaults:\n  run:\n    shell: pwsh\n")
        self.assertEqual(setup_coverage.workflow_scripts(text), ["git status"])


class Repository(unittest.TestCase):
    """A built tree, read without git, against the generator suite's manifest."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.body = test_setup_docs.manifest()
        self.write("setup/manifest.json", json.dumps(self.body))
        self.write("scripts/run.sh", "#!/usr/bin/env bash\ngit status\nhelper() { :; }\nhelper\n")
        self.write("scripts/lib.sh", "shared() {\n  :\n}\n")
        self.write("scripts/use.sh", "shared\n")
        self.write("hooks/guard", "#!/bin/sh\npython3.14 -c pass\n")
        self.write("notes/plain", "docker is mentioned in prose\n")
        self.write("tool.py", 'import subprocess\nsubprocess.run(["gh", "pr", "view"])\nshutil.which("brew")\n')
        self.write(".github/workflows/ci.yml", "jobs:\n  a:\n    steps:\n      - run: jq . x\n")
        self.write(
            "web/package.json",
            json.dumps({
                "scripts": {"lint": "eslint . && npm test", "fmt": "prettier"},
                "devDependencies": {"eslint": "9", "@scope/prettier": "3"}}))
        self.write("node_modules/dep/run.sh", "unlisted\n")

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write_manifest(self) -> None:
        self.write("setup/manifest.json", json.dumps(self.body))

    def main(self) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = setup_coverage.main(["--root", str(self.root)])
        return code, out.getvalue()

    def test_every_kind_of_script_is_read_and_functions_and_installed_packages_are_not_programs(self) -> None:
        found = setup_coverage.programs(self.root)
        self.assertEqual(sorted(found), ["brew", "gh", "git", "jq", "npm", "python3.14"])
        self.assertEqual(found["gh"], ["tool.py"])
        self.assertEqual(found["npm"], ["web/package.json"])

    def test_a_program_no_tool_names_fails_with_the_files_that_start_it(self) -> None:
        code, out = self.main()
        self.assertEqual(code, 1)
        self.assertIn("`gh` runs in tool.py", out)
        self.assertIn("`jq` runs in .github/workflows/ci.yml", out)
        self.assertNotIn("`git`", out, "a tool's key covers its program")
        self.assertNotIn("`python3.14`", out, "a check's program is covered")

    def test_provides_and_not_programs_cover_the_rest(self) -> None:
        self.body["tools"]["git"]["provides"] = ["gh", "jq"]
        self.body["not_programs"] = {"npm": "A word the scan misreads, with why."}
        self.write_manifest()
        self.assertEqual(self.main(), (0, ""))

    def test_a_file_the_harness_sync_manages_is_not_this_repository_s_to_document(self) -> None:
        self.write(
            ".harness/manifest.json",
            json.dumps({"harness_commit": "0" * 40, "files": {"tool.py": "0" * 64, "web/package.json": "0" * 64}}))
        found = setup_coverage.programs(self.root)
        self.assertNotIn("gh", found)
        self.assertNotIn("npm", found)
        self.assertIn("git", found)

    def test_a_broken_manifest_exits_2(self) -> None:
        self.write("setup/manifest.json", "{")
        self.assertEqual(self.main()[0], 2)


class ThisCopyTests(unittest.TestCase):
    def test_the_scan_reads_the_scripts_beside_it(self) -> None:
        # Its subject, not its findings: a reader that stopped matching would pass every target.
        # In a target every file beside this one is the sync's, which the scan leaves out: read them anyway.
        here = Path(setup_coverage.__file__).resolve().parents[2]
        with mock.patch.object(setup_coverage, "managed", return_value=set()):
            found = setup_coverage.programs(here)
        for name in ("python", "git"):
            with self.subTest(name=name):
                self.assertIn(name, found)


if __name__ == "__main__":
    unittest.main()
