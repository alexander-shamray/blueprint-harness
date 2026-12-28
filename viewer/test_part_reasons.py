"""Why a night keeps for the owner the rest of an issue it landed in parts, in the page's words."""

import unittest

from viewer import run_viewer as rv


class PartReasonTests(unittest.TestCase):
    def test_each_reason_the_parts_of_an_issue_are_held_for_is_the_conductors_and_in_russian(self):
        for reason in (
            "S1 merged without saying that a part of it landed",
            "6 merges of this run left it open, and a night takes at most 6",
            "2 parts of this run landed and the last left no less to do than the one before it",
            "the last part of this run to land ticked no item of its checklist"
        ):
            with self.subTest(reason):
                said = rv.task_graph.ended(reason)
                self.assertNotRegex(said, "записала: |part|merge")
                self.assertRegex(said, "[а-я]")
                self.assertRegex(reason, rv.task_graph.CONDUCTORS)


if __name__ == "__main__":
    unittest.main()
