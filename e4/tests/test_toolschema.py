"""The five tools as function definitions: carried whole, or refused."""

from __future__ import annotations

import asyncio
import json
from contextlib import AsyncExitStack

import pytest

from e4 import config, host, toolschema
from e4.tests.conftest import needs_served_file

SCHEMA = {
    "type": "object",
    "title": "queryArguments",
    "properties": {
        "sql": {"type": "string", "title": "Sql", "description": "One SELECT."},
        "limit": {"type": "integer", "title": "Limit", "default": 100},
        "mode": {"type": "string", "enum": ["a", "b"]},
    },
    "required": ["sql"],
}


def test_a_plain_object_schema_is_carried_and_the_generated_titles_are_not():
    definition = toolschema.function_definition("query", "Run one SELECT.", SCHEMA)
    assert definition == {
        "type": "function",
        "function": {
            "name": "query",
            "description": "Run one SELECT.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sql": {"type": "string", "description": "One SELECT."},
                    "limit": {"type": "integer", "default": 100},
                    "mode": {"type": "string", "enum": ["a", "b"]},
                },
                "required": ["sql"],
            },
        },
    }
    assert "title" not in json.dumps(definition)
    empty = toolschema.function_definition("list_fact_categories", "List.", {"type": "object", "properties": {}})
    assert empty["function"]["parameters"] == {"type": "object", "properties": {}}


@pytest.mark.parametrize(
    "name,description,schema,needle",
    [
        ("bad name", "d", SCHEMA, "function-name pattern"),
        ("query", "  ", SCHEMA, "no description"),
        ("query", "d", {"type": "array"}, "not an object schema"),
        ("query", "d", {**SCHEMA, "$defs": {}}, "carries ['$defs']"),
        ("query", "d", {"type": "object", "properties": {"x": {"anyOf": [{"type": "string"}, {"type": "null"}]}}}, "carries ['anyOf']"),
        ("query", "d", {"type": "object", "properties": {"x": {"type": "object"}}}, "has type 'object'"),
        ("query", "d", {"type": "object", "properties": {"x": {"type": "array"}}}, "has type 'array'"),
        ("query", "d", {"type": "object", "properties": {"x": {"type": "string", "pattern": "^a"}}}, "carries ['pattern']"),
        ("query", "d", {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["y"]}, "not declared"),
        ("query", "d", {"type": "object", "properties": ["x"]}, "properties is not an object"),
    ],
)
def test_a_schema_the_conversion_cannot_carry_whole_is_refused(name, description, schema, needle):
    with pytest.raises(toolschema.SchemaNotCarried) as caught:
        toolschema.function_definition(name, description, schema)
    assert needle in str(caught.value)


def test_a_server_that_lists_other_tools_is_refused():
    tools = [{"name": n, "description": "d", "inputSchema": {"type": "object", "properties": {}}} for n in config.TOOL_NAMES]
    assert len(toolschema.function_definitions(tools)) == 5
    with pytest.raises(toolschema.SchemaNotCarried):
        toolschema.function_definitions(tools[:4])
    with pytest.raises(toolschema.SchemaNotCarried):
        toolschema.function_definitions(tools + [{"name": "sixth", "description": "d", "inputSchema": {"type": "object"}}])


@needs_served_file
def test_the_server_on_main_converts_to_the_digest_the_key_pins():
    async def surface():
        async with AsyncExitStack() as stack:
            _session, found = await host.open_server(stack)
            return found

    found = asyncio.run(surface())
    host.check_surface(found)
    assert found.tools_sha256 == config.TOOLS_SHA256 and len(found.instructions) == config.INSTRUCTIONS_CHARS
    assert [d["function"]["name"] for d in found.definitions] == list(config.TOOL_NAMES)
    for tool, definition in zip(found.tools, found.definitions):
        assert definition["function"]["description"] == tool["description"], "the description is carried whole"
        assert set(definition["function"]["parameters"]["properties"]) == set(tool["inputSchema"].get("properties") or {})
        parameters = definition["function"]["parameters"]
        assert "title" not in parameters and all("title" not in spec for spec in parameters["properties"].values())
