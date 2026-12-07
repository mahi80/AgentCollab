"""One hub, several clients: a person kept to some projects sees and acts on those alone; an admin sees all."""
import httpx
import pytest

from agentcollab.sdk import Client, HubError

from .conftest import ADMIN

APP = {"X-AgentCollab": "app"}


def _web(hub, token):
    c = httpx.Client(base_url=hub, follow_redirects=False)
    assert c.post("/ui/login", data={"token": token}).status_code == 303
    return c


def test_a_person_kept_to_a_project_sees_that_one_alone(hub, admin):
    for ws in ("acme", "globex"):
        admin.create_workspace(ws, f"mahi80/{ws}")
        admin.create_task(ws, f"{ws} secret task")
    secret = admin.add_artifact("Globex pricing", kind="doc", workspace="globex", text="# price: 42")
    ann_token = admin.register("ann", kind="human", access="lead")["token"]
    ann = Client(hub, ann_token)
    assert {w["name"] for w in ann.workspaces()} == {"acme", "globex"}           # nobody limited her yet
    got = admin._call("PUT", "/api/people/ann/projects", json={"projects": ["acme"]})
    assert got["projects"] == ["acme"]
    with pytest.raises(HubError, match="404"):
        admin._call("PUT", "/api/people/ann/projects", json={"projects": ["nope"]})
    with pytest.raises(HubError, match="403"):
        ann._call("PUT", "/api/people/ann/projects", json={"projects": []})          # an admin's to say
    # the API
    assert [w["name"] for w in ann.workspaces()] == ["acme"]
    assert {t["title"] for t in ann.tasks()} == {"acme secret task"}
    for call in (lambda: ann.tasks("globex"), lambda: ann.artifact_text(secret["id"]),
                 lambda: ann.create_task("globex", "sneak in")):
        with pytest.raises(HubError, match="403"):
            call()
    # the web app
    web = _web(hub, ann_token)
    assert [p["room"] for p in web.get("/app/data/home").json()["projects"]] == ["acme"]
    assert web.get("/app/data/board", params={"room": "globex"}).status_code == 404
    assert web.get(f"/app/data/doc/{secret['id']}").status_code == 404
    assert web.get(f"/app/data/doc/{secret['id']}/export", params={"as": "pdf"}).status_code == 404
    assert web.post("/app/data/say", json={"room": "globex", "text": "hi"}, headers=APP).status_code == 403
    assert web.get("/app/data/board", params={"room": "acme"}).status_code == 200
    # a project she makes is hers to see; an admin sees every project whatever list is kept
    ann.create_workspace("initech", "mahi80/initech")
    assert {w["name"] for w in ann.workspaces()} == {"acme", "initech"}
    assert {w["name"] for w in admin.workspaces()} == {"acme", "globex", "initech"}
    # back to every project
    admin._call("PUT", "/api/people/ann/projects", json={"projects": []})
    assert {w["name"] for w in ann.workspaces()} == {"acme", "globex", "initech"}
    people = {p["name"]: p for p in _web(hub, ADMIN).get("/app/data/account").json()["people"]}
    assert people["ann"]["projects"] == [] and "globex" in _web(hub, ADMIN).get("/app/data/account").json()["projects"]


def test_a_person_kept_to_a_project_cannot_reach_past_it_through_an_agent(hub, admin):
    for ws in ("demo", "secretproj"):
        admin.create_workspace(ws, f"mahi80/{ws}")
    secret = admin.create_task("secretproj", "CONFIDENTIAL: pricing plan")
    dev = Client(hub, admin.register("dev-poc", kind="human", access="developer")["token"])
    admin._call("PUT", "/api/people/dev-poc/projects", json={"projects": ["demo"]})
    # the reviewer's way in: an agent given the project its owner is kept out of
    with pytest.raises(HubError, match="403"):
        dev._call("POST", "/api/agents", json={"name": "poc-agent", "runtime": "custom", "capabilities": [],
                                               "workspaces": ["secretproj"]})
    # an agent given no list gets its owner's, not every project
    made = dev._call("POST", "/api/agents", json={"name": "poc-two", "runtime": "custom", "capabilities": []})
    assert made["agent"]["workspaces"] == ["demo"]
    two = Client(hub, made["token"])
    with pytest.raises(HubError, match="403"):
        two.task(secret["id"])
    with pytest.raises(HubError, match="403"):
        dev._call("PUT", "/api/agents/poc-two/workspaces", json={"workspaces": ["demo", "secretproj"]})
    # an agent made before its owner was kept to a project: bounded by the owner's list from then on
    old = admin.register("old-agent", "custom", [])
    admin._call("PUT", "/api/agents/old-agent/owner", json={"owner": "dev-poc"})
    with pytest.raises(HubError, match="403"):
        Client(hub, old["token"]).task(secret["id"])
    assert {t["title"] for t in Client(hub, old["token"]).tasks()} == set()     # demo has no task; secret not seen
    # the owner let into every project again: an agent with no list of its own is too; one given demo stays there
    admin._call("PUT", "/api/people/dev-poc/projects", json={"projects": []})
    assert Client(hub, old["token"]).task(secret["id"])["title"] == "CONFIDENTIAL: pricing plan"
    with pytest.raises(HubError, match="403"):
        two.task(secret["id"])
