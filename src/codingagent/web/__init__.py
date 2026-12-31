"""Local zero-dependency Web Studio for CodingAgent."""

from __future__ import annotations

from codingagent.web.server import (
    CodingAgentWebServer,
    create_web_server,
    run_web_server,
)
from codingagent.web.session_manager import ApprovalGate, WebSessionManager

__all__ = [
    "ApprovalGate",
    "CodingAgentWebServer",
    "WebSessionManager",
    "create_web_server",
    "run_web_server",
]
