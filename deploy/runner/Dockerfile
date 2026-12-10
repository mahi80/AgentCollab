# The image a hosted runner starts each worker in: AgentCollab from this repository, the agent CLIs, and git.
# Built from the repository's root:
#   docker build -f deploy/runner/Dockerfile -t agentcollab-runner:local .
# Every version is a build argument, so an image is the same image wherever it is built. HERMES_VERSION= (empty)
# leaves Hermes out.
ARG PYTHON_VERSION=3.13
ARG NODE_VERSION=22

FROM node:${NODE_VERSION}-bookworm-slim AS node

FROM python:${PYTHON_VERSION}-slim-bookworm
ARG CLAUDE_CODE_VERSION=2.1.337
ARG CODEX_VERSION=0.174.0
ARG HERMES_VERSION=v0.23.6
ARG RUNNER_UID=10001

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates openssh-client \
 && rm -rf /var/lib/apt/lists/*

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && npm install -g --no-fund --no-audit "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
      "@openai/codex@${CODEX_VERSION}" \
 && npm cache clean --force

# Hermes in a venv of its own: its dependencies are not AgentCollab's. It refuses to be built as a wheel, so it is
# the pinned tag's source, installed in place.
RUN if [ -n "${HERMES_VERSION}" ]; then \
      git clone --quiet --depth 1 --branch "${HERMES_VERSION}" https://github.com/NousResearch/hermes-agent \
           /opt/hermes/src \
      && python -m venv /opt/hermes \
      && /opt/hermes/bin/pip install --no-cache-dir -e /opt/hermes/src \
      && /opt/hermes/bin/pip install --no-cache-dir ruamel.yaml python-dotenv \
      && if (cd /tmp && HOME=/tmp /opt/hermes/bin/hermes --help 2>&1) | grep -q "ModuleNotFoundError"; then \
           echo "Hermes is missing a module:"; (cd /tmp && HOME=/tmp /opt/hermes/bin/hermes --help 2>&1 | tail -3); exit 1; \
         fi \
      && rm -rf /opt/hermes/src/.git \
      && ln -s /opt/hermes/bin/hermes /usr/local/bin/hermes; \
    fi

WORKDIR /opt/agentcollab/src
COPY pyproject.toml README.md ./
COPY agentcollab ./agentcollab
RUN python -m venv /opt/agentcollab \
 && /opt/agentcollab/bin/pip install --no-cache-dir . \
 && rm -rf /opt/agentcollab/src

COPY deploy/runner/entrypoint.sh /usr/local/bin/agentcollab-hosted
RUN chmod 0755 /usr/local/bin/agentcollab-hosted \
 && useradd --uid "${RUNNER_UID}" --user-group --no-create-home --home-dir /work/home --shell /usr/sbin/nologin runner

# The root is read-only when it runs: everything written goes to /work and /tmp, tmpfs mounts that end with it
ENV PATH=/opt/agentcollab/bin:/usr/local/bin:/usr/bin:/bin HOME=/work/home XDG_CONFIG_HOME=/work/home/.config \
    XDG_CACHE_HOME=/work/home/.cache npm_config_cache=/work/home/.npm DISABLE_AUTOUPDATER=1
USER ${RUNNER_UID}:${RUNNER_UID}
WORKDIR /work
ENTRYPOINT ["/usr/local/bin/agentcollab-hosted"]
