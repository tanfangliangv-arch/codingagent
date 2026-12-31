"""Thread-safe Web session orchestration, SSE event streaming, and interactive approval gate."""

from __future__ import annotations

import queue
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from codingagent.config import PROVIDER_PRESETS, AgentConfig, load_dotenv
from codingagent.core import AgentCallbacks, CodingAgent
from codingagent.core.workflows import (
    run_architecture_explain,
    run_code_review,
    run_commit_generator,
)
from codingagent.providers import LLMProviderError
from codingagent.tools import PathGuard, generate_repo_map
from codingagent.tools.filesystem import DEFAULT_IGNORE_DIRS, is_probably_binary
from codingagent.types import ApprovalMode, ToolCall, ToolResult


@dataclass
class PendingApproval:
    """Represents one paused tool call waiting for the user's browser decision."""

    approval_id: str
    tool_name: str
    summary: str
    risk_note: Optional[str]
    event: threading.Event = field(default_factory=threading.Event)
    approved: bool = False


class ApprovalGate:
    """Synchronizes worker-thread tool approval requests with browser HTTP POST decisions."""

    def __init__(self, timeout_seconds: float = 300.0) -> None:
        self.timeout_seconds = timeout_seconds
        self._lock = threading.Lock()
        self._pending: Dict[str, PendingApproval] = {}

    def request(
        self,
        tool_name: str,
        summary: str,
        risk_note: Optional[str],
        emit_event: Any,
    ) -> bool:
        aid = uuid.uuid4().hex[:12]
        item = PendingApproval(
            approval_id=aid,
            tool_name=tool_name,
            summary=summary,
            risk_note=risk_note,
        )
        with self._lock:
            self._pending[aid] = item

        emit_event(
            "approval_required",
            {
                "approval_id": aid,
                "tool_name": tool_name,
                "summary": summary,
                "risk_note": risk_note or "",
            },
        )

        decided = item.event.wait(timeout=self.timeout_seconds)
        with self._lock:
            self._pending.pop(aid, None)
        return item.approved if decided else False

    def resolve(self, approval_id: str, approved: bool) -> bool:
        with self._lock:
            item = self._pending.get(approval_id)
        if item is None:
            return False
        item.approved = bool(approved)
        item.event.set()
        return True

    def cancel_all(self) -> None:
        with self._lock:
            items = list(self._pending.values())
            self._pending.clear()
        for item in items:
            item.approved = False
            item.event.set()


def _write_dotenv_updates(env_path: Path, updates: Dict[str, str]) -> None:
    """Safely update keys in workspace `.env` while preserving existing comments and keys."""
    existing_lines: List[str] = []
    if env_path.is_file():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    remaining = {k: v for k, v in updates.items() if v is not None}
    new_lines: List[str] = []

    for line in existing_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                val = remaining.pop(key)
                new_lines.append(f"{key}={val}")
                continue
        new_lines.append(line)

    for key, val in remaining.items():
        new_lines.append(f"{key}={val}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


class WebSessionManager:
    """Holds the active CodingAgent runtime and exposes safe APIs for the Web Studio."""

    def __init__(self, config: AgentConfig) -> None:
        # Beginner-friendly fallback: if API key is missing on launch, start in offline mock demo mode
        self.fallback_notice: Optional[str] = None
        if config.validate() is not None:
            self.fallback_notice = (
                f"未检测到 {config.provider} 的 API Key，已自动以【离线演示模式】启动。"
                "你可以直接点击体验，或点击右上角「⚙️ 模型设置」填入 API Key 切换真实大模型。"
            )
            config = AgentConfig.from_env(
                workspace=config.workspace,
                provider="mock",
                approval_mode=config.approval_mode.value,
                max_steps=config.max_steps,
                stream=config.stream,
                mcp_config_path=config.mcp_config_path,
            )

        self.config = config
        self.path_guard = PathGuard(config.workspace)
        self.approval_gate = ApprovalGate()
        self._lock = threading.RLock()
        self._turn_lock = threading.Lock()
        self.agent = self._create_agent(config)

    def _create_agent(
        self, config: AgentConfig, session_id: Optional[str] = None
    ) -> CodingAgent:
        return CodingAgent(
            config=config,
            callbacks=AgentCallbacks(),
            session_id=session_id,
        )

    def close(self) -> None:
        self.approval_gate.cancel_all()
        with self._lock:
            self.agent.close()

    # ------------------------------------------------------------------
    # State & Configuration
    # ------------------------------------------------------------------

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            a = self.agent
            est_tokens = a.context_manager.total_tokens(a.messages)
            mcp_list = [
                {
                    "name": s.name,
                    "transport": s.transport,
                    "connected": s.connected,
                    "disabled": s.disabled,
                    "tools": s.tools,
                    "error": s.error,
                }
                for s in a.mcp_manager.statuses
            ]
            presets = {
                name: {"base_url": url, "default_model": model, "key_env": key_env}
                for name, (url, model, key_env) in PROVIDER_PRESETS.items()
            }
            return {
                "workspace": str(self.config.workspace),
                "workspace_name": self.config.workspace.name,
                "session_id": a.session_id,
                "provider": self.config.provider,
                "model": self.config.model,
                "base_url": self.config.base_url,
                "has_api_key": bool(self.config.api_key),
                "approval_mode": a.approval_policy.mode.value,
                "stream": self.config.stream,
                "max_steps": self.config.max_steps,
                "context_tokens_est": est_tokens,
                "usage": {
                    "prompt_tokens": a.session_usage.prompt_tokens,
                    "completion_tokens": a.session_usage.completion_tokens,
                    "total_tokens": a.session_usage.total_tokens,
                },
                "edits_count": len(a.journal.records),
                "trace_file": str(a.tracer.trace_file) if a.tracer.trace_file else "",
                "mcp_servers": mcp_list,
                "tools_count": len(a.registry.list_tools()),
                "providers": presets,
                "fallback_notice": self.fallback_notice,
                "messages": self._serialize_visible_messages(a),
            }

    @staticmethod
    def _serialize_visible_messages(agent: CodingAgent) -> List[Dict[str, Any]]:
        visible: List[Dict[str, Any]] = []
        for msg in agent.messages:
            if msg.role == "system":
                continue
            visible.append(msg.to_dict())
        return visible

    def update_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Update provider/model/api_key/mode/stream live, optionally persisting to `.env`."""
        with self._lock:
            provider = str(payload.get("provider") or self.config.provider).strip().lower()
            preset_url, preset_model, _ = PROVIDER_PRESETS.get(
                provider, ("https://api.openai.com/v1", "gpt-4o", "OPENAI_API_KEY")
            )
            model = str(payload.get("model") or preset_model).strip()
            base_url = str(payload.get("base_url") or preset_url).strip().rstrip("/")
            incoming_key = str(payload.get("api_key") or "").strip()

            # Keep existing key if user didn't type a new one and provider didn't change
            if incoming_key:
                api_key = incoming_key
            elif provider == self.config.provider:
                api_key = self.config.api_key
            else:
                # Re-check environment / .env for new provider's preset key
                reloaded = AgentConfig.from_env(workspace=self.config.workspace, provider=provider)
                api_key = reloaded.api_key

            mode_str = str(payload.get("approval_mode") or self.config.approval_mode.value).strip().lower()
            try:
                ApprovalMode(mode_str)
            except ValueError:
                mode_str = "safe"

            stream = bool(payload.get("stream", self.config.stream))
            save_to_env = bool(payload.get("save_to_env", False))

            new_cfg = AgentConfig(
                workspace=self.config.workspace,
                provider=provider,
                model=model,
                api_key=api_key,
                base_url=base_url,
                approval_mode=ApprovalMode(mode_str),
                max_steps=int(payload.get("max_steps") or self.config.max_steps),
                temperature=self.config.temperature,
                max_context_tokens=self.config.max_context_tokens,
                command_timeout=self.config.command_timeout,
                enable_trace=self.config.enable_trace,
                stream=stream,
                mcp_config_path=self.config.mcp_config_path,
            )

            err = new_cfg.validate()
            if err:
                raise ValueError(err)

            if save_to_env:
                updates = {
                    "CODINGAGENT_PROVIDER": new_cfg.provider,
                    "CODINGAGENT_MODEL": new_cfg.model,
                    "CODINGAGENT_BASE_URL": new_cfg.base_url,
                    "CODINGAGENT_APPROVAL_MODE": new_cfg.approval_mode.value,
                    "CODINGAGENT_STREAM": "true" if new_cfg.stream else "false",
                }
                if incoming_key:
                    updates["CODINGAGENT_API_KEY"] = incoming_key
                _write_dotenv_updates(self.config.workspace / ".env", updates)

            old_session_id = self.agent.session_id
            old_agent = self.agent
            self.config = new_cfg
            self.fallback_notice = None
            self.agent = self._create_agent(new_cfg, session_id=old_session_id)
            old_agent.close()
            return self.get_state()

    # ------------------------------------------------------------------
    # Sessions, Files, RepoMap, Diff & Undo
    # ------------------------------------------------------------------

    def list_sessions(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [
                {
                    "session_id": s.session_id,
                    "title": s.title,
                    "updated_at": s.updated_at,
                    "message_count": s.message_count,
                    "active": s.session_id == self.agent.session_id,
                }
                for s in self.agent.store.list_sessions(limit=30)
            ]

    def switch_session(self, session_id: Optional[str] = None) -> Dict[str, Any]:
        """Switch to an existing session or start a fresh one if `session_id` is None."""
        with self._lock:
            old_agent = self.agent
            self.agent = self._create_agent(self.config, session_id=session_id)
            old_agent.close()
            return self.get_state()

    def list_workspace_files(self, rel_dir: str = ".") -> List[Dict[str, Any]]:
        target = self.path_guard.resolve_safe_path(rel_dir)
        if not target.is_dir():
            raise ValueError(f"Not a directory: {rel_dir}")

        items: List[Dict[str, Any]] = []
        for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if entry.is_dir() and entry.name in DEFAULT_IGNORE_DIRS:
                continue
            items.append(
                {
                    "name": entry.name,
                    "path": self.path_guard.relative_display(entry),
                    "is_dir": entry.is_dir(),
                    "size": entry.stat().st_size if entry.is_file() else 0,
                }
            )
        return items

    def read_workspace_file(self, rel_path: str, max_lines: int = 400) -> Dict[str, Any]:
        target = self.path_guard.resolve_safe_path(rel_path)
        if not target.is_file():
            raise ValueError(f"File not found: {rel_path}")
        if is_probably_binary(target):
            raise ValueError("暂不支持预览二进制文件。")

        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        truncated = len(lines) > max_lines
        shown = lines[:max_lines]
        return {
            "path": self.path_guard.relative_display(target),
            "total_lines": len(lines),
            "truncated": truncated,
            "content": "\n".join(shown),
        }

    def get_repo_map(self, sub_path: str = ".") -> str:
        return generate_repo_map(self.config.workspace, sub_path=sub_path, max_files=50)

    def get_diff_summary(self) -> Dict[str, Any]:
        with self._lock:
            records = [
                {
                    "rel_path": r.rel_path,
                    "existed_before": r.existed_before,
                    "diff": r.diff,
                    "timestamp": r.timestamp,
                }
                for r in self.agent.journal.records
            ]
            return {
                "count": len(records),
                "combined_diff": self.agent.journal.combined_diff(),
                "records": records,
            }

    def undo_last_edit(self) -> Dict[str, Any]:
        with self._lock:
            rec = self.agent.journal.undo_last()
            if rec is None:
                return {"undone": False, "message": "当前会话暂无可撤销的文件修改。"}
            action = "已恢复原文件" if rec.existed_before else "已删除新建文件"
            return {
                "undone": True,
                "path": rec.rel_path,
                "message": f"{action}: {rec.rel_path}",
                "remaining": len(self.agent.journal.records),
            }

    # ------------------------------------------------------------------
    # Streaming Chat Turn Execution
    # ------------------------------------------------------------------

    def start_turn_stream(
        self, prompt: str, workflow: str = ""
    ) -> "queue.Queue[Optional[Dict[str, Any]]]":
        """Run one agent turn in a background thread and stream structured SSE events via a Queue."""
        ev_queue: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()

        def emit(event_name: str, data: Dict[str, Any]) -> None:
            ev_queue.put({"event": event_name, "data": data})

        def worker() -> None:
            acquired = self._turn_lock.acquire(blocking=False)
            if not acquired:
                emit("error", {"message": "Agent 正在处理上一条任务，请稍候完成。"})
                ev_queue.put(None)
                return

            try:
                with self._lock:
                    agent = self.agent

                # Attach per-turn SSE callbacks & approval gate
                agent.callbacks = AgentCallbacks(
                    on_step_start=lambda step, max_steps: emit(
                        "step", {"step": step, "max_steps": max_steps}
                    ),
                    on_assistant_thought=lambda text: emit("thought", {"text": text}),
                    on_stream_start=lambda: emit("stream_start", {}),
                    on_stream_delta=lambda chunk: emit("delta", {"text": chunk}),
                    on_stream_end=lambda has_tc: emit(
                        "stream_end", {"has_tool_calls": has_tc}
                    ),
                    on_tool_start=lambda tc: emit(
                        "tool_start",
                        {"id": tc.id, "name": tc.name, "arguments": tc.arguments},
                    ),
                    on_tool_end=lambda res, ms: emit(
                        "tool_end",
                        {
                            "id": res.tool_call_id,
                            "name": res.tool_name,
                            "success": res.success,
                            "error": res.error or "",
                            "output": res.output[:3000],
                            "elapsed_ms": round(ms, 1),
                        },
                    ),
                    on_notice=lambda msg: emit("notice", {"message": msg}),
                )
                agent.approval_policy.confirm_callback = (
                    lambda tool_name, summary, risk_note: self.approval_gate.request(
                        tool_name, summary, risk_note, emit
                    )
                )

                if workflow == "review":
                    result = run_code_review(agent)
                elif workflow == "commit":
                    result = run_commit_generator(agent)
                elif workflow == "explain":
                    result = run_architecture_explain(agent)
                else:
                    result = agent.run(prompt)

                emit(
                    "done",
                    {
                        "final_answer": result.final_answer,
                        "streamed": result.streamed,
                        "steps_taken": result.steps_taken,
                        "tool_calls_count": result.tool_calls_count,
                        "stopped_reason": result.stopped_reason,
                        "session_id": result.session_id,
                        "usage": {
                            "prompt_tokens": result.usage.prompt_tokens,
                            "completion_tokens": result.usage.completion_tokens,
                            "total_tokens": result.usage.total_tokens,
                        },
                        "edits_count": len(agent.journal.records),
                    },
                )
            except LLMProviderError as exc:
                emit("error", {"message": str(exc)})
            except Exception as exc:  # noqa: BLE001
                emit("error", {"message": f"执行异常: {exc}"})
            finally:
                self._turn_lock.release()
                ev_queue.put(None)

        thread = threading.Thread(target=worker, name="codingagent-web-turn", daemon=True)
        thread.start()
        return ev_queue
