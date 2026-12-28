import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from viewer import group_state

RUN, BEGAN, MINUTE = "20260101-010101", 1_767_225_600.0, 60


def iso(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


class GroupStateTests(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.repo = Path(held.name)
        self.night = self.repo / "artifacts" / "dispatch" / RUN
        self.entry = {"status": "running", "worktree": "tree", "launched": iso(BEGAN)}

    def put(self, path, value, at):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")
        os.utime(path, (at, at))

    def pid(self, at):
        self.put(self.night / "A1.pid", 1, at)

    def ended(self, at, **more):
        self.put(self.night / "A1.session.json", {"started": iso(BEGAN), "ended": iso(at), **more}, at)

    def result(self, at):
        self.put(self.repo / "tree" / "artifacts" / "dispatch" / RUN / "A1.json", {}, at)

    def at(self, minutes, working=False, **known):
        """What the group is at so many minutes after its launch."""
        found = group_state.at(
            self.repo,
            self.night,
            "A1",
            self.entry,
            working=working,
            now=BEGAN + minutes * MINUTE,
            **known)
        return found and found.state

    def test_a_launch_with_no_process_is_a_start_and_then_a_loss(self):
        self.assertEqual(
            ["starting", "starting", "absent", "absent", "lost"],
            [self.at(minutes) for minutes in (0, 1.9, 2, 5, 5.1)])

    def test_a_merged_group_nobody_has_closed_two_minutes_after_its_end_is_closing(self):
        self.pid(BEGAN)
        self.ended(BEGAN + 60 * MINUTE)
        self.assertEqual("merged", self.at(62, merged=True))
        self.assertEqual("closing", self.at(62))

    def test_a_result_with_no_session_record_yet_is_an_end(self):
        self.pid(BEGAN)
        self.result(BEGAN + 60 * MINUTE)
        self.assertEqual(["closing", "unread"], [self.at(minutes) for minutes in (70, 75)])

    def test_the_result_of_a_session_before_this_launch_is_no_end(self):
        for minutes in (5, 60):
            self.result(BEGAN - minutes * MINUTE)
            self.assertEqual(["starting", "lost"], [self.at(at) for at in (1, 6)])

    def test_an_end_nobody_reads_is_told_from_when_it_was(self):
        self.pid(BEGAN)
        self.ended(BEGAN + 60 * MINUTE)
        for merged in (False, True):
            self.assertEqual(["unread"], [self.at(75, merged=merged)])
        found = group_state.at(self.repo, self.night, "A1", self.entry, working=False, now=BEGAN + 80 * MINUTE)
        self.assertEqual(BEGAN + 60 * MINUTE, found.since)

    def test_a_process_gone_with_no_word_of_its_end_is_lost_five_minutes_after_it_last_wrote(self):
        self.pid(BEGAN)
        wrote = BEGAN + 60 * MINUTE
        self.assertEqual(["closing", "lost"], [self.at(minutes, wrote=wrote) for minutes in (64, 66)])
        self.assertEqual("lost", self.at(66))

    def test_a_record_with_no_time_and_no_process_is_lost(self):
        self.entry["launched"] = None
        self.assertEqual("lost", self.at(0))

    def test_a_status_that_is_its_own_word_is_left_to_it(self):
        self.ended(BEGAN + MINUTE)
        for status in ("done", "handed-back", "merged-claimed", "yielded", None):
            self.entry["status"] = status
            self.assertIsNone(self.at(60), status)

    def test_a_group_that_waits_for_its_relaunch_is_closing_only_while_its_new_end_is_unread(self):
        self.ended(BEGAN + MINUTE)
        for status in ("relaunch", "window", "week", "account"):
            self.entry.update(status=status, absorbed=iso(BEGAN))
            self.assertIsNone(self.at(60), status)
            self.entry["absorbed"] = iso(BEGAN - MINUTE)
            self.assertEqual("closing", self.at(2), status)

    def test_a_running_group_whose_end_is_read_waits_for_its_relaunch(self):
        self.pid(BEGAN)
        self.ended(BEGAN + MINUTE)
        self.entry["absorbed"] = iso(BEGAN)
        self.assertEqual(["absent", "absent"], [self.at(minutes) for minutes in (3, 60)])

    def test_an_ordinary_life_read_every_five_seconds_has_no_red_in_it(self):
        """Its process comes 90 seconds after the launch and goes at 60 minutes, its runner writes the record 20 seconds
        later, and the dispatcher closes the group three minutes after that."""
        seen, came, gone, closed = [], 90, 3600, 3800
        for second in range(0, 4000, 5):
            if second == came:
                self.pid(BEGAN + second)
            if second == gone + 20:
                self.ended(BEGAN + gone)
            if second == closed:
                self.entry["status"] = "done"
            working = came <= second < gone
            state = self.at(second / 60, working, wrote=BEGAN + min(second, gone), merged=second > gone - 30)
            if seen[-1:] != [state]:
                seen.append(state)
        self.assertEqual(["starting", None, "merged", None], seen)


if __name__ == "__main__":
    unittest.main()
