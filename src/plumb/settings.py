"""Runtime configuration (env vars set by Terraform) and lazily created AWS clients."""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Settings:
    ledger_table: str
    topic_arn: str
    mode_param: str
    ignore_roles: list[str]
    governed_tag: str = "plumb:governed"
    automation_role_arn: str = ""
    compliance_map: dict[str, Any] = field(default_factory=dict)
    breaker_limit: int = 3          # max remediations per resource per window
    breaker_window_s: int = 600

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        return cls(
            ledger_table=env["LEDGER_TABLE"],
            topic_arn=env.get("TOPIC_ARN", ""),
            mode_param=env.get("MODE_PARAM", "/plumb/mode"),
            ignore_roles=[r for r in env.get("IGNORE_ROLES", "").split(",") if r],
            governed_tag=env.get("GOVERNED_TAG", "plumb:governed"),
            automation_role_arn=env.get("AUTOMATION_ROLE_ARN", ""),
            compliance_map=json.loads(env.get("COMPLIANCE_MAP", "{}")),
            breaker_limit=int(env.get("BREAKER_LIMIT", "3")),
            breaker_window_s=int(env.get("BREAKER_WINDOW_S", "600")),
        )


class Deps:
    """Everything with side effects lives here, so tests can swap in fakes."""

    def __init__(self, settings: Settings, session=None):
        self.settings = settings
        self._session = session
        self._clients: dict[str, Any] = {}
        self._mode_cache: tuple[float, str] | None = None
        self._ledger = None

    def client(self, name: str):
        if name not in self._clients:
            import boto3
            sess = self._session or boto3.session.Session()
            self._clients[name] = sess.client(name)
        return self._clients[name]

    @property
    def ledger(self):
        if self._ledger is None:
            import boto3
            from .ledger import Ledger
            sess = self._session or boto3.session.Session()
            self._ledger = Ledger(sess.resource("dynamodb").Table(self.settings.ledger_table))
        return self._ledger

    def mode(self) -> str:
        """'enforce' or 'dry-run'. Kept in SSM so operators can flip it without a deploy."""
        now = time.time()
        if self._mode_cache and now - self._mode_cache[0] < 30:
            return self._mode_cache[1]
        try:
            value = self.client("ssm").get_parameter(Name=self.settings.mode_param)["Parameter"]["Value"]
        except Exception:  # fail safe: if we cannot read the switch, do not touch anything
            value = "dry-run"
        value = value if value in ("enforce", "dry-run") else "dry-run"
        self._mode_cache = (now, value)
        return value
