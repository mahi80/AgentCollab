"""What an agent's CLI and a sandbox may see of this machine's environment.

An agent's CLI runs code a model wrote, and a sandbox runs a compose file a model may have written. Neither is a
jail, so neither should be handed the hub's own secrets when the hub and the agents share a machine (one big
server, or a laptop that runs both): the admin token, the database's address and password, sign-in and webhook
secrets, the mail, CRM and alert credentials. Those are left out of every agent's environment. What a CLI needs
(its own API key, PATH, HOME, a proxy) stays.

A compose file can read the environment it is started with (${VAR}), so `docker compose` is started with the same
filtered environment: what the operator set in their own shell for a project (ACCEPT_EULA=Y) still reaches it.

Beyond the hub's own settings, anything that looks like a credential is left out too (a name ending in _TOKEN,
_KEY, _SECRET, _PASSWORD or _CREDENTIALS, PGPASSWORD, a database URL): GITHUB_TOKEN, GH_TOKEN, JIRA_TOKEN, a cloud
key. The one kind kept is a model CLI's own (ANTHROPIC_API_KEY, OPENAI_API_KEY, CLAUDE_CODE_OAUTH_TOKEN...),
which it cannot work without.

    AGENTCOLLAB_AGENT_ENV_DENY   more names (or prefixes ending in *) to leave out, comma-separated
    AGENTCOLLAB_AGENT_ENV_ALLOW  names (or prefixes ending in *) to pass on even so, e.g. AWS_* for Bedrock
"""
from __future__ import annotations

import os
import re

# the hub's own settings that are secret, whatever machine the agents run on
HUB_ONLY = re.compile(
    r"^AGENTCOLLAB_(ADMIN_TOKEN|DATABASE_URL|METRICS_TOKEN|WEBHOOK_SECRET|JIRA_WEBHOOK_SECRET|HUBSPOT_TOKEN"
    r"|SMTP_PASSWORD|ALERT_[A-Z_]+|CONNECT_[A-Z_]+|GOOGLE_CLIENT_SECRET|OIDC_CLIENT_SECRET|ATLASSIAN_TOKEN"
    r"|[A-Z_]*_SECRET)$")
# anything named like a credential, whoever set it
CREDENTIAL = re.compile(r"(^|_)(TOKEN|KEY|SECRET|PASSWORD|PASSWD|PASSPHRASE|CREDENTIALS?|PAT)$"
                        r"|^PGPASSWORD$|(^|_)DATABASE_URL$|^GIT_ASKPASS$|^SSH_PRIVATE_KEY")
# a model CLI's own key, which it needs: the provider's API key or sign-in token
MODEL_KEY = re.compile(r"^(ANTHROPIC|OPENAI|OPENROUTER|GEMINI|GOOGLE_GENAI|DASHSCOPE|QWEN|DEEPSEEK|MISTRAL|GROQ|XAI"
                       r"|MOONSHOT|NOUS|HERMES)_[A-Z0-9_]*(API_KEY|AUTH_TOKEN|KEY)$"
                       r"|^CLAUDE_CODE_OAUTH_TOKEN$|^GOOGLE_API_KEY$")


def _names(env, setting: str) -> list[str]:
    return [x.strip() for x in (env.get(setting) or "").split(",") if x.strip()]


def _listed(name: str, names: list[str]) -> bool:
    return any(name.startswith(x[:-1]) if x.endswith("*") else name == x for x in names)


# each model CLI's own keys: only those of the CLI that runs stay (another provider's key is someone else's)
CLI_KEYS = {"claude": ("ANTHROPIC_", "CLAUDE_CODE_OAUTH_TOKEN"), "codex": ("OPENAI_",),
            "qwen": ("OPENAI_", "DASHSCOPE_", "QWEN_", "OPENROUTER_"), "gemini": ("GEMINI_", "GOOGLE_"),
            "opencode": ("OPENROUTER_", "OPENAI_", "ANTHROPIC_"), "hermes": ("NOUS_", "HERMES_", "OPENROUTER_")}


def for_agents(env=None, cli: str = "") -> dict:
    """This environment without the hub's secrets or anyone's credentials, for an agent's CLI or a project's test
    command; a model CLI's own key stays: only that CLI's, when `cli` names it."""
    env = dict(os.environ if env is None else env)
    own = CLI_KEYS.get(cli.lower())
    deny, allow = _names(env, "AGENTCOLLAB_AGENT_ENV_DENY"), _names(env, "AGENTCOLLAB_AGENT_ENV_ALLOW")

    def out(name: str) -> bool:
        if HUB_ONLY.match(name) or _listed(name, deny):
            return True
        if _listed(name, allow):
            return False
        if MODEL_KEY.match(name):
            return own is not None and not name.startswith(own)
        return bool(CREDENTIAL.search(name))
    return {k: v for k, v in env.items() if not out(k)}
