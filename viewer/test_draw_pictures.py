"""The pictures `draw_pictures.py` draws: the ones README.md links, at their sizes, over a run that is made up."""

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from viewer import draw_pictures as dp, test_page_memory as pages
from viewer.test_page_graph import CROWD

README = dp.IMAGES.parent.parent / "README.md"


class TableTests(unittest.TestCase):
    def test_every_picture_the_readme_links_is_one_the_script_draws(self):
        linked = set(re.findall(r"\(docs/images/([^)]+)\.png\)", README.read_text(encoding="utf-8")))
        self.assertIn("resources-light", linked)
        self.assertEqual(set(), linked - dp.PICTURES.keys())

    def test_every_committed_picture_has_the_size_the_script_draws_it_at(self):
        for name, picture in dp.PICTURES.items():
            with self.subTest(name):
                self.assertEqual((picture.width, picture.height), dp.size_of((dp.IMAGES / f"{name}.png").read_bytes()))


class MadeUpTests(unittest.TestCase):
    def test_the_run_is_of_invented_repositories_and_addresses(self):
        invented = {"shop", "shed", "yard"}
        for change in {picture.given for picture in dp.PICTURES.values()}:
            answers = dp.made_up()
            if change:
                change(answers)
            with self.subTest(change):
                self.assertIn({repo["name"] for repo in answers["graph"]["repos"]}, (invented, set(CROWD)))
                self.assertEqual(invented, {night["repo"] for night in answers["runs"]["nights"]})
                hosts = set(re.findall(r"https?://([^/\"\s]+)", json.dumps(answers)))
                self.assertEqual({"example.com"}, hosts)


@unittest.skipUnless(pages.BROWSER or os.environ.get("CI"), "needs Chrome")
class DrawTests(unittest.TestCase):
    def test_a_picture_is_drawn_at_its_size(self):
        with tempfile.TemporaryDirectory() as into:
            self.assertEqual(0, dp.main(["viewer-pulls-card-light", "--into", into]))
            drawn = (Path(into) / "viewer-pulls-card-light.png").read_bytes()
        self.assertEqual((340, 300), dp.size_of(drawn))

    def test_a_frame_that_goes_wrong_leaves_no_picture(self):
        wrong = dp.Picture(300, 200, [dp.Frame(0, 0, 900, 600, act='throw new Error("the act failed");')], "light")
        with tempfile.TemporaryDirectory() as into, mock.patch.dict(dp.PICTURES, {"wrong": wrong}):
            with self.assertRaisesRegex(RuntimeError, "wrong: the act failed"):
                dp.draw("wrong", into)
            self.assertEqual([], os.listdir(into))


if __name__ == "__main__":
    unittest.main()
