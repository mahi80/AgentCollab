"""Social posts: a campaign's posts, drafted by an agent, approved one by one by a person, posted by the hub.

Nothing is posted without a person's yes. The hub posts an approved post when its time comes, with the
workspace's own connection (Account → Connections):
- LinkedIn:  the Posts API, as the page or the person in AGENTCOLLAB_LINKEDIN_AUTHOR
- Facebook:  the Page's feed (a photo post when there is an image)
- Instagram: a business account's media, then publish (Instagram needs an image)
Afterwards "How did they do" reads the likes, comments and shares each network reports.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import httpx

NETWORKS = {"linkedin": "LinkedIn", "facebook": "Facebook Page", "instagram": "Instagram Business"}
LIMITS = {"linkedin": 3000, "facebook": 63206, "instagram": 2200}
GRAPH = "https://graph.facebook.com/v21.0"
LINKEDIN = "https://api.linkedin.com/rest"
LINKEDIN_VERSION = "202411"
MARK = "- A social media campaign:"         # how a task's scope says it wants this (intake.brief)


class PostError(Exception):
    pass


def wanted(detail: str) -> bool:
    return MARK in (detail or "")


def problems(network: str, text: str, image_url: str) -> list[str]:
    """Why a post cannot go out as it is."""
    out = []
    if network not in NETWORKS:
        out.append(f"no such network: {network}")
        return out
    if not text.strip():
        out.append("it has no text")
    if len(text) > LIMITS[network]:
        out.append(f"{NETWORKS[network]} takes at most {LIMITS[network]} characters; this has {len(text)}")
    if network == "instagram" and not image_url:
        out.append("Instagram needs an image: make a card, upload a picture, or give a public https link")
    if image_url and not image_url.startswith("https://"):
        out.append("the image must be a public https link")
    return out


def ready(network: str, env) -> str:
    """'' when the hub can post there; else what is missing."""
    return "" if all(env.get(k) for k in SETTINGS[network]) else \
        f"connect {NETWORKS[network]} first: your own (Connections → Your accounts) or the workspace's"


SETTINGS = {"linkedin": ("AGENTCOLLAB_LINKEDIN_TOKEN", "AGENTCOLLAB_LINKEDIN_AUTHOR"),
            "facebook": ("AGENTCOLLAB_FACEBOOK_PAGE", "AGENTCOLLAB_FACEBOOK_TOKEN"),
            "instagram": ("AGENTCOLLAB_INSTAGRAM_ACCOUNT", "AGENTCOLLAB_INSTAGRAM_TOKEN")}


def whoami(network: str, values: dict, transport=None) -> tuple[str, dict]:
    """Try an account with what was given, the way posting will use it. Returns what it said, and the fields that
    were left blank and could be found from the token (so a person need not hunt for IDs):
    - LinkedIn: the person's own urn:li:person:… from the token (OpenID userinfo)
    - Facebook: the Page and its Page token, when the token manages exactly one Page
    - Instagram: the business account linked to the Page, when a Page is given instead of an account"""
    token = values.get("token", "")
    if not token:
        raise PostError("give the access token")
    found: dict = {}
    with httpx.Client(timeout=20, transport=transport) as c:
        if network == "linkedin":
            me = _ok(c.get("https://api.linkedin.com/v2/userinfo", headers={"Authorization": f"Bearer {token}"}),
                     "LinkedIn")
            if not values.get("author") and me.get("sub"):
                found["author"] = f"urn:li:person:{me['sub']}"
            author = values.get("author") or found.get("author", "")
            who = me.get("name") or "you"
            return (f"signed in as {who}; posts go out as "
                    + ("your profile" if author.startswith("urn:li:person:") else author or "nobody yet")), found
        if network == "facebook":
            page = values.get("page", "")
            if not page:
                pages = _ok(c.get(f"{GRAPH}/me/accounts", params={"access_token": token}), "Facebook").get("data")
                if not pages:
                    raise PostError("this token manages no Facebook Page: sign in as a Page admin")
                if len(pages) > 1:
                    raise PostError("this token manages several Pages: give the Page ID (" + ", ".join(
                        f"{x.get('name')}: {x.get('id')}" for x in pages[:5]) + ")")
                found = {"page": pages[0]["id"], "token": pages[0].get("access_token") or token}
                page, token = found["page"], found["token"]
            got = _ok(c.get(f"{GRAPH}/{page}", params={"fields": "name", "access_token": token}), "Facebook")
            return f"posts go out on the Page {got.get('name') or page}", found
        account = values.get("account", "")
        if not account:
            raise PostError("give the Instagram business account ID")
        got = _ok(c.get(f"{GRAPH}/{account}", params={"fields": "username", "access_token": token}), "Instagram")
        if not got.get("username"):      # a Page's ID given: its linked business account
            linked = _ok(c.get(f"{GRAPH}/{account}", params={"fields": "instagram_business_account",
                                                             "access_token": token}), "Instagram")
            acc = (linked.get("instagram_business_account") or {}).get("id")
            if not acc:
                raise PostError("that is not an Instagram business account, nor a Page linked to one")
            found["account"] = acc
            got = _ok(c.get(f"{GRAPH}/{acc}", params={"fields": "username", "access_token": token}), "Instagram")
        return f"posts go out as @{got.get('username', '?')} on Instagram", found


def _ok(r: httpx.Response, where: str) -> dict:
    if r.status_code >= 400:
        try:
            why = r.json().get("message") or r.json().get("error", {}).get("message") or r.text
        except ValueError:
            why = r.text
        raise PostError(f"{where} answered {r.status_code}: {str(why)[:300]}")
    try:
        return r.json()
    except ValueError:
        return {}


def publish(post: dict, env, transport=None) -> tuple[str, str]:
    """Post it; (the network's id for it, a link to it)."""
    net, text, image, link = post["network"], post["text"], post["image_url"], post.get("link") or ""
    if why := (problems(net, text, image) or [ready(net, env)])[0]:
        raise PostError(why)
    with httpx.Client(timeout=60, transport=transport) as c:
        if net == "linkedin":
            body = {"author": env["AGENTCOLLAB_LINKEDIN_AUTHOR"], "commentary": text, "visibility": "PUBLIC",
                    "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [],
                                     "thirdPartyDistributionChannels": []},
                    "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False}
            if link:
                body["content"] = {"article": {"source": link, "title": text.split("\n", 1)[0][:200]}}
            r = c.post(f"{LINKEDIN}/posts", json=body, headers={
                "Authorization": f"Bearer {env['AGENTCOLLAB_LINKEDIN_TOKEN']}", "LinkedIn-Version": LINKEDIN_VERSION,
                "X-Restli-Protocol-Version": "2.0.0"})
            _ok(r, "LinkedIn")
            pid = r.headers.get("x-restli-id") or r.headers.get("x-linkedin-id") or ""
            return pid, f"https://www.linkedin.com/feed/update/{pid}/" if pid else ""
        if net == "facebook":
            page, token = env["AGENTCOLLAB_FACEBOOK_PAGE"], env["AGENTCOLLAB_FACEBOOK_TOKEN"]
            if image:
                got = _ok(c.post(f"{GRAPH}/{page}/photos", data={"url": image, "caption": text,
                                                                 "access_token": token}), "Facebook")
                pid = got.get("post_id") or got.get("id") or ""
            else:
                data = {"message": text, "access_token": token, **({"link": link} if link else {})}
                pid = _ok(c.post(f"{GRAPH}/{page}/feed", data=data), "Facebook").get("id") or ""
            return pid, f"https://www.facebook.com/{pid}" if pid else ""
        account, token = env["AGENTCOLLAB_INSTAGRAM_ACCOUNT"], env["AGENTCOLLAB_INSTAGRAM_TOKEN"]
        made = _ok(c.post(f"{GRAPH}/{account}/media", data={"image_url": image, "caption": text,
                                                            "access_token": token}), "Instagram")
        if not made.get("id"):
            raise PostError("Instagram did not take the image")
        for _ in range(10):                 # Instagram fetches the image first; wait until it says it has it
            state = _ok(c.get(f"{GRAPH}/{made['id']}", params={"fields": "status_code", "access_token": token}),
                        "Instagram").get("status_code", "FINISHED")
            if state == "FINISHED":
                break
            if state == "ERROR":
                raise PostError("Instagram could not use the image")
            time.sleep(3)
        pid = _ok(c.post(f"{GRAPH}/{account}/media_publish", data={"creation_id": made["id"],
                                                                   "access_token": token}), "Instagram").get("id", "")
        url = ""
        if pid:
            url = _ok(c.get(f"{GRAPH}/{pid}", params={"fields": "permalink", "access_token": token}),
                      "Instagram").get("permalink", "")
        return pid, url


def metrics(post: dict, env, transport=None) -> dict:
    """Likes, comments and shares as the network reports them now; {} when it does not say."""
    net, pid = post["network"], post["posted_id"]
    if not pid or ready(net, env):
        return {}
    with httpx.Client(timeout=30, transport=transport) as c:
        if net == "facebook":
            got = _ok(c.get(f"{GRAPH}/{pid}", params={
                "fields": "likes.summary(true).limit(0),comments.summary(true).limit(0),shares",
                "access_token": env["AGENTCOLLAB_FACEBOOK_TOKEN"]}), "Facebook")
            return {"likes": got.get("likes", {}).get("summary", {}).get("total_count", 0),
                    "comments": got.get("comments", {}).get("summary", {}).get("total_count", 0),
                    "shares": got.get("shares", {}).get("count", 0)}
        if net == "instagram":
            got = _ok(c.get(f"{GRAPH}/{pid}", params={"fields": "like_count,comments_count",
                                                      "access_token": env["AGENTCOLLAB_INSTAGRAM_TOKEN"]}),
                      "Instagram")
            return {"likes": got.get("like_count", 0), "comments": got.get("comments_count", 0)}
        got = _ok(c.get(f"{LINKEDIN}/socialActions/{quote(pid, safe='')}", headers={
            "Authorization": f"Bearer {env['AGENTCOLLAB_LINKEDIN_TOKEN']}", "LinkedIn-Version": LINKEDIN_VERSION}),
            "LinkedIn")
        return {"likes": (got.get("likesSummary") or {}).get("totalLikes", 0),
                "comments": (got.get("commentsSummary") or {}).get("aggregatedTotalComments", 0)}


# ---------- the campaign: what an agent is asked, and what comes back ----------

def scope_of(detail: str) -> dict:
    part = (detail or "").split(MARK, 1)[-1].split("\n- ", 1)[0]
    got = {}
    for line in part.splitlines():
        line = line.strip(" -")
        for key, ask in (("networks", "Where?"), ("goal", "What is it for?"), ("cadence", "How often?")):
            if line.startswith(ask):
                got[key] = line[len(ask):].strip()
    names = {v: k for k, v in NETWORKS.items()}
    nets = [names[n.strip()] for n in (got.get("networks") or "LinkedIn").split(",") if n.strip() in names]
    count = {"One post": 1, "A launch week (5 posts)": 5, "3 a week for 4 weeks": 12}.get(got.get("cadence", ""), 12)
    return {"networks": nets or ["linkedin"], "goal": got.get("goal") or "Be known (awareness)", "posts": count}


def rules(scope: dict, start: datetime) -> str:
    nets = ", ".join(scope["networks"])
    return f"""You plan and draft a social media campaign. Goal: {scope['goal'].lower()}. Networks: {nets}.
About {scope['posts']} posts per network, the first on {start:%Y-%m-%d}, spread at the times its audience reads
(LinkedIn: weekday mornings; Facebook and Instagram: evenings), India time unless the request says otherwise.

Draft each post in full, in the voice of the business, for that network: LinkedIn a short insight with a line break
every sentence or two and at most three hashtags; Facebook conversational; Instagram a caption that works with an
image, hashtags at the end. Facts only from the request and the project's documents; no invented numbers, quotes
or customers. A person will read and approve every post before anything is posted.

Reply with ONLY a JSON object:
{{"plan": "the campaign in a few lines: the themes and why",
  "posts": [{{"network": "linkedin", "at": "2026-12-14T09:30:00+05:30", "theme": "...", "text": "...",
             "image": "what the image should show (Instagram needs one)", "link": ""}}]}}"""


def drafts(reply: str, scope: dict, now: float) -> tuple[str, list[dict]]:
    """The plan and the posts out of an agent's reply: only the networks asked for, times in the future."""
    m = re.search(r"\{.*\}", reply or "", re.S)
    try:
        got = json.loads(m.group(0)) if m else {}
    except ValueError:
        got = {}
    out = []
    for p in got.get("posts") or []:
        if not isinstance(p, dict):
            continue
        net = str(p.get("network") or "").lower().split()[0] if p.get("network") else ""
        net = {"fb": "facebook", "ig": "instagram", "insta": "instagram"}.get(net, net)
        text = str(p.get("text") or "").strip()
        if net not in scope["networks"] or not text:
            continue
        try:
            at = datetime.fromisoformat(str(p.get("at"))).timestamp()
        except (TypeError, ValueError):
            at = 0
        if at < now:
            at = now + 86400 * (1 + len(out))
        image = str(p.get("image") or "").strip()
        out.append({"network": net, "at": at, "text": text[:LIMITS[net]], "theme": str(p.get("theme") or "")[:200],
                    "image_note": "" if image.startswith("https://") else image[:300],
                    "image_url": image if image.startswith("https://") else "",
                    "link": str(p.get("link") or "") if str(p.get("link") or "").startswith("https://") else ""})
    return str(got.get("plan") or "").strip()[:4000], out[:200]


def on_hub(cfg: dict, question: str, scope: dict, transport=None) -> str:
    """The campaign drafted on the hub's own model: its reply, read by drafts()."""
    headers = {"Authorization": f"Bearer {cfg['key']}"} if cfg.get("key") else {}
    with httpx.Client(timeout=300, headers=headers, transport=transport) as c:
        r = c.post(cfg["url"] + "/chat/completions", json={
            "model": cfg.get("model"), "max_tokens": 8000, "temperature": 0.7,
            "messages": [{"role": "system", "content": rules(scope, first_day())},
                         {"role": "user", "content": question[:6000]}]})
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:400]}")
        return r.json()["choices"][0]["message"]["content"] or ""


def first_day(now: float | None = None) -> datetime:
    ist = timezone(timedelta(hours=5, minutes=30))
    return datetime.fromtimestamp((now or time.time()) + 86400, ist)
