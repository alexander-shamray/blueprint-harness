# The comment gate

**The claim: no comment a pull request adds names an issue, a delivery-plan
row, a reviewer or a history, stresses a word, sits in a comment block
longer than `BLOCK_LIMIT`, or is part of a C# `<remarks>` that cites no
section, ADR or `cref`; no pull request but a docs one or a sweep adds
more lines of comment than of code in C# or in TypeScript; no line it adds
to a C# file runs past `WIDTH_LIMIT` columns; and no prose line it adds to a
Markdown file runs past `PROSE_LIMIT`.**
The style guide `docs/harness-local.md` *Documents* names owns the rule:
its section on comments, and the widths of code and of prose; this gate is
their mechanical half. `PROSE_LIMIT` is an upper bound every target shares:
a guide may set a narrower width for prose, which this gate does not hold.

## What it reads

- **The lines the pull request adds**, from `git diff -U0 -M` between the
  merge base and the head, with git's prefixes, rename detection and its
  limit, the diff algorithm, hunk context and a textual patch fixed on the
  command line so that no local configuration or attribute changes what it
  is handed. A renamed file is judged on its changed lines only. A diff that
  changes no file, a path git has to quote, or a header of a shape it does
  not know refuses the run with exit 2 rather than passing it.
- **Each changed file as the head commit holds it**, in the languages the
  rule names: `.cs`, TypeScript (`.ts`, `.mts`, `.cts`), `.html`, `.css`,
  `.scss`, `.py`, `.sh`, `.yml` and `.yaml`, the MSBuild files (`.csproj`,
  `.props`, `.targets`) and `.editorconfig`, for comments; and `.md`, for the
  width of its prose alone. Anything else — a Dockerfile, a Helm template,
  PowerShell, a JavaScript file, `.tsx` — is not read. A file that is not
  UTF-8, Python that does not parse, or TypeScript or an HTML file's script
  whose strings, template literals, comments or brackets do not close, refuses
  the run.
- **Every comment token, and nothing inside another literal as one.** A
  trailing comment is judged as much as a whole-line one, so
  `Call(); // PR-1` fails, and a Python docstring is a comment. A string, a
  character literal, a C# directive's message, a TypeScript template literal
  or regular expression, an HTML attribute, a stylesheet's `url(…)`, a shell
  heredoc or quoted word, a YAML quoted or block scalar and an MSBuild CDATA
  section are code, so a comment-shaped literal is not judged as a comment. The
  scaffold's templates are Python literals for that reason: the gate judges the
  service the scaffold renders when that service is committed, not the strings
  it renders from. The inside of a template literal's `${…}` is code again, so
  a comment there is judged.
- **An HTML file's `<script>` and `<style>` as the languages they are.** A
  script is read as TypeScript, unless its `type` names something other than
  JavaScript, which leaves it code, and a style is read as CSS. The text of a
  `<title>` or a `<textarea>` is code. `//` opens a comment in `.scss` and not
  in `.css`.
- **An Angular component's inline `template:` as HTML and its `styles:` as
  CSS**, because a component's markup is judged alike inline and in a file of
  its own. The key says which literal is which: the string or template literal
  that follows an unquoted `template:` or `styles:` in an object, or each one
  in an array there. A tagged literal, one passed through a call, and one a
  constant holds are code, since nothing beside them says what they are.
- **A workflow's `run:` block as the shell it is.** It is a YAML block scalar,
  and the runner executes it, so its comments are read with the shell reader
  after the block's indentation is removed. A workflow is a file under
  `.github/workflows/` or an `action.yml`; the block is read as POSIX shell
  whatever the step's `shell:` names, which the gate does not check. Any
  other block scalar — a path filter's embedded YAML and a `run:` key in any
  other YAML file included — stays a literal.

Each reader is a small lexer over the one language, stdlib only, on the
licence gate's terms: a gate that needs a `pip install` gets skipped.

## What it judges

**The patterns, on each added line's comment text**, markers stripped: an
issue or pull-request number, with its hash or without it (`#12`, `issue
12`, `PR 12`, `pull request 12`), a delivery-plan row (`PR-7`), a
reviewer (`Copilot`, `Grok`, `CodeQL`, `found in review`), history (`used
to`, `went stale`, `this comment said`) and emphasis (`**…**`, `<b>`). The
list is the gate's `PATTERNS`, which is its one copy. Under `.claude/` a
reviewer's name is allowed, because the harness's helpers are about the
reviewers and naming one there is a subject rather than a history. A path
under a leading `payload/` is judged as the path a sync renders it to, here
and in the workflow reader and the prose exemption, so the harness repository
reads its payload as a target will.

**The block length.** A block is a run of lines holding nothing but comment;
a blank line or a line of code ends it, and a multi-line token — a
docstring, a `/* */` — counts every line it spans. An added comment line is
judged as its whole block in the file after the change, because one added
line can push an old block past the limit. A trailing comment is on a line
of code, so it is never part of a block.

**An uncited `<remarks>`.** A C# `<remarks>`, from the comment its
opening tag leads to its closing tag, or, when it has none, to the next
opening tag or the end of that comment block, whose comment text holds no
`§`, no Appendix E section such as `E.6.13`, no `ADR-` number and no
`cref=`, is a finding at its opening line when
any line of it is added. The pattern is the gate's `CITATION`.

**The width of a C# line.** An added line of a `.cs` file longer than
`WIDTH_LIMIT` characters, its line break and a file's byte-order mark not
counted, is a finding at that line, whatever it holds: code, a comment or
the inside of a literal. A file under a `Migrations/` directory or named
`*.Designer.cs` is generated, so the gate's `GENERATED` exempts it. A line
no diff added — one the gate's base copy judged before the width was in it
— stays until something reads the whole tree: the payload's
`TheShippedTree` only checks that every tracked file can be read, so a
target with C# holds its tracked files to the width in a local suite of its
own, as blueprint-backend's `test_comment_gate_backend.py` does.

**The width of a Markdown prose line.** An added line of a `.md` file longer
than `PROSE_LIMIT` characters, its line break not counted, is a finding at
that line, unless the guide exempts it: a table row, an HTML line, a heading,
a reference definition, a line inside a fenced code block, or one of a file's
leading front matter. A link's target and a bare address are measured as one
character, since the guide lets them run long and not the prose around them.
A fence ends on the character that opened it, at least as long, and one never
closed is a finding where it opens whenever a line at or after it is
added. A line inside a blockquote is tested for a fence and for the
exemptions after its quote markers, and its width is still measured whole, so
a quoted fence and a quoted table row are exempt as unquoted ones are. A fence
opened inside a quote closes only at its own depth and ends when a line drops
below it. Front matter is a
leading block with no blank line before its closing rule. A file under
`docs/superpowers/` is exempt, since a spec is never edited to match the code
that followed it.
Markdown has no comments, so the check sits beside the comment rule and
reads the same added lines. The suite does not hold the tracked files to it,
and the limit is an upper bound: prose wrapped narrower stays as it is.

**Added lines only.** The corpus is brought under the rule by a target's
own comment sweeps, not by this gate refusing every pull request until
they land. Editing a line inside an old
block that already breaks the rule fails, which is the point: the change
that touches it is the one that cuts it.

**What it leaves to the reviewer**, as the guide says: whether a comment
says why, cites its owner rather than copying the argument, or counts
things that live elsewhere. Some pattern words have innocent uses — "the key
used to sign" — and the gate fails them anyway; the answer is to say it
another way.

The suite pairs each reader's comments with the literals beside them that it
must not judge, each pattern with its innocent neighbour, and runs the whole
gate over a throwaway git repository, so the diff half is observed rather
than assumed. It also reads every tracked file in a language the gate reads
for comments, so a file the lexers cannot parse fails the suite before it
fails a pull request; it reads no `.md`, which no lexer parses, the gate
judging only its prose width.

## What it reports, and the ratio it refuses

**Beside its findings, the gate prints what the added lines are made of**:
for C#, for TypeScript, and for Python and shell together, the added lines
that hold only comment against the added lines that hold code, blank lines in
neither. The languages are the gate's `REPORTED`, which HTML, CSS and SCSS are
not among; an inline template's lines are its TypeScript file's, its comments
counted as comment. The scripts' line fails nothing.

**The C# line and the TypeScript line, the gate's `WEIGHED`, each fail a pull
request whose added comment lines outnumber its added code lines in that
language**, as one finding naming both counts; equal counts pass.
Two pull requests are excepted, and the run prints the exception it took:
one whose title is of the `docs` type, as the gate's `DOCS_TITLE` reads it,
because rewording a comment adds comment and no code; and one labelled
`comment-sweep`, the gate's `SWEEP_LABEL`, because a sweep rewrites comments
shorter, so what it adds is comment. CI hands the gate the title in
`PR_TITLE` and the labels, a JSON list of names, in `PR_LABELS`, as the
event that started the run carried them. The gate's workflow takes
`labeled` and `unlabeled` among its `pull_request` types, so a label added
starts a run that reads it; re-running the failed job would not, as it
replays the old event. A title
changed counts at once, since an edit starts a run too. A run without
either, as a local one is, takes no exception, and a `PR_LABELS` that is
not a list of names refuses the run.

**`--tree` judges every line of the tracked files under the paths it is
given**, as the working tree holds them, instead of a diff, and prints the
same report for the whole tree, failing no ratio. It reads the files `--base`
reads, Markdown prose at its width included. It is how a sweep shows that a
tree is under the rule; CI does not run it.

## How it runs

The `gates` job in [`gates.yml`](../workflows/gates.yml), which runs every
gate of that workflow but the duplication gate and posts this one's verdict
on the head as the `comment-gate` commit status, the `comment-gate` check;
a label starts a run of the gates, which in the CI workflow would start a
build and every suite as well.
On a pull request, **the gate that judges is read out of the base commit**,
on the closure gate's design, so a pull request cannot loosen the rule it is
judged by. The suite
runs the head copy only after every verdict is fixed, in a job holding no
write grant, so head test code cannot alter the run ahead of it or post a
status. A base with no gate directory is
judged by the head copy under a warning, the bootstrap, because the pull
request that lands the gate has no base copy. The testing
document `docs/harness-local.md` *Documents* names has the local invocation.
