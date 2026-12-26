#!/bin/bash
# Takes this container down where its repository is no longer private, since a
# job here reaches the host. The runner runs it before each job's first step,
# and Compose each hour as the container's health check, with `check`.
repository=${GITHUB_REPOSITORY:-${REPO_URL#https://github.com/}}

say() {
  echo "ci-runner: $1"
  # The container's own log, since a job cut off here may lose its last lines.
  { echo "ci-runner: $1" > /proc/1/fd/1; } 2> /dev/null || true
}

# Without a token GitHub's git address answers 200 for a public repository, and
# 401 or 404 for one a stranger does not see. Anything else is no answer.
for pause in 5 10 20 40 0; do
  code=$(curl -q --silent --location --max-time 20 --output /dev/null --write-out '%{http_code}' \
    "https://github.com/$repository.git/info/refs?service=git-upload-pack") || code=none
  case $code in
    401 | 404) exit 0 ;;
    200)
      say "$repository is not private, so its runner is stopped: tools/ci-runner/README.md, 'Before a repository is opened'"
      sleep 3
      # A stopped container stays down; a failed hook alone would still let
      # the job's `if: always()` steps run.
      docker stop -t 0 "$(hostname)" || true
      break ;;
  esac
  sleep "$pause"
done
[ "$code" = 200 ] || say "GitHub did not say whether $repository is private ($code)"
if [ "$code" = 200 ] || [ "$1" != check ]; then
  # Every process but this one and the first: the job ends with no step run,
  # and Compose starts the container again.
  kill -KILL -1
fi
exit 1
