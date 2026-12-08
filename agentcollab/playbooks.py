"""How a top consulting team would do improvement work in an area, written for the agents that do it.

The method is the one McKinsey, BCG and Kearney teach their consultants, in plain words: define the question so it
can be answered; break it into a MECE issue tree; write the Day-1 answer (a hypothesis) and the ghost deck that would
prove it; spend the effort where 80% of the value is; work from the client's data; synthesise with "so what"; open
with the answer (Minto's pyramid, SCQA); and remember that most of the value is in people and process (BCG's
10-20-70), so the plan names who changes what. Each area adds what its practice knows: the issue tree's branches,
the hypotheses that usually hold, the analyses, the data to ask for, the levers (Kearney's Purchasing Chessboard
for procurement), the deliverable's pages, and the measures.

`guide(area)` goes into the agent's task; `check(area, text)` says what an answer still lacks before it is
accepted; `follow_ups(area)` are the next steps the coach offers; `data_request(area)` and `workshop(area)` are
what a consultant sends the client in the first week.
"""
from __future__ import annotations

import re

from .intake import DOMAINS, domain_key

METHOD = """How a top consulting team works (McKinsey, BCG, Kearney), and how you work here:
1. Define the question so it can be answered: specific, measurable, with an owner and a date ("cut the close from
   12 to 5 days by March without adding people"), and what would make the client say it worked.
2. Break it into an issue tree that is MECE (mutually exclusive, collectively exhaustive): every cause sits in one
   branch, and no branch is missing. Use the area's tree below as the start.
3. Write the Day-1 answer: your best hypothesis now, and the ghost deck (each page's headline written as the
   finding you expect) that would prove or kill it. Then go and test it; change it when the data says so.
4. Prioritise with 80/20: estimate the value in each branch, and spend the effort where most of it is. Say which
   branches you set aside and why.
5. Work from the client's data. Every number says where it came from; an estimate is marked (estimate) with how it
   was made. Do not invent figures: where data is missing, say what you need and from whom.
6. Synthesise: for each finding, the "so what" for the client. Three findings that matter beat ten that do not.
7. Write it top-down (Minto's pyramid): open with the answer, then SCQA (situation, complication, question,
   answer), then the support, grouped MECE. One message per page; each page's title is its finding.
8. Remember 10-20-70 (BCG): about 10% of the value is the algorithm, 20% the technology and data, 70% people,
   process and behaviour. The plan says who does what differently, and how it is tracked.

Every answer has, in this order:
- The answer (the recommendation in two or three lines, with the value)
- Where it stands today: the baseline, with its numbers and their source
- Where it should be: the target, and by when
- Value at stake: in rupees (crore or lakh), with the working; estimates marked
- Why: the issue tree, the hypotheses tested, what the data showed (so what)
- What to do: quick wins in 30 days, a 90-day plan, and what follows, each with an owner
- How it is measured: the measures, monthly, and who reports them
- Risks and rules that apply
- Data still needed, and questions for the client"""

PLAYBOOKS: dict[str, dict] = {
    "finance": {
        "tree": ["Process: steps, hand-offs and waiting in the close, planning, O2C and P2P",
                 "Data and systems: charts of accounts, master data, interfaces, Excel outside the ERP",
                 "Organisation: who does what, spans, shared services, skills",
                 "Policy and controls: materiality, approvals, cut-offs, ICFR",
                 "Cost: the finance function's cost against peers (zero-based where it is high)"],
        "hypotheses": ["Most of the close is waiting, not working: a few reconciliations and intercompany items sit "
                       "on the critical path",
                       "Manual journals come from a handful of recurring causes that a rule or an interface removes",
                       "Forecasts miss because they are built line by line, not on the few drivers that move them",
                       "Cash is stuck in a small number of customers and disputes, not across the book"],
        "analyses": ["Close calendar and critical path, day by day (who waits for what)",
                     "Manual journal analysis: count, value and cause",
                     "Reconciliation ageing and unreconciled items by account",
                     "Receivables ageing, DSO by customer and segment, dispute causes",
                     "Forecast accuracy and bias by line; the drivers that explain the variance",
                     "Finance cost and FTE by activity against benchmarks (zero-based where it is high)"],
        "levers": ["A close calendar with a fixed critical path and daily stand-ups",
                   "Reconciliation and intercompany automation; continuous accounting",
                   "Materiality thresholds and fewer, standard journals",
                   "Driver-based planning and a rolling forecast",
                   "Collections by risk segment, dispute root causes fixed at source",
                   "Zero-based review of finance cost; shared services where it pays"],
        "data": ["Trial balance and general ledger for 12 months", "The close calendar and checklist",
                 "Journal entry listing with user and source for 3 months", "Reconciliation status by account",
                 "Receivables and payables ageing", "Budget, forecasts and actuals for 2 years",
                 "Finance organisation chart with roles and FTE"],
        "pages": ["The answer and the value", "How the close (or planning, O2C, P2P) works today, in days and "
                  "people", "Where the time and cost go (the tree, with numbers)", "What leading finance "
                  "functions do", "The levers, sized", "Quick wins in 30 days", "The 90-day plan and owners",
                  "How it is measured", "Risks and controls"],
    },
    "gas": {
        "tree": ["Measurement: city gate and customer meters, meter accuracy and age, temperature and pressure "
                 "correction",
                 "Network: leaks, damage by third parties, venting and purging, pressure management",
                 "Commercial: estimated and missed bills, unregistered or theft connections, billing errors",
                 "Data: GIS against the ground, customer and asset records, SCADA coverage",
                 "Process and people: connection steps, field crews, contractors, emergency response"],
        "hypotheses": ["Much of UFG is measurement and billing, not leaks: estimated reads, old meters and "
                       "missing correction factors",
                       "A few district regulating stations (DRS) and areas carry most of the loss",
                       "Connections wait mostly between steps (permissions, survey, material), not in the work",
                       "GIS gaps slow both leak response and new connections"],
        "analyses": ["A gas balance from city gate through each DRS to billed volume, by month and area",
                     "Meter population: age, type, accuracy class, last calibration; share of estimated bills",
                     "Leak and damage history by area, cause and response time against ERDMP",
                     "The connection funnel: applications to gas-in, days in each step, where it waits",
                     "Billing and collection: accuracy, disputes, collection efficiency by segment",
                     "GIS against field survey for a sample area"],
        "levers": ["Correct the measurement first: city gate checks, meter replacement by age and class, "
                   "volume correction", "Area-wise gas balance every month, with an owner per DRS",
                   "AMR or smart meters where estimated reads are highest",
                   "Leak survey and repair by risk; third-party damage prevention (one-call, patrols)",
                   "A connection tracker with step targets; permissions in parallel",
                   "GIS correction as part of every field job"],
        "data": ["City gate and DRS volumes, monthly for 2 years", "Billed volumes by customer segment and area",
                 "Meter master: type, age, size, last calibration", "Estimated and actual read counts",
                 "Leak, damage and complaint logs with times", "Connection applications with the date of each step",
                 "GIS extract and SCADA tag list"],
        "pages": ["The answer and the value (gas, rupees, safety)", "The gas balance today, by area",
                  "Where the gas goes (the tree, with volumes)", "Measurement and billing findings",
                  "Network and safety findings", "Connections: the funnel and where it waits",
                  "The levers, sized", "Quick wins in 30 days", "The 90-day plan and owners",
                  "How it is measured, monthly", "Rules: PNGRB T4S, ERDMP, PESO"],
    },
    "supply_chain": {
        "tree": ["Plan: demand forecast, S&OP, inventory policy",
                 "Source: supplier lead times, reliability, minimum orders",
                 "Make: capacity, changeovers, schedule adherence",
                 "Deliver: warehouses, transport, the order-to-delivery promise",
                 "Return and enable: returns, master data, systems, organisation"],
        "hypotheses": ["Stockouts and excess sit in different SKUs: one inventory policy is applied to items that "
                       "behave differently (ABC-XYZ)",
                       "Forecast error is biased, and buffers are set by habit rather than service targets",
                       "A few lanes and customers drive most of the freight cost",
                       "S&OP exists on paper; decisions are taken outside it"],
        "analyses": ["ABC-XYZ segmentation of SKUs by value and variability",
                     "Forecast accuracy and bias by SKU group and horizon",
                     "Safety stock against service targets and lead-time variability",
                     "OTIF and fill rate by customer, SKU and cause of failure",
                     "Freight cost per unit by lane, mode and load fill",
                     "S&OP: plan adherence and decisions taken outside it"],
        "levers": ["Inventory policy by segment (ABC-XYZ), with service targets",
                   "Forecasting on drivers and demand sensing; bias removed",
                   "An S&OP (or IBP) monthly cycle with decision rights",
                   "Supplier lead-time reliability and dual sourcing where it matters",
                   "Network and lane optimisation; load building", "Obsolete stock clean-up and prevention"],
        "data": ["Sales and orders by SKU, customer and week for 2 years", "Inventory by SKU and location, weekly",
                 "Forecasts kept for the same period", "Supplier orders with promised and actual dates",
                 "Shipments with freight cost, lane and load", "Item master with lead times and MOQs"],
        "pages": ["The answer and the value (service, inventory, cost)", "Performance today: OTIF, inventory days, "
                  "cost", "Where it fails (SCOR tree, with numbers)", "Segments and the right policy for each",
                  "Planning and S&OP findings", "The levers, sized", "Quick wins in 30 days",
                  "The 90-day plan and owners", "How it is measured"],
    },
    "procurement": {
        "tree": ["Spend visibility: who buys what from whom, by category",
                 "Demand: how much is bought, specifications, policy",
                 "Price and terms: competition, negotiation, contracts, payment terms",
                 "Supplier base: concentration, risk, performance",
                 "Process and compliance: approvals, buying outside contracts (maverick buying), purchase-to-pay "
                 "cycle"],
        "hypotheses": ["A small number of categories hold most of the addressable spend (80/20)",
                       "Buying outside contracts and a long tail of suppliers leak savings",
                       "Where suppliers have power, the saving is in changing the demand, not in negotiating",
                       "Specifications differ across sites for the same need"],
        "analyses": ["A spend cube: category × supplier × business unit, cleaned and classified",
                     "Pareto of spend and the supplier tail", "Off-contract and maverick spend",
                     "Price variance for the same item across sites and suppliers",
                     "Supply power against demand power per category (Kearney's Purchasing Chessboard)",
                     "Supplier risk: concentration, single sources, financial health"],
        "levers": ["Manage spend (low demand and supply power): bundle volumes, standardise, compliance",
                   "Change the nature of demand (high supply power): specification, make-or-buy, alternatives",
                   "Leverage competition (high demand power): tenders, new suppliers, target and should-cost pricing",
                   "Seek joint advantage (both high): value engineering, partnerships, shared risk",
                   "Category strategies for the top categories", "Purchase-to-pay and approval redesign"],
        "data": ["Purchase orders and invoices for 12 to 24 months", "Supplier master",
                 "Contracts with prices and terms", "Category tree (or the item master to build one)",
                 "Approval policy and delegation of authority", "Supplier performance and risk records"],
        "pages": ["The answer and the value", "Spend today (the cube)", "Where the money leaks (the tree, with "
                  "numbers)", "Category priorities and the Chessboard position of each",
                  "Levers per category, sized", "Quick wins in 30 days", "The 90-day plan and owners",
                  "How savings are tracked (booked against realised)", "Risks and rules"],
    },
    "power": {
        "tree": ["Technical loss: feeders, transformers, conductors, load balance",
                 "Commercial loss: unmetered and faulty meters, theft, estimated bills, unbilled consumers",
                 "Collection: arrears by segment, government dues, payment channels",
                 "Reliability: outages by feeder and cause, transformer failures, response",
                 "Data and systems: consumer indexing (consumer to transformer to feeder), MDM, GIS, billing"],
        "hypotheses": ["A small share of feeders carries most of the AT&C loss: an energy audit by feeder and DT "
                       "shows where",
                       "Much of the commercial loss is metering and billing (faulty meters, estimated bills), "
                       "not theft",
                       "Collection lags in a few segments (government, agricultural, arrears over a year)",
                       "Transformer failures cluster on overloaded and unbalanced DTs"],
        "analyses": ["Energy audit by feeder and distribution transformer: input against billed units",
                     "Consumer indexing coverage: consumers mapped to DT and feeder",
                     "Meter status: faulty, stopped, estimated reads by area",
                     "Collection efficiency and arrears ageing by segment",
                     "Outages (SAIDI, SAIFI) and DT failures by feeder and cause",
                     "Smart meter rollout: installed, communicating, billed from MDM"],
        "levers": ["Feeder and DT energy audits every month, with an owner per feeder",
                   "Replace faulty meters; smart and prepaid meters where loss and arrears are highest",
                   "Consumer indexing and GIS correction", "Targeted vigilance and regularisation of theft",
                   "Collection by segment: digital payments, disconnection rules, government dues",
                   "Load balancing and DT augmentation where failures cluster"],
        "data": ["Feeder and DT input energy, monthly for 2 years", "Billed units and revenue by consumer category",
                 "Meter master and status (faulty, stopped, estimated)", "Collections and arrears by segment",
                 "Outage and DT failure logs", "Consumer indexing and GIS extracts", "Smart meter (MDM/HES) data"],
        "pages": ["The answer and the value (losses, cash, reliability)", "AT&C loss today, by circle and feeder",
                  "Where the loss is (the tree, with units and rupees)", "Metering and billing findings",
                  "Collection findings", "Reliability findings", "The levers, sized", "Quick wins in 30 days",
                  "The 90-day plan and owners", "How it is measured, monthly", "Rules: SERC, consumer rights, RDSS"],
    },
    "hr": {
        "tree": ["Attract: employer brand, sourcing channels, offer competitiveness",
                 "Hire: process steps, interviewers, assessment quality",
                 "Onboard and grow: first 90 days, managers, learning, career paths",
                 "Reward and perform: pay against market, reviews, recognition",
                 "Operate: HR processes, systems and data"],
        "hypotheses": ["Most attrition happens in the first 6 to 12 months, under a few managers or roles",
                       "Hiring time is spent waiting between steps, not in interviews",
                       "Pay is not the main reason people leave; managers and growth are",
                       "A few sources bring the hires who stay"],
        "analyses": ["Attrition by tenure, role, manager, location and performance",
                     "Exit interview and survey themes, coded",
                     "The hiring funnel: days in each step, drop-offs, source quality (who stays a year)",
                     "Pay against market by role and band", "Engagement drivers by team",
                     "HR cost and effort by process"],
        "levers": ["A first-90-days programme and buddy system", "Manager scorecards and coaching on retention",
                   "Hiring steps in parallel, with a target per step", "Sources that bring stayers, scaled",
                   "Career paths and internal moves", "Pay corrections where the gap drives exits",
                   "Self-service HR and automation"],
        "data": ["Employee master with join and exit dates, role, manager, location, grade (anonymised)",
                 "Exit reasons and exit interviews", "Hiring data: requisitions, candidates, step dates, source",
                 "Pay by role and band, and a market benchmark if there is one", "Engagement survey results",
                 "HR team size and processes"],
        "pages": ["The answer and the value (cost of attrition, time to hire)", "Workforce today",
                  "Who leaves, when and why (the tree, with numbers)", "Hiring: where time goes",
                  "What the best teams do differently", "The levers, sized", "Quick wins in 30 days",
                  "The 90-day plan and owners", "How it is measured", "Rules: labour codes, POSH, data"],
    },
    "pharma_ops": {
        "tree": ["Process: batch manufacturing steps, hold times, yields",
                 "Quality system: deviations, CAPA effectiveness, change control",
                 "Lab: OOS and OOT, retests, lab capacity",
                 "Documentation and data integrity: paper records, review loops, ALCOA+",
                 "People and capacity: training, QA review, shifts"],
        "hypotheses": ["Batch release waits mostly for document review and QC results, not for manufacturing",
                       "A few root causes (equipment, materials, procedures) drive most deviations",
                       "Repeat OOS come from a small number of methods and products",
                       "CAPAs fix symptoms, so the same deviations return"],
        "analyses": ["Batch release cycle: days from batch end to release, step by step",
                     "Deviation Pareto by type, area, product and root cause",
                     "OOS and OOT trend by method, product and analyst",
                     "CAPA effectiveness: recurrence after closure",
                     "Right-first-time of batch records and review loops",
                     "Audit observations against the regulations, mapped to systems"],
        "levers": ["Review by exception and electronic batch records",
                   "Root-cause discipline (5 whys, fishbone) with CAPA effectiveness checks",
                   "Method robustness work on the worst methods", "QC lab scheduling and capacity",
                   "Data integrity remediation (audit trails, access, ALCOA+)",
                   "Inspection readiness: mock audits and storyboards"],
        "data": ["Batch list with start, end and release dates for 12 months", "Deviation and CAPA logs",
                 "OOS and OOT investigations", "Audit observations (internal, customer, regulator)",
                 "Yield by product and batch", "QA and QC staffing and shifts"],
        "pages": ["The answer and the value (days, batches, compliance risk)", "Quality and release today",
                  "Where time and failures come from (the tree, with numbers)", "Deviation and OOS findings",
                  "Data integrity findings", "The levers, sized", "Quick wins in 30 days",
                  "The 90-day plan and owners", "How it is measured", "Rules: Schedule M, USFDA, EU GMP, Part 11"],
    },
    "banking_ops": {
        "tree": ["Customer journey: steps, drop-offs, documents asked",
                 "Decision: credit policy, rules, manual reviews, bureau and data",
                 "Operations: queues, hand-offs, branch and central teams",
                 "Risk and collections: early warning, segments, recovery",
                 "Technology: LOS, LMS, core banking, integrations"],
        "hypotheses": ["Most turnaround time is waiting between teams, not credit assessment",
                       "A few manual checks (documents, deviations from policy) cause most delays and drop-offs",
                       "Early-bucket collections decide most of the NPA: contact strategy by risk segment matters",
                       "KYC re-work comes from a few document and data errors"],
        "analyses": ["Journey funnel: application to disbursal, drop-off and time at each step",
                     "Time-and-motion of operations queues; work in progress by team",
                     "Policy deviations and manual reviews: count, cause, outcome",
                     "Roll rates by bucket and segment; collection efficiency by channel",
                     "Cost per account and per transaction", "Complaints by type and root cause"],
        "levers": ["Straight-through processing for clean cases; rules for the rest",
                   "Digital KYC and document capture, done right the first time",
                   "Queue management and service levels between teams",
                   "Collections by risk segment and channel (digital first, field last)",
                   "Early warning signals on the book", "Complaint root causes fixed at source"],
        "data": ["Applications with the timestamp of each step for 6 to 12 months",
                 "Disbursals and rejections with reasons",
                 "Loan book with buckets and roll rates by month", "Collections by channel and agent",
                 "Operations team sizes and queues", "Complaints with type and resolution time"],
        "pages": ["The answer and the value (days, conversion, credit cost)", "The journey today",
                  "Where time and customers are lost (the tree, with numbers)", "Credit and collections findings",
                  "What leading lenders do", "The levers, sized", "Quick wins in 30 days",
                  "The 90-day plan and owners", "How it is measured",
                  "Rules: RBI KYC, digital lending, fair practices"],
    },
    "manufacturing": {
        "tree": ["Availability: breakdowns, changeovers, waiting for material or people",
                 "Performance: speed losses and minor stops",
                 "Quality: scrap, rework, start-up losses",
                 "Planning: schedule stability, batch sizes, material flow",
                 "Maintenance and people: preventive maintenance, skills, shifts"],
        "hypotheses": ["A few machines and loss types make most of the OEE gap (the six big losses)",
                       "Changeovers can be halved with SMED without capital",
                       "Breakdowns repeat on the same failure modes: preventive maintenance is not hitting them",
                       "Scrap starts at a few process steps and start-ups"],
        "analyses": ["OEE and its losses by line and machine (availability, performance, quality)",
                     "Downtime Pareto by cause; MTBF and MTTR by machine",
                     "Changeover time study (internal against external work)",
                     "Scrap and rework by step, product and shift", "Schedule adherence and plan changes",
                     "Energy per unit by line"],
        "levers": ["SMED on changeovers", "TPM: autonomous and preventive maintenance on the worst machines",
                   "Daily tier meetings on losses, with owners", "Standard work and poka-yoke where scrap starts",
                   "Shop-floor data captured automatically (MES, PLC)", "Energy monitoring and quick fixes"],
        "data": ["Production by line, shift and day for 6 months", "Downtime logs with cause and duration",
                 "Changeover records", "Scrap and rework records", "Maintenance work orders", "Energy meter readings"],
        "pages": ["The answer and the value (output, cost, quality)", "The plant today: OEE and its losses",
                  "Where the losses are (the tree, with hours and rupees)", "Changeovers and maintenance findings",
                  "Quality findings", "The levers, sized", "Quick wins in 30 days", "The 90-day plan and owners",
                  "How it is measured, daily and monthly", "Rules: Factories Act, ISO, safety"],
    },
}

FOLLOW = {
    "finance": "Track days to close and forecast accuracy monthly",
    "gas": "Track UFG by area every month",
    "supply_chain": "Track OTIF and inventory days monthly",
    "procurement": "Track savings booked against realised, monthly",
    "power": "Track AT&C loss by feeder monthly",
    "hr": "Track attrition and time to hire monthly",
    "pharma_ops": "Track release cycle time and deviations monthly",
    "banking_ops": "Track turnaround time and roll rates monthly",
    "manufacturing": "Track OEE and downtime daily",
}
MARK = "Playbook for this work:"


def guide(area: str) -> str:
    """The playbook for an area, for the agent's task: the method, then what the area's practice knows."""
    k = domain_key(area)
    if not k:
        return ""
    p, d = PLAYBOOKS[k], DOMAINS[k]

    def bullets(xs: list[str]) -> str:
        return "\n".join(f"- {x}" for x in xs)
    return (f"{MARK} {d['label']} improvement, as a top consulting team would do it.\n\n{METHOD}\n\n"
            f"The issue tree to start from:\n{bullets(p['tree'])}\n\n"
            f"Hypotheses that often hold (test them; do not assume them):\n{bullets(p['hypotheses'])}\n\n"
            f"Analyses to run:\n{bullets(p['analyses'])}\n\nLevers:\n{bullets(p['levers'])}\n\n"
            f"Data to ask the client for:\n{bullets(p['data'])}\n\n"
            f"The deliverable's pages (the ghost deck):\n{bullets(p['pages'])}")


def area_in(detail: str) -> str:
    """The area a task is about, from its scope lines (intake.brief) or its playbook."""
    m = re.search(r"Is it about improving one area\?\s*(.+)", detail or "") or \
        re.search(re.escape(MARK) + r"\s*(.+?) improvement", detail or "")
    return domain_key(m.group(1).strip()) if m else ""


def check(area: str, text: str) -> list[str]:
    """What an improvement answer still lacks: the answer up front, the baseline, the target, the value in rupees,
    the plan and how it is measured. [] when it has them."""
    if not domain_key(area):
        return []
    t = (text or "").lower()
    need = [("the answer first", r"executive summary|the answer|recommend|in short|summary"),
            ("the baseline today", r"today|baseline|as-is|as is|current"),
            ("the target", r"target|to-be|to be|where it should be|goal"),
            ("the value in rupees", r"₹|\brs\.?\s*\d|\binr\b|crore|lakh|rupee"),
            ("the plan (30 days, 90 days, owners)", r"\b90\b|quick win|30 days|roadmap"),
            ("how it is measured", r"measure|\bkpi|track|dashboard|metric")]
    missing = [what for what, pat in need if not re.search(pat, t[:1500] if what == "the answer first" else t)]
    if not re.search(r"\d", t):
        missing.append("numbers")
    return missing


def follow_ups(area: str) -> list[str]:
    k = domain_key(area)
    return ["Send the data request to the client", "Plan the baseline workshop",
            "Turn it into a board deck", FOLLOW[k]] if k else []


def data_request(area: str, client: str = "") -> str:
    """The first-week data request, ready to send."""
    k = domain_key(area)
    if not k:
        return ""
    items = "\n".join(f"{i}. {x}" for i, x in enumerate(PLAYBOOKS[k]["data"], 1))
    return (f"Data request{' for ' + client if client else ''}: {DOMAINS[k]['label'].lower()} improvement\n\n"
            f"To set the baseline and size the value, please share:\n{items}\n\nExports from the system are "
            "best; Excel is fine. Where something does not exist, say so: that is a finding too. Personal data is "
            "not needed; please mask names and contact details.")


def workshop(area: str) -> str:
    """A 90-minute baseline workshop with the client's team."""
    k = domain_key(area)
    if not k:
        return ""
    p = PLAYBOOKS[k]
    return (f"Baseline workshop: {DOMAINS[k]['label'].lower()} (90 minutes)\n\n"
            "1. Ten minutes: the question we are answering, and what success looks like to you\n"
            "2. Twenty minutes: walk through how it works today, step by step\n"
            f"3. Twenty minutes: where it hurts, against the tree: {'; '.join(x.split(':')[0] for x in p['tree'])}\n"
            f"4. Twenty minutes: test our first hypotheses: {p['hypotheses'][0].lower()}\n"
            "5. Ten minutes: the numbers today and who owns each\n"
            "6. Ten minutes: the data request, owners and dates")
