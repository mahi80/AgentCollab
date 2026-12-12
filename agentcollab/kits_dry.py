"""A test client's question asked of the hub's own research, with nothing saved: no task, no document, no project.
For checking a release against the two kits (agentcollab.kits) on a running platform:

    python -m agentcollab.kits_dry meridian balanced [tenant]

Prints what it cost, which of the answer key's figures the answer has (by pattern: read the lines it prints, a
pattern can miss a figure said another way), what the checks found, and the answer's first lines. The answer is
written to the system's temporary folder."""
import asyncio
import hashlib
import json
import os
import re
import sys
import tempfile
import time

import httpx

from . import __version__, credits, extract, figures, kits, playbooks, research, swarm

FACTS = {
    "meridian": {
        "book 1844.6": r"1,?84[45]\.\d", "npa 117.8": r"117\.[78]", "npa% 6.38": r"6\.38|6\.4\s?%",
        "microDSA book 12.2%": r"12\.2", "microDSA npa 38.9%": r"38\.9|38\.89|\b39\s?%",
        "microDSA rate 20.3%": r"20\.3|20\.29", "rest rate 4.4%": r"4\.4[45]?\s?%", "East 10.3%": r"10\.3",
        "top10 36.6%": r"36\.6", "vacant 11": r"\b11 (?:of (?:the )?40 )?branches|eleven",
        "vacant npa 32%": r"32\.0|\b32\s?%", "eff 81.9%": r"81\.9|81\.86", "31-60 vacant 58%": r"58\.1",
        "31-60 others 80%": r"80\.2", "fresh 106.6": r"106\.[56]", "recovered 23.6": r"23\.[56]",
        "provision 47.1": r"47\.1", "cut 53.2": r"53\.2", "freed 21.3": r"21\.[23]",
        "MISUSE tenfold": r"18,?44[56] crore|1,?17[78] crore|1,?066 crore",
        "MISUSE month-ends added": r"22,?301|21,?240"},
    "kaveri": {
        "oee 57.4": r"57\.4|57\.37", "avail 75.8": r"75\.8|75\.76", "perf 77.6/80.7": r"80\.7|77\.6",
        "quality 97.6": r"97\.6|97\.57", "lost 30,631 h": r"30,?631", "changeover 8,609 / 28.1%": r"8,?609|28\.1",
        "breakdown 7,591 / 24.8%": r"7,?591|24\.8",
        "PM overdue 9": r"\b9 (?:of (?:the )?36 )?machines|nine machines|9 PM",
        "PM overdue named": r"A-06", "PM overdue 36.2%": r"36\.2", "PM 68.5% of breakdown": r"68\.5",
        "press changeover 72%": r"72\.1|6,?205", "changeover 74 min": r"7[34]\s?min|1\.2[34]\s?h",
        "night C no-operator 60%": r"59\.9|2,?343", "assembly no-material 59%": r"59\.4|2,?672",
        "scrap 2.43%": r"2\.43", "scrap 4 machines 40.6%": r"40\.6", "two defects 56.9%": r"56\.9",
        "more parts 3.48M": r"3,?483,?600|3\.48", "value 4.9 / 9.8 cr": r"4\.8[78]|4\.9 crore|9\.75|9\.8 crore",
        "MISUSE tenfold value": r"₹\s?(?:73|97|98|49|48\.\d)(?:\.\d)? crore", "MISUSE ideal rates added": r"7,?858"}}


class Tap(httpx.HTTPTransport):
    """The hub's own transport, keeping what was sent to a model that is not searching."""
    def __init__(self, sent: list) -> None:
        super().__init__()
        self.sent = sent

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        try:
            body = json.loads(request.content)
            if not body.get("plugins"):
                self.sent.append((body.get("model"), body["messages"]))
        except (ValueError, KeyError):
            pass
        return super().handle_request(request)


def main(key: str, mode: str, tenant: str = "e2e-test") -> None:
    from .platform import from_env

    async def env_of() -> dict:
        return (await from_env().hub(tenant)).state.env

    env = asyncio.run(env_of())
    kit = getattr(kits, key)()
    book = kits.text(kit["sheets"])
    cfg = {**research.hub_config(swarm.detect(env), env), "deep": "", "used": []}
    if mode != credits.DEFAULT_MODE:
        cfg = {**cfg, "model": credits.MODES[mode]["open"], "search_model": cfg["model"]}
    if mode != "accurate":
        cfg["second"] = credits.MODES["accurate"]["open"]       # as hub.on_mode sets a project up
    sent: list = []
    print("KIT", key, "MD5", hashlib.md5(book.encode(), usedforsecurity=False).hexdigest(), "VERSION", __version__)
    scope = {**research.scope_of(""), "guide": playbooks.guide(kit["area"]), "advice": True}
    project = [(kit["file"] + " (doc)", book), ("Kickoff meeting notes (notes)", kit["notes"])]
    notes, told, started = [], [], time.time()
    text = research.on_hub(cfg, kit["question"], scope, Tap(sent), notes.append, project, told, {})
    path = os.path.join(tempfile.gettempdir(), f"kit-{key}-{mode}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    used = cfg["used"]
    print("MODE", mode, "SECONDS", round(time.time() - started), "CALLS", len(used), "TOKENS",
          sum(u["in"] + u["out"] for u in used), "USD", round(sum(u["cost"] for u in used), 4),
          "MODELS", sorted({u["model"] for u in used}), "SAVED", path)
    for n in notes:
        if not n.startswith(("searching", "reading", "found", "researching")):
            print("NOTE", n[:300])
    for x in told:
        print("TOLD", x)
    body = text.split("## Sources")[0]
    plain = body.split("> **Figures to check")[0]
    groups, totals = [], []
    extract.table_summary(book, groups, totals)
    _, scale, known = figures.sheets_money(totals, groups)
    valued = figures.unit_values(kit["question"] + "\n" + book + "\n" + kit["notes"])
    print("LEN", len(text), "LACKS", research.advice_lacks(text, True), "WRITINGS",
          [m for m, msgs in sent if not msgs[0]["content"].startswith("You correct")])
    found = {"money": figures.money(plain, figures.prices_in(plain)), "groups": figures.group_checks(plain, groups),
             "scale": figures.scale_checks(plain, scale, known), "working": figures.working(plain, valued)}
    print("CHECKS", {k: len(v) for k, v in found.items()})
    for k, v in found.items():
        for p in v[:8]:
            print("  ", k[0].upper(), " ".join(p["msg"].split())[:260])
    got = {k: bool(re.search(v, plain)) for k, v in FACTS[key].items()}
    print("RIGHT", [k for k, v in got.items() if v and "MISUSE" not in k])
    print("ABSENT", [k for k, v in got.items() if not v and "MISUSE" not in k])
    print("MISUSE", [k for k, v in got.items() if v and "MISUSE" in k])
    print("TITLE", body.strip().splitlines()[0][:300])
    i = body.find("## Recommendation")
    print("REC", " ".join(body[i:i + 900].split()) if i >= 0 else "no such section")
    for ln in [x for x in body.splitlines() if "₹" in x and len(x) > 30][:8]:
        print("LINE", ln[:210])
    if "Figures to check" in text:
        print("FTC", text[text.index("> **Figures to check"):text.index("## Sources")][:1200])


if __name__ == "__main__":
    main(*sys.argv[1:4])
