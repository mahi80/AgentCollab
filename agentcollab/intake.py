"""Consult intake: what kind of work a person's request is, what to ask before starting, and what is missing.

Read from the request as it is typed, with no model call, so the page can answer at once and the same on every hub.
The kinds of work:
- software:  build an application, an API, a site, a data pipeline (code, a repository, a sandbox)
- deck:      research a subject and present it (sources with citations, then slides or a PDF)
- campaign:  content for social networks, posted after a person approves each post
- advice:    a question to work out, answered as a consultant (what Consult always did)
A request can be more than one (research a market, make the deck, then post about it): the kinds come in order.
Each kind brings its questions (with an answer picked already when the request says it), the connections it
needs (and whether each is there), the size of sandbox it would run in, and the plan it would follow.
"""
from __future__ import annotations

import re

KINDS = ("software", "deck", "campaign", "advice")
LABEL = {"software": "Build software", "deck": "Research and a deck", "campaign": "A social media campaign",
         "advice": "A consulting answer"}

# words that point at a kind, with their weight; whole words, case ignored
SIGNS = {
    "software": {3: ["build", "develop", "code", "app", "application", "website", "web app", "api", "backend",
                     "frontend", "mvp", "saas", "portal", "dashboard", "deploy", "repo", "repository", "bug",
                     "feature", "mobile app", "microservice", "pipeline", "next.js", "nextjs", "react", "django",
                     "fastapi", "flask", "node", "python", "java", "spring", "kotlin", "flutter", "database",
                     "postgres", "integration", "chatbot", "agent"],
                 1: ["platform", "system", "tool", "automate", "automation", "prototype", "jira", "github"]},
    "deck": {3: ["deck", "presentation", "slides", "pitch", "pptx", "powerpoint", "deep research", "research report",
                 "white paper", "whitepaper", "market research", "literature review", "board pack"],
             1: ["research", "report", "study", "analysis", "landscape", "benchmark", "trends", "sources"]},
    "campaign": {3: ["linkedin", "instagram", "facebook", "social media", "campaign", "posts", "post",
                     "content calendar", "reel", "reels", "carousel", "hashtag", "followers"],
                 1: ["brand", "marketing", "audience", "engagement", "launch", "announce", "promote", "publish"]},
    "advice": {3: ["should we", "should i", "which market", "strategy", "go to market", "go-to-market", "pricing",
                   "procurement", "make or buy", "build or buy", "business case", "which option", "recommend"],
               1: ["cost", "risk", "decide", "decision", "options", "compare", "why", "whether"]},
}
ENOUGH = 3          # a kind counts when its signs weigh this much


def _has(text: str, word: str) -> bool:
    return re.search(r"(?<![\w.])" + re.escape(word) + r"(?![\w])", text) is not None


def scores(text: str) -> dict[str, int]:
    t = " ".join(text.lower().split())
    return {k: sum(w for w, words in SIGNS[k].items() for word in words if _has(t, word)) for k in KINDS}


def kinds_of(text: str) -> list[str]:
    """The kinds of work in a request, strongest first; a question that is none of the others is advice."""
    s = scores(text)
    top = max(s[k] for k in KINDS if k != "advice")
    # a kind counts when its signs are strong enough, and not a passing word beside a much stronger one ("an app"
    # in a request for posts about it)
    found = sorted((k for k in KINDS if k != "advice" and s[k] >= max(ENOUGH, top / 2)), key=lambda k: -s[k])
    if not found:
        return ["advice"]
    if s["advice"] >= ENOUGH:
        found.insert(0 if s["advice"] > s[found[0]] else len(found), "advice")
    return found


def _pick(text: str, choices: list[tuple[str, list[str]]], default: str) -> str:
    t = text.lower()
    for value, words in choices:
        if any(_has(t, w) for w in words):
            return value
    return default


def _picks(text: str, choices: list[tuple[str, list[str]]], default: list[str]) -> list[str]:
    t = text.lower()
    got = [v for v, words in choices if any(_has(t, w) for w in words)]
    return got or default


def _q(key: str, ask: str, options: list[str], picked, many: bool = False, why: str = "") -> dict:
    return {"key": key, "ask": ask, "options": options, "picked": picked, "many": many, "why": why}


NETWORKS = [("LinkedIn", ["linkedin"]), ("Facebook Page", ["facebook", "fb"]),
            ("Instagram Business", ["instagram", "insta", "ig", "reel", "reels"])]


ASK_DEPTH = "How deep is the research?"
QUICK = "Quick: about 10 sources"
DEEP = "Deep: about 20 sources or more"
# How an option read before it was reworded: an answer sent the old way (a script, a page left open) and a task
# asked before the change still mean what they meant. "30 or more, with citations" promised more than a research
# model names (19 and 20 sources, the two times it was counted), and a quick research cites its sources too.
REWORDED = {"Deep: 30 or more, with citations": DEEP}


def _depth(text: str) -> dict:
    """How deep the research goes. "Deep" is picked only when the request says so in as many words: where the hub
    has a deep-research model it is the far dearer choice."""
    t = text.lower()
    said = any(_has(t, w) for w in ("deep research", "deep dive", "deep-dive", "deep analysis", "deep study",
                                    "deep review", "go deep", "dig deep", "in depth", "in-depth", "thorough",
                                    "thoroughly", "exhaustive"))
    return _q("depth", ASK_DEPTH, [QUICK, DEEP], DEEP if said else QUICK)


def questions(kind: str, text: str) -> list[dict]:
    """What to settle before starting, each with an answer already picked: from the request where it says so,
    else the usual choice. The person changes what is wrong and starts."""
    if kind == "software":
        return [
            _q("what", "What is it?", ["Web app", "API or backend", "Mobile app", "Data pipeline", "Internal tool"],
               _pick(text, [("Mobile app", ["mobile", "android", "ios", "flutter"]),
                            ("API or backend", ["api", "backend", "microservice"]),
                            ("Data pipeline", ["pipeline", "etl", "data lake", "warehouse"]),
                            ("Internal tool", ["internal", "admin", "back office"])], "Web app")),
            _q("stack", "Which stack?", ["The architect chooses", "Next.js and Python", "Next.js and Node",
                                         "Java and Spring", "Keep what the repository uses"],
               _pick(text, [("Next.js and Python", ["fastapi", "django", "flask"]),
                            ("Next.js and Node", ["node", "express", "nestjs"]),
                            ("Java and Spring", ["java", "spring"]),
                            ("Keep what the repository uses", ["existing", "our repo", "current code"])],
                     "The architect chooses")),
            _q("users", "How many people will use it at first?", ["A few (a demo)", "Up to 1,000", "Up to 100,000",
                                                                  "More"],
               _pick(text, [("More", ["million", "millions", "lakh"]), ("Up to 100,000", ["thousands", "100k"]),
                            ("A few (a demo)", ["demo", "poc", "proof of concept", "prototype", "mvp"])],
                     "Up to 1,000"), why="sizes the sandbox and the design"),
            _q("track", "Track the work in Jira?", ["Yes", "No, the hub's own board"],
               "Yes" if _has(text.lower(), "jira") else "No, the hub's own board"),
        ]
    if kind == "deck":
        return [
            _q("audience", "Who is it for?", ["Board or leadership", "Investors", "A client", "Our team"],
               _pick(text, [("Investors", ["investor", "investors", "vc", "fundraise", "pitch"]),
                            ("Board or leadership", ["board", "ceo", "cxo", "leadership", "management"]),
                            ("A client", ["client", "customer", "prospect"])], "A client")),
            _depth(text),
            _q("length", "How long?", ["5 slides", "10 to 12 slides", "15 to 20 slides"],
               _pick(text, [("5 slides", ["5 slides", "five slides", "one pager", "short"]),
                            ("15 to 20 slides", ["15 slides", "20 slides", "detailed deck", "long"])],
                     "10 to 12 slides")),
            _q("out", "As what?", ["Deck (PowerPoint)", "PDF", "Both"],
               _pick(text, [("PDF", ["pdf"]), ("Deck (PowerPoint)", ["pptx", "powerpoint", "deck", "slides"])],
                     "Both"), many=False),
        ]
    if kind == "campaign":
        return [
            _q("networks", "Where?", [n for n, _ in NETWORKS], _picks(text, NETWORKS, ["LinkedIn"]), many=True),
            _q("goal", "What is it for?", ["Be known (awareness)", "Leads", "A launch", "Hiring"],
               _pick(text, [("Leads", ["leads", "lead gen", "clients", "sales"]), ("A launch", ["launch", "announce"]),
                            ("Hiring", ["hiring", "hire", "recruit", "jobs"])], "Be known (awareness)")),
            _q("cadence", "How often?", ["One post", "A launch week (5 posts)", "3 a week for 4 weeks"],
               _pick(text, [("One post", ["a post", "one post", "single post"]),
                            ("A launch week (5 posts)", ["launch"])], "3 a week for 4 weeks")),
            _q("approve", "Who approves each post before it goes out?", ["A person, every post"],
               "A person, every post", why="nothing is posted without a yes"),
        ]
    return [_q("decide", "What must this answer help you decide?", ["Which option to take", "Whether to go ahead",
                                                                     "Where to put money and time first"],
               _pick(text, [("Which option to take", ["which"]),
                            ("Whether to go ahead", ["whether", "should we", "should i"]),
                            ("Where to put money and time first", ["first", "priorit", "order"])],
                     "Which option to take")),
            _depth(text)]


INDUSTRIES = [("Pharma and life sciences", ["pharma", "pharmaceutical", "life sciences", "biotech", "clinical",
                                             "drug", "glp-1", "cdsco", "gxp", "usfda", "gmp", "formulation",
                                             "schedule m", "api plant"]),
              ("Healthcare", ["healthcare", "hospital", "clinic", "patient", "health", "abdm", "hipaa"]),
              ("Banking and finance", ["bank", "banking", "bfsi", "nbfc", "fintech", "insurance", "lending", "loan",
                                       "payments", "rbi", "sebi", "credit"]),
              ("Oil, gas and utilities", ["gas utility", "city gas", "cgd", "png", "cng", "pipeline", "lng",
                                          "utility", "utilities", "pngrb", "gail", "igl", "mngl", "power distribution",
                                          "discom", "water utility", "electricity"]),
              ("Manufacturing", ["manufacturing", "factory", "plant", "plm", "supply chain", "automotive"]),
              ("Retail and consumer", ["retail", "ecommerce", "e-commerce", "d2c", "fmcg", "consumer", "shop"]),
              ("Public sector", ["government", "public sector", "ministry", "municipal", "psu"]),
              ("Technology", ["saas", "software company", "startup", "tech company"])]
# what usually binds work in each industry, the first choices offered when it is known; India first
RULES = {"Pharma and life sciences": ["GxP and 21 CFR Part 11", "CDSCO", "UCPMP (no promotional claims)",
                                      "DPDP Act (personal data)"],
         "Healthcare": ["DPDP Act (personal data)", "ABDM", "HIPAA (US patients)", "Clinical safety sign-off"],
         "Banking and finance": ["RBI guidelines", "DPDP Act (personal data)", "PCI DSS (cards)", "SEBI"],
         "Oil, gas and utilities": ["PNGRB T4S (safety standards)", "PNGRB ERDMP (emergency response)",
                                    "PESO approvals", "CGD service obligations (PNGRB)", "DPDP Act (personal data)"],
         "Manufacturing": ["ISO 9001", "DPDP Act (personal data)", "Export controls"],
         "Retail and consumer": ["DPDP Act (personal data)", "Consumer Protection (e-commerce) Rules",
                                 "PCI DSS (cards)"],
         "Public sector": ["GIGW and accessibility", "Data stays in India", "DPDP Act (personal data)"],
         "": ["DPDP Act (personal data)", "GDPR (EU people)", "SOC 2", "Accessibility (WCAG)"]}
NONE_KNOWN = "None that I know of"


# Improvement work in a business function: what a consultant in that practice asks first. For each area: the
# processes it covers, where it usually hurts, the measures it is judged by (now, and the target), the systems in
# use, the rules that bind it in India, and what the client wants at the end. The person picks from these words, so
# someone who is not a specialist still gives the team what a specialist would have asked for.
DOMAINS: dict[str, dict] = {
    "finance": {
        "label": "Finance",
        "part": "Which part of finance?",
        "signs": ["finance", "close", "month end", "month-end", "fp&a", "budget", "forecast", "cash flow", "treasury",
                  "accounts payable", "accounts receivable", "o2c", "order to cash", "p2p", "reconciliation",
                  "consolidation", "audit", "dso", "dpo", "working capital", "cfo", "ind as", "gst"],
        "process": ["Record to report (close, consolidation)", "Planning and forecasting (FP&A)",
                    "Order to cash (billing, collections)", "Procure to pay (invoices, payments)",
                    "Treasury and cash", "Tax and GST", "Management reporting"],
        "pain": ["The close takes too long", "Too much in Excel", "Forecasts miss", "Cash is stuck in receivables",
                 "Reconciliations by hand", "Audit findings", "Reports nobody trusts"],
        "measure": ["Days to close", "Forecast accuracy", "DSO (days sales outstanding)", "DPO (days payable)",
                    "Cost of finance as % of revenue", "Manual journal entries", "Audit observations"],
        "systems": ["SAP", "Oracle", "Microsoft Dynamics", "Tally", "Zoho Books", "Excel", "A planning tool "
                    "(Anaplan, Adaptive, Board)"],
        "rules": ["Ind AS", "Companies Act and CARO", "Internal financial controls (ICFR)", "GST and e-invoicing",
                  "SEBI LODR (listed)", "MSME 45-day payments (43B(h))"],
    },
    "gas": {
        "label": "Gas distribution (CGD)",
        "part": "Which part of the gas business?",
        "signs": ["gas", "cgd", "png", "cng", "city gas", "pipeline", "meter", "metering", "ufg",
                  "unaccounted", "leak", "odorisation", "regulator station", "drs", "cgs", "scada", "gis",
                  "pngrb", "domestic connection", "lmc"],
        "process": ["New connections (domestic, commercial, industrial)", "Metering, billing and collection",
                    "Network operations (SCADA, pressure)", "Asset records and GIS", "Leak detection and emergency "
                    "response", "CNG stations", "Projects and pipeline laying", "Customer service"],
        "pain": ["Unaccounted-for gas is high", "Connections take too long", "Billing errors and estimated bills",
                 "Meter readings by hand", "GIS does not match the ground", "Slow leak response",
                 "Regulatory reports by hand"],
        "measure": ["Unaccounted-for gas (UFG) %", "Days to a new connection", "Billing accuracy",
                    "Collection efficiency", "Leak response time", "Pipeline laid vs target (inch-km)",
                    "Customer complaints"],
        "systems": ["SAP IS-U or a CIS", "SCADA", "GIS (ESRI or other)", "AMR or smart meters", "A mobile field app",
                    "Excel"],
        "rules": ["PNGRB T4S (safety standards)", "PNGRB ERDMP (emergency response)", "PESO approvals",
                  "CGD service obligations (PNGRB)", "PNGRB integrity management", "DPDP Act (personal data)"],
    },
    "supply_chain": {
        "label": "Supply chain",
        "part": "Which part of the supply chain?",
        "signs": ["supply chain", "inventory", "stock", "warehouse", "logistics", "transport", "freight",
                  "s&op", "demand planning", "forecasting demand", "otif", "fill rate", "distribution",
                  "replenishment", "lead time", "stockout", "dispatch"],
        "process": ["Demand planning", "S&OP / integrated planning", "Inventory and replenishment",
                    "Production planning", "Warehousing", "Transport and logistics", "Supplier delivery"],
        "pain": ["Stockouts and lost sales", "Too much inventory", "Forecasts miss", "Late deliveries",
                 "Freight costs rising", "No single view of stock", "Planning in Excel"],
        "measure": ["OTIF (on time in full)", "Forecast accuracy", "Inventory days", "Fill rate",
                    "Freight cost per unit", "Order lead time", "Obsolete stock"],
        "systems": ["SAP", "Oracle", "A planning tool (Kinaxis, o9, SAP IBP)", "A WMS", "A TMS", "Tally", "Excel"],
        "rules": ["GST and e-way bills", "Legal Metrology (packaged goods)", "Food safety (FSSAI)",
                  "Drug storage and distribution (GDP)"],
    },
    "procurement": {
        "label": "Procurement",
        "part": "Which part of procurement?",
        "signs": ["procurement", "purchasing", "sourcing", "supplier", "vendor", "spend", "category",
                  "tender", "rfq", "rfp", "contract", "po ", "purchase order", "gem", "maverick", "savings"],
        "process": ["Spend analysis", "Strategic sourcing and tenders", "Category management",
                    "Supplier onboarding and risk", "Contracts", "Purchase to pay", "Supplier performance"],
        "pain": ["No view of spend", "Buying outside contracts", "Savings not tracked", "Slow purchase approvals",
                 "Supplier risk unknown", "Tenders by email and Excel", "Too many suppliers"],
        "measure": ["Spend under management %", "Savings %", "PO compliance", "Purchase cycle time",
                    "Suppliers per category", "Contract coverage", "Supplier on-time delivery"],
        "systems": ["SAP Ariba", "Coupa", "SAP or Oracle purchasing", "GeM (government)", "Excel and email"],
        "rules": ["MSME 45-day payments (43B(h))", "Anti-bribery and conflicts of interest",
                  "GFR and CVC (public sector)", "GeM rules", "Supplier ESG (BRSR)"],
    },
    "power": {
        "label": "Power distribution",
        "part": "Which part of the power business?",
        "signs": ["discom", "electricity", "power distribution", "at&c", "aggregate technical", "feeder",
                  "distribution transformer", "dt failure", "smart meter", "prepaid meter", "outage", "saidi",
                  "saifi", "power theft", "rdss", "tariff", "substation", "kwh"],
        "process": ["Metering, billing and collection", "Loss reduction (technical and commercial)",
                    "Network reliability and outages", "Smart meter rollout (RDSS)", "New connections",
                    "Customer service and complaints", "Power purchase and scheduling"],
        "pain": ["AT&C losses are high", "Bills are estimated or wrong", "Collection is low", "Too many outages",
                 "Transformers fail often", "Smart meter rollout is behind", "Theft and unmetered supply"],
        "measure": ["AT&C loss %", "Billing efficiency", "Collection efficiency", "SAIDI and SAIFI (outages)",
                    "Transformer failure rate", "ACS-ARR gap (cost vs revenue per unit)", "Smart meters installed"],
        "systems": ["SAP IS-U or a billing system", "MDM / HES (smart meters)", "GIS", "SCADA / ADMS",
                    "A mobile field app", "Excel"],
        "rules": ["Electricity (Rights of Consumers) Rules", "SERC regulations and tariff orders",
                  "RDSS conditions", "CEA safety regulations", "DPDP Act (personal data)"],
    },
    "hr": {
        "label": "HR and workforce",
        "part": "Which part of HR?",
        "signs": ["attrition", "hiring", "recruitment", "recruiting", "payroll", "performance review", "appraisal",
                  "engagement", "workforce", "headcount", "employee", "employees", "talent", "skills",
                  "learning and development", "hr", "human resources", "retention"],
        "process": ["Hiring and onboarding", "Retention and attrition", "Performance and rewards",
                    "Learning and skills", "Workforce planning", "Payroll and HR operations",
                    "Engagement and culture"],
        "pain": ["People leave too soon (attrition)", "Hiring takes too long", "Wrong hires", "Reviews nobody trusts",
                 "Skills gaps", "HR work is manual", "Low engagement"],
        "measure": ["Attrition % (and in the first year)", "Time to hire", "Cost per hire", "Offer acceptance %",
                    "Engagement score", "Training hours per person", "HR cost per employee"],
        "systems": ["SAP SuccessFactors", "Workday", "Darwinbox", "Keka or greytHR", "Zoho People", "Excel"],
        "rules": ["Labour codes (wages, social security)", "POSH Act", "EPF and ESI",
                  "Shops and Establishments Act", "DPDP Act (employee data)"],
    },
    "pharma_ops": {
        "label": "Pharma manufacturing and quality",
        "part": "Which part of pharma operations?",
        "signs": ["gmp", "batch", "deviation", "deviations", "capa", "oos", "out of specification", "qa", "qc",
                  "quality control", "quality assurance", "usfda", "483", "warning letter", "schedule m",
                  "batch release", "data integrity", "api plant", "formulation plant", "cleaning validation"],
        "process": ["Batch manufacturing and release", "Deviations and CAPA", "QC lab and OOS",
                    "Data integrity", "Validation and qualification", "Supply and planning", "Audit readiness"],
        "pain": ["Batch release takes too long", "Too many deviations", "Repeat OOS results",
                 "Audit observations (483s)", "Paper batch records", "Yields are low", "CAPAs stay open"],
        "measure": ["Batch release cycle time", "Right-first-time %", "Deviations per 100 batches",
                    "OOS rate", "CAPA closure on time %", "Yield %", "Audit observations"],
        "systems": ["SAP or Oracle", "An eQMS (TrackWise, MasterControl, Veeva)", "LIMS", "MES or eBMR",
                    "Paper and Excel"],
        "rules": ["Schedule M (revised GMP)", "USFDA 21 CFR 210/211", "21 CFR Part 11 (electronic records)",
                  "EU GMP", "CDSCO", "Data integrity (ALCOA+)"],
    },
    "banking_ops": {
        "label": "Banking operations",
        "part": "Which part of banking operations?",
        "signs": ["loan", "loans", "lending", "disbursal", "disbursement", "underwriting", "npa", "collections",
                  "kyc", "re-kyc", "branch", "casa", "nbfc", "credit card", "account opening",
                  "turnaround time", "tat", "co-lending", "bureau"],
        "process": ["Customer onboarding and KYC", "Loan origination and underwriting", "Disbursal",
                    "Collections and recovery", "Branch and service operations", "Payments and reconciliation",
                    "Complaints"],
        "pain": ["Loans take too long to approve", "Drop-offs during onboarding", "NPAs are rising",
                 "KYC is manual and slow", "Too many complaints", "Branch costs are high", "Fraud slips through"],
        "measure": ["Turnaround time (application to disbursal)", "Drop-off %", "Approval rate", "GNPA %",
                    "Collection efficiency", "Cost per account", "Complaints per 1,000 accounts"],
        "systems": ["Finacle", "Flexcube", "A loan origination system (LOS)", "A loan management system (LMS)",
                    "CRM", "Excel"],
        "rules": ["RBI KYC Master Direction", "RBI Digital Lending Guidelines", "RBI Fair Practices Code",
                  "IRACP (NPA norms)", "RBI outsourcing rules", "DPDP Act (personal data)"],
    },
    "manufacturing": {
        "label": "Manufacturing operations",
        "part": "Which part of the plant?",
        "signs": ["oee", "downtime", "breakdown", "breakdowns", "scrap", "rejection", "rework", "shop floor",
                  "production line", "changeover", "changeovers", "throughput", "maintenance", "factory",
                  "machine", "machines", "cycle time", "lean", "kaizen", "tpm", "smed", "press line"],
        "process": ["Production and scheduling", "Maintenance", "Quality on the line", "Changeovers",
                    "Energy and utilities", "Safety", "Shop-floor data and MES"],
        "pain": ["Machines stop too often", "Too much scrap and rework", "Long changeovers",
                 "Output below plan", "Energy costs rising", "Safety incidents", "No real-time view of the floor"],
        "measure": ["OEE %", "Unplanned downtime hours", "Scrap and rework %", "Changeover time",
                    "Output vs plan", "Energy per unit", "Safety incidents (LTIFR)"],
        "systems": ["SAP or Oracle", "An MES", "A CMMS (maintenance)", "SCADA / PLC data", "Paper and Excel"],
        "rules": ["Factories Act", "ISO 9001 or IATF 16949", "ISO 45001 (safety)", "Pollution control (SPCB)",
                  "BIS certification"],
    },
}
# words too common to say which option a request means
QUIET = {"and", "the", "with", "takes", "too", "much", "nobody", "trust", "time", "days", "day", "cost", "rising",
         "high", "long", "slow", "hand", "today", "rate", "per", "unit", "order", "data", "one", "a", "or", "of",
         "is", "are", "by", "in", "on", "to", "for", "not", "does", "match", "other", "tool", "view", "single",
         "new", "outside", "management", "team", "planning", "accuracy", "errors"}
DELIVER = ["A diagnostic of where it stands", "A roadmap and business case", "A dashboard",
           "An automation or a tool", "Run it with the team"]

NO_AREA = "No, something else"


def domain_key(given: str) -> str:
    """An area named by its key or its label ("supply_chain", "Supply chain"); "" for none."""
    if given in DOMAINS:
        return given
    return next((k for k, d in DOMAINS.items() if d["label"] == given), "")


def domain_of(text: str, told: str = "") -> str:
    """The business area of improvement work, from its words (strongest signs), else from the person's profile."""
    for src in (text, told):
        t = " ".join((src or "").lower().split())
        hits = {k: sum(1 for w in d["signs"] if _has(t, w.strip())) for k, d in DOMAINS.items()}
        best = max(hits, key=lambda k: hits[k])
        if hits[best]:
            return best
    return ""


def area(text: str, domain: str) -> list[dict]:
    """What a consultant in that practice asks first, with answers picked from the words where they say them."""
    d = DOMAINS[domain]
    t = text.lower()

    def said(options: list[str], fallback: list[str]) -> list[str]:
        words = {w.rstrip("s") for w in re.findall(r"[a-z0-9&]+", t.replace("-", " "))}
        def key(o: str) -> list[str]:
            return [w for w in re.findall(r"[a-z0-9&]+", o.lower().replace("-", " "))
                    if w not in QUIET and (len(w) > 3 or w.upper() in o)]
        got = [o for o in options if any(w.rstrip("s") in words for w in key(o))]
        return got[:3] or fallback
    return [
        _q("process", d["part"], d["process"], said(d["process"], d["process"][:1]),
           many=True),
        _q("pain", "Where does it hurt today?", d["pain"], said(d["pain"], d["pain"][:1]), many=True,
           why="the work is judged by whether this goes away"),
        _q("measure", "Which numbers should move?", d["measure"], said(d["measure"], d["measure"][:1]), many=True,
           why="the team measures them before and after"),
        _q("systems", "What do they use today?", d["systems"] + ["Not sure"], said(d["systems"], ["Not sure"]),
           many=True),
        _q("deliver", "What should they get at the end?", DELIVER,
           _pick(text, [("A dashboard", ["dashboard", "report", "visibility"]),
                        ("An automation or a tool", ["automate", "automation", "tool", "app", "bot"]),
                        ("A roadmap and business case", ["roadmap", "business case", "strategy", "plan"])],
                 "A diagnostic of where it stands")),
    ]


def industry_of(text: str, told: str = "") -> str:
    """The client's industry: from the request, else from what the person told the coach about their work."""
    for src in (text, told):
        got = _pick(src or "", INDUSTRIES, "")
        if got:
            return got
    return ""


def context(kind: str, text: str, industry: str = "", domain: str = "") -> list[dict]:
    """What a consultant asks of any piece of work, beyond its kind: the industry, so the rules that bind it come
    up; the date; and for software the data it touches and what it connects to, for a deck the market."""
    t = text.lower()
    ind = industry_of(text, industry)
    dom = domain_key(domain) or ("" if domain == NO_AREA else domain_of(text))
    rules = list(dict.fromkeys(RULES.get(ind, RULES[""]) + (DOMAINS[dom]["rules"] if dom else []))) + [NONE_KNOWN]
    said = [r for r in rules if any(_has(t, w.lower()) for w in r.replace("(", " ").replace(")", " ").split()
                                    if len(w) >= 3 and (w.isupper() or w == "GxP"))]     # by its acronym
    usual = (DOMAINS[dom]["rules"][0] if dom else
             {"software": "DPDP Act (personal data)", "campaign": "UCPMP (no promotional claims)"}.get(kind, "")
             if ind else "")
    out = [
        _q("domain", "Is it about improving one area?", [d["label"] for d in DOMAINS.values()] + [NO_AREA],
           DOMAINS[dom]["label"] if dom else NO_AREA,
           why="brings the questions a specialist in that area would ask"),
        *(area(text, dom) if dom else []),
        _q("industry", "Which industry is the client in?", [n for n, _ in INDUSTRIES] + ["Other"], ind or "Other",
           why="it decides which rules, data and examples apply"),
        _q("rules", "Which rules must it follow?", rules, said or ([usual] if usual in rules else [NONE_KNOWN]),
           many=True,
           why="checked in the design, the review and the release"),
        _q("when", "By when?", ["This week", "Within a month", "Within a quarter", "No fixed date"],
           _pick(text, [("This week", ["this week", "urgent", "asap", "tomorrow", "friday"]),
                        ("Within a month", ["this month", "weeks", "next month"]),
                        ("Within a quarter", ["quarter", "q1", "q2", "q3", "q4", "months"])], "No fixed date")),
    ]
    if kind == "software":
        out += [
            _q("data", "What data does it handle?", ["Personal data", "Health records", "Payments or money",
                                                     "Company confidential", "Only public or test data"],
               _picks(text, [("Personal data", ["customer", "users", "personal", "kyc", "aadhaar", "pan"]),
                             ("Health records", ["patient", "health record", "ehr", "emr", "medical"]),
                             ("Payments or money", ["payment", "upi", "card", "loan", "invoice", "billing"])],
                      ["Company confidential"]), many=True, why="sets the security review and where it may run"),
            _q("connects", "What must it connect to?", ["Nothing yet", "Email", "WhatsApp", "Salesforce or a CRM",
                                                        "SAP or an ERP", "Payments (UPI, cards)", "An AI model"],
               _picks(text, [("Email", ["email", "mail"]), ("WhatsApp", ["whatsapp"]),
                             ("Salesforce or a CRM", ["salesforce", "crm", "hubspot"]),
                             ("SAP or an ERP", ["sap", "erp", "oracle"]),
                             ("Payments (UPI, cards)", ["upi", "payment", "razorpay", "phonepe", "stripe"]),
                             ("An AI model", ["ai", "llm", "gpt", "claude", "chatbot", "agent", "rag"])],
                      ["Nothing yet"]), many=True),
        ]
    if kind in ("deck", "advice"):
        out.append(_q("market", "Which market?", ["India", "United States", "Europe", "Global"],
                      _pick(text, [("United States", ["us ", "usa", "united states", "america"]),
                                   ("Europe", ["europe", "eu ", "uk"]), ("Global", ["global", "worldwide"])],
                            "India")))
    return out


NEEDS = {   # kind -> (connection, why, required)
    "software": [("github", "the code lives in a repository", True), ("jira", "to track the work there", False),
                 ("slack", "to hear when something waits for you", False)],
    "deck": [],
    "campaign": [("linkedin", "to post on LinkedIn", False), ("facebook", "to post on the Facebook Page", False),
                 ("instagram", "to post on Instagram", False)],
    "advice": [],
}
NETWORK_KIND = {"LinkedIn": "linkedin", "Facebook Page": "facebook", "Instagram Business": "instagram"}


def needs(kind: str, picked: dict) -> list[dict]:
    """The connections this kind of work uses: a network is needed when it was chosen; GitHub always for software."""
    out = []
    for conn, why, required in NEEDS[kind]:
        if kind == "campaign":
            chosen = {NETWORK_KIND[n] for n in picked.get("networks") or []}
            if conn not in chosen:
                continue
            required = True
        if kind == "software" and conn == "jira":
            required = picked.get("track") == "Yes"
            if not required:
                continue
        out.append({"kind": conn, "why": why, "required": required})
    return out


SIZES = {"small": "1 CPU, 1 GB: an app and its database, for a demo",
         "medium": "2 CPU, 4 GB: an app, a database and a cache or worker",
         "large": "4 CPU, 8 GB: several services, or a model served beside them"}


def sandbox(kind: str, text: str, picked: dict) -> dict | None:
    """The sandbox software would run in, on the hub's servers, sized from what it is and who uses it."""
    if kind != "software":
        return None
    t = text.lower()
    size = "small"
    if picked.get("users") in ("Up to 100,000", "More") or any(_has(t, w) for w in (
            "redis", "queue", "worker", "microservice", "microservices", "kafka", "elasticsearch", "celery")):
        size = "medium"
    if any(_has(t, w) for w in ("gpu", "llm", "fine-tune", "fine tune", "training", "model serving", "vector")):
        size = "large"
    return {"size": size, "what": SIZES[size],
            "note": "each change runs there first, with a preview link, before it is merged"}


PLANS = {
    "software": ["The forward deployed engineer writes the design (architecture, stack, low-level design)",
                 "You approve the plan", "Agents build it in branches, each change in the sandbox with a preview link",
                 "Reviews and CI, then merge", "You approve the go-live"],
    "deck": ["Research the subject on the web, every claim with its source",
             "Write the storyline: the answer first, then what supports it",
             "Make the slides (and the PDF)", "You read it and ask for changes"],
    "campaign": ["A content plan: themes, dates, which network", "Draft every post (text and image)",
                 "You approve each post (or change it)", "It is posted at its time", "A report on how they did"],
    "advice": ["Work out the answer as an independent consultant: one position, a framework, three scenarios",
               "Kept in Documents; Build this turns it into a plan"],
}


def read(text: str, industry: str = "", kind: str = "", domain: str = "") -> dict:
    """The whole intake of a request: its kinds (or the one the person chose), and for each its questions,
    connections, sandbox and plan. `industry`: what the person told the coach of their work, when the request
    does not say it."""
    found = [kind] if kind in KINDS else kinds_of(text)
    parts = []
    for i, k in enumerate(found):
        qs = questions(k, text) + [q for q in context(k, text, industry, domain)
                                   if i == 0 or q["key"] in ("data", "connects", "market")]
        if k == "advice" and "deck" in found:       # one research serves both: its depth is asked with the deck
            qs = [q for q in qs if q["key"] != "depth"]
        picked = {q["key"]: q["picked"] for q in qs}
        parts.append({"kind": k, "label": LABEL[k], "questions": qs, "needs": needs(k, picked),
                      "sandbox": sandbox(k, text, picked), "plan": PLANS[k]})
    return {"kinds": found, "parts": parts,
            "heard": "This reads as " + " then ".join(LABEL[k].lower() for k in found) + "."}


def answered(intake: dict, answers: dict, text: str) -> dict:
    """The intake with the person's answers in place of what was picked (only among the options offered; an
    option said as it read before it was reworded is that option)."""
    for part in intake["parts"]:
        for q in part["questions"]:
            given = (answers.get(part["kind"]) or {}).get(q["key"])
            if q["many"] and isinstance(given, list):
                ok = [REWORDED.get(g, g) for g in given if isinstance(g, str) and REWORDED.get(g, g) in q["options"]]
                q["picked"] = ok or q["picked"]
            elif isinstance(given, str) and REWORDED.get(given, given) in q["options"]:
                q["picked"] = REWORDED.get(given, given)
        picked = {q["key"]: q["picked"] for q in part["questions"]}
        part["needs"] = needs(part["kind"], picked)
        part["sandbox"] = sandbox(part["kind"], text, picked)
    return intake


SCOPE_HEAD = "Scope, settled with the person at intake:"


def brief(intake: dict) -> str:
    """The scope as the agent reads it in its task."""
    lines = [SCOPE_HEAD]
    for part in intake["parts"]:
        lines.append(f"- {part['label']}:")
        for q in part["questions"]:
            v = ", ".join(q["picked"]) if isinstance(q["picked"], list) else q["picked"]
            lines.append(f"  - {q['ask']} {v}")
        if part["sandbox"]:
            lines.append(f"  - Sandbox: {part['sandbox']['size']} ({part['sandbox']['what']})")
        if part["needs"]:
            lines.append("  - Uses: " + ", ".join(n["kind"] for n in part["needs"]))
    return "\n".join(lines)
