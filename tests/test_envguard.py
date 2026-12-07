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
