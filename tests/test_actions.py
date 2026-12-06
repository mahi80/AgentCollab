"""Agents act outside code (email, Slack, the CRM, a Zapier or n8n flow) only after a lead or an admin saw exactly
what would be sent; the hub does it with keys the agent never holds."""
import json

import pytest

from agentcollab.connectors import Connectors
from agentcollab.sdk import Client, HubError


def test_an_email_waits_for_a_lead_and_is_sent_word_for_word(hub, hub_app, admin, agent):
    mails, posts = [], []
    hub_app.state.connectors = Connectors(
        smtp={"host": "smtp.example.com", "from": "team@acme.com"}, slack="https://hooks.slack.example/X",
        hubspot="pat-na1-secret", hooks={"linkedin": "https://hooks.zapier.example/li"},
        mail=mails.append, post=lambda url, body, headers: posts.append((url, body, headers)) or (201, '{"id": "77"}'))
    writer = agent("acme-writer", "custom", ["role:marketing"])
    assert writer.connectors() == {"email": True, "slack": True, "hubspot": True, "webhooks": ["linkedin"]}
    with pytest.raises(HubError, match="one to 50 addresses"):
        writer.take_action("general", "email", {"to": ["not an address"], "subject": "x", "body": "y"})
    asked = writer.take_action("general", "email", {"to": ["ceo@client.com"], "subject": "Q3 launch plan",
                                                    "body": "Dear Priya,\n\nThe plan is attached."})
    assert asked["kind"] == "action" and asked["action"] == "Send an email to ceo@client.com: “Q3 launch plan”"
    assert "Dear Priya" in asked["detail"] and mails == []                        # nothing sent before a yes
    dev = Client(hub, admin.register("dev", kind="human", access="developer")["token"])
    with pytest.raises(HubError, match="403"):
        dev.decide(asked["id"], True)                                            # a lead or an admin decides
    admin.decide(asked["id"], True)
    assert mails[0]["To"] == "ceo@client.com" and mails[0]["Subject"] == "Q3 launch plan"
    assert "The plan is attached." in mails[0].get_content()
    assert writer.approval(asked["id"])["options"] == ["done: sent to 1 address"]
    # the CRM: the token goes from the hub, never through the agent
    crm = writer.take_action("general", "hubspot", {"object": "contacts", "properties": {"email": "lead@x.com"}})
    admin.decide(crm["id"], True)
    url, body, headers = posts[-1]
    assert url.endswith("/crm/v3/objects/contacts") and body == {"properties": {"email": "lead@x.com"}}
    assert headers["Authorization"] == "Bearer pat-na1-secret" and "pat-na1" not in json.dumps(crm)
    assert writer.approval(crm["id"])["options"] == ["done: added to HubSpot (id 77)"]
    # a named web address (a Zapier flow that posts on LinkedIn); a rejected action does nothing
    li = writer.take_action("general", "webhook", {"name": "LinkedIn", "summary": "Launch post",
                                                   "payload": {"text": "We launched!"}})
    assert li["action"] == "Send to linkedin: Launch post"
    admin.decide(li["id"], False, "not this week")
    assert len(posts) == 1
    with pytest.raises(HubError, match="no web address named 'buffer'"):
        writer.take_action("general", "webhook", {"name": "buffer", "payload": {}})
    said = [m["text"] for m in admin.messages("general")]
    assert any(t.startswith("✅ Action #") and "sent to 1 address" in t for t in said)


def test_what_the_other_side_refuses_is_said_and_nothing_is_set_up_by_default(hub, hub_app, admin, agent):
    assert admin.connectors() == {"email": False, "slack": False, "hubspot": False, "webhooks": []}
    with pytest.raises(HubError, match="Slack posting is not set up"):
        agent("w", "custom").take_action("general", "slack", {"text": "hi"})
    hub_app.state.connectors = Connectors(slack="https://hooks.slack.example/X", post=lambda *a: (404, "no_service"))
    a = agent("w2", "custom").take_action("general", "slack", {"text": "hi"})
    admin.decide(a["id"], True)
    assert admin.approval(a["id"])["options"] == ["failed: refused (404)"]
    assert Connectors.from_env({"AGENTCOLLAB_CONNECT_WEBHOOKS": "a=https://x.example/1, b=http://no, =https://y"}
                               ).hooks == {"a": "https://x.example/1"}
