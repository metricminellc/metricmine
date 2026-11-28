"""The server's five tools as function definitions, or a refusal.

A host that speaks the chat completions API hands a model its tools as
function definitions: a name, a description, and a JSON Schema object for
the parameters (OpenRouter's tool calling guide, read November 28, 2026:
type, properties, required, description, enum, default). This module
carries each MCP tool's input schema into that form and refuses a schema
it cannot carry, so nothing is dropped silently:

- the name must match the function-name pattern;
- the description is the tool's own, whole;
- the parameters must be a plain object of scalar properties; `title` is
  the SDK's generated label and is not carried; `default`, `description`,
  and `enum` are carried; anything else (a reference, a union, a nested
  object, an array) is refused.

A tool's title and its four annotations have no place in a function
definition and are not carried; the key says so.
"""

from __future__ import annotations

import re

from e4 import config

_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SCALARS = {"string", "integer", "number", "boolean"}
_PROPERTY_KEYS = {"type", "title", "description", "default", "enum"}
_TOP_KEYS = {"type", "title", "properties", "required", "description"}


class SchemaNotCarried(ValueError):
    """The conversion cannot carry this tool's schema whole."""


def function_definition(name: str, description: str, input_schema: dict) -> dict:
    if not _NAME.match(name or ""):
        raise SchemaNotCarried(f"tool name {name!r} does not match the function-name pattern")
    if not isinstance(description, str) or not description.strip():
        raise SchemaNotCarried(f"tool {name!r} has no description")
    if not isinstance(input_schema, dict) or input_schema.get("type") != "object":
        raise SchemaNotCarried(f"tool {name!r}: the input schema is not an object schema")
    extra = set(input_schema) - _TOP_KEYS
    if extra:
        raise SchemaNotCarried(f"tool {name!r}: the input schema carries {sorted(extra)}")
    properties = input_schema.get("properties") or {}
    if not isinstance(properties, dict):
        raise SchemaNotCarried(f"tool {name!r}: properties is not an object")
    carried: dict = {}
    for prop, spec in properties.items():
        if not isinstance(spec, dict):
            raise SchemaNotCarried(f"tool {name!r}: property {prop!r} is not a schema object")
        extra = set(spec) - _PROPERTY_KEYS
        if extra:
            raise SchemaNotCarried(f"tool {name!r}: property {prop!r} carries {sorted(extra)}")
        if spec.get("type") not in _SCALARS:
            raise SchemaNotCarried(f"tool {name!r}: property {prop!r} has type {spec.get('type')!r}")
        carried[prop] = {k: spec[k] for k in ("type", "description", "enum", "default") if k in spec}
    required = input_schema.get("required") or []
    if not isinstance(required, list) or any(r not in properties for r in required):
        raise SchemaNotCarried(f"tool {name!r}: required names a property that is not declared")
    parameters: dict = {"type": "object", "properties": carried}
    if required:
        parameters["required"] = list(required)
    return {"type": "function", "function": {"name": name, "description": description, "parameters": parameters}}


def function_definitions(tools: list[dict]) -> list[dict]:
    """`tools` are the server's own tool records (name, description, inputSchema)."""
    names = [t.get("name") for t in tools]
    if tuple(names) != config.TOOL_NAMES:
        raise SchemaNotCarried(f"the server lists {names}, not the five tools the key names")
    return [function_definition(t["name"], t.get("description") or "", t.get("inputSchema") or {}) for t in tools]


def digest(definitions: list[dict]) -> str:
    return config.sha256_text(config.canonical_json(definitions))
