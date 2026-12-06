"""A builder whose CLI is out of tokens or calls runs the same prompt again on its fallback."""
import sys

from agentcollab.worker import LIMITED, Worker, fallback_env


def test_what_counts_as_out_of_tokens():
    for said in ("Claude usage limit reached. Your limit will reset at 5pm", "Error: 429 Too Many Requests",
                 "rate_limit_error", "You exceeded your current quota", "Your credit balance is too low",
                 "API Error: Overloaded"):
        assert LIMITED.search(said), said
    for said in ("tests failed: 3 of 40", "SyntaxError in api/orders.py", "limit must be at most 200"):
        assert not LIMITED.search(said), said


def test_the_fallback_is_told_its_model():
    assert fallback_env({}) == {}
    assert fallback_env({"AGENTCOLLAB_SWARM_URL": "http://localhost:11434/v1", "AGENTCOLLAB_SWARM_MODEL": "qwen"}) == {
        "OPENAI_BASE_URL": "http://localhost:11434/v1", "OPENAI_MODEL": "qwen", "OPENAI_API_KEY": "ollama"}
    assert fallback_env({"AGENTCOLLAB_FALLBACK_URL": "https://openrouter.ai/api/v1", "AGENTCOLLAB_FALLBACK_MODEL": "q",
                         "AGENTCOLLAB_FALLBACK_KEY": "k", "AGENTCOLLAB_SWARM_URL": "x"})["OPENAI_API_KEY"] == "k"


def _cli(tmp_path, name, says, code):
    log = tmp_path / f"{name}.txt"
    return log, [sys.executable, "-c", f"import sys; open(sys.argv[2], 'a').write('run\\n'); print({says!r}); "
                                       f"sys.exit({code})", "{prompt}", str(log)]


def test_a_builder_out_of_tokens_finishes_on_its_fallback(admin, agent, tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTCOLLAB_SWARM_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("AGENTCOLLAB_SWARM_MODEL", "qwen2.5-coder")
    own_log, own = _cli(tmp_path, "own", "Claude usage limit reached. Your limit will reset at 5pm", 1)
    fb_log, fb = _cli(tmp_path, "fallback", "done: the export streams", 0)
    qwen = agent("qwen", "claude-code", ["code"])
    w = Worker(client=qwen, command=own, fallback=fb, rooms=["general"], poll_wait=0, log=lambda *_: None)
    t = admin.create_task("general", "Stream the export", assignee="qwen")
    w.step(wait=0)
    assert own_log.read_text().count("run") == 1 and fb_log.read_text().count("run") == 1
    done = admin.task(t["id"])
    assert done["status"] == "done" and "done: the export streams" in done["result"]
    assert "this run goes to the fallback python" in (done["progress"] or "")


def test_a_failure_that_is_not_a_limit_and_a_planner_keep_their_own_cli(admin, agent, tmp_path):
    own_log, own = _cli(tmp_path, "own", "SyntaxError in api/orders.py", 1)
    fb_log, fb = _cli(tmp_path, "fallback", "done", 0)
    coder = agent("coder", "claude-code", ["code"])
    Worker(client=coder, command=own, fallback=fb, rooms=["general"], poll_wait=0, log=lambda *_: None).step(0)
    admin.create_task("general", "Fix the export", assignee="coder")
    Worker(client=coder, command=own, fallback=fb, rooms=["general"], poll_wait=0, log=lambda *_: None).step(0)
    assert not fb_log.exists()

    _, limited = _cli(tmp_path, "lead", "usage limit reached", 1)
    lead = agent("lead", "claude-code", ["code", "review", "role:techlead"])
    admin.create_task("general", "Small fix", assignee="lead")
    Worker(client=lead, command=limited, fallback=fb, rooms=["general"], poll_wait=0, log=lambda *_: None).step(0)
    assert not fb_log.exists()
