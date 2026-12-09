"""An agent's CLI and a sandbox never see the hub's own secrets, on a machine that runs both."""
from agentcollab import envguard

ENV = {"PATH": "/usr/bin", "HOME": "/home/a", "ANTHROPIC_API_KEY": "sk-ant", "HTTPS_PROXY": "http://proxy:3128",
       "AGENTCOLLAB_ADMIN_TOKEN": "admin", "AGENTCOLLAB_DATABASE_URL": "postgresql://u:p@db/x",
       "AGENTCOLLAB_GOOGLE_CLIENT_SECRET": "g", "AGENTCOLLAB_WEBHOOK_SECRET": "w", "AGENTCOLLAB_SMTP_PASSWORD": "m",
       "AGENTCOLLAB_HUBSPOT_TOKEN": "h", "AGENTCOLLAB_ALERT_SLACK": "https://hooks", "AGENTCOLLAB_URL": "http://hub",
       "AGENTCOLLAB_FALLBACK_MODEL": "qwen", "MY_TEAM_SECRET": "x", "AGENTCOLLAB_AGENT_ENV_DENY": "MY_TEAM_*",
       "DOCKER_HOST": "unix:///var/run/docker.sock"}


def test_an_agent_keeps_what_it_needs_and_none_of_the_hubs_secrets():
    got = envguard.for_agents(ENV)
    for kept in ("PATH", "HOME", "ANTHROPIC_API_KEY", "HTTPS_PROXY", "AGENTCOLLAB_URL", "AGENTCOLLAB_FALLBACK_MODEL"):
        assert kept in got
    for gone in ("AGENTCOLLAB_ADMIN_TOKEN", "AGENTCOLLAB_DATABASE_URL", "AGENTCOLLAB_GOOGLE_CLIENT_SECRET",
                 "AGENTCOLLAB_WEBHOOK_SECRET", "AGENTCOLLAB_SMTP_PASSWORD", "AGENTCOLLAB_HUBSPOT_TOKEN",
                 "AGENTCOLLAB_ALERT_SLACK", "MY_TEAM_SECRET"):
        assert gone not in got, gone


def test_a_worker_hands_its_cli_the_filtered_environment(monkeypatch, agent):
    from agentcollab.worker import Worker
    a = agent("envtest", "custom")
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    w = Worker(client=a, name="envtest", command=["true"])
    env = w._env()
    assert env["AGENTCOLLAB_TOKEN"] == a.token and "AGENTCOLLAB_ADMIN_TOKEN" not in env
    assert env["ANTHROPIC_API_KEY"] == "sk-ant"


def test_credentials_of_any_name_stay_out_and_a_model_clis_own_key_stays():
    env = {**ENV, "GITHUB_TOKEN": "ghp_x", "GH_TOKEN": "ghp_y", "JIRA_TOKEN": "j", "AGENTCOLLAB_GITHUB_APP_KEY": "pem",
           "PGPASSWORD": "pg", "DATABASE_URL": "postgres://u:p@h/d", "AWS_SECRET_ACCESS_KEY": "aws",
           "SLACK_BOT_TOKEN": "xoxb", "NPM_TOKEN": "npm", "OPENAI_API_KEY": "sk-o", "OPENROUTER_API_KEY": "sk-or",
           "ANTHROPIC_AUTH_TOKEN": "gw", "CLAUDE_CODE_OAUTH_TOKEN": "oat", "GEMINI_API_KEY": "g", "LANG": "C.UTF-8"}
    got = envguard.for_agents(env)
    for gone in ("GITHUB_TOKEN", "GH_TOKEN", "JIRA_TOKEN", "AGENTCOLLAB_GITHUB_APP_KEY", "PGPASSWORD", "DATABASE_URL",
                 "AWS_SECRET_ACCESS_KEY", "SLACK_BOT_TOKEN", "NPM_TOKEN"):
        assert gone not in got, gone
    for kept in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_AUTH_TOKEN",
                 "CLAUDE_CODE_OAUTH_TOKEN", "GEMINI_API_KEY", "LANG", "PATH", "AGENTCOLLAB_URL"):
        assert kept in got, kept
    assert "AWS_SECRET_ACCESS_KEY" in envguard.for_agents({**env, "AGENTCOLLAB_AGENT_ENV_ALLOW": "AWS_*"})
