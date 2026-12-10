"""What a hosted worker runs first, where there are no containers (a runner in process mode, as on Render): its own
HOME, a git that sends the agent's token to the hub's own address and nowhere else, a clone of the project through
the hub, then the worker itself in that clone. deploy/runner/entrypoint.sh does the same inside a container.

    python -m agentcollab.hostedrun CLONE_URL DIR -- python -m agentcollab.cli worker ...
"""

from __future__ import annotations

import os
import subprocess  # nosec B404 - git, by a fixed argument list
import sys
from pathlib import Path


def git(*args: str, cwd: str | None = None) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, stdin=subprocess.DEVNULL)  # noqa: S603,S607 # nosec


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" not in argv or argv.index("--") != 2 or len(argv) < 4:
        sys.exit("usage: python -m agentcollab.hostedrun CLONE_URL DIR -- COMMAND...")
    url, folder, command = argv[0], argv[1], argv[3:]
    os.umask(0o077)
    home = Path(os.environ["HOME"])
    home.mkdir(parents=True, exist_ok=True)
    machine = os.environ.get("AGENTCOLLAB_MACHINE") or "agentcollab-runner"
    git("config", "--global", "user.name", machine)
    git("config", "--global", "user.email", f"{machine}@users.noreply.agentcollab")
    git("config", "--global", "init.defaultBranch", "main")
    git("config", "--global", "credential.helper", "")
    hub, token = os.environ.get("AGENTCOLLAB_URL", ""), os.environ.get("AGENTCOLLAB_TOKEN", "")
    if hub and token:       # git sends it to the hub's own address only: github.com never sees it
        git("config", "--global", f"http.{hub}/.extraHeader", f"Authorization: Bearer {token}")
    if not (Path(folder) / ".git").exists():
        Path(folder).parent.mkdir(parents=True, exist_ok=True)
        git("clone", "--quiet", "--", url, folder)
    os.chdir(folder)
    os.execvp(command[0], command)  # noqa: S606 # nosec B606 - the worker's own command line, from the daemon


if __name__ == "__main__":
    main()
