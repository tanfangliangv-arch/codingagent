"""Configuration loading and provider preset management."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

from codingagent.types import ApprovalMode

# Built-in defaults for popular LLM providers: (default_base_url, default_model, env_api_key_name)
PROVIDER_PRESETS: Dict[str, Tuple[str, str, str]] = {
    "openai": ("https://api.openai.com/v1", "gpt-4o", "OPENAI_API_KEY"),
    "deepseek": ("https://api.deepseek.com/v1", "deepseek-chat", "DEEPSEEK_API_KEY"),
    "qwen": ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-max", "DASHSCOPE_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "anthropic/claude-sonnet-4", "OPENROUTER_API_KEY"),
    "ollama": ("http://localhost:11434/v1", "qwen2.5-coder:14b", "OLLAMA_API_KEY"),
    "anthropic": ("https://api.anthropic.com", "claude-sonnet-4-20250514", "ANTHROPIC_API_KEY"),
    "mock": ("mock://local", "mock-coder-v1", ""),
}


def load_dotenv(env_path: Path) -> Dict[str, str]:
    """Parse a standard `.env` file without requiring python-dotenv."""
    loaded: Dict[str, str] = {}
    if not env_path.is_file():
        return loaded

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        # Strip inline comments when not quoted
        if value and value[0] not in ('"', "'") and " #" in value:
            value = value.split(" #", 1)[0].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key:
            loaded[key] = value
    return loaded


def _get_env(key: str, dotenv_vars: Dict[str, str], default: str = "") -> str:
    """Resolve an environment variable with OS environment taking precedence over `.env`."""
    if key in os.environ and os.environ[key] != "":
        return os.environ[key]
    if key in dotenv_vars and dotenv_vars[key] != "":
        return dotenv_vars[key]
    return default


@dataclass
class AgentConfig:
    """Runtime configuration for CodingAgent."""

    workspace: Path
    provider: str = "openai"
    model: str = "gpt-4o"
    api_key: str = ""
    base_url: str = "https://api.openai.com/v1"
    approval_mode: ApprovalMode = ApprovalMode.SAFE
    max_steps: int = 20
    temperature: float = 0.2
    max_context_tokens: int = 32000
    command_timeout: int = 60
    enable_trace: bool = True
    stream: bool = True
    mcp_config_path: Optional[Path] = None
    state_dir_name: str = ".codingagent"

    @property
    def state_dir(self) -> Path:
        return self.workspace / self.state_dir_name

    @property
    def db_path(self) -> Path:
        return self.state_dir / "state.db"

    @property
    def traces_dir(self) -> Path:
        return self.state_dir / "traces"

    @property
    def rules_path(self) -> Path:
        return self.state_dir / "rules.md"

    @property
    def resolved_mcp_config_path(self) -> Path:
        if self.mcp_config_path is not None:
            return self.mcp_config_path
        return self.state_dir / "mcp.json"

    @classmethod
    def from_env(
        cls,
        workspace: Optional[Path] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        approval_mode: Optional[str] = None,
        max_steps: Optional[int] = None,
        stream: Optional[bool] = None,
        mcp_config_path: Optional[Path] = None,
    ) -> "AgentConfig":
        """Build an AgentConfig from workspace `.env`, OS environment, and CLI overrides."""
        resolved_workspace = (workspace or Path.cwd()).resolve()

        # Load workspace `.env` and fallback to current directory `.env`
        dotenv_vars: Dict[str, str] = {}
        cwd_env = Path.cwd() / ".env"
        ws_env = resolved_workspace / ".env"
        if cwd_env != ws_env:
            dotenv_vars.update(load_dotenv(cwd_env))
        dotenv_vars.update(load_dotenv(ws_env))

        resolved_provider = (
            provider or _get_env("CODINGAGENT_PROVIDER", dotenv_vars, "openai")
        ).strip().lower()

        preset_url, preset_model, preset_key_env = PROVIDER_PRESETS.get(
            resolved_provider,
            ("https://api.openai.com/v1", "gpt-4o", "OPENAI_API_KEY"),
        )

        resolved_model = (
            model or _get_env("CODINGAGENT_MODEL", dotenv_vars, preset_model)
        ).strip()

        resolved_base_url = (
            base_url or _get_env("CODINGAGENT_BASE_URL", dotenv_vars, preset_url)
        ).strip().rstrip("/")

        resolved_api_key = (
            api_key
            or _get_env("CODINGAGENT_API_KEY", dotenv_vars, "")
            or (preset_key_env and _get_env(preset_key_env, dotenv_vars, ""))
            or ""
        ).strip()

        raw_mode = (
            approval_mode or _get_env("CODINGAGENT_APPROVAL_MODE", dotenv_vars, "safe")
        ).strip().lower()
        try:
            resolved_mode = ApprovalMode(raw_mode)
        except ValueError:
            resolved_mode = ApprovalMode.SAFE

        resolved_max_steps = max_steps or int(
            _get_env("CODINGAGENT_MAX_STEPS", dotenv_vars, "20")
        )
        temperature = float(_get_env("CODINGAGENT_TEMPERATURE", dotenv_vars, "0.2"))
        max_context_tokens = int(
            _get_env("CODINGAGENT_MAX_CONTEXT_TOKENS", dotenv_vars, "32000")
        )
        command_timeout = int(
            _get_env("CODINGAGENT_COMMAND_TIMEOUT", dotenv_vars, "60")
        )
        enable_trace = (
            _get_env("CODINGAGENT_ENABLE_TRACE", dotenv_vars, "true").lower()
            not in ("0", "false", "no")
        )
        resolved_stream = (
            stream
            if stream is not None
            else (
                _get_env("CODINGAGENT_STREAM", dotenv_vars, "true").lower()
                not in ("0", "false", "no")
            )
        )
        raw_mcp_cfg = _get_env("CODINGAGENT_MCP_CONFIG", dotenv_vars, "").strip()
        resolved_mcp_path: Optional[Path] = mcp_config_path
        if resolved_mcp_path is None and raw_mcp_cfg:
            p = Path(raw_mcp_cfg)
            resolved_mcp_path = p if p.is_absolute() else (resolved_workspace / p).resolve()

        return cls(
            workspace=resolved_workspace,
            provider=resolved_provider,
            model=resolved_model,
            api_key=resolved_api_key,
            base_url=resolved_base_url,
            approval_mode=resolved_mode,
            max_steps=max(1, resolved_max_steps),
            temperature=temperature,
            max_context_tokens=max(4000, max_context_tokens),
            command_timeout=max(5, command_timeout),
            enable_trace=enable_trace,
            stream=resolved_stream,
            mcp_config_path=resolved_mcp_path,
        )

    def validate(self) -> Optional[str]:
        """Return a human-readable error message if configuration is incomplete."""
        if not self.workspace.exists():
            return f"Workspace directory does not exist: {self.workspace}"
        if self.provider not in ("mock", "ollama") and not self.api_key:
            _, _, key_env = PROVIDER_PRESETS.get(
                self.provider, ("", "", "CODINGAGENT_API_KEY")
            )
            return (
                f"Missing API key for provider '{self.provider}'. "
                f"Set CODINGAGENT_API_KEY or {key_env} in your environment or .env file "
                f"(or run with `--provider mock` for offline demo mode)."
            )
        return None
