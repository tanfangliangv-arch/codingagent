"""Structured JSONL execution tracer for observability, debugging, and evaluation."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional


class TraceLogger:
    """Appends structured event records to `.codingagent/traces/<session_id>.jsonl`."""

    def __init__(self, traces_dir: Path, session_id: str, enabled: bool = True) -> None:
        self.traces_dir = traces_dir
        self.session_id = session_id
        self.enabled = enabled
        self._trace_file: Optional[Path] = None

        if self.enabled:
            self.traces_dir.mkdir(parents=True, exist_ok=True)
            self._trace_file = self.traces_dir / f"{session_id}.jsonl"

    @property
    def trace_file(self) -> Optional[Path]:
        return self._trace_file

    def log(self, event_type: str, payload: Dict[str, Any]) -> None:
        """Write a single trace record as one JSON line."""
        if not self.enabled or self._trace_file is None:
            return

        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "epoch_ms": int(time.time() * 1000),
            "session_id": self.session_id,
            "event": event_type,
            "payload": payload,
        }
        try:
            with self._trace_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            # Tracing must never crash the main agent execution loop.
            pass
