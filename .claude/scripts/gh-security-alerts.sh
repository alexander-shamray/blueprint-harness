#!/usr/bin/env bash
# This repository's open code-scanning and Dependabot alerts, how many secret-scanning ones, and its owner's `security`
# issues, as the JSON object `security_alerts.py` reads; an alert's message and advisory, and a secret, are dropped. A
# scan is `read`, `off` or `unread` with `why` in this file's words, so one that did not answer is never an empty one.
# Exit 3: the repository or its issues did not read. Why: docs/commands/dispatch.md, *Security alerts*.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

[ "$#" -eq 0 ] || { echo "usage: gh-security-alerts.sh   (no arguments)" >&2; exit 2; }

held=$(mktemp -d)
trap 'ended=$?; rm -rf -- "$held"; limit_ends "$ended"' EXIT

about=$(gh_read repo view --json nameWithOwner,visibility,defaultBranchRef \
  --jq '[.nameWithOwner, .visibility, .defaultBranchRef.name] | join(" ")' | tr -d '\r') ||
  { echo "cannot resolve this checkout's repository" >&2; exit 3; }
read -r repo visibility branch < <(printf '%s\n' "$about")
[[ "$repo" =~ ^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$ && "$visibility" =~ ^[A-Z]+$ &&
   "$branch" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] ||
  { echo "this checkout's repository did not read as a name, a visibility and a branch" >&2; exit 3; }
head=$(gh_read api "repos/$repo/commits/$branch" --jq .sha | tr -d '\r') ||
  { echo "cannot read the head of $repo's $branch" >&2; exit 3; }

# `scan <name> <permission> <path> <jq filter>`: the filter's rows over every page to <name>.rows, and the state to
# <name>.state. GitHub's own words choose between the states and are not passed on.
scan() {
  local name="$1" needs="$2" said state=read why=""
  if ! gh_read api --paginate "repos/$repo/$3" --jq "$4" > "$held/$name.rows" 2> "$held/said"; then
    : > "$held/$name.rows"
    said=$(< "$held/said")
    if [[ "$said" == *"Resource not accessible"* || "$said" == *"HTTP 401"* ]]; then
      state=unread why="the token may not read it: that takes the repository permission $needs, read"
    elif [[ "$said" == *"no analysis found"* || "$said" == *"disabled"* || "$said" == *"not enabled"* ||
            "$said" == *"must be enabled"* ]]; then
      state=off
    elif [[ "$said" =~ HTTP\ ([0-9]{3}) ]]; then
      state=unread why="GitHub answered ${BASH_REMATCH[1]}"
    else
      state=unread why="GitHub did not answer"
    fi
  fi
  jq -n --arg state "$state" --arg why "$why" '{state: $state, why: $why}' > "$held/$name.state"
}

scan code "Code scanning alerts" "code-scanning/alerts?state=open&per_page=100" '.[] | {number, tool: .tool.name,
  rule: .rule.id, severity: (.rule.security_severity_level // .rule.severity),
  path: .most_recent_instance.location.path, line: .most_recent_instance.location.start_line,
  category: .most_recent_instance.category}'
scan dependabot "Dependabot alerts" "dependabot/alerts?state=open&per_page=100" '.[] | {number,
  tool: .dependency.package.ecosystem, rule: .dependency.package.name, severity: .security_vulnerability.severity,
  path: .dependency.manifest_path}'
scan secret "Secret scanning alerts" "secret-scanning/alerts?state=open&hide_secret=true&per_page=100" '.[] | {number}'
# When each part of the code was last scanned, which tells an alert that came back from one no scan has judged since.
: > "$held/scans.rows"
if [ -s "$held/code.rows" ]; then
  gh_read api "repos/$repo/code-scanning/analyses?ref=refs/heads/$branch&per_page=100" \
    --jq '.[] | {tool: .tool.name, category, commit: .commit_sha, at: .created_at}' > "$held/scans.rows" ||
    { : > "$held/code.rows"
      echo '{"state": "unread", "why": "when it last scanned could not be read"}' > "$held/code.state"; }
fi

# Only the owner's texts count, for the reason gh-issue-owned.sh gives: anyone may write an alert's address in a public
# issue, and would hide the alert by it. A list as long as the limit may be cut, and is refused.
limit=2000
gh_read issue list --repo "$repo" --label security --state all --limit "$limit" \
  --json number,title,state,stateReason,closedAt,author,body,comments > "$held/issues" ||
  { echo "cannot read $repo's security issues" >&2; exit 3; }
[ "$(jq length "$held/issues" | tr -d '\r')" -lt "$limit" ] ||
  { echo "$repo has $limit security issues or more, so the list may be cut; raise it here" >&2; exit 3; }

jq -n --arg repo "$repo" --arg visibility "$visibility" --arg head "$head" \
  --slurpfile code "$held/code.rows" --slurpfile codeState "$held/code.state" --slurpfile scans "$held/scans.rows" \
  --slurpfile dependabot "$held/dependabot.rows" --slurpfile dependabotState "$held/dependabot.state" \
  --slurpfile secret "$held/secret.rows" --slurpfile secretState "$held/secret.state" \
  --slurpfile issues "$held/issues" '
  ($repo | split("/")[0] | ascii_downcase) as $owner
  | def own: (.author.login // "" | ascii_downcase) == $owner;
  { repo: $repo, visibility: $visibility,
    code: ($codeState[0] + {alerts: ($code | map(. as $alert | . + {scan: (
      [ $scans[] | select(.tool == $alert.tool and .category == $alert.category) ] | max_by(.at)
      | if . == null then null else {at, head: (.commit == $head)} end)} | del(.category)))}),
    dependabot: ($dependabotState[0] + {alerts: $dependabot}),
    secret: ($secretState[0] + {open: ($secret | length)}),
    issues: [ $issues[0][] | select(own) | {number, title, state, reason: .stateReason, closed: .closedAt,
              texts: [.body, (.comments[]? | select(own) | .body)]} ] }' ||
  { echo "GitHub's answers for $repo did not arrive as the JSON expected" >&2; exit 3; }
