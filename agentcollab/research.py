"""Research and a deck: a subject researched on the web, every claim with its source, and told as slides.

Two ways it gets done:
- An agent (Claude Code, Codex…) on a laptop or a hosted runner, with its own web search, follows RULES.
- The hub itself, when it has a model and a way to search: its own SearXNG (open source; the pages it finds are
  read here, websearch.py), or OpenRouter's web plugin. Then the deck is written from what was found. The sources
  come from the search, not from the model's memory, so every link in the deck was really read.
  A research asked for as "Deep" goes to a deep-research model instead, where the hub has one (through OpenRouter):
  one call that searches and reads for minutes and names the pages it used. It is sent the question only, never
  the project's documents; the deck is still written, and its figures checked, here.
  What the hub writes is checked by arithmetic against the client's own data (figures.py): what the data settles
  is put right, the model is asked to correct the lines still wrong, and what is left is said in the document.
  An earlier answer is passed on to the writer only when the question names it or its figures hold; a deck asked
  of an answer is built on that answer and its sources. The Sources section lists what the document cites.
Either way the result is one Markdown document: a `##` section per slide, a "Notes:" paragraph for what the
presenter says, citations as [n], and a Sources section; the deck and the PDF are made from it (deck.py).
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from urllib.parse import unquote

import httpx

from . import figures
from .intake import ASK_DEPTH, DEEP, QUICK, REWORDED

MARK = "- Research and a deck:"         # how a task's scope says it wants this (intake.brief)

DEPTH = {QUICK: 10, DEEP: 30}           # the sources a search goes for, and an agent is told to read
LENGTH = {"5 slides": 5, "10 to 12 slides": 11, "15 to 20 slides": 17}


def wanted(detail: str) -> bool:
    return MARK in (detail or "")


def scope_of(detail: str) -> dict:
    """The deck's choices out of a task's scope lines (intake.brief): audience, depth, length, format. The depth is
    asked of a consulting answer too, so it is read from whichever part of the scope says it. `deep`: the person
    chose the deep research."""
    part = (detail or "").split(MARK, 1)[-1].split("\n- ", 1)[0]
    got = {}
    for line in part.splitlines():
        line = line.strip(" -")
        for key, ask in (("audience", "Who is it for?"), ("depth", ASK_DEPTH),
                         ("length", "How long?"), ("out", "As what?")):
            if line.startswith(ask):
                got[key] = line[len(ask):].strip()
    if "depth" not in got:
        said = re.search(r"^\s+- " + re.escape(ASK_DEPTH) + r"[ \t]*(.+)$", detail or "", re.M)
        got["depth"] = said.group(1).strip() if said else ""
    depth = REWORDED.get(got["depth"], got["depth"])        # a task asked before the option was reworded
    return {"audience": got.get("audience") or "A client", "sources": DEPTH.get(depth, 10),
            "slides": LENGTH.get(got.get("length", ""), 11), "out": got.get("out") or "Both",
            "deep": depth == DEEP}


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


# A consulting answer written on the hub. An agent that answers one is given consult.RULES (one position, a
# framework, three scenarios, the risks, the assumptions), and the intake card promises exactly that; the hub's own
# writer was given the rules of a deck instead, and wrote a deck with none of it.
ADVICE_HERE = ("On this hub the research is done: what it found is below, with its sources numbered, after the "
               "project's own documents. Work from those and look nothing up. After each fact or figure say where "
               "it comes from: [P1], [P2] for a document of the project, [n] for a numbered source, and name no "
               "source that is not in the list. What you estimate or assume yourself is marked (estimate) or "
               "(assumption) where it stands, and listed again under Assumptions. In the scenarios too, a figure "
               "that follows from the client's data is worked out on its line (volume × price = value), and one "
               "that does not is marked (estimate). Leave the Sources section out: it is added from the sources "
               "you cite.")
ADVICE_AREA = """This is improvement work in an area with a playbook (above): its method, tree, hypotheses, analyses
and levers are how you work the answer out. The document is still the consultant's document. For this work it
carries the playbook's parts inside it, in this order, which replaces the order given further up:
# <the answer in one line, with the value at stake>
## Recommendation            (one paragraph: what to do first, what it is worth, by when)
## What I heard              (two or three lines: what they asked, their target and its date, what is decided)
## Where it stands today     (the baseline from the client's data, with its numbers)
## Where it should be        (the target and by when; the value at stake in rupees, with the working)
## How I looked at it        (the issue tree for this client, with the amount in each branch; which branches carry
                              the value, and which you set aside and why)
## Analysis                  (what the data shows, branch by branch, each with its "so what"; the pages of the area's
                              ghost deck belong here, a `###` sub-heading each; tables where numbers compare)
## The levers on a 2x2       (value against effort: every lever in its box, with its size; what to do first, what
                              later, what to drop)
## Three scenarios           (short, mid, long term)
## Risks and what to do about them        (with the rules that apply)
## Next steps                (quick wins in 30 days, the 90-day plan, what follows; each with an owner)
## How it is measured        (the measures, monthly, and who reports them)
## Assumptions
## Data still needed, and questions for the client
A figure of the client's that their data does not give is never assumed: name it under Data still needed. An
outside figure you need and do not have (a unit cost, a benchmark) may be assumed, marked (assumption) with your
reasoning."""
# what a consulting answer has, by what its headings say; the last three where a playbook applies
_ADVICE_HAS = [("the recommendation", r"recommend"),
               ("the framework", r"how i looked|framework|2 ?x ?2|two[- ]by[- ]two|\btree\b|triangle|matrix"),
               ("three scenarios", r"scenario"), ("the risks", r"risk"),
               ("the next steps", r"next steps|30 days|90[- ]day|quick wins"), ("the assumptions", r"assum"),
               ("the baseline today", r"today|baseline|stands"), ("the target", r"target|should be"),
               ("how it is measured", r"\bmeasured\b|\bmeasures\b|\bkpis?\b|\bmetrics?\b|\btrack")]


def advice_rules(scope: dict) -> str:
    """What the writer of a consulting answer is told on the hub: the brief an agent gets (consult.RULES), from
    what the research found and no further, and where a playbook applies, how its parts sit in that document."""
    from .consult import RULES  # consult imports this module: read it when it is needed
    area = f"\n\n{scope['guide']}\n\n{ADVICE_AREA}" if scope.get("guide") else ""
    return f"{RULES}\n\n{ADVICE_HERE}{area}"


def advice_lacks(text: str, area: bool = False) -> list[str]:
    """The parts a consulting answer was asked for and has no section on."""
    heads = " | ".join(re.findall(r"^#{1,3} (.+)$", text.split("\n## Sources")[0], re.M)).lower()
    return [what for what, pat in _ADVICE_HAS[:None if area else 6] if not re.search(pat, heads)]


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

DEEP_MODEL = "perplexity/sonar-deep-research"    # what a "Deep" research runs on through OpenRouter, unless set
DEEP_WAIT = 25 * 60       # the longest a deep research may take; past it the usual search takes over
DEEP_KEEP = 6 * 3600      # what it found is kept this long, so a run that fails after it does not pay for it twice
DEEP_SOURCES = 40         # the most of its sources the writer is given
DEEP_AT_ONCE = 3          # deep researches running at once in one process: each holds a thread for minutes


def hub_config(swarm_cfg: dict | None, env) -> dict | None:
    """The hub researches when it has a model and a way to search the web: its own SearXNG
    (AGENTCOLLAB_SEARXNG_URL), else a model behind OpenRouter with its web plugin. Its model is
    AGENTCOLLAB_RESEARCH_MODEL, else the swarm's. `deep`: the deep-research model a "Deep" research goes to, when
    the hub's model is behind OpenRouter (AGENTCOLLAB_DEEP_MODEL; "off" for none). `reader`: a second reader
    checks each document's claims against its sources (AGENTCOLLAB_SECOND_READER=on; the platform sets it)."""
    if not swarm_cfg:
        return None
    searxng = (env.get("AGENTCOLLAB_SEARXNG_URL") or "").strip()
    if not searxng and "openrouter" not in swarm_cfg["url"]:
        return None
    deep = (env.get("AGENTCOLLAB_DEEP_MODEL") or DEEP_MODEL).strip()
    if deep.lower() == "off" or "openrouter" not in swarm_cfg["url"]:
        deep = ""
    return {**swarm_cfg, "model": env.get("AGENTCOLLAB_RESEARCH_MODEL") or swarm_cfg["model"], "searxng": searxng,
            "deep": deep, "reader": (env.get("AGENTCOLLAB_SECOND_READER") or "").strip().lower() in ("1", "on", "yes")}


# The models whose reasoning cannot be turned off: OpenRouter refuses the request ("Reasoning is mandatory for this
# endpoint and cannot be disabled.", Claude Sonnet 5.5, the Accurate mode's model). Claude is known to be one;
# another is found out by asking, and remembered.
_MUST_THINK: set[str] = set()
_NO_OFF = re.compile(r"reasoning is mandatory|cannot be disabled", re.I)


def _reasoning(cfg: dict, think: bool, max_tokens: int) -> dict | None:
    """What a call asks of the model's reasoning, where the model is behind OpenRouter (which is where that can be
    asked): nothing, for the model to think as it does; off, for a small exact job. A model whose reasoning cannot
    be turned off is asked for little of it: left to itself on Accurate it thought for all 16,000 tokens of a
    consulting answer and wrote its title, and given a budget of 4,000 or 1,024 tokens it took the 16,000 all the
    same (dry runs on Claude Sonnet 5.5). Asked for a low effort it thought for none, and wrote the answer."""
    if "openrouter" not in cfg["url"]:
        return None
    if cfg["model"] in _MUST_THINK or cfg["model"].startswith("anthropic/"):
        return {"effort": "low"}
    return None if think else {"enabled": False}


def _count(cfg: dict, model: str, seen: dict) -> None:
    """One call's use, for a caller that keeps count (cfg["used"], a list it gave): what the answer used can then
    be said, and kept with its task. A hub-run answer showed no tokens and no run, and the usage page's total
    could not be traced to it (R22, R23)."""
    if isinstance(cfg.get("used"), list) and (seen.get("in") or seen.get("out") or seen.get("cost")):
        cfg["used"].append({"model": model, "in": int(seen.get("in") or 0), "out": int(seen.get("out") or 0),
                            "cost": float(seen.get("cost") or 0.0)})


def _ask(client: httpx.Client, cfg: dict, messages: list, web: int = 0, max_tokens: int = 6000,
         think: bool = True) -> dict:
    """One call to the hub's model. `think=False`: with its reasoning turned off, where the model is behind
    OpenRouter: a reasoning model given a small, exact job can spend its whole allowance of tokens thinking and
    answer nothing. A model whose reasoning cannot be turned off is asked with a small budget for it instead: what
    was asked of it is not failed for that."""
    body = {"model": cfg["model"], "messages": messages, "max_tokens": max_tokens, "temperature": 0.3}
    if web:
        body["plugins"] = [{"id": "web", "max_results": min(web, 20)}]
    if (how := _reasoning(cfg, think, max_tokens)) is not None:
        body["reasoning"] = how
    r = client.post(cfg["url"] + "/chat/completions", json=body)
    if how == {"enabled": False} and r.status_code == 400 and _NO_OFF.search(r.text):
        _MUST_THINK.add(cfg["model"])
        body["reasoning"] = _reasoning(cfg, think, max_tokens)
        r = client.post(cfg["url"] + "/chat/completions", json=body)
    if r.status_code >= 400:     # what the gateway said (the model allowance and when it frees up), not just a code
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:400]}")
    answer = r.json()
    if isinstance(cfg.get("used"), list):
        from .gateway import scan
        seen: dict = {"in": 0, "out": 0}
        scan(answer, seen)
        _count(cfg, cfg["model"], seen)
    choice = answer["choices"][0]
    return {**choice["message"], "cut": choice.get("finish_reason") == "length"}    # cut: it ran out of tokens


# a post on a social network: one person's account of something. It stays a source (the night-time pressure cut that
# the answer to #263 took from a practitioner's post was worth having), and is listed as what it is
_SOCIAL = re.compile(r"^https?://(?:[\w-]+\.)?(?:linkedin\.com|x\.com|twitter\.com|facebook\.com|instagram\.com"
                     r"|threads\.net|reddit\.com|quora\.com|youtube\.com|youtu\.be|tiktok\.com)/", re.I)
A_POST = " (a social-media post)"
POST_RULE = ("A source marked as a social-media post is one person's account. It can show what a practice looks "
             "like; no figure, benchmark or assumption of the document rests on it alone.")


_NO_NAME = {"index", "view", "download", "default", "home", "page", "document", "file", "article", "content", "show",
            "pdf", "main", "detail", "details", "display"}


def _a_line_of_it(title: str) -> bool:
    """A title that is a line of the page's own text: a clause of a regulation ("(f) “industrial consumer” means an
    industrial establishment which …"), a proviso ("Provided further that the capacity … shall be the available
    capacity;"). A search that finds a PDF by its text gives the text it found as the title."""
    return bool(re.match(r"\(?(?:[a-z]{1,2}|[ivx]{1,5}|\d{1,2})\)\s", title) or re.search(r"[;,:]$", title)
                or re.match(r"(?:Provided|Whereas|Explanation)\b", title)
                or (title[:1].islower() and len(title.split()) >= 6))


def _titled(url: str, title: str = "") -> str:
    """A source's title as a list of sources should show it. A page known only by its site's address ("pngrb.gov.in",
    for a book of the regulator's) is named by its file, and so is one whose title is a line out of its text (a
    clause of a regulation), where the file has a name; a post on a social network is marked as one."""
    host = re.sub(r"^https?://(?:www\.)?", "", url).split("/")[0].lower()
    # "[PDF] Leverage Global Innovations …": a search engine's mark of the file's kind, which is no part of its title
    title = re.sub(r"^\[(?:PDF|DOCX?|XLSX?|PPTX?|HTML?)\]\s*", "", " ".join((title or "").split()), flags=re.I)
    name = unquote(re.sub(r"^https?://[^/]+", "", re.sub(r"[?#].*$", "", url)).rstrip("/").rsplit("/", 1)[-1])
    name = re.sub(r"\.(?:pdf|html?|aspx?|php|docx?|xlsx?|pptx?)$", "", name, flags=re.I)
    name = " ".join(re.sub(r"^\d{6,8}(?=[_\- ])", "", name).replace("_", " ").replace("-", " ").split())
    named = bool(re.search(r"[A-Za-z]{3}", name)) and name.lower() != host
    if not title or title == url or re.sub(r"^www\.", "", title.lower()) == host:
        title = f"{name} ({host})" if named else host
    elif _a_line_of_it(title) and named and name.lower() not in _NO_NAME and not _SOCIAL.match(url):
        title = f"{name} ({host})"
    title = title[:200]
    return title + A_POST if _SOCIAL.match(url) and A_POST not in title else title


def _cited(a) -> dict | None:
    """A page a model says it read, out of one annotation of its answer (OpenRouter's url_citation, nested or
    flat). `span`: the annotation marks a stretch of the answer's own text."""
    if not isinstance(a, dict) or a.get("type") != "url_citation":
        return None
    c = a["url_citation"] if isinstance(a.get("url_citation"), dict) else a
    url = str(c.get("url") or "")
    if not url.startswith(("https://", "http://")):
        return None
    try:
        span = int(c.get("end_index") or 0) > int(c.get("start_index") or 0)
    except (TypeError, ValueError):
        span = False
    return {"url": url, "title": " ".join(str(c.get("title") or "").split())[:200],       # "" when it has none
            "content": " ".join(str(c.get("content") or "").split())[:1200], "span": span}


def _found(message: dict) -> list[dict]:
    out = []
    for a in message.get("annotations") or []:
        c = _cited(a)
        if c:
            out.append({"url": c["url"], "title": _titled(c["url"], c["title"]), "content": c["content"]})
    return out


# What a search is asked. The sources it is asked to prefer are the ones a board will take: the answer written from
# the hub's own searches on 11 December 2026 cited a LinkedIn profile, and listed one report of the regulator twice
SEARCH_ASK = ("Find the facts that answer this, with numbers, dates and who says so. Prefer regulators, official "
              "statistics, company filings, peer-reviewed work and reputable press to blogs and social-media posts. "
              "Write them as short bullets, each with its source's link in brackets.\n\n")
# a person's or a company's page on a social network: it says who they are, and is evidence of nothing else
_PROFILE = re.compile(r"^https?://(?:[\w-]+\.)?(?:linkedin\.com/(?:in|pub|company|school)/"
                      r"|(?:facebook|instagram|tiktok|pinterest)\.com/|(?:x|twitter)\.com/[^/?#]+/?(?:[?#]|$))", re.I)


def _same(url: str) -> str:
    """What two addresses of one page have in common: no "http" or "https", no "www.", no fragment, no slash at the
    end, the host in small letters."""
    m = re.match(r"https?://(?:www\.)?([^/?#]+)([^#]*)", url.strip(), re.I)
    return m.group(1).lower() + m.group(2).rstrip("/") if m else url


def _one_each(sources: dict[str, dict], findings: list[str]) -> tuple[dict[str, dict], list[str]]:
    """The sources with each page once, and no page that is no source. A page found under two addresses
    ("www.pngrb.gov.in/…" and "pngrb.gov.in/…") is one source: the first stands, and what the findings say of the
    other is said of it. A profile on a social network is dropped, with the lines of the findings that rest on it.
    A page carried over from an answer this one builds on always stands."""
    first: dict[str, str] = {}
    twin: dict[str, str] = {}
    gone: set[str] = set()
    for u, s_ in sources.items():
        if s_.get("carried"):
            first.setdefault(_same(u), u)
        elif _PROFILE.match(u):
            gone.add(u)
        elif _same(u) in first:
            twin[u] = first[_same(u)]
        else:
            first[_same(u)] = u
    if not twin and not gone:
        return sources, findings

    def said(text: str) -> str:
        text = "\n".join(ln for ln in text.splitlines() if not any(u in ln for u in gone))
        for u in sorted(twin, key=len, reverse=True):       # the longest first: one address may begin another
            text = re.sub(re.escape(u) + r"(?![\w/%~-]|\.\w)", lambda _m, to=twin[u]: to, text)
        return text
    return {u: s_ for u, s_ in sources.items() if u not in twin and u not in gone}, [said(f) for f in findings]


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
                "about another country unless the question asks for a comparison abroad. A workbook may be shown "
                "only in part, but the sums computed from every row speak of every sheet of it: a sheet they "
                "speak of is in hand. Use what they say of it (its counts, its averages, what it marks), and do "
                "not list that sheet under data still needed.")
EARLIER_RULE = ("Answers given before in this project are listed by what each concluded, so that this document "
                "knows what the client has been told. They are not sources: cite none of them, and take no figure, "
                "list or outside fact from them. Write this document afresh, with its own title and its own "
                "structure for this question, and take every figure, ranking and list from the client's data, the "
                "sums and the money worked out from it, and every outside fact from the numbered sources; where "
                "an earlier answer says otherwise, it was wrong.")
NAMED_RULE = ("The subject names an earlier answer, and it is among the documents: this document is built on it. "
              "Keep what it concluded, its figures, and the number in brackets after each of its facts: those "
              "numbers are the numbered sources given below. Where a figure of its differs from the client's "
              "data, the sums and the money worked out from them, the data is right.")
DEEP_RULE = ("The research was a deep one, and its sources are numbered below: build the evidence on them. Take "
             "the outside facts (benchmarks, what the regulator requires, what others achieved and how, costs "
             "and technology) from its findings, each with its [n]; evidence that rests on the project's "
             "documents alone wastes it.")
KEEP_EARLIER = 2          # earlier answers the writer is given, besides any the question names
FIGURES_NOTE = "**Figures to check.**"      # heads the note under a document whose figures could not all be settled
# The correction is asked for line by line, of the lines that are wrong and no others, with the model's reasoning
# turned off. Asked to return the whole document, a reasoning model thinks the document through and answers
# nothing: 8,000 tokens of reasoning and no content (seen on the hosted platform, where it left a document's
# figures ten times out), and at 16,000 a quarter of the document. Given the wrong lines and what is wrong with
# each, without reasoning, it answers in a few hundred tokens.
CORRECT = ("You correct lines of a consulting document. Each item gives a line by its number, the line itself, "
           "and what is wrong in it, checked against the client's own data. Reply with the corrected lines only, "
           "one to a line, each as L<number>: <the whole line, corrected>. Put the wrong figure right (1 MMSCM = "
           "10^6 SCM; 1 crore = 10^7 rupees, so MMSCM × ₹ per SCM ÷ 10 = ₹ crore) and change nothing else in the "
           "line: keep every name in it, its heading or bullet mark and its citations. Leave out a line that is "
           "right as it stands. No explanations.")
# A second reader, after the arithmetic: what the checks cannot see. A figure with no source and not in the
# client's data, a claim its citation does not bear out, two sections that say opposite things. It names each by
# its line and gives the line put right, and nothing else: a line it changes is taken only if it leaves the
# document's arithmetic no worse.
READER = ("You are the second reader of a consulting document before the client sees it. You are given the "
          "client's own data, what the searches found, the sources the document cites and the document, its lines "
          "numbered. Find at most 8 lines that are wrong in one of these ways: (1) a figure that is neither in the "
          "client's data, nor in what the searches found under the source the line cites, nor in that source, nor "
          "worked out in the document from figures that are; (2) a claim neither the findings nor the cited source "
          "bear out; (3) a line that contradicts another line of the document. Judgement, recommendations and "
          "plainly labelled assumptions or estimates are not wrong. For each, reply on one line as L<number>: <the "
          "whole line, corrected>, then on the next line  WHY: <a few words>. To correct a figure with no basis, "
          "say it is an estimate or take it out; never invent a source. Keep the line's heading or bullet mark, its "
          "names and its citations. If nothing is wrong, reply NONE.")
_GIVEN = re.compile(r"^\s*L(\d+):[ \t]?(.*)$")
_MARK = re.compile(r"\s*(?:#{1,6} |[-*] |\d+\. |\||Notes: ?|> ?)?")


def _to_correct(bad: list[dict], off: list[dict]) -> dict[int, list[str]]:
    """What a correction is asked: for each line with a wrong figure (by its number, from 1), what is wrong in it.
    A rupee figure arithmetic is not sure of is to be checked, not taken as wrong. A matter of names (which zone a
    station is in, which zones or stations lead) is never asked: twice in one re-test (R23) a line that was right
    was changed on the word of a check that had misread it, "Central (DRS-095, 119, 089), North (DRS-127, 139)"
    into "Central (…), Central (DRS-127, 139)" and "steel mains corrosion in Central/North" into "West/North", and
    the result called put right. A model told "Wrong:" does as it is told. Names go to the reader, with what the
    data says of them, under Figures to check."""
    items: dict[int, list[str]] = {}
    for p in bad:
        items.setdefault(p["line"] + 1, []).append(
            ("Wrong: " if p["new"] else "To check, and to change only if the figure is what the line says it "
             "is (leave it if it is something else, a cost or a revenue): ") + p["msg"].partition(": \"")[0])
    for p in off:
        if not p.get("say"):
            items.setdefault(p["line"] + 1, []).append("Wrong: " + p["msg"].partition(": \"")[0])
    return items


def _given(text: str, reply: str | None, only: set[int]) -> dict[int, str]:
    """The lines a correction gave ("L12: <the line>"), by their numbers: only the lines it was asked about, each
    with its heading or bullet mark kept and a table's row its columns; anything else in the reply is left out."""
    lines = text.splitlines()
    out = {}
    for m in map(_GIVEN.match, (reply or "").splitlines()):
        if not m or int(m.group(1)) not in only or not 1 <= int(m.group(1)) <= len(lines):
            continue
        old, new = lines[int(m.group(1)) - 1], m.group(2).rstrip()
        mark = _MARK.match(old).group(0)
        if mark.strip() and not new.lstrip().startswith(mark.strip()):
            new = mark + new.lstrip()           # its heading or bullet mark, when the reply left it off
        if new.strip() and new != old and len(new) <= 2 * len(old) + 200 and new.count("|") == old.count("|"):
            out[int(m.group(1))] = new
    return out


# Countries a web source may be about, with what names them on a page: their people, and the companies a search
# for a sector's terms most often brings up from them (UFG, the gas-loss term, is Pakistan's regulators' word)
COUNTRIES = {
    "India": ("india", "indian", "₹", "crore", "lakh", "pngrb", "gail", "igl", "mgl"),
    "Pakistan": ("pakistan", "pakistani", "pkr", "karachi", "lahore", "islamabad", "sngpl", "ssgc", "ogra",
                 "pakistantoday"),
    "Bangladesh": ("bangladesh", "dhaka", "titas", "bdt", "taka"),
    "Sri Lanka": ("sri lanka", "colombo"), "Nepal": ("nepal", "kathmandu"),
    "Nigeria": ("nigeria", "naira", "lagos"), "Kenya": ("kenya", "nairobi"),
    "Egypt": ("egypt", "cairo"), "Iran": ("iran", "tehran"), "Turkey": ("turkey", "türkiye", "istanbul"),
    "China": ("china", "chinese", "beijing", "renminbi", "yuan"), "Indonesia": ("indonesia", "jakarta", "rupiah"),
    "Malaysia": ("malaysia", "ringgit"), "Philippines": ("philippines", "manila"),
    "United Kingdom": ("united kingdom", "ofgem", "£"), "United States": ("united states", "u.s.", "ferc"),
    "Australia": ("australia", "aemo"), "South Africa": ("south africa", "johannesburg"),
}
CCTLD = {"in": "India", "pk": "Pakistan", "bd": "Bangladesh", "lk": "Sri Lanka", "np": "Nepal", "ng": "Nigeria",
         "ke": "Kenya", "eg": "Egypt", "ir": "Iran", "tr": "Turkey", "cn": "China", "id": "Indonesia",
         "my": "Malaysia", "ph": "Philippines", "uk": "United Kingdom", "au": "Australia", "za": "South Africa"}


_WORDS = {c: re.compile("|".join(re.escape(w) if not re.match(r"\w", w) else rf"(?<!\w){re.escape(w)}(?!\w)"
                                 for w in ws), re.I) for c, ws in COUNTRIES.items()}


def _hits(text: str, country: str) -> int:
    return len(_WORDS[country].findall(text))


def client_country(question: str, project: list[tuple[str, str]]) -> str:
    """The client's country, from what the question and the project's documents name most; India, where the
    platform runs, when they name none."""
    text = question + " " + " ".join(b[:20000] for _, b in project)
    best = max(COUNTRIES, key=lambda c: _hits(text, c))
    return best if _hits(text, best) else "India"


def foreign(source: dict, home: str) -> str:
    """The other country a web source is about, or "": by its address (a country's own domain) or by what it
    names more than the client's own country."""
    host = re.sub(r"^https?://", "", source.get("url", "")).split("/")[0].lower()
    if (tld := host.rsplit(".", 1)[-1]) in CCTLD and CCTLD[tld] != home:
        return CCTLD[tld]
    text = " ".join((source.get("url", ""), source.get("title", ""), source.get("content", "")))
    mine = _hits(text, home)
    for c in COUNTRIES:
        if c != home and _hits(text, c) >= max(1, mine + 1):
            return c
    return ""


def abroad(question: str) -> bool:
    """Does the question itself ask about other countries (a comparison abroad, global practice)?"""
    return bool(re.search(r"\b(abroad|international|global|other countries|worldwide|benchmark against)\b", question,
                          re.I))


def _foreign_lines(text: str, home: str) -> list[str]:
    """Lines of a draft that write about another country's companies or places."""
    out = []
    for line in text.splitlines():
        for c in COUNTRIES:
            if c != home and _hits(line, c) and not _hits(line, home):
                out.append(line.strip())
                break
    return out


_EARLIER = re.compile(r"^(Consulting|Deck|Simulation) #(\d+) - ")


def earlier(name: str) -> bool:
    """Is a document of the project an answer given before (a consulting answer, a deck, a rehearsal), not
    something the client gave?"""
    return bool(_EARLIER.match(name or ""))


_RESEARCH = re.compile(r"^Research #(\d+) - ")


def is_research(name: str) -> bool:
    """Is a document of the project what a deep research found, kept beside the answer that rests on it? It is
    for the person to read: neither something the client gave nor an answer given before."""
    return bool(_RESEARCH.match(name or ""))


def answer_to(name: str) -> str:
    """The number of the task an earlier answer answered ("250" of "Consulting #250 - …"), or ""."""
    m = _EARLIER.match(name or "")
    return m.group(2) if m else ""


# ---------- a deep research: one call to a model that searches and reads for minutes ----------

DEEP_ASK = """Research this subject on the web, thoroughly: you gather the evidence for a consulting deliverable.

Read primary data, regulators, company filings, peer-reviewed work and reputable press, the most recent first; not
content farms. Cover what bears on the subject: how large the problem or the market is and how it is moving, with
the latest figures; who the main players are and what they have done; the rules and policy that apply; recent news
and deals; the risks, the criticism and what is still open.

Report what you found, not what to do about it:
- short bullets under plain headings, one fact a bullet, numbers and dates over adjectives
- after each fact, who says so, and that page's full link in square brackets
- where sources disagree, give both figures and say which is the more reliable, and why
- say plainly what you looked for and did not find
No recommendations, no summary, no slides: the findings only.

The subject:
"""

_kept_deep: dict[str, tuple[float, str, list[dict]]] = {}      # what a deep research found, until a deck is written
_kept_lock = threading.Lock()
_deep_gate = threading.BoundedSemaphore(DEEP_AT_ONCE)


def _deep_key(cfg: dict, question: str, home: str) -> str:
    """One per hub (on the platform each workspace has its own gateway address), model, question and country."""
    return hashlib.sha256("\0".join((cfg["url"], cfg["deep"], question, home)).encode()).hexdigest()


def _kept(key: str, now: float | None = None) -> tuple[str, list[dict]] | None:
    now = now or time.time()
    with _kept_lock:
        for k in [k for k, v in _kept_deep.items() if now - v[0] > DEEP_KEEP]:
            del _kept_deep[k]
        got = _kept_deep.get(key)
    return (got[1], [dict(p) for p in got[2]]) if got else None


def _keep(key: str, text: str | None = None, pages: list[dict] | None = None) -> None:
    """Keep what a deep research found; with no text, forget it (its deck is written)."""
    with _kept_lock:
        if text is None:
            _kept_deep.pop(key, None)
            return
        _kept_deep[key] = (time.time(), text, [dict(p) for p in pages or []])
        while len(_kept_deep) > 50:
            del _kept_deep[next(iter(_kept_deep))]


def _deep_event(ev, got: dict) -> None:
    """Fold one piece of a deep-research answer (an event of its stream, or the whole answer) into what was got."""
    if not isinstance(ev, dict):
        return
    if ev.get("error"):
        err = ev["error"]
        raise RuntimeError("the research model stopped: "
                           + " ".join(str(err.get("message") if isinstance(err, dict) else err).split())[:300])
    for c in ev.get("choices") or []:
        part = (c.get("delta") or c.get("message") or {}) if isinstance(c, dict) else {}
        if isinstance(part.get("content"), str):
            got["text"].append(part["content"])
        got["notes"] += [a for a in part.get("annotations") or [] if isinstance(a, dict)]
    got["cites"] += [u for u in ev.get("citations") or [] if isinstance(u, str)]
    got["results"] += [r for r in ev.get("search_results") or [] if isinstance(r, dict)]


def _deep_answer(got: dict) -> tuple[str, list[dict]]:
    """The findings and the pages they came from. A numbered marker in the findings ([3]) is the model's own
    numbering of its pages: each becomes that page's link, so no number of its can be read as one of the deck's."""
    text = re.sub(r"<think>.*?</think>", "", "".join(got["text"]), flags=re.S)       # its reasoning, when it shows it
    text = text.split("</think>", 1)[-1].strip()
    notes = [c for c in map(_cited, got["notes"]) if c]
    # the marker [n] is the n-th page of its citations list; where it gives none, the n-th page it annotated, unless
    # its annotations mark stretches of the text (then the text carries its links itself and has no markers)
    order = [u for u in dict.fromkeys(got["cites"]) if u.startswith(("https://", "http://"))]
    if not order and not any(n["span"] for n in notes):
        order = list(dict.fromkeys(n["url"] for n in notes))
    pages: dict[str, dict] = {}

    def page(url: str, title: str = "", content: str = "") -> None:
        have = pages.setdefault(url, {"url": url, "title": "", "content": ""})
        have["title"] = have["title"] or (title if title != url else "")      # none yet: a later list may name it
        have["content"] = have["content"] or content
    for u in order:
        page(u)
    for n in notes:
        page(n["url"], n["title"], n["content"])
    for r in got["results"]:
        if str(r.get("url") or "").startswith(("https://", "http://")):
            page(str(r["url"]), " ".join(str(r.get("title") or "").split())[:200],
                 " ".join(str(r.get("snippet") or r.get("content") or "").split())[:1200])

    def links(m: re.Match) -> str:
        return "".join(f" [{order[n - 1]}]" for n in map(int, re.findall(r"\d+", m.group(1))) if 1 <= n <= len(order))
    text = re.sub(r"[ \t]*\[\d{1,3}\]\((https?://[^)\s]+)\)", r" [\1]", text)          # [3](https://…)
    text = re.sub(r"[ \t]*\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\]", links, text)             # [3], [3, 4]
    if not pages:
        # no list of its pages came with the answer: the links it wrote after its facts are the pages it read
        for u in re.findall(r"\[(https?://[^\]\s]+)\]|\]\((https?://[^)\s]+)\)", text):
            page(u[0] or u[1])
        got["from_text"] = bool(pages)
    for p in pages.values():        # a page with no title is known by its file, or by its site
        p["title"] = _titled(p["url"], p["title"])
    return text, list(pages.values())


def _deep(client: httpx.Client, cfg: dict, question: str, home: str, alive=None,
          clock=time.monotonic) -> tuple[str, list[dict]]:
    """One call to a deep-research model: it searches and reads for minutes, then says what it found and on which
    pages. It is sent the question only, never the project's documents. Streamed: the wait shows in the task, and
    no proxy on the way gives up on a connection that says nothing for minutes."""
    where = (f"\n\nThe client is in {home}: use {home}'s own figures, regulators and companies. Another country's "
             "figure only as a comparison, and named as one.") if home else ""
    body = {"model": cfg["deep"], "stream": True, "max_tokens": 8000,
            "messages": [{"role": "user", "content": DEEP_ASK + question[:4000] + where}]}
    from .gateway import scan
    got: dict = {"text": [], "notes": [], "cites": [], "results": []}
    seen: dict = {"in": 0, "out": 0}            # what it used: a stream says so as it goes, the largest stands
    started = said = clock()
    with client.stream("POST", cfg["url"] + "/chat/completions", json=body) as r:
        if r.status_code >= 400:     # what the gateway said (the model allowance and when it frees up)
            r.read()
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:400]}")
        if "text/event-stream" not in r.headers.get("content-type", ""):
            r.read()
            scan(r.json(), seen)
            _deep_event(r.json(), got)          # a server that does not stream answers in one piece
        else:
            for line in r.iter_lines():
                now = clock()
                if now - started > DEEP_WAIT:
                    raise RuntimeError(f"it took longer than {DEEP_WAIT // 60} minutes")
                if alive and now - said >= 60:
                    said = now
                    alive(f"deep research: still reading the web, {int((now - started) // 60)} min in")
                if not line.startswith("data:"):     # a blank line, or a comment that keeps the connection open
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    ev = json.loads(data)
                except ValueError:
                    continue
                scan(ev, seen)
                _deep_event(ev, got)
    _count(cfg, cfg["deep"], seen)
    text, pages = _deep_answer(got)
    if not text:
        raise RuntimeError("it answered nothing")
    if got.get("from_text") and alive:
        alive("deep research: no list of its pages came with the answer, so they are the links in its findings")
    return text, pages


def _go_deep(client: httpx.Client, cfg: dict, question: str, home: str, key: str, sources: dict, findings: list,
             alive=None, told: list | None = None) -> bool:
    """The deep research, into `findings` and `sources`. False when it did not answer, and the usual search runs
    instead. A workspace that is out of its model allowance is raised, as from any other call: the task waits."""
    from .store import allowance_wait

    def instead(why: str, say: str) -> bool:
        if alive:
            alive(f"{why}: searching the usual way")
        if told is not None:
            told.append(say)
        return False
    kept = _kept(key)
    if not kept and not _deep_gate.acquire(blocking=False):
        return instead(f"{DEEP_AT_ONCE} deep researches are running already",
                       "Other deep researches were running, so this is written from the usual web search. Ask "
                       "again for the deep one.")
    try:
        if alive:
            alive("deep research: using what the research model found for this question a little while ago" if kept
                  else "deep research: a research model is reading the web, which takes several minutes")
        said, pages = kept or _deep(client, cfg, question, home, alive)
        if not pages:
            raise RuntimeError("it named no sources")
    except Exception as e:  # noqa: BLE001  whatever went wrong with it, the usual search can still do the job
        if allowance_wait(str(e)):
            raise
        return instead(f"the deep research did not answer ({' '.join(str(e).split())[:160] or type(e).__name__})",
                       "The deep research did not answer, so this is written from the usual web search.")
    finally:
        if not kept:
            _deep_gate.release()
    _keep(key, said, pages)        # until the deck is written: a run that fails after this does not pay for it twice
    findings.append(said)
    for p in pages:
        sources.setdefault(p["url"], p)
    return True


_SOURCE = re.compile(r"^(\d+)\. (.+?)\.? (https?://\S+)\s*$", re.M)
# a request to present what an earlier answer says: "turn the answer to #252 into a board deck"
_PRESENT = re.compile(r"\binto\s+(?:an?\s+|the\s+)?(?:[\w-]+\s+){0,3}(?:deck|slides?|presentation|pdf)\b", re.I)


def _apart(text: str) -> str:
    """Citations written together ("[P1, 4, 5]", "[4; 5]") taken apart ("[P1][4][5]"): each is a citation, to be
    counted, checked against the list and given its line under Sources. A year or a range in brackets is neither."""
    return re.sub(r"\[(P?\d{1,3}(?:\s*[,;]\s*P?\d{1,3})+)\]",
                  lambda m: "".join(f"[{x}]" for x in re.split(r"\s*[,;]\s*", m.group(1))), text)


def _carry(answer: str, sources: dict[str, dict]) -> str:
    """An earlier answer the question names, made ready to build on: its own sources go into `sources` (first,
    and marked as carried), and its text comes back without its list of them, each [n] renumbered to where its
    source now stands. Its numbers would otherwise be read as this document's, which are other pages."""
    body, _, listed = answer.partition("\n## Sources")
    body = _apart(body)
    now: dict[str, int] = {}
    for n, title, url in _SOURCE.findall(listed):
        sources.setdefault(url, {"url": url, "title": title.strip(), "content": "", "carried": True})
        now[n] = list(sources).index(url) + 1
    return re.sub(r"\[(\d+)\]", lambda m: f"[{now[m.group(1)]}]" if m.group(1) in now else "", body).rstrip()


# the mark of a source in a document: "[5]", "[1, 6]", "[P1]", "[P1 Leak_Log]", "[P1, P2]"
_A_MARK = re.compile(r"[ \t]*\[(?:P\d+(?:[ ,][^\]\n]{0,40})?|\d+(?:\s*,\s*\d+)*)\]")
_CONCLUDES = re.compile(r"#{2,3}\s*(?:\d+[.)]\s*)?(?:the\s+|our\s+)?(?:recommendations?|answer|executive summary"
                        r"|summary|bottom line|key messages?|in short)\b", re.I)
CONCLUDED = 1500        # how much of an earlier answer is given: its title and what it recommended


def _concluded(answer: str, room: int = CONCLUDED) -> str:
    """What an earlier answer concluded, for a writer who is to know of it and not to copy it: its title, which a
    consulting answer makes its answer in a sentence, and its recommendation (the first section, of a document
    that has none by that name), in running text, without the marks of its sources. Given whole (8,000
    characters, with its tables and its marks), the answer to one re-test went into the next: a table's "Central +
    North zones (steel): 510 hrs (66% of steel hours)", where 510 is the hours on every pipe; "the top 15 DRS by
    steel leak hours", seventeen of them; and a benchmark marked [5], which in the new document was another page
    (R23). A rule that said "not a source of figures" stood over all of it."""
    lines = answer.partition("\n## Sources")[0].split("\n> " + FIGURES_NOTE)[0].strip().splitlines()
    title = next((ln.lstrip("# ").strip() for ln in lines if ln.startswith("# ")), "")
    heads = [i for i, ln in enumerate(lines) if re.match(r"#{2,3} ", ln)]
    at = next((i for i in heads if _CONCLUDES.match(lines[i])), heads[0] if heads else None)
    said = []
    if at is None:                      # no sections: how it begins, under its title
        room, body = room // 3, [ln for ln in lines if not ln.startswith("# ")]
    else:
        head = lines[at].lstrip("# ").strip()
        if len(head.split()) > 3:       # a slide's heading is its message; "Recommendation" is only a name
            said.append(head.rstrip(".") + ".")
        body = lines[at + 1:next((i for i in heads if i > at), len(lines))]
    said += [ln if ln[-1] in ".;:!?" else ln + ";" for ln in (
        _A_MARK.sub("", re.sub(r"^(?:[-*•]|\d+[.)])\s+|^Notes:\s*", "", raw.strip())).rstrip()
        for raw in body if raw.strip() and not raw.lstrip().startswith(("|", "```", ">"))) if ln]
    text = _A_MARK.sub("", re.sub(r"[*_`]+", "", " ".join([title.rstrip(".") + "."] * bool(title) + said)))
    # a long aside in brackets is detail (a list of seventeen stations, a split of the capex), not the conclusion
    text = " ".join(re.sub(r"\s*\([^()]{50,}\)", "", text).split()).rstrip(";")
    text = re.sub(r"\s+([.,;:)])", r"\1", text)
    if len(text) > room:                # up to the end of a sentence, where one ends in the second half
        cut = max(text.rfind(". ", 0, room), text.rfind("; ", 0, room))
        text = text[:cut + 1].rstrip(";") if cut > room // 2 else text[:room].rsplit(" ", 1)[0] + "…"
    return text


def _body(text: str | None) -> str:
    """A written document without what is added here: from its title on, up to its own list of sources."""
    text = (text or "").strip()
    start = text.find("# ")
    text = text[start:] if 0 <= start < 600 else text
    return re.sub(r"\n```\s*$", "", re.split(r"^## Sources\s*$", text, flags=re.M)[0].rstrip()).rstrip()


def on_hub(cfg: dict, question: str, scope: dict, transport=None, alive=None,
           project: list[tuple[str, str]] | None = None, told: list | None = None,
           kept: dict | None = None) -> str:
    """Research on the web and write the deck, on the hub's model, from the project's own documents first.
    Raises when nothing could be found. `project`: the project's documents as (name, text), what the client gave
    and then earlier answers, newest first. An earlier answer the question names ("#252") is built on, whole; of
    the others, the newest two that hold against the data are given by what they concluded (_concluded). `told`:
    a list that gets what the person should hear of how it was done (a deep research that ran, or did not answer;
    figures put right by arithmetic). `kept`: a dict that gets "research", what a deep research found as a
    document of its own, when one ran. `scope["advice"]`: what is asked for is a consulting answer, not a deck:
    the consultant's document (advice_rules)."""
    from . import extract
    project = [(n, t) for n, t in (project or []) if t.strip() and not is_research(n)]
    given = [(n, t) for n, t in project if not earlier(n)]             # what the client gave
    groups: list[dict] = []
    totals: list[dict] = []
    sums_of = [extract.table_summary(t, groups, totals) for _, t in given]
    summed = [(n, s_ + t) for (n, t), s_ in zip(given, sums_of, strict=True)]
    lead = {n: len(s_) for (n, _), s_ in zip(given, sums_of, strict=True)}     # how long each one's sums run
    # the client's own price, where the question or a document states it
    prices = figures.prices_in(question + "\n" + "\n".join(t for _, t in given)[:400000])
    money, anchors, aim = figures.worth(totals, groups, prices, question)
    # A client whose data is not gas: its money columns in crore, for the writer and for seeing a figure written
    # at ten times its size; and what the client says one of something is worth ("14 rupees per good part")
    theirs, scale, known = figures.sheets_money(totals, groups)
    valued = figures.unit_values(question + "\n" + "\n".join(t for _, t in given)[:400000])
    theirs += figures.worth_of_each(valued, totals)

    def wrong_in(text: str) -> tuple[list[dict], list[dict]]:
        return (figures.money(text, prices or figures.prices_in(text), anchors, aim),
                figures.group_checks(text, groups) + figures.scale_checks(text, scale, known)
                + figures.beyond(text, valued, totals))

    def left(text: str) -> int:
        return sum(map(len, wrong_in(text)))

    def tenfold(text: str) -> int:
        """In how many places a document is ten or a hundred times out where it matters most: a sum its own
        working does not come to that also stands in the title, a total of the client's data at ten times its
        size in the title, or three such totals anywhere. 0 where there is none of that."""
        title = next((i for i, ln in enumerate(text.splitlines()) if ln.strip()), 0)
        shown = [p for p in figures.working(text, valued)
                 if "times apart" in p["msg"] and ("stands in the title" in p["msg"] or p["line"] == title)]
        scaled = figures.scale_checks(text, scale, known)
        over = [p for p in figures.beyond(text, valued, totals) if p["line"] == title]
        return len(shown) + len(over) + (len(scaled) if len(scaled) >= 3
                                         or any(p["line"] == title for p in scaled) else 0)

    def by_arithmetic(text: str) -> tuple[str, list[str]]:
        """What arithmetic and the client's data can put right, put right: a rupee figure, then the lines that
        repeat it; then the share the largest of a grouping hold, each on its own and only if the document is left
        with less wrong. Numbers only: no name is changed here (see _to_correct)."""
        put: list[str] = []
        for _ in range(3):
            text, done = figures.put_right(text, wrong_in(text)[0])
            put += done
            if not done:
                break
        tried: set[str] = set()
        while True:
            fix = next((p for p in wrong_in(text)[1] if p["new"] is not None and p["msg"] not in tried), None)
            if not fix:
                return text, put
            tried.add(fix["msg"])
            trial, done = figures.put_right(text, [fix])
            if done and left(trial) < left(text):
                text, put = trial, put + done

    # An earlier answer's figures are a model's, and copied forward they outlive the data they got wrong: the
    # writer is given the ones the question names, and besides them, of the newest whose figures hold against
    # the client's data as it is now, what each concluded and no more.
    asked_for = set(re.findall(r"#(\d+)", question))
    named, past, out = [], [], 0
    for n, t in project:
        if not earlier(n):
            continue
        if answer_to(n) in asked_for:
            named.append((n, t))
        elif len(past) < KEEP_EARLIER:
            # an answer that went out with figures still to check is not one to build on either: its note says
            # so, whatever the checks of today make of its lines (the note on #262 was itself wrong, and the
            # document under it had three costs written over). Nor is one whose own working does not come to
            # what it says (#263, written before that was looked at)
            if any(wrong_in(t)) or FIGURES_NOTE in t or figures.working(t, valued):
                out += 1
            else:
                past.append((n, t))
    if out and alive:
        alive(f"left out {out} earlier answer(s) whose figures do not hold against the client's data")
    # An answer the question names ("turn the answer to #252 into a deck") is what this document presents: its
    # sources are this document's, under the numbers its text gives them
    sources: dict[str, dict] = {}
    named = [(n, _carry(t, sources)) for n, t in named]
    carried = len(sources)
    # the client's data first, with its sums; what the client wrote next; earlier answers last, and marked
    project = sorted(summed, key=lambda d: "--- Sums computed" not in d[1][:80])
    project += [(f"{n}, an earlier answer: where its figures differ from the sums of the client's data, the sums "
                 f"are right", t) for n, t in named]
    before = [(n, c) for n, t in past if (c := _concluded(t))]      # not documents of this one: not cited
    home = client_country(question, project)
    keep_abroad = abroad(question)
    headers = {"Authorization": f"Bearer {cfg['key']}"} if cfg.get("key") else {}
    findings: list[str] = []
    deep_key, cited_of = "", 0
    with httpx.Client(timeout=180, headers=headers, transport=transport) as client:
        if scope.get("deep") and cfg.get("deep"):      # asked for as "Deep", and the hub has a model for it
            deep_key = _deep_key(cfg, question, "" if keep_abroad else home)
            if _go_deep(client, cfg, question, "" if keep_abroad else home, deep_key, sources, findings, alive,
                        told):
                cited_of = len(sources)
            else:
                deep_key = ""
        if deep_key:
            pass                                        # the deep research is the search
        elif carried and _PRESENT.search(question):
            # the answer was researched when it was written: searching again for "turn the answer into a deck"
            # finds pages about nothing in it. A deep research is still run when it is asked for, and so is the
            # usual search when the question asks something more of the answer than to present it
            if alive:
                alive(f"building on the earlier answer and its {carried} source(s): no new search")
        elif cfg.get("searxng"):
            _searxng(cfg["searxng"], question, scope, sources, findings, transport, alive)
        else:
            for k, q in enumerate(angles(question if keep_abroad or home.lower() in question.lower()
                                         else f"{question} ({home})", scope["sources"])):
                if alive:
                    alive(f"researching: search {k + 1}")
                msg = _ask(client, {**cfg, "model": cfg.get("search_model") or cfg["model"]},
                           [{"role": "user", "content": SEARCH_ASK + q}], web=10)
                findings.append(msg.get("content") or "")
                for s_ in _found(msg):
                    sources.setdefault(s_["url"], s_)
        sources, findings = _one_each(sources, findings)
        if deep_key:
            cited_of = len(sources)
        searched_of = 0 if deep_key else len(sources) - carried     # the pages the hub's own searches found
        if not keep_abroad:      # the client's own country only: another country's page is not about this client
            away = {u for u, s_ in sources.items() if not s_.get("carried") and foreign(s_, home)}
            sources = {u: s_ for u, s_ in sources.items() if u not in away}
            findings = ["\n".join(ln for ln in f.splitlines() if not any(u in ln for u in away)
                                   and not _foreign_lines(ln, home)) for f in findings]
        if not sources and not project:
            raise ValueError("the web search found no sources")
        listed = list(sources.values())
        found = "\n\n".join(findings)
        if deep_key:                # the pages its findings lean on most come first, and the writer gets those;
            listed = listed[:carried] + sorted(listed[carried:], key=lambda s_: -found.count(s_["url"]))
        listed = listed[:max(DEEP_SOURCES if deep_key else max(scope["sources"], 10), carried)]    # carried: kept
        numbered = "\n".join(f"[{i}] {s['title']} — {s['url']}\n    {s['content'][:1500]}"
                             for i, s in enumerate(listed, 1))
        # A fact in the findings comes with its page's link. Given as the page's number in the list, it is one
        # step from a citation; given as a link, the writer has to look the number up, and mostly did not (2 of
        # the 20 sources of a deep research cited)
        number = {s_["url"]: i for i, s_ in enumerate(listed, 1)}
        found = re.sub(r"\[(https?://[^\]\s]+)\]|(?<=\])\((https?://[^)\s]+)\)",
                       lambda m: f"[{number[m.group(1) or m.group(2)]}]" if (m.group(1) or m.group(2)) in number
                       else m.group(0), found)
        advice = bool(scope.get("advice"))
        if alive:
            alive(f"writing the {'answer' if advice else 'deck'} from {len(listed)} sources")
        own, room = [], 56000
        for i, (name, body) in enumerate(project, 1):   # an answer the question names is given whole, like the
            # client's own documents. A workbook's sums are never all of what is given of it: the README and the
            # first rows that follow say what the sheets are, and what the gas costs
            part = body[:min(room, max(20000, lead.get(name, 0) + 4000))]
            room -= len(part)
            own.append(f"[P{i}] {name}\n{part}")
            if room <= 0:
                break
        mine = (money + theirs + "The project's own documents, the primary source; cite as [P1], [P2]:\n"
                + "\n\n".join(own) + "\n\n") if own else ""
        if before:
            mine += ("Answers given before in this project, each by what it concluded (not sources: cite none of "
                     "them, and take no figure from them):\n" + "\n".join(f"- {n}: {c}" for n, c in before) + "\n\n")
        write = [
            {"role": "system", "content": (advice_rules(scope) if advice else rules(scope, given=True))
             + ("\n\n" + PROJECT_RULE if own else "")
             + ("\n\n" + NAMED_RULE if named else "") + ("\n\n" + EARLIER_RULE if before else "")
             + ("\n\n" + DEEP_RULE if scope.get("deep") and found.strip() else "")
             + ("\n\n" + POST_RULE if any(A_POST in s_["title"] for s_ in listed) else "")
             + "\n\n" + _numbers()},
            {"role": "user", "content": f"The subject:\n{question[:4000]}\n\n{mine}What the searches found (the "
             "number in brackets after a fact is its source in the list further down: keep it with the fact):\n"
             + found[:30000] + f"\n\nThe sources, numbered; cite only these, as [n]:\n{numbered}"}]
        room_for = 16000 if advice else 8000     # an answer with its scenarios runs longer than a deck
        msg = _ask(client, cfg, write, max_tokens=room_for)
        text = _body(msg.get("content"))
        if not text or msg["cut"]:
            # all its tokens gone on reasoning, and nothing written or the document cut off part way: asked once
            # more without the reasoning, so that the tokens go to the document, and with twice the room (a model
            # whose reasoning cannot be turned off needs it). An empty one is never kept; a document cut off is
            # better than none, if the second asking fails
            if alive:
                alive("the model " + ("ran out of tokens part way through the document" if text
                                      else "wrote nothing") + ": asking once more")
            try:
                again = _ask(client, cfg, write, max_tokens=2 * room_for, think=False)
            except Exception as e:  # noqa: BLE001  the first answer, if there is one, stands
                from .store import allowance_wait
                if not text or allowance_wait(str(e)):
                    raise
                again = {}
                if alive:
                    alive(f"asking once more failed ({' '.join(str(e).split())[:120]}): the first answer is kept")
            if _body(again.get("content")) and (not again["cut"] or len(_body(again.get("content"))) > len(text)):
                text = _body(again.get("content"))
            if not text:
                raise RuntimeError("the model wrote nothing")
        if cfg.get("second") and cfg["second"] != cfg["model"] and (out := tenfold(text)):
            # The headline sum is ten times what the document's own working, or the client's data, comes to. The
            # checks can say so and cannot put it right: every sum derived from it is out as well. The same
            # prompt is given once to the more careful model, and its document is kept if it has none of this
            if alive:
                alive(f"the document's sums are ten times out ({out} place(s), the title among them or three "
                      "totals): writing it once more on the Accurate model")
            try:
                again = _ask(client, {**cfg, "model": cfg["second"]}, write, max_tokens=room_for)
                second = _body(again.get("content"))
            except Exception as e:  # noqa: BLE001  the first document stands, with its note
                second = ""
                if alive:
                    alive(f"the second writing failed ({' '.join(str(e).split())[:120]}): the first is kept")
            if second and not again["cut"] and not tenfold(second):
                text = second
                if told is not None:
                    told.append("It was written a second time, on the Accurate model: the first had its headline "
                                "sum ten times out.")
            elif second and alive:
                alive("the second writing was no better: the first is kept")
        bad, off = wrong_in(text)
        away = [] if keep_abroad else _foreign_lines(text, home)
        put: list[str] = []
        if bad or off or away:  # arithmetic and the country are checked, not trusted. A line about another
            fix = len(bad) + sum(not p.get("say") for p in off) + len(away)     # country is taken out below
            if alive and fix:
                alive(f"correcting {fix} figure(s) or line(s) the checks found")
            text, put = by_arithmetic(text)         # first what needs no model
            bad, off = wrong_in(text)
            items = _to_correct(bad, off)           # then the model, for the lines still wrong, line by line
            asks = "\n\n".join(f"L{n}: {text.splitlines()[n - 1]}\n  " + "\n  ".join(whys)
                               for n, whys in sorted(items.items()))
            for again in (False, True) if items else ():
                try:            # first without its reasoning; if that brings nothing, once more with it
                    reply = (_ask(client, cfg, [{"role": "system", "content": CORRECT},
                                                {"role": "user", "content": asks}],
                                  max_tokens=8000 if again else 4000, think=again).get("content") or "").strip()
                except Exception as e:  # noqa: BLE001  a second look that fails does not fail the document
                    if alive:
                        alive(f"the correction could not be asked ({' '.join(str(e).split())[:120]})"
                              + ("" if again else ": asking once more"))
                    continue
                given = _given(text, reply, set(items))
                took = 0
                for n, new in given.items():    # each line on its own: it is taken if it leaves less wrong
                    trial = text.splitlines()
                    trial[n - 1] = new
                    if left("\n".join(trial)) < left(text):
                        text, took = "\n".join(trial), took + 1
                whole = _body(reply)            # a model that sent the whole document back instead
                if not given and not _GIVEN.match(reply) and len(whole) >= 0.6 * len(text) \
                        and left(whole) < left(text):
                    text, took = whole, 1
                if took:
                    break
                if alive:       # said, to be seen afterwards: nothing came, or nothing that helped
                    alive("the correction came back " + ("no better" if given else "unchanged" if reply
                                                         else "empty: asking once more" if not again else "empty"))
                if reply:
                    break       # it answered, and that is its answer: asking again would get the same
        if cfg.get("reader"):           # on the platform (AGENTCOLLAB_SECOND_READER); a hub of one's own says
            cites = {int(n) for n in re.findall(r"\[(\d+)\]", text)}
            only = "\n".join(f"[{i}] {s_['title']} — {s_['url']}\n    {s_['content'][:1500]}"
                             for i, s_ in enumerate(listed, 1) if i in cites)
            text = _second_reader(client, cfg, text, mine, only, left, alive, told, found)
    if not keep_abroad:
        text = "\n".join(ln for ln in text.splitlines() if not _foreign_lines(ln, home))
    text, more = by_arithmetic(text)        # once more, for what a corrected line may have brought
    put += more
    if put:
        if alive:
            alive(f"put right by arithmetic, {len(put)} figure(s): " + "; ".join(put)[:1500])
        if told is not None:
            told.append(f"{len(put)} figure(s) were put right by arithmetic.")
    bad, off = wrong_in(text)
    still: dict[str, list[str]] = {}        # what is wrong, said once, with the lines that say it
    for p in bad + off:
        why, _, line = p["msg"].partition(": \"")
        still.setdefault(why, []).append(line.rstrip("\""))
    # the document's own working, where it shows any: what one of something costs and what so many come to, a
    # product written out. It is the model's estimate, and nothing in the client's data settles which of its
    # numbers is the wrong one, so it is said and left as written
    shown = figures.working(text, valued)
    if still or shown:
        note = []
        if still:
            note.append("These did not hold when checked against the client's data: "
                        + "; ".join(f"{why}: \"{lines[0]}\"" + (f" (and {len(lines) - 1} more line(s))"
                                                                 if len(lines) > 1 else "")
                                    for why, lines in still.items()))
        if shown:
            note.append("The working " + ("this line shows does" if len(shown) == 1 else "these lines show does")
                        + " not come to what " + ("it says" if len(shown) == 1 else "they say")
                        + ", and the client's data does not say which side is wrong: "
                        + "; ".join(p["msg"] for p in shown))
        text += f"\n\n> {FIGURES_NOTE} " + "\n>\n> ".join(note)       # each kind in a paragraph of its own
        if alive:
            alive(f"left for the reader under Figures to check: {len(still)} figure(s) against the client's data, "
                  f"{len(shown)} line(s) of the document's own working")
        if told is not None:
            n = len(still) + len(shown)
            told.append(f"{n} figure{'' if n == 1 else 's'} could not be settled: see “Figures to check” at the "
                        "end of the document.")
    text = _apart(text)
    used = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text) if 1 <= int(n) <= len(listed)})
    # The sources are the pages the document cites, and no others: a page that was found and not used is not a
    # source of anything said here. They keep their order and are numbered from 1: a list that reads 1, 2, 6, 7,
    # 10 looks as if pages had gone missing
    now = {old: new for new, old in enumerate(used, 1)}
    text = re.sub(r"([ \t]*)\[(\d+)\]",      # a number that is no page of the list goes, with the space before it
                  lambda m: f"{m.group(1)}[{now[int(m.group(2))]}]" if int(m.group(2)) in now else "", text)
    cited = sorted({int(n) for n in re.findall(r"\[P(\d+)\]", text) if 1 <= int(n) <= len(project)})
    text += "\n\n## Sources\n" + "\n".join(
        [f"{now[n]}. {listed[n - 1]['title']}. {listed[n - 1]['url']}" for n in used]
        + [f"P{n}. {project[n - 1][0].split(', an earlier answer:')[0]} (the project's own document)" for n in cited]
        or ["No source is cited in this document."])
    if scope.get("advice") and (lacks := advice_lacks(text, bool(scope.get("guide")))):
        # said, not left for the reader to find: a consultant's answer was asked for, and this one leaves these out
        if alive:
            alive("the answer has no section on: " + ", ".join(lacks))
        if told is not None:
            told.append("It has no section on: " + ", ".join(lacks) + ".")
    if deep_key:
        _keep(deep_key)             # written: the same question asked again is researched afresh
        if told is not None:
            told.append(f"Researched in depth: {len(used)} of the {cited_of} sources the research model named "
                        "are cited.")
        if kept is not None and found.strip():
            kept["research"] = _research_doc(found, listed, used, cited_of)
    elif scope.get("deep") and searched_of and found.strip():
        # "Deep" was asked for and the hub's own wider search did the research: no research model is set up, or
        # the one that is gave no answer (its only provider timed out three times in one day). What was asked
        # for is still delivered: the research is kept as a document, and how much of it the answer cites is said
        if told is not None:
            theirs = sum(1 for n in used if not listed[n - 1].get("carried"))
            told.append(f"Of the {searched_of} pages the web search found, {theirs} are cited.")
        if kept is not None:
            kept["research"] = _research_doc(found, listed, used, searched_of + carried, by_model=False,
                                             given=max(scope["sources"], 10), instead=bool(cfg.get("deep")))
    return text + "\n"


def _second_reader(client: httpx.Client, cfg: dict, text: str, mine: str, numbered: str, left, alive=None,
                   told: list | None = None, found: str = "") -> str:
    """The document read once more by a second reader (READER), and the lines it puts right taken one by one,
    each only if it leaves the arithmetic no worse. A reader that fails, or finds nothing, leaves it as it was."""
    lines = text.splitlines()
    shown = "\n".join(f"L{i}: {ln}" for i, ln in enumerate(lines, 1) if ln.strip())
    ask = [{"role": "system", "content": READER},
           {"role": "user", "content": (mine[:20000] or "The client gave no data of its own.\n\n")
            + ("What the searches found, each fact with the number of its source (a figure here is backed by "
               "that source, though its page's excerpt below is short):\n" + found[:24000] + "\n\n" if found else "")
            + "The sources the document cites:\n" + (numbered[:16000] or "none") + "\n\nThe document:\n"
            + shown[:40000]}]
    if alive:
        alive("a second reader checks the claims and the figures' sources")
    try:
        reply = (_ask(client, cfg, ask, max_tokens=4000, think=False).get("content") or "").strip()
    except Exception as e:  # noqa: BLE001  a second reading that fails does not fail the document
        if alive:
            alive(f"the second reading could not be asked ({' '.join(str(e).split())[:120]}): the document stands")
        return text
    given = _given(text, reply, set(range(1, len(lines) + 1)))
    whys = dict(re.findall(r"^\s*L(\d+):.*\n\s*WHY:\s*(.+)$", reply, flags=re.M))
    took = []
    for n, new in sorted(given.items())[:8]:
        if not new.strip() or new.strip() == lines[n - 1].strip():
            continue
        trial = list(lines)
        trial[n - 1] = new
        if left("\n".join(trial)) <= left("\n".join(lines)):
            lines, took = trial, took + [f"L{n}" + (f" ({whys[str(n)].strip()[:80]})" if str(n) in whys else "")]
    if alive:
        alive("the second reader " + (f"put {len(took)} line(s) right: " + "; ".join(took) if took
                                      else "found nothing to change"))
    if took and told is not None:
        told.append(f"A second reader checked the claims against the sources and put {len(took)} line"
                    f"{'' if len(took) == 1 else 's'} right.")
    return "\n".join(lines)


def _research_doc(found: str, listed: list[dict], used: list[int], named: int, by_model: bool = True,
                  given: int = DEEP_SOURCES, instead: bool = False) -> str:
    """The research behind a "Deep" answer as a document of its own: what was found, and every page of it the
    writer was given. An answer cites a handful of twenty pages, and the rest of what was paid for would otherwise
    be seen by nobody. The pages the answer cites come first, under the numbers the answer gives them. `by_model`:
    the research model did it; otherwise the hub's own web searches did (`instead`: in place of a research model
    that is set up and did not do it). `given`: the most pages the writer is given."""
    # a page carried over from an answer this one builds on is the research's only where this answer cites it
    order = used + [n for n in range(1, len(listed) + 1) if n not in used and not listed[n - 1].get("carried")]
    now = {old: new for new, old in enumerate(order, 1)}
    body = re.sub(r"\[(\d+)\]", lambda m: f"[{now[int(m.group(1))]}]" if int(m.group(1)) in now else m.group(0),
                  found.strip())
    k, n = len(used), len(order)
    cites = (("The answer cites it." if k else "The answer does not cite it.") if n == 1 else
             "The answer cites none of them." if not k else "The answer cites all of them." if k == n else
             f"The answer cites {k} of them: those come first in the list of sources, under the numbers the answer "
             "gives them, and the others follow.")
    left = (f" {named - len(listed)} more that {'it named' if by_model else 'they found'} are not here: pages about "
            f"another country, or beyond the {given} the writer is given." if named > len(listed) else "")
    who = ("What the research model found on the web for this question" if by_model else
           "What the hub's own web searches found for this question"
           + (" (they did the research in place of the research model)" if instead else ""))
    return (f"{who}, and the {n} page{'' if n == 1 else 's'} it rests on. {cites}{left}\n\n"
            f"## What the research found\n\n{body}\n\n## Sources\n"
            + "\n".join(f"{now[i]}. {listed[i - 1]['title']}. {listed[i - 1]['url']}" for i in order) + "\n")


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
