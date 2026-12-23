"""The shapes the model is allowed to produce, and the check that it did.

A constrained decoder makes malformed JSON impossible; it cannot make a wrong value
impossible. So there are two jobs here: build the schema the server pins the output
to, and check the result again on this side, because the fallback path (a server that
will not take a schema) produces text a model wrote freely.
"""

from __future__ import annotations

import json
from typing import Any

#: What the model may put in ``tool`` when it wants to answer without a tool.
NO_TOOL = ""


def selection_schema(names: list[str]) -> dict[str, Any]:
    """One field: which tool, from a closed list, or none.

    The enum is the whole point. A 12B model that has to choose from free text
    invents names; one that has to choose from twelve strings cannot.
    """
    return {
        "type": "object",
        "properties": {"tool": {"type": "string", "enum": [*names, NO_TOOL]}},
        "required": ["tool"],
        "additionalProperties": False,
    }


def call_schema(name: str, parameters: dict[str, Any]) -> dict[str, Any]:
    """The arguments of exactly one tool, nested under a fixed envelope."""
    return {
        "type": "object",
        "properties": {
            "tool": {"type": "string", "const": name},
            "arguments": parameters or {"type": "object", "properties": {}},
        },
        "required": ["tool", "arguments"],
        "additionalProperties": False,
    }


_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "null": type(None),
}


def _type_ok(expected: str, value: Any) -> bool:
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return isinstance(value, _TYPES.get(expected, object))


def validate(schema: dict[str, Any], value: Any, path: str = "") -> list[str]:
    """Every way ``value`` breaks ``schema``, as short sentences a model can act on.

    A deliberately small subset: the keywords the tool schemas in this app use
    (type, required, properties, additionalProperties, enum, const, items, bounds).
    It is not a general JSON Schema implementation and does not pretend to be.
    """
    errors: list[str] = []
    where = path or "value"

    if "const" in schema and value != schema["const"]:
        errors.append(f"{where} must be {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{where} must be one of {schema['enum']}")

    expected = schema.get("type")
    if isinstance(expected, list):
        if not any(_type_ok(t, value) for t in expected):
            errors.append(f"{where} must be {' or '.join(expected)}")
            return errors
    elif isinstance(expected, str):
        if not _type_ok(expected, value):
            errors.append(f"{where} must be {expected}")
            return errors

    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{where}.{key} is required")
        properties = schema.get("properties") or {}
        for key, item in value.items():
            if key in properties:
                errors += validate(properties[key], item, f"{where}.{key}")
            else:
                extra = schema.get("additionalProperties", True)
                if extra is False:
                    errors.append(f"{where}.{key} is not allowed")
                elif isinstance(extra, dict):
                    errors += validate(extra, item, f"{where}.{key}")
    elif isinstance(value, list):
        items = schema.get("items")
        if isinstance(items, dict):
            for index, item in enumerate(value):
                errors += validate(items, item, f"{where}[{index}]")
        if "minItems" in schema and len(value) < int(schema["minItems"]):
            errors.append(f"{where} needs at least {schema['minItems']} items")
        if "maxItems" in schema and len(value) > int(schema["maxItems"]):
            errors.append(f"{where} takes at most {schema['maxItems']} items")
    elif isinstance(value, str):
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            errors.append(f"{where} is shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            errors.append(f"{where} is longer than {schema['maxLength']}")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{where} must be at least {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{where} must be at most {schema['maximum']}")

    return errors


def parse_object(raw: str) -> dict[str, Any]:
    """The model's JSON as a dict, or ValueError with a sentence the model can use."""
    try:
        data = json.loads(raw, strict=False)
    except json.JSONDecodeError as e:
        raise ValueError(f"the reply was not JSON ({e.msg} at {e.pos})") from e
    if not isinstance(data, dict):
        raise ValueError("the reply must be one JSON object")
    return data


def describe_tools(tools: list[dict[str, Any]]) -> str:
    """The catalogue as the model reads it: name, one line, arguments schema."""
    lines: list[str] = []
    for entry in tools:
        fn = entry.get("function", entry)
        name = fn.get("name", "")
        description = (fn.get("description") or "").strip().replace("\n", " ")
        parameters = fn.get("parameters") or {"type": "object", "properties": {}}
        lines.append(
            f"- {name}: {description}\n  arguments: {json.dumps(parameters, ensure_ascii=False)}"
        )
    return "\n".join(lines)


def render_examples(examples: list[dict[str, Any]], limit: int) -> str:
    """Few-shot calls, as the exact envelope the schema asks for.

    Kept short on purpose: each one is prompt tokens paid on every request until the
    server's prompt cache picks the prefix up.
    """
    rendered: list[str] = []
    for example in examples[: max(0, limit)]:
        payload = {"tool": example["tool"], "arguments": example.get("arguments", {})}
        rendered.append(json.dumps(payload, ensure_ascii=False))
    return "\n".join(rendered)


def system_prompt(
    *,
    model_name: str,
    tools: list[dict[str, Any]],
    examples: list[dict[str, Any]] | None = None,
    example_limit: int = 1,
) -> str:
    """The instructions that go with a constrained call.

    The schema pins the shape; this explains what each tool is for, because an enum
    of twelve names says nothing about which one fits.
    """
    parts = [
        f"You are {model_name}. You act by calling one tool at a time.",
        "Reply with one JSON object and nothing else.",
        'To act: {"tool": "<name>", "arguments": {...}} with the arguments matching that '
        "tool's schema.",
        'To answer without a tool: {"tool": "", "arguments": {}}.',
        "One tool per turn. Never invent a tool name. Never put a tool result in your reply.",
        "",
        "# Tools",
        describe_tools(tools),
    ]
    if examples:
        rendered = render_examples(examples, example_limit)
        if rendered:
            parts += ["", "# Examples", rendered]
    return "\n".join(parts)


__all__ = [
    "NO_TOOL",
    "call_schema",
    "describe_tools",
    "parse_object",
    "render_examples",
    "selection_schema",
    "system_prompt",
    "validate",
]
