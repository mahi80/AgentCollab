"""Telling people outside the hub that something waits for them: Slack, Microsoft Teams and email.

A person who is not looking at the app holds up the agents. So what waits for a person (an approval, an agent's
question, a permission request the forward deployed engineer could not answer) and work that is stuck are sent
out, once each, after it has waited a short while (so what somebody answers on screen is never sent):

    AGENTCOLLAB_ALERT_SLACK   a Slack incoming webhook URL
    AGENTCOLLAB_ALERT_TEAMS   a Microsoft Teams workflow webhook URL ("When a Teams webhook request is received")
    AGENTCOLLAB_ALERT_EMAIL   addresses, comma-separated; `deciders` sends each item to the people who may answer it
    AGENTCOLLAB_SMTP_HOST, _PORT (587; 465 is TLS from the start), _USER, _PASSWORD, _FROM   the mail server
    AGENTCOLLAB_ALERT_AFTER   seconds an item waits before it is sent (60)

The URLs are secrets: they are never logged, shown or returned, only whether each channel is set.
"""
from __future__ import annotations

import os
import smtplib
import ssl
from collections.abc import Callable
from dataclasses import dataclass, field
from email.message import EmailMessage

import httpx


@dataclass
class Item:
    ref: str            # what it is, once: approval:12, stuck:7
    room: str
    line: str           # one plain line
    who: str            # who may answer it, in words
    link: str
    emails: list = field(default_factory=list)      # the people who may answer it, for `deciders`


@dataclass
class Alerter:
    slack: str = ""
    teams: str = ""
    emails: list = field(default_factory=list)
    smtp: dict = field(default_factory=dict)
    after: float = 60.0
    post: Callable | None = None        # (url, json) -> status; tests replace it
    mail: Callable | None = None        # (EmailMessage) -> None; tests replace it
    last: dict = field(default_factory=dict)        # each channel's last outcome, in words

    @classmethod
    def from_env(cls, env=None) -> Alerter:
        env = os.environ if env is None else env
        return cls(slack=env.get("AGENTCOLLAB_ALERT_SLACK", "").strip(),
                   teams=env.get("AGENTCOLLAB_ALERT_TEAMS", "").strip(),
                   emails=[e.strip() for e in env.get("AGENTCOLLAB_ALERT_EMAIL", "").split(",") if e.strip()],
                   smtp={k: env.get(f"AGENTCOLLAB_SMTP_{k.upper()}", "") for k in
                         ("host", "port", "user", "password", "from")},
                   after=float(env.get("AGENTCOLLAB_ALERT_AFTER", "60") or 60))

    @property
    def channels(self) -> dict:
        """Which channels are set, never their addresses."""
        return {"slack": bool(self.slack), "teams": bool(self.teams),
                "email": bool(self.emails and self.smtp.get("host"))}

    @property
    def on(self) -> bool:
        return any(self.channels.values())

    # ---------- the words ----------
    @staticmethod
    def text(items: list[Item]) -> str:
        head = (f"🔔 {len(items)} things wait for a person on AgentCollab" if len(items) > 1
                else "🔔 Something waits for a person on AgentCollab")
        lines = [f"• #{i.room}: {i.line} ({i.who}) {i.link}".rstrip() for i in items[:15]]
        more = [f"…and {len(items) - 15} more"] if len(items) > 15 else []
        return "\n".join([head, *lines, *more])

    @staticmethod
    def teams_card(items: list[Item]) -> dict:
        body = [{"type": "TextBlock", "weight": "Bolder", "size": "Medium", "wrap": True,
                 "text": Alerter.text(items).splitlines()[0]}]
        body += [{"type": "TextBlock", "wrap": True, "spacing": "Small",
                  "text": f"**#{i.room}**: {i.line} ({i.who})" + (f" [Open]({i.link})" if i.link else "")}
                 for i in items[:15]]
        card = {"type": "AdaptiveCard", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                "version": "1.4", "body": body}
        if items[0].link:
            card["actions"] = [{"type": "Action.OpenUrl", "title": "Open AgentCollab", "url": items[0].link}]
        return {"type": "message", "attachments": [
            {"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}

    # ---------- sending ----------
    def _post(self, url: str, body: dict) -> int:
        if self.post:
            return self.post(url, body)
        return httpx.post(url, json=body, timeout=15).status_code

    def _mail(self, to: list[str], subject: str, text: str) -> None:
        msg = EmailMessage()
        msg["From"] = self.smtp.get("from") or self.smtp.get("user") or "agentcollab@localhost"
        msg["To"] = ", ".join(to)
        msg["Subject"] = subject
        msg.set_content(text)
        if self.mail:
            self.mail(msg)
            return
        port = int(self.smtp.get("port") or 587)
        context = ssl.create_default_context()
        if port == 465:
            server = smtplib.SMTP_SSL(self.smtp["host"], port, context=context, timeout=20)
        else:
            server = smtplib.SMTP(self.smtp["host"], port, timeout=20)
            server.starttls(context=context)
        with server:
            if self.smtp.get("user"):
                server.login(self.smtp["user"], self.smtp.get("password") or "")
            server.send_message(msg)

    def send(self, items: list[Item]) -> dict:
        """Send these items on every channel set. What happened on each, in words (no address, no secret)."""
        out: dict = {}
        if not items:
            return out
        if self.slack:
            out["slack"] = self._try(lambda: self._post(self.slack, {"text": self.text(items)}))
        if self.teams:
            out["teams"] = self._try(lambda: self._post(self.teams, self.teams_card(items)))
        if self.channels["email"]:
            fixed = [e for e in self.emails if e.lower() != "deciders"]
            to_all = {e: list(items) for e in fixed}
            if any(e.lower() == "deciders" for e in self.emails):
                for i in items:
                    for e in i.emails:
                        to_all.setdefault(e, []).append(i)
            sent = []
            for who, theirs in to_all.items():
                subject = (f"AgentCollab: {theirs[0].line[:80]}" if len(theirs) == 1
                           else f"AgentCollab: {len(theirs)} things wait for you")
                sent.append(self._try(lambda w=who, t=theirs, s=subject: self._mail([w], s, self.text(t)) or 200))
            out["email"] = "sent" if sent and all(s == "sent" for s in sent) else (
                next((s for s in sent if s != "sent"), "nobody to send to"))
        self.last = out
        return out

    def email(self, to: list[str], subject: str, text: str) -> str:
        """One message by email to these addresses, if mail is set up: what happened, in words."""
        if not to or not (self.smtp.get("host") or self.mail):
            return "not set up"
        return self._try(lambda: self._mail(to, subject, text) or 200)

    @staticmethod
    def _try(call: Callable) -> str:
        try:
            status = call()
        except (httpx.HTTPError, OSError, smtplib.SMTPException) as e:
            return f"failed: {type(e).__name__}"
        return "sent" if isinstance(status, int) and status < 300 else f"failed: {status}"
