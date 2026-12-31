"""Extensible Tool abstraction, registry, and `@tool` decorator."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional

from codingagent.types import ToolRiskLevel


class BaseTool(ABC):
    """Base class for all CodingAgent developer tools."""

    name: str = ""
    description: str = ""
    parameters: Dict[str, Any] = {"type": "object", "properties": {}}
    risk_level: ToolRiskLevel = ToolRiskLevel.READ

    @abstractmethod
    def execute(self, **kwargs: Any) -> str:
        """Execute the tool and return a string result (raise ValueError/RuntimeError on failure)."""

    def to_openai_schema(self) -> Dict[str, Any]:
        """Serialize this tool into the OpenAI function-calling schema format."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class FunctionTool(BaseTool):
    """Adapter wrapping a plain Python callable into a BaseTool."""

    def __init__(
        self,
        name: str,
        description: str,
        parameters: Dict[str, Any],
        func: Callable[..., str],
        risk_level: ToolRiskLevel = ToolRiskLevel.READ,
    ) -> None:
        self.name = name
        self.description = description
        self.parameters = parameters
        self._func = func
        self.risk_level = risk_level

    def execute(self, **kwargs: Any) -> str:
        return str(self._func(**kwargs))


def tool(
    name: str,
    description: str,
    parameters: Dict[str, Any],
    risk_level: ToolRiskLevel = ToolRiskLevel.READ,
) -> Callable[[Callable[..., str]], FunctionTool]:
    """Decorator to quickly register a custom function as a CodingAgent tool."""

    def decorator(func: Callable[..., str]) -> FunctionTool:
        return FunctionTool(
            name=name,
            description=description,
            parameters=parameters,
            func=func,
            risk_level=risk_level,
        )

    return decorator


class ToolRegistry:
    """Central registry holding tools and producing LLM tool schemas."""

    def __init__(self) -> None:
        self._tools: Dict[str, BaseTool] = {}

    def register(self, tool_instance: BaseTool) -> None:
        if not tool_instance.name:
            raise ValueError("Tool must define a non-empty `name`.")
        self._tools[tool_instance.name] = tool_instance

    def get(self, name: str) -> Optional[BaseTool]:
        return self._tools.get(name)

    def list_tools(self) -> List[BaseTool]:
        return list(self._tools.values())

    def to_openai_schemas(self, readonly_only: bool = False) -> List[Dict[str, Any]]:
        tools = self._tools.values()
        if readonly_only:
            tools = [t for t in tools if t.risk_level == ToolRiskLevel.READ]
        return [t.to_openai_schema() for t in tools]
