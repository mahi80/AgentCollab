"""The new front end at /app: static files the hub serves, and the JSON it reads with the browser's session."""

import re
from pathlib import Path

import httpx

import agentcollab

from .test_ui_home import signed_in

APP = Path(agentcollab.__file__).parent / "static" / "app"


def _seeded(admin, agent):
    admin.create_workspace("shop", "mahi80/shop")
    be = agent("shop-backend", "claude-code", ["code"], workspaces=["shop"])
    first = admin.create_task("shop", "Models", requires=["code"])
    second = admin.create_task("shop", "CSV export", requires=["code"], depends_on=[first["id"]])
    be.claim(task_id=first["id"])
    return be, first, second


def test_the_build_is_in_the_package_and_whole():
    page = (APP / "index.html").read_text(encoding="utf-8")
    assets = set(re.findall(r'"(/app/_next/[^"]+?\.(?:js|css))"', page))
    assert assets and all((APP / a[len("/app/"):]).is_file() for a in assets)
    assert "static/app/**/*" in (Path(agentcollab.__file__).parent.parent / "pyproject.toml").read_text()


def test_the_hub_serves_the_app_and_its_data_needs_a_session(admin, agent, hub):
    _seeded(admin, agent)
    anon = httpx.Client(base_url=hub)
    assert anon.get("/app/").status_code == 200 and "AgentCollab" in anon.get("/app/").text     # the shell is public
    for path in ("/app/data/home", "/app/data/project?room=shop", "/app/data/task/1", "/app/events"):
        assert anon.get(path).status_code == 401
    assert anon.post("/app/data/decide/1", json={"approve": True}).status_code == 401


def test_what_the_app_reads(admin, agent, hub):
    be, first, second = _seeded(admin, agent)
    c = signed_in(hub)
    home = c.get("/app/data/home").json()
    assert home["me"]["name"] == "mahi" and home["version"] == agentcollab.__version__
    assert [(p["room"], p["total"], p["count"]) for p in home["projects"]] == [
        ("shop", 2, {"working": 1, "waiting": 1})]
    proj = c.get("/app/data/project?room=shop").json()
    at = {n["id"]: n for n in proj["flow"]["nodes"]}
    assert at[first["id"]]["state"] == "working" and at[second["id"]]["after"] == [first["id"]]
    assert at[first["id"]]["x"] < at[second["id"]]["x"] and len(proj["flow"]["links"]) == 1
    assert [a["name"] for a in proj["agents"] if a["on"]] == ["shop-backend"] and proj["needs"] == []
    view = c.get(f"/app/data/task/{second['id']}").json()
    assert [s["name"] for s in view["steps"] if s["at"] == "on"] == ["Planned"]
    assert [x["id"] for x in view["after"]] == [first["id"]] and view["history"]["runs"] == 0
    assert c.get("/app/data/task/9999").status_code == 404


def test_an_answer_from_the_app_needs_the_apps_header(admin, agent, hub):
    be, first, _ = _seeded(admin, agent)
    a = be.request_permission("Bash", {"command": "curl https://example.com/x"}, task_id=first["id"])
    c = signed_in(hub)
    asked = c.get("/app/data/project?room=shop").json()["needs"]
    assert [x["id"] for x in asked] == [a["id"]] and asked[0]["why"].startswith("⚠️ critical: curl reaches the network")
    assert c.post(f"/app/data/decide/{a['id']}", json={"approve": True}).status_code == 403      # another site's form
    mine = {"X-AgentCollab": "app"}
    ok = c.post(f"/app/data/decide/{a['id']}", json={"approve": True, "reason": "fine"}, headers=mine)
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    assert c.get("/app/data/project?room=shop").json()["needs"] == []
    policy = admin.create_task("shop", "Docs", requires=["code"])
    assert c.post("/app/data/decide/99999", json={"approve": True}, headers={"X-AgentCollab": "app"}).status_code == 404
    assert policy["id"]


def test_the_room_and_the_documents_in_the_app(admin, agent, hub):
    be, first, _ = _seeded(admin, agent)
    be.say("shop", "@mahi the models are in")
    admin._call("POST", "/api/artifacts", json={"workspace": "shop", "name": "Architecture", "kind": "doc",
                                               "text": "# Architecture\n\nThree parts."})
    c = signed_in(hub)
    said = c.get("/app/data/chat?room=shop").json()["messages"]
    mine = next(m for m in said if m["text"] == "@mahi the models are in")
    assert mine["who"] == "shop-backend" and mine["person"] is False and mine["kind"] == "chat"
    assert c.post("/app/data/say", json={"room": "shop", "text": "thanks"}).status_code == 403   # no app header
    app = {"X-AgentCollab": "app"}
    assert c.post("/app/data/say", json={"room": "shop", "text": " "}, headers=app).status_code == 422
    assert c.post("/app/data/say", json={"room": "shop", "text": "thanks"}, headers=app).status_code == 200
    later = c.get(f"/app/data/chat?room=shop&after={mine['id']}").json()["messages"]
    assert [(m["who"], m["text"], m["person"]) for m in later if m["kind"] == "chat"] == [("mahi", "thanks", True)]
    docs = c.get("/app/data/docs?room=shop").json()["docs"]
    assert [(d["name"], d["version"], d["by"]) for d in docs] == [("Architecture", 1, "mahi")]
    doc = c.get(f"/app/data/doc/{docs[0]['id']}").json()
    assert doc["text"].startswith("# Architecture") and [v["version"] for v in doc["versions"]] == [1]
    assert c.get("/app/data/docs?room=general").json()["docs"] == []
    anon = httpx.Client(base_url=hub)
    assert anon.get("/app/data/chat?room=shop").status_code == 401
    assert anon.get("/app/data/docs?room=shop").status_code == 401


def test_diagrams_have_a_look_of_their_own_in_the_new_view():
    """The frame that draws diagrams keeps the classic look unless it is asked for the clear one; the app asks."""
    static = Path(agentcollab.__file__).parent / "static"
    frame = (static / "diagram-frame.js").read_text(encoding="utf-8")
    assert 'dress("classic", "")' in frame and "clear:" in frame and 'curve: "stepAfter"' in frame
    assert 'typeof e.data.look === "string" ? e.data.look : "classic"' in frame       # a page that names none
    assert 'securityLevel: "strict"' in frame and "htmlLabels: false" in frame          # the same for both looks
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    assert 'look:"clear"' in built and "Full screen" in built and "On this page" in built


def test_a_project_is_created_with_its_documents_and_what_to_build(hub, admin):
    """New project in the new view: the project and who builds it, then its documents, then what to build with
    those documents named, so the plan is written with them in front of the forward deployed engineer."""
    import base64
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    opt = c.get("/app/data/options").json()
    assert opt["teams"] and "brd" in opt["kinds"] and "skill" not in opt["kinds"] and opt["upload_mb"] > 0
    assert opt["laptops"] == [] and opt["decides"] is True

    new = {"name": "loans", "repo": "mahi80/loans", "max_agents": 3, "ci": True}
    assert c.post("/app/data/project", json=new).status_code == 403                    # not from the app
    assert c.post("/app/data/project", json={**new, "name": "two words"}, headers=app).status_code == 422
    assert c.post("/app/data/project", json={**new, "repo": "loans"}, headers=app).status_code == 422
    nowhere = c.post("/app/data/project", json={**new, "team": opt["teams"][0]["key"], "laptop": "ghost"}, headers=app)
    assert nowhere.status_code == 422 and "laptop" in nowhere.json()["detail"]
    assert "loans" not in [w["name"] for w in admin.workspaces()]                      # nothing was half made

    made = c.post("/app/data/project", json=new, headers=app).json()
    assert made["room"] == "loans" and made["notes"] == [] and "up to 3 agents" in " ".join(made["done"])
    ws = next(w for w in admin.workspaces() if w["name"] == "loans")
    assert ws["repo"] == "mahi80/loans"
    again = c.post("/app/data/project", json=new, headers=app)
    assert again.status_code >= 400 and again.json()["detail"]                         # said in words, not a crash

    brd = base64.b64encode(b"# BRD\n\nR1. An applicant uploads a salary slip.\n").decode()
    doc = {"room": "loans", "name": "Loans BRD", "kind": "brd", "filename": "brd.md", "content_b64": brd}
    assert c.post("/app/data/docs", json=doc).status_code == 403
    assert c.post("/app/data/docs", json={**doc, "room": "nowhere"}, headers=app).status_code == 404
    assert c.post("/app/data/docs", json={**doc, "kind": "song"}, headers=app).status_code == 422
    skill = base64.b64encode(
        b"---\nname: api-review\ndescription: How this team reviews an API.\n---\n\n# API review\n").decode()
    made = c.post("/app/data/docs", json={**doc, "name": "api-review", "kind": "skill", "filename": "SKILL.md",
                                          "content_b64": skill}, headers=app)
    assert made.status_code == 200, made.text
    assert [k["name"] for k in admin.skills("loans")] == ["api-review"]
    assert c.post("/app/data/docs", json={**doc, "content_b64": ""}, headers=app).status_code == 422
    added = c.post("/app/data/docs", json=doc, headers=app).json()
    assert added["name"] == "Loans BRD" and added["waits"] is False
    listed = c.get("/app/data/docs", params={"room": "loans"}).json()["docs"]
    assert [d["name"] for d in listed if d["kind"] != "skill"] == ["Loans BRD"] and listed[0]["kind"] == "brd"
    assert "salary slip" in c.get(f"/app/data/doc/{added['id']}").json()["text"]

    assert c.post("/app/data/start", json={"room": "loans", "text": ""}, headers=app).status_code == 422
    assert c.post("/app/data/start", json={"room": "nowhere", "text": "x"}, headers=app).status_code == 404
    asked = c.post("/app/data/start", json={"room": "loans", "text": "Loan intake\nwith scoring",
                                             "artifacts": [added["id"]]}, headers=app)
    assert asked.status_code == 200 and asked.json() == {"ok": True}
    plans = [t for t in admin.tasks("loans") if t["kind"] == "plan"]
    assert len(plans) == 1 and "Loan intake" in plans[0]["title"]
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    assert "New project" in built and "Add document" in built and "/app/data/start" in built


def test_the_board_and_what_a_person_does_with_a_task(hub, admin, agent):
    """The board's columns as the classic board has them, a task added from it, and a task paused, resumed,
    moved and handed on from its drawer, each said in words when it cannot be."""
    be, first, second = _seeded(admin, agent)
    agent("shop-frontend", "claude-code", ["code"], workspaces=["shop"])
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    b = c.get("/app/data/board", params={"room": "shop"}).json()
    assert [(col["key"], [t["id"] for t in col["tasks"]]) for col in b["columns"]] == [
        ("todo", [second["id"]]), ("doing", [first["id"]]), ("review", []), ("done", [])]  # nothing blocked: none
    waiting = b["columns"][0]["tasks"][0]
    assert waiting["after"] == [first["id"]] and waiting["can_move"] is True
    assert b["agents"] == ["shop-backend", "shop-frontend"]
    assert c.get("/app/data/board", params={"room": "nowhere"}).status_code == 404

    new = {"room": "shop", "title": "Export orders", "detail": "as CSV", "requires": "code", "after": f"#{first['id']}",
           "paths": "src/export/*", "budget": 120, "how": "task"}
    assert c.post("/app/data/task", json=new).status_code == 403
    assert c.post("/app/data/task", json={**new, "title": " "}, headers=app).status_code == 422
    tid = c.post("/app/data/task", json=new, headers=app).json()["id"]
    made = admin.task(tid)
    assert made["depends_on"] == [first["id"]] and made["paths"] == ["src/export/*"] and made["budget"] == 120
    assert c.post("/app/data/task", json={**new, "how": "plan", "title": "Refunds"}, headers=app).status_code == 200
    assert [t["title"] for t in admin.tasks("shop") if t["kind"] == "plan"] == ["Plan: Refunds"]

    view = c.get(f"/app/data/task/{first['id']}").json()
    assert view["can"] == ["pause", "reopen", "assign"] and "shop-frontend" in view["agents"]
    spare = admin.create_task("shop", "Asked for by mistake", requires=["code"])
    assert c.get(f"/app/data/task/{spare['id']}").json()["can"] == ["assign", "close"]
    assert c.post(f"/app/data/task/{first['id']}/act", json={"action": "close"}, headers=app).status_code == 409
    shut = c.post(f"/app/data/task/{spare['id']}/act", json={"action": "close", "reason": "duplicate"}, headers=app)
    assert shut.status_code == 200 and admin.task(spare["id"])["status"] == "done"
    assert "closed by" in admin.task(spare["id"])["result"] and "duplicate" in admin.task(spare["id"])["result"]
    act = f"/app/data/task/{first['id']}/act"
    assert c.post(act, json={"action": "pause"}).status_code == 403
    assert c.post(act, json={"action": "explode"}, headers=app).status_code == 404
    stays = c.post(act, json={"action": "move", "to": "done"}, headers=app)
    assert stays.status_code == 409 and "stays where it is" in stays.json()["detail"]
    assert c.post(act, json={"action": "pause", "reason": "wait for the client"}, headers=app).json() == {"ok": True}
    assert admin.task(first["id"])["status"] == "blocked"
    b = c.get("/app/data/board", params={"room": "shop"}).json()
    assert [col["key"] for col in b["columns"]] == ["todo", "doing", "review", "blocked", "done"]
    assert c.get(f"/app/data/task/{first['id']}").json()["can"][0] == "resume"
    assert c.post(act, json={"action": "move", "to": "doing"}, headers=app).status_code == 200           # resumes it
    assert admin.task(first["id"])["status"] == "claimed"
    assert c.post(act, json={"action": "assign", "agent": "shop-frontend"}, headers=app).status_code == 200
    assert admin.task(first["id"])["assignee"] == "shop-frontend"
    nobody = c.post(act, json={"action": "assign", "agent": "ghost"}, headers=app)
    assert nobody.status_code >= 400 and nobody.json()["detail"]
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    assert "/app/data/board" in built and "Add work" in built and "Give it to" in built


def test_each_kind_of_request_is_answered_where_it_is_shown(hub, admin, agent):
    """A question by one of its choices, a permission once or always with what always covers, a plan with its
    tasks in sight: the new view's list of what waits carries what each needs."""
    admin.create_workspace("shop", "mahi80/shop")
    arch = agent("shop-architect", "claude-code", ["plan", "code"], workspaces=["shop"])
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    arch.join("shop")
    q = arch.ask("shop", "Which database?", options=["PostgreSQL", "SQLite"])
    needs = {a["kind"]: a for a in c.get("/app/data/project", params={"room": "shop"}).json()["needs"]}
    assert needs["question"]["choices"] == ["PostgreSQL", "SQLite"]
    qid = needs["question"]["id"]
    assert c.post(f"/app/data/decide/{qid}", json={"answer": " "}, headers=app).status_code == 422
    assert c.post(f"/app/data/decide/{qid}", json={"answer": "PostgreSQL"}, headers=app).status_code == 200
    left = c.get("/app/data/project", params={"room": "shop"}).json()["needs"]
    assert q is not None and "question" not in {a["kind"] for a in left}

    plan = admin.new_requirement("shop", "Checkout", "", workspace="shop")
    arch.claim(task_id=plan["id"])
    arch.submit_plan(plan["id"], "API first, then the page", [
        {"key": "api", "title": "Cart API", "requires": ["code"], "budget": 150},
        {"key": "ui", "title": "Cart page", "requires": ["code"], "depends_on": ["api"]}])
    ask = next(a for a in c.get("/app/data/project", params={"room": "shop"}).json()["needs"] if a["kind"] == "plan")
    assert ask["plan"]["summary"] == "API first, then the page"
    assert ask["plan"]["tasks"] == [{"title": "Cart API", "who": "code", "size": 150},
                                    {"title": "Cart page", "who": "code", "size": None}]
    assert c.post(f"/app/data/decide/{ask['id']}", json={"approve": True}, headers=app).status_code == 200
    assert {"Cart API", "Cart page"} <= {t["title"] for t in admin.tasks("shop")}
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    assert "Allow always" in built and "deny_always" in built and "Or type an answer" in built


def test_how_a_project_is_run_is_changed_from_the_new_view(hub, admin, agent):
    """Team: the four rules, how many agents the hub may run, the agents with what each is on, and the stage."""
    be, first, _ = _seeded(admin, agent)
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    s = c.get("/app/data/settings", params={"room": "shop"}).json()
    assert s["rules"] == {"merge_by": "people", "safe_by": "laptop", "run_by": "ask", "routine_by": "architect"}
    assert s["can"] is True and s["limit"] == 0 and s["repo"] == "mahi80/shop" and s["laptops"] == []
    me = next(m for m in s["members"] if m["name"] == "shop-backend")
    assert me["state"] == "working" and me["on"] == [{"id": first["id"], "title": "Models"}] and me["can_run"] is True
    assert c.get("/app/data/settings", params={"room": "general"}).status_code == 404

    assert c.post("/app/data/settings", json={"room": "shop", "merge_by": "agents"}).status_code == 403
    assert c.post("/app/data/settings", json={"room": "shop", "merge_by": "robots"}, headers=app).status_code == 422
    assert c.post("/app/data/settings", json={"room": "shop", "max_agents": 99}, headers=app).status_code == 422
    assert c.post("/app/data/settings", json={"room": "shop"}, headers=app).status_code == 422
    ok = c.post("/app/data/settings", json={"room": "shop", "merge_by": "agents", "max_agents": 3, "supervise": True},
                headers=app)
    assert ok.status_code == 200
    s = c.get("/app/data/settings", params={"room": "shop"}).json()
    assert s["rules"]["merge_by"] == "agents" and s["limit"] == 3 and s["supervise"] is True

    nowhere = c.post("/app/data/agent/shop-backend/start", json={}, headers=app)
    assert nowhere.status_code == 409 and "laptops" in nowhere.json()["detail"]        # no daemon reports
    assert c.post("/app/data/agent/ghost/start", json={}, headers=app).status_code == 404
    assert c.post("/app/data/agent/shop-backend/dance", json={}, headers=app).status_code == 404
    gate = c.post("/app/data/stage/advance", json={"room": "shop"}, headers=app)
    assert gate.status_code >= 400 and gate.json()["detail"]                           # not run in stages: said so
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    assert "Who decides what" in built and "/app/data/settings" in built


def test_a_document_is_edited_and_a_change_is_read_in_the_new_view(hub, admin, agent):
    """A person's own version of a document, what a version changed, and a task's change, as JSON for the page."""
    be, first, _ = _seeded(admin, agent)
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    brd = admin.add_artifact("Shop BRD", "brd", workspace="shop", text="# Shop\n\n- Export orders as CSV\n")
    doc = c.get(f"/app/data/doc/{brd['id']}").json()
    assert doc["can_edit"] is True and doc["version"] == 1 and doc["versions"][0]["summary"] == ""
    edit = f"/app/data/doc/{brd['id']}/edit"
    assert c.post(edit, json={"text": "x"}).status_code == 403
    assert c.post(edit, json={"text": "  "}, headers=app).status_code == 422
    saved = c.post(edit, json={"text": "# Shop\r\n\r\n- Export orders as CSV and PDF\r\n", "summary": "PDF too"},
                   headers=app).json()
    assert saved == {"version": 2, "waits": False}
    doc = c.get(f"/app/data/doc/{brd['id']}").json()
    assert "and PDF" in doc["text"] and "\r" not in doc["text"] and doc["versions"][-1]["summary"] == "PDF too"
    diff = c.get(f"/app/data/doc/{brd['id']}/diff").json()
    assert diff["title"] == "Version 1 to version 2" and diff["cut"] is False
    assert "-- Export orders as CSV\n" in diff["diff"] and "+- Export orders as CSV and PDF" in diff["diff"]
    assert c.get("/app/data/doc/99999/diff").status_code == 404

    be.heartbeat(first["id"], diff="diff --git a/models.py b/models.py\n--- a/models.py\n+++ b/models.py\n"
                                    "@@ -0,0 +1 @@\n+class Order: ...\n")
    change = c.get(f"/app/data/task/{first['id']}/diff").json()
    assert "+class Order: ..." in change["diff"] and change["title"] == f"Task #{first['id']}" and change["runs"] == []
    assert c.get("/app/data/task/99999/diff").status_code == 404
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    assert "Save as a new version" in built and "View its changes" in built


def test_what_has_happened_is_one_page_in_the_new_view(hub, admin, agent):
    """Activity: requests with their answers, standing answers, laptops, locks and the record, for one room."""
    be, first, _ = _seeded(admin, agent)
    be.join("shop")
    be.ask("shop", "Which database?", options=["PostgreSQL", "SQLite"])
    be.lock("src/models.py")
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    a = c.get("/app/data/activity", params={"room": "shop"}).json()
    assert [(x["kind"], x["status"], x["who"]) for x in a["asked"]] == [("question", "pending", "shop-backend")]
    assert a["asked"][0]["waits_for"] and a["rules"] == [] and a["laptops"] == []
    assert a["locks"] == [{"resource": "src/models.py", "holder": "shop-backend", "can": True}]
    assert any(r["who"] == "shop-backend" for r in a["record"])
    assert c.get("/app/data/activity", params={"room": "nowhere"}).status_code == 404
    assert c.post("/app/data/unlock", json={"resource": "src/models.py"}).status_code == 403
    assert c.post("/app/data/unlock", json={"resource": "src/models.py"}, headers=app).json() == {"ok": True}
    assert c.get("/app/data/activity", params={"room": "shop"}).json()["locks"] == []
    gone = c.post("/app/data/rule/99999/remove", json={}, headers=app)
    assert gone.status_code >= 400 and gone.json()["detail"]
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    assert "Standing answers" in built and "/app/data/activity" in built


def test_tokens_laptops_and_people_from_the_new_view(hub, admin):
    """A person's tokens and laptops and who is here. A secret is in the answer once, when it is made, and in
    no list after."""
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    a = c.get("/app/data/account").json()
    assert a["me"]["admin"] is True and a["access"] == ["developer", "lead", "admin"] and a["laptops"] == []
    assert [p["name"] for p in a["people"]] == [a["me"]["name"]] and a["invites"] is not None
    assert c.post("/app/data/account/token", json={"name": "cli"}).status_code == 403
    assert c.post("/app/data/account/explode", json={}, headers=app).status_code == 404
    assert c.post("/app/data/account/laptop", json={"name": " "}, headers=app).status_code == 422
    made = c.post("/app/data/account/token", json={"name": "cli"}, headers=app).json()
    assert made["ok"] and len(made["token"]) > 20
    lap = c.post("/app/data/account/laptop", json={"name": "office-mac"}, headers=app).json()
    assert lap["token"] and lap["name"] == "office-mac"
    a = c.get("/app/data/account").json()
    assert [t["name"] for t in a["tokens"]] == ["cli"] and [m["name"] for m in a["laptops"]] == ["office-mac"]
    assert made["token"] not in str(a) and lap["token"] not in str(a)                  # never listed again
    assert httpx.get(f"{hub}/api/me", headers={"Authorization": f"Bearer {made['token']}"}).status_code == 200
    tid = a["tokens"][0]["id"]
    assert c.post("/app/data/account/token-revoke", json={"id": tid}, headers=app).json()["token"] is None
    assert httpx.get(f"{hub}/api/me", headers={"Authorization": f"Bearer {made['token']}"}).status_code == 401
    assert c.post("/app/data/account/laptop-remove", json={"name": "office-mac"}, headers=app).status_code == 200
    inv = c.post("/app/data/account/invite", json={"email": "ann@example.com", "access": "lead"}, headers=app)
    assert inv.status_code == 200 and inv.json()["email"] == "ann@example.com" and inv.json()["token"] is None
    a = c.get("/app/data/account").json()
    assert a["tokens"] == [] and a["laptops"] == []
    assert [i["email"] for i in a["invites"]["list"]] == ["ann@example.com"]
    gone = c.post("/app/data/account/invite-remove", json={"id": a["invites"]["list"][0]["id"]}, headers=app)
    assert gone.status_code == 200
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    assert "shown this once" in built and "/app/data/account" in built


def test_a_plan_is_changed_before_it_is_approved_and_agents_are_added(hub, admin, agent):
    """A plan's tasks whole, so a person can drop or rename one and approve the rest; and the library a team or an
    agent is added from, which needs a laptop to start them on."""
    admin.create_workspace("shop", "mahi80/shop")
    arch = agent("shop-architect", "claude-code", ["plan", "code"], workspaces=["shop"])
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    plan = admin.new_requirement("shop", "Checkout", "", workspace="shop")
    arch.claim(task_id=plan["id"])
    arch.submit_plan(plan["id"], "API, page, emails", [
        {"key": "api", "title": "Cart API", "requires": ["code"], "budget": 150},
        {"key": "ui", "title": "Cart page", "requires": ["code"], "depends_on": ["api"]},
        {"key": "mail", "title": "Order emails", "requires": ["code"]}])
    ask = next(a for a in c.get("/app/data/project", params={"room": "shop"}).json()["needs"] if a["kind"] == "plan")
    raw = ask["plan"]["raw"]
    assert [t["key"] for t in raw] == ["api", "ui", "mail"] and ask["plan"]["docs"] == []
    decide = f"/app/data/decide/{ask['id']}"
    assert c.post(decide, json={"approve": True, "plan": []}, headers=app).status_code == 422
    assert c.post(decide, json={"approve": True, "plan": [{"key": "x", "title": " "}]}, headers=app).status_code == 422
    assert c.post(decide, json={"approve": False, "plan": raw}, headers=app).status_code == 422
    kept = [{**raw[0], "title": "Cart API v2"}, raw[1]]
    assert c.post(decide, json={"approve": True, "plan": kept}, headers=app).status_code == 200
    titles = {t["title"] for t in admin.tasks("shop")}
    assert {"Cart API v2", "Cart page"} <= titles and "Order emails" not in titles

    lib = c.get("/app/data/library").json()
    assert lib["teams"] and lib["roles"] and "claude" in lib["presets"] and lib["laptops"] == []
    add = {"room": "shop", "laptop": "", "team": lib["teams"][0]["key"]}
    assert c.post("/app/data/library", json=add).status_code == 403
    nowhere = c.post("/app/data/library", json=add, headers=app)
    assert nowhere.status_code == 409 and "laptops" in nowhere.json()["detail"]
    assert [a["name"] for a in admin.agents() if a["kind"] == "agent"] == ["shop-architect"]   # nobody half added
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    assert "Approve with my changes" in built and "Add and start" in built


def test_the_last_pieces_of_the_classic_view_are_in_the_new_one(hub, admin, agent):
    """What waits on the first page, To do in a person's order, a column whole, the design asked for, progress,
    the mirrors, an agent a person starts by hand, a permission answered always (a rule, removable), and a
    question to the board."""
    be, first, second = _seeded(admin, agent)
    third = admin.create_task("shop", "Third", requires=["code"])
    be.join("shop")
    be.ask("shop", "Which database?", options=["PostgreSQL", "SQLite"])
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    home = c.get("/app/data/home").json()
    assert [(a["kind"], a["room"]) for a in home["needs"]] == [("question", "shop")]

    def todo():
        return [t["id"] for t in c.get("/app/data/board", params={"room": "shop"}).json()["columns"][0]["tasks"]]
    assert todo() == [second["id"], third["id"]]
    assert c.post("/app/data/board/order", json={"ids": [third["id"], second["id"]]}).status_code == 403
    assert c.post("/app/data/board/order", json={"ids": [third["id"], second["id"]]}, headers=app).status_code == 200
    assert todo() == [third["id"], second["id"]]
    whole = c.get("/app/data/board", params={"room": "shop", "whole": "done"}).json()
    assert [col["key"] for col in whole["columns"]] == ["todo", "doing", "review", "done"]

    p = c.get("/app/data/progress", params={"room": "shop"}).json()
    assert p["percent"] == 0 and p["repo"] == "mahi80/shop" and p["webhook_at"] is None and p["deploys"] == []
    assert p["sandbox"]["runs"] == 0 and sum(p["by"].values()) == 3
    assert p["week"] == 0 and p["cycle"] == {"median": None, "p90": None} and p["tokens"]["total"] == 0
    be.record_run(first["id"], "work", 900, 100, 5, 0)
    be.record_run(first["id"], "fix", 400, 100, 5, 0)
    spent = c.get("/app/data/progress", params={"room": "shop"}).json()["tokens"]
    assert spent["total"] == 1500 and spent["waste"] == 33
    assert [(a["name"], a["tokens"], a["waste"]) for a in spent["agents"]] == [("shop-backend", 1500, 33)]
    kinds = c.get("/app/data/options", params={"room": "shop"}).json()
    assert "skill" in kinds["add_kinds"] and "skill" not in kinds["kinds"]     # a skill is added, not what to build
    assert c.get("/app/data/progress", params={"room": "general"}).status_code == 404
    twin = c.get("/app/data/twin", params={"room": "shop"}).json()
    assert twin["can"] is True and (twin["ready"] is False or twin["jira"]["connected"] is False)
    assert c.post("/app/data/twin", json={"room": "shop", "project": "APP"}).status_code == 403
    named = {"room": "shop", "project": "APP", "label": ""}
    assert c.post("/app/data/twin", json=named, headers=app).status_code == 200
    assert c.post("/app/data/twin", json={"room": "shop", "space": "ENG"}, headers=app).status_code == 200
    kept = next(w for w in admin.workspaces() if w["name"] == "shop")["twin"]         # a space named: the project stays
    assert kept["jira"]["project"] == "APP" and kept["confluence"]["space"] == "ENG"
    assert c.post("/app/data/twin", json={"room": "shop", "space": ""}, headers=app).status_code == 200
    kept = next(w for w in admin.workspaces() if w["name"] == "shop")["twin"]
    assert "confluence" not in kept and kept["jira"]["project"] == "APP"

    assert c.post("/app/data/design", json={"room": "shop", "inputs": "redraw"}).status_code == 403
    asked = c.post("/app/data/design", json={"room": "shop", "inputs": "redraw the data flow"}, headers=app)
    assert asked.status_code == 200 and any(t["kind"] == "design" for t in admin.tasks("shop"))
    brd = admin.add_artifact("Shop BRD", "brd", workspace="shop", text="# Shop\n")
    nothing = c.post(f"/app/data/doc/{brd['id']}/change-request", json={}, headers=app)
    assert nothing.status_code >= 400 and nothing.json()["detail"]                 # no approved plan yet: said so

    role = c.get("/app/data/library").json()["roles"][0]["role"]
    hand = {"room": "shop", "role": role, "preset": "claude", "name": "shop-tester"}
    assert c.post("/app/data/agent", json={**hand, "preset": "abacus"}, headers=app).status_code == 422
    made = c.post("/app/data/agent", json=hand, headers=app).json()
    assert "name" in made, made
    assert made["name"] == "shop-tester" and made["token"] and "--workspace shop" in made["start"]
    me = httpx.get(f"{hub}/api/me", headers={"Authorization": f"Bearer {made['token']}"})
    assert me.status_code == 200 and "shop-tester" in me.text

    c.post("/app/data/settings", json={"room": "shop", "routine_by": "people"}, headers=app)    # they come to people
    perm = be._call("POST", "/api/permissions", json={"room": "shop", "tool": "Bash", "task_id": first["id"],
                                                      "input": {"command": "terraform apply"}})
    listed = [a for a in c.get("/app/data/home").json()["needs"] if a["kind"] == "permission"]
    assert [a["id"] for a in listed] == [perm["id"]] and listed[0]["reach"] == "terraform apply"
    answer = f"/app/data/decide/{perm['id']}"
    assert c.post(answer, json={"decision": "sometimes"}, headers=app).status_code == 422
    assert c.post(answer, json={"decision": "deny_always", "reason": "plan only"}, headers=app).status_code == 200
    rules = c.get("/app/data/activity", params={"room": "shop"}).json()["rules"]
    assert [(r["behavior"], r["can"]) for r in rules] == [("deny", True)]            # always: it is a rule now
    assert c.post(f"/app/data/rule/{rules[0]['id']}/remove", json={}, headers=app).json() == {"ok": True}
    assert c.get("/app/data/activity", params={"room": "shop"}).json()["rules"] == []

    said = c.get("/ui/q/ask", params={"room": "shop", "text": "what is stuck?"}).json()
    assert said["reply"]
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    for words in ("Ask for the design", "Show all", "I will start it myself", "Jira and Confluence", "/app/data/coach",
                  "your coach"):
        assert words in built


def test_who_is_who_for_the_page(hub, admin, agent):
    """Every name with what it is, so the page can give each the same face everywhere: a person, the FDE,
    an orchestrator, a reviewer, a builder with its role, and the hub itself."""
    admin.create_workspace("shop", "mahi80/shop")
    agent("shop-architect", "claude-code", ["plan", "code"], workspaces=["shop"])
    agent("shop-lead", "claude-code", ["orchestrate"], workspaces=["shop"])
    agent("shop-reviewer", "qoder", ["review"], workspaces=["shop"])
    agent("shop-backend", "claude-code", ["code", "role:backend"], workspaces=["shop"])
    agent("shop-ml", "claude-code", ["code", "role:ml"], workspaces=["shop"])
    c = signed_in(hub)
    got = c.get("/app/data/actors").json()
    who = {k: (v["type"], v["word"]) for k, v in got["actors"].items()}
    assert who["agentcollab"] == ("hub", "Hub") and who[got["me"]] == ("person", "Admin")
    assert who["shop-architect"] == ("architect", "Forward deployed engineer") and who["shop-reviewer"] == ("reviewer", "Reviewer")  # noqa: E501
    assert who["shop-lead"][0] in ("orchestrator", "architect")       # an orchestrator that also plans is the FDE
    assert who["shop-backend"] == ("builder", "Backend") and who["shop-ml"] == ("builder", "ML")
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    assert "Who is who" in built and "/app/data/actors" in built and "Drag me anywhere" in built


def test_rooms_changes_signing_out_and_the_view_that_opens(hub, admin, agent):
    """A room that is not a project, what is being changed now, signing out, and the front door opening the view
    a person last used."""
    be, first, _ = _seeded(admin, agent)
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    assert c.post("/app/data/room", json={"name": "design-talk", "topic": "ideas"}).status_code == 403
    assert c.post("/app/data/room", json={"name": "two words"}, headers=app).status_code == 422
    assert c.post("/app/data/room", json={"name": "design-talk", "topic": "ideas"}, headers=app).json() == {
        "room": "design-talk"}
    home = c.get("/app/data/home").json()
    assert {"room": "design-talk", "topic": "ideas"} in home["rooms"]
    assert "shop" not in [r["room"] for r in home["rooms"]] and "shop" in [p["room"] for p in home["projects"]]
    assert c.get("/app/data/project", params={"room": "design-talk"}).json()["workspace"] is None

    be.heartbeat(first["id"], diff="diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n@@ -0,0 +1 @@\n+x = 1\n")
    chg = c.get("/app/data/changes", params={"room": "shop"}).json()
    assert [(t["id"], t["who"], t["live"]) for t in chg["tasks"]] == [(first["id"], "shop-backend", True)]
    assert chg["docs"] == [] and c.get("/app/data/changes", params={"room": "nowhere"}).status_code == 404

    assert c.get("/", follow_redirects=False).headers["location"] == "/app/"       # the one view there is
    old = c.get("/", params={"room": "shop", "tab": "docs"}, follow_redirects=False)      # an old link still lands
    assert old.status_code == 303 and old.headers["location"] == "/app/?room=shop&tab=docs"

    assert c.post("/app/data/signout", json={}).status_code == 403
    assert c.post("/app/data/signout", json={}, headers=app).json() == {"ok": True}
    assert c.get("/app/data/home").status_code == 401
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    for words in ("Sign out", "New room", "Being changed now", "Find: words"):
        assert words in built


def test_where_the_project_is_and_what_the_assistant_watches(hub, admin, agent):
    """The stations of a project with the tasks that put each where it is, and the list the assistant keeps of
    what needs a person now: what is stuck first, then what waits for their answer."""
    be, first, second = _seeded(admin, agent)
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    ph = {p["key"]: p for p in c.get("/app/data/project", params={"room": "shop"}).json()["phases"]}
    assert list(ph) == ["asked", "design", "plan", "build", "review", "merged"]
    assert ph["build"]["state"] == "now" and "1 being built" in ph["build"]["says"]
    assert [(t["id"], t["who"]) for t in ph["build"]["tasks"]][0] == (first["id"], "shop-backend")
    assert ph["merged"]["state"] == "later" and ph["merged"]["says"] == "0 of 2" and ph["review"]["state"] == "later"

    calm = c.get("/app/data/watch", params={"room": "shop"}).json()
    assert calm["items"] == [] and calm["mood"] == "happy" and calm["line"]
    be.join("shop")
    be.ask("shop", "Which database?", options=["PostgreSQL", "SQLite"])
    c.post(f"/app/data/task/{first['id']}/act", json={"action": "pause", "reason": "wait"}, headers=app)
    w = c.get("/app/data/watch", params={"room": "shop"}).json()
    assert w["mood"] == "worried" and [i["level"] for i in w["items"]] == ["red", "amber"]
    assert w["items"][0]["task"] == first["id"] and "is stuck" in w["items"][0]["text"]
    assert w["items"][1]["ask"] and "waits for your answer" in w["items"][1]["text"]
    everywhere = c.get("/app/data/watch").json()
    assert {i["room"] for i in everywhere["items"]} == {"shop"} and len(everywhere["items"]) == 2
    ph = {p["key"]: p for p in c.get("/app/data/project", params={"room": "shop"}).json()["phases"]}
    assert ph["build"]["state"] == "stuck"
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    for words in ("Needs you now", "Where the project is", "Also notify me on this device", "/app/data/watch"):
        assert words in built


def test_a_new_project_is_started_in_stages_when_asked(hub, admin):
    """New project with "run it in stages": architect mode starts at discovery, with its own tasks and a gate;
    without it, one design and plan as before."""
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    for name in ("staged", "plain"):
        made = c.post("/app/data/project", json={"name": name, "repo": f"mahi80/{name}", "max_agents": 2}, headers=app)
        assert made.status_code == 200
    asked = c.post("/app/data/start", json={"room": "staged", "text": "Loan intake\nwith scoring", "staged": True},
                   headers=app)
    assert asked.status_code == 200
    s = c.get("/app/data/settings", params={"room": "staged"}).json()["stage"]
    assert s["name"] == "discovery" and s["next"]
    assert {t["stage"] for t in admin.tasks("staged")} == {"discovery"} and len(admin.tasks("staged")) >= 1
    again = c.post("/app/data/start", json={"room": "staged", "text": "again", "staged": True}, headers=app)
    assert again.status_code == 409 and "already" in again.json()["detail"]
    assert c.post("/app/data/start", json={"room": "plain", "text": "Loan intake"}, headers=app).status_code == 200
    assert [t["kind"] for t in admin.tasks("plain")] == ["plan"]
    assert c.get("/app/data/settings", params={"room": "plain"}).json()["stage"]["name"] is None
    built = "".join(p.read_text(encoding="utf-8") for p in (APP / "_next").rglob("*.js"))
    assert "Run it in stages" in built


def test_on_the_platform_start_hands_an_agent_to_the_runners(hub, hub_app, admin, agent, monkeypatch):
    """Vajra has no laptops: Start said "none of your laptops runs the daemon" for a Hermes agent a person added,
    and nothing could run it. On the platform it goes to the hub, which places it on a runner."""
    _seeded(admin, agent)
    monkeypatch.setattr(hub_app.state, "no_laptops", lambda: True)
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    made = c.post("/app/data/agent", json={"room": "shop", "preset": "hermes", "role": "backend",
                                           "name": "shop-hermes"}, headers=app)
    assert made.status_code == 200
    r = c.post("/app/data/agent/shop-hermes/start", json={}, headers=app)
    assert r.status_code == 200 and r.json()["machine"] == "runner", r.text
    row = hub_app.state.store.get_fleet("shop-hermes")
    assert row["managed"] and row["desired"] == "run" and row["preset"] == "hermes" and row["machine"] == ""
    r = c.post("/app/data/agent/shop-hermes/stop", json={}, headers=app)
    assert r.status_code == 200 and hub_app.state.store.get_fleet("shop-hermes")["desired"] == "stop"


def test_a_stuck_task_of_any_kind_can_be_closed_but_not_one_a_pull_request_waits_on(hub, hub_app, admin, agent):
    """Test rounds left documents, Consult questions, plans and reviews under Stuck that nobody could close: only
    a piece of work had Close."""
    _seeded(admin, agent)
    st = hub_app.state.store
    c, app = signed_in(hub), {"X-AgentCollab": "app"}
    doc = admin.create_task("shop", "Threat model")
    st.update_task(doc["id"], kind="doc", status="blocked", result="too long for this machine")
    gone_pr = admin.create_task("shop", "List the names")
    st.update_task(gone_pr["id"], status="blocked", pr_number=31, result="PR closed without merge")
    live_pr = admin.create_task("shop", "Orders API")
    st.update_task(live_pr["id"], status="review", pr_number=32)
    review = admin.create_task("shop", "Review PR #32")
    st.update_task(review["id"], kind="review", status="blocked", parent_id=live_pr["id"])
    for t in (doc, gone_pr):
        assert "close" in c.get(f"/app/data/task/{t['id']}").json()["can"]
        r = c.post(f"/app/data/task/{t['id']}/act", json={"action": "close", "reason": "test leftover"}, headers=app)
        assert r.status_code == 200 and admin.task(t["id"])["status"] == "done", r.text
    assert "close" not in c.get(f"/app/data/task/{review['id']}").json()["can"]     # PR #32 still waits for it
    st.update_task(live_pr["id"], status="blocked", result="PR closed without merge")
    assert "close" in c.get(f"/app/data/task/{review['id']}").json()["can"]
