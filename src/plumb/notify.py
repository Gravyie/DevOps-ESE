"""RECORD: SNS notifications and CloudWatch metrics.

Metrics use the Embedded Metric Format: a JSON line printed to the Lambda log is turned
into a CloudWatch metric by the service. No PutMetricData calls and no extra latency.
"""
from __future__ import annotations

import json
import time

ICON = {"critical": "[CRITICAL]", "high": "[HIGH]", "medium": "[MEDIUM]", "low": "[LOW]"}


def metric(name: str, value: float = 1, unit: str = "Count") -> None:
    print(json.dumps({
        "_aws": {"Timestamp": int(time.time() * 1000),
                 "CloudWatchMetrics": [{"Namespace": "Plumb", "Dimensions": [[]],
                                        "Metrics": [{"Name": name, "Unit": unit}]}]},
        name: value,
    }))


def publish(sns, topic_arn: str, incident: dict, headline: str = "") -> None:
    """Email in plain words: what changed, where, who, what Plumb did, what to do next."""
    if not topic_arn:
        return
    from .explain import outcome, what, where, who
    sev = incident.get("severity", "medium")
    subject = f"Plumb {ICON.get(sev, '')} {what(incident)}"[:99]
    lines = [
        f"{what(incident)}.",
        f"Where:   {where(incident)}",
        f"Who:     {who(incident)}",
        "",
        outcome(incident),
        "",
        f"Why this rule: {incident.get('why') or '-'}",
        "",
        f"Details: plumb show {incident.get('id')}",
        f"Undo:    plumb undo {incident.get('id')}     Keep: plumb keep {incident.get('id')}",
    ]
    sns.publish(TopicArn=topic_arn, Subject=subject, Message="\n".join(lines))
