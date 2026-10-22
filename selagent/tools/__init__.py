from collections.abc import Callable
from typing import Any

from selagent.tools.base import BaseTool, ToolContext
from selagent.tools.function_tool import FunctionTool, serialize_result, tool

type ToolLike = BaseTool | Callable[..., Any]
"""Anything an Agent accepts in `tools=[...]`: a BaseTool or a plain function."""

__all__ = ["BaseTool", "FunctionTool", "ToolContext", "ToolLike", "serialize_result", "tool"]
