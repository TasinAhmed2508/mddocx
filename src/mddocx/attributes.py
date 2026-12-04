from __future__ import annotations

from dataclasses import dataclass, field
import re
import shlex


@dataclass(slots=True)
class Attributes:
    identifier: str | None = None
    classes: tuple[str, ...] = ()
    values: dict[str, str] = field(default_factory=dict)

    def get(self, key: str, default: str | None = None) -> str | None:
        return self.values.get(key, default)

    def bool(self, key: str, default: bool = False) -> bool:
        value = self.values.get(key)
        if value is None:
            return default
        return value.strip().lower() in {"1", "true", "yes", "on"}


def parse_attribute_list(text: str) -> Attributes:
    text = text.strip()
    if not (text.startswith("{") and text.endswith("}")):
        return Attributes()
    body = text[1:-1].strip()
    identifier: str | None = None
    classes: list[str] = []
    values: dict[str, str] = {}
    try:
        tokens = shlex.split(body)
    except ValueError:
        tokens = body.split()
    for token in tokens:
        if token.startswith("#") and len(token) > 1:
            identifier = token[1:]
        elif token.startswith(".") and len(token) > 1:
            classes.append(token[1:])
        elif "=" in token:
            key, value = token.split("=", 1)
            values[key.strip()] = value.strip()
        elif token:
            values[token] = "true"
    return Attributes(identifier, tuple(classes), values)


def parse_line_spec(value: str | None, *, max_line: int | None = None) -> tuple[int, ...]:
    """Parse highlighted lines, bounding expansion to a code block when known."""
    if not value:
        return ()
    result: set[int] = set()
    for part in re.split(r"[,;\s]+", value.strip()):
        if not part:
            continue
        if "-" in part:
            left, right = part.split("-", 1)
            try:
                a, b = int(left), int(right)
            except ValueError:
                continue
            if a > b:
                a, b = b, a
            first, last = max(1, a), max(1, b)
            if max_line is not None:
                last = min(last, max_line)
            result.update(range(first, last + 1))
        else:
            try:
                line = max(1, int(part))
            except ValueError:
                continue
            if max_line is None or line <= max_line:
                result.add(line)
    return tuple(sorted(result))
