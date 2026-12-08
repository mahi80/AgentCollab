#!/bin/sh
# What a hosted worker's container runs: clone the project into the tmpfs, then start the worker in it.
#   agentcollab-hosted CLONE_URL DIR python -m agentcollab.cli worker ...
# The token is in the environment (AGENTCOLLAB_TOKEN) and is sent by git only to the hub's own address, for a
# project whose clone URL is on the hub; github.com never sees it.
set -eu
[ "$#" -ge 3 ] || { echo "usage: agentcollab-hosted CLONE_URL DIR COMMAND..." >&2; exit 64; }
url=$1 dir=$2
shift 2
umask 077
mkdir -p "$HOME" "$dir"
git config --global user.name "${AGENTCOLLAB_MACHINE:-agentcollab-runner}"
git config --global user.email "${AGENTCOLLAB_MACHINE:-agentcollab-runner}@users.noreply.agentcollab"
git config --global init.defaultBranch main
git config --global credential.helper ""
if [ -n "${AGENTCOLLAB_URL:-}" ] && [ -n "${AGENTCOLLAB_TOKEN:-}" ]; then
  git config --global "http.${AGENTCOLLAB_URL}/.extraHeader" "Authorization: Bearer ${AGENTCOLLAB_TOKEN}"
fi
git clone --quiet -- "$url" "$dir"
cd "$dir"
exec "$@"
