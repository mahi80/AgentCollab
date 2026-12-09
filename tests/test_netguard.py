"""The hub calls only addresses outside its own network, whatever a person gives it."""
import pytest

from agentcollab import netguard


@pytest.mark.parametrize("url", [
    "https://127.0.0.1/hook", "https://10.0.0.5/x", "https://192.168.1.2/x", "https://172.16.0.1/x",
    "https://169.254.169.254/latest/meta-data/", "https://[::1]/x", "https://[fc00::1]/x", "https://0.0.0.0/x",
    "https://[::ffff:10.0.0.1]/x", "https://localhost/x", "https://db.internal/x", "https://printer.local/x",
    "http://8.8.8.8/x", "ftp://8.8.8.8/x", "not a url"])
def test_an_address_inside_the_hubs_network_is_refused(url):
    assert netguard.refused(url)


def test_a_public_https_address_is_allowed():
    assert netguard.refused("https://8.8.8.8/webhook") is None
    assert netguard.refused("https://[2001:4860:4860::8888]/x") is None


def test_a_name_that_resolves_inside_is_refused(monkeypatch):
    monkeypatch.setattr(netguard.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("10.1.2.3", 443))])
    assert netguard.refused("https://looks-public.example.com/x")
    monkeypatch.setattr(netguard.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))])
    assert netguard.refused("https://looks-public.example.com/x") is None


def test_a_hub_of_your_own_may_allow_this_machine():
    assert netguard.refused("http://localhost:5678/webhook", allow_private=True) is None
    assert netguard.refused("https://10.0.0.5/x", allow_private=True) is None
    assert netguard.refused("http://10.0.0.5/x", allow_private=True)            # plain http only to this machine


def test_the_hub_refuses_a_web_address_agent_inside_its_network(admin):
    admin.create_workspace("acme", "mahi80/acme")
    admin.register("n8n", "custom", ["role:marketing"], workspaces=["acme"])
    for url in ("https://127.0.0.1/hook", "https://169.254.169.254/latest/meta-data/"):
        with pytest.raises(Exception, match="does not call that address"):
            admin.set_hook("n8n", url)
    with pytest.raises(Exception, match="does not call that address"):
        admin._call("PUT", "/api/agents/n8n/a2a", json={"card_url": "https://10.0.0.8/card.json"})
