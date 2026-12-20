"""Paid plans through PhonePe's UPI AutoPay: upgrade, the monthly charge with token overage, failures, cancelling."""
import hashlib
import json
import re
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from agentcollab import billing as bil
from agentcollab import platform as plat
from tests.test_platform import DOMAIN, KEY, FakeGoogle

HOOK = {"PHONEPE_WEBHOOK_USER": "vajra", "PHONEPE_WEBHOOK_PASSWORD": "hook-secret", "PHONEPE_AUTOPAY": "on"}
AUTH = hashlib.sha256(b"vajra:hook-secret").hexdigest()


class FakePhonePe:
    def __init__(self):
        self.calls, self.orders = [], {}

    def __call__(self, request: httpx.Request):
        path = request.url.path.split("/pg-sandbox", 1)[-1]
        self.calls.append((request.method, path, request))
        if path == "/v1/oauth/token":
            assert b"grant_type=client_credentials" in request.content
            return httpx.Response(200, json={"access_token": "tok", "expires_at": time.time() + 3600,
                                             "token_type": "O-Bearer"})
        assert request.headers["authorization"] == "O-Bearer tok"
        body = json.loads(request.content or b"{}")
        if path == "/checkout/v2/pay":
            self.orders[body["merchantOrderId"]] = "PENDING"
            return httpx.Response(200, json={"orderId": "OMO1", "state": "PENDING",
                                             "redirectUrl": "https://mercury.phonepe.test/mandate/OMO1"})
        if path.endswith("/status"):
            oid = path.split("/")[-2]
            return httpx.Response(200, json={"orderId": "OMO1", "state": self.orders.get(oid, "PENDING")})
        if path == "/subscriptions/v2/notify":
            return httpx.Response(200, json={"orderId": "OMR1", "state": "NOTIFICATION_IN_PROGRESS"})
        if path.endswith("/cancel"):
            return httpx.Response(204)
        return httpx.Response(404, json={"message": "no"})

    def bodies(self, path):
        return [json.loads(r.content) for m, p, r in self.calls if p == path]


@pytest.fixture
def made(tmp_path):
    fake = FakePhonePe()
    pp = bil.PhonePe("cid", "csecret", "1", "sandbox", httpx.MockTransport(fake))
    google = FakeGoogle()
    p = plat.Platform(DOMAIN, str(tmp_path / "platform"), KEY, google=google, owners=["owner@example.com"],
                      files_root=tmp_path / "files", hub_options={"reap_interval": 3600}, phonepe=pp,
                      billing_env=HOOK)
    with TestClient(p, base_url=f"http://app.{DOMAIN}") as browser:
        def sign_in(email):
            google.next = email
            browser.cookies.clear()
            browser.get("/auth/start", follow_redirects=False)
            browser.get("/auth/google", params={"code": "c", "state": "s"})
        sign_in("mahi@example.com")
        token = re.search(r'name="csrf" value="(\w+)"', browser.get("/spaces").text).group(1)
        browser.post("/spaces", data={"name": "Acme", "slug": "acme", "csrf": token}, follow_redirects=False)
        yield p, browser, fake, sign_in


def csrf(browser):
    return re.search(r"name='csrf' value='(\w+)'", browser.get("/billing/acme").text).group(1)


def upgrade(browser, fake, plan="pro", finish="COMPLETED"):
    r = browser.post("/billing/acme/upgrade", data={"plan": plan, "csrf": csrf(browser)}, follow_redirects=False)
    assert r.headers["location"] == "https://mercury.phonepe.test/mandate/OMO1"
    order = fake.bodies("/checkout/v2/pay")[-1]["merchantOrderId"]
    fake.orders[order] = finish
    return browser.get("/billing/acme/back", params={"order": order}), order


def hook(browser, event, payload, auth=AUTH):
    return browser.post("/billing/phonepe/webhook", content=json.dumps({"event": event, "payload": payload}),
                        headers={"authorization": auth, "content-type": "application/json"})


def test_an_owner_upgrades_with_a_upi_mandate_and_the_plan_follows(made):
    p, browser, fake, sign_in = made
    page = browser.get("/billing/acme").text
    assert "Choose Pro" in page and "Choose Team" in page and "₹2,499 a month" in page and "₹2,499.00" not in page
    assert "What tokens get you" in page and "40 to 80 decks, 16 to 40 features, 1 to 4 small apps" in page
    assert "a fifth to half of a small app" in page
    r, order = upgrade(browser, fake)
    setup = fake.bodies("/checkout/v2/pay")[-1]
    assert setup["amount"] == 249_900 and setup["paymentFlow"]["type"] == "SUBSCRIPTION_CHECKOUT_SETUP"
    details = setup["paymentFlow"]["subscriptionDetails"]
    assert (details["amountType"], details["maxAmount"], details["frequency"]) == ("VARIABLE", 1_500_000, "MONTHLY")
    assert setup["paymentFlow"]["merchantUrls"]["redirectUrl"].endswith(f"/billing/acme/back?order={order}")
    assert "paid monthly by UPI AutoPay" in r.text and p.tenant("acme")["plan"] == "pro"
    assert p.billing.limits("acme", "pro") == {"window": 500_000, "week": 2_000_000, "extra": True}
    assert p.billing.limits("acme", "free") == {"window": 60_000, "week": 300_000, "extra": False}
    room = (1_500_000 - 249_900) * 1_000_000 // 62_500               # what the mandate's cap leaves for extra
    assert p.billing.limits("acme", "pro", room + 1_000_000)["extra"] is False
    paid = p.billing.charges("acme")[0]
    assert paid["state"] == "paid" and paid["amount"] == 249_900
    inv = browser.get(f"/billing/acme/invoice/{order}").text
    assert "Tax invoice" in inv and "₹2,117.80" in inv and "₹381.20" in inv and "₹2,499.00" in inv


def test_a_failed_setup_changes_nothing_and_strangers_see_no_billing(made):
    p, browser, fake, sign_in = made
    r, _ = upgrade(browser, fake, finish="FAILED")
    assert "did not go through" in r.text and p.tenant("acme")["plan"] == "free"
    sign_in("stranger@example.com")
    assert browser.get("/billing/acme", follow_redirects=False).headers["location"].endswith("/spaces")
    sign_in("owner@example.com")
    assert browser.get("/billing/acme").status_code == 200                 # a platform owner may look


def test_phonepes_webhook_is_checked_and_can_finish_a_setup(made):
    p, browser, fake, sign_in = made
    browser.post("/billing/acme/upgrade", data={"plan": "team", "csrf": csrf(browser)}, follow_redirects=False)
    order = fake.bodies("/checkout/v2/pay")[-1]["merchantOrderId"]
    assert hook(browser, "checkout.order.completed", {"merchantOrderId": order}, auth="wrong").status_code == 401
    assert p.tenant("acme")["plan"] == "free"
    assert hook(browser, "checkout.order.completed", {"merchantOrderId": order}).json()["ok"]
    assert p.tenant("acme")["plan"] == "team" and p.billing.get("acme")["state"] == "active"


def test_each_month_the_plan_and_last_months_overage_are_debited_once(made):
    p, browser, fake, sign_in = made
    upgrade(browser, fake)
    now = time.time()
    this = bil.month_of(now)
    nxt = time.mktime(time.strptime(this + "-28", "%Y-%m-%d")) + 5 * 86400   # a day in the next month
    p.gateway.db.execute("insert into spend(slug, at, tokens, extra) values(?,?,?,?)", ("acme", now, 2_000_000, 1))
    p.gateway.db.execute("insert into spend(slug, at, tokens, extra) values(?,?,?,?)", ("acme", now, 3_000_000, 0))
    browser.portal.call(p.tick, nxt)
    notify = fake.bodies("/subscriptions/v2/notify")
    assert len(notify) == 1
    assert notify[0]["amount"] == 249_900 + 125_000                # 2M tokens of extra usage, at ₹625 a million
    assert notify[0]["paymentFlow"]["autoDebit"] is True
    assert notify[0]["paymentFlow"]["type"] == "SUBSCRIPTION_REDEMPTION"
    browser.portal.call(p.tick, nxt + 3600)
    assert len(fake.bodies("/subscriptions/v2/notify")) == 1             # once a month
    order = notify[0]["merchantOrderId"]
    hook(browser, "subscription.redemption.order.completed", {"merchantOrderId": order})
    c = p.billing.charge(order)
    assert (c["state"], c["overage_tokens"], c["overage_amount"]) == ("paid", 2_000_000, 125_000)
    assert p.billing.get("acme")["paid_through"] == bil.month_of(nxt)
    assert "for tokens" in browser.get("/billing/acme").text


def test_a_debit_that_keeps_failing_ends_the_plan_after_the_grace(made):
    p, browser, fake, sign_in = made
    upgrade(browser, fake)
    nxt = time.mktime(time.strptime(bil.month_of() + "-28", "%Y-%m-%d")) + 5 * 86400
    browser.portal.call(p.tick, nxt)
    order = fake.bodies("/subscriptions/v2/notify")[0]["merchantOrderId"]
    hook(browser, "subscription.redemption.order.failed", {"merchantOrderId": order})
    assert p.billing.get("acme")["state"] == "past_due" and p.tenant("acme")["plan"] == "pro"
    assert "the last payment failed" in browser.get("/billing/acme").text
    browser.portal.call(p.tick, time.time() + 8 * 86400)
    assert p.billing.get("acme")["state"] == "ended" and p.tenant("acme")["plan"] == "free"
    assert any(path.endswith("/cancel") for _, path, _ in fake.calls)


def test_cancelling_keeps_the_month_already_paid(made):
    p, browser, fake, sign_in = made
    upgrade(browser, fake)
    browser.post("/billing/acme/cancel", data={"csrf": csrf(browser)})
    assert p.billing.get("acme")["state"] == "cancelling" and p.tenant("acme")["plan"] == "pro"
    assert any(path.endswith("/cancel") for _, path, _ in fake.calls)
    browser.portal.call(p.tick, time.time())
    assert p.tenant("acme")["plan"] == "pro"
    nxt = time.mktime(time.strptime(bil.month_of() + "-28", "%Y-%m-%d")) + 5 * 86400
    browser.portal.call(p.tick, nxt)
    assert p.tenant("acme")["plan"] == "free" and not fake.bodies("/subscriptions/v2/notify")


def test_a_mandate_revoked_in_the_upi_app_ends_at_the_month_paid(made):
    p, browser, fake, sign_in = made
    upgrade(browser, fake)
    sub = p.billing.get("acme")["subscription_id"]
    hook(browser, "subscription.revoked", {"merchantSubscriptionId": sub})
    assert p.billing.get("acme")["state"] == "cancelling"


def test_without_phonepe_the_page_says_so(tmp_path):
    p = plat.Platform(DOMAIN, str(tmp_path / "platform"), KEY, google=FakeGoogle(), files_root=tmp_path / "f")
    assert not p.billing.on
    with pytest.raises(bil.PaymentError, match="not set up"):
        p.billing.start("acme", "pro", "https://x")
    p.db.close()


def test_the_pricing_page_shows_plans_models_and_modes(made):
    p, browser, fake, sign_in = made
    page = browser.get("/pricing").text
    assert "Plans that refill" in page and "credits in any 5 hours" in page and "Qwen3 Coder" in page
    assert "Accurate" in page and "anthropic/claude-sonnet-5.5" in page
    assert "Nothing to install" in page and "own laptop" not in page
    assert "₹2,499" in page or "2,499" in page


# ---------- prepaid: when PhonePe has not enabled AutoPay for the merchant ----------

@pytest.fixture
def prepaid(tmp_path):
    fake = FakePhonePe()
    pp = bil.PhonePe("cid", "csecret", "1", "sandbox", httpx.MockTransport(fake))
    google = FakeGoogle()
    p = plat.Platform(DOMAIN, str(tmp_path / "platform"), KEY, google=google, owners=["owner@example.com"],
                      files_root=tmp_path / "files", hub_options={"reap_interval": 3600}, phonepe=pp,
                      billing_env={k: v for k, v in HOOK.items() if k != "PHONEPE_AUTOPAY"})
    with TestClient(p, base_url=f"http://app.{DOMAIN}") as browser:
        google.next = "mahi@example.com"
        browser.get("/auth/start", follow_redirects=False)
        browser.get("/auth/google", params={"code": "c", "state": "s"})
        token = re.search(r'name="csrf" value="(\w+)"', browser.get("/spaces").text).group(1)
        browser.post("/spaces", data={"name": "Acme", "slug": "acme", "csrf": token}, follow_redirects=False)
        yield p, browser, fake


def pay(browser, fake, months, plan="pro", finish="COMPLETED"):
    r = browser.post("/billing/acme/upgrade", data={"plan": plan, "months": months, "csrf": csrf(browser)},
                     follow_redirects=False)
    assert r.headers["location"] == "https://mercury.phonepe.test/mandate/OMO1"
    body = fake.bodies("/checkout/v2/pay")[-1]
    fake.orders[body["merchantOrderId"]] = finish
    return browser.get("/billing/acme/back", params={"order": body["merchantOrderId"]}), body


def test_prepaid_months_are_a_one_time_payment_that_runs_out_to_free(prepaid):
    p, browser, fake = prepaid
    page = browser.get("/billing/acme").text
    assert "3 months · ₹7,497" in page and "AutoPay" not in page.split("<h2>Credits")[0]
    _, body = pay(browser, fake, 3)
    assert body["amount"] == 249_900 * 3 and body["paymentFlow"]["type"] == "PG_CHECKOUT"
    assert "subscriptionDetails" not in body["paymentFlow"]
    b = p.billing.get("acme")
    assert (b["kind"], b["state"], p.tenant("acme")["plan"]) == ("prepaid", "active", "pro")
    assert abs(b["paid_until"] - (time.time() + 90 * 86400)) < 60
    assert p.billing.limits("acme", "pro")["extra"] is False        # no extra usage on a prepaid plan
    page = browser.get("/billing/acme").text
    assert "paid until" in page and "Add time" in page and "Cancel the paid plan" not in page
    paid = p.billing.charges("acme")[0]
    assert paid["state"] == "paid" and " to " in paid["month"]
    assert "Paid ahead" in browser.get(f"/billing/acme/invoice/{paid['order_id']}").text
    # more time is added on to what is left, and a failed payment changes nothing
    until = b["paid_until"]
    pay(browser, fake, 1)
    assert abs(p.billing.get("acme")["paid_until"] - (until + 30 * 86400)) < 5
    pay(browser, fake, 12, finish="FAILED")
    assert p.billing.get("acme")["state"] == "active"
    # told five days before it ends, once, and it ends on time
    sent = []
    p.mailer.smtp["host"], p.mailer.mail = "smtp.test", sent.append
    end = p.billing.get("acme")["paid_until"]
    assert p.remind_renewal(end - 3 * 86400) == ["acme"] and p.remind_renewal(end - 2 * 86400) == []
    assert "ends on" in sent[0]["Subject"]
    assert p.billing.tick(end + 1) == [("acme", "free")]


def test_a_refused_payment_says_what_to_do_not_phonepe_s_words(prepaid):
    p, browser, fake = prepaid
    real = fake.__call__

    def refuse(request):
        if request.url.path.endswith("/checkout/v2/pay"):
            return httpx.Response(401, json={"message": "Subscription not enabled for merchant: M1"})
        return real(request)
    p.billing.phonepe.transport = httpx.MockTransport(refuse)
    r = browser.post("/billing/acme/upgrade", data={"plan": "pro", "months": 1, "csrf": csrf(browser)})
    assert "nothing was charged" in r.text and "Subscription not enabled" not in r.text
    assert p.billing.get("acme") is None
