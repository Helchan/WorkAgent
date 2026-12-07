"""The first SPI supports flat JSON Schema objects with scalar fields."""

import math
import re

from .spi import Document, OperationError

EMPTY_SCHEMA: Document = {"type": "object", "properties": {}, "additionalProperties": False}
TYPES = {"string": (str,), "boolean": (bool,), "integer": (int,), "number": (int, float)}
FIELDS = {
    "string": {"minLength", "maxLength", "pattern"},
    "integer": {"minimum", "maximum"},
    "number": {"minimum", "maximum"},
    "boolean": set(),
}


def check_schema(schema: Document) -> None:
    if not isinstance(schema, dict) or schema.get("type") != "object":
        raise ValueError("Schema must describe an object")
    if schema.keys() - {"type", "properties", "required", "additionalProperties", "title", "description"}:
        raise ValueError("Unsupported object schema keyword")
    if schema.get("additionalProperties", False) is not False:
        raise ValueError("Unexpected fields must be rejected")
    properties = schema.get("properties", {})
    required = schema.get("required", [])
    if not isinstance(properties, dict) or not isinstance(required, list) or not all(
        isinstance(key, str) and key in properties for key in required
    ):
        raise ValueError("Invalid schema properties or required fields")
    for name, spec in properties.items():
        if not isinstance(name, str) or not name or not isinstance(spec, dict):
            raise ValueError("Invalid property definition")
        kind = spec.get("type")
        if kind not in TYPES or spec.keys() - (FIELDS[kind] | {"type", "title", "description", "enum", "default"}):
            raise ValueError(f"Unsupported property schema for {name}")
        for group in (("minLength", "maxLength", (int,)), ("minimum", "maximum", (int, float))):
            low, high, valid_types = group
            for key in (low, high):
                if key in spec and (type(spec[key]) not in valid_types or not math.isfinite(spec[key])):
                    raise ValueError(f"Invalid {key} in {name}")
            if low == "minLength" and any(spec[key] < 0 for key in (low, high) if key in spec):
                raise ValueError(f"Negative length in {name}")
            if low in spec and high in spec and spec[low] > spec[high]:
                raise ValueError(f"Reversed bounds in {name}")
        if "pattern" in spec:
            re.compile(spec["pattern"])
        if "enum" in spec and (
            not isinstance(spec["enum"], list) or not spec["enum"] or
            any(type(value) not in TYPES[kind] for value in spec["enum"])
        ):
            raise ValueError(f"Invalid enum for {name}")
        if "default" in spec:
            _validate_field(name, spec, spec["default"])


def _validate_field(name: str, spec: Document, value: object) -> None:
    kind = spec["type"]
    if kind == "object" and isinstance(value, dict):
        return
    if type(value) not in TYPES.get(kind, ()) or (isinstance(value, float) and not math.isfinite(value)):
        raise OperationError("invalid_arguments", f"字段 {name} 的类型无效")
    if "enum" in spec and value not in spec["enum"]:
        raise OperationError("invalid_arguments", f"字段 {name} 的取值无效")
    if kind == "string":
        if (
            len(value) < spec.get("minLength", 0) or len(value) > spec.get("maxLength", math.inf)
            or ("pattern" in spec and not re.search(spec["pattern"], value))
        ):
            raise OperationError("invalid_arguments", f"字段 {name} 的格式无效")
    if kind in {"integer", "number"} and not spec.get("minimum", -math.inf) <= value <= spec.get("maximum", math.inf):
        raise OperationError("invalid_arguments", f"字段 {name} 超出范围")


def validate(schema: Document, values: Document, *, partial: bool = False) -> None:
    if not isinstance(values, dict):
        raise OperationError("invalid_arguments", "参数必须是对象")
    properties = schema.get("properties", {})
    if set(values) - properties.keys():
        raise OperationError("invalid_arguments", "包含未声明的字段")
    if not partial and set(schema.get("required", [])) - values.keys():
        raise OperationError("invalid_arguments", "缺少必填字段")
    for name, value in values.items():
        _validate_field(name, properties[name], value)
