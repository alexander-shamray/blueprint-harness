# blueprint-harness

The shared Claude Code harness for the Blueprint repositories: the hooks,
scripts, commands, gates and working rules they have in common, kept here
once and rendered into each target by an ordinary sync pull request. This
repository is its own sync target too, so its sessions run under the
harness it develops.

- **`payload/`** is the harness, laid out as a target is.
- **`README.md`** owns the layout (*Layout so far*), which root files are
  rendered from `payload/` (*The rendered root*), the tests and the sync
  workflow; **`IMPORT.md`** what was taken from backend and why; and
  **`docs/harness-local.md`** what the payload's commands name by role here.
- **`FEATURES.md`** and **`TECH-STACK.md`** are the catalogue for readers
  outside the project; they cite these owners and own nothing a session
  needs.

The working rules every target shares:

@.harness/agent-rules.md
