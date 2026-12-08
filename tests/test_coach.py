"""The coach: knows the person, says what to do next, and connects tools by asking for each detail."""
import httpx
from fastapi.testclient import TestClient

from agentcollab import coach
from agentcollab.hub import create_app
from tests.conftest import ADMIN

H = {"X-Agent-Token": ADMIN}


def hub(database, tmp_path, env=None):
    return create_app(database, ADMIN, "mahi", files_dir=str(tmp_path / "f"), reap_interval=3600, env=env or {})


def say(c, text, headers=H):
    r = c.post("/api/coach", headers=headers, json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def test_what_a_person_asks_to_connect_is_understood():
    assert coach.wants_connect("can you connect my Jira?") == "jira"
    assert coach.wants_connect("set up LinkedIn posting") == "linkedin"
    assert coach.wants_connect("I like jira") == ""
    assert coach.wants_connect("add github access") == "github"


def test_first_meeting_asks_about_the_person_one_question_at_a_time(database, tmp_path):
    with TestClient(hub(database, tmp_path)) as c:
        hello = c.get("/api/coach", headers=H).json()
        assert "I'm your coach" in hello["say"] and "Independent consultant" in hello["chips"]
        assert "Which industries" in say(c, "Independent consultant")["say"]
        say(c, "Pharma and healthcare")
        say(c, "skip")
        done = say(c, "More clients")
        assert done["profile"] == {"role": "Independent consultant", "industries": "Pharma and healthcare",
                                   "goal": "More clients", "coach": "maya"}
        assert "Good" in c.get("/api/coach", headers=H).json()["say"]           # no more questions next time


def test_connecting_jira_by_talking(database, tmp_path):
    def atlassian(r: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"displayName": "Mahi"})
    with TestClient(hub(database, tmp_path)) as c:
        c.app.state.http_transport = httpx.MockTransport(atlassian)
        c.post("/api/workspaces", headers=H, json={"name": "shop", "repo": "acme/shop"})
        got = say(c, "connect jira")
        assert got["field"] == "url" and "Let's connect Jira" in got["say"] and not got["secret"]
        assert say(c, "https://acme.atlassian.net")["field"] == "email"
        got = say(c, "mahi@acme.co")
        assert got["field"] == "token" and got["secret"] and "id.atlassian.com" in got["say"]
        assert c.get("/api/coach", headers=H).json()["field"] == "token"                # picked up where it was
        c.app.state.jira.target.call = lambda *a, **k: {"displayName": "Mahi"}            # the test call, answered
        orig = c.app.state.jira.swap

        def swap(j):
            orig(j)
            c.app.state.jira.target.call = lambda *a, **k: {"displayName": "Mahi"}
        c.app.state.jira.swap = swap
        done = say(c, "atl_secret_token")
        assert "Jira is connected and works" in done["say"] and done["field"] == ""
        assert c.app.state.jira.enabled
        listed = c.get("/api/connections", headers=H).text
        assert "atl_secret_token" not in listed and "atl_secret_token" not in str(c.get("/api/coach", headers=H).json())


def test_cancel_stops_a_conversation(database, tmp_path):
    with TestClient(hub(database, tmp_path)) as c:
        assert say(c, "connect slack")["field"] == "alerts"
        assert say(c, "cancel")["say"].startswith("Stopped")
        assert c.get("/api/coach", headers=H).json()["field"] == ""


def test_next_steps_follow_the_history(database, tmp_path):
    with TestClient(hub(database, tmp_path)) as c:
        steps = c.get("/api/coach", headers=H).json()["steps"]
        assert [s["do"] for s in steps][:1] == ["new project"]
        c.post("/api/workspaces", headers=H, json={"name": "shop", "repo": "acme/shop"})
        steps = say(c, "what should I do next?")["steps"]
        assert "connect github" in [s["do"] for s in steps]


def test_a_question_it_does_not_handle_goes_to_the_board(database, tmp_path):
    with TestClient(hub(database, tmp_path)) as c:
        assert say(c, "what is stuck?").get("fallback") is True
        assert say(c, "switch to arjun")["coach"] == "arjun"


def test_with_a_model_the_coach_answers_from_the_persons_profile(database, tmp_path):
    asked = []

    def model(r: httpx.Request) -> httpx.Response:
        import json
        asked.append(json.loads(r.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "Pitch the GLP-1 deck to two pharma "
                                                                              "leads this week."}}]})
    env = {"AGENTCOLLAB_SWARM_URL": "https://openrouter.ai/api/v1", "AGENTCOLLAB_SWARM_MODEL": "m"}
    with TestClient(hub(database, tmp_path, env)) as c:
        c.app.state.http_transport = httpx.MockTransport(model)
        c.get("/api/coach", headers=H)
        say(c, "Independent consultant")
        say(c, "Pharma and healthcare")
        got = say(c, "how do I get my next client?")
        assert got["say"].startswith("Pitch the GLP-1 deck") and not got.get("fallback")
        system = asked[-1]["messages"][0]["content"]
        assert "Pharma and healthcare" in system and "Never ask for a password" in system


def test_the_coach_learns_the_persons_name(database, tmp_path):
    assert coach.name_in("Maahi my name") == "Maahi" and coach.name_in("call me maahi") == "Maahi"
    assert coach.name_in("I'm busy") == "" and coach.name_in("I am done.") == ""
    with TestClient(hub(database, tmp_path)) as c:
        c.get("/api/coach", headers=H)                       # it starts asking about the person
        assert say(c, "my name is Maahi")["say"].startswith("Nice to meet you, Maahi")
        assert ", Maahi!" in c.get("/api/coach", headers=H).json()["say"]


def test_a_first_project_is_set_up_by_talking(database, tmp_path):
    with TestClient(hub(database, tmp_path)) as c:
        c.get("/api/coach", headers=H)
        for answer in ("Independent consultant", "Pharma and healthcare", "Research and decks"):
            say(c, answer)
        got = say(c, "More clients")
        assert "first project" in got["say"] and "Research and a deck" in got["chips"]
        assert "Who is it for" in say(c, "Research and a deck")["say"]
        got = say(c, "Zydus Lifesciences")
        assert "Describe what you need" in got["say"] and "GLP-1" in got["say"]          # no repository asked
        done = say(c, "Deep research on the GLP-1 market in India and a 10 slides deck for the board")
        assert done["action"] == "room:zydus-lifesciences" and "is under way" in done["say"]
        assert c.get("/api/workspaces", headers=H).json()[0]["name"] == "zydus-lifesciences"
        t = [x for x in c.get("/api/tasks", headers=H).json() if x["title"].startswith("Consult: ")]
        assert t and "Research and a deck" in t[0]["detail"]


def test_software_asks_for_the_repository_and_checks_it(database, tmp_path):
    with TestClient(hub(database, tmp_path)) as c:
        assert "What shall we do first" in say(c, "start a project")["say"]
        say(c, "Build software")
        assert "GitHub repository" in say(c, "shop")["say"]
        assert "owner/name" in say(c, "not a repo")["say"]
        assert "Describe" in say(c, "acme/shop")["say"]
        say(c, "A booking web app for clinics with payments")
        assert c.get("/api/workspaces", headers=H).json()[0]["repo"] == "acme/shop"
        assert say(c, "start a project")["say"]
        say(c, "Work out a question")
        assert "taken" in say(c, "shop")["say"]


class Shared:
    """The platform's people table, as a hub sees it."""
    def __init__(self):
        self.kept, self.ws = {}, []

    def get(self, email):
        return self.kept.get(email, {})

    def put(self, email, profile):
        self.kept[email] = profile

    def places(self, email):
        return self.ws


def test_what_a_person_tells_the_coach_follows_them_to_their_other_workspaces(tmp_path):
    shared = Shared()
    shared.ws = [{"name": "Zydus", "url": "https://zydus.vajra.ink"}, {"name": "Acme", "url": "https://acme.vajra.ink"}]

    def made(n):
        app = create_app(str(tmp_path / f"{n}.db"), ADMIN, "mahi", files_dir=str(tmp_path / n), reap_interval=3600,
                         env={"AGENTCOLLAB_PUBLIC_URL": f"https://{n}.vajra.ink"}, profiles=shared)
        app.state.store.link_identity("platform", "Mahi@Example.com", "mahi@example.com", "mahi")
        return app

    with TestClient(made("zydus")) as a:
        a.get("/api/coach", headers=H)
        for answer in ("Independent consultant", "Pharma", "skip", "More clients", "Later", "call me Maahi"):
            say(a, answer)
        assert shared.kept["mahi@example.com"]["name"] == "Maahi"
        assert a.post("/ui/login", data={"token": ADMIN}, follow_redirects=False).status_code == 303
        assert a.get("/app/data/home").json()["me"]["call"] == "Maahi"            # the home header's name
        ctx = coach.context("mahi", {**a.app.state.coach_facts({"name": "mahi", "kind": "human"})})
        assert "Their other workspaces: Acme (https://acme.vajra.ink)" in ctx and "Zydus" not in ctx
    with TestClient(made("acme")) as b:
        hello = b.get("/api/coach", headers=H).json()
        assert "I'm your coach" not in hello["say"] and "Maahi" in hello["say"]     # no questions again
        assert hello["profile"]["industries"] == "Pharma"
        facts = b.app.state.profile_of({"name": "mahi"})
        assert facts["role"] == "Independent consultant"
    with TestClient(create_app(str(tmp_path / "own.db"), ADMIN, "mahi", files_dir=str(tmp_path / "o"),
                               reap_interval=3600, env={})) as c:
        assert "I'm your coach" in c.get("/api/coach", headers=H).json()["say"]      # a hub of its own keeps its own
