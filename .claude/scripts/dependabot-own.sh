# Sourced by the Dependabot helpers, never run: `dependabot_own <repo> <pr> <oid>`, the one check that a pull request
# is wholly Dependabot's. It returns 0 when it is, 3 with one `foreign: <why>` line when it is not, and 2 with one
# `cannot say: <why>` line when a read failed or was not the JSON expected; a caller treats 2 as a refusal too.
# Read-only: every read goes through `gh_read`, and no write to GitHub belongs in this file.
. "$(dirname "${BASH_SOURCE[0]}")/gh-read-bound.sh"

# The login `gh pr view --json author` prints for the app, which is not the `dependabot[bot]` an event's payload names.
DEPENDABOT_AUTHOR='app/dependabot'
# One `<author-email> <committer-email>` pair a line: the identities gates.yml's DEPENDABOT line names, held equal to
# it by test_dependabot_own.py. GitHub's own committer makes the commit, so the signature is asked for as well.
DEPENDABOT_MAKERS='49699333+dependabot[bot]@users.noreply.github.com noreply@github.com'

# A verdict is one line jq prints: `own`, or the line to report. jq failing, or printing anything else, is a read
# this function cannot judge.
dependabot_verdict() {
  local verdict="$1" what="$2"
  case "$verdict" in
    own) return 0 ;;
    foreign:\ *) printf '%s\n' "$verdict" >&2; return 3 ;;
    "cannot say: "*) printf '%s\n' "$verdict" >&2; return 2 ;;
    *) echo "cannot say: $what did not arrive as the JSON expected" >&2; return 2 ;;
  esac
}

# `dependabot_bind <helper> "$@"`: what every Dependabot write does before it writes. It takes the helper's two
# arguments, resolves the repository from the checkout, never from an argument, and asks `dependabot_own`. It
# returns 2 on arguments and 3 on a refusal, each with one line, and leaves the repository in DEPENDABOT_REPO.
dependabot_bind() {
  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md), so it is C's here.
  local helper="$1" rc=0 LC_ALL=C
  shift
  [ "$#" -eq 2 ] ||
    { echo "usage: $helper <pr-number> <head-oid>" >&2; return 2; }
  [[ "$1" =~ ^[0-9]+$ ]] || { echo "pr must be a number: $1" >&2; return 2; }
  [[ "$2" =~ ^[0-9a-f]{40}$ ]] ||
    { echo "head oid must be a full 40-character sha: $2" >&2; return 2; }
  DEPENDABOT_REPO=$(gh_read repo view --json nameWithOwner --jq .nameWithOwner) ||
    { echo "cannot resolve this checkout's repository" >&2; return 3; }
  DEPENDABOT_REPO="${DEPENDABOT_REPO%$'\r'}"
  # Blank counts as missing: `gh` printing an empty string exits 0, and an empty `--repo` is no repository named.
  [ -n "$DEPENDABOT_REPO" ] ||
    { echo "this checkout's repository resolved to nothing" >&2; return 3; }
  dependabot_own "$DEPENDABOT_REPO" "$1" "$2" || rc=$?
  [ "$rc" -eq 0 ] || return 3
}

dependabot_own() {
  local repo="$1" pr="$2" oid="$3" answer verdict rc=0
  answer=$(gh_read pr view "$pr" --repo "$repo" --json author,baseRefName,isCrossRepository,headRefOid) ||
    { echo "cannot say: pull request #$pr could not be read" >&2; return 2; }
  verdict=$(printf '%s\n' "$answer" | jq -r --arg oid "$oid" --arg author "$DEPENDABOT_AUTHOR" '
    if type != "object" or (.author | type) != "object" or (.author.login | type) != "string"
       or (.baseRefName | type) != "string" or (.isCrossRepository | type) != "boolean"
       or (.headRefOid | type) != "string"
    then "cannot say: the pull request did not arrive as the JSON expected"
    elif .author.login != $author then "foreign: the author is \(.author.login | @json | .[1:-1]), not \($author)"
    elif .isCrossRepository then "foreign: the head is in another repository"
    elif .baseRefName != "main" then "foreign: the base is \(.baseRefName | @json | .[1:-1]), not main"
    elif .headRefOid != $oid then "foreign: the head is \(.headRefOid | @json | .[1:-1]), not \($oid)"
    else "own" end' 2> /dev/null | tr -d '\r') || verdict=""
  dependabot_verdict "$verdict" "pull request #$pr" || rc=$?
  [ "$rc" -eq 0 ] || return "$rc"

  answer=$(gh_read api "repos/$repo/pulls/$pr/commits" --paginate) ||
    { echo "cannot say: the commits of pull request #$pr could not be read" >&2; return 2; }
  # Slurped, since a paginated read prints one array a page. The list is oldest first, so its last commit is the
  # head: one ending elsewhere is a push that landed between the two reads.
  verdict=$(printf '%s\n' "$answer" | jq -rs --arg oid "$oid" --arg makers "$DEPENDABOT_MAKERS" '
    ($makers | split("\n")) as $allowed
    | if length == 0 or any(.[]; type != "array") then "cannot say: the commits did not arrive as a list"
      else add
      | if length == 0 then "cannot say: the pull request holds no commit"
        elif any(.[]; type != "object" or (.sha | type) != "string" or (.commit | type) != "object"
                      or (.commit.author.email | type) != "string"
                      or (.commit.committer.email | type) != "string")
        then "cannot say: a commit did not arrive as the JSON expected"
        elif .[-1].sha != $oid then "cannot say: the commits end at \(.[-1].sha | @json | .[1:-1]), not \($oid)"
        else first(
          (.[]
           | "\(.commit.author.email) \(.commit.committer.email)" as $pair
           | if ($allowed | index($pair)) == null
             then "foreign: commit \(.sha | @json | .[1:-1]) was made by \($pair | @json | .[1:-1])"
             elif .commit.verification.verified != true
             then "foreign: commit \(.sha | @json | .[1:-1]) carries no verified signature"
             else empty end),
          "own")
        end
      end' 2> /dev/null | tr -d '\r') || verdict=""
  dependabot_verdict "$verdict" "the commits of pull request #$pr"
}
