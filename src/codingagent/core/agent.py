"""Core ReAct + Native Function-Calling Agent Loop."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from codingagent.config import AgentConfig
from codingagent.core.context import ContextManager, truncate_tool_output
from codingagent.core.prompts import build_system_prompt, load_project_rules
from codingagent.mcp import MCPManager
from codingagent.memory import StateStore
from codingagent.providers import BaseLLMProvider, create_provider
from codingagent.tools import (
    ApprovalCallback,
    ApprovalPolicy,
    CommandGuard,
    FileSnapshotJournal,
    SecurityViolationError,
    ToolRegistry,
    build_default_registry,
)
from codingagent.tracing import TraceLogger
from codingagent.types import (
    AgentTurnResult,
    ApprovalMode,
    Message,
    TokenUsage,
    ToolCall,
    ToolResult,
    ToolRiskLevel,
)


@dataclass
class AgentCallbacks:
    """Optional UI/observer hooks emitted during agent execution."""

    on_step_start: Optional[Callable[[int, int], None]] = None
    on_assistant_thought: Optional[Callable[[str], None]] = None
    on_stream_start: Optional[Callable[[], None]] = None
    on_stream_delta: Optional[Callable[[str], None]] = None
    on_stream_end: Optional[Callable[[bool], None]] = None
    on_tool_start: Optional[Callable[[ToolCall], None]] = None
    on_tool_end: Optional[Callable[[ToolResult, float], None]] = None
    on_notice: Optional[Callable[[str], None]] = None


class CodingAgent:
    """Stateful developer productivity agent orchestrating LLM reasoning and local tools."""

    def __init__(
        self,
        config: AgentConfig,
        provider: Optional[BaseLLMProvider] = None,
        registry: Optional[ToolRegistry] = None,
        confirm_callback: Optional[ApprovalCallback] = None,
        callbacks: Optional[AgentCallbacks] = None,
        session_id: Optional[str] = None,
        mcp_manager: Optional[MCPManager] = None,
        enable_mcp: bool = True,
    ) -> None:
        self.config = config
        self.store = StateStore(config.db_path)
        self.journal = FileSnapshotJournal()
        self.provider = provider or create_provider(config)
        self.registry = registry or build_default_registry(
            workspace_root=config.workspace,
            journal=self.journal,
            store=self.store,
            command_timeout=config.command_timeout,
        )
        self.mcp_manager = mcp_manager or MCPManager(
            workspace_root=config.workspace,
            config_path=config.resolved_mcp_config_path,
        )
        if enable_mcp:
            self.mcp_manager.load_and_mount(self.registry)

        self.approval_policy = ApprovalPolicy(
            mode=config.approval_mode,
            confirm_callback=confirm_callback,
        )
        self.context_manager = ContextManager(
            max_context_tokens=config.max_context_tokens
        )
        self.callbacks = callbacks or AgentCallbacks()

        # Session setup or resume
        if session_id:
            self.session_id = session_id
            loaded = self.store.load_messages(session_id)
            if loaded:
                self.messages = loaded
            else:
                self.store.create_session(title="Resumed Session", session_id=session_id)
                self.messages = [self._make_system_message()]
        else:
            self.session_id = self.store.create_session(title="New Session")
            self.messages = [self._make_system_message()]

        self.tracer = TraceLogger(
            traces_dir=config.traces_dir,
            session_id=self.session_id,
            enabled=config.enable_trace,
        )
        self.session_usage = TokenUsage()
        self._session_title_set = len(self.messages) > 1

    def __enter__(self) -> "CodingAgent":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def close(self) -> None:
        """Release external resources such as MCP server subprocesses."""
        self.mcp_manager.close_all()

    def _make_system_message(self) -> Message:
        memories = self.store.search_memories(limit=10)
        custom_rules = load_project_rules(self.config.rules_path)
        content = build_system_prompt(
            workspace_root=self.config.workspace,
            approval_mode=self.approval_policy.mode,
            memories=memories,
            custom_rules=custom_rules,
        )
        return Message(role="system", content=content)

    def refresh_system_prompt(self) -> None:
        sys_msg = self._make_system_message()
        if self.messages and self.messages[0].role == "system":
            self.messages[0] = sys_msg
        else:
            self.messages.insert(0, sys_msg)

    def set_approval_mode(self, mode: ApprovalMode) -> None:
        self.approval_policy.mode = mode
        self.config.approval_mode = mode
        self.refresh_system_prompt()

    def clear_history(self) -> None:
        self.messages = [self._make_system_message()]
        self.store.save_messages(self.session_id, self.messages)

    def compact_history(self) -> bool:
        self.messages, compacted = self.context_manager.compact_if_needed(
            self.messages, force=True
        )
        if compacted:
            self.store.save_messages(self.session_id, self.messages)
        return compacted

    def _summarize_tool_call(self, tc: ToolCall) -> str:
        args_preview = json.dumps(tc.arguments, ensure_ascii=False)
        if len(args_preview) > 220:
            args_preview = args_preview[:220] + "..."
        return f"{tc.name}({args_preview})"

    def _execute_tool_call(self, tc: ToolCall) -> ToolResult:
        tool_impl = self.registry.get(tc.name)
        if tool_impl is None:
            return ToolResult(
                tool_call_id=tc.id,
                tool_name=tc.name,
                success=False,
                output="",
                error=f"Unknown tool '{tc.name}'. Available tools: {[t.name for t in self.registry.list_tools()]}",
            )

        # Static high-risk inspection for shell commands
        risk_note: Optional[str] = None
        if tc.name == "run_command":
            cmd = str(tc.arguments.get("command", ""))
            blocked = CommandGuard.check_blocked(cmd)
            if blocked:
                return ToolResult(
                    tool_call_id=tc.id,
                    tool_name=tc.name,
                    success=False,
                    output="",
                    error=blocked,
                )
            risk_note = CommandGuard.detect_high_risk(cmd)

        allowed, reason = self.approval_policy.authorize(
            tool_name=tc.name,
            risk_level=tool_impl.risk_level,
            summary=self._summarize_tool_call(tc),
            risk_note=risk_note,
        )
        if not allowed:
            return ToolResult(
                tool_call_id=tc.id,
                tool_name=tc.name,
                success=False,
                output="",
                error=reason,
                metadata={"approval": "denied"},
            )

        try:
            raw_output = tool_impl.execute(**tc.arguments)
            output = truncate_tool_output(raw_output)
            return ToolResult(
                tool_call_id=tc.id,
                tool_name=tc.name,
                success=True,
                output=output,
            )
        except SecurityViolationError as exc:
            return ToolResult(
                tool_call_id=tc.id,
                tool_name=tc.name,
                success=False,
                output="",
                error=f"Security violation: {exc}",
            )
        except TypeError as exc:
            return ToolResult(
                tool_call_id=tc.id,
                tool_name=tc.name,
                success=False,
                output="",
                error=f"Invalid tool arguments for '{tc.name}': {exc}",
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                tool_call_id=tc.id,
                tool_name=tc.name,
                success=False,
                output="",
                error=str(exc),
            )

    def run(self, user_input: str) -> AgentTurnResult:
        """Execute a complete ReAct reasoning + tool-calling turn for `user_input`."""
        prompt = user_input.strip()
        if not prompt:
            return AgentTurnResult(
                final_answer="",
                steps_taken=0,
                tool_calls_count=0,
                usage=TokenUsage(),
                session_id=self.session_id,
            )

        self.messages.append(Message(role="user", content=prompt))
        title_to_save: Optional[str] = None
        if not self._session_title_set:
            title_to_save = prompt.splitlines()[0][:80]
            self._session_title_set = True

        self.tracer.log("user_turn_start", {"prompt": prompt})

        turn_usage = TokenUsage()
        tool_calls_count = 0
        steps_taken = 0
        last_signature: Optional[str] = None
        repeat_count = 0
        final_answer = ""
        stopped_reason = "completed"
        streamed_final = False

        readonly_only = self.approval_policy.mode == ApprovalMode.READONLY
        tool_schemas = self.registry.to_openai_schemas(readonly_only=readonly_only)

        for step in range(1, self.config.max_steps + 1):
            steps_taken = step
            if self.callbacks.on_step_start:
                self.callbacks.on_step_start(step, self.config.max_steps)

            # Auto-compact context before sending to LLM if approaching soft budget
            self.messages, compacted = self.context_manager.compact_if_needed(self.messages)
            if compacted and self.callbacks.on_notice:
                self.callbacks.on_notice("Context window auto-compacted to stay within budget.")

            use_stream = self.config.stream and self.callbacks.on_stream_delta is not None
            stream_started = False

            if use_stream:
                def _handle_delta(chunk: str) -> None:
                    nonlocal stream_started
                    if not chunk:
                        return
                    if not stream_started:
                        stream_started = True
                        if self.callbacks.on_stream_start:
                            self.callbacks.on_stream_start()
                    if self.callbacks.on_stream_delta:
                        self.callbacks.on_stream_delta(chunk)

                response = self.provider.chat_stream(
                    messages=self.messages,
                    tools=tool_schemas,
                    temperature=self.config.temperature,
                    on_delta=_handle_delta,
                )
                if stream_started and self.callbacks.on_stream_end:
                    self.callbacks.on_stream_end(bool(response.tool_calls))
            else:
                response = self.provider.chat(
                    messages=self.messages,
                    tools=tool_schemas,
                    temperature=self.config.temperature,
                )

            turn_usage.add(response.usage)
            self.session_usage.add(response.usage)

            self.tracer.log(
                "llm_response",
                {
                    "step": step,
                    "model": response.model,
                    "stream": use_stream,
                    "latency_ms": round(response.latency_ms, 2),
                    "finish_reason": response.finish_reason,
                    "tool_calls": [tc.name for tc in response.tool_calls],
                    "usage": {
                        "prompt": response.usage.prompt_tokens,
                        "completion": response.usage.completion_tokens,
                        "total": response.usage.total_tokens,
                    },
                },
            )

            assistant_msg = Message(
                role="assistant",
                content=response.content,
                tool_calls=response.tool_calls,
            )
            self.messages.append(assistant_msg)

            # Terminal step: no further tool calls requested
            if not response.tool_calls:
                final_answer = response.content.strip()
                streamed_final = stream_started
                break

            if response.content and not stream_started and self.callbacks.on_assistant_thought:
                self.callbacks.on_assistant_thought(response.content.strip())

            # Loop detection for identical consecutive tool calls
            step_signature = json.dumps(
                [tc.to_dict() for tc in response.tool_calls], sort_keys=True
            )
            if step_signature == last_signature:
                repeat_count += 1
            else:
                last_signature = step_signature
                repeat_count = 0

            if repeat_count >= 2:
                stopped_reason = "loop_detected"
                warning = (
                    "Stopped to prevent an infinite tool-calling loop: the model repeated "
                    "the exact same tool call 3 times consecutively."
                )
                if self.callbacks.on_notice:
                    self.callbacks.on_notice(warning)
                final_answer = (response.content.strip() + "\n\n" + warning).strip()
                break

            # Execute each requested tool call and append observations
            for tc in response.tool_calls:
                tool_calls_count += 1
                if self.callbacks.on_tool_start:
                    self.callbacks.on_tool_start(tc)

                t0 = time.perf_counter()
                result = self._execute_tool_call(tc)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0

                self.tracer.log(
                    "tool_execution",
                    {
                        "step": step,
                        "tool": tc.name,
                        "arguments": tc.arguments,
                        "success": result.success,
                        "error": result.error,
                        "elapsed_ms": round(elapsed_ms, 2),
                    },
                )

                if self.callbacks.on_tool_end:
                    self.callbacks.on_tool_end(result, elapsed_ms)

                self.messages.append(
                    Message(
                        role="tool",
                        content=result.format_for_llm(),
                        tool_call_id=tc.id,
                        name=tc.name,
                    )
                )
        else:
            stopped_reason = "max_steps_reached"
            final_answer = (
                f"Reached maximum step limit ({self.config.max_steps}) without a final response. "
                "You can ask CodingAgent to continue or increase `--max-steps`."
            )

        self.store.save_messages(self.session_id, self.messages, title=title_to_save)
        self.tracer.log(
            "user_turn_end",
            {
                "steps_taken": steps_taken,
                "tool_calls_count": tool_calls_count,
                "stopped_reason": stopped_reason,
                "total_tokens": turn_usage.total_tokens,
            },
        )

        return AgentTurnResult(
            final_answer=final_answer,
            steps_taken=steps_taken,
            tool_calls_count=tool_calls_count,
            usage=turn_usage,
            session_id=self.session_id,
            stopped_reason=stopped_reason,
            streamed=streamed_final,
        )
