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


def publish(sns, topic_arn: str, incident: dict, headline: str) -> None:
    if not topic_arn:
        return
    sev = incident.get("severity", "medium")
    subject = f"Plumb {ICON.get(sev, '')} {headline}"[:99]
    lines = [
        headline, "",
        f"Incident:   {incident.get('id')}",
        f"Status:     {incident.get('status')}",
        f"Resource:   {incident.get('resource_type')} {incident.get('physical_id')}",
        f"Stack:      {incident.get('stack') or '-'} / {incident.get('logical_id') or '-'}",
        f"Changed by: {incident.get('actor') or 'unknown'} via {incident.get('event_name') or incident.get('source')}",
        f"Policy:     {incident.get('rule_id')} -> {incident.get('action')}",
        f"Why:        {incident.get('why')}",
        "",
        "Open the Plumb console (make console) to review, revert or accept.",
    ]
    sns.publish(TopicArn=topic_arn, Subject=subject, Message="\n".join(lines))
