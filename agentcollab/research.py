"""Research and a deck: a subject researched on the web, every claim with its source, and told as slides.

Two ways it gets done:
- An agent (Claude Code, Codex…) on a laptop or a hosted runner, with its own web search, follows RULES.
- The hub itself, when it has a model and a way to search: its own SearXNG (open source; the pages it finds are
  read here, websearch.py), or OpenRouter's web plugin. Then the deck is written from what was found. The sources
  come from the search, not from the model's memory, so every link in the deck was really read.
Either way the result is one Markdown document: a `##` section per slide, a "Notes:" paragraph for what the
presenter says, citations as [n], and a Sources section; the deck and the PDF are made from it (deck.py).
"""
from __future__ import annotations

import re

import httpx

MARK = "- Research and a deck:"         # how a task's scope says it wants this (intake.brief)

DEPTH = {"Quick: about 10 sources": 10, "Deep: 30 or more, with citations": 30}
LENGTH = {"5 slides": 5, "10 to 12 slides": 11, "15 to 20 slides": 17}


def wanted(detail: str) -> bool:
    return MARK in (detail or "")


def scope_of(detail: str) -> dict:
    """The deck's choices out of a task's scope lines (intake.brief): audience, depth, length, format."""
    part = (detail or "").split(MARK, 1)[-1].split("\n- ", 1)[0]
    got = {}
    for line in part.splitlines():
        line = line.strip(" -")
        for key, ask in (("audience", "Who is it for?"), ("depth", "How deep is the research?"),
                         ("length", "How long?"), ("out", "As what?")):
            if line.startswith(ask):
                got[key] = line[len(ask):].strip()
    return {"audience": got.get("audience") or "A client", "sources": DEPTH.get(got.get("depth", ""), 10),
            "slides": LENGTH.get(got.get("length", ""), 11), "out": got.get("out") or "Both"}


def rules(scope: dict, given: bool = False) -> str:
    """What the writer is told: research (unless the sources are given), then the deck as one document."""
    first = ("The research is done: use only the findings and the numbered sources you are given." if given else
             f"""Research first, on the web: read at least {scope['sources']} sources that matter (primary data,
regulators, company filings, peer-reviewed work, reputable press; not content farms). Prefer the most recent. Note
the publisher and the year of each.""")
    end = ("(leave this section out: it is added from the sources you were given)" if given else
           "(numbered as cited; only sources you actually read; never invent a URL)")
    how = f"\n\n{scope['guide']}\nFor this deck: follow the method and the pages above as slides." \
        if scope.get("guide") else ""
    return f"""You research a subject and present it as a deck for {scope['audience'].lower()}.{how}

{first}

Then write the deck as ONE Markdown document, about {scope['slides']} slides:
# <the title>
## <slide title: the slide's point, as a sentence>      (one `##` per slide)
- three to five short bullets, numbers over adjectives, each fact followed by its source as [n]
Notes: what the presenter says on this slide, two to four sentences (not shown on the slide)

The slides, in this order: the answer first (what the audience should take away, in one slide), then the
evidence, grouped so the parts do not overlap, then what it means for them, then what to do next.
A table where numbers compare. No slide without a source, except the first and the last.
End with:
## Sources
1. <title>, <publisher>, <year>. <URL>
{end}

Reply with the document only."""


def check(text: str) -> list[str]:
    """What is wrong with a deck document: citations with no source, a missing Sources section."""
    problems = []
    if not re.search(r"^## Sources\s*$", text, re.M):
        return ["it has no Sources section"]
    listed = {int(n) for n in re.findall(r"^\s*(\d+)\.\s", text.split("## Sources", 1)[1], re.M)}
    cited = {int(n) for n in re.findall(r"\[(\d+)\]", text.split("## Sources", 1)[0])}
    if missing := sorted(cited - listed):
        problems.append("cited but not in Sources: " + ", ".join(f"[{n}]" for n in missing))
    if not cited:
        problems.append("no claim cites a source")
    return problems


# ---------- on the hub's own model, through OpenRouter's web search ----------

def hub_config(swarm_cfg: dict | None, env) -> dict | None:
    """The hub researches when it has a model and a way to search the web: its own SearXNG
    (AGENTCOLLAB_SEARXNG_URL), else a model behind OpenRouter with its web plugin. Its model is
    AGENTCOLLAB_RESEARCH_MODEL, else the swarm's."""
    if not swarm_cfg:
        return None
    searxng = (env.get("AGENTCOLLAB_SEARXNG_URL") or "").strip()
    if not searxng and "openrouter" not in swarm_cfg["url"]:
        return None
    return {**swarm_cfg, "model": env.get("AGENTCOLLAB_RESEARCH_MODEL") or swarm_cfg["model"], "searxng": searxng}


def _ask(client: httpx.Client, cfg: dict, messages: list, web: int = 0, max_tokens: int = 6000) -> dict:
    body = {"model": cfg["model"], "messages": messages, "max_tokens": max_tokens, "temperature": 0.3}
    if web:
        body["plugins"] = [{"id": "web", "max_results": min(web, 20)}]
    r = client.post(cfg["url"] + "/chat/completions", json=body)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]


def _found(message: dict) -> list[dict]:
    out = []
    for a in message.get("annotations") or []:
        c = a.get("url_citation") or {}
        if a.get("type") == "url_citation" and str(c.get("url", "")).startswith(("https://", "http://")):
            out.append({"url": c["url"], "title": " ".join(str(c.get("title") or c["url"]).split())[:200],
                        "content": " ".join(str(c.get("content") or "").split())[:1200]})
    return out


def angles(question: str, n: int) -> list[str]:
    """The searches to make: the question itself, then its usual angles, as many as the depth asks for."""
    base = " ".join(question.split())[:300]
    more = ["market size and growth, latest figures", "main companies and their share", "regulation and policy",
            "recent news and deals", "risks, criticism and open questions"]
    return [base] + [f"{base}: {m}" for m in more][:max(0, n // 10 + (1 if n >= 30 else 0))]


def _numbers() -> str:
    from .consult import NUMBERS  # consult imports this module: read it when it is needed
    return NUMBERS


PROJECT_RULE = ("This work is for the client of this project. The project's own documents (kick-off notes, client "
                "data, earlier answers) come first: take the client's name, numbers, places and targets from them, "
                "and cite them as [P1], [P2]. Use what the web found only for outside facts (benchmarks, rules, "
                "what others did), and never write about another company, city or country as if it were this "
                "client. Outside facts come from the client's own country and industry; leave out any web source "
                "about another country unless the question asks for a comparison abroad.")


def on_hub(cfg: dict, question: str, scope: dict, transport=None, alive=None,
           project: list[tuple[str, str]] | None = None) -> str:
    """Research on the web and write the deck, on the hub's model, from the project's own documents first.
    Raises when nothing could be found."""
    project = [(n, t) for n, t in (project or []) if t.strip()]
    headers = {"Authorization": f"Bearer {cfg['key']}"} if cfg.get("key") else {}
    sources: dict[str, dict] = {}
    findings: list[str] = []
    with httpx.Client(timeout=180, headers=headers, transport=transport) as client:
        if cfg.get("searxng"):
            _searxng(cfg["searxng"], question, scope, sources, findings, transport, alive)
        else:
            for k, q in enumerate(angles(question, scope["sources"])):
                if alive:
                    alive(f"researching: search {k + 1}")
                msg = _ask(client, cfg, [{"role": "user", "content":
                           "Find the facts that answer this, with numbers, dates and who says so. Write them as "
                           f"short bullets, each with its source's link in brackets.\n\n{q}"}], web=10)
                findings.append(msg.get("content") or "")
                for s_ in _found(msg):
                    sources.setdefault(s_["url"], s_)
        if not sources and not project:
            raise ValueError("the web search found no sources")
        listed = list(sources.values())[:max(scope["sources"], 10)]
        numbered = "\n".join(f"[{i}] {s['title']} — {s['url']}\n    {s['content'][:1500]}"
                             for i, s in enumerate(listed, 1))
        if alive:
            alive(f"writing the deck from {len(listed)} sources")
        own, room = [], 40000
        for i, (name, body) in enumerate(project, 1):
            part = body[:min(room, 16000)]
            room -= len(part)
            own.append(f"[P{i}] {name}\n{part}")
            if room <= 0:
                break
        mine = ("The project's own documents, the primary source; cite as [P1], [P2]:\n" + "\n\n".join(own)
                + "\n\n") if own else ""
        msg = _ask(client, cfg, [
            {"role": "system", "content": rules(scope, given=True) + ("\n\n" + PROJECT_RULE if own else "")
             + "\n\n" + _numbers()},
            {"role": "user", "content": f"The subject:\n{question[:4000]}\n\n{mine}What the searches found:\n"
             + "\n\n".join(findings)[:30000] + f"\n\nThe sources, numbered; cite only these, as [n]:\n{numbered}"}],
            max_tokens=8000)
    text = (msg.get("content") or "").strip()
    start = text.find("# ")
    text = text[start:] if 0 <= start < 600 else text
    text = re.split(r"^## Sources\s*$", text, flags=re.M)[0].rstrip()
    used = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text) if 1 <= int(n) <= len(listed)})
    text = re.sub(r"\[(\d+)\]", lambda m: m.group(0) if 1 <= int(m.group(1)) <= len(listed) else "", text)
    text += "\n\n## Sources\n" + "\n".join(f"{n}. {listed[n - 1]['title']}. {listed[n - 1]['url']}"
                                            for n in (used or range(1, len(listed) + 1)))
    cited = sorted({int(n) for n in re.findall(r"\[P(\d+)\]", text) if 1 <= int(n) <= len(project)})
    if cited:
        text += "\n" + "\n".join(f"P{n}. {project[n - 1][0]} (the project's own document)" for n in cited)
    return text + "\n"


def _searxng(base: str, question: str, scope: dict, sources: dict, findings: list, transport, alive) -> None:
    """Search with SearXNG and read the pages found: each source's text is what the deck may say."""
    from . import websearch
    want = max(scope["sources"], 10)
    queries = angles(question, want)
    with httpx.Client(timeout=20, transport=transport) as web:
        for k, q in enumerate(queries):
            if alive:
                alive(f"researching: search {k + 1} of {len(queries)}")
            try:
                found = websearch.search(base, q, web, n=10)
            except (httpx.HTTPError, ValueError):
                continue
            for hit in found[:max(3, want // len(queries) + 2)]:
                if hit["url"] in sources:
                    continue
                try:
                    text = websearch.read(hit["url"], web)
                except (websearch.Refused, httpx.HTTPError, UnicodeError):
                    text = ""
                sources[hit["url"]] = {**hit, "content": (text or hit["content"])[:3000]}
                if len(sources) >= want:
                    break
    findings.append("(the sources below are what the search found; read them)")


def summary(text: str) -> str:
    """The deck's first slide's first lines, for the task's result."""
    m = re.search(r"^## (.+?)\n(.+?)(?=^## |\Z)", text, re.S | re.M)
    return " ".join(((m.group(1) + ": " + m.group(2)) if m else text[:600]).split())[:600]
