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
trailer='Filed by hand rather than by a sweep: no second auditor verified it at filing.'

# An item is a checklist line of the body, one written by hand too: any bullet,
# and its `file:line` backticked, bare or later in the text. A comment holds one
# as such a line still unticked, or as a line opening with the backticked form.
box='^[[:blank:]]*[-*+][[:blank:]]+\[([ xX])\][[:blank:]]+(.*[^[:blank:]])[[:blank:]]*$'
opening='^`?([[:alnum:]_./][^`[:space:]]*:[0-9]+)`?([^0-9]|$)'
quoted='^[[:blank:]]*([-*+][[:blank:]]+)?(`[^`[:space:]]+:[0-9]+`.*)$'

split_lines() {  # $1's lines, as `lines`
  local line
  lines=()
  while IFS= read -r line || [ -n "$line" ]; do lines+=("$line"); done < <(printf '%s\n' "$1")
}

# How the item text $1 answers to $2, a `file:line` or a space and a whole text:
# `how` is 1 for its own, 2 for one only mentioned in a text opening with none.
names() {
  how=0
  if [[ "$2" == ' '* ]]; then
    if [[ " $1" == "$2" || " $1" == "$2; filed as #"* ]]; then how=1; fi
  elif [[ "$1" =~ ^\`?"$2"([^0-9]|$) ]]; then how=1
  elif ! [[ "$1" =~ $opening ]] && [[ "$1" =~ (^|[^[:alnum:]_./-])"$2"([^0-9]|$) ]]; then how=2
  fi
}

# `found` is the indexes of `lines` holding $1's item: its own, or else the
# mentions, which `mentioned` says.
find_items() {
  local i own=() other=()
  for i in "${!lines[@]}"; do
    [[ "${lines[$i]%$'\r'}" =~ $box ]] || continue
    names "${BASH_REMATCH[2]}" "$1"
    case "$how" in 1) own+=("$i") ;; 2) other+=("$i") ;; esac
  done
  mentioned=""
  found=(${own[@]+"${own[@]}"})
  if [ "${#found[@]}" -eq 0 ]; then
    found=(${other[@]+"${other[@]}"}); mentioned=1
  fi
}

# The open items of the comments $1, as `added`: each one's text.
comment_items() {
  local line
  added=()
  while IFS= read -r line; do
    line="${line%$'\r'}"
    if [[ "$line" =~ $box ]]; then
      [ "${BASH_REMATCH[1]}" != " " ] || added+=("${BASH_REMATCH[2]}")
    elif [[ "$line" =~ $quoted ]]; then
      added+=("${BASH_REMATCH[2]}")
    fi
  done < <(printf '%s\n' "$1")
}

# `lines` is the body's $1, `body` of them, then each item only the comments $2
# hold, as an open line. The body holds an item by its own `file:line`, or else
# by its whole text; a mention does not.
all_items() {
  local text want
  split_lines "$1"; body=${#lines[@]}
  comment_items "$2"
  for text in ${added[@]+"${added[@]}"}; do
    want=" $text"
    [[ ! "$text" =~ $opening ]] || want="${BASH_REMATCH[1]}"
    find_items "$want"
    if [ "${#found[@]}" -eq 0 ] || [ -n "$mentioned" ]; then lines+=("- [ ] $text"); fi
  done
}

# The body $1 with the row $2 at its end, before the trailer where it has one.
with_row() {
  local head tail
  head="${1%"$trailer"*}"
  tail="${1:${#head}}"
  while [[ "$head" == *$'\n' || "$head" == *$'\r' || "$head" == *' ' ]]; do head="${head%?}"; done
  printf '%s\n%s\n' "$head" "$2"
  [ -z "$tail" ] || printf '\n%s\n' "$tail"
}

read_batch() {  # sets `current`, the body, and `said`, the owner's comments: no one else adds an item
  current=$(bounded 60 gh issue view "$batch" --repo "$repo" --json body --jq .body) &&
    said=$(bounded 60 gh issue view "$batch" --repo "$repo" --json comments \
      --jq ".comments[] | select((.author.login // \"\") == \"${repo%%/*}\") | .body")
}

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
    # An item with no `file:line` is ticked by its whole line, kept behind a space.
    if [[ "$line" =~ $box ]]; then keys+=(" ${BASH_REMATCH[2]}")
    elif [[ "$line" =~ ^\`?([^\`[:space:]]+:[0-9]+)\`?$ ]]; then keys+=("${BASH_REMATCH[1]}")
    else echo "not a file:line: $line" >&2; exit 2
    fi
  done
  [ "${#keys[@]}" -gt 0 ] || { echo "no file:line on stdin" >&2; exit 2; }

  repo=$(bounded 60 gh repo view --json nameWithOwner --jq .nameWithOwner) ||
    { echo "cannot resolve this checkout's repository" >&2; exit 3; }
  # Only the owner's open batch is edited or closed, whatever number was given.
  known=$(bounded 60 gh issue view "$batch" --repo "$repo" --json state,author,title \
    --jq '[.state, (.author.login // ""), .title] | @tsv') || { echo "cannot read #$batch" >&2; exit 3; }
  [ "${known%$'\r'}" = "OPEN"$'\t'"${repo%%/*}"$'\t'"$title" ] ||
    { echo "#$batch is not the owner's open \`$title\`" >&2; exit 2; }
  read_batch || { echo "cannot read batch #$batch" >&2; exit 3; }
  all_items "$current" "$said"

  # Every item is found before any is ticked; one ticked already stays as it is.
  ticked=" "
  for key in "${keys[@]}"; do
    find_items "$key"
    if [ -n "$mentioned" ] && [ "${#found[@]}" -gt 1 ]; then
      echo "batch #$batch: more than one item mentions $key: tick each by its whole line" >&2; exit 2
    fi
    [ "${#found[@]}" -gt 0 ] || { echo "batch #$batch holds no item for ${key# }" >&2; exit 2; }
    ticked+="${found[*]} "
  done
  updated=""
  for ((i = 0; i < body; i++)); do
    line="${lines[$i]}"
    if [[ "$ticked" == *" $i "* ]] && [[ "${line%$'\r'}" =~ $box ]] && [ "${BASH_REMATCH[1]}" = " " ]; then
      end=""; [[ "$line" != *$'\r' ]] || { end=$'\r'; line="${line%$'\r'}"; }
      line="${line/\[ \]/[x]}$filed$end"
    fi
    updated+="$line"$'\n'
  done
  updated="${updated%$'\n'}"
  # An item held by a comment alone goes into the body ticked, where the close reads it.
  for ((i = body; i < ${#lines[@]}; i++)); do
    [[ "$ticked" != *" $i "* ]] || updated=$(with_row "$updated" "- [x] ${lines[$i]#"- [ ] "}$filed")
  done
  if [ "$updated" != "$current" ]; then
    printf '%s\n' "$updated" | MSYS2_ARG_CONV_EXCL='*' bounded 60 gh issue edit "$batch" --repo "$repo" --body-file - >/dev/null
  fi
  # Read again before the close, so an item added since the first read keeps the batch open.
  read_batch || { echo "ticked, but cannot read batch #$batch again to close it" >&2; exit 3; }
  all_items "$current" "$said"
  left=0
  for line in "${lines[@]}"; do
    [[ ! "${line%$'\r'}" =~ $box ]] || [ "${BASH_REMATCH[1]}" != " " ] || left=$((left + 1))
  done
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
split_lines "$current"
find_items "$key"
[ "${#found[@]}" -eq 0 ] || { echo "batch #$batch already holds an item for $key" >&2; exit 4; }

updated=$(with_row "$current" "- [ ] $item")
area_labels=()
IFS=, read -r -a areas < <(printf '%s\n' "$area")
for label in "${areas[@]}"; do
  [ "$where" = harness ] || bash "$here/gh-label-ensure.sh" "$label" >/dev/null
  area_labels+=(--add-label "$label")
done
printf '%s\n' "$updated" | MSYS2_ARG_CONV_EXCL='*' bounded 60 gh issue edit "$batch" --repo "$repo" \
  "${area_labels[@]}" --body-file -
echo "added $key to batch #$batch"
