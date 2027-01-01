"""The list-shape gate's subject: the lists it must find, the shapes it must accept and what its fixer may change.

Every fixed text is judged and fixed once more, so each case is also one of a second run that changes nothing.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import list_shape_gate as gate

GATE = Path(__file__).with_name("list_shape_gate.py")


def kinds(lang, text):
    return [finding.message.partition(" run")[0] for finding in gate.judge(lang, text)]


class Shapes(unittest.TestCase):
    def fixes(self, lang, before, after, kind=None):
        """`before` is a finding, of `kind` where one is named, and the fixer makes `after` of it and stops there."""
        found = kinds(lang, before)
        self.assertTrue(found, before)
        if kind:
            self.assertIn(kind, found)
        fixed, left = gate.fix(lang, before)
        self.assertEqual(after, fixed)
        self.assertEqual([], left)
        self.assertEqual([], kinds(lang, fixed))
        self.assertEqual((fixed, []), gate.fix(lang, fixed))

    def keeps(self, lang, text):
        self.assertEqual([], kinds(lang, text))
        self.assertEqual((text, []), gate.fix(lang, text))


LONG = "aVeryLongNameThatTakesUpRoomOnTheLineSoThatTheListDoesNotFitIt"


class CSharp(Shapes):
    def test_each_kind_of_list_is_found_and_joined_where_it_fits(self):
        cases = {
            "the parameters of `Send`": ("void Send(int a,\n    int b) { }\n", "void Send(int a, int b) { }\n"),
            "the parameters of `Order`": ("record Order(int A,\n    int B);\n", "record Order(int A, int B);\n"),
            "the arguments of `Send`": ("Send(a,\n    b, c);\n", "Send(a, b, c);\n"),
            "the elements of a collection": ("int[] x = [1, 2,\n    3];\n", "int[] x = [1, 2, 3];\n"),
            "the members between braces": (
                "var x = new P { A = 1,\n    B = 2 };\n",
                "var x = new P { A = 1, B = 2 };\n",
            ),
            "the elements of a tuple": ("var x = (a,\n    b);\n", "var x = (a, b);\n"),
            "the type arguments of `Map`": ("Map<int,\n    string> x;\n", "Map<int, string> x;\n"),
            "the members of an enum": ("enum E { A,\n    B, C }\n", "enum E { A, B, C }\n"),
            "the subscripts of `grid`": ("x = grid[a,\n    b];\n", "x = grid[a, b];\n"),
            "one declaration of several names": ("int a = 1,\n    b = 2;\n", "int a = 1, b = 2;\n"),
        }
        for kind, (before, after) in cases.items():
            with self.subTest(kind=kind):
                self.fixes("cs", before, after, kind)

    def test_a_list_too_long_for_one_line_takes_one_line_for_each(self):
        self.fixes(
            "cs",
            f"    Send({LONG}, {LONG},\n        c);\n",
            f"    Send(\n        {LONG},\n        {LONG},\n        c);\n")
        # One continuation line that holds them all is ragged too.
        self.fixes("cs", f"    Send(\n        {LONG}, {LONG});\n", f"    Send(\n        {LONG},\n        {LONG});\n")

    def test_a_line_past_the_width_is_split_and_one_at_it_is_kept(self):
        name = "a" * (gate.WIDTH_LIMIT - len("Send(, b);"))
        self.keeps("cs", f"Send({name}, b);\n")
        self.fixes("cs", f"Send({name}a, bb);\n", f"Send(\n    {name}a,\n    bb);\n")

    def test_the_brackets_of_an_initialiser_and_a_collection_take_lines_of_their_own(self):
        self.fixes(
            "cs",
            f"var x = new P {{ A = {LONG},\n    B = {LONG} }};\n",
            f"var x = new P\n{{\n    A = {LONG},\n    B = {LONG}\n}};\n",
        )
        self.fixes(
            "cs",
            f"int[] x = [{LONG}, {LONG},\n    c];\n",
            f"int[] x =\n[\n    {LONG},\n    {LONG},\n    c\n];\n",
        )

    def test_an_initialiser_of_one_member_opens_where_a_list_in_it_splits(self):
        # Its member on a line of its own may leave room for the list.
        name = "a" * 36
        for head in ("new P", "new", "new Of<P>(b)", "y with", "new N.P[]"):
            with self.subTest(head=head):
                self.fixes(
                    "cs",
                    f"    var request = {head} {{ Content = new StringContent({name}, {name}, type) }};\n",
                    f"    var request = {head}\n    {{\n        Content = new StringContent({name}, {name}, type)\n"
                    "    };\n")
        opened = f"var x = new P\n{{\n    A = Of(\n        {LONG},\n        {LONG})\n}};\n"
        for before in (f"Of({LONG}, {LONG})", f"Of({LONG},\n    {LONG})"):
            with self.subTest(before=before):
                self.fixes("cs", f"var x = new P {{ A = {before} }};\n", opened)
        self.fixes(
            "cs",
            f"Send(new P {{ A = new Q {{ B = Of({LONG}, {LONG}) }} }});\n",
            "Send(new P\n{\n    A = new Q\n    {\n        B = Of(\n"
            f"            {LONG},\n            {LONG})\n    }}\n}});\n")

    def test_an_initialiser_of_one_member_stays_where_its_list_joins_and_no_other_brace_opens(self):
        self.fixes("cs", "var x = new P { A = Of(a,\n    b) };\n", "var x = new P { A = Of(a, b) };\n")
        self.fixes(
            "cs",
            f"if (x is P {{ A: Of({LONG}, {LONG}) }})\n{{\n}}\n",
            f"if (x is P {{ A: Of(\n    {LONG},\n    {LONG}) }})\n{{\n}}\n")

    def test_a_column_that_would_fit_one_line_is_kept(self):
        self.keeps("cs", "Send(\n    a,\n    b);\n")

    def test_a_lambda_among_the_arguments_moves_whole(self):
        self.fixes(
            "cs",
            "Send(a, item =>\n{\n    Call(item);\n}, b);\n",
            "Send(\n    a,\n    item =>\n    {\n        Call(item);\n    },\n    b);\n",
        )

    def test_nested_lists_are_each_judged_for_themselves(self):
        self.keeps("cs", "Send(\n    Of(a, b),\n    Of(c, d));\n")
        self.fixes(
            "cs",
            "Send(\n    Of(a,\n        b),\n    Of(c, d));\n",
            "Send(\n    Of(a, b),\n    Of(c, d));\n",
            "the arguments of `Of`",
        )

    def test_a_comment_between_elements_stays_beside_its_element(self):
        self.fixes(
            "cs",
            "Send(a, // first, or not\n    b, c);\n",
            "Send(\n    a, // first, or not\n    b,\n    c);\n",
        )
        self.fixes(
            "cs",
            "Send(a,\n    // what b is\n    b, c);\n",
            "Send(\n    a,\n    // what b is\n    b,\n    c);\n",
        )

    def test_a_less_than_that_compares_opens_no_list(self):
        self.keeps("cs", "var x = a < b\n    && c > d;\n")
        self.assertEqual(["the arguments of `F`"], kinds("cs", "F(a < b,\n    c > (d), e);\n"))

    def test_a_comma_in_a_string_or_a_comment_parts_nothing(self):
        for text in (
            'Send("a, b" +\n    "c, d");\n',
            'Send($"{Of(a, b)}, {c:N2}" +\n    $"{d}, e");\n',
            'Send(@"a, ""b"",\n  c");\n',
            'Send("""\n    a, b,\n    c\n    """);\n',
            "Send(a /* b, c */\n    + d);\n",
            "Send(','\n    + d);\n",
        ):
            with self.subTest(text=text):
                self.keeps("cs", text)

    def test_an_interpolated_string_among_the_elements_is_one_of_them(self):
        self.fixes("cs", 'Send($"{Of(a, b)}, {c}",\n    d, e);\n', 'Send($"{Of(a, b)}, {c}", d, e);\n')

    def test_the_text_of_a_raw_string_is_never_moved(self):
        text = f'Send({LONG}, """\n  a,\n      b\n  """,\n    {LONG});\n'
        fixed, left = gate.fix("cs", text)
        self.assertEqual([], left)
        self.assertIn('"""\n  a,\n      b\n  """', fixed)

    def test_a_crlf_file_keeps_its_line_ends(self):
        self.fixes(
            "cs",
            f"Send({LONG}, {LONG},\r\n    c);\r\n",
            f"Send(\r\n    {LONG},\r\n    {LONG},\r\n    c);\r\n",
        )

    def test_a_directive_between_the_elements_leaves_the_list_alone(self):
        self.keeps("cs", "Send(a,\n#if DEBUG\n    b, c,\n#endif\n    d);\n")

    def test_the_first_branch_of_an_if_is_the_one_read(self):
        text = "#if A\nvoid F(int a,\n    int b) {\n#else\nvoid F( {\n#endif\n}\n"
        self.assertEqual(["the parameters of `F`"], kinds("cs", text))

    def test_statements_type_bodies_and_bases_are_no_lists(self):
        self.keeps("cs", "class A : B,\n    C\n{\n    int x;\n    void F() { }\n}\n")
        self.keeps("cs", "for (int i = 0, j = 1;\n    i < j; i++) { }\n")

    def test_an_initialiser_joins_the_line_of_the_bracket_before_it(self):
        self.fixes("cs", "var x = new P()\n{\n    A = 1, B = 2\n};\n", "var x = new P() { A = 1, B = 2 };\n")
        self.fixes("cs", "var x = new[]\n{\n    1, 2,\n    3\n};\n", "var x = new[] { 1, 2, 3 };\n")

    def test_an_attribute_list_stays_under_the_line_before_it(self):
        for before in ("#region Tests", "#pragma warning disable X", "[Fact]"):
            with self.subTest(before=before):
                self.fixes("cs", f"{before}\n[A,\n    B]\nvoid F() {{ }}\n", f"{before}\n[A, B]\nvoid F() {{ }}\n")

    def test_a_variable_named_as_a_kind_of_type_declares_none(self):
        for head in (
            "return record with",
            "var record = new P",
            "x = extension with",
            "var x = from record in records select new",
            "var x = from a in b where a == record select new",
        ):
            with self.subTest(head=head):
                self.fixes("cs", f"{head} {{ A = 1,\n    B = 2 }};\n", f"{head} {{ A = 1, B = 2 }};\n")
        for word in ("with", "switch", "is", "as"):
            with self.subTest(word=word):
                self.fixes(
                    "cs",
                    f"F(record {word} {{ A = 1,\n    B = 2 }});\n",
                    f"F(record {word} {{ A = 1, B = 2 }});\n")
        for head in ("record A", "[B] record struct A", "public sealed record A<T>", "extension(A a)"):
            with self.subTest(head=head):
                self.keeps("cs", f"{head}\n{{\n    int a = 1,\n        b = 2, c;\n}}\n".replace("\n        b", " b"))

    def test_what_does_not_close_refuses_the_run(self):
        for text in (
            "var x = \"a\n;\n",
            "var x = @\"a;\n",
            'var x = """a;\n',
            "var x = 'a\n;\n",
            "/* a\n",
            'x = $"{a;\n'
        ):
            with self.subTest(text=text), self.assertRaises(gate.Unreadable):
                gate.judge("cs", text)

    def test_an_initialiser_after_a_constraint_is_a_list(self):
        self.fixes(
            "cs",
            "T F<T>() where T : class => new P { A = 1,\n    B = 2 };\n",
            "T F<T>() where T : class => new P { A = 1, B = 2 };\n",
        )
        self.keeps("cs", "class A<T> where T : class\n{\n    int[] x = [1, 2]; int y;\n}\n")

    def test_a_closer_beside_the_last_element_is_found_and_the_column_kept(self):
        self.fixes("cs", "int[] x =\n[\n    a,\n    b];\n", "int[] x =\n[\n    a,\n    b\n];\n")
        self.fixes(
            "cs",
            "var x = new P\n{\n    A = 1,\n    B = 2 };\n",
            "var x = new P\n{\n    A = 1,\n    B = 2\n};\n",
        )
        self.keeps("cs", "Send(\n    a,\n    b);\n")

    def test_a_bracket_after_a_cast_opens_a_collection(self):
        after = "\n[\n    a,\n    b\n];\n"
        for cast in ("string[]", "int[,]", "List<int>", "int?", "string"):
            with self.subTest(cast=cast):
                self.fixes(
                    "cs",
                    f"var x = ({cast})[\n    a,\n    b];\n",
                    f"var x = ({cast}){after}",
                    "the elements of a collection",
                )
        self.fixes("cs", "return (string[])[\n    a,\n    b];\n", f"return (string[]){after}")
        for value in ("(grid)", "typeof(int[])", "F(a)", "(a[i])"):
            with self.subTest(value=value):
                self.fixes("cs", f"x = {value}[a,\n    b];\n", f"x = {value}[a, b];\n", "the subscripts")

    def test_the_closers_after_a_list_count_against_the_width(self):
        name = "a" * (gate.WIDTH_LIMIT - len("    new P { A = , B = 2 }));"))
        self.keeps("cs", f"Send(Of(\n    c,\n    new P {{ A = {name}, B = 2 }}));\n")
        wide = f"Send(Of(\n    c,\n    new P {{ A = {name}a, B = 2 }}));\n"
        self.assertEqual([3], [found.line for found in gate.judge("cs", wide, {3})])
        # A file judged whole may hold such a line from before the closers counted.
        self.keeps("cs", wide)
        split = f"Send(Of(\n    c,\n    new P\n    {{\n        A = {name}a,\n        B = 2\n    }}));\n"
        self.assertEqual((split, []), gate.fix("cs", wide, {3}))

    def test_an_accepted_list_on_an_element_line_of_a_named_one_is_split_only_where_that_line_is_written(self):
        inner = "Of(x, " + "y" * (gate.WIDTH_LIMIT - len("    Of(x, )")) + ")"
        kept = f"Send(\n    a,\n    {inner});\n"
        self.fixes("cs", f"Send(a,\n    {inner});\n", kept, "the arguments of `Send`")
        split = kept.replace("Of(x, ", "Of(\n        x,\n        ")
        self.fixes("cs", f"Send(a,\n  {inner});\n", split, "the arguments of `Send`")

    def test_a_tuple_that_ends_in_a_lambdas_block_has_its_closer_on_a_line_of_its_own(self):
        for opens in ("() =>", "delegate", "delegate (int x)"):
            with self.subTest(opens=opens):
                self.fixes(
                    "cs",
                    f"Run((a, {opens}\n{{\n    X();\n}}));\n",
                    f"Run((\n    a,\n    {opens}\n    {{\n        X();\n    }}\n));\n",
                )
        self.fixes(
            "cs",
            f"Run(({LONG}, new P {{ A = {LONG},\n    B = 2 }}));\n",
            f"Run((\n    {LONG},\n    new P {{ A = {LONG}, B = 2 }}));\n",
        )
        self.fixes(
            "cs",
            f"Run(({LONG}, new P(1) {{ A = {LONG},\n    B = 2 }}));\n",
            f"Run((\n    {LONG},\n    new P(1) {{ A = {LONG}, B = 2 }}));\n",
        )

    def test_a_line_one_step_in_moves_by_whole_steps(self):
        self.fixes(
            "cs",
            f"F(G(x)\n    .H(), {LONG}, {LONG});\n",
            f"F(\n    G(x)\n        .H(),\n    {LONG},\n    {LONG});\n",
        )

    def test_a_column_less_than_a_step_in_is_found_and_indented(self):
        self.fixes("cs", "Send(\na,\nb);\n", "Send(\n    a,\n    b);\n")
        self.fixes("cs", "    Send(\n      a,\n      b);\n", "    Send(\n        a,\n        b);\n")
        self.keeps("cs", "Send(\n        a,\n        b);\n")
        # What a tab is worth is the editor's.
        self.keeps("cs", "\tSend(\n\t\ta,\n\t\tb);\n")

    def test_names_that_do_not_fit_one_line_are_left_to_a_hand(self):
        text = f"int {LONG} = 1,\n    {LONG}2 = 2;\n"
        fixed, left = gate.fix("cs", text)
        self.assertEqual(text, fixed)
        self.assertEqual(1, len(left))
        self.assertIn("one declaration for each name", left[0].message)


class TypeScript(Shapes):
    def test_each_kind_of_list_is_found_and_joined_where_it_fits(self):
        cases = {
            "the parameters of `send`": (
                "function send(a: A,\n  b: B) {}\n",
                "function send(a: A, b: B) {}\n",
            ),
            "the arguments of `send`": ("send(a,\n  b, c);\n", "send(a, b, c);\n"),
            "the elements of a collection": ("const x = [a, b,\n  c];\n", "const x = [a, b, c];\n"),
            "the members between braces": (
                "const x = { a: 1,\n  b: 2 };\n",
                "const x = { a: 1, b: 2 };\n",
            ),
            "the type arguments of `Map`": (
                "let x: Map<string,\n  number>;\n",
                "let x: Map<string, number>;\n",
            ),
            "the members of an enum": ("enum E { A,\n  B, C }\n", "enum E { A, B, C }\n"),
        }
        for kind, (before, after) in cases.items():
            with self.subTest(kind=kind):
                self.fixes("ts", before, after, kind)

    def test_an_export_that_renames_the_default_is_a_list(self):
        self.fixes("ts", "export { default as A,\n  B } from './x';\n", "export { default as A, B } from './x';\n")

    def test_a_tuple_type_is_a_list(self):
        self.fixes("ts", "type P = [a: A,\n  b: B];\n", "type P = [a: A, b: B];\n")

    def test_several_names_in_one_declaration_are_left_to_a_hand(self):
        text = "let a = 1,\n  b = 2;\n"
        self.assertEqual(["one declaration of several names"], kinds("ts", text))
        self.assertEqual(text, gate.fix("ts", text)[0])

    def test_a_list_too_long_for_one_line_takes_one_line_for_each(self):
        self.fixes("ts", f"send({LONG}, {LONG},\n  c);\n", f"send(\n  {LONG},\n  {LONG},\n  c\n);\n")

    def test_the_shapes_prettier_gives_are_kept(self):
        for text in (
            "it('adds, and says so', () => {\n  run();\n});\n",
            "setTimeout(() => {\n  run();\n}, 100);\n",
            "it('adds', () => {\n  run();\n}, 100);\n",
            "const x = [\n  1, 2, 3,\n  4, 5, 6,\n];\n",
            f"const x = send('{LONG}', '{LONG}', b);\n",
        ):
            with self.subTest(text=text):
                self.keeps("ts", text)

    def test_a_column_less_than_a_step_in_is_found_and_indented(self):
        self.fixes("ts", "send(\n a,\n b\n);\n", "send(\n  a,\n  b\n);\n")

    def test_an_element_in_the_middle_that_runs_on_is_no_shape_of_prettiers(self):
        self.fixes("ts", "send(a, () => {\n  run();\n}, c);\n", "send(\n  a,\n  () => {\n    run();\n  },\n  c\n);\n")

    def test_a_line_break_that_ends_a_statement_or_a_member_is_kept(self):
        self.fixes(
            "ts",
            "send(a, () => {\n  b()\n  c()\n}, d, () => {\n  e()\n})\n",
            "send(\n  a,\n  () => {\n    b()\n    c()\n  },\n  d,\n  () => {\n    e()\n  }\n)\n",
        )
        self.fixes(
            "ts",
            "function send(a: A,\n  b: {\n    c: C\n    d: D\n  }) {}\n",
            "function send(\n  a: A,\n  b: {\n    c: C\n    d: D\n  }\n) {}\n",
        )

    def test_nested_lists_and_a_comment_between_elements(self):
        self.fixes(
            "ts",
            "send(\n  of(a,\n    b),\n  c,\n);\n",
            "send(\n  of(a, b),\n  c,\n);\n",
            "the arguments of `of`",
        )
        self.fixes(
            "ts",
            "send(a, // first, or not\n  b, c);\n",
            "send(\n  a, // first, or not\n  b,\n  c\n);\n",
        )

    def test_a_less_than_that_compares_opens_no_list(self):
        self.keeps("ts", "const x = a < b\n  && c > d;\n")

    def test_a_comma_in_a_template_a_regex_or_a_string_parts_nothing(self):
        for text in (
            "send(`${of(a, b)}, c\n  d, e`);\n",
            "send(/[,(]/.test(a)\n  && b);\n",
            "send('a, b' +\n  \"c, d\");\n",
        ):
            with self.subTest(text=text):
                self.keeps("ts", text)

    def test_a_crlf_file_keeps_its_line_ends(self):
        self.fixes("ts", "send(a,\r\n  b, c);\r\n", "send(a, b, c);\r\n")

    def test_what_does_not_close_refuses_the_run(self):
        for text in ("send(a, b;\n", "const x = 'a\n';\n", "send(a));\n", "const x = `a;\n"):
            with self.subTest(text=text), self.assertRaises(gate.Unreadable):
                gate.judge("ts", text)


class Python(Shapes):
    def test_each_kind_of_list_is_found_and_joined_where_it_fits(self):
        cases = {
            "the parameters of `send`": ("def send(a,\n         b, c):\n    pass\n", "def send(a, b, c):\n    pass\n"),
            "the arguments of `send`": ("send(a,\n     b, c)\n", "send(a, b, c)\n"),
            "the elements of a collection": ("x = [a, b,\n     c]\n", "x = [a, b, c]\n"),
            "the members between braces": ("x = {1: a,\n     2: b}\n", "x = {1: a, 2: b}\n"),
            "the elements of a tuple": ("x = (a,\n     b, c)\n", "x = (a, b, c)\n"),
            "the subscripts of `dict`": ("x: dict[str,\n        int]\n", "x: dict[str, int]\n"),
            "the names imported": ("from a import (b,\n               c)\n", "from a import (b, c)\n"),
        }
        for kind, (before, after) in cases.items():
            with self.subTest(kind=kind):
                self.fixes("py", before, after, kind)

    def test_a_list_too_long_for_one_line_takes_one_line_for_each(self):
        self.fixes("py", f"send({LONG}, {LONG},\n     c)\n", f"send(\n    {LONG},\n    {LONG},\n    c)\n")

    def test_the_closer_leads_after_a_trailing_comma_and_in_the_header_of_a_block(self):
        self.fixes(
            "py",
            f"x = [{LONG}, {LONG},\n     c,]\n",
            f"x = [\n    {LONG},\n    {LONG},\n    c,\n]\n",
        )
        self.fixes(
            "py",
            f"def send({LONG}, {LONG},\n         c):\n    pass\n",
            f"def send(\n    {LONG},\n    {LONG},\n    c\n):\n    pass\n",
        )

    def test_match_and_case_are_headers_only_where_the_statement_ends_in_a_colon(self):
        listed = f"\n    {LONG},\n    {LONG},\n    c"
        for name in ("match = re.search", "case.assertEqual", "match.f", "match: T = f"):
            with self.subTest(name=name):
                self.fixes("py", f"{name}({LONG}, {LONG},\n    c)\n", f"{name}({listed})\n")
        self.fixes(
            "py",
            f"match f({LONG}, {LONG},\n    c):\n    case _:\n        pass\n",
            f"match f({listed}\n):\n    case _:\n        pass\n",
        )
        deeper = listed.replace("\n", "\n    ")
        self.fixes(
            "py",
            f"match a:\n    case A({LONG}, {LONG},\n        c) if d[1]:  # why\n        pass\n",
            f"match a:\n    case A({deeper}\n    ) if d[1]:  # why\n        pass\n",
        )
        self.fixes(
            "py",
            f"match a:\n    case A({LONG}, {LONG},\n        c) if any(  # why\n            d):\n        pass\n",
            f"match a:\n    case A({deeper}\n    ) if any(  # why\n            d):\n        pass\n",
        )

    def test_the_entries_of_a_dict_that_opens_mid_line_stand_a_step_past_it(self):
        for closer in ("]})", "],\n})"):
            with self.subTest(closer=closer):
                self.fixes(
                    "py",
                    f"x = g([a, b,\n    c], {{\n    1: [d],\n    2: [{LONG}{closer}\n",
                    f"x = g(\n    [a, b, c],\n    {{\n        1: [d],\n        2: [{LONG}"
                    f"{closer.replace(chr(10), chr(10) + '    ')}\n",
                )
        # One entry alone is no list, so no later pass would mend it.
        self.fixes(
            "py",
            f"x = g([{LONG}, b,\n    c], {{\n    1: [{LONG}]}})\n",
            f"x = g(\n    [{LONG}, b, c],\n    {{\n        1: [{LONG}]}})\n",
        )

    def test_a_line_aligned_inside_an_elements_bracket_stays_aligned(self):
        self.fixes(
            "py",
            f"send({LONG}, [a for a in b\n{' ' * (len(LONG) + 8)}if a], {LONG})\n",
            f"send(\n    {LONG},\n    [a for a in b\n     if a],\n    {LONG})\n",
        )

    def test_a_lambda_and_a_comprehension_hold_commas_that_part_nothing(self):
        self.keeps("py", "x = sorted(\n    a,\n    key=lambda one, two=1: (one, two))\n")
        self.keeps("py", "x = [a for a, b\n     in c]\n")
        self.fixes("py", "send(a, lambda b, c:\n     b, d)\n", "send(a, lambda b, c: b, d)\n")

    def test_nested_lists_and_a_comment_between_elements(self):
        self.fixes("py", "send(\n    of(a,\n       b),\n    c)\n", "send(\n    of(a, b),\n    c)\n")
        self.fixes(
            "py",
            "send(a,  # first, or not\n     b, c)\n",
            "send(\n    a,  # first, or not\n    b,\n    c)\n",
        )

    def test_a_less_than_is_never_a_bracket(self):
        self.keeps("py", "x = (a < b\n     and c > d)\n")

    def test_a_comma_in_a_string_parts_nothing(self):
        self.keeps("py", 'x = f"{of(a, b)}, {c:>{d}}"\ny = ("a, b"\n     "c, d")\n')

    def test_an_f_string_among_the_elements_is_one_of_them(self):
        self.fixes("py", 'send(f"{of(a, b)}, {c}",\n     d, e)\n', 'send(f"{of(a, b)}, {c}", d, e)\n')

    def test_the_text_of_a_string_is_never_moved_though_it_opens_like_a_comment(self):
        text = f'send({LONG}, f"""\n  #!/bin/sh\n  {{a}}\n""",\n     {LONG})\n'
        fixed, left = gate.fix("py", text)
        self.assertEqual([], left)
        self.assertIn('f"""\n  #!/bin/sh\n  {a}\n"""', fixed)

    def test_lines_aligned_under_the_bracket_move_with_their_element(self):
        self.fixes(
            "py",
            f"send({LONG}, {LONG}, a +\n     b)\n",
            f"send(\n    {LONG},\n    {LONG},\n    a +\n    b)\n",
        )

    def test_a_crlf_file_keeps_its_line_ends(self):
        self.fixes("py", "send(a,\r\n     b, c)\r\n", "send(a, b, c)\r\n")

    def test_what_does_not_parse_refuses_the_run(self):
        with self.assertRaises(gate.Unreadable):
            gate.judge("py", "x = (a,\n")


class Comments(unittest.TestCase):
    """A split hands on the comment that ended a line of several elements, which now stands beside one of them."""

    def moves(self, lang, before, after, *lines):
        fixed, left = gate.fix(lang, before)
        self.assertEqual(after, fixed)
        self.assertEqual(list(lines), [found.line for found in left])
        self.assertTrue(all("this comment" in found.message for found in left), left)
        self.assertEqual((fixed, []), gate.fix(lang, fixed))

    def test_a_comment_that_ends_a_line_of_several_elements_is_named(self):
        self.moves("cs", "Send(a, b, // of both\n    c);\n", "Send(\n    a,\n    b, // of both\n    c);\n", 3)
        self.moves(
            "py",
            f"send({LONG}, {LONG})  # of all\n",
            f"send(\n    {LONG},\n    {LONG})  # of all\n",
            3)
        self.moves(
            "ts",
            "send(a, b, // of both\n  c, d); // of the call\n",
            "send(\n  a,\n  b, // of both\n  c,\n  d\n); // of the call\n",
            3,
            6)

    def test_a_comment_that_followed_one_element_is_not(self):
        self.moves("cs", "Send(a, // of a\n    b, c);\n", "Send(\n    a, // of a\n    b,\n    c);\n")
        self.moves("cs", "Send(a, b,\n    c // of c\n    );\n", "Send(\n    a,\n    b,\n    c // of c\n);\n")


class Tables(Shapes):
    def test_a_marked_table_is_left_alone_with_every_list_in_it(self):
        self.keeps("py", "# list-shape: table\nX = [\n    1, 0,\n    0, 1,\n]\n")
        self.keeps("py", "X = [  # list-shape: table\n    1, 0,\n    0, 1,\n]\n")
        self.keeps("cs", "int[] x =\n[\n    // list-shape: table\n    1, 0,\n    0, 1,\n];\n")
        self.keeps("cs", "// list-shape: table\nSend(Of(1,\n    2), 3,\n    4);\n")

    def test_the_marker_covers_its_own_list_alone(self):
        text = "# list-shape: table\nX = [\n    1, 0,\n    0, 1,\n]\nsend(a,\n     b, c)\n"
        self.assertEqual(["the arguments of `send`"], kinds("py", text))

    def test_a_marker_inside_a_string_marks_nothing(self):
        self.assertTrue(kinds("py", 'x = "list-shape: table"\nsend(a,\n     b, c)\n'))


class TheProof(unittest.TestCase):
    def test_a_fix_that_would_change_a_token_writes_nothing(self):
        for lang, text, bad in (
            ("cs", "Send(a,\n    b, c);\n", ""),
            ("ts", "send(a,\n  b, c);\n", ";"),
            ("py", "send(a,\n     b, c)\n", "0"),
        ):
            real = gate.Source._blank
            gate.Source._blank = lambda self, k: bad + "x"
            try:
                with self.subTest(lang=lang), self.assertRaisesRegex(gate.Unreadable, "more than blanks"):
                    gate.fix(lang, text)
            finally:
                gate.Source._blank = real

    def test_what_is_compared_holds_the_comments_and_the_blocks(self):
        self.assertNotEqual(gate.said("cs", "a(); // b\n"), gate.said("cs", "a(); // c\n"))
        self.assertNotEqual(gate.said("py", "if a:\n    b\n    c\n"), gate.said("py", "if a:\n    b\nc\n"))
        self.assertEqual(gate.said("py", "a(b,\n  c)\n"), gate.said("py", "a(b, c)\n"))

    def test_a_list_indented_by_tabs_is_left_to_a_hand(self):
        text = f"\tSend({LONG}, {LONG},\n\t\tc);\n"
        fixed, left = gate.fix("cs", text)
        self.assertEqual(text, fixed)
        self.assertEqual(1, len(left))


class Touched(unittest.TestCase):
    TEXT = "send(a,\n     b, lambda: [\n         c\n     ],\n     d)\nsend(e,\n     f, g)\n"

    def test_a_list_is_judged_whole_where_a_line_of_its_own_is_touched(self):
        self.assertEqual([1], [found.line for found in gate.judge("py", self.TEXT, {5})])
        self.assertEqual([6], [found.line for found in gate.judge("py", self.TEXT, {6})])

    def test_an_edit_inside_an_element_does_not_touch_the_list_around_it(self):
        self.assertEqual([], gate.judge("py", self.TEXT, {3}))

    def test_the_fixer_leaves_the_lists_no_touched_line_is_in(self):
        fixed, left = gate.fix("py", self.TEXT, {6})
        self.assertEqual([], left)
        self.assertEqual(self.TEXT.replace("send(e,\n     f, g)", "send(e, f, g)"), fixed)


class Settings(unittest.TestCase):
    def test_no_config_declares_nothing_clean(self):
        self.assertEqual(([], []), gate.settings(None))

    def test_a_config_it_does_not_know_refuses_the_run(self):
        for raw in (
            "[",
            "[]",
            '{"cleam": []}',
            '{"clean": "src"}',
            '{"clean": [""]}',
            '{"clean": ["/src"]}',
            '{"except": ["src\\\\a"]}'
        ):
            with self.subTest(raw=raw), self.assertRaises(gate.Unreadable):
                gate.settings(raw)

    def test_a_glob_crosses_directories_by_two_stars_alone(self):
        for glob, path, matches in (
            ("src/**", "src/a/b.cs", True),
            ("src/*", "src/a/b.cs", False),
            ("**/b.cs", "b.cs", True),
            ("src/**/b.cs", "src/b.cs", True),
            ("src/?.cs", "src/ab.cs", False),
        ):
            with self.subTest(glob=glob, path=path):
                self.assertEqual(matches, bool(gate._pattern(glob).match(path)))


RAGGED = "Send(a,\n    b, c);\n"
SHAPED = "Send(a, b, c);\n"


class Repository(unittest.TestCase):
    """The gate as CI runs it, over a repository of its own."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.top = Path(directory.name)
        self.git("init", "-q", "-b", "main")
        self.commit({"src/Old.cs": RAGGED + "\n\nCall();\n", "README.md": "a\n"})
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        who = ("-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false")
        done = subprocess.run(
            ["git", *who, *args],
            cwd=self.top,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True)
        return done.stdout

    def commit(self, files):
        for name, text in files.items():
            path = self.top / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text if isinstance(text, bytes) else text.encode())
        self.git("add", "-A")
        self.git("commit", "-qm", "a change")

    def run_gate(self, *args):
        done = subprocess.run(
            [sys.executable, str(GATE), *args],
            cwd=self.top,
            capture_output=True,
            text=True,
            encoding="utf-8")
        return done.returncode, done.stdout + done.stderr

    def test_a_touched_list_is_refused_with_its_file_and_line_and_an_untouched_one_is_not(self):
        self.commit({"src/New.cs": "Call();\n" + RAGGED, "src/Old.cs": RAGGED + "\n\nCall(1);\n"})
        code, out = self.run_gate("--base", self.base, "--head", "HEAD")
        self.assertEqual(1, code, out)
        self.assertIn("::error file=src/New.cs,line=2::the arguments of `Send` run over several lines", out)
        self.assertNotIn("src/Old.cs:", out)

    def test_a_tree_the_config_says_is_clean_is_judged_whole(self):
        self.commit({gate.CONFIG: json.dumps({"clean": ["src/**"]})})
        code, out = self.run_gate("--base", self.base)
        self.assertEqual(1, code, out)
        self.assertIn("src/Old.cs:1:", out)
        self.assertIn("1 of them whole", out)

    def test_a_clean_glob_that_matches_nothing_refuses_the_run(self):
        self.commit({gate.CONFIG: json.dumps({"clean": ["source/**"]})})
        code, out = self.run_gate("--base", self.base)
        self.assertEqual(2, code, out)
        self.assertIn("matches no file", out)

    def test_generated_excepted_and_managed_files_are_not_judged(self):
        self.commit({
            gate.CONFIG: json.dumps({"except": ["src/Made/**"]}),
            gate.MANIFEST: json.dumps({"files": {"tools/a.py": "0"}}),
            "src/Made/A.cs": RAGGED,
            "src/Migrations/B.cs": RAGGED,
            "src/C.Designer.cs": RAGGED,
            "src/D.g.cs": RAGGED,
            "tools/a.py": "send(a,\n     b, c)\n",
        })
        self.assertEqual(0, self.run_gate("--base", self.base)[0])

    def test_every_language_it_reads_is_judged(self):
        names = ["a.cs", "a.ts", "a.mts", "a.cts", "a.py"]
        self.commit({name: "send(a,\n     b, c)\n" for name in names})
        _, out = self.run_gate("--base", self.base)
        self.assertEqual(set(gate.LANGUAGES), {Path(name).suffix for name in names})
        for name in names:
            with self.subTest(name=name):
                self.assertIn(f"{name}:1:", out)

    def test_a_file_it_cannot_read_refuses_the_run_by_name(self):
        for name, held in (("a.py", "x = (\n"), ("b.cs", b"// \xff\n")):
            with self.subTest(name=name):
                self.commit({name: held})
                code, out = self.run_gate("--base", self.base)
                self.assertEqual(2, code, out)
                self.assertIn(name, out)
                self.git("rm", "-q", name)

    def test_a_base_that_is_the_head_refuses_the_run(self):
        self.assertEqual(2, self.run_gate("--base", "HEAD")[0])

    def test_fix_rewrites_what_the_branch_touches_and_a_second_run_changes_nothing(self):
        self.commit({"src/New.cs": b"\xef\xbb\xbf" + RAGGED.replace("\n", "\r\n").encode()})
        code, out = self.run_gate("--base", self.base, "--fix")
        self.assertEqual(0, code, out)
        fixed = b"\xef\xbb\xbf" + SHAPED.replace("\n", "\r\n").encode()
        self.assertEqual(fixed, (self.top / "src/New.cs").read_bytes())
        self.assertTrue((self.top / "src/Old.cs").read_text().startswith("Send(a,\n"))
        self.assertIn("fixed 0 of", self.run_gate("--base", self.base, "--fix")[1])

    def test_fix_leaves_a_clean_file_the_gate_accepts_as_it_was(self):
        call = "Send(Of(a, b));\n"
        wide = call.replace("b", "b" * (gate.WIDTH_LIMIT - len(call) + 3))
        self.commit({"src/Old.cs": wide})
        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit({gate.CONFIG: json.dumps({"clean": ["src/**"]}), "src/New.cs": RAGGED})
        code, out = self.run_gate("--base", self.base)
        self.assertEqual(1, code, out)
        self.assertNotIn("src/Old.cs", out)
        code, out = self.run_gate("--base", self.base, "--fix")
        self.assertEqual(0, code, out)
        self.assertIn("fixed 1 of 2 file(s)", out)
        self.assertEqual(wide, (self.top / "src/Old.cs").read_text())
        self.assertEqual(SHAPED, (self.top / "src/New.cs").read_text())

    def test_fix_over_a_tree_rewrites_its_tracked_files_alone(self):
        (self.top / "src/Untracked.cs").write_bytes(RAGGED.encode())
        self.assertEqual(1, self.run_gate("--tree", "src")[0])
        self.assertEqual(0, self.run_gate("--tree", "src", "--fix")[0])
        self.assertEqual(0, self.run_gate("--tree", "src")[0])
        self.assertEqual(RAGGED.encode(), (self.top / "src/Untracked.cs").read_bytes())

    def test_a_comment_the_fixer_moved_is_named_with_its_line_and_fails_the_run(self):
        self.commit({"src/New.cs": "Call();\nSend(a, b, // of both\n    c);\n"})
        code, out = self.run_gate("--base", self.base, "--fix")
        self.assertEqual(1, code, out)
        self.assertIn("src/New.cs:4: this comment", out)
        self.assertIn("1 finding(s) left to a hand", out)

    def test_a_file_it_refuses_leaves_every_other_unwritten(self):
        self.commit({"src/A.cs": RAGGED, "src/B.ts": "send(a;\n"})
        self.assertEqual(2, self.run_gate("--tree", "src", "--fix")[0])
        self.assertEqual(RAGGED.encode(), (self.top / "src/A.cs").read_bytes())

    def test_a_tree_that_holds_no_file_it_reads_refuses_the_run(self):
        self.assertEqual(2, self.run_gate("--tree", "README.md")[0])


if __name__ == "__main__":
    unittest.main()
