"""Lectura tolerante de respuestas del LLM."""

from __future__ import annotations

import json
import re
from typing import Any

FENCE = re.compile(r"```(?:json|sql)?\s*\n?(.*?)```", re.DOTALL | re.IGNORECASE)


def json_object(content: str) -> dict[str, Any] | None:
    """El objeto JSON de la respuesta: tal cual, entre ``` o el primer ``{…}`` del texto."""
    text = content.strip()
    candidates = [text, *(m.group(1).strip() for m in FENCE.finditer(text))]
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(payload, dict):
            return payload
    return None
