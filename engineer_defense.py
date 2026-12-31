"""Vendored Engineer defense primitives used by the trader bridge."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class DefensePolicy:
    allowed_roots: tuple[Path, ...]
    allowed_hosts: tuple[str, ...]
    allowed_commands: tuple[tuple[str, ...], ...]
    max_steps: int = 25
    max_payload_bytes: int = 262_144
    command_timeout_sec: float = 15.0
    fail_closed: bool = True
    secret_patterns: tuple[re.Pattern[str], ...] = (
        re.compile(r"(?i)(token|secret|password|api[_-]?key|bearer)\s*[:=]\s*['\"]?[\w\-./+]{8,}"),
        re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{10,}\b"),
    )


@dataclass
class AuditTrail:
    bot_name: str = "engineer"
    steps_used: int = 0
    events: list[dict[str, Any]] = field(default_factory=list)

    def record(self, category: str, decision: str, detail: str) -> None:
        self.events.append(
            {
                "ts": round(time.time(), 3),
                "bot": self.bot_name,
                "category": category,
                "decision": decision,
                "detail": detail,
            }
        )


class EngineerDefenseGuard:
    """Bounded host, payload, and execution checks for bot integrations."""

    CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b-\u200f\u202a-\u202e]")

    def __init__(self, policy: DefensePolicy) -> None:
        self.policy = policy
        self.audit = AuditTrail()

    def scrub_text(self, value: str) -> str:
        cleaned = self.CONTROL_CHARS.sub("", value)
        for pattern in self.policy.secret_patterns:
            cleaned = pattern.sub("[REDACTED]", cleaned)
        return cleaned

    def normalize_and_decode(self, raw: str) -> str:
        current = self.scrub_text(raw)
        unquoted = urllib.parse.unquote(current)
        if unquoted != current:
            current = self.scrub_text(urllib.parse.unquote(unquoted))

        compact = "".join(current.split())
        if len(compact) >= 16 and len(compact) % 4 == 0 and re.fullmatch(r"[A-Za-z0-9+/=]+", compact):
            try:
                decoded = base64.b64decode(compact, validate=True).decode("utf-8", errors="ignore")
            except (ValueError, UnicodeDecodeError):
                decoded = ""
            if decoded and all(char.isprintable() or char.isspace() for char in decoded):
                current = f"{current} | decoded:{self.scrub_text(decoded)}"
        return current

    def check_budget(self) -> None:
        self.audit.steps_used += 1
        if self.audit.steps_used > self.policy.max_steps:
            self.audit.record("execution_budget", "deny", "max_steps exceeded")
            raise RuntimeError("Engineer bot step budget exceeded; halting")

    def validate_host(self, url_or_host: str) -> str:
        self.check_budget()
        normalized = self.normalize_and_decode(url_or_host)
        parsed = urllib.parse.urlparse(
            normalized if "://" in normalized else f"https://{normalized}"
        )
        host = (parsed.hostname or "").lower()
        try:
            port = parsed.port
        except ValueError:
            port = -1
        allowed_hosts = {item.lower() for item in self.policy.allowed_hosts}
        if (
            parsed.scheme != "https"
            or parsed.username is not None
            or parsed.password is not None
            or port not in (None, 443)
            or host not in allowed_hosts
        ):
            self.audit.record("egress_boundary", "deny", f"blocked host: {self.scrub_text(host)}")
            raise PermissionError(f"Host not in allowlist: {host}")
        self.audit.record("egress_boundary", "allow", host)
        return host

    @staticmethod
    def sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65_536), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def export_audit_json(self) -> str:
        events = [
            {**event, "detail": self.scrub_text(str(event.get("detail", "")))}
            for event in self.audit.events
        ]
        return json.dumps(events, indent=2)
