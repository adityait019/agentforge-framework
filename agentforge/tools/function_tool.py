"""FunctionTool: build a tool (schema + validation) from a plain Python function."""

import asyncio
import dataclasses
import inspect
import json
import re
from collections.abc import Callable
from typing import Any, get_type_hints, overload, override

from pydantic import BaseModel, ConfigDict, Field, create_model

from agentforge.errors import ToolDefinitionError
from agentforge.models.base import ToolSpec
from agentforge.tools.base import BaseTool, ToolContext

_CTX_NAMES = {"ctx", "tool_context"}
_SECTION = re.compile(r"^(args|arguments|parameters|returns?|raises?|yields?|examples?|notes?):$", re.I)
_ARG_LINE = re.compile(r"^\*{0,2}(\w+)\s*(?:\(.*?\))?\s*:\s*(.*)$")
_TOOL_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")


def _split_doc(doc: str) -> tuple[str, dict[str, str]]:
    """Return (description, {param: description}) from a Google-style docstring."""
    lines = doc.splitlines()
    desc_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if _SECTION.match(stripped):
            break
        if not stripped:
            if desc_lines:
                break  # first paragraph only
            continue
        desc_lines.append(stripped)

    params: dict[str, str] = {}
    in_args, base_indent, current = False, None, None
    for line in lines:
        stripped = line.strip()
        if not in_args:
            in_args = stripped.lower() in {"args:", "arguments:", "parameters:"}
            continue
        if not stripped:
            continue
        indent = len(line) - len(line.lstrip())
        if base_indent is None:
            base_indent = indent
        if indent < base_indent:
            break
        if indent == base_indent:
            m = _ARG_LINE.match(stripped)
            current = m.group(1) if m else None
            if m:
                params[current] = m.group(2).strip()  # type: ignore[index]
        elif current:
            params[current] = f"{params[current]} {stripped}".strip()
    return " ".join(desc_lines), params


def _strip_titles(node: Any, names: bool = False) -> Any:
    """Drop pydantic's noisy auto 'title' keys, but never a property literally named 'title'."""
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for k, v in node.items():
            if k == "title" and not names and isinstance(v, str):
                continue
            out[k] = _strip_titles(v, names=(k == "properties" and not names))
        return out
    if isinstance(node, list):
        return [_strip_titles(i) for i in node]
    return node


def _json_default(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    return str(value)


def serialize_result(value: Any) -> str:
    """Turn a tool's return value into the text the model sees."""
    if isinstance(value, str):
        return value
    if isinstance(value, BaseModel):
        return value.model_dump_json()
    return json.dumps(value, default=_json_default, ensure_ascii=False)


class FunctionTool(BaseTool):
    """Wrap a sync or async function. The schema comes from type hints, parameter descriptions
    from the docstring's `Args:` section. A `ctx` parameter receives a ToolContext."""

    def __init__(
        self,
        func: Callable[..., Any],
        *,
        name: str | None = None,
        description: str | None = None,
        requires_human_approval: bool = False,
    ) -> None:
        if not callable(func):
            raise ToolDefinitionError(f"{func!r} is not callable")
        self.func = func
        self.requires_human_approval = requires_human_approval
        self.name: str = name or str(getattr(func, "__name__", ""))
        if not _TOOL_NAME.match(self.name):
            raise ToolDefinitionError(
                f"Invalid tool name {self.name!r}; use letters, digits, '_' or '-' (max 64)."
            )

        doc_desc, param_docs = _split_doc(inspect.getdoc(func) or "")
        self.description = description or doc_desc
        if not self.description:
            raise ToolDefinitionError(
                f"Tool {self.name!r} needs a description: add a docstring or pass description=."
            )

        sig = inspect.signature(func)
        try:
            hints = get_type_hints(func, include_extras=True)
        except Exception as exc:
            raise ToolDefinitionError(f"Cannot resolve type hints of {self.name!r}: {exc}") from exc

        self._ctx_param: str | None = None
        self._params: list[str] = []
        fields: dict[str, Any] = {}
        for pname, p in sig.parameters.items():
            if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
                raise ToolDefinitionError(f"Tool {self.name!r}: *args/**kwargs are not supported.")
            ann = hints.get(pname, Any)
            if pname in _CTX_NAMES or ann is ToolContext:
                self._ctx_param = pname
                continue
            if pname.startswith("_"):
                raise ToolDefinitionError(f"Tool {self.name!r}: parameter {pname!r} starts with '_'.")
            kw: dict[str, Any] = {"default": ... if p.default is p.empty else p.default}
            if pname in param_docs:
                kw["description"] = param_docs[pname]
            fields[pname] = (ann, Field(**kw))
            self._params.append(pname)

        self._args_model: type[BaseModel] = create_model(
            f"{self.name}_arguments",
            __config__=ConfigDict(arbitrary_types_allowed=True),
            **fields,
        )
        self._is_async = inspect.iscoroutinefunction(func)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        """Calling the tool object calls the original function (handy in tests)."""
        return self.func(*args, **kwargs)

    def spec(self) -> ToolSpec:
        schema = _strip_titles(self._args_model.model_json_schema())
        schema.setdefault("type", "object")
        schema.setdefault("properties", {})
        description = self.description
        if self.requires_human_approval:
            description += " Requires human approval before it runs."
        return ToolSpec(name=self.name, description=description, parameters=schema)

    @override
    def validate_arguments(self, arguments: dict[str, Any]) -> BaseModel:
        """Validate model-supplied arguments. Raises pydantic.ValidationError."""
        return self._args_model.model_validate(arguments)

    def bind(self, arguments: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
        """Validate and turn arguments into the keyword arguments for the function."""
        validated = self.validate_arguments(arguments)
        kwargs = {p: getattr(validated, p) for p in self._params}
        if self._ctx_param:
            kwargs[self._ctx_param] = ctx
        return kwargs

    async def invoke(self, kwargs: dict[str, Any]) -> Any:
        """Call the function with already-bound keyword arguments."""
        if self._is_async:
            return await self.func(**kwargs)
        return await asyncio.to_thread(self.func, **kwargs)

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> Any:
        return await self.invoke(self.bind(arguments, ctx))  # ValidationError -> agent -> model


@overload
def tool(func: Callable[..., Any], /) -> FunctionTool: ...
@overload
def tool(
    *,
    name: str | None = None,
    description: str | None = None,
    requires_human_approval: bool = False,
) -> Callable[[Callable[..., Any]], FunctionTool]: ...
def tool(
    func: Callable[..., Any] | None = None,
    /,
    *,
    name: str | None = None,
    description: str | None = None,
    requires_human_approval: bool = False,
) -> FunctionTool | Callable[[Callable[..., Any]], FunctionTool]:
    """Decorator: `@tool` or `@tool(name="x", description="...", requires_human_approval=True)`."""

    def wrap(f: Callable[..., Any]) -> FunctionTool:
        return FunctionTool(
            f, name=name, description=description, requires_human_approval=requires_human_approval
        )

    return wrap(func) if func is not None else wrap
