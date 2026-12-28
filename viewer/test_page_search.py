import unittest

from viewer.cases import SEARCH_DRIVER, ScriptCase

ALIKE = "точных совпадений нет, показаны похожие"


class SearchTests(ScriptCase):
    """README.md, *What a search finds*, rule by rule."""

    def search(self, *asked):
        """What each query finds after each round of texts it is given."""
        return self.drive(SEARCH_DRIVER, asked)

    def finds(self, *cases):
        """Each case is a query, the texts it finds and those it does not."""
        for (query, found, passed), [got] in zip(cases, self.search(*([q, [*f, *p]] for q, f, p in cases)), strict=True):
            with self.subTest(query):
                self.assertEqual(found, got["all"])

    def test_each_word_is_looked_for_by_itself_and_a_quoted_piece_whole(self):
        self.finds(
            ("panel the", ["the red panel", "panels: the"], ["the red", "a panel"]),
            ('"red panel"', ["the red panel"], ["panel red", "red  panel", "the red penal"]),
            ('"red pa', ["the red panel"], ["pa red"]),
            ('the"red panel"', ["red panel, the"], ["red panel"]),
            ('""', ["anything"], []),
            ("  ", ["anything"], []),
            ("елка ЁЖ", ["Ёлка и еж"], ["ёлка"]),
            ("ёлка", ["елка"], ["палка"]))

    def test_a_word_is_read_in_the_other_layout_both_ways(self):
        self.finds(
            ("ьфшт", ["the main branch"], ["the branch"]),
            ("c,jhrf", ["Сборка упала"], ["тесты"]),
            (",f[f", ["баха"], ["бах"]),
            ("ЬФШТ", ["main"], []),
            ("{jl", ["Ход задач"], ["од"]),
            ("`krf", ["ёлка", "елка"], ["лка"]),
            ('"ьфшт"', ["ьфшт"], ["main"]),
            ("ьфшт c,jhrf", ["сборка main"], ["main", "сборка"]))

    def test_the_other_reading_is_said_only_where_it_alone_found(self):
        cases = [
            ("ьфшт", ["main"], "искали также: main"),
            ("ьфшт", ["main", "ьфшт"], ""),
            ("ьфшт", ["branch"], ""),
            ("main", ["main"], ""),
            ("ьфшт c,jhrf", ["main сборка"], "искали также: main, сборка"),
            ("cjhrf", ["сборка"], f"{ALIKE} · искали также: сорка")]
        for (query, texts, said), [got] in zip(cases, self.search(*([q, t] for q, t, _ in cases)), strict=True):
            with self.subTest(query, texts=texts):
                self.assertEqual(said, got["said"])

    def test_a_similar_one_is_shown_only_where_nothing_is_exact(self):
        exact, other, similar, none = self.search(
            ["search", ["search", "saerch"]],
            ["c,jhrf", ["сборка", "сбрка", "cbjhrx"]],
            ["search", ["saerch", "a serch", "church"]],
            ["search", ["church"]])
        self.assertEqual((["search"], ""), (exact[0]["all"], exact[0]["said"]))
        self.assertEqual(["сборка"], other[0]["all"])
        self.assertEqual((["saerch", "a serch"], ALIKE), (similar[0]["all"], similar[0]["said"]))
        self.assertEqual(([], ""), (none[0]["all"], none[0]["said"]))
        # One that is exact and comes later puts the similar away, and similar ones after it stay out.
        [rounds] = self.search(["search", ["saerch"], ["serch"], ["search"], ["saerch"]])
        self.assertEqual([["saerch"], ["saerch", "serch"], ["search"], ["search"]], [each["all"] for each in rounds])
        self.assertEqual([ALIKE, ALIKE, "", ""], [each["said"] for each in rounds])

    def test_beside_a_similar_word_any_other_may_be_similar_but_one_that_never_is(self):
        self.finds(
            ("panel serach", ["panel search", "pnael search"], ["panel church"]),
            ("main serach", ["main search"], ["mian search", "main church"]),
            ('serach "red panel"', ["search red panel"], ["search red penal"]))

    def test_a_short_word_or_one_with_a_digit_or_a_sign_is_never_similar(self):
        self.finds(
            ("mian", [], ["main"]),
            ("mainn", ["main"], ["mein"]),
            ("#199", [], ["#198"]),
            ("#14099", [], ["#14098"]),
            *((f"sear{sign}ch", [], ["search", f"saer{sign}ch"]) for sign in "1#/\\_."),
            ("abcdeff", [], ["abcde1f", "4abcdef"]),
            ("фисвуаа", [], ["abcde1f"]),
            ("ьфштюзн", ["main.py"], ["main.pu"]),
            # A dot in the other reading alone leaves the word's own as it is.
            ("клчюи", ["ключи"], ["rkxb."]),
            ("main.py", [], ["ьфштюзх"]))

    def test_how_many_edits_a_word_is_forgiven_goes_by_its_length(self):
        self.finds(
            ("vewer", ["viewer"], ["vet"]),
            ("xiexer", [], ["viewer"]),
            ("sandwihc", ["sandwich"], []),
            ("sadnwihc", [], ["sandwich"]),
            ("sadnwihce", ["sandwiches"], []),
            ("xadnwihce", [], ["sandwiches"]),
            # A letter too many, one too few, another one, and two neighbours swapped.
            ("seaarch", ["search"], []),
            ("serch", ["search"], []),
            ("seerch", ["search"], []),
            ("esarch", ["search"], []),
            ("heasrc", [], ["search"]))

    def test_the_beginning_of_a_word_is_enough_and_its_end_is_not(self):
        self.finds(
            ("conudct", ["the conductor"], []),
            ("dutcor", [], ["the conductor"]),
            ("layotu", ["wrong-layout"], []),
            ("worng", ["wrong-layout"], []),
            ("wrong-layotu", ["wrong-layout"], []),
            ("viewr", ["run_viewer.py", "viewer/page"], ["review"]))

    def test_what_was_found_is_marked_the_similar_too(self):
        cases = [
            ("panel ьфшт", ["Panel of Main, panels"], [["Panel", "Main", "panel"]]),
            ("ёлка", ["Елка, ёлки"], [["Елка"]]),
            ('"d p" red', ["red panel"], [["red p"]]),
            ("serach red", ["Red Search-field searching"], [["Red", "Search", "searching"]]),
            # A letter that is two once it is small moves no mark.
            ("panel", ["İİ panel"], [["panel"]])]
        for (query, texts, marks), [got] in zip(cases, self.search(*([q, t] for q, t, _ in cases)), strict=True):
            with self.subTest(query):
                self.assertEqual(marks, got["marks"])

    def test_the_best_come_first(self):
        numbers, whole, similar = self.search(
            ["#14", ["shop#1409 a", "shop#140 b", "shop#14 c"]],
            ["main", ["remains", "a main one"]],
            ["sandwihce", ["sandwihxx", "sandwiches"]])
        self.assertEqual(["shop#14 c", "shop#1409 a", "shop#140 b"], numbers[0]["best"])
        self.assertEqual(["a main one", "remains"], whole[0]["best"])
        self.assertEqual(["sandwiches", "sandwihxx"], similar[0]["best"])
        # One edit fewer is worth more than any number of whole words.
        [turn] = self.search(["sandwihce shop main item", ["sandwihxx shop main item", "sandwiches shops mains items"]])
        self.assertEqual(["sandwiches shops mains items", "sandwihxx shop main item"], turn[0]["best"])


if __name__ == "__main__":
    unittest.main()
