#!/usr/bin/env bash
# Judge a pull request's changed paths against its `| Class |` and `| Touch set |` rows and, as the CI gate does,
# the class's tree set in `.github/locality-gate/classes.yml`: a `class` line, then `outside-class`, `outside` or
# `inside` and the path per changed file, never the author's cell. Read-only, fixed field set; the grammar, exit
# codes and verdict are `docs/harness-boundaries.md`'s (*Pull request reads and the locality verdict*), pinned by tests.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"
pr="${1:?usage: pr-locality.sh <pr-number>}"
# Spelled out, not LC_ALL=C: the body below is cut by character, and a C locale would cut it by byte.
[[ "$pr" =~ ^[0123456789]+$ ]] || { echo "pr must be a number" >&2; exit 2; }
refuse() { echo "$1" >&2; exit 3; }
grep_died() { echo "a pattern's grep did not finish, so nothing is printed" >&2; exit 1; }
# A path token's characters, spelled out so no locale reads a range, judged by bash itself: Git Bash on a loaded
# Windows runner reported a `grep` fed by a process substitution as `Child exited`, refusing a valid token.
is_token() {
  case "$1" in ''|*[!ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_./*?{},\(\)@+-]*) return 1 ;; esac
}
# The token as an anchored regular expression: `**` crosses directories,
# `*` and `?` do not, braces are alternation, and a token also covers
# everything beneath the directory it names — `tests/Ordering.*` is the
# test projects, not files whose name happens to start that way.
to_regex() {
  local re
  # `+` is a literal, and the placeholder is spelled with `%`, which no token
  # may hold: BSD sed reads `\x01` as the literal `x01`.
  re=$(printf '%s' "$1" |
    sed -e 's/[.()+]/\\&/g' -e 's/\*\*/%%GLOBSTAR%%/g' -e 's/\*/[^\/]*/g' \
        -e 's/?/[^\/]/g' -e 's/%%GLOBSTAR%%/.*/g' \
        -e 's/{/(/g' -e 's/}/)/g' -e 's/,/|/g')
  printf '^%s(/.*)?$' "$re"
}
# The body is captured before it is filtered, so a `gh` failure — no
# authentication, no network, no such pull request — is fatal under `set -e`
# rather than indistinguishable from a body with no rows. The rows are found
# and cut by bash itself, as a token is. The `.` keeps the body's own last
# line ending from the cut a capture makes, and is dropped after it.
body=$(gh_read pr view "$pr" --json body --jq '.body + "."')
body=${body%.}
# A body saved on Windows or through the web form ends each line in CR, which no row grammar below expects. A
# lone CR ends a line for GitHub and not here, so it is refused as the CI gate refuses it.
body=${body//$'\r\n'/$'\n'}
case "$body" in *$'\r'*) refuse "the body carries a carriage return that is not part of a CRLF line ending" ;; esac
class_row="" touch_row="" class_rows=0 touch_rows=0
class_at='^\| *Class *\|' touch_at='^\| *Touch set *\|'
# A row inside a fenced code block is an example, not the declaration, and is skipped as the CI gate skips it, by
# CommonMark's fences: a backtick or tilde run of three or more, indented at most three spaces, a backtick opener's
# info string holding no backtick, closed only by a run of the same character, at least as long, then blanks alone.
# The run is greedy, so a backtick left in the rest is one in the info string. An unclosed fence runs to the end.
fence="" fence_open='^ {0,3}(`{3,}|~{3,})(.*)$' fence_close='^ {0,3}(`{3,}|~{3,})[[:blank:]]*$'
# After a list item, block quote or HTML block start, GitHub can end a fence sooner than a line reader does, so a
# row in any spelling it could render, indented or without its pipe, is refused there rather than skipped. A line
# opening with `<` is one only where `starts_html` below reads a start, so an autolink or a lone `<` is none.
container='^ {0,3}([-+*]|[0123456789]{1,9}[.)])([[:blank:]]|$)|^ {0,3}>'
after_container=0 contained=0
# The letters are spelled out, not ranged, so no locale reads a range as taking the other case.
upper=ABCDEFGHIJKLMNOPQRSTUVWXYZ lower=abcdefghijklmnopqrstuvwxyz
letters=$upper$lower
# `$1` in lower case, into `lowered`: bash 3.2, which macOS runs, has no case expansion, and a process per call
# would make a long body slow on Windows.
to_lower() {
  local s=$1 c i pre
  lowered=""
  for ((i = 0; i < ${#s}; i++)); do
    c=${s:i:1}
    case "$upper" in *"$c"*) pre=${upper%%"$c"*}; c=${lower:${#pre}:1} ;; esac
    lowered+=$c
  done
}
# Whether GitHub could render the line as a Class or Touch set row in any spelling: indented, quoted or listed, without
# its leading pipe, in another case, marked up, or with `1`, `I` or `0` for a letter. The label runs to the first pipe
# no backslash escapes, as GFM's cell scanner reads it, then its ASCII letters and digits alone, judged once less tags
# and link destinations, an autolink such as `<Class:>` keeping what it shows, and once with all of them kept. A gate
# that also decodes references and folds Unicode look-alikes refuses a few labels this passes.
row_lead='^[[:space:]]*((>|[-+*]|[0123456789]{1,9}[.)])[[:space:]]*)*\|?'
label_autolink="^<([$letters][^[:space:]<>]*[:@][^[:space:]<>]*)>"
# Whether the label `$1` reads, by its ASCII letters and digits alone, as a Class or Touch set label.
is_label() {
  local label=${1//[[:punct:][:space:][:cntrl:]]/}
  to_lower "$label"
  label=${lowered//[i1]/l}
  label=${label//0/o}
  [ "$label" = class ] || [ "$label" = touchset ]
}
is_rowish() {
  local s=$1 rest label c i esc=0 end=-1
  case "$s" in *'|'*) ;; *) return 1 ;; esac
  [[ "$s" =~ $row_lead ]]
  rest=${s:${#BASH_REMATCH[0]}}
  for ((i = 0; i < ${#rest}; i++)); do
    c=${rest:i:1}
    if [ "$c" = '\' ]; then esc=$((1 - esc)); continue; fi
    if [ "$c" = '|' ] && [ "$esc" -eq 0 ]; then end=$i; break; fi
    esc=0
  done
  [ "$end" -ge 0 ] || return 1
  label=${rest:0:end}
  ! is_label "$label" || return 0
  # Markup goes in one pass from the left, as the gate's alternation finds it: a comment through its first closer, a
  # tag through its first `>`, and a link's `](...)` or `][...]`. An autolink keeps what it shows, less its brackets.
  rest=$label label=""
  while [ -n "$rest" ]; do
    case "$rest" in
      '<!--'*'-->'*) case "${rest:4}" in *'-->'*) rest=${rest:4}; rest=${rest#*'-->'}; continue ;; esac ;;
    esac
    if [[ "$rest" =~ $label_autolink ]]; then
      label+=${BASH_REMATCH[1]}
      rest=${rest:${#BASH_REMATCH[0]}}
      continue
    fi
    case "$rest" in
      '<'*'>'*) rest=${rest#*'>'}; continue ;;
      ']('*')'*) rest=${rest#*')'}; continue ;;
      ']['*']'*) rest=${rest:2}; rest=${rest#*']'}; continue ;;
    esac
    label+=${rest:0:1}
    rest=${rest:1}
  done
  is_label "$label"
}
# An HTML block start other than a comment, whose refusal is the open comment's below: an element, a closing tag, a
# processing instruction, a CDATA section or a declaration. It is never closed, as the CI gate never closes one:
# GitHub folds or drops the markdown a `<details>` or `<script>` holds past blank lines, and where it ends turns on
# nesting, quoted attributes and inline context a line reader cannot see. An autolink, `<https://x>` or `<a@b.c>`, is
# no element: a name holding `:` or `@` before a blank or angle bracket starts none, as both target gates read it.
html_start="^ {0,3}<([$letters/?]|![$letters[])" html=0
autolink="^ {0,3}<[$letters][^[:space:]<>]*[:@]"
starts_html() { [[ "$1" =~ $html_start ]] && ! [[ "$1" =~ $autolink ]]; }
# A tag opened mid-line may hold the lines after it, never closed here, as a block start is not: one with no `>` on
# the line outside quotes may carry a quoted value past it, and a hiding element, or one with a `hidden` or `style`
# attribute, with no `</name>` after it on the line may stay open past the paragraph. Any other, `IOptions<T>` among
# them, shows what it holds. A name ends at a blank, `/`, `>` or the line's end, so an autolink is none. Outside a
# fence the line is read less its code spans, as `unspan` below cuts them.
tag_open="^<([$letters][${letters}0123456789-]*)([[:blank:]/>]|\$)"
end_tag="^</([$letters][${letters}0123456789-]*)[[:blank:]]*>"
hiding_elements=" applet details dialog frame frameset head iframe math noembed noframes noscript object plaintext rp \
script select style svg template textarea title xmp "
# The functions below read the line in `scan`, since this script takes no second argument. The index of the `>`
# ending the tag whose name ends before `tag_from`, outside quotes, into `tag_at`, or -1.
tag_end() {
  local at=$tag_from quote="" c
  tag_at=-1
  for ((; at < ${#scan}; at++)); do
    c=${scan:at:1}
    if [ -n "$quote" ]; then
      [ "$c" != "$quote" ] || quote=""
    elif [ "$c" = '"' ] || [ "$c" = "'" ]; then
      quote=$c
    elif [ "$c" = '>' ]; then
      tag_at=$at
      return 0
    fi
  done
}
# Whether the element `want`, in lower case, has its own `</name>` on the line from index `close_from`, nested ones
# of its name counted, outside another tag's quotes and outside a comment.
closed_after() {
  local s=$scan at=$close_from depth=1 rest name2 sub
  while :; do
    rest=${s:at}
    case "$rest" in *'<'*) ;; *) return 1 ;; esac
    rest=${rest%%'<'*}
    at=$((at + ${#rest}))
    rest=${s:at}
    if [[ "$rest" =~ $end_tag ]]; then
      to_lower "${BASH_REMATCH[1]}"
      if [ "$lowered" = "$want" ]; then
        # A code span, an escape or a link's label or destination may make the closer text, as the CI gate reads it.
        sub=${s:close_from:at-close_from}
        case "$sub" in *'`'* | *'\'* | *'['* | *']'*) return 1 ;; esac
        depth=$((depth - 1))
        [ "$depth" -gt 0 ] || return 0
      fi
      at=$((at + 1))
      continue
    fi
    case "$rest" in
      '<!--'*)
        sub=${s:at+4}
        case "$sub" in *'-->'*) ;; *) return 1 ;; esac
        sub=${sub%%'-->'*}
        at=$((at + 4 + ${#sub} + 3))
        continue ;;
    esac
    if [[ "$rest" =~ $tag_open ]]; then
      name2=${BASH_REMATCH[1]}
      tag_from=$((at + 1 + ${#name2}))
      tag_end
      [ "$tag_at" -ge 0 ] || return 1
      to_lower "$name2"
      if [ "$lowered" = "$want" ] && [ "${s:tag_at-1:1}" != / ]; then depth=$((depth + 1)); fi
      at=$((tag_at + 1))
      continue
    fi
    at=$((at + 1))
  done
}
opens_element() {
  local s=$1 at=0 rest name attrs
  scan=$1
  while :; do
    rest=${s:at}
    case "$rest" in *'<'*) ;; *) return 1 ;; esac
    rest=${rest%%'<'*}
    at=$((at + ${#rest}))
    rest=${s:at}
    if [[ "$rest" =~ $tag_open ]]; then
      name=${BASH_REMATCH[1]}
      tag_from=$((at + 1 + ${#name}))
      tag_end
      [ "$tag_at" -ge 0 ] || return 0
      to_lower "$name"
      attrs=${s:tag_from:tag_at-tag_from+1}
      case "$hiding_elements" in
        *" $lowered "*) ;;
        *)
          case "$attrs" in
            *[[:space:]\"\'][Hh][Ii][Dd][Dd][Ee][Nn][[:space:]=/\>]*) ;;
            *[[:space:]\"\'][Ss][Tt][Yy][Ll][Ee][[:space:]=/\>]*) ;;
            *) at=$((at + 1)); continue ;;
          esac ;;
      esac
      want=$lowered close_from=$((tag_at + 1))
      if [ "${s:tag_at-1:1}" != / ] && ! closed_after; then return 0; fi
    fi
    at=$((at + 1))
  done
}
# GitHub hides a comment, and drops a processing instruction, declaration or CDATA section up to the first `>`. Each
# such opener on a line, with no closer after it there (`-->` for `<!--`, which may reuse the opener's `--`, else `>`),
# leaves one open, never closed here, since whether a later closer ends it turns on context a line reader cannot tell.
# So every row or fence line after one is refused, also after one in a fence opened after a container, which GitHub
# may have ended. A backtick is no code span here, so a quoted opener is an opener.
opens_comment() {
  local rest=$1
  while :; do
    case "$rest" in *'<'*) rest=${rest#*'<'} ;; *) return 1 ;; esac
    case "$rest" in
      '!--'*) case "${rest:1}" in *'-->'*) ;; *) return 0 ;; esac ;;
      '?'* | '![CDATA['* | '!'[$letters]*) case "${rest:1}" in *'>'*) ;; *) return 0 ;; esac ;;
    esac
  done
}
# A code span hides what it holds from the `]:` and mid-line tag reads, never the comment-opener one, so a quoted
# `<template>` or `{ [id: string]: T }` before the table refuses nothing. A span is a backtick run closed by the next
# run of its length on the line, read as one blank into `unspanned`. Reads stay raw from the first `<`, `[`, `]`, `://`
# or `www.` outside a span on, since a tag, a link's label, destination or title, or an autolink may hold a backtick,
# and on a line with an escaped one; and, since each may cross a line, until a blank line after one or a lone run.
bt='`' span_run='^(`+)' spanned=0
unspan() {
  local s=$1 at=0 c n m close out=""
  unspanned=$1
  [ "$spanned" -eq 0 ] || return 0
  case "$s" in *'\`'*) spanned=1; return 0 ;; esac
  # A table row's cells split at a `|` before any span is read, and a link or span on the line may cross into the next.
  case "$s" in *'|'*) spanned=1; return 0 ;; esac
  while [ "$at" -lt "${#s}" ]; do
    c=${s:at:1}
    case "$c${s:at+1:3}" in
      '<'* | '['* | ']'* | '://'* | [Ww][Ww][Ww].*) out+=${s:at} spanned=1; break ;;
    esac
    if [ "$c" != "$bt" ]; then out+=$c; at=$((at + 1)); continue; fi
    [[ "${s:at}" =~ $span_run ]]
    n=${#BASH_REMATCH[1]} close=$((at + ${#BASH_REMATCH[1]}))
    while [ "$close" -lt "${#s}" ]; do
      if [ "${s:close:1}" != "$bt" ]; then close=$((close + 1)); continue; fi
      [[ "${s:close}" =~ $span_run ]]
      m=${#BASH_REMATCH[1]}
      [ "$m" -ne "$n" ] || break
      close=$((close + m))
    done
    if [ "$close" -lt "${#s}" ]; then
      out+=" " at=$((close + n))
    else
      out+=${s:at:n} spanned=1 at=$((at + n))
    fi
  done
  unspanned=$out
}
# A link reference definition's title may run across lines, and its label, destination and title may each sit in a
# container, so every row after a line holding its `]:` mark outside a fence is refused, as the CI gate refuses it. A
# definition's label is no code span's, but it opens with a `[`, from which `unspan` reads raw.
blank_line='^[[:blank:]]*$'
reference=0
comment=0
while IFS= read -r line; do
  if [ "$comment" -eq 1 ]; then
    if is_rowish "$line" || [[ "$line" =~ $fence_open ]]; then
      refuse "a Class or Touch set row, or a fence line, sits after an HTML comment left open, which GitHub may hide"
    fi
    continue
  fi
  if [ -n "$fence" ]; then
    if [ "$contained" -eq 1 ] && is_rowish "$line"; then
      refuse "a Class or Touch set row sits in a fenced block after a list, block quote or HTML block"
    fi
    # GitHub may have ended a contained fence already, so an HTML block start or a mid-line tag in one counts as it
    # does outside, code span or not, and so does a comment-like opener.
    if [ "$contained" -eq 1 ]; then
      if starts_html "$line" || opens_element "$line"; then html=1; fi
      if opens_comment "$line"; then comment=1; fi
    fi
    if [[ "$line" =~ $fence_close ]] && [ "${BASH_REMATCH[1]:0:1}" = "${fence:0:1}" ] &&
      [ "${#BASH_REMATCH[1]}" -ge "${#fence}" ]; then fence=""; fi
    continue
  fi
  if [[ "$line" =~ $container ]] || starts_html "$line"; then after_container=1; fi
  if [[ "$line" =~ $fence_open ]]; then
    case "${BASH_REMATCH[1]:0:1}${BASH_REMATCH[2]}" in
      '`'*'`'*) ;;
      *) fence=${BASH_REMATCH[1]}; contained=$after_container; continue ;;
    esac
  fi
  # Outside a fence, the rows read are the ones the page shows as the table: a row after an HTML block start may be
  # hidden, and one the row patterns do not read may still be shown, so both are refused as the CI gate refuses them.
  if starts_html "$line"; then html=1; fi
  if [[ "$line" =~ $blank_line ]]; then spanned=0; fi
  unspan "$line"
  case "$unspanned" in *']:'*) reference=1 ;; esac
  if is_rowish "$line"; then
    [ "$html" -eq 0 ] || refuse "a Class or Touch set row sits after an HTML block start, which GitHub may hide"
    [ "$reference" -eq 0 ] || refuse "a Class or Touch set row sits after a link reference definition, \
whose title GitHub may carry past its line"
    [[ "$line" =~ $class_at ]] || [[ "$line" =~ $touch_at ]] || refuse "a Class or Touch set row is indented, \
quoted, listed, marked up, in another case or in look-alike letters, has no leading pipe or has a tab beside its \
label, which GitHub may still show as the table"
  fi
  if opens_comment "$line"; then comment=1; fi
  # Past this line, a tag opened mid-line outside a code span may hold the lines after it.
  if opens_element "$unspanned"; then html=1; fi
  if [[ "$line" =~ $class_at ]]; then class_row=$line; class_rows=$((class_rows + 1)); fi
  if [[ "$line" =~ $touch_at ]]; then touch_row=$line; touch_rows=$((touch_rows + 1)); fi
done < <(printf '%s\n' "$body")
# Exactly one of each, or none, checked before either grammar: with two rows a
# valid first would carry an invalid second past a check of whether any row
# matched.
[ "$class_rows" -le 1 ] || refuse "more than one Class row"
[ "$touch_rows" -le 1 ] || refuse "more than one Touch set row"
if [ -z "$class_row" ] && [ -z "$touch_row" ]; then exit 0; fi
[ -n "$class_row" ] && [ -n "$touch_row" ] || refuse "one row without the other"
# Cut `cell`, a row labelled `$1`, to the text after its label's `|`, less its closing `|` and the spaces around both.
# A row with no closing `|` is not one cell, as the CI gate's `_cell` refuses it.
cell_of() {
  local head="^\\| *$1 *\\| *" tail=' *\| *$'
  if [[ "$cell" =~ $head ]]; then cell=${cell:${#BASH_REMATCH[0]}}; fi
  [[ "$cell" =~ $tail ]] || refuse "the $1 row is not one cell"
  cell=${cell:0:${#cell}-${#BASH_REMATCH[0]}}
}
cell=$class_row
cell_of Class
class=$cell
# Spelled out, here and in the map's grammar below: a regex library that collates by locale reads a range as taking
# lower case too, which the gate refuses.
class_re='^([ABCDE](\+[ABCDE])?|A\+D\+E)$'
[[ "$class" =~ $class_re ]] || refuse "the Class row is not a class"
[ "${class:0:1}" != "${class:2:1}" ] || refuse "the Class row repeats a class"
# The touch-set cell, then each comma-separated token on its own.
cell=$touch_row
cell_of "Touch set"
cells=$cell
case "$cells" in *'|'*) refuse "the Touch set row is not one cell" ;; esac
[ -n "$cells" ] || refuse "the Touch set row is empty"
# Split on commas outside braces, because a brace glob carries its own —
# `.claude/commands/{pr,ship}.md` is one token, not two halves of one.
# A backticked token may carry its reason beside it in parentheses, the form
# `/pr` prescribes for a widened row: a `(` outside backticks and after a space
# opens one, whose commas and braces are the reason's, and it is dropped below.
items=(); cur=""; depth=0; inbt=0; rdepth=0; prev=""
for ((i = 0; i < ${#cells}; i++)); do
  ch="${cells:i:1}"
  if [ "$rdepth" -gt 0 ]; then
    case "$ch" in
      '(') rdepth=$((rdepth + 1)) ;;
      ')') rdepth=$((rdepth - 1)) ;;
    esac
    cur+="$ch"; prev="$ch"; continue
  fi
  case "$ch" in
    '`') inbt=$((1 - inbt)) ;;
    '(') if [ "$inbt" -eq 0 ] && [[ "$prev" == [[:space:]] ]]; then rdepth=1; fi ;;
    '{') depth=$((depth + 1)) ;;
    '}') depth=$((depth - 1)); [ "$depth" -ge 0 ] || refuse "the Touch set row has an unbalanced brace" ;;
    ',') if [ "$depth" -eq 0 ]; then items+=("$cur"); cur=""; prev=""; continue; fi ;;
  esac
  cur+="$ch"; prev="$ch"
done
[ "$rdepth" -eq 0 ] || refuse "the Touch set row has an unbalanced parenthesis"
items+=("$cur")
[ "$depth" -eq 0 ] || refuse "the Touch set row has an unbalanced brace"
patterns=()
for item in "${items[@]}"; do
  t="${item#"${item%%[! ]*}"}"
  t="${t%"${t##*[! ]}"}"
  # The reason beside a backticked token is dropped unread and never printed;
  # it holds no backtick and no nested parenthesis.
  if [[ "$t" =~ ^(\`[^\`]+\`)[[:space:]]+\([^\`\(\)]*\)$ ]]; then t="${BASH_REMATCH[1]}"; fi
  # A reason that failed the form above is named as such, not as a backtick.
  if [[ "$t" =~ ^\`[^\`]+\`[[:space:]]+\( ]]; then refuse "the Touch set row has a reason outside its grammar"; fi
  case "$t" in
    '`'*'`') t="${t:1:${#t}-2}" ;;
    *'`'*) refuse "the Touch set row has an unbalanced backtick" ;;
  esac
  is_token "$t" || refuse "the Touch set row is not a path list"
  case "$t" in *[/.]*) ;; *) refuse "the Touch set row is not a path list" ;; esac
  t="${t%/}"
  # A brace alternative is a segment start too: `{../outside,docs/x.md}`
  # expands to a path that leaves the checkout, so the boundary is judged
  # over the token with its braces dropped and its alternatives joined as
  # segments, where a leading `/`, a `./` and a `..` all show as segments.
  n="${t//[\{\}]/}"
  n="${n//,//}"   # every `,` becomes `/`: the replacement is the last `/`
  case "/$n/" in
    *//*|*/./*|*/../*) refuse "the Touch set row names a path outside the repository" ;;
  esac
  # An empty alternative is an empty ERE alternative, which GNU and BSD grep
  # read differently; the boundary check above took the leading one.
  case "$t" in
    *'{}'*|*'{,'*|*',,'*|*',}'*)
      refuse "the Touch set row has an empty brace alternative" ;;
  esac
  # A trailing `/` names the directory the same way `docs` would, and was
  # dropped above before the boundary was judged.
  patterns+=("$(to_regex "$t")")
done
# The class's tree set, from this checkout's copy of the map CI reads out of the
# base commit, so a pull request that edits the map is judged here by its own
# copy; in the one shape it may take, a map absent, short or malformed refuses the
# run, because the gate refuses that map and a verdict read from it is no one's.
map="$(dirname "${BASH_SOURCE[0]}")/../../.github/locality-gate/classes.yml"
[ -r "$map" ] || refuse "the class map .github/locality-gate/classes.yml cannot be read"
# Space-delimited sets of the class letters named and of those given an item:
# bash 3.2, /bin/bash on macOS, has no associative array.
named=" " stocked=" "
class_patterns=(); member=""
while IFS= read -r raw || [ -n "$raw" ]; do
  raw=${raw%$'\r'}
  # Any ASCII whitespace, as the gate's read_map strips it: a tab-indented comment or
  # a tab-only line is skipped there, and refusing it here is a verdict CI never gives.
  t="${raw#"${raw%%[![:space:]]*}"}"
  case "$t" in ''|'#'*) continue ;; esac
  if [[ "$raw" =~ ^([ABCDE]):[[:space:]]*$ ]]; then
    member=${BASH_REMATCH[1]}
    case "$named" in *" $member "*) refuse "classes.yml names class $member twice" ;; esac
    named="$named$member "
    continue
  fi
  [[ "$raw" =~ ^\ \ -\ \'([^\']+)\'[[:space:]]*$ ]] && [ -n "$member" ] ||
    refuse "classes.yml has a line outside its grammar"
  item=${BASH_REMATCH[1]}
  # An item takes the touch-set token checks, since an unchecked one widens a
  # class: `docs/a,docs/b` would admit `docs/admin`. A target's own gate may
  # admit fewer characters than this grammar does.
  is_token "$item" && [[ "$item" == *[/.]* ]] ||
    refuse "classes.yml has an item that is not a path token"
  depth=0
  for ((i = 0; i < ${#item}; i++)); do
    case "${item:i:1}" in
      '{') depth=$((depth + 1)) ;;
      '}') depth=$((depth - 1)); [ "$depth" -ge 0 ] || refuse "classes.yml has an item with an unbalanced brace" ;;
      ',') [ "$depth" -gt 0 ] || refuse "classes.yml has an item with a comma outside a brace" ;;
    esac
  done
  [ "$depth" -eq 0 ] || refuse "classes.yml has an item with an unbalanced brace"
  item=${item%/}
  n="${item//[\{\}]/}"
  n="${n//,//}"
  case "/$n/" in *//*|*/./*|*/../*) refuse "classes.yml has an item outside the repository" ;; esac
  case "$item" in
    *'{}'*|*'{,'*|*',,'*|*',}'*) refuse "classes.yml has an item with an empty brace alternative" ;;
  esac
  case "$stocked" in *" $member "*) : ;; *) stocked="$stocked$member " ;; esac
  case "+$class+" in *"+$member+"*) class_patterns+=("$(to_regex "$item")") ;; esac
done <"$map"
for member in A B C D E; do
  case "$stocked" in *" $member "*) : ;; *) refuse "classes.yml gives class $member no tree set" ;; esac
done
# The facts the target's gate holds beyond its map, from `policy.yml` beside it, which CI takes from the base as it
# takes the map: whether `A+D+E` is a class there, and the paths no class admits, each with its reason, kept
# case-folded as the gate compares them. With no policy the class stands and no path is the owner's, as before.
policy="$(dirname "$map")/policy.yml"
admit_ade="" owner_only=$'\n' in_owner=0 owner_seen=0
if [ -e "$policy" ]; then
  [ -r "$policy" ] || refuse "the locality policy .github/locality-gate/policy.yml cannot be read"
  while IFS= read -r raw || [ -n "$raw" ]; do
    raw=${raw%$'\r'}
    t="${raw#"${raw%%[![:space:]]*}"}"
    case "$t" in ''|'#'*) continue ;; esac
    if [[ "$raw" =~ ^admit_ade:\ (true|false)[[:space:]]*$ ]]; then
      [ -z "$admit_ade" ] || refuse "policy.yml sets admit_ade twice"
      admit_ade=${BASH_REMATCH[1]} in_owner=0
      continue
    fi
    if [[ "$raw" =~ ^owner_only:[[:space:]]*$ ]]; then
      [ "$owner_seen" -eq 0 ] || refuse "policy.yml lists owner_only twice"
      in_owner=1 owner_seen=1
      continue
    fi
    # One path a line, single-quoted, then its reason, single-quoted with `''` for a quote, as YAML reads it.
    [[ "$raw" =~ ^\ \ \'([^\']+)\':\ \'([^\']|\'\')+\'[[:space:]]*$ ]] && [ "$in_owner" -eq 1 ] ||
      refuse "policy.yml has a line outside its grammar"
    item=${BASH_REMATCH[1]}
    case "$item" in
      *[!ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_./@+\(\)-]*) item="" ;;
    esac
    case "/$item/" in *//*|*/./*|*/../*) item="" ;; esac
    [ -n "$item" ] || refuse "policy.yml has an owner_only path that is not a plain path"
    to_lower "$item"
    owner_only+="$lowered"$'\n'
  done <"$policy"
fi
# Whether `$1` is an owner's path, at the root or below any directory: Claude Code started there reads its copy as the
# root's.
is_owners() {
  local rest
  to_lower "$1"
  rest=$lowered
  while :; do
    case "$owner_only" in *$'\n'"$rest"$'\n'*) return 0 ;; esac
    case "$rest" in */*) rest=${rest#*/} ;; *) return 1 ;; esac
  done
}
[ "$class" != "A+D+E" ] || [ "$admit_ade" != false ] || refuse "the Class row is not a class"
# The changed paths are the diff's own, each with the one word this script chooses: `filename`, and a rename's
# `previous_filename`, since a move out of a tree changes that tree, as the CI gate judges it. Each is a JSON string, so
# a newline inside a name cannot be a second line and a name needing an escape is refused. A source is tagged because
# `changedFiles` counts a rename as one file, and the one read judged is the one counted.
changed=$(gh_read pr view "$pr" --json changedFiles --jq .changedFiles)
case "$changed" in ''|*[!0123456789]*) refuse "changedFiles is not a count" ;; esac
# A removal's name is tagged too, since only the paths a diff leaves in the tree are asked whether it ignores them.
files=$(gh_read api "repos/{owner}/{repo}/pulls/$pr/files" --paginate \
  --jq '.[] | (if .status == "removed" then "gone " else "" end) + (.filename | @json), (.previous_filename // empty | "from " + @json)')
verdicts=()
list=""
names=0
arriving=()
while IFS= read -r line; do
  [ -n "$line" ] || continue
  stays=0
  case "$line" in
    'from '*) line=${line#from } ;;
    'gone '*) line=${line#gone }; names=$((names + 1)) ;;
    *) names=$((names + 1)) stays=1 ;;
  esac
  case "$line" in
    '"'*'"') ;;
    *) refuse "a changed path did not arrive as a JSON string" ;;
  esac
  case "$line" in *\\*) refuse "a changed path is not a plain path" ;; esac
  path="${line:1:${#line}-2}"
  # The characters are spelled out, not ranged, so no locale reads them and
  # no process is spawned per changed path.
  case "$path" in
    ''|*[!ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_./@+\(\)-]*)
      refuse "a changed path is not a plain path" ;;
  esac
  case "$path" in *[/.]*) ;; *) refuse "a changed path is not a plain path" ;; esac
  case "/$path/" in *//*|*/./*|*/../*) refuse "a changed path is not a plain path" ;; esac
  verdicts+=("$path")
  list+="$path"$'\n'
  [ "$stays" -eq 0 ] || arriving+=("$path")
done < <(printf '%s\n' "$files")
# The endpoint stops short of a very large pull request, and a short list would read as the whole diff.
[ "$names" -eq "$changed" ] || refuse "the files endpoint returned $names names against changedFiles $changed"
# No changed file is an empty subject, which the CI gate refuses rather than passes; a lone `class` line would read
# to a caller as a diff with nothing outside its set.
[ "$names" -gt 0 ] || refuse "the pull request has no changed files, which is an empty subject rather than a pass"
# One grep per pattern over every path, reading a pipe, and line N's hit is
# path N's: a validated path holds no newline. Status 2, a pattern grep
# cannot compile, matches nothing; a status past 2 stops the run, since a
# verdict read past a grep that did not finish is `outside` for a path
# nothing judged.
hits=(); class_hits=()
for re in "${patterns[@]}"; do
  matched=$(printf '%s\n' "${list%$'\n'}" | grep -nE -e "$re") || [ $? -le 2 ] || grep_died
  while IFS=: read -r n _; do
    [ -z "$n" ] || hits[n - 1]=1
  done < <(printf '%s\n' "$matched")
done
for re in "${class_patterns[@]}"; do
  matched=$(printf '%s\n' "${list%$'\n'}" | grep -nE -e "$re") || [ $? -le 2 ] || grep_died
  while IFS=: read -r n _; do
    [ -z "$n" ] || class_hits[n - 1]=1
  done < <(printf '%s\n' "$matched")
done
# The paths the diff leaves in the tree that its .gitignore files match read case-folded, as a Windows checkout reads
# them, asked of git once: `--no-index`, since a force-added file is tracked and git otherwise never calls it ignored.
# A git dir of its own with no info/exclude and no user excludes file, since both are the developer's and a fresh CI
# checkout has neither. An owner's path is left out, as the gates leave it. Exit 1 is git's "none of them"; anything
# past it is git not answering, and a verdict read past that is no one's.
unanswered() { echo "git could not say which changed paths the tree ignores" >&2; exit 1; }
ignored=$'\n'
asked=()
for path in ${arriving[@]+"${arriving[@]}"}; do
  if is_owners "$path"; then continue; fi
  asked+=("$path")
done
if [ "${#asked[@]}" -gt 0 ]; then
  top=$(git -C "$(dirname "$map")" rev-parse --show-toplevel) || unanswered
  scratch=$(mktemp -d) || unanswered
  trap 'ended=$?; rm -rf "$scratch"; limit_ends "$ended"' EXIT
  git init -q --bare "$scratch/git" >/dev/null || unanswered
  rm -f "$scratch/git/info/exclude"
  rc=0
  out=$(cd "$top" || exit 2; printf '%s\0' "${asked[@]}" |
    git --git-dir="$scratch/git" --work-tree="$top" -c core.ignorecase=true -c core.excludesFile=/dev/null \
      check-ignore --no-index --stdin -z | tr '\0' '\n') || rc=$?
  [ "$rc" -le 1 ] || unanswered
  ignored+="$out"$'\n'
fi
# Printed once every grep has finished, so a run stopped above prints nothing that reads as a pull request with no paths.
printf 'class %s\n' "$class"
i=0
for path in "${verdicts[@]}"; do
  verdict=outside
  [ -z "${hits[i]:-}" ] || verdict=inside
  # The class's verdict overrides the row's, because no row may declare a path
  # its class does not admit. On an open pull request the class is final and
  # the row only widens, so `outside-class` is resolved by a narrower diff or by
  # filing the fix, and `outside` by those or a widened row.
  [ -n "${class_hits[i]:-}" ] || verdict=outside-class
  # A path the policy keeps for the owner, or one the tree ignores, is refused by the gate whatever the rows declare,
  # so no row can make it `inside` either.
  if is_owners "$path"; then verdict=outside-class; fi
  case "$ignored" in *$'\n'"$path"$'\n'*) verdict=outside-class ;; esac
  printf '%s %s\n' "$verdict" "$path"
  i=$((i + 1))
done
