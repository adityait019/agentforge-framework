from collections.abc import Callable
from typing import Any

from agentforge.tools.base import BaseTool, ToolContext
from agentforge.tools.function_tool import FunctionTool, serialize_result, tool

type ToolLike = BaseTool | Callable[..., Any]
"""Anything an Agent accepts in `tools=[...]`: a BaseTool or a plain function."""

__all__ = ["BaseTool", "FunctionTool", "ToolContext", "ToolLike", "serialize_result", "tool"]
