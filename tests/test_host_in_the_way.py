"""When what stands in front of the hub answers in its place (a firewall's "blocked" page, a sign-in wall, a
redirect), that is said as what it is. CardFlow's agents were told "denied" for requests the hub never saw: its
host's firewall had turned them away, and the people on the hub knew nothing of it."""

import asyncio
import base64
import json
import sys

import httpx
import pytest

from agentcollab.local import Local
from agentcollab.mcp_server import build
from agentcollab.sdk import Client, HubBlocked, HubError
from agentcollab.worker import Worker

from .test_nothing_waits_on_nobody import _fixes, _pr

PAGE = "<!DOCTYPE html><html><head><title>Blocked</title></head><body>Sorry, you have been blocked</body></html>"


def answering(status, body="", kind="text/html; charset=utf-8", **headers):
    def handler(_req):
        return httpx.Response(status, content=body.encode(), headers={"content-type": kind, **headers})
    return Client("http://hub.test", "ac_x", transport=httpx.MockTransport(handler))


def test_a_page_from_the_host_is_not_the_hubs_answer():
    with pytest.raises(HubBlocked) as e:
        answering(403, PAGE, **{"cf-ray": "a64109e89de43ef1"}).me()
    assert str(e.value) == ("403: the hub's host answered with a web page in place of the hub, which never saw "
                            "the request (cf-ray a64109e89de43ef1)")
    assert (e.value.status, e.value.ref) == (403, "cf-ray a64109e89de43ef1")
    assert isinstance(e.value, HubError)                    # whoever handles a hub error handles this one too
    with pytest.raises(HubBlocked, match="sent the request on to https://login.example.com/oauth2"):
        answering(302, "", location="https://login.example.com/oauth2/authorize?x=1").me()
    with pytest.raises(HubBlocked, match="200: the hub's host answered with a web page"):
        answering(200, "<html><body>Sign in to continue</body></html>").me()    # a sign-in wall says 200
    with pytest.raises(HubBlocked, match="is not the hub"):
        answering(200, "OK", kind="text/plain").me()


def test_what_the_hub_itself_says_stays_what_it_was():
    for status, body, kind, says in (
            (403, '{"detail": "only a person can do this"}', "application/json", "403: only a person can do this"),
            (500, "Internal Server Error", "text/plain", "500: Internal Server Error"),
            (502, PAGE, "text/html", "502: the hub is restarting or asleep (its host answered with a web page)"),
            (503, '{"detail": "starting"}', "application/json", "503: starting")):
        with pytest.raises(HubError) as e:
            answering(status, body, kind).me()
        assert str(e.value) == says and not isinstance(e.value, HubBlocked), status
    assert answering(200, '{"name": "x"}', "application/json").me() == {"name": "x"}


def wire(res):
    return list(res.content), res.structured_content


def test_an_agent_is_told_that_nobody_denied_it_and_the_hub_is_told_afterwards(admin, agent, monkeypatch):
    claude = agent("claude", "claude-code")
    admin.create_workspace("shop", "mahi80/shop")
    t = admin.create_task("shop", "Rename the module", assignee="claude")
    claude.claim(task_id=t["id"])
    monkeypatch.setenv("AGENTCOLLAB_TASK", str(t["id"]))
    monkeypatch.setenv("AGENTCOLLAB_PERMISSION_WAIT", "0")
    real = claude.request_permission

    def firewall(tool, data, *a, **kw):             # the host's firewall dislikes a line of several commands
        if "&&" in (data or {}).get("command", ""):
            raise HubBlocked("403: the hub's host answered with a web page in place of the hub, which never "
                             "saw the request (cf-ray a64109e89de43ef1)", 403, "cf-ray a64109e89de43ef1")
        return real(tool, data, *a, **kw)
    monkeypatch.setattr(claude, "request_permission", firewall)
    loc = Local(claude, every=0)
    server = build(claude, local=loc)

    def call(command):
        content, _ = wire(asyncio.run(server.call_tool("permission_prompt", {
            "tool_name": "Bash", "input": {"command": command}})))
        return json.loads(content[0].text)

    line = "git mv src/shop/old.py src/shop/new.py && git commit -m 'rename' && git rm -q notes.txt"
    got = call(line)
    assert got["behavior"] == "deny" and "Nobody denied it" in got["message"]
    assert "cf-ray a64109e89de43ef1" in got["message"] and "one command in each call" in got["message"]
    assert "treat it as denied" not in got["message"]
    assert not [a for a in admin.approvals() if a["kind"] == "permission"]          # the hub saw nothing
    got = call("git mv src/shop/old.py src/shop/new.py")                             # one command: it gets through
    assert "Nobody answered permission request" in got["message"]                    # and waits for somebody
    call(line)
    assert loc.flush() == 2
    rows = [e for e in admin.audit() if e["action"] == "permission.blocked"]
    assert [(e["actor"], e["target"], e["detail"]["n"], e["detail"]["task"]) for e in rows] == [
        ("claude", "room:shop", 2, t["id"])]
    assert rows[0]["detail"]["what"] == f"Bash: a line of 3 commands starting with git ({len(line)} characters)"
    assert "git mv" not in json.dumps(rows[0]["detail"])          # what the host would not pass on is not sent again
    told = [m["text"] for m in admin.messages("shop") if m["text"].startswith("🧱")]
    assert len(told) == 1 and "Nobody denied anything" in told[0]
    assert ("turned away 2 requests of claude before the hub saw them (HTTP 403, cf-ray a64109e89de43ef1)."
            in told[0])
    call(line)
    assert loc.flush() == 1
    assert len([m for m in admin.messages("shop") if m["text"].startswith("🧱")]) == 1      # once a day
    assert sum(e["detail"]["n"] for e in admin.audit() if e["action"] == "permission.blocked") == 3


def test_a_report_the_host_turns_away_too_is_not_sent_for_ever(admin, agent):
    claude = agent("claude", "claude-code")
    t = admin.create_task("general", "Anything", assignee="claude")
    claude.claim(task_id=t["id"])
    loc = Local(claude, every=0)
    loc.turned_away("Bash", {"command": "a && b"}, t["id"], "general", HubBlocked("403: a web page"))
    tried = []

    def blocked(*a, **kw):
        tried.append(a)
        raise HubBlocked("403: a web page")
    claude.permission_log = blocked
    assert loc.flush() == 0 and loc.flush() == 0 and len(tried) == 1


def _firewalled(client, method):
    """The host's firewall in front of one call: it turns away a body that quotes a line of several commands."""
    real = getattr(client, method)
    seen = []

    def call(*a, **kw):
        seen.append(a)
        if any("&&" in str(x) for x in (*a, *kw.values())):
            raise HubBlocked("403: the hub's host answered with a web page in place of the hub, which never saw "
                             "the request (cf-ray a64109e89de43ef1)", 403, "cf-ray a64109e89de43ef1")
        return real(*a, **kw)
    setattr(client, method, call)
    return seen


def _says(text):
    return [sys.executable, "-c", f"print({text!r})", "{prompt}"]


def test_a_report_the_host_turns_away_still_ends_the_task(admin, agent, tmp_path):
    """CardFlow's #166: the fix was pushed and the agent's report quoted the commands it ran. The host turned
    the report away, the task stayed held, and when it was given out again the work was done a second time."""
    dev = agent("dev", "custom", ["code"])
    dev.join("general")
    t = admin.create_task("general", "Fix the lint error", assignee="dev")
    logged, said = [], "Wrapped the comment. Ran: ruff check . && pytest -q (all green)"
    w = Worker(client=dev, command=_says(said), cwd=str(tmp_path), log=logged.append)
    tried = _firewalled(dev, "complete")
    assert w.step(wait=0) is True
    now = admin.task(t["id"])
    assert now["status"] == "done" and len(tried) == 3   # the outcome went through: as itself, as base64, as a note
    assert now["result"].startswith(f"(The report of task #{t['id']} could not be delivered: the hub's host turned "
                                    "it away before the hub saw it, HTTP 403, cf-ray a64109e89de43ef1. Its "
                                    f"{len(said)} characters are in the worker's log on ")
    assert "&&" not in now["result"]                                    # what was turned away is not sent again
    assert any("ruff check . && pytest -q" in line for line in logged)  # the agent's words: in the worker's log


def test_a_reply_the_host_turns_away_is_said_as_a_note(admin, agent, tmp_path):
    dev = agent("dev", "custom", ["code"])
    dev.join("general")
    w = Worker(client=dev, command=_says("Run `git fetch && git rebase origin/main`, then push."),
               cwd=str(tmp_path), log=lambda *_: None)
    _firewalled(dev, "say")
    admin.say("general", "@dev how do I update my branch?")
    w.step(wait=0)
    last = admin.messages("general")[-1]
    assert last["sender"] == "dev" and last["text"].startswith("@mahi (This reply could not be delivered: the hub's "
                                                               "host turned it away before the hub saw it")


def test_a_step_the_host_turns_away_is_not_tried_three_times(admin, agent, tmp_path):
    """A plan, a review asking for changes, a document: what the task made is what the host will not carry.
    Trying again sends the same and pays for the model again."""
    dev = agent("dev", "custom", ["code"])
    dev.join("general")
    t = admin.create_task("general", "Review the change", assignee="dev")
    w = Worker(client=dev, command=_says("unused"), cwd=str(tmp_path), log=lambda *_: None)
    ran = []

    def review(task):
        ran.append(task["id"])
        raise HubBlocked("403: the hub's host answered with a web page in place of the hub, which never saw the "
                         "request (cf-ray a64109e89de43ef1)", 403, "cf-ray a64109e89de43ef1")
    w.handle_task = review
    for _ in range(3):
        w.step(wait=0)
    now = admin.task(t["id"])
    assert ran == [t["id"]] and now["status"] == "blocked" and now["attempts"] == 1
    assert "The hub's host turned a step of this task away before the hub saw it" in now["result"]
    assert "cf-ray a64109e89de43ef1" in now["result"] and "then reopen this task" in now["result"]


# what a worker older than 0.26 hands a task back with: the page itself, two thousand characters of it
OLD = ('handed back: the hub refused a step: 403: <!DOCTYPE html>\n<html lang="en">\n  <head>\n    '
       '<meta charset="utf-8" />\n    <title>Blocked</title>\n    <style>@font-face {\n  font-family: "Roobert";\n  '
       'src: url("data:font/woff2;base64,' + "d09GMk9UVE8AAKew" * 100)
SAID = ("the hub's host answered with a web page titled “Blocked” (HTTP 403) in place of the hub, which never saw "
        "the request")


def test_an_older_workers_fix_is_taken_as_made_once_it_is_on_the_pull_request(admin, agent, fake_github):
    """CardFlow's #166 and #178 on a 0.25.5 laptop: the fix was pushed, the hub's host turned the report away,
    the worker handed the task back, and the fix was made again; three times, then blocked for a person."""
    author, _, t, branch = _pr(admin, agent)
    fake_github.ci[branch] = "failure"
    admin.run_recovery()
    fix = _fixes(admin)[0]
    author.claim(task_id=fix["id"])
    got = author.complete(fix["id"], OLD, "open")               # nothing was pushed: it is tried again, as before
    assert got["status"] == "open" and f"handed back: the hub refused a step: {SAID}" in got["progress"]
    assert "<html" not in got["progress"] + got["result"]       # and the page is said in a sentence
    assert not any("<html" in m["text"] or "d09GMk9U" in m["text"] for m in admin.messages("app"))
    author.claim(task_id=fix["id"])
    head = fake_github.push(1)                                  # this time the fix is on the pull request
    got = author.complete(fix["id"], OLD, "open")
    assert got["status"] == "done"
    assert got["result"].startswith(f"(The report of this fix did not reach the hub: {SAID}.")
    assert "so the fix is taken as made" in got["result"] and got["attempts"] == 2
    admin.run_recovery()                                        # CI is asked about the commit that was pushed
    assert admin.task(t["id"])["ci_sha"] == head
    again = [x for x in _fixes(admin) if x["status"] == "open"]
    assert len(again) == 1 and f"failed on commit {head[:8]}" in again[0]["detail"]     # still red: its own fix


def test_the_same_for_a_fix_a_review_asked_for(admin, agent, fake_github):
    author, reviewer, t, _ = _pr(admin, agent)
    review = [x for x in admin.tasks() if x["kind"] == "review"][0]
    reviewer.claim(task_id=review["id"])
    reviewer.diff(review["id"])
    reviewer.review(review["id"], "changes", "x.py:1 prints the secret")
    fix = _fixes(admin, "review changes")[0]
    author.claim(task_id=fix["id"])
    assert author.complete(fix["id"], OLD, "open")["status"] == "open"          # the commit the reviewer read: no push
    author.claim(task_id=fix["id"])
    fake_github.push(1)
    assert author.complete(fix["id"], OLD, "open")["status"] == "done"
    assert admin.task(t["id"])["status"] == "review"                            # and the push is reviewed again
    assert len([x for x in admin.tasks() if x["kind"] == "review" and x["status"] == "open"]) == 1


def test_only_the_workers_own_words_are_taken_for_a_page(admin, agent):
    dev = agent("dev", "custom", ["code"])
    dev.join("general")
    t = admin.create_task("general", "Fix the 404 page", assignee="dev")
    dev.claim(task_id=t["id"])
    said = "Unknown ids returned 404: <html><body>Not Found</body></html>; the handler now answers in JSON."
    assert dev.complete(t["id"], said)["result"] == said                        # an agent quoting a page: untouched
    t2 = admin.create_task("general", "Open it", assignee="dev")
    dev.claim(task_id=t2["id"])
    got = dev.complete(t2["id"], "done.\n\nThe branch `x` is pushed, but the hub could not open the pull request: "
                       + OLD.split(": ", 2)[2], "failed")
    assert got["status"] == "failed" and got["result"].endswith(f"the hub could not open the pull request: {SAID}")


def _through_a_firewall(hub, token):
    """The hub behind a firewall that turns away a body quoting `rm -rf` or `&&`, as Cloudflare did #183's report
    (HTTP 403, a "blocked" page). It does not read base64."""
    real = httpx.Client(base_url=hub)
    seen = []

    def handler(req):
        body = req.content or b""
        seen.append(req.headers.get("x-agentcollab-body", "plain"))
        if req.headers.get("x-agentcollab-body") == "base64":
            body = base64.b64decode(body)                    # this filter decodes base64, as #183's did
        if b"&&" in body or b"rm -rf" in body:
            return httpx.Response(403, content=PAGE.encode(), headers={"content-type": "text/html",
                                                                       "cf-ray": "a67396d6ebf8a785-DEL"})
        r = real.request(req.method, req.url.raw_path.decode(), content=body,
                         headers={k: v for k, v in req.headers.items() if k.lower() not in ("host", "content-length")})
        return httpx.Response(r.status_code, content=r.content, headers={"content-type": r.headers["content-type"]})
    return Client(hub, token, transport=httpx.MockTransport(handler)), seen


def test_a_report_a_firewall_turns_away_goes_again_encoded_and_arrives_whole(admin, agent, hub):
    claude = agent("claude", "claude-code")
    admin.create_workspace("shop", "mahi80/shop")
    t = admin.create_task("shop", "Clean the build", assignee="claude")
    claude.claim(task_id=t["id"])
    behind, seen = _through_a_firewall(hub, claude.token)
    text = "Ran `make clean && make test`; removed build/ with rm -rf build. 42 passed. ✅ ünïcode"
    behind.complete(t["id"], text, "done")
    assert seen == ["plain", "gzip+base64"]                  # turned away once, then sent gzipped and encoded
    assert admin.task(t["id"])["result"] == text             # the hub got every character


def test_a_body_that_is_not_base64_is_refused_and_plain_requests_are_untouched(hub):
    c = httpx.Client(base_url=hub)
    r = c.post("/api/tasks/1/complete", content=b"not base64!!", headers={"X-AgentCollab-Body": "base64"})
    assert r.status_code == 400 and "is not what its X-AgentCollab-Body header says" in r.json()["detail"]
    r = c.post("/api/tasks/1/complete", content=base64.b64encode(b"not gzip"),
               headers={"X-AgentCollab-Body": "gzip+base64"})
    assert r.status_code == 400
    r = c.post("/api/tasks/1/complete", json={"result": "x"})
    assert r.status_code == 401                              # no token: the hub answers as it always did


def test_a_gzipped_body_is_never_unpacked_past_what_the_hub_takes():
    """Audit, 0.82.55: the size gate saw only the packed body, and the unpacking had no bound. It runs before any
    token is looked at: 25 MB of gzipped zeros unpack to some 25 GB, enough to take the whole platform down."""
    import gzip as gz

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from agentcollab.limits import Unwrap
    app = FastAPI()

    @app.post("/echo")
    async def echo(body: dict):
        return {"n": len(body.get("x", ""))}
    app.add_middleware(Unwrap, max_body=1_000_000)
    c, head = TestClient(app), {"X-AgentCollab-Body": "gzip+base64"}
    bomb = base64.b64encode(gz.compress(b'{"x":"' + b"0" * 50_000_000 + b'"}'))
    assert len(bomb) < 200_000                                   # small when packed
    r = c.post("/echo", content=bomb, headers=head)
    assert r.status_code == 413 and "unpacks to more" in r.json()["detail"]
    fine = base64.b64encode(gz.compress(json.dumps({"x": "a && b"}).encode()))
    assert c.post("/echo", content=fine, headers=head).json() == {"n": 6}
    cut = base64.b64encode(gz.compress(b'{"x":"abc"}')[:-8])     # its end missing
    assert c.post("/echo", content=cut, headers=head).status_code == 400


def test_no_other_site_may_frame_the_hubs_pages(hub):
    """Audit, 0.82.55: the app's pages could be laid inside another site's page, under a decoy, so that a person
    clicks Approve without seeing it (clickjacking). Only a page of the hub's own address may frame them."""
    for path in ("/", "/healthz", "/app/"):
        r = httpx.get(hub + path)
        assert r.headers["x-frame-options"] == "SAMEORIGIN", path
        assert "frame-ancestors 'self'" in r.headers.get_list("content-security-policy"), path
        assert r.headers["x-content-type-options"] == "nosniff"
    framed = httpx.get(hub + "/ui/diagram-frame")      # the diagram frame keeps its own policy beside it
    policies = framed.headers.get_list("content-security-policy")
    assert any("sandbox allow-scripts" in p for p in policies) and "frame-ancestors 'self'" in policies
