"""Machine-readable output: json and yaml."""

from __future__ import annotations

import json
import typing

import yaml


def dump(data: typing.Any, fmt: str) -> str:
    if fmt == "json":
        return json.dumps(data, indent=2, default=str)
    return yaml.safe_dump(data, sort_keys=False, default_flow_style=False, allow_unicode=True)
