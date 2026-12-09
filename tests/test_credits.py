"""Credits: a model's tokens at its rate, so a plan's allowance means the same whichever model is used."""
from agentcollab import credits


def test_models_count_at_their_rates():
    assert credits.rate("nvidia/nemotron-3-ultra-550b-a55b") == 1.0
    assert credits.rate("claude-sonnet-5-5") == 4.0 and credits.rate("claude-opus-5-5") == 8.0
    assert credits.rate("qwen/qwen3-coder") == 0.4 and credits.rate("qwen/qwen3-coder-30b-a3b-instruct") == 0.15
    assert credits.rate("claude-haiku-5-5") == 0.2
    assert credits.rate("something-new", "anthropic") == 3.0 and credits.rate("", "openrouter") == 1.0
    assert credits.of(1000, "claude-sonnet-5-5") == 4000 and credits.of(3, "qwen3-coder-30b") == 1
    assert credits.of(0, "opus") == 0


def test_the_owner_changes_rates_without_a_release():
    rates = credits.table({"AGENTCOLLAB_GATEWAY_CREDITS": '{"sonnet": 2.5, "bad": "x", "huge": 5000}'})
    assert credits.rate("claude-sonnet-5-5", "", rates) == 2.5 and "bad" not in rates and "huge" not in rates
    assert credits.table({"AGENTCOLLAB_GATEWAY_CREDITS": "not json"}) == credits.RATES
