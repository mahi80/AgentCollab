"""The hub's tool server as a worker starts it for its agent's CLI: by this file's path.

`python -m agentcollab.mcp_server` looks for the package in the directory it is started in before it looks at
what is installed, and a CLI starts its tool servers in the directory it works in: a task's worktree, which the
agent may write to. A folder named `agentcollab` there would become what answers the agent's own permission
requests. Started by path, Python puts this file's directory first instead; that is taken out again (the
package's modules are not top-level ones), and the package that is installed is what runs."""

import os
import sys

if __name__ == "__main__":
    here = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))
    sys.path[:] = [p for p in sys.path if p not in ("", ".") and os.path.realpath(p) != here]
    from agentcollab.mcp_server import main
    main()
