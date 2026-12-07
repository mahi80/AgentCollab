"""Free text sent to the hub is capped by what it is: a name is short, a title a line, prose 200,000 characters."""
import pytest

from agentcollab.sdk import HubError


def test_text_is_capped_by_what_it_is(admin):
    with pytest.raises(HubError, match="title: at most 500"):
        admin.create_task("general", "t" * 501)
    with pytest.raises(HubError, match="text: at most 200000"):
        admin.say("general", "x" * 200_001)
    with pytest.raises(HubError, match="name: at most 200"):
        admin.create_room("r" * 201, "")
    assert admin.say("general", "x" * 200_000)["id"]          # at the limit is fine


def test_a_field_with_its_own_limit_keeps_it(hub, admin):
    from agentcollab.hub import In, SkillIn
    assert issubclass(SkillIn, In)
    field = SkillIn.model_fields["text"]
    assert any(getattr(m, "max_length", 0) > 200_000 for m in field.metadata)


def test_tasks_and_decisions_come_a_page_at_a_time(hub, admin):
    import httpx
    made = [admin.create_task("general", f"task {i}")["id"] for i in range(5)]
    assert [t["id"] for t in admin.tasks(room="general")] == made              # no limit: all of them, as before
    first = admin.tasks(room="general", limit=2)
    assert [t["id"] for t in first] == made[:2]
    assert [t["id"] for t in admin.tasks(room="general", after=first[-1]["id"], limit=2)] == made[2:4]
    r = httpx.get(f"{hub}/api/tasks", params={"room": "general", "limit": 2}, headers={"X-Agent-Token": admin.token})
    assert r.headers["X-Next-After"] == str(made[1])
    r = httpx.get(f"{hub}/api/tasks", params={"room": "general", "limit": 9}, headers={"X-Agent-Token": admin.token})
    assert "X-Next-After" not in r.headers and len(r.json()) == 5
    said = [admin._call("POST", "/api/decisions", json={"text": f"decision {i}"})["id"] for i in range(3)]
    r = httpx.get(f"{hub}/api/decisions", params={"after": said[0], "limit": 1},
                  headers={"X-Agent-Token": admin.token})
    assert [d["id"] for d in r.json()] == [said[1]] and r.headers["X-Next-After"] == str(said[1])
    assert httpx.get(f"{hub}/api/tasks", params={"limit": 1001},
                     headers={"X-Agent-Token": admin.token}).status_code == 422
