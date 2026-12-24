#!/bin/bash
# The runner runs this at the end of every job, and fails the job on any exit
# but 0, so a prune that fails or hangs is said and costs the job nothing.
# `-I` keeps the job's own Python settings and working directory out of it.
timeout --kill-after=10 300 /usr/bin/python3 -I "${0%/*}/prune_caches.py" ||
  echo "ci-runner: the caches were not pruned: exit $?"
exit 0
