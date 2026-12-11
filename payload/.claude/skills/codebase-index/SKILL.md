---
name: codebase-index
description: Use before answering repository questions about architecture, implementation, symbols, references, dependencies, refactoring impact, data flow, or bugs. Query the local hybrid index first so the agent reads only evidence-bearing file:line ranges instead of scanning the repository, and verify evidence gathered earlier before relying on it.
allowed-tools: Bash(bash .claude/skills/codebase-index/scripts/cbx search:*), Bash(bash .claude/skills/codebase-index/scripts/cbx explain:*), Bash(bash .claude/skills/codebase-index/scripts/cbx architecture:*), Bash(bash .claude/skills/codebase-index/scripts/cbx symbol:*), Bash(bash .claude/skills/codebase-index/scripts/cbx refs:*), Bash(bash .claude/skills/codebase-index/scripts/cbx impact:*), Bash(bash .claude/skills/codebase-index/scripts/cbx diff-impact:*), Bash(bash .claude/skills/codebase-index/scripts/cbx path:*), Bash(bash .claude/skills/codebase-index/scripts/cbx describe:*), Bash(bash .claude/skills/codebase-index/scripts/cbx verify:*), Bash(bash .claude/skills/codebase-index/scripts/cbx stats:*), Bash(bash .claude/skills/codebase-index/scripts/cbx doctor:*), Bash(bash .claude/skills/codebase-index/scripts/cbx update:*), Bash(bash .claude/skills/codebase-index/scripts/cbx index:*), Read, Grep, Glob
---

# Codebase Index

Use the local index before reading repository files.

The wrappers need the `codebase-index` package on the interpreter
`.harness/agent-rules.md`, *Hard rules*, pins
(`py -3.12 -m pip install codebase-index`).
If they exit 127, the index is unavailable this session; use Grep/Glob.
`cbx` exits 3 when the index is one the refresh hook would refuse to open,
and 4 when no Python 3.12 or newer can judge it; use Grep/Glob then too, and
report the exit 3 message, which names what a branch tracked under the cache.

The operating principle is **Find → Trace → Verify → Predict**:

- **Find** the implementation with ranked retrieval.
- **Trace** behaviour through definitions, callers, dependencies, and paths.
- **Verify** that evidence you already hold is still true before relying on it.
- **Predict** change impact while preserving an explicit evidence trail.

## Route the question

Run every command as
`bash .claude/skills/codebase-index/scripts/cbx <subcommand> …`.
That wrapper exports `CBX_NO_SKILL_AUTO_UPDATE=1` and refuses `graph`,
`clean`, `init` and `watch`. Single-quote each term: the shell runs a
`$(…)` or a backtick pair inside double quotes before the wrapper reads a
word. The package is named `codebase-index`; do not invoke that console
script directly.

| Intent | Command |
|---|---|
| Where is X done, asked in words? | `bash .claude/skills/codebase-index/scripts/cbx search 'X' --mode fts --limit 3 --session <tag> --json` |
| Where is the symbol X implemented? | `bash .claude/skills/codebase-index/scripts/cbx search 'X' --limit 3 --session <tag> --json` |
| How does X work? | `bash .claude/skills/codebase-index/scripts/cbx explain 'X' --session <tag> --json` |
| What is this codebase? | `bash .claude/skills/codebase-index/scripts/cbx architecture --json` |
| Find a named symbol | `bash .claude/skills/codebase-index/scripts/cbx symbol 'X' --json` |
| Who calls or references X? | `bash .claude/skills/codebase-index/scripts/cbx refs 'X' --json` |
| What changes if X changes? | `bash .claude/skills/codebase-index/scripts/cbx impact 'X' --json` |
| What does my current diff affect? | `bash .claude/skills/codebase-index/scripts/cbx diff-impact --json` |
| How are X and Y connected? | `bash .claude/skills/codebase-index/scripts/cbx path 'X' 'Y' --json` |
| Describe X and its neighbourhood | `bash .claude/skills/codebase-index/scripts/cbx describe 'X' --json` |
| Is what I read earlier still true? | `bash .claude/skills/codebase-index/scripts/cbx verify --session <tag> --json` |

**The term goes in single quotes.** Inside double quotes bash still runs a
`$(…)`, a backtick or a `$VAR` the term carries, and a term copied out of a
log, an error or a branch's file can carry one. Write a single quote inside
the term as `'\''`.

**`search` takes `--limit 3`**, and no other subcommand takes it at all. The
default is ten and no configuration file changes it — `cli.py` and the MCP
server each hardcode the number — so the seven results past the third arrive
whether or not they are read, and on this corpus they find the implementation
no more often than the first three do. `test_index_skill_examples.py` holds
every `search` line under this skill to that value.

Which section owns a rule is not a question for this index: half those
answers are absent from ten results and the rest rank below the fifth, so
grep the product specification `docs/harness-local.md` *Documents* names
instead of widening.

**The term picks the mode.** A term in words alone, a question, a text or an
error message, takes `--mode fts`; a term naming a symbol, a `CamelCase` or
`snake_case` identifier among its words, takes the default `hybrid`; and
exact symbol work takes `--mode symbol`. Measured on 2026-12-11 at
`--limit 3` (blueprint-harness#1106): on twenty worded questions about
blueprint-harness, `fts` found an answer for 15 and `hybrid` for 9; on
sixteen about blueprint-backend, `fts` found 4 of the 9 worded and `hybrid`
2, while `hybrid` found all 7 that name a symbol and `fts` 5. The hybrid
ranking weighs symbol and path matches above the chunk whose words answer.

The embeddings backend is the package's default, `noop`, and stays there, so
pure `vector` mode has nothing to search: local embeddings were measured on
2026-09-21 and rejected. On a
fourteen-question benchmark they lowered code retrieval from 8/8 to 6/8 at
`--limit 3`, gained nothing on rule ownership that the grep above does not,
and cost about 3 GB of packages, a 326-second vector build and a model load
per query; and `codebase-index` 2.0.0 cannot build their table as shipped,
since it sizes the vector column from a `dim` set only inside `embed()`.
Measured again on 2026-12-10 on a GPU (blueprint-harness#1053), over twenty
`/ship`-style questions on that repository's 21 582 chunks, they gain
nothing: at `--limit 3` recall reads 0.325 in `hybrid` without vectors, with
`all-MiniLM-L6-v2` and with `Qwen/Qwen3-Embedding-0.6B`, a code-capable
model, and at 5 and 10 it moves by 0.03 at most either way. The GPU cuts
a MiniLM build from 372 to 39 seconds, but importing the model's packages
alone takes about eleven seconds, so a per-edit refresh would rise from
2.7 seconds to about 15 on either device. Do not turn them on again
without a new reason.

Read [references/commands.md](references/commands.md) only when command options
or routing remain unclear.

## Evidence protocol

1. Pick one session tag for this conversation (for example `auth-fix-1`) and
   pass `--session <tag>` to every `search` and `explain`.
2. Run the best-matching command with `--json`.
3. Check `index` before trusting the payload:
   - missing → run `bash .claude/skills/codebase-index/scripts/cbx index`, then
     repeat;
   - stale with fewer than 20 changed files → run
     `bash .claude/skills/codebase-index/scripts/cbx update`;
   - stale with 20 or more changed files → run
     `bash .claude/skills/codebase-index/scripts/cbx index`;
   - fresh → continue.
4. Start with ranks 1–3. Read only `recommended_reads` line ranges.
5. Trace one additional hop only when the question requires behaviour,
   ownership, or impact.
6. Before answering or editing from evidence gathered earlier in the task, run
   this, and reread anything whose state is not `valid` or `relocated`:

   ```bash
   bash .claude/skills/codebase-index/scripts/cbx verify --session <tag> --json
   ```

7. Answer with `file:line` evidence and state uncertainty explicitly.

Do not open whole files when a line range is available. A snippet may already
be sufficient. `skeletonized: true` means the response intentionally folded
unrelated body lines; read the supplied range when the missing body matters.

## Evidence memory

- `reused: true` with `snippet: null` — this session already received that
  exact text and its source is unchanged. Use your earlier copy; if you can no
  longer see it, Read the range.
- `memory.invalidated` — evidence this session received has changed since.
  Treat your earlier copy as wrong and reread before relying on it.
- `stale: true` — the index is older than the file. Run
  `bash .claude/skills/codebase-index/scripts/cbx update` or Read the range.
- A tag belongs to one context. Never give it to a subagent or another
  conversation. Start a new tag after the context is cleared or compacted, or
  whenever earlier snippets are no longer visible to you.

Verdict states and citing evidence in notes: [references/memory.md](references/memory.md).

## Confidence contract

- **high** — answer from the indexed evidence.
- **medium** — read the recommended ranges and confirm the key claim with one
  targeted lookup if necessary.
- **low** or no results — follow `fallback_suggestions`, then use a narrow
  Grep/Glob fallback.

On `refs` and `impact`, an empty result is inconclusive whatever `coverage`
reports. The C# graph carries call edges but not every use: a registration
like `services.AddScoped<IFoo, Foo>()` is recorded against neither name, so
`impact 'Foo' --direction up` answers with no dependents and
`coverage.partial: false` while four composition roots name it. Confirm with a
targeted Grep before saying that nothing references the target, and never
report an empty graph result as an absence.

Edges carry `confidence`:

- `extracted` — exact parser evidence;
- `inferred` — heuristic resolution;
- `ambiguous` — unresolved or non-unique.

Never present an inferred or ambiguous chain as certain.

## Answer contract

Structure repository answers around:

1. **Answer** — the direct conclusion.
2. **Evidence** — the minimum supporting `file:line` references.
3. **Confidence** — only when evidence is partial, inferred, stale, or missing.
4. **Next check** — only when another check would materially reduce uncertainty.

Do not narrate every search step. Do not claim absence from a partial graph.
Do not replace evidence with a generated HTML graph.

For payload fields and failure handling, read
[references/response-contract.md](references/response-contract.md).
