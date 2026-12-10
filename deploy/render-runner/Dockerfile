# A hosted runner for a host that cannot run Docker itself, as a Render background worker: the agents run as
# processes beside each other (runner.ProcessDaemon), each with its own HOME and clone, removed with it. It learns
# its workspaces from the platform, so nothing is listed by hand. For a platform in testing; client work wants the
# Docker runner, one container per agent (deploy/runner/README.md).
#   Render: New -> Background Worker -> this repository, Docker, Dockerfile path deploy/render-runner/Dockerfile
#   Environment: AGENTCOLLAB_RUNNER_PLATFORM=https://app.<domain>, AGENTCOLLAB_RUNNER_KEY (the platform's own)
ARG PYTHON_VERSION=3.13
ARG NODE_VERSION=22

FROM node:${NODE_VERSION}-bookworm-slim AS node

FROM python:${PYTHON_VERSION}-slim-bookworm
ARG CLAUDE_CODE_VERSION=2.1.337

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && npm install -g --no-fund --no-audit "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && npm cache clean --force

WORKDIR /opt/agentcollab/src
COPY pyproject.toml README.md ./
COPY agentcollab ./agentcollab
RUN python -m venv /opt/agentcollab \
 && /opt/agentcollab/bin/pip install --no-cache-dir . \
 && rm -rf /opt/agentcollab/src \
 && useradd --uid 10001 --user-group --create-home --home-dir /home/runner --shell /usr/sbin/nologin runner

ENV PATH=/opt/agentcollab/bin:/usr/local/bin:/usr/bin:/bin PYTHONUNBUFFERED=1 DISABLE_AUTOUPDATER=1 \
    AGENTCOLLAB_RUNNER_MODE=process AGENTCOLLAB_RUNNER_NAME=hosted-render AGENTCOLLAB_RUNNER_CLIS=claude \
    AGENTCOLLAB_RUNNER_WORK=/home/runner/work AGENTCOLLAB_RUNNER_LOGS=/home/runner/logs
USER 10001:10001
WORKDIR /home/runner
CMD ["agentcollab", "runner", "--config", "-"]
