"""A laptop may ask for Claude Code's own sandbox around the agent's shell commands (AGENTCOLLAB_SANDBOX=1)."""

import json

from agentcollab.worker import sandbox_settings

HUB = "https://hub.example.com"


def test_nothing_changes_unless_the_laptop_asks_for_it():
    assert sandbox_settings(HUB, {}, "linux") is None
    assert sandbox_settings(HUB, {"AGENTCOLLAB_SANDBOX": "0"}, "linux") is None


def test_native_windows_has_no_sandbox_and_runs_as_before():
    assert sandbox_settings(HUB, {"AGENTCOLLAB_SANDBOX": "1"}, "win32") is None


def test_a_laptop_that_asks_gets_a_sandbox_that_is_never_left_open():
    got = json.loads(sandbox_settings(HUB, {"AGENTCOLLAB_SANDBOX": "1", "AGENTCOLLAB_SANDBOX_HOSTS": "a.dev, b.dev"},
                                      "linux"))
    box = got["sandbox"]
    assert box["enabled"] and box["failIfUnavailable"] and box["allowUnsandboxedCommands"] is False
    hosts = box["network"]["allowedDomains"]
    assert hosts[0] == "hub.example.com" and {"github.com", "pypi.org", "a.dev", "b.dev"} <= set(hosts)
    assert got["permissions"]["ask"] == ["Bash(git push *)", "Bash(gh *)"]     # these stay with the hub's rules
