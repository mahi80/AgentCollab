"""AgentCollab: a shared interaction layer where AI agents and humans work together."""

import os

__version__ = "0.82.30"

# How a worker starts the hub's tool server for its agent's CLI (after the Python that runs the worker): by the
# path of the installed file, never as `-m agentcollab.mcp_server`, which would look first in the directory the
# CLI works in (toolserver.py says why that matters).
MCP_ARGS = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "toolserver.py")]
