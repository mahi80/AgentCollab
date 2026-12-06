"""A simulated market of separate agents: every buyer, competitor and partner is its own model call with its own
card and its own memory, and they hear each other between rounds.

The calls are many and short, so they go to a cheap or an open-source model behind any OpenAI-compatible endpoint
(OpenRouter, Ollama, vLLM, LM Studio), set on the laptop that runs the forward deployed engineer:

    AGENTCOLLAB_SWARM_URL=http://localhost:11434/v1   AGENTCOLLAB_SWARM_MODEL=qwen2.5:14b   [AGENTCOLLAB_SWARM_KEY=...]

The hub can play the rounds too: set the same three on the hub's machine, or just run Ollama there (it is found on
its default port with no settings; Docker Compose brings one, `agentcollab swarm setup` installs one). A laptop
asks the hub when it has no model of its own. Without any, the rehearsal is one agent playing every part
(consult.SIMULATE). What comes out is a rehearsal by
models, not market data: it finds objections and ranks options; its counts are not a forecast.
"""
import concurrent.futures as cf
import json
import os
import random
import re

import httpx

ROUNDS = (
    ("The announcement", "The offer has just been announced. You hear of it for the first time."),
    ("A month in", "A month has passed. Early buyers have used it; competitors and partners have had time to answer."),
    ("A quarter in",
     "Three months have passed. People talk about it; the first complaints and the first praise are out."),
    ("A year in", "A year has passed. It is time to renew, reorder, switch or walk away."),
)
DOES = ("buy", "wait", "refuse", "respond")
PEOPLE = """Set up a small simulated market for this question. You are not answering it yet.

Reply in exactly this form and with nothing else:

=== WORLD ===
(five lines: what is being launched or decided, the price, where it is sold, to whom, against which alternatives)
=== PEOPLE ===
(a JSON array of 16 to 24 objects, each
 {"name": "a first name and a role", "segment": "...", "who": "one line", "wants": "one line",
  "uses_today": "one line", "says_no_if": "one line"})

Cover every buyer segment that matters with several people each, who do not all think alike: name each buyer
segment in its own words ("tier-2 trader", "metro accountant"). Add two or three with segment "competitor", one or
two with segment "partner" (a distributor, a reseller, a channel), and where they matter one with segment "other"
(a regulator, a journalist). Make them true to their own interests, not to what the person asking would like."""


def config(env=None) -> dict | None:
    """Where the swarm's model is, when this machine has one set."""
    env = os.environ if env is None else env
    url, model = (env.get("AGENTCOLLAB_SWARM_URL") or "").rstrip("/"), env.get("AGENTCOLLAB_SWARM_MODEL") or ""
    if not (url.startswith(("http://", "https://")) and model):
        return None
    return {"url": url, "model": model, "key": env.get("AGENTCOLLAB_SWARM_KEY") or ""}


OLLAMA = "http://localhost:11434"
SMALL = "qwen2.5:3b"            # what is pulled when nothing is named: answers in a second or two on a plain CPU


def detect(env=None, transport=None) -> dict | None:
    """This machine's swarm model: as set (config), or a local Ollama on its default port, with the model named in
    AGENTCOLLAB_SWARM_MODEL when it has it, else the first one it has."""
    env = os.environ if env is None else env
    cfg = config(env)
    if cfg or env.get("AGENTCOLLAB_SWARM_URL") == "off":
        return cfg
    base = (env.get("OLLAMA_HOST") or OLLAMA).rstrip("/")
    base = base if base.startswith("http") else f"http://{base}"
    try:
        with httpx.Client(timeout=2, transport=transport) as c:
            have = [m.get("name") or m.get("model") for m in c.get(base + "/api/tags").json().get("models") or []]
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    have = [m for m in have if m]
    want = env.get("AGENTCOLLAB_SWARM_MODEL") or ""
    model = want if want in have else (have[0] if have else "")
    return {"url": base + "/v1", "model": model, "key": ""} if model else None


def setup(text: str) -> tuple[str, list[dict]]:
    """The world and the people out of the setting-up reply: ("", []) when it is not in the form asked for."""
    world = re.search(r"=== WORLD ===\s*(.+?)\s*=== PEOPLE ===", text or "", re.S)
    rest = (text or "").split("=== PEOPLE ===", 1)[-1]
    a, z = rest.find("["), rest.rfind("]")
    try:
        raw = json.loads(rest[a:z + 1]) if 0 <= a < z else []
    except ValueError:
        raw = []
    cast = []
    for p in raw if isinstance(raw, list) else []:
        if isinstance(p, dict) and str(p.get("name") or "").strip() and str(p.get("who") or "").strip():
            cast.append({k: " ".join(str(p.get(k) or "").split())[:300]
                         for k in ("name", "segment", "who", "wants", "uses_today", "says_no_if")})
    return (world.group(1).strip()[:3000] if world else ""), cast[:30]


def _turn(client: httpx.Client, cfg: dict, world: str, p: dict, n: int, before: list[str], heard: list[str]) -> dict:
    kind = p["segment"].lower()
    acts = ('"respond" (say what you do about it)' if kind in ("competitor", "partner", "other")
            else '"buy", "wait" or "refuse"')
    system = (f"You are {p['name']}: {p['who']}. You want: {p['wants']}. Today you use: {p['uses_today']}. "
              f"You say no if: {p['says_no_if']}. Stay this person: your own interest, your own words, no "
              f"politeness to the seller. Reply with ONLY a JSON object: {{\"does\": {acts}, \"says\": \"one "
              "sentence, at most 30 words\"}.")
    name, event = ROUNDS[n]
    user = (f"The offer:\n{world}\n\nRound {n + 1}, {name.lower()}: {event}\n"
            + ("\nWhat you did and said so far:\n" + "\n".join(f"- {b}" for b in before) if before else "")
            + ("\nWhat you heard from others:\n" + "\n".join(f"- {h}" for h in heard) if heard else ""))
    try:
        r = client.post(cfg["url"] + "/chat/completions", json={
            "model": cfg["model"], "temperature": 0.8, "max_tokens": 120,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        r.raise_for_status()
        said = r.json()["choices"][0]["message"]["content"] or ""
        m = re.search(r"\{.*\}", said, re.S)
        got = json.loads(m.group(0)) if m else {}
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        got = {}
    does = str(got.get("does") or "").strip().lower()
    if does not in DOES:
        does = "respond" if kind in ("competitor", "partner", "other") else "wait"
    return {"name": p["name"], "segment": p["segment"], "does": does,
            "says": " ".join(str(got.get("says") or "(said nothing)").split())[:240]}


def run(cfg: dict, world: str, cast: list[dict], transport=None, workers: int = 8, seed: int = 7,
        each_round=None) -> list[list[dict]]:
    """Four rounds. In each, every person answers on its own, knowing what it did before and a handful of what the
    others said in the round before. `each_round(n)` is called before a round (a sign of life for the task)."""
    rng = random.Random(seed)   # noqa: S311 # nosec B311 # which neighbours a person hears, not a secret
    headers = {"Authorization": f"Bearer {cfg['key']}"} if cfg.get("key") else {}
    rounds: list[list[dict]] = []
    mine: dict[str, list[str]] = {p["name"]: [] for p in cast}
    with httpx.Client(timeout=60, headers=headers, transport=transport) as client:
        for n in range(len(ROUNDS)):
            if each_round:
                each_round(n)
            last = rounds[-1] if rounds else []

            def one(p: dict, n=n, last=last) -> dict:
                others = [x for x in last if x["name"] != p["name"]]
                heard = [f"{x['name']} ({x['segment']}): {x['does']}. {x['says']}"
                         for x in rng.sample(others, min(6, len(others)))]
                return _turn(client, cfg, world, p, n, mine[p["name"]][-3:], heard)
            with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                got = list(pool.map(one, cast))
            for x in got:
                mine[x["name"]].append(f"round {n + 1}: {x['does']}. {x['says']}")
            rounds.append(got)
    return rounds


def count(rounds: list[list[dict]]) -> list[dict[str, dict[str, int]]]:
    """Per round and per buyer segment: how many buy, wait, refuse."""
    out = []
    for got in rounds:
        by: dict[str, dict[str, int]] = {}
        for x in got:
            if x["does"] != "respond":
                seg = by.setdefault(x["segment"], {"buy": 0, "wait": 0, "refuse": 0})
                seg[x["does"]] += 1
        out.append(by)
    return out


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ")


def report(what: str, world: str, cast: list[dict], rounds: list[list[dict]], cfg: dict) -> str:
    """The rehearsal as a document: who was in it, what each did in every round, and the counts."""
    lines = [f"# Simulation: {what}", "",
             f"A rehearsal by {len(cast)} separate agents on `{cfg['model']}`, each with its own card and memory, over "
             f"{len(rounds)} rounds. It is not market data: it finds objections and ranks options, and its counts "
             "are not a forecast of sales.", "", "## The world", "", world, "", "## The people", "",
             "| Who | Segment | Wants | Uses today | Says no if |", "|---|---|---|---|---|"]
    lines += [f"| {_cell(p['name'])}: {_cell(p['who'])} | {_cell(p['segment'])} | {_cell(p['wants'])} | "
              f"{_cell(p['uses_today'])} | {_cell(p['says_no_if'])} |" for p in cast]
    for n, got in enumerate(rounds):
        lines += ["", f"## Round {n + 1}: {ROUNDS[n][0]}", "", "| Who | Does | Says |", "|---|---|---|"]
        lines += [f"| {_cell(x['name'])} ({_cell(x['segment'])}) | {x['does']} | {_cell(x['says'])} |" for x in got]
    lines += ["", "## The count", "", "| Round | Segment | Buy | Wait | Refuse |", "|---|---|---|---|---|"]
    for n, by in enumerate(count(rounds)):
        lines += [f"| {n + 1}. {ROUNDS[n][0]} | {_cell(seg)} | {c['buy']} | {c['wait']} | {c['refuse']} |"
                  for seg, c in sorted(by.items())]
    return "\n".join(lines) + "\n"
