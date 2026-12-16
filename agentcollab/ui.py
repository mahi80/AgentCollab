"""The hub's web side: the sign-in page, and the JSON the web app (web/, built into static/app, served at /app)
reads and writes under /app/data, with its live updates on /app/events. Also the frame diagrams are drawn in
(/ui/diagram-frame) and the assistant's answers (/ui/q/ask).

Reads come straight from the store; every action goes through the JSON API (in-process), so the app follows
exactly the same rules as agents and the CLI. Auth: the person's token in an HttpOnly SameSite=Strict cookie;
the app's writes also carry its own header (X-AgentCollab: app).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from jinja2 import Environment, FileSystemLoader, pass_context
from markupsafe import Markup, escape

from . import __version__, agentq, consult, flowmap, intake, plainly
from .people import ACCESS, decides, is_admin, who_decides
from .policy import merged_policy
from .signin import CALLBACK, SSO_CALLBACK, NotListed, SignInError

COOKIE = "ac_token"
SIGNIN_COOKIE = "ac_signin"     # what a sign-in remembers while the browser is away at Google
# The board: its columns, which column a task's status puts it in, and how many tasks a column shows.
BOARD = (("todo", "To do"), ("doing", "In progress"), ("review", "In review"), ("blocked", "Blocked"),
         ("done", "Done"))
LANE = {"open": "todo", "claimed": "doing", "mr_review": "review", "review": "review",
        "changes_requested": "review", "approved": "review", "blocked": "blocked", "failed": "blocked",
        "done": "done", "merged": "done", "dropped": "done"}
KIND_WORDS = {"question": "❓ Question", "merge": "🔀 Merge", "plan": "🗺️ Plan", "change": "✏️ Change request",
              "stage": "🚦 Stage gate",
              "policy": "⚠️ Policy", "artifact": "📄 Document", "generic": "🛂 Approval",
              "permission": "🔐 Permission", "team": "👥 Team", "action": "🧩 Action"}
RUNTIMES = ["claude-code", "claude-desktop", "claude-code-ide", "codex-cli", "codex-app", "codex-ide", "qwen-code",
            "qoder", "qoder-cli", "gemini-cli", "copilot-cli", "cursor", "opencode", "hermes", "claude-reasoning",
            "custom"]


# A face for everybody: an emoji for the role, on the tint of the kind of work it is. Colour says who, so the
# same agent looks the same in the list, on its task and in the chat.
FACES = {"architect": ("🏛️", "violet"), "ml": ("🧠", "violet"), "writer": ("✍️", "violet"),
         "backend": ("⚙️", "green"), "dba": ("🗄️", "green"), "data": ("📊", "green"),
         "frontend": ("🎨", "blue"), "mobile": ("📱", "blue"), "ux": ("✏️", "blue"), "cloud": ("☁️", "blue"),
         "network": ("🌐", "blue"), "qa": ("🧪", "peach"), "perf": ("⏱️", "peach"), "devops": ("🚀", "peach"),
         "reviewer": ("🔎", "pink"), "secops": ("🛡️", "pink"), "iam": ("🪪", "pink")}
# an agent that names no role, by what it says it can do
ABLE = {"review": FACES["reviewer"], "plan": FACES["architect"], "orchestrate": FACES["architect"],
        "code": FACES["backend"], "test": FACES["qa"]}
PERSON, NOBODY = ("🙂", "sun"), ("🤖", "plain")


def ago(t: float | None) -> str:
    if not t:
        return ""
    s = time.time() - t
    if s < 60:
        return "now"
    if s < 3600:
        return f"{int(s // 60)}m"
    if s < 86400:
        return f"{int(s // 3600)}h"
    return time.strftime("%Y-%m-%d", time.localtime(t))


def since(t: float | None) -> str:
    """How long ago, in words: for a line that says when somebody asked or last spoke."""
    if not t:
        return ""
    s = time.time() - t
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{int(s // 60)} min ago"
    if s < 86400:
        return f"{int(s // 3600)} h ago"
    if s < 14 * 86400:
        days = int(s // 86400)
        return f"{days} day{'s' if days > 1 else ''} ago"
    return time.strftime("%Y-%m-%d", time.localtime(t))


def face_of(who: dict | str | None) -> tuple[str, str]:
    """The emoji and the tint for an agent, a person, or a bare "role:backend"."""
    if isinstance(who, str):
        return FACES.get(who.removeprefix("role:").split()[0] if who.strip() else "", NOBODY)
    if not who:
        return NOBODY
    if who.get("kind") == "human":
        return PERSON
    can = list(who.get("capabilities") or [])
    roles = list(who.get("roles") or []) + [c.removeprefix("role:") for c in can if c.startswith("role:")]
    return next((FACES[r] for r in roles if r in FACES), next((ABLE[c] for c in can if c in ABLE), NOBODY))


def lanes(tasks: list[dict]) -> dict[str, list[dict]]:
    """Tasks by board column. A review is a step of the task it reviews, and that one is already 'In review'."""
    out: dict[str, list[dict]] = {key: [] for key, _ in BOARD}
    for t in tasks:
        if t["kind"] != "review":
            out[LANE.get(t["status"], "todo")].append(t)
    out["done"].sort(key=lambda t: t["updated_at"], reverse=True)       # the latest finished first
    out["todo"].sort(key=lambda t: (t.get("priority") is None, t.get("priority") or 0, t["id"]))   # as agents take them
    return out


def move(t: dict, to: str) -> tuple[str, str] | str:
    """What dragging a card to another column does: (action, reason), or why it cannot go there."""
    at = LANE.get(t["status"], "todo")
    if to == at:
        return "it is already there"
    if to == "blocked":
        return ("pause", "paused from the board")
    if to == "todo":
        if at == "blocked" and t.get("pr_number"):
            return "its pull request is open: drag it to In progress to resume it where its review left it"
        if at in ("blocked", "doing"):
            return ("reopen", "")
        return "work in review goes back with Request changes on its review, not by moving the card"
    if to == "doing":
        if at == "blocked" and (t.get("claimed_by") or t.get("pr_number")):
            return ("resume", "resumed from the board")
        return "an agent takes a task when it is free: drag the card onto an agent under Team to give it to them"
    if to == "review":
        return "a task goes to review when its agent puts its work up for review"
    if to == "done":
        return "a task is done when its review, CI and your approval have merged it"
    return "there is no such column"


def steps(task: dict, n: int = 3) -> list[str]:
    """The last lines of a task's progress log, without their timestamps."""
    lines = [re.sub(r"^\[[^\]]*\]\s*", "", x).strip() for x in (task.get("progress") or "").splitlines()]
    mine = f"{task.get('claimed_by')}: "            # the card already says whose task it is
    return [x.removeprefix(mine) for x in lines if x][-n:]


def mentions(text: str) -> Markup:
    """A chat line as HTML: @names marked, and the **bold** the hub's own notices use."""
    html = re.sub(r"@([A-Za-z0-9_.\-]+)", r'<span class="mention">@\1</span>', str(escape(text)))
    return Markup(re.sub(  # noqa: S704 # nosec B704 — text is escaped first
        r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", html))


def diff_html(text: str) -> Markup:
    """GitHub-style unified diff: per-file blocks, line numbers, +/- counts, collapsible."""
    if not (text or "").strip():
        return Markup(  # noqa: S704 # nosec B704 — constant
            '<p class="sub">No changes.</p>')
    files: list[dict] = []
    f = None
    old = new = 0
    for line in text.splitlines():
        if line.startswith("diff --git"):
            m = re.search(r" b/(.+)$", line)
            f = {"name": m.group(1) if m else line, "rows": [], "add": 0, "del": 0}
            files.append(f)
            continue
        if f is None:
            f = {"name": "(changes)", "rows": [], "add": 0, "del": 0}
            files.append(f)
        if re.match(r"^(index |--- |\+\+\+ |new file|deleted file|similarity|rename |old mode|new mode)", line):
            continue
        h = re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
        e = escape
        if h:
            old, new = int(h.group(1)), int(h.group(2))
            f["rows"].append(f'<tr class="hunk"><td class="n"></td><td class="n"></td><td>{e(line)}</td></tr>')
        elif line.startswith("+"):
            f["add"] += 1
            f["rows"].append(f'<tr class="add"><td class="n"></td><td class="n">{new}</td>'
                             f'<td class="c">{e(line[1:])}</td></tr>')
            new += 1
        elif line.startswith("-"):
            f["del"] += 1
            f["rows"].append(f'<tr class="del"><td class="n">{old}</td><td class="n"></td>'
                             f'<td class="c">{e(line[1:])}</td></tr>')
            old += 1
        elif line.startswith(" "):
            f["rows"].append(f'<tr class="ctx"><td class="n">{old}</td><td class="n">{new}</td>'
                             f'<td class="c">{e(line[1:])}</td></tr>')
            old += 1
            new += 1
    total_a, total_d = sum(x["add"] for x in files), sum(x["del"] for x in files)
    out = [f'<p class="sub">{len(files)} file(s) · <span class="add-n">+{total_a}</span> '
           f'<span class="del-n">−{total_d}</span></p>']
    for x in files:
        out.append(f'<details class="diff" open><summary class="fh"><b>{escape(x["name"])}</b><span class="st">'
                   f'<span class="add-n">+{x["add"]}</span> <span class="del-n">−{x["del"]}</span></span></summary>'
                   f'<table>{"".join(x["rows"])}</table></details>')
    return Markup("".join(out))  # noqa: S704 # nosec B704 — every value above is escaped


def mount_ui(app: FastAPI, store, events) -> None:  # noqa: C901 - one router, many small handlers
    env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"), autoescape=True)
    env.filters.update(ago=ago, since=since, mentions=mentions, urlencode=lambda v: quote(str(v or ""), safe=""))
    # A page asks for its stylesheet and scripts by what is in them, so a browser that kept the files of an
    # older version does not dress a new page in the old stylesheet.
    static = Path(__file__).parent / "static"
    env.globals["asset"] = {f.name: f"/static/{f.name}?v={hashlib.sha256(f.read_bytes()).hexdigest()[:12]}"
                            for f in static.iterdir() if f.suffix in (".css", ".js")}

    @pass_context
    def face(ctx, who: dict | str | None, size: str = "") -> Markup:
        """An avatar: for an agent or a person, a member of a team, a name (found among everybody the page
        knows, or looked up when the page did not say), or a bare "role:qa" a task still waits for."""
        if isinstance(who, str) and not who.startswith("role:"):
            known = ctx.get("faces")
            emoji, tint = (known.get(who) if known is not None else face_of(store.get_agent(who))) or NOBODY
        else:
            emoji, tint = face_of(who)
        return Markup(  # noqa: S704 # nosec B704 — nothing of the caller's goes in: the table's emoji, a class
            f'<span class="av t-{tint}{" sm" if size == "sm" else ""}" aria-hidden="true">{emoji}</span>')
    env.filters["face"] = face
    from .hub import older as _older
    env.filters["older"] = _older            # a laptop's AgentCollab behind the hub's
    env.globals["hub_version"] = __version__
    from .hub import LAPTOP_MIN
    env.globals["laptop_min"] = LAPTOP_MIN

    def exact_command(raw: str) -> str:
        """The tool input a person reads: the command itself, its new lines new lines again, not escaped JSON."""
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return raw
        if isinstance(data, dict) and isinstance(data.get("command"), str):
            rest = {k: v for k, v in data.items() if k != "command"}
            return data["command"] + (("\n\n" + json.dumps(rest, indent=1, ensure_ascii=False)) if rest else "")
        return raw
    env.filters["exact_command"] = exact_command



    def render(name: str, **ctx) -> str:
        return env.get_template(name).render(**ctx)

    def user(request: Request) -> dict | None:
        """Who is signed in, with what the pages ask about them: do they decide for a project, are they an
        admin, which agents are theirs (people.py says what follows from each)."""
        token = request.cookies.get(COOKIE)
        me = store.agent_by_token(token) if token else None
        if me and me["kind"] != "human":    # the pages are for people; an agent uses the API, fenced to its projects
            me = None
        if me:
            me["decides"], me["admin"] = decides(me), is_admin(me)
            me["workspaces"] = [] if me["admin"] else list(me.get("workspaces") or [])  # none: every project
            me["mine"] = {a["name"] for a in store.list_agents()
                          if me["kind"] == "human" and a["owner"] == me["name"]}
        return me

    def secure(request: Request) -> bool:
        return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"

    def public_url(request: Request) -> str:
        """The address people reach this hub at: set by the operator (or by Render), else as this request came."""
        base = getattr(request.app.state, "public_base", None)
        fixed = base() if base else ""
        if fixed:
            return fixed.rstrip("/")
        return f"{'https' if secure(request) else 'http'}://{request.headers.get('host') or request.url.netloc}"

    def login_page(request: Request, error: str | None = None, status: int = 200, waiting: str = "") -> HTMLResponse:
        google, sso = request.app.state.google, request.app.state.sso
        on_platform = bool(getattr(request.app.state, "platform_signin", ""))
        return HTMLResponse(render("login.html", error=error, google=google.enabled or on_platform, waiting=waiting,
                                   sso=sso.label if sso.enabled else "",
                                   open=bool(google.enabled and google.open)), status_code=status)


    def need(request: Request, mutate: bool = False) -> dict:
        me = user(request)
        if not me:
            raise HTTPException(401, "sign in")
        if mutate and request.headers.get("HX-Request") != "true":  # CSRF: only htmx (same-origin JS) may write
            raise HTTPException(403, "missing HX-Request header")
        return me

    async def api(request: Request, method: str, path: str, headers_extra: dict | None = None,
                  **kw) -> tuple[int, object]:
        transport = httpx.ASGITransport(app=request.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://ui") as c:
            r = await c.request(method, path, headers={"X-Agent-Token": request.cookies.get(COOKIE, ""),
                                                       **(headers_extra or {})}, **kw)
        try:
            body = r.json()
        except ValueError:
            body = r.text
        return r.status_code, body

    def err(status: int, body: object) -> str | None:
        if status < 400:
            return None
        return body.get("detail", str(body)) if isinstance(body, dict) else str(body)

    def kinds() -> dict:
        return {a["name"]: a["kind"] for a in store.list_agents()}

    def room_ws(room: str) -> str | None:
        r = store.get_room(room)
        return r["workspace"] if r else None

    def sees(me: dict, ws: str | None) -> bool:
        """A person kept to some projects sees those (and the rooms of no project); anybody else sees all."""
        return not ws or not me.get("workspaces") or ws in me["workspaces"]

    def named(request: Request) -> set[str | None]:
        """The projects a page's request is about: by ?room=, a task, a document or something that waits."""
        path, params, query = request.url.path, request.path_params, request.query_params
        out: set[str | None] = set()
        for room in (query.get("room"), params.get("room")):
            if room:
                out.add(room_ws(room))
        if str(params.get("tid", "")).isdigit():
            t = store.get_task(int(params["tid"]))
            if t:
                out |= {t["workspace"], room_ws(t["room"])}
        if str(params.get("aid", "")).isdigit():
            if "/doc/" in path:
                a = store.get_artifact(int(params["aid"]), with_versions=False)
                out.add(a["workspace"] if a else None)
            elif "/decide/" in path:
                a = store.get_approval(int(params["aid"]))
                if a:
                    out.add(room_ws(a["room"]))
        return out

    def my_laptops(me: dict) -> list[dict]:
        """This person's laptops that are reporting now: where they can start a worker."""
        return [m for m in store.list_machines() if m["online"] and m["owner"] == me["name"] and not m.get("hosted")]



    def waiting(me: dict, room: str | None = None, everything: bool = False) -> list[dict]:
        """What waits for this person, the longest wait first: the approvals, questions and permission requests
        they may answer, here or everywhere. `everything`: also what waits for somebody else."""
        can = app.state.can_decide
        # a routine permission request the project's FDE is answering does not wait for a person: it comes
        # to people only if the forward deployed engineer could not answer it
        with_architect = app.state.with_an_agent()
        out = [a for a in reversed(store.list_approvals("pending")) if (not room or a["room"] == room)
               and (everything or a["id"] not in with_architect) and sees(me, room_ws(a["room"]))]
        for a in out:
            a["artifact"] = store.version_for_approval(a["id"]) if a["kind"] == "artifact" else None
            a["word"] = KIND_WORDS.get(a["kind"], KIND_WORDS["generic"])
            a["can_decide"] = can(me, a)
            a["who_decides"] = who_decides(a)
        return out if everything else [a for a in out if a["can_decide"]]








    # ---------- pages ----------
    @app.get("/", include_in_schema=False)
    async def index(request: Request, room: str = "", tab: str = "", view: str = ""):
        """The front door: the sign-in page, or the app. An address of the old classic view (?room=, &tab=) opens
        the same room in the app."""
        me = user(request)
        if not me:
            return login_page(request)
        where = {"work": "board", "tasks": "board", "docs": "docs", "chat": "chat", "map": "map", "team": "team",
                 "progress": "activity", "approvals": "activity", "audit": "activity", "live": "activity",
                 "locks": "activity", "twin": "team", "changes": "activity", "overview": "map"}.get(tab, "")
        query = "&".join(x for x in (f"room={quote(room, safe='')}" if room and store.get_room(room) else "",
                                      f"tab={where}" if where and room else "") if x)
        return RedirectResponse("/app/" + (f"?{query}" if query else ""), 303)

    @app.post("/ui/login", include_in_schema=False)
    async def login(request: Request, token: str = Form(...)):
        failures, address = request.app.state.failures, request.client.host if request.client else ""
        wait = failures.blocked(address)      # the same count as the API: wrong tokens per address
        if wait:
            request.app.state.counts[("refused", "auth")] += 1
            return login_page(request, f"Too many wrong tokens from this address. Try again in "
                                       f"{int(wait) + 1} seconds.", 429)
        who = store.agent_by_token(token.strip())
        if not who:
            failures.failed(address)
            return login_page(request, "Invalid token", 401)
        if who["kind"] != "human":
            return login_page(request, "This is an agent's token. Sign in with your own token: an admin gives you "
                                       "one (agentcollab people --invite), or create one under 🔑 Tokens.", 403)
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie(COOKIE, token.strip(), httponly=True, samesite="strict", secure=secure(request),
                        max_age=7 * 86400)
        return resp

    @app.post("/ui/logout", include_in_schema=False)
    async def logout(request: Request):
        if request.cookies.get(COOKIE):
            store.end_login(request.cookies[COOKIE])      # a Google sign-in ends here; a person's own token stays
        resp = RedirectResponse("/", status_code=303)
        resp.delete_cookie(COOKIE)
        return resp

    # ---------- sign in with Google ----------
    def signin_start(request: Request, google, back: str):
        if not google.enabled:
            raise HTTPException(404, f"{google.label} sign-in is not set up on this hub")
        try:
            url, kept = google.begin(public_url(request) + back)
        except SignInError as e:
            return login_page(request, str(e), 503)
        cookie_path = back.rsplit("/", 1)[0]
        resp = RedirectResponse(url, status_code=303)
        # Lax, not Strict: the browser has to send it when Google brings the person back
        resp.set_cookie(SIGNIN_COOKIE, base64.urlsafe_b64encode(json.dumps(kept).encode()).decode(), httponly=True,
                        samesite="lax", secure=secure(request), max_age=600, path=cookie_path)
        return resp

    @app.get("/ui/login/google", include_in_schema=False)
    async def google_start(request: Request):
        if getattr(request.app.state, "platform_signin", ""):       # a hosted hub: the platform signs people in
            return RedirectResponse(request.app.state.platform_signin, 303)
        return signin_start(request, request.app.state.google, CALLBACK)

    @app.get("/auth/platform", include_in_schema=False)
    async def platform_back(request: Request, code: str = ""):
        """The platform signed somebody in with Google and hands them over. The space's owner comes in as its
        admin; anybody else only when an admin of this hub invited their address."""
        check = getattr(request.app.state, "handoff", None)
        who = check(code) if check and code else None
        if not who:
            return login_page(request, "That sign-in link is used up or expired. Sign in again.", 403)
        known = store.identity("platform", who["email"])
        person = store.get_agent(known["agent"]) if known else None
        invite = None
        if not person or person["kind"] != "human":
            invite = store.invite_for(who["email"], who["email"].rpartition("@")[2])
            if not invite:
                store.audit("hub", "signin.refused", who["email"], {"via": "platform"})
                return login_page(request, f"{who['email']} is not a member of this workspace. Its admin can "
                                           "invite you (People → Invite).", 403)
            person = store.person_for(invite["name"] if invite["name"] and not invite["email"].startswith("@")
                                      else None, who["email"], access=invite["access"])
        if person["disabled"]:
            return login_page(request, f"{who['email']} was removed from this workspace.", 403)
        if invite:
            store.accept_invite(invite["id"], person["name"])
        store.link_identity("platform", who["email"], who["email"], person["name"])
        token = store.start_login(person["name"], "platform", who["email"])
        store.audit(person["name"], "signin", who["email"], {"via": "platform"})
        resp = HTMLResponse(render("signed_in.html", person=person["name"]))
        resp.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=secure(request), max_age=7 * 86400)
        return resp

    @app.get("/ui/login/sso", include_in_schema=False)
    async def sso_start(request: Request):
        return signin_start(request, request.app.state.sso, SSO_CALLBACK)

    @app.get(CALLBACK, include_in_schema=False)
    async def google_back(request: Request, code: str = "", state: str = "", error: str = ""):
        return await signin_back(request, request.app.state.google, CALLBACK, code, state, error)

    @app.get(SSO_CALLBACK, include_in_schema=False)
    async def sso_back(request: Request, code: str = "", state: str = "", error: str = ""):
        return await signin_back(request, request.app.state.sso, SSO_CALLBACK, code, state, error)

    async def signin_back(request: Request, google, back: str, code: str, state: str, error: str):
        if not google.enabled:
            raise HTTPException(404, f"{google.label} sign-in is not set up on this hub")
        cookie_path, via = back.rsplit("/", 1)[0], google.key
        try:
            kept = json.loads(base64.urlsafe_b64decode(request.cookies.get(SIGNIN_COOKIE, "") or "e30="))
        except ValueError:
            kept = {}
        try:
            if error or not code:
                raise SignInError(f"{google.label} sign-in was cancelled." if error == "access_denied"
                                  else f"{google.label} sign-in did not finish. Start again.")
            who = await asyncio.to_thread(google.finish, code, state, kept, False)
            # Who may come in: the operator's list, or somebody an admin invited (with the access they then get)
            invite = store.invite_for(who["email"], who["domain"])
            stranger = not who["listed"] and not invite         # let in only because sign-in is open
            if stranger and not google.open:
                raise NotListed(who["email"])
            known = store.identity(via, who["subject"])
            person = store.get_agent(known["agent"]) if known else None
            if not person or person["kind"] != "human":
                wanted = who["wanted"] or (invite["name"] if invite and not invite["email"].startswith("@") else "")
                person = store.person_for(wanted or None, who["email"],
                                          access=invite["access"] if invite else "developer")
                if stranger and google.open == "wait":
                    store.link_identity(via, who["subject"], who["email"], person["name"])
                    person = store.hold_person(person["name"])
                    admins = " ".join(f"@{p['name']}" for p in store.people() if p["access"] == "admin"
                                      and not p["disabled"])
                    from .hub import HUB
                    await events.emit("message", store.post_message(
                        "general", HUB, f"🔔 {who['email']} signed in with {google.label} and waits to be let in "
                                        f"{admins}: Tokens, laptops and people → People.", kind="system"))
                    store.audit("hub", "signin.waiting", who["email"], {"via": via, "person": person["name"]})
            if person.get("waiting"):
                resp = login_page(request, None, 200, waiting=who["email"])
                resp.delete_cookie(SIGNIN_COOKIE, path=cookie_path)
                return resp
            if person["disabled"]:
                raise NotListed(who["email"], f"{who['email']} was removed from this hub. An admin of it can let "
                                              "you back in.")
            if invite:
                store.accept_invite(invite["id"], person["name"])
            store.link_identity(via, who["subject"], who["email"], person["name"])
            token = store.start_login(person["name"], via, who["email"])
        except SignInError as e:
            if isinstance(e, NotListed):
                store.audit("hub", "signin.refused", e.email, {"via": via})
            resp = login_page(request, str(e), 403)
            resp.delete_cookie(SIGNIN_COOKIE, path=cookie_path)
            return resp
        store.audit(person["name"], "signin", who["email"], {"via": via})
        # A page, not a redirect: the session cookie is SameSite=Strict, and a browser does not send that along a
        # chain of redirects that began at Google. From this page the next request starts here.
        resp = HTMLResponse(render("signed_in.html", person=person["name"]))
        resp.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=secure(request), max_age=7 * 86400)
        resp.delete_cookie(SIGNIN_COOKIE, path=cookie_path)
        return resp

    # ---------- actions (all through the API) ----------

    # ---------- the new front end (Next.js, built to static files under static/app, served at /app) ----------
    # It is a page of the hub's own origin and reads JSON: these routes answer the browser's session, as the
    # pages above do. A change needs the X-AgentCollab header, which no other site can send for a visitor.
    def app_need(request: Request, mutate: bool = False) -> dict:
        me = user(request)
        if not me:
            raise HTTPException(401, "sign in")
        if mutate and request.headers.get("X-AgentCollab") != "app":
            raise HTTPException(403, "missing X-AgentCollab header")
        if me.get("workspaces") and not all(sees(me, w) for w in named(request)):
            raise HTTPException(404, "no such project")     # one this person is not in is not there for them
        return me

    def brief_task(t: dict) -> dict:
        return {k: t.get(k) for k in ("id", "title", "kind", "status", "claimed_by", "assignee", "pr_number", "pr_url",
                                      "ci_status", "review_verdict", "branch", "updated_at", "room", "workspace")}

    def plain_word(kind: str) -> str:
        """What a kind of request is called, without the classic view's picture in front of it."""
        return re.sub(r"^[^A-Za-z]+", "", KIND_WORDS.get(kind, KIND_WORDS["generic"]))

    def brief_ask(a: dict) -> dict:
        """Something that waits for a person, with what its kind needs to be answered where it is shown: a
        question's choices, what "always" would cover for a permission, a plan's tasks."""
        lines = (a.get("detail") or "").strip().splitlines()
        out = {"id": a["id"], "kind": a["kind"], "what": a["action"], "who": a["requester"], "room": a["room"],
               "task": a.get("task_id"), "at": a["created_at"], "why": lines[0][:300] if lines else "",
               "says": plainly.request(a["action"], a["kind"]),
               "more": "\n".join(lines[1:])[:1500], "word": plain_word(a["kind"])}
        options = [str(o) for o in (a.get("options") or []) if o]
        if a["kind"] == "question":
            out["choices"] = options[:12]
        elif a["kind"] == "permission":
            out["reach"] = (options[0] if options else a.get("ref") or "")[:300]
        elif a["kind"] in ("plan", "change", "design") and a.get("task_id"):
            plan = (store.get_task(a["task_id"]) or {}).get("plan") or {}
            made = plan.get("design") or {}
            out["plan"] = {"summary": str(plan.get("summary") or "")[:1200],
                           "design": sorted(made.keys()),
                           "docs": [{"key": k, "id": d["artifact"], "version": d.get("version")}
                                    for k, d in made.items() if isinstance(d, dict) and d.get("artifact")],
                           # the tasks whole, for a person who changes them before approving (plans only)
                           "raw": (plan.get("tasks") or [])[:80] if a["kind"] == "plan" else None,
                           "tasks": [{"title": str(x.get("title") or "")[:200],
                                      "who": x.get("assignee") if x.get("assignee") not in (None, "", "any")
                                      else " ".join(x.get("requires") or []) or "anyone",
                                      "size": x.get("budget")} for x in (plan.get("tasks") or [])[:80]]}
            if a["kind"] == "change":           # each change with what it touches now, as the classic review has it
                from .planreview import review_change
                t = store.get_task(a["task_id"]) or {}
                ws = store.get_workspace(t["workspace"]) if t.get("workspace") else None
                work = {x["id"]: x for x in store.list_tasks() if x["workspace"] == t.get("workspace")}
                r = review_change(t, plan, merged_policy((ws or {}).get("policy")), work)
                words = {"add": "New", "follow_up": "Follow-up", "change": "Changed", "drop": "Dropped"}
                out["change"] = {
                    "summary": str(r.get("summary") or "")[:1200],
                    "risks": [str(x)[:300] for x in r.get("risks") or []],
                    "red": r["red"], "amber": r["amber"],
                    "rows": [{"op": words.get(c["op"], c["op"]), "title": str(c.get("title") or (c.get("target") or {})
                                                                           .get("title") or "")[:200],
                              "task": (c.get("target") or {}).get("id"), "worst": c["worst"],
                              "checks": [{"level": lv, "text": str(tx)[:300]} for lv, tx in c["checks"]]}
                             for c in r["rows"][:60]],
                    "set_aside": [str(x.get("title") or x)[:200] if isinstance(x, dict) else str(x)[:200]
                                  for x in r.get("set_aside") or []]}
        return out

    @app.get("/app/data/home", include_in_schema=False)
    async def app_home(request: Request):
        """Who is signed in and their projects, each with how far it is and what waits."""
        me = app_need(request)
        out = []
        for ws in store.list_workspaces():
            room = store.get_room(ws["name"])
            if not room or not sees(me, ws["name"]):
                continue
            tasks = [t for t in store.list_tasks(room=room["name"]) if t["kind"] not in flowmap.SIDE]
            flow = flowmap.layout(tasks, {t["id"]: w for t in tasks if (w := app.state.stalled(t))})
            out.append({"room": room["name"], "repo": ws.get("repo") or "", "stage": ws.get("stage") or "",
                        "count": flow["count"], "total": len(flow["nodes"]),
                        "needs": len(waiting(me, room["name"]))})
        projects = {p["room"] for p in out}
        rooms = [{"room": r["name"], "topic": (r.get("topic") or "")[:200]}
                 for r in (await api(request, "GET", "/api/rooms"))[1] or []
                 if isinstance(r, dict) and r["name"] not in projects and not r.get("workspace")]
        told = request.app.state.profile_of(me) if me.get("kind") == "human" else {}
        return {"me": {"name": me["name"], "role": me.get("role") or "", "call": str(told.get("name") or "")[:60]},
                "projects": out, "rooms": rooms,
                "needs": [brief_ask(a) for a in waiting(me) if a.get("can_decide")][:40],
                "version": __version__}

    def phases(room: str, tasks: list[dict], flow: dict) -> list[dict]:
        """Where the project is, as the stations of an ordinary delivery: what was asked, its design, its plan,
        the building, the reviews, what is merged. Each is done, under way (now), waiting for a person, stuck, or
        not reached yet, with the tasks that put it there, so a click shows who is on what in that bucket."""
        ws = room_ws(room)
        asks = [a for a in store.list_approvals("pending") if a["room"] == room]

        def brief(t: dict) -> dict:
            return {"id": t["id"], "title": t["title"], "who": t.get("claimed_by") or "", "status": t["status"]}

        def station(key: str, word: str, state: str, says: str, of: list[dict]) -> dict:
            return {"key": key, "word": word, "state": state, "says": says, "tasks": [brief(t) for t in of[:40]]}
        docs = [a for a in store.list_artifacts(ws)] if ws else []
        asked = [a for a in docs if a["kind"] in ("brd", "spec", "email", "notes", "slides", "doc")]
        plans = [t for t in tasks if t["kind"] == "plan"]
        designs = [t for t in tasks if t["kind"] == "design"]
        nodes = {n["id"]: n["state"] for n in flow["nodes"]}
        # code only: a document written and approved (an ADR, a threat model) is design work, not a build or a merge
        work = [t for t in tasks if t["id"] in nodes and t["kind"] == "work"]

        def of(*states: str) -> list[dict]:
            return [t for t in work if nodes[t["id"]] in states]

        def planning(group: list[dict], kinds: tuple[str, ...], none: str) -> tuple[str, str]:
            waits = [a for a in asks if a["kind"] in kinds]
            if waits:
                return "waits", f"waits for approval: {waits[0]['action']}"[:160]
            going = [t for t in group if t["status"] == "claimed"]
            if going:
                return "now", f"{going[0]['claimed_by']} is writing it"
            if any(t["status"] in ("failed", "blocked") for t in group):
                return "stuck", "its task failed or is paused"
            if any(t["status"] == "open" for t in group):
                return "now", "waits for an agent that can plan"
            return ("done", "approved") if group else ("later", none)
        out = [station("asked", "Requirements", "done" if asked or plans or work else "now",
                       f"{len(asked)} document{'' if len(asked) == 1 else 's'}" if asked else
                       ("said in words" if plans or work else "add the BRD, emails or notes"), [])]
        has_design = bool(ws and store.get_workspace(ws) and [a for a in docs if a["kind"] == "spec"])
        state, says = planning(designs + [p for p in plans if p["status"] != "done" and not has_design],
                               ("design",), "not asked for yet")
        if state == "later" and has_design:
            state, says = "done", "approved"
        out.append(station("design", "Design", state, says, designs))
        state, says = planning(plans, ("plan", "change"), "no plan yet")
        out.append(station("plan", "Plan", state, says, plans))
        stuck, going, ready, waiting_ = of("stuck"), of("working"), of("ready"), of("waiting")
        built = of("review", "done")
        if stuck:
            state, says = "stuck", f"{len(stuck)} stuck"
        elif going:
            state, says = "now", f"{len(going)} being built"
        elif ready or waiting_:
            state, says = ("now", f"{len(ready)} ready for an agent") if ready else ("later", "waits on earlier tasks")
        else:
            state, says = ("done", "all built") if built else ("later", "nothing to build yet")
        out.append(station("build", "Build", state, says, stuck + going + ready + waiting_))
        review = of("review")
        merges = [a for a in asks if a["kind"] in ("merge", "pr", "policy", "permission")]
        if merges and review:
            state, says = "waits", f"{len(merges)} wait for an answer"
        elif review:
            state, says = "now", f"{len(review)} in review"
        else:
            state, says = ("done", "all reviewed") if of("done") and not (going or ready or waiting_ or stuck) \
                else ("later", "nothing in review")
        out.append(station("review", "Review", state, says, review))
        done = of("done")
        out.append(station("merged", "Merged", "done" if work and len(done) == len(work) else
                           ("now" if done else "later"), f"{len(done)} of {len(work)}", done))
        return out

    def watch_items(me: dict, room: str) -> list[dict]:
        """What a person should look at now, most urgent first: what is stuck, CI that failed, an agent that is
        failing or silent, a merge nobody makes, and what waits for their answer. Each with where it leads."""
        s, out = q_look(me, room), []
        for t in s["stuck"]:
            why = t.get("stalled") or {"failed": "its run failed", "blocked": "it is paused"}.get(
                t["status"], t["status"])
            out.append({"id": f"stuck-{t['id']}-{t['status']}", "level": "red", "room": t["room"], "task": t["id"],
                        "text": f"#{t['id']} {t['title']} is stuck: {why}"[:240]})
        for t in s["red"]:
            if not any(x.get("task") == t["id"] for x in out):
                out.append({"id": f"ci-{t['id']}-{t.get('ci_sha') or ''}", "level": "red", "room": t["room"],
                            "task": t["id"], "text": f"CI failed on #{t['id']} {t['title']}"[:240]})
        for ws in ({room_ws(room)} if room else {w["name"] for w in store.list_workspaces() if sees(me, w["name"])}) \
                - {None}:
            team = app.state.staffing.view(ws) if store.get_workspace(ws) else {}
            said = {x.get("task") for x in out}
            for x in team.get("attention") or []:
                if not isinstance(x, dict) or not x.get("text"):
                    continue
                tasks = [i for i in x.get("tasks") or [] if isinstance(i, int)]
                if tasks and all(i in said for i in tasks):     # already said, as the task that is stuck
                    continue
                out.append({"id": f"team-{ws}-{x.get('key') or x['text'][:40]}", "level": "red", "room": ws,
                            "text": str(x["text"])[:240], "task": tasks[0] if tasks else None})
        for a in s["waiting"]:
            out.append({"id": f"ask-{a['id']}", "level": "amber", "room": a["room"], "ask": a["id"],
                        "task": a.get("task_id"),
                        "text": f"{a['requester']} waits for your answer: {a['action']}"[:240]})
        return out[:30]

    @app.get("/app/data/watch", include_in_schema=False)
    async def app_watch(request: Request, room: str = ""):
        """What the assistant watches for a person: its mood, the line it opens on, and what needs them now."""
        me = app_need(request)
        s = q_look(me, room)
        return {"mood": s["mood"], "line": agentq.headline(s), "items": watch_items(me, room)}

    @app.get("/app/data/project", include_in_schema=False)
    async def app_project(request: Request, room: str):
        """A project for the map: its tasks laid out and linked, what waits for this person, who is working."""
        me = app_need(request)
        store.require_room(room)
        tasks = store.list_tasks(room=room)
        stalled = {t["id"]: w for t in tasks if (w := app.state.stalled(t))}
        flow = flowmap.layout(tasks, stalled)
        by_parent: dict[int, list[dict]] = {}
        for t in tasks:
            if t["kind"] in flowmap.SIDE and t.get("parent_id") and t["status"] in ("open", "claimed"):
                by_parent.setdefault(t["parent_id"], []).append({"id": t["id"], "kind": t["kind"],
                                                                 "who": t["claimed_by"] or ""})
        for n in flow["nodes"]:
            n["side"] = by_parent.get(n["id"], [])      # the review or the fix under way on it
        agents = [{"name": a["name"], "status": a.get("status") or "", "on": [
            brief_task(t) for t in tasks if t["claimed_by"] == a["name"] and t["status"] == "claimed"][:3]}
                  for a in store.list_agents() if a["kind"] == "agent" and room_ws(room)
                  and room_ws(room) in (a.get("workspaces") or [])]
        return {"room": room, "workspace": room_ws(room), "flow": flow,
                "needs": [brief_ask(a) for a in waiting(me, room)],
                "agents": agents, "now": time.time(), "phases": phases(room, tasks, flow)}

    @app.get("/app/data/task/{tid}", include_in_schema=False)
    async def app_task(request: Request, tid: int):
        """One task for the drawer: where it is, what it waits for, its neighbours, and what happened to it."""
        me = app_need(request)
        t = store.require_task(tid)
        near = {x["id"]: x for x in store.list_tasks(room=t["room"])}
        h = store.task_history(tid)
        return {"task": {**brief_task(t), "detail": (t.get("detail") or "")[:4000],
                         "result": (t.get("result") or "")[-2000:],
                         "progress": (t.get("progress") or "")[-3000:], "paths": t.get("paths") or [],
                         "violations": t.get("violations") or []},
                "steps": flowmap.steps(t), "waits": app.state.merge_wait(t), "stalled": app.state.stalled(t),
                "after": [brief_task(near[d]) for d in t["depends_on"] if d in near],
                "then": [brief_task(x) for x in near.values() if t["id"] in (x["depends_on"] or [])
                         and x["kind"] not in flowmap.SIDE],
                "side": [{**brief_task(x), "result": (x.get("result") or "")[-400:]}
                         for x in near.values() if x.get("parent_id") == tid],
                "history": {k: h[k] for k in ("runs", "failed", "tokens", "reviews", "fixes", "agents")},
                "events": h["events"][-60:], "can": acts(me, t),
                "agents": sorted(a["name"] for a in store.list_agents() if a["kind"] == "agent"
                                 and not a.get("disabled")
                                 and (not t.get("workspace") or t["workspace"] in (a.get("workspaces") or [])))}

    def may_act(me: dict, t: dict) -> bool:
        """Whether this person may pause, resume, reopen or hand on a task: a lead or an admin, whoever made
        it, or the owner of the agent that has it (the same rule the classic card shows its buttons by)."""
        return bool(me.get("decides") or t.get("created_by") == me["name"]
                    or (t.get("claimed_by") and t["claimed_by"] in (me.get("mine") or [])))

    def acts(me: dict, t: dict) -> list[str]:
        """What a person can do with a task as it stands, in the order the drawer offers it."""
        if not may_act(me, t):
            return []
        out, status = [], t["status"]
        if status == "claimed":
            out.append("pause")
        if status == "blocked":
            out.append("resume")
        if t["kind"] == "work" and t.get("branch") and not t.get("pr_number") and status in ("failed", "blocked"):
            out.append("pr")
        if status in ("claimed", "failed", "blocked"):
            out.append("reopen")
        if status not in ("done", "merged", "dropped") and t["kind"] != "review":
            out.append("assign")
        if status in ("open", "blocked", "failed") and closable(t):
            out.append("close")             # asked for by mistake, or no longer needed: nobody works on it
        return out

    def closable(t: dict) -> bool:
        """A task nobody works on that a person may end with no work done. Any kind of task, not only a piece of
        work: a stuck document, Consult question, plan or review could not be closed, and test rounds left a
        dozen of them under Stuck for good. Not while a pull request of its own is open (its merge or its close
        ends it), and not a review or fix whose pull request still waits for one."""
        if t.get("pr_number") and not str(t.get("result") or "").startswith("PR closed"):
            return False
        if t["kind"] in ("review", "fix") and t.get("parent_id"):
            parent = store.get_task(t["parent_id"])
            return not parent or parent["status"] not in ("review", "changes_requested", "approved", "mr_review")
        return True

    @app.get("/app/data/board", include_in_schema=False)
    async def app_board(request: Request, room: str, whole: str = ""):
        """A room's tasks by column, as the classic board has them: To do in the order agents take them, the
        latest finished first, a review inside the task it reviews. With who can be given a task."""
        me = app_need(request)
        store.require_room(room)
        tasks = store.list_tasks(room=room)
        by_id = {t["id"]: t for t in tasks}
        lane, cols = lanes(tasks), []
        for key, title in BOARD:
            found = lane[key]
            if not found and key == "blocked":
                continue
            shown = found if whole == key else found[:60 if key != "done" else 30]
            cols.append({"key": key, "title": title, "total": len(found), "tasks": [{
                **brief_task(t), "requires": t.get("requires") or [],
                "after": [d for d in t["depends_on"] if t["status"] == "open"
                          and (by_id.get(d) or store.get_task(d) or {}).get("status") not in ("done", "merged")],
                "findings": len(t.get("violations") or []), "can_move": may_act(me, t)} for t in shown]})
        ws = room_ws(room)
        agents = [a["name"] for a in store.list_agents()
                  if a["kind"] == "agent" and not a.get("disabled") and (not ws or ws in (a.get("workspaces") or []))]
        return {"room": room, "columns": cols, "agents": sorted(agents), "any": bool(tasks)}

    @app.post("/app/data/task", include_in_schema=False)
    async def app_new_task(request: Request):
        """A task for the room, or (how = plan) something to plan first: tasks a person approves."""
        app_need(request, mutate=True)
        body = await request.json()
        room, title = str(body.get("room") or ""), str(body.get("title") or "").strip()
        detail, who = str(body.get("detail") or "").strip(), str(body.get("assignee") or "any")
        store.require_room(room)
        if not title:
            raise HTTPException(422, "say what needs doing")

        def split(v) -> list[str]:
            return [x for x in re.split(r"[ ,]+", str(v or "")) if x]
        if body.get("how") == "plan":
            status, got = await api(request, "POST", "/api/requirements", json={
                "room": room, "title": title[:200], "detail": detail, "planner": who, "workspace": room_ws(room)})
        else:
            size = body.get("budget")
            status, got = await api(request, "POST", f"/api/rooms/{quote(room, safe='')}/tasks", json={
                "title": title[:200], "detail": detail, "assignee": who, "requires": split(body.get("requires")),
                "depends_on": [int(d.lstrip("#")) for d in split(body.get("after")) if d.lstrip("#").isdigit()],
                "paths": split(body.get("paths")),
                "budget": int(size) if isinstance(size, int) and size > 0 else None})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "not added")
        return {"id": got.get("id") if isinstance(got, dict) else None}

    @app.post("/app/data/board/order", include_in_schema=False)
    async def app_board_order(request: Request):
        """To do, in the order a person dragged its cards into: the order agents take them in."""
        app_need(request, mutate=True)
        ids = [i for i in ((await request.json()).get("ids") or []) if isinstance(i, int)]
        status, got = await api(request, "POST", "/api/tasks/order", json={"task_ids": ids})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "the order was not kept")
        return {"ok": True}

    @app.post("/app/data/task/{tid}/act", include_in_schema=False)
    async def app_task_act(request: Request, tid: int):
        """Pause, resume, reopen, close, open its pull request, give it to an agent, or move it to another column of the
        board (which is one of the first three, or a reason in words why the card stays where it is)."""
        me = app_need(request, mutate=True)
        body = await request.json()
        action, why = str(body.get("action") or ""), str(body.get("reason") or "").strip()
        t = store.require_task(tid)
        if action == "move":
            what = move(t, str(body.get("to") or ""))
            if isinstance(what, str):
                raise HTTPException(409, f"#{tid} stays where it is: {what}.")
            action, why = what[0], why or what[1]
        if action == "reopen":
            status, got = await api(request, "POST", f"/api/tasks/{tid}/complete",
                                    json={"result": f"reopened by {me['name']}", "status": "open"})
        elif action in ("pause", "resume"):
            status, got = await api(request, "POST", f"/api/tasks/{tid}/{action}",
                                    json={"reason": f"{why or action} by {me['name']}"})
        elif action == "close":
            if "close" not in acts(me, t):
                raise HTTPException(409, f"#{tid} cannot be closed as it stands: it is being worked on, has a pull "
                                         "request, or is not yours to close")
            status, got = await api(request, "POST", f"/api/tasks/{tid}/complete", json={
                "status": "done", "result": f"closed by {me['name']} with no work done: {why or 'not needed'}"})
        elif action == "pr":
            status, got = await api(request, "POST", f"/api/tasks/{tid}/pr", json={})
        elif action == "assign":
            status, got = await api(request, "POST", f"/api/tasks/{tid}/reassign", json={
                "assignee": str(body.get("agent") or ""), "note": why or f"given to it by {me['name']}"})
        else:
            raise HTTPException(404, "unknown action")
        if status >= 400:
            raise HTTPException(status, err(status, got) or "that did not happen")
        return {"ok": True}

    RULES = {"merge_by": ("agents", "people"), "safe_by": ("laptop", "hub"), "run_by": ("ask", "agents"),
             "routine_by": ("architect", "people")}
    RULE_DEFAULT = {"merge_by": "agents", "safe_by": "laptop", "run_by": "ask", "routine_by": "architect"}

    @app.get("/app/data/settings", include_in_schema=False)
    async def app_settings(request: Request, room: str):
        """How a project is run: who merges and who answers which permission request, how many agents the hub
        may run, its team with where each agent runs and how that is going, and its stage."""
        me = app_need(request)
        ws = room_ws(room)
        if not ws:
            raise HTTPException(404, "this room is not a project")
        w = store.require_workspace(ws)
        team = (await api(request, "GET", f"/api/workspaces/{quote(ws, safe='')}/team"))[1]
        stage = (await api(request, "GET", f"/api/workspaces/{quote(ws, safe='')}/stage"))[1]
        model = (await api(request, "GET", f"/api/workspaces/{quote(ws, safe='')}/model"))[1]
        team, stage = (team if isinstance(team, dict) else {}), (stage if isinstance(stage, dict) else {})
        fleet = {f["agent"]: f for f in store.fleet_view()["agents"]}
        mine = me.get("mine") or set()
        return {"room": room, "project": ws, "repo": w.get("repo") or "", "can": bool(me.get("decides")),
                "rules": {k: w.get(k) or RULE_DEFAULT[k] for k in RULES},
                "model": model if isinstance(model, dict) and "modes" in model else None,
                "limit": team.get("limit") or 0, "supervise": bool(team.get("supervise")),
                "running": team.get("running") or 0, "attention": [str(x.get("why") or x.get("text") or x)[:300]
                                                                   for x in (team.get("attention") or [])][:8],
                "members": [{"name": m["name"], "roles": m.get("roles") or [], "runtime": m.get("runtime") or "",
                             "machine": m.get("machine") or "", "state": m.get("state") or "",
                             "error": (m.get("error") or "")[:300], "managed": bool(m.get("managed")),
                             "on": [{"id": t["id"], "title": t["title"]} for t in (m.get("tasks") or [])[:3]],
                             "wanted": (fleet.get(m["name"]) or {}).get("desired") or "",
                             "can_run": bool(me.get("decides") or m["name"] in mine)}
                            for m in (team.get("members") or [])],
                "laptops": [m["name"] for m in my_laptops(me)],
                "stage": {"name": stage.get("stage"), "title": stage.get("title") or "", "next": stage.get("next"),
                          "blockers": [str(b)[:300] for b in (stage.get("blockers") or [])][:12]}}

    @app.post("/app/data/settings", include_in_schema=False)
    async def app_set(request: Request):
        """Change how a project is run: one of its four rules, or how many agents the hub may run and whether its
        forward deployed engineer supervises. The hub's API decides who may; what it refuses is said in its words."""
        app_need(request, mutate=True)
        body = await request.json()
        ws = room_ws(str(body.get("room") or ""))
        if not ws:
            raise HTTPException(404, "this room is not a project")
        rules = {k: body[k] for k in RULES if k in body}
        for k, v in rules.items():
            if v not in RULES[k]:
                raise HTTPException(422, f"{k} is one of: {', '.join(RULES[k])}")
        if "model" in body:
            if body["model"] not in ("fast", "balanced", "accurate"):
                raise HTTPException(422, "model is one of: fast, balanced, accurate")
            rules["model"] = body["model"]
        staff: dict = {}
        if "max_agents" in body:
            if not isinstance(body["max_agents"], int) or not 0 <= body["max_agents"] <= 16:
                raise HTTPException(422, "the number of agents is between 0 and 16")
            staff["max_agents"] = body["max_agents"]
        if "supervise" in body:
            staff["supervise"] = bool(body["supervise"])
        if not rules and not staff:
            raise HTTPException(422, "nothing to change")
        if rules:
            status, got = await api(request, "PUT", f"/api/workspaces/{quote(ws, safe='')}", json=rules)
            if status >= 400:
                raise HTTPException(status, err(status, got) or "not changed")
        if staff:
            status, got = await api(request, "PUT", f"/api/workspaces/{quote(ws, safe='')}/staffing", json=staff)
            if status >= 400:
                raise HTTPException(status, err(status, got) or "not changed")
        return {"ok": True}

    @app.post("/app/data/agent/{name}/{action}", include_in_schema=False)
    async def app_agent_run(request: Request, name: str, action: str):
        """Start or stop an agent's worker on one of this person's laptops, as Start and Stop do beside an agent
        in the classic view."""
        from .roles import PRESET_RUNTIME
        me = app_need(request, mutate=True)
        if action == "a2a":                     # the agent speaks A2A: joined by its Agent Card
            body = await request.json()
            status, got = await api(request, "PUT", f"/api/agents/{quote(name, safe='')}/a2a", json={
                "card_url": str(body.get("url") or "").strip(), "token": str(body.get("token") or "").strip()})
            if status >= 400:
                raise HTTPException(status, err(status, got) or "not joined")
            return {"ok": True, "machine": "", "secret": None,
                    "skills": [s["id"] for s in (got.get("skills") or [])] if isinstance(got, dict) else []}
        if action == "hook":                    # the agent is a web address: n8n, Zapier, a service
            body = await request.json()
            status, got = await api(request, "PUT", f"/api/agents/{quote(name, safe='')}/hook",
                                    json={"url": str(body.get("url") or "").strip()})
            if status >= 400:
                raise HTTPException(status, err(status, got) or "not set")
            return {"ok": True, "machine": "", "secret": got.get("secret") if isinstance(got, dict) else None}
        if action not in ("start", "stop"):
            raise HTTPException(404, "unknown action")
        body = await request.json()
        who = store.get_agent(name)
        if not who:
            raise HTTPException(404, "no such agent")
        row = next((f for f in store.fleet_view()["agents"] if f["agent"] == name), None)
        online, on = [m["name"] for m in my_laptops(me)], str(body.get("on") or "")
        preset = (row or {}).get("preset") or next((p for p, r in PRESET_RUNTIME.items() if r == who.get("runtime")),
                                                   None)
        machine = row["machine"] if row and (action == "stop" or row["machine"] in online) else (online or [""])[0]
        if action == "start" and on:
            if on not in online:
                raise HTTPException(409, f"{on} is not one of your laptops that is online now: "
                                         + (", ".join(online) or "none is"))
            machine = on
        if not preset:
            raise HTTPException(409, f"{name} runs on {who.get('runtime', 'a tool')} that a worker cannot start")
        no_laptops = getattr(app.state, "no_laptops", None)
        if no_laptops and no_laptops() and not on:
            # the hosted platform runs agents on its own runners, never on a laptop: Start hands the agent to the
            # hub, which places it on a runner (and starts one) as it does the agents it staffs itself
            status, got = await api(request, "PUT", f"/api/fleet/{quote(name, safe='')}", json={
                "machine": "", "preset": preset, "desired": "run" if action == "start" else "stop",
                "parallel": (row or {}).get("parallel", 1),
                "ask_permission": row["ask_permission"] if row else preset == "claude", "managed": True})
            if status >= 400:
                raise HTTPException(status, err(status, got) or "that did not happen")
            return {"ok": True, "machine": "runner"}
        if not machine:
            raise HTTPException(409, "none of your laptops runs the daemon: on the laptop with the code, "
                                     "agentcollab daemon --repo .")
        status, got = await api(request, "PUT", f"/api/fleet/{quote(name, safe='')}", json={
            "machine": machine, "preset": preset, "desired": "run" if action == "start" else "stop",
            "parallel": (row or {}).get("parallel", 1),
            "ask_permission": row["ask_permission"] if row else preset == "claude"})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "that did not happen")
        return {"ok": True, "machine": machine}

    @app.get("/app/data/library", include_in_schema=False)
    async def app_library(request: Request):
        """Who can be added to a project: the ready-made teams and every role as an agent."""
        me = app_need(request)
        from .roles import library
        lib = library()
        return {"teams": [{"key": t["key"], "title": t["title"], "about": t["about"],
                           "members": [m["name"] for m in t["members"]]} for t in lib["teams"]],
                "roles": [{"role": a["role"], "title": a["title"], "about": a["about"], "preset": a["preset"]}
                          for a in lib["agents"]],
                "presets": sorted(lib["presets"]), "laptops": [m["name"] for m in my_laptops(me)]}

    @app.post("/app/data/library", include_in_schema=False)
    async def app_library_add(request: Request):
        """Add a ready-made team or one agent of a role to a project, started on one of this person's laptops
        (the laptop's daemon gets each agent its token: none is shown)."""
        from .roles import PRESET_RUNTIME
        me = app_need(request, mutate=True)
        body = await request.json()
        ws, laptop = room_ws(str(body.get("room") or "")), str(body.get("laptop") or "")
        if not ws:
            raise HTTPException(404, "this room is not a project")
        if laptop not in [m["name"] for m in my_laptops(me)]:
            raise HTTPException(409, "agents are started on one of your laptops, and none of that name is reporting "
                                     "now: start its daemon first (agentcollab daemon --repo .)")
        if body.get("team"):
            status, got = await api(request, "POST", "/api/library/team", json={
                "team": str(body["team"]), "workspace": ws, "prefix": f"{ws}-"})
            made = got.get("agents") if status < 400 and isinstance(got, dict) else []
        else:
            preset = str(body.get("preset") or "claude")
            if preset not in PRESET_RUNTIME:
                raise HTTPException(422, f"the CLI is one of: {', '.join(sorted(PRESET_RUNTIME))}")
            name = str(body.get("name") or "").strip() or f"{ws}-{body.get('role')}"
            status, got = await api(request, "POST", "/api/agents", json={
                "name": name, "runtime": PRESET_RUNTIME[preset], "roles": [str(body.get("role") or "")],
                "workspaces": [ws]})
            made = [{**got, "preset": preset}] if status < 400 and isinstance(got, dict) else []
        if status >= 400:
            raise HTTPException(status, err(status, got) or "not added")
        await started(request, made, ws, laptop)
        return {"added": [m["agent"]["name"] for m in made], "laptop": laptop}

    @app.post("/app/data/stage/advance", include_in_schema=False)
    async def app_advance(request: Request):
        """Ask for the gate to the project's next stage: a person approves it under what waits."""
        app_need(request, mutate=True)
        ws = room_ws(str((await request.json()).get("room") or ""))
        if not ws:
            raise HTTPException(404, "this room is not a project")
        status, got = await api(request, "POST", f"/api/workspaces/{quote(ws, safe='')}/advance")
        if status >= 400:
            raise HTTPException(status, err(status, got) or "the gate was not asked for")
        return {"ok": True}

    def laptop_line(m: dict) -> str:
        """What a laptop runs and how it keeps up with the hub, in one line."""
        from .hub import LAPTOP_MIN, older
        said = [f"AgentCollab {m['version']}"] if m.get("version") else []
        if m.get("self_update"):
            said.append("updates itself")
        if m.get("online") and m.get("version") and older(m["version"]) and not m.get("self_update"):
            said.append(f"⚠️ laptops need {LAPTOP_MIN} or later: upgrade it")
        if m.get("update_note"):
            said.append(f"↻ it {m['update_note']}")
        return " · ".join(said)

    @app.get("/app/data/activity", include_in_schema=False)
    async def app_activity(request: Request, room: str):
        """What has been asked and how it was answered in this room, the standing answers to permission
        requests, the laptops and running instances, the locks held, and the hub's record."""
        me = app_need(request)
        store.require_room(room)
        mine = me.get("mine") or set()
        asked = [a for a in store.list_approvals() if a["room"] == room][-150:]
        return {
            "room": room,
            "asked": [{"id": a["id"], "kind": a["kind"], "word": plain_word(a["kind"]),
                       "what": a["action"], "says": plainly.request(a["action"], a["kind"]),
                       "who": a["requester"], "status": a["status"], "at": a["created_at"],
                       "by": a.get("decided_by") or "", "reason": (a.get("reason") or "")[:400],
                       "waits_for": who_decides(a) if a["status"] == "pending" else ""}
                      for a in reversed(asked)],
            "rules": [{"id": r["id"], "behavior": r["behavior"], "tool": r["tool"], "pattern": r.get("pattern") or "",
                       "agent": r["agent"], "room": r["room"], "by": r["created_by"], "at": r["created_at"],
                       "says": plainly.rule(r["behavior"], r["tool"], r.get("pattern") or ""),
                       "can": bool(me.get("decides") or r["created_by"] == me["name"])}
                      for r in store.list_rules() if r["room"] == room],
            "laptops": [{"name": m["name"], "owner": m.get("owner") or "", "online": bool(m["online"]),
                         "hosted": bool(m.get("hosted")), "version": m.get("version") or "",
                         "clis": m.get("clis") or [],
                         "says": laptop_line(m),
                         "seen": m.get("last_seen"), "accept": m.get("accept") or 0,
                         "accept_in": m.get("accept_in") or [], "repos": m.get("repos") or {},
                         "workers": [{"agent": w["agent"], "project": w.get("workspace") or "", "state": w["state"],
                                      "restarts": w.get("restarts") or 0, "error": (w.get("error") or "")[:300]}
                                     for w in (m.get("report") or [])]} for m in store.list_machines()],
            "sessions": [{"agent": x["agent"], "project": x.get("workspace") or "", "client": x.get("client") or "",
                          "host": x.get("host") or "", "seen": x["last_seen"], "cwd": x.get("cwd") or ""}
                         for x in store.list_sessions()],
            "locks": [{"resource": k["resource"], "holder": k["holder"],
                       "can": bool(me.get("decides") or k["holder"] in mine)} for k in store.list_locks()],
            "record": [{"who": a["actor"], "what": a["action"], "says": plainly.record(a["action"]),
                        "of": a.get("target") or "", "at": a["created_at"]}
                       for a in app.state.audit_for(me, store.list_audit(limit=100))]}

    @app.post("/app/data/rule/{rid}/remove", include_in_schema=False)
    async def app_remove_rule(request: Request, rid: int):
        """Take back a standing answer to a permission request: from then on it is asked again."""
        app_need(request, mutate=True)
        status, got = await api(request, "DELETE", f"/api/permissions/rules/{rid}")
        if status >= 400:
            raise HTTPException(status, err(status, got) or "not removed")
        return {"ok": True}

    @app.post("/app/data/unlock", include_in_schema=False)
    async def app_unlock(request: Request):
        """Release a lock an agent holds (a lead, an admin, or the owner of the agent that holds it)."""
        app_need(request, mutate=True)
        resource = str((await request.json()).get("resource") or "")
        status, got = await api(request, "DELETE", "/api/locks", params={"resource": resource})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "not released")
        return {"ok": True}

    @app.get("/app/data/account", include_in_schema=False)
    async def app_account(request: Request):
        """What is this person's: their tokens (never the secret, which is shown once when made) and laptops;
        and who is here, with the invites when the person is an admin."""
        me = app_need(request)
        person = me["kind"] == "human"
        machines = (await api(request, "GET", "/api/machines"))[1] if person else []
        status, people = await api(request, "GET", "/api/people")
        invites = (await api(request, "GET", "/api/invites"))[1] if me.get("admin") else None
        told = (await api(request, "GET", "/api/alerts"))[1] if me.get("admin") else None
        return {
            "me": {"name": me["name"], "access": me.get("access") or "", "admin": bool(me.get("admin"))},
            "url": public_url(request), "access": list(ACCESS), "laptops_allowed": not request.app.state.no_laptops(),
            "tokens": [{"id": t["id"], "name": t.get("name") or "", "made": t["created_at"], "used": t.get("last_used")}
                       for t in (store.list_person_tokens(me["name"]) if person else [])],
            "laptops": [{"name": m["name"], "online": bool(m["online"]), "seen": m.get("last_seen")}
                        for m in machines if isinstance(m, dict) and m.get("owner") == me["name"]
                        and not m.get("hosted")],
            "people": [{"name": x["name"], "access": x.get("access") or "", "emails": x.get("emails") or [],
                        "agents": len(x.get("agents") or []), "laptops": x.get("laptops") or [],
                        "operator": bool(x.get("operator")), "gone": bool(x.get("disabled")),
                        "waiting": bool(x.get("waiting")), "projects": x.get("projects") or []}
                       for x in (people if status < 400 and isinstance(people, list) else [])],
            "alerts": told.get("channels") if isinstance(told, dict) else None,
            "projects": [w["name"] for w in store.list_workspaces()] if me.get("admin") else [],
            "invites": None if not isinstance(invites, dict) else {
                "google": bool(invites.get("google")),
                "list": [{"id": i["id"], "email": i["email"], "access": i["access"], "by": i.get("invited_by") or "",
                          "at": i["created_at"], "as": i.get("accepted_by") or "",
                          "open": not i.get("accepted_at") or i["email"].startswith("@")}
                         for i in invites.get("invites") or []]}}

    @app.get("/app/data/connections", include_in_schema=False)
    async def app_connections(request: Request):
        """The tools this hub uses (admins): secrets only as 'set'."""
        app_need(request)
        status, got = await api(request, "GET", "/api/connections")
        if status >= 400:
            raise HTTPException(status, err(status, got) or "only an admin sets connections")
        return got

    @app.post("/app/data/connections/{kind}/{what}", include_in_schema=False)
    async def app_connection_do(request: Request, kind: str, what: str):
        """save (the fields given), remove, or test one connection; the hub's API checks the admin."""
        app_need(request, mutate=True)
        body = await request.json() if what == "save" else None
        k = quote(kind, safe="")
        calls = {"save": ("PUT", f"/api/connections/{k}"), "remove": ("DELETE", f"/api/connections/{k}"),
                 "test": ("POST", f"/api/connections/{k}/test")}
        if what not in calls:
            raise HTTPException(404, "unknown change")
        method, path = calls[what]
        status, got = await (api(request, method, path, json={"values": (body or {}).get("values") or {}})
                             if what == "save" else api(request, method, path))
        if status >= 400:
            raise HTTPException(status, err(status, got) or "that did not happen")
        return got

    @app.get("/app/data/my-connections", include_in_schema=False)
    async def app_my_connections(request: Request):
        """This person's own LinkedIn, Facebook Page and Instagram."""
        app_need(request)
        status, got = await api(request, "GET", "/api/me/connections")
        if status >= 400:
            raise HTTPException(status, err(status, got) or "not here")
        return got

    @app.post("/app/data/my-connections/{kind}/{what}", include_in_schema=False)
    async def app_my_connection_do(request: Request, kind: str, what: str):
        """save, remove or test one of this person's own accounts."""
        app_need(request, mutate=True)
        body = await request.json() if what == "save" else None
        k = quote(kind, safe="")
        calls = {"save": ("PUT", f"/api/me/connections/{k}"), "remove": ("DELETE", f"/api/me/connections/{k}"),
                 "test": ("POST", f"/api/me/connections/{k}/test")}
        if what not in calls:
            raise HTTPException(404, "unknown change")
        method, path = calls[what]
        status, got = await (api(request, method, path, json={"values": (body or {}).get("values") or {}})
                             if what == "save" else api(request, method, path))
        if status >= 400:
            raise HTTPException(status, err(status, got) or "that did not happen")
        return got

    @app.post("/app/data/account/{what}", include_in_schema=False)
    async def app_account_do(request: Request, what: str):
        """One change to what is this person's or to who is here: token (a new one, shown this once),
        token-revoke, laptop (its token, shown this once), laptop-remove, invite, invite-remove, access, remove.
        The hub's API decides who may do which."""
        app_need(request, mutate=True)
        body = await request.json()
        name = str(body.get("name") or "").strip()
        calls = {
            "token": ("POST", "/api/me/tokens", {"name": name}),
            "token-revoke": ("DELETE", f"/api/me/tokens/{int(body.get('id') or 0)}", None),
            "laptop": ("POST", "/api/machines", {"name": name}),
            "laptop-remove": ("DELETE", f"/api/machines/{quote(name, safe='')}", None),
            "invite": ("POST", "/api/invites", {"email": str(body.get("email") or "").strip(),
                                                "access": str(body.get("access") or "developer"), "name": name}),
            "invite-remove": ("DELETE", f"/api/invites/{int(body.get('id') or 0)}", None),
            "access": ("PUT", f"/api/people/{quote(name, safe='')}", {"access": str(body.get("access") or "")}),
            "remove": ("DELETE", f"/api/people/{quote(name, safe='')}", None),
            "alert-test": ("POST", "/api/alerts/test", {}),
            "projects": ("PUT", f"/api/people/{quote(name, safe='')}/projects",
                         {"projects": [x.strip() for x in str(body.get("projects") or "").split(",") if x.strip()]}),
        }
        if what not in calls:
            raise HTTPException(404, "unknown change")
        if what in ("laptop", "laptop-remove", "access", "remove", "projects") and not name:
            raise HTTPException(422, "it needs a name")
        method, path, payload = calls[what]
        status, got = await (api(request, method, path, json=payload) if payload is not None
                             else api(request, method, path))
        if status >= 400:
            raise HTTPException(status, err(status, got) or "that did not happen")
        made = got if isinstance(got, dict) else {}
        # the one time a secret is shown: to the person who just made it, on their own screen
        if what == "alert-test":        # how each channel took it, in words
            return {"ok": True, "token": None, "name": "", "email": None,
                    "sent": {k: str(v) for k, v in made.items()}}
        return {"ok": True, "token": made.get("token") if what in ("token", "laptop") else None,
                "name": made.get("name") or name, "email": made.get("email")}

    @app.post("/app/data/design", include_in_schema=False)
    async def app_ask_design(request: Request):
        """Ask the FDE for the project's design (again): its three documents, from the code as it stands
        and from what the person wants looked at."""
        app_need(request, mutate=True)
        body = await request.json()
        ws = room_ws(str(body.get("room") or ""))
        if not ws:
            raise HTTPException(404, "this room is not a project")
        status, got = await api(request, "POST", f"/api/workspaces/{quote(ws, safe='')}/design",
                                json={"inputs": str(body.get("inputs") or "")[:8000]})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "the design was not asked for")
        return {"ok": True}

    @app.post("/app/data/doc/{aid}/change-request", include_in_schema=False)
    async def app_doc_change(request: Request, aid: int):
        """Ask the forward deployed engineer what the current version of a document changes in the planned work."""
        app_need(request, mutate=True)
        status, got = await api(request, "POST", f"/api/artifacts/{aid}/change-request")
        if status >= 400:
            raise HTTPException(status, err(status, got) or "not asked")
        return {"ok": True}

    @app.get("/app/data/progress", include_in_schema=False)
    async def app_progress(request: Request, room: str):
        """How far the project is: its tasks by state, its pace, what its agents spent and how much of that
        was wasted, its sandbox runs, what was deployed, and when GitHub last told the hub about its repository."""
        app_need(request)
        ws = room_ws(room)
        if not ws:
            raise HTTPException(404, "this room is not a project")
        prog, box = store.progress(ws), store.sandbox_summary(ws) or {}
        repo, tok = (store.require_workspace(ws).get("repo") or ""), prog.get("tokens") or {}
        heard = next((float(m["value"]) for m in store.recall("agentcollab", f"webhook:{repo.lower()}")), None)
        return {"percent": prog.get("percent_done") or 0, "by": prog.get("by_status") or {}, "repo": repo,
                "webhook_at": heard, "week": prog.get("finished_last_7d") or 0,
                "cycle": prog.get("cycle_time_hours") or {}, "quality": prog.get("quality") or {},
                "tokens": {"total": tok.get("total_tokens") or 0, "waste": tok.get("waste_pct") or 0,
                           "estimated": bool(tok.get("estimated")),
                           "agents": [{"name": n, "tokens": x.get("tokens") or 0, "waste": x.get("waste_pct") or 0,
                                       "cost": x.get("cost_usd") or 0}
                                      for n, x in sorted((tok.get("agents") or {}).items(),
                                                         key=lambda kv: -(kv[1].get("tokens") or 0))[:20]]},
                "sandbox": {k: box.get(k) or 0 for k in ("runs", "passed", "failed", "error", "by_reviewers")},
                "deploys": [{"env": d.get("environment") or "", "status": d.get("status") or "",
                             "at": d.get("created_at"),
                             "url": d["url"] if str(d.get("url") or "").startswith("https://") else ""}
                            for d in store.list_deployments(ws)[:8]]}

    @app.get("/app/data/consult", include_in_schema=False)
    async def app_consults(request: Request, room: str):
        """The consulting questions of a project, newest first: who asked, where each stands, and the document
        that answers it."""
        me = app_need(request)
        ws = room_ws(room)
        if not ws:
            raise HTTPException(404, "this room is not a project")
        out = []
        for t in store.list_tasks(room=room):
            if t["kind"] == "consult":
                doc = (t["plan"] or {}).get("doc") or {}
                asked = t["detail"].split("\n\n" + consult.ANSWER_IS)[0].split("\n\n" + consult.SIM_MARK)[0]
                asked = asked.split("\n\n" + intake.SCOPE_HEAD)[0].split(":\n", 1)[-1]
                out.append({"id": t["id"], "question": asked[:4000], "by": t["created_by"], "at": t["created_at"],
                            "status": t["status"], "who": t["claimed_by"] or "", "doc": doc.get("artifact"),
                            "sim": doc.get("simulation"), "simulate": consult.SIM_MARK in t["detail"],
                            "led_to": doc.get("led_to"), "deck": bool(doc.get("deck")),
                            "says": (t["result"] or "")[:600] if t["status"] == "done" else ""})
        return {"can": bool(me.get("decides")), "asked": out[::-1]}

    @app.get("/app/data/coach", include_in_schema=False)
    async def app_coach(request: Request):
        """The coach's opening for this person."""
        app_need(request)
        status, got = await api(request, "GET", "/api/coach")
        if status >= 400:
            raise HTTPException(status, err(status, got) or "the coach is not here")
        return got

    @app.post("/app/data/coach", include_in_schema=False)
    async def app_coach_talk(request: Request):
        """What the person said to the coach. A question the coach leaves is answered from the board."""
        me = app_need(request, mutate=True)
        body = await request.json()
        text, room = str(body.get("text") or "")[:8000], str(body.get("room") or "")
        status, got = await api(request, "POST", "/api/coach", json={"text": text, "room": room})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "the coach could not answer")
        if got.get("fallback"):
            s = q_look(me, room)
            here = room if room and store.get_room(room) else ""

            def task_of(tid: int) -> dict | None:
                t = store.get_task(tid)
                return t if t and (not here or t["room"] == here) else None
            got["say"] = agentq.answer(text[:500], s, task_of)
        return got

    @app.get("/app/data/posts", include_in_schema=False)
    async def app_posts(request: Request, room: str):
        """A project's social posts: drafts to approve, what is approved and when it goes out, what was posted."""
        me = app_need(request)
        ws = room_ws(room)
        if not ws:
            raise HTTPException(404, "this room is not a project")
        status, got = await api(request, "GET", f"/api/workspaces/{quote(ws, safe='')}/posts")
        if status >= 400:
            raise HTTPException(status, err(status, got) or "no posts")
        return {"can": bool(me.get("decides")), "posts": got}

    @app.post("/app/data/posts/report", include_in_schema=False)
    async def app_posts_report(request: Request):
        app_need(request, mutate=True)
        ws = room_ws(str((await request.json()).get("room") or ""))
        if not ws:
            raise HTTPException(404, "no such project")
        status, got = await api(request, "POST", f"/api/workspaces/{quote(ws, safe='')}/posts/report")
        if status >= 400:
            raise HTTPException(status, err(status, got) or "no report")
        return got

    @app.post("/app/data/posts/{pid}/image", include_in_schema=False)
    async def app_post_image(request: Request, pid: int):
        """A picture of the person's own for one post, sent as the body."""
        app_need(request, mutate=True)
        data = b""
        async for chunk in request.stream():
            data += chunk
            if len(data) > 8 * 1024 * 1024 + 1:
                raise HTTPException(413, "the image is larger than 8 MB")
        status, got = await api(request, "POST", f"/api/posts/{pid}/image", content=data,
                                headers_extra={"content-type": "application/octet-stream"})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "the picture was not taken")
        return got

    @app.post("/app/data/posts/{pid}/{what}", include_in_schema=False)
    async def app_post_do(request: Request, pid: int, what: str):
        """approve, reject, retry, edit (text, at, image_url, link) or card (words, style) one post."""
        app_need(request, mutate=True)
        body = await request.json()
        if what == "edit":
            status, got = await api(request, "PUT", f"/api/posts/{pid}", json={
                k: body[k] for k in ("text", "at", "image_url", "link", "owner") if k in body})
        elif what == "card":
            status, got = await api(request, "POST", f"/api/posts/{pid}/card", json={
                k: body[k] for k in ("words", "style") if k in body})
        elif what in ("approve", "reject", "retry"):
            status, got = await api(request, "POST", f"/api/posts/{pid}/{what}")
        else:
            raise HTTPException(404, "unknown change")
        if status >= 400:
            raise HTTPException(status, err(status, got) or "that did not happen")
        return got

    @app.post("/app/data/consult/intake", include_in_schema=False)
    async def app_consult_intake(request: Request):
        """What a request reads as, and what to settle before it starts (the hub's intake)."""
        app_need(request)
        body = await request.json()
        ws = room_ws(str(body.get("room") or ""))
        if not ws:
            raise HTTPException(404, "no such project")
        status, got = await api(request, "POST", f"/api/workspaces/{quote(ws, safe='')}/consult/intake",
                                json={"question": str(body.get("question") or "")[:8000],
                                      "domain": str(body.get("domain") or "")[:60]})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "no intake")
        return got

    @app.post("/app/data/intake", include_in_schema=False)
    async def app_intake(request: Request):
        """What a new project's request reads as, and the questions to settle, before the project exists."""
        app_need(request)
        body = await request.json()
        status, got = await api(request, "POST", "/api/intake", json={
            "question": str(body.get("text") or "")[:8000], "kind": str(body.get("kind") or "")[:20],
            "domain": str(body.get("domain") or "")[:60]})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "no intake")
        return got

    @app.post("/app/data/intake/draft", include_in_schema=False)
    async def app_intake_draft(request: Request):
        """A fuller brief drafted by the hub's model, to read and change."""
        app_need(request, mutate=True)
        body = await request.json()
        status, got = await api(request, "POST", "/api/intake/draft", json={
            "question": str(body.get("text") or "")[:8000], "kind": str(body.get("kind") or "")[:20],
            "client": str(body.get("client") or "")[:200], "domain": str(body.get("domain") or "")[:60],
            "numbers": str(body.get("numbers") or "")[:1000],
            "answers": body.get("answers") if isinstance(body.get("answers"), dict) else {}})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "no draft")
        return got

    @app.post("/app/data/consult", include_in_schema=False)
    async def app_ask_consult(request: Request):
        """Ask a consulting question in a project."""
        app_need(request, mutate=True)
        body = await request.json()
        ws = room_ws(str(body.get("room") or ""))
        if not ws:
            raise HTTPException(404, "no such project")
        status, got = await api(request, "POST", f"/api/workspaces/{quote(ws, safe='')}/consult",
                                json={"question": str(body.get("question") or ""),
                                      "simulate": bool(body.get("simulate")),
                                      "answers": body.get("answers") if isinstance(body.get("answers"), dict)
                                      else {}, "kind": str(body.get("kind") or "")[:20]})
        if status >= 400:
            raise HTTPException(status if status in (403, 404, 409) else 422, err(status, got) or "not asked")
        return {"id": got["id"]}

    @app.post("/app/data/consult/{tid}/build", include_in_schema=False)
    async def app_build_consult(request: Request, tid: int):
        """Build what a consulting answer recommends: its recommendation and next steps become a requirement, with
        the answer (and its simulation) attached, for the forward deployed engineer to design and plan; and the
        question says which plan it led to."""
        app_need(request, mutate=True)
        t = store.require_task(tid)
        doc = (t["plan"] or {}).get("doc") or {}
        if t["kind"] != "consult" or t["status"] != "done" or not doc.get("artifact"):
            raise HTTPException(409, "only an answered consulting question can be built")
        if doc.get("led_to"):
            raise HTTPException(409, f"this answer already led to plan #{doc['led_to']}")
        art = store.require_artifact(doc["artifact"])
        text = store.get_version(art["id"], art["current_version"])["text"]

        def part(head: str) -> str:
            m = re.search(rf"^## {head}[^\n]*\n(.+?)(?=^## |\Z)", text, re.S | re.M)
            return m.group(1).strip()[:3000] if m else ""
        asked = t["title"].split(": ", 1)[-1]
        detail = (f"Build what consulting answer #{tid} recommends. Its document “{art['name']}” is attached: read "
                  "it whole before you design, and keep to its recommendation; where the design must depart from "
                  "it, say so in the plan's summary.\n\n"
                  + (f"Recommendation:\n{part('Recommendation')}\n\n" if part("Recommendation") else "")
                  + (f"Next steps:\n{part('Next steps')}\n" if part("Next steps") else ""))
        status, got = await api(request, "POST", "/api/requirements", json={
            "room": t["room"], "title": asked[:160], "detail": detail, "workspace": t["workspace"],
            "artifacts": [a for a in (doc["artifact"], doc.get("simulation")) if a]})
        if status >= 400 or not isinstance(got, dict) or "id" not in got:
            raise HTTPException(status if status in (403, 404, 409) else 422, err(status, got) or "not started")
        store.update_task(tid, plan=json.dumps({**(t["plan"] or {}), "doc": {**doc, "led_to": got["id"]}}))
        store.note(tid, f"led to plan #{got['id']}")
        await events.emit("task", store.require_task(tid))
        return {"plan": got["id"]}

    @app.get("/app/data/twin", include_in_schema=False)
    async def app_twin(request: Request, room: str):
        """What of the project is mirrored in Jira and Confluence, and how the mirror is set."""
        me = app_need(request)
        ws = room_ws(room)
        if not ws:
            raise HTTPException(404, "this room is not a project")
        status, t = await api(request, "GET", f"/api/workspaces/{quote(ws, safe='')}/twin")
        if status >= 400 or not isinstance(t, dict) or "links" not in t:
            return {"ready": False, "why": (t.get("detail") if isinstance(t, dict) else "") or "No data.",
                    "can": bool(me.get("decides"))}
        cfg = t.get("config") or {}
        jira, conf, last = cfg.get("jira") or {}, cfg.get("confluence") or {}, t.get("last") or None
        return {"ready": True, "can": bool(me.get("decides")),
                "jira": {"connected": bool((t.get("jira") or {}).get("connected")),
                         "site": (t.get("jira") or {}).get("site") or "", "project": jira.get("project") or "",
                         "label": jira.get("import_label") or ""},
                "confluence": {"connected": bool((t.get("confluence") or {}).get("connected")),
                               "site": (t.get("confluence") or {}).get("site") or "",
                               "space": conf.get("space") or "", "parent": str(conf.get("parent") or "")},
                "last": None if not last else {"at": last.get("at"), "created": last.get("created") or 0,
                                               "updated": last.get("updated") or 0,
                                               "imported": last.get("imported") or 0,
                                               "errors": [str(e)[:300] for e in last.get("errors") or []][:8]},
                "links": [{"system": x.get("system") or "", "local": str(x.get("local") or ""),
                           "remote": str(x.get("remote") or ""), "url": x.get("url") or "",
                           "state": x.get("state") or "", "pending": bool(x.get("pending")),
                           "error": (x.get("error") or "")[:300]} for x in (t.get("links") or [])[:200]]}

    @app.post("/app/data/twin", include_in_schema=False)
    async def app_twin_set(request: Request):
        """Set where the project is mirrored (a Jira project, a Confluence space), or (sync) mirror it now."""
        app_need(request, mutate=True)
        body = await request.json()
        ws = room_ws(str(body.get("room") or ""))
        if not ws:
            raise HTTPException(404, "this room is not a project")
        if body.get("sync"):
            status, got = await api(request, "POST", f"/api/workspaces/{quote(ws, safe='')}/twin/sync")
        else:
            # what the request does not name stays as it is: naming a space must not unset the Jira project.
            # A part named with an empty key is taken away.
            old = store.require_workspace(ws)["twin"] or {}
            twin = {k: v for k, v in old.items() if k in ("jira", "confluence")}
            if "project" in body:
                twin.pop("jira", None)
                if str(body.get("project") or "").strip():
                    twin["jira"] = {**(old.get("jira") or {}), "project": str(body["project"]).strip(),
                                    "import_label": str(body.get("label") or "").strip()}
            if "space" in body:
                twin.pop("confluence", None)
                if str(body.get("space") or "").strip():
                    twin["confluence"] = {**(old.get("confluence") or {}), "space": str(body["space"]).strip(),
                                          "parent": str(body.get("parent") or "").strip()}
            status, got = await api(request, "PUT", f"/api/workspaces/{quote(ws, safe='')}", json={"twin": twin})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "that did not happen")
        return {"ok": True}

    @app.post("/app/data/agent", include_in_schema=False)
    async def app_register_agent(request: Request):
        """Register one agent that a person starts themselves, where no laptop daemon does it for them. Its
        token is in the answer this once, with the command that starts it."""
        from .roles import PRESET_RUNTIME
        app_need(request, mutate=True)
        body = await request.json()
        ws, preset = room_ws(str(body.get("room") or "")), str(body.get("preset") or "claude")
        if not ws:
            raise HTTPException(404, "this room is not a project")
        if preset not in PRESET_RUNTIME:
            raise HTTPException(422, f"the CLI is one of: {', '.join(sorted(PRESET_RUNTIME))}")
        role = str(body.get("role") or "")
        name = str(body.get("name") or "").strip() or f"{ws}-{role}"
        status, got = await api(request, "POST", "/api/agents", json={
            "name": name, "runtime": PRESET_RUNTIME[preset], "roles": [role], "workspaces": [ws]})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "not registered")
        return {"name": got["agent"]["name"], "token": got["token"], "url": public_url(request),
                "start": f"agentcollab worker --preset {preset} --repo . --workspace {ws}"
                         + (" --ask-permission" if preset == "claude" else "")}

    @app.get("/app/data/actors", include_in_schema=False)
    async def app_actors(request: Request):
        """Who is who, so the page can show each name with the same face everywhere: a person (with their access),
        the FDE, an orchestrator, a reviewer, a builder (with its role), and the hub itself, which speaks for
        merges, CI, pull requests and the rules."""
        from .hub import HUB
        from .tree import role_of, title
        me = app_need(request)
        out = {HUB: {"type": "hub", "word": "Hub"}}
        for a in store.list_agents():
            if a["kind"] == "human":
                out[a["name"]] = {"type": "person", "word": (a.get("access") or "person").capitalize()}
                continue
            caps, role = a.get("capabilities") or [], role_of(a)
            if role == "techlead":
                kind, word = "techlead", "Tech lead"
            elif role == "architect" or ("plan" in caps and role in ("other", "backend")):
                kind, word = "architect", "Forward deployed engineer"
            elif "orchestrate" in caps:
                kind, word = "orchestrator", "Orchestrator"
            elif role == "reviewer" or ("review" in caps and "code" not in caps):
                kind, word = "reviewer", "Reviewer"
            else:
                kind, word = "builder", title(role) if role != "other" else "Agent"
            out[a["name"]] = {"type": kind, "word": word}
        return {"me": me["name"], "actors": out}

    @app.post("/app/data/room", include_in_schema=False)
    async def app_new_room(request: Request):
        """A room that is not a project: a place to talk, and to give agents tasks that belong to no repository."""
        app_need(request, mutate=True)
        body = await request.json()
        name = str(body.get("name") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+", name):
            raise HTTPException(422, "a room's name is letters, digits, dots, dashes and underscores, with no spaces")
        status, got = await api(request, "POST", "/api/rooms", json={"name": name,
                                                                    "topic": str(body.get("topic") or "")[:300]})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "the room was not made")
        return {"room": name}

    @app.get("/app/data/changes", include_in_schema=False)
    async def app_changes(request: Request, room: str):
        """What is being changed right now in a room: the tasks with a branch, a pull request or work under way,
        and the documents with a version waiting to be approved."""
        app_need(request)
        store.require_room(room)
        ws = room_ws(room)
        status, got = await api(request, "GET", "/api/changes", params={"workspace": ws} if ws else {})
        got = got if status < 400 and isinstance(got, dict) else {}
        return {"tasks": [{"id": t["id"], "title": t["title"], "kind": t["kind"], "status": t["status"],
                           "who": t.get("claimed_by") or "", "branch": t.get("branch") or "",
                           "pr": t.get("pr_number"), "ci": t.get("ci_status") or "",
                           "review": t.get("review_verdict") or "", "live": bool(t.get("has_live_diff")),
                           "at": t.get("live_diff_at") or t["updated_at"]}
                          for t in got.get("tasks") or [] if t["room"] == room],
                "docs": [{"id": d["artifact"], "name": d["name"], "version": d["version"], "by": d["author"],
                          "summary": (d.get("summary") or "")[:200], "at": d["created_at"]}
                         for d in got.get("documents") or [] if not ws or d.get("workspace") == ws]}

    @app.post("/app/data/signout", include_in_schema=False)
    async def app_sign_out(request: Request):
        """End this browser's sign-in. A Google sign-in ends here; a person's own token stays valid elsewhere."""
        app_need(request, mutate=True)
        if request.cookies.get(COOKIE):
            store.end_login(request.cookies[COOKIE])
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(COOKIE)
        return resp

    @app.get("/app/data/chat", include_in_schema=False)
    async def app_chat(request: Request, room: str, after: int = 0):
        """A room's conversation: the last 200 messages, or those after one the page already has."""
        app_need(request)
        store.require_room(room)
        kind = kinds()
        rows = store.list_messages(room, after=after, limit=200) if after else store.list_messages(room, limit=200)
        return {"room": room, "messages": [
            {"id": m["id"], "who": m["sender"], "kind": m["kind"], "text": m["text"], "at": m["created_at"],
             "person": kind.get(m["sender"]) == "human"} for m in rows]}

    @app.post("/app/data/say", include_in_schema=False)
    async def app_say(request: Request):
        app_need(request, mutate=True)
        body = await request.json()
        room, text = str(body.get("room") or ""), str(body.get("text") or "").strip()
        if not text:
            raise HTTPException(422, "write something to send")
        status, got = await api(request, "POST", f"/api/rooms/{room}/messages", json={"text": text[:20000]})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "not sent")
        return {"id": got.get("id") if isinstance(got, dict) else None}

    DOC_KINDS = ("brd", "email", "notes", "spec", "review", "slides", "doc", "skill")

    @app.get("/app/data/options", include_in_schema=False)
    async def app_options(request: Request):
        """What the forms of the new view offer: the ready-made teams, this person's laptops that report now,
        the kinds of document, how large a file may be, and whether what this person adds counts at once."""
        me = app_need(request)
        from .roles import library
        return {"teams": [{"key": t["key"], "title": t["title"], "about": t["about"], "agents": len(t["members"])}
                          for t in library()["teams"]],
                "laptops": [m["name"] for m in my_laptops(me)], "kinds": [k for k in DOC_KINDS if k != "skill"],
                "add_kinds": list(DOC_KINDS),
                "upload_mb": int(os.environ.get("AGENTCOLLAB_MAX_UPLOAD_MB", "25")), "decides": bool(me.get("decides")),
                "github": bool(getattr(request.app.state, "github", None) and request.app.state.github.enabled)}

    @app.post("/app/data/project", include_in_schema=False)
    async def app_new_project(request: Request):
        """A project: its repository and room, then who builds it (the hub's own agents up to a number, or a
        ready-made team started on a laptop). What it should build is asked for after its documents are in
        (/app/data/start), so the plan is written with them. `done` and `notes` say what happened and what did
        not: a project that was created is never reported as a failure because a later step was."""
        me = app_need(request, mutate=True)
        body = await request.json()
        name, repo = str(body.get("name") or "").strip(), str(body.get("repo") or "").strip()
        team, laptop = str(body.get("team") or ""), str(body.get("laptop") or "")
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+", name):
            raise HTTPException(422, "a project's name is letters, digits, dots, dashes and underscores, "
                                     "with no spaces")
        made_repo = None
        if not repo and body.get("new_repo"):     # a new private repository on their GitHub, made for it now
            status, got = await api(request, "POST", "/api/github/repos", json={
                "name": name, "description": str(body.get("about") or "")[:300]})
            if status >= 400:
                raise HTTPException(status, f"The repository was not made, so neither was the project: "
                                            f"{err(status, got)}")
            repo, made_repo = got["repo"], got
        if not repo:                    # research, a campaign or advice: no code, so no repository (one can come later)
            repo = f"local/{name}"
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+", repo):
            raise HTTPException(422, "the repository is written owner/name, as in mahi80/shop")
        if team and laptop not in [m["name"] for m in my_laptops(me)]:
            raise HTTPException(422, "a team is started on one of your laptops, and none of that name is "
                                     "reporting now: let the hub run the agents, or add the team later")
        status, got = await api(request, "POST", "/api/workspaces", json={
            "name": name, "repo": repo, "ci_required": bool(body.get("ci", True))})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "the project was not created")
        done, notes = [f"Project {name} created" + ("" if repo.startswith("local/") else f" for {repo}")], []
        if made_repo:
            done.insert(0, f"Private repository {repo} " + ("made on GitHub" if made_repo["created_now"]
                                                            else "was already on GitHub: the project uses it"))
            if made_repo.get("needs_access"):
                notes.append(made_repo["needs_access"])
        if team:
            status, got = await api(request, "POST", "/api/library/team", json={
                "team": team, "workspace": name, "prefix": f"{name}-"})
            if status >= 400:
                notes.append(f"Its team was not created: {err(status, got)}")
            else:
                await started(request, got["agents"], name, laptop)
                done.append(f"{len(got['agents'])} agents started on {laptop}")
        try:
            most = max(0, min(16, int(body.get("max_agents") or 0)))
        except (TypeError, ValueError):
            most = 0
        if most:
            status, got = await api(request, "PUT", f"/api/workspaces/{quote(name, safe='')}/staffing",
                                    json={"max_agents": most})
            if status >= 400:
                notes.append(f"The hub was not let to run its agents: {err(status, got)}")
            else:
                done.append(f"The hub runs up to {most} agents at once")
        return {"room": name, "done": done, "notes": notes}

    @app.post("/app/data/docs", include_in_schema=False)
    async def app_add_doc(request: Request):
        """A document for the project (a BRD, an email, notes…), as the classic Docs tab adds one."""
        me = app_need(request, mutate=True)
        body = await request.json()
        room, name = str(body.get("room") or ""), str(body.get("name") or "").strip()
        kind = str(body.get("kind") or "doc")
        ws = room_ws(room)
        if not ws:
            raise HTTPException(404, "no such project")
        if not name or kind not in DOC_KINDS or not body.get("content_b64"):
            raise HTTPException(422, "a document needs a name, a kind and a file")
        status, got = await api(request, "POST", "/api/artifacts", json={
            "name": name[:200], "kind": kind, "workspace": ws, "filename": str(body.get("filename") or name)[:200],
            "content_b64": str(body["content_b64"]), "summary": str(body.get("summary") or "")[:500]})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "not added")
        return {"id": got["id"], "name": got["name"], "waits": not me.get("decides")}

    @app.post("/app/data/start", include_in_schema=False)
    async def app_start(request: Request):
        """What the project should build, with the documents to read first: an agent that can plan drafts the
        design and the tasks, and nothing starts until a person approves them."""
        app_need(request, mutate=True)
        body = await request.json()
        room, text = str(body.get("room") or ""), str(body.get("text") or "").strip()
        ws = room_ws(room)
        if not ws:
            raise HTTPException(404, "no such project")
        if not text:
            raise HTTPException(422, "say what it should build")
        ids = [int(i) for i in (body.get("artifacts") or []) if isinstance(i, int)]
        if body.get("staged"):      # in stages, a gate between each: discovery, design, build, verify, release
            status, got = await api(request, "POST", f"/api/workspaces/{quote(ws, safe='')}/start",
                                    json={"requirement": text[:20000], "artifacts": ids})
        else:
            status, got = await api(request, "POST", "/api/requirements", json={
                "room": room, "title": text.splitlines()[0][:80], "detail": text[:20000], "workspace": ws,
                "artifacts": ids})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "not asked")
        return {"ok": True}

    @app.get("/app/data/docs", include_in_schema=False)
    async def app_docs(request: Request, room: str):
        """The project's documents, the design first: what each is, its current version and who wrote it."""
        app_need(request)
        ws = room_ws(room)
        if not ws:
            return {"room": room, "docs": []}
        from . import design
        docs = store.list_artifacts(ws)
        first = [d["id"] for k in design.KEYS if (d := design.find(docs).get(k))]
        docs.sort(key=lambda a: first.index(a["id"]) if a["id"] in first else len(first))
        out = []
        for a in docs:
            vs = a.get("versions") or []
            cur = next((v for v in vs if v["status"] == "current"), vs[-1] if vs else None)
            out.append({"id": a["id"], "name": a["name"], "kind": a["kind"], "design": a["id"] in first,
                        "versions": len(vs), "version": cur["version"] if cur else None,
                        "by": cur["author"] if cur else "", "at": cur["created_at"] if cur else None,
                        "summary": (cur.get("summary") or "")[:300] if cur else "",
                        "proposed": sum(1 for v in vs if v["status"] == "proposed")})
        return {"room": room, "docs": out}

    @app.get("/app/data/doc/{aid}", include_in_schema=False)
    async def app_doc(request: Request, aid: int, version: int | None = None):
        """One document's text, the current version or the one asked for."""
        app_need(request)
        params = {"limit": 400000, **({"version": version} if version else {})}
        status, got = await api(request, "GET", f"/api/artifacts/{aid}/text", params=params)
        if status >= 400:
            raise HTTPException(status, err(status, got) or "not found")
        a = store.require_artifact(aid)
        text = got.get("text") if isinstance(got, dict) else str(got)
        from .docview import is_markdown
        shown = store.get_version(aid, version)
        return {"id": aid, "name": a["name"], "kind": a["kind"], "text": (text or "")[:400000],
                "version": shown["version"] if shown else None,
                "can_edit": bool(shown and is_markdown(shown["filename"]) and a["kind"] != "skill"),
                "versions": [{"version": v["version"], "status": v["status"], "by": v["author"],
                              "at": v["created_at"], "summary": (v.get("summary") or "")[:200]}
                             for v in a.get("versions") or []]}

    @app.get("/app/data/doc/{aid}/export", include_in_schema=False)
    async def app_doc_export(request: Request, aid: int, version: int | None = None):
        """The document as a deck or a PDF to download: `?as=pptx` or `?as=pdf`."""
        app_need(request)
        return await asyncio.to_thread(app.state.exported, aid, request.query_params.get("as", "pptx"), version)

    @app.post("/app/data/doc/{aid}/edit", include_in_schema=False)
    async def app_edit_doc(request: Request, aid: int):
        """A person's own version of a document: what they typed, kept as its next version (it counts at once
        for a lead or an admin, and waits for one otherwise, as in the classic view)."""
        me = app_need(request, mutate=True)
        body = await request.json()
        store.require_artifact(aid)
        text = str(body.get("text") or "").replace("\r\n", "\n")
        if not text.strip():
            raise HTTPException(422, "an empty document is not saved")
        status, got = await api(request, "POST", f"/api/artifacts/{aid}/versions", json={
            "text": text, "filename": store.get_version(aid)["filename"],
            "summary": str(body.get("summary") or "").strip()[:200] or f"edited by {me['name']}"})
        if status >= 400:
            raise HTTPException(status, err(status, got) or "not saved")
        return {"version": got.get("version"), "waits": not me.get("decides")}

    def cut_diff(diff: str, most: int = 300000) -> dict:
        """A diff for the page: whole when it is of a size a page can show, else its start, saying so."""
        return {"diff": diff[:most], "cut": len(diff) > most}

    @app.get("/app/data/doc/{aid}/diff", include_in_schema=False)
    async def app_doc_diff(request: Request, aid: int, version: int | None = None, against: int | None = None):
        """What a version of a document changed, against the one before it or the one named."""
        app_need(request)
        params = {k: v for k, v in {"version": version, "against": against}.items() if v}
        status, d = await api(request, "GET", f"/api/artifacts/{aid}/diff", params=params)
        if status >= 400:
            raise HTTPException(status, err(status, d) or "no change to show")
        return {"title": f"Version {d['from']} to version {d['to']}", **cut_diff(d["diff"] or "")}

    @app.get("/app/data/task/{tid}/diff", include_in_schema=False)
    async def app_task_diff(request: Request, tid: int):
        """A task's change: its pull request's, its branch's, or what its agent has changed so far. With the
        sandbox runs that go with it."""
        app_need(request)
        status, d = await api(request, "GET", f"/api/tasks/{tid}/diff", params={"source": "auto"})
        if status >= 400:
            raise HTTPException(status, err(status, d) or "no change to show")
        runs = [{"who": who, "status": run["status"], "by": run["agent"], "at": run["created_at"],
                 "command": run["command"] or "start only", "output": (run["output"] or "")[-3000:]}
                for who, run in (("Sandbox run", d.get("sandbox")), ("Reviewer's own run", d.get("sandbox_review")))
                if run]
        return {"title": f"Task #{tid}", "source": d.get("source") or "", "branch": d.get("branch") or "",
                "base": d.get("base") or "", "pr": d.get("pr"), "note": d.get("note") or "", "runs": runs,
                **cut_diff(d.get("diff") or "")}

    @app.post("/app/data/decide/{aid}", include_in_schema=False)
    async def app_decide(request: Request, aid: int):
        """This person's answer to something that waits for them: an approval, or a permission request."""
        app_need(request, mutate=True)
        body = await request.json()
        asked = store.get_approval(aid)
        if not asked:
            raise HTTPException(404, f"nothing numbered {aid} waits")
        yes, why = bool(body.get("approve")), str(body.get("reason") or "")[:1000]
        if asked["kind"] == "question":             # one of its choices, or what the person typed
            said = str(body.get("answer") or "").strip()
            if not said:
                raise HTTPException(422, "pick one of the choices or type an answer")
            status, got = await api(request, "POST", f"/api/questions/{aid}/answer", json={"answer": said[:4000]})
        elif asked["kind"] == "permission":
            how = str(body.get("decision") or ("allow_once" if yes else "deny_once"))
            if how not in ("allow_once", "allow_always", "deny_once", "deny_always"):
                raise HTTPException(422, "allow or deny, once or always")
            status, got = await api(request, "POST", f"/api/permissions/{aid}/decide",
                                    json={"decision": how, "message": why})
        else:
            payload: dict = {"approve": yes, "reason": why}
            edited = body.get("plan")
            if edited is not None:              # a plan approved with its tasks changed by the person
                if asked["kind"] != "plan" or not yes or not isinstance(edited, list) or not edited \
                        or not all(isinstance(x, dict) and str(x.get("title") or "").strip() for x in edited):
                    raise HTTPException(422, "an edited plan is approved with at least one task, each with a title")
                payload.update(plan=edited, reason=why or "approved with edits")
            status, got = await api(request, "POST", f"/api/approvals/{aid}/decide", json=payload)
        if status >= 400:
            raise HTTPException(status, err(status, got) or "refused")
        return {"id": aid, "status": got.get("status") if isinstance(got, dict) else None}

    @app.get("/app/events", include_in_schema=False)
    async def app_events(request: Request):
        """What changed, as it changes: the kind of thing only (task, approval, message ...). The page asks for
        the data again; nothing of anybody's is in the stream itself."""
        app_need(request)
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        events.queues.add(q)

        async def stream():
            try:
                yield ": connected\n\n"
                while not await request.is_disconnected():
                    try:
                        type_, _ = await asyncio.wait_for(q.get(), 15)
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
                        continue
                    yield f"event: change\ndata: {type_}\n\n"
            finally:
                events.queues.discard(q)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})



    def q_look(me: dict, room: str) -> dict:
        """What Agent Q sees: the room's tasks when a room is open, else every room's; what waits for this person."""
        room = room if room and store.get_room(room) else ""
        needs = [a for a in waiting(me) if not room or a["room"] == room]
        tasks = [{**t, "stalled": app.state.stalled(t)} for t in store.list_tasks(room=room or None)
                 if sees(me, t["workspace"]) and sees(me, room_ws(t["room"]))]
        return agentq.look(tasks, needs)

    @app.get("/ui/q/ask", include_in_schema=False)
    async def q_ask(request: Request, text: str = "", room: str = ""):
        """Her answer to what a person typed: worked out from the board, no model asked."""
        s = q_look(need(request), room)
        here = room if room and store.get_room(room) else ""

        def task_of(tid: int) -> dict | None:       # a task the board does not show: only one of this room
            t = store.get_task(tid)
            return t if t and (not here or t["room"] == here) else None
        return JSONResponse({"mood": s["mood"], "reply": agentq.answer(text[:500], s, task_of)})

    async def started(request: Request, made: list[dict], ws: str, machine: str = "",
                      project: str = "") -> None:
        """What registering agents ends with on a laptop: its daemon is asked to start their workers (each gets its
        own token there). Without a laptop the app shows each token and the command that starts it."""
        del ws, project
        if machine:
            for m in made:
                await api(request, "PUT", f"/api/fleet/{quote(m['agent']['name'], safe='')}", json={
                    "machine": machine, "preset": m["preset"], "ask_permission": m["preset"] == "claude"})





    @app.get("/ui/diagram-frame", include_in_schema=False)
    async def diagram_frame(request: Request):
        """The page diagrams are drawn in. A diagram's text was written by a model; the page that draws it is
        loaded into a frame that has no origin (no cookie of this hub, no reach into the page around it) and
        may load nothing but the two scripts named here. It gets text and answers with a picture."""
        scripts = public_url(request) + "/static/"
        policy = (f"sandbox allow-scripts; default-src 'none'; script-src {scripts}; style-src 'unsafe-inline'; "
                  "img-src data:; font-src data:; base-uri 'none'; form-action 'none'")
        return HTMLResponse(
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Diagrams</title></head><body>'
            f'<script src="{escape(env.globals["asset"]["mermaid.tiny.js"])}"></script>'
            f'<script src="{escape(env.globals["asset"]["diagram-frame.js"])}"></script></body></html>',
            headers={"Content-Security-Policy": policy, "X-Content-Type-Options": "nosniff",
                     "Cache-Control": "public, max-age=300"})


