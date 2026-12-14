"""Regression tests for hint-to-JSON-schema type mapping.

The schema generator derives each parameter's JSON type from the callable's
type hints. Modern PEP 604 hints (``float | None``) are ``types.UnionType``
instances, not ``typing.Union`` -- an earlier implementation keyed on
``__origin__ is Union`` only, silently degrading every ``X | None``
parameter to ``"string"``.
"""

from typing import Annotated, Optional

from janito.tooling.schema import get_function_schema


def _prop_types(func):
    schema = get_function_schema(func)
    return {
        name: prop["type"]
        for name, prop in schema["function"]["parameters"]["properties"].items()
    }


def test_pep604_optional_scalars_keep_their_types():
    def tool(timeout: float | None = None, max_lines: int | None = None, flag: bool | None = None):
        """Dummy tool."""

    assert _prop_types(tool) == {"timeout": "number", "max_lines": "integer", "flag": "boolean"}


def test_typing_optional_scalars_keep_their_types():
    def tool(  # noqa: UP045 - the legacy Optional[...] spelling is the point of this test
        timeout: Optional[float] = None, count: Optional[int] = None  # noqa: UP045
    ):
        """Dummy tool."""

    assert _prop_types(tool) == {"timeout": "number", "count": "integer"}


def test_optional_list_keeps_array_type_and_item_type():
    def tool(task_ids: list[int] | None = None, names: Optional[list[str]] = None):  # noqa: UP045 - legacy spelling under test
        """Dummy tool."""

    props = get_function_schema(tool)["function"]["parameters"]["properties"]
    assert props["task_ids"] == {"type": "array", "items": {"type": "integer"}}
    assert props["names"] == {"type": "array", "items": {"type": "string"}}


def test_annotated_optional_unwraps_to_inner_type():
    def tool(retries: Annotated[int | None, "retry budget"] = None):
        """Dummy tool."""

    assert _prop_types(tool) == {"retries": "integer"}


def test_optional_dict_maps_to_object():
    def tool(payload: dict | None = None):
        """Dummy tool."""

    assert _prop_types(tool) == {"payload": "object"}


def test_multi_type_union_falls_back_to_string():
    def tool(value: int | str = "x"):
        """Dummy tool."""

    assert _prop_types(tool) == {"value": "string"}


def test_unannotated_param_falls_back_to_string():
    def tool(note="hi"):
        """Dummy tool."""

    assert _prop_types(tool) == {"note": "string"}
