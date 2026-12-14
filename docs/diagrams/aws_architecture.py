#!/usr/bin/env python3
"""AWS architecture diagram with the official AWS icons, on a fixed grid.

    pip install diagrams                      # only for its copy of the official AWS icon set
    python docs/diagrams/aws_architecture.py  # writes 05-aws-architecture.svg (+ .png if Chrome is installed)

Every box and arrow has a fixed position, so the picture reads as one clockwise loop:
change -> CloudTrail -> EventBridge -> Lambda -> compare / fix / check -> record.
The Excalidraw diagrams (generate.py) explain the logic; this one shows the AWS services.
"""
from __future__ import annotations

import base64
import shutil
import subprocess
import tempfile
from html import escape
from pathlib import Path

import diagrams

ICONS = Path(diagrams.__file__).resolve().parent.parent / "resources"
HERE = Path(__file__).resolve().parent
OUT = HERE / "05-aws-architecture"
W, H = 2100, 1560
ICON = 64

RED, GREEN, BLUE, ORANGE, PURPLE, GREY, INK = "#D6336C", "#2B8A3E", "#1971C2", "#E8590C", "#7048E8", "#868E96", "#212529"

svg: list[str] = []


def icon_href(path: str) -> str:
    return "data:image/png;base64," + base64.b64encode((ICONS / path).read_bytes()).decode()


def text(x, y, s, size=15, weight=400, color=INK, anchor="middle"):
    for i, line in enumerate(s.split("\n")):
        svg.append(f'<text x="{x}" y="{y + i * (size + 3)}" font-size="{size}" font-weight="{weight}" fill="{color}" '
                   f'text-anchor="{anchor}">{escape(line)}</text>')


def node(x, y, path, label, where="below"):
    """An icon centred on (x, y) with its label below, above, left or right."""
    svg.append(f'<image href="{icon_href(path)}" x="{x - ICON / 2}" y="{y - ICON / 2}" width="{ICON}" height="{ICON}"/>')
    lines = label.split("\n")
    if where == "below":
        text(x, y + ICON / 2 + 20, label, 14.5)
    elif where == "above":
        text(x, y - ICON / 2 - 12 - (len(lines) - 1) * 17.5, label, 14.5)
    elif where == "right":
        text(x + ICON / 2 + 14, y + 5 - (len(lines) - 1) * 9, label, 14.5, anchor="start")
    else:
        text(x - ICON / 2 - 14, y + 5 - (len(lines) - 1) * 9, label, 14.5, anchor="end")


def box(x1, y1, x2, y2, title, fill, stroke, dashed=False, size=17):
    dash = ' stroke-dasharray="7 5"' if dashed else ""
    svg.append(f'<rect x="{x1}" y="{y1}" width="{x2 - x1}" height="{y2 - y1}" rx="14" fill="{fill}" stroke="{stroke}" stroke-width="1.6"{dash}/>')
    text(x1 + 16, y1 + 27, title, size, 700, anchor="start")


def arrow(points, color, label=None, at=None, dashed=False, width=2.4, both=False, anchor="middle"):
    """A right-angled line through the given points. `at` = where its label goes."""
    d = "M" + " L".join(f"{x},{y}" for x, y in points)
    dash = ' stroke-dasharray="8 6"' if dashed else ""
    start = f' marker-start="url(#s{color[1:]})"' if both else ""
    svg.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round"{dash}'
               f'{start} marker-end="url(#e{color[1:]})"/>')
    if label:
        lx, ly = at
        lines = label.split("\n")
        wdt = max(len(s) for s in lines) * 7.6 + 14
        hgt = len(lines) * 17 + 8
        x0 = lx - wdt / 2 if anchor == "middle" else lx - 6
        svg.append(f'<rect x="{x0}" y="{ly - 15}" width="{wdt}" height="{hgt}" rx="5" fill="white" fill-opacity="0.94"/>')
        text(lx if anchor == "middle" else lx + 1, ly, label, 13.5, 600, color, anchor=anchor)


def step(x, y, n, color):
    svg.append(f'<circle cx="{x}" cy="{y}" r="15" fill="{color}"/>')
    text(x, y + 5.5, str(n), 15, 700, "white")


def markers():
    out = ["<defs>"]
    for c in (RED, GREEN, BLUE, ORANGE, PURPLE, GREY, INK):
        k = c[1:]
        out.append(f'<marker id="e{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
                   f'<path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>')
        out.append(f'<marker id="s{k}" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
                   f'<path d="M10,0 L0,5 L10,10 z" fill="{c}"/></marker>')
    out.append("</defs>")
    return out


def draw():
    # ---- frame ------------------------------------------------------------------------------------
    text(60, 58, "Plumb on AWS", 30, 700, anchor="start")
    text(60, 90, "Someone changes a resource by hand. Plumb notices, compares it with Git, puts it back, checks, and records it.",
         17, 400, "#495057", anchor="start")

    box(310, 250, 1900, 1360, "AWS account  (one region)", "#FFFFFF", "#232F3E", size=18)
    box(40, 290, 270, 640, "Git & delivery", "#F3F0FF", "#B197FC")
    box(40, 700, 270, 900, "Drift source", "#FFF0F6", "#FAA2C1")

    # ---- outside AWS ------------------------------------------------------------------------------
    node(155, 375, "onprem/vcs/github.png", "Git repo\n(templates + rules)")
    node(155, 545, "onprem/ci/github-actions.png", "GitHub Actions\nCI checks · CD deploy")
    node(155, 790, "aws/general/user.png", "Engineer\n(AWS console / CLI)")
    node(1300, 160, "aws/devtools/command-line-interface.png", "plumb CLI + web view (your laptop)", "right")
    node(2010, 895, "aws/integration/simple-notification-service-sns-email-notification.png", "Email\nalert")

    # ---- watched stack ------------------------------------------------------------------------------
    box(370, 300, 910, 895, "Watched stack  (tag plumb:governed=true)", "#E7F5FF", "#74C0FC", size=15.5)
    box(720, 340, 885, 878, "its resources", "#FFFFFF", "#A5D8FF", size=14)
    node(420, 545, "aws/security/identity-and-access-management-iam-aws-sts.png", "IAM OIDC", "above")
    node(580, 545, "aws/management/cloudformation-stack.png", "CloudFormation\nstack (from Git)")
    node(802, 410, "aws/network/vpc.png", "VPC")
    node(802, 540, "aws/storage/simple-storage-service-s3-bucket.png", "S3 bucket")
    node(802, 670, "aws/management/systems-manager-parameter-store.png", "SSM parameter")
    node(802, 790, "aws/general/generic-firewall.png", "Security group")
    for y in (410, 540, 670, 790):
        arrow([(612, 545), (650, 545), (650, y), (762, y)], GREY, dashed=True, width=1.4)

    # ---- notice ---------------------------------------------------------------------------------------
    box(370, 930, 1180, 1100, "Notice", "#FFF4E6", "#FFC078")
    node(580, 1015, "aws/storage/simple-storage-service-s3-bucket.png", "S3: logs\n(7 days)")
    node(802, 1015, "aws/management/cloudtrail.png", "CloudTrail")
    node(1100, 1015, "aws/integration/eventbridge.png", "EventBridge", "above")

    box(370, 1140, 1180, 1300, "Resources in no stack", "#F8F9FA", "#CED4DA", dashed=True)
    node(802, 1215, "aws/general/generic-firewall.png", "Hand-made SG", "above")
    node(1100, 1215, "aws/management/config.png", "AWS Config\n4 safety rules")

    # ---- engine ------------------------------------------------------------------------------------------
    box(1210, 300, 1560, 1335, "", "#EBFBEE", "#8CE99A")
    text(1544, 327, "Plumb engine", 15.5, 700, anchor="end")
    text(1544, 347, "Lambda · Python + boto3", 13, 400, "#495057", anchor="end")
    node(1060, 545, "aws/management/cloudformation.png", "CloudFormation\ndrift detection")
    node(1300, 545, "aws/compute/lambda-function.png", "", "right")
    text(1342, 512, "Drift responder", 15, 700, anchor="start")
    node(1460, 760, "aws/management/systems-manager-parameter-store.png", "/plumb/mode\nauto-fix switch")
    node(1460, 930, "aws/security/identity-and-access-management-iam-role.png", "IAM roles: write\nonly if tagged")
    node(1300, 1215, "aws/compute/lambda-function.png", "Compliance\nresponder")
    node(1470, 1215, "aws/management/systems-manager-automation.png", "SSM Automation\nrunbook", "above")

    # ---- record ------------------------------------------------------------------------------------------
    box(1610, 300, 1880, 1100, "Record · alert", "#F8F9FA", "#CED4DA")
    node(1700, 400, "aws/database/dynamodb-table.png", "DynamoDB\nincident log", "right")
    node(1700, 570, "aws/management/cloudwatch.png", "CloudWatch\nmetrics", "right")
    node(1700, 730, "aws/management/cloudwatch-alarm.png", "3 alarms", "right")
    node(1700, 895, "aws/integration/simple-notification-service-sns.png", "SNS topic")

    # ---- the legitimate path (blue) -----------------------------------------------------------------
    arrow([(155, 458), (155, 508)], BLUE, "PR merged", (180, 488), anchor="start")
    arrow([(187, 545), (386, 545)], BLUE, "deploy\n(approved)", (330, 500))
    arrow([(452, 545), (546, 545)], BLUE)

    # ---- the loop ------------------------------------------------------------------------------------------
    arrow([(187, 790), (765, 790)], RED, "changes it by hand", (470, 780), width=3)
    step(240, 760, 1, RED)
    arrow([(802, 878), (802, 980)], ORANGE, "API call", (822, 925), width=3, anchor="start")
    step(775, 920, 2, ORANGE)
    arrow([(770, 1015), (614, 1015)], GREY, dashed=True, width=1.6)
    arrow([(836, 1015), (1066, 1015)], ORANGE, width=3)
    arrow([(1134, 1015), (1300, 1015), (1300, 580)], ORANGE, "in seconds", (1300, 820), width=3)
    step(1300, 865, 3, ORANGE)
    arrow([(1268, 530), (1095, 530)], BLUE, "compare with Git\n(and check again)", (1180, 470), both=True, width=3)
    step(1088, 478, 4, BLUE)
    arrow([(1025, 545), (912, 545)], BLUE, dashed=True, width=1.6)
    arrow([(1268, 562), (1150, 562), (1150, 820), (838, 820)], GREEN, "smallest fix", (1000, 845), width=3)
    step(1150, 700, 5, GREEN)

    # engine -> record bus
    arrow([(1334, 545), (1590, 545), (1590, 400), (1665, 400)], GREY, "timeline", (1625, 390), width=1.8)
    arrow([(1590, 545), (1590, 570), (1665, 570)], GREY, "metrics", (1625, 560), width=1.8)
    arrow([(1590, 570), (1590, 895), (1665, 895)], GREY, "alert", (1625, 885), width=1.8)
    arrow([(1700, 605), (1700, 695)], GREY, width=1.8)
    arrow([(1700, 765), (1700, 860)], GREY, width=1.8)
    arrow([(1735, 895), (1975, 895)], GREY, width=1.8)
    step(1590, 470, 6, GREY)
    arrow([(1440, 760), (1360, 760), (1360, 575), (1334, 575)], GREY, dashed=True, width=1.4)

    # ---- resources in no stack (purple) -------------------------------------------------------------
    arrow([(110, 875), (110, 1215), (765, 1215)], RED, dashed=True, width=2)
    arrow([(836, 1215), (1066, 1215)], PURPLE, "evaluated", (950, 1205))
    arrow([(1100, 1180), (1100, 1050)], PURPLE, "non-compliant", (1100, 1125))
    arrow([(1300, 1015), (1300, 1180)], PURPLE)
    arrow([(1334, 1215), (1436, 1215)], PURPLE)
    arrow([(1470, 1250), (1470, 1322), (802, 1322), (802, 1250)], PURPLE, "closes the port", (1000, 1327))

    # ---- operate (orange) ----------------------------------------------------------------------------
    arrow([(1300, 194), (1300, 510)], ORANGE, "undo · keep · check", (1300, 222))

    # ---- legend --------------------------------------------------------------------------------------------
    y = 1415
    text(60, y, "The loop", 17, 700, anchor="start")
    steps = [(RED, "1  Someone changes a resource by hand."),
             (ORANGE, "2  CloudTrail records the API call.  3  EventBridge hands it to the drift responder within seconds."),
             (BLUE, "4  CloudFormation compares the resource with the template from Git (and checks again after the fix)."),
             (GREEN, "5  The rules say undo: Plumb makes the smallest fix (removes one firewall rule)."),
             (GREY, "6  Every step is recorded in DynamoDB, measured in CloudWatch, and alerted through SNS.")]
    for i, (c, s) in enumerate(steps):
        svg.append(f'<rect x="60" y="{y + 18 + i * 22}" width="14" height="14" rx="3" fill="{c}"/>')
        text(84, y + 30 + i * 22, s, 14.5, anchor="start")
    x = 1120
    text(x, y, "Other paths", 17, 700, anchor="start")
    other = [(BLUE, "Blue: the legitimate path. Git, CI/CD with approval, deploy through OIDC (no keys)."),
             (PURPLE, "Purple: a resource in no stack. AWS Config flags it; an SSM runbook fixes it."),
             (ORANGE, "Top: you can also undo, keep or check from the plumb command.")]
    for i, (c, s) in enumerate(other):
        svg.append(f'<rect x="{x}" y="{y + 18 + i * 22}" width="14" height="14" rx="3" fill="{c}"/>')
        text(x + 24, y + 30 + i * 22, s, 14.5, anchor="start")


def main():
    draw()
    doc = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="Helvetica, Arial, sans-serif">', '<rect width="100%" height="100%" fill="white"/>',
           *markers(), *svg, "</svg>"]
    OUT.with_suffix(".svg").write_text("\n".join(doc))
    print(f"wrote {OUT.name}.svg")
    chrome = next((p for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                               shutil.which("google-chrome") or "", shutil.which("chromium") or "") if p and Path(p).exists()), None)
    if chrome:
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "d.html"
            page.write_text(f'<html><body style="margin:0">{OUT.with_suffix(".svg").read_text()}</body></html>')
            subprocess.run([chrome, "--headless=new", "--hide-scrollbars", f"--window-size={W},{H}", "--force-device-scale-factor=2",
                            f"--screenshot={OUT.with_suffix('.png')}", page.as_uri()], check=True, capture_output=True)
        print(f"wrote {OUT.name}.png")


if __name__ == "__main__":
    main()
