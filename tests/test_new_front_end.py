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


def test_the_classic_view_links_to_the_new_one(admin, agent, hub):
    _seeded(admin, agent)
    page = signed_in(hub).get("/ui/panel/overview?room=shop", headers={"HX-Request": "true"}).text
    assert 'href="/app/?room=shop"' in page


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
    those documents named, so the plan is written with them in front of the architect."""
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
    assert c.post("/app/data/docs", json={**doc, "kind": "skill"}, headers=app).status_code == 422
    assert c.post("/app/data/docs", json={**doc, "content_b64": ""}, headers=app).status_code == 422
    added = c.post("/app/data/docs", json=doc, headers=app).json()
    assert added["name"] == "Loans BRD" and added["waits"] is False
    listed = c.get("/app/data/docs", params={"room": "loans"}).json()["docs"]
    assert [d["name"] for d in listed] == ["Loans BRD"] and listed[0]["kind"] == "brd"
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
