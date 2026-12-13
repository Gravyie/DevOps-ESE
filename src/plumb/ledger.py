"""RECORD: the incident ledger, a single DynamoDB table (on-demand billing, TTL on scratch items).

Item kinds (partition key `pk`):
  INC#<id>              an incident: what drifted, who changed it, what Plumb did, a timeline
  OPEN#<key>            pointer to the open incident for a resource, so repeat events dedupe
  LOCK#<resource>       mutual exclusion: two events for one resource never act at the same time
  BREAKER#<res>#<win>   remediation counter per time window (the circuit breaker)
  EXEMPT#<resource>     an approved exception with an expiry (e.g. a maintenance window)
  META#last-sweep       the result of the last full scan
"""
from __future__ import annotations

import secrets
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

OPEN_STATES = {"DETECTED", "REMEDIATING", "AWAITING_APPROVAL", "DRY_RUN", "DEFERRED"}


def now_ms() -> int:
    return int(time.time() * 1000)


def _clean(v: Any) -> Any:
    """DynamoDB rejects floats and empty strings in keys. Drop Nones, floats -> Decimal."""
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items() if x is not None}
    if isinstance(v, list):
        return [_clean(x) for x in v]
    if isinstance(v, float):
        return Decimal(str(v))
    return v


def plain(v: Any) -> Any:
    """Inverse of _clean for reading: Decimal -> int/float (JSON friendly)."""
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [plain(x) for x in v]
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    return v


class Ledger:
    def __init__(self, table):
        self.t = table

    # incidents
    def create(self, **fields) -> dict:
        ts = now_ms()
        iid = f"{datetime.fromtimestamp(ts / 1000, timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
        item = {"pk": f"INC#{iid}", "type": "incident", "id": iid,
                "detected_at": ts, "updated_at": ts, "timeline": [], **fields}
        self.t.put_item(Item=_clean(item))
        return item

    def get(self, iid: str) -> dict | None:
        item = self.t.get_item(Key={"pk": f"INC#{iid}"}).get("Item")
        return plain(item) if item else None

    def update(self, iid: str, **fields) -> None:
        fields["updated_at"] = now_ms()
        fields = {k: v for k, v in fields.items() if v is not None}
        names = {f"#{i}": k for i, k in enumerate(fields)}
        values = {f":{i}": _clean(v) for i, v in enumerate(fields.values())}
        expr = "SET " + ", ".join(f"#{i} = :{i}" for i in range(len(fields)))
        self.t.update_item(Key={"pk": f"INC#{iid}"}, UpdateExpression=expr,
                           ExpressionAttributeNames=names, ExpressionAttributeValues=values)

    def log(self, iid: str, stage: str, msg: str) -> None:
        """Append to the incident timeline: the audit trail and the source of the MTTD/MTTR figures."""
        entry = {"t": now_ms(), "stage": stage, "msg": msg[:1000]}
        self.t.update_item(
            Key={"pk": f"INC#{iid}"},
            UpdateExpression="SET #tl = list_append(if_not_exists(#tl, :empty), :e), updated_at = :now",
            ExpressionAttributeNames={"#tl": "timeline"},
            ExpressionAttributeValues={":e": [_clean(entry)], ":empty": [], ":now": entry["t"]},
        )

    def list(self, limit: int = 200) -> list[dict]:
        items, kwargs = [], {"FilterExpression": "#ty = :inc",
                             "ExpressionAttributeNames": {"#ty": "type"},
                             "ExpressionAttributeValues": {":inc": "incident"}}
        while True:  # a scan is fine at this scale (hundreds of items); a GSI on time would be the next step
            page = self.t.scan(**kwargs)
            items += page.get("Items", [])
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        items = sorted((plain(i) for i in items), key=lambda i: i["detected_at"], reverse=True)
        return items[:limit]

    # open-incident pointer (dedupe)
    def open_for(self, key: str) -> str | None:
        item = self.t.get_item(Key={"pk": f"OPEN#{key}"}).get("Item")
        return item["incident_id"] if item else None

    def set_open(self, key: str, iid: str) -> None:
        self.t.put_item(Item={"pk": f"OPEN#{key}", "incident_id": iid})

    def clear_open(self, key: str) -> None:
        self.t.delete_item(Key={"pk": f"OPEN#{key}"})

    # lock
    def acquire(self, key: str, ttl_s: int = 120) -> bool:
        now = int(time.time())
        try:
            self.t.put_item(
                Item={"pk": f"LOCK#{key}", "expires_at": now + ttl_s},
                ConditionExpression="attribute_not_exists(pk) OR expires_at < :now",
                ExpressionAttributeValues={":now": now},
            )
            return True
        except self.t.meta.client.exceptions.ConditionalCheckFailedException:
            return False

    def release(self, key: str) -> None:
        self.t.delete_item(Key={"pk": f"LOCK#{key}"})

    # circuit breaker
    def bump(self, key: str, window_s: int) -> int:
        """Count remediations of one resource in the current window. If someone (or a broken
        pipeline) keeps changing it back, stop fighting and escalate to a human."""
        win = int(time.time()) // window_s
        out = self.t.update_item(
            Key={"pk": f"BREAKER#{key}#{win}"},
            UpdateExpression="ADD n :one SET expires_at = :exp",
            ExpressionAttributeValues={":one": 1, ":exp": (win + 2) * window_s},
            ReturnValues="UPDATED_NEW",
        )
        return int(out["Attributes"]["n"])

    # exemptions
    def exemption(self, key: str) -> dict | None:
        item = self.t.get_item(Key={"pk": f"EXEMPT#{key}"}).get("Item")
        if item and int(item["expires_at"]) > int(time.time()):
            return plain(item)
        return None

    def exempt(self, key: str, hours: int, reason: str, by: str) -> None:
        exp = int(time.time()) + hours * 3600
        self.t.put_item(Item={"pk": f"EXEMPT#{key}", "type": "exemption", "resource": key,
                              "expires_at": exp, "reason": reason, "by": by})

    def exemptions(self) -> list[dict]:
        page = self.t.scan(FilterExpression="#ty = :e", ExpressionAttributeNames={"#ty": "type"},
                           ExpressionAttributeValues={":e": "exemption"})
        now = int(time.time())
        return [plain(i) for i in page.get("Items", []) if int(i["expires_at"]) > now]

    # meta
    def put_meta(self, name: str, **fields) -> None:
        self.t.put_item(Item=_clean({"pk": f"META#{name}", **fields}))

    def get_meta(self, name: str) -> dict | None:
        item = self.t.get_item(Key={"pk": f"META#{name}"}).get("Item")
        return plain(item) if item else None
