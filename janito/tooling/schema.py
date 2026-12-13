"""
Function-schema generation.

Builds OpenAI-compatible function-calling schemas from a callable's type
hints and docstring.  Extracted from :mod:`janito.tooling.tools_registry`
so the registry module stays
focused on discovery, toolset management and lookups.
"""

import inspect
import re
import types
from collections.abc import Callable
from typing import Annotated, Any, Union, get_args, get_origin, get_type_hints


def _parse_docstring(docstring: str, func_name: str) -> tuple[str, dict[str, str]]:
    """Extract the main description and per-parameter descriptions."""
    description = docstring.split("\n")[0] if docstring else f"Function {func_name}"

    param_descriptions = {}
    if docstring:
        # Look for Args section in docstring
        args_match = re.search(r"Args:\s*(.*?)(?:\n\s*\w+:|\Z)", docstring, re.DOTALL | re.IGNORECASE)
        if args_match:
            args_section = args_match.group(1)
            # Match parameter descriptions like "param_name (type): description"
            param_pattern = r"(\w+)\s*(?:\([^)]*\))?:\s*(.*?)(?=\n\s*\w+\s*(?:\([^)]*\))?:|\Z)"
            matches = re.findall(param_pattern, args_section, re.DOTALL)
            for param_name, desc in matches:
                # Clean up the description
                clean_desc = re.sub(r"\s+", " ", desc.strip())
                param_descriptions[param_name] = clean_desc

    return description, param_descriptions


def _unwrap_hint(hint: Any) -> Any:
    """Strip ``Annotated`` wrappers and single-type ``Optional`` unions.

    Handles both spellings of an optional hint: ``typing.Optional[X]``
    (``get_origin`` is ``typing.Union``) and the PEP 604 ``X | None``
    (an instance of ``types.UnionType``, whose ``__origin__`` is ``None`` --
    the case the previous ``__origin__ is Union`` check silently missed,
    degrading every ``X | None`` parameter to ``"string"``).
    """
    while True:
        origin = get_origin(hint)
        if origin is Annotated:
            hint = get_args(hint)[0]
            continue
        if origin is Union or isinstance(hint, types.UnionType):
            non_none = [arg for arg in get_args(hint) if arg is not type(None)]
            if len(non_none) == 1 and len(non_none) < len(get_args(hint)):
                hint = non_none[0]
                continue
        return hint


def _resolve_array_items_type(args: tuple[Any, ...]) -> str:
    """Map the first list item hint to a JSON schema type."""
    if not args:
        return "string"
    item_hint = _unwrap_hint(args[0])
    if item_hint is int:
        return "integer"
    if item_hint is float:
        return "number"
    if item_hint is bool:
        return "boolean"
    return "string"


def _resolve_type_info(hint: Any) -> tuple[str, str, bool]:
    """Map a type hint to ``(param_type, items_type, is_array)``."""
    hint = _unwrap_hint(hint)
    origin = get_origin(hint)

    # Handle list[T] / List[T] / bare list
    if hint is list or origin is list:
        return "string", _resolve_array_items_type(get_args(hint)), True
    if hint is int:
        return "integer", "string", False
    if hint is float:
        return "number", "string", False
    if hint is bool:
        return "boolean", "string", False
    if hint is dict or origin is dict:
        return "object", "string", False
    # For other types (including multi-type unions), keep as string
    return "string", "string", False


def get_function_schema(func: Callable[..., Any]) -> dict[str, Any]:
    """
    Generate a JSON schema for a function based on its signature and docstring.

    Args:
        func (Callable): The function to generate a schema for

    Returns:
        Dict[str, Any]: OpenAI function calling schema
    """
    # Get function name
    func_name = func.__name__

    # Get function docstring and parse it
    docstring = inspect.getdoc(func) or ""
    description, param_descriptions = _parse_docstring(docstring, func_name)

    # Get function signature
    sig = inspect.signature(func)
    type_hints = get_type_hints(func)

    # Build parameters schema
    properties: dict[str, dict[str, Any]] = {}
    required_params: list[str] = []

    for param_name, param in sig.parameters.items():
        # Determine parameter type
        hint = type_hints.get(param_name)
        if hint is not None:
            param_type, items_type, is_array = _resolve_type_info(hint)
        else:
            param_type, items_type, is_array = "string", "string", False

        # Build property schema
        if is_array:
            prop_schema = {"type": "array", "items": {"type": items_type}}
        else:
            prop_schema = {"type": param_type}

        # Add description if available
        if param_name in param_descriptions:
            prop_schema["description"] = param_descriptions[param_name]

        properties[param_name] = prop_schema

        # Check if parameter is required
        if param.default == inspect.Parameter.empty:
            required_params.append(param_name)

    return {
        "type": "function",
        "function": {
            "name": func_name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required_params,
            },
        },
    }
