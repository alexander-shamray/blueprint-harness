"""What the end-of-job prune deletes from a runner's caches, what it leaves whole, and that it never fails a job."""

import base64
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import prune_caches  # noqa: E402

NOW = 1_800_000_000.0
NUGET, NPM, GRADLE, CHECKOUTS, DOTNET = prune_caches.CACHES


class PruneTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def file(self, cache, path, days, text="x"):
        """A file last read `days` ago, written long before."""
        file = self.root / cache.strip("/") / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        os.utime(file, (NOW - days * prune_caches.DAY, NOW - 900 * prune_caches.DAY))
        return file

    def prune(self, bound=prune_caches.BOUND):
        caches = {str(self.root / cache.strip("/")): patterns for cache, patterns in prune_caches.CACHES.items()}
        with contextlib.redirect_stdout(io.StringIO()):
            return prune_caches.prune(caches, NOW, bound, str(self.root / DOTNET.strip("/")))

    def test_a_path_goes_whole_once_nothing_in_it_was_read_for_thirty_days(self):
        for cache, unit in (
            (NUGET, "pkg/1.0.0"),
            (GRADLE, "wrapper/dists/gradle-8/h"),
            (GRADLE, "caches/modules-2/files-2.1/g/a/1"),
            (GRADLE, "caches/8.1"),
            (GRADLE, "jdks/temurin"),
            (CHECKOUTS, "git/" + "a" * 40),
            (DOTNET, "sdk/10.0.1")
        ):
            with self.subTest(unit=unit):
                old = [self.file(cache, f"{unit}/{name}", 31) for name in ("one", "lib/two")]
                mixed = [self.file(cache, f"{unit}9/{name}", days) for name, days in (("one", 400), ("two", 29))]
                self.assertEqual(1, self.prune()[0])
                self.assertEqual([False, False, True, True], [path.exists() for path in old + mixed])

    def test_over_the_bound_the_least_recently_read_goes_first_and_no_more_than_needed(self):
        files = [self.file(NUGET, f"pkg/{days}/f", days, "x" * 100) for days in (3, 1, 2)]
        self.assertEqual((1, 200), self.prune(bound=250))
        self.assertEqual([False, True, True], [path.exists() for path in files])

    def test_what_no_pattern_matches_stays(self):
        kept = [self.file(GRADLE, "caches/journal-1/file-access.bin", 400), self.file(DOTNET, "dotnet", 400)]
        self.assertEqual(0, self.prune(bound=0)[0])
        self.assertTrue(all(path.exists() for path in kept))

    def test_a_runtime_stays_beside_the_sdk_that_runs_on_it_and_goes_without_it(self):
        config = json.dumps({"runtimeOptions": {"framework": {"name": "Microsoft.NETCore.App", "version": "10.0.7"}}})
        self.file(DOTNET, "sdk/10.0.3/dotnet.runtimeconfig.json", 1, config)
        used, unused = (self.file(DOTNET, f"shared/Microsoft.AspNetCore.App/{version}/f", 400)
                        for version in ("10.0.7", "9.0.1"))
        standard = self.file(DOTNET, "packs/NETStandard.Library.Ref/2.1.0/f", 400)
        self.prune()
        self.assertEqual([True, False, True], [used.exists(), unused.exists(), standard.exists()])
        # An SDK that does not say what it runs on keeps every runtime.
        self.file(DOTNET, "sdk/10.0.4/f", 1)
        unused = self.file(DOTNET, "shared/Microsoft.AspNetCore.App/9.0.1/f", 400)
        self.prune()
        self.assertTrue(unused.exists())

    def test_an_npm_index_entry_goes_with_the_content_it_names(self):
        def entry(name, content_days):
            digest = hashlib.sha512(name.encode()).digest()
            path = digest.hex()
            self.file(NPM, f"_cacache/content-v2/sha512/{path[:2]}/{path[2:4]}/{path[4:]}", content_days)
            line = json.dumps({"key": name, "integrity": "sha512-" + base64.b64encode(digest).decode()})
            return self.file(NPM, f"_cacache/index-v5/aa/bb/{name}", 1, f"\nsum\t{line}")

        gone, kept, package = entry("gone", 31), entry("kept", 1), self.file(NUGET, "pkg/1.0.0/f", 31)
        for cache in prune_caches.CACHES:
            (self.root / cache.strip("/")).mkdir(parents=True, exist_ok=True)
        # Cut off at the first slow delete, which is another cache's.
        with mock.patch.object(prune_caches.shutil, "rmtree", side_effect=[None] * 5 + [KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                self.prune()
        self.assertEqual([False, False, True], [package.exists(), gone.exists(), kept.exists()])

    @unittest.skipUnless(hasattr(os, "O_NOATIME"), "only Linux reads without an access time")
    def test_the_prune_does_not_count_as_a_read(self):
        read = [
            self.file(DOTNET, "sdk/10.0.3/dotnet.runtimeconfig.json", 20, "{}"),
            self.file(NPM, "_cacache/index-v5/aa/bb/c", 20, '\nsum\t{"integrity": null}')]
        self.prune()
        self.assertEqual([NOW - 20 * prune_caches.DAY] * 2, [path.stat().st_atime for path in read])

    def test_what_a_cut_off_prune_set_aside_goes(self):
        aside = self.file(NUGET, f"{prune_caches.ASIDE}/0/f", 0)
        self.assertEqual((0, 0), self.prune())
        self.assertFalse(aside.exists())

    def test_it_works_once_a_day(self):
        stamp, seen = self.root / "stamp", []
        cache = {str(self.root / "cache"): ("*",)}
        # The first run leaves the stamp whose age the later ones read.
        for later in (0, 3600, prune_caches.DAY + 60):
            now = (stamp.stat().st_mtime if later else NOW) + later
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(0, prune_caches.main(cache, stamp, lambda: now))
            seen.append(bool(out.getvalue()))
        self.assertEqual([True, False, True], seen)


@unittest.skipUnless(sys.platform == "linux", "the hook runs in the runner's Linux image")
class HookTest(unittest.TestCase):
    def test_a_prune_that_fails_is_said_and_does_not_fail_the_job(self):
        with tempfile.TemporaryDirectory() as root:
            hook = Path(root, "job-completed.sh")
            hook.write_bytes((HERE / "job-completed.sh").read_bytes())
            Path(root, "prune_caches.py").write_text("raise SystemExit(3)\n")
            done = subprocess.run(["bash", "-e", str(hook)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((0, "ci-runner: the caches were not pruned: exit 3\n"), (done.returncode, done.stdout))


if __name__ == "__main__":
    unittest.main()
