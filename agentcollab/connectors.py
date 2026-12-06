"""What agents may do outside code: send an email, post to Slack, update the CRM, call a web address (a Zapier or
n8n flow that posts on LinkedIn, books a meeting, adds a row). Every action waits for a person first.

An agent asks (`take_action`, or POST /api/actions); a lead or an admin sees exactly what would be sent, word for
word, and approves or rejects it; only then the hub does it, with credentials only the hub holds. An agent never
sees a mail password, a CRM token or a webhook address.

    AGENTCOLLAB_SMTP_HOST, _PORT, _USER, _PASSWORD, _FROM   email (the same server as alerts)
    AGENTCOLLAB_CONNECT_SLACK       a Slack incoming webhook: where agents' posts go
    AGENTCOLLAB_HUBSPOT_TOKEN       a HubSpot private app token (CRM: contacts, companies, deals, notes)
    AGENTCOLLAB_CONNECT_WEBHOOKS    named web addresses: "linkedin=https://hooks.zapier.com/..., sheet=https://..."
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

from .alerts import Alerter

HUBSPOT = "https://api.hubapi.com/crm/v3/objects/"
OBJECTS = ("contacts", "companies", "deals", "notes", "tasks")
ADDRESS = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


class ActionError(ValueError):
    """What an action asked for that cannot be done as asked, in words for the agent."""


@dataclass
class Connectors:
    smtp: dict = field(default_factory=dict)
    slack: str = ""
    hubspot: str = ""
    hooks: dict = field(default_factory=dict)
    post: Callable | None = None        # (url, json, headers) -> (status, body); tests replace it
    mail: Callable | None = None        # (EmailMessage) -> None; tests replace it

    @classmethod
    def from_env(cls, env=None) -> Connectors:
        env = os.environ if env is None else env
        hooks = {}
        for part in (env.get("AGENTCOLLAB_CONNECT_WEBHOOKS") or "").split(","):
            name, _, url = part.strip().partition("=")
            if name.strip() and url.strip().startswith("https://"):
                hooks[name.strip().lower()] = url.strip()
        return cls(smtp={k: env.get(f"AGENTCOLLAB_SMTP_{k.upper()}", "") for k in
                         ("host", "port", "user", "password", "from")},
                   slack=env.get("AGENTCOLLAB_CONNECT_SLACK", "").strip(),
                   hubspot=env.get("AGENTCOLLAB_HUBSPOT_TOKEN", "").strip(), hooks=hooks)

    def available(self) -> dict:
        """What agents may ask to do here, never with an address or a key."""
        return {"email": bool(self.smtp.get("host")), "slack": bool(self.slack), "hubspot": bool(self.hubspot),
                "webhooks": sorted(self.hooks)}

    # ---------- what is asked, in words a person approves ----------
    def check(self, kind: str, p: dict) -> tuple[str, str]:
        """(one line, the whole of what would be sent) for an action; ActionError when it cannot be done."""
        if kind == "email":
            if not self.smtp.get("host"):
                raise ActionError("email is not set up on this hub (AGENTCOLLAB_SMTP_HOST)")
            to = [str(x).strip() for x in (p.get("to") or []) if str(x).strip()]
            if not to or len(to) > 50 or not all(ADDRESS.match(x) for x in to):
                raise ActionError("email needs 'to': one to 50 addresses")
            subject, body = str(p.get("subject") or "").strip(), str(p.get("body") or "").strip()
            if not subject or not body:
                raise ActionError("email needs a 'subject' and a 'body'")
            line = f"Send an email to {', '.join(to[:3])}{f' and {len(to) - 3} more' if len(to) > 3 else ''}: " \
                   f"“{subject[:120]}”"
            return line, f"To: {', '.join(to)}\nSubject: {subject}\n\n{body}"
        if kind == "slack":
            if not self.slack:
                raise ActionError("Slack posting is not set up on this hub (AGENTCOLLAB_CONNECT_SLACK)")
            text = str(p.get("text") or "").strip()
            if not text:
                raise ActionError("a Slack post needs 'text'")
            return f"Post in Slack: “{text[:120]}”", text
        if kind == "hubspot":
            if not self.hubspot:
                raise ActionError("the CRM is not set up on this hub (AGENTCOLLAB_HUBSPOT_TOKEN)")
            obj, props = str(p.get("object") or ""), p.get("properties")
            if obj not in OBJECTS or not isinstance(props, dict) or not props:
                raise ActionError(f"a HubSpot action needs 'object' ({', '.join(OBJECTS)}) and 'properties'")
            what = props.get("email") or props.get("name") or props.get("dealname") or props.get("hs_note_body", "")
            return (f"Add a HubSpot {obj[:-1]}: {str(what)[:100]}",
                    json.dumps({"object": obj, "properties": props}, indent=2, ensure_ascii=False))
        if kind == "webhook":
            name = str(p.get("name") or "").lower()
            if name not in self.hooks:
                there = ", ".join(sorted(self.hooks)) or "none"
                raise ActionError(f"no web address named {name!r} here; there are: {there}")
            payload = p.get("payload")
            if not isinstance(payload, dict):
                raise ActionError("a webhook action needs a 'payload' object")
            return (f"Send to {name}: {str(p.get('summary') or json.dumps(payload, ensure_ascii=False))[:120]}",
                    json.dumps(payload, indent=2, ensure_ascii=False))
        raise ActionError("an action is email, slack, hubspot or webhook")

    # ---------- doing it, once a person said yes ----------
    def _post(self, url: str, body: dict, headers: dict | None = None) -> tuple[int, str]:
        if self.post:
            return self.post(url, body, headers or {})
        r = httpx.post(url, json=body, headers=headers or {}, timeout=20)
        return r.status_code, r.text[:500]

    def run(self, kind: str, p: dict) -> str:
        """Do the action. What happened, in words; ActionError when the other side refused it."""
        self.check(kind, p)
        try:
            if kind == "email":
                Alerter(smtp=self.smtp, mail=self.mail)._mail(  # noqa: SLF001 - the one mail sender of the hub
                    [str(x).strip() for x in p["to"]], str(p["subject"]).strip(), str(p["body"]).strip())
                return f"sent to {len(p['to'])} address{'es' if len(p['to']) > 1 else ''}"
            if kind == "slack":
                status, _ = self._post(self.slack, {"text": str(p["text"])})
            elif kind == "hubspot":
                status, said = self._post(HUBSPOT + p["object"], {"properties": p["properties"]},
                                          {"Authorization": f"Bearer {self.hubspot}"})
                if status < 300:
                    made = json.loads(said or "{}").get("id") if said.startswith("{") else None
                    return f"added to HubSpot{f' (id {made})' if made else ''}"
            else:
                status, _ = self._post(self.hooks[str(p["name"]).lower()], p["payload"])
        except (httpx.HTTPError, OSError) as e:
            raise ActionError(f"could not be done: {type(e).__name__}") from e
        if status >= 300:
            raise ActionError(f"refused ({status})")
        return "done"
