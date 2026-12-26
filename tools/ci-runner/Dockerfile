# The runner image GitHub's own `ubuntu-latest` stands in for: Ubuntu 24.04,
# for which `actions/setup-python` has builds, with git, gh, jq and the Docker
# CLI and Compose plugin. Node and npm come from Node's own image, since the
# duplication gate's jscpd needs Node 20 or newer and Ubuntu's is 18. Both
# images are pinned by digest and moved by hand.
FROM node:22-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS node

FROM myoung34/github-runner:ubuntu-noble@sha256:9609c8c386860a0673f06cf51c6e106c00f34a4929af55adfd8bb906105f6952
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && node --version && npm --version
# `actionlint` lints a `run:` block's shell only with a `shellcheck` on PATH,
# and passes it unread without one.
RUN apt-get update \
    && apt-get install -y --no-install-recommends shellcheck \
    && rm -rf /var/lib/apt/lists/* \
    && shellcheck --version
# compose.yml names the two scripts as the runner's hooks before and after a
# job. They lie outside `/actions-runner`, which GitHub's documents ask of a
# hook, and need the base image's curl, Docker CLI and Python.
COPY private-only.sh job-completed.sh prune_caches.py /opt/ci-runner/
RUN python3 --version && curl --version && docker --version
