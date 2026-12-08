"""Git over the hub: a clone, fetch or push from where no GitHub credential is, with the hub's access.

A hosted runner's containers hold an agent's token and nothing else. They reach a project's repository at
https://<hub>/git/<owner>/<repo>.git with that token as `Authorization: Bearer`; the hub checks the token is one of
its own and that its agent may work on the project of that repository, and passes git's smart-HTTP exchange on to
GitHub with its own access (a GitHub App installation's token on the hosted platform). The token never reaches
GitHub, and GitHub's credential never leaves the hub.

A push may only create, move or delete agents' branches (refs/heads/agent/... and refs/heads/agentcollab/...): never
the project's default branch, a tag, or anything else. What reaches the default branch goes through a pull request
and the project's review, CI and policy gates, as any agent's work does.
"""

from __future__ import annotations

import base64
import gzip
import re

PUSHABLE = ("refs/heads/agent/", "refs/heads/agentcollab/")
SERVICES = ("git-upload-pack", "git-receive-pack")
REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
GITHUB = "https://github.com"


def pushed_refs(body: bytes) -> list[str]:
    """The refs a receive-pack request updates: its commands, as pkt-lines, up to the first flush (0000)."""
    refs, i = [], 0
    while i + 4 <= len(body):
        try:
            size = int(body[i:i + 4], 16)
        except ValueError as e:
            raise ValueError("not a git push") from e
        if size == 0:
            return refs
        if size < 4 or i + size > len(body):
            raise ValueError("not a git push")
        line = body[i + 4:i + size].split(b"\0", 1)[0].strip()
        parts = line.split(b" ")
        if len(parts) >= 3:
            refs.append(parts[2].decode("utf-8", "replace"))
        elif line != b"shallow" and not line.startswith(b"shallow "):
            raise ValueError("not a git push")
        i += size
    raise ValueError("not a git push")


def refused(refs: list[str], default_branch: str) -> str | None:
    """Why a push may not go through, or None."""
    for ref in refs:
        if ref == f"refs/heads/{default_branch}":
            return f"{ref} is the project's default branch: it changes through a pull request"
        if not ref.startswith(PUSHABLE):
            return f"{ref}: agents push only to their own branches (refs/heads/agent/...)"
    return None


def basic(token: str) -> str:
    return "Basic " + base64.b64encode(f"x-access-token:{token}".encode()).decode()


def maybe_gunzip(body: bytes, encoding: str) -> bytes:
    return gzip.decompress(body) if encoding.lower() == "gzip" else body
