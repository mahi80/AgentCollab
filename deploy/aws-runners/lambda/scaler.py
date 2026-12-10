"""Scales the Vajra runner VMs (an EC2 Auto Scaling Group) to the agents the platform's hubs want running.

Every minute: ask the platform (GET /runner/demand, with the runner key) how many agents wait for a place on a
runner and how many each runner runs, then
  * add VMs when agents wait and the VMs on their way cannot take them (up to MAX_SIZE),
  * shut down a VM that has run nothing for IDLE_MINUTES, never one that runs an agent (down to MIN_SIZE),
  * replace a VM that never reported within BOOT_MINUTES of starting,
  * tell the platform about runners whose VM is gone (POST /runner/retire), so their agents are placed again.

The Group's instances are protected from scale-in, so AWS itself never picks a busy VM: only this function ends
VMs, one by one, by id. `plan()` decides and has no AWS in it; `handler()` reads, calls plan, and acts.
"""
from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.request

PREFIX = "hosted-aws-"          # a runner VM's name on the platform: hosted-aws-<instance id>
IDLE_TAG = "vajra:idle-since"


def plan(demand: dict, instances: list[dict], desired: int, now: float, *, min_size: int, max_size: int,
         per_vm: int, idle_minutes: float, boot_minutes: float) -> dict:
    """What to do this minute.

    demand: the platform's answer {wanted, waiting, runners: {name: {online, busy, last_seen}}}.
    instances: the Group's VMs [{id, launched (epoch s), idle_since (epoch s or None), state}].
    Returns {desired, terminate: [ids], replace: [ids], idle: {id: since|None}, retire: [names]}.
    """
    runners = demand.get("runners") or {}
    waiting = int(demand.get("waiting") or 0)
    live = [i for i in instances if i["state"] in ("Pending", "InService")]
    out = {"desired": desired, "terminate": [], "replace": [], "idle": {}, "retire": []}

    def report(i: dict) -> dict:
        return runners.get(PREFIX + i["id"]) or {}

    # VMs that have not reported yet: still booting (capacity on its way) or broken (replaced)
    booting = [i for i in live if not report(i).get("online") and now - i["launched"] < boot_minutes * 60]
    broken = [i for i in live if not report(i).get("online") and now - i["launched"] >= boot_minutes * 60
              and not report(i).get("busy")]

    # up: what waits and what the booting VMs will not take
    need = math.ceil(waiting / max(per_vm, 1)) - len(booting)
    count = max(desired, len(live))
    if need > 0 and count < max_size:
        count = min(max_size, count + need)
        out["desired"] = count

    # a VM that never came up: a new one in its place if work waits, else just gone
    for i in broken:
        (out["replace"] if waiting else out["terminate"]).append(i["id"])

    # down: only a VM that runs nothing, after it has run nothing for a while, and only while nothing waits
    left = count - len(out["terminate"])
    for i in sorted(live, key=lambda i: i["launched"]):
        if i in broken or i in booting:
            continue
        r = report(i)
        if r.get("busy") or not r.get("online"):
            if i.get("idle_since") is not None:
                out["idle"][i["id"]] = None             # busy again (or not reporting): the count starts over
            continue
        since = i.get("idle_since")
        if since is None:
            out["idle"][i["id"]] = now
            continue
        if not waiting and left > min_size and now - since >= idle_minutes * 60:
            out["terminate"].append(i["id"])
            left -= 1
    if out["terminate"]:
        out["desired"] = max(min_size, min(out["desired"], count) - len(out["terminate"]))

    # runners whose VM is no more: the platform forgets them once they stop reporting
    ids = {i["id"] for i in live}
    out["retire"] = sorted(n for n, r in runners.items()
                           if n.startswith(PREFIX) and n[len(PREFIX):] not in ids and not r.get("online"))
    return out


# ----- AWS and the platform -----
_key = None


def _runner_key(ssm) -> str:
    global _key
    if _key is None:
        _key = ssm.get_parameter(Name=os.environ["RUNNER_KEY_PARAMETER"], WithDecryption=True)["Parameter"]["Value"]
    return _key


def _platform(path: str, key: str, body: dict | None = None) -> tuple[int, dict]:
    url = os.environ["PLATFORM_URL"].rstrip("/") + path
    if not url.startswith("https://"):
        raise ValueError("PLATFORM_URL must be https")
    req = urllib.request.Request(url, method="POST" if body is not None else "GET",  # noqa: S310  https only
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "User-Agent": "vajra-runner-scaler"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:      # noqa: S310  the platform's own https URL
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}


def handler(event=None, context=None):
    import boto3  # in the Lambda runtime; not needed to test plan()
    asg_name = os.environ["ASG_NAME"]
    auto, ec2, ssm = boto3.client("autoscaling"), boto3.client("ec2"), boto3.client("ssm")
    key = _runner_key(ssm)
    status, demand = _platform("/runner/demand", key)
    if status != 200:
        print(json.dumps({"error": f"/runner/demand answered {status}"}))
        return {"ok": False}

    group = auto.describe_auto_scaling_groups(AutoScalingGroupNames=[asg_name])["AutoScalingGroups"][0]
    ids = [i["InstanceId"] for i in group["Instances"]]
    tags, launched = {}, {}
    if ids:
        for res in ec2.describe_instances(InstanceIds=ids)["Reservations"]:
            for inst in res["Instances"]:
                launched[inst["InstanceId"]] = inst["LaunchTime"].timestamp()
                tags[inst["InstanceId"]] = {t["Key"]: t["Value"] for t in inst.get("Tags", [])}
    instances = [{"id": i["InstanceId"], "state": i["LifecycleState"],
                  "launched": launched.get(i["InstanceId"], time.time()),
                  "idle_since": float(tags.get(i["InstanceId"], {}).get(IDLE_TAG) or 0) or None}
                 for i in group["Instances"]]
    p = plan(demand, instances, group["DesiredCapacity"], time.time(),
             min_size=int(os.environ.get("MIN_SIZE", 0)), max_size=int(os.environ.get("MAX_SIZE", 3)),
             per_vm=int(os.environ.get("AGENTS_PER_VM", 3)), idle_minutes=float(os.environ.get("IDLE_MINUTES", 10)),
             boot_minutes=float(os.environ.get("BOOT_MINUTES", 15)))

    for iid, since in p["idle"].items():
        if since is None:
            ec2.delete_tags(Resources=[iid], Tags=[{"Key": IDLE_TAG}])
        else:
            ec2.create_tags(Resources=[iid], Tags=[{"Key": IDLE_TAG, "Value": str(int(since))}])
    for iid in p["terminate"]:
        auto.terminate_instance_in_auto_scaling_group(InstanceId=iid, ShouldDecrementDesiredCapacity=True)
    for iid in p["replace"]:
        auto.terminate_instance_in_auto_scaling_group(InstanceId=iid, ShouldDecrementDesiredCapacity=False)
    if not p["terminate"] and p["desired"] != group["DesiredCapacity"]:
        auto.set_desired_capacity(AutoScalingGroupName=asg_name, DesiredCapacity=p["desired"], HonorCooldown=False)
    retired = [n for n in p["retire"] if _platform("/runner/retire", key, {"name": n})[0] == 200]

    print(json.dumps({"wanted": demand.get("wanted"), "waiting": demand.get("waiting"),
                      "vms": len(instances), "desired": p["desired"], "terminated": p["terminate"],
                      "replaced": p["replace"], "retired": retired}))
    return {"ok": True, **p, "retired": retired}
