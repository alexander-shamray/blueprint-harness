#!/usr/bin/env bash
# Put one low finding on the harness's or this checkout's open `Low findings
# batch`, filing it when none is open, or `tick` items of this checkout's and
# close it with the last. docs/harness-boundaries.md, *Grant inventory and push
# helpers*, argues the helper.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
# `bounded`, which every `gh` call below runs under: GNU `timeout` where it is installed, a watchdog on macOS.
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

title='Low findings batch'

if [ "${1:-}" = tick ]; then
  shift
  { [ "$#" -eq 1 ] || [ "$#" -eq 2 ]; } && [[ "$1" =~ ^[1-9][0-9]*$ ]] && [[ "${2:-1}" =~ ^[1-9][0-9]*$ ]] || {
    echo "usage: gh-issue-batch.sh tick <batch> [<issue each item was filed as>] < one \`file:line\` per line" >&2
    exit 2
  }
  batch="$1"; filed="${2:+; filed as #$2}"
  keys=()
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    [ -n "$line" ] || continue
    [[ "$line" =~ ^\`?([^\`[:space:]]+:[0-9]+)\`?$ ]] || { echo "not a file:line: $line" >&2; exit 2; }
    keys+=("${BASH_REMATCH[1]}")
  done
  [ "${#keys[@]}" -gt 0 ] || { echo "no file:line on stdin" >&2; exit 2; }

  repo=$(bounded 60 gh repo view --json nameWithOwner --jq .nameWithOwner) ||
    { echo "cannot resolve this checkout's repository" >&2; exit 3; }
  # Only the owner's open batch is edited or closed, whatever number was given.
  known=$(bounded 60 gh issue view "$batch" --repo "$repo" --json state,author,title \
    --jq '[.state, (.author.login // ""), .title] | @tsv') || { echo "cannot read #$batch" >&2; exit 3; }
  [ "${known%$'\r'}" = "OPEN"$'\t'"${repo%%/*}"$'\t'"$title" ] ||
    { echo "#$batch is not the owner's open \`$title\`" >&2; exit 2; }
  current=$(bounded 60 gh issue view "$batch" --repo "$repo" --json body --jq .body) ||
    { echo "cannot read batch #$batch" >&2; exit 3; }

  # Every item is found before any is ticked; one ticked already stays as it is.
  for key in "${keys[@]}"; do
    case $'\n'"$current" in
      *$'\n'"- ["[\ xX]"] \`$key\`"*) ;;
      *) echo "batch #$batch holds no item for $key" >&2; exit 2 ;;
    esac
  done
  updated=""
  while IFS= read -r line; do
    for key in "${keys[@]}"; do
      case "$line" in
        "- [ ] \`$key\`"*)
          end=""; [[ "$line" != *$'\r' ]] || { end=$'\r'; line="${line%$'\r'}"; }
          line="- [x] ${line#"- [ ] "}$filed$end" ;;
      esac
    done
    updated+="$line"$'\n'
  done < <(printf '%s\n' "$current")
  if [ "$updated" != "$current"$'\n' ]; then
    printf '%s' "$updated" | MSYS2_ARG_CONV_EXCL='*' bounded 60 gh issue edit "$batch" --repo "$repo" --body-file - >/dev/null
  fi
  # Read again before the close, so an item added since the first read keeps the batch open.
  current=$(bounded 60 gh issue view "$batch" --repo "$repo" --json body --jq .body) ||
    { echo "ticked, but cannot read batch #$batch again to close it" >&2; exit 3; }
  left=$(printf '%s\n' "$current" | grep -cE '^[[:blank:]]*[-*+] \[ \][[:blank:]]' || true)
  if [ "$left" = 0 ]; then
    bounded 60 gh issue close "$batch" --repo "$repo" --reason completed >/dev/null
    echo "closed batch #$batch: every item is ticked"
  else
    echo "batch #$batch keeps $left open"
  fi
  exit
fi

[ "$#" -eq 2 ] || {
  echo "usage: gh-issue-batch.sh <harness|here> <harness|harness,test|documentation|code|code,test>" \
       "< one item: \`file:line\`, the pull request that left it as #<n>, how it was found, and the fix" >&2
  exit 2
}
where="$1"; area="$2"
case "$where" in
  harness|here) ;;
  *) echo "not a repository this helper will file in: $where" >&2; exit 2 ;;
esac
case "$area" in
  harness|harness,test|documentation|code|code,test) ;;
  *) echo "not an area this helper will file under: $area" >&2; exit 2 ;;
esac

# The item is a single line: a second one would be a second item, or a body
# where the batch wants a row.
item=$(cat; printf x); item="${item%x}"
item="${item%$'\n'}"; item="${item%$'\r'}"
case "$item" in
  *$'\n'*|*$'\r'*) echo "the item is more than one line: one item per call" >&2; exit 2 ;;
esac
[[ "$item" =~ ^\`([^\`[:space:]]+:[0-9]+)\`\  ]] ||
  { echo "the item does not open with its \`file:line\` in backticks and a space" >&2; exit 2; }
key="${BASH_REMATCH[1]}"
[[ "$item" =~ \#[0-9]+ ]] ||
  { echo "the item names no pull request as #<n>" >&2; exit 2; }

# The day /dispatch tells the item's age by.
item="$item (added $(date +%F))"
trailer='Filed by hand rather than by a sweep: no second auditor verified it at filing.'
here=$(dirname "$0")
if [ "$where" = harness ]; then
  repo=alexander-shamray/blueprint-harness
else
  repo=$(bounded 60 gh repo view --json nameWithOwner --jq .nameWithOwner) ||
    { echo "cannot resolve this checkout's repository" >&2; exit 3; }
fi
owner="${repo%%/*}"

# The open list is read whole and compared here, as gh-issue-harness.sh does
# and for its reasons: a failed read, or one that fills the limit, files nothing.
limit=1000
open=$(bounded 60 gh issue list --repo "$repo" --state open --limit "$limit" \
  --json number,author,title --jq '.[] | [.number, (.author.login // ""), .title] | @tsv') ||
  { echo "cannot search $repo's open issues" >&2; exit 3; }
if [ -n "$open" ] && [ "$(printf '%s\n' "$open" | wc -l)" -ge "$limit" ]; then
  echo "cannot search $repo's open issues: $limit or more are open, so the list may hide the batch" >&2
  exit 3
fi
# Only the owner's batch takes an item, so one anyone else opened under the
# predictable title takes nothing; with two open, the oldest is the batch.
batch=""
while IFS= read -r row; do
  row="${row%$'\r'}"
  number="${row%%$'\t'*}"; rest="${row#*$'\t'}"
  author="${rest%%$'\t'*}"; existing="${rest#*$'\t'}"
  [ "$existing" = "$title" ] && [ "$author" = "$owner" ] && [[ "$number" =~ ^[0-9]+$ ]] || continue
  if [ -z "$batch" ] || [ "$number" -lt "$batch" ]; then batch="$number"; fi
done < <(printf '%s\n' "$open")

if [ -z "$batch" ]; then
  # No batch open: this item files it, through the entry point that files in
  # that repository; on the `here` route that one also ensures the labels and,
  # outside a dispatched run, places the task-list row.
  filing=$(printf '%s\n\n%s\n\n%s\n\n%s\n' "$title" \
    "Low findings left open by pull requests, one checklist item each: its file and line, the pull request that left it, how it was found, and the fix. The work that drains the batch ticks each item it fixes, and closes the batch once every item is ticked; an item it cannot fix becomes an issue of its own, at its severity, and is ticked with that issue's number." \
    "- [ ] $item" "$trailer")
  if [ "$where" = harness ]; then
    printf '%s' "$filing" | bash "$here/gh-issue-harness.sh" bug low "$area"
  else
    printf '%s' "$filing" | bash "$here/gh-issue-hand.sh" bug low "$area"
  fi
  exit
fi

current=$(bounded 60 gh issue view "$batch" --repo "$repo" --json body --jq .body) ||
  { echo "cannot read batch #$batch" >&2; exit 3; }
# A public repository's batch takes no item naming a private target: 5, or 3 on
# a failed read, and nothing is edited. A filing above is held to it by its helper.
. "$here/private-names.sh"
refuse_private_names "$repo" "$item" || exit $?
# A ticked item counts too: the finding it names was fixed or filed already.
while IFS= read -r line; do
  line="${line%$'\r'}"
  case "$line" in
    "- ["[\ xX]"] \`$key\`"*)
      echo "batch #$batch already holds an item for $key" >&2; exit 4 ;;
  esac
done < <(printf '%s\n' "$current")

# The item goes after the last one, before the trailer, which stays last.
head="${current%"$trailer"*}"
tail="${current:${#head}}"
while [[ "$head" == *$'\n' || "$head" == *$'\r' || "$head" == *' ' ]]; do head="${head%?}"; done
if [ -n "$tail" ]; then
  updated="$head"$'\n'"- [ ] $item"$'\n\n'"$tail"
else
  updated="$head"$'\n'"- [ ] $item"$'\n'
fi
area_labels=()
IFS=, read -r -a areas < <(printf '%s\n' "$area")
for label in "${areas[@]}"; do
  [ "$where" = harness ] || bash "$here/gh-label-ensure.sh" "$label" >/dev/null
  area_labels+=(--add-label "$label")
done
printf '%s' "$updated" | MSYS2_ARG_CONV_EXCL='*' bounded 60 gh issue edit "$batch" --repo "$repo" \
  "${area_labels[@]}" --body-file -
echo "added $key to batch #$batch"
