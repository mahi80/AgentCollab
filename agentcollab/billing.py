"""Paid plans on the hosted platform, through PhonePe Payment Gateway: prepaid, or by UPI AutoPay.

Prepaid (the default; needs nothing more than PhonePe's standard checkout): the owner pays once for 1, 3 or 12
months. The plan runs to the end of what was paid, then the workspace moves to the free plan; its owner is told
RENEW_DAYS ahead, and paying again adds the new months on. Past a plan's limits a prepaid workspace waits, as on free.

UPI AutoPay (PHONEPE_AUTOPAY=on, once PhonePe has enabled Subscriptions for the merchant):

A workspace's owner picks a plan; PhonePe's checkout sets up a monthly mandate (the first month is paid there and
then). On the 1st of each later month the platform asks PhonePe to debit the plan's price plus the model tokens used
the month before beyond what the plan includes; PhonePe tells the customer a day ahead and debits by itself, and
retries a failed debit. A payment that has still failed after GRACE_DAYS moves the workspace to the free plan; a
mandate the customer cancels or revokes in their UPI app does the same at the end of the month already paid.
Nothing in a workspace is deleted by any of this.

Settings (the platform's own):
    PHONEPE_CLIENT_ID, PHONEPE_CLIENT_SECRET, PHONEPE_CLIENT_VERSION   from PhonePe's Business dashboard
    PHONEPE_ENV                    sandbox (default) or production
    PHONEPE_WEBHOOK_USER, PHONEPE_WEBHOOK_PASSWORD   what PhonePe's webhook is set up with
    PHONEPE_AUTOPAY                on: monthly UPI AutoPay mandates; otherwise prepaid months
    AGENTCOLLAB_PRICE_PRO, AGENTCOLLAB_PRICE_TEAM    a month's price in paise (default 249900, 999900)
    AGENTCOLLAB_OVERAGE_PER_MTOK   paise per million tokens beyond a plan's (default 62500)
    AGENTCOLLAB_BILLING_NAME, AGENTCOLLAB_BILLING_ADDRESS, AGENTCOLLAB_GSTIN   on invoices
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from typing import Any

import httpx

log = logging.getLogger(__name__)

MAX_DEBIT = 1_500_000       # paise: the most a UPI AutoPay mandate may debit in one cycle (₹15,000)
GRACE_DAYS = 7
RENEW_DAYS = 5              # a prepaid plan's owner is told this many days before it ends
TERMS = (1, 3, 12)          # months a prepaid plan may be bought for
MONTH = 30 * 86400
GST_RATE = 0.18             # prices include it
BASES = {"sandbox": ("https://api-preprod.phonepe.com/apis/pg-sandbox",
                     "https://api-preprod.phonepe.com/apis/pg-sandbox"),
         "production": ("https://api.phonepe.com/apis/pg", "https://api.phonepe.com/apis/identity-manager")}

SCHEMA = """
create table if not exists billing (
    slug text primary key,
    plan text not null,
    state text not null,
    subscription_id text not null,
    setup_order_id text not null,
    max_amount integer not null,
    paid_through text not null default '',
    failed_since real,
    ends_at text not null default '',
    kind text not null default 'autopay',       -- autopay or prepaid
    months integer not null default 1,           -- prepaid: what the pending payment buys
    paid_until real,                             -- prepaid: when the paid time runs out
    updated_at real not null
);
create table if not exists charges (
    order_id text primary key,
    slug text not null,
    month text not null,
    plan text not null,
    plan_amount integer not null,
    overage_amount integer not null,
    overage_tokens integer not null,
    amount integer not null,
    state text not null,
    created_at real not null,
    updated_at real not null
);
"""


# What model tokens buy, roughly: (work, its short plural, low, high). Agents re-read the code and documents they
# work on, so most tokens are input; the range is wide because a large repository, a stronger model or more review
# rounds take more.
WORK = (
    ("A consulting answer, a BRD or a design document", "documents", 50_000, 150_000),
    ("A deck of 10 to 15 slides", "decks", 100_000, 200_000),
    ("A launch simulation", "simulations", 300_000, 800_000),
    ("One feature or bug fix in an existing Next.js app, reviewed", "features", 200_000, 500_000),
    ("A small Next.js app from scratch: a few pages, sign-in, a form, CI", "small apps", 2_000_000, 5_000_000),
)


def tokens_word(n: int) -> str:
    return f"{n / 1_000_000:g}M" if n >= 1_000_000 else f"{n // 1000}K"


def _share(x: float) -> str:
    return ("a fifth" if x < .25 else "a quarter" if x < .3 else "a third" if x < .4 else "half" if x < .6
            else "most" if x < .9 else "all")


def how_many(tokens: int, low: int, high: int, one: str, many: str) -> str:
    """'5 to 10 decks', 'up to 1 feature', 'a fifth to half of a small app': how much of a kind of work fits."""
    least, most = tokens // high, tokens // low
    if least >= 1:
        return f"{least} to {most} {many}" if most > least else f"about {least} {one if least == 1 else many}"
    if most >= 1:
        return f"up to {most} {one if most == 1 else many}"
    lo, hi = _share(tokens / high), _share(tokens / low)
    return f"{lo} to {hi} of a {one}" if lo != hi else f"{lo} of a {one}"


def buys(tokens: int) -> str:
    """A plan's tokens, in work: '15 to 30 decks, 6 to 15 features, up to 1 small app'."""
    return ", ".join(how_many(tokens, low, high, plural[:-1], plural) for _, plural, low, high in WORK
                     if plural in ("decks", "features", "small apps"))


def guide_rows() -> list[tuple[str, str, str]]:
    """The billing page's table: (work, tokens it takes, how many fit in a million)."""
    return [(what, f"{tokens_word(low)} to {tokens_word(high)}",
             how_many(1_000_000, low, high, plural[:-1], plural)) for what, plural, low, high in WORK]


class PaymentError(RuntimeError):
    pass


def month_of(at: float | None = None) -> str:
    return time.strftime("%Y-%m", time.gmtime(at or time.time()))


def day_of(at: float) -> str:
    return time.strftime("%d %b %Y", time.gmtime(at))


def previous_month(month: str) -> str:
    y, m = (int(x) for x in month.split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def rupees(paise: int, short: bool = False) -> str:
    """₹2,499.00; `short`, for prices on a page rather than an invoice: ₹2,499 when there are no paise."""
    if short and paise % 100 == 0:
        return f"₹{paise // 100:,}"
    return f"₹{paise / 100:,.2f}"


class PhonePe:
    """The few calls of PhonePe PG's AutoPay that the platform makes."""

    def __init__(self, client_id: str, client_secret: str, client_version: str = "1", env: str = "sandbox",
                 transport: httpx.BaseTransport | None = None):
        self.client_id, self.client_secret, self.client_version = client_id, client_secret, client_version
        self.env = env if env in BASES else "sandbox"
        self.api, self.auth = BASES[self.env]
        self.transport = transport
        self._token: tuple[str, float] = ("", 0.0)

    @classmethod
    def from_env(cls, env, transport=None) -> PhonePe | None:
        if not (env.get("PHONEPE_CLIENT_ID") and env.get("PHONEPE_CLIENT_SECRET")):
            return None
        return cls(env["PHONEPE_CLIENT_ID"], env["PHONEPE_CLIENT_SECRET"], env.get("PHONEPE_CLIENT_VERSION", "1"),
                   (env.get("PHONEPE_ENV") or "sandbox").lower(), transport)

    def _http(self) -> httpx.Client:
        return httpx.Client(timeout=20, transport=self.transport)

    def token(self) -> str:
        tok, exp = self._token
        if tok and exp - time.time() > 120:
            return tok
        with self._http() as c:
            r = c.post(f"{self.auth}/v1/oauth/token", data={
                "client_id": self.client_id, "client_version": self.client_version,
                "client_secret": self.client_secret, "grant_type": "client_credentials"})
        if r.status_code >= 400 or not r.json().get("access_token"):
            raise PaymentError(f"PhonePe refused the platform's credentials ({r.status_code})")
        data = r.json()
        self._token = (data["access_token"], float(data.get("expires_at") or time.time() + 600))
        return self._token[0]

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        with self._http() as c:
            r = c.request(method, f"{self.api}{path}", json=body,
                          headers={"Authorization": f"O-Bearer {self.token()}", "Content-Type": "application/json"})
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400:
            raise PaymentError(f"PhonePe {r.status_code}: {data.get('message') or data.get('code') or r.text[:200]}")
        return data

    def setup(self, order_id: str, subscription_id: str, first: int, max_amount: int, redirect: str) -> str:
        """A monthly mandate whose setup pays `first`; returns PhonePe's page for the customer."""
        got = self._call("POST", "/checkout/v2/pay", {
            "merchantOrderId": order_id, "amount": first, "expireAfter": 1200,
            "paymentFlow": {"type": "SUBSCRIPTION_CHECKOUT_SETUP", "merchantUrls": {"redirectUrl": redirect},
                            "subscriptionDetails": {"subscriptionType": "RECURRING",
                                                    "merchantSubscriptionId": subscription_id,
                                                    "authWorkflowType": "TRANSACTION", "amountType": "VARIABLE",
                                                    "maxAmount": max_amount, "frequency": "MONTHLY"}}})
        if not got.get("redirectUrl"):
            raise PaymentError("PhonePe gave no page to set up the payment on")
        return got["redirectUrl"]

    def pay(self, order_id: str, amount: int, redirect: str) -> str:
        """A one-time payment of `amount`; returns PhonePe's page for the customer."""
        got = self._call("POST", "/checkout/v2/pay", {
            "merchantOrderId": order_id, "amount": amount, "expireAfter": 1200,
            "paymentFlow": {"type": "PG_CHECKOUT", "message": "Vajra plan",
                            "merchantUrls": {"redirectUrl": redirect}}})
        if not got.get("redirectUrl"):
            raise PaymentError("PhonePe gave no page to pay on")
        return got["redirectUrl"]

    def paid(self, order_id: str) -> dict:
        return self._call("GET", f"/checkout/v2/order/{order_id}/status?details=false")

    def order(self, order_id: str) -> dict:
        return self._call("GET", f"/subscriptions/v2/order/{order_id}/status?details=true")

    def notify(self, order_id: str, subscription_id: str, amount: int) -> dict:
        """Tell the customer of a debit; PhonePe debits by itself a day later (and retries one that fails)."""
        return self._call("POST", "/subscriptions/v2/notify", {
            "merchantOrderId": order_id, "amount": amount,
            "paymentFlow": {"type": "SUBSCRIPTION_REDEMPTION", "merchantSubscriptionId": subscription_id,
                            "redemptionRetryStrategy": "STANDARD", "autoDebit": True}})

    def cancel(self, subscription_id: str) -> None:
        self._call("POST", f"/subscriptions/v2/{subscription_id}/cancel")


class Billing:
    """Plans, mandates and monthly charges, in the platform's database."""

    def __init__(self, db, phonepe: PhonePe | None, plans: dict, env, used):
        self.db, self.phonepe, self.plans = db, phonepe, plans
        self.db.init_schema(SCHEMA)
        have = self.db.columns("billing")
        for name, definition in (("kind", "text not null default 'autopay'"), ("months", "integer not null default 1"),
                                 ("paid_until", "real")):
            if name not in have:
                self.db.add_column("billing", name, definition)
        self.autopay = str(env.get("PHONEPE_AUTOPAY", "")).lower() in ("on", "1", "true", "yes")
        self.contact = env.get("AGENTCOLLAB_CONTACT", "") or "the platform's owner"
        self.used = used                                     # (slug, month) -> tokens used through the gateway
        self.prices = {"free": 0, "pro": int(env.get("AGENTCOLLAB_PRICE_PRO") or 249_900),
                       "team": int(env.get("AGENTCOLLAB_PRICE_TEAM") or 999_900)}
        self.rate = int(env.get("AGENTCOLLAB_OVERAGE_PER_MTOK") or 62_500)
        self.hook = (env.get("PHONEPE_WEBHOOK_USER", ""), env.get("PHONEPE_WEBHOOK_PASSWORD", ""))
        self.seller = {"name": env.get("AGENTCOLLAB_BILLING_NAME", ""),
                       "address": env.get("AGENTCOLLAB_BILLING_ADDRESS", ""), "gstin": env.get("AGENTCOLLAB_GSTIN", "")}

    @property
    def on(self) -> bool:
        return self.phonepe is not None

    # ---------- what a plan costs, and how far past it a workspace may go ----------
    def overage(self, plan: str, tokens: int) -> tuple[int, int]:
        """(the extra tokens, their price in paise). Extra tokens are those used past the plan's five-hour or weekly
        limits: what the plan includes is never billed again."""
        del plan
        extra = max(0, tokens)
        return extra, -(-extra * self.rate // 1_000_000)

    def limits(self, slug: str, plan: str, used_extra: int = 0) -> dict:
        """What a workspace may use: its plan's tokens in any five hours and any seven days and, on a paid plan with
        a live AutoPay mandate, extra usage past them, as far as the mandate's monthly cap leaves room for."""
        lim = self.plans.get(plan, {})
        out = {"window": lim.get("window"), "week": lim.get("week"), "extra": False}
        b = self.get(slug)
        if plan != "free" and b and b["state"] in ("active", "cancelling"):
            room = b["max_amount"] - self.prices.get(plan, 0)
            out["extra"] = self.overage(plan, used_extra)[1] < room
        return out

    # ---------- records ----------
    def get(self, slug: str) -> dict | None:
        rows = self.db.query("select * from billing where slug=?", (slug,))
        return rows[0] if rows else None

    def charges(self, slug: str) -> list[dict]:
        return self.db.query("select * from charges where slug=? order by created_at desc", (slug,))

    def charge(self, order_id: str) -> dict | None:
        rows = self.db.query("select * from charges where order_id=?", (order_id,))
        return rows[0] if rows else None

    def _save(self, slug: str, **kw) -> None:
        b = self.get(slug)
        kw["updated_at"] = time.time()
        if b:
            sets = ", ".join(f"{k}=?" for k in kw)
            self.db.execute(f"update billing set {sets} where slug=?", (*kw.values(), slug))  # noqa: S608 # nosec B608
        else:
            cols = ", ".join(kw)
            self.db.execute(f"insert into billing(slug, {cols}) values(?{', ?' * len(kw)})",  # noqa: S608 # nosec B608
                            (slug, *kw.values()))

    def _record(self, order_id: str, slug: str, month: str, plan: str, plan_amount: int, tokens: int,
                over: int, state: str) -> None:
        now = time.time()
        self.db.execute("insert into charges(order_id, slug, month, plan, plan_amount, overage_amount, "
                        "overage_tokens, amount, state, created_at, updated_at) values(?,?,?,?,?,?,?,?,?,?,?)",
                        (order_id, slug, month, plan, plan_amount, over, tokens, plan_amount + over, state, now, now))

    def _charge_state(self, order_id: str, state: str) -> None:
        self.db.execute("update charges set state=?, updated_at=? where order_id=?", (state, time.time(), order_id))

    # ---------- the customer's side ----------
    def start(self, slug: str, plan: str, back: str, months: int = 1) -> str:
        """Begin a paid plan: prepaid months, or a mandate whose setup pays this month. Returns PhonePe's page."""
        if not self.on:
            raise PaymentError("payments are not set up on this platform yet")
        price = self.prices.get(plan)
        if plan == "free" or not price:
            raise PaymentError("choose pro or team")
        b = self.get(slug)
        stamp = f"{int(time.time())}{secrets.token_hex(2)}"
        if not self.autopay:
            if months not in TERMS:
                raise PaymentError("choose 1, 3 or 12 months")
            if b and b["kind"] == "autopay" and b["state"] in ("active", "past_due"):
                raise PaymentError("this workspace pays by AutoPay: cancel that first")
            order_id = f"vp-{slug}-{stamp}"[:63]
            amount = price * months
            url = self._phonepe(lambda: self.phonepe.pay(order_id, amount, f"{back}?order={order_id}"))
            keep = b["state"] in ("active", "cancelling") and b["kind"] == "prepaid" if b else False
            self._save(slug, **({} if keep else {"plan": plan, "state": "pending"}), kind="prepaid", months=months,
                       subscription_id="", setup_order_id=order_id, max_amount=0, failed_since=None, ends_at="",
                       **({} if b and b["paid_until"] else {"paid_until": None}))
            self._record(order_id, slug, f"{months} month{'s' * (months > 1)}", plan, amount, 0, 0, "pending")
            return url
        if b and b["state"] in ("active", "cancelling") and b["plan"] == plan:
            raise PaymentError(f"this workspace is already on {plan}")
        order_id, sub_id = f"vs-{slug}-{stamp}"[:63], f"vsub-{slug}-{stamp}"[:63]
        url = self._phonepe(lambda: self.phonepe.setup(order_id, sub_id, price, MAX_DEBIT, f"{back}?order={order_id}"))
        self._save(slug, plan=plan, state="pending", kind="autopay", subscription_id=sub_id, setup_order_id=order_id,
                   max_amount=MAX_DEBIT, failed_since=None, ends_at="")
        self._record(order_id, slug, month_of(), plan, price, 0, 0, "pending")
        return url

    def _phonepe(self, call):
        """A call to PhonePe that starts a payment; what it refuses, said so the customer can act on it."""
        try:
            return call()
        except (PaymentError, httpx.HTTPError) as e:
            log.warning("PhonePe would not start a payment: %s", e)
            raise PaymentError("PhonePe could not start the payment, and nothing was charged. Try again in a few "
                               f"minutes; if it keeps happening, write to {self.contact}.") from e

    def settle_setup(self, slug: str) -> str:
        """Ask PhonePe how the setup went (the customer is back, or a webhook was missed). Returns its state."""
        b = self.get(slug)
        waiting = b is not None and (b["state"] == "pending" or (
            b["kind"] == "prepaid" and (self.charge(b["setup_order_id"]) or {}).get("state") == "pending"))
        if not waiting:
            return b["state"] if b else "none"
        ask = self.phonepe.paid if b["kind"] == "prepaid" else self.phonepe.order
        state = (ask(b["setup_order_id"]).get("state") or "").upper()
        return self._setup_finished(b, state)

    def _setup_finished(self, b: dict, state: str) -> str:
        if b["kind"] == "prepaid":
            return self._prepaid_finished(b, state)
        if state == "COMPLETED":
            self._charge_state(b["setup_order_id"], "paid")
            self._save(b["slug"], state="active", paid_through=month_of(), failed_since=None)
            return "active"
        if state == "FAILED":
            self._charge_state(b["setup_order_id"], "failed")
            self._save(b["slug"], state="failed")
            return "failed"
        return "pending"

    def _prepaid_finished(self, b: dict, state: str) -> str:
        c = self.charge(b["setup_order_id"])
        if state == "COMPLETED" and c and c["state"] == "pending":
            now = time.time()
            same = b["state"] in ("active", "cancelling") and b["plan"] == c["plan"]
            start = max(now, b["paid_until"] or 0) if same else now
            months = max(1, c["plan_amount"] // max(self.prices.get(c["plan"]) or 1, 1))
            until = start + months * MONTH
            self._charge_state(c["order_id"], "paid")
            self.db.execute("update charges set month=? where order_id=?",
                            (f"{day_of(start)} to {day_of(until)}", c["order_id"]))
            self._save(b["slug"], plan=c["plan"], state="active", paid_until=until, paid_through=month_of(until),
                       failed_since=None)
            return "active"
        if state == "FAILED" and c and c["state"] == "pending":
            self._charge_state(c["order_id"], "failed")
            if b["state"] == "pending":
                self._save(b["slug"], state="failed")
            return "failed"
        return "pending" if b["state"] == "pending" or (c and c["state"] == "pending") else b["state"]

    def ending(self, now: float | None = None) -> list[dict]:
        """Prepaid plans that run out within RENEW_DAYS, for their owners to be told."""
        now = now or time.time()
        return self.db.query("select * from billing where kind='prepaid' and state in ('active', 'cancelling') and "
                             "paid_until is not null and paid_until>? and paid_until<?",
                             (now, now + RENEW_DAYS * 86400))

    def cancel(self, slug: str) -> None:
        """Stop the mandate; the plan stays until the end of the month already paid."""
        b = self.get(slug)
        if not b or b["state"] not in ("active", "pending"):
            raise PaymentError("there is no paid plan to cancel")
        if b["kind"] == "prepaid":
            raise PaymentError("a prepaid plan does not renew by itself: it simply ends when the paid time runs out")
        if self.on:
            try:
                self.phonepe.cancel(b["subscription_id"])
            except PaymentError:
                pass                    # already gone on PhonePe's side: it is cancelled either way
        self._save(slug, state="cancelling", ends_at=b["paid_through"] or month_of())

    # ---------- PhonePe's side ----------
    def webhook_ok(self, authorization: str) -> bool:
        user, password = self.hook
        if not user or not password:
            return False
        expected = hashlib.sha256(f"{user}:{password}".encode()).hexdigest()
        return hmac.compare_digest(expected, (authorization or "").strip().lower().removeprefix("sha256 ").strip())

    def event(self, event: dict) -> str | None:
        """Apply one webhook event. Returns the slug it was about, if any."""
        kind = str(event.get("event") or event.get("type") or "")
        p: dict[str, Any] = event.get("payload") or {}
        order_id = str(p.get("merchantOrderId") or "")
        sub_id = str(p.get("merchantSubscriptionId") or (p.get("paymentFlow") or {}).get("merchantSubscriptionId")
                     or "")
        if kind.startswith("checkout.order."):
            rows = self.db.query("select * from billing where setup_order_id=?", (order_id,))
            if rows and (rows[0]["state"] == "pending" or rows[0]["kind"] == "prepaid"):
                self._setup_finished(rows[0], "COMPLETED" if kind.endswith("completed") else "FAILED")
            return rows[0]["slug"] if rows else None
        if kind.startswith("subscription.redemption.order."):
            c = self.charge(order_id)
            if not c:
                return None
            if kind.endswith("completed"):
                self._charge_state(order_id, "paid")
                self._save(c["slug"], paid_through=c["month"], failed_since=None,
                           **({"state": "active"} if self.get(c["slug"])["state"] == "past_due" else {}))
            else:
                self._charge_state(order_id, "failed")
                b = self.get(c["slug"])
                if b and b["state"] == "active":
                    self._save(c["slug"], state="past_due", failed_since=time.time())
            return c["slug"]
        if kind in ("subscription.cancelled", "subscription.revoked"):
            rows = self.db.query("select * from billing where subscription_id=?", (sub_id,))
            if rows and rows[0]["state"] in ("active", "past_due", "pending"):
                self._save(rows[0]["slug"], state="cancelling", ends_at=rows[0]["paid_through"] or month_of())
            return rows[0]["slug"] if rows else None
        return None

    # ---------- once an hour ----------
    def tick(self, now: float | None = None) -> list[tuple[str, str]]:
        """Bill each paid workspace once a month, and end what has run out. Returns (slug, new plan) for each
        workspace whose plan changed, for the platform to apply."""
        now = now or time.time()
        this = month_of(now)
        changed = []
        for b in self.db.query("select * from billing"):
            slug, plan = b["slug"], b["plan"]
            if b["kind"] == "prepaid":
                if b["state"] in ("active", "cancelling") and b["paid_until"] and b["paid_until"] <= now:
                    self._save(slug, state="ended")
                    changed.append((slug, "free"))
                continue
            if b["state"] == "cancelling" and b["ends_at"] and b["ends_at"] < this:
                self._save(slug, state="ended")
                changed.append((slug, "free"))
            elif b["state"] == "past_due" and b["failed_since"] and now - b["failed_since"] > GRACE_DAYS * 86400:
                if self.on:
                    try:
                        self.phonepe.cancel(b["subscription_id"])
                    except PaymentError:
                        pass
                self._save(slug, state="ended")
                changed.append((slug, "free"))
            elif b["state"] == "active" and b["paid_through"] and b["paid_through"] < this and self.on:
                if any(c["month"] == this and c["state"] in ("notified", "paid") for c in self.charges(slug)):
                    continue
                tokens, over = self.overage(plan, int(self.used(slug, previous_month(this))))
                amount = min(self.prices[plan] + over, b["max_amount"])
                order_id = f"vr-{slug}-{this}-{int(now) % 100000}"[:63]
                try:
                    self.phonepe.notify(order_id, b["subscription_id"], amount)
                except PaymentError:
                    continue                                  # tried again in an hour
                self._record(order_id, slug, this, plan, self.prices[plan], tokens, amount - self.prices[plan],
                             "notified")
        return changed

    def invoice(self, c: dict, customer: dict) -> dict:
        """What an invoice of a paid charge says: prices include GST at 18%."""
        base = round(c["amount"] / (1 + GST_RATE))
        return {"number": c["order_id"], "date": time.strftime("%Y-%m-%d", time.gmtime(c["updated_at"])),
                "month": c["month"], "plan": c["plan"], "seller": self.seller, "customer": customer,
                "lines": [(f"{c['plan'].title()} plan, {c['month']}", c["plan_amount"])]
                + ([(f"Model tokens beyond the plan, {c['overage_tokens']:,} tokens", c["overage_amount"])]
                   if c["overage_amount"] else []),
                "taxable": base, "gst": c["amount"] - base, "total": c["amount"]}
