#!/usr/bin/env bash
# Fork /branch step 5's worktree under .claude/worktrees/, or undo its branch.
# The whole command is fixed: a prefix grant on `git worktree add` also buys
# `-B`, which resets an existing branch as `git branch --force` would, with
# no rescue snapshot of its tip, and a prefix rule cannot exclude a flag.
set -euo pipefail
LC_ALL=C  # A bracket range in =~ follows the locale (docs/harness/pitfalls.md).
[ "$#" -eq 2 ] || { echo "usage: git-worktree-fork.sh <path> <branch>" >&2; exit 2; }
path="$1"
branch="$2"
# The checks below read `git rev-parse` inside `[ ]`, where a failure is an
# empty string that `set -e` never sees, so the repository is established first.
git rev-parse --git-dir >/dev/null 2>&1 ||
  { echo "not in a git repository" >&2; exit 2; }
# .claude/worktrees/<name>, which is the only shape step 5 creates: the one
# location EnterWorktree moves the session into without a confirmation no
# allow rule can pre-approve. Enforced here as well as there so the helper
# reads safely on its own terms: neither argument can begin with '-', so
# nothing a caller passes arrives as a flag.
[[ "$path" =~ ^\.claude/worktrees/[A-Za-z0-9][A-Za-z0-9._-]*$ ]] ||
  { echo "path must be .claude/worktrees/<name>" >&2; exit 2; }
# The path is relative, so it means the main checkout's directory only when
# run from the main checkout's root. From a linked worktree it would nest a
# second worktree inside the first, which /branch step 0 refuses.
[ -z "$(git rev-parse --show-prefix)" ] ||
  { echo "run from the checkout root" >&2; exit 2; }
[ "$(git rev-parse --git-dir)" = "$(git rev-parse --git-common-dir)" ] ||
  { echo "run from the main checkout, not a linked worktree" >&2; exit 2; }
# A worktree inside the checkout is untracked content of it unless ignored,
# and every `git status` the chain reads — /ship's clean-tree gate,
# /commit's unscoped sweep — would then see it.
git check-ignore -q "$path" ||
  { echo "$path is not ignored — add .claude/worktrees/ to .gitignore" >&2; exit 2; }
[ ! -e "$path" ] || { echo "path already exists: $path" >&2; exit 2; }
# Branch names here are <type>/<kebab>, and feat(scope)/ carries parentheses.
case "$branch" in
  -*) echo "branch name may not start with '-'" >&2; exit 2 ;;
  *..*) echo "branch name may not contain '..'" >&2; exit 2 ;;
esac
[[ "$branch" =~ ^[A-Za-z0-9][A-Za-z0-9._/()-]*$ ]] ||
  { echo "not a branch name this helper will take: $branch" >&2; exit 2; }
# Folded and spelled out as git-rebase-onto-main.sh does: on a case-insensitive filesystem with `main` packed only,
# `Main` passes the existence check below and its new loose ref is then `main`'s.
case "$(printf %s "$branch" | tr '[:upper:]' '[:lower:]')" in
  main|heads/main|refs/heads/main|origin/main|refs/remotes/origin/main)
    echo "refusing to create main, spelled $branch" >&2; exit 3 ;;
esac
# It must not exist: refusing here is what makes the missing -B harmless
# rather than merely unavailable, since a caller cannot reset a branch by
# passing its name.
# Folded, as `main` is above: a case-exact check misses `Feat/X` beside a packed `feat/x`, whose loose ref then moves
# it on a case-insensitive filesystem. In bash, not a grep on a pipe (`docs/harness/pitfalls.md`, `pipefail`).
wanted=$(printf %s "refs/heads/$branch" | tr '[:upper:]' '[:lower:]')
heads=$(git for-each-ref --format='%(refname)' refs/heads/ | tr '[:upper:]' '[:lower:]')
[[ $'\n'"$heads"$'\n' != *$'\n'"$wanted"$'\n'* ]] ||
  { echo "branch already exists: $branch, or a spelling of it that differs only in case" >&2; exit 3; }
git show-ref --verify --quiet refs/remotes/origin/main ||
  { echo "no refs/remotes/origin/main — fetch first (step 1)" >&2; exit 4; }
# 5 where the name holds a private target's and the repository is public, 6 where that could not be judged.
named=0
. "$(dirname "$0")/private-names.sh"
refuse_private_branch "$branch" || named=$?
case "$named" in 0) ;; 5) exit 5 ;; *) exit 6 ;; esac
# origin/main is fixed because step 5 forks only from the fetched base, and read
# once because another session's fetch can move it: the branch is cut at the oid
# the cleanup below compares. An oid names no branch to track, so it gets no
# upstream, and /pr sets the right one.
start=$(git rev-parse refs/remotes/origin/main)
# Apart from the add, whose one exit cannot say which step failed: a name
# another fork took after the check above stops here, its branch left alone.
git branch "$branch" "$start"
added=0
git -c core.longpaths=true worktree add "$path" "$branch" || added=$?
if [ "$added" -ne 0 ]; then
  # Git's cleanup of a failed add leaves the branch, where a retry exits 3 above
  # and nothing the session holds can remove it. Only a branch at the start
  # point goes, which holds no commit, and `update-ref` compares that but does
  # not ask, as `git branch -D` would, whether a worktree has taken it since.
  # The exit stays git's.
  if git show-ref --verify --quiet "refs/heads/$branch"; then
    if ! worktrees=$(git worktree list --porcelain); then
      echo "$branch is kept: the worktrees cannot be read, so whether one holds it is unknown" >&2
    elif held=${worktrees//$'\r'/}; [[ $'\n'"$held"$'\n' == *$'\n'"branch refs/heads/$branch"$'\n'* ]]; then
      echo "$branch is kept: a worktree holds it" >&2
    elif git update-ref --no-deref -d "refs/heads/$branch" "$start" 2>/dev/null; then
      echo "removed $branch, which this failed fork created" >&2
    else
      echo "$branch is kept: it is not at $start, or could not be deleted" >&2
    fi
  fi
  exit "$added"
fi
# pick-python.sh's choice, the one rule every launcher takes. With none, a
# checkout holding `.harness/config.json` or `targets.json` was refused above,
# exit 6, since the branch's name could not be judged; elsewhere the fork goes
# on, the approval not copied, which is said below, and the index not seeded.
. "$(dirname "$0")/pick-python.sh"
pick_python || :
# A session started in the worktree reads that directory's own untracked local
# settings, where the main checkout's approval of its `.mcp.json` servers does
# not reach, so the approval crosses as the names it covers, an approve-all
# expanded to the servers defined now; never the file, whose `permissions` rows
# are the main checkout's own grants. Definitions are found by walking up.
settings=.claude/settings.local.json
# -L as well as -e, because -e follows a link and a dangling one reads absent.
if [ -f "$settings" ] && [ ! -L "$path/$settings" ] && [ ! -e "$path/$settings" ]; then
  # -I keeps a checkout-root json.py off the import path, as the hooks' -P does.
  if [ -z "$python" ]; then
    echo "warning: no Python 3.12 or newer to copy the MCP approval from $settings; the worktree's MCP servers stay unapproved" >&2
  elif ! $python -I - "$settings" "$path/$settings" .mcp.json <<'PY'; then
import json, os, sys
local = json.load(open(sys.argv[1], encoding="utf-8"))
servers = local.get("enabledMcpjsonServers", [])
if not (isinstance(servers, list) and all(isinstance(s, str) for s in servers)):
    sys.exit("enabledMcpjsonServers is not a list of server names")
if local.get("enableAllProjectMcpServers") is True and os.path.isfile(sys.argv[3]):
    defined = json.load(open(sys.argv[3], encoding="utf-8")).get("mcpServers")
    if not isinstance(defined, dict):
        sys.exit(f"{sys.argv[3]} has no mcpServers object")
    servers += [name for name in defined if name not in servers]
disabled = local.get("disabledMcpjsonServers", [])
if not isinstance(disabled, list):
    sys.exit("disabledMcpjsonServers is not a list")
servers = [s for s in servers if s not in disabled]
if servers:
    os.makedirs(os.path.dirname(sys.argv[2]), exist_ok=True)
    with open(sys.argv[2], "w", encoding="utf-8") as out:
        json.dump({"enabledMcpjsonServers": servers}, out)
PY
    echo "warning: could not copy the MCP approval from $settings; the worktree's MCP servers stay unapproved" >&2
  fi
fi
# Seed the new worktree's code index now: /branch enters it mid-session, where
# no `SessionStart` fires. Its own hook does the work, silenced as its hook
# entries are, and with no event it takes the working directory; it detaches
# its own refresh, so the `&` only spares a wait.
hook=.claude/hooks/refresh-index.py
if [ -n "$python" ] && [ -f "$path/$hook" ]; then
  (cd "$path" && env -u CLAUDE_PROJECT_DIR $python "$hook") </dev/null >/dev/null 2>&1 &
fi
