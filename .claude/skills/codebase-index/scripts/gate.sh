# Sourced by cbx, never run: `gate_index <scripts-dir>`. Judges the index
# with gate-index.py under the Python pick-python.sh chooses, 3.12 or newer
# as for every launcher; none is a refusal, exit 4, since the CLI would
# otherwise open an index nobody judged (docs/harness-boundaries.md, *Index
# refresh and worktree seeding*).
gate_index() {
  if [ ! -f "$1/../../../scripts/pick-python.sh" ]; then
    echo "gate-index: no pick-python.sh to choose a Python, so the index cannot be judged; refusing to open it" >&2
    return 4
  fi
  . "$1/../../../scripts/pick-python.sh"
  if pick_python; then
    # Unquoted on purpose: 'py -3.12' is a command and its argument.
    $python -I "$1/gate-index.py"
    return $?
  fi
  echo "gate-index: no Python 3.12 or newer, so the index cannot be judged; refusing to open it" >&2
  return 4
}
