#!/usr/bin/env python3
"""Diagrams as code: regenerates every .excalidraw file in this folder.

    python docs/diagrams/generate.py

Open the output at https://excalidraw.com (File > Open, or drag and drop).
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent

# palette (matches the web view)
INK, MUTED = "#1e1e1e", "#5c5c5c"
BLUE, GREEN, ORANGE, PURPLE, RED, YELLOW, TEAL, GREY = (
    "#a5d8ff", "#b2f2bb", "#ffd8a8", "#d0bfff", "#ffc9c9", "#fff3bf", "#c3fae8", "#e9ecef")
ACCENT = "#e8590c"
STRONG_RED = "#c92a2a"


class D:
    def __init__(self):
        self.els: list[dict] = []
        self.boxes: dict[str, dict] = {}
        self.n = 0

    def _id(self, p):
        self.n += 1
        return f"{p}{self.n}"

    def zone(self, x, y, w, h, title, color="#f8f9fa", stroke="#adb5bd", key=None):
        zid = key or self._id("z")
        self.els.append({"type": "rectangle", "id": zid, "x": x, "y": y, "width": w, "height": h,
                         "backgroundColor": color, "fillStyle": "solid", "strokeColor": stroke,
                         "strokeStyle": "dashed", "strokeWidth": 1, "roundness": {"type": 3}, "opacity": 100})
        self.boxes[zid] = self.els[-1]
        self.text(x + 16, y + 10, title, 18, MUTED)

    def box(self, key, x, y, w, h, label, fill=BLUE, size=16, stroke=INK, shape="rectangle", dashed=False):
        bid, tid = key, f"t_{key}"
        el = {"type": shape, "id": bid, "x": x, "y": y, "width": w, "height": h, "backgroundColor": fill,
              "fillStyle": "solid", "strokeColor": stroke, "boundElements": [{"id": tid, "type": "text"}]}
        if shape == "rectangle":
            el["roundness"] = {"type": 3}
        if dashed:
            el["strokeStyle"] = "dashed"
        self.els.append(el)
        self.els.append({"type": "text", "id": tid, "x": x + 6, "y": y + 6, "width": w - 12, "height": h - 12,
                         "text": label, "originalText": label, "fontSize": size, "fontFamily": 1,
                         "strokeColor": INK, "textAlign": "center", "verticalAlign": "middle",
                         "containerId": bid, "autoResize": True, "lineHeight": 1.25})
        self.boxes[key] = el
        return el

    def text(self, x, y, s, size=16, color=INK):
        self.els.append({"type": "text", "id": self._id("tx"), "x": x, "y": y, "text": s, "originalText": s,
                         "fontSize": size, "fontFamily": 1, "strokeColor": color, "autoResize": True,
                         "lineHeight": 1.25})

    @staticmethod
    def _fp(side):
        """'r' | 'l' | 't' | 'b', optionally '@f' = fraction along that edge (e.g. 'l@0.3')."""
        edge, _, f = side.partition("@")
        f = float(f) if f else 0.5
        return {"r": [1, f], "l": [0, f], "t": [f, 0], "b": [f, 1]}[edge]

    def _pt(self, b, side):
        fx, fy = self._fp(side)
        return b["x"] + fx * b["width"], b["y"] + fy * b["height"]

    def arrow(self, a, b, sa="r", sb="l", label=None, color=INK, dashed=False, via=None, size=16):
        (x1, y1), (x2, y2) = self._pt(self.boxes[a], sa), self._pt(self.boxes[b], sb)
        pts = [[0, 0]] + [[vx - x1, vy - y1] for vx, vy in (via or [])] + [[x2 - x1, y2 - y1]]
        aid = self._id("a")
        el = {"type": "arrow", "id": aid, "x": x1, "y": y1, "width": abs(x2 - x1), "height": abs(y2 - y1),
              "points": pts, "endArrowhead": "arrow", "strokeColor": color,
              "startBinding": {"elementId": a, "fixedPoint": self._fp(sa), "focus": 0, "gap": 4},
              "endBinding": {"elementId": b, "fixedPoint": self._fp(sb), "focus": 0, "gap": 4}}
        if dashed:
            el["strokeStyle"] = "dashed"
        for k in (a, b):
            self.boxes[k].setdefault("boundElements", []).append({"id": aid, "type": "arrow"})
        self.els.append(el)
        if label:
            tid = f"t_{aid}"
            el["boundElements"] = [{"id": tid, "type": "text"}]
            self.els.append({"type": "text", "id": tid, "x": x1, "y": y1, "width": 100, "height": 20,
                             "text": label, "originalText": label, "fontSize": size, "fontFamily": 1,
                             "strokeColor": color, "textAlign": "center", "verticalAlign": "middle",
                             "containerId": aid, "autoResize": True, "lineHeight": 1.25})

    def save(self, name):
        (OUT / name).write_text(json.dumps({"type": "excalidraw", "version": 2, "source": "plumb/docs/diagrams/generate.py",
                                            "elements": self.els, "appState": {"viewBackgroundColor": "#ffffff"},
                                            "files": {}}, indent=1))
        print("wrote", name)


# 1. System architecture

def architecture():
    d = D()
    d.text(40, 20, "Plumb: system architecture", 32)
    d.text(40, 62, "Git is the declared state. AWS is the live state. Plumb closes the gap and records everything.", 18, MUTED)

    d.zone(30, 120, 330, 550, "Change sources")
    d.box("git", 60, 170, 270, 90, "Git: your stack's template\n(the declared state)", GREEN)
    d.box("ci", 60, 300, 270, 100, "GitHub Actions\nCI: lint · cfn-guard · tests\nCD: change set via OIDC\n(no stored keys)", GREEN, 15)
    d.box("human", 60, 470, 270, 90, "Engineer in console / CLI\n= the drift source", RED)
    d.arrow("git", "ci", "b", "t", "PR merged")

    d.zone(400, 120, 470, 550, "AWS: your watched stacks + sensors")
    d.box("cfn", 430, 170, 410, 90, "Watched CloudFormation stacks\ntag plumb:governed=true (plumb watch)", BLUE)
    d.box("ct", 430, 320, 190, 80, "CloudTrail\n(who changed what)", ORANGE)
    d.box("cfg", 650, 320, 190, 80, "AWS Config\n4 managed rules", ORANGE)
    d.box("eb", 430, 450, 410, 80, "Amazon EventBridge\nAPI-call rule · compliance rule · 6h scan", PURPLE)
    d.box("clickops", 430, 570, 410, 70, "Click-ops resources (in no stack)\ne.g. a hand-made security group", GREY, 15, dashed=True)
    d.arrow("ci", "cfn", "r", "l@0.3", via=[(375, 350), (375, 197)])
    d.arrow("human", "cfn", "r", "l@0.75", color=STRONG_RED, via=[(392, 515), (392, 237)])
    d.arrow("cfn", "ct", "b@0.23", "t", color=MUTED, dashed=True)
    d.arrow("cfn", "cfg", "b@0.77", "t", color=MUTED, dashed=True)
    d.arrow("ct", "eb", "b", "t@0.23")
    d.arrow("cfg", "eb", "b", "t@0.77")

    d.zone(910, 120, 480, 550, "Plumb responders (Lambda, Python)", key="resp")
    d.box("drift", 940, 170, 420, 130, "Drift responder\n1 lock  2 detect drift (per resource)\n3 policy  4 guards: exempt / dry-run / breaker\n5 targeted revert  6 VERIFY = re-detect", BLUE, 15)
    d.box("comp", 940, 340, 420, 100, "Compliance responder\nstack-owned -> defer to drift loop\nclick-ops -> SSM Automation runbook", BLUE, 15)
    d.box("ssm", 940, 480, 200, 80, "SSM Automation\nAWS-owned runbooks", YELLOW, 15)
    d.box("policy", 1160, 480, 200, 80, "remediation_policy.json\n(policy as data)", YELLOW, 15)
    d.arrow("eb", "drift", "r@0.3", "l", via=[(885, 474), (885, 235)])
    d.arrow("eb", "comp", "r@0.7", "l", via=[(900, 506), (900, 390)])
    d.arrow("comp", "ssm", "b@0.24", "t")
    d.arrow("drift", "cfn", "t", "t", "DetectStackResourceDrift  ·  targeted revert  ·  re-detect", ACCENT, via=[(1150, 100), (635, 100)])
    d.arrow("ssm", "clickops", "b", "r", "runbook fixes", MUTED, dashed=True, via=[(1040, 605)])

    d.zone(30, 710, 1360, 190, "Record · observe · operate")
    d.box("ddb", 60, 760, 300, 110, "DynamoDB ledger\nincidents · timeline · locks\ncircuit breaker · exemptions", TEAL, 15)
    d.box("sns", 400, 760, 230, 110, "SNS alerts\n(email)", TEAL)
    d.box("cw", 670, 760, 320, 110, "CloudWatch\nEMF metrics: MTTD, MTTR\ndashboard + 3 alarms", TEAL, 15)
    d.box("console", 1030, 760, 330, 110, "plumb CLI + web view (your laptop)\nstatus · undo · keep · check · watch\nactions go through the\ndrift responder (single writer)", GREEN, 14)
    d.arrow("resp", "ddb", "b@0.19", "t", "every step: ledger timeline · EMF metrics · SNS", MUTED, via=[(1000, 690), (210, 690)])
    d.arrow("cw", "sns", "l", "r", "alarm")
    d.arrow("console", "drift", "r", "r", "invoke", ACCENT, via=[(1420, 815), (1420, 235)])

    d.text(40, 920, "Everything above is created by `plumb setup` (Terraform) and removed by `plumb uninstall`. "
                    "Cost while idle: about $0. No compute runs unless something changes.", 16, MUTED)
    d.save("01-architecture.excalidraw")


# 2. Control loop

def control_loop():
    d = D()
    d.text(40, 20, "The control loop: sense -> decide -> act -> verify", 30)
    d.text(40, 60, "Like a thermostat: measure, compare with the set point (Git), correct, measure again.", 18, MUTED)

    d.box("sense", 60, 140, 240, 110, "SENSE\nCloudTrail event (minutes)\nscheduled scan (safety net)", ORANGE, 15)
    d.box("lock", 360, 140, 200, 110, "LOCK resource\n(DynamoDB conditional\nput, TTL 120s)", GREY, 15)
    d.box("detect", 620, 140, 240, 110, "DETECT\ndetect_stack_resource_drift\nexpected vs actual props", BLUE, 15)
    d.box("insync", 910, 125, 280, 140, "IN_SYNC?\nno incident\n(or close the open one)", GREEN, 15, shape="diamond")
    d.arrow("sense", "lock", "r", "l")
    d.arrow("lock", "detect", "r", "l")
    d.arrow("detect", "insync", "r", "l")

    d.box("policy", 620, 320, 240, 110, "DECIDE\nremediation_policy.json\nmost severe rule wins", YELLOW, 15)
    d.arrow("detect", "policy", "b", "t", "MODIFIED")

    d.box("exempt", 60, 500, 220, 90, "exemption active?\n-> EXEMPT", GREY, 15)
    d.box("dry", 310, 500, 220, 90, "dry-run mode?\n-> DRY_RUN (record only)", GREY, 15)
    d.box("approve", 560, 500, 220, 90, "action = approve\n-> AWAITING_APPROVAL", YELLOW, 15)
    d.box("notify", 810, 500, 220, 90, "action = notify\n-> NOTIFIED (fix in Git)", YELLOW, 15)
    d.box("breaker", 1060, 500, 240, 90, "> 3 reverts / 10 min?\n-> ESCALATED (stop fighting)", RED, 15)
    for k, s in (("exempt", "t"), ("dry", "t"), ("approve", "t"), ("notify", "t"), ("breaker", "t")):
        d.arrow("policy", k, "b", s, color=MUTED)

    d.box("act", 560, 680, 260, 100, "ACT\ntargeted revert (EC2/S3/SSM)\nelse Cloud Control JSON Patch", BLUE, 15)
    d.box("verify", 900, 680, 260, 100, "VERIFY\nre-detect drift\nIN_SYNC -> RESOLVED + MTTR", GREEN, 15)
    d.box("fail", 1220, 680, 180, 100, "2 rounds, still\ndrifted -> FAILED\n(alarm)", RED, 15)
    d.arrow("approve", "act", "b", "t", "human clicks Revert", size=14)
    d.arrow("act", "verify", "r", "l")
    d.arrow("verify", "fail", "r", "l", "no")
    d.arrow("verify", "act", "b", "b", "retry once (race)", MUTED, dashed=True, via=[(1030, 820), (690, 820)])
    d.arrow("policy", "act", "l", "l", color=ACCENT, via=[(36, 375), (36, 730)])
    d.text(50, 340, "auto_revert (critical / high): straight to ACT", 16, ACCENT)
    d.text(60, 860, "Every step writes a timeline entry to the ledger (the audit trail). Detect->incident time = MTTD; change->IN_SYNC time = MTTR.", 16, MUTED)
    d.text(60, 888, "Loop guard: API calls made by Plumb's own roles and by CloudFormation are ignored, so a fix never triggers another detection.", 16, MUTED)
    d.save("02-control-loop.excalidraw")


# 3. Drift vs compliance, single writer

def single_writer():
    d = D()
    d.text(40, 20, "Two questions, one writer per resource", 30)
    d.text(40, 60, "Drift: does live match Git?   Compliance: is live safe?   They are different, and both are needed.", 18, MUTED)

    d.text(330, 120, "Live matches Git", 18, MUTED)
    d.text(720, 120, "Live differs from Git (drift)", 18, MUTED)
    d.text(60, 200, "Compliant", 18, MUTED)
    d.text(40, 360, "Non-compliant", 18, MUTED)
    d.box("q1", 250, 150, 360, 130, "OK\nnothing to do", GREEN)
    d.box("q2", 650, 150, 360, 130, "Harmless drift (e.g. tag removed)\ndrift loop: notify / approve", YELLOW, 15)
    d.box("q3", 250, 310, 360, 130, "The TEMPLATE is unsafe\n(slipped past review)\n-> blocked earlier by cfn-guard in CI", ORANGE, 15)
    d.box("q4", 650, 310, 360, 130, "Console change made it unsafe\n(e.g. SSH opened)\n-> drift loop auto-reverts", RED, 15)

    d.zone(40, 480, 970, 260, "Why a single writer?  Two thermostats in one room fight forever.")
    d.box("tA", 70, 540, 280, 90, "Config + SSM revokes SSH\n(target: 'safe')", ORANGE, 15)
    d.box("tB", 400, 540, 280, 90, "Drift loop restores template\n(target: 'what Git says')", BLUE, 15)
    d.box("tC", 730, 540, 250, 90, "Template says SSH open?\n-> endless flip-flop", RED, 15)
    d.arrow("tA", "tB", "r", "l", "creates drift")
    d.arrow("tB", "tA", "b", "b", "violates rule again", STRONG_RED, via=[(540, 690), (210, 690)])
    d.arrow("tB", "tC", "r", "l")

    d.box("rule1", 1060, 150, 330, 140, "RULE\nresource owned by a governed\nstack -> drift loop writes;\nConfig only records (DEFERRED)", BLUE, 15)
    d.box("rule2", 1060, 320, 330, 120, "RULE\nresource in NO stack (click-ops)\n-> Config + SSM runbook writes", ORANGE, 15)
    d.box("rule3", 1060, 470, 330, 120, "Safety net for both:\ncircuit breaker escalates\nany fight to a human", RED, 15)
    d.save("03-drift-vs-compliance.excalidraw")


# 4. Sequence: someone opens SSH in the console

def sequence():
    d = D()
    d.text(40, 20, "Sequence: an engineer opens port 22 in the console", 30)
    lanes = [("eng", "Engineer"), ("ec2", "EC2 API"), ("ct", "CloudTrail +\nEventBridge"), ("lam", "Drift\nresponder"),
             ("cfn", "CloudFormation"), ("ddb", "Ledger +\nSNS")]
    xs = {}
    for i, (k, label) in enumerate(lanes):
        x = 60 + i * 220
        xs[k] = x + 80
        d.box(k, x, 80, 160, 70, label, [RED, BLUE, ORANGE, BLUE, BLUE, TEAL][i], 16)
        d.els.append({"type": "line", "id": f"l_{k}", "x": x + 80, "y": 150, "width": 0, "height": 820,
                      "points": [[0, 0], [0, 820]], "strokeColor": "#adb5bd", "strokeStyle": "dashed", "strokeWidth": 1})

    steps = [
        ("eng", "ec2", "AuthorizeSecurityGroupIngress 22 from 0.0.0.0/0", "t = 0"),
        ("ec2", "ct", "management event recorded", ""),
        ("ct", "lam", "'AWS API Call via CloudTrail'", "about 1-3 min"),
        ("lam", "lam", "parse, loop guard, resolve stack by physical id", ""),
        ("lam", "cfn", "DetectStackResourceDrift(ApiSecurityGroup)", ""),
        ("cfn", "lam", "MODIFIED: ADD /SecurityGroupIngress/1", "MTTD measured"),
        ("lam", "ddb", "incident DETECTED, policy net.ingress -> auto_revert", ""),
        ("lam", "ec2", "RevokeSecurityGroupIngress (only the rogue rule)", "~1 s"),
        ("lam", "cfn", "DetectStackResourceDrift again (VERIFY)", ""),
        ("cfn", "lam", "IN_SYNC", ""),
        ("lam", "ddb", "RESOLVED + MTTR, SNS email, EMF metric", "MTTR measured"),
        ("ec2", "ct", "Revoke by plumb-drift-responder: ignored (loop guard)", ""),
    ]
    y = 190
    for a, b, label, note in steps:
        if a == b:
            d.text(xs[a] + 14, y - 10, label, 15, INK)
        else:
            x1, x2 = xs[a], xs[b]
            d.els.append({"type": "arrow", "id": d._id("s"), "x": x1, "y": y, "width": abs(x2 - x1), "height": 0,
                          "points": [[0, 0], [x2 - x1, 0]], "endArrowhead": "arrow",
                          "strokeColor": ACCENT if b == "ec2" and a == "lam" else INK,
                          "strokeStyle": "dashed" if a in ("cfn", "ec2") and b in ("lam", "ct") else "solid"})
            d.text(min(x1, x2) + 10, y - 26, label, 15)
        if note:
            d.text(1350, y - 10, note, 15, ACCENT)
        y += 66
    d.save("04-sequence-open-ssh.excalidraw")


if __name__ == "__main__":
    architecture()
    control_loop()
    single_writer()
    sequence()
