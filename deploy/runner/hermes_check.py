"""Starts Hermes the way a runner's worker does (`hermes acp`) and asks it the ACP `initialize` question. The image
is not published unless Hermes answers. `hermes --help` and importing the ACP entry point both passed while the
worker's own start failed on a module Hermes imports only then (python-dotenv, R14 and R15 on 10 Dec 2026).

    python hermes_check.py /opt/hermes/bin/hermes
"""
import json
import os
import select
import subprocess
import sys
import tempfile
import time

WAIT = 90       # Hermes loads every plugin it has before it answers


def main(hermes: str) -> int:
    home = tempfile.mkdtemp(prefix="hermes-check-")
    err = tempfile.TemporaryFile(mode="w+")
    # the image's own Hermes, named by its Dockerfile
    agent = subprocess.Popen([hermes, "acp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,  # noqa: S603
                             stderr=err, text=True,
                             env={**os.environ, "HOME": home, "HERMES_HOME": os.path.join(home, ".hermes")})
    agent.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": 1, "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False},
                                                     "terminal": False}}}) + "\n")
    agent.stdin.flush()
    said, end = "", time.time() + WAIT
    try:
        while time.time() < end and agent.poll() is None and not said:
            ready, _, _ = select.select([agent.stdout], [], [], 1)
            line = agent.stdout.readline() if ready else ""
            if line.strip().startswith("{"):
                said = line
    finally:
        agent.kill()
        agent.wait()
    try:
        answer = json.loads(said) if said else {}
    except ValueError:
        answer = {}
    if answer.get("id") == 1 and "protocolVersion" in (answer.get("result") or {}):
        print(f"hermes acp answers initialize: protocol {answer['result']['protocolVersion']}")
        return 0
    err.seek(0)
    print("hermes acp did not answer initialize "
          + (f"(it exited with {agent.returncode})" if not said else f"(it said: {said.strip()[:300]})")
          + ". The end of what it wrote:\n" + "\n".join(err.read().strip().splitlines()[-12:]))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
