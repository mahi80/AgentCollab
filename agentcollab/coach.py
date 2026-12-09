"""The coach: a personal assistant for each consultant, who knows them and what they are working on.

It knows the person from what they told it (their role, industries, clients, goals: asked once, a question at a
time, and changed whenever they say) and from what they did on the hub (their projects, what they asked Consult,
the decks and campaigns that came of it, what is connected). From that it says what to do next, and it does the
work it can by talking: "connect Jira" and it asks for each detail in turn, says where to find it, saves it, tries
it and says what came back.

The conversation is a small state machine kept per person (Flow). A secret is never kept in it: each answer is
saved into its connection (sealed) as soon as it is given. A question nothing here understands goes to the board
(agentq) or, when the hub has a model, to the model with the person's profile and history as context.
"""
from __future__ import annotations

import re
import time

from . import connections as conns

COACHES = {"maya": "Maya", "arjun": "Arjun"}

PROFILE = [   # key, question, quick answers (the person may type their own)
    ("role", "First, what do you do? It helps me suggest the right work.",
     ["Independent consultant", "Small consulting firm", "Freelance developer", "In-house team lead"]),
    ("industries", "Which industries do you work in most?",
     ["Pharma and healthcare", "Banking and finance", "Oil, gas and utilities", "Manufacturing",
      "Retail and consumer", "Technology"]),
    ("work", "What do you mostly deliver to clients?",
     ["Software they run", "Research and decks", "Strategy and advice", "Marketing and content", "A mix"]),
    ("goal", "What would make the next three months a win for you?",
     ["More clients", "Deliver faster", "Bigger projects", "Build my own product"]),
]

HOW = {   # where each secret or address comes from, said when it is asked
    ("github", "token"): "On GitHub: Settings → Developer settings → Fine-grained tokens → Generate. Give it the "
                         "repositories, with Contents, Pull requests and Checks set to read and write.",
    ("jira", "url"): "The address you open Jira at, such as https://yourcompany.atlassian.net.",
    ("jira", "email"): "The email you sign in to Atlassian with.",
    ("jira", "token"): "At id.atlassian.com → Security → API tokens → Create API token. Paste it here: it is kept "
                       "encrypted and never shown again.",
    ("confluence", "url"): "Usually your Jira address with /wiki on the end. Leave it blank to use Jira's.",
    ("slack", "alerts"): "In Slack: Apps → Incoming Webhooks → Add to a channel, then copy the webhook URL.",
    ("teams", "alerts"): "In the Teams channel: ⋯ → Workflows → 'Post to a channel when a webhook request is "
                         "received', then copy its URL.",
    ("linkedin", "token"): "From your LinkedIn developer app (Auth tab → OAuth 2.0 tools): a token with "
                           "w_member_social, or w_organization_social for a company page. It lasts 60 days.",
    ("linkedin", "author"): "urn:li:person:<your id> to post as you, or urn:li:organization:<page id> for a page.",
    ("facebook", "page"): "The Page's ID: on the Page, About → Page transparency, or in Meta Business Suite.",
    ("facebook", "token"): "From the Graph API Explorer: choose your app and the Page, ask for pages_manage_posts, "
                           "then exchange it for a long-lived Page token.",
    ("instagram", "account"): "The Instagram business account ID linked to your Facebook Page (Graph API "
                              "Explorer: <page id>?fields=instagram_business_account).",
    ("instagram", "token"): "The same long-lived Page token as for Facebook, with instagram_content_publish.",
    ("hubspot", "token"): "In HubSpot: Settings → Integrations → Private apps → Create, with CRM read access.",
}
REQUIRED = {"github": ["token"], "jira": ["url", "email", "token"], "confluence": ["token"],
            "slack": ["alerts"], "teams": ["alerts"], "email": ["host", "user", "password"],
            "hubspot": ["token"], "linkedin": ["token", "author"], "facebook": ["token", "page"],
            "instagram": ["token", "account"], "webhooks": []}
NAMES = {"github": ["github", "git hub", "repo access"], "jira": ["jira"], "confluence": ["confluence", "wiki"],
         "slack": ["slack"], "teams": ["teams", "microsoft teams"], "email": ["email", "smtp", "mail"],
         "hubspot": ["hubspot", "crm"], "linkedin": ["linkedin"], "facebook": ["facebook", "fb page"],
         "instagram": ["instagram", "insta"], "webhooks": ["webhook", "webhooks"]}
CANCEL = re.compile(r"^\s*(cancel|stop|never ?mind|forget it|quit|exit)\b", re.I)
MAKE_REPO = re.compile(r"^\s*(make|create|new)( me)?( a)?( new)?( private)?( one| repo| repository)?\s*(for me)?\s*$",
                       re.I)
SKIP = re.compile(r"^\s*(skip|later|leave it|blank|none|-)\s*$", re.I)


def kind_in(text: str) -> str:
    t = " " + " ".join(re.sub(r"[^\w\s.-]", " ", text.lower()).split()) + " "
    for kind, words in NAMES.items():
        if any(f" {w} " in t or t.strip() == w for w in words):
            return kind
    return ""


def wants_connect(text: str) -> str:
    """The connection a person asks to set up, or ''."""
    if re.search(r"\b(connect|link|set ?up|add|hook up|integrate|configure|use)\b", text, re.I):
        return kind_in(text)
    return ""


def fields_to_ask(kind: str, saved: dict) -> list[tuple]:
    """The fields of a connection still to ask, the required ones first, then the rest that are useful."""
    spec = {f[0]: f for f in conns.KINDS[kind]["fields"]}
    need = [spec[n] for n in REQUIRED.get(kind, []) if n in spec and not saved.get(n)]
    return need


def question(kind: str, field: tuple) -> dict:
    name, label, secret, _ = field
    how = HOW.get((kind, name), "")
    return {"say": f"{label}?" + (f"\n{how}" if how else ""), "secret": secret, "field": name,
            "chips": ["Skip", "Cancel"]}


# ---------- what to do next ----------

def next_steps(p: dict) -> list[dict]:
    """What the person should do next, from their history: the most useful first. `p` (made by the hub) holds:
    projects, connected (kinds), needs (per kind: why), waiting (count), drafts (posts to approve), decks (done,
    with no campaign from them), stale (connections soon to expire), profile, allowance (on the platform: a
    sentence when the workspace is 80% or more into its model allowance)."""
    out = []
    if p.get("allowance"):
        out.append({"say": p["allowance"], "do": "usage", "label": "See usage"})
    if p["drafts"]:
        out.append({"say": f"{p['drafts']} post{'s wait' if p['drafts'] > 1 else ' waits'} for your approval.",
                    "do": "posts", "label": "Review the posts"})
    if p["waiting"]:
        out.append({"say": f"{p['waiting']} thing{'s wait' if p['waiting'] > 1 else ' waits'} for your answer.",
                    "do": "needs", "label": "See what waits"})
    for kind, why in p["needs"].items():
        if kind not in p["connected"]:
            out.append({"say": f"Connect {conns.KINDS[kind]['label']}: {why}.", "do": f"connect {kind}",
                        "label": f"Connect {conns.KINDS[kind]['label']}"})
    for kind in p["stale"]:
        out.append({"say": f"Your {conns.KINDS[kind]['label']} token is nearly 60 days old and will stop working "
                           "soon.", "do": f"connect {kind}", "label": f"Renew {conns.KINDS[kind]['label']}"})
    for w in p.get("improving", [])[:1]:
        out.append({"say": f"“{w['title']}” is answered. Next, send the client the data request to set the "
                           "baseline.", "do": f"data request #{w['id']}", "label": "Get the data request"})
        out.append({"say": "Plan the 90-minute baseline workshop with their team.", "do": f"workshop #{w['id']}",
                    "label": "Plan the workshop"})
        out.append({"say": "Turn the answer into a board deck.", "do": f"board deck #{w['id']}",
                    "label": "Make the board deck"})
    for d in p["decks"][:1]:
        out.append({"say": f"Your deck “{d['name']}” is done. Turn it into a LinkedIn series to bring in clients?",
                    "do": f"campaign {d['name']}", "label": "Plan posts from it"})
    if not p["projects"]:
        out.append({"say": "You have no project yet. Start one for your next client.", "do": "new project",
                    "label": "Start a project"})
    if not p["profile"].get("goal"):
        out.append({"say": "Tell me a little about your work so my suggestions fit you.", "do": "profile",
                    "label": "About me"})
    return out[:4]


NAMED = re.compile(r"^\s*(?:my name is|my name's|call me|i am|i'm|this is)\s+([A-Za-z][A-Za-z'-]{0,30})"
                   r"(?:\s+([A-Za-z][A-Za-z'-]{0,30}))?\s*[.!]?\s*$", re.I)


NAMED_AFTER = re.compile(r"^\s*([A-Za-z][A-Za-z'-]{0,30})(?:\s+(?!is\b)([A-Za-z][A-Za-z'-]{0,30}))?\s+(?:is\s+)?my name"
                         r"\s*[.!]?\s*$", re.I)


def name_in(text: str) -> str:
    """The name a person gives ("call me Maahi", "Maahi is my name"), or ''. Only a name: "I'm busy" is not."""
    m = NAMED.match(text) or NAMED_AFTER.match(text)
    if not m or m.group(1).lower() in {"a", "an", "the", "not", "busy", "fine", "good", "ok", "okay", "done",
                                        "here", "back", "new", "working", "looking", "trying", "going", "sure"}:
        return ""
    return " ".join(w[:1].upper() + w[1:] for w in m.groups() if w)


def cut(text: str, n: int) -> str:
    """At most n characters, ended at a word with "…" when shortened: never half a word."""
    text = " ".join((text or "").split())
    if len(text) <= n:
        return text
    head = text[:n - 1]
    head = head[:head.rfind(" ")] if " " in head[n // 2:] else head
    return head.rstrip(" ,;:-–—") + "…"


def greeting(name: str, p: dict, hour: int) -> str:
    when = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    given = (p.get("profile") or {}).get("name") or ""
    first = given.split()[0] if given else name.split()[0].split("@")[0].capitalize() if name else ""
    lines = [f"{when}{', ' + first if first else ''}!"]
    if p["recent"]:
        r = p["recent"][0]
        lines.append(f"Last time you asked about “{r['title']}”" + (" — it's done." if r["done"] else
                                                                    ", and it's still being worked on."))
    steps = next_steps(p)
    lines.append(steps[0]["say"] if steps else "Nothing waits for you. What shall we work on?")
    return " ".join(lines)


def context(name: str, p: dict) -> str:
    """The person, as the model is told about them before it answers."""
    prof = p["profile"]
    name = prof.get("name") or name
    parts = [f"You coach {name}, an independent consultant using Vajra (AgentCollab): agents build software, "
             "research decks and draft social posts for their clients, and people approve what matters.",
             "Their profile: " + ("; ".join(f"{k}: {v}" for k, v in prof.items() if k != "coach") or "not told yet"),
             "Their projects in this workspace: " + (", ".join(p["projects"]) or "none yet"),
             *(["Their other workspaces: " + ", ".join(f"{w['name']} ({w['url']})" for w in p["elsewhere"])]
               if p.get("elsewhere") else []),
             "Connected: " + (", ".join(sorted(p["connected"])) or "nothing"),
             "What they asked recently: " + ("; ".join(r["title"] for r in p["recent"][:5]) or "nothing")]
    return "\n".join(parts) + ("\nCoach them: short, warm, specific to their work and clients, one next step at "
                               "a time. Never ask for a password or token in chat text: say 'connect <tool>' and "
                               "the app asks for it in a safe field.")


def now_hour(offset_minutes: int = 330) -> int:
    return int(((time.time() / 60 + offset_minutes) // 60) % 24)


# ---------- a first project, set up by talking ----------
FIRST = [  # what to settle, in order; "repo" only for software
    ("what", "What shall we do first?", ["Build software", "Research and a deck", "A social media campaign",
                                         "Work out a question"]),
    ("name", "Who is it for? Give the client's or the project's name (one word is enough).", []),
    ("repo", "Which GitHub repository will the code live in? Write it owner/name, as in acme/shop; say 'make one' "
             "and I'll create a new private one on your GitHub; or skip and add it later.", ["Make one", "Skip"]),
    ("ask", "Describe what you need in a sentence or two. I'll work out the rest with you.", []),
]
START = re.compile(r"\b(new project|start a project|first project|start one|create a project|set up a project)\b",
                   re.I)
EXAMPLES = {"Build software": "e.g. A booking web app for clinics, with payments and reminders",
            "Research and a deck": "e.g. Deep research on the GLP-1 market in India, a 10-slide deck for the board",
            "A social media campaign": "e.g. 4 weeks of LinkedIn posts announcing our new service, 3 a week",
            "Work out a question": "e.g. Which market should we enter first, and what would make that wrong?"}


def slug(text: str) -> str:
    """A project name out of what a person typed: lower case, letters, digits and dashes."""
    s_ = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-")
    return s_ if len(s_) >= 2 else ""
