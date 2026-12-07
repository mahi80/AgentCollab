"""What an agent's CLI and a sandbox may see of this machine's environment.

An agent's CLI runs code a model wrote, and a sandbox runs a compose file a model may have written. Neither is a
jail, so neither should be handed the hub's own secrets when the hub and the agents share a machine (one big
server, or a laptop that runs both): the admin token, the database's address and password, sign-in and webhook
secrets, the mail, CRM and alert credentials. Those are left out of every agent's environment. What a CLI needs
(its own API key, PATH, HOME, a proxy) stays.

A compose file can read the environment it is started with (${VAR}), so `docker compose` is started with the same
filtered environment: what the operator set in their own shell for a project (ACCEPT_EULA=Y) still reaches it.

    AGENTCOLLAB_AGENT_ENV_DENY   more names (or prefixes ending in *) to leave out, comma-separated
"""
from __future__ import annotations

import os
import re

# the hub's own settings that are secret, whatever machine the agents run on
HUB_ONLY = re.compile(
    r"^AGENTCOLLAB_(ADMIN_TOKEN|DATABASE_URL|METRICS_TOKEN|WEBHOOK_SECRET|JIRA_WEBHOOK_SECRET|HUBSPOT_TOKEN"
    r"|SMTP_PASSWORD|ALERT_[A-Z_]+|CONNECT_[A-Z_]+|GOOGLE_CLIENT_SECRET|OIDC_CLIENT_SECRET|ATLASSIAN_TOKEN"
    r"|[A-Z_]*_SECRET)$")
def _denied(env) -> list[str]:
    return [x.strip() for x in (env.get("AGENTCOLLAB_AGENT_ENV_DENY") or "").split(",") if x.strip()]


def for_agents(env=None) -> dict:
    """This environment without the hub's secrets, for an agent's CLI or a project's test command."""
    env = dict(os.environ if env is None else env)
    extra = _denied(env)

    def out(name: str) -> bool:
        return bool(HUB_ONLY.match(name)) or any(
            name.startswith(x[:-1]) if x.endswith("*") else name == x for x in extra)
    return {k: v for k, v in env.items() if not out(k)}
