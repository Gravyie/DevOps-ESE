"""Where Plumb is installed. Only the region is stored: every other name follows a convention
(plumb-ledger, plumb-drift-responder, /plumb/mode ...), so a teammate can use the CLI against an
existing install with nothing but AWS credentials and `--region`.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

HOME = Path(os.environ.get("PLUMB_HOME", Path.home() / ".plumb"))
CONFIG = HOME / "config.json"
PREFIX = "plumb"
TAG = "plumb:governed"
EXAMPLE_TAG = "plumb:example"


def load() -> dict:
    try:
        return json.loads(CONFIG.read_text())
    except (OSError, ValueError):
        return {}


def save(**values) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    data = load()
    data.update({k: v for k, v in values.items() if v is not None})
    CONFIG.write_text(json.dumps(data, indent=2) + "\n")


def region(explicit: str | None = None) -> str | None:
    if explicit:
        return explicit
    if load().get("region"):
        return load()["region"]
    import boto3
    return boto3.session.Session().region_name


class Names:
    """Resource names, from the prefix. Must match infra/*.tf."""

    def __init__(self, prefix: str = PREFIX):
        self.ledger = f"{prefix}-ledger"
        self.drift_fn = f"{prefix}-drift-responder"
        self.mode_param = f"/{prefix}/mode"
        self.rule_prefix = f"{prefix}-"
        self.dashboard = f"{prefix}-overview"
