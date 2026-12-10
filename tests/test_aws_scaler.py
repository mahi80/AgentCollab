"""deploy/aws-runners: the scaler's decisions (no AWS in them)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "scaler", Path(__file__).parent.parent / "deploy" / "aws-runners" / "lambda" / "scaler.py")
scaler = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scaler)

NOW = 1_000_000.0
LIMITS = dict(min_size=0, max_size=3, per_vm=3, idle_minutes=10, boot_minutes=15)


def vm(i, age_min=30, idle_since=None, state="InService"):
    return {"id": i, "launched": NOW - age_min * 60, "idle_since": idle_since, "state": state}


def runner(online=True, busy=0):
    return {"online": online, "busy": busy, "last_seen": NOW}


def test_nothing_wanted_nothing_runs():
    assert scaler.plan({"wanted": 0, "waiting": 0, "runners": {}}, [], 0, NOW, **LIMITS) == \
        {"desired": 0, "terminate": [], "replace": [], "idle": {}, "retire": []}


def test_waiting_agents_start_vms_up_to_the_limit():
    p = scaler.plan({"waiting": 4, "runners": {}}, [], 0, NOW, **LIMITS)
    assert p["desired"] == 2                                      # 4 agents, 3 a VM
    p = scaler.plan({"waiting": 20, "runners": {}}, [], 0, NOW, **LIMITS)
    assert p["desired"] == 3                                      # never past the limit


def test_a_booting_vm_counts_as_capacity_on_its_way():
    p = scaler.plan({"waiting": 2, "runners": {}}, [vm("i-1", age_min=2, state="Pending")], 1, NOW, **LIMITS)
    assert p["desired"] == 1 and not p["terminate"] and not p["replace"]


def test_a_busy_vm_is_never_shut_down():
    d = {"waiting": 0, "runners": {"hosted-aws-i-1": runner(busy=2)}}
    p = scaler.plan(d, [vm("i-1", idle_since=NOW - 3600)], 1, NOW, **LIMITS)
    assert p["terminate"] == [] and p["idle"] == {"i-1": None}      # its idle count starts over


def test_an_idle_vm_goes_after_the_idle_minutes_down_to_zero():
    d = {"waiting": 0, "runners": {"hosted-aws-i-1": runner(), "hosted-aws-i-2": runner()}}
    first = scaler.plan(d, [vm("i-1"), vm("i-2")], 2, NOW, **LIMITS)
    assert first["idle"] == {"i-1": NOW, "i-2": NOW} and not first["terminate"]
    p = scaler.plan(d, [vm("i-1", idle_since=NOW - 5 * 60), vm("i-2", idle_since=NOW - 11 * 60)], 2, NOW, **LIMITS)
    assert p["terminate"] == ["i-2"] and p["desired"] == 1
    p = scaler.plan(d, [vm("i-1", idle_since=NOW - 11 * 60)], 1, NOW, **LIMITS)
    assert p["terminate"] == ["i-1"] and p["desired"] == 0


def test_min_size_keeps_a_warm_vm():
    d = {"waiting": 0, "runners": {"hosted-aws-i-1": runner()}}
    p = scaler.plan(d, [vm("i-1", idle_since=NOW - 3600)], 1, NOW, **{**LIMITS, "min_size": 1})
    assert p["terminate"] == [] and p["desired"] == 1


def test_no_idle_vm_is_shut_down_while_agents_wait():
    d = {"waiting": 1, "runners": {"hosted-aws-i-1": runner()}}
    p = scaler.plan(d, [vm("i-1", idle_since=NOW - 3600)], 1, NOW, **LIMITS)
    assert p["terminate"] == []


def test_a_vm_that_never_reported_is_replaced_or_ended():
    stuck = [vm("i-9", age_min=20)]
    assert scaler.plan({"waiting": 2, "runners": {}}, stuck, 1, NOW, **LIMITS)["replace"] == ["i-9"]
    p = scaler.plan({"waiting": 0, "runners": {}}, stuck, 1, NOW, **LIMITS)
    assert p["terminate"] == ["i-9"] and p["desired"] == 0


def test_runners_whose_vm_is_gone_are_retired_but_not_others():
    d = {"waiting": 0, "runners": {"hosted-aws-i-old": runner(online=False), "hosted-aws-i-up": runner(online=True),
                                   "hosted-laptop2": runner(online=False)}}
    p = scaler.plan(d, [], 0, NOW, **LIMITS)
    assert p["retire"] == ["hosted-aws-i-old"]                 # still reporting: later; a laptop runner: never
