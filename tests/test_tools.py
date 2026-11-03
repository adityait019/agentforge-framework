from typing import Annotated, Any

import pytest
from pydantic import BaseModel, Field, ValidationError

from agentforge import FunctionTool, ToolContext, ToolDefinitionError, tool
from agentforge.tools import serialize_result


def add(a: int, b: int = 2) -> int:
    """Add two numbers.

    Args:
        a: First number.
        b (int): Second number,
            defaults to two.

    Returns:
        The sum.
    """
    return a + b


def test_schema_from_signature_and_docstring():
    spec = FunctionTool(add).spec()
    assert spec.name == "add"
    assert spec.description == "Add two numbers."
    p = spec.parameters
    assert p["type"] == "object"
    assert p["required"] == ["a"]
    assert p["properties"]["a"] == {"type": "integer", "description": "First number."}
    assert p["properties"]["b"]["default"] == 2
    assert p["properties"]["b"]["description"] == "Second number, defaults to two."
    assert "title" not in p and "title" not in p["properties"]["a"]


def test_property_named_title_is_kept():
    def make(title: str) -> str:
        """Make a thing."""
        return title

    props = FunctionTool(make).spec().parameters["properties"]
    assert "title" in props and "title" not in props["title"]


def test_annotated_field_description_and_nested_model():
    class Point(BaseModel):
        x: int
        y: int

    def move(p: Point, step: Annotated[int, Field(description="Step size", ge=1)] = 1) -> str:
        """Move a point."""
        return f"{p.x + step},{p.y}"

    t = FunctionTool(move)
    props = t.spec().parameters["properties"]
    assert props["step"]["description"] == "Step size"
    assert props["step"]["minimum"] == 1
    assert "$defs" in t.spec().parameters


async def test_run_sync_and_async_functions():
    async def aadd(a: int, b: int) -> int:
        """Async add."""
        return a + b

    ctx = ToolContext(state={})
    assert await FunctionTool(add).run({"a": 1, "b": 5}, ctx) == 6
    assert await FunctionTool(aadd).run({"a": "3", "b": 4}, ctx) == 7  # "3" coerced to int


async def test_nested_model_arrives_as_model_instance():
    class Point(BaseModel):
        x: int

    def getx(p: Point) -> int:
        """Get x."""
        assert isinstance(p, Point)
        return p.x

    assert await FunctionTool(getx).run({"p": {"x": 9}}, ToolContext(state={})) == 9


async def test_invalid_arguments_raise_validation_error():
    with pytest.raises(ValidationError):
        await FunctionTool(add).run({"a": "not a number"}, ToolContext(state={}))
    with pytest.raises(ValidationError):
        await FunctionTool(add).run({}, ToolContext(state={}))


async def test_ctx_is_injected_and_hidden_from_schema():
    def remember(key: str, value: str, ctx: ToolContext) -> str:
        """Store a value."""
        ctx.state[key] = value
        return "ok"

    t = FunctionTool(remember)
    assert "ctx" not in t.spec().parameters["properties"]
    ctx = ToolContext(state={})
    await t.run({"key": "k", "value": "v"}, ctx)
    assert ctx.state == {"k": "v"}


def test_decorator_forms():
    @tool
    def a(x: int) -> int:
        """Doc a."""
        return x

    @tool(name="renamed", description="Custom text")
    def b(x: int) -> int:
        return x

    assert isinstance(a, FunctionTool) and a.name == "a"
    assert b.name == "renamed" and b.description == "Custom text"
    assert a(5) == 5  # still callable


def test_definition_errors():
    def nodoc(x: int) -> int:
        return x

    def varargs(*args: Any) -> None:
        """Doc."""

    with pytest.raises(ToolDefinitionError, match="description"):
        FunctionTool(nodoc)
    with pytest.raises(ToolDefinitionError, match="args"):
        FunctionTool(varargs)
    with pytest.raises(ToolDefinitionError, match="Invalid tool name"):
        FunctionTool(add, name="bad name!")


def test_serialize_result():
    class M(BaseModel):
        a: int

    assert serialize_result("hi") == "hi"
    assert serialize_result(M(a=1)) == '{"a":1}'
    assert serialize_result({"k": [1, 2]}) == '{"k": [1, 2]}'
    assert serialize_result(None) == "null"
    assert serialize_result({1, 2}) in ('"{1, 2}"', '"{2, 1}"')  # str() fallback
