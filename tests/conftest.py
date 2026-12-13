"""In-memory fakes for AWS, so the whole control loop runs in CI with no account and no cost."""
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from plumb.settings import Deps, Settings  # noqa: E402


class FakeLedger:
    def __init__(self):
        self.incidents, self.open, self.locks, self.counts, self.exempts, self.meta = {}, {}, set(), {}, {}, {}
        self._n = 0

    def create(self, **f):
        self._n += 1
        iid = f"inc-{self._n}"
        now = int(time.time() * 1000)
        self.incidents[iid] = {"id": iid, "detected_at": now, "timeline": [], **f}
        return dict(self.incidents[iid])

    def get(self, iid):
        return dict(self.incidents[iid]) if iid in self.incidents else None

    def update(self, iid, **f):
        self.incidents[iid].update({k: v for k, v in f.items() if v is not None})

    def log(self, iid, stage, msg):
        self.incidents[iid]["timeline"].append({"stage": stage, "msg": msg})

    def open_for(self, k): return self.open.get(k)
    def set_open(self, k, iid): self.open[k] = iid
    def clear_open(self, k): self.open.pop(k, None)

    def acquire(self, k):
        if k in self.locks:
            return False
        self.locks.add(k)
        return True

    def release(self, k): self.locks.discard(k)

    def bump(self, k, w):
        self.counts[k] = self.counts.get(k, 0) + 1
        return self.counts[k]

    def exemption(self, k): return self.exempts.get(k)
    def exempt(self, k, h, reason, by): self.exempts[k] = {"expires_at": time.time() + h * 3600, "reason": reason, "by": by}
    def put_meta(self, name, **f): self.meta[name] = f


class Recorder:
    """A fake boto3 client: records calls, answers from a script."""
    def __init__(self, answers=None):
        self.calls, self.answers = [], answers or {}

    def __getattr__(self, name):
        def fn(**kw):
            self.calls.append((name, kw))
            a = self.answers.get(name)
            if callable(a):
                return a(**kw)
            if isinstance(a, list):
                return a.pop(0) if len(a) > 1 else a[0]
            return a or {}
        return fn


class FakeDeps(Deps):
    def __init__(self, clients, mode="enforce"):
        super().__init__(Settings(ledger_table="t", topic_arn="", mode_param="/plumb/mode",
                                  ignore_roles=["plumb-drift-responder"], breaker_limit=3))
        self._fake_clients, self._fake_mode = clients, mode
        self._ledger = FakeLedger()

    def client(self, name):
        return self._fake_clients.setdefault(name, Recorder())

    def mode(self):
        return self._fake_mode


SG_EXPECTED = {"GroupDescription": "x", "SecurityGroupIngress": [
    {"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443, "CidrIp": "0.0.0.0/0"}]}
SG_ACTUAL = {"GroupDescription": "x", "SecurityGroupIngress": [
    {"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443, "CidrIp": "0.0.0.0/0"},
    {"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "CidrIp": "0.0.0.0/0"}]}


def sg_drift(status="MODIFIED"):
    return {"StackResourceDriftStatus": status, "LogicalResourceId": "ApiSecurityGroup",
            "PhysicalResourceId": "sg-123", "ResourceType": "AWS::EC2::SecurityGroup",
            "ExpectedProperties": json.dumps(SG_EXPECTED),
            "ActualProperties": json.dumps(SG_ACTUAL if status == "MODIFIED" else SG_EXPECTED),
            "PropertyDifferences": [] if status == "IN_SYNC" else [
                {"PropertyPath": "/SecurityGroupIngress/1", "DifferenceType": "ADD",
                 "ExpectedValue": "null", "ActualValue": '{"FromPort":22}'}]}


@pytest.fixture
def fake_deps():
    return FakeDeps
