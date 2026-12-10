# The duplication gate

**The claim: no slice of this repository holds more duplicated lines than the
baseline recorded for it.** It is a ratchet. The duplication a target already
has stays, a rise fails the pull request that makes it, and `record` lowers
the baseline once lines have gone.

## The baseline

`.github/duplication-gate/baseline.json` is the target's own file, and no sync
writes it. Without one the gate judges nothing and says so.

```json
{
  "slices": {
    "production": {
      "files": ["src/**/*.ts"],
      "except": ["**/*.spec.ts"],
      "duplicated_lines": 75
    },
    "tests": {
      "files": ["src/**/*.spec.ts", "e2e/**/*.ts"],
      "duplicated_lines": null
    }
  },
  "outside": ["*.config.ts"]
}
```

- **A slice is measured alone**, against its own number. Production code and
  tests are separate slices, because tests repeat far more and one number
  over both would let production code hide in it.
- **`files` and `except` are git's globs** from the repository's root: `*`
  stays inside a directory and `**/` crosses them. Only tracked files are
  read. Generated code belongs in `except`.
- **`duplicated_lines`** is the baseline; `null` leaves a slice unbounded,
  measured and printed and never failing. A slice without the key is not
  recorded yet, and `check` refuses it.
- **`outside`** names files of a kind some slice reads that no slice should.
  Any other such file is named in a warning, so a new directory does not go
  uncounted unseen.

## What it counts

[jscpd](https://github.com/kucherenko/jscpd), at the version `package.json`
pins and with everything `package-lock.json` pins, finds the clones: a run of
at least `MIN_TOKENS` tokens over at least `MIN_LINES` lines that another
place in the slice repeats. The count is jscpd's `duplicatedLines`, lines and
not a share, so code added beside a clone does not move it.

`measure` copies each slice into an empty directory, so no `.jscpd.json`,
`package.json` or ignore file of the repository's changes the count, and
Windows and Linux walk the files in one order, which moves the count by a few
lines. It lifts jscpd's own limits, which leave out a file over 1000 lines or
100 KB in silence, so a count is higher than a plain `npx jscpd` prints.

## What it refuses

`check` exits 1 for a slice over its baseline, naming up to ten clones, those
in files the pull request changes first. It exits 2, which is red as well,
when it cannot judge:

- a baseline it cannot parse, or a slice not recorded;
- a slice that matches no file, or two that match the same one;
- a missing report, or one that leaves out a file of the slice long enough to
  hold a clone.

## Recording

```bash
tool="$(mktemp -d)"
cp .github/duplication-gate/package.json .github/duplication-gate/package-lock.json "$tool"
(cd "$tool" && npm ci --ignore-scripts)
py -3.12 .github/duplication-gate/duplication_gate.py measure --jscpd "$tool" --reports "$tool/reports"
py -3.12 .github/duplication-gate/duplication_gate.py record --reports "$tool/reports"
```

`record` writes each measured count that is lower than its baseline, or that
has none. It writes nothing and exits 1 when a slice is over, unless
`--raise <slice>` says the rise is meant. With `check` in place of `record`,
and `--base origin/main` to compare the baselines, the same lines judge a
branch locally.

## How it runs

Steps of the `gates` job in [`gates.yml`](../workflows/gates.yml), run only
once every other gate's verdict is posted and beside no token, because jscpd
is an npm package: nothing it runs can reach a verdict or the grant that
posts one. A red duplication gate fails the `gates` job, a check no ruleset
requires; the gate posts no check of its own.

**The gate and the jscpd pin come from the base commit**, so a pull request is
not judged by a gate it edits. **The baseline comes from the pull request**: a
rise that is meant lands by recording it in the same change. A baseline that
is higher than the base's, unbounded, reading other files, or gone is a
warning on the run, for the review to weigh.

A sync that moves the pin is therefore judged under the old one, and the next
pull request under the new. Where the new jscpd counts more, record the
target's baseline again, with `--raise`, right after that sync.

## What it does not claim

- A clone is of tokens. One whose names, literals or comments differ is not
  counted, and jscpd reads a template literal as one token, so an Angular
  inline template is not measured.
- `jscpd:ignore-start` and `jscpd:ignore-end` in a comment hide what is
  between them.
- Two pull requests can each be under the baseline and over it together; the
  next one is then red until the baseline or the code is put right.

```bash
py -3.12 -m unittest discover -s .github/duplication-gate
```
